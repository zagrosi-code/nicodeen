"""How each package manager moves a package: which range to edit, which command writes the lockfile, and which one installs it.

The commands were tried with npm 11, pnpm 11, yarn 1.22 and 4.9, bun 1.3, uv 0.11, Poetry 2.5, PDM 2.26 and Pipenv 2026. Writing a
lockfile runs no script of any npm package, though yarn 1 puts the packages on the disk with it. Python's tools do run code there
where a version has no wheel: they build it to learn what it needs. What the lockfile brings is checked before `install`.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from collections import defaultdict
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from . import package_projects as _projects
from . import package_rows as _rows
from . import version_ranges as _ranges


class Manager(NamedTuple):
    """`{names}` stands for the packages that move, `{exact}` for uv's way to say to which version, `{groups}` for the lists they stand in."""

    lock: str  # After a range was edited; empty where `renew` does that for the packages that it names.
    renew: str  # Moves these packages inside their ranges and nothing else; empty where the tool has no such command.
    install: str
    why: str  # Names what brings a package in.
    alone: bool = False  # Whether `why` takes one name at a time.


MANAGERS = {
    "npm": Manager("npm install --package-lock-only --ignore-scripts", "npm update {names} --package-lock-only --ignore-scripts", "npm ci",
                   "npm ls {names} --package-lock-only"),
    "pnpm": Manager("pnpm install --lockfile-only --ignore-scripts", "pnpm update -r {names} --lockfile-only --ignore-scripts --no-save",
                    "pnpm install --frozen-lockfile", "pnpm why -r {names}"),
    "yarn": Manager("yarn install --mode=update-lockfile", "yarn up -R {names} --mode=update-lockfile", "yarn install --immutable", "yarn why {names}", True),
    "yarn 1": Manager("yarn install --ignore-scripts", "", "yarn install --frozen-lockfile", "yarn why {names}", True),
    "bun": Manager("bun install --lockfile-only --ignore-scripts", "", "bun install --frozen-lockfile", "bun why {names}", True),
    "rush": Manager("rush update", "", "rush install", "rush-pnpm why -r {names}"),  # The first installs too. From Rush's documentation, not tried.
    "uv": Manager("", "uv lock {exact}", "uv sync --locked --inexact{groups}", "uv tree --invert --package {names}", True),
    "poetry": Manager("poetry lock", "poetry update {names} --lock", "poetry install{groups}", "poetry show --tree --why {names}", True),
    "poetry 1": Manager("poetry lock --no-update", "poetry update {names} --lock", "poetry install{groups}", "poetry show --tree --why {names}", True),
    "pdm": Manager("pdm lock --update-reuse", "pdm update --no-sync {names}", "pdm sync{groups}", "pdm list --tree --reverse {names}"),
    "pipenv": Manager("", "pipenv upgrade --lock-only{groups} {names}", "pipenv sync{groups}", "pipenv graph --reverse"),
}
# How an extra or a group is named to these tools, which leave it out otherwise, by the start of the list's name in the manifest.
GROUPS = {
    "uv": {"optional-dependencies": " --extra {}", "dependency-groups": " --group {}"},
    "poetry": {"optional-dependencies": " --extras {}", "dependency-groups": " --with {}", "group": " --with {}"},
    "pdm": {"optional-dependencies": " -G {}", "dependency-groups": " -G {}", "dev-dependencies": " -G {}"},
}
DECIDING = _rows.PINS - {_rows.NESTED}  # The pins that have a say about what the project itself asks for.
REPLACING = {"overrides", "override-dependencies"}  # Those that stand in for whatever range a package is asked for with.
CLAUSE = re.compile(r"(\^|~=|~>?|===|==|!=|<=|>=|<|>|=)?(\s*)v?([0-9][^\s,|]*)")


class Beyond(NamedTuple):
    """What a registry has besides the version to move to: the newer ones that a command could take in its place, and what its tags stand for."""

    newer: Collection[str]
    tags: Mapping[str, str]


NOTHING = Beyond((), {})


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


def raised(row: _rows.Wanted, version: str, newer: Collection[str] = ()) -> str:
    """A range in its own style that takes this version: `^14.0.0` as `^15.5.29`, `>=2.31,<3` as `>=3.1,<4`, `~=1.4` as `~=2.0`.

    It takes none of the `newer` ones, which would come in place of the version: then it is as wide as it can be without them.
    """
    text, grammar, own = row.range.strip(), row.grammar, []
    if row.kind == "peerDependencies":  # Whoever uses this project may still have the version of today.
        return f"{text} || ^{_ranges.line('npm', version)}"
    if "|" not in text and not (grammar == "npm" and re.search(r"\s", text)):
        moved = CLAUSE.sub(lambda match: _clause(match, version, row.ecosystem), text)
        own = [moved] if moved != text else []
    usual = [f">={version},<{_above('1', version)}", f">={version},<{_above('0.1', version)}"] if grammar == "pypi" else [f"^{version}", f"~{version}"]
    fitting = (each for each in [*own, *usual] if _ranges.allows(grammar, each, version) and not any(_ranges.allows(grammar, each, other) for other in newer))
    return next(fitting, version if grammar == "npm" else f"=={version}")


def manager(project: _projects.Project, lock: _rows.Lock | None, row: _rows.Wanted | None = None) -> tuple[str, Manager | None]:
    """The tool that writes a lockfile, or that a project without one names, and its commands."""
    if lock:
        name = f"{lock.tool} 1" if lock.old else lock.tool
    else:
        places = _projects.above(posixpath.dirname(row.file)) if row and row.ecosystem == "npm" else []
        name = next((project.managers[place] for place in places if place in project.managers), "")
    return name, MANAGERS.get(name)


def _shut(row: _rows.Wanted, version: str, beyond: Beyond, tool: str) -> bool:
    """Whether a range has to be edited for a version: it refuses it, or it would lead on to a newer one. uv is told the version, so there it may."""
    allowed = _ranges.allows(row.grammar, row.range, version)
    if allowed is None:  # A tag, which leads wherever its publisher says.
        return beyond.tags.get(row.range.strip()) != version
    return not allowed or tool != "uv" and row.kind != "peerDependencies" and any(_ranges.allows(row.grammar, row.range, other) for other in beyond.newer)


def _within(project: _projects.Project, folder: str, command: str) -> str:
    """A command for one folder of the project, whatever folder the shell stands in, and in brackets, so that the shell stays there."""
    place, here = (project.root / folder).resolve(), Path.cwd()
    if place == here:
        return command
    shown = place.relative_to(here) if place.is_relative_to(here) else place
    return f"(cd {shlex.quote(shown.as_posix())} && {command})"


def _group(tool: str, kind: str) -> str:
    """What a command has to be told about a list of packages, such as ` --extra test` for `optional-dependencies.test`."""
    if tool == "pipenv":
        return {"packages": "", "dev-packages": " --dev"}.get(kind, f" --categories {shlex.quote(kind)}" if kind else "")
    known, _, name = kind.partition(".")
    return GROUPS.get(tool.partition(" ")[0], {}).get(known, "").format(shlex.quote(name))


class _Group:
    """What moves together: the packages of one lockfile, or those that a manifest without one names."""

    def __init__(self, project: _projects.Project, lock: _rows.Lock | None, row: _rows.Wanted | None = None) -> None:
        self.project, self.lock, self.folder = project, lock, posixpath.dirname(lock.file if lock else row.file if row else "")
        self.tool, self.commands = manager(project, lock, row)
        self.edits: dict[tuple[str, ...], dict[str, str]] = {}
        self.names: dict[str, tuple[str, str]] = {}  # Those that a command moves: the version each is to have, as far as this project decides it, and its list.
        self.kinds: set[str] = set()
        self.files: set[str] = set()

    def add(self, row: _rows.Wanted, version: str, beyond: Beyond) -> None:
        """Move what one entry asks for: by a command where its range allows that, else by an edit."""
        name, forced = row.alias or row.name, row.kind in _rows.PINS
        self.kinds.add(row.kind)
        self.files.add(row.file)
        stuck = self.lock and self.commands and not self.commands.renew and row.kind != "peerDependencies"
        if stuck or _shut(row, version, beyond, self.tool):
            edit = {"file": row.catalog or row.file, "kind": f"catalog {row.listed}".strip() if row.catalog else row.kind, "name": name, "from": row.spec or row.range}
            one = tuple(edit.values())
            if one not in self.edits or row.kind != "peerDependencies":  # Many may point to one entry of a catalog, and peers ask for the least.
                newer = () if self.tool == "uv" else beyond.newer
                wide, to = raised(row, version), raised(row, version, newer)
                self.edits[one] = {**edit, "to": _rows.respelled(row, to), **({"narrower": f"{_rows.respelled(row, wide)} would take a newer version too"} if to != wide else {})}
            # An edit moves a package by itself, but not where the lockfile keeps to what an override still allows.
            if not (forced or (self.commands and not self.commands.lock) or self.lock and self.lock.whole and self.tool == "pip"):
                return
        self.names[row.name if row.ecosystem == "pypi" else name] = version, "" if forced else row.kind

    def move(self) -> dict[str, Any]:
        """The group as the commands print it."""
        commands, run, by_hand, install = self.commands, [], "", ""
        names = " ".join(map(shlex.quote, sorted(self.names)))
        exact = " ".join(f"--upgrade-package {shlex.quote(name + (f'=={version}' if version else ''))}" for name, (version, _) in sorted(self.names.items()))
        if commands and self.lock:
            run = [commands.lock] if self.edits and commands.lock else []
            if commands.renew and self.names:
                listed: dict[str, list[str]] = defaultdict(list)
                for name, (_, kind) in sorted(self.names.items()):
                    listed[_group(self.tool, kind) if "{groups}" in commands.renew else ""].append(shlex.quote(name))
                run += [commands.renew.format(names=" ".join(some), exact=exact, groups=group) for group, some in sorted(listed.items())]
            groups = "".join(dict.fromkeys(_group(self.tool, kind) for kind in sorted(self.kinds)))
            if self.tool == "uv" and (any(posixpath.dirname(file) != self.folder for file in self.files) if self.files else len(self.lock.members) > 1):
                groups = " --all-packages" + groups  # Without it uv installs what the project at the root of a workspace needs, and no more.
            install = commands.install.format(groups=groups) if run else ""
            if self.names and not commands.renew:
                by_hand = f"{self.tool} has no command that renews only {names}. Upgrade what brings it in: {'; '.join(_reasons(self.project, self.lock, sorted(self.names)))}"
        elif self.lock and self.tool == "pip":
            files = [self.lock.file] if self.lock.whole else sorted({file for each in self.files for file in _asking(self.project, each)})
            install = " ".join(["pip install", *(f"-r {shlex.quote(file)}" for file in files)]) if files else ""
            if self.lock.whole:
                by_hand = f"Write {self.lock.file} again with the tool that made it, never by hand: the command stands in its header, and {exact} goes with it"
        elif not self.lock:
            by_hand = "No lockfile could be read here. Install as this project does, then see which version it got."
        place = "" if self.tool == "pip" else self.folder
        run, install = [_within(self.project, place, command) for command in run], _within(self.project, place, install) if install else ""
        found = {"lockfile": self.lock.file if self.lock else "", "edit": list(self.edits.values()), "run": run, "by_hand": by_hand, "then_install": install}
        return {key: value for key, value in found.items() if value}


def _asking(project: _projects.Project, file: str) -> list[str]:
    """The requirements files to install for a line of one: the file itself, or those that take a list of constraints in, which by itself installs all that it names."""
    if file not in project.requirements or all(row.kind != "constraints" for row in project.wanted if row.file == file):
        return [file] if file in project.requirements else []
    return [found for other, taken in project.takes.items() if file in taken for found in _asking(project, other)]


def moves(project: _projects.Project, wanted: Mapping[tuple[str, str], str], beyond: Mapping[tuple[str, str], Beyond]) -> list[dict[str, Any]]:
    """What to edit and what to run, for each lockfile, so that these packages get to these versions and no further."""
    groups: dict[str, _Group] = {}
    rows = [row for row in project.wanted if (row.ecosystem, row.name) in wanted and not row.local]
    asked = {(row.ecosystem, row.name) for row in rows if row.kind not in _rows.PINS}
    deciding: dict[tuple[str, str], list[_rows.Wanted]] = defaultdict(list)
    for row in rows:
        if row.kind in DECIDING:
            deciding[row.ecosystem, row.name].append(row)
    for row in rows:
        name = row.ecosystem, row.name
        if row.kind == _rows.NESTED or row.kind in DECIDING and name in asked:
            continue
        lock, held, version, room = project.lock_of(row), project.installed(row), wanted[name], beyond.get(name, NOTHING)
        if row.kind not in DECIDING:
            row = next((pin for pin in deciding[name] if _decides(project, pin, lock, version)), row)
        others = {text for text in (_ranges.lowest(row.grammar, row.range), held and held.version) if text}
        if held and held.version == version or _ranges.newest_first(row.ecosystem, {version, *others})[0] != version:
            continue  # It is there already, or further.
        groups.setdefault(lock.file if lock else posixpath.dirname(row.file) + "/", _Group(project, lock, row)).add(row, version, room)
    return [found for group in groups.values() if (found := group.move()).keys() - {"lockfile", "then_install"}]


def _decides(project: _projects.Project, pin: _rows.Wanted, lock: _rows.Lock | None, version: str) -> bool:
    """Whether a pin moves in the place of what a manifest asks for: an override whose list of versions moves or that takes the version as it is, or the line of a constraints file that is the lock."""
    if not _in_force(pin, version) or project.lock_of(pin) is not lock:
        return False
    return bool(pin.catalog or _ranges.allows(pin.grammar, pin.range, version)) if pin.kind in REPLACING else _locks_itself(project, pin)


def _locks_itself(project: _projects.Project, pin: _rows.Wanted) -> bool:
    """Whether a line of a constraints file is what says the version, so that this line is the one to edit."""
    return pin.kind == "constraints" and (lock := project.lock_of(pin)) is not None and lock.file == pin.file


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
        group.names = dict.fromkeys(here, ("", ""))
        groups.append(group.move())
    return groups


def _in_force(pin: _rows.Wanted, version: str) -> bool:
    """Whether an override has a say about requests for this version: `uuid@<=13.0.1` has none about 13.0.2, nor has one for the dependencies of a single package."""
    return pin.kind != _rows.NESTED and (not pin.only or not version or _ranges.allows(pin.grammar, pin.only, version) is not False)


def pins(project: _projects.Project, ecosystem: str, name: str, version: str = "", beyond: Beyond = NOTHING) -> list[dict[str, str]]:
    """What the project forces upon a package, so that it cannot get to this version, or no further than to it, before somebody edits that. Without a version, all of it."""
    rows = [row for row in project.wanted if (row.ecosystem, row.name) == (ecosystem, name) and not row.local]
    asked = any(row.kind not in _rows.PINS for row in rows)  # Where nothing else names it, the override itself would have to move.
    return [_pin(row) for row in rows if row.kind in _rows.PINS and not row.catalog
            and (not version or (_in_force(row, version) or not asked) and not _locks_itself(project, row) and _shut(row, version, beyond, manager(project, project.lock_of(row), row)[0]))]


def nested(project: _projects.Project, ecosystem: str, name: str, version: str) -> list[dict[str, str]]:
    """The overrides that keep only the copies that some packages bring in from this version."""
    return [_pin(row) for row in project.wanted if (row.ecosystem, row.name, row.kind) == (ecosystem, name, _rows.NESTED) and not row.local
            and _ranges.allows(row.grammar, row.range, version) is False]


def _pin(row: _rows.Wanted) -> dict[str, str]:
    return {"file": row.file, "kind": row.kind, "range": row.range}


def _reasons(project: _projects.Project, lock: _rows.Lock, names: list[str]) -> list[str]:
    """The commands that say what brings packages of one lockfile in."""
    commands = manager(project, lock)[1]
    each = [] if commands is None else names if commands.alone else [" ".join(map(shlex.quote, names))]
    return [_within(project, posixpath.dirname(lock.file), commands.why.format(names=name)) for name in each] if commands else []


def why(project: _projects.Project, names: Collection[tuple[str, str]]) -> list[str]:
    """The commands that say what brings these packages in."""
    return [command for lock, here in _brought(project, names) for command in _reasons(project, lock, here)]
