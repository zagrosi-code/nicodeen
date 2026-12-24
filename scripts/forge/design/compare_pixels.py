"""What of a change can be seen: two pictures of each stop side by side, and what they show that no element's own change explains."""
from __future__ import annotations

import base64
from bisect import bisect_right
from collections import Counter
from collections.abc import Collection, Iterator
from functools import lru_cache
import re
from urllib.parse import unquote, urlsplit

from . import browser as _browser
from . import design_look as _look
from . import page_script
from .compare_elements import DRAWN, ONE, PIXELS, Change, Fact, Moment, under
from .compare_visit import Row, Stop, Visit
from .element_match import Pairs
from .held_page import TILE

APART, APART_SHA256 = "compare_pixels.js", "f4fc2dfb87ec768d3cef36c85ad4c76a624d134039f27a18b9e10420b5eb3845"
LEAST = 4  # Pixels that make a spot.
ROOM = 2  # Pixels around an element that belong to it: smoothed edges, and an outline.
LAYER = re.compile(r"(?<=px), |(?<=inset), ")  # Between two shadows of one element.
OUTSIDE = {"box-shadow", "text-shadow", "filter", "outline", "list-style-type"}  # Properties that draw around an element.
# Those by which it changes how a picture in it looks: the ground, and what lies over all of it.
THROUGH = {"background-color", "background-image", "opacity", "filter", "backdrop-filter", "mix-blend-mode", "clip-path", "mask-image", "transform", "rotate", "scale", "overflow", "border-radius"}
# Properties by which an element pushes others about while it stays as it is itself.
PUSHES = {"margin", "display", "position", "inset", "float", "order", "flex-grow", "flex-shrink", "flex-basis", "align-self", "justify-self", "grid-area", "vertical-align"}

Box = tuple[float, float, float, float]
Room = tuple[float, float]


def beside(old: Visit, new: Visit, pairs: Pairs) -> list[int]:
    """Where the old page shows what the new one does at each of its stops: as far down as what lies across the top edge there has moved, or else what lies above."""
    rows = sorted((row.y, row.y + row.h, round(row.y - was.y)) for at, row in new.rows.items() if row.see and not row.pin and (was := old.rows.get(pairs.get(at, -1))) and was.see and not was.pin
                  and max(abs(row.w - was.w), abs(row.h - was.h)) < ONE)
    tops = [y for y, _, _ in rows]
    found = []
    for stop in new.stops:
        above = rows[:bisect_right(tops, stop.top + 1)] if stop.top else []
        across = [shift for _, end, shift in above if end > stop.top + 1][-3:] or [shift for *_, shift in above[-9:]]
        found.append(max(0, stop.top - (Counter(across).most_common(1)[0][0] if across else 0)))
    return found


@lru_cache(4096)
def _room(values: tuple[str, ...], names: tuple[str, ...]) -> Room:
    """How far beside and above its box an element draws: letters reach out of a tight line, a list's marks stand before their items, and shadows fall."""
    look = dict(zip(names, values))
    letter = float(look["font-size"].removesuffix("px"))
    cast = (sum(abs(float(length)) for length in PIXELS.findall(layer)) * reach for name, reach in (("box-shadow", 1.5), ("text-shadow", 1.5), ("filter", 3)) for layer in LAYER.split(look[name]))
    far = ROOM + max(letter / 4, *cast)
    return max(far, 3 * letter if look["display"] == "list-item" and look["list-style-type"] != "none" else 0), far


def _parted(row: Row) -> bool:
    """Whether a border of the squares the browser draws in runs through it."""
    return any(start // TILE != (start + length) // TILE for start, length in ((row.x, row.w), (row.y, row.h)))


def _wider(box: Box, room: Room) -> Box:
    return box[0] - room[0], box[1] - room[1], box[2] + 2 * room[0], box[3] + 2 * room[1]


def _within(box: Box, other: Box) -> bool:
    return box[0] >= other[0] and box[1] >= other[1] and box[0] + box[2] <= other[0] + other[2] and box[1] + box[3] <= other[1] + other[3]


def _spread(stop: Stop, rows: dict[int, Row], below: dict[int, list[int]], at: int | None, names: tuple[str, ...], room: Room) -> tuple[Box | None, list[Box]]:
    """The box of an element, or the one around all in it when it has none of its own, and everywhere it draws: there, and wherever something in it reaches out of that."""
    drawn = [(one, row, stop.box(row)) for one in under(at, below) if (row := rows.get(one)) and row.see == 2] if at is not None else []
    if not drawn:
        return None, []
    left, top = min(box[0] for *_, box in drawn), min(box[1] for *_, box in drawn)
    own = drawn[0][2] if drawn[0][0] == at else (left, top, max(box[0] + box[2] for *_, box in drawn) - left, max(box[1] + box[3] for *_, box in drawn) - top)
    around = _wider(own, room)
    return own, [around, *(wide for _, row, box in drawn if not _within(wide := _wider(box, _room(row.look, names)), around))]


def _meets(box: Box, size: _look.View) -> bool:
    return box[0] < size.width and box[1] < size.height and box[0] + box[2] > 0 and box[1] + box[3] > 0


def holders(seen: Visit, at: int) -> Iterator[int]:
    """All that hold an element, the nearest first."""
    while (at := seen.kin[at].up) in seen.kin:
        yield at


def _between(old: Box, new: Box) -> int:
    """Whether one of the two lies between pixels where the other does not."""
    return int(any((a - b) % 1 for a, b in zip(old[:2], new[:2])))


def _edges(old: Box, new: Box, room: Room) -> Iterator[Box]:
    """What a box that only grew uncovers or covers: strips along the sides that moved."""
    (x, y, w, h), (a, b, c, d) = old, new
    left, top, right, bottom = min(x, a), min(y, b), max(x + w, a + c), max(y + h, b + d)
    for one, other, upright in ((x, a, True), (x + w, a + c, True), (y, b, False), (y + h, b + d, False)):
        if abs(one - other) > 0.01:
            across, along = room if upright else room[::-1]
            start, thick = min(one, other) - across - 24, abs(one - other) + 2 * across + 48
            yield (start, top - along, thick, bottom - top + 2 * along) if upright else (left - along, start, right - left + 2 * along, thick)


class Pictures:
    """Compares the pictures of two visits on a page of their own, opened when the first two differ."""

    def __init__(self, browser: _browser.Browser, size: _look.View):
        self.browser, self.size = browser, size
        self._lab: _browser.Page | None = None

    def close(self) -> None:
        if self._lab:
            self._lab.close()

    def _apart(self, old: bytes, new: bytes, places: list, expected: list[Box]) -> dict:
        self._lab = self._lab or self.browser.page()
        return self._lab.evaluate(page_script.read(APART, APART_SHA256), *(base64.b64encode(data).decode() for data in (old, new)), places, expected, LEAST)

    def visible(self, old: Visit, new: Visit, moments: list[Moment], changes: list[Change], files: Collection[str]) -> dict[int, set[int]]:
        """The stops at which each change can be seen, by its place in the list. What no change explains is added to the list. `files` are those known to have changed."""
        seen: dict[int, set[int]] = {}
        dark: list[int] = []  # Stops that differ though no change is seen in them.
        grounds = {at for at, kin in new.kin.items() if kin.tag in ("html", "body")}
        for stop, (was, now) in enumerate(zip(old.stops, new.stops)):
            if was.picture == now.picture:
                continue
            moment = moments[stop]
            places, asked, expected = [], [], []
            others: list[tuple[int | None, Box]] = []  # The boxes of what changed or moved, each with its element.
            for index, change in enumerate(changes):
                sides = [(was, moment.olds, moment.held, change.was), (now, moment.news, moment.below, change.now)]
                room = max((_room(row.look, moment.names) for _, rows, _, at in sides if (row := rows.get(-1 if at is None else at))), default=(ROOM, ROOM))
                spreads = [_spread(*side, moment.names, room) for side in sides]
                boxes, around = [box for box, _ in spreads], [box for _, everywhere in spreads for box in everywhere]
                if not any(_meets(box, self.size) for box in around):
                    continue
                if change.kind == "held" and all(boxes):
                    around = [*_edges(*boxes, room)]
                elif change.now in grounds and any(fact.name.startswith("background") for fact in change.facts):
                    around.append((0, 0, self.size.width, self.size.height))  # What lies behind the page fills the screen.
                expected += around
                others += [(change.now, box) for box in around]
                if change.kind not in ("own", "then"):
                    continue
                if all(boxes) and moment.shift(change.now) != moment.shift(new.kin[change.now].up):
                    seen.setdefault(index, set()).add(stop)  # It lies elsewhere among its neighbours, whatever it looks like.
                    continue
                if all(boxes) and not change.size and was.scale == now.scale:
                    x, y = boxes[1][0] - boxes[0][0], boxes[1][1] - boxes[0][1]
                    whole, *beyond = spreads[1][1]
                    places += (of_it := [[box[0] - x, box[1] - y, *box, 1, _between(*boxes)] for box in (boxes[1] if OUTSIDE.isdisjoint(fact.name for fact in change.facts) else whole, *beyond[:8])])
                else:
                    x, y = min(box[0] for box in boxes if box), min(box[1] for box in boxes if box)
                    places += (of_it := [[x, y, x, y, max(box[0] + box[2] for box in boxes if box) - x, max(box[1] + box[3] for box in boxes if box) - y, 1, 0]])
                asked += [index] * len(of_it)
            strayed = self._strayed(moment, was, now)
            expected += [box for _, box in strayed]
            others += strayed
            drawn = []
            for at in moment.news if was.scale == now.scale else ():
                if moment.new.kin[at].tag in DRAWN and (rows := moment.drawn(at)) and rows[0].see == rows[1].see == 2 and not moment.size(at):
                    before, after = was.box(rows[0]), now.box(rows[1])
                    if _meets(before, self.size) and _meets(after, self.size):
                        around = {at, *holders(moment.new, at)}
                        anew = _between(before, after) or rows[0][2:4] != rows[1][2:4] and any(map(_parted, rows))
                        places.append([*before[:2], *after, 0, int(anew), [box for owner, box in others if owner not in around]])
                        drawn.append(at)
            got = self._apart(was.picture, now.picture, places, expected)
            for index, count in zip(asked, got["counts"]):
                if count:
                    seen.setdefault(index, set()).add(stop)
            told = {change.now: index for index, change in enumerate(changes) if change.kind == "own"}
            altered = {change.now for change in changes if change.kind == "own" and not THROUGH.isdisjoint(fact.name for fact in change.facts)}
            spotted = [at for at, count in zip(drawn, got["counts"][len(asked):]) if count >= LEAST] + [self._at(moment, now, spot) for spot in got["spots"]]
            for at in dict.fromkeys(spotted):
                if at not in told:
                    told[at] = len(changes)
                    changes.append(Change("then" if self._follows(moment, at, altered, files) else "own", at, moment.pairs.get(at), [Fact("picture", "", "")]))
                seen.setdefault(told[at], set()).add(stop)
            if got["all"] >= LEAST and not any(stop in stops for stops in seen.values()):
                dark.append(stop)
        self._pushed(moments, changes, seen, dark)
        return seen

    def _pushed(self, moments: list[Moment], changes: list[Change], seen: dict[int, set[int]], dark: list[int]) -> None:
        """Find who moved the others: an element whose margin grew looks as it did. Where nobody did, those that moved are the change."""
        causes = [index for index, change in enumerate(changes) if change.kind == "own" and index not in seen and not PUSHES.isdisjoint(fact.name for fact in change.facts)]
        for index in causes:
            up = moments[0].new.kin[changes[index].now].up if changes[index].now is not None else -1
            near = {changes[index].now, *moments[0].below[up]}
            if stops := {stop for stop, moment in enumerate(moments) if any(self._sight(moment, stop, at) for at in near) and any(moment.shift(at) != moment.shift(up) or moment.size(at) for at in near)}:
                seen[index] = stops
        for stop in dark:
            if not any(stop in stops for stops in seen.values()):
                for index, change in enumerate(changes):
                    if change.kind == "moved" and self._sight(moments[stop], stop, change.now):
                        change.kind, change.facts = "own", [Fact("place", "", "")]
                        seen.setdefault(index, set()).add(stop)

    def _follows(self, moment: Moment, at: int, altered: set[int | None], files: Collection[str]) -> bool:
        """Whether a picture looks different only with what holds it, or in the ink that a drawing takes from there."""
        if moment.new.kin[at].tag in ("svg", "canvas") and moment.looks(at):
            return True
        address = unquote(urlsplit(moment.news[at].words).path)
        return not altered.isdisjoint(holders(moment.new, at)) and not any(address and f"/{file}".endswith(address) for file in files)

    def _sight(self, moment: Moment, stop: int, at: int | None) -> bool:
        row = moment.news.get(-1 if at is None else at)
        return bool(row and row.see == 2 and _meets(moment.new.stops[stop].box(row), self.size))

    def _strayed(self, moment: Moment, was: Stop, now: Stop) -> list[tuple[int, Box]]:
        """The elements that lie elsewhere on the screen than before, with their boxes in both pictures. What went along inside another goes without saying."""
        found, away = [], {}  # How far, and where it draws now.
        for at, kin in moment.new.kin.items():
            if not (rows := moment.drawn(at)) or moment.size(at):
                continue
            before, after = was.box(rows[0]), now.box(rows[1])
            far = round(after[0] - before[0], 2), round(after[1] - before[1], 2)
            if any(far):
                room = max(_room(row.look, moment.names) for row in rows)
                away[at] = far, _wider(after, room)
                if kin.up not in away or away[kin.up][0] != far or not _within(away[at][1], away[kin.up][1]):
                    found += [(at, wide) for box in (before, after) if _meets(wide := _wider(box, room), self.size)]
        return found

    def _at(self, moment: Moment, stop: Stop, spot: list[int]) -> int:
        """The smallest element around a spot."""
        x, y = (spot[0] + spot[2]) / 2, (spot[1] + spot[3]) / 2
        around = [(box[2] * box[3], -at, at) for at, row in moment.news.items() if row.see == 2 and (box := stop.box(row)) and box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3]]
        return min(around)[2] if around else moment.root
