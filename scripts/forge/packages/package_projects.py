"""A project's packages: which files say what it asks for, which lockfiles hold what, and which version each request got.

Everything is read from the project's own files, as they are now or as a commit has them. No package manager is asked, because some of
them run the project's code first.
"""

from __future__ import annotations

import json
import posixpath
import re
import tomllib
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..changes import provenance as _provenance
from ..core import storage as _storage
from ..core import wording as _wording
from . import npm_manifests as _npm
from . import own_names as _own
from . import package_files as _files
from . import package_locks as _locks
from . import package_rows as _rows
from . import package_yaml as _yaml
from . import python_manifests as _python
from . import version_ranges as _ranges

LARGEST = 4 * 1024 * 1024
UNLOCKED = re.compile(rf"{_npm.CONFIG}|{_python.UNLOCKED.pattern}")  # Kinds that no lockfile answers for.
above = _files.above


@dataclass
class Project:
    """What one folder's files say; `gaps` names what could not be read."""

    root: Path
    wanted: list[_rows.Wanted] = field(default_factory=list)
    locks: list[_rows.Lock] = field(default_factory=list)
    unused: list[_rows.Lock] = field(default_factory=list)  # Lockfiles beside the one that counts for a folder.
    # For `npm` and `pypi`, the versions of Node or Python that each manifest supports.
    runtimes: dict[str, dict[str, str]] = field(default_factory=lambda: {"npm": {}, "pypi": {}})
    licences: list[str] = field(default_factory=list)
    managers: dict[str, str] = field(default_factory=dict)
    names: set[tuple[str, str]] = field(default_factory=set)  # What the project publishes or calls itself.
    workspaces: dict[tuple[str, str], re.Pattern[str]] = field(default_factory=dict)  # By ecosystem and folder, which folders below belong to it.
    requirements: dict[str, _python.Requirements] = field(default_factory=dict)  # Every requirements file that was read.
    takes: dict[str, list[str]] = field(default_factory=dict)  # For a requirements file, those that it takes in.
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)  # For a folder, what uv is told there about single packages.
    patched: dict[tuple[str, str], str] = field(default_factory=dict)  # Packages that the project changes after each install, and the file that says so.
    ecosystems: set[str] = field(default_factory=set)
    gaps: list[str] = field(default_factory=list)
    unread: dict[str, str] = field(default_factory=dict)  # The gaps of files that could not be read at all.
    lost: list[tuple[str, str]] = field(default_factory=list)  # By ecosystem, files that may name an index and were not read.
    hidden: list[str] = field(default_factory=list)  # Lockfiles that Git ignores, so no commit has them.
    files: _files.Files = _files.Files([], [], [])
    aside: list[str] = field(default_factory=list)  # Manifests and lockfiles that stand for other projects.
    near: str = ""  # The folder that somebody asked about, where that is only a part of this one.
    changed: set[str] = field(default_factory=set)  # For a commit, the files that Git tracks and that are different on the disk.
    parsed: dict[str, _rows.Lock] = field(default_factory=dict, repr=False)  # Every lockfile that was read, for a second reading of the same project.
    _around: dict[tuple[str, str], str] | None = field(default=None, repr=False)
    _index: dict[str, dict[str, dict[str, _rows.Held]]] = field(default_factory=dict, repr=False)
    _answering: dict[tuple[str, str], _rows.Lock | None] = field(default_factory=dict, repr=False)

    @property
    def held(self) -> list[_rows.Held]:
        return [row for lock in self.locks for row in lock.held]

    @property
    def folders(self) -> set[str]:
        """Every folder that holds a manifest or a lockfile, readable or not, and the project's own."""
        return {posixpath.dirname(file) for file in (*self.files.names, *self.hidden) if _files.manifest(file) or _files.lockfile(file)} - {
            posixpath.dirname(file) for file in self.aside} | {""}

    def around(self) -> dict[tuple[str, str], str]:
        """The names of the packages in manifests that nobody reads for what they ask, and where each of them stands."""
        if self._around is None:
            self._around = _own.around(self.root, self.aside, self.files.nested)
        return self._around

    def lock_of(self, row: _rows.Wanted) -> _rows.Lock | None:
        """The lockfile that answers for a row: the nearest one that knows its folder, or requirements files that pin versions."""
        if UNLOCKED.fullmatch(row.kind):
            return None
        if row.file in self.requirements:
            return self._pins_of(row)
        key = row.ecosystem, posixpath.dirname(row.file)
        if key not in self._answering:
            places = above(key[1])
            known = [lock for lock in self.locks if lock.ecosystem == row.ecosystem and lock.file not in self.requirements and self._covers(lock, key[1])]
            self._answering[key] = min(known, key=lambda lock: next((at for at, place in enumerate(places) if place == posixpath.dirname(lock.file)), len(places)), default=None)
        if self._answering[key] or row.ecosystem == "npm":
            return self._answering[key]
        written = [lock for lock in self.locks if lock.file in self.requirements and row.file in self._sources_of(lock.file)]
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
        members = self.workspaces.get((ecosystem, place))
        return bool(members and (not place or folder.startswith(f"{place}/")) and members.fullmatch(folder[len(place) + 1 if place else 0:]))

    def run_in(self, ecosystem: str, folder: str) -> str:
        """The folder that an install for this one runs in: that of its lockfile, or else the root of its workspace."""
        lock = self.lock_of(_rows.Wanted(ecosystem, "", "", ecosystem, posixpath.join(folder, "package.json" if ecosystem == "npm" else "pyproject.toml"), "dependencies"))
        return posixpath.dirname(lock.file) if lock else next((place for place in above(folder) if self._takes_in(ecosystem, place, folder)), folder)

    def _sources_of(self, file: str) -> set[str]:
        """The files that a tool wrote a requirements file from. Its header names them as seen from there or from the project's own folder."""
        folder, named = posixpath.dirname(file), self.requirements[file].sources
        beside = {file.removesuffix(".txt") + ".in"} if file.endswith(".txt") else set()
        return beside | {posixpath.normpath(posixpath.join(place, name)) for name in named for place in {folder, ""}}

    def _pins_of(self, row: _rows.Wanted) -> _rows.Lock | None:
        """The requirements file that says which version a line gets: the one written from its own, itself, or one with constraints that it takes in."""
        pins = {lock.file: lock for lock in self.locks if lock.file in self.requirements}
        written = [file for file in pins if file != row.file and row.file in self._sources_of(file)]
        waiting, seen = [*written, row.file], []
        for file in waiting:
            seen.append(file)
            waiting += [other for other in self.takes.get(file, ()) if other not in waiting]
        found = [pins[file] for file in seen if file in pins]
        return next((lock for lock in found if any(held.name == row.name for held in lock.held)), next(iter(found), None))

    def needed(self, row: _rows.Wanted) -> bool:
        """Whether any Python that the project supports takes a row in: `tomli; python_version < "3.11"` is no part of a project for 3.11 and newer."""
        lowest = {low for wanted in self.runtimes["pypi"].values() if (low := _ranges.lowest("poetry", wanted))}
        first = next(reversed(_ranges.newest_first("pypi", lowest)), "")
        if not first or not row.marker or re.search(r"\bor\b", row.marker):
            return True
        bounds = re.findall(r"""\bpython_(full_)?version\s*(<=?)\s*["']([\d.]+)["']""", row.marker)
        return all(_ranges.allows("pypi", sign + bound, first if whole else ".".join(first.split(".")[:2])) is not False for whole, sign, bound in bounds)

    def installed(self, row: _rows.Wanted) -> _rows.Held | None:
        """The package that the lockfile chose for a row; None where it has none or does not say."""
        lock = None if row.local else self.lock_of(row)
        if lock is None:
            return None
        if lock.file not in self._index:
            index: dict[str, dict[str, _rows.Held]] = defaultdict(dict)
            for held in lock.held:
                if not held.local:
                    index[held.name][held.version] = held
            self._index[lock.file] = dict(index)  # Whole at once, since several threads ask.
        versions, alias = self._index[lock.file].get(row.name, {}), row.alias or row.name
        spec = f"{row.name}@{row.range}" if row.alias else row.range
        chosen = next((version for place in above(posixpath.dirname(row.file)) if (version := lock.picks.get((place, alias)))), None)
        chosen = chosen or lock.picks.get((alias, spec))
        if chosen in versions:
            return versions[chosen]
        fitting = [version for version in _ranges.newest_first(row.ecosystem, versions) if _ranges.allows(row.grammar, row.range, version)]
        return versions[fitting[0]] if fitting else next(iter(versions.values())) if len(versions) == 1 else None


def told(name: str, folder: str, table: dict[str, Any]) -> _rows.Wanted:
    """A package as one folder's `[tool.uv.sources]` has it, whether or not anything asks for it yet."""
    return _python.supplied(_rows.Wanted("pypi", name, "", "pypi", posixpath.join(folder, "pyproject.toml"), "dependencies"), table.get(name, []))


def _members(patterns: Iterable[str]) -> re.Pattern[str]:
    """One pattern for the folders that a workspace takes in: `packages/*`, `{apps,libs}/**`, and `!apps/old` for one that it leaves out."""
    def spelled(text: str) -> str:
        parts = re.split(r"(\*\*/|\*\*|\*|\?|\{[^{}]*\})", text.removeprefix("./").strip("/"))
        words = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
        return "".join(words.get(part) or ("(?:" + "|".join(map(spelled, part[1:-1].split(","))) + ")" if part.startswith("{") else re.escape(part)) for part in parts)

    listed = list(patterns)
    taken, left = ([spelled(text.lstrip("!")) for text in listed if text.startswith("!") is out] for out in (False, True))
    return re.compile((f"(?!(?:{'|'.join(left)})$)" if left else "") + f"(?:{'|'.join(taken) or '(?!)'})")


class _Reading:
    """One pass over a project's files, or over those of a commit. `now` is the project on the disk, whose lockfiles need no second reading."""

    def __init__(self, root: Path, commit: str, everything: bool, near: str, now: Project | None) -> None:
        self.found, self.commit, self.now = Project(root, near=near), commit, now
        self.changed = self.found.changed = _files.moved(root, commit) if commit else set()
        self.found.files = _files.in_commit(root, commit) if commit else _files.on_disk(root)
        self.files = set(self.found.files.names)
        self.everything, self.near = everything, near
        self.settings: list[str] = []  # Files with lists of versions, such as pnpm-workspace.yaml.
        self.constraints: set[str] = set()  # Requirements files that others take in with `-c`.

    def data(self, file: str, limit: int) -> bytes:
        if file not in self.changed:  # The commit's copy is the one on the disk.
            return _storage.read_no_follow(str(self.found.root / file), limit)
        data = _provenance.git_bytes(self.found.root, "cat-file", "blob", f"{self.commit}:./{file}") or b""
        if len(data) > limit:
            raise ValueError(f"is larger than {limit // 1024 // 1024} MB")
        return data

    def text(self, file: str) -> str:
        return _locks.decoded(self.data(file, LARGEST))

    def table(self, file: str) -> dict[str, Any]:
        """A JSON, TOML or YAML file as a map; an empty one, and a gap, where it cannot be read as one."""
        try:
            text = self.text(file)
            data = json.loads(text) if file.endswith(".json") else _yaml.load(text) if file.endswith((".yaml", ".yml")) else tomllib.loads(text)
            if isinstance(data, dict):
                return data
            why = "holds no map"
        except (OSError, ValueError, RecursionError) as exc:
            why = _reason(exc)
        self.unread(file, why)
        return {}

    def unread(self, file: str, why: str) -> None:
        self.found.unread[file] = f"{file} was not read: it {why}"
        self.found.gaps.append(self.found.unread[file])

    def counting(self) -> tuple[list[str], list[str]]:
        """The manifests and the lockfiles that count, without those of examples and test projects."""
        mine, aside = _files.counting(self.found.files.names, everything=self.everything, near=self.near)
        self.found.aside = aside
        manifests = [file for file in aside if _files.manifest(file)]
        if manifests:
            folders = sorted({file.split("/")[0] for file in manifests})
            self.found.gaps.append(f"{_wording.plural(len(manifests), 'manifest')} in folders for tests, examples or templates not read: {', '.join(folders[:4])}")
        self.settings = [file for file in mine if posixpath.basename(file) in _files.SETTINGS]
        return [file for file in mine if _files.manifest(file)], [file for file in mine if _files.lockfile(file)]

    def npm(self, files: list[str]) -> None:
        data = {file: self.table(file) for file in files}
        lists: dict[str, dict[str, dict[str, Any]]] = {}
        listed: dict[str, str] = {}
        settings: dict[str, dict[str, Any]] = {}
        for file in sorted({*files, *self.settings}):
            folder, name = posixpath.split(file)
            source = data[file] if file in data else self.table(file)
            if name == "pnpm-workspace.yaml":  # Where pnpm keeps its overrides since version 10.
                settings[file] = {key: source.get(key) for key in ("overrides", _npm.CONFIG, "patchedDependencies")}
            patterns = _npm.workspaces({"workspaces": source.get("packages")} if name == "pnpm-workspace.yaml" else source)
            if patterns:
                self.found.workspaces["npm", folder] = _members(patterns)
            if found := _npm.catalogs(source, source.get("workspaces")):
                lists.setdefault(folder, {}).update(found)
                listed[folder] = file
        for file, content in [*data.items(), *settings.items()]:
            folder = posixpath.dirname(file)
            place = next((place for place in above(folder) if place in lists), "")
            self.found.wanted += _npm.rows(file, content, lists.get(place, {}), listed.get(place, ""))
            self.found.patched |= {("npm", patched): file for patched in _npm.patches(content)}
            engines, manager, licence = content.get("engines"), content.get("packageManager"), content.get("license")
            if isinstance(engines, dict) and isinstance(engines.get("node"), str):
                self.found.runtimes["npm"][file] = engines["node"]
            if isinstance(manager, str):
                self.found.managers[folder] = manager.partition("@")[0]
            self.own("npm", content.get("name"), licence.get("type") if isinstance(licence, dict) else licence)
        self.found.patched |= {("npm", patched): file for file in self.found.files.names if (patched := _files.patched(file))}

    def own(self, ecosystem: str, name: object, licence: object) -> None:
        if isinstance(name, str) and _rows.valid(ecosystem, name):
            self.found.names.add((ecosystem, _rows.python_name(name) if ecosystem == "pypi" else name))
        if isinstance(licence, str):
            self.found.licences.append(licence)

    def python(self, files: list[str]) -> None:
        waiting = list(files)
        for file in waiting:
            folder, name = posixpath.split(file)
            if name == "pyproject.toml":
                data = self.table(file)
                self.found.wanted += _python.pyproject(file, data)
                if wanted := _python.runtime(data)[0]:
                    self.found.runtimes["pypi"][file] = wanted
                if sources := _python.uv_sources(data):
                    self.found.sources[folder] = sources
                if patterns := _python.workspace(data):
                    self.found.workspaces["pypi", folder] = _members(patterns)
                self.own("pypi", *_python.called(data))
            elif name in ("Pipfile", "hatch.toml"):
                self.found.wanted += (_python.pipfile if name == "Pipfile" else _python.hatch)(file, self.table(file))
            else:
                self.lines(file, name, folder, waiting)
        self.found.wanted = [_python.supplied(row, self.found.source_of(row)) if row.ecosystem == "pypi" else row for row in self.found.wanted]

    def lines(self, file: str, name: str, folder: str, waiting: list[str]) -> None:
        """setup.cfg, setup.py and requirements files; a requirements file adds those that it takes in."""
        try:
            text = self.text(file)
            if name in ("setup.cfg", "setup.py"):
                self.found.names |= set(_own.told(file, text))
            if name == "setup.cfg":
                self.found.wanted += _python.setup_cfg(file, text)
                return
        except (OSError, ValueError) as exc:
            self.unread(file, _reason(exc))
            self.found.lost += [("pypi", file)] * (name not in ("setup.cfg", "setup.py"))
            return
        if name == "setup.py":
            if "install_requires" in text:
                self.found.unread[file] = f"{file} names its packages in code, which was not run"
                self.found.gaps.append(self.found.unread[file])
            return
        read = _python.requirements(file, text)
        self.found.requirements[file] = read._replace(settings=[])  # Those may hold passwords, and `package_settings` reads them itself.
        if read.unread:
            self.found.unread[file] = f"{file} has {_wording.plural(read.unread, 'line')} that could not be read"
            self.found.gaps.append(self.found.unread[file])
        for include, only in read.includes:
            other = posixpath.normpath(posixpath.join(folder, include))
            if posixpath.isabs(include) or other.startswith("..") or "\\" in include or ":" in include:
                self.found.unread[file] = f"{file} takes in a file outside the project, which was not read"
                self.found.gaps.append(self.found.unread[file])
                self.found.lost.append(("pypi", file))
                continue
            self.found.takes.setdefault(file, []).append(other)
            if only:
                self.constraints.add(other)
            if other not in waiting:
                waiting.append(other)

    def requirements(self) -> None:
        """What the requirements files ask for and pin, once it is known which of them only say which versions others may take."""
        for file, read in self.found.requirements.items():
            only = file in self.constraints or posixpath.basename(file).startswith("constraints")
            rows = [row._replace(kind="constraints") for row in read.rows] if only else read.rows
            pins = [_rows.Held("pypi", row.name, version, file) for row in read.rows if (version := pinned(row))]
            pins += [_rows.Held("pypi", row.name, "", file, "", row.local, row.mark) for row in read.rows if row.local] if read.written else []
            asked = any(source in self.files for source in self.found._sources_of(file)) or read.written and any(name.endswith(".lock") for name in read.sources)
            if pins:
                self.found.locks.append(_rows.Lock(file, "pip", "pypi", pins, {}, whole=read.written or read.hashed or asked))
            if not asked:  # Else a tool wrote this one, and the other says what is asked for.
                self.found.wanted += rows

    def lockfiles(self, manifests: list[str], listed: list[str]) -> None:
        """Every lockfile, and those beside a manifest that Git ignores."""
        beside, found = defaultdict(list), set(listed)
        if not self.commit:
            for folder in sorted({posixpath.dirname(file) for file in manifests} | {""}):
                for name in _locks.LOCKFILES:
                    file = posixpath.join(folder, name)
                    if file not in self.files and _files.there(self.found.root / file):
                        self.found.hidden.append(file)
                        found.add(file)
        order = list(_locks.LOCKFILES)
        for file in sorted(found, key=lambda file: (posixpath.dirname(file), order.index(posixpath.basename(file)))):
            known = self.now.parsed.get(file) if self.now and file not in self.changed else None
            try:
                lock = known or _locks.read_lock(file, self.data(file, _locks.LARGEST))
            except (OSError, ValueError) as exc:
                self.unread(file, _reason(exc))
                continue
            self.found.parsed[file] = lock
            beside[posixpath.dirname(file), lock.ecosystem].append(lock)
        for (folder, _), locks in beside.items():
            used = next((lock for lock in locks if lock.tool == self.found.managers.get(folder)), locks[0])
            self.found.locks.append(used)
            self.found.unused += (others := [lock for lock in locks if lock is not used])
            if others:
                self.found.gaps.append(f"{used.file} counts for its folder, although {', '.join(lock.file for lock in others)} lies beside it")

    def run(self) -> Project:
        manifests, lockfiles = self.counting()
        packages = [file for file in manifests if _files.manifest(file) == "npm"]
        others = [file for file in manifests if file not in packages]
        self.found.ecosystems = {name for name, files in (("npm", packages), ("pypi", others)) if files}
        self.found.gaps += [*self.found.files.closed, *(f"{folder} is a repository of its own, so its packages were not read" for folder in self.found.files.nested)]
        self.npm(packages)
        self.python(others)
        self.requirements()
        self.lockfiles(manifests, lockfiles)
        self.found.names |= {(row.ecosystem, row.name) for row in self.found.held if row.local == "workspace"}
        self.found.wanted = [row._replace(local="workspace") if not row.local and (row.ecosystem, row.name) in self.found.names else row for row in self.found.wanted]
        for name, ecosystem in _files.RUNTIMES.items():
            if name in self.files and not self.found.runtimes[ecosystem]:
                try:
                    self.found.runtimes[ecosystem][name] = self.text(name).strip().removeprefix("v")
                except (OSError, ValueError) as exc:
                    self.unread(name, _reason(exc))
        return self.found


def _reason(exc: Exception) -> str:
    """Why a file was not read, as the end of a sentence that starts with "it"."""
    if isinstance(exc, RecursionError):
        return "nests too deep"
    if isinstance(exc, OSError):
        return f"cannot be opened ({exc.strerror or type(exc).__name__})"
    text = str(exc)
    if match := re.fullmatch(r".* is (a symbolic link or junction|not a regular file)", text):
        return f"is {match[1]}"
    return text if re.match(r"(?:is|has|holds|nests|uses|goes|indents|cannot) ", text) else f"cannot be read ({text})"


def pinned(row: _rows.Wanted | _rows.Question) -> str:
    """The one version that a range names, or nothing where it allows more."""
    text = row.range.strip()
    match = re.fullmatch(r"={0,3}\s*(\S+)", text) if row.ecosystem == "npm" or row.grammar == "poetry" or text.startswith("==") else None
    return match[1] if match and _ranges.parse(row.ecosystem, match[1]) else ""


def read(root: Path, commit: str = "", *, everything: bool = False, near: str = "", now: Project | None = None) -> Project:
    """What the files of a folder say about its packages: those on the disk, or those of a commit. With `everything`, those of examples too."""
    return _Reading(root, commit, everything, near, now).run()


def _above_it(folder: Path, found: Project) -> Iterator[Path]:
    """The folders above that may answer for this one, the nearest first: those with a lockfile or a workspace of a kind that it has no lockfile for."""
    try:
        top = (_provenance.git(folder, "rev-parse", "--show-toplevel", check=False) or "").strip()
    except ValueError:  # Without Git.
        top = ""
    bound = Path(top).resolve() if top else None
    kinds = {_files.MANIFESTS.get(posixpath.basename(file), "") for file in found.files.names} - {""}
    bare = kinds - {_locks.LOCKFILES[posixpath.basename(file)][1] for file in found.files.names if _files.lockfile(file)}
    if found.files.names and not bare:
        return
    for place in folder.parents if folder != bound else ():
        if not bound and place in (Path.home(), Path(place.anchor)):  # Without Git nothing says where a project ends, but no home folder is one.
            return
        names = [name for name in (*_locks.LOCKFILES, *_files.MANIFESTS, "pnpm-workspace.yaml") if _files.there(place / name)]
        here = {_locks.LOCKFILES.get(name, ("", _files.MANIFESTS.get(name, "npm")))[1] for name in names}
        if here & bare or names and not kinds:
            yield place
        if place == bound:
            return


def whole(folder: Path, *, everything: bool = False) -> Project:
    """The project that a folder belongs to: its own, or for a member of a workspace the whole of that, whose lockfile and settings count for it."""
    found = read(folder, everything=everything)
    for place in _above_it(folder, found):
        near = folder.relative_to(place).as_posix()
        project = read(place, everything=everything, near=near)
        rows = [row for row in project.wanted if row.file.startswith(f"{near}/")]
        taken_in = any(members.fullmatch(posixpath.relpath(near, root or ".")) for (_, root), members in project.workspaces.items() if not root or near.startswith(f"{root}/"))
        if not found.files.names or taken_in or any(project.lock_of(row) for row in rows if row.file not in project.requirements):
            return project
    return found
