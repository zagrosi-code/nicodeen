"""Where a file that is too big to read at once would split: groups of definitions that use one another more than the rest."""

from __future__ import annotations

import ast
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from itertools import accumulate
import math
from pathlib import PurePosixPath
import re
import warnings

from ..changes import changed_file as _changed_file
from ..changes import leftover_comments as _leftover_comments
from ..pull_requests import merge_loss as _merge_loss
from .code_search import defined
from .request_words import COMMON, stems

PART = 30_000  # Bytes that a part may hold, so that it stays readable at once with its imports and what it will still grow by.
FEW = 2  # Definitions below which there is nothing to sort.
NAMESAKES = 4  # Definitions of one name that a use of it may mean.
NESTED = .6  # The share of a file in one class from which that class is what has to split.
NAME = re.compile(r"[A-Za-z_$][\w$]*")
OPENS = re.compile(r"\s*(?:[\w@]+\s+)*(?!(?:if|for|while|switch|catch|return|await|new|super|function|import)\b)([A-Za-z_$#][\w$]*)\s*(?:<[^()]*>)?\($")  # Parameters on lines of their own.
# What a class or an object holds in JavaScript: `private save = (…) => {`, `title: string;`, `run: async () => {`.
MEMBER = re.compile(r"\s*(?:(?:private|public|protected|static|readonly|override|declare|accessor)\s+)*([A-Za-z_$#][\w$]*)\s*[?!]?\s*(?:=(?![=>])|:(?!:))")
SCRIPT = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte"})
HOLDS = re.compile(r"(?:\w+\s+)*(?:impl(?:<[^{]*?>)?\s+(?:[\w:<>', ]+\s+for\s+)?|namespace\s+|extension\s+|record\s+|object\s+|actor\s+|mod\s+)([A-Za-z_][\w.]*)")
# What holds definitions that could stand elsewhere: a class or the like, or an object. Those inside a function share what it holds.
ENTERED = re.compile(r"\b(?:class|struct|interface|trait|impl|namespace|module|object|extension|actor|record|enum|protocol|mod)\b(?!.*=>)|(?:[=(:,]|\bdefault|\breturn)\s*\{\s*$")
DECORATES = re.compile(r"\s*(?:@\w|#?\[|--\s)")
# Strings in Rust may go on over many lines and hold code. What else may hold a quote is there to be passed over.
RUST = re.compile(r"""//[^\n]*|/\*.*?\*/|'(?:\\[^\n']{1,10}|[^'\\\n])'|(?P<text>\bb?r(?P<marks>#*)".*?"(?P=marks)|"(?:\\.|[^"\\])*")""", re.DOTALL)


@dataclass(frozen=True)
class Block:
    """A definition with the comments above it: its lines from `first` up to `last`, counted from 0."""
    name: str
    first: int
    last: int


@dataclass
class Part:
    """Definitions that would make a file of their own."""
    about: list[str]
    blocks: list[Block]
    text: str
    uses: dict[int, int] = field(default_factory=dict)  # How often it uses each other part.

    def lines(self) -> list[tuple[int, int]]:
        """Where its definitions stand now, counted from 1, with neighbours taken together."""
        spans: list[tuple[int, int]] = []
        for block in self.blocks:
            if spans and spans[-1][1] == block.first:
                spans[-1] = spans[-1][0], block.last
            else:
                spans.append((block.first + 1, block.last))
        return spans


@dataclass
class Plan:
    parts: list[Part]
    rest: Part  # What stands above and below the definitions, or outside the class they are in, and stays where it is.
    inside: str  # The class that holds nearly all of the file, or "".
    shared: list[str]  # What most parts use, and so belongs in a place of its own or stays.
    kept: float  # The share of all uses that stay within a part.
    begins: list[int]  # How many bytes stand before each line of the file.

    def size(self, block: Block) -> int:
        return self.begins[block.last] - self.begins[block.first]

    def find(self, at: int) -> tuple[int, int]:
        """The part, counted from 1, that takes what stands so many bytes into the file, or 0 for the rest, and how far into that part."""
        line = bisect_right(self.begins, at) - 1
        for number, part in enumerate([self.rest, *self.parts]):
            before = 0
            for block in part.blocks:
                if block.first <= line < block.last:
                    return number, before + self.begins[line] - self.begins[block.first]
                before += self.size(block)
        return 0, 0


def _python(text: str) -> Iterator[tuple[int, int, str]]:
    """Each definition of a Python file with its depth and line."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(text)
    bodies = [(0, tree.body)]
    while bodies:
        depth, body = bodies.pop()
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                yield min([node.lineno, *(item.lineno for item in node.decorator_list)]) - 1, depth, node.name
                if isinstance(node, ast.ClassDef):
                    bodies.append((depth + 1, node.body))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                target = target.elts[0] if isinstance(target, ast.Tuple) and target.elts else target
                if isinstance(target, ast.Name):
                    yield node.lineno - 1, depth, target.id


def _others(bare: list[str], quoted: set[int], script: bool) -> Iterator[tuple[int, int, str]]:
    """The same for a language that is read by its lines: a definition begins on its line, and its indentation is its depth."""
    for number, line in enumerate(bare):
        if number + 1 in quoted or not line.strip():
            continue
        opens = HOLDS.match(line) or OPENS.fullmatch(line.rstrip()) or (script and MEMBER.match(line)) if len(line) < _merge_loss.LONG else None
        name = defined(line)[0] or (opens[1] if opens else "")
        if name in ("const", "var", "type"):  # In Go, a group that is called after the first thing it holds.
            name = next((found[0] for below in bare[number + 1:number + 20] if (found := NAME.search(below))), name)
        if name:
            yield number, len(line) - len(line.lstrip()), name


def blocks(path: str, text: str) -> tuple[list[Block], list[str], str]:
    """The definitions that share a file or the one class that fills it, the file's bare code, and that class."""
    suffix = PurePosixPath(path).suffix.lower()
    lines = text.split("\n")
    if suffix == ".rs":
        text = RUST.sub(lambda found: re.sub(r"[^\n]", " ", found[0]) if found["text"] else found[0], text)
    bare, notes, quoted = _changed_file.lex_lines(text.split("\n"), suffix)
    try:
        found = sorted(_python(text)) if suffix in _changed_file.PYTHON else [*_others(bare, quoted, suffix in SCRIPT)]
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        found = [*_others(bare, quoted, False)]
    start, end, inside = 0, len(lines), ""
    while True:
        here = [item for item in found if start <= item[0] < end]
        if not here:
            return [], bare, inside
        level = min(depth for _, depth, _ in here)
        level_ = [(first, name) for first, depth, name in here if depth == level]
        starts = [above(bare, notes, first, start) for first, _ in level_]
        spans = [Block(name, first, last) for (_, name), first, last in zip(level_, starts, [*starts[1:], end])]
        widest, line = max(zip(spans, (first for first, _ in level_)), key=lambda item: item[0].last - item[0].first)
        deeper = [first for first, depth, _ in here if depth > level and line < first < widest.last]
        if widest.last - widest.first <= NESTED * (end - start) or len(deeper) < FEW or not ENTERED.search(bare[line]):
            return spans, bare, inside
        start, end, inside = deeper[0], widest.last, widest.name


def above(bare: list[str], notes: Mapping[int, _changed_file.Note], first: int, start: int) -> int:
    """Where the comments and decorators above a definition begin, some of which go over several lines."""
    while first > start:
        at, depth = first - 1, 0
        if note := notes.get(first):
            if not note.whole:
                break
        else:
            while (depth := depth + sum(map(bare[at].count, ")]}")) - sum(map(bare[at].count, "([{"))) > 0 and at > start:
                at -= 1
            if depth or not DECORATES.match(bare[at]):
                break
        first = at
    return first


def _uses(found: list[Block], bare: list[str]) -> tuple[Counter[tuple[int, int]], set[int]]:
    """How often each definition uses each other one, and those that so many use that they tie nothing together."""
    owners: dict[str, list[int]] = defaultdict(list)
    for index, block in enumerate(found):
        owners[block.name].append(index)
    uses: Counter[tuple[int, int]] = Counter()
    for index, block in enumerate(found):
        for name, times in Counter(NAME.findall("\n".join(bare[block.first:block.last]))).items():
            for owner in owners.get(name, ())[:NAMESAKES]:
                if owner != index and index not in owners[name]:
                    uses[index, owner] += times
    users = Counter(owner for _, owner in uses)
    return uses, {owner for owner, times in users.items() if times >= max(6, .2 * len(found))}


def _grouped(found: list[Block], sizes: list[int], uses: Counter[tuple[int, int]], shared: set[int], most: int) -> list[list[int]]:
    """Join the two groups that hang together most, again and again, while the result stays small enough."""
    users = Counter(owner for _, owner in uses)
    ties: dict[int, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    words = [{stem for stem in stems(block.name) if stem not in COMMON} for block in found]
    spread = Counter(stem for said in words for stem in said)
    for one, other in uses:
        if one not in shared and other not in shared:
            weight = 1 / math.log2(1 + users[other])
            ties[one][other] += weight
            ties[other][one] += weight
    groups = {index: [index] for index in range(len(found))}
    size = dict(enumerate(sizes))

    def join(one: int, other: int) -> None:
        groups[one] += groups.pop(other)
        size[one] += size.pop(other)
        for third, weight in ties.pop(other, {}).items():
            ties[third].pop(other, None)
            if third != one:
                ties[one][third] += weight
                ties[third][one] = ties[one][third]

    while pairs := [(-weight / math.sqrt(len(groups[one]) * len(groups[other])), one, other) for one, row in ties.items()
                    for other, weight in row.items() if one < other and size[one] + size[other] <= most]:
        _, one, other = min(pairs)
        join(one, other)
    # What nothing ties goes by its name, and else to what stands next to it.
    for index in sorted(groups, key=lambda index: (size[index], index)):
        if size[index] >= most / 5:
            continue
        said = set().union(*(words[member] for member in groups[index]))
        others = [other for other in groups if other != index and size[other] + size[index] <= most]
        if not others:
            continue
        alike = {other: math.fsum(1 / spread[stem] for stem in said & set().union(*(words[member] for member in groups[other]))) for other in others}
        join(max(others, key=lambda other: (alike[other], -min(abs(member - index) for member in groups[other]), -other)), index)
    return [sorted(group) for group in groups.values()]


def _about(group: list[int], found: list[Block]) -> list[str]:
    """The words that set the names in a group apart."""
    everywhere = Counter(stem for block in found for stem in set(stems(block.name)))
    here = Counter(stem for index in group for stem in set(stems(found[index].name)) if stem not in COMMON)
    ranked = sorted(here, key=lambda stem: (-here[stem] * math.log(1 + len(found) / everywhere[stem]), stem))
    spelled = [Counter(word.lower() for index in group for word in _leftover_comments.WORD.findall(found[index].name) if stem in stems(word)).most_common(1) for stem in ranked]
    return list(dict.fromkeys(word[0][0] for word in spelled if word))[:3]


def plan(path: str, text: str, most: int = PART) -> Plan | None:
    """How a file would split into parts that can be read at once, or None where its definitions do not say."""
    found, bare, inside = blocks(path, text)
    if len(found) < FEW:
        return None
    lines = text.split("\n")
    texts = ["\n".join(lines[block.first:block.last]) + "\n" for block in found]
    uses, shared = _uses(found, bare)
    groups = sorted(_grouped(found, [len(item.encode()) for item in texts], uses, shared, most))
    if sum(sum(len(texts[index].encode()) for index in group) >= most / 5 for group in groups) < 2:
        return None
    home = {index: number for number, group in enumerate(groups) for index in group}
    parts = [Part(_about(group, found), [found[index] for index in group], "".join(texts[index] for index in group)) for group in groups]
    inner = 0
    for (user, owner), times in uses.items():
        if home[user] == home[owner]:
            inner += times
        elif owner not in shared:
            row = parts[home[user]].uses
            row[home[owner]] = row.get(home[owner], 0) + times
    counted = inner + sum(sum(part.uses.values()) for part in parts)
    begins = [*accumulate((len(line.encode()) + 1 for line in lines), initial=0)]
    around = [Block("", first, last) for first, last in ((0, found[0].first), (found[-1].last, len(lines))) if first < last]
    rest = Part([], around, "".join("\n".join(lines[block.first:block.last]) + "\n" for block in around))
    return Plan(parts, rest, inside, [found[index].name for index in sorted(shared)], inner / counted if counted else 1., begins)
