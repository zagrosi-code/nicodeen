"""Rank the source files of a project for a few words: as a plain search would, and by names, definitions and past changes."""

from __future__ import annotations

import codecs
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import functools
import heapq
import math
from pathlib import Path, PurePosixPath
import re
import stat

from ..changes import change_snapshot as _change_snapshot
from ..changes import provenance as _provenance
from ..core import markdown as _markdown
from ..hooks import finish_check as _finish_check
from ..pull_requests import merge_loss as _merge_loss
from ..testing import mutation as _mutation
from .request_words import NAME, stems

IGNORES = (".gitignore", ".ignore", ".rgignore")  # Files whose rules `rg` follows for a tracked file too; Git itself does not.
# Files that a tool writes or that come from elsewhere. Not `migrations`, which people write as well.
MADE = re.compile(_merge_loss.MADE.pattern + r"|(?:^|/)(?:vendors?|third[-_]?party|bower_components|Pods|Carthage|generated|\.next)/")
# The headers of code generators, at the start of a comment line, so that a file which only speaks of generated code is not taken for some.
GENERATED = re.compile(_mutation.GENERATED.pattern + rb"|^\W*<auto-?generated\b|^\W*(?:auto[- ]?|automatically |machine[- ]?)generated(?: (?:by|with|from|code|file)\b|\W*$)|^\W*generated (?:code|file)\b"
                       rb"|^\W*(?:note:? )?(?:this|the) (?:file|class|code|module|source)\b.{0,12}\b(?:is|was|has been) (?:auto[- ]?|automatically |machine[- ]?)?generated\b"
                       rb"|\bgenerated\b.*\bdo not (?:edit|modify|change)\b", re.IGNORECASE)
COMMENT = re.compile(rb"\s*(?:#|//|/?\*|--|;|<!--|\"\"\")")
# Pages that a documentation tool wrote say so at their start or their end.
PAGE = re.compile(rb"<meta name=.generator|<!--[^>]{0,60}\bgenerated (?:by|on|with|from)\b|\b(?:jazzy|doxygen|javadoc|typedoc|jsdoc|rustdoc)\b", re.IGNORECASE)
# Code that people write, templates among it, since a search by words brings those up as well.
CODE = _finish_check.WRITTEN | {".html", ".htm", ".erb", ".haml", ".slim", ".twig", ".ejs", ".hbs", ".cshtml", ".razor", ".jsp", ".astro", ".graphql", ".xaml"}
# Tests and what they need, besides what is named so.
TRIES = re.compile(r"\.e2e\.\w+$|(?:^|/)(?:e2e|playwright|cypress|testdata|__(?:mocks|fixtures|snapshots)__)/")
PACKED = 500  # Bytes a line holds on average in a file that was minified.
MOST = 50  # Mentions of one word that count; a file that repeats it further says no more.
# How much a word counts in a file's name and in the name of something it defines, next to one mention in its text.
IN_NAME, DEFINES = 5, 2
REPEATS, LENGTH = 1.2, .3  # How soon more mentions stop to count, and how much a long file has to say a word more often.
HALF = .3  # How alike an older change is that counts for half of what the words do.


@dataclass(frozen=True, eq=False)
class Place:
    """What a search can come up with: a file, or a part that it would split into."""
    path: str
    size: int
    said: Mapping[str, int]
    named: frozenset[str]
    defines: Mapping[str, int]


def count(text: str, wanted: Collection[str]) -> Counter[str]:
    """How often a text says each of the `wanted` stems."""
    said: Counter[str] = Counter()
    for name, times in Counter(NAME.findall(text)).items():
        for stem in stems(name):
            if stem in wanted:
                said[stem] += times
    return said


def place(path: str, text: str, wanted: Collection[str]) -> Place:
    said = count(text, wanted)
    defines: Counter[str] = Counter()
    if said:
        for line in text.split("\n"):
            if name := _merge_loss.defined(line)[0]:
                defines.update(stem for stem in stems(name) if stem in wanted)
    return Place(path, len(text.encode()), said, named(path), defines)


@functools.lru_cache(maxsize=None)
def named(path: str) -> frozenset[str]:
    """The words in a file's path, without its ending."""
    return frozenset(stem for name in NAME.findall(path.rpartition(".")[0]) for stem in stems(name))


Key = tuple[float | str, ...]


class Ranked:
    """Places in their order, which is worked out only as far as somebody reads on: most of the thousands that hold a word are never opened."""

    def __init__(self, rows: list[tuple[Key, Place]]):
        self.rest, self.read = rows, []
        heapq.heapify(rows)

    def __len__(self) -> int:
        return len(self.read) + len(self.rest)

    def __iter__(self) -> Iterator[tuple[Key, Place]]:
        for at in range(len(self)):
            if at == len(self.read):
                self.read.append(heapq.heappop(self.rest))
            yield self.read[at]


class Search:
    """The places of a project by the words they hold. Those that hold none may be given by their number and size alone."""

    def __init__(self, places: Iterable[Place], others: int = 0, size: int = 0):
        self.places = list(places)
        self.by_path = {place.path: place for place in self.places}
        self.count = len(self.places) + others
        self.by_word: dict[str, list[tuple[Place, int, bool]]] = defaultdict(list)
        for place in self.places:
            for word, said in place.said.items():
                self.by_word[word].append((place, said, word in place.named))
            for word in place.named - place.said.keys():
                self.by_word[word].append((place, 0, True))
        self.length = (sum(place.size for place in self.places) + size) / max(1, self.count)

    def rarity(self, held: int) -> float:
        """What a word says about the places that hold it, by their number."""
        return math.log(1 + (self.count - held + .5) / (held + .5))

    def _held(self, word: str, own: Mapping[str, Mapping[str, int]]) -> list[tuple[Place, int, bool]]:
        """The places that hold a word, how often they say it, and whether their name does. What `own` holds for a file does not count."""
        held = self.by_word.get(word, [])
        if any(word in said for said in own.values()):
            held = [(place, said - own.get(place.path, {}).get(word, 0), name) for place, said, name in held]
            held = [item for item in held if item[1] > 0 or item[2]]
        return held

    def plain(self, words: Iterable[str], own: Mapping[str, Mapping[str, int]] = {}) -> Ranked:
        """What searching for each word and putting the results together comes to: the places with most of the words first, then those named
        after them, then those that say them most."""
        found: dict[Place, list[int]] = {}
        for word in words:
            for place, said, name in self._held(word, own):
                tally = found.get(place)
                if tally is None:
                    tally = found[place] = [0, 0, 0]
                tally[0] -= 1
                tally[1] -= name
                tally[2] -= said if 0 < said < MOST else MOST if said > 0 else 0
        return Ranked([((*tally, place.path), place) for place, tally in found.items()])

    def guided(self, words: Iterable[str], before: Mapping[str, float], own: Mapping[str, Mapping[str, int]] = {}) -> Ranked:
        """The same places by how much the words say about each: more for a rare word, for one in a name, and for a file that like requests
        changed `before`."""
        score: dict[str, float] = defaultdict(float)
        whole = 0.
        for word in words:
            held = self._held(word, own)
            rarity = self.rarity(len(held))
            whole += rarity
            for place, said, name in held:
                weight = IN_NAME * name + (said + DEFINES * place.defines.get(word, 0) if said > 0 else 0)
                score[place.path] += rarity * weight * (REPEATS + 1) / (weight + REPEATS * (1 - LENGTH + LENGTH * place.size / self.length))
        for path, like in before.items():
            if path in self.by_path:
                score[path] += whole * like / (like + HALF)
        return Ranked([((-points, path), self.by_path[path]) for path, points in score.items()])


@dataclass
class Sources:
    """The code of a project that a search reads, without its tests, and what it does not read."""
    code: dict[str, str] = field(default_factory=dict)
    made: set[str] = field(default_factory=set)
    hidden: set[str] = field(default_factory=set)
    names: set[str] = field(default_factory=set)
    unread: dict[str, str] = field(default_factory=dict)
    gaps: list[str] = field(default_factory=list)

    @property
    def not_read(self) -> list[str]:
        return self.gaps + [f"{path}: {why}" for path, why in sorted(self.unread.items())]

    def add(self, path: str, data: bytes) -> None:
        self.code[path] = data.decode("utf-8", "replace")
        if _made(path, data):
            self.made.add(path)


def is_code(path: str) -> bool:
    """Whether this is code that does the project's work, rather than a test of it."""
    return PurePosixPath(path).suffix.lower() in CODE and not _markdown.is_test_path(path) and not TRIES.search(path)


def _made(path: str, data: bytes) -> bool:
    """Whether a tool wrote this file or packed it, or it came from elsewhere."""
    return bool(MADE.search(path) or len(data) > PACKED * (10 + data.count(b"\n"))
                or any(GENERATED.search(line) for line in data[:2000].split(b"\n") if COMMENT.match(line))
                or path.endswith((".html", ".htm")) and PAGE.search(data[:2000] + data[-1000:]))


def _plain(data: bytes) -> bytes:
    """A file without its byte order mark, and with the line ends that a checkout on Windows changes."""
    return data.removeprefix(codecs.BOM_UTF8).replace(b"\r\n", b"\n")


def _hidden(root: Path, ignore: str) -> set[str]:
    return _names(_provenance.git_bytes(root, "ls-files", "-z", "--cached", "--ignored", f"--exclude-per-directory={ignore}"))


def _names(listing: bytes | None) -> set[str]:
    return {name.decode("utf-8", "replace") for name in (listing or b"").split(b"\0") if name}


def _listed(root: Path) -> tuple[set[str], list[str]]:
    """The files of the project, new ones among them that Git does not track yet, and the folders that are closed to this user."""
    _, rows, gaps = _change_snapshot._rows(root, None)
    return _names(b"\0".join(rows)), gaps


def read(root: Path) -> Sources:
    """The project's source files as they stand on disk."""
    names, _ = _listed(root)
    look = _change_snapshot.look(root, first={name for name in names if is_code(name)}, others=False)
    found = Sources(names=names, unread=look.unread, gaps=look.gaps, hidden=set().union(*(_hidden(root, ignore) for ignore in IGNORES)))
    for path, data in look.texts.items():
        if path not in found.hidden:
            found.add(path, _plain(data))
    return found


def holding(root: Path, words: Collection[str], known: Callable[[], Iterable[str]]) -> tuple[Sources, Search]:
    """Only the hand-written files that hold one of these words, which Git finds many times faster than all are read, and those that are `known`
    to matter; and a first, rough search in them. A word that a name writes in two parts, such as `rate_limit` for `ratelimit`, counts as well."""
    spelled = {word[:at] + "_" + word[at:] for word in words if len(word) > 5 for at in range(2, len(word) - 1)} | set(words)
    with ThreadPoolExecutor() as pool:
        listing = pool.submit(_listed, root)
        committed = pool.submit(_provenance.git_bytes, root, "ls-tree", "-rlz", "HEAD", check=False)
        held = pool.submit(_provenance.git_bytes, root, "grep", "-lzIiF", "--full-name", *(part for word in sorted(spelled) for part in ("-e", word)), check=False)
        ignored = [pool.submit(_hidden, root, ignore) for ignore in IGNORES]
    sizes = {name.decode("utf-8", "replace"): int(meta.split()[3]) for meta, _, name in (row.partition(b"\t") for row in (committed.result() or b"").split(b"\0")[:-1])
             if meta.startswith(b"100")}
    names, gaps = listing.result()
    found = Sources(names=names, hidden=set().union(*(one.result() for one in ignored)), gaps=gaps)
    code = {name for name in found.names - found.hidden if is_code(name) and not MADE.search(name)}
    rough = []
    for path in sorted(code & {*_names(held.result()), *(names - sizes.keys()), *known(), *(name for name in code if not named(name).isdisjoint(words))}):
        try:
            if not stat.S_ISREG((root / path).lstat().st_mode):
                continue
            data = _plain((root / path).read_bytes())
        except (FileNotFoundError, NotADirectoryError):  # Deleted, and not committed yet.
            continue
        except OSError as exc:
            found.unread[path] = exc.strerror or "closed to this user"
            continue
        if not _made(path, data):
            found.add(path, data)
            plain = data.lower().replace(b"_", b"")
            rough.append(Place(path, len(data), {word: said for word in words if (said := plain.count(word.encode()))}, named(path), {}))
    others = code - found.code.keys()
    return found, Search(rough, len(others), sum(sizes.get(name, 0) for name in others))
