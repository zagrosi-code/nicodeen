"""Who supplies a package name: a public registry, which may be asked about it, or a private one, whose names stay here.

Asking a registry tells it the name. So every settings file that npm, pnpm, yarn, bun, pip, uv, Poetry, PDM and Pipenv read is read
here too, and never through those tools: `yarn config` runs a file that the project names. A nearer setting overrules a farther one,
a file or variable that cannot be read counts as private, and among settings that are equally near the private one wins.
"""

from __future__ import annotations

import configparser
import os
import posixpath
import re
import shutil
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from ..core import storage as _storage
from . import package_names as _names
from . import package_projects as _projects
from . import package_rows as _rows
from . import package_yaml as _yaml
from . import python_manifests as _python

PUBLIC = {"npm": {"registry.npmjs.org", "registry.yarnpkg.com"}, "pypi": {"pypi.org", "pypi.python.org", "files.pythonhosted.org"}}
# Open to everyone, so a name that comes from here is no secret; but it is not PyPI, so PyPI cannot answer for it.
OPEN = {"download.pytorch.org", "test.pypi.org", "pypi.nvidia.com", "data.pyg.org", "npm.jsr.io"}
DEFAULT, EXTRA, NAMED = "", "extra", "named "
UNREAD = "unread"
LARGEST = 1024 * 1024


class Setting(NamedTuple):
    """One line of a settings file: `key` is DEFAULT, EXTRA, an npm scope such as `@acme`, or NAMED and an index's name."""

    ecosystem: str
    key: str
    host: str  # UNREAD where the file or its address could not be read.
    where: str


class Source(NamedTuple):
    """Who supplies a name: `public` may be asked about, `private` never, and `unsure` only when the user calls it public."""

    word: str
    reason: str


class Places(NamedTuple):
    """Where settings outside the project stand."""

    env: Mapping[str, str]
    home: Path
    machine: list[Path]


def places(env: Mapping[str, str] | None = None, home: Path | None = None, machine: list[Path] | None = None) -> Places:
    """This computer's places, or those that a caller names."""
    env = os.environ if env is None else env
    if machine is None:
        npm = shutil.which("npm")
        prefix = env.get("npm_config_prefix") or env.get("PREFIX") or (str(Path(npm).parent.parent) if npm and os.name != "nt" else "")
        machine = [Path(prefix) / "etc/npmrc"] if prefix else []
        if os.name == "nt":
            shared, own = Path(env.get("PROGRAMDATA", r"C:\ProgramData")), Path(env.get("APPDATA", ""))
            machine += [shared / "pip/pip.ini", shared / "uv/uv.toml", own / "npm/etc/npmrc", own / "pip/pip.ini", own / "uv/uv.toml"]
        else:
            machine += [Path("/etc/pip.conf"), Path("/etc/xdg/pip/pip.conf"), Path("/etc/uv/uv.toml"), Path("/Library/Application Support/pip/pip.conf")]
        if env.get("VIRTUAL_ENV"):
            machine.append(Path(env["VIRTUAL_ENV"]) / ("pip.ini" if os.name == "nt" else "pip.conf"))
    return Places(env, home or Path.home(), machine)


def _host(address: object, env: Mapping[str, str]) -> str:
    """The host of an address, with its variables filled in; UNREAD where none can be told."""
    if not isinstance(address, str):
        return UNREAD
    missing = False

    def fill(match: re.Match[str]) -> str:
        nonlocal missing
        value = env.get(match[1]) or match[2]
        missing |= value is None
        return value or ""

    text = re.sub(r"\$\{(\w+)(?::?-([^}]*))?\??\}", fill, address.strip().strip("\"'"))
    try:
        host = None if missing or "$" in text else urlsplit(text if "//" in text else f"//{text}").hostname
    except ValueError:
        host = None
    return host or UNREAD


# Each reader takes a file's text and gives (ecosystem, key, address).
Lines = Iterator[tuple[str, str, object]]


def _npmrc(text: str) -> Lines:
    for line in text.splitlines():
        key, equals, value = line.strip().partition("=")
        key = key.strip().strip("\"'")
        if equals and not key.startswith(("#", ";")) and (key == "registry" or re.fullmatch(r"@[^:]+:registry", key)):
            yield "npm", key.removesuffix("registry").rstrip(":"), value


def _yarnrc(text: str) -> Lines:
    for match in re.finditer(r'(?m)^\s*"?((?:@[^:"\s]+:)?registry)"?\s+(.+)$', text):
        yield "npm", match[1].removesuffix("registry").rstrip(":"), match[2]


def _yarnrc_yml(text: str) -> Lines:
    data = _yaml.load(text)
    if "npmRegistryServer" in data:
        yield "npm", DEFAULT, data["npmRegistryServer"]
    for scope, entry in (data.get("npmScopes") or {}).items():
        if isinstance(entry, dict) and "npmRegistryServer" in entry:
            yield "npm", "@" + scope.removeprefix("@"), entry["npmRegistryServer"]


def _pnpm(text: str) -> Lines:
    data = _yaml.load(text)
    if "registry" in data:
        yield "npm", DEFAULT, data["registry"]
    for key, value in (data.get("registries") or {}).items():
        if not isinstance(value, dict):
            yield "npm", DEFAULT if key == "default" else key, value
            continue
        scopes = value.get("scopes") or []
        for scope in scopes if isinstance(scopes, list) else [scopes]:
            yield "npm", DEFAULT if scope == "@" else "@" + str(scope).removeprefix("@"), key
        for name in value.get("packages") or []:
            yield "npm", str(name).partition("/")[0] if str(name).startswith("@") else DEFAULT, key


def _bunfig(text: str) -> Lines:
    install = tomllib.loads(text).get("install") or {}
    entries = [(DEFAULT, install["registry"])] if "registry" in install else []
    for key, value in [*entries, *(("@" + scope.removeprefix("@"), entry) for scope, entry in (install.get("scopes") or {}).items())]:
        yield "npm", key, value.get("url") if isinstance(value, dict) else value


def _pip(text: str) -> Lines:
    parser = configparser.RawConfigParser(strict=False)
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise ValueError(type(exc).__name__) from None
    for section in parser.sections():
        for key, value in parser.items(section):
            yield from _pip_setting(key, value)


def _pip_setting(key: str, value: str) -> Lines:
    key = key.lower().replace("_", "-")
    if key == "index-url":
        yield "pypi", DEFAULT, value
    elif key in ("extra-index-url", "find-links"):
        for address in value.split():
            yield "pypi", EXTRA, address
    elif key == "no-index" and value.strip().lower() not in ("0", "false", "no", "off"):
        yield "pypi", DEFAULT, None


def _uv(table: dict[str, Any]) -> Lines:
    if table.get("no-index") is True:
        yield "pypi", DEFAULT, None
    for index in table.get("index") or []:
        if index.get("name"):
            yield "pypi", NAMED + index["name"], index.get("url")
        if index.get("explicit") is not True:
            yield "pypi", DEFAULT if index.get("default") is True else EXTRA, index.get("url")
    if "index-url" in table:
        yield "pypi", DEFAULT, table["index-url"]
    for address in [*(table.get("extra-index-url") or []), *(table.get("find-links") or [])]:
        yield "pypi", EXTRA, address


def _python_sources(listed: object, first_is_all: bool) -> Lines:
    """The sources of Poetry, PDM and Pipenv. A `primary` one of Poetry's takes PyPI's place, unless PyPI is listed too."""
    sources = [source for source in listed if isinstance(source, dict)] if isinstance(listed, list) else []
    public = any(_host(source.get("url", "https://pypi.org"), {}) in PUBLIC["pypi"] for source in sources if source.get("name", "").lower() == "pypi")
    for source in sources:
        name, priority = source.get("name", ""), source.get("priority", "primary")
        address = source.get("url", "https://pypi.org/simple" if name.lower() == "pypi" else None)
        yield "pypi", NAMED + name, address
        if priority != "explicit" and _host(address, {}) not in PUBLIC["pypi"]:
            yield "pypi", DEFAULT if priority in ("primary", "default") and (first_is_all or not public) else EXTRA, address


def _pyproject(text: str) -> Lines:
    tool = tomllib.loads(text).get("tool") or {}
    yield from _uv(tool.get("uv") or {})
    yield from _python_sources((tool.get("poetry") or {}).get("source"), False)
    yield from _python_sources((tool.get("pdm") or {}).get("source"), False)


def _requirements(text: str) -> Lines:
    for key, value in _python.requirements("", text).settings:
        yield from _pip_setting(key, value)


READERS = {
    ".npmrc": _npmrc, "npmrc": _npmrc, "rc": _npmrc, ".yarnrc": _yarnrc, ".yarnrc.yml": _yarnrc_yml, "pnpm-workspace.yaml": _pnpm, "config.yaml": _pnpm,
    "bunfig.toml": _bunfig, ".bunfig.toml": _bunfig, "pip.conf": _pip, "pip.ini": _pip, "uv.toml": lambda text: _uv(tomllib.loads(text)),
    "pyproject.toml": _pyproject, "Pipfile": lambda text: _python_sources(tomllib.loads(text).get("source"), False)}
HOME = (".npmrc", ".yarnrc", ".yarnrc.yml", ".bunfig.toml", ".config/.npmrc", ".config/.bunfig.toml", ".config/pnpm/rc", ".config/pnpm/config.yaml",
        "Library/Preferences/pnpm/rc", "Library/Preferences/pnpm/config.yaml", "AppData/Local/pnpm/config/rc", "AppData/Local/pnpm/config/config.yaml",
        ".pip/pip.conf", ".config/pip/pip.conf", "Library/Application Support/pip/pip.conf", "pip/pip.ini", ".config/uv/uv.toml")
VARIABLES = {"bun_config_registry": ("npm", DEFAULT), "yarn_npm_registry_server": ("npm", DEFAULT), "yarn_registry": ("npm", DEFAULT),
             "uv_index_url": ("pypi", DEFAULT), "uv_default_index": ("pypi", DEFAULT), "uv_extra_index_url": ("pypi", EXTRA),
             "uv_index": ("pypi", EXTRA), "uv_find_links": ("pypi", EXTRA)}


def _ecosystem(name: str) -> str:
    return "pypi" if name in ("pip.conf", "pip.ini", "uv.toml", "pyproject.toml", "Pipfile") or _projects.REQUIREMENTS.fullmatch(name) else "npm"


def _read(path: Path, shown: str, env: Mapping[str, str], own: bool) -> list[Setting]:
    """The settings of one file. One that cannot be read says that everything it could decide is private."""
    name = path.name
    reader = READERS.get(name, _requirements if _ecosystem(name) == "pypi" else _npmrc)
    try:
        if own:  # Many keep their own settings behind a link; inside a project a link could lead anywhere.
            data = path.read_bytes() if path.stat().st_size <= LARGEST else None
        else:
            data = _storage.read_no_follow(str(path), LARGEST)
        if data is None:
            raise ValueError("is too large")
        return [Setting(ecosystem, key, _host(address, env), shown) for ecosystem, key, address in reader(data.decode("utf-8-sig"))]
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        return [Setting(_ecosystem(name), DEFAULT, UNREAD, shown)]


def _environment(env: Mapping[str, str]) -> list[Setting]:
    found = []
    for variable, value in env.items():
        name = variable.lower()
        if not value:
            continue
        if name.startswith("npm_config_") and name.endswith("registry") and name[11:].removesuffix("registry").rstrip(":")[:1] in ("", "@"):
            found.append(Setting("npm", name[11:].removesuffix("registry").rstrip(":"), _host(value, env), variable))
        elif name in VARIABLES:
            ecosystem, key = VARIABLES[name]
            for address in value.split():
                found.append(Setting(ecosystem, key, _host(re.sub(r"^[\w-]+=(?=\w+:)", "", address), env), variable))
        elif name in ("pip_index_url", "pip_extra_index_url", "pip_find_links", "pip_no_index"):
            found += [Setting(ecosystem, key, _host(address, env), variable) for ecosystem, key, address in _pip_setting(name[4:], value)]
        elif name == "uv_no_index" and value.lower() not in ("0", "false"):
            found.append(Setting("pypi", DEFAULT, UNREAD, variable))
    return found


class Sources:
    """The settings that bear on a project, nearest first, and what its own files prove about single names."""

    def __init__(self, project: _projects.Project, settings: list[list[Setting]]) -> None:
        self.settings = settings
        self.own = {(row.ecosystem, row.name) for row in (*project.wanted, *project.held) if row.local == "workspace"} | project.names
        self.tied = {(row.ecosystem, row.name): row.index for row in project.wanted if row.index}
        self.held: dict[tuple[str, str], tuple[str, str]] = {}
        for row in project.held:
            if row.origin and self.held.get((row.ecosystem, row.name), ("",))[0] in {"", *PUBLIC[row.ecosystem]}:
                self.held[row.ecosystem, row.name] = row.origin, row.file

    def _setting(self, ecosystem: str, key: str) -> Setting | None:
        """The nearest setting of a kind. Of several that are equally near, a private one."""
        for layer in self.settings:
            found = [setting for setting in layer if setting.ecosystem == ecosystem and setting.key == key]
            if found:
                return next((setting for setting in found if setting.host not in PUBLIC[ecosystem]), found[0])
        return None

    def _evidence(self, ecosystem: str, scope: str) -> tuple[str, str] | None:
        """Another registry that a lockfile took packages of the same scope from, or npm packages without a scope."""
        return next(((host, file) for (kind, name), (host, file) in self.held.items() if kind == ecosystem == "npm" and host not in PUBLIC[kind]
                     and (name.partition("/")[0] if name.startswith("@") else "") == scope), None)

    def judge(self, ecosystem: str, name: str, *, public: bool = False) -> Source:
        """Who supplies a name. `public` says that the user called these names public: it overrules a registry or index that merely
        stands for all names, never one that this name or its scope is tied to."""
        if ecosystem == "pypi":
            name = _rows.python_name(name)
        hosts, scope = PUBLIC[ecosystem], name.partition("/")[0] if name.startswith("@") else ""
        if (ecosystem, name) in self.own:
            return Source("private", "this project's own package")
        if index := self.tied.get((ecosystem, name)):
            setting = self._setting(ecosystem, NAMED + index)
            host = setting.host if setting else "pypi.org" if index.lower() == "pypi" else UNREAD
            if host not in hosts:
                return Source("public" if public and host in OPEN else "unsure" if host in OPEN else "private", f"{_shown(host)} supplies it (index {index})")
            return Source("public", "")
        if scope and (setting := self._setting(ecosystem, scope)):
            return Source("public", "") if setting.host in hosts else Source("private", f"{_shown(setting.host)} supplies {scope} ({setting.where})")
        if held := self.held.get((ecosystem, name)):
            return Source("public", "") if held[0] in hosts else Source("private", f"{held[0]} supplied it ({held[1]})")
        if scope and (found := self._evidence(ecosystem, scope)):
            return Source("private", f"{found[0]} supplied others of {scope} ({found[1]})")
        if public:
            return Source("public", "")
        what = "the Python packages" if ecosystem == "pypi" else "the npm packages"
        setting = self._setting(ecosystem, DEFAULT)
        if setting and setting.host not in hosts:
            return Source("private", f"{_shown(setting.host)} supplies {what} ({setting.where})")
        if not setting and not scope and (found := self._evidence(ecosystem, "")):
            return Source("private", f"{found[0]} supplied others ({found[1]})")
        extra = next((setting for layer in self.settings for setting in layer
                      if setting.ecosystem == ecosystem and setting.key == EXTRA and setting.host not in hosts | OPEN), None)
        if extra and not _names.known(ecosystem, name):
            return Source("unsure", f"{_shown(extra.host)} may supply it ({extra.where})")
        return Source("public", "")


def _shown(host: str) -> str:
    return "a registry whose address cannot be read" if host == UNREAD else host


def read(project: _projects.Project, where: Places | None = None) -> Sources:
    """The sources of a project's packages, from the environment, the project, the user's own files and the machine's."""
    where = where or places()
    env, layers = where.env, [_environment(where.env)]
    folders = {posixpath.dirname(row.file) for row in project.wanted} | {posixpath.dirname(lock.file) for lock in project.locks} | {""}
    near = []
    for folder in sorted(folders):
        for name in READERS:
            path = project.root / folder / name
            if os.path.lexists(path) and name not in ("npmrc", "rc", "config.yaml"):
                near += _read(path, posixpath.join(folder, name), env, own=False)
    for file in project.requirements:
        near += _read(project.root / file, file, env, own=False)
    for folder in project.root.parents:  # Only yarn looks above the project.
        near += [setting for name in (".yarnrc", ".yarnrc.yml") if folder != where.home and (folder / name).is_file()
                 for setting in _read(folder / name, str(folder / name), env, own=True)]
    layers.append(near)
    own = [(where.home / name, f"~/{name}") for name in HOME]
    for variable in ("NPM_CONFIG_USERCONFIG", "npm_config_userconfig", "PIP_CONFIG_FILE", "UV_CONFIG_FILE"):
        if env.get(variable) and env[variable] != os.devnull:
            own.append((Path(env[variable]), f"${variable}"))
    if env.get("XDG_CONFIG_HOME"):
        own += [(Path(env["XDG_CONFIG_HOME"]) / name.removeprefix(".config/"), f"$XDG_CONFIG_HOME/{name.removeprefix('.config/')}") for name in HOME if name.startswith(".config/")]
    layers.append([setting for path, shown in own if os.path.lexists(path) for setting in _read(path, shown, env, own=True)])
    layers.append([setting for path in where.machine if os.path.lexists(path) for setting in _read(path, str(path), env, own=True)])
    return Sources(project, layers)
