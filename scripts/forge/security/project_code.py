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
from .constants import value
from .go_names import GoNames
from .meanings import Unsure
from .module_files import ModuleFiles
from .route_files import OWN_TEST, is_addressed, makes_routes
from .running_names import SAME, Running, running
from .rust_paths import CRATE, RustPaths
from .scanned_code import Answer, Code, first_mark, written
from .script_names import CLASS, EXPORTS, SELF, ScriptNames

READ = _integrity.CODE_SUFFIXES | {".vue", ".svelte", ".astro", ".html", ".rules", ".toml", ".yml", ".yaml"}
TESTS = re.compile(r"\b(?:describe|it|test|expect|suite|beforeEach|supertest|pytest|unittest)\b\s*[.(]|\bassert\b|\btesting\.T\b|\bdef test_")
FROM = re.compile(r"\s*(?:from\s*[\"'][^\"']+[\"']|=[^\n;]*)")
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
WRITTEN = re.compile(r"\s*(?:@|(?:async\s+)?def\b|class\b)")  # How a function or a class of Python begins.
VIEWED = re.compile(r"[ \t]*\w+\s*(?::[^=\n]+)?=(?!=)\s*([\w.]+)\.as_view\(")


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
        self.modules = ModuleFiles(self.code, self.names, self.text, self.read)
        self.go = GoNames([name for name in self.code if name.endswith(".go")], self.names, self.text, self.read)
        self.scripts = ScriptNames(self.modules, self.read)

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
    def rust(self) -> RustPaths:
        crates = {own[1]: PurePosixPath(name).parent.as_posix().removeprefix(".") for name in self.names if PurePosixPath(name).name == "Cargo.toml" and (own := CRATE.search(self.text(name)))}
        return RustPaths((name for name in self.code if name.endswith(".rs")), crates, self.read, lambda name: [(file, at) for file, places in self.defined.get(name, {}).items() if file.endswith(".rs") for at in places])

    def place(self, word: str, near: str, at: int | None = None) -> tuple[str, int] | None:
        """Where the function or class is written that a file calls so, `orders.list`, at this place in it. None where the project's own files don't prove it."""
        words = re.split(r"\s*(?:[?!]?\.|::)\s*", word)
        try:
            if near.endswith(".rs"):
                found = self.rust.places(words, near, at)
            elif near.endswith(".go"):
                found = self.go.function(near, at, at + len(word)) if at is not None and re.search(r"[)}]", word) else self.go.places(words, near, at)
            else:
                member = words[0] in SELF and len(words) > 1
                return self.scripts.place(words[member:len(words) - (words[-1] in SAME and len(words) > 1 + member)], near, member, at)
        except Unsure:
            return None
        return found[0] if len(found) == 1 else None

    @functools.cached_property
    def defined(self) -> dict[str, dict[str, list[int]]]:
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
        if not code.python or WRITTEN.match(code.bare, start):
            return Answer(code.block(start), file=place[0], start=start)
        if further and (made := VIEWED.match(code.bare, start)) and (viewed := self._answer(self.place(made[1], place[0], start), False)).text:
            return viewed  # `orders = Orders.as_view("orders")`
        return Answer(code.text[start:code.until(place[1])], file=place[0], start=start)

    def _exported(self, file: str, name: str) -> tuple[str, int] | None:
        """Where the function or class is written that a script gives others under a name, None where the project's own files don't prove it."""
        try:
            return self.scripts.exported(file, name)
        except Unsure:
            return None

    def in_front(self, text: str, near: str, at: int) -> str:
        """What the decorators and dependencies of a Python function do that stands at this place, which its own code only names."""
        words = dict.fromkeys(match[1] for match in NEEDED.finditer(text)) if near.endswith(".py") else ()
        return "\n".join(filter(None, (self.definition(word, near, at).text for word in words)))

    def follow(self, name: str, code: Code, spans: list[tuple[int, int]]) -> Answer:
        """What the functions do that these arguments only name. The last argument answers; the others, and what wraps it, come first."""
        if len(spans) > 1 and code.bare[spans[-1][0]] == "{":  # `app.get("/orders", list, { beforeHandle: signedIn })`
            spans = [*spans[:-2], spans[-1], spans[-2]]
        *before, last = [running(code, *span) for span in spans] or [Running()]
        front = [*(one for each in before for one in each.names), *last.front]
        word, at = last.answer or (front.pop() if last.front and not last.written and not last.unread else ("", 0))  # `makeList(db)`
        behind = self._function(word, name, at) if word else Answer()
        first = [*(self._function(*one).text for one in ((word, name, at) for word, at in front)), self.in_front(behind.text, behind.file, behind.start)]
        return Answer(behind.text, "\n".join(filter(None, first)), None if behind.text else re.sub(r"\s+", "", word) or last.unread or None, behind.file)

    def _function(self, word: str, near: str, at: int) -> Answer:
        """What a function does that a route names. A class is none in a script, and what one of its methods checks says nothing about another."""
        place = self.place(word, near, at)
        return Answer() if place and self.read(place[0]).script and CLASS.match(self.read(place[0]).bare, place[1]) else self._answer(place)

    def exports(self, name: str) -> Iterator[tuple[str, int, Answer]]:
        """What a script hands out: each name, where it stands and the code behind it."""
        code = self.read(name)
        for match in EXPORTS.finditer(code.bare):
            if match["list"]:
                close = code.end(match.start("list"))
                source = FROM.match(code.text, close + 1)
                for start, end in code.parts(match.start("list")):
                    own, _, given = re.sub(r"\s*:\s*", " as ", code.text[start:end]).partition(" as ")
                    text = self._answer(self._exported(name, given.strip() or own.strip())).text
                    yield given.strip() or own.strip(), start, Answer(code.text[match.start():source.end() if source else close + 1] + "\n" + text, missing=None if text else own.strip())
                continue
            answer = Answer(code.block(match.start()))
            start = value(code, match.end()) if match["name"] else match.end()
            if not match["function"] and not match["its"] and start is not None:  # A value, which may only name the function.
                behind = self.follow(name, code, [(start, match.start() + len(answer.text))])
                answer = behind._replace(text=f"{answer.text}\n{behind.text}")
            yield match["named"] or match["name"] or match["common"] or "default", match.start(), answer
