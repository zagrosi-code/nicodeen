"""A code file as the security scan reads it: its strings and brackets, the arguments of a call, the block of a function, and the addresses an argument names."""

from __future__ import annotations

import functools
import hashlib
import re
from bisect import bisect_right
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
CONSTANT = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?:?=\s*[\"'`]([^\"'`\n]*)[\"'`]")
GIVES = re.compile(r"\b(?:(?:const|var)\s*|(?:def|fun|function)\b[^()\n]*)$")  # What stands before the bracket of Go's constants, or of parameters with defaults.
TAG = re.compile(r"<[\w.:-]+(?=\s)")
ATTRIBUTE = re.compile(r"\s+(?:[\w.:@#$-]+(?:\s*=\s*(?:([\"'])[^\"']*\1|\{))?|\{)")
PATH_NAME = re.compile(r"^(?:[A-Z][A-Z\d_]+(?:\.\w+)*|[\w$.]*(?:[pP]ath|[rR]oute|[uU]rl|[eE]ndpoint|[pP]refix)s?(?:\.\w+)*)$")
ADDRESS = re.compile(r"(?:[A-Z]+ )?[/*]")  # Go's own server names the method in front of the path.
PIECE = re.compile(r"\s*(?:(?P<text>[rRfFbB]{0,2}[\"'`])|(?P<name>[A-Za-z_$][\w$]*(?:\.\w+)*))")

_BRACKET = re.compile(r"[()\[\]{}]")
PAIRS = {"(": ")", "[": "]", "{": "}"}
_STEP = re.compile(r"[,(\[{]")
_END = re.compile(r"[;()\[\]{}]")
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
    def _constants(self) -> dict[str, str]:
        given: dict[str, set[str]] = {}
        attributes = self._attributes() if self.suffix in _line_mutants.SCRIPTS | _line_mutants.MARKUP else set()
        around: list[tuple[int, int]] = []
        brackets = sorted(self.closing.items(), reverse=True)
        for match in CONSTANT.finditer(self.text):
            while brackets and brackets[-1][0] < match.start():
                around.append(brackets.pop())
            while around and around[-1][1] < match.start():
                around.pop()
            opening, closing = around[-1] if around else (0, 0)
            called = self.bare[opening:opening + 1] == "(" and around and not GIVES.search(self.bare[max(0, opening - UNCLOSED_CHARS):opening]) and not self.bare.startswith("=>", closing + 2)
            if not called and match.start(2) not in attributes:
                given.setdefault(match[1], set()).add(match[2])
        return {name: texts.pop() for name, texts in given.items() if len(texts) == 1}

    def _attributes(self) -> set[int]:
        """Where the texts begin that a tag gives its attributes, as in `<Route element={<A />} path="/a">`."""
        texts = set()
        for tag in TAG.finditer(self.bare):
            at = tag.end()
            while part := ATTRIBUTE.match(self.bare, at):
                texts.add(part.end(1))
                at = self.end(part.end() - 1) + 1 if part[0].endswith("{") else part.end()
        return texts

    def constant(self, name: str, other: str) -> str:
        """The one text that this file gives a name, or `other`."""
        return self._constants.get(name, other)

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
        while found := _CALLED.search(self.bare, max(0, at - 200), at):
            if found["on"] != ")":
                return found["on"], found.start("on"), between
            if (opened := self.opening.get(found.start("on"))) is None:
                break
            at = opened
            between.append(at)
        return "", at, between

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


class Answer(NamedTuple):
    """The code behind a route: the function that answers, and what runs in front of it, such as a middleware or a decorator."""
    text: str = ""
    front: str = ""
    missing: str | None = None  # The name of the function that answers, when its code was not found.
    file: str = ""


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
        if code.bare[above:at].lstrip().startswith(("@", "#[", "//go:", "[") if code.suffix == ".cs" else ("@", "#[", "//go:")):
            first = above
        elif line.strip():
            break
        at = above
    return min(first, start) if code.bare[first:start].strip() else start


def join_address(prefix: str, path: str) -> str:
    return "/" + "/".join(part.strip("/") for part in (prefix, path) if part.strip("/")) if prefix else path


def addresses(code: Code, start: int, end: int, loose: bool) -> list[str]:
    """The addresses an argument names: a string, a list of them, a pattern, or parts put together. Unless `loose`, one has to look like a path."""
    if code.bare[start:end][:1] == "[":
        return [path for one in code.parts(start) for path in addresses(code, *one, loose)]
    if code.bare[start:end][:1] == "(" and code.end(start) == end - 1:
        return addresses(code, *(code.parts(start) or [(end, end)])[0], loose)
    if code.bare[start:end][:1] == "/":
        return [code.text[start:end][:60]]
    at, path, named = start, "", False
    while piece := PIECE.match(code.bare, at, end):
        if piece["text"]:
            at = code.bare.find(piece["text"][-1], piece.end(), end) + 1
            path += re.sub(r"(?<!\{)\$?\{([\w$]+)\}(?!\})", lambda match: code.constant(match[1], match[0]) if "`" in piece["text"] or "f" in piece["text"].lower() else match[0], code.text[piece.end():at - 1])
        else:
            at = piece.end()
            path += code.constant(piece["name"], f"${{{piece['name']}}}")
            named = named or bool(PATH_NAME.match(piece["name"]))
        rest = code.bare[at:end].lstrip()
        if not rest:
            return [path] if loose or named or ADDRESS.match(path) else []
        if rest.startswith(("||", "??")):  # `BASE || "/api"`: what stands there unless someone sets another.
            return addresses(code, end - len(rest[2:].lstrip()), end, loose) if path.startswith("${") else [path]
        if beside := piece["text"] and re.match(r"[rRfFbB]{0,2}[\"']", rest):  # `r"^orders/" r"(?P<id>\d+)/$"`
            at = end - len(rest)
        elif rest.startswith("+"):
            at = end - len(rest) + 1
        if not beside and not rest.startswith("+"):
            break
    return ["${" + " ".join(code.text[start:end].split())[:60] + "}"] if loose and not INLINE.search(code.bare[start:end]) else []


def scope_at(scopes: list[Scope], name: str, at: int) -> Scope:
    """What holds for a router at this place: the innermost, or latest, of its name."""
    return next((scope for scope in reversed(scopes) if scope.name == name and scope.start <= at <= scope.end), Scope(0, 0, name))
