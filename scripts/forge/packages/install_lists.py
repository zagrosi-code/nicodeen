"""Which extras, groups and categories of a Python project a command has to name, since its tool passes over them otherwise."""

from __future__ import annotations

import posixpath
import shlex
from collections import defaultdict
from collections.abc import Collection, Iterator
from typing import Any

from . import installed_copies as _copies
from . import package_files as _files
from . import package_projects as _projects
from . import package_rows as _rows

EXTRAS, GROUPS = "optional-dependencies", "dependency-groups"
# How a list is named to these tools, by the start of its name in the manifest.
OPTIONS = {
    "uv": {EXTRAS: " --extra {}", GROUPS: " --group {}"},
    "poetry": {EXTRAS: " --extras {}", GROUPS: " --with {}", "group": " --with {}"},
    "pdm": {EXTRAS: " -G {}", GROUPS: " -G {}", "dev-dependencies": " -G {}"},
}
LONGEST = 4 * 1024 * 1024


def listed(row: _rows.Wanted) -> str:
    """The list that a package stands in: its table, or the extra of Poetry's that brings an optional package in."""
    return f"{EXTRAS}.{row.extra}" if row.extra else row.kind


def option(tool: str, name: str) -> str:
    """What a command has to be told about one list, such as ` --extra test` for `optional-dependencies.test`."""
    if tool == "pipenv":
        return {"": "", "packages": "", "dev-packages": " --dev"}.get(name, f" --categories {shlex.quote(name)}")
    known, _, title = name.partition(".")
    return OPTIONS.get(tool.partition(" ")[0], {}).get(known, "").format(shlex.quote(title))


def _in_use(project: _projects.Project, lock: _rows.Lock) -> list[_rows.Wanted]:
    """The entries of those lists of which the virtual environment holds every package, as far as each is for every system."""
    lists: dict[str, list[_rows.Wanted]] = defaultdict(list)
    for row in project.wanted:
        if row.ecosystem == lock.ecosystem and row.kind not in _rows.PINS and not row.marker and project.lock_of(row) is lock:
            lists[listed(row)].append(row)
    here = _copies.of_python(project.root, [lock.file])
    return [row for rows in lists.values() if all(row.name in here for row in rows) for row in rows]


def _apart(project: _projects.Project, lock: _rows.Lock) -> Iterator[set[str]]:
    """The lists that uv never installs beside each other, such as builds of one package for different graphics cards."""
    file = posixpath.join(posixpath.dirname(lock.file), "pyproject.toml")
    try:
        data: Any = _files.parsed(file, project.data(file, LONGEST).decode())
    except (OSError, ValueError):  # Whoever reads the manifests names it.
        return
    for key in ("tool", "uv", "conflicts"):
        data = data.get(key) if isinstance(data, dict) else None
    for entries in data if isinstance(data, list) else ():
        yield {f"{kind}.{entry[key]}" for entry in entries if isinstance(entry, dict) for key, kind in (("extra", EXTRAS), ("group", GROUPS)) if isinstance(entry.get(key), str)}


def for_install(project: _projects.Project, lock: _rows.Lock, tool: str, moved: Collection[_rows.Wanted]) -> tuple[str, str]:
    """The options of an install that puts what moved on the disk, with the lists in use there, and what somebody has to choose first."""
    rows = [*moved, *_in_use(project, lock)]
    names, note = {listed(row) for row in rows}, ""
    if tool == "pipenv":
        own = sorted(names - {"packages"})
        return (f" --categories {shlex.quote(' '.join(['packages', *own]))}" if set(own) - {"dev-packages"} else "".join(option(tool, name) for name in own)), note
    for apart in _apart(project, lock) if tool == "uv" else ():
        if len(both := sorted(names & apart)) > 1:
            names -= apart
            note = f"uv installs only one of {', '.join(both)} at a time: name the one in use here to the install"
    options = "".join(dict.fromkeys(option(tool, name) for name in sorted(names)))
    folder = posixpath.dirname(lock.file)
    if tool == "uv" and (any(posixpath.dirname(row.file) != folder for row in rows) or not moved and len(lock.members) > 1):
        options = " --all-packages" + options  # Without it uv installs what the project at the root of a workspace needs, and no more.
    return options, note
