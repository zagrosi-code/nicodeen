"""Run workers with nobody watching: start each agent, end it in time or when told to, and tell whether it still lives.

A small process of nicodeen's own starts each agent, outlives the command that asked for it, and holds a file lock while
either lives. Whether a worker is alive is read from that lock, never from a process number, which the system gives to
another program later.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any, NamedTuple
import uuid

from .. import CLI_PATH
from ..core import child_process as _child_process
from ..core import storage as _storage
from . import parallel_checks as _checks
from . import parallel_claims as _claims
from . import parallel_hosts as _hosts
from . import parallel_ledger as _ledger
from . import parallel_packet as _packet
from . import parallel_worktree as _worktree

JOB, PROMPT, OUTPUT, ERRORS, ALIVE, STOP, PROCESS, EXIT = "job.json", "prompt", "out.jsonl", "err.log", "alive.lock", "stop", "process.json", "exit.json"
BEGIN_SECONDS = 20  # For the process that watches an agent to start, on a busy machine.
END_SECONDS = 5  # For an agent to save its conversation when it is told to end.
QUIET_MINUTES = 15  # Longer than any one check that a host runs in the foreground.
WORKS, QUIET, ENDED, DEAD, NONE = "works", "quiet", "ended", "dead", "not started"
STOPPED = "it was stopped"
# Why an attempt began: the first one, one after its agent was cut short, one for what was open in its own work, one for what came in
# from others since, and one that somebody asked for.
FIRST, AGAIN, BACK, MERGED, ASKED = "first", "again", "back", "merged", "asked"
CAME_IN = {"conflict", "together"}  # The troubles of a merge that are nobody's fault.


class Pulse(NamedTuple):
    """How a worker's newest attempt is doing, as its files show it."""
    now: str
    seen: datetime | None = None  # Its last sign of life.
    why: str = ""  # What ended it, unless it ended by itself.

    @property
    def at_work(self) -> bool:
        return self.now in {WORKS, QUIET}


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _held(folder: Path) -> bool:
    """Whether the process that watches an agent, or the agent itself, still lives."""
    try:
        with (folder / ALIVE).open("r+b") as handle, _storage.exclusive_lock(handle.fileno(), 0, BlockingIOError):
            pass
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    if os.name != "nt" or (folder / EXIT).exists():
        return False
    try:  # An agent does not inherit the lock on Windows, but nobody can rename the file that it still writes.
        os.replace(folder / OUTPUT, folder / f"{OUTPUT}.held")
        os.replace(folder / f"{OUTPUT}.held", folder / OUTPUT)
    except FileNotFoundError:
        return False
    except PermissionError:
        return True
    return False


def _file(folder: Path, name: str) -> dict[str, Any]:
    try:
        return _storage.load_json(folder / name)
    except (OSError, ValueError):
        return {}


def _changed_at(worker: _ledger.Worker) -> datetime | None:
    """When something last changed that only its worker writes: its files, its copy of the plan and its report."""
    root = Path(worker.worktree)
    if not root.is_dir():
        return None
    try:
        paths = [root / name for name in _worktree.changed(root)]
    except ValueError:
        return None
    times = [path.lstat().st_mtime for path in paths if os.path.lexists(path)]
    for top in (Path(worker.plan) / "implementation", _packet.folder(worker)):
        times += [path.stat().st_mtime for path in top.rglob("*") if path.is_file()]
    return datetime.fromtimestamp(max(times), UTC) if times else None


def pulse(run: _ledger.Run, worker: _ledger.Worker) -> Pulse:
    """How a worker is doing now."""
    if not worker.attempts:
        return Pulse(NONE)
    attempt, now = worker.attempts[-1], datetime.now(UTC)
    begun = _moment(attempt.started_at)
    if not attempt.folder:  # Somebody else started it, so only what it writes tells, and what they say.
        changed, said = _changed_at(worker), _claims.told(worker).get("at", "")
        if said and _moment(said) >= begun:
            return Pulse(ENDED, _moment(said))
        if attempt.ended_at:
            return Pulse(ENDED, _moment(attempt.ended_at), STOPPED)
        return found if changed and changed > begun and (found := _quiet(now, changed)).now == WORKS else Pulse(NONE, changed)
    folder = run.files(worker, attempt)
    wrote = [path.stat().st_mtime for name in (OUTPUT, ERRORS) if (path := folder / name).is_file()]
    seen = max([begun, *(datetime.fromtimestamp(moment, UTC) for moment in wrote)])
    if not (folder / EXIT).exists() and (_held(folder) or not (folder / PROCESS).exists() and (now - begun).total_seconds() < BEGIN_SECONDS):
        return _quiet(now, seen)
    over = told(run, worker).over
    if closed := _file(folder, EXIT):  # It may have ended between the two looks.
        return Pulse(ENDED if over or closed["code"] == 0 or closed["why"] else DEAD, _moment(closed["at"]), closed["why"])
    return Pulse(ENDED if over else DEAD, seen)


def _quiet(now: datetime, seen: datetime) -> Pulse:
    return Pulse(QUIET if (now - seen).total_seconds() > QUIET_MINUTES * 60 else WORKS, seen)


def told(run: _ledger.Run, worker: _ledger.Worker, attempt: _ledger.Attempt | None = None) -> _hosts.Told:
    """What the output of an attempt, or of the newest one, says."""
    attempt = attempt or (worker.attempts[-1] if worker.attempts else None)
    if attempt is None or not attempt.folder:
        return _hosts.Told()
    folder = run.files(worker, attempt)
    return _hosts.read(attempt.host, folder / OUTPUT, folder / ERRORS)


def spent(run: _ledger.Run, worker: _ledger.Worker) -> dict[str, Any]:
    """The time, tokens and cost of all attempts at a section, and the models that worked on it."""
    if worker.spent:
        return worker.spent
    minutes, cost, models = 0.0, None, []
    tokens = {"read": 0, "cached": 0, "wrote": 0}
    for attempt in worker.attempts:
        said, begun = told(run, worker, attempt), _moment(attempt.started_at)
        closed = _file(run.files(worker, attempt), EXIT) if attempt.folder else {}
        until = _moment(closed["at"]) if closed else pulse(run, worker).seen if attempt is worker.attempts[-1] else begun
        minutes += max(0.0, ((until or begun) - begun).total_seconds() / 60)
        tokens = {name: count + getattr(said, name) for name, count in tokens.items()}
        cost = cost if said.cost is None else (cost or 0.0) + said.cost
        models += [name for name in (said.model or attempt.model,) if name and name not in models]
    return {"minutes": round(minutes, 1), **tokens, "cost": cost, "models": models}


# Starting and stopping one

def by_hand(run: _ledger.Run, worker: _ledger.Worker, host: str, why: str) -> None:
    """Note that somebody else starts an agent on a section, such as the agent that coordinates."""
    _ledger.change(run, worker.section, attempts=[*worker.attempts, _ledger.Attempt(host, why, _ledger.now())])


def launch(run: _ledger.Run, worker: _ledger.Worker, *, host: str, why: str, model: str = "", more: Iterable[str] = (),
           minutes: float, again: str = "", ask: str = "") -> None:
    """Start an agent on a section, or go on with the conversation that `again` names. Without words to it, it reads its page."""
    session = again or ("" if host == _hosts.CODEX else str(uuid.uuid4()))  # Codex names its own.
    checks = _checks.checks(worker.plan, worker.short)
    argv = _hosts.unattended(host, session=session, again=bool(again), model=model or None, checks=checks, more=more)
    number = len(worker.attempts) + 1
    while (run.files(worker) / str(number)).exists():  # Of a hand-out before this one, whose worktree is gone.
        number += 1
    attempt = _ledger.Attempt(host, why, _ledger.now(), session, str(number), model)
    folder = run.files(worker) / attempt.folder
    folder.mkdir(parents=True)
    _storage.write_json(folder / JOB, {"argv": argv, "worktree": worker.worktree, "root": run.root, "number": worker.number, "seconds": minutes * 60})
    (folder / PROMPT).write_text(ask or _hosts.prompt(_packet.page(worker)), encoding="utf-8")
    _ledger.change(run, worker.section, attempts=[*worker.attempts, attempt])
    _detach([sys.executable, str(CLI_PATH), "parallel", "supervise", "--folder", str(folder)], folder)
    until = time.monotonic() + BEGIN_SECONDS
    while not ((folder / PROCESS).exists() or (folder / EXIT).exists()):
        if time.monotonic() > until:
            said = (folder / ERRORS).read_text(encoding="utf-8", errors="replace").strip()[-500:]
            raise ValueError(f"The agent for {worker.section} did not start{': ' + said if said else ''}.")
        time.sleep(0.05)


def _detach(argv: list[str], folder: Path) -> None:
    """Start a process that outlives this one, its terminal and its session."""
    with (folder / ERRORS).open("ab") as errors:
        options: dict[str, Any] = {"cwd": folder, "stdin": subprocess.DEVNULL, "stdout": errors, "stderr": errors, "close_fds": True}
        if os.name != "nt":
            process = subprocess.Popen(argv, start_new_session=True, **options)
        else:
            alone = 0x8 | 0x200  # DETACHED_PROCESS and CREATE_NEW_PROCESS_GROUP.
            try:
                process = subprocess.Popen(argv, creationflags=alone | 0x01000000, **options)  # CREATE_BREAKAWAY_FROM_JOB, which a terminal's job may refuse.
            except PermissionError:
                process = subprocess.Popen(argv, creationflags=alone, **options)
    process.returncode = 0  # Nobody waits for it, and Python would warn about that.


def supervise(args: argparse.Namespace) -> int:
    """The process that watches one agent. It is started by `launch` alone."""
    folder = Path(args.folder)
    job = _storage.load_json(folder / JOB)
    desk = _worktree.Desk(job["number"], Path(job["root"]), Path(job["worktree"]))
    begun = time.monotonic()
    with (folder / ALIVE).open("a+b") as alive, _storage.exclusive_lock(alive.fileno(), BEGIN_SECONDS, lambda: ValueError(f"{folder} is watched already.")):
        why, code = "", None
        with (folder / PROMPT).open("rb") as prompt, (folder / OUTPUT).open("ab") as output, (folder / ERRORS).open("ab") as errors:
            options: dict[str, Any] = {"cwd": desk.folder, "env": _hosts.environment(_worktree.environment(desk)), "stdin": prompt, "stdout": output, "stderr": errors}
            try:
                if os.name == "nt":
                    process = subprocess.Popen(job["argv"], creationflags=0x08000000 | 0x200, **options)  # CREATE_NO_WINDOW and a group of its own.
                else:
                    process = subprocess.Popen(job["argv"], start_new_session=True, pass_fds=(alive.fileno(),), **options)
            except OSError as exc:
                why = f"it could not start: {exc}"
            else:
                _storage.write_json(folder / PROCESS, {"id": process.pid})
                while (code := process.poll()) is None and not why:
                    time.sleep(0.25)
                    if (folder / STOP).exists():
                        why = STOPPED
                    elif time.monotonic() - begun > job["seconds"]:
                        why = f"its {job['seconds'] / 60:g} minutes were over"
                code = _end(process, code)
        _storage.write_json(folder / EXIT, {"code": code, "why": why, "at": _ledger.now()})
    return 0


def _end(process: subprocess.Popen, code: int | None) -> int | None:
    """End an agent with everything it started, and let it save its conversation first."""
    if code is None and os.name != "nt":
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(END_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            pass
    _child_process._terminate(process)
    return process.poll()


def stop(run: _ledger.Run, worker: _ledger.Worker) -> str:
    """End a worker's agent and keep its files; why it still runs, or nothing. One that somebody else started counts as ended by them."""
    if not worker.attempts:
        return ""
    if not (attempt := worker.attempts[-1]).folder:
        _ledger.change(run, worker.section, attempts=[*worker.attempts[:-1], replace(attempt, ended_at=_ledger.now())])
        return ""
    folder = run.files(worker, attempt)
    if (folder / EXIT).exists() or not _held(folder):
        return ""
    (folder / STOP).touch()
    until = time.monotonic() + END_SECONDS + BEGIN_SECONDS
    while not (folder / EXIT).exists():
        if time.monotonic() > until:
            return f"what watched it is gone, but the agent still works, as process {_file(folder, PROCESS).get('id')}: end that one"
        time.sleep(0.05)
    return ""
