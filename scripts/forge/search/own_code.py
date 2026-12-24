"""Which files of a project hold code that people wrote, their text, and what of the project is not read."""

from __future__ import annotations

import codecs
from collections.abc import Callable, Collection, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import os
from pathlib import Path, PurePosixPath
import re
import stat

from ..changes import change_snapshot as _change_snapshot
from ..changes import diffs as _diffs
from ..changes import provenance as _provenance
from ..core import recognize_tests as _recognize_tests
from ..core import wording as _wording
from ..hooks import finish_check as _finish_check
from ..pull_requests import merge_loss as _merge_loss
from ..testing import changed_sources as _changed_sources
from .code_search import JOINED, Place, Search, counted, named

IGNORES = (".gitignore", ".ignore", ".rgignore")  # Files whose rules `rg` follows for a tracked file too; Git itself does not.
# Files that a tool writes or that come from elsewhere. Not `migrations`, which people write as well.
MADE = re.compile(_merge_loss.MADE.pattern.replace("|vendor|", "|") + r"|(?:^|/)(?:third[-_]?party|bower_components|Carthage|generated|\.next)/")
# A shop calls its sellers `vendors` too, so such a folder holds code from elsewhere only where something says so: it lies among what a site
# shows, or holds packages with a licence or a manifest of their own, what a package manager writes, or packed files.
LENT = re.compile(r"(?:^|.*?/)(?:vendors?|Pods)/")
ASSETS = re.compile(r"(?:^|/)(?:static|assets|public)/")
SIGN = re.compile(r"/(?:licen[cs]e|copying|notice)[^/.]*(?:\.(?:md|txt|rst|html))?$|/(?:package|composer|bower)\.json$|^(?:modules\.txt|autoload\.php|manifest\.lock)$|\.min\.\w+$",
                  re.IGNORECASE)
# The headers of code generators, at the start of a comment line, so that a file which only speaks of generated code is not taken for some.
GENERATED = re.compile(_changed_sources.GENERATED.pattern + rb"|^\W*<auto-?generated\b|^\W*(?:auto[- ]?|automatically |machine[- ]?)generated(?: (?:by|with|from|code|file)\b|\W*$)|^\W*generated (?:code|file)\b"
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
GREP = ("grep", "-zI", "--full-name", "--no-color", "--no-line-number", "--no-column")  # A user may have set any of this otherwise.
LONGEST = 16 << 20  # Bytes past which a file is not read. Code that people wrote comes to a few megabytes.


@dataclass
class Sources:
    """The code of a project that a search reads, without its tests, and what it does not read."""
    names: set[str] = field(default_factory=set)
    lent: tuple[str, ...] = ()  # Folders that hold code from elsewhere.
    hidden: set[str] = field(default_factory=set)
    code: dict[str, str] = field(default_factory=dict)
    made: set[str] = field(default_factory=set)
    buried: set[str] = field(default_factory=set)  # Code that people wrote and that a search passes over, because an ignore rule names it.
    unread: dict[str, str] = field(default_factory=dict)
    outside: set[str] = field(default_factory=set)  # Code that this sparse checkout leaves out.
    gaps: list[str] = field(default_factory=list)

    @property
    def not_read(self) -> list[str]:
        told = [f"{_wording.plural(len(files), 'file')} that {why}: {_wording.some(sorted(files), 3)}" for files, why in
                ((self.buried, ".gitignore, .ignore or .rgignore hides from a search"), (self.outside, "this sparse checkout leaves out")) if files]
        return self.gaps + told + [f"{path}: {why}" for path, why in sorted(self.unread.items())]

    def written(self, path: str) -> bool:
        """Whether this is code by its name, and nothing in the name says that a tool wrote it or that it came from elsewhere."""
        return is_code(path) and not MADE.search(path) and not path.startswith(self.lent)

    def there(self, path: str) -> bool:
        """Whether a file still stands there, read or not. Git also lists one that is gone from disk until that is committed."""
        return any(path in files for files in (self.code, self.unread, self.hidden, self.outside))

    def add(self, path: str, data: bytes) -> bool:
        """Take in what a file holds, and say whether people wrote it."""
        written = self.written(path) and not _made(path, data)
        if path not in self.hidden:
            self.code[path] = data.decode("utf-8", "replace")
            if not written:
                self.made.add(path)
        elif written:
            self.buried.add(path)
        return written


def is_code(path: str) -> bool:
    """Whether this is code that does the project's work, rather than a test of it."""
    return PurePosixPath(path).suffix.lower() in CODE and not _recognize_tests.is_test_path(path) and not TRIES.search(path)


def _lent(names: Iterable[str]) -> tuple[str, ...]:
    """The folders called `vendor` or the like that hold code from elsewhere."""
    return tuple(sorted({folder[0] for name in names if (folder := LENT.match(name)) and (ASSETS.search(name) or SIGN.search(name[folder.end():]))}))


def _made(path: str, data: bytes) -> bool:
    """Whether a tool wrote what this file holds, or packed it."""
    return bool(len(data) > PACKED * (10 + data.count(b"\n"))
                or any(GENERATED.search(line) for line in data[:2000].split(b"\n") if COMMENT.match(line))
                or path.endswith((".html", ".htm")) and PAGE.search(data[:2000] + data[-1000:]))


def _names(listing: bytes | None) -> set[str]:
    return {_diffs._decoded(name) for name in (listing or b"").split(b"\0") if name}


def _listed(root: Path) -> tuple[Sources, dict[str, bytes]]:
    """The files of the project as Git lists them, new ones among them that it does not track yet, and what is missing there: folders that are
    closed to this user, submodules, and what a sparse checkout leaves out; and each name as Git spells it."""
    _, rows, gaps = _change_snapshot._rows(root, None)
    names = {_diffs._decoded(row): row for row in rows}
    modules = _provenance.git(root, "config", "-z", "-f", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$", check=False) if ".gitmodules" in names else ""
    if inside := [row.partition("\n")[2] for row in (modules or "").split("\0") if row]:
        gaps.append(f"the code of {_wording.plural(len(inside), 'submodule')}: {_wording.some(inside, 3)}")
    outside = {path for path, flag in _diffs.hidden_paths(root) if flag == "skip-worktree" and is_code(path) and not os.path.lexists(root / os.fsdecode(names.get(path, b"")))}
    return Sources(set(names), _lent(names), outside=outside, gaps=gaps), names


def _hidden(root: Path, names: Mapping[str, bytes]) -> set[str]:
    """The files of the project that `rg` passes over because an ignore rule names them, though Git tracks them or knows no such rule."""
    def hides(ignore: str, *which: str) -> set[str]:
        return _names(_provenance.git_bytes(root, "ls-files", "-z", "--ignored", f"--exclude-per-directory={ignore}", *which, unread=[]))

    there = {PurePosixPath(name).name for name in names}
    with ThreadPoolExecutor() as pool:
        found = [pool.submit(hides, ignore, "--cached") for ignore in IGNORES]
        if more := [ignore for ignore in IGNORES[1:] if ignore in there]:
            new = [":(literal)" + os.fsdecode(names[name]) for name in sorted(names.keys() - _names(_provenance.git_bytes(root, "ls-files", "-z", "--cached")))]
            found += [pool.submit(hides, ignore, "--others", "--", *new[at:at + _provenance.PATHSPEC_BATCH])
                      for ignore in more for at in range(0, len(new), _provenance.PATHSPEC_BATCH)]
    return set().union(*(one.result() for one in found))


def _plain(data: bytes) -> bytes:
    """A file without its byte order mark, and with the line ends that a checkout on Windows changes."""
    return data.removeprefix(codecs.BOM_UTF8).replace(b"\r\n", b"\n")


def _read(root: Path, name: bytes) -> bytes | str | None:
    """What a file holds, or why it is not read; nothing where there is none."""
    file = root / os.fsdecode(name)
    try:
        if not stat.S_ISREG(file.lstat().st_mode):
            return "a link or a submodule"
        with open(file, "rb") as stream:
            data = stream.read(LONGEST + 1)
    except (FileNotFoundError, NotADirectoryError):  # Deleted, and not committed yet.
        return None
    except OSError as exc:
        return exc.strerror or "closed to this user"
    return f"over {LONGEST >> 20} MiB" if len(data) > LONGEST else "not text" if b"\0" in data[:8000] else _plain(data)


def read(root: Path) -> Sources:
    """The project's source files as they stand on disk."""
    found, names = _listed(root)
    found.hidden = _hidden(root, names)
    look = _change_snapshot.look(root, first={name for name in names if is_code(name)}, others=False)
    found.unread = look.unread
    for path, data in look.texts.items():
        found.add(path, _plain(data))
    # Nobody finds their way in what is too long for `look` either.
    for path in sorted(path for path, why in look.unread.items() if why == "over 1 MiB"):
        if isinstance(data := _read(root, names[path]), bytes):
            del found.unread[path]
            found.add(path, data)
        elif data:
            found.unread[path] = data
    return found


def holding(root: Path, words: Collection[str], known: Callable[[], Iterable[str]]) -> tuple[Sources, Search]:
    """Only the hand-written files that hold one of these words, which Git finds many times faster than all are read, and those that are `known`
    to matter; and a first search in them that does not know yet what they define."""
    spelled = {word[:at] + "_" + word[at:] for word in words if len(word) > JOINED for at in range(2, len(word) - 1)} | {*words, *map(str.capitalize, words), *map(str.upper, words)}
    with ThreadPoolExecutor() as pool:
        listing = pool.submit(_listed, root)
        committed = pool.submit(_provenance.git_bytes, root, "ls-tree", "-rlz", "HEAD", check=False)
        held = pool.submit(_provenance.git_bytes, root, *GREP, "-liF", *(part for word in sorted(spelled) for part in ("-e", word)), check=False)
        hidden = pool.submit(lambda: _hidden(root, listing.result()[1]))
    sizes = {_diffs._decoded(name): int(meta.split()[3]) for meta, _, name in (row.partition(b"\t") for row in (committed.result() or b"").split(b"\0")[:-1])
             if meta.startswith(b"100")}
    found, names = listing.result()
    found.hidden = hidden.result()
    code = {name for name in names if found.written(name)}
    sure = {*known(), *(name for name in code if not named(name).isdisjoint(words))}
    places, idle = [], []
    for path in sorted(code & {*_names(held.result()), *(names.keys() - sizes.keys()), *sure}):
        if (data := _read(root, names[path])) is None:
            continue
        if isinstance(data, str):
            found.unread[path] = data
        elif found.add(path, data) and path in found.code:
            said = counted(data, words)
            (places if said or path in sure else idle).append(Place(path, len(data), said, named(path), {}))
    others = code - found.code.keys() - found.hidden
    return found, Search(places, len(others) + len(idle), sum(sizes.get(name, 0) for name in others) + sum(place.size for place in idle))
