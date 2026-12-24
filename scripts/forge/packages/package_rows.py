"""The rows that the package modules hand each other: what a project asks for, what its lockfiles hold, what is to be judged.

A row never keeps an address, because an address may carry a password: it keeps the host that supplied a package, or a word that
says why no registry did.
"""

from __future__ import annotations

import re
from typing import NamedTuple
from urllib.parse import urlsplit

NPM_NAME = re.compile(r"(?:@[A-Za-z0-9~_-][A-Za-z0-9~._-]*/)?[A-Za-z0-9~_-][A-Za-z0-9~._-]*")
PYTHON_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
LONGEST_NAME = 214  # npm's own limit; no name on PyPI comes near it.


class Wanted(NamedTuple):
    """One package that a file of the project asks for."""

    ecosystem: str  # `npm` or `pypi`
    name: str  # As the registry knows it, not the name it is installed under.
    range: str
    grammar: str  # How `version_ranges` reads the range.
    file: str
    kind: str  # `dependencies`, `devDependencies`, `peerDependencies`, `overrides`, `dependency-groups.test`, ...
    alias: str = ""  # The name it is installed under, where that is another one.
    marker: str = ""  # When it is installed, in Python's words.
    index: str = ""  # The registry that this entry names itself.
    local: str = ""  # Why no registry supplies it: workspace, file, git, url, ...
    optional: bool = False
    catalog: str = ""  # The file whose list of versions the entry points to with `catalog:`.


class Held(NamedTuple):
    """One package that a lockfile holds."""

    ecosystem: str
    name: str
    version: str
    file: str
    origin: str = ""  # The host that supplied it; empty where the lockfile does not say.
    local: str = ""


class Question(NamedTuple):
    """One package to judge: the version that a lockfile chose, or else the range that an install would choose from."""

    ecosystem: str
    name: str
    range: str = ""
    grammar: str = ""
    version: str = ""
    before: tuple[str, ...] = ()  # The versions that the project had until now.
    direct: bool = True  # False for a package that came along with another one.
    local: str = ""
    file: str = ""


class Lock(NamedTuple):
    """One lockfile; `picks` leads from a folder and a name, or a name and a range, to the version chosen there."""

    file: str
    tool: str
    ecosystem: str
    held: list[Held]
    picks: dict[tuple[str, str], str]
    old: bool = False  # Written by yarn 1 or Poetry 1, whose commands are not those of today.


def valid(ecosystem: str, name: str) -> bool:
    """Whether a registry could know this name. Nothing else ever becomes part of an address."""
    pattern = NPM_NAME if ecosystem == "npm" else PYTHON_NAME
    return len(name) <= LONGEST_NAME and pattern.fullmatch(name) is not None


def python_name(name: str) -> str:
    """The one spelling that PyPI has for `Typing_Extensions` and `typing.extensions`."""
    return re.sub(r"[-_.]+", "-", name).lower()


def supplier(address: object) -> tuple[str, str]:
    """The host behind an address and, where no registry is, the word for what is: ("registry.npmjs.org", "") or ("", "git")."""
    if not isinstance(address, str) or not address:
        return "", ""
    scheme = address.partition(":")[0].lower()
    if scheme.startswith("git") or address.startswith("git@"):
        return "", "git"
    if scheme in ("file", "link", "portal", "workspace"):
        return "", "workspace" if scheme == "workspace" else "file"
    try:
        host = urlsplit(address).hostname if scheme in ("http", "https") else None
    except ValueError:
        host = None
    return (host, "") if host else ("", "file")
