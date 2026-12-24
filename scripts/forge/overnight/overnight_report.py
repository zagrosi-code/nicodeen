"""One page for the user: what is built and how well proven, what waits for them, and what was decided for them."""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from ..changes import provenance as _provenance
from ..core import headless as _headless
from ..core import output as _output
from ..core import storage as _storage
from ..core.command_args import command
from ..guard import guardrails as _guardrails
from ..guard.guard_shell import GuardError
from ..implement import state as _state
from ..project import answers as _answers
from ..project import ledger as _ledger
from ..project import question_cli as _question_cli
from ..project import questions as _questions
from . import overnight_copies as _copies
from . import overnight_run as _overnight_run
from . import overnight_start as _overnight_start
from . import overnight_tree as _tree
from . import unattended as _unattended
from .overnight_guard import Night

PROOFS = {"proven": "a test failed before the change and passes now", "checked": "its check ran and passed",
          "claimed": "a session says so, and nothing was run"}
UNREAD = "its records cannot be read"
NOT_BUILT = {"changed": "to build again: you changed it", "failing": "its check fails now", "blocked": "blocked", "in-progress": "begun",
             "stale": "to check again: its files changed since", "uncovered": "no section builds it",
             "invalid": "to record again: its plan changed", "unreadable": UNREAD}
UNITS = {"missing": "not started", "unplanned": "not started", "planning": "being planned", "finishing": "last checks open",
         "unreadable": UNREAD}
ENDED = {"complete": "everything is built", "waiting": "everything left waits for your answer"}  # Else in the run's own words.
ROWS = 8  # In each part of the text, so that all of it stays one page; the JSON has every row.


def _proof(project: Path, row: Mapping[str, Any], finished: bool) -> str | None:
    """How well a requirement is proven, by the weakest of the sections that build it; None while it is not built."""
    if row["state"] == "untracked":  # A Direct or state-first unit: its suite covers it as a whole.
        return "checked" if finished else None
    if row["state"] not in ("verified", "unchecked"):
        return None
    records = _state.load_implementation_state(project / row["unit"])["completed_sections"]
    found = []
    for entry in row["sections"]:
        record = records.get(entry["section"]) or {}
        captured = (record.get("verification_result") or {}).get("source") == "captured"
        found.append("proven" if captured and record.get("red_run") else "checked" if captured else "claimed")
    return max(found, key=list(PROOFS).index, default=None)


def _units(project: Path, ledger: Mapping[str, Any]) -> list[dict[str, Any]]:
    found = []
    for unit in ledger["units"]:
        rows = [row for row in ledger["requirements"] if row["unit"] == unit["unit"]]
        finished = unit["state"] == "done" or bool(unit.get("finished"))
        sections = {entry["section"]: entry["status"] for row in rows for entry in row["sections"]}
        found.append({"unit": unit["unit"], "state": unit["state"], "finished": finished, "waits_for": unit.get("waits_for", []),
                      "sections": len(sections), "recorded": sum(status == "recorded" for status in sections.values()),
                      "requirements": [{"id": row["id"], "state": row["state"], "proof": _proof(project, row, finished)} for row in rows]})
    return found


def _decided(root: Path, project: Path, state: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """What the agent decided by itself: during the run, or all of it where there was none."""
    known = set(state["decided"]) if state else set()
    return [{"id": row["ID"], "unit": name.partition("/")[0], "requirements": row["REQ"], "decision": row["Decision"],
             "reversibility": row["Reversibility"], "decided_by": row["Decided by"], "why": row["Rationale"]}
            for name, row in _overnight_run.decided(project).items()
            if name not in known and (state or row["Decided by"] == "default")]


def _assumed(project: Path, questions: Mapping[str, Mapping[str, Any]], units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The questions the build went on without an answer to, and what another answer would build again."""
    owner = {row["id"]: unit["unit"] for unit in units for row in unit["requirements"]}
    return [{**question, "would_build_again": [name for unit in dict.fromkeys(filter(None, map(owner.get, question["requirements"])))
                                               for name in _answers._built(project / unit, question["requirements"])]}
            for question in questions.values() if question["state"] == "assumed"]


def _now(root: Path, folder: Path, state: Mapping[str, Any]) -> dict[str, Any]:
    """Where the run is: going on, waiting for the plan's usage, over, or cut off together with its computer."""
    rounds, ended = state["rounds"], state["ended"]
    facts = {"branch": state["asked"]["branch"], "host": state["asked"]["host"], "started_at": state["started_at"],
             "sessions": len(rounds), "commits": _commits(root, state["from"])}
    if ended:
        return {"state": "over", **facts, "ended_at": ended["at"], "how": ended["how"], "said": ended["said"]}
    if not _unattended.running(root):
        alone = bool(rounds) and _headless.running(_overnight_run.session_folder(folder, len(rounds)))
        return {"state": "cut off", **facts, "session_still_works": alone}
    if state["waiting"]:
        return {"state": "waiting", **facts, "until": state["waiting"]["until"], "why": state["waiting"]["why"]}
    here = rounds[-1] if rounds and "ended_at" not in rounds[-1] else None
    return {"state": "going on", **facts, **({"unit": here["unit"], "since": here["started_at"]} if here else {})}


def _commits(root: Path, start: str | None) -> int:
    said = _provenance.git(root, "rev-list", "--count", f"{start}..HEAD" if start else "HEAD", check=False)
    return int(said or 0)


def _cost(state: Mapping[str, Any]) -> dict[str, Any]:
    rounds = state["rounds"]
    return {"sessions": len(rounds), "tokens": sum(entry.get("tokens") or 0 for entry in rounds),
            "dollars": round(sum(entry.get("dollars") or 0 for entry in rounds), 2) if state["asked"]["host"] == "claude" else None,
            "silent": sum(entry["dollars"] is None for entry in rounds if "ended_at" in entry) if state["asked"]["host"] == "claude" else 0,
            "not_counted_yet": sum("ended_at" not in entry for entry in rounds), "billed_to": state["billed_to"]}


def _refused(root: Path, folder: Path, state: Mapping[str, Any]) -> dict[str, int]:
    """What sessions tried that the user did not approve, and how often. A command that was refused only for the way it was
    written is not among them: allowing it would change nothing."""
    path, found = folder / _unattended.APPROVED, Counter()
    for tool, about in (denied for entry in state["rounds"] for denied in entry.get("denied", ())):
        if tool == "Bash" and state["asked"]["host"] == "claude":
            try:
                found.update(_beyond(root, about, _storage.load_json(path)))
                continue
            except (OSError, ValueError):  # What was approved is gone, so nobody can tell the two apart.
                pass
        found[" ".join((about if tool == "Bash" else f"{tool} {about}").split())[:200]] += 1
    return dict(found)


def _beyond(root: Path, text: str, approved: Mapping[str, Any]) -> list[str]:
    """What in a refused command the run was not approved for: nothing where only the way it was written was refused."""
    event = {"tool_name": "Bash", "tool_input": {"command": text}, "cwd": str(root)}
    try:
        call = Night(_guardrails._Context(event, root, "claude"), _guardrails, approved)
        return list(dict.fromkeys(found.what for found in call.beyond()))
    except GuardError:  # Shell that the guard cannot follow, whatever it runs.
        return []


def report(root: Path, project: Path) -> dict[str, Any]:
    folder = _unattended.folder(root)
    if (state := _overnight_run.load(folder)) and Path(state["project"]) != project:
        state = None  # The last run built another project.
    found, questions = _ledger.project_ledger(project), _questions.load(project)
    units = _units(project, found["ledger"])
    rounds = state["rounds"] if state else []
    payload = {"success": True, "project": str(project), "run": _now(root, folder, state) if state else None,
               "waits_for_you": [question for question in questions.values() if question["state"] == "open"],
               "units": units, "assumed": _assumed(project, questions, units), "decided": _decided(root, project, state),
               "refused": _refused(root, folder, state) if state else {},
               "put_back": [text for entry in rounds for text in entry.get("put_back", ())],
               "not_taken_in": state["refused_answers"] if state else [],
               "not_in_git": _copies.changed(root, folder, state["unsaved"]["taken"]) if state else [],
               "set_aside": [{"unit": entry["unit"], **entry["aside"], "bring_back": _tree.bring_back(root, entry["aside"])}
                             for entry in rounds if entry.get("aside")],
               "flaky": sorted({text for entry in rounds for text in entry.get("flips", {}).values()}),
               "uncommitted": _tree.dirty(root, project) if state else [], "cost": _cost(state) if state else None,
               "answer_with": _question_cli.how_to_answer(project)}
    return {**payload, **_next(root, project, state, payload, found)}


def _next(root: Path, project: Path, state: Mapping[str, Any] | None, payload: Mapping[str, Any],
          found: Mapping[str, Any]) -> dict[str, Any]:
    run, waits = payload["run"] or {}, payload["waits_for_you"]
    if run.get("state") in ("going on", "waiting"):
        return {"next_action": "leave it to work, or end it", "next_command": _output.shell_command(
            command("overnight", "stop", "--path", str(project)))}
    if found["next_action"].startswith("project complete"):
        since = f"{state['from'][:12]}..HEAD" if state and state["from"] else "HEAD"
        return {"next_action": "read what changed, then merge it", "next_command": f"git log --stat {since}"}
    if state is None:
        return {"next_action": "answer what waits for you" if waits else found["next_action"],
                "next_command": payload["answer_with"] if waits else found.get("next_command")}
    said = ("start it again, and it goes on where it was" if run["state"] == "cut off" else
            "answer what waits for you, then let it go on" if waits else f"let it go on. The next step is to {found['next_action']}")
    return {"next_action": said, "next_command": _output.shell_command(state["command"])}


# As text.

def _part(title: str, lines: list[str], most: int = ROWS) -> list[str]:
    more = [f"  … and {len(lines) - most} more, in the same command without --pretty"] if len(lines) > most else []
    return ["", title, *(f"  {line}" for line in lines[:most]), *more] if lines else []


def _headline(payload: Mapping[str, Any]) -> str:
    units, waits = payload["units"], payload["waits_for_you"]
    built = sum(unit["finished"] for unit in units)
    said = "Everything is built" if built == len(units) else f"{built} of {_output.plural(len(units), 'unit')} built"
    if waits:
        said += f", {_output.plural(len(waits), 'question')} for you"
    return f"{said}."


def _run_line(run: Mapping[str, Any]) -> str:
    start = datetime.fromisoformat(run["started_at"])
    end = datetime.fromisoformat(run["ended_at"]) if run["state"] == "over" else datetime.now().astimezone()
    minutes = max(1, round((end - start).total_seconds() / 60))
    lasted = f"{minutes // 60} h {minutes % 60:02} min" if minutes >= 60 else f"{minutes} min"
    did = f"{_output.plural(run['sessions'], 'session')}, {_output.plural(run['commits'], 'commit')} on {run['branch']}, {lasted}"
    if run["state"] == "over":
        return f"The run ended at {_output.when(end)}: {ENDED.get(run['how'], run['said'])}. {did[0].upper()}{did[1:]}."
    if run["state"] == "cut off":
        rest = ("its last session still works by itself" if run["session_still_works"] else "the computer or someone ended it")
        return f"The run was cut off: {rest}. So far: {did}. Start it again, and it goes on where it was."
    if run["state"] == "waiting":
        return f"The run waits until {_output.when(datetime.fromtimestamp(run['until']))}: {run['why']}. So far: {did}."
    if "since" not in run:
        return f"The run is going on, between two sessions. So far: {did}."
    since = _output.when(datetime.fromisoformat(run["since"]))
    return f"The run is going on, with {run['unit'] or 'the project'} since {since}. So far: {did}."


def _unit_line(unit: Mapping[str, Any]) -> str:
    rows = unit["requirements"]
    if unit["finished"] or any(row["proof"] for row in rows):
        said = ", ".join(f"{row['id']} {row['proof'] or NOT_BUILT.get(row['state'], 'not built yet')}" for row in rows) or "done"
    else:
        said = UNITS.get(unit["state"], f"{unit['recorded']} of {_output.plural(unit['sections'], 'section')} built")
    return f"{unit['unit']}: {said}" + (f"; waits for {', '.join(unit['waits_for'])}" if unit["waits_for"] else "")


def _text(payload: dict[str, Any]) -> list[str]:
    if not payload["success"]:
        return [f"Error: {payload['error']}"]
    lines = [_headline(payload), *([_run_line(payload["run"])] if payload["run"] else [])]
    if waits := payload["waits_for_you"]:
        lines += ["", "Waits for you", *(f"  {line}" for question in waits[:ROWS] for line in _question_cli.shown(question))]
        lines += [f"  … and {len(waits) - ROWS} more: `question list` shows all"] if len(waits) > ROWS else []
        lines += ["  Answer in a word, here or in the chat:", f"    {payload['answer_with']}"]
    lines += _part("Built", [_unit_line(unit) for unit in payload["units"]], 2 * ROWS)
    used = {row["proof"] for unit in payload["units"] for row in unit["requirements"]}
    lines += [f"  {proof.capitalize()}: {meaning}." for proof, meaning in PROOFS.items() if proof in used]
    assumed = [f"{question['name']}: “{question['options'][0]['answer']}” until you say otherwise. Another answer builds again: "
               f"{', '.join(question['would_build_again']) or 'nothing'}." for question in payload["assumed"]]
    decided = [f"{row['id']} in {row['unit']}: {row['decision']} ({row['reversibility']}). {row['why']}"
               + (" Logged as yours, though a session wrote it." if row["decided_by"] == "user" else "") for row in payload["decided"]]
    if assumed or decided:
        lines += [*_part("Decided for you", [*assumed, *decided]),
                  "  Change one the way you answer: its name or DEC-* id, then what you want instead."]
    refused = [f"`{text}`" + (f", {times} times" if times > 1 else "") for text, times in payload["refused"].items()]
    lines += _part("Refused, since the run was not allowed to. Start the next one with --allow for what it may do", refused)
    lines += _part("Put back, since only you change it", payload["put_back"])
    lines += _part("Changed since the run began, and not in Git. The copy is from before",
                   [f"{row['path']} {row['how']}: {row['copy']}" for row in payload["not_in_git"]])
    lines += _part("Your answer could not be taken in", [f"{row['name']}: {row['error']}" for row in payload["not_taken_in"]])
    aside = [f"{_output.plural(len(row['files']), 'file')} of {row['unit']}: {row['bring_back']}" for row in payload["set_aside"]]
    lines += _part("Set aside, unfinished", aside)
    lines += _part("Not committed yet; the next session goes on from it", payload["uncommitted"])
    lines += _part("Checks that passed and then failed on the same files", [f"`{text}`" for text in payload["flaky"]])
    if cost := payload["cost"]:
        lines += _part("Cost", [_cost_line(cost)])
    return [*lines, "", f"Next: {payload['next_action']}.", *([f"  {payload['next_command']}"] if payload["next_command"] else [])]


def _cost_line(cost: Mapping[str, Any]) -> str:
    if not (counted := cost["sessions"] - cost["not_counted_yet"]):
        return "The first session is not counted yet."
    said = f"{_output.plural(counted, 'session')}, {cost['tokens']:,} tokens"
    if cost["dollars"] is not None:
        said += f", {cost['dollars']:.2f} dollars at list price" + (f", billed to {cost['billed_to']}" if cost["billed_to"] else
                                                                   ", which your plan does not charge")
    if cost["silent"]:
        said += f". {_output.plural(cost['silent'], 'session')} ended too early to say what it cost"
    return f"{said}." + (" The latest one is not counted yet." if cost["not_counted_yet"] else "")


def run(args: argparse.Namespace) -> int:
    try:
        payload = report(*_overnight_start.place(args.path))
    except (OSError, ValueError) as exc:
        payload = {"success": False, "error": str(exc)}
    return _output.print_json(payload, 0 if payload["success"] else 1, text=_text)
