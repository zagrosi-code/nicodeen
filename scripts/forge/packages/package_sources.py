"""Who supplies a package name: a public registry, which may be asked about it, or a private one, whose names stay here.

Asking a registry tells it the name. A nearer setting overrules a farther one, and among settings that are equally near the private
one wins. A settings file that cannot be read could say anything, so names that hang on it count as private. A lockfile proves who
supplied a package so far.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import NamedTuple

from . import package_names as _names
from . import package_projects as _projects
from . import package_rows as _rows
from . import package_settings as _settings
from .package_settings import DEFAULT, EXTRA, LOST, NAMED, UNREAD, Setting

# Open to everyone, so a name that comes from here is no secret; but it is not PyPI, so PyPI cannot answer for it.
OPEN = {"download.pytorch.org", "download-r2.pytorch.org", "test.pypi.org", "pypi.nvidia.com", "data.pyg.org", "npm.jsr.io"}
WHAT = {"npm": "the npm packages", "pypi": "the Python packages"}
PROJECT = 2  # The place of the project's own settings among the layers: behind npm's `scope` and the environment.


class Source(NamedTuple):
    """Who supplies a name: `public` may be asked about, `private` never, and `unsure` only when the user calls it public."""

    word: str
    reason: str
    also: str = ""  # Another index that may have what the public registry lacks.


class Sources:
    """The settings that bear on a project, nearest first, and what its own files prove about single names.

    `said` holds the names that the user called public, and is None where they said nothing. It overrules a registry or an index
    that merely stands for all names, never one that this name or its scope is tied to, or that a lockfile took this name from
    while others came from the public registry.
    """

    def __init__(self, project: _projects.Project, settings: list[list[Setting]], said: Iterable[tuple[str, str]] | None = None) -> None:
        self.settings = settings
        self.said = None if said is None else frozenset(said)
        rows = [*project.wanted, *project.held]
        self.own = {(row.ecosystem, row.name) for row in rows if row.local == "workspace"} | project.names
        self.tied: dict[tuple[str, str], str] = {(row.ecosystem, row.name): row.index for row in project.wanted if row.index}
        self.placed: dict[tuple[str, str], str] = {}  # Names that uv takes from a folder or from Git, and the file that says so.
        for folder, table in project.sources.items():
            for name in table:
                row = _projects.told(name, folder, table)
                if row.index:
                    self.tied.setdefault(("pypi", name), row.index)
                elif row.local:
                    self.placed["pypi", name] = row.file
        self.held: dict[tuple[str, str], tuple[str, str]] = {}
        self.others: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)  # By ecosystem and scope, the hosts that supplied packages, and the file that says so.
        for held in project.held:
            if held.origin and held.origin not in OPEN:
                name = held.ecosystem, held.name
                if self.held.get(name, ("",))[0] in {"", *_rows.PUBLIC[held.ecosystem]}:
                    self.held[name] = held.origin, held.file
                self.others[held.ecosystem, _scope(held.name)].setdefault(held.origin, held.file)
        self.mixed = {ecosystem for (ecosystem, _), hosts in self.others.items() if hosts.keys() & _rows.PUBLIC[ecosystem]}  # Else one mirror may supply them all.
        self.judged: dict[tuple[str, str], Source] = {}

    def judge(self, ecosystem: str, name: str) -> Source:
        """Who supplies a name."""
        key = ecosystem, _rows.python_name(name) if ecosystem == "pypi" else name
        if key not in self.judged:
            self.judged[key] = self._judge(*key)
        return self.judged[key]

    def _nearest(self, ecosystem: str, key: str) -> Setting | None:
        """What decides about a kind of names: the nearest setting for it, or a nearer file that nobody could read. Of several that are equally near, a private one."""
        for layer in self.settings:
            found = [setting for setting in layer if setting.ecosystem == ecosystem and setting.key == key]
            private = next((setting for setting in found if setting.host not in _rows.PUBLIC[ecosystem]), None)
            lost = next((setting for setting in layer if setting.ecosystem == ecosystem and setting.key == LOST), None)
            if decides := private or lost or next(iter(found), None):
                return decides
        return None

    def _private(self, ecosystem: str, scope: str) -> tuple[str, str] | None:
        """A private registry that a lockfile took packages of a scope from, or those without one."""
        return next(((host, file) for host, file in self.others.get((ecosystem, scope), {}).items() if host not in _rows.PUBLIC[ecosystem]), None)

    def _overruled(self, ecosystem: str) -> bool:
        """Whether the project itself puts a private registry in the place of the public one. npm then means that one wherever a lockfile names registry.npmjs.org."""
        layer = self.settings[PROJECT] if len(self.settings) > PROJECT else []
        return any(setting.ecosystem == ecosystem and setting.key == DEFAULT and setting.host not in _rows.PUBLIC[ecosystem] for setting in layer)

    def _judge(self, ecosystem: str, name: str) -> Source:
        hosts, scope, key = _rows.PUBLIC[ecosystem], _scope(name), (ecosystem, name)
        if key in self.own:
            return Source("private", "this project's own package")
        called = self.said is not None and (key in self.said or _names.known(ecosystem, name))
        if index := self.tied.get(key):
            return self._indexed(ecosystem, index, called)
        if key in self.placed:
            return Source("private", f"{self.placed[key]} takes it from a folder or from Git")
        near = self._nearest(ecosystem, scope) if scope else None
        if near and near.key != LOST:
            return Source("public", "") if near.host in hosts else Source("private", f"{_shown(near.host)} supplies {scope} ({near.where})")
        proven = [self.held[key]] if key in self.held else [*self.others.get((ecosystem, scope), {}).items()] if scope else []
        private = next((pair for pair in proven if pair[0] not in hosts), None)
        if called and not (private and ecosystem in self.mixed):
            return Source("public", "", self._open(ecosystem))
        if private:
            return Source("private", f"{private[0]} supplied {'it' if key in self.held else f'others of {scope}'} ({private[1]})")
        if proven and not self._overruled(ecosystem):
            return Source("public", "", self._open(ecosystem))
        if near:
            return Source("private", f"nobody can tell who supplies {scope}: {near.where} could not be read")
        return self._usual(ecosystem, name)

    def _indexed(self, ecosystem: str, index: str, called: bool) -> Source:
        """A name that the project ties to one index; `called` where the user calls it public."""
        setting = self._nearest(ecosystem, NAMED + index)
        host = setting.host if setting and setting.key != LOST else "pypi.org" if not setting and index.lower() == "pypi" else UNREAD
        if host in _rows.PUBLIC[ecosystem] or called and host in OPEN:
            return Source("public", "", host if host in OPEN else "")
        return Source("unsure" if host in OPEN else "private", f"{_shown(host)} supplies it (index {index})")

    def _usual(self, ecosystem: str, name: str) -> Source:
        """A name that neither the settings nor the lockfiles say anything special about."""
        hosts = _rows.PUBLIC[ecosystem]
        setting = self._nearest(ecosystem, DEFAULT)
        if setting and setting.key == LOST:
            return Source("private", f"nobody can tell who supplies {WHAT[ecosystem]}: {setting.where} could not be read")
        if setting and setting.host not in hosts:
            return Source("private", f"{_shown(setting.host)} supplies {WHAT[ecosystem]} ({setting.where})")
        if ecosystem == "npm":
            found = None if setting else self._private(ecosystem, "")
            return Source("private", f"{found[0]} supplied others ({found[1]})") if found else Source("public", "")
        found = self._private(ecosystem, "")
        if found and not hosts & self.others[ecosystem, ""].keys():
            return Source("private", f"{found[0]} supplied all others ({found[1]})")
        every = [setting for layer in self.settings for setting in layer if setting.ecosystem == ecosystem]
        extra = next((setting for setting in every if setting.key == EXTRA and setting.host not in hosts | OPEN), None)
        lost = next((setting for setting in every if setting.key == LOST), None)
        if not _names.known(ecosystem, name) and (found or extra or lost):
            why = (f"{_shown(extra.host)} may supply it ({extra.where})" if extra else f"{found[0]} supplied others ({found[1]})" if found
                   else f"another index may supply it: {lost.where} could not be read" if lost else "")
            return Source("unsure", why)
        return Source("public", "", self._open(ecosystem))

    def _open(self, ecosystem: str) -> str:
        """An index beside the public one, which may have names and builds such as `2.1.0+cu121` that the public one lacks."""
        return next((_shown(setting.host) for layer in self.settings for setting in layer
                     if setting.ecosystem == ecosystem and setting.key == EXTRA and setting.host not in _rows.PUBLIC[ecosystem]), "")


def _scope(name: str) -> str:
    return name.partition("/")[0] if name.startswith("@") else ""


def _shown(host: str) -> str:
    return "a registry whose address cannot be read" if host == UNREAD else host


def read(project: _projects.Project, where: _settings.Places | None = None, said: Iterable[tuple[str, str]] | None = None) -> Sources:
    """The sources of a project's packages, from the environment, the project, the folders above it, the user's own files and the machine's."""
    return Sources(project, _settings.layers(project, where or _settings.places()), said)
