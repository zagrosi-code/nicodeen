"""Read a source file so that its comments, its strings and its code can be told apart."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterator
from pathlib import Path
import re

from . import evidence as _evidence
from . import line_mutants as _line_mutants

SCRIPTS = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte", ".astro"})
BODY_CHARS = 20_000
UNCLOSED_CHARS = 400  # Of a call or a list whose end is missing.
CONSTANT = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?:?=\s*[\"'`]([^\"'`\n]*)[\"'`]")
_BRACKET = re.compile(r"[()\[\]{}]")
PAIRS = {"(": ")", "[": "]", "{": "}"}
_STEP = re.compile(r"[,(\[{]")
_END = re.compile(r"[;()\[\]{}]")
_LINK = re.compile(r"\s*\??\.\s*(\w+)\s*(?:<[^()]*>)?\s*\(")
_KEY = re.compile(r"(?:async\s+)?[\"']?([\w$]+)[\"']?\s*(?::\s*)?")
# A list of parameters and a written-out return type also close at the top, but the body follows them.
_GOES_ON = {"}": re.compile(r"\s*(?:[>{|&]|\[\])"), ")": re.compile(r"(?![ \t]*(?:;|\n(?!\s*[{.])|\Z))"), "]": re.compile("")}


class Code:
    """A file without its comments. `bare` covers the inside of strings as well; both keep every character in its place."""

    def __init__(self, raw: str, suffix: str) -> None:
        self.text = _line_mutants.code(raw, suffix, strings=True)
        self.bare = _line_mutants.code(raw, suffix)
        self.python = suffix == ".py"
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
        self._constants: dict[str, str] | None = None

    def line(self, at: int) -> int:
        return bisect_right(self._starts, at)

    def start(self, line: int) -> int:
        """Where a line, counted from 1, begins."""
        return self._starts[line - 1]

    def end(self, opening: int) -> int:
        return self.closing.get(opening, min(len(self.bare), opening + UNCLOSED_CHARS))

    def constant(self, name: str, other: str) -> str:
        """The text that this file gives a name, or `other`."""
        if self._constants is None:
            self._constants = {}
            for match in CONSTANT.finditer(self.text):
                self._constants.setdefault(match[1], match[2])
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

    def flat(self, start: int, end: int) -> str:
        """This part with the inside of its brackets blanked."""
        pieces, at = [], start
        while bracket := re.compile(r"[(\[{]").search(self.bare, at, end):
            inside = bracket.end()
            close = max(inside, min(self.end(bracket.start()), end))
            pieces += self.bare[at:inside], " " * (close - inside)
            at = close
        return "".join([*pieces, self.bare[at:end]])

    def block(self, start: int) -> str:
        """From `start` to the end of the function, class or statement that begins there."""
        if self.python:
            return self._indented(start)
        at, limit = start, min(len(self.bare), start + BODY_CHARS)
        while step := _END.search(self.bare, at, limit):
            if step[0] in ")]}":
                return self.text[start:step.start()]
            if step[0] == ";":
                return self.text[start:step.end()]
            at = self.end(step.start()) + 1
            if at < limit and not _GOES_ON[self.bare[at - 1]].match(self.bare, at):
                break
        return self.text[start:min(at, limit) if step else limit]

    def _indented(self, start: int) -> str:
        first = self.text.rfind("\n", 0, start) + 1
        at, depth, opened = first, None, False
        for line in self.bare[first:first + BODY_CHARS].splitlines(keepends=True):
            indent = len(line) - len(line.lstrip())
            depth = indent if depth is None else depth
            # A line inside a string that spans several is covered up to its end, and may stand anywhere.
            if opened and line.strip() and indent <= depth and not line.lstrip().startswith((")", "]")) and not re.match(r"_+(?:\s*$|[\"'])", line):
                break
            opened = opened or bool(re.match(r"\s*(?:async\s+def|def|class)\b", line))
            at += len(line)
        return self.text[first:at]


def written(path: Path) -> str:
    """The text of a file, "" when it is larger than 1 MiB or no text."""
    if text := _evidence.optional_text(path):
        return text.removeprefix("\ufeff") if "\0" not in text[:8000] else ""
    try:
        raw = path.read_bytes() if path.stat().st_size <= 1024 * 1024 else b""
    except OSError:
        return ""
    wide = raw.startswith((b"\xff\xfe", b"\xfe\xff"))  # What PowerShell writes.
    return raw.decode("utf-16" if wide else "latin-1", "replace") if wide or b"\0" not in raw[:8000] else ""


def first_mark(code: Code, start: int) -> int:
    """Where the decorators or attributes above a definition begin."""
    first = code.text.rfind("\n", 0, start) + 1
    while first:
        above = code.bare.rfind("\n", 0, first - 1) + 1
        line = code.bare[above:first].strip()
        opening = next((opening for opening, close in code.closing.items() if above <= close < first and opening < above), None) if line[:1] in (")", "]") else None
        above = code.bare.rfind("\n", 0, opening) + 1 if opening is not None else above
        if not code.bare[above:first].lstrip().startswith(("@", "#[")):
            break
        first = above
    return min(first, start) if code.bare[first:start].strip() else start
