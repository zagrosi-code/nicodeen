"""Whether the lines that two sides of a merge added at one place may stand there together: whole imports, definitions or keys, whose order says nothing."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
import itertools
from pathlib import PurePosixPath
import re
from typing import NamedTuple

from ..changes import changed_file as _changed_file
from ..changes import integrity as _integrity


@dataclass(frozen=True)
class Language:
    """How whole entries look in its files once what strings say is taken out. A group in a pattern is what the entry is called."""
    imports: str  # They bring names, and do nothing else that counts.
    defines: str
    constants: str  # Of one name, and only at the top of a file: in a class, such as an enum, their order may count
    marks: str  # What may stand over a definition, as it tells nobody else of it
    holds: str  # What may hold imports and definitions, besides the file
    lists: str  # Where a name alone is an entry


PUB = r"(?:pub(?:\([\w: ]+\))?\s+)?"
PYTHON = Language(
    imports=r"(?:from\s+(?!__future__)[\w.]+\s+)?import\s",
    defines=r"(?:async\s+)?(?:class|def)\s+(\w+)",
    constants=r"([A-Z][A-Z\d_]*)\s*(?::[^=]+)?=(?!.*:=|\s*[\w.]+\s*=[^=])",
    marks=r"@(?:[A-Z][A-Z\d_]*|abstractmethod|classmethod|contextmanager|dataclass|property|staticmethod"
          r"|pytest\.(?:fixture|mark\.(?:asyncio|parametrize|skip|skipif|usefixtures|xfail)))(?:\(.*\))?$",
    holds=r"class\b", lists=r"from\s|__all__\s*(?::[^=]+)?\+?=\s*[\[(]$")
SCRIPT = Language(
    imports=r"import\s+[\w$\s,{}*]+\sfrom\s*\"|export\s+(?:type\s+)?(?:\*(?:\s+as\s+[\w$]+)?|\{[\w$\s,]*\})\s*from\s*\"",
    defines=r"(?:(?:abstract|async|const|declare|export)\s+)*(?:(?:class|enum|interface|type)\s+([\w$]+)|function\s*\*?\s*([\w$]+).*\}$)|(?:describe|it|test)(?:\.\w+)*\((\"+)",
    constants=r"(?:export\s+)?const\s+([\w$]+)[^=]*=(?!\s*[\w$.]+\s*=[^=>])",
    marks=r"(?!)", holds=r"describe\(", lists=r"import\s|export\s+(?:type\s+)?\{")
RUST = Language(
    imports=PUB + r"(?:mod\s+\w+|use\s[^;]*);",
    defines=PUB + r"(?:[\w\"]+\s+)*?(?:(?:enum|fn|mod|struct|trait|type)\s+(\w+)|(impl\b[^{]*)).*[;}]$",
    constants=PUB + r"(?:const|static)\s+(\w+)\s*:",
    marks=r"#\[(?:allow|cfg|derive|doc|ignore|inline|must_use|should_panic|test|tokio::test)\b.*\]$",
    holds=PUB + r"(?:unsafe\s+)?(?:impl|mod)\b", lists=PUB + r"use\s")
LANGUAGES = {**dict.fromkeys(_changed_file.PYTHON, PYTHON), **dict.fromkeys(_integrity.JS_SUFFIXES - {".svelte", ".vue"}, SCRIPT), ".rs": RUST}
ALIKE = {".json": ".js", ".toml": ".py"}  # Their strings and comments look as in the other.
TEXTS = {".md", ".mdx"}

NOTE, STRAY = "\1", "\0"  # What a comment is in the bare words of a line, and a quote that neither begins nor ends a string there.
KEYED, NAMED = r"(\"+)\s*:\s*(?!-?\.?\d[\w.]*,$)\S.*,$", r".+,$"  # A number may be a limit, and of those the first one that fits counts.
PLACED = re.compile(r"(?i:ordered|(?:exports|imports|middlewares?|migrations|phases|pipelines?|plugins|repositories|stages|steps)\W?\s*[:=])")  # Of what it holds, the order counts.
CALLS = re.compile(r"\(|\bawait\b")  # Two that read on in one file, say, get something else in another order.
PAIR = r"([\w-]+)(?:\s*\.\s*[\w-]+)*\s*=\s*\S"
RULER = r"\|[|\s:-]*$"  # What stands between the head of a table and its rows
ROW, ITEM = rf"(?!{RULER})\|([^|]*)\|(?:.*\|)?$", r"([-*+]\s.*\w.*)"
WHOLE, BEGINS = re.compile(r"[\w$;})\]\"]$"), re.compile(r"[\w$@#}]|$")  # How a statement ends, and how a line begins that does not go on with the one above
NESTED = re.compile(r"[(\[{][^(\[{]*?[)\]}]")  # Brackets with none inside
AMISS = {"entry": r",.", **dict.fromkeys(("import", "definition"), r";.|\bconst\b[^<]*,|[:|&]\s*$")}  # Outside of all brackets: more than one, or a type where the body of a function still has to come
CHOICE = re.compile(r"[^\w ./@:-]|/:|^\d")  # A key that may be a pattern or a limit too
BOUND = re.compile(r"([\w$]+)\s*(?:[,;)}]|$|from\b)")  # What an import calls the thing that it brings
WORD = re.compile(r"(?<![\w$.])[\w$]+")  # But for what is only looked up in something else
NUMBER = re.compile(r"(?<![\d.])(?<!(?i:utf)-)(?:(?i:0x[\da-f]+)|(?:(?<![a-z])|(?=0\d))\d+)(?!\.?[^\W_])")  # It may be the next one of a row.
COUNTED = re.compile(r"\d+(?:\.\d+)*(?!\.?[^\W_])")  # The same in a text, such as the 4.3 of a requirement
GETS = re.compile(r"(?<![\w$\"'-])[\w$\"'-]+\s*[:=]\s*[\"']?(" + NUMBER.pattern + r")[\"']?\s*[,;)}]*$")  # A line that gives a number to a name
MOST = 99  # Lines by which the same change may stand further up


@dataclass(frozen=True)
class Line:
    """A line, or several that a string or a comment holds together: how deep it stands, its words but for a comment behind them, and what is left of
    these without comments and what strings say."""
    depth: int
    words: str
    bare: str


NONE = Line(-1, "", "")  # What stands above the first line, and below the last one


class Entry(NamedTuple):
    sort: str
    names: set[str]  # What it is called, or what it brings
    words: set[str]  # All that it speaks of
    numbers: set[str]  # Those that it takes, as the next one of a row might


def _read(text: str, cuts: Sequence[int], suffix: str) -> tuple[list[Line], list[int]] | None:
    """The lines of a file, and before which of them it is cut. Nothing where it is cut inside a string or a comment."""
    words = bare = text
    if suffix not in TEXTS:
        lexer, stray = _changed_file.lexer(ALIKE.get(suffix, suffix)), re.compile(r"[\"`]|'(?!\w)")
        pieces, at = [], 0
        for token in lexer.finditer(text):
            pieces += [stray.sub(STRAY, text[at:token.start()]), (NOTE if token.lastgroup == "note" else '"') * len(token[0])]
            at = token.end()
        words, bare = lexer.sub(lambda token: token[0].replace("\n", " "), text), "".join(pieces) + stray.sub(STRAY, text[at:])
    lines, marks, at = [], [], 0
    for line in words.split("\n"):
        marks += [len(lines)] * cuts.count(at)
        said = bare[at:at + len(line)].rstrip(f" \t\r{NOTE}")
        shown = line[:len(said)] or line
        example = shown.lstrip().startswith(("```", "~~~"))
        lines.append(Line(len(shown[:len(shown) - len(shown.lstrip())].expandtabs()), shown.strip(), STRAY if example else said.lstrip()))
        at += len(line) + 1
    return (lines, marks) if len(marks) == len(cuts) else None


def _groups(lines: Sequence[Line], edge: int) -> list[list[Line]]:
    """Lines in groups: one that stands at the edge, and those that belong to it. Nothing where the first or the last group is not whole."""
    found: list[list[Line]] = []
    inside = 0
    for line in filter(lambda line: line.words, lines):
        if inside or line.depth > edge:
            if not found:
                return []
            found[-1].append(line)
        else:
            found.append([line])
        inside += sum(line.bare.count(mark) for mark in "([{") - sum(line.bare.count(mark) for mark in ")]}")
    return [] if inside else found


def _bare(group: Sequence[Line]) -> str:
    return " ".join(line.bare for line in group if line.bare)


def _flat(bare: str) -> str:
    """What stands outside of all brackets."""
    while (less := NESTED.sub("", bare)) != bare:
        bare = less
    return bare


def _patterns(held: str, suffix: str) -> Iterator[tuple[str, str]]:
    """What may stand below such a line, or at the top of a file, by its sort."""
    language = LANGUAGES.get(suffix)
    yield "mark", rf"{language.marks if language else '(?!)'}|$"  # The last one is a comment.
    if suffix in TEXTS:
        yield from (("row", ROW), ("item", ITEM))
    elif suffix == ".toml" and held[-1:] in ("", "]"):
        yield "pair", PAIR
    elif language in (PYTHON, None) and held:
        yield "entry", KEYED
    if language and re.match(language.lists, held):
        yield "name", NAMED
    if language and (not held or re.match(language.holds, held)):
        yield from (("import", language.imports), ("definition", language.defines))
    if language and not held:
        yield "definition", language.constants


def _entry(group: Sequence[Line], held: str, suffix: str) -> Entry | None:
    """What stands there, or nothing where it is not plainly a whole one of a sort whose order says nothing."""
    first, bare, text = group[0], _bare(group), " ".join(line.words for line in group if line.bare)
    sort, found = next(((sort, found) for sort, pattern in _patterns(held, suffix) if (found := re.match(pattern, bare))), ("", None))
    if not found or bare and not first.bare or STRAY in bare or sort in ("import", "definition") and not WHOLE.search(bare):
        return None
    if sort in AMISS and re.search(AMISS[sort], _flat(bare)):
        return None
    called = first.words[slice(*found.span(found.lastindex or 0))].strip("\"' ")
    words = {*WORD.findall(text.replace("...", " "))}
    if sort == "mark":
        return Entry(sort, set(), words, set())
    if sort in ("item", "row"):
        return Entry(sort, {called}, set(), {*COUNTED.findall(text)})
    numbers = {*NUMBER.findall(text if sort == "entry" else first.words), *(number for line in group for number in GETS.findall(line.words))}
    if sort in ("import", "name"):
        packed = re.findall(r"(\w+)::\{", bare) if "self" in bare else ()
        path = {*re.findall(r"\w+(?=\.|\s+import\b)", bare)}  # `import a.b` brings `a` too, and so does `from .a import b` in the file of a package.
        return Entry(sort, {*BOUND.findall(bare), *packed}, path, numbers)
    if sort == "entry" and (CHOICE.search(called) or CALLS.search(bare)):
        return None
    return Entry(sort, {called}, words if sort == "definition" else set(), numbers)


def _side(lines: Sequence[Line], edge: int, held: str, suffix: str) -> Entry | None:
    """All that one side adds, as one entry. Nothing where that is not plainly whole ones of one sort."""
    found = [_entry(group, held, suffix) for group in _groups(lines, edge)]
    whole = [entry for entry in found if entry]
    sorts = {entry.sort for entry in whole} - {"mark"}
    if len(whole) < len(found) or len(sorts) != 1 or whole[-1].sort == "mark":
        return None  # A comment or a mark at the end speaks of what comes next.
    names, words, numbers = (set().union(*sets) for sets in list(zip(*whole, strict=True))[1:])
    return Entry(sorts.pop(), names, words, numbers)


def _meet(one: Entry, other: Entry) -> bool:
    """Whether one side speaks of a name of the other, takes the same number, or has a key that is part of one of the other, as `/api` is of `/api/v2`:
    there the place may count."""
    for side, beside in ((one, other), (other, one)):
        keys = "\n".join(beside.names) if side.sort == "entry" else ""
        if side.names & (beside.names | beside.words) or side.numbers & beside.numbers or any(name in keys for name in side.names):
            return True
    return False


def _together(lines: Sequence[Line], start: int, middle: int, stop: int, suffix: str) -> bool:
    one, other, above, below = lines[start:middle], lines[middle:stop], lines[:start], lines[stop:]
    edge = min((line.depth for line in (*one, *other) if line.bare), default=0)
    holders, depth = [], edge  # The lines that hold the place, from the nearest one out, each with the one above it, which may say what it is called
    for at, line in reversed([*enumerate(above)]):
        if line.bare and line.depth < depth:
            holders += above[max(at - 1, 0):at + 1][::-1]
            depth = line.depth
    mine, theirs = (_side(side, edge, holders[0].bare if holders else "", suffix) for side in (one, other))
    if not mine or not theirs or mine.sort != theirs.sort or _meet(mine, theirs):
        return False
    sort, touched = mine.sort, above[-1] if above else NONE
    near, after = (next((line for line in side if line.bare), NONE) for side in (reversed(above), below))
    at = next((at for at in reversed(range(len(above))) if above[at].bare and above[at].depth <= edge and above[at].bare[0] not in ")]}"), 0)
    last = _bare(above[at:])  # The entry above
    if after.depth > edge or touched.words and not touched.bare or re.match(r"@|#\[", last):
        return False  # The last one goes on below, or what stands above speaks of the next line alone.
    if any(line.words and not line.bare and (near.depth < edge or line.words.startswith(("//!", "/*!"))) for line in (*one, *other)):
        return False  # A comment at the top of a file or a block may speak of all of it, and one of these does in Rust.
    if sort in ("row", "item") and not all(line.words for line in (*one, *other)):
        return False  # A blank line ends a table, and sets the items of a list apart.
    if sort == "row":
        return touched.words.startswith("|") and not re.match(RULER, after.words)
    if sort == "item":  # Below another one, and then no line may follow that goes on with the last item, or above the first one.
        beside = bool(re.match(ITEM, after.words))
        return bool(re.match(ITEM, last)) and (beside or not below[0].words) if touched.words else beside
    if sort == "entry":
        return not any(PLACED.search(line.words) for line in holders)
    if sort in ("name", "pair"):
        return True
    return (near.depth < edge or bool(WHOLE.search(near.bare))) and bool(BEGINS.match(after.bare))


def together(before: bytes, one: bytes, other: bytes, after: bytes, name: str) -> bool:
    """Whether both can stand there, the lines of the other side after those of the first. Where that is not plain, somebody has to look."""
    suffix = PurePosixPath(name).suffix.lower()
    parts = [part.decode("latin-1") for part in (before, one, other, after)]
    if suffix not in {*LANGUAGES, *ALIKE, *TEXTS} or any(len(line) > _changed_file.MAX_LINE for part in parts[1:3] for line in part.split("\n")):
        return False
    if not (read := _read("".join(parts), list(itertools.accumulate(map(len, parts)))[:3], suffix)):
        return False
    lines, (start, middle, stop) = read
    head = lines[0].words == "---" and all(line.words != "---" for line in lines[1:start])
    if head or sum(line.bare.count(STRAY) for line in lines[:start]) % 2:
        return False  # In the head of a page, inside an example, or inside a string of a kind that nobody knows here, such as a raw one
    up = 0  # Git shows a change as far down as it can stand, which may be a few lines too low.
    while up < min(start, MOST) and lines[start - up - 1] == lines[middle - up - 1] == lines[stop - up - 1]:
        up += 1
    return any(_together(lines, start - by, middle - by, stop - by, suffix) for by in range(up + 1))
