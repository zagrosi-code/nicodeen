"""Tell whose a member is, for most names are used for many things: a router that a file keeps as `app` is met again in `made.app` and `const { app } = made`.

What a package or the language gives is none of the project's. Nor does anything come from one file to another where none brings in both, at whatever remove:
these are of two programs, as a server and the pages beside it."""

from __future__ import annotations

import functools
import re
from typing import NamedTuple

from ..security import constants as _constants
from ..security import go_names as _go_names
from ..security import held_members as _held_members
from ..security import meanings as _meanings
from ..security import module_files as _module_files
from ..security import script_names as _script_names
from ..security.meanings import Unsure, before, behind
from ..security.project_code import Sources
from ..security.scanned_code import Code
from .way_routers import given

HEAD = re.compile(r"(?:[\s(]|\b(?:await|new)\b){0,40}(?P<name>[A-Za-z_$][\w$]*)")
DATA = re.compile(r"\.(?:json5?|ya?ml|toml|s?css|sass|less|svg|graphql|gql|txt|md|html?)\Z")
OPEN = frozenset("this self super arguments function async class yield typeof import require".split())  # What says nothing of where a value comes from.
MARK = re.compile(r"@[\w.]+\s*(?P<open>\()?")
CALLED = re.compile(r"\bclass\s+([\w$]+)")
SAID = re.compile(r"(?P<new>new\s+)?(?P<word>[A-Za-z_$][\w$]*(?:\s*[?!]?\.\s*[A-Za-z_$][\w$]*)*)\s*(?:<[^<>(){};]*>\s*)?(?P<open>\()?")
MIXED = re.compile(r"\s*(?:<[^{}()]*>\s*)?(?:\(|extends\b)")  # `extends logged(Shop)`, `extends (Shop as any)`
FUNCTION = re.compile(r"\bfunction\b[^{};]*\Z")
METHOD = re.compile(r"(?<![\w$.])(?!(?:if|for|while|switch|catch|with)\b)[\w$]+\s*\Z")
GETTER = re.compile(r"(?<![\w$.])get\s+\Z")  # What it gives back is followed out of it like that of a function.
NOTHING = re.compile(r"(?:null|undefined|None|void)\b")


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

    def another(self, near: str, start: int, end: int, name: str, owner: Owner) -> bool:
        """Whether what stands here is proven to have this member from another class, which extends none of the project. Of `this` the owner has to extend none
        either, for it can be more than the class around it."""
        one = self._giver(near, start, end, name)
        if not one or one[:2] == owner[:2]:
            return False
        code = self.sources.read(near)
        return code.bare[start:end].strip() not in ("this", "self") or bool(owner.name) and not self._extends(owner) and not (code.python and {one.name, owner.name} & self.sources.scripts.extended)

    @functools.cache
    def _giver(self, near: str, start: int, end: int, name: str) -> Owner | None:
        """The class that gives what stands here its member of a name: `new Shop(db)`, `this`, `this.shop`. None where that isn't certain."""
        code = self.sources.read(near)
        if not (code.script or code.python):
            return None
        end = before(code, end)
        while code.bare[end - 1] in "?!":
            end -= 1
        while code.bare[start] == "(" and code.end(start) + 1 == end:
            start, end = start + 1, end - 1
        said = SAID.match(code.bare, start, end)
        if not said or (code.end(said.start("open")) + 1 if said["open"] else said.end()) != end:
            return None
        words = re.split(r"\s*[?!]?\.\s*", said["word"])
        member = words[0] in ("this", "self")
        try:
            if said["open"]:
                one = self._class(*self.sources.scripts.place(words, near, at=start)) if said["new"] or code.python and not member else None
            elif member and len(words) == 1:
                one = self._around(near, start)
            else:
                if code.python:  # Where a type only says what something should be.
                    self.sources.scripts.place(words[member:], near, member, start)
                one = not member and self._itself(near, words, start) or self.owner(*self.sources.scripts.place([*words[member:], name], near, member, start))
        except Unsure:
            return None
        return one if one and self._gives(one, name) and not self._extends(one) else None

    def _itself(self, near: str, words: list[str], at: int) -> Owner | None:
        """The class that a name stands for, whose own members are asked: `Shop.routes`."""
        try:
            return self._class(*self.sources.scripts.place(words, near, at=at))
        except Unsure:
            return None

    def _around(self, near: str, at: int) -> Owner | None:
        """The class of which `this` at a place is an object, None where it can be that of a function or of an object written there."""
        code, one = self.sources.read(near), self.owner(near, at)
        if not one or not one.name or code.python:
            return one if one and one.name else None
        around = [opening for opening in code.around(at) if opening >= one.start and code.bare[opening] == "{"]
        for number, opening in enumerate(around):
            front = _meanings.RESULT.sub("", code.bare[max(0, opening - 300):opening].rstrip())
            closed = code.opening.get(opening - (min(opening, 300) - len(front)) - 1) if front.endswith(")") else None
            if FUNCTION.search(front) or number < len(around) - 1 and closed is not None and METHOD.search(code.bare, max(0, closed - 100), closed):
                return None
        return one

    def _class(self, file: str, at: int) -> Owner | None:
        """The class that begins here."""
        code = self.sources.read(file)
        if not (own := _script_names.CLASS.match(code.bare, at)):
            return None
        if code.python:
            line = code.bare.rfind("\n", 0, at) + 1
            return Owner(file, line, _meanings.python_block(code, line, at), own["name"])
        opening = _held_members.body_of(code, own.end())
        return None if opening is None else Owner(file, opening + 1, code.closing[opening], own["name"])

    def _gives(self, one: Owner, name: str) -> bool:
        """Whether a class gives a member a value itself, and leaves that to nobody else, as `class Holder { server; }` and `constructor(private app: Hono)` do."""
        code = self.sources.read(one.file)
        end = min(one.end, len(code.bare))
        held = [("method" if not how and GETTER.search(code.bare, max(0, at - 20), at) else how, at) for how, at in _held_members.members(code, one.start - (not code.python), end, name)]
        return (all(how in ("value", "method", "kind") for how, _ in held) and any(how == "method" or how == "value" and not NOTHING.match(code.bare, at) for how, at in held)
                and not _held_members.ANYTHING.search(code.bare, one.start, end))

    @functools.cache
    def _extends(self, one: Owner) -> bool:
        """Whether a class extends something that isn't read to come from a package, and may have its member from there."""
        code = self.sources.read(one.file)
        begins = one.start + len(_held_members.BLANK.match(code.bare, one.start)[0]) if code.python else max(0, one.start - 400)
        own = next((found for found in _script_names.CLASS.finditer(code.bare, begins, one.end if code.python else one.start)
                    if (found.start() == begins if code.python else _held_members.body_of(code, found.end()) == one.start - 1)), None)
        if not own or MIXED.match(code.bare, own.end()):
            return True
        bases = [own["base"]] if own["base"] else [base for part in re.sub(r"\[[^\[\]]*\]", "", own["bases"] or "").split(",") if (base := part.strip()) and "=" not in base]
        return not all(re.fullmatch(r"[\w$.]+", base) and self._foreign(one.file, base.partition(".")[0], own.start()) for base in bases)

    def _foreign(self, file: str, name: str, at: int) -> bool:
        """Whether a name certainly stands for something of a package or of the language."""
        how, start, _ = given(self.sources.read(file), name, at)
        if not how:
            return name not in self.sources.defined
        module, _ = (self.modules.imported(file, name, start) or self.modules.imports(file).get(name) if how == "imported" else None) or ("/", "")
        return not module.startswith("/") and not self._module(module, file)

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
