"""Choose what a run builds next, notice when that goes nowhere, and leave the user a question instead of trying on."""
from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
import re
from typing import Any, NamedTuple

from ..checks import mutable_inputs as _mutable_inputs
from ..checks import red_runs as _red_runs
from ..checks import verification as _verification
from ..core import output as _output
from ..core import storage as _storage
from ..implement import state as _state
from ..implement import state_first as _state_first
from ..project import ledger as _ledger
from ..project import questions as _questions

RULED = ("blocked", "disputed")
SUITE = "integration"  # What the receipts call a unit's whole suite, which runs once every section is recorded.
AGAIN = {"answer": "Try again with a fresh session.", "changes": "It starts from the last commit and knows what failed."}


class Step(NamedTuple):
    """What the ledger says comes next: a unit's step, one of the project itself, or that nothing is left to do."""
    unit: str | None
    action: str
    done: str | None = None  # `complete`, or `waiting` when every unit left needs an answer.


class Standing(NamedTuple):
    """How far a unit is, or the project where the step is its own."""
    state: str
    recorded: list[str]
    left: dict[str, str]  # Each section that is not recorded, and how it stands.
    asked: list[str]
    mark: str  # The same whenever the unit stands exactly here.


def choose(project: Path) -> Step:
    """The ledger's own next step, so that a run and a person who asks `status` go on in the same place."""
    found = _ledger.project_ledger(project)
    action = found["next_action"]
    for start, done in (("project complete", "complete"), ("ask the user: ", "waiting")):
        if action.startswith(start):
            return Step(None, action, done)
    named = {match.start(): row["unit"] for row in found["ledger"]["units"] if not action.startswith("repair the project")
             and (match := re.search(rf"(?<![\w-]){re.escape(row['unit'])}(?![\w-])", action))}
    return Step(named[min(named)] if named else None, action)


def standing(project: Path, name: str | None) -> Standing:
    questions = _questions.load(project)
    if name is None:
        return Standing("project", [], {}, sorted(questions), _mutable_inputs.digest([choose(project).action]))
    unit = _ledger.read_unit(project / name)
    asked = sorted(key for key, question in questions.items() if any(held.partition("/")[0] == name for held in question["blocks"]))
    counted = [unit.state, unit.finished, {section: [entry["status"], entry["state"]] for section, entry in unit.sections.items()},
               [key for key in asked if questions[key]["state"] == "open"], _begun(project / name, unit.state)]
    return Standing("done" if unit.finished else unit.state,
                    [section for section, entry in unit.sections.items() if entry["status"] == "recorded"],
                    {section: entry["status"] for section, entry in unit.sections.items() if entry["status"] != "recorded"},
                    asked, _mutable_inputs.digest(counted))


def _begun(unit_dir: Path, state: str) -> Any:
    """What a unit has so far that its state does not say: a plan's documents before it is admitted, or how far a Direct
    or state-first build is by its own record."""
    if state == "planning":
        return sorted(path.relative_to(unit_dir).as_posix() for path in unit_dir.rglob("*.md"))
    if state != "untracked":
        return None
    saved = _storage.load_json(unit_dir / _state_first.STATUS)
    rows, final = saved.get("sections") or {}, saved.get("final") or {}
    return [{name: row.get("state") for name, row in rows.items()}, len(saved.get("reds") or ()), final.get("outcome"),
            bool(saved.get("review"))]


def tried(standing: Standing) -> list[str]:
    """The sections a session can still work on, or the unit's whole suite once none is left."""
    if standing.left:
        return [name for name, status in standing.left.items() if status not in (*RULED, _questions.WAITING)]
    return [] if standing.state == "done" else [SUITE]


def proven(root: Path, unit_dir: Path) -> set[str]:
    """The files of the checkout that the unit's recorded sections were proven with."""
    found = set()
    for record in _state.load_implementation_state(unit_dir)["completed_sections"].values():
        snapshot = record.get("input_snapshot") or {}
        named = {*(snapshot.get("code") or {}), *(record.get("files_changed") or ()), *(record.get("test_files") or ())}
        paths = (Path(snapshot.get("target_dir") or root, name) for name in named)
        found |= {path.relative_to(root).as_posix() for path in paths if path.is_relative_to(root)}
    return found


def _receipts(unit_dir: Path, sections: Collection[str]) -> dict[str, list[dict[str, Any]]]:
    """Each section's captured checks that say something about the code, oldest first."""
    return {name: [receipt for receipt in _red_runs._receipts(unit_dir, name)
                   if receipt.get("outcome") == "passed" or _verification.no_verdict(receipt) is None] for name in sections}


def _command(receipt: dict[str, Any]) -> str:
    return _output.pretty_command(receipt["command"])


def _ended(receipt: dict[str, Any]) -> str:
    return str(receipt.get("finished_at") or receipt.get("completed_at") or "")


def failing(unit_dir: Path, sections: Collection[str]) -> dict[str, dict[str, str]]:
    """The check that each of these sections last ended with, where it failed. `mark` is the same when it fails the same
    way again: numbers, such as times and line numbers, do not count."""
    found = {}
    for name, receipts in _receipts(unit_dir, sections).items():
        if receipts and receipts[-1]["outcome"] != "passed":
            said = (receipts[-1].get("stdout_tail") or "") + (receipts[-1].get("stderr_tail") or "")
            found[name] = {"command": _command(receipts[-1]), "said": _last_words(said), "at": _ended(receipts[-1]),
                           "mark": _mutable_inputs.digest([_command(receipts[-1]), re.sub(r"0x[0-9a-f]+|\d+", "0", said)])}
    return found


def _last_words(said: str) -> str:
    """The line of a failed check that says most to a person: the last that names a failure, else the last one."""
    lines = [line.strip() for line in said.splitlines() if line.strip()]
    telling = [line for line in lines if re.search(r"fail|error|assert|expected", line, re.I)]
    return (telling or lines or ["it printed nothing"])[-1][:300]


def flipping(unit_dir: Path, sections: Collection[str], since: str) -> dict[str, str]:
    """The checks that failed since then though they had passed on the very same source, by section. The other way
    round says less: installing what a check needed changes no source."""
    found = {}
    for name, receipts in _receipts(unit_dir, sections).items():
        passed = set()
        for receipt in receipts:
            run = (_command(receipt), receipt["snapshot"]["source_digest"])
            if receipt["outcome"] == "passed":
                passed.add(run)
            elif run in passed and _ended(receipt) >= since:
                found[name] = run[0]
    return found


def _ask(project: Path, name: str, kind: str, text: str, held: str, options: list[dict[str, str]]) -> str:
    _questions.save(project, {"name": name, "kind": kind, "topic": kind, "question": text, "options": options, "requirements": [],
                              "blocks": [held], "state": "open", "asked_at": _storage.now_iso(), "answer": None})
    return name


def park(project: Path, unit: str, why: str) -> str:
    """Hold back a unit that got nowhere until the user says how to go on. Returns the question's name."""
    return _ask(project, f"{unit.lower()}-stuck", "stuck", f"{unit} got stuck: {why} How should it go on?", unit, [AGAIN])


def rulings(project: Path, unit: str, *, new: bool) -> list[str]:
    """Ask about each section that a session ended blocked or disputed. After a session, that includes one the user
    has ruled on before: it could not go on with the answer. `new` asks only about those never asked about."""
    unit_dir, asked = project / unit, []
    entries = {name: entry["status"] for name, entry in _ledger.read_unit(unit_dir).sections.items() if entry["status"] in RULED}
    for section, found in _state.unproven_sections(unit_dir, entries).items():
        name = f"{unit}-{section.removeprefix('section-')}".lower()
        if not (new and name in _questions.load(project)):
            asked.append(_ask(project, name, "ruling", f"{unit}'s {section} is {found['outcome']}: {found['reason']} How should it go on?",
                              f"{unit}/{section}", []))
    return asked
