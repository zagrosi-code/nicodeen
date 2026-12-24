"""Say which code a sentence is about, and later whether that code is still there and still says the same.

A citation is `src/cart.ts#addItem`, `src/cart.ts#Cart.add`, `tests/cart.test.ts#adds a product` or, where a name won't
do, `src/cart.ts#L10-L42`. Its hash leaves out comments and layout, so that only a change to what runs counts."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
import contextlib
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
from typing import Any, NamedTuple

from ..core import storage as _storage
from ..security import scanned_code as _scanned_code
from ..testing import line_mutants as _line_mutants

LONGEST = 400  # Lines a citation may span: past that it says nothing about where a behavior lives.
CITED = re.compile(r"(?P<file>[^#]+?)(?:#(?P<name>\S.*)|:(?P<first>\d+)(?:-(?P<last>\d+))?)?")
LINES = re.compile(r"L(\d+)(?:-L?(\d+))?")

ENDED = frozenset({".rb", ".rake", ".ex", ".exs", ".lua", ".cr", ".jl"})  # A block closes there with `end`.
UNMARKED = frozenset({".kt", ".kts", ".scala", ".swift"})  # A statement ends there with its line.
LAID_OUT = frozenset({".py", ".yml", ".yaml", ".pug", ".haml", ".slim", ".sass", ".coffee", ".nim", ".fs", ".hs"})  # Indentation has a meaning there.
BRACES = _line_mutants.SCRIPTS | {".java", ".cs", ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".dart", ".php", ".groovy", ".sh", ".bash"}
VALUES = r"const|let|var|val|static|type"
KINDS = (r"function\s*\*?|def|defp|defmacrop?|defmodule|fn|fun|func(?:\s*\([^)\n]*\))?|sub|class|struct|enum|interface|trait|module|mod|namespace|object|record|protocol|extension|actor"
         rf"|model|message|service|rpc|{VALUES}")
MADE = r"(?i:create\s+(?:or\s+replace\s+)?(?:unique\s+|temp(?:orary)?\s+|materialized\s+)*(?:table|view|function|procedure|trigger|policy|index|type)\s+(?:if\s+not\s+exists\s+)?)"
SQL_END = re.compile(r"(?:[^;$]|\$(\w*)\$[\s\S]*?\$\1\$|\$)*;?")
STOP = re.compile(r"[;\n()\[\]{}]")
CALLING = "return|await|throw|new|else|case|yield|in|of|typeof|delete"  # What follows one of these is a call.
BODY = re.compile(r"\s*(?![?&|,.+*/%]|-(?!>))[^;{}()=]*(?:\{|=>)")  # What follows the parameters of a method.
TITLE = re.compile(r"""(["'`])((?:\\.|(?!\1)[^\\\n]){6,200})\1""")  # What a test may be called.
HOLDER = re.compile(r"\b(?:class|struct|trait|interface|module|mod|namespace|object|enum|impl(?:\s*<[^{;]*?>)?(?:\s+[\w:]+(?:<[^{;]*?>)?\s+for)?)\s+(?:\w+::)*(\w+)|\bfunc\s*\([^()]*?(\w+)\s*\)")
HEAD = r"(?:where|extends|implements|throws|with)\b"  # How a line begins that belongs to the head of a definition above it.
CARRIED = re.compile(rf"{_line_mutants.GOES_ON.pattern}|\{{|else\b|{HEAD}")
LONE = re.compile(r"(?:(?<![\w\])])|\b(?:return|yield|in|not|and|or|is|if|else|assert|for|from))\([^(),]*,$")  # `(a,)` is a tuple of one, `f(a,)` a call.


class Place(NamedTuple):
    """Code that a citation names: its lines, how many of them hold code, and what tells it from any other."""
    cited: str
    file: str
    first: int
    last: int
    size: int
    sha: str

    @property
    def by_lines(self) -> str:
        """The citation that names it by its lines."""
        return f"{self.file}#L{self.first}" + (f"-L{self.last}" if self.last > self.first else "")

    def saved(self) -> dict[str, Any]:
        return {"lines": [self.first, self.last], "size": self.size, "sha": self.sha}


class Seen(NamedTuple):
    """What became of saved code: `same`, `moved` within its file, `changed` or `gone`."""
    state: str
    why: str = ""
    place: Place | None = None


class Gone(ValueError):
    """The cited code is not there."""


class Files:
    """The project's files as code, each read once and none from outside its folder."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._read: dict[str, _scanned_code.Code] = {}

    def read(self, name: str) -> _scanned_code.Code:
        if name not in self._read:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name or re.match(r"[A-Za-z]:", name):
                raise ValueError(f"{name} is no path from the project's top.")
            if not os.path.isfile(self.root / name):
                raise Gone(f"{name} is not there.")
            if not _storage.holds(self.root, _storage.real_path(self.root / name)):
                raise ValueError(f"{name} leads out of the project.")
            self._read[name] = _scanned_code.Code(_scanned_code.written(self.root / name), path.suffix.lower())
        return self._read[name]


def split(cited: str) -> tuple[str, str]:
    """The file of a citation, and the name or the lines in it."""
    match = CITED.fullmatch(cited.strip())
    if not match:
        raise ValueError(f"{cited!r} is no citation: write path#name or path#L10-L42.")
    lines = f"L{match['first']}-L{match['last'] or match['first']}" if match["first"] else ""
    return match["file"], match["name"] or lines


def _titled(own: str) -> str:
    """A test that goes by a sentence: `it("adds a product", …)`, `t.Run("adds", …)`, `it "adds" do`."""
    return rf"(?<=[\w\])])\s*\(?\s*([\"'`]){own}\1\s*(?:,|do\b|\)?\s*\{{)"


def _patterns(name: str, suffix: str) -> Iterator[tuple[str, str]]:
    """How a language writes the definition of a name, each with how its end is found."""
    own = rf"(?P<own>[`\"]?{re.escape(name)}[`\"]?(?![\w$]))"
    yield rf"\b(?P<kind>{KINDS})\s+(?:[\w$]+(?:\.|::))*{own}", "block"
    yield _titled(own), "call"
    if suffix == ".sql":
        yield rf"\b{MADE}(?:\"?\w+\"?\.)?{own}", "sql"
    if suffix in BRACES:
        yield rf"^[ \t]*(?:(?:\[[^\]\n]*\]|@[\w.]+\([^()\n]*\))[ \t]*)*(?:(?!(?:{CALLING})\b)[\w@<>\[\],.?*&:]+[ \t]+)*(?:\w+::)?(?<![\w$.]){own}\s*(?:<[^<>()]*>)?\(", "method"
    if suffix in _line_mutants.SCRIPTS:
        yield rf"^[ \t]*[\"']?{own}[\"']?\s*:", "entry"
        yield rf"^[ \t]*(?:(?:static|public|private|protected|readonly|override)\s+)*{own}\s*=(?![=>])", "statement"
    yield rf"^[ \t]*(?:[\w$]+(?:\.|::))*{own}\s*(?::[^=\n]+)?=(?![=>~])", "statement"


def _statement(code: _scanned_code.Code, start: int) -> int:
    """Where a statement ends: at its semicolon, or with the first line outside brackets that nothing carries on."""
    at = start
    while stop := STOP.search(code.bare, at):
        if stop[0] in "([{":
            at = code.end(stop.start()) + 1
        elif stop[0] in ")]}":
            return stop.start()
        elif stop[0] == ";":
            return stop.end()
        elif _line_mutants.RUNS_ON.search(code.bare[start:stop.start()].rstrip()) or CARRIED.match(code.bare[stop.end():stop.end() + 200].lstrip()):
            at = stop.end()
        else:
            return stop.start()
    return len(code.bare)


def _to_end(code: _scanned_code.Code, line: int) -> int:
    """Where the block ends that opens on this line and closes with `end` below it."""
    after = _line_end(code, line)
    opened = code.bare[line:after]
    if re.search(r"\bend\s*$|\bdo:|\bdef\s+[\w.]+[?!]?(?:\([^)]*\))?\s*=", opened):
        return after
    if (brace := opened.rfind("{")) >= 0 and not re.search(r"\bdo\s*(?:\|[^|]*\|)?\s*$|^\s*(?:def|class|module)\b", opened):  # Ruby's `it("adds") { … }`
        return _line_end(code, code.end(line + brace))
    margin = re.escape(opened[:len(opened) - len(opened.lstrip(" \t"))])
    closed = re.compile(rf"^{margin}end\b[^\n]*", re.MULTILINE).search(code.bare, after)
    return closed.end() if closed else after


def _line_end(code: _scanned_code.Code, at: int) -> int:
    return found if (found := code.bare.find("\n", at)) >= 0 else len(code.bare)


def _span(code: _scanned_code.Code, match: re.Match[str], suffix: str, how: str) -> tuple[int, int]:
    """From the marks above a definition to its end."""
    line = code.bare.rfind("\n", 0, match.start("own")) + 1
    kind = match.groupdict().get("kind") or ""
    if how == "sql":
        return match.start(), SQL_END.match(code.bare, match.start()).end()
    if suffix in ENDED:
        return line, _statement(code, line) if how == "statement" else _to_end(code, line)
    if how == "entry":
        opening = max((start for start, end in code.closing.items() if start < match.start("own") <= end and code.bare[start] == "{"), default=None)
        spans = code.parts(opening) if opening is not None else []
        return next(((start, end) for start, end in spans if start <= match.start("own") < end), (line, _statement(code, line)))
    begin = match.start() if kind and not code.python else line
    start = _scanned_code.first_mark(code, begin)
    if how == "statement" or suffix in UNMARKED or re.fullmatch(VALUES, kind) and suffix != ".rs":
        return start, _statement(code, match.start("own"))
    end = begin + len(code.block(begin))
    while "{" not in code.bare[begin:end] and (more := re.compile(rf"\s*(?={HEAD})").match(code.bare, end)):
        end = more.end() + len(code.block(more.end()))
    return start, max(end, match.end("own"))


def _depth(code: _scanned_code.Code, at: int) -> int:
    if code.python:
        line = code.bare.rfind("\n", 0, at) + 1
        return len(re.match(r"[ \t]*", code.bare[line:])[0])
    return sum(start < at < end for start, end in code.closing.items() if code.bare[start] == "{")


def _spans(code: _scanned_code.Code, suffix: str, name: str) -> list[tuple[int, int]]:
    """Where a name is defined; `Cart.add` is the `add` of `Cart`."""
    holder, _, own = name.rpartition(".") if re.fullmatch(r"[\w$]+(?:\.[\w$?!]+)+", name) else ("", "", name)
    found: dict[int, tuple[int, int]] = {}
    inside = [*_spans(code, suffix, holder.rpartition(".")[2]), *_impls(code, suffix, holder)] if holder else []
    for pattern, how in _patterns(own, suffix):
        for match in re.compile(pattern, re.MULTILINE).finditer(code.text):
            at = match.start("own")
            if at in found or code.bare[match.start()] != code.text[match.start()] or how == "method" and not BODY.match(code.bare, code.end(match.end() - 1) + 1):
                continue  # Named already, written in a string, or only called.
            before = code.text[code.text.rfind("\n", 0, at) + 1:at]
            if not holder or any(start < at < end for start, end in inside) or re.search(rf"\b{re.escape(holder.rpartition('.')[2])}\b", before):
                found[at] = _span(code, match, suffix, how)
    return list(dict.fromkeys(span for _, span in sorted(found.items())))


def _impls(code: _scanned_code.Code, suffix: str, holder: str) -> Iterator[tuple[int, int]]:
    """The blocks that give a Rust type its functions."""
    if suffix == ".rs":
        for match in re.finditer(rf"\bimpl\b[^{{;]*\b{re.escape(holder)}\b[^{{;]*(\{{)", code.bare):
            yield match.start(), code.end(match.start(1))


def _absent(code: _scanned_code.Code, file: str, name: str) -> str:
    """That a file lacks what was cited, with the title in it that says more, or less, than the citation."""
    wanted = name.casefold()
    near = [match[2] for match in TITLE.finditer(code.text) if (title := match[2].casefold()) in wanted or wanted in title]
    return ((f"{file} defines no {name}." if re.fullmatch(r"[\w$.?!]+", name) else f"{file} holds nothing called “{name}”.")
            + (f" Near it: “{max(near, key=len)}”." if near else ""))


def _defined(code: _scanned_code.Code, file: str, name: str) -> tuple[int, int]:
    """The one definition of a name that a person means by it."""
    suffix = PurePosixPath(file).suffix.lower()
    spans = _spans(code, suffix, name)
    if not spans:
        raise Gone(_absent(code, file, name))
    if suffix in (".ex", ".exs") and len(spans) > 1:
        return spans[0][0], max(end for _, end in spans)  # The clauses of one function.
    if len(spans) > 1:
        spans = [span for span in spans if "{" in code.bare[slice(*span)] or code.python] or spans  # A signature alone says less than its body.
        spans = [span for span in spans if not any(other != span and other[0] <= span[0] and span[1] <= other[1] for other in spans)]
        least = min(_depth(code, start) for start, _ in spans)
        spans = [span for span in spans if _depth(code, span[0]) == least]
    if len(spans) > 1:
        lines = ", ".join(str(code.line(start)) for start, _ in spans[:5])
        holders = [f"{file}#{holder}.{name}" for holder in dict.fromkeys(match[1] or match[2] for match in HOLDER.finditer(code.bare)) if len(_spans(code, suffix, f"{holder}.{name}")) == 1]
        raise ValueError(f"{file} defines {name} {len(spans)} times (lines {lines}): cite {' or '.join(holders[:4]) or 'the lines, as in path#L10-L42'}.")
    if spans[0][1] - spans[0][0] >= _scanned_code.BODY_CHARS:
        raise ValueError(f"{name} in {file} is too long to say where a behavior lives: cite the part that does it.")
    return spans[0]


def plain(code: _scanned_code.Code, start: int, end: int, laid_out: bool = False) -> str:
    """What this code says, without comments and layout: what stands in a string stays as it is."""
    pieces: list[str] = []
    levels: list[int] = []
    depth = 0
    for line in re.finditer(r"[^\n]+", code.bare[start:end]) if laid_out else [re.match(r"[\s\S]*", code.bare[start:end])]:
        words = [code.text[start + line.start() + word.start():start + line.start() + word.end()] for word in re.finditer(r"\S+", line[0])]
        if not words:
            continue
        if laid_out and depth <= 0:
            indent = len(line[0].expandtabs()) - len(line[0].expandtabs().lstrip())
            while levels and indent < levels[-1]:
                levels.pop()
            if not levels or indent > levels[-1]:
                levels.append(indent)
            pieces.append(f"\n{len(levels)}:")
        for word in words:
            last = pieces[-1] if pieces else ""
            if last.endswith(",") and word[0] in ")]}" and not (code.python and word[0] == ")" and LONE.search("".join(pieces[-12:]))):
                pieces[-1] = last = last[:-1]  # Formatters add this one.
            pieces += [" ", word] if re.search(r"[\w$]$", last) and re.match(r"[\w$]", word) else [word]
        depth += sum(line[0].count(one) for one in "([{") - sum(line[0].count(one) for one in ")]}")
    return "".join(pieces)


def _hashed(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _place(code: _scanned_code.Code, cited: str, file: str, start: int, end: int) -> Place:
    laid_out = PurePosixPath(file).suffix.lower() in LAID_OUT
    size = sum(bool(line.strip()) for line in code.bare[start:end].split("\n"))
    if not size:
        raise ValueError(f"{cited} holds no code.")
    held = code.bare[start:end]
    return Place(cited, file, code.line(end - len(held.lstrip())), code.line(start + len(held.rstrip()) - 1), size, _hashed(plain(code, start, end, laid_out)))


def rows(files: Files, place: Place) -> list[int]:
    """Which lines of a place hold code. Comments between them come and go without a change to it."""
    lines = files.read(place.file).bare.split("\n")
    return [number for number in range(place.first, place.last + 1) if lines[number - 1].strip()]


def find(files: Files, cited: str) -> Place:
    """The code that a citation names. Raises `Gone` where it is not there, ValueError where it is not clear."""
    file, name = split(cited)
    code = files.read(file)
    if not (lines := LINES.fullmatch(name)):
        if not name and code.bare.count("\n") > LONGEST:
            raise ValueError(f"{file} has more than {LONGEST} lines: write {file}#name or {file}#L10-L42.")
        return _place(code, cited, file, *(_defined(code, file, name) if name else (0, len(code.bare))))
    first, last = int(lines[1]), int(lines[2] or lines[1])
    if not 1 <= first <= last or last - first >= LONGEST:
        raise ValueError(f"{cited} spans no lines, or more than {LONGEST}.")
    if last > code.bare.count("\n") + 1:
        raise Gone(f"{file} has no line {last}.")
    return _place(code, cited, file, code.start(first), _line_end(code, code.start(last)))


def _shifted(code: _scanned_code.Code, cited: str, file: str, saved: dict[str, Any]) -> Place | None:
    """The same code on other lines of its file, the nearest to where it stood."""
    held = [number for number, line in enumerate(code.bare.split("\n"), 1) if line.strip()]
    for first, last in sorted(zip(held, held[saved["size"] - 1:]), key=lambda lines: abs(lines[0] - saved["lines"][0])):
        place = _place(code, cited, file, code.start(first), _line_end(code, code.start(last)))
        if place.sha == saved["sha"]:
            return place
    return None


def compare(files: Files, cited: str, saved: dict[str, Any]) -> Seen:
    """What became of the code that was saved for a citation."""
    file, name = split(cited)
    try:
        place = find(files, cited)
    except Gone as error:
        place, reason = None, str(error)
        state = "gone"
    except ValueError as error:
        place, reason, state = None, str(error), "changed"
    else:
        if place.sha == saved["sha"]:
            return Seen("same", place=place)
        state, reason = "changed", ""
    with contextlib.suppress(ValueError):  # Without the file, nothing moved in it.
        if LINES.fullmatch(name) and (moved := _shifted(files.read(file), cited, file, saved)):
            return Seen("moved", f"now {moved.by_lines}", moved)
    return Seen(state, reason, place)


def elsewhere(files: Files, names: Iterable[str], cited: str, saved: dict[str, Any]) -> str | None:
    """Where the same code stands now that left its file: under its name in another, or on lines of a file called the same."""
    file, name = split(cited)
    suffix = PurePosixPath(file).suffix
    for other in names:
        if other == file or not other.endswith(suffix):
            continue
        with contextlib.suppress(ValueError):  # It can't be read, or does not define that name once.
            if LINES.fullmatch(name):
                if PurePosixPath(other).name == PurePosixPath(file).name and (moved := _shifted(files.read(other), cited, other, saved)):
                    return moved.by_lines
            elif name and re.search(rf"\b{re.escape(name.rpartition('.')[2])}(?![\w$])", (code := files.read(other)).text) and _place(code, cited, other, *_defined(code, other, name)).sha == saved["sha"]:
                return f"{other}#{name}"
    return None
