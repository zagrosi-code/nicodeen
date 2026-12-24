"""One project as its files have it: what it asks for, what its lockfiles hold, and which version each request got."""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..changes import provenance as _provenance
from ..core import storage as _storage
from . import npm_manifests as _npm
from . import own_names as _own
from . import package_files as _files
from . import package_rows as _rows
from . import python_manifests as _python
from . import version_ranges as _ranges
from . import workspace_folders as _workspaces

UNLOCKED = re.compile(rf"{_npm.CONFIG}|{_python.UNLOCKED.pattern}")  # Kinds that no lockfile answers for.
above = _files.above


@dataclass
class Project:
    """What one folder's files say; `gaps` names what could not be read."""

    root: Path
    commit: str = ""  # The one whose files these are; empty for those on the disk.
    wanted: list[_rows.Wanted] = field(default_factory=list)
    locks: list[_rows.Lock] = field(default_factory=list)
    unused: list[_rows.Lock] = field(default_factory=list)  # Lockfiles beside the one that counts for a folder.
    # For `npm` and `pypi`, the versions of Node or Python that each manifest supports.
    runtimes: dict[str, dict[str, str]] = field(default_factory=lambda: {"npm": {}, "pypi": {}})
    licences: list[str] = field(default_factory=list)
    managers: dict[str, str] = field(default_factory=dict)
    names: set[tuple[str, str]] = field(default_factory=set)  # What the project calls its own packages, without those of its examples.
    called: dict[tuple[str, str], set[str]] = field(default_factory=lambda: defaultdict(set))  # For every such name, the folders whose manifests give it.
    workspaces: dict[tuple[str, str], _workspaces.Takes] = field(default_factory=dict)  # By ecosystem and folder, which folders below belong to it.
    requirements: dict[str, _python.Requirements] = field(default_factory=dict)  # Every requirements file that was read.
    takes: dict[str, list[str]] = field(default_factory=dict)  # For a requirements file, those that it takes in.
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)  # For a folder, what uv is told there about single packages.
    patched: dict[tuple[str, str], str] = field(default_factory=dict)  # Packages that the project changes after each install, and the file that says so.
    ecosystems: set[str] = field(default_factory=set)
    gaps: list[str] = field(default_factory=list)
    unread: dict[str, str] = field(default_factory=dict)  # The gaps of files that could not be read at all.
    odd: dict[str, dict[str, frozenset[str]]] = field(default_factory=dict)  # Those of files with entries that nobody could take apart, each gap with a sign of every one.
    lost: list[tuple[str, str]] = field(default_factory=list)  # By ecosystem, files that may name an index and were not read.
    hidden: list[str] = field(default_factory=list)  # Lockfiles that Git ignores, so no commit has them.
    files: _files.Files = _files.Files([], [], [])
    aside: list[str] = field(default_factory=list)  # Manifests and lockfiles that stand for other projects.
    lent: set[str] = field(default_factory=set)  # Those of examples and tests that count here only because somebody asked for all of them.
    near: str = ""  # The folder that somebody asked about, where that is only a part of this one.
    changed: set[str] = field(default_factory=set)  # For a commit, the files that Git tracks and that are different on the disk.
    parsed: dict[str, _rows.Lock] = field(default_factory=dict, repr=False)  # Every lockfile that was read, for a second reading of the same project.
    _around: dict[tuple[str, str], str] | None = field(default=None, repr=False)
    _folders: set[str] | None = field(default=None, repr=False)
    _pythons: dict[str, list[str]] | None = field(default=None, repr=False)
    _index: dict[str, dict[str, dict[str, _rows.Held]]] = field(default_factory=dict, repr=False)
    _answering: dict[tuple[str, str], _rows.Lock | None] = field(default_factory=dict, repr=False)

    def data(self, file: str, limit: int) -> bytes:
        """A file as this project has it: the one on the disk, or Git's copy where a commit has another one or a sparse checkout left it out."""
        path = self.root / file
        same = not self.commit or file in self.files.names and file not in self.changed
        if same and (_files.there(path) or not self.commit and file not in self.files.skipped):
            return _storage.read_no_follow(str(path), limit)
        data = _provenance.git_bytes(self.root, "cat-file", "blob", f"{self.commit}:./{file}") or b""
        if len(data) > limit:
            raise ValueError(f"is larger than {limit // 1024 // 1024} MB")
        return data

    @property
    def missing(self) -> list[str]:
        """The gaps about its manifests and lockfiles."""
        return [*self.unread.values(), *(text for gaps in self.odd.values() for text in gaps)]

    @property
    def held(self) -> list[_rows.Held]:
        return [row for lock in self.locks for row in lock.held]

    @property
    def folders(self) -> set[str]:
        """Every folder that holds a manifest or a lockfile, readable or not, and the project's own."""
        if self._folders is None:
            self._folders = {posixpath.dirname(file) for file in (*self.files.names, *self.hidden) if _files.manifest(file) or _files.lockfile(file)} - {
                posixpath.dirname(file) for file in self.aside} | {""}
        return self._folders

    def without_lent(self) -> Project:
        """The same project as somebody sees it who did not ask for its examples and tests."""
        def mine(rows: list[Any]) -> list[Any]:
            return [row for row in rows if row.file not in self.lent]

        return replace(self, wanted=mine(self.wanted), locks=mine(self.locks), unused=mine(self.unused), aside=[*self.aside, *sorted(self.lent)], lent=set(),
                       requirements={file: read for file, read in self.requirements.items() if file not in self.lent}, lost=[pair for pair in self.lost if pair[1] not in self.lent],
                       sources={folder: table for folder, table in self.sources.items() if posixpath.join(folder, "pyproject.toml") not in self.lent},
                       _around=None, _folders=None, _pythons=None, _index={}, _answering={})

    def around(self) -> dict[tuple[str, str], str]:
        """The names of the packages in manifests of examples, of tests and of the repositories inside this one, and where each of them stands."""
        if self._around is None:
            self._around = _own.around(self.root, [*self.aside, *sorted(self.lent)], self.files.nested)
        return self._around

    def lock_in(self, ecosystem: str, folder: str) -> _rows.Lock | None:
        """The lockfile that answers for the manifests of a folder: the nearest one that knows it."""
        key = ecosystem, folder
        if key not in self._answering:
            places = {place: at for at, place in enumerate(above(folder))}
            known = [lock for lock in self.locks if lock.ecosystem == ecosystem and lock.file not in self.requirements and self._covers(lock, folder)]
            self._answering[key] = min(known, key=lambda lock: places.get(posixpath.dirname(lock.file), len(places)), default=None)
        return self._answering[key]

    def lock_of(self, row: _rows.Wanted) -> _rows.Lock | None:
        """The lockfile that answers for a row: that of its folder, or requirements files that pin versions."""
        if UNLOCKED.fullmatch(row.kind):
            return None
        if row.file in self.requirements:
            return self._pins_of(row)
        lock = self.lock_in(row.ecosystem, posixpath.dirname(row.file))
        if lock or row.ecosystem == "npm":
            return lock
        written = [lock for lock in self.locks if lock.file in self.requirements and row.file in self.sources_of(lock.file)]
        return next((lock for lock in written if any(held.name == row.name for held in lock.held)), next(iter(written), None))

    def source_of(self, row: _rows.Wanted) -> Any:
        """What uv is told about the package of a row: beside it, or else by the nearest folder above, since a workspace shares what its root says."""
        return next((table[row.name] for place in above(posixpath.dirname(row.file)) if row.name in (table := self.sources.get(place, {}))), [])

    def _covers(self, lock: _rows.Lock, folder: str) -> bool:
        """Whether a lockfile answers for the manifest of a folder: its own, one that it names, or one that its workspace takes in."""
        place = posixpath.dirname(lock.file)
        return folder == place or folder in lock.members or self._takes_in(lock.ecosystem, place, folder)

    def _takes_in(self, ecosystem: str, place: str, folder: str) -> bool:
        """Whether a folder belongs to the workspace of one above it."""
        takes = self.workspaces.get((ecosystem, place))
        return bool(takes and (not place or folder.startswith(f"{place}/")) and takes(folder[len(place) + 1 if place else 0:]))

    def workspace_of(self, ecosystem: str, folder: str) -> str | None:
        """The folder whose workspace another one belongs to, which may be that folder itself; None where it belongs to none."""
        return folder if (ecosystem, folder) in self.workspaces else next((place for place in above(folder) if self._takes_in(ecosystem, place, folder)), None)

    def run_in(self, ecosystem: str, folder: str) -> str:
        """The folder that an install for this one runs in: that of its lockfile, or else the root of its workspace. One without a manifest belongs to the nearest above that has one."""
        folder = next(place for place in above(folder) if place in self.folders)
        lock = self.lock_in(ecosystem, folder)
        return posixpath.dirname(lock.file) if lock else next((place for place in above(folder) if self._takes_in(ecosystem, place, folder)), folder)

    def sources_of(self, file: str) -> set[str]:
        """The files that a tool wrote a requirements file from. Its header names them as seen from there or from the project's own folder."""
        folder, named = posixpath.dirname(file), self.requirements[file].sources
        beside = {file.removesuffix(".txt") + ".in"} if file.endswith(".txt") else set()
        return beside | {posixpath.normpath(posixpath.join(place, name)) for name in named for place in {folder, ""}}

    def _pins_of(self, row: _rows.Wanted) -> _rows.Lock | None:
        """The requirements file that says which version a line gets: the one written from its own, itself, or one with constraints that it takes in."""
        pins = {lock.file: lock for lock in self.locks if lock.file in self.requirements}
        written = [file for file in pins if file != row.file and row.file in self.sources_of(file)]
        waiting, seen = [*written, row.file], []
        for file in waiting:
            seen.append(file)
            waiting += [other for other in self.takes.get(file, ()) if other not in waiting]
        found = [pins[file] for file in seen if file in pins]
        return next((lock for lock in found if any(held.name == row.name for held in lock.held)), next(iter(found), None))

    def needed(self, row: _rows.Wanted) -> bool:
        """Whether any Python that the project supports takes a row in: `tomli; python_version < "3.11"` is no part of a project for 3.11 and newer.

        The manifest that says it nearest above the row counts. A `.python-version` does not: it only says what the developers use.
        """
        if not row.marker or re.search(r"\bor\b", row.marker):
            return True
        if self._pythons is None:
            stated: dict[str, list[str]] = defaultdict(list)
            for file, wanted in self.runtimes["pypi"].items():
                if posixpath.basename(file) not in _files.RUNTIMES:
                    stated[posixpath.dirname(file)].append(wanted)
            self._pythons = dict(stated)
        near = next((self._pythons[place] for place in above(posixpath.dirname(row.file)) if place in self._pythons), [])
        first = next(reversed(_ranges.newest_first("pypi", {low for wanted in near if (low := _ranges.lowest("poetry", wanted))})), "")
        if not first:
            return True
        bounds = re.findall(r"""\bpython_(full_)?version\s*(<=?)\s*["']([\d.]+)["']""", row.marker)
        return all(_ranges.allows("pypi", sign + bound, first if whole else ".".join(first.split(".")[:2])) is not False for whole, sign, bound in bounds)

    def versions(self, lock: _rows.Lock, name: str) -> dict[str, _rows.Held]:
        """What a lockfile holds of one package from a registry, by version."""
        if lock.file not in self._index:
            index: dict[str, dict[str, _rows.Held]] = defaultdict(dict)
            for held in lock.held:
                if not held.local:
                    index[held.name][held.version] = held
            self._index[lock.file] = dict(index)  # Whole at once, since several threads ask.
        return self._index[lock.file].get(name, {})

    def installed(self, row: _rows.Wanted) -> _rows.Held | None:
        """The package that the lockfile chose for a row; None where it has none or does not say."""
        lock = None if row.local else self.lock_of(row)
        if lock is None:
            return None
        versions, (alias, spec) = self.versions(lock, row.name), entry(row)
        chosen = next((version for place in above(posixpath.dirname(row.file)) if (version := lock.picks.get((place, alias)))), None)
        chosen = chosen or lock.picks.get((alias, spec))
        if chosen in versions:
            return versions[chosen]
        fitting = [version for version in _ranges.newest_first(row.ecosystem, versions) if _ranges.allows(row.grammar, row.range, version)]
        return versions[fitting[0]] if fitting else next(iter(versions.values())) if len(versions) == 1 else None


def entry(row: _rows.Wanted) -> tuple[str, str]:
    """The name and the range under which yarn's lockfile lists what a row asks for."""
    return (row.alias, f"{row.name}@{row.range}") if row.alias else (row.name, row.range)


def told(name: str, folder: str, table: dict[str, Any]) -> _rows.Wanted:
    """A package as one folder's `[tool.uv.sources]` has it, whether or not anything asks for it yet."""
    return _python.supplied(_rows.Wanted("pypi", name, "", "pypi", posixpath.join(folder, "pyproject.toml"), "dependencies"), table.get(name, []))


def pinned(row: _rows.Wanted | _rows.Question) -> str:
    """The one version that a range names, or nothing where it allows more."""
    text = row.range.strip()
    match = re.fullmatch(r"={0,3}\s*(\S+)", text) if row.ecosystem == "npm" or row.grammar == "poetry" or text.startswith("==") else None
    return match[1] if match and _ranges.parse(row.ecosystem, match[1]) else ""
