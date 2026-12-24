"""What the settings files and variables of npm, pnpm, yarn, bun, pip, uv, Poetry, PDM and Pipenv say about the registries they ask.

Each file that one of these tools reads is read here too, wherever it stands, and never through the tool: `yarn config` runs a file
that the project names. One that cannot be read, or that this process may not even look for, is LOST: whatever it could say is open.
"""

from __future__ import annotations

import configparser
import os
import posixpath
import re
import shutil
import stat
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from ..core import storage as _storage
from . import package_locks as _locks
from . import package_projects as _projects
from . import package_rows as _rows
from . import package_yaml as _yaml
from . import python_manifests as _python

DEFAULT, EXTRA, NAMED, LOST = "", "extra", "named ", "lost"
ALL = "scope"  # npm's `scope`: names without a registry of their own go to that of this scope.
ELSEWHERE = "elsewhere"  # npm's `globalconfig` and `prefix`: where its settings for the whole machine stand.
UNREAD = "unread"
LARGEST = 1024 * 1024


class Setting(NamedTuple):
    """One line of a settings file: `key` is DEFAULT, EXTRA, LOST, an npm scope such as `@acme`, or NAMED and an index's name."""

    ecosystem: str
    key: str
    host: str  # UNREAD where the address could not be read.
    where: str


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
            machine += [shared / "pip/pip.ini", shared / "uv/uv.toml", shared / "pdm/pdm/config.toml", own / "npm/etc/npmrc", own / "pip/pip.ini", own / "uv/uv.toml",
                        own / "pypoetry/config.toml"]
        else:
            machine += [Path(name) for name in ("/etc/pip.conf", "/etc/xdg/pip/pip.conf", "/Library/Application Support/pip/pip.conf", "/etc/uv/uv.toml", "/etc/xdg/uv/uv.toml",
                                                "/etc/xdg/pdm/config.toml", "/Library/Application Support/pdm/config.toml", "/etc/yarnrc", "/etc/yarn/config")]
        if env.get("VIRTUAL_ENV"):
            machine.append(Path(env["VIRTUAL_ENV"]) / ("pip.ini" if os.name == "nt" else "pip.conf"))
    return Places(env, home or Path.home(), machine)


def _filled(text: str, env: Mapping[str, str]) -> str | None:
    """A text with its variables filled in; None where one is not set."""
    missing = False

    def fill(match: re.Match[str]) -> str:
        nonlocal missing
        value = env.get(match[1]) or match[2]
        missing |= value is None
        return value or ""

    found = re.sub(r"\$\{(\w+)(?::?-([^}]*))?\??\}", fill, text)
    return None if missing or "$" in found else found


def _host(address: object, env: Mapping[str, str]) -> str:
    """The host of an address, with its variables filled in; UNREAD where none can be told."""
    text = _filled(address.strip().strip("\"'"), env) if isinstance(address, str) else None
    try:
        return urlsplit(text if "//" in text else f"//{text}").hostname or UNREAD if text else UNREAD
    except ValueError:
        return UNREAD


# Each reader takes a file's text and gives (ecosystem, key, address).
Lines = Iterator[tuple[str, str, object]]
Reader = Callable[[str], Lines]


def _npmrc(text: str) -> Lines:
    for line in text.splitlines():
        key, equals, value = line.strip().partition("=")
        key = key.strip().strip("\"'")
        if not equals or key.startswith(("#", ";")):
            continue
        if key == "registry" or re.fullmatch(r"@[^:]+:registry", key):
            yield "npm", key.removesuffix("registry").rstrip(":"), value
        elif key in ("scope", "globalconfig", "prefix"):
            yield "npm", ALL if key == "scope" else ELSEWHERE, value.strip().strip("\"'") + "/etc/npmrc" * (key == "prefix")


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
    if "npmrcAuthFile" in data:
        yield "npm", ELSEWHERE, data["npmrcAuthFile"]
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


def _python_sources(listed: object) -> Lines:
    """The sources of Poetry, PDM and Pipenv. A `primary` one of Poetry's takes PyPI's place, unless PyPI is listed too."""
    sources = [source for source in listed if isinstance(source, dict)] if isinstance(listed, list) else []
    hosts = _rows.PUBLIC["pypi"]
    public = any(_host(source.get("url", "https://pypi.org"), {}) in hosts for source in sources if source.get("name", "").lower() == "pypi")
    for source in sources:
        name, priority = source.get("name", ""), source.get("priority", "primary")
        address = source.get("url", "https://pypi.org/simple" if name.lower() == "pypi" else None)
        yield "pypi", NAMED + name, address
        if priority != "explicit" and _host(address, {}) not in hosts:
            yield "pypi", DEFAULT if priority in ("primary", "default") and not public else EXTRA, address


def _pdm(text: str) -> Lines:
    """PDM's own settings: `[pypi] url` stands for PyPI, and a table inside it is one more index."""
    table = tomllib.loads(text).get("pypi") or {}
    if "url" in table:
        yield "pypi", DEFAULT, table["url"]
    for name, index in table.items():
        if isinstance(index, dict):
            yield "pypi", DEFAULT if name == "pypi" else EXTRA, index.get("url")


def _poetry(text: str) -> Lines:
    """The one setting of Poetry's that names an index, of a plugin that puts a mirror in PyPI's place."""
    mirror = ((tomllib.loads(text).get("plugins") or {}).get("pypi_mirror") or {}).get("url")
    if mirror:
        yield "pypi", DEFAULT, mirror


def _pyproject(text: str) -> Lines:
    tool = tomllib.loads(text).get("tool") or {}
    yield from _uv(tool.get("uv") or {})
    yield from _python_sources((tool.get("poetry") or {}).get("source"))
    yield from _python_sources((tool.get("pdm") or {}).get("source"))


def _requirements(text: str) -> Lines:
    for key, value in _python.requirements("", text).settings:
        yield from _pip_setting(key, value)


def _uv_toml(text: str) -> Lines:
    yield from _uv(tomllib.loads(text))


def _pipfile(text: str) -> Lines:
    yield from _python_sources(tomllib.loads(text).get("source"))


# In a folder of the project or in one above it.
FILES: dict[str, tuple[str, Reader]] = {
    ".npmrc": ("npm", _npmrc), ".yarnrc": ("npm", _yarnrc), ".yarnrc.yml": ("npm", _yarnrc_yml), "pnpm-workspace.yaml": ("npm", _pnpm), "bunfig.toml": ("npm", _bunfig),
    ".bunfig.toml": ("npm", _bunfig), "pip.conf": ("pypi", _pip), "pip.ini": ("pypi", _pip), ".venv/pip.conf": ("pypi", _pip), ".venv/pip.ini": ("pypi", _pip),
    "venv/pip.conf": ("pypi", _pip), "venv/pip.ini": ("pypi", _pip), "uv.toml": ("pypi", _uv_toml), "pdm.toml": ("pypi", _pdm), "pyproject.toml": ("pypi", _pyproject),
    "Pipfile": ("pypi", _pipfile)}
# In the home folder. Those below `.config` also stand in $XDG_CONFIG_HOME.
HOME: dict[str, tuple[str, Reader]] = {
    ".npmrc": ("npm", _npmrc), ".config/.npmrc": ("npm", _npmrc), ".yarnrc": ("npm", _yarnrc), ".yarnrc.yml": ("npm", _yarnrc_yml), ".yarn/config": ("npm", _yarnrc),
    ".config/yarn/config": ("npm", _yarnrc), ".bunfig.toml": ("npm", _bunfig), ".config/.bunfig.toml": ("npm", _bunfig),
    **{f"{folder}/{name}": ("npm", reader) for folder in (".config/pnpm", "Library/Preferences/pnpm", "AppData/Local/pnpm/config")
       for name, reader in (("rc", _npmrc), ("auth.ini", _npmrc), ("config.yaml", _pnpm))},
    ".pip/pip.conf": ("pypi", _pip), ".config/pip/pip.conf": ("pypi", _pip), "Library/Application Support/pip/pip.conf": ("pypi", _pip), "pip/pip.ini": ("pypi", _pip),
    ".config/uv/uv.toml": ("pypi", _uv_toml), ".config/pdm/config.toml": ("pypi", _pdm), "Library/Application Support/pdm/config.toml": ("pypi", _pdm),
    "AppData/Local/pdm/pdm/config.toml": ("pypi", _pdm), ".config/pypoetry/config.toml": ("pypi", _poetry), "Library/Application Support/pypoetry/config.toml": ("pypi", _poetry)}
# Variables that name such a file.
NAMING: dict[str, tuple[str, Reader]] = {
    **{f"{tool}_config_{name}": ("npm", _npmrc) for tool in ("npm", "pnpm") for name in ("userconfig", "globalconfig", "npmrc_auth_file")},
    "pip_config_file": ("pypi", _pip), "uv_config_file": ("pypi", _uv_toml), "pdm_config_file": ("pypi", _pdm)}
# Variables that hold an address, or several.
VARIABLES = {"bun_config_registry": ("npm", DEFAULT), "yarn_npm_registry_server": ("npm", DEFAULT), "yarn_registry": ("npm", DEFAULT), "uv_index_url": ("pypi", DEFAULT),
             "uv_default_index": ("pypi", DEFAULT), "uv_extra_index_url": ("pypi", EXTRA), "uv_index": ("pypi", EXTRA), "uv_find_links": ("pypi", EXTRA),
             "pdm_pypi_url": ("pypi", DEFAULT), "pipenv_pypi_mirror": ("pypi", DEFAULT), "poetry_pypi_mirror_url": ("pypi", DEFAULT),
             "poetry_plugins_pypi_mirror_url": ("pypi", DEFAULT)}


def _setting(ecosystem: str, key: str, address: object, env: Mapping[str, str], where: str) -> Setting:
    """One line, with the variables in it filled in. A scope whose name hangs on a variable that is not set could be any."""
    name = _filled(key, env) if key.startswith("@") else key
    if name is None or not isinstance(name, str):
        return Setting(ecosystem, LOST, UNREAD, where)
    if key in (ALL, ELSEWHERE):
        return Setting(ecosystem, key, (_filled(str(address), env) or UNREAD), where)
    return Setting(ecosystem, name, _host(address, env), where)


def read_file(path: Path, shown: str, kind: tuple[str, Reader], env: Mapping[str, str], *, own: bool) -> list[Setting]:
    """The settings of one file, none where no file is."""
    ecosystem, reader = kind
    try:
        if str(path) == os.devnull or not os.path.lexists(_storage.looked_up(path)):
            return []
        if own:  # Many keep their own settings behind a link; inside a project a link could lead anywhere.
            about = path.stat()
            if not (stat.S_ISREG(about.st_mode) or stat.S_ISDIR(about.st_mode)) or about.st_size > LARGEST:
                raise ValueError("is no file, or too large")
            data = path.read_bytes()
        else:
            data = _storage.read_no_follow(str(path), LARGEST)
        return [_setting(*line, env, shown) for line in reader(_locks.decoded(data))]
    except (FileNotFoundError, IsADirectoryError):
        return []  # A link that leads nowhere, or a folder of that name: the tools pass over both.
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        return [Setting(ecosystem, LOST, UNREAD, shown)]


def environment(env: Mapping[str, str]) -> list[Setting]:
    """What variables such as `npm_config_registry` and `UV_DEFAULT_INDEX` say."""
    found = []
    for variable, value in env.items():
        name = variable.lower()
        npm = re.fullmatch(r"p?npm_config_((?:@.+:)?registry|scope)", name)
        if not value:
            continue
        if npm:
            found.append(_setting("npm", ALL if npm[1] == "scope" else npm[1].removesuffix("registry").rstrip(":"), value, env, variable))
        elif name in VARIABLES:
            found += [_setting(*VARIABLES[name], re.sub(r"^[\w-]+=(?=\w+:)", "", address), env, variable) for address in value.split()]
        elif name in ("pip_index_url", "pip_extra_index_url", "pip_find_links", "pip_no_index"):
            found += [_setting(*line, env, variable) for line in _pip_setting(name[4:], value)]
        elif name == "uv_no_index" and value.lower() not in ("0", "false"):
            found.append(Setting("pypi", DEFAULT, UNREAD, variable))
    return found


def _shown(path: Path, home: Path) -> str:
    return f"~/{path.relative_to(home).as_posix()}" if path.is_relative_to(home) else str(path)


def of_the_project(project: _projects.Project, env: Mapping[str, str]) -> list[Setting]:
    """What the files of the project say, those of all its folders together."""
    folders = sorted({place for folder in project.folders for place in _projects.above(folder)})
    found = [setting for folder in folders for name, kind in FILES.items() for setting in read_file(project.root / folder / name, posixpath.join(folder, name), kind, env, own=False)]
    for file in project.requirements:
        found += read_file(project.root / file, file, ("pypi", _requirements), env, own=False)
    return found + [Setting(ecosystem, LOST, UNREAD, file) for ecosystem, file in project.lost]


def layers(project: _projects.Project, where: Places) -> list[list[Setting]]:
    """All settings that bear on a project, the nearest first: the environment, the project, each folder above it, the user's own files, the machine's."""
    env, home = where.env, where.home
    found = [environment(env), of_the_project(project, env)]
    for folder in project.root.parents:  # npm, pnpm and uv look for the workspace above a folder, yarn for its settings in all of them.
        found.append([setting for name, kind in FILES.items() for setting in read_file(folder / name, _shown(folder / name, home), kind, env, own=True)])
    own = [(home / name, f"~/{name}", kind) for name, kind in HOME.items()]
    own += [(Path(value), f"${variable}", kind) for variable, value in env.items() if value and (kind := NAMING.get(variable.lower()))]
    if base := env.get("XDG_CONFIG_HOME"):
        own += [(Path(base) / name.removeprefix(".config/"), f"$XDG_CONFIG_HOME/{name.removeprefix('.config/')}", kind) for name, kind in HOME.items() if name.startswith(".config/")]
    found.append([setting for path, shown, kind in own for setting in read_file(path, shown, kind, env, own=True)])
    machine = [(path, _of_the_machine(path)) for path in where.machine]
    elsewhere = [setting for layer in found for setting in layer if setting.key == ELSEWHERE]
    machine += [(Path(os.path.expanduser(setting.host)), ("npm", _npmrc)) for setting in elsewhere if setting.host != UNREAD]
    found.append([setting for path, kind in machine for setting in read_file(path, str(path), kind, env, own=True)]
                 + [Setting("npm", LOST, UNREAD, setting.where) for setting in elsewhere if setting.host == UNREAD])
    return [_whole_scope(found), *found]


def _of_the_machine(path: Path) -> tuple[str, Reader]:
    """How one of the machine's files is read, by its name and that of its folder."""
    kinds: Iterable[tuple[str, tuple[str, Reader]]] = (("npmrc", ("npm", _npmrc)), ("yarnrc", ("npm", _yarnrc)), ("yarn/config", ("npm", _yarnrc)), ("uv.toml", ("pypi", _uv_toml)),
                                                       ("pdm/config.toml", ("pypi", _pdm)), ("pypoetry/config.toml", ("pypi", _poetry)))
    return next((kind for ending, kind in kinds if path.as_posix().endswith(ending)), ("pypi", _pip))


def _whole_scope(found: list[list[Setting]]) -> list[Setting]:
    """npm's `scope=@acme`: that scope's registry then supplies every name that has none of its own, whatever `registry` says."""
    listed = [setting for layer in found for setting in layer if setting.ecosystem == "npm"]
    for whole in listed:
        if whole.key == ALL and whole.host == UNREAD:
            return [Setting("npm", LOST, UNREAD, whole.where)]
        if whole.key == ALL:
            scope = "@" + whole.host.removeprefix("@")
            return [setting._replace(key=DEFAULT) for setting in listed if setting.key == scope][:1]
    return []
