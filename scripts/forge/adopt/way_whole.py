"""Say of a route whether its address is whole: its router was followed to one that the program starts, and nothing else is done with it.

`Hangers` knows the calls that were read. `Uses` follows a router through the project, and what it finds has to be those calls and no more."""

from __future__ import annotations

import functools
from pathlib import PurePosixPath
import re

from ..security import module_files as _module_files
from ..security import route_files as _route_files
from ..security import script_routes as _script_routes
from ..security.caller_checks import Door
from ..security.meanings import Unsure
from .way_hung import Hangers, Hung
from .way_routers import ROOT, Made
from .way_rust import RustUses
from .way_uses import Uses


class Whole(Hangers):
    """What hangs up the routers of a project, and whether that is all."""

    def whole(self, door: Door) -> bool:
        """Whether nothing stands in front of a route but what `addresses` says: its router was followed to one that the program starts."""
        code = self.sources.read(door.file)
        if door.opening is None and not door.file.endswith(".rs"):
            return self.nest.sure or not PurePosixPath(door.file).suffix.lower() in _route_files.JS or not _script_routes.BASE.search(code.bare)
        return self._certain(door.file, code.start(door.line) if door.opening is None else door.opening)

    def _certain(self, file: str, at: int, on: str | None = None, seen: tuple[Hung, ...] = ()) -> bool:
        stands = self._on(file, at, on)
        held = [one for one in self._covering(file, at, stands) if one not in seen]
        if not all(one.sure and self._certain(one.near, one.at, one.on, (*seen, one)) for one in held):
            return False
        if self.routers.tabled(file, at):
            return any(one.near == file for one in held) or bool(held) != (file in self.routers.roots) and self._tabled(file)
        if held and stands.name and all(self._on(one.near, one.at, one.on) == stands for one in held):
            return True  # These are groups of the same router, and what becomes of that has been asked where they stand.
        word = self.routers.written(file, at) if on is None else on
        if self.routers.default(file, word):
            return not held
        made = self.routers.maker(file, word, at)
        passed = self._known(made, bool(held)) if made and (held or not made.waits) else None
        return passed is not None and passed <= {(one.near, one.given) for one in held}

    @functools.cache
    def _known(self, made: Made, hung: bool) -> set[tuple[str, int]] | None:
        """The files and places of the calls that hang up a router, None where not all is known that the program does with it."""
        try:
            return (RustUses if made.file.endswith(".rs") else Uses)(self, made, hung).know()
        except Unsure:
            return None

    @functools.cache
    def _tabled(self, file: str) -> bool:
        """Whether all is known that a project does with a table of Django: calls that were read include it, and nothing else names it but the settings."""
        module = "/" + _module_files.MODULE.sub("", file)
        named = re.compile(rf"[\"']((?:\w+\.)*{re.escape(module.rpartition('/')[2])})(?:\.urlpatterns)?[\"']")

        def leads(path: str, near: str) -> bool:
            return self.modules.file(path, near) == file

        for near, text in ((near, text) for near, text in self.sources.code.items() if near.endswith(".py")):
            places = [match.start() for match in named.finditer(text) if ("." in match[1] or "urlconf" in text) and leads(self.modules.python(match[1], near), near)]
            if near in self.modules.importers.get(module, ()):
                code, every = self.sources.read(near), self.modules.statements(near)
                names = [name.partition(".")[0] for one in every for name, (path, own) in one.names.items() if leads(path, near) or leads(f"{path}/{own}", near)]
                places += [start for name in names for start in code.words.get(name, ()) if not any(one.start <= start < one.end for one in every)]
            for place in places:
                read = any(part.file == file and start <= place < self.sources.read(near).until(start) for start, parts in self.followed[near].items() for part in parts)
                if not read and not ROOT.match(text, text.rfind("\n", 0, place) + 1):
                    return False
        return True
