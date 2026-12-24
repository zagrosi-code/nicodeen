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
from .go_names import GoNames
from .module_files import ModuleFiles
from .route_files import OWN_TEST, is_addressed, makes_routes
from .rust_paths import CRATE, RustPaths
from .scanned_code import INLINE, Answer, Code, first_mark, written
from .script_names import SELF, ScriptNames

READ = _integrity.CODE_SUFFIXES | {".vue", ".svelte", ".astro", ".html", ".rules", ".toml", ".yml", ".yaml"}
TESTS = re.compile(r"\b(?:describe|it|test|expect|suite|beforeEach|supertest|pytest|unittest)\b\s*[.(]|\bassert\b|\btesting\.T\b|\bdef test_")
EXPORTS = re.compile(r"(?<![\w$.])(?:export\s+(?:(?P<function>(?:async\s+)?function\b\s*\*?\s*(?P<named>[\w$]+))|(?:const|let|var|class)\s+(?P<name>[\w$]+)|(?P<default>default)\b(?:\s+(?:async\s+)?(?:function|class)\s+(?P<its>[\w$]+))?"
                     r"|(?:const\s*)?(?P<list>\{))|(?:module\.)?exports\.(?P<common>[\w$]+)\s*=(?!=)|module\.exports\s*(?P<whole>=)(?!=))")
FROM = re.compile(r"\s*(?:from\s*[\"']([^\"']+)[\"']|=\s*([\w$.]+))")
NEEDED = re.compile(r"(?:^[ \t]*@|\b(?:Depends|Security|method_decorator)\(\s*)(\w+(?:\.\w+)*)", re.MULTILINE)

DEFINED = re.compile(r"(?:\bfunction\s*\*?\s+|\b(?:const|let|var)\s+|\bdef\s+|\bfn\s+|\bfunc\s+(?:\([^)]*\)\s*)?|\bclass\s+|\bexports\.)(?P<name>[A-Za-z_$][\w$]*)\s*(?=[=(:<{]|(?:extends|implements)\b)"
                     r"|^[ \t]+(?:(?:static|public|private|protected|override|readonly|async)\s+)*(?!(?:if|for|while|switch|catch|return|function|with|await)\b)(?P<member>[A-Za-z_$][\w$]*)"
                     r"(?=\s*(?:\([^;{}]*\)\s*(?::[^;{}=]*)?\{|[=:]\s*(?:async\s*)?(?:function\b|\([^;{}]*\)\s*(?::[^;{}=]*)?=>|\w+\s*=>)))", re.MULTILINE)
RUST_TESTS = re.compile(r"^[ \t]*#\[cfg\(test\)\]\s*(?:#\[[^\]\n]*\]\s*)*(?:pub(?:\([^)\n]*\))?\s+)?mod\s+\w+\s*(?P<open>\{)", re.MULTILINE)
DEFAULT = re.compile(r"(?:\bexport\s+default\s+|\bmodule\.exports\s*=\s*)(?:(?P<same>[A-Za-z_$][\w$]*)\s*(?:;|$)|(?=async\b|function\b|\(|[\w$.]+\s*(?:=>|\()))", re.MULTILINE)
WORD = re.compile(r"(?<![\w$.\"'`:])[A-Za-z_$][\w$]*(?:(?:\.|::)[A-Za-z_$][\w$]*)*(?!\s*(?::(?!:)|=(?![=>]))|[\w$])")
# React Router's `app/routes.ts` says by itself which file answers where: `route("orders", "./orders.tsx", [index("./all.tsx")])`.
LISTS = re.compile(r"^(?P<app>(?:.*/)?app)/routes\.[jt]s$")
LISTED = re.compile(r"(?<![\w$])(?<![\w$)\]]\.)(?P<how>route|index|layout|prefix)\s*(?P<open>\()")
NO_NAME = frozenset("async await function func fn new null nil None undefined true false True False const let var return lambda self this".split())
RECEIVERS = SELF | {"bind", "call", "as_view", "default"}  # Parts of a name that name no code of the project.
MADE_ANSWER = re.compile(r"[)}]\s*\.\s*(\w+)\s*$")
VALUE = re.compile(r"[ \t]*\w+\s*(?::[^=\n]+)?=(?!=)\s*(?:(?P<viewed>[\w.]+)\.as_view\()?")
STEP = re.compile(r"[(\[{\n]")


def without_rust_tests(text: str) -> str:
    """The code of a Rust file, with blanks for the modules of tests in it."""
    code = Code(text, ".rs")
    for match in RUST_TESTS.finditer(code.bare):
        start, end = match.start(), code.end(match.start("open")) + 1
        text = text[:start] + re.sub(r"[^\n]", " ", text[start:end]) + text[end:]
    return text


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
        self.modules = ModuleFiles(self.code, self.names, self.text)
        self.go = GoNames([name for name in self.code if name.endswith(".go")], self.names, self.text, self.read)
        self.scripts = ScriptNames(self.modules, self.read, lambda name, file: self._defined.get(name, {}).get(file, []))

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

    @functools.cached_property
    def _rust(self) -> RustPaths:
        crates = {own[1]: PurePosixPath(name).parent.as_posix().removeprefix(".") for name in self.names if PurePosixPath(name).name == "Cargo.toml" and (own := CRATE.search(self.text(name)))}
        return RustPaths((name for name in self.code if name.endswith(".rs")), crates, self.read, lambda name: [(file, at) for file, places in self._defined.get(name, {}).items() if file.endswith(".rs") for at in places])

    def place(self, word: str, near: str, at: int | None = None) -> tuple[str, int] | None:
        """Where the function or class is written that a file calls so, `orders.list`, at this place in it. None where the imports and the project's own files
        don't say it, or name several."""
        words = re.split(r"\s*(?:\??\.|::)\s*", word)
        if near.endswith(".rs"):
            found = self._rust.places(words[word.startswith("self."):], near)
        elif near.endswith(".go"):
            found = self.go.places(words, near, at)
        else:
            named = [part for part in words if part not in RECEIVERS]
            found = self.scripts.places(named, near, words[0] in SELF) if named else []
        return found[0] if len(found) == 1 else None

    @functools.cached_property
    def _defined(self) -> dict[str, dict[str, list[int]]]:
        """Where every function and class is written, by its name and file."""
        found: dict[str, dict[str, list[int]]] = {}
        for file, text in self.code.items():
            for match in DEFINED.finditer(text):
                if not text[text.rfind("\n", 0, match.start()) + 1:match.end()].lstrip().startswith(("//", "#", "*", "/*")):
                    found.setdefault(match["name"] or match["member"], {}).setdefault(file, []).append(match.start())
        return found

    def definition(self, word: str, near: str, at: int | None = None) -> Answer:
        """What a function or class named here does, with the decorators above it, or nothing where it is not clear which one is meant."""
        return self._answer(self.place(word, near, at))

    def _answer(self, place: tuple[str, int] | None, further: bool = True) -> Answer:
        if not place:
            return Answer()
        code = self.read(place[0])
        start = first_mark(code, place[1])
        if not code.python or not (value := VALUE.match(code.bare, start)):
            return Answer(code.block(start), file=place[0])
        if further and value["viewed"] and (viewed := self._answer(self.place(value["viewed"], place[0]), False)).text:
            return viewed  # `orders = Orders.as_view("orders")`
        at = value.end("viewed") if value["viewed"] else value.end()
        while (step := STEP.search(code.bare, at)) and step[0] != "\n":
            at = code.end(step.start()) + 1
        return Answer(code.text[start:step.start() if step else len(code.text)], file=place[0])

    def in_front(self, text: str, near: str) -> str:
        """What the decorators and dependencies of a Python function do, which its own code only names."""
        words = dict.fromkeys(match[1] for match in NEEDED.finditer(text)) if near.endswith(".py") else ()
        return "\n".join(filter(None, (self.definition(word, near).text for word in words)))

    def follow(self, name: str, code: Code, spans: list[tuple[int, int]]) -> Answer:
        """What the functions do that these arguments only name. The last argument answers; the others, and what wraps it, come first."""
        own, front, file, missing = [], [], "", None
        for start, end in spans:
            inline = INLINE.search(code.bare[start:end])
            words: dict[str, tuple[bool, int]] = {}  # Whether each is called here, as `wrap` is in `wrap(handler)`, and where it stands.
            for match in WORD.finditer(code.bare, start, start + inline.start() if inline else end):
                if match[0] not in NO_NAME and len(words) < 8:
                    words.setdefault(match[0], (bool(re.match(r"\s*\(", code.bare[match.end():end])), match.start()))
            if name.endswith(".go") and (start, end) == spans[-1] and (whole := MADE_ANSWER.search(code.bare[start:end])):  # `orders.New(db).List`
                found = self.go.function(name, start, end)
                behind = self._answer(found[0] if len(found) == 1 else None)
                own.append(behind.text)
                file, missing, words = behind.file or file, whole[1], {}
            answers = [] if inline or (start, end) != spans[-1] else [word for word, (called, _) in words.items() if not called] or list(words)
            for word, (called, at) in words.items():
                found = self.definition(word, name, at) if called or not inline else Answer()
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
                    text = self.definition(source[2] if source and source[2] else (given if source else own).strip() or own.strip(), name).text
                    yield given.strip() or own.strip(), start, Answer(code.text[match.start():source.end() if source else close + 1] + "\n" + text, missing=None if text else own.strip())
                continue
            answer = Answer(code.block(match.start()))
            if not match["function"] and not match["its"]:  # A value, which may only name the function.
                behind = self.follow(name, code, [(match.end(), match.start() + len(answer.text))])
                answer = behind._replace(text=f"{answer.text}\n{behind.text}")
            yield match["named"] or match["name"] or match["common"] or "default", match.start(), answer
