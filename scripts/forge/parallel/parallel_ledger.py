"""The ledger of a parallel build: which worker has which section, in which worktree, since which commit.

It lives in the repository's Git folder, so that it outlives the coordinator's session and is never committed. Only the
coordinator's commands write it. What a worker is doing now is not in it: that is read from its process, files and
receipts each time, so the ledger never says that a dead worker is at work.
"""

from __future__ import annotations

import argparse
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime
import json
import os
from pathlib import Path
from typing import Any

from ..changes import provenance as _provenance
from ..checks import mutable_inputs as _mutable_inputs
from ..core import storage as _storage
from ..implement import state as _state
from ..implement import usage as _usage
from . import parallel_marker as _marker

VERSION = 1
ALONE = "nicodeen-coordinator.lock"  # In a checkout's own Git folder: whatever plan a command builds, it has the checkout for itself.
NUMBER = "NICODEEN_WORKER"  # What a worker's commands find in their environment: its number, for ports and databases of its own.


def now() -> str:
    """This moment, as the ledger and a worker's report keep it."""
    return datetime.now(UTC).isoformat()


@dataclass
class Attempt:
    """One agent at work on a section. A section that goes back to its worker gets the next one."""
    host: str
    why: str
    started_at: str
    session: str = ""  # The host's name for the conversation, to go on with it.
    folder: str = ""  # Holds the output of an agent started here; empty for one that a person or another agent started.
    model: str = ""  # Asked for; empty for the host's own choice.
    ended_at: str = ""  # When somebody said that an agent ended which was not started here.


@dataclass
class Worker:
    section: str
    planning: str  # The coordinator's plan, and this worker's copy of it.
    plan: str
    worktree: str
    target: str  # The folder of the worktree that the plan builds in.
    branch: str
    start: str  # The commit it started from.
    base: str  # The newest commit of the coordinator that is in its branch: what came after it is its own work.
    number: int
    created_at: str
    owned: list[str] = field(default_factory=list)
    meets: dict[str, str] = field(default_factory=dict)  # Files outside its section that it is likely to add lines to, and why.
    renamed: dict[str, str] = field(default_factory=dict)  # New files whose number was taken since the plan was written, with their names now.
    leave_out: list[str] = field(default_factory=list)  # What holds the plan in its worktree, which is never committed.
    ready_at: str = ""  # Its worktree could run the checks, and its file was written.
    attempts: list[Attempt] = field(default_factory=list)
    own: dict[str, dict[str, Any]] = field(default_factory=dict)  # Per host, what was said for this section alone: model, minutes and words for the host.
    found: list[dict[str, Any]] = field(default_factory=list)  # What the last check of its words found open, and when that was.
    checked: str = ""
    accepted: dict[str, str] = field(default_factory=dict)  # Mismatches that the coordinator settled, with the reasons.
    settled: dict[str, str] = field(default_factory=dict)  # And with a digest of what each of them was about.
    asked: str = ""  # The decision about it that the coordinator was told of last.
    commit: str = ""  # Its work, once collected.
    merging: str = ""  # Where the coordinator's branch stood when a merge began that is not over.
    trouble: dict[str, Any] = field(default_factory=dict)  # Why its last merge was taken back.
    merge: str = ""  # The commit that brought it in, and the checks that passed there.
    proved: list[list[str]] = field(default_factory=list)
    spent: dict[str, Any] = field(default_factory=dict)  # Time, tokens and cost, once its output is not needed any more.
    recorded_at: str = ""
    cleaned_at: str = ""

    @property
    def short(self) -> str:
        """The section's name without its unit."""
        return self.section.rpartition("/")[2]

    @property
    def open(self) -> bool:
        """Whether it still holds its section's files."""
        return not self.recorded_at

    def home(self, root: str) -> Path:
        """The folder of the coordinator's checkout that its plan builds in."""
        return Path(root) / Path(self.target).relative_to(self.worktree)

    @classmethod
    def read(cls, row: dict[str, Any]) -> Worker:
        known, steps = ({item.name for item in fields(kind)} for kind in (cls, Attempt))
        worker = cls(**{key: value for key, value in row.items() if key in known})
        worker.attempts = [Attempt(**{key: value for key, value in step.items() if key in steps}) for step in row.get("attempts", [])]
        return worker


@dataclass
class Run:
    folder: Path
    what: str  # The plan or project that is built.
    root: str  # The coordinator's checkout.
    target: str
    created_at: str
    branch: str = ""  # Which one of the checkout its sections come into; empty while the checkout is on none.
    options: dict[str, Any] = field(default_factory=dict)
    workers: dict[str, Worker] = field(default_factory=dict)
    ahead: list[dict[str, Any]] = field(default_factory=list)  # What the last rehearsal of the next merges found.
    spent: list[dict[str, Any]] = field(default_factory=list)  # What hand-outs took that are not in `workers` any more.

    @property
    def flags(self) -> list[str]:
        """How a command names this run. The units of a project can build in folders of their own, so that nothing but the user's word names one for all."""
        project = (Path(self.what) / "project-manifest.md").is_file()
        known = not self.options.get("target_dir") if project else _state.load_implementation_config(Path(self.what)).get("target_dir") == self.target
        return ["--project-dir" if project else "--planning-dir", self.what, *([] if known else ["--target-dir", self.target])]

    @property
    def open_workers(self) -> list[Worker]:
        return [worker for worker in self.workers.values() if worker.open]

    @property
    def headless(self) -> bool:
        """Whether agents are started here, or are to be, and not by whoever coordinates."""
        last = [worker.attempts[-1] for worker in self.workers.values() if worker.attempts]
        return not last or any(attempt.folder for attempt in last)

    def worker(self, section: str) -> Worker:
        """A worker by its section's name, or by the part of it that no other one shares."""
        found = [worker for name, worker in self.workers.items() if section in (name, worker.short)] or [
            worker for name, worker in self.workers.items() if section in name]
        if len(found) == 1:
            return found[0]
        names = ", ".join(worker.section for worker in found or self.workers.values())
        raise ValueError(f"{section} is {'several sections' if found else 'not handed out'}: {names or 'nothing is handed out yet'}.")

    def files(self, worker: Worker, attempt: Attempt | None = None) -> Path:
        """Where the output of a worker, or of one of its attempts, is kept."""
        folder = self.folder / worker.section.replace("/", "--")
        return folder / attempt.folder if attempt else folder


def common_dir(folder: Path) -> Path:
    """The Git folder that all worktrees of a repository share."""
    if (common := _usage._common_dir(folder)) is None:
        raise ValueError(f"Several agents each need a worktree, which only a Git repository has: {folder}")
    return common


def _load(path: Path) -> Run:
    saved = _storage.load_json(path)
    if not isinstance(saved, dict) or saved.get("version") != VERSION:
        raise ValueError(f"{path} is of another version of nicodeen: finish that build with it, or remove the file.")
    try:
        workers = {name: Worker.read(row) for name, row in saved["workers"].items()}
        return Run(path.parent, workers=workers, **{item.name: saved[item.name] for item in fields(Run) if item.name not in {"folder", "workers"}})
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError(f"{path} is damaged: {exc}") from exc


def _save(run: Run) -> None:
    saved = {key: value for key, value in asdict(run).items() if key != "folder"}
    _storage.write_json(run.folder / _marker.LEDGER, {"version": VERSION, **saved})


def runs(common: Path) -> list[Run]:
    """Every parallel build of a repository."""
    return [_load(path) for path in sorted((common / _marker.BUILDS).glob(f"*/{_marker.LEDGER}"))]


def find(what: Path, target: Path) -> Run | None:
    """The build of a plan or project, or None before anything was handed out."""
    path = common_dir(target) / _marker.BUILDS / _marker.place(what) / _marker.LEDGER
    return _load(path) if path.is_file() else None


@contextmanager
def edit(run: Run) -> Generator[Run]:
    """Change a run as it stands now, and keep the change."""
    path = run.folder / _marker.LEDGER
    with _storage.file_lock(path):
        latest = _load(path) if path.is_file() else run
        yield latest
        _save(latest)
    run.branch, run.options, run.ahead, run.spent = latest.branch, latest.options, latest.ahead, latest.spent
    run.workers = {name: _renewed(run.workers.get(name), worker) for name, worker in latest.workers.items()}


def _renewed(held: Worker | None, latest: Worker) -> Worker:
    """A worker with its new values, as the object that a caller holds already, so that nobody goes on with old ones."""
    if held is None:
        return latest
    vars(held).update(vars(latest))
    return held


def change(run: Run, section: str, **values: Any) -> Worker:
    """Save new values for a worker, and return it as it is now."""
    with edit(run) as saved:
        for name, value in values.items():
            setattr(saved.workers[section], name, value)
    return run.workers[section]


def free(run: Run, worker: Worker, spent: dict[str, Any] | None = None) -> None:
    """Let anybody have a section again. What was spent on it still counts."""
    with edit(run) as saved:
        saved.workers.pop(worker.section, None)
        saved.spent += [spent] if spent else []


def named(args: argparse.Namespace) -> tuple[Path, Path]:
    """The plan or project that a command names, and the folder that it builds in."""
    what = _storage.resolve_path(args.project_dir or args.planning_dir)
    plan = what
    if args.project_dir and not args.target_dir:  # Each unit knows where it was set up.
        plan = next((unit for unit in sorted(what.iterdir()) if unit.is_dir() and _state.load_implementation_config(unit).get("target_dir")), what)
    return what, _mutable_inputs.target_directory(plan, Path(args.target_dir) if args.target_dir else None)


def branch(root: Path) -> str:
    """The branch that a checkout is on, or nothing."""
    return (_provenance.git(root, "symbolic-ref", "-q", "--short", "HEAD", check=False) or "").strip()


@contextmanager
def coordinate(args: argparse.Namespace) -> Generator[Run]:
    """The run that a command names, new if there is none, while no other command coordinates it.

    One checkout takes the work of one run at a time: two would merge into each other's checks."""
    what, target = named(args)
    refuse_worker(target)
    folder, root = common_dir(target) / _marker.BUILDS / _marker.place(what), _provenance.repo_root(target)
    folder.mkdir(parents=True, exist_ok=True)
    with _alone(folder / _marker.LOCK, what), _alone((_marker.git_folder(root) or folder) / ALONE, what):
        if other := next((run for run in runs(folder.parent.parent) if run.folder != folder and run.root == str(root) and run.open_workers), None):
            raise ValueError(f"{other.what} is being built with several agents in this checkout too: finish it first, or use another checkout.")
        run = find(what, target) or Run(folder, str(what), str(root), str(target), now())
        if run.root != str(root) and run.open_workers:
            raise ValueError(f"{what.name} is being built with several agents from {run.root}: go on there.")
        run.root, run.target = str(root), str(target)
        yield run


@contextmanager
def _alone(lock: Path, what: Path) -> Generator[None]:
    """Hold a lock while a command builds a plan, and say beside it who does, for whoever has to wait."""
    beside = lock.with_suffix(".json")

    def busy() -> ValueError:
        try:
            saved = json.loads(beside.read_text(encoding="utf-8"))
            who = f"{saved['plan']} with several agents since {saved['since']} (process {saved['pid']})"
        except (OSError, ValueError, KeyError, TypeError):
            who = "with several agents here"
        return ValueError(f"Another command is building {who}. Wait for it, or stop it with parallel stop.")

    with lock.open("a+b") as handle, _storage.exclusive_lock(handle.fileno(), 5, busy):
        _storage.write_json(beside, {"plan": what.name, "pid": os.getpid(), "since": _storage.now_iso()})
        try:
            yield
        finally:
            beside.unlink(missing_ok=True)


def refuse_other_branch(run: Run) -> None:
    """Sections come into the branch that they were handed out from. One that is gone has another name now, if its commits are here."""
    root = Path(run.root)
    here = branch(root)
    if run.open_workers and run.branch not in ("", here) and _provenance.commit_id(root, f"refs/heads/{run.branch}"):
        raise ValueError(f"{Path(run.what).name} is being built into the branch {run.branch}, and this checkout is on {here or 'no branch'}: "
                         f"go back with git switch {run.branch}.")
    if away := [worker.section for worker in run.open_workers if not _provenance.is_ancestor(root, worker.base, "HEAD")]:
        raise ValueError(f"{', '.join(away)} builds on commits that {here or 'this checkout'} does not have, and would bring them back: "
                         "go to the branch that has them, or free the section with parallel stop --give-up.")


def mine(folder: Path) -> tuple[Run, Worker] | None:
    """The run and the section that a checkout was made for, or None for one that is no worker's."""
    if (mark := _marker.read(folder)) is None:
        return None
    run = _load(Path(mark.run) / _marker.LEDGER)
    worker = run.workers.get(mark.section)
    return (run, worker) if worker and folder.resolve().is_relative_to(Path(worker.worktree).resolve()) else None


def refuse_worker(folder: Path) -> None:
    """A worker builds its own section. It starts no workers and merges nothing."""
    if mark := _marker.read(folder):
        raise ValueError(f"This worktree is for {mark.section} alone. Only the coordinator, in {mark.root}, hands out, merges and cleans up.")
    if os.environ.get(NUMBER):
        raise ValueError("A worker starts no other workers: leave this to the coordinator.")
