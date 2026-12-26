"""Say of a route whether its address is whole: its router was followed to one that the program starts, and nothing else is done with it.

`Hangers` knows the calls that were read. `Uses` follows a router through the project, and what it finds has to be those calls and no more."""

from __future__ import annotations

import contextlib
import functools
from pathlib import PurePosixPath
import re

from ..security import constants as _constants
from ..security import held_members as _held_members
from ..security import meanings as _meanings
from ..security import route_files as _route_files
from ..security import script_routes as _script_routes
from ..security.caller_checks import Door
from ..security.meanings import Unsure
from . import way_nest as _nest
from .way_hung import DEEP, Hung, On
from .way_lists import Lists
from .way_routers import MAKES, Made
from .way_rust import RustUses
from .way_uses import Uses

DECORATES = r"[\"'](?:@nestjs/|routing-controllers\b)"  # Whose addresses `nest` reads. A project's own `@RestController` can begin anywhere.
CLASS = re.compile(r"(?<![\w$.])class\s+(\w+)")
COPIES = re.compile(r"\.\s*route\s*\Z")


class Whole(Lists):
    """What hangs up the routers of a project, and whether that is all."""

    def whole(self, door: Door) -> bool:
        """Whether nothing stands in front of a route but what `addresses` says: its router was followed to one that the program starts."""
        code = self.sources.read(door.file)
        if door.opening is None and not door.file.endswith(".rs"):
            path = PurePosixPath(door.file)
            if path.suffix.lower() not in _route_files.JS or not _script_routes.BASE.search(code.bare):
                return not path.name.startswith("_") or "." in path.stem  # `pages/setup/_getServerSideProps.ts` belongs to a page that another file hands out. Not so Remix' `_auth.api.me.ts`.
            around = set(code.around(code.start(door.line)))
            held = next((match[1] for match in CLASS.finditer(code.bare) if _held_members.body_of(code, match.end()) in around), None)
            return not door.path.startswith("/") or self.nest.sure and held in self.nest.listed and held not in self._forgotten and self.on_top and all(re.search(rf"\bimport\s*\{{[^}}]*\b{match['kind']}\b[^}}]*\}}\s*from\s*{DECORATES}", code.text) for match in _script_routes.BASE.finditer(code.bare))
        return self._certain(door.file, code.start(door.line) if door.opening is None else door.opening)

    def _certain(self, file: str, at: int, on: str | None = None, seen: tuple[Hung, ...] = ()) -> bool:
        stands = self._on(file, at, on)
        held = [one for one in self._covering(file, at, stands) if one not in seen]
        word = self.routers.written(file, at) if on is None else on
        if len(seen) > DEEP or any(self._handed_on(file, at, word, one) for one in held) or not all(one.sure and not self._late(file, at, one) and self._certain(one.near, one.at, one.on, (*seen, one)) for one in held):
            return False
        if self.routers.tabled(file, at) or at in self.joins.get(file, ()):
            return self._answers(file, at, held)
        if held and stands.name and all(one.router != stands.name and self._on(one.near, one.at, one.on) == stands for one in held):
            return True  # These are groups of the same router, and what becomes of that has been asked where they stand. None hangs on itself: `app.use("/shop", shop.app)`
        if self.routers.default(file, word):
            return not held
        made = self.routers.maker(file, word, at)
        passed = self._known(made, bool(held)) if made and (held or not made.waits) else None
        return (passed is not None and {one for one in passed if self._counts(one[0], file)} <= {(one.near, one.given) for one in held}
                and (made.taken or all((one.near, one.given) in passed for one in held if one.given >= 0)))  # And not `shop.app`, read as the `app` of another.

    def _late(self, file: str, at: int, one: Hung) -> bool:
        """Whether a router gets here what stood not yet on it when it was hung up: `app.route("/shop", shop)` of Hono takes only the routes that are there."""
        code = self.sources.read(file)
        return (one.near == file and one.router is not None and one.at < at and COPIES.search(code.bare, max(0, one.at - 40), one.at) is not None and at > code.end(one.at)
                and _meanings.function_around(code, one.at) == _meanings.function_around(code, at))

    @functools.cached_property
    def _forgotten(self) -> set[str]:
        return _nest.forgotten(self.sources)

    @functools.cached_property
    def on_top(self) -> bool:
        """Whether each server on which controllers answer starts the program, and nothing puts an address in front of one."""
        scripts = {file: text for file, text in self.sources.code.items() if PurePosixPath(file).suffix.lower() in _route_files.JS}
        own, made, told = _nest.own_adapters(scripts.values()), [], []
        used = re.compile("|".join((*_nest.USED, *(rf"\b{name}\b" for name in sorted(own)))))
        for file in (file for file, text in scripts.items() if used.search(text)):
            code = self.sources.read(file)
            here, there = list(_nest.servers(code)), list(_nest.told(code, own))
            if len(here) + len(there) > _nest.MOST or here and self.modules.loaded(file):
                return False
            made += [(file, *one) for one in here]
            told += [(file, *one) for one in there]
        try:
            _nest.Served(self, made, self._certain).know()
        except Unsure:
            return False
        return all(self._told(*one) for one in told) and not any(
            _nest.ASKED.search(text) or _nest.OTHER.search(text) and any(_nest.OTHER.search(self.sources.read(file).bare, *one) for one in _nest.hanging(self.sources.read(file))) for file, text in scripts.items())

    def _told(self, file: str, start: int, end: int) -> bool:
        """Whether an adapter is told a server that starts the program, with no address in front, or none."""
        code = self.sources.read(file)
        if code.bare[start] == "{" or _route_files.MAKER.match(code.text, start):  # Its settings, or a server that nothing else has.
            return True
        if not (word := _nest.WRITTEN.fullmatch(code.bare, start, end)):
            return False
        on = self.routers.origin(file, word["name"], start)
        there = self.sources.read(on.file)
        value = _constants.value(there, on.place + len(on.name)) if on.place >= 0 else None
        return value is not None and there.bare[value] == "{" or self._certain(file, start, word["name"]) and not any(address.strip("/") for address in self.over(file, start, on=word["name"]))

    def _known(self, made: Made, hung: bool) -> set[tuple[str, int]] | None:
        """The files and places of the calls that hang up a router, None where not all is known that the program does with it."""
        if not hung and self.modules.loaded(made.file):
            return None  # `app.use("/" + name, require("./routes/" + name))` can hang it up.
        passed, used = self._walked(made, hung)
        return passed if hung or used or not self._started else None  # `export const old = new Hono()`, which no file takes

    @functools.cache
    def _walked(self, made: Made, hung: bool) -> tuple[set[tuple[str, int]] | None, bool]:
        """What `Uses` finds, None where the way is not known, and whether a script starts what it made, or does anything else with it."""
        way, passed = (RustUses if made.file.endswith(".rs") else Uses)(self, made, hung), None
        with contextlib.suppress(Unsure):
            passed = way.know()
        return passed, made.taken or way.used or PurePosixPath(made.file).suffix.lower() not in _route_files.JS

    @functools.cached_property
    def _started(self) -> bool:
        """Whether a script does anything with one of its applications but giving it routes. Where it does so with none, the others are no worse."""
        for file, text in self.sources.code.items():
            if PurePosixPath(file).suffix.lower() in _route_files.JS and MAKES.search(text):
                for match in _route_files.MADE.finditer(written := self.sources.read(file).text):
                    made = self.routers.made_at(file, _route_files.MAKER.search(written, match.start()).start(), match["name"] or "", match.start("name"))
                    if made and not made.waits and self._walked(made, bool(self._covering(file, made.start, On(file, made.name, made.place))))[1]:
                        return True
        return False
