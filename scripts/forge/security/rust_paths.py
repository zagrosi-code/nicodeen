"""Find the function to which a path of Rust leads, such as `admin::list`, by what a file takes with `use` and by the files that are modules."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
import posixpath
import re

from . import constants as _constants
from .scanned_code import Code

Place = tuple[str, int]  # A file and where in it.
USE = re.compile(r"\buse\s+(?=[\w:{])")
CRATE = re.compile(r"^\s*\[package\][^\[]*?^\s*name\s*=\s*\"([^\"\n]+)\"", re.MULTILINE)
TOPS = ("lib", "main", "mod")  # Files that are the module of their folder.
METHODS = re.compile(r"\b(?:trait\s+(?P<trait>\w+)|impl\b(?:\s*<[^{;]*?>)?\s*(?:[^{;]*?\sfor\s+)?&?(?:\w+::)*(?P<type>\w+))[^{;}]*$")  # What stands in front of a type's functions.


def _taken(code: Code, start: int, end: int, front: list[str]) -> Iterator[tuple[str, list[str]]]:
    """The names that `use crate::orders::{self, lines::add as add_line, more::*};` gives, each with the path it stands for."""
    brace = code.bare.find("{", start, end)
    path, _, alias = " ".join(code.bare[start:end if brace < 0 else brace].split()).partition(" as ")
    words = [*front, *re.findall(r"\w+|\*", path)]
    if brace >= 0:
        for span in code.parts(brace):
            yield from _taken(code, *span, words)
    elif words:
        words = words[:-1] if words[-1] == "self" and len(words) > 1 else words
        yield alias or words[-1], words


class RustPaths:
    """The modules of a project's Rust code. `crates` holds the folder of each package by its name, `written` says where functions of a name stand."""

    def __init__(self, files: Iterable[str], crates: dict[str, str], read: Callable[[str], Code], written: Callable[[str], list[Place]]) -> None:
        self.crates = {name.replace("-", "_"): folder for name, folder in crates.items()}
        self.read, self.written = read, written
        self.modules: dict[str, list[str]] = defaultdict(list)  # The files of each module: `src/orders.rs` and `src/orders/mod.rs` are both `src/orders`.
        for file in sorted(files):
            self.modules[self._module(file)].append(file)
        self.named: dict[str, list[str]] = defaultdict(list)  # The modules by their own names.
        for module in self.modules:
            self.named[module.rpartition("/")[2]].append(module)
        self._uses: dict[str, tuple[dict[str, list[str]], list[list[str]]]] = {}
        self._found: dict[tuple[str, tuple[str, ...], int | None], list[Place]] = {}

    def places(self, words: list[str], near: str, at: int | None = None) -> list[Place]:
        """Where the function is written that a file calls so at a place, or at its top: several where that is not clear, none where it is no function of this
        project."""
        key = near, tuple(words), at
        if key not in self._found:
            self._found[key] = []  # What leads back to itself leads nowhere.
            self._found[key] = self._places(words, near, at)
        return self._found[key]

    def own(self, words: list[str], near: str) -> bool:
        """Whether a path leads into another module of this project, also where the function at its end is not found."""
        path = [*self._used(near)[0].get(words[0], words[:1]), *words[1:]]
        return path[0] in ("crate", "self", "super") or self._leads(path[:-1], near)[0] != self._module(near)

    @staticmethod
    def _module(file: str) -> str:
        folder, _, stem = file.removesuffix(".rs").rpartition("/")
        return folder if stem in TOPS else f"{folder}/{stem}".lstrip("/")

    def _used(self, file: str) -> tuple[dict[str, list[str]], list[list[str]]]:
        """The paths that a file's own names stand for, and the modules of which it takes everything."""
        if file not in self._uses:
            code, names, whole = self.read(file), {}, []
            for use in USE.finditer(code.bare):
                for name, words in _taken(code, use.end(), code.bare.find(";", use.end()) % (len(code.bare) + 1), []):
                    if name == "*":
                        whole.append(words[:-1])
                    else:
                        names[name] = words
            self._uses[file] = names, whole
        return self._uses[file]

    def _root(self, near: str) -> str:
        """The module at the top of the package to which a file belongs."""
        folder = posixpath.dirname(near)
        while folder and not any(file.endswith(("/lib.rs", "/main.rs")) for file in self.modules.get(folder, ())):
            folder = posixpath.dirname(folder)
        return folder

    def _leads(self, words: list[str], near: str) -> tuple[str, list[str]]:
        """The deepest module that a path names, and what is left of the path there, such as a type."""
        module, rest, root = self._module(near), list(words), self._root(near)

        def child(of: str, name: str) -> str:
            return f"{of}/{name}".lstrip("/")

        if rest[:1] == ["crate"]:
            module = root
            rest.pop(0)
        elif rest[:1] in (["self"], ["super"]):
            while rest[:1] in (["self"], ["super"]):
                module = posixpath.dirname(module) if rest.pop(0) == "super" else module
        elif rest and child(module, rest[0]) not in self.modules:
            if rest[0] in self.crates:
                folder = self.crates[rest.pop(0)]
                module = next((top for top in (child(folder, "src"), folder) if top in self.modules), folder)
            elif child(root, rest[0]) in self.modules:  # Before the edition of 2018 a path began at the top.
                module = root
        begins = list(rest)
        while rest and child(module, rest[0]) in self.modules:
            module = child(module, rest.pop(0))
        if rest == begins:  # A module can also stand where only an attribute says: `#[path = "../shared/orders.rs"] mod orders;`.
            for cut in range(len(rest), 0, -1):
                if len(some := [one for one in self.named.get(rest[cut - 1], ()) if f"/{one}".endswith(f"/{'/'.join(rest[:cut])}")]) == 1:
                    return some[0], rest[cut:]
        return module, rest

    @staticmethod
    def _type(code: Code, at: int) -> str:
        """The type whose functions stand around a place, or nothing."""
        for opening in code.around(at):
            if code.bare[opening] == "{" and (held := METHODS.search(code.bare[max(0, opening - 300):opening])):
                return held["type"] or held["trait"]
        return ""

    def _within(self, file: str, holder: str, name: str, at: int | None = None) -> list[Place]:
        """The functions of this name in a file: those of a type or a module inside it, or else those that a place in it can call by their name alone."""
        code = self.read(file)
        found = [match.start() for match in re.finditer(rf"\bfn\s+{re.escape(name)}\b", code.bare)]
        if found and holder:
            held = [(match.start(), code.end(match.end() - 1)) for match in
                    re.finditer(rf"(?:\b(?:mod|trait)|\bimpl\b(?:\s*<[^{{;]*?>)?(?:[^{{;]*?\sfor)?)\s+(?:\w+::)*{re.escape(holder)}\b[^{{;]*\{{", code.bare)]
            found = [at for at in found if any(start < at < end for start, end in held)]
        elif found:
            around = set(code.around(at)) if at is not None else set()
            found = [at for at in found if around.issuperset(code.around(at)) and not METHODS.search(code.bare[max(0, (opening := next(code.around(at), 0)) - 300):opening])]
        return [(file, at) for at in found]

    def _places(self, words: list[str], near: str, at: int | None) -> list[Place]:
        names, _ = self._used(near)
        if words[0] in ("self", "Self"):
            words = [self._type(self.read(near), at) if at is not None else "", *words[1:]]
        if not words[0] or len(words) == 1 and at is not None and (_constants.in_force(self.read(near), words[0], at) or [""])[0] in ("assigned", "taken", "bound"):
            return []  # A variable, which can hold any function.
        path = words
        for _ in range(4):  # `use crate::shop; use shop::orders;`
            if path[0] not in names or names[path[0]] == path[:1]:
                break
            taken = names[path[0]]
            path = [*taken, *path[1:]]
            if taken[0] == words[0]:
                break
        module, rest = self._leads(path[:-1], near) if len(path) > 1 else ("", [])
        files = self.modules.get(module, []) if len(path) > 1 else [near]
        for file in files:
            if found := self._within(file, rest[-1] if rest else "", path[-1], at if file == near else None):
                return found
        for file in files:  # What a module takes from another it can hand on: `pub use routes::router;`.
            taken, whole = self._used(file)
            inner = [*rest, path[-1]]
            ways = [[*taken[inner[0]], *inner[1:]]] if inner[0] in taken else [[*front, *inner] for front in whole]
            for way in ways:
                if found := self.places(way, file):
                    return found
        if rest:  # `Orders::list`, where another file writes this function of the type.
            return [place for place in self.written(path[-1]) if place in self._within(place[0], rest[-1], path[-1])]
        return []
