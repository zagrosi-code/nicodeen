"""What changed between two readings of a page: which elements by themselves, and what merely went along with them."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache, cached_property, lru_cache
import re
from typing import NamedTuple

from .compare_visit import Kin, Row, Visit, Way
from .element_match import Pairs

NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
PIXELS = re.compile(r"-?\d+(?:\.\d+)?(?=px)")
GIVEN = re.compile(r"(?<=[*!])\w*")  # What a page gives the script that has a hand in a property.
ONE = 0.9  # Pixels from which a move or another size is worth a word.
HAND = 64  # Pixels up to which a round number in a script is one that somebody wrote.
LITTLE = 0.02  # Pixels below which there is none: a box is read to a hundredth.
# Properties that give an element, or what it holds, another width from outside.
WIDENS = {"width", "min-width", "max-width", "flex-basis", "flex-grow", "padding", "margin", "inset", "border", "display", "position", "box-sizing", "column-gap", "column-count", "column-width", "grid-template-columns"}
PLACES = {"inset", "transform", "translate"}
# The lengths that a script works out from the room there is.
WORKED = PLACES | {"width", "height", "min-width", "min-height", "max-width", "max-height", "flex-basis", "grid-template-columns", "grid-template-rows"}
# Properties by which an element only paints itself. No other lies elsewhere for them, nor do its words.
PAINTED = {"color", "text-shadow", "text-decoration", "text-underline-offset", "background-color", "background-image", "border-radius", "outline", "box-shadow", "opacity", "filter", "backdrop-filter", "mix-blend-mode",
           "clip-path", "mask-image", "z-index", "object-fit", "object-position", "accent-color", "color-scheme", "transform", "translate", "rotate", "scale", "ink", "title"}
TURNED = {"transform", "rotate", "scale"}  # Those by which it takes up another box, though it is laid out as it was.
NOBODY = "", frozenset()  # How a property is written that nobody gave an element.
DRAWN = {"img", "svg", "canvas", "video", "iframe", "object", "embed", "input", "select", "textarea", "meter", "progress"}
# What an element shows of itself, however empty it is, and the value that shows nothing.
PAINTS = {"background-color": "rgba(0, 0, 0, 0)", "background-image": "none", "border": "none", "box-shadow": "none", "outline": "none", "backdrop-filter": "none"}


Size = tuple[float, float, float, float]  # Width and height before and now.


class Fact(NamedTuple):
    name: str  # A CSS property, or `words`, `title`, `options`, `lines`, `breaks`, `place`, `picture`, `file`, `scroll`, `stays` or `there`.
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


@lru_cache(4096)
def _written(way: Way) -> dict[str, tuple[str, frozenset[str]]]:
    """For each property that somebody gave an element, the rules that say so in one, and what else it goes by."""
    return {name: (words[0], frozenset(words[1:])) for name, text in way if (words := text.split(" "))}


def _by_script(goes: frozenset[str]) -> frozenset[str]:
    """What of it a script put there, without what the page gives that script."""
    return frozenset(GIVEN.sub("", one) for one in goes if one[0] == "*" or "~!" in one)


def _scaled(before: str, now: str, ratios: Iterable[float]) -> bool:
    """Whether only the pixels differ, and all by one of these factors: what the browser itself gives an element in em follows its type size."""
    if PIXELS.sub("", before) != PIXELS.sub("", now):
        return False
    pairs = [(float(a), float(b)) for a, b in zip(PIXELS.findall(before), PIXELS.findall(now))]
    return any(ratio != 1 and all(abs(a * ratio - b) <= max(0.6, abs(b) * 0.01) for a, b in pairs) for ratio in ratios)


def _by_room(before: str, now: str, room: Size) -> bool:
    """Whether lengths differ only as the room that holds them does, but for what a script rounds: by as many pixels, by half of them, or by the same factor."""
    if PIXELS.sub("", before) != PIXELS.sub("", now):
        return False
    more, factors = (room[2] - room[0], room[3] - room[1]), [new / old for old, new in zip(room[:2], room[2:]) if old]

    def follows(a: float, b: float) -> bool:
        written = max(abs(a), abs(b)) <= HAND and not (a * 2 % 1 or b * 2 % 1)
        return abs(a - b) < LITTLE or not written and (any(abs(b - a - one * part) <= 0.6 for one in more for part in (1, 0.5)) or any(abs(a * factor - b) <= max(0.6, abs(b) * 0.01) for factor in factors))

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


def under(at: int, below: dict[int, list[int]], among: Collection[int] | None = None) -> Iterator[int]:
    """An element and all that is in it, or `among` these, in the order of the page."""
    waiting = [at]
    while waiting:
        yield (one := waiting.pop())
        kids = below.get(one, [])
        waiting += reversed(kids if among is None else [kid for kid in kids if kid in among])


def held_by(kin: dict[int, Kin]) -> dict[int, list[int]]:
    """What each element holds."""
    found: dict[int, list[int]] = defaultdict(list)
    for at, one in kin.items():
        found[one.up].append(at)
    return found


class Moment:
    """Two readings side by side, as they were at one moment."""

    def __init__(self, old: Visit, new: Visit, pairs: Pairs, olds: dict[int, Row], news: dict[int, Row], redrawn: bool = False, plain: bool = True, screens: tuple[tuple[float, float], ...] = ()):
        self.old, self.new, self.pairs, self.olds, self.news = old, new, pairs, olds, news
        self.redrawn = redrawn  # Whether both have the same scripts, so that what these draw differs only with the room for it,
        self.plain = plain  # and whether they have the same pictures, which a script may put on a canvas.
        self.screens = screens  # From where to where a reader sees either page, if this is a stop and not the whole of it.
        self.now = {was: at for at, was in pairs.items()}
        self.names = tuple(name for part in new.names for name in part)
        self.inherited, self.written = {*new.names[0]}, {*new.names[2]}
        self.below, self.held = held_by(new.kin), held_by(old.kin)  # What each element of the new page holds, and of the old one.
        self.root = next(iter(new.kin))
        self._looks: dict[int, dict[str, tuple[str, str]]] = {}
        self._given = cache(self._widened)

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
        kin, free = self.new.kin, self._free(at)
        found, up = [], at
        while (up := kin[up].up) in kin:
            if size := self.size(up):
                if free:
                    found.append(size)
                elif self._given(up):
                    found.append((size[0], 0, size[2], 0))
        return found

    def _free(self, at: int) -> bool:
        """Whether an element is placed by hand, so that nothing makes way for it."""
        return self._look(at, "position") in ("absolute", "fixed")

    @cached_property
    def _flowed(self) -> set[tuple[int, int]]:
        """How far elements moved that nobody placed by hand."""
        free: set[int] = set()
        for at, kin in self.new.kin.items():
            if kin.up in free or at in self.news and self._free(at):
                free.add(at)
        return {(round(shift[0]), round(shift[1])) for at in self.new.kin if at not in free and any(shift := self.shift(at))}

    def _went_along(self, at: int, before: str, now: str) -> bool:
        """Whether an element that a script places beside another, as it does a menu that is open, lies elsewhere by as much as something in the page does."""
        shift = self.shift(at)
        lengths = [(float(a), float(b)) for a, b in zip(PIXELS.findall(before), PIXELS.findall(now))]
        return (any(shift) and PIXELS.sub("", before) == PIXELS.sub("", now) and all(abs(a - b) < LITTLE or any(abs(abs(b - a) - abs(one)) <= 0.6 for one in shift) for a, b in lengths)
                and self._free(at) and (round(shift[0]), round(shift[1])) in self._flowed)

    @cached_property
    def _ranks(self) -> tuple[dict[int, tuple[int, ...]], ...]:
        """The place of each element among others and among how many, and the same for those that are drawn: a rule may count either."""
        found: tuple[dict[int, tuple[int, ...]], ...] = {}, {}
        for ranks, seen, rows, below in zip(found, (self.old, self.new), (self.olds, self.news), (self.held, self.below)):
            for kids in below.values():
                real = [at for at in kids if not seen.kin[at].tag.startswith("::")]
                for some in (real, [at for at in real if (row := rows.get(at)) and row.see]):
                    ranks.update((at, (*ranks.get(at, ()), place, len(some))) for place, at in enumerate(some))
        return found

    def regrouped(self, side: int, at: int) -> bool:
        """Whether an element, or what holds it, has another place among others or holds others now, since something in sight came, went or moved there, while its classes are what they were."""
        kin, seen = self.new.kin, (self.old, self.new)[side].kin[at]
        one = seen.up if seen.tag.startswith("::") else at
        one = one if side else self.now.get(one)
        while one in self.pairs and (up := kin[one].up) in kin and kin[one].classes == self.old.kin[was := self.pairs[one]].classes:
            if up in self._visited and self._ranks[0].get(was) != self._ranks[1].get(one) or one in self._visited:
                return True
            one = up
        return False

    def _ways(self, side: int, at: int, name: str) -> tuple[tuple[str, frozenset[str]], ...]:
        """How a property of an element was written, and how it is now. `at` is its number in the version of that `side`."""
        ats = (self.pairs.get(at), at) if side else (at, self.now.get(at))
        return tuple(_written(row.way).get(name, NOBODY) if (row := rows.get(-1 if one is None else one)) else NOBODY for rows, one in zip((self.olds, self.news), ats))

    def _turned(self, side: int, at: int, name: str) -> bool | None:
        """Whether a property is written in another way only because rules that were there before fit the element, or no longer do. None where it is written as it was."""
        (plain, before), (other, now) = self._ways(side, at, name)
        if plain != other:
            return False
        return all(one in self.old.placed and one in self.new.placed if one[0] == ":" else "~" in one and self._handed(side, at, one.partition("~")[0]) for one in before ^ now) if before != now else None

    def _handed(self, side: int, at: int, name: str) -> bool:
        """The same for a custom property that comes from an element or from what holds it."""
        kin = (self.old, self.new)[side].kin
        while at in kin and (turned := self._turned(side, at, name)) is None:
            at = kin[at].up
        return at in kin and bool(turned)

    def by_place(self, side: int, at: int, name: str) -> bool:
        """Whether an element has another look, or comes or goes, only for its place among others: stripes, or the line above all but the first. By its number in the version of that `side`."""
        return any(self._turned(side, at, one) for one in (("content", "display", "visibility") if name == "there" else (name,))) and self.regrouped(side, at)

    def _follows(self, at: int, name: str, before: str, now: str) -> bool:
        """Whether a property is written as it was, and comes to something else only with the room, the type size or whatever it goes by."""
        kin, (old, new) = self.new.kin[at], self._ways(1, at, name)
        if name == "font-family":  # The same name for other letters.
            return False
        if old == new == NOBODY:
            return kin.tag.startswith("::") or name == "display" and name in self.looks(kin.up) or at != self.root and _scaled(before, now, {self._ratio(self.root), self._ratio(kin.up if name == "font-size" else at)})
        if not (_by_script(old[1]) and _by_script(new[1])):
            return old == new
        if self.redrawn and old == new:
            return name != "picture" or self.size(at) is not None and (self.plain or kin.tag != "canvas")  # It draws anew for the room it has.
        # The script, or what the page gives it, may be another one.
        same = old[0] == new[0] and {GIVEN.sub("", one) for one in old[1]} == {GIVEN.sub("", one) for one in new[1]}
        return same and name in WORKED and (any(_by_room(before, now, room) for room in self._rooms(at)) or name in PLACES and self._went_along(at, before, now))

    def facts(self, at: int) -> list[Fact]:
        """What was changed on this element itself: not what it inherits, nor what only follows."""
        looks, given = self.looks(at), self.looks(self.new.kin[at].up)
        old, new = self.olds.get(self.pairs[at]), self.news.get(at)
        if not old or not new:
            return []
        found = [Fact("words", old.words, new.words)] if old.words != new.words else []
        for name, (before, now) in looks.items():
            if name in self.inherited and given.get(name) == (before, now) or name == "inset" and not (before and now) or _by_a_hair(before, now) or self._follows(at, name, before, now):
                continue
            if name != "ink":
                found.append(Fact(name, before, now))
            elif "picture" not in {fact.name for fact in found}:
                found.append(Fact("picture", before, now))
        if self.drawn(at) and old.along != new.along and old.words == new.words and abs(old.w - new.w) < ONE and not self.prompted(at, words=True):
            found.append(Fact("breaks", "", ""))
        return found

    def shift(self, at: int) -> tuple[float, float]:
        """How far it lies from where it was, as far as it is still there."""
        if not (rows := self.drawn(at)) or rows[0].see == 3 or rows[1].see == 3:
            return 0, 0
        x, y = rows[1].x - rows[0].x, rows[1].y - rows[0].y
        return (0 if abs(x) < LITTLE else x, 0 if abs(y) < LITTLE else y)

    def place(self, side: int, at: int) -> tuple[float, bool] | None:
        """How far below the top of the screen one version draws an element at this stop, and whether a reader sees it there."""
        row, (top, bottom) = (self.olds, self.news)[side].get(at), self.screens[side]
        if not row or row.see < 2:
            return None
        y = row.y - (0 if row.pin else top)
        return y, row.see == 2 and y < bottom - top and y + row.h > 0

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
        came, went = {at for at in self.new.kin if at in self.news and at not in self.pairs}, {at for at in self.old.kin if at in self.olds and at not in self.now}
        for at, was in self.pairs.items():
            rows = self.olds.get(was), self.news.get(at)
            before, now = (bool(row and row.see) for row in rows)
            # What a script puts on the page or takes from it is not there now, which counts where the other version shows it.
            if before != now and (all(rows) or self._watched(int(now), rows[now])):
                came.add(at) if now else went.add(was)
        return came, went

    def _watched(self, side: int, row: Row) -> bool:
        """Whether an element lies where a reader looks."""
        return not self.screens or bool(row.pin) or row.y < self.screens[side][1] and row.y + row.h > self.screens[side][0]

    @cached_property
    def _passers(self) -> tuple[list[int], list[int]]:
        """What came and what went in sight, by its outermost elements."""
        came, went = self.passed
        return [*self._outermost(self.new, self.news, came, self.below)], [*self._outermost(self.old, self.olds, went, self.held)]

    @cached_property
    def _visited(self) -> set[int]:
        """What holds something that came, went or changed its place in sight."""
        (came, went), away = self._passers, self.pairs.away
        return {self.new.kin[at].up for at in (*came, *away)} | {self.now.get(self.old.kin[at].up, -1) for at in (*went, *(self.pairs[at] for at in away))}

    @cached_property
    def restless(self) -> set[int]:
        """What came, and what holds something that came or went: it has a reason to change."""
        came, went = self.passed
        return came | {self.new.kin[at].up for at in came} | {self.now[up] for at in went if (up := self.old.kin[at].up) in self.now}

    def _stirred(self, at: int) -> bool:
        return at in self.restless or bool(self.size(at) or self.looks(at).keys() - PAINTED)

    def prompted(self, at: int, words: bool = False) -> bool:
        """Whether something around an element or in it says why it has another size, or why its `words` lie elsewhere on their lines."""
        kin, up, shift, rows = self.new.kin, self.new.kin[at].up, self.shift(at), self.drawn(at)
        if at in self.restless or self.looks(at).keys() - PAINTED or any(self._stirred(kid) or self.shift(kid) != shift for kid in self.below[at] if self.drawn(kid) and not self._free(kid)):
            return True
        # On a line as long as before, words break elsewhere only for what is in it or floats, or where a column ends.
        words = words or bool(rows) and rows[0].lines != rows[1].lines and abs(rows[0].w - rows[1].w) < ONE
        apart = up in kin and self._look(up, "column-count") == self._look(up, "column-width") == "auto"
        if not (apart and words) and (self._stirred(up) or any(self._stirred(one) for one in self.below[up] if one != at)):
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
            facts = [Fact("there", "", "shown"), *(fact for fact in self.facts(at) if fact.name != "display")] if at in pairs else [Fact("there", "", "new")]
            yield Change("then" if self.by_place(1, at, "there") else "own", at, pairs.get(at), facts)
        for at in went:
            facts = [Fact("there", "hidden", ""), *(fact for fact in self.facts(self.now[at]) if fact.name != "display")] if at in self.now else [Fact("there", "gone", "")]
            yield Change("then" if self.by_place(0, at, "there") else "own", self.now.get(at), at, facts)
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
                own = [fact for fact in facts if not self.by_place(1, at, fact.name)]
                yield Change("own" if own else "then", at, pairs[at], own or facts, None if part else size, (0, 0) if part or shift == self.shift(kin.up) else shift)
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
        if not self.prompted(at) and TURNED.isdisjoint(self.looks(at)):
            change.kind = "own"  # A picture of another size, or a typeface that sets wider.
        elif not kids and rows[0].lines != rows[1].lines and rows[0].lines and rows[1].lines:
            change.kind, change.facts = "then", [Fact("lines", str(rows[0].lines), str(rows[1].lines))]
        elif (not kids or abs(size[0] - size[2]) >= ONE) and self.paints(self.new, rows[1]._replace(words=""), at):
            change.kind = "then"
        return change


def stays(stops: list[Moment]) -> Iterator[Change]:
    """What keeps its place on the screen while the page scrolls in one version, and scrolls away in the other. A header does so once something around it cuts off what overflows, say,
    though nobody touched the header. A scene that stays for a while in both, and longer in one, goes by the length of what holds it."""
    first = stops[0]

    def pinned(rows: dict[int, Row], kin: dict[int, Kin], at: int) -> bool:
        """Whether an element is held there by its own position, and not only by that of what holds it."""
        return at in rows and bool(rows[at].pin) and not ((up := rows.get(kin[at].up)) and up.pin)

    for at in first.new.kin:
        was = first.pairs.get(at, -1)
        if not pinned(first.olds, first.old.kin, was) and not pinned(first.news, first.new.kin, at):
            continue
        ways = [[stop.place(side, one) for stop in stops] for side, one in enumerate((was, at))]
        # The places on the screen where it is seen from more than one place of the page.
        spots = [Counter(y for _, y in {(round(stop.screens[side][0]), round(place[0])) for stop, place in zip(stops, way) if place and place[1]}) for side, way in enumerate(ways)]
        held = [{y for y, count in seen.items() if count > 1} for seen in spots]
        for side, (mine, other) in enumerate((ways, ways[::-1])):
            to_the_end = mine[-1] and mine[-1][1]
            if (to_the_end or not held[1 - side]) and any(one and one[1] and round(one[0]) in held[side] and two and not two[1] for one, two in zip(mine, other)):
                yield Change("then", at, was, [Fact("stays", "", "in sight") if side else Fact("stays", "in sight", "")])
                break


def merged(moments: Iterable[Iterable[Change]]) -> list[Change]:
    """The changes of several moments, each told once."""
    found: dict[tuple[int | None, int | None], Change] = {}
    for changes in moments:
        for one in changes:
            known = found.setdefault((one.now, one.was), one)
            if known is not one and (new := [fact for fact in one.facts if fact.name not in {fact.name for fact in known.facts}]):
                known.facts += new
                known.kind = "own" if "own" in (one.kind, known.kind) else one.kind
    for change in found.values():
        if change.kind == "own":  # What it does of its own accord says more than that the scroll moves it too.
            change.facts = [fact for fact in change.facts if fact.name != "scroll"]
    return list(found.values())
