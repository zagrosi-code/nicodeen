"""Which element of a page was which in an older version of it, whatever was renamed, wrapped, moved or put in between."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Hashable
from difflib import SequenceMatcher
import re

from .compare_visit import Kin, Visit

COUNTED = re.compile(r"\d{3,}|[:«]r|_r_")  # An id that a library counts out is another one after the next change.
ALIKE = 0.34  # Of the words, classes and parts of two elements, how much they share when one may be the other rewritten.
WIDE = 80  # Neighbours that are compared one by one; in a longer row only equal ones find each other.


class Pairs(dict[int, int]):
    """For each element of the new page that was there before, its number in the old one."""

    def __init__(self) -> None:
        super().__init__()
        self.away: set[int] = set()  # Those that stand among others now, or in another order.


class _Tree:
    """A page's elements, with what each holds."""

    def __init__(self, seen: Visit, known: dict[Hashable, int]):
        self.kin = seen.kin
        self.words = {at: row.words for stop in reversed(seen.stops) for at, row in stop.rows.items()} | {at: row.words for at, row in seen.rows.items()}
        self.below: dict[int, list[int]] = defaultdict(list)
        for at, kin in self.kin.items():
            self.below[kin.up].append(at)
        self.whole: dict[int, int] = {}  # The same number for the same element with the same things in it, in both pages.
        self.weighty: set[int] = set()  # Those that say something, by which they can be told from others.
        for at in reversed(self.kin):
            kids = self.below[at]
            self.whole[at] = known.setdefault((self.kin[at][1:6], self.words[at], tuple(self.whole[kid] for kid in kids)), len(known))
            if self.words[at] or self.kin[at].label or steady_id(self.kin[at]) or not self.weighty.isdisjoint(kids):
                self.weighty.add(at)

    def bag(self, at: int) -> Counter[str]:
        """What an element is made of."""
        found = Counter(self.kin[at].classes.split())
        waiting = [at]
        while waiting:
            one = waiting.pop()
            found.update(self.words[one].lower().split() + self.kin[one].label.lower().split())
            waiting += self.below[one]
            found.update(self.kin[kid].tag for kid in self.below[one])
        return found


def steady_id(kin: Kin) -> str:
    """The id an element keeps from one build to the next, or the one its tests know it by."""
    return kin.test or ("" if COUNTED.search(kin.id) else kin.id)


class _Match:
    def __init__(self, old: Visit, new: Visit):
        known: dict[Hashable, int] = {}
        self.old, self.new = _Tree(old, known), _Tree(new, known)
        self.now: dict[int, int] = {}  # By the element's number before.
        self.was = Pairs()  # By its number now.

    def pair(self, old: int, new: int) -> None:
        """Take two elements for the same one, and pair what they hold."""
        waiting = [(old, new)]
        while waiting:
            old, new = waiting.pop()
            if old in self.now or new in self.was:
                continue
            self.now[old], self.was[new] = new, old
            olds, news = self.old.below[old], self.new.below[new]
            if self.old.whole[old] == self.new.whole[new]:
                waiting += zip(olds, news)
            else:
                waiting += self.align([at for at in olds if at not in self.now], [at for at in news if at not in self.was])

    def key(self, tree: _Tree, at: int, level: int) -> Hashable:
        """What two neighbours must have in common, less at each level."""
        kin, words = tree.kin[at], tree.words[at]
        if level == 0:
            return tree.whole[at] if at in tree.weighty else None
        if level == 1:
            return (kin.tag, own) if (own := steady_id(kin)) else (kin.tag, kin.classes, kin.label, words) if words or kin.label else None
        if level == 2:
            return (kin.tag, kin.label, words) if words or kin.label else None
        return kin.tag, steady_id(kin), kin.classes

    def align(self, olds: list[int], news: list[int], level: int = 0) -> list[tuple[int, int]]:
        """Pair two rows of neighbours: the same ones first, then those left between them by less and less."""
        if not olds or not news:
            return []
        if level == 4:
            return self.alike(olds, news)
        keys = [[(level, at, side) if (key := self.key(tree, at, level)) is None else key for at in row] for side, (tree, row) in enumerate(((self.old, olds), (self.new, news)))]
        found, i, j = [], 0, 0
        # In a long list all rows may have the same key, and looking for the longest run among them would take minutes.
        alike = len({*keys[0], *keys[1]}) == 1
        for start, other, length in [(0, 0, min(len(olds), len(news)))] if alike else SequenceMatcher(None, *keys, autojunk=False).get_matching_blocks():
            found += self.align(olds[i:start], news[j:other], level + 1)
            found += zip(olds[start:start + length], news[other:other + length])
            i, j = start + length, other + length
        return found

    def alike(self, olds: list[int], news: list[int]) -> list[tuple[int, int]]:
        """Pair neighbours that were rewritten: the same tag in the same place, or much of the same in it."""
        def shape(tree: _Tree, at: int) -> tuple[str, ...]:
            return tree.kin[at].tag, *(tree.kin[kid].tag for kid in tree.below[at])

        if [shape(self.old, at) for at in olds] == [shape(self.new, at) for at in news]:
            return list(zip(olds, news))
        found, rest = [], news
        for old in olds if len(olds) <= WIDE and len(news) <= WIDE else []:
            bag = self.old.bag(old)
            for index, new in enumerate(rest):
                other = self.new.bag(new)
                if self.old.kin[old].tag == self.new.kin[new].tag and 2 * (bag & other).total() >= ALIKE * (bag.total() + other.total()):
                    found.append((old, new))
                    rest = rest[index + 1:]
                    break
        return found

    def rejoin(self) -> None:
        """Find what went to another place: with all that is in it, by its name, or by its words; then the boxes around what was found."""
        for level in (0, 1, 2):
            places: list[dict[Hashable, list[int]]] = [defaultdict(list), defaultdict(list)]
            for tree, found in zip((self.old, self.new), places):
                for at in tree.kin:
                    if (key := self.key(tree, at, level)) is not None:
                        found[key].append(at)
            for key, news in places[1].items():
                # A button that every row has did not move from a row that went to one that came: all that have this key are away from their places, or none.
                olds = places[0].get(key, [])
                if len(olds) == len(news) and self.now.keys().isdisjoint(olds) and self.was.keys().isdisjoint(news):
                    self.was.away.update(news)
                    for old, new in zip(olds, news):
                        self.pair(old, new)
        for new in reversed(self.new.kin):
            if new not in self.was:
                homes = Counter(self.old.kin[self.was[kid]].up for kid in self.new.below[new] if kid in self.was)
                if homes and (old := homes.most_common(1)[0][0]) in self.old.kin and old not in self.now:
                    self.pair(old, new)


def match(old: Visit, new: Visit) -> Pairs:
    """Find each element of the new page in the old one."""
    pages = _Match(old, new)
    for one, two in pages.align(pages.old.below[-1], pages.new.below[-1]):
        pages.pair(one, two)
    pages.rejoin()
    return pages.was
