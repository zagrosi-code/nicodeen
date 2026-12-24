"""What a step broke: the project's own checks before it and after it, side by side, with the packages that moved in between.

A check that failed before the step says nothing about it, and neither does one that ran with the old packages, so both are told apart.
"""

from __future__ import annotations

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
from . import manager_commands as _managers
from . import package_changes as _changes
from . import package_projects as _projects
from . import version_ranges as _ranges

BROKEN = {"broken", "worse", "fewer tests"}  # What a step may not leave behind.
MOVED = 60


def _place(root: Path) -> Path:
    return Path(_storage.ignored_folder(str(root / _policy.STATE_DIRS[0]), "packages")) / "step.json"


def _run(root: Path, command: str, timeout: float) -> dict[str, Any]:
    """One check, with its outcome, its count of tests and the end of what it printed."""
    ran = _verification.run_check(_child_process.shell(command), root, timeout)
    said = (ran["stdout_tail"].rstrip() + "\n" + ran["stderr_tail"].rstrip()).strip()
    return {"command": command, "outcome": ran["outcome"], "exit": ran["exit_code"], "seconds": ran.get("seconds"), "tests": ran.get("tests"), "said": ran.get("error") or said}


def begin(root: Path, commands: list[str], timeout: float) -> dict[str, Any]:
    """Run the checks as the project stands now and keep what they showed."""
    if not commands:
        found = _evidence.repository_commands(root, _evidence.evidence_files(root))
        raise ValueError("Name the project's own checks, such as --check 'npm test'." + (f" Found here: {', '.join(found[:12])}." if found else ""))
    checks = [_run(root, command, timeout) for command in dict.fromkeys(commands)]
    _storage.write_json(_place(root), {"version": 1, "commit": _provenance.commit_id(root, "HEAD"), "timeout": timeout, "checks": checks})
    passing = [row for row in checks if row["outcome"] == "passed"]
    dirty = (_provenance.git(root, "status", "--porcelain", "--untracked-files=no", check=False) or "").splitlines()
    return {"success": bool(passing), "checks": [_shown(row, "passes" if row in passing else "fails now, before the step") for row in checks],
            "uncommitted": [line[3:] for line in dirty[:20]]}


def _shown(row: dict[str, Any], result: str) -> dict[str, Any]:
    """A check as the report gives it: what it printed only where it failed."""
    kept = {"command": row["command"], "result": result, "seconds": row["seconds"], "tests": row["tests"], "said": row["said"] if row["outcome"] != "passed" else ""}
    return {key: value for key, value in kept.items() if value}


def _weigh(before: dict[str, Any], now: dict[str, Any]) -> tuple[str, str]:
    """One word about a check, and what it rests on."""
    counts = before["tests"], now["tests"]
    if now["outcome"] == "passed":
        if before["outcome"] != "passed":
            return "mended", "it failed before the step"
        ran = [_run_counts.executed(tests) if tests else None for tests in counts]
        if ran[0] is not None and ran[1] is not None and ran[1] < ran[0]:
            return "fewer tests", f"it ran {_wording.plural(ran[1], 'test')}, and {ran[0]} before the step"
        return "passes", ""
    over = " (it did not finish in time)" if now["outcome"] == "timed_out" else ""
    if before["outcome"] == "passed":
        return "broken", f"it passed before the step and fails now{over}"
    if all(counts) and counts[1]["failed"] > counts[0]["failed"]:
        return "worse", f"{_wording.plural(counts[0]['failed'], 'test')} failed before the step, and {counts[1]['failed']} now"
    return "failed before", "it failed before the step too, so it says nothing about the step"


def _disagreeing(project: _projects.Project) -> list[str]:
    """Where a lockfile does not hold what a manifest asks for, as after an edit that was not locked."""
    forced = {(row.ecosystem, row.name) for row in project.wanted if row.kind in _managers.PINS}
    found = []
    for row in project.wanted:
        lock = project.lock_of(row)
        if lock is None or row.local or row.kind == "peerDependencies" or (row.ecosystem, row.name) in forced or row.kind in _managers.PINS:
            continue
        held = project.installed(row)
        if held is None and not row.marker and not row.optional or held and _ranges.allows(row.grammar, row.range, held.version) is False:
            found.append(f"{row.file} asks for {row.name}{' ' * bool(row.range)}{row.range}, and {lock.file} holds {held.version if held else 'none'}")
    return found


def end(root: Path) -> dict[str, Any]:
    """Run the same checks again and compare. What passed then becomes the start of the next step."""
    place = _place(root)
    start = _storage.load_json(place) if place.exists() else {}
    if start.get("version") != 1:
        raise ValueError("No step has begun. Before you change anything, run `packages step begin --check COMMAND`.")
    project = _projects.read(root)
    head = _provenance.commit_id(root, "HEAD")
    for commit in dict.fromkeys((head, start["commit"])):  # A step that was committed already is compared with the commit it began at.
        questions, gaps = _changes.compare(project, _projects.read(root, commit)) if commit else ([], ["without a commit there is nothing to compare the packages with"])
        if questions:
            break
    locked = {row[:2] for row in questions if row.version and not row.local}
    old, seen = _copies.behind(project, locked)
    report: dict[str, Any] = {"success": False, "disagree": _disagreeing(project), "not_installed": old,
                              "moved": [{"package": f"{row.ecosystem}:{row.name}", "from": list(row.before), "to": row.version or row.range} for row in questions[:MOVED]],
                              "moved_more": max(0, len(questions) - MOVED), "gaps": gaps}
    if old or report["disagree"]:
        return {**report, "checks": []}  # The checks would run with other packages than the lockfile names.
    if locked and not seen:
        report["gaps"].append("no node_modules or virtual environment holds these packages here, so it is not known which versions the checks ran with")
    checks = [_run(root, row["command"], start["timeout"]) for row in start["checks"]]
    pairs = [(*_weigh(before, now), now) for before, now in zip(start["checks"], checks, strict=True)]
    report["checks"] = [{**_shown(now, word), **({"why": why} if why else {})} for word, why, now in pairs]
    report["success"] = not any(word in BROKEN for word, _, _ in pairs) and any(word in ("passes", "mended") for word, _, _ in pairs)
    if report["success"]:
        _storage.write_json(place, {**start, "commit": head, "checks": checks})
    return report
