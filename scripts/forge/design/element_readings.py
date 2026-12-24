"""Two readings of a page side by side: how each element was and is, what came and went, and what was stirred by something around it."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterator
from functools import cached_property
import re

from .compare_visit import Kin, Row, Visit
from .element_match import Pairs

PIXELS = re.compile(r"-?\d+(?:\.\d+)?(?=px)")
ONE = 0.9  # Pixels from which a move or another size is worth a word.
LITTLE = 0.02  # Pixels below which there is none: a box is read to a hundredth.
# Properties by which an element only paints itself. No other lies elsewhere for them, nor do its words.
PAINTED = {"color", "text-shadow", "text-decoration", "text-underline-offset", "background-color", "background-image", "border-radius", "outline", "box-shadow", "opacity", "filter", "backdrop-filter", "mix-blend-mode",
           "clip-path", "mask-image", "z-index", "object-fit", "object-position", "accent-color", "color-scheme", "transform", "translate", "rotate", "scale", "ink", "title"}
PLACED = ("position", "transform", "translate", "rotate", "scale", "filter", "backdrop-filter")  # By which an element is the box that others in it are placed in by hand.
LINES = {"border", "outline", "column-rule", "text-decoration"}  # Which name the colour of the text where they have it.
DRAWN = {"img", "svg", "canvas", "video", "iframe", "object", "embed", "input", "select", "textarea", "meter", "progress"}
# What an element shows of itself, however empty it is, and the value that shows nothing.
PAINTS = {"background-color": "rgba(0, 0, 0, 0)", "background-image": "none", "border": "none", "box-shadow": "none", "outline": "none", "backdrop-filter": "none"}

Size = tuple[float, float, float, float]  # Width and height before and now.


def under(at: int, below: dict[int, list[int]], among: Collection[int] | None = None) -> Iterator[int]:
    """An element and all that is in it, or `among` these, in the order of the page."""
    waiting = [at]
    while waiting:
        yield (one := waiting.pop())
        kids = below.get(one, [])
        waiting += reversed(kids if among is None else [kid for kid in kids if kid in among])


def same_ink(before: str, now: str, parts: bool) -> bool:
    """Whether a drawing has the ink it had: its own, or as before that of the text around it. An icon may have the colour of the text by chance. Where it has the `parts` it had, each has its own,
    and else, as a script drew it anew, all of them together have the same."""
    return any(a == b or not parts and a.partition("+")[0] == b.partition("+")[0] for a, b in zip(before.split("/"), now.split("/")))


def _spelt(name: str, value: str, ink: str) -> str:
    """A value with the colour that it says it has from the text, as somebody may have written that colour and only the text got another."""
    return f"{value} {ink}" if name == "text-decoration" and value != "none" and not value.endswith(")") else value.replace("currentcolor", ink)


def held_by(kin: dict[int, Kin]) -> dict[int, list[int]]:
    """What each element holds."""
    found: dict[int, list[int]] = defaultdict(list)
    for at, one in kin.items():
        found[one.up].append(at)
    return found


class Readings:
    """How every element was read in both versions, as they were at one moment."""

    def __init__(self, old: Visit, new: Visit, pairs: Pairs, olds: dict[int, Row], news: dict[int, Row], screens: tuple[tuple[float, float], ...] = ()):
        self.old, self.new, self.pairs, self.olds, self.news = old, new, pairs, olds, news
        self.screens = screens  # From where to where a reader sees either page, if this is a stop and not the whole of it.
        self.now = {was: at for at, was in pairs.items()}
        self.names = tuple(name for part in new.names for name in part)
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
            old, new, self._looks[at] = self.olds.get(self.pairs.get(at, -1)), self.news.get(at), {}
            if old and new and old.look != new.look:
                (ink, drawn), (inked, redrawn) = ([row.look[self.names.index(name)] for name in ("color", "picture")] for row in (old, new))
                self._looks[at] = {name: (a, b) for name, a, b in zip(self.names, old.look, new.look)
                                   if a != b and not (same_ink(a, b, drawn == redrawn) if name == "ink" else name in LINES and _spelt(name, a, ink) == _spelt(name, b, inked))}
        return self._looks[at]

    def look(self, at: int, name: str) -> str:
        return self.news[at].look[self.names.index(name)]

    def reworded(self, at: int) -> bool:
        old, new = self.olds.get(self.pairs.get(at, -1)), self.news.get(at)
        return bool(old and new) and old.words != new.words

    def home(self, at: int) -> int:
        """The nearest that holds an element and did so before, whatever was put between the two."""
        while (at := self.new.kin[at].up) in self.new.kin and at not in self.pairs:
            pass
        return at

    def ratio(self, at: int) -> float:
        """By how much the type of an element is larger than it was."""
        before, now = (float(size.removesuffix("px")) for size in self.looks(at).get("font-size", ("1px", "1px")))
        return now / before if before else 1

    def shift(self, at: int) -> tuple[float, float]:
        """How far it lies from where it was, as far as it is still there."""
        if not (rows := self.drawn(at)) or rows[0].see == 3 or rows[1].see == 3:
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

    def free(self, at: int) -> bool:
        """Whether an element is placed by hand, so that nothing makes way for it."""
        return self.look(at, "position") in ("absolute", "fixed")

    def _beside(self, side: int, at: int, step: int) -> Row | None:
        """What one version draws right before an element, or after it, outside of the boxes that only this version has around it."""
        kin, below, rows, known = ((self.old.kin, self.held, self.olds, self.now), (self.new.kin, self.below, self.news, self.pairs))[side]
        while at in kin:
            row = below[kin[at].up]
            for one in row[row.index(at) + 1:] if step > 0 else row[:row.index(at)][::-1]:
                if (found := rows.get(one)) and found.see and kin[one].tag[0] != ":" and found.look[self.names.index("position")] not in ("absolute", "fixed"):
                    return found
            if (at := kin[at].up) in known:
                break
        return None

    def stayed(self, at: int) -> bool:
        """Whether an element with other boxes around it lies as far as before from where that begins which holds them all, or from what stands before it there. Where that has other room now, it may
        be as far from the middle as before, or from the end of a line."""
        rows, holds = self.drawn(at), self.drawn(self.home(at))
        before, behind = ([self._beside(side, one, step) for side, one in enumerate((self.pairs[at], at))] for step in (-1, 1))
        if not rows or not holds:
            return False
        for start, long in ((2, 4), (3, 5)):  # Across, and down.
            near, around = ([(row[start], row[start] + row[long]) for row in both] for both in (rows, holds))
            far = [[a[0] - b[0] for a, b in zip(near, around)]] + ([[a[0] - b[start] - b[long] for a, b in zip(near, before)]] if all(before) else [])
            if abs(holds[0][long] - holds[1][long]) >= ONE:
                far.append([(sum(a) - sum(b)) / 2 for a, b in zip(near, around)])
                if long == 4:
                    far += [[b[1] - a[1] for a, b in zip(near, around)]] + ([[b[start] - a[1] for a, b in zip(near, behind)]] if all(behind) else [])
            if all(abs(was - now) >= ONE for was, now in far):
                return False
        return True

    # ---- What came and went.

    def paints(self, seen: Visit, row: Row | None, at: int) -> bool:
        """Whether an element shows something of its own, and does not only hold others."""
        if not row or not row.see:
            return False
        look = dict(zip(self.names, row.look))
        return bool(row.words) or seen.kin[at].tag in DRAWN or any(look[name] != blank for name, blank in PAINTS.items())

    def _spaces(self, seen: Visit, row: Row | None, at: int) -> bool:
        """Whether an element without anything in it keeps others apart."""
        return bool(row) and row.see == 2 and min(row.w, row.h) >= ONE and row.look[self.names.index("position")] not in ("absolute", "fixed") and seen.kin[at].tag[0] != ":"

    def _outermost(self, seen: Visit, rows: dict[int, Row], chosen: set[int], below: dict[int, list[int]]) -> Iterator[int]:
        """The elements that show something, or are there for the room they take up, and that nothing else holds which came or went with them."""
        for at in seen.kin:
            if at in chosen and seen.kin[at].up not in chosen:
                inside = [*under(at, below)]
                if any(self.paints(seen, rows.get(one), one) for one in inside if one in chosen) or chosen.issuperset(inside) and self._spaces(seen, rows.get(at), at):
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
    def passers(self) -> tuple[list[int], list[int]]:
        """What came and what went in sight, by its outermost elements."""
        came, went = self.passed
        return [*self._outermost(self.new, self.news, came, self.below)], [*self._outermost(self.old, self.olds, went, self.held)]

    @cached_property
    def visited(self) -> set[int]:
        """What holds something that came, went or changed its place in sight."""
        (came, went), away = self.passers, self.pairs.away
        return {self.new.kin[at].up for at in (*came, *away)} | {self.now.get(self.old.kin[at].up, -1) for at in (*went, *(self.pairs[at] for at in away))}

    @cached_property
    def restless(self) -> set[int]:
        """What came, and what holds something that came or went: it has a reason to change."""
        came, went = self.passed
        return came | {self.new.kin[at].up for at in came} | {self.now[up] for at in went if (up := self.old.kin[at].up) in self.now}

    @cached_property
    def ranks(self) -> tuple[dict[int, tuple[int, ...]], ...]:
        """The place of each element among others and among how many, and the same for those that are drawn: a rule may count either."""
        found: tuple[dict[int, tuple[int, ...]], ...] = {}, {}
        for ranks, seen, rows, below in zip(found, (self.old, self.new), (self.olds, self.news), (self.held, self.below)):
            for kids in below.values():
                real = [at for at in kids if not seen.kin[at].tag.startswith("::")]
                for some in (real, [at for at in real if (row := rows.get(at)) and row.see]):
                    ranks.update((at, (*ranks.get(at, ()), place, len(some))) for place, at in enumerate(some))
        return found

    # ---- What was stirred.

    def stirred(self, at: int) -> bool:
        return at in self.restless or self.reworded(at) or bool(self.size(at) or self.looks(at).keys() - PAINTED)

    def _bounds(self, at: int, free: bool) -> bool:
        """Whether what is in an element goes by the room there, and no longer by what is around: of what is placed by hand only if the element is so itself, or was turned."""
        return any(self.look(at, name) not in ("static", "none") for name in PLACED) if free else self.look(at, "display") not in ("inline", "contents")

    def pressed(self, at: int) -> bool:
        """Whether the box that an element goes by takes up other room, or something on the way there or beside that does."""
        kin, free = self.new.kin, self.free(at)
        while (up := kin[at].up) in kin:
            if self.stirred(up) or any(self.stirred(one) for one in self.below[up] if one != at and not (one in self.news and self.free(one))):
                return True
            if self._bounds(up, free):
                break
            at = up
        return False

    def prompted(self, at: int, words: bool = False) -> bool:
        """Whether something around an element or in it says why it has another size, or why its `words` lie elsewhere on their lines."""
        kin, up, shift, rows = self.new.kin, self.new.kin[at].up, self.shift(at), self.drawn(at)
        if at == self.root:  # The page ends below all that is in it, and a margin or a float may reach out of what holds it.
            return any(self.stirred(one) for one in kin if one != at) or bool(self.looks(at).keys() - PAINTED)
        if at in self.restless or self.looks(at).keys() - PAINTED or any(self.stirred(kid) or self.shift(kid) != shift for kid in self.below[at] if self.drawn(kid) and not self.free(kid)):
            return True
        # On a line as long as before, words break elsewhere only for what is in it or floats, or where a column ends.
        words = words or bool(rows) and rows[0].lines != rows[1].lines and abs(rows[0].w - rows[1].w) < ONE
        apart = up in kin and self.look(up, "column-count") == self.look(up, "column-width") == "auto" and self.look(at, "display") != "inline"
        if not (apart and words) and self.pressed(at):
            return True
        one = at
        while (up := kin[one].up) in kin:
            if any(other != one and other in self.news and self.look(other, "float") != "none" and self.stirred(other) for other in self.below[up]):
                return True
            one = up
        return False
