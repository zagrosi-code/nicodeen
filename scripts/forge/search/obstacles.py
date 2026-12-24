"""What held past searches up, each with its fix, in the order of the reading that a replay of the fix saves."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
import heapq
from pathlib import PurePosixPath
import posixpath
import re

from ..changes import integrity as _integrity
from . import split_plan as _split_plan
from .code_search import Place, Ranked, Search, Sources, place
from .past_changes import Change
from .replay import ONE_READ, Found, Replay, follow, opened

PLANNED = 12  # Big files that are planned and replayed: those that cost the most reading.
NEARLY = .9  # The share of a folder's files that a tool wrote from which the folder is the tool's.
WORTH = .01  # The share of all reading that a fix has to save to be worth a line where it finds more changes,
PLENTY = .05  # and where it finds none.
FEW = 2  # Changes that a fix has to help, so that one odd commit asks for nothing.


@dataclass
class Fix:
    """Files that leave the search, what stands there instead, and where a change is looked for then."""
    kind: str
    path: str
    hides: frozenset[str]
    puts: Search
    turn: Callable[[Change], Change] = lambda change: change
    plan: _split_plan.Plan | None = None
    by_hand: list[str] = field(default_factory=list)  # Those of the files that people wrote.
    # What it does to the replays.
    helps: int = field(default=0)  # Changes that need less reading.
    saves: int = field(default=0)  # Bytes less for all of them.
    finds: int = field(default=0)  # Changes found in time that were not, less those that no longer are.


def _merged(ranked: Ranked, fixes: Sequence[Fix], change: Change) -> tuple[Iterable[Place], Change]:
    """The order in which a search comes up with places once these fixes are made."""
    hides = frozenset().union(*(fix.hides for fix in fixes))
    rows = [(item for item in ranked if item[1].path not in hides)]
    for fix in fixes:
        change = fix.turn(change)
        rows.append(fix.puts.plain(change.words, change.own))
    return (place for _, place in heapq.merge(*rows)), change


def _judge(search: Search, changes: Sequence[Change], fixes: Sequence[Fix]) -> None:
    """Replay each fix on its own."""
    for change in changes:
        ranked = search.plain(change.words, change.own)
        now, seen = opened((place for _, place in ranked), change)
        for fix in fixes:
            if not fix.hides.isdisjoint(seen):
                then = follow(*_merged(ranked, [fix], change))
                fix.helps += then.read < now.read
                fix.saves += now.read - then.read
                fix.finds += then.within - now.within


def fixed(search: Search, changes: Sequence[Change], fixes: Sequence[Fix]) -> list[Found]:
    """What the changes come to with all of these fixes."""
    return [follow(*_merged(search.plain(change.words, change.own), fixes, change)) for change in changes]


def _ending(path: str) -> str:
    """The two last parts of a name such as `Users.Designer.cs`, by which a tool may mark what it writes."""
    found = re.search(r"(?:\.[A-Za-z]\w*|_pb2(?:_grpc)?)\.\w+$", posixpath.basename(path))
    return f"*{found[0]}" if found else ""


def floods(sources: Sources, changes: Sequence[Change]) -> list[Fix]:
    """The files that a tool wrote or that come from elsewhere: by the folder they fill, else by the ending that marks them, else one by one."""
    right = {path for change in changes for path in change.right}
    made = sources.made & sources.code.keys()
    under: dict[str, set[str]] = defaultdict(set)
    for path in sources.code:
        for folder in PurePosixPath(path).parents:
            if folder.name:
                under[f"{folder}/"].add(path)
        if ending := _ending(path):
            under[ending].add(path)
    filled = {name for name, files in under.items() if len(files & made) >= max(2, NEARLY * len(files)) and right.isdisjoint(files - made)}
    fixes, left = [], set(made)
    for name in [*sorted(filled, key=lambda name: (name[0] == "*", name)), *sorted(made)]:
        files = under.get(name, {name})
        if left.isdisjoint(files):
            continue
        # A folder that only leads to another one is not what a tool fills.
        path = f"{posixpath.commonpath([posixpath.dirname(file) for file in files])}/" if name.endswith("/") else name
        fixes.append(Fix("flood", path, frozenset(files), Search([]), by_hand=sorted(files - made)))
        left -= files
    return fixes


def split(path: str, text: str, wanted: Collection[str]) -> Fix | None:
    """The same file as the parts it would split into."""
    plan = _split_plan.plan(path, text)
    if plan is None:
        return None
    places = [replace(place(path, part.text, wanted), path=f"{path}#{number}") for number, part in enumerate(plan.parts, 1)]

    def turn(change: Change) -> Change:
        if path not in change.right:
            return change
        number, at = plan.find(change.right[path])
        right = {f"{path}#{number}" if name == path else name: at if name == path else where for name, where in change.right.items()}
        return replace(change, right=right, own={**change.own, f"{path}#{number}": change.own.get(path, {})})

    return Fix("big", path, frozenset({path}), Search(places), turn, plan)


def worth(done: Replay, fixes: Sequence[Fix]) -> list[Fix]:
    """Those of the fixes that would have saved past changes reading, the most first."""
    _judge(done.search, done.changes, fixes)
    return sorted((fix for fix in fixes if fix.saves >= (WORTH if fix.finds > 0 else PLENTY) * done.spent and fix.helps >= FEW), key=lambda fix: (-fix.saves, fix.path))


def find(done: Replay) -> tuple[list[Fix], list[str]]:
    """The fixes worth making, and the big files that a split would not make easier to find."""
    sources = done.sources
    big = [path for path in done.read if done.search.by_path[path].size > ONE_READ and path not in sources.made and PurePosixPath(path).suffix in _integrity.CODE_SUFFIXES]
    big.sort(key=lambda path: (-done.read[path], path))
    wanted = {word for change in done.changes for word in change.words}
    fixes = worth(done, [*floods(sources, done.changes), *filter(None, (split(path, sources.code[path], wanted) for path in big[:PLANNED]))])
    return fixes, [path for path in big if not any(path in fix.hides for fix in fixes)]
