"""Keep what was read of a repository's issues, in this checkout and out of Git: the list, its verdicts, and what private issues say."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

from ..changes import provenance as _provenance
from ..core import policy as _policy
from ..core import storage as _storage
from . import issue_reader as _issue_reader
from . import issue_text as _issue_text

Kept = dict[str, Any]


def shelf(root: Path, place: _issue_reader.Place) -> Path:
    """The file that holds one repository's issues."""
    return _folder(root) / ("~".join(place).lower() + ".json")


def _folder(root: Path) -> Path:
    try:
        root = _provenance.repo_root(root)
    except ValueError:  # Outside Git, the folder itself keeps them.
        pass
    return Path(_storage.ignored_folder(str(root / _policy.STATE_DIRS[0]), "issues"))


def load(path: Path) -> Kept:
    kept = _storage.load_json(path) if path.exists() else None
    return kept if kept and kept.get("version") == 1 else {
        "version": 1, "numbers": [], "open": 0, "labels": [], "most": 0, "issues": {}, "closed": [], "verdicts": [], "private": {}}


def change(path: Path, mutator: Callable[[Kept], None]) -> Kept:
    with _storage.file_lock(path):
        kept = load(path)
        mutator(kept)
        _storage.write_json(path, kept)
    return kept


def whole(root: Path, place: _issue_reader.Place, about: dict[str, Any], number: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """An issue and the whole text of each of its parts."""
    issue = _issue_reader.thread(place, number)
    parts = _issue_text.parts(issue, _issue_reader.writers(place, about, [issue, *issue["comments"]]))
    if about["visibility"] != "PUBLIC":
        change(shelf(root, place), lambda kept: hold_back(kept, f"{about['nameWithOwner']}#{number}", [issue["title"], *(part["text"] for part in parts)]))
    return issue, parts


def hold_back(kept: Kept, name: str, texts: Iterable[str]) -> None:
    """Remember what a private issue says, so that a draft which repeats it goes to no public place."""
    kept["private"][name] = list(dict.fromkeys([*kept["private"].get(name, ()), *texts]))


def held_back(root: Path) -> Iterator[tuple[str, list[str]]]:
    """Every private issue that was read here, with what it says. The skill keeps verdicts and drafts in the same folder."""
    for path in sorted(_folder(root).glob("*~*~*.json")):
        yield from load(path)["private"].items()
