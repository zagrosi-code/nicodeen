"""Files that two sections would both write although neither plan section says so.

A plan names the files a section owns. Work still meets in the lock file behind a manifest, the next migration number, the
file that lists every route, and whatever else always changed together with a section's files. Two sections wait for each
other where one of them would have to start over. Where each only adds its own lines, they go on and the merge settles it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping
from itertools import combinations
import math
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
from typing import NamedTuple

from ..changes import provenance as _provenance
from ..plan import ownership as _ownership
from ..pull_requests import merge_leads as _merge_leads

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
    """What a section says of itself, and the folder that it builds in."""
    owned: list[str]
    text: str
    target: Path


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
    nobody: list[str]  # Files to keep sections apart that none of them is known to write.


def _new(target: Path, path: str) -> bool:
    return not os.path.lexists(target / path)


def _owns(owned: Iterable[str], path: str) -> bool:
    return any(path == name or path.startswith(f"{name}/") for name in owned)


def _number(name: str) -> int | None:
    match = _merge_leads.NUMBERED.match(name)
    number = int(match[1] or match[2]) if match else SMALL + 1
    return number if number <= SMALL else None


def renumbered(target: Path, owned: Iterable[str], others: Iterable[str]) -> dict[str, str]:
    """A section's new numbered files, such as the next migration, under the numbers that come next now, where another file got one of theirs
    since the plan was written. `others` are files that are being made. In a folder that gives a number twice it means something else."""
    names, making, mine = {}, [PurePosixPath(path) for path in others], [PurePosixPath(path) for path in owned if _new(target, path)]
    for parent in sorted({place.parent for place in mine}):
        there = {*(os.listdir(target / parent) if (target / parent).is_dir() else ()), *(place.name for place in making if place.parent == parent)}
        taken = [number for stem in {name.partition(".")[0] for name in there} if (number := _number(f"{stem}_")) is not None]
        new = {place: number for place in mine if place.parent == parent and (number := _number(place.name)) is not None}
        if len(set(taken)) < len(taken) or not set(taken) & set(new.values()):
            continue
        order = sorted(set(new.values()))
        for place, number in new.items():
            before, digits, after = re.split(r"(\d+)", place.name, maxsplit=1)
            names[str(place)] = str(place.with_name(f"{before}{max(taken) + 1 + order.index(number):0{len(digits)}d}{after}"))
    return names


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
        self.target = self.top = target
        self._listing: dict[tuple[str, str], list[str]] = {}
        try:
            self.top = _provenance.repo_root(target)
            self.tracked = (_provenance.git(target, "ls-files", "-z") or "").rstrip("\0").split("\0")
            self.commits = self._history()
        except ValueError:  # Not a Git repository: only the names tell.
            self.tracked, self.commits = [], []

    def _history(self) -> list[tuple[set[str], set[tuple[str, str]]]]:
        """For each recent commit, the files it changed, and the kind of each file and folder that came in with it."""
        log = _provenance.git(self.target, "log", "--no-merges", "--no-renames", f"-n{COMMITS}", "--format=%x01", "--name-status",
                              "--relative", "-z", check=False) or ""
        commits: list[tuple[set[str], set[tuple[str, str]]]] = []
        made: dict[PurePosixPath, tuple[set[tuple[str, str]], set[str]]] = {}
        for entry in log.split("\x01")[1:]:
            fields = [field.strip("\n") for field in entry.split("\0")]
            pairs = [(kind, path) for kind, path in zip(fields[1::2], fields[2::2], strict=False) if path]
            added = [PurePosixPath(path) for kind, path in pairs if kind == "A"]
            kinds = {(str(place.parent), place.suffix) for place in added}
            inside: dict[PurePosixPath, set[str]] = {}
            for place in added:
                for folder in place.parents[:-1]:
                    inside.setdefault(folder, {""}).add(place.suffix)
            made |= {folder: (kinds, endings) for folder, endings in inside.items()}  # The oldest commit, which made it, comes last.
            if 0 < len(pairs) <= WIDE:
                commits.append(({path for _, path in pairs}, kinds))
        for folder, (kinds, endings) in made.items():
            kinds |= {(str(folder.parent), f"/{ending}") for ending in endings}
        return commits

    def _kind(self, path: str) -> tuple[str, str]:
        """Beside what a new file comes in: the lowest folder above it that is there, and its ending. When it makes a folder there, what comes
        in is that folder, and the ending has a slash before it."""
        place = PurePosixPath(path)
        depth = next(number for number, above in enumerate(place.parents) if str(above) == "." or not _new(self.target, str(above)))
        return str(place.parents[depth]), place.suffix if place.suffix and not depth else f"/{place.suffix}"

    def _siblings(self, folder: str, ending: str) -> list[str]:
        """What there is of a kind in a folder, without the tests and the files that only name others."""
        depth, folders = len(PurePosixPath(folder).parts) + 1, ending.startswith("/")
        inside = [place for path in self.tracked if (place := PurePosixPath(path)).is_relative_to(folder) and (ending == "/" or place.suffix == ending.lstrip("/"))]
        found = {PurePosixPath(*place.parts[:depth]) for place in inside if (len(place.parts) > depth) is folders}
        return sorted(str(place) for place in found if not TEST.search(f"{place.name}/" if folders else place.name)
                      and not (not folders and re.match(r"(?:index|__init__|mod)\.", place.name)))

    def listing(self, folder: str, ending: str) -> list[str]:
        """The files that name most files or folders of a kind, such as an index or a table of routes."""
        if (folder, ending) not in self._listing:
            self._listing[folder, ending] = list(self._list(self._siblings(folder, ending)))
        return self._listing[folder, ending]

    def _list(self, siblings: list[str]) -> Iterator[str]:
        some = siblings[::max(1, math.ceil(len(siblings) / SIBLINGS))]
        if len(some) < 2:
            return
        found: Counter[str] = Counter()
        for path in some:
            listed = _provenance.git(self.target, "grep", "-l", "-z", "-I", "-w", "-F", "-e", PurePosixPath(path).stem, check=False) or ""
            found.update(name for name in listed.split("\0") if name and not _owns([path], name))
        need = max(2, math.ceil(MOST * len(some)))
        for path, count in sorted(found.items()):
            if count >= need and not TEST.search(path) and (self.target / path).is_file():
                text = (self.target / path).read_text(encoding="utf-8", errors="replace")
                if sum(_mentions(text, sibling) for sibling in some) >= need:
                    yield path

    def together(self, owned: Collection[str]) -> Iterator[tuple[str, Guess]]:
        """The files that nearly always changed when a section's files did."""
        old = [path for path in owned if not _new(self.target, path)]
        kinds = {self._kind(path) for path in owned if path not in old}
        for near, what in ((lambda commit: any(_owns(old, path) for path in commit[0]), "its files changed"),
                           (lambda commit: bool(commit[1] & kinds), "something like its new files came in")):
            close = [commit[0] for commit in self.commits if near(commit)]
            for path, count in sorted(Counter(path for changed in close for path in changed).items()):
                if count >= max(TIMES, OFTEN * len(close)) and (self.target / path).is_file():
                    yield path, Guess(f"it changed {count} of the last {len(close)} times that {what}")

    def locks(self, owned: list[str]) -> Iterator[tuple[str, Guess]]:
        """The lock files of a section's manifests, which can lie above the folder that the plan builds in. Whoever owns a folder may leave the
        manifest in it as it is."""
        inside = self.target.relative_to(self.top).as_posix()
        found = {path: Guess(f"{path} may change it") for path in self.tracked if PurePosixPath(path).name in LOCKS and _owns(owned, path)}
        for path, guess in (found | {path: Guess(f"{path} changes it", True) for path in owned if PurePosixPath(path).name in LOCKS}).items():
            for folder in PurePosixPath(inside, path).parents:
                if held := [name for name in LOCKS[PurePosixPath(path).name] if (self.top / folder / name).is_file()]:
                    yield from ((posixpath.relpath(folder / name, inside), guess) for name in held)
                    break

    def guesses(self, owned: list[str]) -> dict[str, Guess]:
        """The files that a section will write without naming them."""
        found: dict[str, Guess] = {}
        for path, guess in self.locks(owned):
            found[path] = guess if guess.apart else found.get(path, guess)
        for folder, ending in sorted({self._kind(path) for path in owned if _new(self.target, path)}):
            for path in self.listing(folder, ending):
                found.setdefault(path, Guess(f"it lists the {'folders' if ending.startswith('/') else 'files'} of {folder}/"))
        for path, guess in self.together(owned):
            found.setdefault(path, guess)
        return {path: guess for path, guess in found.items() if not _owns(owned, path)}


def _named(target: Path, works: dict[str, Work], after: Mapping[str, Collection[str]]) -> Iterator[Collision]:
    """A section that names a file which only another one makes has to come after it, unless the plan says the reverse."""
    makers = {path: name for name, work in works.items() for path in work.owned if _new(target, path)}
    for name, work in works.items():
        for path in _ownership.extract_file_paths(work.text):
            maker = next((makers[str(place)] for place in (PurePosixPath(path), *PurePosixPath(path).parents) if str(place) in makers), name)
            if maker != name and not _owns(work.owned, path) and name not in after.get(maker, ()) and maker not in after.get(name, ()):
                yield Collision(maker, name, path, f"{name} names it, and {maker} creates it", last=name)


def _both(left: str, right: str, owned: Mapping[str, Collection[str]], guesses: Mapping[str, Mapping[str, Guess]]) -> Iterator[Collision]:
    """The files that two sections would both write although one of them, at least, does not name them."""
    for path in sorted({*guesses[left], *guesses[right]}):
        one, other = (guesses[name].get(path) or (Guess("it owns it") if _owns(owned[name], path) else None) for name in (left, right))
        if one and other:
            yield Collision(left, right, path, one.why if one.why == other.why else f"{left}: {one.why}; {right}: {other.why}", one.apart or other.apart)


def _as_told(item: Collision, names: Collection[str], share: Collection[str], apart: Collection[str]) -> Collision:
    """A collision with what the user said of its file, under any of these names."""
    if any(_owns(share, name) for name in names):
        return item._replace(apart=False, last=None)
    return item._replace(apart=item.apart or any(_owns(apart, name) for name in names))


def _inside(target: Path, works: dict[str, Work], after: Mapping[str, Collection[str]], share: Collection[str], apart: Collection[str]) -> Found:
    """The collisions of sections that build in one folder."""
    project = _Project(target)
    guesses = {name: project.guesses(work.owned) for name, work in works.items()}
    found = [*_migrations(target, works), *_named(target, works, after)]
    for left, right in combinations(works, 2):
        found += _both(left, right, {name: works[name].owned for name in (left, right)}, guesses)
    nobody = []
    for path in apart:  # Whoever asks for that knows that the sections write it which speak of it.
        writers = [name for name, work in works.items() if any(_owns([path], other) for other in (*work.owned, *guesses[name], *_ownership.extract_file_paths(work.text)))
                   or _owns(work.owned, path)]
        found += [Collision(left, right, path, "as --apart says") for left, right in combinations(writers, 2)]
        nobody += [] if writers else [path]
    kept: dict[tuple[str, str, str], Collision] = {}
    for item in found:
        kept.setdefault((min(item.left, item.right), max(item.left, item.right), item.path), _as_told(item, [item.path.rstrip("/")], share, apart))
    return Found(list(kept.values()), guesses, nobody)


def _across(works: Mapping[str, Work], guesses: Mapping[str, Mapping[str, Guess]], share: Collection[str], apart: Collection[str]) -> Iterator[Collision]:
    """The files that sections would both write, each from a folder of its own, such as the lock file of a workspace that holds both."""
    def place(name: str, path: str) -> str:
        return posixpath.normpath((works[name].target / path).as_posix())

    owned = {name: [place(name, path) for path in work.owned] for name, work in works.items()}
    wrote = {name: {place(name, path): guess for path, guess in found.items()} for name, found in guesses.items()}
    for left, right in combinations(works, 2):
        homes = [works[name].target for name in (left, right)]
        for item in _both(left, right, owned, wrote) if homes[0] != homes[1] else ():
            top = (_provenance.git(homes[0], "rev-parse", "--show-toplevel", check=False) or "").strip()
            names = [Path(os.path.relpath(item.path, folder)).as_posix() for folder in (top or homes[0], *homes)]
            yield _as_told(item._replace(path=names[0]), names, share, apart)


def find(works: Mapping[str, Work], after: Mapping[str, Collection[str]], *, share: Collection[str] = (), apart: Collection[str] = ()) -> Found:
    """Every collision that no section declares, where `after` holds all that each section already waits for. Two sections
    may write what stands in `share` at once, and never what stands in `apart`."""
    homes = [_inside(target, {name: work for name, work in works.items() if work.target == target}, after, share, apart)
             for target in dict.fromkeys(work.target for work in works.values())]
    guesses = {name: paths for home in homes for name, paths in home.guesses.items()}
    across = list(_across(works, guesses, share, apart))
    return Found([*(item for home in homes for item in home.collisions), *across], guesses,
                 [path for path in apart if homes and all(path in home.nobody for home in homes) and not any(_owns([path], item.path) for item in across)])
