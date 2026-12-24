"""Copies of what Git could not bring back: the files it ignores, such as a local database, an order book or `.env`."""
from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
import filecmp
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import time
from typing import Any

from ..changes import provenance as _provenance
from ..core import policy as _policy
from ..core import tool_files as _tool_files
from ..undo import undo_save as _undo_save

FOLDER = "copies"
MOST_BYTES, MOST_FILES = 200 * 1024 * 1024, 2000
# What tools write and can write again.
MADE = frozenset({
    *_tool_files.CACHE_DIRECTORIES, "node_modules", "bower_components", ".venv", "venv", "site-packages", ".tox", ".nox", ".eggs",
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
    for name in sorted(filter(None, listed.split("\0"))):  # Git names a folder and what is in it, the folder first here.
        if (name != "./" and not _made(name) and not any(name.rstrip("/") == path or name.startswith(f"{path}/") for path in own)
                and not any(name.startswith(folder) for folder in found if folder.endswith("/"))):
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
    """Copy them before the first session, into a folder of this run's own: the user may still need what an earlier run copied.
    Returns their names, what was too much, and that folder."""
    _tidy(root, folder / FOLDER)
    taken, left = ignored(root, own)
    (folder / FOLDER).mkdir(parents=True, exist_ok=True)
    place = Path(tempfile.mkdtemp(prefix=f"{datetime.now():%Y-%m-%d}-", dir=folder / FOLDER))
    for name in taken:
        (place / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / name, place / name)
    return {"taken": taken, "left": sorted(left), "folder": str(place)}


def _tidy(root: Path, folder: Path) -> None:
    """Drop the copies of each earlier run of which nothing has changed since, or that are as old as undo's oldest states."""
    for place in folder.iterdir() if folder.is_dir() else ():
        names = [path.relative_to(place).as_posix() for path in place.rglob("*") if path.is_file()]
        if time.time() - place.stat().st_mtime > _undo_save.KEEP_DAYS * 86400 or not changed(root, place, names):
            shutil.rmtree(place, ignore_errors=True)  # What cannot go now is looked at again by the next run.


def changed(root: Path, place: Path, taken: Collection[str]) -> list[dict[str, str]]:
    """Which of them are not what they were, and where the copy from before the run is."""
    found = []
    for name in taken:
        path, copy = root / name, place / name
        if copy.is_file() and not (path.is_file() and filecmp.cmp(path, copy, shallow=False)):
            found.append({"path": name, "how": "changed" if path.exists() else "is gone", "copy": str(copy)})
    return found
