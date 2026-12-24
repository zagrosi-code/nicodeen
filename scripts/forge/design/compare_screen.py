"""One screen at one width, before and now: two looks at each version, and what is different for certain."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable
from contextlib import closing
from dataclasses import dataclass, field
from functools import partial
from typing import Any, NamedTuple

from . import browser as _browser
from . import design_look as _look
from . import design_plan, element_match
from .compare_elements import Change, Fact, Moment, held_by, merged, under
from .compare_pixels import Box, Pictures, beside, holders
from .compare_visit import Visit, visit
from .compare_words import names, says

PLAIN = (".css", ".html", ".htm")  # Files that draw no picture.
# Facts that may differ between two visits to one version, and the properties by which scripts move and fade things.
RESTLESS = {"words", "there", "place", "picture", "lines", "transform", "translate", "rotate", "scale", "opacity", "inset", "clip-path", "filter"}
Unsteady = dict[int, set[str]]  # What differs about an element between two visits to one version, by its number.


class Mark(NamedTuple):
    """Where a change lies in the two pictures of a stop."""
    change: int
    before: Box | None
    now: Box | None


class Shot(NamedTuple):
    """The two pictures of one stop, for people."""
    before: bytes
    now: bytes
    marks: list[Mark]


@dataclass
class Told:
    """One change with what a reader needs to know of its element."""
    kind: str  # `own`, `then` or `moved`, as in `Change`.
    name: str
    says: str
    tag: str
    classes: str
    meant: bool
    facts: list[Fact]
    size: tuple[float, float, float, float] | None
    shift: tuple[float, float]


@dataclass
class Screen:
    """What became of a screen at one width."""
    state: str = "same"  # Or `changed`, `new`, `lost`, or `absent` from both versions.
    why: str = ""  # What keeps a lost or new one from being opened.
    looked: bool = True  # Whether the old version had to be opened at all.
    trouble: list[str] = field(default_factory=list)  # What is wrong with it now and was not before.
    changes: list[Told] = field(default_factory=list)
    unseen: int = 0  # Changes that no picture shows.
    unsteady: list[str] = field(default_factory=list)  # Elements that also differ between two visits to the same version.
    taller: int = 0
    shots: list[Shot] = field(default_factory=list)
    first: bytes = b""  # What it shows now as it opens.


@dataclass
class Apart:
    """What differs between two visits, and at which stops each part of it can be seen."""
    old: Visit
    new: Visit
    pairs: element_match.Pairs
    changes: list[Change] = field(default_factory=list)
    seen: dict[int, set[int]] = field(default_factory=dict)

    @classmethod
    def between(cls, pictures: Pictures, old: Visit, new: Visit, pairs: element_match.Pairs, files: Collection[str] | None = None) -> Apart:
        """Compare two visits. `files` are the changed ones that the new page asked for, where that is known."""
        found = cls(old, new, pairs)
        if [stop[:4] for stop in old.stops] == [stop[:4] for stop in new.stops] and list(old.rows.items()) == list(new.rows.items()) and old.kin == new.kin:
            return found
        moments = [Moment(old, new, pairs, old.at(stop), new.at(stop)) for stop in range(len(new.stops))]
        stirred = [moment for moment, was, now in zip(moments, old.stops, new.stops) if was.rows or now.rows]
        found.changes = merged([Moment(old, new, pairs, old.rows, new.rows).changes(), *(moment.changes() for moment in stirred)])
        found.seen = pictures.visible(old, new, moments, found.changes, files or ())
        if old.height != new.height or any(was.top != now.top for was, now in zip(old.stops, new.stops)):
            found._swept(files is None or any(not file.lower().endswith(PLAIN) for file in files))
        return found

    def _swept(self, redrawn: bool) -> None:
        """On a page of another length, what the scroll drives is at another point of its run. That follows from what made it longer, and is no change of its own.
        `redrawn` says whether a script or a picture may have changed, or only styles and the page itself."""
        def kind(seen: Visit, at: int) -> tuple[str, ...]:  # The words of a line that light up one by one are of one kind.
            up = seen.kin.get(seen.kin[at].up)
            return seen.kin[at].tag, *((up.tag, up.classes) if up else ())

        driven: list[dict[tuple[str, ...], set[str]]] = [defaultdict(set), defaultdict(set)]
        for seen, found in zip((self.old, self.new), driven):
            for at, facts in seen.driven().items():
                found[kind(seen, at)] |= facts

        def follows(change: Change, fact: Fact) -> bool:
            if fact.name == "picture":
                return not redrawn
            own = kind(self.new, change.now) if change.now is not None else kind(self.old, change.was)
            return all(fact.name in found[own] for found in driven)

        own = [change for change in self.changes if change.kind == "own"]
        if all(change.facts and all(follows(change, fact) for fact in change.facts) for change in own):
            return
        for change in own:
            if change.facts:
                facts = [fact for fact in change.facts if not follows(change, fact)]
                if not facts:
                    change.kind, facts = "then", [Fact("picture" if change.facts[0].name == "picture" else "scroll", "", "")]
                change.facts = facts

    def unsteady(self) -> Unsteady:
        """The same difference between two visits to one version is no change."""
        found: Unsteady = defaultdict(set)
        for change in self.changes:
            if change.kind == "held":
                continue
            facts = {fact.name for fact in change.facts} | ({"size"} if change.size else set()) | ({"place"} if any(change.shift) else set())
            if change.was is None:  # What came has no number in the first visit, but what holds it has.
                found[self.pairs.get(self.new.kin[change.now].up, -1)].add("inside")
            else:
                found[change.was] |= facts
                if "there" in facts:
                    found[self.old.kin[change.was].up].add("inside")
        return found


def _steady(apart: Apart, loose: tuple[Unsteady, Unsteady]) -> tuple[dict[int, Change], set[int]]:
    """The changes, by their place in the list, without what also differs from visit to visit, and those that lost something by it."""
    if not any(loose):
        return dict(enumerate(apart.changes)), set()
    sides = [(apart.old, loose[0], held_by(apart.old.kin)), (apart.new, loose[1], held_by(apart.new.kin))]
    kept, less = {}, set()
    for index, change in enumerate(apart.changes):
        own, around, near = set(), set(), set()
        for (seen, wild, below), at in zip(sides, (change.was, change.now)):
            above = [at, *holders(seen, at)] if at in seen.kin else []
            own |= wild.get(at, set())
            around |= set().union(*(wild.get(one, set()) for one in above))
            near |= around.union(*(wild.get(one, set()) for one in under(at, below) if at is not None))
        facts = [fact for fact in change.facts if fact.name not in own and not (fact.name == "there" and "inside" in around)
                 and not (fact.name == "picture" and near - {"place"}) and not (fact.name == "lines" and "size" in own)]
        size, shift = None if own & {"size", "inside"} else change.size, (0, 0) if "place" in around else change.shift
        if (facts, size, shift) != (change.facts, change.size, change.shift):
            less.add(index)
        if facts or size or change.kind == "moved" and any(shift):
            kept[index] = Change(change.kind, change.now, change.was, facts, size, shift)
    return kept, less


def _chosen(seen: dict[int, set[int]], most: int) -> list[int]:
    """The fewest stops that show every change, or most of them."""
    left, found = {index: stops for index, stops in seen.items() if stops}, []
    while left and len(found) < most:
        best = max({stop for stops in left.values() for stop in stops}, key=lambda stop: (sum(stop in stops for stops in left.values()), -stop))
        found.append(best)
        left = {index: stops for index, stops in left.items() if best not in stops}
    return sorted(found)


def compare(browser: _browser.Browser, old: str, new: str, size: _look.View, how: dict[str, Any], start: float, *, whole: bool, meant: str | None = None,
            files: Callable[[], list[str] | None] = lambda: None, sharp: int = 0, light: bytes | None = None) -> Screen | None:
    """Look at a screen in both versions. `files` gives, once the new one is loaded, the changed files that it asked for, where that is known. Up to `sharp` places of what
    changed come with pictures for people. In the dark, `light` is what it shows in the light: a screen that looks the same in both gives None."""
    look = partial(visit, browser, size=size, how=how, start=start, whole=whole, meant=meant)

    def reach(url: str, **more: Any) -> tuple[Visit | None, str]:
        try:
            seen = look(url, **more)
        except design_plan.LostStep as exc:
            return None, f"be reached: {exc}"
        return (seen, "") if seen.status < 400 else (None, f"be opened: the server answers {seen.status}")

    now, why = reach(new)
    first = now.stops[0].picture if now else b""
    if now and light is not None and first == light:
        return None
    changed = files() if now else None
    if changed == []:
        return Screen(looked=False, first=first)
    was, before = reach(old, places=(lambda seen: beside(seen, now, element_match.match(seen, now))) if now else None)
    if not now:
        return Screen("lost", f"can no longer {why}") if was else Screen("absent", f"cannot {why}")
    if not was:
        shown = look(new, places=lambda _: [now.stops[0].top], fine=[0]).stops[0].fine if sharp else b""
        return Screen("new", f"could not {before}", shots=[Shot(b"", shown, [])] if shown else [], first=first)
    again, loose, shown = [], ({}, {}), {}
    with closing(Pictures(browser, size)) as pictures:
        apart = Apart.between(pictures, was, now, element_match.match(was, now), changed)
        own = {index: at for index, at in apart.seen.items() if at and apart.changes[index].kind == "own"}
        stops, doubt = _chosen(own or apart.seen, sharp), _doubt(apart)
        if doubt or stops:
            at = range(len(now.stops)) if doubt else stops
            again = [look(url, places=lambda _, seen=seen: [seen.stops[stop].top for stop in at], fine=[at.index(stop) for stop in stops]) for url, seen in ((old, was), (new, now))]
            shown = {stop: tuple(seen.stops[at.index(stop)].fine for seen in again) for stop in stops}
        if doubt:
            loose = tuple(Apart.between(pictures, seen, other, element_match.match(seen, other)).unsteady() for seen, other in zip((was, now), again))
    screen = _told(apart, *_steady(apart, loose), shown)
    screen.first, screen.trouble = first, _trouble([was, *again[:1]], [now, *again[1:]], size)
    screen.state = "changed" if screen.changes or screen.trouble else "same"
    return screen


def _doubt(apart: Apart) -> bool:
    """Whether something differs that may do so from visit to visit: words, pictures, what comes and goes, or a complaint in the console. A colour that was edited does not.
    Where no picture shows any of it, one more look tells whether there is anything to say."""
    unseen = not any(apart.seen.values())
    return any(note not in apart.old.problems for note in apart.new.problems) or any(
        change.kind == "own" and (unseen or not change.facts or any(fact.name in RESTLESS for fact in change.facts)) or change.facts == [Fact("picture", "", "")] for change in apart.changes)


def _trouble(before: list[Visit], after: list[Visit], size: _look.View) -> list[str]:
    """What is wrong on every visit now, and was on none before."""
    was, now = before[0], after[0]
    found = [f"runs {now.width - size.width} px past the edge of its screen"] if now.width > size.width + 1 >= was.width else []
    return found + [f"logs {note}" for note in now.problems if all(note in seen.problems for seen in after) and not any(note in seen.problems for seen in before)]


def _told(apart: Apart, kept: dict[int, Change], less: set[int], pictures: dict[int, tuple[bytes, bytes]]) -> Screen:
    """The changes in the words of the page, and where they are in the pictures of each stop."""
    was, now, seen = apart.old, apart.new, apart.seen
    called, below = (names(was), names(now)), (held_by(was.kin), held_by(now.kin))
    screen = Screen(taller=now.height - was.height if was.stops[0].scale == now.stops[0].scale else 0)  # A phone makes a page higher that it shrinks.

    def told(change: Change) -> Told:
        side, at = (0, change.was) if change.now is None else (1, change.now)
        kin = (was, now)[side].kin[at]
        meant = kin.meant or change.was is not None and was.kin[change.was].meant
        return Told(change.kind, called[side](at), says((was, now)[side], at, below[side]), kin.tag, kin.classes, meant, change.facts, change.size, change.shift)

    numbers: dict[int, int] = {}
    for index, change in kept.items():
        if change.kind == "held":
            continue
        if change.kind == "moved" or seen.get(index):
            numbers[index] = len(screen.changes)
            screen.changes.append(told(change))
        else:
            screen.unseen += 1
    if not any(change.kind != "moved" for change in screen.changes):  # Nothing in sight is different.
        screen.changes.clear()
        numbers.clear()
    screen.unsteady = list(dict.fromkeys(told(apart.changes[index]).name for index in sorted(less) if apart.changes[index].kind != "held" and seen.get(index)))
    for stop, both in pictures.items():
        shown = [(index, kept[index]) for index in numbers if stop in seen.get(index, ())]
        if not shown:
            continue
        olds, news = was.at(stop), now.at(stop)
        marks = []
        for index, change in shown:
            rows = (olds.get(-1 if change.was is None else change.was), news.get(-1 if change.now is None else change.now))
            marks.append(Mark(numbers[index], *(view.box(row) if row and row.see == 2 else None for view, row in zip((was.stops[stop], now.stops[stop]), rows))))
        screen.shots.append(Shot(*both, marks))
    return screen
