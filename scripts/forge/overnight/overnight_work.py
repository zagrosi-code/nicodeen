"""Deal with what a session leaves in the checkout: judge it, commit what is whole, and keep the rest for its unit.

Before anything is moved, the run's state says where it goes, so that a run killed at any point still knows.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
import re
from typing import Any

from ..core import storage as _storage
from ..core import wording as _wording
from ..project import questions as _questions
from . import overnight_commits as _commits
from . import overnight_state as _state
from . import overnight_tree as _tree
from . import overnight_units as _units
from . import unattended as _unattended
from .overnight_units import Step

SAID = 4000
# How a session ended when its own unit may be to blame; after any other ending the same step is simply tried again.
JUDGED = ("finished", "budget", "hung", "cut")
# A commit's title in a session's last message, with the marks of Markdown around the line, or around its first word alone.
COMMIT = re.compile(r"^[^\w\n]*?([*_`]*)Commit:(?:\1[^\S\n]*(.+?)|[^\S\n]*(.+?)\1)[^\S\n]*$", re.M)
QUOTED = re.compile(r"([*_`\"']+|[“‘«])((?:(?!\1).)+)(?:\1|[”’»])")


class Work:
    """A checkout on which the sessions of one run follow each other, and how far they are."""

    def __init__(self, root: Path, project: Path, folder: Path, state: dict[str, Any]):
        self.root, self.project, self.folder, self.state = root, project, folder, state
        self.asked, self.rounds, self.never = state["asked"], state["rounds"], _state.unsaved(state)
        self.aside = state["aside"].setdefault(self.asked["project"], {})  # By unit.

    def save(self) -> None:
        _storage.write_json(self.folder / _unattended.STATE, self.state)

    def commit(self, message: str, also: Collection[str] | None = None, project: Path | None = None, records: bool = True) -> None:
        """Commit everything, or a project's own `records` and `also` some other files. Where Git refuses, as when a hook runs
        tests that an unfinished file breaks, the run goes on: the next session hears of it, and a later commit takes it along."""
        part = project or self.project if records and also is not None else None
        refused = _tree.commit(self.root, message, part, also, self.never)
        if refused and also is None and (others := self._others()):  # What it refused before may be all that it minds.
            _tree.commit(self.root, message, never=[*self.never, *others])
        if refused or not self._whole():
            self.state["git_refused"] = _wording.printable_text(" ".join(refused.split()))[-SAID:] if refused else None

    def commit_rest(self) -> None:
        """Try again what Git refused: what it minded may be gone."""
        if self.state["git_refused"]:
            self.commit("chore: keep what Git refused before", self._whole())

    def _others(self) -> set[str]:
        """What stood here uncommitted when the unit that is not done yet began: another one built it, and Git refused it."""
        others = self.state["others"]
        return {*others["names"]} - _tree.committed(self.root, others["at"], others["names"])

    def _unfinished(self) -> list[str]:
        """What the unit that is not done yet changed here."""
        if self.state["unfinished"] is None:
            return []
        others = self._others()
        return [name for name in _tree.dirty(self.root, self.project, [*self.never, *_tree.settings(self.root)]) if name not in others]

    def _whole(self) -> list[str]:
        """What belongs into a commit, since no unfinished unit left it."""
        unfinished = {*self._unfinished()}
        return [name for name in _tree.dirty(self.root, None, self.never) if name not in unfinished]

    def _proven(self, unit: str | None, names: Collection[str], unsure: bool = False) -> set[str]:
        """Which of these files some section was recorded with. That is true of all that stood here when this unit's last one was,
        but for what only its other sections plan: a test that cannot pass yet can stand here before the code it is for. The
        `unsure` ones, of which nobody can tell whether they changed since, only where they are asked for."""
        found = _units.proven(self.root, self.project, names)
        with suppress(OSError, ValueError):  # Records that cannot be read prove nothing.
            if unit and (at := _units.checked_at(self.project, unit)):
                later = _units.unbuilt(self.project, unit, _units.standing(self.project, unit), names)
                found |= {name for name in names if name not in later and not _tree.touched(self.root / name, at, surely=unsure)}
        return found

    def begin(self, unit: str | None) -> bool:
        """Tell what the next session finds here from what it will change. Returns whether it goes on from unfinished work."""
        if (left := self.state["unfinished"]) and left != unit:  # An answer can send a run to another unit.
            self.make_room(left)
        if fresh := self.state["unfinished"] is None:
            self.state["others"] = {"at": _tree.tip(self.root)[1], "names": _tree.dirty(self.root, self.project, self.never)}
        self.state["unfinished"] = unit
        return not fresh

    def notes(self, step: Step) -> Iterator[str]:
        """What a fresh session has to know that neither the ledger nor the plan says."""
        if (refused := self.state["git_refused"]) and self._whole():
            yield f"What sessions before this one changed is not all committed, since Git refused that: {refused[:1000]}"
        if self._unfinished():
            yield "The session before this one left unfinished changes here: see `git status`, and go on from them."
        for name, question in _questions.load(self.project).items():
            if question["state"] == "answered" and step.unit in _questions.units(question["blocks"]):
                yield f"The user was asked about {name}: “{question['question']}” Their answer: “{question['answer']['text']}”"
        for aside, back in _tree.ways_back(self.root, self.aside.get(step.unit, ())):
            yield from self._told(aside, back)
        yield from _commits.notes(self.root, self.state["unproven"], self.project, step.unit, commits=self.asked["host"] != "codex")
        if step.unit:
            with suppress(OSError, ValueError):  # Records that cannot be read, which the ledger's own step says.
                standing = _units.standing(self.project, step.unit)
                for name, failed in _units.failing(self.project / step.unit, _units.tried(standing)).items():
                    yield f"{name} last failed `{failed['command']}`: {failed['said']}"

    def _told(self, aside: Mapping[str, Any], back: Mapping[str, Any]) -> Iterator[str]:
        """Where a session finds what one before it had to leave, and how it gets that back."""
        if self.asked["host"] == "codex" and (back["command"] or back["look"]):  # Its sandbox closes Git's folder to `undo`.
            gone = _tree.lay_out(self.root, aside, place := self.folder / _state.ASIDE / str(aside["state"]))
            since = f", but by hand where a file changed here since: {_wording.some(back['since'])}" if back["since"] else ""
            yield (f"What a session left unfinished here is set aside in {place}, each file under its own path. Copy over what you want "
                   f"to go on from{since}." + (f" It had deleted {_wording.some(gone)}." if gone else ""))
            return
        if back["command"]:
            here = [name for name in back["files"] if name not in back["since"]]
            yield (f"What a session left unfinished here is set aside: {_wording.some(here)}. Bring it back if you want to go on from "
                   f"it: {back['command']}")
        if back["look"]:
            yield (f"Of what is set aside, {_wording.some(back['since'])} changed here since, so take over by hand what is still "
                   f"missing. To see it: {back['look']}")

    def judge(self, entry: dict[str, Any], before: _units.Standing, commits: Sequence[Mapping[str, Any]] = ()) -> None:
        """What a session brought its unit, and what of its own `commits` nothing proves. One that gets nowhere is left to the user."""
        unit, after = entry["unit"], _units.standing(self.project, entry["unit"])
        entry.update(now=after.mark, state=after.state, asked=[name for name in after.asked if name not in before.asked],
                     recorded=[name for name in after.recorded if name not in before.recorded])
        self._name(unit, commits, done=after.state == "done")
        if unit is None:
            return
        # What it was told of is done with once that is back, or the unit done: nobody can tell here what it took over by hand.
        _put(self.aside, unit, [aside for aside in self.aside.get(unit, ()) if aside["state"] not in entry["told"]
                                or after.state != "done" and _tree.missing(self.root, aside)])
        by = f"session {entry['number']} of the run that began at {self.state['started_at']} from {self.state['from']}"
        try:
            entry["ruled"] = _units.rulings(self.project, unit, entry["started_at"], by)
            verdict = {"stuck": None}
            if entry["how"] in JUDGED:
                verdict = _units.verdict(self.project / unit, entry, self.rounds[:-1], before, after)
        except (OSError, ValueError) as exc:  # Its own records; the other units go on.
            verdict = {"stuck": f"its records cannot be read: {exc}."}
        why = verdict.pop("stuck")
        entry.update(verdict, asked=list(dict.fromkeys([*entry["asked"], *entry.get("ruled", ())])))
        if why:
            if left := _commits.unproven(self.root, self.state["unproven"], self.project).get((self.asked["project"], unit)):
                why += f" What is committed of it stays on the branch, though nothing proves it: {_commits.listed(left['commits'])}."
            entry["parked"] = _units.park(self.project, unit, why, by)

    def _name(self, unit: str | None, commits: Iterable[Mapping[str, Any]], done: bool = False) -> None:
        """Hold on to what these commits and earlier ones brought a unit though nothing proves it: nothing once it is done. Without
        one, the step was about the project's records, and what stood here before was another's."""
        key, known = (self.asked["project"], unit), {row["commit"] for row in self.state["unproven"]}
        rows: list[dict[str, Any]] = [*self.state["unproven"], *(
            {"project": key[0], "unit": unit, **commit} for commit in commits
            if commit["commit"] not in known)]  # A run that was cut off right after this comes by here again.
        names = {name for row in rows if (row["project"], row["unit"]) == key for name in row["files"]}
        self.state["unproven"] = _commits.without(rows, key, names if done else (
            _tree.within(self.root, names, _tree.own(self.root, self.project)) | self._proven(unit, names)
            | (set() if unit else {*self.state["others"]["names"]})))

    def keep(self, entry: Mapping[str, Any]) -> None:
        """Commit what a session built. Unfinished work stays for the unit's next session, unless another unit goes on first."""
        unit, step = entry["unit"], _units.choose(self.project)
        if unit is None:
            self._commit_named(None, _message(entry))
            return
        done, stuck, names = entry["state"] == "done", entry.get("parked") or entry.get("ruled"), self._unfinished()
        whole = done or entry["how"] == "finished" and not stuck and not _units.halfway(
            self.project, unit, _units.standing(self.project, unit), names)
        if not whole and (stuck or step.done or step.unit not in (None, unit)):
            self.make_room(unit)
        elif not whole and entry["how"] != "finished" and not entry["recorded"]:
            return
        self.commit(f"docs: ask how {unit} should go on" if entry.get("parked") else _message(entry),
                    None if whole else self._proven(unit, names))
        if done or not self._unfinished():
            self.state["unfinished"] = None

    def make_room(self, unit: str) -> None:
        """Set aside what a unit left unfinished: a check that fails for this one would fail for each that goes on. Its next
        session hears where it is. Two things are committed and named instead, unless Git refuses that: a file of which nobody can
        tell whether it changed since the check, since proven code may need it, and what cannot go back to what it was, since a
        file that Git ignores is in the way."""
        names = self._unfinished()
        if unsure := self._proven(unit, names, unsure=True) - self._proven(unit, names):
            self._commit_named(unit, f"chore: keep what may have changed since the last check of {unit}", unsure)
            names = self._unfinished()
        proven = self._proven(unit, names)
        if aside := _tree.saved(self.root, f"what {unit} left unfinished", [name for name in names if name not in proven]):
            self.aside.setdefault(unit, []).append(aside)
            self.save()  # Before anything goes: a run that is killed right here knows where it all is.
            _tree.clear(self.root, aside["files"])
            if stays := {*aside["files"]} & {*self._unfinished()}:
                self._commit_named(unit, f"chore: keep what {unit} changed where Git ignores a file now", stays)
        self.state["unfinished"] = None

    def _commit_named(self, unit: str | None, message: str, names: Collection[str] | None = None) -> None:
        """Commit everything, or only these files, and name it as work that nothing proves."""
        before = _tree.tip(self.root)[1]
        self.commit(message, names, records=False)
        self._name(unit, _commits.made(self.root, before))


def _put(rows: dict[str, list[dict[str, Any]]], unit: str, left: list[dict[str, Any]]) -> None:
    if left:
        rows[unit] = left
    else:
        rows.pop(unit, None)


def _message(entry: Mapping[str, Any]) -> str:
    """What to call the work a session left uncommitted: its own words, where it gave some."""
    for found in reversed([*COMMIT.finditer(entry["said"])]):
        said = found[2] or found[3]
        said = quoted[2] if (quoted := QUOTED.fullmatch(said)) else said
        if " " in said:  # One word, such as “none” or a commit's number, is no message.
            return said
    return f"chore: keep what the session on {entry['unit'] or 'the project'} left uncommitted"
