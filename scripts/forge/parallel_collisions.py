"""Files that two sections would both write although neither plan section says so.

A plan names the files a section owns. Work still meets in the lock file behind a manifest, the next migration number, the
file that lists every route, and whatever else always changed together with a section's files. Two sections wait for each
other where one of them would have to start over. Where each only adds its own lines, they go on and the merge settles it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Iterator
from itertools import combinations
import math
import os
from pathlib import Path, PurePosixPath
import re
from typing import NamedTuple

from . import merge_leads as _merge_leads
from . import ownership as _ownership
from . import provenance as _provenance

# A manifest and the lock files its tool rewrites, looked for in the manifest's folder and then in those above it.
LOCKS = {"package.json": ("package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"),
         "pyproject.toml": ("uv.lock", "poetry.lock", "pdm.lock"), "Pipfile": ("Pipfile.lock",), "Cargo.toml": ("Cargo.lock",),
         "go.mod": ("go.sum",), "Gemfile": ("Gemfile.lock",), "composer.json": ("composer.lock",), "mix.exs": ("mix.lock",),
         "pubspec.yaml": ("pubspec.lock",), "Package.swift": ("Package.resolved",), "Podfile": ("Podfile.lock",),
         "flake.nix": ("flake.lock",), "deno.json": ("deno.lock",)}
MIGRATIONS = re.compile(r"migrat|(?:^|/)(?:versions|db)(?:/|$)", re.IGNORECASE)
SMALL = 99_999  # A bigger number is a time, which two sections never share.
SIBLINGS = 8  # Files of a folder looked up to find the one that lists them all.
MOST = 0.6  # The share of those that such a file names.
COMMITS = 400
WIDE = 40  # A commit that changes more files says nothing about any two of them.
OFTEN, TIMES = 0.7, 3  # The share of the commits to a section's files that changed another file too, and how many at least.
TEST = re.compile(r"[._-](?:test|spec|stories|d)\.|^(?:test|conftest)|(?:^|/)(?:tests?|__tests__|spec)/")


class Work(NamedTuple):
    """What a section says of itself."""
    owned: list[str]
    text: str


class Guess(NamedTuple):
    """Why a section will write a file that it does not name."""
    why: str
    apart: bool = False  # Two versions of it cannot be put together by hand.


class Collision(NamedTuple):
    left: str
    right: str
    path: str
    why: str
    apart: bool = True  # The two cannot go on at the same time.
    last: str | None = None  # The one that needs what the other makes; else either may go first.


class Found(NamedTuple):
    collisions: list[Collision]
    guesses: dict[str, dict[str, Guess]]  # For each section, the files it will write without naming them.


def _new(target: Path, path: str) -> bool:
    return not os.path.lexists(target / path)


def _owns(owned: Iterable[str], path: str) -> bool:
    return any(path == name or path.startswith(f"{name}/") for name in owned)


def _locks(target: Path, owned: Iterable[str]) -> Iterator[tuple[str, Guess]]:
    for path in owned:
        place = PurePosixPath(path)
        for folder in (place.parent, *place.parent.parents):
            if held := [name for name in LOCKS.get(place.name, ()) if (target / folder / name).is_file()]:
                yield from ((str(folder / name), Guess(f"{path} changes it", True)) for name in held)
                break


def _number(name: str) -> int | None:
    match = _merge_leads.NUMBERED.match(name)
    number = int(match[1] or match[2]) if match else SMALL + 1
    return number if number <= SMALL else None


def _chained(folder: Path) -> bool:
    """Whether the migrations of a folder name the one before them, as Alembic's do."""
    files = sorted(folder.glob("*.py"))[-3:]
    return any(_merge_leads.FOLLOWS.search(path.read_text(encoding="utf-8", errors="replace")) for path in files)


def _migrations(target: Path, works: dict[str, Work]) -> Iterator[Collision]:
    """New numbered files of one folder: the same number twice, or a migration that comes after another one."""
    made: dict[str, list[tuple[str, str, int | None]]] = {}
    for name, work in works.items():
        for path in work.owned:
            place = PurePosixPath(path)
            number = _number(place.name)
            if _new(target, path) and (number is not None or MIGRATIONS.search(str(place.parent))):
                made.setdefault(str(place.parent), []).append((name, path, number))
    for folder, files in made.items():
        migrates = bool(MIGRATIONS.search(folder))
        chained = migrates and (target / folder).is_dir() and _chained(target / folder)
        for (left, one, first), (right, other, second) in combinations(files, 2):
            if left == right:
                continue
            if first is not None and first == second:
                yield Collision(left, right, f"{folder}/", f"both add number {first} there")
            elif first is not None and second is not None and migrates:
                early, late = sorted(((first, left, one), (second, right, other)))
                yield Collision(early[1], late[1], f"{folder}/", f"migration {PurePosixPath(late[2]).name} runs after {PurePosixPath(early[2]).name}", last=late[1])
            elif chained:
                yield Collision(left, right, f"{folder}/", "each migration there names the one before it")


def _mentions(text: str, path: str) -> bool:
    """Whether a text names a file the way an import, a list of routes or a list of pages does."""
    stem = re.escape(PurePosixPath(path).stem)
    return bool(re.search(rf"[/.\\]{stem}(?![\w-])|(?<![\w-]){stem}\.\w|['\"]{stem}['\"]|^\s*{stem},?\s*$"
                          rf"|^\s*(?:from\s+\S+\s+)?(?:import|(?:pub\s+)?mod|use|export)\b[^\n]*(?<![\w-]){stem}(?![\w-])", text, re.MULTILINE))


class _Project:
    """What the project's files and history tell, asked once for all sections."""

    def __init__(self, target: Path):
        self.target = target
        self._listing: dict[tuple[str, str], list[str]] = {}
        try:
            _provenance.repo_root(target)
            self.tracked = (_provenance.git(target, "ls-files", "-z") or "").rstrip("\0").split("\0")
            self.commits = self._history()
        except ValueError:  # Not a Git repository: only the names tell.
            self.tracked, self.commits = [], []

    def _history(self) -> list[tuple[set[str], set[tuple[str, str]]]]:
        """For each recent commit, the files it changed, and the folder and ending of each file it added."""
        log = _provenance.git(self.target, "log", "--no-merges", "--no-renames", f"-n{COMMITS}", "--format=%x01", "--name-status",
                              "--relative", "-z", check=False) or ""
        commits = []
        for entry in log.split("\x01")[1:]:
            fields = [field.strip("\n") for field in entry.split("\0")]
            pairs = [(kind, path) for kind, path in zip(fields[1::2], fields[2::2], strict=False) if path]
            if 0 < len(pairs) <= WIDE:
                commits.append(({path for _, path in pairs},
                                {(str(PurePosixPath(path).parent), PurePosixPath(path).suffix) for kind, path in pairs if kind == "A"}))
        return commits

    def listing(self, folder: str, suffix: str) -> list[str]:
        """The files that name most files of a folder, such as an index or a table of routes."""
        if (folder, suffix) not in self._listing:
            self._listing[folder, suffix] = list(self._list(folder, suffix))
        return self._listing[folder, suffix]

    def _list(self, folder: str, suffix: str) -> Iterator[str]:
        siblings = [path for path in self.tracked if str(PurePosixPath(path).parent) == folder and PurePosixPath(path).suffix == suffix
                    and not re.match(r"(?:index|__init__|mod)\.", PurePosixPath(path).name) and not TEST.search(PurePosixPath(path).name)]
        some = siblings[::max(1, math.ceil(len(siblings) / SIBLINGS))]
        if len(some) < 2:
            return
        found: Counter[str] = Counter()
        for path in some:
            listed = _provenance.git(self.target, "grep", "-l", "-z", "-I", "-w", "-F", "-e", PurePosixPath(path).stem, check=False) or ""
            found.update(name for name in listed.split("\0") if name and name != path)
        need = max(2, math.ceil(MOST * len(some)))
        for path, count in sorted(found.items()):
            if count >= need and not TEST.search(path) and (self.target / path).is_file():
                text = (self.target / path).read_text(encoding="utf-8", errors="replace")
                if sum(_mentions(text, sibling) for sibling in some) >= need:
                    yield path

    def together(self, owned: Collection[str]) -> Iterator[tuple[str, Guess]]:
        """The files that nearly always changed when a section's files did."""
        old = {path for path in owned if not _new(self.target, path)}
        folders = {(str(PurePosixPath(path).parent), PurePosixPath(path).suffix) for path in owned if path not in old}
        for near, what in ((lambda commit: bool(commit[0] & old), "its files changed"),
                           (lambda commit: bool(commit[1] & folders), "a file like its new ones came in")):
            close = [commit[0] for commit in self.commits if near(commit)]
            for path, count in sorted(Counter(path for changed in close for path in changed).items()):
                if count >= max(TIMES, OFTEN * len(close)) and (self.target / path).is_file():
                    yield path, Guess(f"it changed {count} of the last {len(close)} times that {what}")

    def guesses(self, owned: list[str]) -> dict[str, Guess]:
        """The files that a section will write without naming them."""
        found = dict(_locks(self.target, owned))
        for folder, suffix in sorted({(str(place.parent), place.suffix) for path in owned
                                      if _new(self.target, path) and (place := PurePosixPath(path)).suffix}):
            for path in self.listing(folder, suffix):
                found.setdefault(path, Guess(f"it lists the files of {folder}/"))
        for path, guess in self.together(owned):
            found.setdefault(path, guess)
        return {path: guess for path, guess in found.items() if not _owns(owned, path)}


def _named(target: Path, works: dict[str, Work], after: dict[str, set[str]]) -> Iterator[Collision]:
    """A section that names a file which only another one makes has to come after it, unless the plan says the reverse."""
    makers = {path: name for name, work in works.items() for path in work.owned if _new(target, path)}
    for name, work in works.items():
        for path in _ownership.extract_file_paths(work.text):
            maker = makers.get(path, name)
            if maker != name and not _owns(work.owned, path) and name not in after.get(maker, ()) and maker not in after.get(name, ()):
                yield Collision(maker, name, path, f"{name} names it, and {maker} creates it", last=name)


def find(target: Path, works: dict[str, Work], after: dict[str, set[str]], *, share: Collection[str] = (),
         apart: Collection[str] = ()) -> Found:
    """Every collision that no section declares, where `after` holds all that each section already waits for. Two sections
    may write what stands in `share` at once, and never what stands in `apart`."""
    project = _Project(target)
    guesses = {name: project.guesses(work.owned) for name, work in works.items()}
    found = [*_migrations(target, works), *_named(target, works, after)]
    for left, right in combinations(works, 2):
        for path in sorted({*guesses[left], *guesses[right]}):
            one, other = (guesses[name].get(path) or (Guess("it owns it") if _owns(works[name].owned, path) else None) for name in (left, right))
            if one and other:
                why = one.why if one.why == other.why else f"{left}: {one.why}; {right}: {other.why}"
                found.append(Collision(left, right, path, why, one.apart or other.apart))
    free, kept_apart = ({path.rstrip("/") for path in paths} for paths in (share, apart))
    kept: dict[tuple[str, str, str], Collision] = {}
    for item in found:
        path = item.path.rstrip("/")
        if path in free:
            item = item._replace(apart=False, last=None)
        elif path in kept_apart:
            item = item._replace(apart=True)
        kept.setdefault((min(item.left, item.right), max(item.left, item.right), item.path), item)
    return Found(list(kept.values()), guesses)
