"""A project's packages: which files say what it asks for, which lockfiles hold what, and which version each request got.

Everything is read from the project's own files, as they are now or as a commit has them. No package manager is asked, because some of
them run the project's code first.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..changes import provenance as _provenance
from ..core import storage as _storage
from ..core import wording as _wording
from ..plan import evidence as _evidence
from . import npm_manifests as _npm
from . import package_locks as _locks
from . import package_rows as _rows
from . import package_yaml as _yaml
from . import python_manifests as _python
from . import version_ranges as _ranges

LARGEST = 4 * 1024 * 1024
REQUIREMENTS = re.compile(r"(?:.*[-_.])?(?:requirements|constraints)(?:[-_.].*)?\.(?:txt|in)")
# Projects that stand in for others: what they ask for is no part of this one.
STAND_INS = {"test", "tests", "__tests__", "spec", "testdata", "fixtures", "__fixtures__", "example", "examples", "sample", "samples",
             "template", "templates", "vendor", "third_party"}
RUNTIME_FILES = {".nvmrc": "npm", ".node-version": "npm", ".python-version": "pypi"}


@dataclass
class Project:
    """What one folder's files say; `gaps` names what could not be read."""

    root: Path
    wanted: list[_rows.Wanted] = field(default_factory=list)
    locks: list[_rows.Lock] = field(default_factory=list)
    # For `npm` and `pypi`, the versions of Node or Python that each manifest supports.
    runtimes: dict[str, dict[str, str]] = field(default_factory=lambda: {"npm": {}, "pypi": {}})
    licences: list[str] = field(default_factory=list)
    managers: dict[str, str] = field(default_factory=dict)
    names: set[tuple[str, str]] = field(default_factory=set)  # What the project publishes or calls itself.
    requirements: list[str] = field(default_factory=list)  # Every requirements file, for the index settings in them.
    addresses: int = 0  # Requirements given as an address or a path, without a name.
    ecosystems: set[str] = field(default_factory=set)
    gaps: list[str] = field(default_factory=list)
    unread: dict[str, str] = field(default_factory=dict)  # The gaps of files that could not be read at all.
    hidden: list[str] = field(default_factory=list)  # Lockfiles that Git ignores, so no commit has them.
    _index: dict[str, dict[str, dict[str, _rows.Held]]] = field(default_factory=dict, repr=False)

    @property
    def held(self) -> list[_rows.Held]:
        return [row for lock in self.locks for row in lock.held]

    def lock_of(self, row: _rows.Wanted) -> _rows.Lock | None:
        """The lockfile that answers for a row: the nearest one above its file, or the pins beside it."""
        folder = posixpath.dirname(row.file)
        if row.kind == "requirements":
            return next((lock for lock in self.locks if lock.file in (row.file, row.file.removesuffix(".in") + ".txt")), None)
        for place in above(folder):
            here = [lock for lock in self.locks if posixpath.dirname(lock.file) == place and lock.ecosystem == row.ecosystem and lock.tool != "pip"]
            if here:
                return next((lock for lock in here if lock.tool == self.managers.get(place)), here[0])
        return next((lock for lock in self.locks if lock.tool == "pip" and posixpath.dirname(lock.file) == folder and lock.ecosystem == row.ecosystem), None)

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


def above(folder: str) -> list[str]:
    """A folder and every one above it, up to the project's own, which is the empty name."""
    places = [folder]
    while folder:
        folder = posixpath.dirname(folder)
        places.append(folder)
    return places


def _is_manifest(name: str) -> bool:
    return name in ("package.json", "pyproject.toml", "setup.cfg", "setup.py", "Pipfile") or REQUIREMENTS.fullmatch(name) is not None


class _Reading:
    """One pass over a project's files, or over those of a commit."""

    def __init__(self, root: Path, commit: str = "") -> None:
        self.found, self.commit = Project(root), commit
        self.changed: set[str] = set()
        if commit:
            self.files = [file for file in self.git("ls-tree", "-r", "--name-only", "-z", commit) if not _evidence.evidence_path_ignored(Path(file))]
            self.changed = set(self.git("diff", "--name-only", "--no-renames", "--relative", "-z", commit, "--"))
        else:
            self.files = [path.as_posix() for path in _evidence.evidence_files(root)]

    def git(self, *args: str) -> list[str]:
        return [os.fsdecode(name) for name in (_provenance.git_bytes(self.found.root, *args) or b"").split(b"\0") if name]

    def data(self, file: str, limit: int) -> bytes:
        if file not in self.changed:  # The commit's copy is the one on the disk.
            return _storage.read_no_follow(str(self.found.root / file), limit)
        data = _provenance.git_bytes(self.found.root, "cat-file", "blob", f"{self.commit}:./{file}") or b""
        if len(data) > limit:
            raise ValueError(f"is larger than {limit // 1024 // 1024} MB")
        return data

    def text(self, file: str) -> str:
        return self.data(file, LARGEST).decode("utf-8-sig")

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

    def manifests(self) -> list[str]:
        """The manifests that count, without those of examples and test projects."""
        named = [file for file in self.files if _is_manifest(posixpath.basename(file))]
        aside = [file for file in named if STAND_INS & {part.lower() for part in file.split("/")[:-1]}]
        if aside:
            folders = sorted({file.split("/")[0] for file in aside})
            self.found.gaps.append(f"{_wording.plural(len(aside), 'manifest')} in folders for tests, examples or templates not read: {', '.join(folders[:4])}")
        return [file for file in named if file not in aside]

    def npm(self, files: list[str]) -> None:
        data = {file: self.table(file) for file in files}
        lists: dict[str, dict[str, dict[str, Any]]] = {}
        listed: dict[str, str] = {}
        for file in self.files:
            folder, name = posixpath.split(file)
            if name in ("pnpm-workspace.yaml", ".yarnrc.yml") or file in data:
                source = data[file] if file in data else self.table(file)
                if found := _npm.catalogs(source, source.get("workspaces")):
                    lists.setdefault(folder, {}).update(found)
                    listed[folder] = file
        for file, content in data.items():
            folder = posixpath.dirname(file)
            place = next((place for place in above(folder) if place in lists), "")
            self.found.wanted += _npm.rows(file, content, lists.get(place, {}), listed.get(place, ""))
            engines, manager, licence = content.get("engines"), content.get("packageManager"), content.get("license")
            if isinstance(engines, dict) and isinstance(engines.get("node"), str):
                self.found.runtimes["npm"][file] = engines["node"]
            if isinstance(manager, str):
                self.found.managers[folder] = manager.partition("@")[0]
            self.own("npm", content.get("name"), licence)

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
                project = data.get("project")
                project = project if isinstance(project, dict) else {}
                if wanted := _python.runtime(data)[0]:
                    self.found.runtimes["pypi"][file] = wanted
                self.own("pypi", project.get("name"), project.get("license"))
            elif name == "Pipfile":
                self.found.wanted += _python.pipfile(file, self.table(file))
            else:
                self.lines(file, name, folder, waiting)

    def lines(self, file: str, name: str, folder: str, waiting: list[str]) -> None:
        """setup.cfg, setup.py and requirements files; a requirements file adds those that it takes in."""
        try:
            text = self.text(file)
            if name == "setup.cfg":
                self.found.wanted += _python.setup_cfg(file, text)
                return
        except (OSError, ValueError) as exc:
            self.unread(file, _reason(exc))
            return
        if name == "setup.py":
            if "install_requires" in text:
                self.found.gaps.append(f"{file} names its packages in code, which was not run")
            return
        read = _python.requirements(file, text)
        self.found.requirements.append(file)
        self.found.addresses += read.addresses
        for include in read.includes:
            other = posixpath.normpath(posixpath.join(folder, include))
            if posixpath.isabs(include) or other.startswith("..") or "\\" in include or ":" in include:
                self.found.gaps.append(f"{file} takes in a file outside the project, which was not read")
            elif other not in waiting:
                waiting.append(other)
        pins = [_rows.Held("pypi", row.name, version, file) for row in read.rows if (version := pinned(row))]
        if pins:
            self.found.locks.append(_rows.Lock(file, "pip", "pypi", pins, {}))
        if file.removesuffix(".txt") + ".in" not in self.files:  # Else pip-compile wrote this one, and the other says what is asked for.
            self.found.wanted += read.rows

    def lockfiles(self, manifests: list[str]) -> None:
        """Every lockfile beside a manifest, those that Git ignores included."""
        beside, listed = defaultdict(list), set(self.files)
        for folder in sorted({posixpath.dirname(file) for file in manifests} | {""}):
            for name in _locks.LOCKFILES:
                file = posixpath.join(folder, name)
                if file not in listed:
                    if self.commit or not (self.found.root / file).is_file():
                        continue
                    self.found.hidden.append(file)
                try:
                    lock = _locks.read_lock(file, self.data(file, _locks.LARGEST))
                except (OSError, ValueError) as exc:
                    self.unread(file, _reason(exc))
                    continue
                self.found.locks.append(lock)
                beside[folder, lock.ecosystem].append(lock)
        for (folder, _), locks in beside.items():
            if len(locks) > 1:
                used = next((lock for lock in locks if lock.tool == self.found.managers.get(folder)), locks[0])
                others = ", ".join(lock.file for lock in locks if lock is not used)
                self.found.gaps.append(f"{used.file} counts for its folder, although {others} lies beside it")

    def run(self) -> Project:
        manifests = self.manifests()
        packages = [file for file in manifests if file.endswith("package.json")]
        others = [file for file in manifests if file not in packages]
        self.found.ecosystems = {name for name, files in (("npm", packages), ("pypi", others)) if files}
        self.npm(packages)
        self.python(others)
        self.lockfiles(manifests)
        self.found.names |= {(row.ecosystem, row.name) for row in self.found.held if row.local == "workspace"}
        self.found.wanted = [row._replace(local="workspace") if not row.local and (row.ecosystem, row.name) in self.found.names else row for row in self.found.wanted]
        for name, ecosystem in RUNTIME_FILES.items():
            if name in self.files and not self.found.runtimes[ecosystem]:
                self.found.runtimes[ecosystem][name] = self.text(name).strip().removeprefix("v")
        return self.found


def _reason(exc: Exception) -> str:
    """Why a file was not read, as the end of a sentence that starts with "it"."""
    if isinstance(exc, RecursionError):
        return "nests too deep"
    if isinstance(exc, OSError):
        return f"cannot be opened ({exc.strerror or type(exc).__name__})"
    text = str(exc)
    return text if re.match(r"(?:is|has|holds|nests|uses|goes|indents|cannot) ", text) else f"cannot be read ({text})"


def pinned(row: _rows.Wanted | _rows.Question) -> str:
    """The one version that a range names, or nothing where it allows more."""
    text = row.range.strip()
    match = re.fullmatch(r"={0,3}\s*(\S+)", text) if row.ecosystem == "npm" or row.grammar == "poetry" or text.startswith("==") else None
    return match[1] if match and _ranges.parse(row.ecosystem, match[1]) else ""


def read(root: Path, commit: str = "") -> Project:
    """What the files of a folder say about its packages: those on the disk, or those of a commit."""
    return _Reading(root, commit).run()
