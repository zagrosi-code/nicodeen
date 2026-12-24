"""What changed between two readings of a page: which elements by themselves, and what merely went along with them."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache, cached_property
import re
from typing import NamedTuple

from .compare_visit import Kin, Row, Visit
from .element_match import Pairs

NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
PIXELS = re.compile(r"-?\d+(?:\.\d+)?(?=px)")
TYPEFACE = {"font-family", "font-weight", "font-style", "font-stretch", "font-variation-settings"}
ONE = 0.9  # Pixels from which a move or another size is worth a word.
HAND = 64  # Pixels up to which a round number is one that somebody wrote.
LITTLE = 0.02  # Pixels below which there is none: a box is read to a hundredth.
# Properties that give an element, or what it holds, another width from outside.
WIDENS = {"width", "min-width", "max-width", "flex-basis", "flex-grow", "padding", "margin", "inset", "border", "display", "position", "box-sizing", "column-gap", "column-count", "column-width", "grid-template-columns"}
PLACES = {"inset", "transform", "translate"}
# What a style sheet goes by that gives elements in a row a look by their place: the first, the last, both ends, and every second, third or fourth.
RANKS = (lambda at, many: at == 0, lambda at, many: at == many - 1, lambda at, many: (at == 0) - (at == many - 1), *(lambda at, many, each=each: at % each for each in (2, 3, 4)))
# What the browser gives in pixels for `::before` and `::after`, however it is written.
RESOLVED = {"width", "height", "inset", "margin", "transform", "translate"}
DRAWN = {"img", "svg", "canvas", "video", "iframe", "object", "embed", "input", "select", "textarea", "meter", "progress"}
# What an element shows of itself, however empty it is, and the value that shows nothing.
PAINTS = {"background-color": "rgba(0, 0, 0, 0)", "background-image": "none", "border": "none", "box-shadow": "none", "outline": "none", "backdrop-filter": "none"}


Size = tuple[float, float, float, float]  # Width and height before and now.


class Fact(NamedTuple):
    name: str  # A CSS property, or `words`, `title`, `options`, `lines`, `place`, `picture`, `file`, `scroll` or `there`.
    before: str
    now: str


@dataclass
class Change:
    """One element that is no longer what it was."""
    kind: str  # `own` changed by itself, `then` looks different because of that, `moved` only went along, and `held` grew with what is in it.
    now: int | None  # Its number in the new version, if it is there.
    was: int | None
    facts: list[Fact] = field(default_factory=list)
    size: Size | None = None  # When they differ.
    shift: tuple[float, float] = (0, 0)


def _scaled(before: str, now: str, ratios: Iterable[float] | None) -> bool:
    """Whether only the pixels differ, and all by one of these factors, or by whichever is likely: what is given in rem or em follows its type size."""
    if PIXELS.sub("", before) != PIXELS.sub("", now):
        return False
    pairs = [(float(a), float(b)) for a, b in zip(PIXELS.findall(before), PIXELS.findall(now))]
    if ratios is None:
        return all(abs(b - a) <= abs(a) * 0.3 for a, b in pairs)
    return any(ratio != 1 and all(abs(a * ratio - b) <= max(0.6, abs(b) * 0.01) for a, b in pairs) for ratio in ratios)


def _by_room(before: str, now: str, room: Size, near: float = 0.6, share: float = 0.01, plain: bool = False) -> bool:
    """Whether lengths differ only as the room that holds them does, give or take so many pixels or such a share: by as many pixels, by half of them, or by the same factor.
    A `plain` one goes by the factor alone. Where none may be off by a share, a small round number is one that somebody wrote."""
    if PIXELS.sub("", before) != PIXELS.sub("", now):
        return False
    more, factors = (room[2] - room[0], room[3] - room[1]), [new / old for old, new in zip(room[:2], room[2:]) if old]

    def follows(a: float, b: float) -> bool:
        written = not share and max(abs(a), abs(b)) <= HAND and not (a * 2 % 1 or b * 2 % 1)
        return (abs(a - b) < LITTLE or not plain and any(abs(b - a - one * part) <= near for one in more for part in (1, 0.5))
                or not written and any(abs(a * factor - b) <= max(near, abs(b) * share) for factor in factors))

    return all(follows(float(a), float(b)) for a, b in zip(PIXELS.findall(before), PIXELS.findall(now)))


def _by_a_hair(before: str, now: str) -> bool:
    """Whether two values differ by less than anyone can see, as shares of the height of a page do."""
    if NUMBER.sub("", before) != NUMBER.sub("", now):
        return False
    pairs = zip(NUMBER.finditer(before), NUMBER.finditer(now))
    return all(abs(float(a[0]) - float(b[0])) < (LITTLE if before.startswith("px", a.end()) else 0.0002) for a, b in pairs)


def near(before: str, now: str) -> bool:
    """Whether two values differ by no more than a scene does that has a few pixels more to scroll."""
    pairs = [(float(a), float(b)) for a, b in zip(NUMBER.findall(before), NUMBER.findall(now))]
    return NUMBER.sub("", before) == NUMBER.sub("", now) and all(abs(a - b) <= max(1 if abs(a) > 10 else 0.02, abs(a) * 0.02) for a, b in pairs)


def under(at: int, below: dict[int, list[int]]) -> Iterator[int]:
    """An element and all that is in it, in the order of the page."""
    waiting = [at]
    while waiting:
        yield (one := waiting.pop())
        waiting += reversed(below.get(one, []))


def held_by(kin: dict[int, Kin]) -> dict[int, list[int]]:
    """What each element holds."""
    found: dict[int, list[int]] = defaultdict(list)
    for at, one in kin.items():
        found[one.up].append(at)
    return found


class Moment:
    """Two readings side by side, as they were at one moment."""

    def __init__(self, old: Visit, new: Visit, pairs: Pairs, olds: dict[int, Row], news: dict[int, Row], redrawn: bool = False):
        self.old, self.new, self.pairs, self.olds, self.news = old, new, pairs, olds, news
        self.redrawn = redrawn  # Whether both have the same scripts, so that what these draw differs only with the room for it.
        self.now = {was: at for at, was in pairs.items()}
        self.names = tuple(name for part in new.names for name in part)
        self.inherited, self.written = {*new.names[0]}, {*new.names[2]}
        self.below, self.held = held_by(new.kin), held_by(old.kin)  # What each element of the new page holds, and of the old one.
        self.root = next(iter(new.kin))
        self._looks: dict[int, dict[str, tuple[str, str]]] = {}
        self._given, self._usual = cache(self._widened), cache(self._common)

    def drawn(self, at: int) -> tuple[Row, Row] | None:
        """An element in both versions, when both draw it."""
        old, new = self.olds.get(self.pairs.get(at, -1)), self.news.get(at)
        return (old, new) if old and new and old.see and new.see else None

    def looks(self, at: int) -> dict[str, tuple[str, str]]:
        """Every property that differs, wherever that comes from."""
        if at not in self._looks:
            old, new = self.olds.get(self.pairs.get(at, -1)), self.news.get(at)
            self._looks[at] = {name: (a, b) for name, a, b in zip(self.names, old.look, new.look) if a != b} if old and new and old.look != new.look else {}
        return self._looks[at]

    def _ratio(self, at: int) -> float:
        before, now = (float(size.removesuffix("px")) for size in self.looks(at).get("font-size", ("1px", "1px")))
        return now / before if before else 1

    def _look(self, at: int, name: str) -> str:
        return self.news[at].look[self.names.index(name)]

    def _widened(self, at: int) -> bool:
        """Whether an element is wider or narrower by itself or from outside, and not because of what is in it."""
        size, up = self.size(at), self.new.kin[at].up
        if not size or abs(size[0] - size[2]) < ONE:
            return False
        if not WIDENS.isdisjoint(self.looks(at)) or up in self.new.kin and not WIDENS.isdisjoint(self.looks(up)):
            return True
        if self._look(at, "flex-grow") != "0" and any(self._stirred(one) for one in self.below[up] if one != at):
            return True
        room = self.size(up)
        return bool(room) and _by_room(f"{size[0]}px", f"{size[2]}px", room) and self._given(up)

    def _rooms(self, at: int) -> list[Size]:
        """How the size of what holds an element changed, as far as that is not its own doing: what is placed by hand never is behind it, and what stands in the page only by its height."""
        kin, free = self.new.kin, self._look(at, "position") in ("absolute", "fixed") or self.new.kin[at].tag.startswith("::")
        found, up = [], at
        while (up := kin[up].up) in kin:
            if size := self.size(up):
                if free:
                    found.append(size)
                elif self._given(up):
                    found.append((size[0], 0, size[2], 0))
        return found

    @cached_property
    def _flowed(self) -> set[tuple[int, int]]:
        """How far elements moved that nobody placed by hand."""
        free: set[int] = set()
        for at, kin in self.new.kin.items():
            if kin.up in free or at in self.news and self._look(at, "position") in ("absolute", "fixed"):
                free.add(at)
        return {(round(shift[0]), round(shift[1])) for at in self.new.kin if at not in free and any(shift := self.shift(at))}

    def _went_along(self, at: int, before: str, now: str) -> bool:
        """Whether an element that a script places beside another, as it does a menu that is open, lies elsewhere by as much as something in the page does."""
        shift = self.shift(at)
        lengths = [(float(a), float(b)) for a, b in zip(PIXELS.findall(before), PIXELS.findall(now))]
        return (any(shift) and PIXELS.sub("", before) == PIXELS.sub("", now) and all(abs(a - b) < LITTLE or any(abs(abs(b - a) - abs(one)) <= 0.6 for one in shift) for a, b in lengths)
                and self._look(at, "position") in ("absolute", "fixed") and (round(shift[0]), round(shift[1])) in self._flowed)

    @cached_property
    def _rows(self) -> tuple[dict[int, dict[int | str, int]], ...]:
        """What each element holds, by its place there. What a style sheet puts before or after goes by its name."""
        def placed(kin: dict[int, Kin], kids: list[int]) -> dict[int | str, int]:
            real = [at for at in kids if not kin[at].tag.startswith("::")]
            return {**dict(enumerate(real)), **{kin[at].tag: at for at in kids if kin[at].tag.startswith("::")}}
        return tuple({up: placed(seen.kin, kids) for up, kids in below.items()} for seen, below in ((self.old, self.held), (self.new, self.below)))

    @cached_property
    def _ranks(self) -> tuple[dict[int, tuple[int | str, int]], ...]:
        """The place of each element, and among how many."""
        return tuple({at: (place, sum(isinstance(one, int) for one in row)) for row in rows.values() for place, at in row.items()} for rows in self._rows)

    def _common(self, side: int, up: int, rule: Callable[[int, int], int], kind: int, path: tuple[int | str, ...], name: str) -> str | bool | None:
        """What a property is on most of the elements that a rule counts as one kind, or on what lies at the same place in them."""
        rows, found = self._rows[side], []
        for place, at in rows[up].items():
            if isinstance(place, int) and rule(*self._ranks[side][at]) == kind:
                for step in path:
                    at = rows.get(at, {}).get(step, -1)
                row = (self.olds, self.news)[side].get(at)
                if name == "there":
                    found.append(bool(row and row.see))
                elif row:
                    found.append(row.look[self.names.index(name)])
        value, often = Counter(found).most_common(1)[0] if found else (None, 0)
        return value if often * 2 > len(found) else None

    def by_rank(self, side: int, at: int, facts: list[Fact]) -> bool:
        """Whether an element only looks as those did that had its place in a row, since something in sight came or went there: stripes, or the line above all but the first."""
        kin, seen = self.new.kin, (self.old, self.new)[side].kin[at]
        one, path = (seen.up, (seen.tag,)) if seen.tag.startswith("::") else (at, ())
        one = one if side else self.now.get(one)
        values = [(fact.name, bool(fact.before), bool(fact.now)) if fact.name == "there" else fact for fact in facts]
        while one in self.pairs and (up := kin[one].up) in kin and kin[one].classes == self.old.kin[was := self.pairs[one]].classes:
            old, new = self._ranks[0][was], self._ranks[1][one]
            if old != new:
                return up in self._visited and self.pairs.get(up) == self.old.kin[was].up and all(name in (*self.names, "there") and any(
                    rule(*old) != rule(*new) and self._usual(1, up, rule, rule(*old), path, name) == before and self._usual(0, self.pairs[up], rule, rule(*new), path, name) == now
                    for rule in RANKS) for name, before, now in values)
            one, path = up, (new[0], *path)
        return False

    def _by_sums(self, at: int, name: str, before: str, now: str, rooms: list[Size]) -> bool:
        """Whether a length only follows the room there is: one that a script set and may have rounded, or a share of the room, which the browser gives in pixels."""
        if name in ("width", "height"):  # Each goes by its own.
            rooms = [(old_w, 0, new_w, 0) if name == "width" else (0, old_h, 0, new_h) for old_w, old_h, new_w, new_h in rooms]
        if name in self.written and all(name in row.sums.split() for row in (self.olds[self.pairs[at]], self.news[at])):
            return any(_by_room(before, now, room) for room in rooms)
        part = self.new.kin[at].tag.startswith("::")
        return (name in RESOLVED if part else name in self.written or name in ("font-size", "line-height")) and any(_by_room(before, now, room, 0.06, 0, not part) for room in rooms)

    def facts(self, at: int) -> list[Fact]:
        """What was changed on this element itself: not what it inherits, nor what follows its type size, the room it is in or what it is placed beside."""
        up, looks = self.new.kin[at].up, self.looks(at)
        given, grown = self.looks(up), (self._ratio(self.root), self._ratio(up))
        old, new, size = self.olds[self.pairs[at]], self.news[at], self.size(at)
        found = [Fact("words", old.words, new.words)] if old.words != new.words else []
        rooms = self._rooms(at) if any(name in self.written or name in ("picture", "font-size") for name in looks) else []
        for name, (before, now) in looks.items():
            if self._by_sums(at, name, before, now, rooms) or name in PLACES and self._went_along(at, before, now):
                continue
            if name == "picture" and self.redrawn and size and self.new.kin[at].tag in ("svg", "canvas") and any(_by_room(f"{size[0]}px", f"{size[2]}px", room) for room in rooms):
                continue  # A chart that a script draws anew for the room it has.
            if name in self.inherited and given.get(name) == (before, now) or name == "inset" and not (before and now) or _by_a_hair(before, now):
                continue
            if at != self.root and _scaled(before, now, grown if name == "font-size" else (grown[0], self._ratio(at))):
                continue
            if name in self.written and not looks.keys().isdisjoint(TYPEFACE) and _scaled(before, now, None):
                continue  # A width of so many letters is another one in another typeface.
            found.append(Fact(name, before, now))
        return found

    def shift(self, at: int) -> tuple[float, float]:
        """How far it lies from where it was."""
        if not (rows := self.drawn(at)):
            return 0, 0
        x, y = rows[1].x - rows[0].x, rows[1].y - rows[0].y
        return (0 if abs(x) < LITTLE else x, 0 if abs(y) < LITTLE else y)

    def size(self, at: int) -> Size | None:
        rows = self.drawn(at)
        return (rows[0].w, rows[0].h, rows[1].w, rows[1].h) if rows and max(abs(rows[0].w - rows[1].w), abs(rows[0].h - rows[1].h)) >= ONE else None

    def resized(self, at: int) -> bool:
        """Whether it takes up other room, be it by a share of a pixel: enough for what lies below to be smoothed anew."""
        rows = self.drawn(at)
        return bool(rows) and max(abs(rows[0].w - rows[1].w), abs(rows[0].h - rows[1].h)) >= LITTLE

    def paints(self, seen: Visit, row: Row | None, at: int) -> bool:
        """Whether an element shows something of its own, and does not only hold others."""
        if not row or not row.see:
            return False
        look = dict(zip(self.names, row.look))
        return bool(row.words) or seen.kin[at].tag in DRAWN or any(look[name] != blank for name, blank in PAINTS.items())

    def _outermost(self, seen: Visit, rows: dict[int, Row], chosen: set[int], below: dict[int, list[int]]) -> Iterator[int]:
        """The elements that show something and that nothing else holds which came or went with them."""
        for at in seen.kin:
            if at in chosen and seen.kin[at].up not in chosen and any(self.paints(seen, rows.get(one), one) for one in under(at, below) if one in chosen):
                yield at

    @cached_property
    def passed(self) -> tuple[set[int], set[int]]:
        """What came, by its numbers in the new version, and what went, by those in the old one."""
        turned = {at for at, was in self.pairs.items() if at in self.news and was in self.olds and bool(self.news[at].see) != bool(self.olds[was].see)}
        return ({at for at in self.new.kin if at in self.news and at not in self.pairs} | {at for at in turned if self.news[at].see},
                {at for at in self.old.kin if at in self.olds and at not in self.now} | {self.pairs[at] for at in turned if not self.news[at].see})

    @cached_property
    def _passers(self) -> tuple[list[int], list[int]]:
        """What came and what went in sight, by its outermost elements."""
        came, went = self.passed
        return [*self._outermost(self.new, self.news, came, self.below)], [*self._outermost(self.old, self.olds, went, self.held)]

    @cached_property
    def _visited(self) -> set[int | None]:
        """What holds such an element."""
        came, went = self._passers
        return {self.new.kin[at].up for at in came} | {self.now.get(self.old.kin[at].up) for at in went}

    @cached_property
    def restless(self) -> set[int]:
        """What came, and what holds something that came or went: it has a reason to change."""
        came, went = self.passed
        return came | {self.now[up] for at in went if (up := self.old.kin[at].up) in self.now}

    def _stirred(self, at: int) -> bool:
        return at in self.restless or bool(self.size(at) or self.looks(at))

    def prompted(self, at: int) -> bool:
        """Whether something around an element or in it says why it has another size, or why its words lie elsewhere in it."""
        kin, up, shift, rows = self.new.kin, self.new.kin[at].up, self.shift(at), self.drawn(at)
        if at in self.restless or self.looks(at) or any(self._stirred(kid) or self.shift(kid) != shift for kid in self.below[at] if self.drawn(kid)):
            return True
        # On a line as long as before, words break elsewhere only for what is in it or floats, or where a column ends.
        apart = up in kin and self._look(up, "column-count") == self._look(up, "column-width") == "auto"
        if not (apart and rows and rows[0].lines != rows[1].lines and abs(rows[0].w - rows[1].w) < ONE) and (self._stirred(up) or any(self._stirred(one) for one in self.below[up] if one != at)):
            return True
        one = at
        while (up := kin[one].up) in kin:
            if any(other != one and other in self.news and self._look(other, "float") != "none" and self._stirred(other) for other in self.below[up]):
                return True
            one = up
        return False

    def changes(self) -> Iterator[Change]:
        """Everything that differs. What only went along is told by its outermost elements."""
        new, pairs, (came, went) = self.new.kin, self.pairs, self._passers
        for at in came:
            facts = [Fact("there", "", "shown" if at in pairs else "new"), *(self.facts(at) if at in pairs else [])]
            yield Change("then" if self.by_rank(1, at, facts[:1]) else "own", at, pairs.get(at), facts)
        for at in went:
            facts = [Fact("there", "hidden" if at in self.now else "gone", ""), *(self.facts(self.now[at]) if at in self.now else [])]
            yield Change("then" if self.by_rank(0, at, facts[:1]) else "own", self.now.get(at), at, facts)
        settled: set[int] = set()  # Resized by a change of their own, so that what is in them went along goes without saying.
        carried: set[int] = set()  # Told of already, with where they went.
        for at, kin in new.items():
            rows = self.drawn(at)
            if kin.up in settled:
                settled.add(at)
            if not rows:
                continue
            facts, size, shift, part = self.facts(at), self.size(at), self.shift(at), kin.tag.startswith("::")
            along = kin.up in carried and shift == self.shift(kin.up)
            if facts:  # That it moved is worth a word where what holds it did not go the same way.
                yield Change("then" if self.by_rank(1, at, facts) else "own", at, pairs[at], facts, None if part else size, (0, 0) if part or shift == self.shift(kin.up) else shift)
                (settled if size else carried).add(at)
            elif part:
                continue
            elif at in pairs.away and not along and max(map(abs, shift)):
                carried.add(at)
                yield Change("own", at, pairs[at], [Fact("place", "", "")], shift=shift)
            elif size:
                yield self._resized(at, rows, size, shift)
            elif along or max(map(abs, shift)) and at not in settled:
                carried.add(at)
                if not along:
                    yield Change("moved", at, pairs[at], shift=shift)

    def _resized(self, at: int, rows: tuple[Row, Row], size: Size, shift: tuple[float, float]) -> Change:
        """An element of another size, though nothing about itself was changed."""
        kids = any(map(self.drawn, self.below[at]))
        change = Change("held", at, self.pairs[at], size=size, shift=shift)
        if not self.prompted(at):
            change.kind = "own"  # A picture of another size, or a typeface that sets wider.
        elif not kids and rows[0].lines != rows[1].lines and rows[0].lines and rows[1].lines:
            change.kind, change.facts = "then", [Fact("lines", str(rows[0].lines), str(rows[1].lines))]
        elif (not kids or abs(size[0] - size[2]) >= ONE) and self.paints(self.new, rows[1]._replace(words=""), at):
            change.kind = "then"
        return change


def merged(moments: Iterable[Iterable[Change]]) -> list[Change]:
    """The changes of several moments, each told once. What a scene shows at a later stop may differ by the place of that stop, which is no change."""
    found: dict[tuple[int | None, int | None], Change] = {}
    for turn, changes in enumerate(moments):
        for one in changes:
            facts = [fact for fact in one.facts if not turn or fact.name in ("words", "there", "lines", "scroll") or not near(fact.before, fact.now)]
            known = found.get((one.now, one.was))
            if known is None:
                if not turn or facts or one.kind != "own":
                    found[one.now, one.was] = one if not turn else Change(one.kind, one.now, one.was, facts, one.size, one.shift)
            elif new := [fact for fact in facts if fact.name not in {fact.name for fact in known.facts}]:
                known.facts += new
                known.kind = "own" if one.kind == "own" else known.kind
    for change in found.values():
        if change.kind == "own":  # What it does of its own accord says more than that the scroll moves it too.
            change.facts = [fact for fact in change.facts if fact.name != "scroll"]
    return list(found.values())
