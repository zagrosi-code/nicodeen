"""Tell what a checkout has to do with a parallel build: whether it was made for a worker, and which sections agents hold.

Hooks, the team guard and `status` ask this on every call, so the answer takes no Git command and loads nothing of the build.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, NamedTuple

from ..core import output as _output
from ..core import policy as _policy
from ..core import storage as _storage
from ..core.command_args import command

BUILDS, LEDGER = "nicodeen-parallel", "run.json"  # In the Git folder that all worktrees share: a folder for each build, with its ledger.
LOCK = "coordinator.lock"  # Beside the ledger: the command that works on the build holds it as long as it lives.
FILE = "nicodeen-worker.json"  # In a worker's own Git folder: it is never committed, and it goes when the worktree does.


class Mark(NamedTuple):
    """Whose worktree it is."""
    section: str
    run: str  # The folder of the build's ledger.
    root: str  # The coordinator's checkout.


def git_folder(folder: Path) -> Path | None:
    """The Git folder of the checkout that a folder is in, which is a linked worktree's own."""
    for place in (folder, *folder.parents):
        link = place / ".git"
        if link.is_file():
            return place / link.read_text(encoding="utf-8").removeprefix("gitdir:").strip()
        if link.exists():
            return link
    return None


def read(folder: Path) -> Mark | None:
    """The mark of the checkout that a folder is in, or None for one that is no worker's."""
    try:
        if (place := git_folder(folder)) and (place / FILE).is_file():
            return Mark(**_storage.load_json(place / FILE))
    except (OSError, TypeError, ValueError):
        pass  # What cannot be read marks nothing: the checks that follow name what is wrong with the checkout.
    return None


def put(worktree: Path, mark: Mark) -> None:
    place = git_folder(worktree)
    if place is None or not (place / "commondir").is_file():
        raise ValueError(f"{worktree} is no worktree")
    _storage.write_json(place / FILE, mark._asdict())


def clear(worktree: Path) -> None:
    """Make a worker's worktree one like any other."""
    if place := git_folder(worktree):
        (place / FILE).unlink(missing_ok=True)


def busy(build: Path) -> bool:
    """Whether a command works on a build now."""
    try:
        with (build / LOCK).open("r+b") as handle, _storage.exclusive_lock(handle.fileno(), 0, BlockingIOError):
            return False
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True


def held(planning: Path, target: str = "") -> dict[str, Any]:
    """What `status` says of a plan or project while agents hold sections of it: to go on with them, not to build one here too.

    It is empty in any checkout but the one that coordinates them, whose plan the ledger names by its path. A plan that lies outside
    the repository is found by the folder that it builds in."""
    if (own := git_folder(Path(target or planning))) is None:
        return {}
    shared = own / (own / "commondir").read_text(encoding="utf-8").strip() if (own / "commondir").is_file() else own
    here = os.path.realpath(planning)
    for path in sorted((shared / BUILDS).glob(f"*/{LEDGER}")):
        try:
            run = _storage.load_json(path)
            names = [name for name, worker in run["workers"].items() if not worker["recorded_at"] and Path(worker["worktree"]).is_dir()
                     and here in map(os.path.realpath, (run["what"], worker["planning"]))]
            whole = "--project-dir" if (Path(run["what"]) / "project-manifest.md").is_file() else "--planning-dir"
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            return {"next_action": f"restore {path}, or remove it once no agent is at work: it is the ledger of a parallel build, and damaged: {exc}"}
        if names:
            return {"with_agents": names, "command_at_work": busy(path.parent), "next_section": None, "resume": None,
                    "next_action": f"see how the parallel build stands: agents hold {', '.join(names)}. Build, commit and record nothing here meanwhile",
                    "next_command": _output.shell_command(command("parallel", "status", whole, run["what"], "--target-dir", run["target"]))}
    return {}


def unfinished(planning: Path, held: dict[str, Any]) -> str | None:
    """Why whoever coordinates should not stop, or None while a command works on the build, whose end they wait for."""
    return None if held.get("command_at_work") else (
        f"{_policy.PRODUCT} run {planning} is not finished. If its agents are at work and nothing waits for you, end again. "
        f"Else {held['next_action']}. {held.get('next_command', '')}".strip())
