"""Tell whose a member is, for most names are used for many things: a router that a file keeps as `app` is met again in `made.app` and `const { app } = made`.

What a package or the language gives is none of the project's. Nor does anything come from one file to another where none brings in both, at whatever remove:
these are of two programs, as a server and the pages beside it."""

from __future__ import annotations

import functools
import re
from typing import NamedTuple

from ..security import constants as _constants
from ..security import go_names as _go_names
from ..security import module_files as _module_files
from ..security import script_names as _script_names
from ..security.meanings import Unsure, behind
from ..security.project_code import Sources
from ..security.scanned_code import Code
from .way_routers import given

HEAD = re.compile(r"(?:[\s(]|\b(?:await|new)\b){0,40}(?P<name>[A-Za-z_$][\w$]*)")
DATA = re.compile(r"\.(?:json5?|ya?ml|toml|s?css|sass|less|svg|graphql|gql|txt|md|html?)\Z")
OPEN = frozenset("this self super arguments function async class yield typeof import require".split())  # What says nothing of where a value comes from.
MARK = re.compile(r"@[\w.]+\s*(?P<open>\()?")
CALLED = re.compile(r"\bclass\s+([\w$]+)")


class Owner(NamedTuple):
    """The class whose member something is, or the place in Go where its type has that."""
    file: str = ""
    start: int = -1
    end: int = -1
    name: str = ""


def classed(code: Code, at: int) -> bool:
    """Whether a class begins here, also one with marks above it."""
    while mark := MARK.match(code.bare, at):
        at = behind(code, code.end(mark.start("open")) + 1 if mark["open"] else mark.end())
    return bool(_script_names.CLASS.match(code.bare, at))


class Members:
    """The members of a project's classes and objects."""

    def __init__(self, sources: Sources) -> None:
        self.sources, self.modules = sources, sources.modules

    def reach(self, file: str, near: str, at: int) -> bool:
        """Whether what begins at a place of a script may have come there from a file."""
        return bool(self.whence(near, at)) and near in self.modules.program(file)

    def whence(self, near: str, at: int, steps: int = 4) -> str:
        """The file that gives what begins at a place of a script, the asking one where nobody knows, and "" for a package, the language or a file of data."""
        code = self.sources.read(near)
        if not steps or not (named := HEAD.match(code.bare, at)):
            return near
        name, begins = named["name"], named.start("name")
        if required := _module_files.REQUIRED.match(code.text, begins):
            return self._module(self.modules.script(required["path"], near), near)
        how, _, end = given(code, name, begins)
        if how == "assigned" and (value := _constants.value(code, end)) is not None:
            return self.whence(near, value, steps - 1)
        if how in ("", "imported") and (taken := self.modules.imports(near).get(name)):
            return self._module(taken[0], near)
        return near if how or name in OPEN or name in self.sources.defined else ""

    def _module(self, module: str, near: str) -> str:
        return self.modules.file(module, near) or ("" if DATA.search(module) or not _module_files.ALIAS.match(module) else near)

    @functools.cache
    def owner(self, file: str, at: int, said: str = "this") -> Owner | None:
        """The class whose member gets a value at a place, None where something else gets it: `made.app = app`."""
        code = self.sources.read(file)
        if code.suffix == ".go":
            return Owner(file, at if said == "this" else -1)
        start, end, header = _constants.holder_around(code, at)
        return Owner(file, start, end, ["", *CALLED.findall(header)][-1]) if said in ("this", "self", "cls") else None

    def other(self, file: str, start: int, end: int, name: str, owner: Owner) -> bool:
        """Whether what stands here, and hangs up by a call, does not hold this class, and has a member of the name itself."""
        code = self.sources.read(file)
        return not (file == owner.file and start <= owner.start < end) and (not classed(code, start) or self._gives(code, start, end, name))

    def own(self, near: str, at: int, name: str, owner: Owner) -> bool:
        """Whether `this` at a place is of another class, which has a member of the name itself. A class that extends the other could have the same one."""
        here = self.owner(near, at)
        return bool(here and here.name and owner.name) and here != owner and self._gives(self.sources.read(near), here.start, here.end, name) and not (self._extended(here.name) or self._extended(owner.name))

    @functools.cache
    def _gives(self, code: Code, start: int, end: int, name: str) -> bool:
        """Whether a class gives a member a value itself: `class Holder { server; }` leaves that to anybody."""
        value = re.compile(rf"(?<![\w$]){re.escape(name)}\s*(?:[?!]?:[^=;\n]{{0,200}})?(?:=(?![=>])\s*(?!\s|(?:null|undefined|None|void)\b)|\()")
        return bool(value.search(code.bare, start, min(end, len(code.bare))))

    @functools.cache
    def _extended(self, name: str) -> bool:
        below = re.compile(rf"\bextends\b[^{{]{{0,300}}(?<![\w$]){re.escape(name)}(?![\w$])|\bclass\s+\w+\([^()]*\b{re.escape(name)}\b")
        return any(below.search(text) for text in self.sources.code.values() if name in text)

    def kind(self, file: str, start: int, end: int) -> _go_names.Kind | None:
        """The type in Go of what stands here and has a member."""
        try:
            return self.sources.go.valued(file, start, end) if file.endswith(".go") else None
        except Unsure:
            return None

    def apart(self, kind: _go_names.Kind | None, there: _go_names.Kind | None, name: str) -> bool:
        """Whether the project proves that a member of this name belongs to another type of Go."""
        go = self.sources.go
        return bool(kind and there and there != kind) and (not there.own or bool(go.functions(there.package).get((there.name, name)))
                                                           or bool(re.search(rf"^\s*(?:\w+\s*,\s*)*{name}\b", go.structs(there.package).get(there.name, ("", ""))[1], re.MULTILINE)))
