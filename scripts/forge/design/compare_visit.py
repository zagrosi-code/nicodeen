"""One visit to one version of a page: what it shows at each stop of the scroll, as a list of its elements and as a picture."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from . import browser as _browser
from . import design_look as _look
from . import design_plan, page_script
from .held_page import HeldPage

SEEN, SEEN_SHA256 = "design_seen.js", "3a35735196a2ac2948cb1335e4e6008fab3e97c650a030acc0808f91dc3484ce"
ENTRANCE, REST, PASS = 2000, 700, 100  # Milliseconds a page lives as it opens, at each stop, and at each step of the first read-through.
LONGEST = 40_000  # Pixels that are read through before the first stop.


class Kin(NamedTuple):
    """What an element is, whichever way it looks."""
    up: int  # The number of the element that holds it.
    tag: str
    id: str
    test: str
    classes: str
    label: str
    meant: bool


class Row(NamedTuple):
    """What an element looks like at one moment. Places are pixels from the top of the page, or of the screen for what stays put while it scrolls."""
    see: int  # 2 in sight, 1 cut off by a box around it, 0 not drawn.
    pin: int
    x: float
    y: float
    w: float
    h: float
    lines: int
    look: tuple[str, ...]
    words: str


class Stop(NamedTuple):
    top: float
    scale: float  # Pixels of the picture to one of the page. A phone shrinks a page that is wider than its screen.
    rows: dict[int, Row]  # Of those in sight that are not as they were when the page was first read.
    picture: bytes
    fine: bytes = b""  # The same picture for people, in more pixels.

    def box(self, row: Row) -> tuple[float, float, float, float]:
        """Where an element lies in the picture."""
        return tuple(value * self.scale for value in (row.x, row.y - (0 if row.pin else self.top), row.w, row.h))


@dataclass
class Visit:
    names: list[list[str]] = field(default_factory=list)  # Of what a look holds: inherited, its own, and lengths as they are written.
    kin: dict[int, Kin] = field(default_factory=dict)
    rows: dict[int, Row] = field(default_factory=dict)
    looks: list[tuple[str, ...]] = field(default_factory=list)
    stops: list[Stop] = field(default_factory=list)
    width: int = 0
    height: int = 0
    status: int = 200  # What the server answered.
    problems: list[str] = field(default_factory=list)  # What the console says.

    def read(self, page: HeldPage, meant: str | None) -> tuple[float, float, dict[int, Row]]:
        """Where the page is, how large it is shown, and the rows that are new since it was first read."""
        got = page.evaluate(page_script.read(SEEN, SEEN_SHA256), meant)
        self.names = got["names"]
        self.looks += map(tuple, got["looks"])
        self.kin.update((at, Kin(*about)) for at, *about in got["kin"])
        rows = {at: Row(*seen, self.looks[look], words) for at, *seen, look, words in got["rows"]}
        if not self.rows:
            self.rows, self.width, self.height = rows, got["width"], got["height"]
        return got["top"], got["scale"], rows

    def at(self, stop: int) -> dict[int, Row]:
        """Every element as it was at one stop."""
        return {**self.rows, **self.stops[stop].rows}

    def driven(self) -> dict[int, set[str]]:
        """What the scroll drives: the properties of each element that are not the same at every stop, `words`, and `there` for what comes and goes."""
        names, found = [name for part in self.names for name in part], defaultdict(set)
        for stop in self.stops:
            for at, row in stop.rows.items():
                first = self.rows.get(at)
                if first is None or bool(first.see) != bool(row.see):
                    found[at].add("there")
                if first and first.words != row.words:
                    found[at].add("words")
                if first and first.look != row.look:
                    found[at] |= {name for name, before, now in zip(names, first.look, row.look) if before != now}
        return found


def _go(page: HeldPage, top: int, ms: float = REST) -> None:
    page.evaluate(_look.MOVE, top)
    page.advance(ms)


def visit(browser: _browser.Browser, url: str, size: _look.View, how: dict[str, Any], start: float, *, whole: bool = True, meant: str | None = None,
          places: Callable[[Visit], Iterable[int]] | None = None, fine: Collection[int] = ()) -> Visit:
    """Read a page as `design look` does: the whole of it, or only the screen a state leads to, or at the `places` found for what it holds.
    At the stops numbered in `fine`, a sharper picture is taken too."""
    seen, page = Visit(), HeldPage(browser, start)
    try:
        page.viewport(size.width, size.height, touch=size.touch)
        design_plan.ready(page, how)
        page.open(url, 30 if _look.LOCAL.match(url) else 10)
        page.advance(ENTRANCE)
        if whole:  # Lazy pictures load and reveals run, so that what follows is the page as it stays.
            opened = page.evaluate(_look.PLACE)
            for top in range(0, min(_look.height(page), LONGEST), round(size.height * 0.7)):
                _go(page, top, PASS)
            _go(page, opened)
        design_plan.reach(page, how)
        page.advance(REST)
        seen.read(page, meant)
        for number, _ in enumerate(_stops(page, size, whole, places and places(seen))):
            page.ready()
            seen.stops.append(Stop(*seen.read(page, meant), page.capture(), page.capture(kind="webp", scale=2 if size.touch else 1.5) if number in fine else b""))
        asked = [event["response"]["status"] for event in page.events("Network.responseReceived") if event.get("type") == "Document" and event.get("frameId") == page.target]
        seen.status, home = asked[-1] if asked else 200, urlsplit(url)
        seen.problems = [note.replace(f"{home.scheme}://{home.netloc}", "") for note in page.problems()]
        return seen
    except design_plan.LostStep as exc:
        exc.width = size.width
        raise
    finally:
        page.close()


def _stops(page: HeldPage, size: _look.View, whole: bool, places: Iterable[int] | None) -> Iterator[int]:
    """Bring the page to each place in turn."""
    if places is None:
        yield from _look.walk(page, size, lambda _, top, __: _go(page, top)) if whole else [page.evaluate(_look.PLACE)]
        return
    for top in places:
        if top != page.evaluate(_look.PLACE):
            _go(page, top)
        yield top
