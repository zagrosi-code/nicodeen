"""One screen at one width, before and now: two looks at each version, and what is different for certain."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any, NamedTuple

from . import browser as _browser
from . import design_look as _look
from . import design_plan, element_match
from .compare_elements import Change, Fact, Moment, held_by, merged, under
from .compare_pixels import FILMS, Box, Pictures, beside, holders, meets
from .compare_visit import Kin, Row, Stop, Visit, visit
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
    hidden: bool  # Whether it is on the page and out of sight in both versions, such as in a menu that is closed.
    facts: list[Fact]
    size: tuple[float, float, float, float] | None
    shift: tuple[float, float]


@dataclass
class Screen:
    """What became of a screen at one width."""
    state: str = "same"  # Or `changed`, `new`, `lost`, or `absent` from both versions.
    why: str = ""  # What keeps a lost or new one from being opened.
    once: str = ""  # What kept it from being looked at twice, so that nobody knows what differs from visit to visit.
    looked: bool = True  # Whether the old version had to be opened at all.
    failed: bool = False  # Whether the server fails at it in both versions.
    fits: int = 0  # Which of the selectors of what was meant to change fit something here, a bit for each.
    trouble: list[str] = field(default_factory=list)  # What is wrong with it now and was not before.
    changes: list[Told] = field(default_factory=list)
    unseen: int = 0  # Changes that no picture shows.
    unsteady: list[str] = field(default_factory=list)  # Elements that also differ between two visits to the same version.
    taller: int = 0
    shots: list[Shot] = field(default_factory=list)
    faces: tuple[int, int] = (0, 0)  # The same number for the same look, before and now.


@dataclass
class Apart:
    """What differs between two visits, and at which stops each part of it can be seen."""
    old: Visit
    new: Visit
    pairs: element_match.Pairs
    changes: list[Change] = field(default_factory=list)
    seen: dict[int, set[int]] = field(default_factory=dict)
    beyond: set[int] = field(default_factory=set)  # The changes that lie where no picture was taken.

    @classmethod
    def between(cls, pictures: Pictures, old: Visit, new: Visit, pairs: element_match.Pairs, files: Collection[str] | None = None) -> Apart:
        """Compare two visits. `files` are the changed ones that the new page asked for, where that is known."""
        found = cls(old, new, pairs)
        if [stop[:4] for stop in old.stops] == [stop[:4] for stop in new.stops] and list(old.rows.items()) == list(new.rows.items()) and old.kin == new.kin:
            return found
        moments = [Moment(old, new, pairs, old.at(stop), new.at(stop)) for stop in range(len(new.stops))]
        stirred = [moment for moment, was, now in zip(moments, old.stops, new.stops) if was.rows or now.rows]
        first = list(Moment(old, new, pairs, old.rows, new.rows).changes())
        # At the very top nothing has been scrolled yet.
        early = {(change.now, change.was, fact.name) for change in first for fact in change.facts} if old.stops[0].top == new.stops[0].top == 0 else set()
        found.changes = merged([first, *(moment.changes() for moment in stirred)])
        found.seen = pictures.visible(old, new, moments, found.changes, files)
        found.beyond = pictures.beyond(old, new, moments, found.changes, found.seen)
        if old.height != new.height or any(was.top != now.top for was, now in zip(old.stops, new.stops)):
            found._swept(files is None or old.scripts != new.scripts or any(not file.lower().endswith(PLAIN) for file in files), early)
        return found

    def _swept(self, redrawn: bool, early: Collection[tuple[int | None, int | None, str]]) -> None:
        """On a page of another length, what the scroll drives is at another point of its run. That follows from what made it longer, and is no change of its own.
        `redrawn` says whether a script or a picture may have changed, or only styles and the page itself, and `early` what differed before anything was scrolled."""
        def kind(seen: Visit, at: int) -> tuple[str, ...]:  # The words of a line that light up one by one are of one kind.
            up = seen.kin.get(seen.kin[at].up)
            return seen.kin[at].tag, *((up.tag, up.classes) if up else ())

        driven: list[dict[tuple[str, ...], set[str]]] = [defaultdict(set), defaultdict(set)]
        for seen, found in zip((self.old, self.new), driven):
            for at, facts in seen.driven().items():
                found[kind(seen, at)] |= facts

        def follows(change: Change, fact: Fact) -> bool:
            if (change.now, change.was, fact.name) in early:
                return False
            if fact == Fact("picture", "", ""):
                return not redrawn and self.new.kin[change.now].tag in FILMS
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

    def ends(self, size: _look.View, most: int) -> list[tuple[int, int]]:
        """Up to so many places, before and now, for pictures of what changed where no stop shows it, such as at the end of a page that became shorter."""
        found: list[tuple[int, int]] = []
        back = {was: at for at, was in self.pairs.items()}
        for change in (self.changes[index] for index in sorted(self.beyond)):
            side = int(change.now is not None)
            seen, other, pairs = (self.new, self.old, self.pairs) if side else (self.old, self.new, back)
            row = seen.rows.get(change.now if side else change.was)
            if len(found) >= most or not row or row.see != 2 or row.pin or any(place[side] <= row.y <= place[side] + size.height * 0.8 for place in found):
                continue
            top = max(0, min(round(row.y - size.height / 4), seen.height - size.height))
            there = beside(other, seen, pairs, [top])[0]
            found.append((there, top) if side else (top, there))
        return found

    def unsteady(self) -> Unsteady:
        """The same difference between two visits to one version is no change."""
        found: Unsteady = defaultdict(set)
        for change in self.changes:
            if change.kind == "held":
                continue
            facts = {fact.name for fact in change.facts} | ({"size"} if change.size else set()) | ({"place"} if any(change.shift) else set())
            if change.was is None:  # What came has no number in the first visit, but what holds it has.
                found[self.pairs.get(self.new.kin[change.now].up, -1)] |= {"inside", _sort(self.new.kin[change.now])}
            else:
                found[change.was] |= facts
                if "there" in facts:
                    found[self.old.kin[change.was].up] |= {"inside", _sort(self.old.kin[change.was])}
        return found

    def at_home(self) -> tuple[Unsteady, Unsteady]:
        """The elements of either version that say nothing new but the page's own address, which is another one for each version."""
        found: tuple[Unsteady, Unsteady] = defaultdict(set), defaultdict(set)
        for change in self.changes:
            if any(fact.name == "words" and fact.before.replace(self.old.host, "") == fact.now.replace(self.new.host, "") for fact in change.facts):
                for side, at in zip(found, (change.was, change.now)):
                    side[at] |= {"words", "size", "place", "picture"}
        return found


def _sort(kin: Kin) -> str:
    """What an element has in common with others that come and go in the same place."""
    return f"<{kin.tag} {kin.classes}>"


def _steady(apart: Apart, loose: tuple[Unsteady, Unsteady]) -> tuple[dict[int, Change], set[int]]:
    """The changes, by their place in the list, without what also differs from visit to visit, and those that lost something by it."""
    if not any(loose):
        return dict(enumerate(apart.changes)), set()
    sides = [(apart.old, loose[0], held_by(apart.old.kin)), (apart.new, loose[1], held_by(apart.new.kin))]
    back = {was: at for at, was in apart.pairs.items()}
    kept, less = {}, set()
    for index, change in enumerate(apart.changes):
        # What comes and goes there on other visits, in either version.
        kin = apart.new.kin[change.now] if change.now is not None else apart.old.kin[change.was]
        homes = (apart.pairs.get(kin.up), kin.up) if change.now is not None else (kin.up, back.get(kin.up))
        passing = _sort(kin) in set().union(*(wild.get(home, set()) for wild, home in zip(loose, homes)))
        own, around, near = set(), set(), set()
        for (seen, wild, below), at in zip(sides, (change.was, change.now)):
            above = [at, *holders(seen, at)] if at in seen.kin else []
            own |= wild.get(at, set())
            around |= set().union(*(wild.get(one, set()) for one in above))
            near |= around.union(*(wild.get(one, set()) for one in under(at, below) if at is not None))
        facts = [fact for fact in change.facts if fact.name not in own and not (fact.name == "there" and passing)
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


def compare(browser: _browser.Browser, old: str, new: str, size: _look.View, how: dict[str, Any], start: float, *, whole: bool, meant: Sequence[str] = (),
            files: Callable[[], list[str] | None] = lambda: None, sharp: int = 0, light: tuple[int, int] | None = None) -> Screen | None:
    """Look at a screen in both versions. `files` gives, once the new one is loaded, the changed files that it asked for, where that is known. Up to `sharp` places of what
    changed come with pictures for people. In the dark, `light` is how both look in the light: a screen that has no look for the dark in either gives None."""
    look = partial(visit, browser, size=size, how=how, start=start, whole=whole, meant=meant)

    def reach(url: str, **more: Any) -> tuple[Visit | None, str, int]:
        try:
            seen = look(url, **more)
        except design_plan.LostStep as exc:
            return None, f"be reached: {exc}", 0
        return (seen, "", 0) if seen.status < 400 else (None, f"be opened: the server answers {seen.status}", seen.status)

    now, why, answered = reach(new)
    if now and light and _face(now) == light[1] and _face(reach(old, places=lambda _: [now.stops[0].top])[0]) == light[0]:
        return None
    changed = files() if now else None
    if changed == []:
        return Screen(looked=False, faces=(0, _face(now)), fits=now.fits)
    was, before, once = reach(old, places=(lambda seen: beside(seen, now, element_match.match(seen, now), [stop.top for stop in now.stops])) if now else None)
    if not now:
        return Screen("lost", f"can no longer {why}", fits=was.fits) if was else Screen("absent", f"cannot {why}", failed=min(answered, once) >= 500)
    if not was:
        shown = reach(new, places=lambda _: [now.stops[0].top], fine=[0])[0] if sharp else None
        return Screen("new", f"could not {before}", shots=[Shot(b"", shown.stops[0].fine, [])] if shown else [], faces=(0, _face(now)), fits=now.fits)
    pictures = Pictures(browser, size)
    apart = Apart.between(pictures, was, now, element_match.match(was, now), changed)
    own = {index: at for index, at in apart.seen.items() if at and apart.changes[index].kind == "own"}
    stops, doubt = _chosen(own or apart.seen, sharp), _doubt(apart)
    at, ends = [*range(len(now.stops))] if doubt else stops, apart.ends(size, sharp - len(stops))
    again, missed = [], ""
    if at or ends:
        places = [[*(seen.stops[stop].top for stop in at), *(end[side] for end in ends)] for side, seen in enumerate((was, now))]
        fine = [*map(at.index, stops), *range(len(at), len(at) + len(ends))]
        looks = [reach(url, places=lambda _, tops=tops: tops, fine=fine) for url, tops in zip((old, new), places)]
        missed = next((lost for seen, lost, _ in looks if not seen), "")  # A step that deletes something can be taken once.
        again = [] if missed else [seen for seen, *_ in looks]
    loose = apart.at_home()
    if doubt and again:
        for wild, seen, other in zip(loose, (was, now), again):
            for number, facts in Apart.between(pictures, seen, other, element_match.match(seen, other)).unsteady().items():
                wild[number] |= facts
    shots = [(stop, *(seen.stops[at.index(stop)] for seen in again)) for stop in stops] + [(None, *(seen.stops[len(at) + number] for seen in again)) for number in range(len(ends))] if again else [
        (stop, was.stops[stop], now.stops[stop]) for stop in stops]
    screen = _told(apart, *_steady(apart, loose), shots, size)
    screen.faces, screen.fits, screen.trouble = (_face(was), _face(now)), was.fits | now.fits, _trouble([was, *again[:1]], [now, *again[1:]], size)
    screen.state, screen.once = "changed" if screen.changes or screen.trouble else "same", missed if doubt else ""
    return screen


def _face(seen: Visit | None) -> int:
    """The same number for the same look as a page opens: what is on the screen, and how all else would look."""
    return hash((seen.stops[0].picture, *seen.rows.items())) if seen else 0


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


def _told(apart: Apart, kept: dict[int, Change], less: set[int], shots: list[tuple[int | None, Stop, Stop]], size: _look.View) -> Screen:
    """The changes in the words of the page, and where they are in the pictures: of a stop, by its number, or of a place that none of them shows."""
    was, now, seen = apart.old, apart.new, apart.seen
    called, below = (names(was), names(now)), (held_by(was.kin), held_by(now.kin))
    screen = Screen(taller=now.height - was.height if was.stops[0].scale == now.stops[0].scale else 0)  # A phone makes a page higher that it shrinks.

    def told(index: int, change: Change) -> Told:
        side, at = (0, change.was) if change.now is None else (1, change.now)
        kin = (was, now)[side].kin[at]
        meant = bool(kin.meant or change.was is not None and was.kin[change.was].meant)
        hidden = index in apart.beyond and not any(row and row.see == 2 for row in (was.rows.get(change.was), now.rows.get(change.now)))
        return Told(change.kind, called[side](at), says((was, now)[side], at, below[side]), kin.tag, kin.classes, meant, hidden, change.facts, change.size, change.shift)

    numbers: dict[int, int] = {}
    for index, change in kept.items():
        if change.kind == "held":
            continue
        if change.kind == "moved" or seen.get(index) or index in apart.beyond:
            numbers[index] = len(screen.changes)
            screen.changes.append(told(index, change))
        else:
            screen.unseen += 1
    if not any(change.kind != "moved" for change in screen.changes):  # Nothing in sight is different.
        screen.changes.clear()
        numbers.clear()
    screen.unsteady = list(dict.fromkeys(told(index, apart.changes[index]).name for index in sorted(less) if apart.changes[index].kind != "held" and (seen.get(index) or index in apart.beyond)))
    for stop, *views in shots:
        sides: list[dict[int, Row]] = [seen.rows if stop is None else seen.at(stop) for seen in (was, now)]
        marks = []
        for index, number in numbers.items():
            rows = [side.get(at) for side, at in zip(sides, (kept[index].was, kept[index].now))]
            boxes = [view.box(row) if row and row.see == 2 else None for view, row in zip(views, rows)]
            if stop in seen.get(index, ()) if stop is not None else index in apart.beyond and any(box and meets(box, size) for box in boxes):
                marks.append(Mark(number, *boxes))
        if marks:
            screen.shots.append(Shot(*(view.fine or view.picture for view in views), marks))
    return screen
