"""Give two versions of the same change to fresh editors, and their patches without names to a person who judges them."""
import argparse
from collections import Counter
from difflib import unified_diff
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from secrets import SystemRandom
import sys
import time

from coding_trial_process import runtime

change_snapshot, provenance = runtime("forge/changes/change_snapshot.py"), runtime("forge/changes/provenance.py")
workflow_checks = runtime("forge/checks/workflow_checks.py")
recognize_tests, storage, wording = (runtime(f"forge/core/{name}.py") for name in ("recognize_tests", "storage", "wording"))
FROZEN = {"digest", "root", "original", "inputs"}  # What the record holds of each candidate.
NONTRIVIAL = 24  # Characters of a line whose repetition counts.


def _run(root, snapshot, argv, timeout):
    """How a check ended: with 0 for a pass, or with 1 and what it said for a failure."""
    row = workflow_checks.in_copy(root, snapshot, argv, timeout)
    if row["exit"] != 1 and "why" in row:
        raise ValueError(f"The check must end with 0 for a pass or 1 for a failure. {row['why']}: {row['output'][-300:]}")
    return row


def _lines(snapshot, path, changed):
    """A file's lines with their ends. Only a changed file has to be text that a patch can show."""
    try:
        return snapshot.files.get(path, b"").decode("utf-8", "strict" if changed else "replace").splitlines(keepends=True)
    except UnicodeDecodeError as exc:
        raise ValueError(f"Inspect the change to {path} separately. It is not UTF-8.") from exc


def _measure(before, after):
    """The patch, and how much of it there is. Raises for a change that no patch without names can show."""
    patch, files, edits = [], 0, 0
    previous, current = Counter(), Counter()
    changed = before.differing(after)
    for path in sorted({*before.files, *after.files, *changed}):
        if path in changed and any(b"\0" in (snapshot.content(path) or b"") for snapshot in (before, after)):
            raise ValueError(f"Inspect the binary change to {path} separately.")
        old, new = (_lines(snapshot, path, path in changed) for snapshot in (before, after))
        if not recognize_tests.is_test_path(path):
            for counts, lines in ((previous, old), (current, new)):
                counts.update(line.strip() for line in lines if len(line.strip()) >= NONTRIVIAL)
        if path in changed:
            if recognize_tests.is_test_path(path) and path in before.files:
                raise ValueError(f"Keep original tests intact. Add a new test file instead of changing {path}.")
            if [line.splitlines() for line in old] == [line.splitlines() for line in new] or (path in before.executable) != (path in after.executable):
                raise ValueError(f"The blind patch cannot represent this change to {path}. Inspect it separately.")
            files += 1
            source = f"a/{path}" if path in before.files else "/dev/null"
            target = f"b/{path}" if path in after.files else "/dev/null"
            for place, line in enumerate(unified_diff(old, new, source, target)):
                edits += place > 1 and line.startswith(("+", "-"))  # The first two lines name the file.
                patch.append(line.removesuffix("\n"))
                if not line.endswith("\n"):
                    patch.append(r"\ No newline at end of file")
    repeated = sum(max(0, n - max(previous[key], 1)) for key, n in current.items())
    return "\n".join(patch), {"files": files, "edited_lines": edits, "added_duplicate_lines": repeated}


def _signature(root, argv):
    inside = [part for part in argv[1:] if not os.path.isabs(part) and os.path.lexists(root / part)]
    if inside or not any(map(os.path.isabs, argv)) or not (found := workflow_checks.inputs(root, argv)):  # An editor could change such a check.
        raise ValueError("Use a program that is installed outside the project, and name the check's own files by absolute path.")
    return found


def _freeze(root, args, rows, folder):
    name = args.candidate or ""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", name) or name.casefold() in ("blind", *map(str.casefold, rows)):
        raise ValueError("Name each author with a short ID of its own in letters and digits, other than blind.")
    if len(rows) >= 2 or not args.command:
        raise ValueError("Freeze two different candidates with the same original check.")
    argv = list(workflow_checks.command(json.loads(args.command)))
    inputs = _signature(root, argv)
    if any(row["original"] != argv or row["inputs"] != inputs or row["root"] == str(root) for row in rows.values()):
        raise ValueError("Use different worktrees and an identical original check.")
    snapshot = change_snapshot.read(root)
    if (row := _run(root, snapshot, argv, args.timeout))["exit"]:
        raise ValueError(f"The original check must pass before a candidate is frozen. It said: {row['output'][-300:]}")
    snapshot.materialize(folder / name)
    rows[name] = {"digest": snapshot.digest(), "root": str(root), "original": argv, "inputs": inputs}
    return {"frozen": len(rows), "digest": snapshot.digest()}


def _before(folder, name, row):
    snapshot = change_snapshot.Snapshot("frozen")
    base = folder / name
    if base.resolve() != base:
        raise ValueError("The frozen directory cannot be a link.")
    for file in base.rglob("*"):
        path = file.relative_to(base).as_posix()
        if file.is_symlink():
            snapshot.links[path] = os.readlink(file).replace(os.sep, "/")
        elif file.is_file():
            snapshot.files[path] = file.read_bytes()
            if file.stat().st_mode & 0o100:
                snapshot.executable.add(path)
    if snapshot.digest() != row["digest"]:
        raise ValueError("Frozen source changed.")
    return snapshot


def _edit(root, folder, args, state, rows, now):
    row = rows.get(args.candidate)
    if not row or row["root"] != str(root):
        raise ValueError("Use the original candidate worktree.")
    if _signature(root, row["original"]) != row["inputs"]:
        raise ValueError("The original check changed. Start a new trial.")
    before = _before(folder, args.candidate, row)
    current = change_snapshot.read(root)
    if current.gaps:
        raise ValueError("Cannot score an incomplete checkout.")
    if args.stage == "reveal":
        if not args.command or not args.task or not args.agent or args.agent in rows:
            raise ValueError("Supply a fresh editor ID, task and follow-up check.")
        if any(item.get("editor") == args.agent for item in rows.values()):
            raise ValueError("Give each copy to a different fresh editor.")
        surprise = {"task": args.task, "check": list(workflow_checks.command(json.loads(args.command)))}
        surprise["inputs"] = _signature(root, surprise["check"])
        if state.setdefault("surprise", surprise) != surprise or current.digest() != row["digest"] or "start" in row:
            raise ValueError("Reveal the same task once per unmodified candidate.")
        if not _run(root, before, surprise["check"], args.timeout)["exit"]:
            raise ValueError("The new behavior must be absent before revealing the task.")
        row.update(editor=args.agent, start=time.time())
        return {"task": args.task, "editor": args.agent}
    if "start" not in row or "result" in row:
        raise ValueError("Measure each revealed task once.")
    duration = now - row["start"]
    if duration < 0:
        raise ValueError("Clock moved backwards during the trial.")
    if current.digest() == row["digest"]:
        raise ValueError("Measure only after the editor makes a change.")
    surprise = state["surprise"]
    if _signature(root, surprise["check"]) != surprise["inputs"]:
        raise ValueError("The follow-up check changed. Start a new trial.")
    if _run(root, before, row["original"], args.timeout)["exit"] or not _run(root, before, surprise["check"], args.timeout)["exit"]:
        raise ValueError("The checks no longer reproduce the frozen results.")
    diff, metrics = _measure(before, current)
    regressions = _run(root, current, row["original"], args.timeout)["exit"]
    passed = not _run(root, current, surprise["check"], args.timeout)["exit"]
    row["result"] = dict(metrics, seconds=round(duration, 2), regressions=regressions, followup_passed=passed)
    row["diff"] = sha256(diff.encode()).hexdigest()
    storage.write_bytes(folder / f"{args.candidate}.diff", diff.encode())
    return {**row["result"], "success": passed and not regressions}


def _score(folder, args, state, rows):
    if any("result" not in row for row in rows.values()):
        raise ValueError("Measure both candidates first.")
    if args.stage == "compare" and "arms" not in state:
        state["arms"] = dict(zip("AB", SystemRandom().sample(list(rows), 2)))
    if "arms" not in state:
        raise ValueError("Compare the two anonymous patches first.")
    arms = state["arms"]
    blind = folder / "blind"
    if blind.is_symlink():
        raise ValueError("The blind folder cannot be a link.")
    blind.mkdir(exist_ok=True)
    for label, name in arms.items():
        path = blind / f"{label}.diff"
        data = (folder / f"{name}.diff").read_bytes() if args.stage == "compare" else path.read_bytes()
        if sha256(data).hexdigest() != rows[name]["diff"]:
            raise ValueError("Patch changed after scoring.")
        if args.stage == "compare":
            storage.write_bytes(path, data)
    if args.stage == "compare":
        return {"arms": {key: rows[name]["result"] for key, name in arms.items()}}
    if "preference" in state or not args.preference:
        raise ValueError("Supply a human preference once. An existing vote is already final.")
    state["preference"] = args.preference
    return {"preferred": arms.get(args.preference, "tie"), "mapping": arms}


def trial(root, args):
    now = time.time()  # The editor's time ends here, not once the other candidate's check has left the record.
    folder = storage.resolve_path(args.trial_dir)
    if storage.holds(root, folder) or storage.holds(folder, root):
        raise ValueError("Use an external trial folder.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "trial.json"
    with storage.file_lock(path):
        state = json.loads(storage.read_no_follow(str(path), 1 << 20)) if os.path.lexists(path) else {"rows": {}}
        rows = state.get("rows") if isinstance(state, dict) else None
        if not isinstance(rows, dict) or not all(isinstance(row, dict) and FROZEN <= row.keys() for row in rows.values()):
            raise ValueError(f"{path} is no record of a trial. Start in an empty folder.")
        if args.stage == "freeze":
            result = _freeze(root, args, rows, folder)
        elif len(rows) != 2:
            raise ValueError("Freeze two candidates before revealing the follow-up.")
        elif args.stage in ("reveal", "measure"):
            result = _edit(root, folder, args, state, rows, now)
        else:
            result = _score(folder, args, state, rows)
        storage.write_json(path, state)
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog="See examples/evals/followup-trials.md for the steps.")
    parser.add_argument("stage", choices=("freeze", "reveal", "measure", "compare", "judge"))
    parser.add_argument("--target-dir", type=Path, default=Path(), help="The candidate's worktree.")
    parser.add_argument("--trial-dir", required=True, help="One private folder outside both worktrees, the same for every stage.")
    parser.add_argument("--candidate", help="The author's ID.")
    parser.add_argument("--agent", help="The ID of a fresh editor.")
    parser.add_argument("--task", help="What the editor is to change.")
    parser.add_argument("--command", help="The check of this stage, a JSON array.")
    parser.add_argument("--preference", choices=("A", "B", "tie"))
    parser.add_argument("--timeout", type=float, default=300, help="Seconds for each check (default 300).")
    args = parser.parse_args(argv)
    try:
        report = {"success": True, **trial(provenance.repo_root(args.target_dir), args)}
    except (OSError, ValueError, RecursionError) as exc:
        report = {"success": False, "error": str(exc)}
    print(json.dumps(wording.shown(report), indent=2))
    return 0 if report["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
