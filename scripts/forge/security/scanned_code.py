"""A code file as the security scan reads it: its strings and brackets, the arguments of a call and the block of a function."""

from __future__ import annotations

import functools
import hashlib
import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from ..plan import evidence as _evidence
from ..testing import line_mutants as _line_mutants

LARGEST = 1024 * 1024  # Bytes of a file that is read.
BODY_CHARS = 20_000
UNCLOSED_CHARS = 400  # Of a call or a list whose end is missing.
INLINE = re.compile(r"=>|\bfunc(?:tion)?\b|\blambda\b|(?:^|\bmove\s*|\basync\s*)\|")
PREFIX = re.compile(r"\b(?:url_)?(?:prefix|path)\s*[:=]\s*[rf]?[\"'`](/[^\"'`]*)")
TAG = re.compile(r"<[\w.:-]+(?=\s)")
ATTRIBUTE = re.compile(r"\s+(?:(?P<name>[\w.:@#$-]+)(?:\s*=\s*(?:([\"'])[^\"']*\2|\{))?|\{)")
MARGIN = re.compile(r"^([ \t]*)(?=[^\s)\]}])", re.MULTILINE)

_BRACKET = re.compile(r"[()\[\]{}]")
PAIRS = {"(": ")", "[": "]", "{": "}"}
_STEP = re.compile(r"[,(\[{]")
_END = re.compile(r"[;()\[\]{}]")
_STOP = re.compile(r"[;()\[\]{}\n]")
_OPEN = re.compile(r"(?:[-=.,?:&|+*/%<>!\\]|\b(?:await|new|and|or|not|in))[ \t]*$")  # What ends a line that goes on in the next,
_ON = re.compile(r"\s*(?:[-=.,?:&|+*/%<>{]|(?:as|satisfies|instanceof|in|and|or)\b)")  # and what begins one that goes on with the line above.
_LINK = re.compile(r"\s*\??\.\s*(\w+)\s*(?:<[^()]*>)?\s*\(")
_CALLED = re.compile(r"(?P<on>[\w$]*|\))\s*[?!]?\s*\.\s*[\w$]+\s*(?:<[^()]*>\s*)?$")  # What stands in front of a call: its router, or the end of the call before it.
_KEY = re.compile(r"(?:async\s+)?[\"']?([\w$]+)[\"']?\s*(?::\s*)?")
# A list of parameters and a written-out return type also close at the top, but the body follows them.
_GOES_ON = {"}": re.compile(r"\s*(?:[>{|&]|\[\])"), ")": re.compile(r"(?![ \t]*(?:;|\n(?!\s*[{.])|\Z))"), "]": re.compile("")}


class Code:
    """A file without its comments. `bare` covers the inside of strings as well; both keep every character in its place."""

    def __init__(self, raw: str, suffix: str) -> None:
        self.text = _line_mutants.code(raw, suffix, strings=True)
        self.bare = _line_mutants.code(raw, suffix)
        self.suffix, self.python = suffix, suffix == ".py"
        self.closing: dict[int, int] = {}
        opened: list[re.Match[str]] = []
        for bracket in _BRACKET.finditer(self.bare):
            if bracket[0] in PAIRS:
                opened.append(bracket)
            elif any(PAIRS[one[0]] == bracket[0] for one in opened[-4:]):  # One without its partner costs only itself.
                while PAIRS[(last := opened.pop())[0]] != bracket[0]:
                    pass
                self.closing[last.start()] = bracket.start()
        self._starts = [0, *(match.end() for match in re.finditer("\n", raw))]
        self.known: dict[str, list[tuple[str, int, int]]] = {}  # What `constants` found of the names in it.

    def line(self, at: int) -> int:
        return bisect_right(self._starts, at)

    def start(self, line: int) -> int:
        """Where a line, counted from 1, begins."""
        return self._starts[line - 1]

    @functools.cached_property
    def opening(self) -> dict[int, int]:
        """Where the bracket opens that closes at each place."""
        return {close: opening for opening, close in self.closing.items()}

    @functools.cached_property
    def _long(self) -> list[tuple[int, int]]:
        return _line_mutants.long_strings(self.text, self.suffix)

    @functools.cached_property
    def whole(self) -> str:
        """`bare` with the line ends inside strings covered as well, so that each string is one piece."""
        pieces, at = [], 0
        for start, end in self._long:
            pieces += self.bare[at:start], self.bare[start:end].replace("\n", "_")
            at = end
        return "".join([*pieces, self.bare[at:]])

    def string_end(self, at: int) -> int | None:
        """Where the string ends that holds this place and goes over several lines."""
        number = bisect_right(self._long, (at, 0)) - 1
        return self._long[number][1] if number >= 0 and at < self._long[number][1] else None

    def end(self, opening: int) -> int:
        return self.closing.get(opening, min(len(self.bare), opening + UNCLOSED_CHARS))

    @functools.cached_property
    def attributes(self) -> set[int]:
        """Where the names of a tag's attributes begin, as in `<Route element={<A />} path="/a">`."""
        names = set()
        for tag in TAG.finditer(self.bare) if self.suffix in _line_mutants.SCRIPTS | _line_mutants.MARKUP else ():
            at = tag.end()
            while part := ATTRIBUTE.match(self.bare, at):
                names.add(part.start("name"))
                at = self.end(part.end() - 1) + 1 if part[0].endswith("{") else part.end()
        return names

    @functools.cached_property
    def outer(self) -> dict[int, int | None]:
        """The bracket around each bracket, in their order."""
        outer: dict[int, int | None] = {}
        above: list[int] = []
        for opening in sorted(self.closing):
            while above and self.closing[above[-1]] < opening:
                above.pop()
            outer[opening] = above[-1] if above else None
            above.append(opening)
        return outer

    @functools.cached_property
    def _openings(self) -> list[int]:
        return list(self.outer)

    def around(self, at: int) -> Iterator[int]:
        """Where each bracket opens that holds this place, the innermost first."""
        number = bisect_left(self._openings, at) - 1
        opening = self._openings[number] if number >= 0 else None
        while opening is not None:
            if self.closing[opening] >= at:
                yield opening
            opening = self.outer[opening]

    @functools.cached_property
    def margins(self) -> list[tuple[int, int]]:
        """Where each line begins that starts something, and how far in it does. One within a text or in front of a closing bracket goes on with what stands above."""
        return [(match.start(), len(match[1])) for match in MARGIN.finditer(self.whole)]

    def parts(self, opening: int) -> list[tuple[int, int]]:
        """Where each argument of a call, or entry of a list or an object, begins and ends."""
        found, start, at, end = [], opening + 1, opening + 1, self.end(opening)
        while step := _STEP.search(self.bare, at, end):
            if step[0] == ",":
                found.append((start, step.start()))
                start = at = step.end()
            else:
                at = self.end(step.start()) + 1
        spans = [(first + len(part) - len(part.lstrip()), first + len(part.rstrip())) for first, last in [*found, (start, end)] if (part := self.bare[first:last]).strip()]
        return spans

    def entries(self, opening: int) -> dict[str, tuple[int, int]]:
        """The values of an object by their names."""
        return {key[1]: (key.end(), end) for start, end in self.parts(opening) if (key := _KEY.match(self.text, start, end))}

    def links(self, at: int) -> Iterator[tuple[str, int, int]]:
        """Each call of a chain such as `.route("/a").get(b)`: its name, where that stands and where its arguments open."""
        while link := _LINK.match(self.bare, at):
            yield link[1], link.start(1), link.end() - 1
            at = self.end(link.end() - 1) + 1

    def before(self, opening: int) -> tuple[str, int, list[int]]:
        """On what a call stands, also further along a chain: the name in front, where that begins, and where the arguments open of the calls between."""
        at, between = opening, []
        while front := self._front(at):
            if front[0] != ")":
                return *front, between
            if front[1] < 0:
                break
            at = front[1]
            between.append(at)
        return "", at, between

    @functools.cache
    def _front(self, opening: int) -> tuple[str, int] | None:
        """The name in front of a call and where that begins, or a bracket and where the arguments of the call before it open, -1 where they don't."""
        if not (found := _CALLED.search(self.bare, max(0, opening - 200), opening)):
            return None
        return (found["on"], found.start("on")) if found["on"] != ")" else (")", self.opening.get(found.start("on"), -1))

    def flat(self, start: int, end: int) -> str:
        """This part with the inside of its brackets blanked."""
        pieces, at = [], start
        while bracket := re.compile(r"[(\[{]").search(self.bare, at, end):
            inside = bracket.end()
            close = max(inside, min(self.end(bracket.start()), end))
            pieces += self.bare[at:inside], " " * (close - inside)
            at = close
        return "".join([*pieces, self.bare[at:end]])

    def block(self, start: int, longest: int = BODY_CHARS) -> str:
        """From `start` to the end of the function, class or statement that begins there."""
        if self.python:
            return self._indented(start, longest)
        at, limit = start, min(len(self.bare), start + longest)
        while step := _END.search(self.bare, at, limit):
            if step[0] in ")]}":
                return self.text[start:step.start()]
            if step[0] == ";":
                return self.text[start:step.end()]
            if step.start() not in self.closing:
                at = step.end()
                continue
            at = self.end(step.start()) + 1
            if at < limit and not _GOES_ON[self.bare[at - 1]].match(self.bare, at):
                break
        return self.text[start:min(at, limit) if step else limit]

    def until(self, start: int) -> int:
        """Where the value or the statement ends that goes on here."""
        at = start
        while step := _STOP.search(self.bare, at):
            if step[0] in "([{":
                at = self.end(step.start()) + 1
            elif step[0] == "\n" and (_OPEN.search(self.bare, max(start, step.start() - 40), step.start()) or not self.python and _ON.match(self.bare, step.end())):
                at = step.end()
            else:
                return step.start()
        return len(self.bare)

    def _indented(self, start: int, longest: int) -> str:
        first = self.text.rfind("\n", 0, start) + 1
        at, depth, opened = first, None, False
        for line in self.bare[first:first + longest].splitlines(keepends=True):
            indent = len(line) - len(line.lstrip())
            depth = indent if depth is None else depth
            # A line inside a string that spans several is covered up to its end, and may stand anywhere.
            if opened and line.strip() and indent <= depth and not line.lstrip().startswith((")", "]")) and not re.match(r"_+(?:\s*$|[\"'])", line):
                break
            opened = opened or bool(re.match(r"\s*(?:async\s+def|def|class)\b", line))
            at += len(line)
        return self.text[first:at]


def decoded(raw: bytes, largest: int = LARGEST) -> str:
    """The text in a file's bytes, "" when they are more than 1 MiB, or than this, or no text."""
    wide = raw.startswith((b"\xff\xfe", b"\xfe\xff"))  # What PowerShell writes.
    if len(raw) > largest or not wide and b"\0" in raw[:8000]:
        return ""
    try:
        text = raw.decode("utf-16" if wide else "utf-8-sig")
    except UnicodeError:
        text = raw.decode("utf-16" if wide else "latin-1", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def written(path: Path, largest: int = LARGEST) -> str:
    """The text of a file, "" when it is larger than 1 MiB, or than this, or no text."""
    if text := _evidence.optional_text(path):
        return text.removeprefix("\ufeff") if "\0" not in text[:8000] else ""
    try:
        return decoded(path.read_bytes() if path.stat().st_size <= largest else b"", largest)
    except OSError:
        return ""


def short_code(text: str) -> str:
    """A piece of code for a person to read, on one line and with the brackets closed that it leaves open."""
    text, opened = " ".join(text.split())[:50].strip(" ,"), []
    for letter in text:
        if letter in PAIRS:
            opened.append(PAIRS[letter])
        elif opened and letter == opened[-1]:
            opened.pop()
    return text + "".join(reversed(opened))


class Scope(NamedTuple):
    """A router and what holds for every route on it: the address it begins with and what its making asks."""
    start: int
    end: int
    name: str
    prefix: str = ""
    asks: str = ""
    on: str = ""  # In Go: what the router is called on which it stands,
    made: bool = True  # and whether the file makes that one itself.


class Answer(NamedTuple):
    """The code behind a route: the function that answers, and what runs in front of it, such as a middleware or a decorator."""
    text: str = ""
    front: str = ""
    missing: str | None = None  # The name of the function that answers, when its code was not found.
    file: str = ""
    start: int = 0  # Where in that file its code begins.


def hashed(*texts: str) -> str:
    """What tells this code from any other, however it is laid out."""
    return hashlib.sha256(" ".join("\n".join(texts).split()).encode()).hexdigest()[:12]


def first_mark(code: Code, start: int) -> int:
    """Where the decorators or attributes above a definition begin, whatever comments stand between them."""
    first = at = code.text.rfind("\n", 0, start) + 1
    while at:
        above = code.bare.rfind("\n", 0, at - 1) + 1
        line = code.bare[above:at].rstrip()
        if line.endswith((")", "]")):  # What ends here may have begun further up.
            above = code.bare.rfind("\n", 0, code.opening.get(above + len(line) - 1, above)) + 1
        if code.bare[above:at].lstrip().startswith(("@", "#[", "//go:", "[") if code.suffix == ".cs" else ("@", "#[", "//go:")) and not (code.suffix == ".rs" and not line.endswith("]")):
            first = above
        elif line.strip():
            break
        at = above
    return min(first, start) if code.bare[first:start].strip() else start


def scope_at(scopes: list[Scope], name: str, at: int) -> Scope:
    """What holds for a router at this place: the innermost, or latest, of its name."""
    return next((scope for scope in reversed(scopes) if scope.name == name and scope.start <= at <= scope.end), Scope(0, 0, name))
