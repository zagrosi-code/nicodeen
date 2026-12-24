"""How each package manager moves a package: which range to edit, which command writes the lockfile, and which one installs it.

The commands were tried with npm 11, pnpm 11, yarn 1.22 and 4.9, bun 1.3, uv 0.11, Poetry 2.5, PDM 2.26 and Pipenv 2026. Those that
write a lockfile run no script of any package; what the lockfile brings is checked before `install` puts it on the disk.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from collections.abc import Collection, Iterator, Mapping
from typing import Any, NamedTuple

from . import package_projects as _projects
from . import package_rows as _rows
from . import version_ranges as _ranges


class Manager(NamedTuple):
    """`{names}` stands for the packages that move, `{exact}` for uv's way to say to which version."""

    lock: str  # After a range was edited.
    renew: str  # Moves these packages inside their ranges and nothing else; empty where the tool has no such command.
    install: str
    why: str  # Names what brings a package in.


MANAGERS = {
    "npm": Manager("npm install --package-lock-only --ignore-scripts", "npm update {names} --package-lock-only --ignore-scripts", "npm ci",
                   "npm ls {names} --package-lock-only"),
    "pnpm": Manager("pnpm install --lockfile-only --ignore-scripts", "pnpm update -r {names} --lockfile-only --ignore-scripts --no-save",
                    "pnpm install --frozen-lockfile", "pnpm why -r {names}"),
    "yarn": Manager("yarn install --mode=update-lockfile", "yarn up -R {names} --mode=update-lockfile", "yarn install --immutable", "yarn why {names}"),
    "yarn 1": Manager("yarn install --ignore-scripts", "", "yarn install --frozen-lockfile", "yarn why {names}"),
    "bun": Manager("bun install --lockfile-only --ignore-scripts", "", "bun install --frozen-lockfile", "bun why {names}"),
    "uv": Manager("uv lock {exact}", "uv lock {exact}", "uv sync --locked", "uv tree --invert --package {names}"),
    "poetry": Manager("poetry lock", "poetry update {names} --lock", "poetry install", "poetry show --tree --why {names}"),
    "poetry 1": Manager("poetry lock --no-update", "poetry update {names} --lock", "poetry install", "poetry show --tree --why {names}"),
    "pdm": Manager("pdm lock --update-reuse", "pdm update --no-sync {names}", "pdm sync", "pdm list --tree --reverse {names}"),
    "pipenv": Manager("pipenv lock", "", "pipenv sync", "pipenv graph --reverse"),
}
PINS = {"overrides", "constraint-dependencies", "override-dependencies"}  # What a project forces upon packages, whoever asks for them.
CLAUSE = re.compile(r"(\^|~=|~>?|===|==|!=|<=|>=|<|>|=)?(\s*)v?([0-9][^\s,|]*)")


def _cut(version: str, parts: int) -> str:
    """The first numbers of a version: `15.5` of 15.5.29."""
    return ".".join(re.split(r"[.+-]", version)[:parts])


def _above(bound: str, version: str) -> str:
    """The upper end `3.0` moved over a version, in as many parts as it had: `4.0` for 3.1.4."""
    parts = bound.split(".")
    while len(parts) > 1 and not parts[-1].strip("0"):
        parts.pop()
    numbers = [int(part) for part in (_cut(version, len(parts))).split(".") if part.isdigit()]
    numbers += [0] * (len(parts) - len(numbers))
    return ".".join(map(str, [*numbers[:-1], numbers[-1] + 1] + [0] * (bound.count(".") + 1 - len(numbers))))


def _clause(match: re.Match[str], version: str, ecosystem: str) -> str:
    """One comparison of a range, moved so that it takes the version."""
    sign, space, bound = match[1] or "", match[2], match[3]
    star = re.search(r"(?:\.[xX*])+$", bound)
    parts = (bound[: star.start()] if star else bound).count(".") + 1
    if sign == "!=" or sign in ("<", "<=") and _ranges.allows(ecosystem, f"{sign}{bound}", version):
        return match[0]
    if sign == "<":
        return f"<{space}{_above(bound, version)}"
    if sign == ">":
        sign = ">="
    exact = sign in ("=", "==", "===", "<=") or not sign and ecosystem != "npm" or ecosystem == "npm" and sign in ("^", "~", ">=")
    return f"{sign}{space}{_cut(version, parts)}{star[0]}" if star else f"{sign}{space}{version if exact or parts > 2 else _cut(version, parts)}"


def raised(row: _rows.Wanted, version: str, newest: str = "") -> str:
    """A range in its own style that takes this version: `^14.0.0` as `^15.5.29`, `>=2.31,<3` as `>=3.1,<4`, `~=1.4` as `~=2.0`.

    With `newest`, a version of a later line, it takes no version of that line.
    """
    text, ecosystem = row.range.strip(), row.ecosystem
    if row.kind == "peerDependencies":  # Whoever uses this project may still have the version of today.
        return f"{text} || ^{_ranges.line('npm', version)}"
    if "|" not in text and not (ecosystem == "npm" and re.search(r"\s", text)):
        moved = CLAUSE.sub(lambda match: _clause(match, version, ecosystem), text)
        if moved != text and _ranges.allows(row.grammar, moved, version) and not (newest and _ranges.allows(row.grammar, moved, newest)):
            return moved
    return f">={version},<{_above('1', version)}" if row.grammar == "pypi" else f"^{version}"


def manager(project: _projects.Project, lock: _rows.Lock | None, row: _rows.Wanted | None = None) -> tuple[str, Manager | None]:
    """The tool that writes a lockfile, or that a project without one names, and its commands."""
    if lock:
        name = f"{lock.tool} 1" if lock.old else lock.tool
    else:
        places = _projects.above(posixpath.dirname(row.file)) if row and row.ecosystem == "npm" else []
        name = next((project.managers[place] for place in places if place in project.managers), "")
    return name, MANAGERS.get(name)


def _within(folder: str, command: str) -> str:
    return f"cd {shlex.quote(folder)} && {command}" if folder else command


class _Group:
    """What moves together: the packages of one lockfile, or those that a manifest without one names."""

    def __init__(self, project: _projects.Project, lock: _rows.Lock | None, row: _rows.Wanted | None = None) -> None:
        self.lock, self.folder = lock, posixpath.dirname(lock.file if lock else row.file if row else "")
        self.tool, self.commands = manager(project, lock, row)
        self.edits: list[dict[str, str]] = []
        self.names: dict[str, str] = {}  # Those that a command moves, with the version each is to have, as far as this project decides it.
        self.compiled = False  # Whether a tool wrote the requirements file from another one.

    def add(self, row: _rows.Wanted, version: str, newest: str) -> None:
        """Move what one entry asks for: by a command where its range allows that, else by an edit."""
        name = row.alias or row.name
        later = newest if newest and _ranges.line(row.ecosystem, newest) != _ranges.line(row.ecosystem, version) else ""
        too_far = later and self.tool != "uv" and row.kind != "peerDependencies" and _ranges.allows(row.grammar, row.range, later)
        stuck = self.lock and self.commands and not self.commands.renew and row.kind != "peerDependencies"
        self.compiled = self.compiled or row.file.endswith(".in")
        if _ranges.allows(row.grammar, row.range, version) is False or too_far or stuck:
            edit = {"file": row.catalog or row.file, "kind": "catalog" if row.catalog else row.kind, "name": name, "from": row.range, "to": raised(row, version, later)}
            self.edits += [edit] if edit not in self.edits else []
            if self.tool != "uv" and not self.compiled:
                return
        self.names[row.name if self.tool == "uv" else name] = version

    def move(self) -> dict[str, Any]:
        """The group as the commands print it."""
        names, commands, run, by_hand, install = " ".join(map(shlex.quote, sorted(self.names))), self.commands, [], "", ""
        exact = " ".join(f"--upgrade-package {shlex.quote(name + (f'=={version}' if version else ''))}" for name, version in sorted(self.names.items()))
        if commands and self.lock:
            wanted = [commands.lock] * bool(self.edits) + [commands.renew] * bool(self.names and commands.renew)
            run = [_within(self.folder, command.format(names=names, exact=exact)) for command in dict.fromkeys(wanted)]
            install = _within(self.folder, commands.install) if run else ""
            if self.names and not commands.renew:
                by_hand = f"{self.tool} has no command that renews only {names}. Upgrade what brings it in: {_within(self.folder, commands.why.format(names=names))}"
        elif self.lock and self.tool == "pip":
            install = f"pip install -r {shlex.quote(self.lock.file)}"
            if self.compiled:
                by_hand = f"Write {self.lock.file} again with the command in its header, and add {exact}"
        elif not self.lock:
            by_hand = "No lockfile could be read here. Install as this project does, then see which version it got."
        found = {"lockfile": self.lock.file if self.lock else "", "edit": self.edits, "run": run, "by_hand": by_hand, "then_install": install}
        return {key: value for key, value in found.items() if value}


def moves(project: _projects.Project, wanted: Mapping[tuple[str, str], str], newest: Mapping[tuple[str, str], str] | None = None) -> list[dict[str, Any]]:
    """What to edit and what to run, for each lockfile, so that these packages get to these versions.

    `newest` holds the newest version of each: an open range such as `>=2` would lead there at once, so it is narrowed on the way.
    """
    groups: dict[str, _Group] = {}
    rows = [row for row in project.wanted if (row.ecosystem, row.name) in wanted and not row.local and row.kind not in PINS]
    for row in rows:
        name, lock, held = (row.ecosystem, row.name), project.lock_of(row), project.installed(row)
        version = wanted[name]
        if held and _ranges.newest_first(row.ecosystem, {held.version, version})[0] == held.version:
            continue  # It is there already, or further.
        groups.setdefault(lock.file if lock else posixpath.dirname(row.file) + "/", _Group(project, lock, row)).add(row, version, (newest or {}).get(name, ""))
    return [found for group in groups.values() if (found := group.move()).keys() - {"lockfile", "then_install"}]


def _brought(project: _projects.Project, names: Collection[tuple[str, str]]) -> Iterator[tuple[_rows.Lock, list[str]]]:
    """The lockfiles that hold some of these packages, with those that each holds."""
    for lock in project.locks:
        if here := sorted({held.name for held in lock.held if (held.ecosystem, held.name) in names and not held.local}):
            yield lock, here


def renewals(project: _projects.Project, names: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
    """The commands that renew packages which others brought in, as far as the ranges of those others allow."""
    groups = []
    for lock, here in _brought(project, names):
        group = _Group(project, lock)
        group.names = dict.fromkeys(here, "")
        groups.append(group.move())
    return groups


def pins(project: _projects.Project, ecosystem: str, name: str, version: str) -> list[dict[str, str]]:
    """What the project forces upon a package that keeps it from this version."""
    return [{"file": row.file, "kind": row.kind, "range": row.range} for row in project.wanted
            if (row.ecosystem, row.name) == (ecosystem, name) and row.kind in PINS and _ranges.allows(row.grammar, row.range, version) is False]


def why(project: _projects.Project, names: Collection[tuple[str, str]]) -> list[str]:
    """The commands that say what brings these packages in."""
    return [_within(posixpath.dirname(lock.file), commands.why.format(names=" ".join(map(shlex.quote, here)))) for lock, here in _brought(project, names) if (commands := manager(project, lock)[1])]
