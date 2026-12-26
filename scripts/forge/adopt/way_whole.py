"""Say of a route whether its address is whole: its router was followed to one that the program starts, and nothing else is done with it.

`Hangers` knows the calls that were read. `Uses` follows a router through the project, and what it finds has to be those calls and no more."""

from __future__ import annotations

from collections import defaultdict
import functools
from pathlib import PurePosixPath
import re

from ..security import constants as _constants
from ..security import held_members as _held_members
from ..security import module_files as _module_files
from ..security import route_files as _route_files
from ..security import script_routes as _script_routes
from ..security.caller_checks import Door
from ..security.meanings import Unsure
from . import way_nest as _nest
from .way_hung import Hangers, Hung
from .way_routers import ROOT, Made
from .way_rust import RustUses
from .way_uses import Uses

DECORATES = r"[\"'](?:@nestjs/|routing-controllers\b)"  # Whose addresses `nest` reads. A project's own `@RestController` can begin anywhere.
CLASS = re.compile(r"(?<![\w$.])class\s+(\w+)")
SPELLED = re.compile(r"[\"']((?:\w+\.)*\w+)[\"']")


class Whole(Hangers):
    """What hangs up the routers of a project, and whether that is all."""

    def whole(self, door: Door) -> bool:
        """Whether nothing stands in front of a route but what `addresses` says: its router was followed to one that the program starts."""
        code = self.sources.read(door.file)
        if door.opening is None and not door.file.endswith(".rs"):
            path = PurePosixPath(door.file)
            if path.suffix.lower() not in _route_files.JS or not _script_routes.BASE.search(code.bare):
                return not path.name.startswith("_")  # `pages/setup/_getServerSideProps.ts` belongs to a page that another file hands out.
            around = set(code.around(code.start(door.line)))
            held = next((match[1] for match in CLASS.finditer(code.bare) if _held_members.body_of(code, match.end()) in around), None)
            return not door.path.startswith("/") or self.nest.sure and held in self.nest.listed and self._on_top and all(re.search(rf"\bimport\s*\{{[^}}]*\b{match['kind']}\b[^}}]*\}}\s*from\s*{DECORATES}", code.text) for match in _script_routes.BASE.finditer(code.bare))
        return self._certain(door.file, code.start(door.line) if door.opening is None else door.opening)

    def _certain(self, file: str, at: int, on: str | None = None, seen: tuple[Hung, ...] = ()) -> bool:
        stands = self._on(file, at, on)
        held = [one for one in self._covering(file, at, stands) if one not in seen]
        if not all(one.sure and self._certain(one.near, one.at, one.on, (*seen, one)) for one in held):
            return False
        if self.routers.tabled(file, at):
            return any(one.near == file for one in held) or bool(held) != (file in self.routers.roots) and self._tabled(file)
        if held and stands.name and all(one.router != stands.name and self._on(one.near, one.at, one.on) == stands for one in held):
            return True  # These are groups of the same router, and what becomes of that has been asked where they stand. None hangs on itself: `app.use("/shop", shop.app)`
        word = self.routers.written(file, at) if on is None else on
        if self.routers.default(file, word):
            return not held
        made = self.routers.maker(file, word, at)
        passed = self._known(made, bool(held)) if made and (held or not made.waits) else None
        return (passed is not None and {one for one in passed if self._counts(one[0], file)} <= {(one.near, one.given) for one in held}
                and (made.taken or all((one.near, one.given) in passed for one in held if one.given >= 0)))  # And not `shop.app`, read as the `app` of another.

    @functools.cached_property
    def _on_top(self) -> bool:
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

    @functools.cache
    def _known(self, made: Made, hung: bool) -> set[tuple[str, int]] | None:
        """The files and places of the calls that hang up a router, None where not all is known that the program does with it."""
        if not hung and self.modules.loaded(made.file):
            return None  # `app.use("/" + name, require("./routes/" + name))` can hang it up.
        try:
            return (RustUses if made.file.endswith(".rs") else Uses)(self, made, hung).know()
        except Unsure:
            return None

    @functools.cache
    def _tabled(self, file: str) -> bool:
        """Whether all is known that a project does with a table of Django: calls that were read include it, and nothing else names it but the settings."""
        places = list(self._spelled.get(file, ()))
        for near in self.modules.importers.get("/" + _module_files.MODULE.sub("", file), ()):
            code, every = self.sources.read(near), self.modules.statements(near)
            names = {name.partition(".")[0] for _, name in self.modules.taken(near).get(file, ())}
            places += [(near, start) for name in names for start in code.words.get(name, ()) if not any(one.start <= start < one.end for one in every)]
        for near, place in places:
            text = self.sources.code[near]
            read = any(part.file == file and start <= place < self.sources.read(near).until(start) for start, parts in self.followed[near].items() for part in parts)
            if not read and not ROOT.match(text, text.rfind("\n", 0, place) + 1):
                return False
        return True

    @functools.cached_property
    def _spelled(self) -> dict[str, list[tuple[str, int]]]:
        """Where a text names a table of Django, `include("shop.urls")`, by the file of the table."""
        found, python = defaultdict(list), {near: text for near, text in self.sources.code.items() if near.endswith(".py")}
        last = {_module_files.MODULE.sub("", near).rpartition("/")[2] for near, text in python.items() if "urlpatterns" in text}
        for near, text in python.items():
            for match in SPELLED.finditer(text):
                path = match[1].removesuffix(".urlpatterns")
                if path.rpartition(".")[2] in last and ("." in path or "urlconf" in text) and (file := self.modules.file(self.modules.python(path, near), near)):
                    found[file].append((near, match.start()))
        return found
