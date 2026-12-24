"""Follow a name of Go to the function or method that it stands for, by the packages and types that the project's own files declare.

`orders.List` is a function of the package `orders`, or the method of the type that the variable `orders` has at that place. Where the project does not say
which one that is, as behind an interface with several types, it has no place."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
import functools
from pathlib import PurePosixPath
import posixpath
import re
from typing import NamedTuple

from . import constants as _constants
from .scanned_code import Code

Place = tuple[str, int]  # A file and where in it.
Block = tuple[int, int]
IMPORT = re.compile(r"^\s*(?:import\s+)?(?:(?P<alias>\w+)\s+)?\"(?P<path>[^\"\n]+)\"\s*$", re.MULTILINE)
MODULE = re.compile(r"^module\s+\"?([^\s\"]+)", re.MULTILINE)
FUNCTION = re.compile(r"^func\s+(?:\(\s*(?:\w+\s+)?\*?(?P<type>\w+)(?:\[[^\]\n]*\])?\s*\)\s*)?(?P<name>\w+)\s*(?:\[[^\]\n]*\]\s*)?(?P<open>\()", re.MULTILINE)
STRUCT = re.compile(r"^(?:type\s+|\t)(?P<name>\w+)(?:\[[^\]\n]*\])?\s+struct\s*(?P<open>\{)", re.MULTILINE)
RESULT = re.compile(r"\s*(?:\(\s*(?:\w+\s+)?)?\*?(?P<type>[A-Za-z_][\w.]*)")
EMBEDDED = re.compile(r"^\s*\*?(?P<type>(?:\w+\.)?\w+)\s*(?:_*`[^`\n]*`)?\s*$", re.MULTILINE)
TYPED = r"[ \t]+(?:\.\.\.)?\*?(?P<type>[A-Za-z_][\w.]*)"
KIND = re.compile(rf"(?:\s*,\s*\w+)*{TYPED}")  # What stands behind a name that is given a type: `list, get Handler`.
GIVEN = re.compile(r"\w+(?P<more>(?:[ \t]*,[ \t]*[\w*.]+)*)[ \t]*:?=(?!=)[ \t]*")
RETURN = re.compile(r"\breturn[ \t]+")
STEPS = 8


class Kind(NamedTuple):
    """A type: its name and the folder of its package, or for one from outside the path that it is imported with."""
    package: str
    name: str
    own: bool = True


def go_packages(text: str) -> dict[str, str]:
    """The packages that a file imports, by what it calls them."""
    return {match["alias"] or re.sub(r"/v\d+$", "", match["path"]).rpartition("/")[2]: match["path"] for match in IMPORT.finditer(text)}


class GoNames:
    """The functions and types of a project's Go code. `names` holds all files of the project, `text` reads one and `read` gives its code."""

    def __init__(self, files: Iterable[str], names: Iterable[str], text: Callable[[str], str], read: Callable[[str], Code]) -> None:
        self.text, self.read = text, read
        self.modules = {made[1]: PurePosixPath(name).parent.as_posix() for name in names if PurePosixPath(name).name == "go.mod" and (made := MODULE.search(text(name)))}
        self.folders: dict[str, list[str]] = defaultdict(list)
        for name in files:
            self.folders[PurePosixPath(name).parent.as_posix()].append(name)

    @functools.cache
    def imports(self, near: str) -> Mapping[str, str]:
        return go_packages(self.read(near).text)

    def package(self, word: str, near: str) -> str | None:
        """The folder of this project that a file imports under this name: `apiv1 "example.com/shop/routers/api/v1"`."""
        path = self.imports(near).get(word, "")
        return next((posixpath.normpath(f"{folder}/{path.removeprefix(module)}".replace("//", "/")) for module, folder in self.modules.items() if f"{path}/".startswith(f"{module}/")), None)

    @functools.cache
    def functions(self, folder: str) -> Mapping[tuple[str, str], list[Place]]:
        """Where a package writes each function and, by the name of their type, each method."""
        found = defaultdict(list)
        for file in self.folders.get(folder, ()):
            for match in FUNCTION.finditer(self.read(file).bare):
                found[match["type"] or "", match["name"]].append((file, match.start()))
        return found

    @functools.cache
    def structs(self, folder: str) -> Mapping[str, tuple[str, str]]:
        """What stands in each struct of a package, with its file."""
        found = {}
        for file in self.folders.get(folder, ()):
            code = self.read(file)
            found |= {match["name"]: (file, code.bare[match.end():code.end(match.start("open"))]) for match in STRUCT.finditer(code.bare)}
        return found

    def places(self, words: list[str], near: str, at: int | None = None, steps: int = STEPS) -> list[Place]:
        """Where the function is written that a file calls so at this place, or at its top."""
        *front, name = words
        given = self._variable(near, words[0], at)
        if not front:
            if not given:
                return list(self.functions(PurePosixPath(near).parent.as_posix()).get(("", name), ()))
            value = self.value(near, given[0])
            return [(near, given[0])] if value and re.match(r"func\b", self.read(near).bare[value[0]:value[1]]) else self.function(near, *value, steps - 1) if value and steps else []
        if len(front) == 1 and not given and front[0] in self.imports(near):
            folder = self.package(front[0], near)
            return list(self.functions(folder).get(("", name), ())) if folder else []
        return self.method(self.kind(front, near, at, steps), name)

    def method(self, kind: Kind | None, name: str, steps: int = STEPS) -> list[Place]:
        """Where a type's method is written, or that of a type within it."""
        if not kind or not kind.own or not steps:
            return []
        if found := self.functions(kind.package).get((kind.name, name)):
            return list(found)
        file, held = self.structs(kind.package).get(kind.name, ("", ""))
        return next(filter(None, (self.method(self.named(match["type"], file), name, steps - 1) for match in EMBEDDED.finditer(held))), [])

    def named(self, text: str, near: str) -> Kind | None:
        """The type that a file calls so."""
        text = re.sub(r"\[.*", "", text).strip(" \t\n&*")
        package, dot, name = text.rpartition(".")
        if not re.fullmatch(r"(?:\w+\.)?[A-Za-z_]\w*", text):
            return None
        folder = self.package(package, near) if dot else PurePosixPath(near).parent.as_posix()
        return Kind(folder, name) if folder is not None else Kind(self.imports(near).get(package, package), name, False)

    def kind(self, words: list[str], near: str, at: int | None, steps: int = STEPS) -> Kind | None:
        """The type of a variable at a place, or of a field in it."""
        found = self._kind(words[0], near, at, steps - 1) if steps else None
        for word in words[1:]:
            file, held = self.structs(found.package).get(found.name, ("", "")) if found and found.own else ("", "")
            field = re.search(rf"^\s*(?:\w+\s*,\s*)*{re.escape(word)}(?:\s*,\s*\w+)*{TYPED}|^\s*\*?(?P<whole>(?:\w+\.)?{re.escape(word)})\s*(?:_*`[^`\n]*`)?\s*$", held, re.MULTILINE)
            found = self.named(field["type"] or field["whole"], file) if field else None
        return found

    def _variable(self, file: str, name: str, at: int | None) -> tuple[int, int] | None:
        """The place that gives a variable or a parameter of this name what it stands for at a place of a file, or at its top."""
        code = self.read(file)
        how, start, end = _constants.in_force(code, name, at) or ("", 0, 0)
        return (start, end) if how not in ("", "imported") and not re.search(r"\b(?:func|type)\s*$", code.bare[max(0, start - 10):start]) else None

    def value(self, file: str, start: int) -> Block | None:
        """What a variable is given whose name begins here: in `users, orders := NewUsers(), NewOrders()` the value at its own place. Of what one call gives
        to several only the first is known."""
        code = self.read(file)
        if not (given := GIVEN.match(code.bare, start)):
            return None
        before = re.search(r"(?:[\w*.]+[ \t]*,[ \t]*)*$", code.bare[code.bare.rfind("\n", 0, start) + 1:start])[0].count(",")
        values = [(given.end(), self._until(code, given.end()))]
        while code.bare[values[-1][1]:values[-1][1] + 1] == ",":
            values.append((values[-1][1] + 1, self._until(code, values[-1][1] + 1)))
        return values[before] if before < len(values) in (1 - before, before + given["more"].count(",") + 1) else None

    def _kind(self, name: str, near: str, at: int | None, steps: int) -> Kind | None:
        """The type of a variable at a place of a file: one of the function around it, or one of the package."""
        files = [near, *(file for file in self.folders.get(PurePosixPath(near).parent.as_posix(), ()) if file != near)]
        file, given = next(((file, given) for file in files if (given := self._variable(file, name, at if file == near else None))), (near, None))
        if not given:
            return None
        if typed := KIND.match(self.read(file).bare, given[1]):
            return self.named(typed["type"], file)
        value = self.value(file, given[0])
        return self.valued(file, *value, steps) if value else None

    def valued(self, near: str, start: int, end: int | None = None, steps: int = STEPS) -> Kind | None:
        """The type of what stands here: `&Handler{db}`, `orders.New(db)`, `server.orders`."""
        code = self.read(near)
        end = self._until(code, start) if end is None else end
        start, end = start + len(re.match(r"[\s&*]*", code.bare[start:end])[0]), start + len(code.bare[start:end].rstrip())
        if not steps or start >= end:
            return None
        last, opened = code.bare[end - 1], code.opening.get(end - 1)
        if last == "}" and opened is not None:
            return self.named(code.bare[start:opened], near)
        if last == ")" and opened is not None:
            front = code.bare[start:opened].strip()
            if not front:
                return self.valued(near, opened + 1, end - 1, steps - 1)
            return self.named(code.bare[opened + 1:end - 1], near) if front == "new" else self._result(near, start, opened, steps - 1)
        if re.fullmatch(r"\w+(?:\.\w+)*", code.bare[start:end]):
            return self.kind(code.bare[start:end].split("."), near, start, steps - 1)
        return None

    @staticmethod
    def _until(code: Code, start: int) -> int:
        """Where the value ends that begins here."""
        at, step = start, re.compile(r"[(\[{]|[\n;,)}\]]")
        while found := step.search(code.bare, at):
            if found[0] in "([{":
                at = code.end(found.start()) + 1
            elif found[0] == "\n" and code.bare[start:found.start()].rstrip()[-1:] in ("", ".", "="):
                at = found.end()
            else:
                return found.start()
        return len(code.bare)

    def _result(self, near: str, start: int, end: int, steps: int) -> Kind | None:
        """The type that a call of this function gives, first of several."""
        found = self.function(near, start, end, steps)
        if not found:  # `orders.NewHandler(db)`, whose code is not at hand.
            front, _, name = self.read(near).bare[start:end].strip().rpartition(".")
            kind = self.named(f"{front}.{name.removeprefix('New')}" if front else name.removeprefix("New"), near) if name.startswith("New") and name != "New" else None
            return kind if kind and any(own == kind.name for own, _ in self.functions(kind.package)) else None
        file, at = found[0]
        code = self.read(file)
        if not (made := FUNCTION.match(code.bare, at)) or not (result := RESULT.match(code.bare, code.end(made.start("open")) + 1)):
            return None
        kind = self.named(result["type"], file)
        if kind and kind.own and not any(own == kind.name for own, _ in self.functions(kind.package)):  # An interface: what it hands back has a type of its own.
            handed = {self.valued(file, match.end(), None, steps) for match in RETURN.finditer(code.bare, at, at + len(code.block(at)))} - {None}
            return handed.pop() if len(handed) == 1 else kind
        return kind

    def function(self, near: str, start: int, end: int, steps: int = STEPS) -> list[Place]:
        """Where the function is written that stands here without being called: `list`, `orders.List`, `orders.New(db).List`."""
        code = self.read(near)
        front, dot, name = code.bare[start:end].rstrip().rpartition(".")
        if not steps or not re.fullmatch(r"\s*[A-Za-z_]\w*", name):
            return []
        if re.fullmatch(r"[\s&*]*(?:\w+(?:\.\w+)*)?", front):
            return self.places([word for word in (*front.strip(" \t\n&*").split("."), name.strip()) if word], near, start, steps)
        return self.method(self.valued(near, start, start + len(front), steps - 1), name.strip()) if dot else []

    def called(self, near: str, opening: int) -> list[Place]:
        """Where the function is written whose arguments begin here."""
        code = self.read(near)
        return self.function(near, self.begins(code, opening), opening)

    @staticmethod
    def begins(code: Code, at: int) -> int:
        """Where the expression begins that ends here: `orders` in `orders.New(db).Routes`."""
        while True:
            at = re.compile(r"(?:\w|\.\s*)*$").search(code.bare, max(0, at - 300), at).start()
            if (opened := code.opening.get(at - 1)) is None or code.bare[at - 1] == "]":
                return at
            at = opened
