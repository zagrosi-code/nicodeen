"""Keep what was read of a repository's issues, in this checkout and out of Git: the list, its verdicts, what was shown and sent, and what is private."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

from ..changes import provenance as _provenance
from ..core import policy as _policy
from ..core import storage as _storage
from ..core import wording as _wording
from . import issue_reader as _issue_reader
from . import issue_text as _issue_text

Kept = dict[str, Any]


def shelf(root: Path, place: _issue_reader.Place) -> Path:
    """The file that holds one repository's issues."""
    return folder(root) / ("~".join(place).lower() + ".json")


def folder(root: Path) -> Path:
    try:
        root = _provenance.repo_root(root)
    except ValueError:  # Outside Git, the folder itself keeps them.
        pass
    return Path(_storage.ignored_folder(str(root / _policy.STATE_DIRS[0]), "issues"))


def load(path: Path) -> Kept:
    kept = _storage.load_json(path) if path.exists() else {}
    return {"version": 1, "numbers": [], "open": 0, "labels": [], "most": 0, "issues": {}, "closed": [], "verdicts": [], "read": {}, "seen": {}, "sent": {},
            "private": {}} | (kept if kept.get("version") == 1 else {})


def change(path: Path, mutator: Callable[[Kept], None]) -> Kept:
    with _storage.file_lock(path):
        kept = load(path)
        mutator(kept)
        _storage.write_json(path, kept)
    return kept


def whole(root: Path, place: _issue_reader.Place, about: dict[str, Any], number: int, *, shown: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """An issue and the whole text of each of its parts, which `shown` says the agent gets to read now."""
    issue = _issue_reader.thread(place, number)
    parts = _issue_text.parts(issue, _issue_reader.writers(place, about, [issue, *issue["comments"]]))

    def put(kept: Kept) -> None:
        kept["read"][str(number)] = [issue["updatedAt"], issue["comment_count"], _issue_text.says(issue, parts)]
        if shown:
            show(kept, number, issue["title"], parts)
        if about["visibility"] != "PUBLIC":
            hold_back(kept, f"{about['nameWithOwner']}#{number}", [issue["title"], *(part["text"] for part in parts)])

    change(shelf(root, place), put)
    return issue, parts


def show(kept: Kept, number: int, title: str, parts: list[dict[str, Any]]) -> None:
    """Remember what was shown of an issue, so that a change before a plan is tied to it is noticed."""
    seen = kept["seen"].setdefault(str(number), {"parts": {}})
    seen["title"] = _wording.brief(title, _issue_text.TITLE)
    seen["parts"] |= {part["url"]: [part["at"], part["sha256"]] for part in parts}


def moved(root: Path, place: _issue_reader.Place, number: int, title: str, parts: list[dict[str, Any]]) -> bool:
    """Whether an issue says something else than what was shown of it here: another title, an edited part, or a new one whose author counts."""
    kept = load(shelf(root, place))
    if (seen := kept["seen"].get(str(number))) is None:
        return False
    was, newest = seen["parts"], max(at for at, _ in seen["parts"].values())
    return _wording.brief(title, _issue_text.TITLE) != seen["title"] or any(
        was[part["url"]][1] != part["sha256"] if part["url"] in was else part["counts"] and part["at"] > newest and not sent(kept, part) for part in parts)


def sent(kept: Kept, part: dict[str, Any]) -> bool:
    """Whether a comment went out from here, on the user's word: it tells them nothing new."""
    return part["url"].partition("#")[2] in {url.partition("#")[2] for url in kept["sent"].values() if "#" in url}


def hold_back(kept: Kept, name: str, texts: Iterable[str]) -> None:
    """Remember what a private issue says, so that a draft which repeats it goes to no public place."""
    kept["private"][name] = list(dict.fromkeys([*kept["private"].get(name, ()), *texts]))


def held_back(root: Path) -> Iterator[tuple[str, list[str]]]:
    """Every private issue that was read here, with what it says. The skill keeps verdicts and drafts in the same folder."""
    for path in sorted(folder(root).glob("*~*~*.json")):
        yield from load(path)["private"].items()


def stay_private(names: list[str], within: Path, *files: Path) -> None:
    """Refuse to write what private issues say into a folder that Git would carry to a place that may be public."""
    tops = set()
    for path in (within / "any page", *files):
        try:
            top = _provenance.repo_root(next(parent for parent in path.parents if parent.is_dir()))
        except ValueError:  # Git holds nothing outside a repository.
            continue
        if _provenance.git(top, "check-ignore", "-q", str(path), check=False) is None or _provenance.git(top, "ls-files", "--", str(within), check=False):
            tops.add(top)
    if public := next((name for top in sorted(tops) for name, private in _issue_reader.beside(top) if private is not True), None):
        raise ValueError(f"{', '.join(names)} {'is' if len(names) == 1 else 'are'} private, and Git would carry {within} to {public}, which may be public. Use a folder that Git "
                         "leaves out: name it in .gitignore, and take what Git holds of it already out with `git rm --cached`. Name the issue in no commit, branch or pull request.")
