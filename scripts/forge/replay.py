"""Replay past changes as searches: how much an agent reads before it has the right lines in front of it."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import code_search as _code_search
from . import past_changes as _past_changes
from .code_search import Place, Search, Sources
from .past_changes import Change, History

ONE_READ = 40_000  # Bytes that one call shows in Claude Code, Codex and Gemini CLI alike; past them each cuts something off.
REACH = 100_000  # Bytes of reading after which a search counts as failed: about 40,000 tokens of code.
GIVE_UP = 10 * ONE_READ
FIRST = 10


@dataclass(frozen=True)
class Found:
    """At which place the right file came up, and how many bytes were read by then; without a place it never did."""
    rank: int | None
    read: int

    @property
    def within(self) -> bool:
        return self.rank is not None and self.read <= REACH


def opened(ranked: Iterable[Place], change: Change) -> tuple[Found, dict[str, int]]:
    """Open the places in order, each as far as one call shows it, and page through the right one until its changed lines come up; and what
    was read of each file."""
    seen: dict[str, int] = {}
    read = 0
    for place in ranked:
        if place.path in change.absent:
            continue
        right = change.right.get(place.path)
        seen[place.path] = min(place.size, ONE_READ if right is None else (right // ONE_READ + 1) * ONE_READ)
        read += seen[place.path]
        if right is not None:
            return Found(len(seen), min(GIVE_UP, read)), seen
        if len(seen) >= FIRST and read >= GIVE_UP:
            break
    return Found(None, GIVE_UP), seen


def follow(ranked: Iterable[Place], change: Change) -> Found:
    return opened(ranked, change)[0]


@dataclass(frozen=True)
class Score:
    """What a set of replays came to."""
    of: int
    within: int
    ten: int
    first: int
    average: int  # Bytes read for one.

    @classmethod
    def sum(cls, found: Sequence[Found]) -> Score:
        ranks = [one.rank for one in found if one.rank is not None]
        return cls(len(found), sum(one.within for one in found), sum(rank <= FIRST for rank in ranks), ranks.count(1), sum(one.read for one in found) // max(1, len(found)))

    def as_dict(self) -> dict[str, int]:
        return {"within": self.within, "first_ten": self.ten, "first": self.first, "average_bytes": self.average}


@dataclass
class Replay:
    """Past changes replayed as searches in the project as it stands."""
    sources: Sources
    history: History
    changes: list[Change]
    left_out: Counter[str]
    search: Search
    found: list[Found]
    read: Counter[str]  # Bytes that the searches took of each file.
    kept: dict[str, Found]  # What the changes that were asked for by name come to.

    @property
    def score(self) -> Score:
        return Score.sum(self.found)

    @property
    def spent(self) -> int:
        """All bytes that the searches took."""
        return sum(one.read for one in self.found)

    def guided(self) -> list[Found]:
        """The same changes looked up with `where`, which ranks hand-written code alone and knows the changes that were older then."""
        written = Search(place for place in self.search.places if place.path not in self.sources.made)
        past = _past_changes.Past(self.history)
        return [follow((place for _, place in written.guided(change.words, past.like(change.words, change.age), change.own)), change) for change in self.changes]


def replay(root: Path, *, most: int, pinned: Collection[str] = ()) -> Replay:
    """The last changes, and those `pinned` by the start of their names; with `most` 0 only the latter."""
    return judged(root, _code_search.read(root), _past_changes.read(root), most=most, pinned=pinned)


def judged(root: Path, sources: Sources, history: History, *, most: int = 0, pinned: Collection[str] = (), said: Mapping[str, str] = {}) -> Replay:
    """The same with a project that was read before, and with what was `said` elsewhere in place of a commit's subject."""
    changes, kept, left_out = _past_changes.requests(root, sources, history, most=most, pinned=pinned, said=said)
    changes = changes if most else kept
    wanted = {word for change in (*changes, *kept) for word in change.words}
    search = Search(_code_search.place(path, text, wanted) for path, text in sources.code.items())
    done = Replay(sources, history, changes, left_out, search, [], Counter(), {})
    for change in changes:
        found, seen = opened((place for _, place in search.plain(change.words, change.own)), change)
        done.found.append(found)
        done.read.update(seen)
    known = {change.sha: found for change, found in zip(changes, done.found)}
    done.kept = {change.sha: known.get(change.sha) or follow((place for _, place in search.plain(change.words, change.own)), change) for change in kept}
    return done
