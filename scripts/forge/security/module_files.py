"""Find the file of a project that an import names, the way Node, TypeScript and Python look for it.

An import that leads out of the project, or by a way that nothing here says, keeps the name it is written with and has no file: another file of the
project whose path only ends alike is not the one it means."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
import functools
import json
from pathlib import PurePosixPath
import posixpath
import re
import sys
from typing import Any

from ..changes import integrity as _integrity
from ..testing import line_mutants as _line_mutants

SCRIPTS = _integrity.JS_SUFFIXES
FRAMES = frozenset({".vue", ".svelte", ".astro"})
MODULE = re.compile(r"(?:/(?:index|mod|__init__))?\.[^./]+$")  # What an import leaves out of a file's path.
WRITTEN = re.compile(r"(?:(?<![^/])index)?(?:\.(?:d\.)?(?:[cm]?[jt]sx?|vue|svelte|astro))?$")  # And what it may say of it.
ALIAS = re.compile(r"^(?:@/|~~?/|#/|\$(?=lib/)|/)")  # Next.js, Nuxt and SvelteKit call the app's own folder so without saying it.
SETTINGS = re.compile(r"(?:^|/)(?:[tj]sconfig[\w.-]*|package)\.json$")
NEEDS = re.compile(r"(?:^|/)(?:requirements[\w.-]*\.txt|pyproject\.toml|Pipfile|setup\.(?:py|cfg))$")
IMPORTS = re.compile(r"\b(?:import|export|const|let|var)\b(?P<names>[^;\"'`=()]{1,2000}?)(?:\bfrom\s*|=\s*(?:await\s+)?(?:require|import)\(\s*)[\"'](?P<script>[^\"'\n]+)[\"'](?:\s*\)\s*\.\s*(?P<part>[\w$]+)(?![\w$]|\s*\())?"
                     r"|^[ \t]*from\s+(?P<module>[\w.]+)\s+import\s+(?P<taken>\([^)]*|[^\n(]+)|^[ \t]*import\s+(?P<whole>[\w.]+(?:[ \t]+as[ \t]+\w+)?(?:[ \t]*,[ \t]*[\w.]+(?:[ \t]+as[ \t]+\w+)?)*)[ \t]*(?:[;#\n]|\Z)", re.MULTILINE)
IMPORTED = re.compile(r"\b(?!(?:type|as)\b)(?P<name>[A-Za-z_$][\w$]*)(?:\s*(?::|\bas\b)\s*(?P<alias>[\w$]+))?")
STARS = re.compile(r"\bexport\s*\*\s*from\s*[\"'](?P<script>[^\"'\n]+)[\"']|^[ \t]*from\s+(?P<module>[\w.]+)\s+import\s+\*", re.MULTILINE)
PACKAGED = re.compile(r"(?:@[^/]+/)?[^/]+")
CONFIGS = ("tsconfig.json", "jsconfig.json", "tsconfig.base.json")
BUILT = re.compile(r"^(?:dist|build|lib|out|es|esm|cjs)/(?:(?:esm|cjs|es|umd|src)/)*")
Given = tuple[str, str]  # The module that a name comes from and what it is called there.


def _held(text: str) -> dict[str, Any]:
    """What a file of settings holds, which may have comments and commas too many."""
    try:
        held = json.loads(text)
    except ValueError:
        try:
            held = json.loads(re.sub(r",(\s*[}\]])", r"\1", _line_mutants.code(text, ".ts", strings=True)))
        except ValueError:
            return {}
    return held if isinstance(held, dict) else {}


def _first(value: object) -> str:
    """The path that `exports` or `imports` of a package.json gives, whatever it depends on."""
    while isinstance(value, dict) and value:
        value = value.get("import") or value.get("default") or next(iter(value.values()))
    return value if isinstance(value, str) else ""


def _above(name: str) -> Iterator[str]:
    """The folders around a file, the nearest first and the project's top, "", last."""
    yield from ("" if folder == PurePosixPath(".") else folder.as_posix() for folder in PurePosixPath(name).parents)


def _matched(path: str, given: Mapping[str, object]) -> Iterator[tuple[object, str]]:
    """What `{"@app/*": …}` gives a path, the closest pattern first, each with what its star stands for."""
    for pattern in sorted(given, key=lambda pattern: -len(pattern.partition("*")[0])):
        front, star, back = pattern.partition("*")
        if path == pattern if not star else path.startswith(front) and path.endswith(back) and len(path) >= len(front) + len(back):
            yield given[pattern], path[len(front):len(path) - len(back)] if star else ""


class ModuleFiles:
    """The modules of a project: `code` holds its files, `names` all that it has and `text` reads one."""

    def __init__(self, code: Mapping[str, str], names: list[str], text: Callable[[str], str]) -> None:
        self.code, self.text = code, text
        self.names = {name for name in names if SETTINGS.search(name)}
        self.needs = [name for name in names if NEEDS.search(name)]
        self.files: dict[str, list[str]] = defaultdict(list)
        self.folders: set[str] = {""}
        for name in code:
            self.files[MODULE.sub("", name)].append(name)
            if name.endswith(".py"):
                self.folders.update(_above(name))
        self._imports: dict[str, dict[str, Given]] = {}

    def file(self, module: str, near: str) -> str | None:
        """The file of a module, which `near` imports. Where a script has it as well as a component, that is the script."""
        kind = {".py"} if near.endswith(".py") else SCRIPTS | FRAMES
        found = [name for name in self.files.get(module[1:], ()) if PurePosixPath(name).suffix in kind and name != near] if module.startswith("/") else []
        return min(found, key=lambda name: (PurePosixPath(name).suffix in FRAMES, len(name), name), default=None)

    def imports(self, near: str) -> dict[str, Given]:
        """The names that a file imports or hands on, each with its module and what it is called there: "default" is what a script hands out as a whole,
        and "" a module of Python itself. A module of the project's own begins with a slash."""
        if near not in self._imports:
            names = self._imports[near] = {}
            for match in IMPORTS.finditer(self.code[near] if near in self.code else self.text(near)):
                if match["script"]:
                    module = self.script(match["script"], near)
                    head, _, listed = match["names"].partition("{")
                    names |= {one["name"]: (module, match["part"] or "default") for one in IMPORTED.finditer(re.sub(r":.*", "", head.replace("*", "")))}
                elif match["module"]:
                    module, listed = self.python(match["module"], near), re.sub(r"#[^\n]*", "", match["taken"])
                else:
                    listed = ""
                    for path, _, alias in (one.strip().partition(" as ") for one in match["whole"].split(",")):
                        names[alias.strip() or path.partition(".")[0]] = names[alias.strip() or path.strip()] = (self.python(path.strip(), near), "")
                names |= {one["alias"] or one["name"]: (module, one["name"]) for one in IMPORTED.finditer(re.sub(r"/[/*].*", "", listed))}
        return self._imports[near]

    def stars(self, near: str) -> list[str]:
        """The modules of which a file hands on everything."""
        return [self.script(match["script"], near) if match["script"] else self.python(match["module"], near) for match in STARS.finditer(self.code.get(near, ""))]

    def python(self, dotted: str, near: str) -> str:
        """The module that Python finds under `shop.orders`, or under `..orders`."""
        path = dotted.lstrip(".").replace(".", "/")
        if up := len(dotted) - len(dotted.lstrip(".")):
            return posixpath.normpath("/".join([f"/{PurePosixPath(near).parent.as_posix()}", *[".."] * (up - 1), path]))
        outer = [folder for folder in _above(near) if f"{folder}/__init__.py".lstrip("/") not in self.code]  # A package does not look beside its own files.
        for folder in [*outer, *(folder for folder in _above(near) if folder not in outer and not self._foreign(path))]:
            for place in (f"{folder}/{path}", f"{folder}/src/{path}"):
                if place.lstrip("/") in self.files or place.lstrip("/") in self.folders:
                    return f"/{place.lstrip('/')}"
        places = {name for name in (*self.files, *self.folders) if name.endswith(f"/{path}")} if "/" in path else set()
        return f"/{places.pop()}" if len(places) == 1 else path

    def _foreign(self, path: str) -> bool:
        """Whether a module's name is one of Python's own or of a package that the project says it needs."""
        top = path.partition("/")[0]
        return top in sys.stdlib_module_names or bool(re.search(rf"(?<![\w-]){re.escape(top)}(?![\w-])", self._needed))

    @functools.cached_property
    def _needed(self) -> str:
        return "\n".join(map(self.text, self.needs))

    def script(self, path: str, near: str) -> str:
        """The module that a script finds under `./orders`, `@/lib/orders` or `@shop/orders`."""
        folder = PurePosixPath(near).parent.as_posix()
        if path.startswith("."):
            return self._module(f"{folder}/{path}")
        plain = ALIAS.sub("", path)
        within = ("", "src/", "app/") if plain != path else ("", "src/") if re.match(r"[\w-]+/", path) and not self._listed(near, path.partition("/")[0]) else ()
        for place in (*self._mapped(path, near), *self._packed(path), *(f"{above}/{folder}{plain}" for above in _above(near) for folder in within)):
            if (module := self._module(place))[1:] in self.files:
                return module
        return path

    @staticmethod
    def _module(path: str) -> str:
        return posixpath.normpath(f"/{WRITTEN.sub('', path, count=1)}").replace("//", "/")

    def _mapped(self, path: str, near: str) -> Iterator[str]:
        """Where the settings of TypeScript or of the package lead a path."""
        for folder in _above(near):
            for name in (f"{folder}/{config}".lstrip("/") for config in CONFIGS):
                if name in self.names:
                    base, paths = self._settings(name)
                    yield from (f"{under}/{place.replace('*', star, 1)}" for (under, places), star in _matched(path, paths) for place in places)
                    yield from [f"{base}/{path}"] if base is not None else ()
            if path.startswith("#") and (name := f"{folder}/package.json".lstrip("/")) in self.names:
                given = self._package(name).get("imports")
                yield from (f"{folder}/{_first(place).replace('*', star)}" for place, star in _matched(path, given if isinstance(given, dict) else {}))

    @functools.cache
    def _settings(self, name: str, steps: int = 5) -> tuple[str | None, dict[str, tuple[str, list[str]]]]:
        """The folder from which a tsconfig.json lets paths begin, and its patterns, each with the folder they count from. What it extends says the rest."""
        held, folder = _held(self.text(name)), PurePosixPath(name).parent.as_posix()
        base, paths = None, {}
        above = held.get("extends")
        for other in above if isinstance(above, list) else [above]:
            if isinstance(other, str) and other.startswith(".") and steps:
                place = posixpath.normpath(f"{folder}/{other}")
                if found := next((one for one in (place, f"{place}.json") if one in self.names), None):
                    base, paths = self._settings(found, steps - 1)
        options = held.get("compilerOptions")
        options = options if isinstance(options, dict) else {}
        if isinstance(options.get("baseUrl"), str):
            base = posixpath.normpath(f"{folder}/{options['baseUrl']}")
        if isinstance(options.get("paths"), dict):
            paths = {pattern: (base if base is not None else folder, [place for place in places if isinstance(place, str)]) for pattern, places in options["paths"].items() if isinstance(places, list)}
        return base, paths

    @functools.cache
    def _package(self, name: str) -> dict[str, Any]:
        return _held(self.text(name))

    def _listed(self, near: str, package: str) -> bool:
        """Whether a script's project takes this package from outside, so that a folder of the name is not what an import means."""
        held = [self._package(name) for folder in _above(near) if (name := f"{folder}/package.json".lstrip("/")) in self.names]
        return any(package in given for one in held for kind in ("dependencies", "devDependencies", "peerDependencies") if isinstance(given := one.get(kind), dict))

    @functools.cached_property
    def _packages(self) -> dict[str, str]:
        """The folder of each package of scripts in this project, by its name."""
        return {own: PurePosixPath(name).parent.as_posix() for name in sorted(self.names) if name.endswith("package.json") and isinstance(own := self._package(name).get("name"), str)}

    def _packed(self, path: str) -> Iterator[str]:
        """Where a package of this project keeps what `@shop/api/orders` names."""
        own = PACKAGED.match(path)
        if not own or (folder := self._packages.get(own[0])) is None:
            return
        held, within = self._package(f"{folder}/package.json".removeprefix("./")), path[own.end() + 1:]
        exports = held.get("exports")
        given = exports if isinstance(exports, dict) and any(key.startswith(".") for key in exports) else {".": exports}
        said = [_first(place).replace("*", star) for place, star in _matched(f"./{within}" if within else ".", given)]
        for one in [*said, within] if within else [*said, *(value for key in ("source", "types", "module", "main") if isinstance(value := held.get(key), str)), "", "lib"]:
            yield from self.built(folder, one)

    @staticmethod
    def built(folder: str, path: str) -> Iterator[str]:
        """Where the source may stand of a file that a package names and only builds later: `dist/index.js` is `src/index.ts`."""
        path = path.removeprefix("./")
        source = BUILT.sub("", path)
        yield from (f"{folder}/{one}" for one in dict.fromkeys((path, f"src/{path}", f"src/{source}", source)))
