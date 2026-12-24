"""Copies of what Git could not bring back: the files it ignores, such as a local database, an order book or `.env`."""
from __future__ import annotations

from collections.abc import Collection
import filecmp
import os
from pathlib import Path, PurePosixPath
import re
import shutil
from typing import Any

from ..changes import provenance as _provenance
from ..checks import mutable_inputs as _mutable_inputs
from ..core import policy as _policy

FOLDER = "copies"
MOST_BYTES, MOST_FILES = 200 * 1024 * 1024, 2000
# What tools write and can write again.
MADE = frozenset({
    *_mutable_inputs.CACHE_DIRECTORIES, "node_modules", "bower_components", ".venv", "venv", "site-packages", ".tox", ".nox", ".eggs",
    "dist", "build", "out", "target", "bin", "obj", "coverage", "htmlcov", ".nyc_output", "test-results", "playwright-report", ".next",
    ".nuxt", ".output", ".svelte-kit", ".astro", ".angular", ".vite", ".parcel-cache", ".turbo", ".cache", ".gradle", ".dart_tool",
    ".terraform", "pods", "deriveddata", ".git", *_policy.STATE_DIRS})
MADE_FILES = re.compile(r"\.(?:pyc|pyo|o|class|log|tsbuildinfo|egg-info)$|^(?:\.ds_store|thumbs\.db|\.coverage)$"
                        r"|(?:^|[._-])\w*cache(?:[._-]|$)", re.I)


def _made(name: str) -> bool:
    path = PurePosixPath(name)
    return any(part.casefold() in MADE for part in path.parts) or bool(MADE_FILES.search(path.name))


def ignored(root: Path, own: Collection[str]) -> tuple[list[str], dict[str, int]]:
    """The files Git ignores here that no tool could make again, and what of them is too much to copy: each folder or file
    with its bytes. `own` are the project's paths, whose records a run writes itself."""
    listed = str(_provenance.git(root, "ls-files", "-z", "--others", "--ignored", "--directory", "--exclude-standard"))
    found: dict[str, dict[str, int]] = {}
    for name in filter(None, listed.split("\0")):
        if name != "./" and not _made(name) and not any(name.rstrip("/") == path or name.startswith(f"{path}/") for path in own):
            found[name] = dict(_files(root, name))
    taken: list[str] = []
    left: dict[str, int] = {}
    room = MOST_BYTES
    for name, files in sorted(found.items(), key=lambda item: sum(item[1].values())):
        if (size := sum(files.values())) <= room and len(taken) + len(files) <= MOST_FILES:
            taken, room = [*taken, *files], room - size
        else:
            left[name] = size
    return sorted(taken), left


def _files(root: Path, name: str) -> list[tuple[str, int]]:
    """The regular files at a path, by their own path, each with its size. Links and made folders are passed over."""
    if not name.endswith("/"):
        path = root / name
        return [(name, path.stat().st_size)] if path.is_file() and not path.is_symlink() else []
    found = []
    for folder, folders, files in os.walk(root / name):
        folders[:] = [entry for entry in folders if entry.casefold() not in MADE]
        for path in (Path(folder, entry) for entry in files if not MADE_FILES.search(entry)):
            if path.is_file() and not path.is_symlink():
                found.append((path.relative_to(root).as_posix(), path.stat().st_size))
    return found


def make(root: Path, own: Collection[str], folder: Path) -> dict[str, Any]:
    """Copy them before the first session. Returns their names, and what was too much."""
    taken, left = ignored(root, own)
    for name in taken:
        (folder / FOLDER / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / name, folder / FOLDER / name)
    return {"taken": taken, "left": sorted(left)}


def changed(root: Path, folder: Path, taken: Collection[str]) -> list[dict[str, str]]:
    """Which of them are not what they were, and where the copy from before the run is."""
    found = []
    for name in taken:
        path, copy = root / name, folder / FOLDER / name
        if copy.is_file() and not (path.is_file() and filecmp.cmp(path, copy, shallow=False)):
            found.append({"path": name, "how": "changed" if path.exists() else "is gone", "copy": str(copy)})
    return found
