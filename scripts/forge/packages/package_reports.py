"""What the `packages` commands print for people, and the sentence at the end that says what to do next."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..core import output as _output
from . import package_verdicts as _verdicts

SHOWN = 60
AFTER_CHECK = {
    _verdicts.STOP: "Do not install what says stop. Tell the user why, and offer the version under `instead` or another package.",
    _verdicts.LOOK: "Settle each reason before you install: read the script, open the repository, or ask the user.",
    _verdicts.UNKNOWN: "Tell the user which packages were not checked, and why: that does not mean fine. Where only a company's mirror stands in the way, "
                       "--public looks the names up, once the user says that they are no secret.",
    _verdicts.FINE: "Install exactly these versions, lockfile first, then run `packages check --changed` on what came along.",
}
AFTER_UPGRADE = ("Read the notes from the version in use up to the first step, and look there for what `uses` lists. Take that step: move first what holds it or what it needs, "
                 "edit and run what `do` says, run `packages check --changed`, then install, run the project's own checks and commit. Then run this command again: it plans from the "
                 "version that you have by then. Ask the user first where a step changes what people see.")
AFTER_RENEWAL = ("No manifest asks for this package: others brought it in, and their ranges decide how far the commands under `do` can move it. Where a version stays, "
                 "upgrade what brings it in; forcing a version with an override is the user's decision.")
STUCK = "No newer version is one to move to, and something speaks against the one in use: tell the user, and look for another package or do without it."
AFTER_OUTDATED = {
    "offline": "Some packages could not be looked up, so this list is not whole. Run it again with a network.",
    "fix_first": "Begin with what `fix_first` lists.",
    "came_along": "Renew what `came_along` lists; where a version stays, upgrade what brings it in.",
    "together": "What `together` lists stays inside its line: move it in one step, with `packages check --changed` and the project's own checks after it.",
    "one_at_a_time": "Take the others one at a time with `packages upgrade NAME`.",
}


def after_check(worst: str, named: bool, count: int) -> str:
    """What to do after a check of named packages, or of what a change brought in."""
    if worst != _verdicts.FINE or named:
        return AFTER_CHECK[worst]
    return "Every package that the change brought in is fine." if count else "No package changed."


def after_outdated(report: dict[str, Any]) -> str:
    """What to do with a list of outdated packages."""
    lines = [line for key, line in AFTER_OUTDATED.items() if (not report["success"] if key == "offline" else report[key])]
    return " ".join(lines) or "Every package that could be checked is at its newest good version."


def _when(asked: str) -> str:
    return asked[:16].replace("T", " ")


def _told(report: dict[str, Any]) -> list[str]:
    return [f"The registries answered on {_when(report['asked'])} UTC."] if report["asked"] else []


def check(report: dict[str, Any]) -> list[str]:
    lines = []
    for row in report["packages"]:
        name = row["package"] + (f" {row['version']}" if row["version"] else "") + (f" (was {', '.join(row['before'])})" if row.get("before") else "")
        name += ", which came along" if row.get("came_along") else ""
        facts = row.get("facts") or {}
        origin = ("built from " if facts.get("repository_is", "").startswith("proven") else "its publisher names ") + facts["repository"] if facts.get("repository") else ""
        fine = list(filter(None, [f"published {facts['published']}", facts["licence"], origin, "no known vulnerability" * ("vulnerabilities" not in row)])) if facts else []
        lines.append(f"{row['verdict']}: {name}: " + "; ".join(row["reasons"] or fine))
        lines += [f"  better: {row['instead']}"] if row.get("instead") else []
        lines += [f'  its publisher says ({key}): "{text}"' for key, text in row.get("publisher_says", {}).items() if key in ("deprecated", "withdrawn", "status")]
        lines += [f"  {note}" for note in row.get("notes", [])]
    if more := report["not_shown"]:
        lines.append(f"{_output.plural(more, 'package')} more, which came along: fine." if more <= report["counts"].get(_verdicts.FINE, 0) and len(report["packages"]) < SHOWN
                     else f"{_output.plural(more, 'package')} more. In all: {', '.join(f'{count} {word}' for word, count in report['counts'].items())}.")
    lines += [f"Not covered: {gap}" for gap in report["gaps"]]
    if report["asked"]:
        first, last = _when(report["asked"]["first"]), _when(report["asked"]["last"])
        lines.append(f"The registries answered on {last} UTC" + (f", the oldest answer is from {first}" if first != last else "") + ".")
    return lines


def _moves(moves: Iterable[dict[str, Any]]) -> list[str]:
    """The edits and commands of one step."""
    lines = []
    for move in moves:
        lines += [f"  edit {edit['file']}, {edit['kind']}: {edit['name']} {edit['from'] or 'any version'} -> {edit['to']}" for edit in move.get("edit", [])]
        lines += [f"  run  {command}" for command in move.get("run", [])]
        lines += [f"  {move['by_hand']}"] if "by_hand" in move else []
        lines += [f"  then {move['then_install']}"] if "then_install" in move else []
    return lines


def _beside(row: dict[str, Any]) -> str:
    """What has to be done about a package that stands in the way."""
    return f"{row['ready']} fits, move it {row['when']}" if row["ready"] else row["when"]


def _faulty(title: str, rows: list[dict[str, Any]]) -> list[str]:
    """Packages with what speaks against the version in use, and the one that mends it."""
    lines = [f"{title} ({len(rows)}):"] if rows else []
    for row in rows[:SHOWN]:
        better = (f" -> {row['mended_by']}" if row["mended_by"] else "") + (f", {row['how']}" if "how" in row else "")
        lines.append(f"  {row['package']} {row['has'] or ''}: {'; '.join(row['why']) or 'no known fault'}{better}")
    return lines


def _brought(along: dict[str, Any]) -> list[str]:
    return [*_moves(along["do"]), *(f"  brought in by: {command}" for command in along["brought_in_by"])] if along else []


def upgrade(report: dict[str, Any]) -> list[str]:
    if along := report.get("came_along"):
        return [*_faulty(f"{report['package']} came along", along["packages"]), *_brought(along), *(f"Not covered: {gap}." for gap in report["gaps"])]
    lines = [f"{report['package']}: {report['now']} -> {report['target']}" + (f" in {_output.plural(len(report['steps']), 'step')}" if report["steps"] else "")]
    lines += [f"  in use: {reason}" for reason in report["in_use"]]
    for number, step in enumerate(report["steps"], 1):
        mends = step.get("mends")
        lines.append(f"{number}. {step['to']}" + (f", published {step['published']}" if step.get("published") else "")
                     + (f", known vulnerabilities mended: {mends['count']}, the worst {mends['worst']}" if mends else ""))
        lines += [f"  passes {', '.join(step['passes'])}: read their notes too"] if step.get("passes") else []
        lines += [f"  look first: {reason}" for reason in step.get("look_first", [])]
        lines += [f"  needs {row['package']} {row['range']}, and this project has {row['has']}: {_beside(row)}" for row in step.get("needs", [])]
        lines += [f"  held by {row['package']} {row['has']}, which works with {row['range']}: {_beside(row)}" for row in step.get("holders", [])]
        lines += [f"  moves along: {', '.join(f'{name} {version}' for name, version in step['along'].items())}"] if step.get("along") else []
        lines += [f"  forced to {pin['range']} by {pin['kind']} in {pin['file']}" for pin in step.get("pinned_by", [])]
        lines += _moves(step.get("do", []))
    uses = report.get("uses") or {}
    if uses:
        lines.append(f"Used in {_output.plural(uses['files'], 'file')}" + (":" if uses.get("modules") else "."))
        for row in uses.get("modules", []):
            names = ", ".join(f"{name} ({count})" for name, count in list(row.get("names", {}).items())[:12])
            lines.append(f"  {row['module']}: {names or 'loaded'}; {', '.join(row['for_example'][:3])}")
        lines += [f"  {command}" for command in uses.get("commands", [])]
        lines += [f"  settings: {', '.join(uses['settings'])}"] if uses.get("settings") else []
    lines += [f"Notes: {link}" for link in report["notes"]] if report["steps"] else []
    return [*lines, *(f"Left out: {line}." for line in report["left_out"]), *(f"Not covered: {gap}." for gap in [*report["gaps"], *uses.get("gaps", [])]), *_told(report)]


def outdated(report: dict[str, Any]) -> list[str]:
    along, together = report["came_along"], report["together"]
    lines = [*_faulty("Fix first", report["fix_first"]), *_faulty("Came along, with known faults", along.get("packages", [])), *_brought(along)]
    if together:
        lines.append(f"Move together ({len(together['packages'])}):")
        lines += [f"  {row['package']} {row['has']} -> {row['to']}" for row in together["packages"][:SHOWN]]
        lines += _moves(together["do"])
    lines += [f"One at a time ({len(report['one_at_a_time'])}):"] if report["one_at_a_time"] else []
    lines += [f"  {row['package']} {row['has']} -> {row['newest']}, {_output.plural(row['lines'], 'line')} further" + (f", held by {', '.join(row['held_by'])}" if "held_by" in row else "")
              for row in report["one_at_a_time"][:SHOWN]]
    lines += [f"Not checked: {row['package']}: {row['why']}" for row in report["not_checked"][:SHOWN]]
    lines.append(f"{_output.plural(report['current'], 'package')} at the newest good version.")
    lines += [f"The catalogue of versions is in {report['catalog']}."] if report.get("catalog") else []
    return [*lines, *(f"Not covered: {gap}." for gap in report["gaps"]), *_told(report)]


def text(action: str, report: dict[str, Any]) -> list[str]:
    """The report of one action, line by line."""
    if "error" in report:
        return [report["error"]]
    return [*{"check": check, "outdated": outdated, "upgrade": upgrade}[action](report), report["next_action"]]
