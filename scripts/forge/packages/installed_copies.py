"""The packages on the disk, in `node_modules` and in virtual environments, which can lag behind what the lockfile says."""

from __future__ import annotations

import json
import posixpath
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from ..core import storage as _storage
from . import package_projects as _projects
from . import package_rows as _rows
from . import version_ranges as _ranges

Name = tuple[str, str]  # Ecosystem and name.
Copies = tuple[str, str, set[str], set[str]]  # The folder, the name, the versions on the disk, and those that the lockfiles there allow.
ENVIRONMENTS = (".venv", "venv")
SHARED = ("node_modules/.pnpm/node_modules", "node_modules/.bun/node_modules")  # Where pnpm and Bun link what came along with other packages.


def of_npm(root: Path, file: str, name: str, *, along: bool = False, top: str = "") -> dict[str, Any]:
    """The package.json of the copy that code beside a file gets, `along` one that other packages brought in; empty where none lies there or above it, up to the folder `top`."""
    root = root.resolve()
    for folder in _projects.above(posixpath.dirname(file)):
        if top and folder != top and not folder.startswith(f"{top}/"):
            break
        for modules in ("node_modules", *(SHARED if along else ())):
            try:
                place = (root / folder / modules / name / "package.json").resolve(strict=True)  # pnpm links to its store, which stands in the project too.
                data = json.loads(_storage.read_no_follow(str(place), 1024 * 1024)) if place.is_relative_to(root) else None
            except (OSError, ValueError, RuntimeError):  # Up to Python 3.12 a link to itself raises the last one.
                continue
            if isinstance(data, dict) and isinstance(data.get("version"), str):
                return data
    return {}


def _environments(root: Path, folder: str) -> Iterator[tuple[str, str, Path]]:
    """What the virtual environments right inside a folder hold: name, version and the folder with the records of each package."""
    for environment in ENVIRONMENTS:
        for inside in ("[Ll]ib*/site-packages", "[Ll]ib*/*/site-packages"):  # Windows, then the others.
            for place in sorted((root / folder / environment).glob(f"{inside}/*.dist-info")):
                title, _, version = place.name.removesuffix(".dist-info").partition("-")
                yield _rows.python_name(title), version, place


def of_python(root: Path, files: Iterable[str]) -> dict[str, list[tuple[str, Path]]]:
    """What the virtual environments beside these files or above them hold: by name, the version of each copy and the folder with its records."""
    found = defaultdict(list)
    for folder in dict.fromkeys(folder for file in files for folder in _projects.above(posixpath.dirname(file))):
        for name, version, place in _environments(root, folder):
            found[name].append((version, place))
    return dict(found)


def _versions(lock: _rows.Lock) -> dict[Name, set[str]]:
    """The versions of each package that a lockfile holds from a registry."""
    found = defaultdict(set)
    for held in lock.held:
        if not held.local:
            found[held.ecosystem, held.name].add(held.version)
    return found


def moved(project: _projects.Project, before: _projects.Project | None) -> dict[str, set[Name]]:
    """For each lockfile that counts, the packages that it holds in other versions than before, or gives to a manifest in another one; without a before, all of them."""
    old = {lock.file: _versions(lock) for lock in before.locks} if before else {}
    found = {lock.file: {name for name, versions in _versions(lock).items() if versions != old.get(lock.file, {}).get(name)} for lock in project.locks}
    chosen = before.chosen() if before else {}
    for key, now in project.chosen().items() if before else ():
        for held in now.values() if chosen.get(key, now).keys() != now.keys() else ():
            found[held.file].add((held.ecosystem, held.name))
    return found


def _npm_copies(project: _projects.Project, lock: _rows.Lock, names: Iterable[Name]) -> Iterator[Copies]:
    """For each package of one lockfile, where it lies, the versions there and those that it may have. No copy above the lockfile counts, since that one is another project's."""
    top, held = "" if lock.tool == "rush" else posixpath.dirname(lock.file), _versions(lock)
    asked = defaultdict(list)
    for row in project.wanted:
        if row.ecosystem == "npm" and row.kind != "peerDependencies" and row.kind not in _rows.PINS and project.lock_of(row) is lock:  # Those two only say what others may have.
            asked[row.name].append(row)
    for _, name in sorted(names):
        chosen = [(row, found) for row in asked[name] if (found := project.installed(row))]
        for row, found in chosen:
            yield posixpath.dirname(row.file), name, {of_npm(project.root, row.file, row.alias or name, top=top).get("version", "")} - {""}, {found.version}
        if not chosen:  # It came along with others.
            yield posixpath.dirname(lock.file), name, {of_npm(project.root, lock.file, name, along=True, top=top).get("version", "")} - {""}, held["npm", name]


def _python_copies(project: _projects.Project, names: Mapping[str, Collection[Name]]) -> Iterator[Copies]:
    """The same for Python, where lockfiles that share an environment may each hold a version of their own: a copy that suits one of those that moved is no old one."""
    shared: dict[str, list[_rows.Lock]] = defaultdict(list)
    copies: dict[str, dict[str, set[str]]] = {}
    for lock in project.locks:
        for folder in _projects.above(posixpath.dirname(lock.file)) if lock.ecosystem == "pypi" else ():
            if folder not in copies:
                copies[folder] = defaultdict(set)
                for name, version, _ in _environments(project.root, folder):
                    copies[folder][name].add(version)
            if copies[folder]:
                shared[folder].append(lock)
                break
    for folder, locks in shared.items():
        for name in sorted({name for lock in locks for name in names.get(lock.file, ())}):
            yield folder, name[1], copies[folder].get(name[1], set()), set().union(*(_versions(lock).get(name, set()) for lock in locks if name in names.get(lock.file, ())))


def behind(project: _projects.Project, names: Mapping[str, Collection[Name]]) -> tuple[list[str], bool]:
    """Which packages the disk still holds in another version than their lockfiles, of those that `moved` lists for each, and whether it holds any of them at all."""
    old, seen = {}, False
    found = [("npm", *row) for lock in project.locks if lock.ecosystem == "npm" for row in _npm_copies(project, lock, names.get(lock.file, ()))]
    for ecosystem, folder, name, here, locked in [*found, *(("pypi", *row) for row in _python_copies(project, names))]:
        seen = seen or bool(here)
        if here and not any(_ranges.allows(ecosystem, ("==" if ecosystem == "pypi" else "") + version, copy) is not False for version in locked for copy in here):
            old[f"{name} {' and '.join(sorted(here))} instead of {' or '.join(sorted(locked))}" + (f" in {folder}" if folder else "")] = None
    return list(old), seen
