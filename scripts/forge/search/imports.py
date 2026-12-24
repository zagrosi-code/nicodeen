"""What the imports in a file of Python or of JavaScript lead to: the very files of the project, or none where nothing tells which."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
import functools
import json
from pathlib import Path
import posixpath
import re
import sys
from typing import Any, NamedTuple

from ..changes import impact as _impact
from ..review import doc_check as _doc_check
from ..testing import mutation_plan as _mutation_plan

SCRIPTS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
ENDINGS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")  # What a path in a script may leave out, the likeliest first.
ENDING = re.compile(r"(?:\.d)?\.[cm]?[jt]sx?$")
# Folders that hold the code or the tests of a project and say nothing of either.
ROOTS = frozenset({"src", "lib", "app", "source", "Sources", "test", "tests", "Tests", "spec", "__tests__"})
BUILT = frozenset({"dist", "build", "out", "lib", "es", "esm", "cjs"})  # Where a build puts what stands in `src`.
NAME = re.compile(r"[A-Za-z_$][\w$]*")
# What Python brings in: a module and the names from it, with all that stands in brackets or on the lines it goes on, or the modules themselves.
PYTHON = re.compile(r"(?:^|;)[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import\b[ \t]*(\([^()]*\)|(?:[^\n\\;]+|\\[\s\S])*+)|import[ \t]+((?:[^\n\\;]+|\\[\s\S])*+))", re.MULTILINE)
REMARK = re.compile(r"#[^\n]*")
FIRST = re.compile(r"[\s(\\]*([\w.]+)")  # The name that a module gives something, before the one that it gets here.
# What a script brings in: the path, however that is done, and the names that an `import` over several lines takes from it.
NEEDED = re.compile(r"""\b(?:from|import|require|(?:import|require)Actual)\s*(?:\(\s*)?["'`]([^"'`\n]+)["'`]""")
TAKES = re.compile(r"""^[ \t]*import\b([^;"'`\n]*(?:\n(?![ \t]*import\b)[^;"'`\n]*)*)["'`]([^"'`\n]+)["'`]""", re.MULTILINE)
# What a test puts something else in the place of, so that it says nothing of the file itself.
FAKED = re.compile(r"""\b(?:(?:vi|vitest|jest)\.(?:mock|doMock|unstable_mockModule)|mock\.module)\(\s*(?:import\(\s*)?["'`]([^"'`\n]+)["'`]""")
# Settings that say what a path begins with. Those of TypeScript may hold remarks, and a comma too many.
SETTINGS = re.compile(r"(?:^|/)(?:package|[jt]sconfig(?:\.[\w-]+)*)\.json$")
REMARKS, COMMA = re.compile(r"""("(?:[^"\\\n]|\\.)*")|//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)"""), re.compile(r",(?=\s*[\]}])")


class Brought(NamedTuple):
    """What an import leads to: a file, the folder whose names it may pass on where it stands for one, and the names that are taken from it."""
    file: str
    folder: str
    names: frozenset[str]

    def passes(self, path: str) -> bool:
        return self.folder == "." or bool(self.folder) and path.startswith(f"{self.folder}/")


def text_of(root: Path, name: str, closed: set[str] | None = None) -> str:
    """The text of a file, or none for one that is gone or that this user can't open, which `closed` then names."""
    try:
        return (root / name).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        if closed is not None and not isinstance(exc, (FileNotFoundError, NotADirectoryError)):
            closed.add(f"{name}: {exc.strerror}")
        return ""


def imported(text: str) -> Iterator[tuple[int, str, list[str]]]:
    """What each import in some Python brings in: how many dots it begins with, the module, and the names from it, each of which may be one as well."""
    for module, names, whole in PYTHON.findall(REMARK.sub("", text)):
        parts = [found[1] for part in (names or whole).split(",") if (found := FIRST.match(part))]
        if module:
            inner = module.lstrip(".")
            yield len(module) - len(inner), inner, parts
        else:
            yield from ((0, name, []) for name in parts)


def without(path: str, text: str) -> str:
    """The text of a file but for what its imports bring in."""
    return (PYTHON if path.endswith(".py") else NEEDED).sub("", text) if path.endswith((".py", *SCRIPTS)) else text


def stands_for(path: str) -> str:
    """The folder that a file such as `__init__.py` or `index.ts` stands for, "." for the root, or "" for any other file."""
    stem, ending = posixpath.splitext(posixpath.basename(path))
    return posixpath.dirname(path) or "." if stem == "__init__" and ending == ".py" or stem == "index" and ending in ENDINGS else ""


def module_at(names: Collection[str], path: str) -> str:
    """The file of the module in Python that a path stands for, or "" for none."""
    return next((name for name in (posixpath.normpath(f"{path}/__init__.py"), f"{path}.py") if name in names), "")


def script_at(names: Collection[str], path: str) -> str:
    """The file that a path in a script stands for, or "" for none: as it is, with an ending, with another one than a build gives it, or a folder's index."""
    ways = ENDING.sub("", path), posixpath.normpath(f"{path}/index")
    return next((name for name in (path, *(f"{way}{ending}" for way in ways for ending in ENDINGS)) if name in names), "")


def _parts(path: str) -> list[str]:
    return [part for part in path.split("/") if part]


def _shared(one: str, other: str) -> int:
    """How many folders two paths have in common from the root on."""
    return len(posixpath.commonprefix([_parts(one), _parts(other)]))


def _near(folder: str, here: str) -> int:
    """The same for a folder that lies over `here`, maybe as its `src`, and -1 for one that lies elsewhere."""
    shared = _shared(folder, here)
    return shared if ROOTS.issuperset(_parts(folder)[shared:]) else -1


class Imports:
    """What the files of a project bring in. Each is read only once, when it is asked about."""

    def __init__(self, root: Path, names: Collection[str]):
        self.root, self.names = root, names
        self.found: dict[str, tuple[Brought, ...]] = {}
        self.passed: dict[str, set[str]] = {}
        self.modules_known: dict[tuple[str, tuple[str, ...]], str] = {}
        self.paths_known: dict[tuple[str, str], tuple[str, str]] = {}
        self.rules: dict[str, list[tuple[str, str, Any]]] = {}

    def of(self, path: str) -> tuple[Brought, ...]:
        """All that the imports in a file lead to in the project."""
        if path not in self.found:
            read = self._python if path.endswith(".py") else self._script if path.endswith(SCRIPTS) else None
            self.found[path] = tuple(read(posixpath.dirname(path), text_of(self.root, path))) if read else ()
        return self.found[path]

    def leads(self, path: str, source: str) -> bool:
        """Whether an import in a file leads to exactly this other one."""
        return any(one.file == source for one in self.of(path))

    def brings(self, path: str, source: str) -> bool:
        """The same, or whether it leads to a file that stands for a folder over that one and passes it on."""
        return any(one.file == source or one.passes(source) and source in self._passed_on(one.file) for one in self.of(path))

    def _passed_on(self, index: str) -> set[str]:
        """All that a file which stands for a folder brings in, by itself or by way of others that do."""
        if index not in self.passed:
            found, left = self.passed.setdefault(index, set()), [index]
            while left:
                new = [one for one in self.of(left.pop()) if one.file not in found]
                found.update(one.file for one in new)
                left += {one.file for one in new if one.folder}
        return self.passed[index]

    @functools.cached_property
    def modules(self) -> dict[str, list[str]]:
        """The folders from which Python could find a module, by its path from there. One that is a part of a package is none of them."""
        packages = {posixpath.dirname(name) for name in self.names if posixpath.basename(name) == "__init__.py"}
        return _below((name.removesuffix(".py").removesuffix("/__init__") for name in self.names if name.endswith(".py")), packages)

    @functools.cached_property
    def scripts(self) -> dict[str, list[str]]:
        """The folders below which a script lies, by its path from there without an ending."""
        return _below((ENDING.sub("", name).removesuffix("/index") for name in self.names if name.endswith(ENDINGS)), ())

    @functools.cached_property
    def settings(self) -> dict[str, list[str]]:
        """The files in each folder that may say what a path in a script begins with."""
        found: dict[str, list[str]] = defaultdict(list)
        for name in filter(SETTINGS.search, sorted(self.names)):
            found[posixpath.dirname(name)].append(posixpath.basename(name))
        return found

    @functools.cached_property
    def packages(self) -> dict[str, list[str]]:
        """The folders of the packages in the project, by the names that they give themselves."""
        found: dict[str, list[str]] = defaultdict(list)
        for folder in (folder for folder, files in self.settings.items() if "package.json" in files):
            if isinstance(name := _mutation_plan._manifest(self.root / folder).get("name"), str):
                found[name].append(folder)
        return found

    def _python(self, here: str, text: str) -> Iterator[Brought]:
        for up, module, names in imported(text):
            inner = module.replace(".", "/")
            taken: dict[str, set[str]] = defaultdict(set)
            for name in names or [""]:  # A name from a package may be a module of its own.
                ways = (posixpath.join(inner, name), inner) if name else (inner,)
                taken[self._relative(posixpath.join(here, *[".."] * (up - 1)), ways) if up else self._module(here, ways)].add(name)
            yield from (Brought(file, stands_for(file), frozenset(own)) for file, own in taken.items() if file)

    def _relative(self, above: str, ways: Iterable[str]) -> str:
        return next(filter(None, (module_at(self.names, posixpath.normpath(posixpath.join(above, way))) for way in ways)), "")

    def _module(self, here: str, ways: tuple[str, ...]) -> str:
        """The file of the first of these modules that a test in a folder finds. What the standard library has is never the project's. A name without a
        folder leads far away only where it tells and no other file has it."""
        if ways[-1].partition("/")[0] in sys.stdlib_module_names:
            return ""
        if (here, ways) not in self.modules_known:
            near, path, way = _nearest(here, ways, self.modules)
            self.modules_known[here, ways] = module_at(self.names, path) if near or "/" in way or way and _doc_check.TELLING.search(way) else ""
        return self.modules_known[here, ways]

    def _script(self, here: str, text: str) -> Iterator[Brought]:
        faked = {self._path(here, way) for way in FAKED.findall(text)}
        for names, way in (*TAKES.findall(text), *(("", way) for way in NEEDED.findall(text))):
            file, package = found = self._path(here, way)
            if (file or package) and found not in faked:
                yield Brought(file, package or stands_for(file), frozenset(NAME.findall(names)))

    def _path(self, here: str, way: str) -> tuple[str, str]:
        """The file that a path in a script of a folder leads to, and the folder of the package where it names just that."""
        if (here, way) not in self.paths_known:
            self.paths_known[here, way] = self._found(here, way.partition("?")[0])
        return self.paths_known[here, way]

    def _found(self, here: str, way: str) -> tuple[str, str]:
        if way.startswith("."):
            return script_at(self.names, posixpath.normpath(posixpath.join(here, way))), ""
        told = [(pattern, posixpath.join(base, target)) for base, pattern, targets in self._rules(here) for target in _impact._paths(pattern, targets, way)]
        if file := next(filter(None, (script_at(self.names, posixpath.normpath(path)) for _, path in told)), ""):
            return file, ""
        parts, at = way.split("/"), 2 if way.startswith("@") else 1
        name, rest = "/".join(parts[:at]), "/".join(parts[at:])
        # One that is installed in a folder is found only from below that.
        if folders := [folder for folder in self.packages.get(name, ()) if f"{here}/".startswith(folder.rpartition("node_modules/")[0])]:
            most = max(_shared(folder, here) for folder in folders)
            nearest = [folder for folder in folders if _shared(folder, here) == most]
            return (self._in_package(nearest[0], rest), "" if rest else nearest[0] or ".") if len(nearest) == 1 else ("", "")
        inner = ENDING.sub("", way.lstrip("@~#$/")).removesuffix("/index")
        if any(pattern != "*" for pattern, _ in told) or "/" not in way and way[:1] not in ("~", "#"):
            return "", ""  # The settings lead to what a build makes, or it is a library.
        near, path, _ = _nearest(here, (inner,), self.scripts)
        return script_at(self.names, path) if near else "", ""

    def _in_package(self, folder: str, rest: str) -> str:
        """The file that a path in a package leads to. Its `package.json` may give that another place, or say only where a build puts it."""
        own = _mutation_plan._manifest(self.root / folder)
        exports = own.get("exports")
        given = exports if isinstance(exports, dict) and any(key.startswith(".") for key in exports) else {".": [own.get(key) for key in ("exports", "source", "types", "module", "main")]}
        for path in (*(target for pattern, targets in given.items() for target in _impact._paths(pattern, targets, posixpath.join(".", rest).removesuffix("/"))), rest):
            first, _, inner = posixpath.normpath(path).partition("/")
            for way in (path, f"src/{path}", *((f"src/{inner}", inner) if first in BUILT else ())):
                if file := script_at(self.names, posixpath.normpath(posixpath.join(folder, way))):
                    return file
        return ""

    def _rules(self, folder: str) -> list[tuple[str, str, Any]]:
        """What the settings in a folder, and then in those over it, have a path stand for: where that counts from, the pattern and its places."""
        if folder not in self.rules:
            own: list[tuple[str, str, Any]] = []
            for name in self.settings.get(folder, ()):
                if name == "package.json":
                    base, given = folder, _mutation_plan._manifest(self.root / folder).get("imports")
                else:
                    options = _options(text_of(self.root, posixpath.join(folder, name)))
                    base, given = posixpath.join(folder, options["baseUrl"]) if isinstance(options.get("baseUrl"), str) else folder, options.get("paths")
                    own += [(base, "*", "*")] if "baseUrl" in options else []
                own += [(base, pattern, targets) for pattern, targets in given.items()] if isinstance(given, dict) else []
            own.sort(key=lambda rule: -len(rule[1].partition("*")[0]))
            self.rules[folder] = own + (self._rules(posixpath.dirname(folder)) if folder else [])
        return self.rules[folder]


def _below(paths: Iterable[str], packages: Collection[str]) -> dict[str, list[str]]:
    """The folders over each file from which its path begins, by the rest of that path. The root is one of them, whatever it holds."""
    found: dict[str, list[str]] = defaultdict(list)
    for path in paths:
        parts = path.split("/")
        for at in range(len(parts)):
            above = "/".join(parts[:at])
            if above not in packages or not at:
                found["/".join(parts[at:])].append(above)
    return found


def _nearest(here: str, ways: Iterable[str], places: Mapping[str, list[str]]) -> tuple[bool, str, str]:
    """The first of these paths that is found from the folder nearest to `here`: whether that lies over it, maybe as its `src`, the whole path and this
    one. Where two folders are as near, or lie elsewhere, nothing tells which is meant."""
    found = [(_near(above, here), above, way) for way in ways for above in places.get(way, ())]
    best = max((near for near, _, _ in found), default=-1)
    fits = [(above, way) for near, above, way in found if near == best]
    return (best >= 0, posixpath.join(*fits[0]), fits[0][1]) if len({above for above, _ in fits}) == 1 else (False, "", "")


def _options(text: str) -> dict[str, Any]:
    """What a `tsconfig.json` tells the compiler."""
    try:
        held = json.loads(COMMA.sub("", REMARKS.sub(lambda found: found[1] or "", text)))
    except (ValueError, RecursionError):
        return {}
    options = held.get("compilerOptions") if isinstance(held, dict) else None
    return options if isinstance(options, dict) else {}
