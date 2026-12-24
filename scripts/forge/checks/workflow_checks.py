"""Run a trusted plan's checks side by side in copies, then its integration command on the project itself."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from hashlib import file_digest, sha256
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import threading
import time

from ..changes import change_snapshot, provenance
from ..core import child_process, output, storage, wording
from ..core.throwaway import ThrowawayFolder
from ..testing import mutation_workspace, project_copy
from . import performance, run_counts

MAX_AGE = 3600  # Seconds for which a pass counts again.
PLAN = {"base", "checks", "environment", "integration", "workloads"}
WORKLOAD = {"argv", "budgets", "files"}
BUDGETS = {*performance.COUNTERS, "slowdown_pct"}
# A full path within a longer word, as in --config=/etc/tool.toml, -I/usr/include or code after -c.
INNER = re.compile(r"(?:(?<![\w.-])|(?<=^-[A-Za-z]))(?:[A-Za-z]:[\\/]|/(?!/))[^\s\"'`;|&()<>:,=]+")


def command(value):
    if not isinstance(value, list) or not value or not all(isinstance(part, str) and part and "\0" not in part for part in value):
        raise ValueError("Each command needs an explicit nonempty argv array.")
    return tuple(value)


def _known(row, keys, what):
    """The object, once each of its keys is one that is read. A misspelt key would leave a check out without a word."""
    if not isinstance(row, dict):
        raise ValueError(f"{what} is a JSON object.")
    if unknown := sorted(row.keys() - keys):
        raise ValueError(f"{what} has no {', '.join(map(repr, unknown))}. It takes {', '.join(sorted(keys))}.")
    return row


def _workload(row):
    row = _known(row, WORKLOAD, "A workload")
    limits = _known(row.get("budgets"), BUDGETS, "A workload's budgets")
    if not limits or not all(map(performance._number, limits.values())):
        raise ValueError("Every workload needs budgets that are finite and not negative.")
    return command(row.get("files")), command(row.get("argv")), limits


def _read(root, args):
    path = storage.resolve_path(args.plan)
    if storage.holds(root, path):
        raise ValueError("Read a trusted check plan outside the project.")
    if not 1 <= args.jobs <= 8 or not math.isfinite(args.timeout) or not 0 < args.timeout <= 86400:
        raise ValueError("Supply 1 to 8 workers and a positive timeout up to one day.")
    plan = _known(json.loads(storage.read_no_follow(str(path), 256 * 1024)), PLAN, "A check plan")
    if not isinstance(plan.get("checks", []), list) or not isinstance(plan.get("workloads", []), list):
        raise ValueError("Provide lists of checks and workloads.")
    for key, meaning in (("base", "a revision"), ("environment", "what the checks need beside the project's files")):
        if key in plan and (not isinstance(plan[key], str) or not plan[key].strip()):
            raise ValueError(f"The plan's {key} names {meaning}, or stays out.")
    if plan.get("workloads") and "base" not in plan:
        raise ValueError("Name the revision that workloads compare with as base, such as main. Once a change is committed, HEAD holds it too.")
    return plan


def _own_tools(root, snapshot):
    """Whether commands can reach programs or packages installed in the project, which no snapshot holds."""
    packages = {Path(), *(folder for name in snapshot.files if name.rpartition("/")[2] == "package.json" for folder in Path(name).parents)}
    return (any((root / folder / "node_modules").is_dir() for folder in packages)
            or any(os.path.isabs(folder) and storage.holds(root, Path(folder)) for folder in os.get_exec_path()))


def inputs(root, argv):
    """The tool and each other file that a command names in full, by content. None where the tool is not found or is the project's own,
    and where a longer word holds the path of a file, whose change nothing here would notice."""
    tool = shutil.which(argv[0])
    named = [Path(part) for part in (tool, *argv[1:]) if part and os.path.isabs(part)]
    if not tool or not os.path.isabs(tool) or not all(map(Path.is_file, named)):
        return None
    here = re.compile(re.escape(str(root)).replace(r"\\", r"[\\/]+"))  # As it is, since it can hold a space.
    if any(here.search(word) or any(map(os.path.lexists, INNER.findall(word))) for word in argv if not os.path.isabs(word)):
        return None
    if any(storage.holds(root, place) for place in (Path(tool).parent, Path(tool).resolve())):  # .venv/bin/python links to a shared one.
        return None
    found = []
    for path in named:
        with path.open("rb") as stream:
            found.append([str(path.resolve()), file_digest(stream, "sha256").hexdigest()])
    return found


def _passed_lately(store):
    """When each check passed, by a hash of all it depends on, for an hour. A record that nobody can read vouches for none."""
    try:
        kept = json.loads(storage.read_no_follow(str(store), 1 << 20))
    except (OSError, ValueError, RecursionError):
        return {}
    now = time.time()
    return {key: at for key, at in kept.items() if type(at) in (float, int) and now - MAX_AGE < at <= now} if isinstance(kept, dict) else {}


def _ended(argv, ran, timeout, folder):
    """How a command ended, and for one that is no pass, why and what it said last."""
    why = run_counts.failure(ran, timeout, folder)
    return {"argv": argv, "exit": ran["returncode"], "seconds": ran["seconds"]} | ({"why": why, "output": run_counts.last_words(ran)} if why else {})


def in_copy(root, snapshot, argv, timeout, stop=None):
    """Run a command on a copy of the snapshot, with the packages that the project has installed."""
    with ThrowawayFolder(prefix="nicodeen-check-") as directory:
        copy = Path(directory) / "project"
        snapshot.materialize(copy)
        mutation_workspace.link_packages(root, copy)
        ran = change_snapshot.probe(copy, project_copy.command_in_copy(list(argv), copy, root), timeout, output_limit=run_counts.LIMIT,
                                    cancel_event=stop, packages=project_copy.editable_installs(root, argv))
        return _ended(argv, ran, timeout, copy)


def _run_checks(root, snapshot, checks, environment, args):
    """Each check's result, from this run or from the last hour, and a note when the passes could not be kept."""
    keys = {}
    if environment and not _own_tools(root, snapshot):
        # Bind inherited inputs without retaining their values or including variables stripped by probe().
        inherited = sorted((name, value) for name, value in os.environ.items() if not name.startswith("GIT_")
                           and not project_copy.SECRET_NAME.search(name) and not project_copy.URL_CREDENTIALS.search(value))
        shared = [str(root), snapshot.digest(), environment, args.timeout, platform.system(), platform.machine(), inherited]
        keys = {argv: sha256(json.dumps([shared, argv, found]).encode()).hexdigest() for argv in checks if (found := inputs(root, argv))}
    common = Path(provenance.git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n"))
    store = common.resolve() / "nicodeen/checks.json"
    lately, stop = _passed_lately(store) if keys else {}, threading.Event()

    def check(argv):
        if keys.get(argv) in lately:
            return {"argv": argv, "exit": 0, "reused": True}
        return in_copy(root, snapshot, argv, args.timeout, stop) | {"reused": False}

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        try:
            rows = list(pool.map(check, checks))
        except BaseException:
            stop.set()  # The pool waits for its threads, and only they can stop what they started.
            raise
    fresh = {keys[row["argv"]]: time.time() for row in rows if row["argv"] in keys and not row["reused"] and "why" not in row}
    if fresh:
        try:
            with storage.file_lock(store):
                storage.write_json(store, _passed_lately(store) | fresh)
        except OSError as exc:
            return rows, f"The passes could not be kept for the next run: {exc}"
    return rows, None


def _measure(root, snapshot, specs, base_ref, timeout):
    """Compare the workloads whose files differ from the base, and say of each other one why it did not run."""
    base = change_snapshot.read(root, base_ref)
    if base.gaps:
        raise ValueError(f"The workloads have no complete base. {base.gaps[0]}")
    changed, rows = change_snapshot.changed(root, base, snapshot), []
    names = {*base.files, *snapshot.files}
    for patterns, argv, limits in specs:
        row = {"argv": argv, "files": patterns}
        nothing = [glob for glob in patterns if not any(fnmatchcase(name, glob) for name in names)]
        if nothing:
            row |= {"status": "error", "why": f"no file of the project matches {', '.join(nothing)}"}
        elif not any(fnmatchcase(name, glob) for name in changed for glob in patterns):
            row |= {"status": "skipped", "why": f"none of its files differs from {base_ref}"}
        else:
            budgets = {"max_" + key: limits.get(key) for key in BUDGETS}
            try:
                row |= performance.compare_snapshots(root, Namespace(timeout=timeout, runs=3, argv=["--", *argv], **budgets), base, snapshot)
            except performance.WorkloadFailed as exc:
                row |= {"status": "error", "why": exc.why, "output": exc.said}
            except (OSError, ValueError, RecursionError) as exc:
                row |= {"status": "error", "why": str(exc)}
        rows.append(row)
    return rows


def _report(root, args):
    plan = _read(root, args)
    integration = command(plan.get("integration"))
    given = [command(row) for row in plan.get("checks", [])]
    checks = list(dict.fromkeys(argv for argv in given if argv != integration))
    specs = [_workload(row) for row in plan.get("workloads", [])]

    rows, workloads, errors, notes = [], [], [], []
    snapshot = None
    try:
        snapshot = change_snapshot.read(root)
        if snapshot.gaps:
            raise ValueError(f"The checks need a complete copy of the project. {snapshot.gaps[0]}")
        rows, note = _run_checks(root, snapshot, checks, plan.get("environment"), args)
        notes += [note] if note else []
        workloads = _measure(root, snapshot, specs, plan["base"], args.timeout) if specs else []
    except (OSError, ValueError, RecursionError) as exc:
        errors.append(str(exc))

    # A valid, trusted plan runs integration once even if the optional work could not finish.
    ran = child_process.execute(project_copy.program_for_copy(list(integration), root, root), root, timeout=args.timeout, output_limit=run_counts.LIMIT)
    final, current = _ended(integration, ran, args.timeout, root), False
    if snapshot and not snapshot.gaps:
        try:
            after = change_snapshot.read(root)
            if meanwhile := sorted(snapshot.differing(after)):
                errors.append(f"These files changed while this ran, so the result is not about the project as it is now: {wording.some(meanwhile)}.")
            errors += after.gaps[:1]
            current = not meanwhile and not after.gaps
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
    passed = (current and not errors and not any("why" in row for row in [*rows, final])
              and all(row["status"] in ("passed", "skipped") for row in workloads))
    return {"success": passed, "current": current, "checks": rows, "duplicates": len(given) - len(checks), "workloads": workloads,
            "integration": final, **({"error": " ".join(errors)} if errors else {}), **({"notes": notes} if notes else {})}


def _text(report):
    if "integration" not in report:
        return [report["error"]]
    lines = ["Every check passed." if report["success"] else "Not everything passed."]
    for name, rows in (("Check", report["checks"]), ("Integration", [report["integration"]])):
        for row in rows:
            how = "passed in the last hour" if row.get("reused") else f"failed, {row['why']}" if "why" in row else f"passed in {row['seconds']:g} s"
            lines.append(f"{name} {how}: {wording.pretty_command(row['argv'])}")
            lines += [f"  {line}" for line in row.get("output", "").splitlines()]
    for row in report["workloads"]:
        lines.append(f"Workload {row['status']}{', ' + row['why'] if 'why' in row else ''}: {wording.pretty_command(row['argv'])}")
        lines += [f"  {line}" for line in (row.get("output", "").splitlines() if "why" in row else performance._text(row)[1:])]
    return lines + ([report["error"]] if "error" in report else []) + report.get("notes", [])


def run(args):
    try:
        root = provenance.repo_root(target := storage.resolve_path(args.target_dir))
        if provenance.git(target, "rev-parse", "--show-prefix").strip():
            raise ValueError(f"Checks run in the project's top folder: give --target-dir {root}, and commands that go into a folder, as npm --prefix does.")
        report = _report(root, args)
    except (OSError, ValueError, RecursionError) as exc:
        report = {"success": False, "error": str(exc)}
    return output.print_json(wording.shown(report), 0 if report["success"] else 1, text=_text)
