"""Keep in mind what sessions committed by themselves though nothing proves it: whoever goes on builds on that."""
from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from pathlib import Path
import re
from typing import Any

from ..changes import provenance as _provenance
from ..core import wording as _wording
from . import overnight_tree as _tree

_COMMIT = re.compile(r"\x01([0-9a-f]{40,64})\0")
Proven = Callable[[Collection[str]], Collection[str]]  # Which of some files are the work of a section that was recorded.


def made(root: Path, since: str | None) -> list[dict[str, Any]]:
    """The commits that this branch has got since one, oldest first, each with the files it changed."""
    if (head := _tree.tip(root)[1]) in (None, since):
        return []
    said = _provenance.git(root, "log", "--reverse", "--format=%x01%H", "--name-only", "-z", "--no-renames",
                           f"{since}..{head}" if since else str(head))
    _, *parts = _COMMIT.split(str(said))
    return [{"commit": commit, "since": since, "files": [name for name in names.removeprefix("\n").split("\0") if name]}
            for commit, names in zip(parts[::2], parts[1::2], strict=True)]


def unproven(root: Path, rows: Iterable[Mapping[str, Any]], proven: Proven) -> list[dict[str, Any]]:
    """What this branch still has of such commits, oldest first: those that nobody has taken back, each with its files that are
    neither `proven` nor as they were before the first of these commits changed them."""
    rows = [row for row in rows if _provenance.is_ancestor(root, row["commit"], "HEAD")]
    if not rows:
        return []
    before: dict[str, str | None] = {}
    for row in rows:
        before |= {name: row["since"] for name in row["files"] if name not in before}
    left = {name for since in {*before.values()}
            for name in _tree.committed(root, since, [name for name, commit in before.items() if commit == since])}
    left -= {*proven(left)}
    later = str(_provenance.git(root, "log", "--format=%B", f"{rows[0]['commit']}..HEAD"))
    return [{**row, "files": files} for row in rows if f"This reverts commit {row['commit']}" not in later
            and (files := [name for name in row["files"] if name in left])]


def listed(rows: Iterable[Mapping[str, Any]]) -> str:
    return _wording.some([f"{row['commit'][:10]} ({_wording.some(row['files'], 3)})" for row in rows])


def notes(root: Path, by_unit: Mapping[str, Collection[Mapping[str, Any]]], unit: str | None, proven: Proven) -> Iterator[str]:
    """What a session on one unit has to know of them."""
    for name, rows in by_unit.items():
        if not (here := unproven(root, rows, proven)):
            continue
        if name == unit:
            yield (f"Sessions before this one committed work on this unit that nothing proves yet: {listed(here)}. Go on from it, or take "
                   "it back with `git revert`.")
        else:
            yield (f"{name} is not done, and this branch has work on it that nothing proves: {listed(here)}. Where that breaks a check of "
                   "yours, take the commit back with `git revert --no-edit COMMIT`, and say so in your last message.")
