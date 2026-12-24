"""Merge what the workers have so far, in the order in which it would come in, in a copy, and name what will clash before it does."""

from __future__ import annotations

from collections.abc import Iterable
import os
from pathlib import Path
from typing import NamedTuple

from ..changes import provenance as _provenance
from ..pull_requests import rehearsal as _rehearsal
from . import parallel_ledger as _ledger
from . import parallel_worktree as _worktree


class Clash(NamedTuple):
    section: str
    others: list[str]  # Sections that changed the same files; empty when it is work that is in the branch already.
    paths: list[str]


def ahead(run: _ledger.Run, workers: Iterable[_ledger.Worker]) -> list[Clash]:
    """The clashes that wait for these workers, as their files are now. Nothing here or in their worktrees changes."""
    root = Path(run.root)
    clashes: list[Clash] = []
    changed: dict[str, set[str]] = {}
    with _rehearsal.scratch(root, dict(os.environ)) as (checkout, setup):
        _rehearsal._git(checkout, setup, "checkout", "-q", "--detach", _provenance.commit_id(root, "HEAD"))
        for worker in workers:
            folder = Path(worker.worktree)
            if _provenance.commit_id(folder, "MERGE_HEAD"):
                continue  # Its worker is settling a clash right now.
            commit = _worktree.snapshot(folder, worker.leave_out)
            names = set((_provenance.git(folder, "diff", "--name-only", "--no-renames", "-z", worker.base, commit) or "").rstrip("\0").split("\0")) - {""}
            if paths := names and _rehearsal.merge(checkout, setup, commit):
                clashes.append(Clash(worker.section, [name for name, theirs in changed.items() if theirs & set(paths)], sorted(paths)))
                _rehearsal._git(checkout, setup, "merge", "--abort")
            else:
                changed[worker.section] = names
    return clashes
