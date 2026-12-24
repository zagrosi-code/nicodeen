"""The project's own code for the security scan: its files apart from tests, where each function is written, and what a named handler does."""

from __future__ import annotations

import functools
import os
import posixpath
import re
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from ..changes import changed_file as _changed_file
from ..changes import integrity as _integrity
from ..changes import provenance as _provenance
from ..core import recognize_tests as _recognize_tests
from ..plan import evidence as _evidence
from .addresses import addresses
from .route_files import OWN_TEST, is_addressed, makes_routes
from .rust_paths import CRATE, RustPaths
from .scanned_code import INLINE, Answer, Code, first_mark, written

READ = _integrity.CODE_SUFFIXES | {".vue", ".svelte", ".astro", ".html", ".rules", ".toml", ".yml", ".yaml"}
TESTS = re.compile(r"\b(?:describe|it|test|expect|suite|beforeEach|supertest|pytest|unittest)\b\s*[.(]|\bassert\b|\btesting\.T\b|\bdef test_")
EXPORTS = re.compile(r"(?<![\w$.])(?:export\s+(?:(?P<function>(?:async\s+)?function\b\s*\*?\s*(?P<named>[\w$]+))|(?:const|let|var|class)\s+(?P<name>[\w$]+)|(?P<default>default)\b(?:\s+(?:async\s+)?(?:function|class)\s+(?P<its>[\w$]+))?"
                     r"|(?:const\s*)?(?P<list>\{))|(?:module\.)?exports\.(?P<common>[\w$]+)\s*=(?!=)|module\.exports\s*(?P<whole>=)(?!=))")
FROM = re.compile(r"\s*(?:from\s*[\"']([^\"']+)[\"']|=\s*([\w$.]+))")
NEEDED = re.compile(r"(?:^[ \t]*@|\b(?:Depends|Security|method_decorator)\(\s*)(\w+(?:\.\w+)*)", re.MULTILINE)

DEFINED = re.compile(r"(?:\bfunction\s*\*?\s+|\b(?:const|let|var)\s+|\bdef\s+|\bfn\s+|\bfunc\s+(?:\([^)]*\)\s*)?|\bclass\s+|\bexports\.)(?P<name>[A-Za-z_$][\w$]*)\s*(?=[=(:<{])"
                     r"|^[ \t]+(?:(?:static|public|private|protected|override|readonly|async)\s+)*(?!(?:if|for|while|switch|catch|return|function|with|await)\b)(?P<member>[A-Za-z_$][\w$]*)"
                     r"(?=\s*(?:\([^;{}]*\)\s*(?::[^;{}=]*)?\{|[=:]\s*(?:async\s*)?(?:function\b|\([^;{}]*\)\s*(?::[^;{}=]*)?=>|\w+\s*=>)))", re.MULTILINE)
RUST_TESTS = re.compile(r"^[ \t]*#\[cfg\(test\)\]\s*(?:#\[[^\]\n]*\]\s*)*(?:pub(?:\([^)\n]*\))?\s+)?mod\s+\w+\s*(?P<open>\{)", re.MULTILINE)
GO_IMPORT = re.compile(r"^\s*(?:import\s+)?(?:(?P<alias>\w+)\s+)?\"(?P<path>[^\"\n]+)\"\s*$", re.MULTILINE)
GO_MODULE = re.compile(r"^module\s+\"?([^\s\"]+)", re.MULTILINE)
DEFAULT = re.compile(r"(?:\bexport\s+default\s+|\bmodule\.exports\s*=\s*)(?:(?P<same>[A-Za-z_$][\w$]*)\s*(?:;|$)|(?=async\b|function\b|\(|[\w$.]+\s*(?:=>|\()))", re.MULTILINE)
PACKAGE = re.compile(r"[{,]\s*\"name\"\s*:\s*\"([^\"\n]+)\"")
PACKAGED = re.compile(r"(?:@[^/]+/)?[^/]+")
MODULE = re.compile(r"(?:/(?:index|mod|__init__))?\.[^./]+$")  # What an import leaves out of a file's path.
IMPORTS = re.compile(r"\b(?:import|export|const|let|var)\b(?P<names>[^;\"'`=()]{1,2000}?)(?:\bfrom\s*|=\s*(?:await\s+)?(?:require|import)\(\s*)[\"'](?P<script>[^\"'\n]+)[\"']"
                     r"|^[ \t]*from\s+(?P<module>[\w.]+)\s+import\s+(?P<taken>\([^)]*|[^\n(]+)|^[ \t]*import\s+(?P<whole>[\w.]+)(?:[ \t]+as[ \t]+(?P<alias>\w+))?", re.MULTILINE)
IMPORTED = re.compile(r"\b(?!(?:type|as)\b)(?P<name>[A-Za-z_$][\w$]*)(?:\s*(?::|\bas\b)\s*(?P<alias>[\w$]+))?")
WORD = re.compile(r"(?<![\w$.\"'`:])[A-Za-z_$][\w$]*(?:(?:\.|::)[A-Za-z_$][\w$]*)*(?!\s*(?::(?!:)|=(?![=>]))|[\w$])")
# React Router's `app/routes.ts` says by itself which file answers where: `route("orders", "./orders.tsx", [index("./all.tsx")])`.
LISTS = re.compile(r"^(?P<app>(?:.*/)?app)/routes\.[jt]s$")
LISTED = re.compile(r"(?<![\w$])(?<![\w$)\]]\.)(?P<how>route|index|layout|prefix)\s*(?P<open>\()")
NO_NAME = frozenset("async await function func fn new null nil None undefined true false True False const let var return lambda self this".split())
RECEIVERS = frozenset({"this", "self", "bind", "call", "as_view", "default"})  # Parts of a name that name no code of the project.


def _tail(module: str) -> str:
    """The last two parts of a module's path, or its only one."""
    return "/".join(module.split("/")[-2:]).lstrip("/")


def without_rust_tests(text: str) -> str:
    """The code of a Rust file, with blanks for the modules of tests in it."""
    code = Code(text, ".rs")
    for match in RUST_TESTS.finditer(code.bare):
        start, end = match.start(), code.end(match.start("open")) + 1
        text = text[:start] + re.sub(r"[^\n]", " ", text[start:end]) + text[end:]
    return text


def go_packages(text: str) -> dict[str, str]:
    """The packages that a file of Go imports, by what it calls them."""
    return {match["alias"] or re.sub(r"/v\d+$", "", match["path"]).rpartition("/")[2]: match["path"] for match in GO_IMPORT.finditer(text)}


def script_module(path: str, near: str) -> str:
    """What a script imports, without its ending. A path from the project's top begins with a slash."""
    module = re.sub(r"\.[cm]?[jt]sx?$", "", path)
    return posixpath.normpath(f"/{PurePosixPath(near).parent.as_posix()}/{module}") if module.startswith(".") else re.sub(r"^(?:@/|~/|#/?|/)+(?:src/)?", "", module)


class Sources:
    """The project's own code, apart from its tests and what tools generate."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.names = [path.as_posix() for path in _evidence.evidence_files(root)]
        try:
            listed = _provenance.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ".", check=False) or ""
        except ValueError:  # Git is missing.
            listed = ""
        # An address can hold a word such as `build`, which elsewhere names what a tool made.
        self.names += sorted({name for name in listed.split("\0") if name and is_addressed(name) and os.path.isfile(root / name)}.difference(self.names))
        self.code: dict[str, str] = {}
        self.tests: dict[str, str] = {}
        self.large: list[str] = []
        for name in self.names:
            if PurePosixPath(name).suffix.lower() in READ:
                text = self.text(name)
                if not text and (root / name).stat().st_size > 1024 * 1024:
                    self.large.append(name)
                if "#[cfg(test)]" in text and name.endswith(".rs"):
                    text = without_rust_tests(text)
                if is_addressed(name):
                    self.code[name] = text
                elif _recognize_tests.is_test_path(name) and (_recognize_tests.is_test_path(f"{PurePosixPath(name).parent}/x") or OWN_TEST.search(name) or TESTS.search(text) or not makes_routes(name, text)):
                    self.tests[name] = text
                elif not _changed_file.GENERATED.search(name):
                    self.code[name] = text
        self._read: dict[str, Code] = {}
        self._imports: dict[str, dict[str, tuple[str, str]]] = {}
        self._told: dict[str, dict[tuple[str, str], list[tuple[str, int]]]] = {}

    def text(self, name: str) -> str:
        return written(self.root / name)

    def read(self, name: str) -> Code:
        if name not in self._read:
            self._read[name] = Code(self._own(name), PurePosixPath(name).suffix.lower())
        return self._read[name]

    def _own(self, name: str) -> str:
        """The text of a file, without the tests that Rust keeps in it; also of one that is no code of this project's own, such as a migration."""
        return self.code[name] if name in self.code else self.text(name)

    def line(self, name: str, at: int) -> int:
        return self.read(name).line(at)

    @functools.cached_property
    def listed(self) -> dict[str, list[tuple[str, str]]]:
        """The files that React Router's own list gives an address, each with what it is there, `route`, `index` or `layout`, and that address."""
        found: dict[str, list[tuple[str, str]]] = {}
        for name, text in self.code.items():
            if not (lists := LISTS.search(name)) or "@react-router/dev/routes" not in text:
                continue
            code, above = self.read(name), []  # Where each call around this one ends, and the address of what stands in it.
            for call in LISTED.finditer(code.bare):
                while above and above[-1][0] < call.start():
                    above.pop()
                given = ["".join(addresses(code, *span, True)[:1]) for span in code.parts(call.start("open"))[:2] if code.bare[span[0]] in "\"'`"]
                path = given.pop(0).strip("/") if given and call["how"] in ("route", "prefix") else ""
                path = f"{above[-1][1] if above else ''}{path and f'/{path}'}"
                above.append((code.end(call.start("open")), path))
                if given:
                    found.setdefault(posixpath.normpath(f"{lists['app']}/{given[0]}"), []).append((call["how"], path or "/"))
        return found

    def _imported(self, near: str) -> dict[str, tuple[str, str]]:
        """The names that a file imports, each with where it comes from and what it is called there. A path from the project's top begins with a slash."""
        if near not in self._imports and near.endswith(".go"):
            self._imports[near] = {name: (path, "") for name, path in go_packages(self._own(near)).items()}
        elif near not in self._imports:
            names = self._imports[near] = {}
            folder = f"/{PurePosixPath(near).parent.as_posix()}".removesuffix("/.")
            for match in IMPORTS.finditer(self._own(near)):
                if match["script"]:
                    module = self._within(script_module(match["script"], near))
                    head, _, listed = match["names"].partition("{")
                    names |= {one["name"]: (module, "default") for one in IMPORTED.finditer(re.sub(r":.*", "", head.replace("*", "")))}
                else:
                    dotted, listed = match["module"] or match["whole"], match["taken"] or ""
                    up = len(dotted) - len(dotted.lstrip("."))
                    path = dotted.lstrip(".").replace(".", "/")
                    module = posixpath.normpath("/".join([folder, *[".."] * (up - 1), path])) if up else path
                    if match["whole"]:
                        names[match["alias"] or dotted.partition(".")[0]] = (module, "")
                names |= {one["alias"] or one["name"]: (module, one["name"]) for one in IMPORTED.finditer(re.sub(r"[#/].*", "", listed))}
        return self._imports[near]

    @functools.cached_property
    def _packages(self) -> tuple[dict[str, str], set[str]]:
        """The folder of each package of scripts in this project, by its name, and what can be imported from this project."""
        named = {own[1]: PurePosixPath(name).parent.as_posix() for name in self.names if PurePosixPath(name).name == "package.json" and (own := PACKAGE.search(self.text(name)))}
        return named, {MODULE.sub("", name) for name in self.code} if named else set()

    def _within(self, module: str) -> str:
        """`@shop/api/orders` as a path from the project's top, where a package of this project holds it: `/packages/api/src/orders`."""
        folders, written = self._packages
        if not (own := PACKAGED.match(module)) or own[0] not in folders:
            return module
        paths = (posixpath.normpath(f"{folders[own[0]]}/{within}{module[own.end():]}") for within in ("", "src"))
        return next((f"/{path}" for path in paths if path in written), module)

    @functools.cached_property
    def _modules(self) -> dict[str, str]:
        """The folder of each module of Go, by the path that others import it with."""
        return {made[1]: PurePosixPath(name).parent.as_posix() for name in self.names if PurePosixPath(name).name == "go.mod" and (made := GO_MODULE.search(self.text(name)))}

    def _package(self, word: str, near: str) -> str | None:
        """The folder of this project that a file of Go imports under this name: `apiv1 "example.com/shop/routers/api/v1"`."""
        path = self._imported(near).get(word, ("", ""))[0]
        return next((posixpath.normpath(f"{folder}/{path.removeprefix(module)}".replace("//", "/")) for module, folder in self._modules.items() if f"{path}/".startswith(f"{module}/")), None)

    @functools.cached_property
    def _rust(self) -> RustPaths:
        crates = {own[1]: PurePosixPath(name).parent.as_posix().removeprefix(".") for name in self.names if PurePosixPath(name).name == "Cargo.toml" and (own := CRATE.search(self.text(name)))}
        return RustPaths((name for name in self.code if name.endswith(".rs")), crates, self.read, lambda name: [place for place in self._defined.get(name, []) if place[0].endswith(".rs")])

    def _place(self, words: list[str], near: str) -> tuple[str, int] | None:
        """Where the function or class is written: where this file imports it from, in this file, beside it, in the file or folder its name
        begins with, or in the only file that has it. None where that leaves several."""
        some = next(filter(None, self._places(words, near)), [])
        return some[0] if len(some) == 1 else None

    def _places(self, words: list[str], near: str) -> Iterator[list[tuple[str, int]]]:
        """What `_place` chooses from, the surest first."""
        if near.endswith(".rs"):
            yield self._rust.places(words, near)
            return
        folder, homes = PurePosixPath(near).parent, self._homes(words[-1])
        part = len(words) > 1  # `orders.list`: the import may name a file, or a folder that holds it.
        module, own = self._imported(near).get(words[0], ("", ""))
        if near.endswith(".go"):
            yield homes.get(("folder", self._package(words[0], near)), []) if part else []
            module = ""
        for name in (words[-1:] if part else [own, "default"]) if module else ():
            ends = {f"/{module.lstrip('/')}", *([posixpath.normpath(f"/{module.lstrip('/')}/{own}")] if part else [])}
            yield list({place: None for end in ends for place in self._homes(name).get(("module", _tail(end)), []) if f"/{MODULE.sub('', place[0])}".endswith(end)})
        named = homes.get(("named", words[-2]), []) if part else []
        # `orders := api.OrderAPI{DB: db}` says in which package the methods of `orders` stand and, as `api.NewOrderAPI(db)` does, on which type.
        if part and near.endswith(".go") and (made := re.search(rf"\b{re.escape(words[0])}\s*:?=\s*&?(?:(\w+)\.)?(\w+)\s*[{{(]", self.code[near])):
            packed = homes.get(("package", made[1] or folder.name), [])
            yield [place for place in packed if re.match(rf"func\s*\(\s*\w*\s*\*?{made[2].removeprefix('New')}\b", self.code[place[0]][place[1]:place[1] + 200])]
            yield list(set(packed).intersection(named))
            yield packed if len(packed) == 1 else []
        yield homes.get(("file", near), [])
        yield homes.get(("folder", folder.as_posix()), [])
        yield named
        yield self._defined.get(words[-1], [])

    def _homes(self, name: str) -> dict[tuple[str, str], list[tuple[str, int]]]:
        """The places of a name by what tells them apart, as a thousand files may each have one."""
        if name not in self._told:
            homes = self._told[name] = {}
            for place in self._defined.get(name, []):
                path, module = PurePosixPath(place[0]), f"/{MODULE.sub('', place[0])}"
                for key in {("module", _tail(module)), ("module", module.rpartition("/")[2]), ("file", place[0]), ("folder", path.parent.as_posix()), ("package", path.parent.name), ("named", path.stem), ("named", path.parent.name)}:
                    homes.setdefault(key, []).append(place)
        return self._told[name]

    @functools.cached_property
    def _defined(self) -> dict[str, list[tuple[str, int]]]:
        """Where every function and class is written, and what each script hands out by default."""
        found: dict[str, list[tuple[str, int]]] = {}
        for file, text in self.code.items():
            own: dict[str, int] = {}
            for match in DEFINED.finditer(text):
                if not text[text.rfind("\n", 0, match.start()) + 1:match.end()].lstrip().startswith(("//", "#", "*", "/*")):
                    own.setdefault(match["name"] or match["member"], match.start())
                    found.setdefault(match["name"] or match["member"], []).append((file, match.start()))
            if (given := DEFAULT.search(text)) and (at := own.get(given["same"]) if given["same"] else given.start()) is not None:
                found.setdefault("default", []).append((file, at))
        return found

    def definition(self, word: str, near: str) -> Answer:
        """What a function or class named here does, with the decorators above it, or nothing where it is not clear which one is meant."""
        words = [part for part in re.split(r"\.|::", word) if part not in RECEIVERS]
        if not words or not (place := self._place(words, near)):
            return Answer()
        file, start = place
        code = self.read(file)
        return Answer(code.block(first_mark(code, start)), file=file)

    def in_front(self, text: str, near: str) -> str:
        """What the decorators and dependencies of a Python function do, which its own code only names."""
        words = dict.fromkeys(match[1] for match in NEEDED.finditer(text)) if near.endswith(".py") else ()
        return "\n".join(filter(None, (self.definition(word, near).text for word in words)))

    def follow(self, name: str, code: Code, spans: list[tuple[int, int]]) -> Answer:
        """What the functions do that these arguments only name. The last argument answers; the others, and what wraps it, come first."""
        own, front, file, missing = [], [], "", None
        for start, end in spans:
            inline = INLINE.search(code.bare[start:end])
            words: dict[str, bool] = {}  # Whether each is called here, as `wrap` is in `wrap(handler)`.
            for match in WORD.finditer(code.bare, start, start + inline.start() if inline else end):
                if match[0] not in NO_NAME and len(words) < 8:
                    words.setdefault(match[0], bool(re.match(r"\s*\(", code.bare[match.end():end])))
            answers = [] if inline or (start, end) != spans[-1] else [word for word, called in words.items() if not called] or list(words)
            for word, called in words.items():
                found = self.definition(word, name) if called or not inline else Answer()
                if word in answers:
                    own.append(found.text)
                    file, missing = found.file or file, word
                    front.append(self.in_front(found.text, found.file))
                else:
                    front.append(found.text)
        return Answer("\n".join(filter(None, own)), "\n".join(filter(None, front)), None if any(own) else missing, file)

    def exports(self, name: str) -> Iterator[tuple[str, int, Answer]]:
        """What a script hands out: each name, where it stands and the code behind it."""
        code = self.read(name)
        for match in EXPORTS.finditer(code.bare):
            if match["list"]:
                close = code.end(match.start("list"))
                source = FROM.match(code.text, close + 1)
                for start, end in code.parts(match.start("list")):
                    own, _, given = code.text[start:end].partition(" as ")
                    text = self.definition(source[2] if source and source[2] else own.strip(), name).text
                    yield given.strip() or own.strip(), start, Answer(code.text[match.start():source.end() if source else close + 1] + "\n" + text, missing=None if text else own.strip())
                continue
            answer = Answer(code.block(match.start()))
            if not match["function"] and not match["its"]:  # A value, which may only name the function.
                behind = self.follow(name, code, [(match.end(), match.start() + len(answer.text))])
                answer = behind._replace(text=f"{answer.text}\n{behind.text}")
            yield match["named"] or match["name"] or match["common"] or "default", match.start(), answer
