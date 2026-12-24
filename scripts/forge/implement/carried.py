"""Sections that another checkout of a plan recorded, so that the ones that build on them can be built here.

Each is proven here, with a failing and a passing run of its own, before Finish.
"""

from __future__ import annotations

from contextlib import suppress
from pathlib import Path
import shlex
import subprocess
from typing import Any, NamedTuple

from ..checks import compatibility, mutable_inputs, red_runs, verification
from ..core import recognize_tests, storage
from . import state


def came(planning_dir: Path, section: str, record: dict[str, Any], target_dir: Path) -> mutable_inputs.Moved | None:
    """How a completion record came with its plan and this target, if it holds as it was made there and its code came
    along."""
    return _held(planning_dir, section, record, target_dir) if _code_came(planning_dir, record, target_dir) else None


def _held(planning_dir: Path, section: str, record: dict[str, Any], target_dir: Path) -> mutable_inputs.Moved | None:
    moved = mutable_inputs.recorded_move(planning_dir, record)
    if moved is None or moved.target is None or storage.real_path(moved.target) != storage.real_path(target_dir):
        return None
    findings = state.completion_evidence_findings(planning_dir, section, record, target_dir=target_dir, moved=moved)
    return None if findings else moved


def without_code(planning_dir: Path, section: str, target_dir: Path) -> str | None:
    """Where a section was recorded whose record came along without its change, as with an empty submodule."""
    record = state.load_implementation_state(planning_dir).get("completed_sections", {}).get(section)
    if not isinstance(record, dict) or _code_came(planning_dir, record, target_dir):
        return None
    moved = _held(planning_dir, section, record, target_dir)
    return moved and mutable_inputs.made_in(planning_dir, record, moved)


def changed_source(record: dict[str, Any]) -> list[str]:
    """The files a completion record hashed, without its tests: those recorded as such or named like some. A section with
    nothing else changed only them."""
    names, tests = mutable_inputs.hashed_code(record), record.get("test_files") or []
    return [name for name in names if name not in tests and not recognize_tests.is_test_path(name)] or list(names)


def _code_came(planning_dir: Path, record: dict[str, Any], target_dir: Path) -> bool:
    """Whether what a section changed came along. Otherwise, as with a plan merged ahead of its code, nothing could build on
    it. It did if its files are as it or a record made since has them, or if one is neither as it was when the plan started nor
    as an earlier record has it. One that is missing may have moved, so those of later records count too, or a commit since
    then may have had it. Where Git does not tell what changed, one that is here is enough, or none if the section only
    removed files."""
    code, names, (earlier, since) = mutable_inputs.hashed_code(record), changed_source(record), _others(planning_dir, record)
    there = [name for name in names if code[name]]
    files = [name for name in there if not str(code[name]).startswith("directory:")] or there  # A folder tells less.
    files += [name for name in names if not code[name]]
    now = mutable_inputs.code_observations(target_dir, files)
    if _known(now, [code, *since]):
        return True
    if missing := [name for name in files if code[name] and now[name] is None and not _known({name: None}, earlier)]:
        later = {name for other in since for name, value in other.items() if red_runs.DIGEST.fullmatch(str(value))}
        now.update(mutable_inputs.code_observations(target_dir, later.difference(files)))
    start = state.load_implementation_config(planning_dir).get("base_commit")

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return storage.git(["--literal-pathspecs", *args], target_dir)

    changed = git("diff", "--name-only", "--no-renames", "--relative", "-z", str(start), "--", *now)
    if missing and git("log", "-1", "--format=%H", "HEAD" if changed.returncode else f"{start}..HEAD", "--", *missing).stdout:
        return True
    if changed.returncode:
        return any(now.values()) or not there
    names = map(Path, filter(None, (changed.stdout + git("ls-files", "--others", "-z", "--", *now).stdout).split("\0")))
    touched = {path for name in names for path in (name, *name.parents)}
    return any(Path(name) in touched and not _known({name: value}, earlier) for name, value in now.items())


def _known(files: dict[str, str | None], records: list[dict[str, str | None]]) -> bool:
    """Whether each of these files is as one of the records has it."""
    return all(any(code.get(name, "") == value for code in records) for name, value in files.items())


def made(record: dict[str, Any]) -> tuple[str, str]:
    """When a record was made, which is kept to the second, and when its run ended, which is finer."""
    result = record.get("verification_result")
    return str(record.get("completed_at") or ""), str((result if isinstance(result, dict) else {}).get("finished_at") or "")


def _others(planning_dir: Path, record: dict[str, Any]) -> tuple[list[dict[str, str | None]], list[dict[str, str | None]]]:
    """What each other record hashed: those made before one, and those made since."""
    entries = [entry for entry in state.load_implementation_state(planning_dir).get("completed_sections", {}).values()
               if isinstance(entry, dict) and entry != record]
    return ([mutable_inputs.hashed_code(entry) for entry in entries if made(entry) < made(record)],
            [mutable_inputs.hashed_code(entry) for entry in entries if made(entry) >= made(record)])


def ran_here(planning_dir: Path, section: str | None = None, target_dir: Path | None = None) -> bool | None:
    """Whether the current receipt of a section, or of the integration run, was captured in this folder for its target, or
    None without one that can be read."""
    with suppress(OSError, ValueError):
        receipt = red_runs.load_receipt(planning_dir, verification.receipt_path(planning_dir, section))
        if receipt is not None:
            return red_runs.captured_here(planning_dir, mutable_inputs.target_directory(planning_dir, target_dir), receipt)
    return None


def finished(planning_dir: Path, section: str, target_dir: Path) -> bool:
    """Whether what a section carried here changed is in place, tests aside: as committed or as it or a record since has it."""
    found = proof(planning_dir, section, target_dir)
    names = [] if found is None else changed_source(found.record)
    if not names or found is None:
        return False
    if _known(mutable_inputs.code_observations(target_dir, names),
              [mutable_inputs.hashed_code(found.record), *_others(planning_dir, found.record)[1]]):
        return True
    status = storage.git(["--literal-pathspecs", "status", "--porcelain", "--", *names], target_dir)
    return status.returncode == 0 and not status.stdout


BASELINE = "the baseline of its pair"


class Proof(NamedTuple):
    """A section to prove here: its record from another checkout, how that came and from where, whether it keeps a
    compatibility pair, what is still to be captured on its source as it was before the change, and its check as it runs
    here, unless its evidence was given by hand."""
    record: dict[str, Any]
    moved: mutable_inputs.Moved
    place: str
    paired: bool
    before: list[str]
    check: list[str] | None


def _led(argv: list[str], moved: mutable_inputs.Moved, record: dict[str, Any]) -> list[str]:
    from ..checks import moved_commands

    return moved_commands.led(argv, moved, record["input_snapshot"]["target_dir"])


def proof(planning_dir: Path, section: str, target_dir: Path) -> Proof | None:
    """What a section carried from another checkout needs here, or None for any other."""
    record = state.load_implementation_state(planning_dir).get("completed_sections", {}).get(section)
    if (not isinstance(record, dict) or state.unproven_sections(planning_dir, [section])  # It waits for the user.
            or not state.completion_evidence_findings(planning_dir, section, record, target_dir=target_dir)
            or (moved := came(planning_dir, section, record, target_dir)) is None):
        return None
    evidence, waiver, before = record.get("compatibility"), record.get("red_waiver"), []
    paired = isinstance(evidence, dict) and evidence.get("mode") != "not_required"
    if paired and not compatibility.has_baseline(planning_dir, section):
        before.append(BASELINE)
    argv = (record.get("red_run") or record["verification_result"]).get("command")
    check = argv and _led(argv, moved, record)
    if waiver is None or waiver.get("coverage") == "baseline":
        ran = red_runs.before_change(planning_dir, target_dir, section, failing=waiver is None)
        if ran is None:
            before.append("its check")
        check = ran or check
    return Proof(record, moved, mutable_inputs.made_in(planning_dir, record, moved), paired, before, check)


def commands(planning_dir: Path, target_dir: Path, section: str, found: Proof,
             given: dict[str, list[str]]) -> dict[str, list[str]]:
    """The commands of a section to prove, from those `given` for any section: its recorded checks fill them."""
    from .actions import verify_command
    from ..core.command_args import command

    filled = dict(given)
    if not mutable_inputs.set_up_here(planning_dir):
        filled["activate"] = command("implement-setup", "--sections-dir", str(planning_dir / "sections"), "--target-dir",
                                     str(target_dir), "--section", section)
    if found.check:
        filled["verify_section"] = verify_command(planning_dir, target_dir, section, "--", *found.check)
    if "its check" in found.before:
        filled["verify_before"] = verify_command(planning_dir, target_dir, section, "--before", "--",
                                                 *(found.check or ["<command>", "<argument>"]))
    if BASELINE in found.before and "activate" not in filled:
        argv = _led(found.record["compatibility"]["baseline"]["command"], found.moved, found.record)
        original = compatibility.is_original(planning_dir, target_dir, section)
        for stage, options in (("baseline", [] if original else ["--before"]), ("candidate", [])):
            filled[f"verify_{stage}"] = verify_command(planning_dir, target_dir, section, "--stage", stage, *options, "--", *argv)
    return filled


def next_action(planning_dir: Path, target_dir: Path, section: str, found: Proof, check_fresh: bool = True) -> str:
    """What proving a section takes next: the runs on its source as it was, then the same checks on its change, a review
    and its record."""
    from .resume import start_action

    record, waiver = found.record, found.record.get("red_waiver")
    lead = _lead(planning_dir, section, found)
    stage = compatibility.status(planning_dir, target_dir, section)["stage"] if found.paired else None
    if stage == "activate" or not mutable_inputs.set_up_here(planning_dir):
        return (f"{lead}set the plan up in this checkout with implement-setup --section {section}"
                + (", which anchors its compatibility pair here" if found.paired else ""))
    if (not found.before and not waiver and stage in (None, "complete")
            and red_runs.green_pairing(planning_dir, section, target_dir, check_fresh)):
        return start_action(planning_dir, section, target_dir, check_fresh)
    source = record["verification_result"].get("source")
    after = [*(["capture --stage candidate with the same command"] if stage not in (None, "complete") else []),
             *(["capture each acceptance journey"] if record.get("journeys") else []),
             f"repeat its evidence by {source}" if source in red_runs.MANUAL_SOURCES else "capture its check passing",
             "review it", "record it" + (f" with --red-waiver {waiver['kind']} {shlex.quote(waiver['reason'])}" if waiver else "")]
    then = f"{', '.join(after[:-1])} and {after[-1]}"
    if not found.before:
        return f"{lead}{then}{_newer_checks(target_dir, section, found)}"
    earlier = found.before
    if BASELINE in earlier and compatibility.is_original(planning_dir, target_dir, section):
        lead, earlier = f"{lead}capture {BASELINE} with --stage baseline, then ", [item for item in earlier if item != BASELINE]
    copies = (f"capture {' and '.join(earlier)} with --before, which runs it in copies of this checkout, with the source from "
              "before the change and as it is, so allow twice its time; then ") if earlier else ""
    return f"{lead}{copies}{then}{_newer_checks(target_dir, section, found)}"


def _lead(planning_dir: Path, section: str, found: Proof) -> str:
    """Why a section has to be proven here, or that it need not be where the whole plan was finished elsewhere."""
    from . import actions
    from ..project import unit_evidence

    with suppress(OSError, ValueError):
        if actions.whole_change_review(planning_dir)["state"] == "done" and unit_evidence.planned_unit(planning_dir).state == "done":
            return (f"this plan was finished in {found.place}, so nothing is left to do; to finish it here too, as attest-build "
                    f"needs, prove {section} here: ")
    return (f"{section} was recorded in {found.place}, which lets later sections build on it, but only runs made here count at "
            "Finish, so prove it here, once what its check needs is installed: ")


def _newer_checks(target_dir: Path, section: str, found: Proof) -> str:
    """What to do where the check files of a pair changed since it was recorded and may not fit its original source: put
    them back as they were then and, once they are, restore them in the end."""
    if not found.paired:
        return ""
    recorded = found.record["compatibility"]["baseline"]["checks"]
    now, _ = mutable_inputs.regular_tree_observations(target_dir, recorded, allow_missing=True)
    if (changed := [name for name, value in recorded.items() if now[name] != value]) and BASELINE in found.before:
        return (f". {', '.join(changed)} changed since: if the baseline fails with that, save any edits of your own there, put it "
                f"back as {section} was recorded with, and restore it once the section is recorded here")
    older = [name for name in recorded if name not in changed and _older(target_dir, name)]
    return f", then restore {', '.join(older)}, which is as it was then" if older else ""


def _older(target_dir: Path, name: str) -> bool:
    """Whether a file is as an earlier commit had it, unlike the last one."""
    if not storage.git(["--literal-pathspecs", "status", "--porcelain", "--", name], target_dir).stdout:
        return False
    blob = storage.git(["hash-object", "--", name], target_dir)
    return blob.returncode == 0 and bool(storage.git(["--literal-pathspecs", "log", "-1", "--format=%H",
                                                      f"--find-object={blob.stdout.strip()}", "--", name], target_dir).stdout)
