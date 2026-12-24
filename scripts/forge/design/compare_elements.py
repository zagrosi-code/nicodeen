"""What changed between two readings of a page: which elements by themselves, and what merely went along with them."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
import re
from typing import NamedTuple

from .compare_visit import Kin, Row, Visit
from .element_match import Pairs

NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
PIXELS = re.compile(r"-?\d+(?:\.\d+)?(?=px)")
TYPEFACE = {"font-family", "font-weight", "font-style", "font-stretch", "font-variation-settings"}
ONE = 0.9  # Pixels from which a move or another size is worth a word.
LITTLE = 0.02  # Pixels below which there is none: a box is read to a hundredth.
DRAWN = {"img", "svg", "canvas", "video", "iframe", "object", "embed", "input", "select", "textarea", "meter", "progress"}
# What an element shows of itself, however empty it is, and the value that shows nothing.
PAINTS = {"background-color": "rgba(0, 0, 0, 0)", "background-image": "none", "border": "none", "box-shadow": "none", "outline": "none", "backdrop-filter": "none"}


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
    size: tuple[float, float, float, float] | None = None  # Width and height before and now, when they differ.
    shift: tuple[float, float] = (0, 0)


def _scaled(before: str, now: str, ratios: Iterable[float] | None) -> bool:
    """Whether only the pixels differ, and all by one of these factors, or by whichever is likely: what is given in rem or em follows its type size."""
    if PIXELS.sub("", before) != PIXELS.sub("", now):
        return False
    pairs = [(float(a), float(b)) for a, b in zip(PIXELS.findall(before), PIXELS.findall(now))]
    if ratios is None:
        return all(abs(b - a) <= abs(a) * 0.3 for a, b in pairs)
    return any(ratio != 1 and all(abs(a * ratio - b) <= max(0.6, abs(b) * 0.01) for a, b in pairs) for ratio in ratios)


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

    def __init__(self, old: Visit, new: Visit, pairs: Pairs, olds: dict[int, Row], news: dict[int, Row]):
        self.old, self.new, self.pairs, self.olds, self.news = old, new, pairs, olds, news
        self.now = {was: at for at, was in pairs.items()}
        self.names = tuple(name for part in new.names for name in part)
        self.inherited, self.written = {*new.names[0]}, {*new.names[2]}
        self.below, self.held = held_by(new.kin), held_by(old.kin)  # What each element of the new page holds, and of the old one.
        self.root = next(iter(new.kin))
        self._looks: dict[int, dict[str, tuple[str, str]]] = {}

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

    def facts(self, at: int) -> list[Fact]:
        """What was changed on this element itself: not what it inherits, nor what follows its type size."""
        up, looks = self.new.kin[at].up, self.looks(at)
        given, grown = self.looks(up), (self._ratio(self.root), self._ratio(up))
        old, new = self.olds[self.pairs[at]], self.news[at]
        found = [Fact("words", old.words, new.words)] if old.words != new.words else []
        for name, (before, now) in looks.items():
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

    def size(self, at: int) -> tuple[float, float, float, float] | None:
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

    def changes(self) -> Iterator[Change]:
        """Everything that differs. What only went along is told by its outermost elements."""
        new, old, pairs = self.new.kin, self.old.kin, self.pairs
        turned = {at for at in pairs if at in self.news and pairs[at] in self.olds and bool(self.news[at].see) != bool(self.olds[pairs[at]].see)}
        came = {at for at in new if at in self.news and at not in pairs} | {at for at in turned if self.news[at].see}
        went = {at for at in old if at in self.olds and at not in self.now} | {pairs[at] for at in turned if not self.news[at].see}
        for at in self._outermost(self.new, self.news, came, self.below):
            yield Change("own", at, pairs.get(at), [Fact("there", "", "shown" if at in pairs else "new"), *(self.facts(at) if at in pairs else [])])
        for at in self._outermost(self.old, self.olds, went, self.held):
            yield Change("own", self.now.get(at), at, [Fact("there", "hidden" if at in self.now else "gone", ""), *(self.facts(self.now[at]) if at in self.now else [])])
        restless = came | {self.now[old[at].up] for at in went if old[at].up in self.now}  # What holds something that came or went has a reason to change.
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
                yield Change("own", at, pairs[at], facts, None if part else size, (0, 0) if part or shift == self.shift(kin.up) else shift)
                (settled if size else carried).add(at)
            elif part:
                continue
            elif at in pairs.away and not along and max(map(abs, shift)):
                carried.add(at)
                yield Change("own", at, pairs[at], [Fact("place", "", "")], shift=shift)
            elif size:
                yield self._resized(at, rows, size, shift, restless)
            elif along or max(map(abs, shift)) and at not in settled:
                carried.add(at)
                if not along:
                    yield Change("moved", at, pairs[at], shift=shift)

    def _resized(self, at: int, rows: tuple[Row, Row], size: tuple[float, float, float, float], shift: tuple[float, float], restless: set[int]) -> Change:
        """An element of another size, though nothing about itself was changed."""
        up, kids = self.new.kin[at].up, [kid for kid in self.below[at] if self.drawn(kid)]
        stirred = lambda one: one in restless or bool(self.size(one) or self.looks(one))
        change = Change("held", at, self.pairs[at], size=size, shift=shift)
        if not stirred(up) and not any(stirred(one) for one in self.below[up] if one != at) and at not in restless and not any(stirred(kid) or self.shift(kid) != shift for kid in kids):
            change.kind = "own"  # Nothing around it or in it says why: a picture of another size, or a typeface that sets wider.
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
