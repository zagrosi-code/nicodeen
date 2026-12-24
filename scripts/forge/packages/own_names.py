"""What a repository calls its own packages, those included whose manifests are not read for what they ask, so that nobody looks them up."""

from __future__ import annotations

import posixpath
from collections.abc import Iterable, Iterator
from pathlib import Path

from ..core import storage as _storage
from . import package_files as _files
from . import package_locks as _locks
from . import package_rows as _rows
from . import python_manifests as _python
from . import setup_scripts as _setup

LARGEST = 1024 * 1024
Name = tuple[str, str]  # Ecosystem and name.


def told(file: str, text: str) -> Iterator[Name]:
    """The names that one manifest gives its own package."""
    kind = posixpath.basename(file)
    ecosystem = _files.MANIFESTS.get(kind, "")
    if kind.startswith("setup."):
        names = _setup.names(text)[0] if kind == "setup.py" else [_python.setup_name(text)]
    else:
        data = _files.parsed(file, text)
        names = [data.get("name") if ecosystem == "npm" else _python.called(data)[0]]
    for name in names:
        if isinstance(name, str) and _rows.valid(ecosystem, name):
            yield ecosystem, _rows.python_name(name) if ecosystem == "pypi" else name


def around(root: Path, aside: Iterable[str], nested: Iterable[str], rest: tuple[Path, list[str]]) -> dict[Name, str]:
    """The names in manifests of tests and examples, of the repositories inside this one and of the one that it is a part of, and where each of them stands."""
    files = [(root, file) for file in (*aside, *(f"{folder}/{file}" for folder in nested for file in _files.on_disk(root / folder).names))]
    files += [(rest[0], file) for file in rest[1]]
    found: dict[Name, str] = {}
    for place, file in files:
        if posixpath.basename(file) in _files.MANIFESTS:
            try:
                found |= dict.fromkeys(told(file, _locks.decoded(_storage.read_no_follow(str(place / file), LARGEST))), file)
            except (OSError, ValueError, RecursionError):
                continue  # What cannot be read gives no name away.
    return found
