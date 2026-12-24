"""What a repository calls its own packages, those included whose manifests are not read for what they ask, so that nobody looks them up."""

from __future__ import annotations

import json
import posixpath
import tomllib
from collections.abc import Iterable, Iterator
from pathlib import Path

from ..core import storage as _storage
from . import package_files as _files
from . import package_locks as _locks
from . import package_rows as _rows
from . import python_manifests as _python

LARGEST = 1024 * 1024
Name = tuple[str, str]  # Ecosystem and name.


def told(file: str, text: str) -> Iterator[Name]:
    """The names that one manifest gives its own package."""
    kind = posixpath.basename(file)
    if kind == "package.json":
        data = json.loads(text)
        names = [data.get("name")] if isinstance(data, dict) else []
    else:
        names = [_python.called(tomllib.loads(text))[0]] if kind == "pyproject.toml" else _python.setup_names(kind, text)
    ecosystem = _files.MANIFESTS.get(kind, "")
    for name in names:
        if isinstance(name, str) and _rows.valid(ecosystem, name):
            yield ecosystem, _rows.python_name(name) if ecosystem == "pypi" else name


def around(root: Path, aside: Iterable[str], nested: Iterable[str]) -> dict[Name, str]:
    """The names in manifests of tests and examples and of the repositories inside this one, and where each of them stands."""
    files = [*aside, *(f"{folder}/{file}" for folder in nested for file in _files.on_disk(root / folder).names)]
    found: dict[Name, str] = {}
    for file in files:
        if posixpath.basename(file) in _files.MANIFESTS:
            try:
                found |= dict.fromkeys(told(file, _locks.decoded(_storage.read_no_follow(str(root / file), LARGEST))), file)
            except (OSError, ValueError, RecursionError):
                continue  # What cannot be read gives no name away.
    return found
