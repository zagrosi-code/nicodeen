"""The packages on the disk, in `node_modules` and in virtual environments, which can lag behind what the lockfile says."""

from __future__ import annotations

import json
import posixpath
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ..core import storage as _storage
from . import package_projects as _projects
from . import package_rows as _rows
from . import version_ranges as _ranges

ENVIRONMENTS = (".venv", "venv")
SHARED = ("node_modules/.pnpm/node_modules", "node_modules/.bun/node_modules")  # Where pnpm and Bun link what came along with other packages.


def of_npm(root: Path, file: str, name: str, *, along: bool = False) -> dict[str, Any]:
    """The package.json of the copy that code beside a file gets, `along` one that other packages brought in; empty without one."""
    root = root.resolve()
    for folder in _projects.above(posixpath.dirname(file)):
        for modules in ("node_modules", *(SHARED if along else ())):
            try:
                place = (root / folder / modules / name / "package.json").resolve(strict=True)  # pnpm links to its store, which stands in the project too.
                data = json.loads(_storage.read_no_follow(str(place), 1024 * 1024)) if place.is_relative_to(root) else None
            except (OSError, ValueError, RecursionError):
                continue
            if isinstance(data, dict) and isinstance(data.get("version"), str):
                return data
    return {}


def of_python(root: Path, files: Iterable[str]) -> dict[str, list[tuple[str, Path]]]:
    """What the virtual environments beside these files or above them hold: by name, the version of each copy and the folder with its records."""
    found = defaultdict(list)
    for folder in dict.fromkeys(folder for file in files for folder in _projects.above(posixpath.dirname(file))):
        for environment in ENVIRONMENTS:
            for inside in ("[Ll]ib*/site-packages", "[Ll]ib*/*/site-packages"):  # Windows, then the others.
                for place in sorted((root / folder / environment).glob(f"{inside}/*.dist-info")):
                    title, _, version = place.name.removesuffix(".dist-info").partition("-")
                    found[_rows.python_name(title)].append((version, place))
    return dict(found)


def behind(project: _projects.Project, moved: Iterable[tuple[str, str]]) -> tuple[list[str], bool]:
    """Which of these packages the disk still holds in another version than the lockfile, and whether it holds any of them at all."""
    found: list[tuple[str, str, set[str], set[str]]] = []
    environments = {lock.file: of_python(project.root, [lock.file]) for lock in project.locks if lock.ecosystem == "pypi"}
    for ecosystem, name in sorted(moved):
        rows = [row for row in project.wanted if ecosystem == "npm" and (row.ecosystem, row.name) == (ecosystem, name)]
        chosen = [(row, held) for row in rows if (held := project.installed(row))]
        found += [(ecosystem, name, {of_npm(project.root, row.file, row.alias or name).get("version", "")}, {held.version}) for row, held in chosen]
        for lock in project.locks if not chosen else ():  # One that came along, or Python's, whose lockfiles may hold one version for each Python.
            locked = {held.version for held in lock.held if (held.ecosystem, held.name) == (ecosystem, name) and not held.local}
            here = {version for version, _ in environments[lock.file].get(name, ())} if ecosystem == "pypi" and locked else {of_npm(project.root, lock.file, name, along=True).get("version", "")}
            found += [(ecosystem, name, here, locked)] if locked else []
    old = {}
    for ecosystem, name, here, locked in found:
        if (here := here - {""}) and not any(_ranges.allows(ecosystem, ("==" if ecosystem == "pypi" else "") + version, copy) is not False for version in locked for copy in here):
            old[f"{name} {' and '.join(sorted(here))} instead of {' or '.join(sorted(locked))}"] = None
    return list(old), any(here - {""} for _, _, here, _ in found)
