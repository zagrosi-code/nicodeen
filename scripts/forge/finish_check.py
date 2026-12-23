"""Hold an agent's last word until the project's own check passes.

A Stop hook runs the user's command, such as `npm test`, when files changed since it last answered. A failure goes back to
the agent, and so does a pass that weakened the tests on the way. Each answer is given once for the same files, so an agent
that stops again without a change gets through, and the user is told what still fails.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from . import child_process as _child_process
from . import integrity as _integrity
from . import output as _output
from . import policy as _policy
from . import run_counts as _run_counts
from . import storage as _storage
from . import undo as _undo

SECONDS = 570  # For all commands together; the installed entry gives the hook 600.
TRIES = 3  # Failures handed back in one turn. Claude Code itself ends a turn after eight.
SHOWN = 3000  # Characters of a failing command's output; hosts cap what a hook may say at 10,000.
DOCS = {".md", ".mdx", ".rst", ".adoc"}  # Not .txt, which also names requirements and fixtures.
WAITING = ("subagent", "teammate", "workflow")  # Work the session waits for; a dev server is a `shell` task.


def run_hook(args: argparse.Namespace, limit: int) -> int:
    """Answer one Stop event. Exit 1 on an error, which hosts report without holding up the stop."""
    if os.name == "posix":  # A host that gives up on the hook then ends the running check too.
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        event = json.loads(sys.stdin.buffer.read(limit).decode("utf-8"))
        answer = respond(event if isinstance(event, dict) else {}, args.target_dir, tuple(args.check))
    except (OSError, ValueError) as exc:
        print(f"{_policy.PRODUCT} check hook: {exc}", file=sys.stderr)
        return 1
    if answer:
        print(json.dumps(answer))
    return 0


def respond(event: dict[str, Any], target: str, commands: tuple[str, ...]) -> dict[str, Any] | None:
    tasks = event.get("background_tasks")
    waiting = any(isinstance(task, dict) and task.get("type") in WAITING for task in (tasks if isinstance(tasks, list) else ()))
    if not commands or event.get("hook_event_name") != "Stop" or waiting:
        return None
    store = _undo.open_store(_checkout(target, event.get("cwd")))
    session = event.get("session_id") if isinstance(event.get("session_id"), str) else None
    return _decide(store, commands, session, again=bool(event.get("stop_hook_active")), forced=session == _policy.SELF_TEST_SESSION)


def _checkout(target: str, cwd: Any) -> Path:
    """The project, or the same folder in the linked worktree the session works in."""
    root = _storage.resolve_path(target)
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return root
    there, here = (_undo._asked(folder, "rev-parse", "--show-toplevel") for folder in (root, cwd))
    if not there or not here or there == here:
        return root
    shared = [os.path.realpath(os.path.join(folder, _undo._asked(folder, "rev-parse", "--git-common-dir") or "")) for folder in (root, cwd)]
    other = Path(here, _undo._asked(root, "rev-parse", "--show-prefix") or "")
    return other if shared[0] == shared[1] and other.is_dir() else root


def _decide(store: _undo.Store, commands: tuple[str, ...], session: str | None, *, again: bool, forced: bool) -> dict[str, Any] | None:
    path = store.folder / f"check-{store.key}.json"
    record = _load(path, commands)
    known, failed = record.get("tree"), record.get("failed")
    now = _present(store)
    if not forced:
        if now == known:
            return None
        if failed and failed["tree"] == now:  # It stopped again and changed nothing: it has said why, or gave up.
            _storage.write_json(path, {**record, "tree": now, "failed": None, "failing": failed["failing"]})
            return {"systemMessage": f"{_policy.PRODUCT}: {failed['note']}"}
        if known and _only_docs(store, known, now):
            _storage.write_json(path, {**record, "tree": now})
            return None
    problem: dict[str, Any] | None = _run(store.root, commands)
    after = _present(store)  # A check may write files of its own, such as snapshots.
    if problem is None:
        weaker = _weaker(store, known, after) if known and not forced else []
        if not weaker:
            passed = _storage.now_iso()
            _storage.write_json(path, {"version": 1, "commands": list(commands), "tree": after, "passed": passed, "passed_tree": after})
            if after == now:
                _undo.save(store.root, "passed", " and ".join(commands), session)
            return None
        problem = {"says": f"{_names(commands)} passes, but this change weakens what it checks:\n" + "\n".join(weaker),
                   "note": f"{_names(commands)} passes, but the change weakens tests: {weaker[0].removeprefix('- ')}", "failing": False,
                   "then": "Undo that and fix the code instead. If the user asked for it, say so in your answer and stop again."}
    count = failed["count"] + 1 if failed and again and failed["session"] == session else 1
    if problem.get("over") or count > TRIES:
        _storage.write_json(path, {**record, "tree": after, "failed": None, "failing": problem["failing"]})
        return {"systemMessage": f"{_policy.PRODUCT}: {problem['note']}"}
    _storage.write_json(path, {**record, "failed": {key: problem[key] for key in ("note", "failing")} | {
        "tree": after, "count": count, "session": session}})
    parts = [problem["says"], _before(record) if problem["failing"] else "", problem["then"],
             f"This is attempt {count} of {TRIES}: stop patching and find the cause first, as {_policy.PRODUCT}'s debug skill does."
             if count == TRIES else ""]
    return {"decision": "block", "reason": "\n\n".join(part for part in parts if part)}


def _load(path: Path, commands: tuple[str, ...]) -> dict[str, Any]:
    """What the hook last answered; another command starts afresh."""
    record = _storage.load_json(path) if path.exists() else None
    if isinstance(record, dict) and record.get("version") == 1 and record.get("commands") == list(commands):
        return record
    return {"version": 1, "commands": list(commands)}


def _present(store: _undo.Store) -> str:
    with _storage.file_lock(store.log, _undo.LOCK_SECONDS):
        return _undo._observe(store)[0]


def start(target: Path, commands: tuple[str, ...]) -> None:
    """Take the files as they stand at install for checked, so that only later changes count."""
    store = _undo.open_store(target)
    path = store.folder / f"check-{store.key}.json"
    _storage.write_json(path, {**_load(path, commands), "tree": _present(store)})


def failing(target: Path, commands: tuple[str, ...]) -> str | None:
    """What the last run said when it did not pass, for the self-test."""
    store = _undo.open_store(target)
    record = _load(store.folder / f"check-{store.key}.json", commands)
    return record["failed"]["note"] if record.get("failed") else None


def proof(target: Path) -> dict[str, Any] | None:
    """The commands that passed on the files as they are now, and when; None when none did."""
    if (store := _undo.find_store(target)) is None or not (path := store.folder / f"check-{store.key}.json").exists():
        return None
    record = _storage.load_json(path)
    held = record.get("passed_tree") if isinstance(record, dict) else None
    if not held or held != (now := _present(store)) and not _only_docs(store, held, now):
        return None
    return {"commands": record["commands"], "passed": record["passed"]}


def _only_docs(store: _undo.Store, before: str, now: str) -> bool:
    try:
        names = _undo._names(store.git("diff-tree", "-r", "-z", "--name-only", before, now))
    except _undo.UndoError:  # The earlier files are past their time.
        return False
    return all(PurePosixPath(name).suffix.lower() in DOCS or _policy.STATE_DIRS[0] in PurePosixPath(name).parts for name in names)


def _weaker(store: _undo.Store, before: str, now: str) -> list[str]:
    """Where the change skips, deletes or loosens tests, or silences a checker."""
    try:
        diff = store.git("diff-tree", "-r", "-p", "--unified=1", "--inter-hunk-context=0", "--find-renames", "--src-prefix=a/",
                         "--dst-prefix=b/", "--no-ext-diff", "--no-textconv", before, now)
    except _undo.UndoError:
        return []
    flags = _integrity.weakened(diff.decode("utf-8", "replace"))
    lines = [f"- {flag['path']}{':' + str(flag['line']) if flag['line'] else ''} ({flag['kind']}) {flag['text']}".rstrip() for flag in flags]
    return lines[:8] + ([f"- and {len(lines) - 8} more"] if len(lines) > 8 else [])


def _names(commands: tuple[str, ...]) -> str:
    return " and ".join(f"`{command}`" for command in commands)


def _run(root: Path, commands: tuple[str, ...]) -> dict[str, Any] | None:
    """Run the commands until one does not pass; None when all did."""
    left = float(SECONDS)
    for command in commands:
        argv: Any = ["/bin/sh", "-c", command] if os.name == "posix" else f'{os.environ.get("ComSpec", "cmd.exe")} /d /s /c "{command}"'
        ran = _child_process.execute(argv, root, timeout=left, output_limit=_run_counts.LIMIT)
        left = max(left - ran["seconds"], 1.0)
        if ran["timed_out"]:
            return {"over": True, "failing": True, "note": f"`{command}` did not finish within {SECONDS // 60} minutes, so nothing is "
                    "proved. Install the check again with a faster command."}
        whole = not (ran["stdout_truncated"] or ran["stderr_truncated"])
        counts = _run_counts.read(ran["stdout"], ran["stderr"]) if whole else None  # What is cut off may name tests that ran.
        if ran["returncode"]:
            said = f"`{command}` fails (exit {ran['returncode']})"
            tests = f": {counts['failed']} of {_output.plural(_run_counts.executed(counts), 'test')} failed" if counts and counts["failed"] else ""
            return {"failing": True, "says": f"{said}{tests}, so this isn't finished.\n\n{_tail(ran)}", "note": f"{said}{tests}.",
                    "then": "Fix the cause in the code, not in the test. If it can't be fixed here, say in your answer what fails and why, "
                            "then stop again."}
        if empty := _run_counts.problem(counts):
            return {"failing": True, "says": f"`{command}` exits 0, but {empty}, so it proves nothing.\n\n{_tail(ran)}",
                    "note": f"`{command}` proves nothing: {empty}.",
                    "then": "Find why no test ran. If the command itself is wrong, tell the user which one to install instead, then stop again."}
    return None


def _tail(ran: dict[str, Any]) -> str:
    from .verification import redact

    text = "\n".join(part for part in (ran["stdout"].strip(), ran["stderr"].strip()) if part)
    return redact(text[-SHOWN:].partition("\n")[2] if len(text) > SHOWN else text, cut=True)


def _before(record: dict[str, Any]) -> str:
    if record.get("failing"):
        return "It also failed when it last ran, before this change, so part of this may not be yours."
    if passed := record.get("passed"):
        return f"It passed at {datetime.fromisoformat(passed).astimezone():%Y-%m-%d %H:%M}, before this change."
    return ""
