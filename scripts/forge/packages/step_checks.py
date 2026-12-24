"""What a step broke: the project's own checks before it and after it, side by side, with the packages that moved in between.

A check that failed before the step says nothing about it, and neither does one that ran with the old packages, so both are told apart.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from ..changes import provenance as _provenance
from ..checks import run_counts as _run_counts
from ..checks import verification as _verification
from ..core import child_process as _child_process
from ..core import policy as _policy
from ..core import storage as _storage
from ..core import wording as _wording
from ..plan import evidence as _evidence
from . import installed_copies as _copies
from . import package_changes as _changes
from . import package_projects as _projects
from . import package_rows as _rows
from . import version_ranges as _ranges

BROKEN = {"broken", "worse", "fewer tests", "fails otherwise"}  # What a step may not leave behind.
KEPT = {"version", "commit", "begun", "packages", "timeout", "checks"}  # What the record of a step holds.
MOST = 60  # Rows of a list in the report, which says how many more there are.
# What differs from one run of a check to the next, although it says the same: how long it took, when it ran, and where its scratch files lay.
PASSING = re.compile(r"\S*(?:/tmp/|/var/folders/|\\Temp\\)\S*|0x[0-9a-f]+|\d{4}-\d\d-\d\d(?:[T ][\d:.,]+Z?)?|\b\d{1,2}:\d\d(?::\d\d)?(?:[.,]\d+)?(?: ?[AP]M)?|"
                     r"\b\d+(?:\.\d+)?\s?(?:ms|µs|ns|s|m|h|secs?|seconds?|mins?|minutes?)\b", re.IGNORECASE)


def _place(root: Path) -> Path:
    return Path(_storage.ignored_folder(str(root / _policy.STATE_DIRS[0]), "packages")) / "step.json"


def _saved(root: Path) -> tuple[Path, dict[str, Any]]:
    """The folder in which a step began, this one or the nearest above it in the same repository, and what it kept there."""
    for folder in (root, *root.parents):
        place = folder / _policy.STATE_DIRS[0] / "packages" / "step.json"
        if _storage.has_record(place):
            record = _storage.load_json(place)
            return folder, record if isinstance(record, dict) and record.get("version") == 1 and record.keys() >= KEPT else {}
        if os.path.lexists(folder / ".git") or _provenance.commit_id(root, "HEAD") is None:
            break
    return root, {}


def _run(root: Path, command: str, timeout: float) -> dict[str, Any]:
    """One check, with its outcome, its count of tests and the end of what it printed."""
    ran = _verification.run_check(_child_process.shell(command), root, timeout)
    said = (ran["stdout_tail"].rstrip() + "\n" + ran["stderr_tail"].rstrip()).strip()
    return {"command": command, "outcome": ran["outcome"], "exit": ran["exit_code"], "seconds": ran.get("seconds"), "tests": ran.get("tests"), "said": ran.get("error") or said}


def _packages(project: _projects.Project) -> str:
    """A sign of everything that a project asks for and holds, by which a second look tells whether anything moved."""
    rows = sorted([*{(row.file, row.kind, row.name, row.range, row.mark) for row in project.wanted}, *{(row.file, row.name, row.version, row.origin, row.mark) for row in project.held}])
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def _since(project: _projects.Project, commits: list[str | None]) -> tuple[_changes.Change, _projects.Project | None]:
    """What moved since the first of these commits that differs from now, and the project as that commit has it."""
    change, before = _changes.Change([], ["without a commit there is nothing to compare the packages with"], []), None
    for commit in dict.fromkeys(filter(None, commits)):
        before = _projects.read(project.root, commit, near=project.near, now=project)
        change = _changes.compare(project, before)
        if change.questions:
            break
    return change, before


def _listed(change: _changes.Change) -> dict[str, Any]:
    rows = [{"package": f"{row.ecosystem}:{row.name}", "from": list(row.before), "to": row.version or row.range or row.local} for row in change.questions]
    return {"moved": rows[:MOST], "moved_more": max(0, len(rows) - MOST)}


def _day(at: str) -> str:
    return f"{at[:16].replace('T', ' ')} UTC"


def begin(root: Path, commands: list[str], timeout: float) -> dict[str, Any]:
    """Run the checks as the project stands now and keep what they showed."""
    if not commands:
        found = _evidence.repository_commands(root, _evidence.evidence_files(root))
        raise ValueError("Name the project's own checks, such as --check 'npm test'." + (f" Found here: {', '.join(found[:12])}." if found else ""))
    project, head = _projects.whole(root), _provenance.commit_id(root, "HEAD")
    folder, last = _saved(root)
    change, _ = _since(project, [head])
    showing = any(row["outcome"] == "passed" for row in last.get("checks", ()))  # Else that step never got off the ground.
    if showing and last["commit"] == head and last["packages"] != _packages(project):
        raise ValueError(f"The step that began in {folder} at {_day(last['begun'])} is not done, and packages have moved since. To begin again would count what it broke as broken before. "
                         f"Run `packages step end`, or put the manifest and the lockfile back. To forget that step, delete {folder / _policy.STATE_DIRS[0] / 'packages' / 'step.json'}.")
    dirty = [line[3:] for line in (_provenance.git(root, "status", "--porcelain", "--untracked-files=no", check=False) or "").splitlines()]  # The checks may write files too.
    report: dict[str, Any] = {"success": False, **(_listed(change) if change.questions else {}), "uncommitted": dirty[:MOST], "uncommitted_more": max(0, len(dirty) - MOST)}
    old, _ = _copies.behind(project, _copies.moved(project, None))
    if old:
        return {**report, "not_installed": old, "checks": []}
    checks = [_run(root, command, timeout) for command in dict.fromkeys(commands)]
    _storage.write_json(_place(root), {"version": 1, "commit": head, "begun": _storage.now_iso(), "packages": _packages(project), "timeout": timeout, "checks": checks})
    passing = [row for row in checks if row["outcome"] == "passed"]
    return {**report, "success": bool(passing), "checks": [_shown(row, "passes" if row in passing else "fails now, before the step") for row in checks]}


def _shown(row: dict[str, Any], result: str) -> dict[str, Any]:
    """A check as the report gives it: what it printed only where it failed."""
    kept = {"command": row["command"], "result": result, "seconds": row["seconds"], "tests": row["tests"], "said": row["said"] if row["outcome"] != "passed" else ""}
    return {key: value for key, value in kept.items() if value}


def _weigh(before: dict[str, Any], now: dict[str, Any]) -> tuple[str, str]:
    """One word about a check, and what it rests on."""
    passed, counts = [run["outcome"] == "passed" for run in (before, now)], (before["tests"], now["tests"])
    then, today = (_run_counts.executed(tests) if tests else None for tests in counts)
    late = now["outcome"] == "timed_out" and before["outcome"] != "timed_out"
    over = " (it did not finish in time)" if late else ""
    if passed[0] and not passed[1]:
        return "broken", f"it passed before the step and fails now{over}"
    if then and today is not None and today < then:
        return "fewer tests" if passed[1] else "worse", f"it ran {_wording.plural(today, 'test')}, and {then} before the step"
    if passed[1]:
        gone = f"it does not say how many tests it ran, and before the step it ran {then}" if then and today is None else ""
        return ("passes", gone) if passed[0] else ("mended", gone or "it failed before the step")
    if then and today is None or late:
        return "worse", (f"it ran {_wording.plural(then, 'test')} before the step, and now it ends before it can say how many" if then
                         else "it failed before the step, and now it does not even finish in time")
    if all(counts):
        failed = [tests["failed"] for tests in counts]
        if failed[1] > failed[0]:
            return "worse", f"{_wording.plural(failed[0], 'test')} failed before the step, and {failed[1]} now"
    elif PASSING.sub("", before["said"]) != PASSING.sub("", now["said"]):
        return "fails otherwise", "it failed before the step too, but printed something else then"
    return "failed before", "it failed before the step too, so it says nothing about the step"


def _disagreeing(project: _projects.Project) -> list[str]:
    """Where a lockfile does not hold what a manifest asks for, as after an edit that was not locked."""
    forced = {(row.ecosystem, name) for row in project.wanted if row.kind in _rows.PINS for name in (row.alias, row.name)}
    found = []
    for row in project.wanted:
        lock = project.lock_of(row)
        if lock is None or not lock.whole or row.local or row.kind == "peerDependencies" or row.kind in _rows.PINS or (row.ecosystem, row.alias or row.name) in forced:
            continue
        held = project.installed(row)
        if held is None and not row.marker and not row.optional or held and _ranges.allows(row.grammar, row.range, held.version) is False:
            found.append(f"{row.file} asks for {row.name}{' ' * bool(row.range)}{row.range}, and {lock.file} holds {held.version if held else 'none'}")
    return found


def end(root: Path) -> dict[str, Any]:
    """Run the same checks again and compare. What passed then becomes the start of the next step."""
    root, start = _saved(root)
    if not start:
        raise ValueError("No step has begun. Before you change anything, run `packages step begin --check COMMAND`.")
    head = _provenance.commit_id(root, "HEAD")
    if start["commit"] and not (head and _provenance.is_ancestor(root, start["commit"], head)):
        raise ValueError(f"The step that began at {_day(start['begun'])} stands on commit {start['commit'][:12]}, which is not part of this branch. Go back to its branch, or begin a step here.")
    project = _projects.whole(root)
    change, before = _since(project, [head, start["commit"]])  # A step that was committed already is compared with the commit it began at.
    old, seen = _copies.behind(project, _copies.moved(project, before) if before else {})
    report: dict[str, Any] = {"success": False, "began": {"at": _day(start["begun"]), "commit": (start["commit"] or "")[:12], "folder": str(root)}, "disagree": _disagreeing(project),
                              "not_installed": old, **_listed(change), "gaps": [*change.open, *change.gaps]}
    if old or report["disagree"]:
        return {**report, "checks": []}  # The checks would run with other packages than the lockfile names.
    if any(row.version and not row.local for row in change.questions) and not seen:
        report["gaps"].append("no node_modules or virtual environment holds these packages here, so it is not known which versions the checks ran with")
    checks = [_run(root, row["command"], start["timeout"]) for row in start["checks"]]
    pairs = [(*_weigh(before, now), now) for before, now in zip(start["checks"], checks, strict=True)]
    report["checks"] = [{**_shown(now, word), **({"why": why} if why else {})} for word, why, now in pairs]
    report["success"] = not any(word in BROKEN for word, _, _ in pairs) and any(word in ("passes", "mended") for word, _, _ in pairs)
    if report["success"]:
        _storage.write_json(_place(root), {**start, "commit": head, "begun": _storage.now_iso(), "packages": _packages(project), "checks": checks})
    return report
