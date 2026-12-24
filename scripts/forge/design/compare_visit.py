"""One visit to one version of a page: what it shows at each stop of the scroll, as a list of its elements and as a picture."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from functools import reduce
from operator import or_
import re
from typing import Any, NamedTuple
from urllib.parse import unquote, urlsplit

from ..core import redaction
from . import browser as _browser
from . import design_look as _look
from . import design_plan, page_script
from .held_page import HeldPage

SEEN, SEEN_SHA256 = "design_seen.js", "3934efec0eaaf75a2ee826cd3e27d53b8e79c73c36711206d713d079fdcdc75d"
ENTRANCE, REST, PASS = 2000, 700, 100  # Milliseconds a page lives as it opens, at each stop, and at each step of the first read-through.
QUERY = re.compile(r"""((?:https?:/)?/[^\s?#"']*)\?[^\s)"']+""")
PLACE = re.compile(r":\d+(?::\d+)?\b")  # Of a line in a script.
LONGEST = 40_000  # Pixels that are read through before the first stop.
ROUND = 8  # The read-through takes a multiple of so many steps, for what moves by the clock is elsewhere after one step more, on a page that is only a little longer.


def server_path(address: str) -> str:
    """Where a picture lies on its server. A page may give an address that is none."""
    try:
        return unquote(urlsplit(address).path)
    except ValueError:
        return ""


def clean(words: str) -> str:
    """Words of a page as an answer may hold them. What follows the question mark of an address may be a key, or another number on each visit."""
    return redaction.redact(QUERY.sub(r"\1", words))


class Kin(NamedTuple):
    """What an element is, whichever way it looks."""
    up: int  # The number of the element that holds it.
    tag: str
    id: str
    test: str
    classes: str
    label: str
    meant: int  # Which of the selectors of what was meant to change fit it or what holds it, a bit for each.


class Row(NamedTuple):
    """What an element looks like at one moment. Places are pixels from the top of the page, or of the screen for what stays put while it scrolls."""
    see: int  # 2 in sight, 1 cut off by a box around it, 0 not drawn.
    pin: int
    x: float
    y: float
    w: float
    h: float
    lines: int
    laid: str  # Where its own words lie in its box: the same for the same places.
    sums: str  # The lengths that stand on the element itself, where a script puts those it works out, and not in a style sheet.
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
    base: str = ""  # What the version's address has after its host, where it lies below a path.
    host: str = ""  # And with that host.
    scripts: str = ""  # The same for two pages whose own scripts are the same.
    problems: dict[str, str] = field(default_factory=dict)  # What the console says, by the words that stay the same when a script grows by a line.
    missed: dict[str, bool] = field(default_factory=dict)  # What the page asked its own server for in vain, and whether it is a style or a script.

    @property
    def fits(self) -> int:
        """Which of those selectors fit an element here."""
        return reduce(or_, (one.meant for one in self.kin.values()), 0)

    def read(self, page: HeldPage, meant: Sequence[str]) -> tuple[float, float, dict[int, Row]]:
        """Where the page is, how large it is shown, and the rows that are new since it was first read."""
        got = page.evaluate(page_script.read(SEEN, SEEN_SHA256), list(meant), self.base)
        self.names = got["names"]
        self.looks += map(tuple, got["looks"])
        self.kin.update((at, Kin(*about)) for at, *about in got["kin"])
        rows = {at: Row(*seen, self.looks[look], words) for at, *seen, look, words in got["rows"]}
        if not self.rows:
            self.rows, self.width, self.height, self.scripts = rows, got["width"], got["height"], got["scripts"]
        return got["top"], got["scale"], rows

    def at(self, stop: int) -> dict[int, Row]:
        """Every element as it was at one stop."""
        return {**self.rows, **self.stops[stop].rows}

    def driven(self) -> dict[int, set[str]]:
        """What the scroll drives: the properties of each element that are not the same at every stop, `words`, `there` for what comes and goes, and `new` for what was not on the page before."""
        names, found, known = [name for part in self.names for name in part], defaultdict(set), dict(self.rows)
        for stop in self.stops:
            for at, row in stop.rows.items():
                first = known.setdefault(at, row)
                if at not in self.rows:
                    found[at].add("new")
                if bool(first.see) != bool(row.see):
                    found[at].add("there")
                if first.words != row.words:
                    found[at].add("words")
                if first.look != row.look:
                    found[at] |= {name for name, before, now in zip(names, first.look, row.look) if before != now}
        return found


def _go(page: HeldPage, top: int, ms: float = REST) -> None:
    page.evaluate(_look.MOVE, top)
    page.advance(ms)


def visit(browser: _browser.Browser, site: str, size: _look.View, how: dict[str, Any], start: float, *, path: str = "", whole: bool = True, meant: Sequence[str] = (),
          places: Callable[[Visit], Iterable[int]] | None = None, fine: Collection[int] = ()) -> Visit:
    """Read the page that lies at `path` below the address of a version, as `design look` does: the whole of it, or only the screen a state leads to,
    or at the `places` found for what it holds. At the stops numbered in `fine`, a sharper picture is taken too."""
    url, home, page = f"{site}{path}", urlsplit(site), HeldPage(browser, start)
    base = home.path if path else ""
    seen = Visit(base=base, host=f"{home.netloc}{base}")
    try:
        page.viewport(size.width, size.height, touch=size.touch)
        design_plan.ready(page, how)
        try:
            page.open(url, 30 if _look.LOCAL.match(url) else 10)
        except _browser.Unreachable:
            if (answered := _status(page)) < 400:
                raise
            seen.status = answered  # With nothing but that, so the browser shows a page of its own.
            return seen
        page.advance(ENTRANCE)
        if whole:  # Lazy pictures load and reveals run, so that what follows is the page as it stays.
            opened, step = page.evaluate(_look.PLACE), round(size.height * 0.7)
            turns = -(-min(_look.height(page), LONGEST) // step)
            for turn in range(turns + -turns % ROUND):
                _go(page, min(turn, turns - 1) * step, PASS)
            _go(page, opened)
        design_plan.reach(page, how)
        page.advance(REST)
        seen.read(page, meant)
        for number, _ in enumerate(_stops(page, size, whole, places and places(seen))):
            picture = page.picture()
            seen.stops.append(Stop(*seen.read(page, meant), picture, page.capture(kind="webp", scale=2 if size.touch else 1.5) if number in fine else b""))
        seen.status = _status(page) or 200
        for note in page.problems():
            said, *frames = clean(note.replace(f"{home.scheme}://{seen.host}", "").replace(f"{home.scheme}://{home.netloc}", "")).split("\n")
            seen.problems.setdefault(PLACE.sub("", said), " ".join([said, *(frame.strip() for frame in frames[:1] if frame.strip().startswith("at "))]))
        seen.missed = _missed(page, home.netloc)
        return seen
    except design_plan.LostStep as exc:
        exc.width = size.width
        raise
    finally:
        page.close()


def _status(page: HeldPage) -> int:
    """What the server answered to the page's address, or to the one it went on to."""
    asked = [event["response"]["status"] for event in page.events("Network.responseReceived") if event.get("type") == "Document" and event.get("frameId") == page.target]
    return asked[-1] if asked else 0


def _missed(page: HeldPage, host: str) -> dict[str, bool]:
    """The files that a page asked its own server for and did not get. One that knows a single page answers with that one for whatever it lacks."""
    found = {}
    for event in page.events("Network.responseReceived"):
        answer, kind = event["response"], event.get("type")
        if urlsplit(answer["url"]).netloc == host and kind != "Document" and (answer["status"] >= 400 or kind in ("Stylesheet", "Script", "Image", "Font") and answer.get("mimeType") == "text/html"):
            found[server_path(answer["url"])] = kind in ("Stylesheet", "Script")
    return found


def _stops(page: HeldPage, size: _look.View, whole: bool, places: Iterable[int] | None) -> Iterator[int]:
    """Bring the page to each place in turn."""
    if places is None:
        yield from _look.walk(page, size, lambda _, top, __: _go(page, top)) if whole else [page.evaluate(_look.PLACE)]
        return
    for number, top in enumerate(places):
        if number or top != page.evaluate(_look.PLACE):  # As much time as in the other version, also where this one has no further to go.
            _go(page, top)
        yield top
