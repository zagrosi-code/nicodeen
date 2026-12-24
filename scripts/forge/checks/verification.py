"""Run a plan's checks and keep a receipt of what each one showed: the `implement-verify` command.

Text in a plan is never executed or treated as an outcome.
"""

from __future__ import annotations

import hashlib
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
import math
import re
import shlex
import stat
import subprocess
import uuid

from ..core import markdown, output, redaction, storage
from ..plan import sections
from . import mutable_inputs, run_counts, verification_allowance

# Exit codes of a capture that are no verdict of the check itself: child_process reports 125 for a pass whose
# descendants escaped cleanup, 127 for a command that never started and 130 for a cancelled run; 126, as Direct
# counts it, is a command a shell could not run.
NO_VERDICT = {0: "the check passed", 125: "the check passed, but child processes it started outlived it",
              126: "the command could not run", 127: "the command never started", 130: "the check was cancelled"}
TAIL = 2000  # Bytes of each output stream that a receipt keeps.


def no_verdict(run: dict) -> str | None:
    """Why a captured run that did not pass says nothing about the code, or None when the check itself failed."""
    return run_counts.problem(run.get("tests")) or NO_VERDICT.get(run.get("exit_code"))


def receipt_path(planning_dir: Path, section: str | None = None) -> Path:
    return planning_dir / "implementation" / "verification" / f"{section or 'integration'}.json"


def _check_managed_path(root: Path, path: Path, *, directory=False, single_link=False) -> bool:
    """Check existing components without following links; missing paths are allowed."""
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return False
        expected_type = stat.S_ISDIR if current != path or directory else stat.S_ISREG
        if (not expected_type(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                or (current == path and single_link and info.st_nlink > 1)):
            raise ValueError(f"Unsafe verification path: {current}")
    return True


@contextmanager
def _verification_lock(planning: Path):
    lock = planning / "implementation" / ".mutable-state"
    lock_path = lock.with_name(f"{lock.name}.lock")
    _check_managed_path(planning, lock_path, single_link=True)
    verification_allowance.checked_path(planning)
    with storage.file_lock(lock):
        _check_managed_path(planning, lock_path, single_link=True)
        verification_allowance.checked_path(planning)
        yield


def _archive_receipts(planning: Path, paths) -> None:
    existing = []
    for path in paths:
        if _check_managed_path(planning, path):
            existing.append(path)
        _check_managed_path(planning, path.parent / "history" / path.stem, directory=True)
    for path in existing:
        raw = path.read_bytes()
        archive = path.parent / "history" / path.stem / f"{hashlib.sha256(raw).hexdigest()}.json"
        if _check_managed_path(planning, archive):
            if archive.read_bytes() != raw:
                raise ValueError(f"Verification archive differs from its receipt: {archive}")
        else:
            storage.write_bytes(archive, raw)


def _argv(command) -> bool:
    return isinstance(command, list) and bool(command) and all(isinstance(value, str) and value for value in command)


def result_error(result) -> str | None:
    if not isinstance(result, dict) or result.get("version") != 1:
        return "Legacy verification has no explicit outcome; record an attestation, inspection, or captured result."
    if result.get("outcome") != "passed":
        return f"Verification outcome is {result.get('outcome', 'unknown')}, not passed."
    source = result.get("source")
    if source == "captured":
        if type(result.get("exit_code")) is not int or result["exit_code"] != 0 or not _argv(result.get("command")):
            return "Captured verification requires a command and exit code zero."
    elif source in ("attestation", "inspection"):
        evidence = result.get("evidence")
        if not isinstance(evidence, list) or not any(markdown.substantive(value) for value in evidence):
            return "Attestation and inspection require substantive evidence."
    else:
        return "Unknown verification evidence source."
    return None


def _receipt_status(receipt, planning_dir: Path, target_dir: Path, section: str | None = None,
                    *, outcome_error=result_error) -> tuple[str | None, list[str] | None]:
    if error := outcome_error(receipt):
        return error, None
    try:
        previous = receipt.get("snapshot")
        current = mutable_inputs.verification_snapshot(planning_dir, target_dir, section)
        if previous == current:
            return None, []
        # Classify only after full equality: diagnostics never change validity.
        if (not isinstance(previous, dict) or previous.keys() != current.keys()
                or type(previous.get("version")) is not int or previous["version"] != current["version"]
                or not all(isinstance(previous.get(key), str) and re.fullmatch(r"[0-9a-f]{64}", previous[key])
                           for key in ("source_digest", "contract_digest"))
                or type(previous.get("source_file_count")) is not int or previous["source_file_count"] < 0
                or not all(isinstance(previous.get(key), str) and previous[key] for key in ("planning_dir", "target_dir"))
                or (previous.get("section") is not None
                    and (not isinstance(previous["section"], str) or not previous["section"]))):
            changed = ["snapshot"]
        else:
            components = (
                ("source", ("source_digest", "source_file_count")),
                ("contract", ("contract_digest",)),
                ("planning_dir", ("planning_dir",)),
                ("target_dir", ("target_dir",)),
                ("section", ("section",)),
            )
            changed = [name for name, fields in components if any(previous[key] != current[key] for key in fields)]
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        return f"Cannot verify current inputs: {exc}", None
    return "Verification inputs changed; rerun verification against the current source and contract.", changed or ["snapshot"]


def receipt_error(receipt, planning_dir: Path, target_dir: Path, section: str | None = None) -> str | None:
    return _receipt_status(receipt, planning_dir, target_dir, section)[0]


def _failure_error(result) -> str | None:
    """Only a captured run shows that a check fails; manual evidence cannot."""
    if not isinstance(result, dict) or result.get("version") != 1 or result.get("source") != "captured":
        return "Cite a receipt captured by implement-verify; manual evidence cannot show that a check fails."
    if result.get("outcome") not in {"failed", "timed_out"}:
        return f"Verification outcome is {result.get('outcome', 'unknown')}, not failed or timed_out."
    exit_code, seconds = result.get("exit_code"), result.get("seconds")
    if not _argv(result.get("command")) or type(exit_code) is not int:
        return "A failing capture needs a command and an exit code; capture it again."
    if result["outcome"] == "timed_out":
        # _capture stores 124 and the elapsed seconds for a run it stopped at its timeout.
        if exit_code != 124 or type(seconds) not in (int, float) or not (math.isfinite(seconds) and seconds > 0):
            return "A timed-out capture needs exit code 124 and its elapsed seconds; capture it again."
    elif reason := no_verdict(result):
        return f"A failed capture needs the check's own verdict, and {reason}; capture it again."
    return None


def failing_receipt_error(receipt, planning_dir: Path, target_dir: Path, section: str) -> str | None:
    """Why a receipt cannot show that this section's check fails against current inputs, or None."""
    return _receipt_status(receipt, planning_dir, target_dir, section, outcome_error=_failure_error)[0]


def _drift_error(result: dict, planning_dir: Path, target_dir: Path, section: str | None) -> tuple[str | None, list[str] | None]:
    """Why a captured failure is no verdict of the tree it started on, with the changed components, or None."""
    error, changed = _receipt_status(result, planning_dir, target_dir, section, outcome_error=lambda _: None)
    if error and changed:
        error = (f"Inputs changed while the check ran ({', '.join(changed)}), by the check or another edit, so this "
                 "failure is no red run. Check git status, ignore or clean what the check writes, then capture again.")
    return error, changed


def section_result(args, planning_dir: Path, target_dir: Path) -> dict:
    if getattr(args, "verification_receipt", None):
        if args.verification or getattr(args, "verification_source", None) or getattr(args, "verification_outcome", None):
            raise ValueError("Use a verification receipt or an explicit manual result, not both.")
        receipt = storage.load_json(storage.resolve_path(args.verification_receipt))
        if error := receipt_error(receipt, planning_dir, target_dir, args.section):
            raise ValueError(error)
        return receipt
    return {"version": 1, "source": getattr(args, "verification_source", None),
            "outcome": getattr(args, "verification_outcome", None),
            "evidence": markdown.normalize_repeated(args.verification),
            "planning_dir": str(storage.real_path(planning_dir))}  # Ties it to its failing runs once the plan moves.


def declared_command(declared: str) -> tuple[list[str], list[str]]:
    """A declared test_command as its leading NAME=value words, which belong to the host shell, and one program's argv.

    Backslashes stay literal, as in Windows paths. One before whitespace, a quote, $, a backtick or another
    backslash, or at the end, is refused even inside quotes: a shell may read it as an escape or line
    continuation. Shell syntax is refused: its literal words would run only the first program, which can pass
    without running the suite."""
    if re.search(r"\\(?:[\s$`\"'\\]|\Z)", declared):
        raise ValueError("Declared test_command has a backslash escape, which a shell reads differently: backslashes "
                         "stay literal, as in Windows paths, so none may come before whitespace, a quote, $, a backtick "
                         "or another backslash, or end the command. Quote instead, such as pytest 'tests/unit tests' "
                         "or sh -c 'npm test -- --grep \"login flow\"'.")
    lexer = shlex.shlex(declared, posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters, lexer.escape = True, "", ""
    try:
        words = list(lexer)
    except ValueError as exc:
        raise ValueError(f"Declared test_command is not literal argv: {exc}.") from None
    syntax = next((word for word in words if word and set(word) <= set(lexer.punctuation_chars)), None)
    if syntax:
        raise ValueError(f"Declared test_command uses shell syntax {syntax!r}; declare one program, such as sh -c '...'.")
    split = next((index for index, word in enumerate(words) if not markdown.ENV_ASSIGNMENT.fullmatch(word)), len(words))
    if split == len(words):
        raise ValueError("Declared test_command names no command to capture.")
    return words[:split], words[split:]


def integration_command(planning_dir: Path) -> tuple[list[str], list[str]]:
    """The declared test_command's host-shell assignments and the only argv a captured integration receipt may run."""
    try:
        return declared_command(sections.check_section_progress(planning_dir).get("project_config", {}).get("test_command") or "")
    except ValueError as exc:
        raise ValueError(f"{exc} Fix it in sections/index.md; once sections are recorded, that change stales "
                         "their records, so re-verify and re-record each section.") from None


def host_shell_inputs(environment: list[str]) -> str:
    """Name the declared NAME=value words, which a receipt leaves to the host shell."""
    return f"Set {shlex.join(environment)} in the host shell first; the receipt binds only the command after them."


def runs_declared_command(command: list[str], declared: list[str]) -> bool:
    """Only the program may differ: by directory, Windows suffix or Python version."""
    return (len(command) == len(declared) and command[1:] == declared[1:]
            and markdown.program_name(command[0]) == markdown.program_name(declared[0]))


def integration_report(planning_dir: Path, target_dir: Path) -> dict:
    path = receipt_path(planning_dir)
    try:
        receipt = storage.load_json(path) if path.is_file() else None
        error, changed = _receipt_status(receipt, planning_dir, target_dir)
        if (error is None and receipt["source"] == "captured"
                and not runs_declared_command(receipt["command"], integration_command(planning_dir)[1])):
            error = "Integration receipt ran a command other than the declared test_command; capture it again."
    except (OSError, ValueError) as exc:
        receipt, error, changed = None, str(exc), None
    return {"success": error is None, "receipt_path": str(path), "error": error,
            "changed_components": changed,
            "source": receipt.get("source") if isinstance(receipt, dict) else None,
            "outcome": receipt.get("outcome") if isinstance(receipt, dict) else "missing",
            **({"seconds": receipt["seconds"]} if isinstance(receipt, dict)
               and receipt.get("source") == "captured" and "seconds" in receipt else {})}


def _capture(command: list[str], target: Path, timeout: float, env: dict[str, str] | None = None, *, inherit=True) -> dict:
    """Run one explicit argv; env adds variables to the environment, unless that is not to `inherit`.

    A run whose own summary says that it ran no test has failed whatever its exit code, and `error` says so."""
    from ..core.child_process import execute
    from ..overnight.unattended import check_command

    check_command(command)  # It may come from a record or a plan, which a session can write.
    started = datetime.now(timezone.utc)
    result = execute(command, target, timeout=timeout, env=env, output_limit=run_counts.LIMIT, inherit_env=inherit)
    outcome = "timed_out" if result["timed_out"] else "passed" if result["returncode"] == 0 else "failed"
    tests = run_counts.read(result["stdout"], result["stderr"], root=target)
    idle = run_counts.problem(tests)
    if idle and (outcome == "timed_out" or result.get("stdout_truncated") or result.get("stderr_truncated")):
        tests = idle = None  # The part that is missing may name tests that ran.
    tails = {}
    for name in ("stdout", "stderr"):
        cut = result.get(f"{name}_bytes", 0) > TAIL
        text = result[name].encode("utf-8")[-TAIL:].decode("utf-8", errors="replace") if cut else result[name]
        tails[f"{name}_tail"] = redaction.redact(text, cut=cut)
        if f"{name}_truncated" in result:
            tails[f"{name}_truncated"] = cut
    return {"source": "captured", "run_id": uuid.uuid4().hex,
            "started_at": started.isoformat(), "finished_at": datetime.now(timezone.utc).isoformat(),
            "command": command, "exit_code": result["returncode"], "outcome": "failed" if idle else outcome,
            **({"tests": tests} if tests else {}),
            **({"error": f"{idle.capitalize()}, so it shows nothing. Fix its filter or path, or run a check of this behavior."}
               if idle else {}),
            **tails, **{key: result[key] for key in ("seconds", "stdout_bytes", "stderr_bytes", "termination_error")
                        if key in result}}


def _replaced(planning: Path, path: Path) -> dict:
    """The receipt that a new capture replaces, or an empty one when it cannot be read: archiving keeps its bytes."""
    try:
        receipt = storage.load_json(path) if _check_managed_path(planning, path) else None
    except (OSError, ValueError):
        receipt = None
    return receipt if isinstance(receipt, dict) else {}


def _fewer_tests(result: dict, replaced: dict) -> str | None:
    """A note when a check ran fewer tests than its previous capture, as deleted or skipped ones leave it."""
    if not result.get("tests") or not replaced.get("tests") or replaced.get("command") != result["command"]:
        return None
    now, before = run_counts.executed(result["tests"]), run_counts.executed(replaced["tests"])
    return None if now >= before else (f"This check ran {output.plural(now, 'test')}; its previous capture ran "
                                       f"{before}. Name the tests that are gone or skipped, and why.")


def _capture_summary(result: dict) -> dict:
    return {key: result[key] for key in (
        "seconds", "exit_code", "tests", "stdout_tail", "stderr_tail",
        "stdout_bytes", "stderr_bytes", "stdout_truncated", "stderr_truncated",
    ) if key in result}


def implement_verify(args) -> int:
    planning = storage.resolve_path(args.planning_dir)
    from ..implement import direct, state_first

    journey = getattr(args, "journey", None)
    if direct.active(planning):
        return direct.redirect(planning)
    if state_first.active(planning):
        if journey is not None:
            return output.print_json({"success": False, "error": "Named acceptance journeys require a section contract."}, 1)
        return state_first.finish(args, planning)
    target = mutable_inputs.target_directory(planning, getattr(args, "target_dir", None))
    command = args.command_argv[1:] if args.command_argv[:1] == ["--"] else args.command_argv
    try:
        if command and args.command_argv[:1] != ["--"]:
            raise ValueError("Separate the explicit verification command with --.")
        if not 0 < args.timeout <= 86400:
            raise ValueError("Verification timeout must be positive and at most 86400 seconds.")
        if bool(command) == bool(args.source):
            raise ValueError("Provide an explicit command after --, or --source attestation|inspection with --outcome and --evidence.")
        if command and (args.outcome or args.evidence):
            raise ValueError("Captured execution determines its own outcome; omit --outcome and --evidence.")
        if journey is not None and (not args.section or args.integration or args.stage or not command):
            raise ValueError("A journey needs one section and an explicit check command.")
        if getattr(args, "stage", None) and (not args.section or args.integration or not command):
            raise ValueError("Compatibility stages require --section and explicit argv; omit --integration and manual evidence.")
        total = getattr(args, "allowance_seconds", None)
        if total is not None and not command:
            raise ValueError("Verification allowance requires an explicit command; omit it for manual evidence.")
        from ..team import team_workflow

        team = team_workflow.guard(planning, target, None if args.integration else args.section)
        if team is not None and not team["success"]:
            return output.print_json({**team, "team": team}, 1)
        if args.section:
            from .compatibility import require_activation

            require_activation(planning, args.section)
        commit = getattr(args, "before", None)
        if commit is not None:
            from . import before_runs

            if not args.section or args.integration or journey is not None or not command or args.stage == "candidate":
                raise ValueError("--before needs --section and an explicit check, and goes with no option but --stage baseline.")
            result = before_runs.capture(planning, target, args.section, command, stage=args.stage, commit=commit or None,
                                         timeout=args.timeout, allowance_seconds=total)
            return output.print_json({**result, **({"team": team} if team is not None else {})}, 0 if result["success"] else 1)
        if getattr(args, "stage", None):
            from .compatibility import capture

            result = capture(planning, target, args.section, args.stage, command, args.timeout, allowance_seconds=total)
            return output.print_json({**result, **({"team": team} if team is not None else {})},
                                     0 if result["success"] else 1)
        with _verification_lock(planning):
            before = mutable_inputs.verification_snapshot(planning, target, args.section)
            path = receipt_path(planning, args.section)
            receipts = {path: before}
            identity = {}
            if journey is not None:
                from ..project import journeys

                cases = journeys.for_section(planning, args.section)
                if journey not in cases or cases[journey]["argv"] != command:
                    raise ValueError("Journey ID and explicit command must match the section declaration.")
                receipts[journeys.receipt_path(planning, args.section, journey)] = before
                identity = {"journey": journey, "command": command}
            if command and args.section:
                from ..implement import carried

                if carried.finished(planning, args.section, target):  # So its failure would show nothing.
                    identity["finished"] = True
            if args.integration and args.section:
                receipts[receipt_path(planning)] = {**before, "section": None}
            if command and receipt_path(planning) in receipts:
                environment, declared = integration_command(planning)
                if not runs_declared_command(command, declared):
                    raise ValueError(f"Integration verification must run the declared test_command {shlex.join(declared)}, "
                                     f"not {shlex.join(command)}." + (f" {host_shell_inputs(environment)}" if environment else ""))
            allowance = verification_allowance.Allowance(planning, target, total) if command else None
            timeout = allowance.reserve(args.timeout) if allowance else args.timeout
            replaced = _replaced(planning, path)
            with allowance.preparation() if allowance else nullcontext():
                _archive_receipts(planning, receipts)
                for destination, snapshot in receipts.items():
                    storage.write_json(destination, {"version": 1, "source": "captured" if command else args.source,
                                                     "outcome": "pending", "snapshot": snapshot, **identity})
                if command:
                    mutable_inputs.prepared_contract(planning, target)
            if command:
                result = _capture(command, target, timeout)
                try:
                    allowance.settle(result)
                except (OSError, ValueError) as exc:
                    result["error"] = str(exc)
                    if result["outcome"] == "passed":
                        result["outcome"] = "failed"
            else:
                result = {"source": args.source, "outcome": args.outcome,
                          "evidence": markdown.normalize_repeated(args.evidence)}
            result.update(version=1, completed_at=storage.now_iso(), snapshot=before, **identity)
            error, changed = _receipt_status(result, planning, target, args.section)
            if command and result["outcome"] == "failed" and not result.get("error"):
                drift, moved = _drift_error(result, planning, target, args.section)
                if drift:
                    result["error"], changed = drift, moved
            error = result.get("error") or error
            if error and result["outcome"] == "passed":
                result.update(outcome="failed", error=error)
            for destination, snapshot in receipts.items():
                storage.write_json(destination, {**result, "snapshot": snapshot})
            fewer = _fewer_tests(result, replaced)
        return output.print_json({"success": error is None, "receipt_path": str(path), "error": error,
                                  "changed_components": changed,
                                  "integration_receipt_path": str(receipt_path(planning)) if args.integration or not args.section else None,
                                  "source": result["source"], "outcome": result["outcome"],
                                  **(allowance.report() if allowance else {}),
                                  **({"team": team} if team is not None else {}),
                                  **({"warnings": [fewer]} if fewer else {}),
                                  **_capture_summary(result)},
                                 0 if error is None else 1)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return output.print_json({"success": False, **output.error_fields(exc)}, 1)
