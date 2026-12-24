"""Keep the questions only the user can answer beside the work they are about, and hold back what depends on them.

Each question is a file of its own that travels with the project in Git, so an answer reaches every checkout and two
branches that ask at once do not collide. Everything that no open question names goes on.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from ..core import policy as _policy
from ..core import storage as _storage

FOLDER = ".zagrosi-project/questions"
WAITING = "waiting"  # How a section held back by an open question shows among the blocked ones.
WHOLE = "."  # What a question about a plan on its own holds back when it names no section.


class Place(NamedTuple):
    """Where the questions about a plan or a project are kept: the project's folder, or that of a plan on its own."""
    root: Path
    unit: str | None = None  # The project's unit the path led to.

    @property
    def folder(self) -> Path:
        return self.root / FOLDER

    @property
    def project(self) -> bool:
        return _storage.has_record(self.root / "project-manifest.md")

    def plan(self, unit: str | None) -> Path:
        return self.root / unit if unit else self.root


def place(path: Path) -> Place:
    folder = _storage.resolve_path(path)
    if not folder.is_dir():
        folder = folder.parent
    if folder.name == "sections":
        folder = folder.parent
    if not _storage.has_record(folder / "project-manifest.md") and _storage.has_record(folder.parent / "project-manifest.md"):
        return Place(folder.parent, folder.name)
    return Place(folder)


def load(root: Path) -> dict[str, dict[str, Any]]:
    """Every question here by name. One that cannot be read is an error: it may hold something back."""
    found = {}
    for path in _storage.entries(root / FOLDER, "*.json"):
        question = _storage.load_json(path)
        if not isinstance(question, dict) or question.get("name") != path.stem or question.get("state") not in ("open", "assumed", "answered"):
            raise ValueError(f"{path} is not a question {_policy.PRODUCT} saved: restore it from Git.")
        found[path.stem] = question
    return found


def save(root: Path, question: dict[str, Any]) -> Path:
    path = root / FOLDER / f"{question['name']}.json"
    _storage.write_json(path, question)
    return path


def unanswered(root: Path) -> list[dict[str, Any]]:
    return [question for question in load(root).values() if question["state"] == "open"]


def _names(question: Mapping[str, Any], unit: str | None, section: str) -> bool:
    return any(held in ((unit, f"{unit}/{section}") if unit else (WHOLE, section)) for held in question["blocks"])


def waiting(planning_dir: Path, sections: Iterable[str]) -> dict[str, dict[str, Any]]:
    """The sections that an open question names, as entries like those of blocked ones."""
    here, sections = place(planning_dir), list(sections)
    try:
        questions = unanswered(here.root)
    except (OSError, ValueError) as exc:  # It could name any of them.
        return {section: {"outcome": WAITING, "reason": str(exc), "evidence": None} for section in sections}
    return {section: {"outcome": WAITING, "evidence": None, "question": question["name"],
                      "reason": f"the user has yet to answer `{question['name']}`: {question['question']}"}
            for question in reversed(questions) for section in sections if _names(question, here.unit, section)}


def holding(root: Path, unit: str | None, left: Mapping[str, Collection[str]]) -> list[str]:
    """The open questions without whose answers nothing in a unit can go on. `left` holds its unfinished sections and
    what each depends on."""
    questions = unanswered(root)
    if whole := [question["name"] for question in questions if (unit or WHOLE) in question["blocks"]]:
        return whole
    named = {section: question["name"] for question in questions for section in left if _names(question, unit, section)}
    held = set(named)
    while more := {section for section, needs in left.items() if section not in held and held.intersection(needs)}:
        held |= more
    return sorted(set(named.values())) if left and held == set(left) else []
