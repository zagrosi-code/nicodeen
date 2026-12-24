"""Take the user's answer into the brief and the specs it is about, so that only what it changes is built again."""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
import re
from typing import Any

from ..core import markdown as _markdown
from ..core import output as _output
from ..core import storage as _storage
from ..overnight import unattended as _unattended
from ..plan import context as _context
from ..plan import decisions as _decisions
from ..plan import validation as _validation
from . import brief as _brief
from . import ledger as _ledger
from . import projects as _projects
from . import question_cli as _question_cli
from . import questions as _questions

HEADING = "## Answers"  # In the brief, over every line that came from an answer.
SAID = re.compile(r"\(([a-z0-9-]+), answered \d{4}-\d\d-\d\d\)\s*$")  # What such a line ends with.
CHOSEN = ("choice", "decision")  # The kinds whose answer is a requirement's; what others say goes to the next session.


def _replaced(text: str, line: str) -> str | None:
    """The text with this answer in place of an earlier one to the same question, if it has one."""
    rows, names = text.split("\n"), SAID.findall(line)
    earlier = next((index for index, row in enumerate(rows) if SAID.findall(row) == names), None)
    return None if earlier is None else "\n".join([*rows[:earlier], line, *rows[earlier + 1:]])


def _inserted(text: str, line: str, at: int | None) -> str:
    """The text with an answer as a block of its own before line `at`, counted from one, or at the end."""
    rows = text.split("\n")
    index = len(rows) if at is None else at - 1
    while index and not rows[index - 1].strip():
        index -= 1
    above = [] if index and SAID.search(rows[index - 1]) else [""] if index else []
    return "\n".join([*rows[:index], *above, line, *(rows[index:] or [""])])


def _in_brief(text: str, line: str) -> str:
    if (again := _replaced(text, line)) is not None:
        return again
    rows = text.split("\n")
    if HEADING not in rows:
        return _inserted(f"{text.rstrip()}\n\n{HEADING}\n", line, None)
    later = range(rows.index(HEADING) + 1, len(rows))
    return _inserted(text, line, next((index + 1 for index in later if _markdown.atx_heading(rows[index])), None))


def _in_spec(text: str, line: str, ids: Iterable[str]) -> str:
    """Beside what the spec says about these requirements: at the end of the last part that names one."""
    if (again := _replaced(text, line)) is not None:
        return again
    blocks = _context.context_blocks(text)
    last = max((index for index, (_, _, named) in enumerate(blocks) if named.intersection(ids)), default=len(blocks))
    return _inserted(text, line, next((start for start, body, _ in blocks[last + 1:]
                                       if _markdown.atx_heading(body.split("\n")[0])), None))


def _stated(text: str) -> Counter[tuple[str, frozenset[str]]]:
    return Counter((f"{passage.under}\n{passage.text}", passage.ids) for passage in _brief.passages(text))


def _blocks(text: str) -> Counter[tuple[str, frozenset[str]]]:
    return Counter((body, frozenset(ids)) for _, body, ids in _context.context_blocks(text))


def _edited(path: Path, line: str, ids: list[str], put: Callable[[str], str],
            parts: Callable[[str], Counter[tuple[str, frozenset[str]]]]) -> bytes:
    """The file with the answer, once every other part of it still reads as before: what a line means depends on what
    it stands under, and an open list, table or code block would take it in."""
    raw = path.read_bytes().decode("utf-8")
    text = raw.replace("\r\n", "\n")
    after = put(text)
    old, new = parts(text), parts(after)
    added, gone = new - old, old - new
    if (any(not SAID.search(said) for said, _ in gone) or added.total() > 1
            or any(not named >= set(ids) or not SAID.search(said) for said, named in added)):
        raise ValueError(f"In {path} the answer would change how something else reads. Add this line where it belongs, then answer "
                         f"again: {line}")
    return (after.replace("\n", "\r\n") if "\r\n" in raw else after).encode("utf-8")


@contextmanager
def _all_or_nothing(paths: Iterable[Path]) -> Iterator[None]:
    before = {path: path.read_bytes() if path.is_file() else None for path in paths}
    try:
        yield
    except BaseException:
        for path, content in before.items():
            if content is not None:
                _storage.write_bytes(path, content)
        raise


def _settle(root: Path, ids: list[str], ruling: str | None) -> None:
    """Take the new wording of these requirements for settled, as `project-settle` does."""
    manifest = _projects.read_manifest(root, [])
    if compared := _brief.compare(root, manifest):
        codes = [change.code for change in compared.changes if change.id in ids and not change.respecified]
        if codes:
            _brief.settle(root, manifest, codes, ruling, [])


def _built(unit_dir: Path, ids: list[str]) -> list[str]:
    """What a unit has made for these requirements: its sections past the plan, or all of a Direct or state-first one."""
    unit = _ledger.read_unit(unit_dir)
    if unit.state == "untracked":
        return [unit_dir.name]
    return [f"{unit_dir.name}/{name}" for name, entry in unit.sections.items()
            if entry["status"] not in ("pending", _questions.WAITING) and unit.covers[name].intersection(ids)]


def _statement(question: dict[str, Any], text: str) -> str:
    """The answer as it can stand in the brief, where nobody sees the question."""
    if any(option["answer"] == text for option in question["options"]):
        return text
    if question["kind"] != "decision":
        return f"{question['question']} {text}"
    return f"{text}{'' if text[-1] in '.!?' else '.'} Not: {question['question'].partition(': ')[2]}"


def _into_project(root: Path, question: dict[str, Any], text: str, confirmed: bool, day: str) -> list[str]:
    """Write the answer to the brief and to the specs of the units that own its requirements, and settle that change.
    Returns what has to be built again. A unit planned for the very answer given keeps its spec and all it built."""
    manifest = _projects.read_manifest(root, [])
    if manifest.source is None:
        raise ValueError(f"The project's brief is gone: name it as `source` in {root / 'project-manifest.md'}.")
    compared = _brief.compare(root, manifest)
    changing = {change.id for change in compared.changes if not change.respecified} if compared else set()
    owned = {unit: ids for unit, names in manifest.ownership.requirements.items()
             if (ids := [name for name in question["requirements"] if name in names])}
    planned = {unit: _ledger.read_unit(root / unit).state not in ("missing", "unplanned") for unit in owned}
    again, specs = [], {}

    def line(ids: list[str]) -> str:
        return f"- {', '.join(ids)}: {_statement(question, text)} ({question['name']}, answered {day})"

    ids = question["requirements"]
    said = _edited(manifest.source, line(ids), ids, lambda before: _in_brief(before, line(ids)), _stated)
    for unit, ids in owned.items():
        if not (confirmed and planned[unit]) and _storage.has_record(spec := root / unit / "spec.md"):
            specs[spec] = _edited(spec, line(ids), ids, lambda before, ids=ids: _in_spec(before, line(ids), ids), _blocks)
            again += _built(root / unit, ids)
    with _all_or_nothing([manifest.source, *specs, root / _brief.RECORD]):
        for path, content in ((manifest.source, said), *specs.items()):
            _storage.write_bytes(path, content)
        for unit, ids in owned.items():
            # A requirement whose wording the user changed as well stays open: its spec has yet to say that.
            if open_ids := [name for name in ids if name not in changing]:
                if root / unit / "spec.md" in specs:
                    _settle(root, open_ids, None)
                elif planned[unit]:
                    _settle(root, open_ids, f"{text} ({question['name']})")
    return again


def _into_plan(plan: Path, question: dict[str, Any], text: str, confirmed: bool, day: str) -> list[str]:
    """A plan on its own has no brief but its spec, which a section's record is held to."""
    if confirmed or not _storage.has_record(spec := plan / "spec.md"):
        return []
    ids = question["requirements"]
    built = [name.removeprefix(f"{plan.name}/") for name in _built(plan, ids)]
    line = f"- {', '.join(ids)}: {_statement(question, text)} ({question['name']}, answered {day})"
    _storage.write_bytes(spec, _edited(spec, line, ids, lambda before: _in_spec(before, line, ids), _blocks))
    return built


def take(root: Path, question: dict[str, Any], text: str) -> list[str]:
    """Take an answer in. Returns what has to be built again."""
    now, again = _storage.now_iso(), []
    if question["kind"] in CHOSEN and question["requirements"]:
        confirmed = question["state"] != "answered" and any(option["answer"] == text for option in question["options"][:1])
        into = _into_project if _questions.Place(root).project else _into_plan
        again = into(root, question, text, confirmed, now[:10])
    _questions.save(root, {**question, "state": "answered", "answer": {"text": text, "at": now}})
    return again


def _decision(here: _questions.Place, name: str) -> dict[str, Any]:
    """A decision the agent took by itself, as the question it did not ask."""
    units = [here.unit] if here.unit or not here.project else _projects.read_manifest(here.root, []).splits
    found = [(unit, logged[name][0]) for unit in units
             if name in (logged := _decisions.logged_rows(_validation.decision_records(here.plan(unit))))]
    if len(found) != 1:
        where = " and ".join(str(here.plan(unit)) for unit, _ in found)
        raise ValueError(f"{where} each have a {name}: name the one you mean with --path." if found else
                         f"No decision log of {here.root} has a {name}.")
    (unit, row), = found
    return {"name": "-".join(filter(None, (unit, name.lower()))), "kind": "decision", "topic": "decided for you",
            "question": f"{name}: {row['Decision']}", "options": [], "requirements": _markdown.requirement_ids(row["REQ"]),
            "blocks": [unit or _questions.WHOLE], "state": "assumed", "asked_at": _storage.now_iso(), "answer": None}


def _chosen(question: dict[str, Any], words: list[str]) -> str:
    """The answer a letter stands for, or the user's own words."""
    said, options = " ".join(" ".join(words).split()), question["options"]
    if len(said) == 1:
        letters = _question_cli.LETTERS[:len(options)]
        if said.lower() not in letters:
            raise ValueError(f"{question['name']} has " + (f"the answers {', '.join(letters)}" if letters else "no lettered answers")
                             + ": give one, or your own words.")
        return options[letters.index(said.lower())]["answer"]
    if not re.search(r"\w", said):
        raise ValueError("Answer with a letter, or in your own words.")
    if SAID.search(said):
        raise ValueError("Answer in your own words, without the note that ends an answer in the brief.")
    return said


def answer(args: argparse.Namespace) -> dict[str, Any]:
    here = _question_cli.find(args.path, args.name)
    if _decisions.DECISION_ID_RE.fullmatch(args.name.upper()):
        question = _decision(here, args.name.upper())
        question = _questions.load(here.root).get(question["name"], question)
    elif not (question := _questions.load(here.root).get(args.name)):
        raise ValueError(f"There is no question {args.name}. Those here: {', '.join(_questions.load(here.root)) or 'none'}.")
    text = _chosen(question, args.answer)
    if question["state"] == "answered" and question["answer"]["text"] == text:
        return {"answered": question["name"], "answer": text, "again": [], "next_action": "nothing: that was your answer already"}
    if folder := _unattended.running(here.root):
        _storage.write_json(folder / _unattended.ANSWERS / f"{question['name']}.json",
                            {"root": str(here.root), "question": question, "text": text})
        return {"answered": question["name"], "answer": text, "next_action": "the run that is going on takes it in after its current session"}
    again = take(here.root, question, text)
    return {"answered": question["name"], "answer": text, "again": again,
            "next_action": f"build again what follows from it: {', '.join(again)}" if again else "go on building: nothing built has to change"}


def _text(payload: dict[str, Any]) -> list[str]:
    if not payload["success"]:
        return [f"Error: {payload['error']}"]
    return [f"{payload['answered']}: {payload['answer']}", f"Next: {payload['next_action']}."]


def run(args: argparse.Namespace) -> int:
    try:
        payload = {"success": True, **answer(args)}
    except (OSError, ValueError) as exc:
        payload = {"success": False, "error": str(exc)}
    return _output.print_json(payload, 0 if payload["success"] else 1, text=_text)
