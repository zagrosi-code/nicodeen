"""Registries of their own that commands, images, workflows and the settings of other tools name, beside the files that package managers read.

Nobody can tell which install goes by such a line, so it decides nothing. A name that nothing proves to be public is only not asked for
in public until the user calls it that.
"""

from __future__ import annotations

import fnmatch
import os
import posixpath
import re
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from ..changes import provenance as _provenance
from ..core import storage as _storage
from . import package_files as _files
from . import package_locks as _locks
from . import package_projects as _projects
from . import package_rows as _rows
from . import package_settings as _settings

FILES = ("*.yml", "*.yaml", "*.sh", "*.bash", "*.zsh", "*.ps1", "*.cmd", "*.bat", "*.mk", "*.toml", "*.cfg", "*.ini", "*.conf", "*.npmrc", "*.env*", "*.husky/*", "*Dockerfile*", "*Containerfile*",
         "*Makefile*", "*ustfile", "*Procfile", "*Jenkinsfile", "*devcontainer.json", "*package.json")
_SCOPE = r"(?:(?P<scope{}>@[\w.-]+):)?"
_NPM = "|".join((rf"(?:p?npm|bun)_config_{_SCOPE.format(1)}registry", r"yarn_(?:npm_)?registry(?:_server)?", "npmRegistryServer", "registry-url", rf"--{_SCOPE.format(2)}registry",
                 rf"config[ \t]+set[ \t]+[\"']?{_SCOPE.format(3)}registry", rf"(?-i:(?<![\w.-]){_SCOPE.format(4)}registry(?=[ \t]*=))"))
_PYPI = "|".join((r"(?:extra[-_])?index[-_]urls?", r"uv_(?:default_)?index", r"--(?:default-)?index", r"find[-_]links", r"pypi[-_](?:url|mirror(?:_url)?)",
                  r"poetry[ \t]+source[ \t]+add(?:[ \t]+-\S+)*[ \t]+[\w.-]+", r"pip[\d.]*[ \t]+(?:install|download|wheel)\b[^\n]*?[ \t]-i"))
_VALUE = r"(?P<value>(?:\$\{\{[^}]*\}\}|\$\(\w+\)|[^\s\"'`,\])])+)"
LINE = re.compile(rf"(?i)(?:(?P<npm>{_NPM})|(?:{_PYPI}))\b[\s\"'`,:=\[(]+(?:[\w.-]+=(?=\w+://))?{_VALUE}")
SOUGHT = r"registry|index|find.links|pypi.(url|mirror)|poetry +source|pip[0-9.]* +(install|download|wheel).* -i"  # The same for Git, which knows fewer signs.
SEARCHED = re.compile("|".join(fnmatch.translate(name.lower()) for name in FILES))
VARIABLE = re.compile(r"\$\{?(?:env:)?(\w+)\}?|\$\((\w+)\)|%(\w+)%")
# This computer, and names that belong to nobody (RFC 2606 and 6761).
NOWHERE = re.compile(r"localhost|127\.[\d.]+|0\.0\.0\.0|::1|host\.docker\.internal|(?:.*\.)?(?:localhost|test|invalid|example|example\.(?:com|net|org))")


class Named(NamedTuple):
    """A registry that is not the public one, and the file that names it."""

    ecosystem: str
    scope: str  # The one that it is named for; `@` where it has only names with a scope, and nothing where it may have all.
    host: str  # UNREAD where the address is not in the file.
    file: str


def _stands(value: str, text: str) -> str:
    """The host that a value leads to, also by a variable that the same file sets; nothing for a folder or a plain word."""
    if "//" in value:
        host = _rows.supplier("https:" + re.sub(r"(?<=//)[^/?#\\]*@", "", value[value.index("//"):]))[0]
        return host if re.fullmatch(r"[\w.:-]+", host) else _settings.UNREAD
    if value.startswith("${{"):
        return _settings.UNREAD
    if not (variable := VARIABLE.fullmatch(value)):
        return ""
    name = next(filter(None, variable.groups()))
    found = re.search(rf"(?<!\w){name}[\"']?[ \t]*(?:[:=][ \t]*|[ \t])[\"']?(\S*//[^\s\"']+)", text)
    return _stands(found[1], "") if found else _settings.UNREAD


def _in_text(file: str, text: str) -> Iterator[Named]:
    for line in text.splitlines():
        for match in LINE.finditer(line) if not line.lstrip().startswith(("#", ";")) else ():
            scope = next(filter(None, (match[f"scope{number}"] for number in range(1, 5))), "")
            yield Named("npm" if match["npm"] else "pypi", scope, _stands(match["value"], text), file)


def _searched(top: Path) -> list[str]:
    """The files of a repository with such a word in them, or without Git all those that may have one."""
    try:
        found = _provenance.git_bytes(top, "grep", "-l", "-z", "-I", "-i", "-E", "--untracked", "--no-color", "-e", SOUGHT, "--", *(f":(icase){name}" for name in FILES))
    except ValueError as exc:
        if str(exc) == "git grep failed.":  # Without a reason: it found nothing.
            return []
        return sorted(file for file in _files.walked(top, []) if SEARCHED.match(file.lower()))
    return [os.fsdecode(name) for name in (found or b"").split(b"\0") if name]


def _every(top: Path, rest: list[str]) -> Iterator[Named]:
    for file in rest:
        kind = _settings.reader(file)
        for line in _settings.read_file(top / file, file, kind, {}, posixpath.dirname(file)) if kind and not _files.of_others(file) else ():
            if line.key.startswith("@") or line.key in (_settings.DEFAULT, _settings.EXTRA, _settings.MIRROR, _settings.LOST):
                yield Named(line.ecosystem, line.key if line.key.startswith("@") else "", line.host, file)
    for file in _searched(top):
        name = posixpath.basename(file)
        if name in _settings.FILES and name != "pyproject.toml" or _files.of_others(file) or _files.lockfile(file):  # Settings are read above, and those of the project before.
            continue
        try:
            yield from _in_text(file, _locks.decoded(_storage.read_no_follow(str(top / file), _settings.LARGEST)))
        except (OSError, ValueError):
            continue  # A link, or too large for a file that somebody wrote.


def read(project: _projects.Project) -> list[Named]:
    """The registries that a repository names beside the settings of the project's own installs, without the public ones and those of a test on the same computer."""
    found = {row: None for row in _every(*project.rest) if row.host and row.host not in _rows.PUBLIC[row.ecosystem] | _rows.OPEN and not NOWHERE.fullmatch(row.host)}
    return [row._replace(scope="@") if row.host == "npm.pkg.github.com" and not row.scope else row for row in found]
