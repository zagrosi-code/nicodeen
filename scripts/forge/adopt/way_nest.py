"""Tell whether the servers on which a program's controllers answer start the program, or can hang under an address inside another one.

NestJS makes its server itself, `app.getHttpAdapter().getInstance()`, or is told one, `new ExpressAdapter(server)`. `Served` follows the first as `Uses`
follows a router, and `Whole` asks of the second what it asks of any. Where that is not known, all addresses of controllers are marked."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
import functools
import re

from ..security import constants as _constants
from ..security import go_names as _go_names
from ..security import scanned_code as _scanned_code
from ..security.meanings import before
from .way_hung import Hangers, Part
from .way_routers import Made, given
from .way_uses import CALL, CALLED, THING, Path, Uses, callee

MOST = 20  # A file with more servers than that is not read.
INSTANCE = re.compile(r"[?!]?\.\s*getInstance\s*(?:<[\w\s.,<>]{0,100}>\s*)?\(")
MAKES = re.compile(r"(?<![\w$.])create(?:Express|Koa)Server\s*\(")
USED = ("getInstance", r"Adapter\b", r"(?:Express|Koa)Server\b")
ADAPTER = r"\w{0,40}(?:Express|Fastify|Hono|Koa)\w{0,40}Adapter"  # Those of queues, databases and sockets are told no server.
EXTENDS = re.compile(rf"\bclass\s+(\w+)\s+extends\s+(?:{ADAPTER}|AbstractHttpAdapter)\b")  # A project can have one of its own.
TOLD = re.compile(r"(?<![\w$.])(?:new\s+(?P<kind>\w+)|use(?:Express|Koa)Server)\s*\(")
WRITTEN = re.compile(r"(?P<name>[\w$]+(?:\s*\.\s*[\w$]+)*)(?:!|\s+(?:as|satisfies)\b[^()]*)?")
CLASS = re.compile(r"(?:\A|\.)\s*[A-Z][\w$]*\Z")
HEAD = re.compile(r"(?:[\s(]|\b(?:await|new)\b){0,40}(?P<name>[A-Za-z_$][\w$]*)")
TOP = re.compile(r"([\"'`])/?\1")
HANGS = re.compile(r"\.\s*(?P<how>use|route|register|mount)\s*(?:<[^<>()]{0,100}>\s*)?\(")
# `server.emit("request", req, res)` hands on requests to a server of any name, and `server.listeners("request")[0]` gives what answers them.
ASKED = re.compile(r"\bemit\s*\(\s*[\"'`]request[\"'`]\s*,[^,()]{1,80},[^,()]{1,80}\)|\b(?:l|rawL)isteners\s*\(\s*[\"'`]request[\"'`]\s*\)")
THROWN = re.compile(r"(?:\A|[;{})]|\b(?:else|do)\s|[\w$\]\"'`][^\S\n]*\n)\s*(?:(?:await|void)\s+)*\Z")  # What stands in front of a statement.
OTHER = re.compile(r"\bgetHttpServer\b")  # What NestJS has besides, which answers like the server.


@functools.cache
def hanging(code: _scanned_code.Code) -> list[tuple[int, int]]:
    """The calls that can hang a server up with an address in front, without those inside of them: `site.use(server)` puts nothing there."""
    found = [(0, 0)]
    for match in HANGS.finditer(code.bare):
        if (opening := match.end() - 1) > found[-1][1] and (match["how"] != "use" or len(code.parts(opening)) > 1):
            found.append((opening, code.end(opening)))
    return found[1:]


def own_adapters(texts: Iterable[str]) -> set[str]:
    return {name for text in texts if "Adapter" in text for name in EXTENDS.findall(text)}


def servers(code: _scanned_code.Code) -> Iterator[tuple[int, int]]:
    """Where each expression begins and ends that gives the server which NestJS or routing-controllers made."""
    for match in INSTANCE.finditer(code.bare):
        at = before(code, match.start())
        start = code.begins(at)
        held = code.bare[max(start, at - 200):at]
        how, _, end = given(code, held, start) if re.fullmatch(r"[\w$]+", held) else ("", 0, 0)
        value = _constants.value(code, end) if how == "assigned" else None
        if "dapter" in held or value is not None and "dapter" in code.bare[value:code.until(value)] or hanging(code) and not CLASS.search(held):
            yield start, code.end(match.end() - 1) + 1
    for match in MAKES.finditer(code.bare):
        yield match.start(), code.end(match.end() - 1) + 1


def told(code: _scanned_code.Code, own: set[str]) -> Iterator[tuple[int, int]]:
    """Where what stands begins and ends that an adapter for NestJS or routing-controllers is told first."""
    for match in TOLD.finditer(code.bare):
        if not match["kind"] or match["kind"] in own or re.fullmatch(ADAPTER, match["kind"]):
            yield from code.parts(match.end() - 1)[:1]


class Served(Uses):
    """The way of the servers that NestJS made."""

    def __init__(self, hangers: Hangers, made: Iterable[tuple[str, int, int]]) -> None:
        super().__init__(hangers, Made("", -1, -1, False), False)
        self.files: set[str] = set()  # Those that give it to a member of something.
        for one in made:
            self._follow(*one, ())

    def know(self) -> set[tuple[str, int]]:
        while self.todo:
            self._goes(*self.todo.pop())
        return self.passed

    def _used(self, file: str, code: _scanned_code.Code, start: int, end: int, path: Path) -> None:
        opening, front = next(code.around(start), None), before(code, start)
        *others, last = code.parts(opening) if opening is not None and code.bare[opening] == "(" and callee(code, opening)[1].endswith(".use") else [(0, 0)]
        if path in ((), (THING,)) and last == (start, end) and all(TOP.fullmatch(code.text, *one) for one in others):  # `site.use(server)`
            if any(address.strip("/") for address in self.hangers.over(file, opening)):
                self._stop(file, start)
        elif code.bare[front - 2:front] in ("??", "||"):  # `server = server ?? (await start())`
            self._follow(file, code.begins(before(code, front - 2)), end, path)
        else:
            super()._used(file, code, start, end, path)

    def _member(self, file: str, name: str, path: Path, kind: _go_names.Kind | None = None) -> None:
        self.files.add(file)
        super()._member(file, name, path, kind)

    def _holds(self, part: Part, said: str) -> bool:
        return part.file in self.files

    def _meant(self, file: str, near: str, at: int, path: Path, end: int = 0) -> bool:
        """Methods of many classes have the same name, `init` or `start`. One counts where it is known to be the file's, where what it gives back is used, and
        where something is hung up."""
        code = self.sources.read(near)
        used = end and CALLED.match(code.bare, end) and not THROWN.search(code.bare, max(0, at - 200), at)
        return path[:1] != (CALL,) or bool(used or hanging(code)) or self._from(file, near, at)

    def _from(self, file: str, near: str, at: int, steps: int = 4) -> bool:
        """Whether what begins here is known to be of a file: `Made`, or the `made` of `const made = new Made()`."""
        code = self.sources.read(near)
        if near == file or not steps or not (named := HEAD.match(code.bare, at)):
            return near == file
        how, _, end = given(code, named["name"], named.start("name"))
        if how == "assigned" and (value := _constants.value(code, end)) is not None:
            return self._from(file, near, value, steps - 1)
        module, own = self.modules.imports(near).get(named["name"], ("", ""))
        return bool(module) and file in (self.modules.file(module, near), self.modules.file(f"{module}/{own}", near))
