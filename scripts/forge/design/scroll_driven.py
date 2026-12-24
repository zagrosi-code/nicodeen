"""Tell a change from what scrolling drives. On a page that became longer, a scene, a reveal or a header that shrinks is at another point of its run, which is no change of its own."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from functools import cache
from itertools import combinations_with_replacement
import re

from . import element_match
from .compare_elements import Change, Fact, Moment, near
from .compare_visit import Row, Visit

NUMBER = re.compile(r"rgba?\(([\d., ]+)\)|-?\d+(?:\.\d+)?(?:e-?\d+)?")  # A colour is one point, whatever its share of red.
SHADES = 8  # Of 255, by which a colour on the way between two others may be off the straight line.
MOST = 12  # Values of one kind of element that are taken for the ends of a way.
NUDGE = 24  # Pixels from a stop at which a page is read again.
AGAIN = 8  # Other places at which it is read again, those first that settle most.

Kind = tuple[str, ...]
Point = tuple[float, ...]
Look = Callable[[int, list[float]], object]  # One more `Visit` to the old version or the new one, at these places, or what stood in its way.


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

    def __init__(self, old: Visit, new: Visit, moments: list[Moment], high: int):
        self.sides, self.highs = (old, new), [high / seen.stops[0].scale for seen in (old, new)]  # A phone shows more of a page that it shrinks.
        self.rows: tuple[list[dict[int, Row]], ...] = [old.rows, *(moment.olds for moment in moments)], [new.rows, *(moment.news for moment in moments)]
        self.tops = [[seen.stops[0].top, *(stop.top for stop in seen.stops)] for seen in self.sides]
        self.place = {name: at for at, name in enumerate(moments[0].names)}
        self.kinds: tuple[dict[Kind, list[int]], ...] = defaultdict(list), defaultdict(list)
        self.driven: tuple[dict[Kind, set[str]], ...] = defaultdict(set), defaultdict(set)  # What of each kind is not the same at every stop.
        for seen, kinds, found in zip(self.sides, self.kinds, self.driven):
            for at in seen.kin:
                kinds[_kind(seen, at)].append(at)
            for at, facts in seen.driven().items():
                found[_kind(seen, at)] |= facts
        # Whether something moved on the first screen.
        self.stirred = any(rows and abs(rows[0].y - rows[1].y) >= 1 and any(row.y < tall for row, tall in zip(rows, self.highs)) for rows in map(moments[0].drawn, new.kin))
        self.values = cache(self._values)
        self.again: dict[tuple[int, float], dict[int, Row]] = {}  # The rows at other places, by the version and the place.

    def _value(self, row: Row, name: str) -> str | bool:
        return bool(row.see) if name == "there" else row.words if name == "words" else row.look[self.place[name]]

    def _values(self, side: int, kind: Kind, name: str, turn: int | None = None) -> set[str | bool]:
        """What elements of a kind say or look like on the whole way, or around one stop: there, at the stop before and at the next one."""
        readings = self.rows[side] if turn is None else self.rows[side][max(0, turn - 1):turn + 2]
        return {self._value(row, name) for rows in readings for one in self.kinds[side][kind] if (row := rows.get(one))}

    def _sights(self, ats: tuple[int, int]) -> dict[int, tuple[Row, Row]]:
        """How both versions show an element, by the turns at which both have it in sight."""
        found = {}
        for turn, tops in enumerate(zip(*self.tops)):
            rows = [rows[turn].get(at) for rows, at in zip(self.rows, ats)]
            if all(row and -row.h < row.y - (0 if row.pin else top) < tall for row, top, tall in zip(rows, tops, self.highs)):
                found[turn] = tuple(rows)
        return found

    def follows(self, turn: int, change: Change, fact: Fact) -> bool | None:
        """Whether only the place differs from which it is seen, or None where that takes another look."""
        kind, name = _kind(self.sides[1], change.now) if change.now is not None else _kind(self.sides[0], change.was), fact.name
        if change.was is None or change.now is None:  # Only one version has it at all.
            side, at = (1, change.now) if change.was is None else (0, change.was)
            return at not in self.sides[side].rows and all("new" in found[kind] for found in self.driven)
        if any(name not in found[kind] for found in self.driven):
            return False
        was, now = (rows[turn][at] for rows, at in zip(self.rows, (change.was, change.now)))
        sights = self._sights((change.was, change.now))
        if sights and turn not in sights:
            return True  # What it looks like where a reader sees it counts.
        known = name == "there" or fact.now in self.values(0, kind, name) and fact.before in self.values(1, kind, name)
        if self.tops[0][turn] == self.tops[1][turn] == 0 and abs(was.y - now.y) < 1:
            return known and self.stirred  # Nothing has been scrolled yet, but what tells the reader where they are goes by where other things lie.
        # It is switched at some point. What lies in the page is so in both versions once it is well in sight.
        if known and (now.pin or any(self._value(before, name) == self._value(after, name) for before, after in sights.values())):
            return True
        return name == "words" and self._between(turn, change, fact) if name in ("there", "words") else None

    def _between(self, turn: int, change: Change, fact: Fact) -> bool:
        """Whether one version looks as if it were on the way between two moments of the other."""
        kind, name = _kind(self.sides[1], change.now), fact.name
        return name == "picture" or on_the_way(fact.now, self.values(0, kind, name, turn)) or on_the_way(fact.before, self.values(1, kind, name, turn))

    def _places(self, turn: int, change: Change) -> tuple[list[float], list[float]]:
        """Where to read either version again: a little off the stop, and where the element lies on the screen as it does in the other one."""
        tops = [tops[turn] for tops in self.tops]
        was, now = (rows[turn][at] for rows, at in zip(self.rows, (change.was, change.now)))
        far = 0 if now.pin else round(now.y - was.y)
        return tuple([top + (NUDGE if top < NUDGE else -NUDGE), *([place] if 0 <= place <= seen.height - tall else [])]
                     for seen, tall, top, place in zip(self.sides, self.highs, tops, (tops[1] - far, tops[0] + far)))

    def look(self, doubts: list[tuple[int, Change]], visit: Look) -> None:
        """Read both versions again, wherever it takes that."""
        wanted = [self._places(*doubt) for doubt in doubts]
        for side, seen in enumerate(self.sides):
            alike = Counter(place for both in wanted for place in both[side][1:])
            places = sorted({both[side][0] for both in wanted} | {place for place, _ in alike.most_common(AGAIN)})
            again = visit(side, places)
            if isinstance(again, Visit):
                own = element_match.match(seen, again)
                self.again |= {(side, place): {own[at]: row for at, row in again.at(number).items() if at in own} for number, place in enumerate(places)}

    def runs(self, turn: int, change: Change, fact: Fact) -> bool:
        """Whether an element looks as in the other version where it lies on the screen as it does there, or runs along with the scroll in either:
        a little further it is not the same then, as what is switched on or off at some point is."""
        moves = False
        for side, (at, other, places) in enumerate(zip((change.was, change.now), (fact.now, fact.before), self._places(turn, change))):
            off, *alike = (row and self._value(row, fact.name) for row in (self.again.get((side, place), {}).get(at) for place in places))
            if any(value == other or value and fact.name != "picture" and near(value, other) for value in alike):
                return True
            moves = moves or off is None or off != self._value(self.rows[side][turn][at], fact.name)
        return moves and self._between(turn, change, fact)


def sweep(old: Visit, new: Visit, moments: list[Moment], turns: list[tuple[int, list[Change]]], high: int, visit: Look) -> None:
    """Take out of the changes, each list with the number of its reading, what only follows from where the page was scrolled to, on screens so many pixels `high`.
    Something else must have made it longer: where nothing did, all stays."""
    way = Way(old, new, moments, high)
    own = [(turn, change, [way.follows(turn, change, fact) for fact in change.facts]) for turn, changes in turns for change in changes if change.kind == "own"]
    if doubts := [(turn, change) for turn, change, along in own if None in along]:
        way.look(doubts, visit)
    left = [(change, [fact for fact, goes in zip(change.facts, along) if not (way.runs(turn, change, fact) if goes is None else goes)]) for turn, change, along in own]
    if all(change.facts and not facts for change, facts in left):
        return
    for change, facts in left:
        if change.facts and not facts:
            change.kind, facts = "then", [Fact("scroll", "", "")]
        change.facts = facts
