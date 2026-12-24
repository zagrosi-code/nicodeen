"""A local, paired follow-up experiment. Keep the two implementations and the mapping away from the judge."""
from collections import Counter
from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path
import re
from secrets import SystemRandom
from tempfile import TemporaryDirectory
import time

from ..changes import change_snapshot
from ..checks.workflow_checks import command, command_identity
from ..core import markdown, storage
from ..plan.workflow_cli import local_path


def _run(snapshot, argv, timeout):
    with TemporaryDirectory(prefix="nicodeen-followup-") as parent:
        work = Path(parent) / "copy"
        snapshot.materialize(work)
        result = change_snapshot.probe(work, list(argv), timeout)
        if result["timed_out"] or result["returncode"] not in (0, 1):
            raise ValueError("The check must complete with exit 0 for a pass or 1 for a failed assertion.")
        return result["returncode"]


def _measure(before, after):
    patch, files = [], 0
    previous, current = Counter(), Counter()
    for path in sorted(before.files.keys() | after.files.keys()):
        data = [snapshot.files.get(path, b"") for snapshot in (before, after)]
        if any(b"\0" in content for content in data):
            if data[0] != data[1]:
                raise ValueError(f"Inspect the binary change to {path} separately.")
            continue
        old, new = (content.decode("utf-8").splitlines() for content in data)
        if not markdown.is_test_path(path):
            for counts, lines in ((previous, old), (current, new)):
                counts.update(line.strip() for line in lines if len(line.strip()) >= 24)
        if before.files.get(path) != after.files.get(path) or (path in before.executable) != (path in after.executable):
            if markdown.is_test_path(path) and path in before.files:
                raise ValueError(f"Keep original tests intact. Add a new test file instead of changing {path}.")
            if old == new or (path in before.executable) != (path in after.executable):
                raise ValueError(f"The blind patch cannot represent this change to {path}. Inspect it separately.")
            files += 1
            source = f"a/{path}" if path in before.files else "/dev/null"
            target = f"b/{path}" if path in after.files else "/dev/null"
            lines = [content.decode("utf-8").splitlines(keepends=True) for content in data]
            for line in unified_diff(*lines, source, target):
                patch.append(line.removesuffix("\n"))
                if not line.endswith("\n"):
                    patch.append(r"\ No newline at end of file")
    edits = sum(line.startswith(("+", "-")) and not line.startswith(("--- ", "+++ ")) for line in patch)
    repeated = sum(max(0, n - max(previous[key], 1)) for key, n in current.items())
    return "\n".join(patch), {"files": files, "edited_lines": edits, "added_duplicate_lines": repeated}


def _signature(argv):
    identity = command_identity(argv)
    if not identity:
        raise ValueError("Use a known executable and pass external check files as absolute paths.")
    return identity


def _freeze(root, args, rows, folder):
    if len(rows) >= 2 or args.candidate in rows or not args.trial_command:
        raise ValueError("Freeze two different candidates with the same original check.")
    argv = list(command(json.loads(args.trial_command)))
    inputs = _signature(argv)
    if any(row["original"] != argv or row["inputs"] != inputs or row["root"] == str(root) for row in rows.values()):
        raise ValueError("Use different worktrees and an identical original check.")
    snapshot = change_snapshot.read(root)
    if _run(snapshot, argv, args.timeout):
        raise ValueError("The original check must pass before a candidate is frozen.")
    snapshot.materialize(folder / args.candidate)
    rows[args.candidate] = {"digest": snapshot.digest(), "root": str(root), "original": argv, "inputs": inputs}
    return {"frozen": len(rows), "digest": snapshot.digest()}


def _before(folder, name, row):
    snapshot = change_snapshot.Snapshot("frozen")
    base = folder / name
    if base.resolve() != base:
        raise ValueError("The frozen directory cannot be a link.")
    for file in base.rglob("*"):
        if file.is_symlink():
            raise ValueError("A frozen copy cannot contain links.")
        if file.is_file():
            path = file.relative_to(base).as_posix()
            snapshot.files[path] = file.read_bytes()
            if file.stat().st_mode & 0o100:
                snapshot.executable.add(path)
    if snapshot.digest() != row["digest"]:
        raise ValueError("Frozen source changed.")
    return snapshot


def _edit(root, folder, args, state, rows):
    row = rows.get(args.candidate)
    if not row or row["root"] != str(root):
        raise ValueError("Use the original candidate worktree.")
    if _signature(row["original"]) != row["inputs"]:
        raise ValueError("The original check changed. Start a new trial.")
    before = _before(folder, args.candidate, row)
    current = change_snapshot.read(root)
    if current.gaps:
        raise ValueError("Cannot score an incomplete checkout.")
    if args.stage == "reveal":
        if not args.trial_command or not args.task or not args.agent or args.agent in rows:
            raise ValueError("Supply a fresh editor ID, task and follow-up check.")
        if any(item.get("editor") == args.agent for item in rows.values()):
            raise ValueError("Give each copy to a different fresh editor.")
        surprise = {"task": args.task, "check": list(command(json.loads(args.trial_command)))}
        surprise["inputs"] = _signature(surprise["check"])
        if state.setdefault("surprise", surprise) != surprise or current.digest() != row["digest"] or "start" in row:
            raise ValueError("Reveal the same task once per unmodified candidate.")
        if _run(before, surprise["check"], args.timeout) != 1:
            raise ValueError("The new behavior must be absent before revealing the task.")
        row.update(editor=args.agent, start=time.time())
        return {"task": args.task, "editor": args.agent}
    if "start" not in row or "result" in row:
        raise ValueError("Measure each revealed task once.")
    duration = time.time() - row["start"]
    if duration < 0:
        raise ValueError("Clock moved backwards during the trial.")
    if current.digest() == row["digest"]:
        raise ValueError("Measure only after the editor makes a change.")
    surprise = state["surprise"]
    if _signature(surprise["check"]) != surprise["inputs"]:
        raise ValueError("The follow-up check changed. Start a new trial.")
    if _run(before, row["original"], args.timeout) or not _run(before, surprise["check"], args.timeout):
        raise ValueError("The checks no longer reproduce the frozen results.")
    diff, metrics = _measure(before, current)
    regressions = _run(current, row["original"], args.timeout)
    passed = not _run(current, state["surprise"]["check"], args.timeout)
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
    folder = local_path(args.trial_dir)
    if folder.resolve() != folder or storage.holds(root, folder) or storage.holds(folder, root):
        raise ValueError("Use an external trial folder with no links.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "trial.json"
    if path.resolve() != path:
        raise ValueError("The trial record cannot be a link.")
    with storage.file_lock(path):
        state = storage.load_json(path) if path.exists() else {"rows": {}}
        rows = state["rows"]
        if args.stage == "freeze":
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", args.candidate or "") or args.candidate == "blind":
                raise ValueError("Name the author with a short alphanumeric candidate ID.")
            result = _freeze(root, args, rows, folder)
        elif len(rows) != 2:
            raise ValueError("Freeze two candidates before revealing the follow-up.")
        elif args.stage in ("reveal", "measure"):
            result = _edit(root, folder, args, state, rows)
        else:
            result = _score(folder, args, state, rows)
        storage.write_json(path, state)
        return result
