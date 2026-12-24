"""Tell a change from what scrolling drives. On a page that became longer, a scene, a reveal or a header that shrinks is at another point of its run, which is no change of its own."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from functools import cache
from itertools import combinations_with_replacement
import re

from .compare_elements import Change, Fact, Moment
from .compare_visit import Row, Visit

NUMBER = re.compile(r"rgba?\(([\d., ]+)\)|-?\d+(?:\.\d+)?(?:e-?\d+)?")  # A colour is one point, whatever its share of red.
SHADES = 8  # Of 255, by which a colour on the way between two others may be off the straight line.
MOST = 12  # Values of one kind of element that are taken for the ends of a way.

Kind = tuple[str, ...]
Point = tuple[float, ...]


@cache
def _points(value: str) -> tuple[str, list[Point]]:
    """A value as its words, and its numbers and colours. A colour counts as much as it covers."""
    points: list[Point] = []

    def take(found: re.Match[str]) -> str:
        if not found[1]:
            points.append((float(found[0]),))
            return "0"
        *shades, share = [*map(float, found[1].split(",")), 1][:4]
        points.append((*(shade * share for shade in shades), 255 * share))
        return "colour"

    return NUMBER.sub(take, value), points


def _along(point: Point, start: Point, end: Point) -> bool:
    """Whether it lies on the way from one to the other."""
    if len({len(point), len(start), len(end)}) > 1:
        return False
    if len(point) == 1:
        slack = max(0.01, abs(point[0]) * 0.005)
        return min(start[0], end[0]) - slack <= point[0] <= max(start[0], end[0]) + slack
    far = sum((b - a) ** 2 for a, b in zip(start, end))
    share = min(1, max(0, sum((p - a) * (b - a) for p, a, b in zip(point, start, end)) / far)) if far else 0
    return all(abs(a + (b - a) * share - p) <= SHADES for p, a, b in zip(point, start, end))


def on_the_way(value: str, others: set[str]) -> bool:
    """Whether a value is one of the others, or lies between two of them."""
    if value in others:
        return True
    words, points = _points(value)
    ends = [there for theirs, there in map(_points, sorted(others)) if theirs == words][:MOST] if points else []
    return any(all(_along(point, start, end) for point, start, end in zip(points, one, other)) for one, other in combinations_with_replacement(ends, 2))


def _kind(seen: Visit, at: int) -> Kind:
    """The words of a line that light up one by one are of one kind."""
    up = seen.kin.get(seen.kin[at].up)
    return seen.kin[at].tag, *((up.tag, up.classes) if up else ())


class Way:
    """How the elements of both versions look on the way through the page: as it was first read, and at each stop."""

    def __init__(self, old: Visit, new: Visit, moments: list[Moment]):
        self.old, self.new = old, new
        self.rows: tuple[list[dict[int, Row]], ...] = [old.rows, *(moment.olds for moment in moments)], [new.rows, *(moment.news for moment in moments)]
        self.place = {name: at for at, name in enumerate(moments[0].names)}
        self.kinds: tuple[dict[Kind, list[int]], ...] = defaultdict(list), defaultdict(list)
        self.driven: tuple[dict[Kind, set[str]], ...] = defaultdict(set), defaultdict(set)  # What of each kind is not the same at every stop.
        for seen, kinds, found in zip((old, new), self.kinds, self.driven):
            for at in seen.kin:
                kinds[_kind(seen, at)].append(at)
            for at, facts in seen.driven().items():
                found[_kind(seen, at)] |= facts
        self._around = cache(self._near)

    def _near(self, side: int, kind: Kind, turn: int, name: str) -> set[str]:
        """What elements of a kind say or look like around one stop: there, at the stop before and at the next one."""
        at = self.place.get(name)
        return {row.words if at is None else row.look[at] for rows in self.rows[side][max(0, turn - 1):turn + 2] for one in self.kinds[side][kind] if (row := rows.get(one))}

    def follows(self, turn: int, change: Change, fact: Fact) -> bool:
        """Whether only the place differs from which it is seen: either version has the other's value a little further up or down. Where the two runs have nothing in common there, it is a change."""
        kind = _kind(self.new, change.now) if change.now is not None else _kind(self.old, change.was)
        if any(fact.name not in found[kind] for found in self.driven):
            return False
        if fact.name in ("there", "picture"):  # Nothing lies between two of these.
            return True
        return on_the_way(fact.now, self._around(0, kind, turn, fact.name)) or on_the_way(fact.before, self._around(1, kind, turn, fact.name))


def sweep(old: Visit, new: Visit, moments: list[Moment], turns: list[tuple[int, list[Change]]]) -> None:
    """Take out of the changes, each list with the number of its reading, what only follows from where the page was scrolled to. Something else must have made it longer: where nothing did, all stays."""
    way = Way(old, new, moments)
    # At the very top nothing has been scrolled yet.
    early = {(change.now, change.was, fact.name) for change in turns[0][1] for fact in change.facts} if old.stops[0].top == new.stops[0].top == 0 else set()
    left: Callable[[int, Change], list[Fact]] = lambda turn, change: [fact for fact in change.facts if (change.now, change.was, fact.name) in early or not way.follows(turn, change, fact)]
    own = [(change, left(turn, change)) for turn, changes in turns for change in changes if change.kind == "own"]
    if all(change.facts and not facts for change, facts in own):
        return
    for change, facts in own:
        if change.facts and not facts:
            change.kind, facts = "then", [Fact("scroll", "", "")]
        change.facts = facts
