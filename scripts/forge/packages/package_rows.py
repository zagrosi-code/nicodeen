"""The rows that the package modules hand each other: what a project asks for, what its lockfiles hold, what is to be judged.

A row never keeps an address, because an address may carry a password: it keeps the host that supplied a package, or a word that
says why no registry did.
"""

from __future__ import annotations

import hashlib
import re
from typing import NamedTuple
from urllib.parse import urlsplit

NPM_NAME = re.compile(r"(?:@[A-Za-z0-9~_-][A-Za-z0-9~._-]*/)?[A-Za-z0-9~_-][A-Za-z0-9~._-]*")
PYTHON_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
LONGEST_NAME = 214  # npm's own limit; no name on PyPI comes near it.
PUBLIC = {"npm": {"registry.npmjs.org", "registry.yarnpkg.com"}, "pypi": {"pypi.org", "pypi.python.org", "files.pythonhosted.org"}}
NESTED = "nested overrides"  # Those for the dependencies of one package, which say nothing about what the project itself asks for.
PINS = {"overrides", NESTED, "constraint-dependencies", "override-dependencies", "constraints"}  # What a project forces upon packages, whoever asks for them.
ARCHIVE = re.compile(r"\.(?:tgz|tar(?:\.\w+)?|tbz2?|zip|whl|egg)(?:[#?].*)?$", re.IGNORECASE)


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
    local: str = ""  # Why no registry supplies it: workspace, file, archive, git, url, ...
    optional: bool = False
    catalog: str = ""  # The file whose list of versions the entry points to with `catalog:`.
    listed: str = ""  # The name of that list, where it has one.
    only: str = ""  # For an override: the ranges that it replaces, where not all.
    spec: str = ""  # What the file says, where that is more than the range: `npm:react@^18`.
    mark: str = ""  # Of its address, where it has one.
    extra: str = ""  # The extra of Poetry's that brings an optional package in.


class Held(NamedTuple):
    """One package that a lockfile holds."""

    ecosystem: str
    name: str
    version: str
    file: str
    origin: str = ""  # The host that supplied it; empty where the lockfile does not say.
    local: str = ""
    mark: str = ""  # Of its address, where no registry supplies it.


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
    note: str = ""  # What changed about it, where that is not its version.


class Lock(NamedTuple):
    """One lockfile; `picks` leads from a folder and a name, or a name and a range, to the version chosen there."""

    file: str
    tool: str
    ecosystem: str
    held: list[Held]
    picks: dict[tuple[str, str], str]
    old: bool = False  # Written by yarn 1 or Poetry 1, whose commands are not those of today.
    members: frozenset[str] = frozenset()  # The folders of the projects that it answers for, as far as it names them.
    whole: bool = True  # False for a requirements file that somebody wrote by hand: it says nothing about what comes along.
    installs: bool = True  # False for a file of constraints, which only says which versions others may take.
    odd: tuple[str, ...] = ()  # Entries that nobody can take apart.


def valid(ecosystem: str, name: str) -> bool:
    """Whether a registry could know this name. Nothing else ever becomes part of an address."""
    pattern = NPM_NAME if ecosystem == "npm" else PYTHON_NAME
    return len(name) <= LONGEST_NAME and pattern.fullmatch(name) is not None


def python_name(name: str) -> str:
    """The one spelling that PyPI has for `Typing_Extensions` and `typing.extensions`."""
    return re.sub(r"[-_.]+", "-", name).lower()


def mark(address: object) -> str:
    """A sign by which two addresses are told apart, since the address itself may hold a password and is never kept."""
    return hashlib.sha256(re.sub(r"(?<=//)[^/@]*@", "", address).encode()).hexdigest()[:16] if isinstance(address, str) and address else ""


def supplier(address: object) -> tuple[str, str]:
    """The host behind an address and, where no registry is, the word for what is: ("registry.npmjs.org", "") or ("", "git")."""
    if not isinstance(address, str) or not address:
        return "", ""
    scheme, colon, _ = address.partition(":")
    scheme = scheme.lower()
    if scheme.startswith("git") or scheme == "ssh" or re.match(r"https?://[^#?]+\.git(?:[#?@]|$)", address, re.IGNORECASE):
        return "", "git"
    if scheme in ("http", "https"):
        try:
            host = urlsplit(address).hostname
        except ValueError:
            host = None
        return (host, "") if host else ("", "url")
    if colon and scheme not in ("file", "link", "portal") and len(scheme) > 1 and "/" not in scheme:  # One letter is a drive of Windows.
        return "", "workspace" if scheme == "workspace" else "url"
    return "", "archive" if ARCHIVE.search(address) else "file"


def respelled(row: Wanted, text: str) -> str:
    """A new range as the file writes such an entry: `npm:react@^19` where it says `npm:react@^18`."""
    if not row.spec.startswith("npm:"):
        return text
    if not row.alias:
        return f"npm:{text}"
    return f"npm:{row.name}@{text}"
