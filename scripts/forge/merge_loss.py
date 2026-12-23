"""What a merge lost: whether the result still has every line that either side wrote, and none that one of them took out.

Each side is compared with the commit where they part, and so is the result. A line that both sides wrote is needed once, and one that
each wrote for a function of its own twice. Which of the lines that are missing should come back is for a person to say.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath
import re
from typing import Any

from . import integrity as _integrity
from . import leftovers as _leftovers
from . import review_map as _review_map

TELLING = 12  # Characters from which a line found in another file counts as moved there.
LONG = 500  # Characters beyond which a line is generated, not written.
ABOVE = re.compile(r"\s*(?:@\w|#\[|//|/?\*|#(?!\w)|--\s)")  # A decorator or a comment belongs to the function below it.
CLOSES = re.compile(r"\s*(?:end|fi|done|esac)\b")
DEFINED = re.compile(
    r"\s*(?:(?:export|default|declare|public|private|protected|internal|static|final|abstract|override|async|unsafe|virtual|sealed|data|open"
    r"|pub(?:\([^)]*\))?)\s+)*(?:"
    r"(?:def|class|function\*?|func|fn|fun|interface|struct|enum|trait|type|module|protocol)\s+(?:\([^)]*\)\s*)?(?:self\.)?(?P<name>[A-Za-z_$][\w$]*)"
    r"|(?:const|let|var|val)\s+(?P<value>[A-Za-z_$][\w$]*)|(?P<constant>[A-Z][A-Z0-9_]{2,})\s*(?::[^=]+)?=[^=]"
    r"|(?!(?:if|elif|for|while|switch|case|catch|return|yield|else|new|await|throw|raise|with|using|do|not|and|or|assert|del|delete|print|puts|expect)\b)"
    r"(?:[\w<>\[\],.?*&]+\s+)*(?P<method>[A-Za-z_$][\w$]*)\s*\([^;]*\)[^;(]*\{\s*$"
    r"|(?:public|private|protected|internal|static)\s+(?:[\w<>\[\],.?*&]+\s+)*(?P<signature>[A-Za-z_$][\w$]*)\s*\([^;]*\)\s*$)")


@dataclass(frozen=True)
class Line:
    """A line that a side wrote: its text without spaces, and the function or the place of the file that it belongs to."""
    number: int
    text: str
    key: str
    home: str


@dataclass
class Block:
    """What one side did to one place of a file, and what the result lost of it or undid."""
    side: int
    wrote: list[Line]
    removed: list[str]
    gone: list[str] = field(default_factory=list)
    back: list[str] = field(default_factory=list)


def _key(text: str) -> str:
    """A line without its spaces, so that code which was only indented anew is still there; empty when it holds no word."""
    return re.sub(r"\s+", "", text) if re.search(r"\w", text) else ""


def defined(text: str) -> tuple[str, bool]:
    """The name that a line defines, or "", and whether it is only a value, such as `const total = 0`."""
    match = DEFINED.match(text) if len(text) < LONG else None
    return (match["name"] or match["value"] or match["constant"] or match["method"] or match["signature"], bool(match["value"])) if match else ("", False)


def once(text: str) -> bool:
    """Whether a file needs this line only once, wherever it stands."""
    return bool(_leftovers.IMPORT.match(text))


def _span(hunk: _integrity.Hunk) -> tuple[int, int]:
    """The gaps between the base's lines that a change touches, first and last."""
    return (hunk.at - 1, hunk.at + len(hunk.removed) - 1) if hunk.removed else (hunk.at, hunk.at)


def _written(hunk: _integrity.Hunk, place: str) -> list[Line]:
    """The lines a change writes. Two functions each need their own `return` and their own `@Test`; an import is needed once."""
    found: list[Line] = []
    waiting: list[tuple[int, str, str]] = []
    home, depth = place, 0
    for number, text in hunk.added:
        if not (key := _key(text)):
            continue
        indent = len(text) - len(text.lstrip())
        name, value = defined(text)
        if name and not (value and home != place and indent > depth):
            home, depth = name, indent
            found += [Line(*line, home) for line in waiting]
            waiting = []
        elif ABOVE.match(text):
            waiting.append((number, text, key))
            continue
        elif home != place and indent <= depth and not CLOSES.match(text):
            home = place
        found.append(Line(number, text, key, "" if once(text) else home))
    return sorted([*found, *(Line(*line, home) for line in waiting)], key=lambda line: line.number)


class File:
    """What both sides did to one file, and what the result did."""

    def __init__(self, name: str, sides: tuple[_integrity.FileChange | None, ...], now: _integrity.FileChange | None):
        self.path, self.stays = now.path if now else name, not (now and now.status == "D")
        self.names = [sorted({name, side.path}) if side else [name] for side in sides]
        self.sides = [side.hunks if side else [] for side in sides]
        self.now = now.hunks if now else []
        self.places: list[tuple[int, int]] = []
        for low, high in sorted(_span(hunk) for hunks in (*self.sides, self.now) for hunk in hunks):
            if self.places and low <= self.places[-1][1]:  # Changes that overlap or touch are one place, as they are to Git.
                self.places[-1] = self.places[-1][0], max(self.places[-1][1], high)
            else:
                self.places.append((low, high))
        self.blocks: dict[int, list[Block]] = defaultdict(list)
        self.new: dict[int, list[Line]] = defaultdict(list)
        for hunk in self.now:
            self.new[self.place(hunk)] += _written(hunk, str(self.place(hunk)))
        counts: list[Counter[tuple[str, str]]] = [Counter(), Counter()]
        removed: dict[int, str] = {}
        for side, hunks in enumerate(self.sides):
            for hunk in hunks:
                place = self.place(hunk)
                block = Block(side, _written(hunk, str(place)), [text for _, text in hunk.removed])
                self.blocks[place].append(block)
                counts[side].update((line.home, line.key) for line in block.wrote)
                removed |= {number: _key(text) for number, text in hunk.removed}
        self.touched = removed.keys()
        self.need = counts[0] | counts[1]
        self.known = {key for _, key in self.need}
        self.has = Counter((line.home, line.key) for lines in self.new.values() for line in lines)
        # How often the result has a line more than the base, must have it and may have it.
        self.net = Counter(line.key for lines in self.new.values() for line in lines)
        self.net.subtract(_key(text) for hunk in self.now for _, text in hunk.removed)
        least: Counter[str] = Counter()
        self.most: Counter[str] = Counter()
        for total, parts in ((least, [self.need]), (self.most, counts)):
            for (_, key), number in (item for part in parts for item in part.items()):
                total[key] += number
            total.subtract(removed.values())
        self.missing = Counter({key: short for key in least.keys() | self.net.keys() if key and (short := least[key] - self.net[key]) > 0})
        self.spare = Counter({key: more for key in self.most.keys() | self.net.keys() if key and (more := self.net[key] - self.most[key]) > 0})

    def place(self, hunk: _integrity.Hunk) -> int:
        """Where the place begins that a change belongs to."""
        return self.places[bisect_right(self.places, _span(hunk)[0], key=lambda place: place[0]) - 1][0]

    def line(self, place: int) -> int | None:
        """Where a place of the base stands in the result."""
        return place + 1 + sum(len(hunk.added) - len(hunk.removed) for hunk in self.now if _span(hunk)[1] < place) if self.stays else None

    def balance(self, pair: str) -> int:
        """How many more brackets of a kind the result opens than it closes, beyond what the sides' own changes account for."""
        now, ours, theirs = (sum(sign * (text.count(pair[0]) - text.count(pair[1])) for hunk in hunks
                                 for sign, lines in ((1, hunk.added), (-1, hunk.removed)) for _, text in lines) for hunks in (self.now, *self.sides))
        return 0 if now in (ours, theirs) else now - ours - theirs


def judge(file: File, spare: Counter[str]) -> Iterator[dict[str, Any]]:
    """The places of one file where the result lost a line, brought one back or wrote one by itself."""
    # What this file misses and another one has too much of has moved there.
    moved = Counter({key: taken for key, short in file.missing.items() if len(key) >= TELLING and (taken := min(short, spare[key]))})
    spare.subtract(moved)
    missing = file.missing - moved
    lost: set[tuple[int, Line]] = set()

    def lose(thin: bool) -> None:
        for block in (block for listed in file.blocks.values() for block in listed):
            for line in block.wrote:
                at = (line.home, line.key)
                if missing[line.key] > 0 and (not thin or file.has[at] < file.need[at]) and (block.side, line) not in lost:
                    missing[line.key] -= 1
                    file.has[at] += 1
                    lost.add((block.side, line))

    lose(thin=True)  # A function with too few of a line is asked first, so that the right copy of `return result` is named.
    dropped: dict[int, list[str]] = defaultdict(list)
    for hunk in file.now:
        for number, text in hunk.removed:
            if number not in file.touched and missing[_key(text)] > 0:
                missing[_key(text)] -= 1
                dropped[file.place(hunk)].append(text)
    lose(thin=False)
    for place, _ in file.places:
        for block in file.blocks[place]:
            gone = [line for line in block.wrote if (block.side, line) in lost]
            if not (any(line.key in moved for line in block.wrote) and all(len(line.key) < TELLING for line in gone)):
                block.gone = [line.text for line in gone]
            for text in block.removed if file.stays else ():
                if (key := _key(text)) and file.spare[key] > 0:
                    file.spare[key] -= 1
                    block.back.append(text)
        told = [block for block in file.blocks[place] if block.gone or block.back]
        written = [line.text for line in file.new[place] if line.key not in file.known and file.net[line.key] > 0]
        if told or written or dropped[place]:
            words = _words(written)
            kind = ("lost" if dropped[place] else "written" if not told else "joined" if all(_joined(block, words) for block in told) else "lost")
            yield {"kind": kind, "line": file.line(place), "blocks": told, "dropped": dropped[place], "written": written}


def _words(lines: list[str]) -> set[str]:
    return set(re.findall(r"\w+", " ".join(lines)))


def _joined(block: Block, now: set[str]) -> bool:
    """Whether new lines hold every word a side brought in and none that it took out: the usual way to settle a line that both changed."""
    before, after = _words(block.removed), _words(block.gone)
    return not block.back and before != after and after - before <= now and not (before - after) & now


def twice(file: File) -> Iterator[tuple[str, list[int]]]:
    """Imports and definitions that both sides meant once and the result has more often, and their lines."""
    found: dict[tuple[str, str], list[Line]] = defaultdict(list)
    for line in (line for lines in file.new.values() for line in lines if once(line.text) or defined(line.text)[0]):
        found[line.home, line.key].append(line)
    for at, lines in found.items():
        if 0 < file.need[at] < len(lines):
            yield lines[0].text, [line.number for line in lines]


def generated(path: str) -> bool:
    """Whether a tool writes this file, such as a lock file: it is made anew, not merged."""
    return PurePosixPath(path).name in _review_map.GENERATED_NAMES


def held(sides: list[dict[str, _integrity.FileChange]], result: dict[str, _integrity.FileChange]) -> tuple[int, list[File], Counter[str]]:
    """How many lines both sides wrote, the files where the result is not simply what one side made of it, and lines it has too much of."""
    files, total = [], 0
    for name in sorted(sides[0].keys() | sides[1].keys()):
        changes, now = (sides[0].get(name), sides[1].get(name)), result.get(name)
        if generated(name):
            continue
        file = File(name, changes, now)
        total += sum(file.need.values())
        only = changes[0] or changes[1] if None in changes else None
        if not (only and now and (only.path, only.status, only.hunks) == (now.path, now.status, now.hunks)):
            files.append(file)
    spare: Counter[str] = Counter()  # What a file has too much of may be what another one misses: code that moved.
    for file in [*files, *(File(name, (None, None), result[name]) for name in result.keys() - sides[0].keys() - sides[1].keys())]:
        spare += file.spare
    return total, files, spare
