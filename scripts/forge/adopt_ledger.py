"""An adopted area as the project ledger sees it: a unit whose sections are its requirements, each bound to code and tests.

`status` reads it through `unit`, and `project-reverify` runs its tests again through `reverify`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import adopt_proof as _proof
from . import code_places as _places
from . import ledger as _ledger
from . import mutable_inputs as _mutable_inputs
from . import observed as _observed
from . import output as _output
from . import sealed as _sealed
from .command_args import command

RAN = ("verified", "partly-proven", "unproven")  # What a requirement comes to once its tests ran.


def _entry(own: str, state: _observed.State, held: dict[str, Any]) -> dict[str, Any]:
    """A requirement as the ledger lists a section. `rerun` says whether running its tests again can settle it."""
    proof = held.get("proof", {})
    return {"section": own, "status": "recorded" if held else "pending", "recorded_at": proof.get("at"), "commit": held.get("commit"), "state": state.state, "why": state.why,
            "rerun": state.rerun and bool(proof), **({"stale_files": list(state.changed)} if state.changed else {})}


def unit(folder: Path) -> _ledger.Unit:
    """An area read from its spec, its record and the files that these cite; `done` once every requirement is recorded."""
    area, saved = _observed.read(folder), _observed.load(folder)
    target = _observed.target_of(folder, saved)
    states = _observed.states(area, saved, _places.Files(target), _observed.sentences(folder.parent))
    entries = {own: _entry(own, state, saved["requirements"].get(own, {})) for own, (state, _) in states.items()}
    done = not area.findings and all(entry["status"] == "recorded" for entry in entries.values())
    return _ledger.Unit("done" if done else "building", entries, {own: {own} for own in entries}, adopted=target)


def check_command(folder: Path, target: Path) -> list[str]:
    """What tells how an area stands, as `status` does for a unit with a plan."""
    return command("adopt", "check", "--target-dir", str(target), "--planning-dir", str(folder.parent), "--area", folder.name)


def changed_action(split: str, unit: _ledger.Unit, names: list[str]) -> str:
    """The step for requirements whose code or sentence changed, which no rerun can settle."""
    files = sorted({file for name in names for file in unit.sections[name].get("stale_files", [])})
    return (f"read what changed behind {split}'s {', '.join(names)}{f' in {', '.join(files)}' if files else ''}: where the sentence still holds, prove it again with "
            "adopt prove --req; where it doesn't, ask the user which of the two is right")


def _runs(unit: _ledger.Unit, split: str, asked: list[str], saved: dict[str, Any]) -> list[dict[str, Any]]:
    """The recorded test command of each requirement that a rerun can settle, or of those asked for."""
    if unknown := [own for own in asked if own not in unit.sections]:
        raise ValueError(f"{split} has no entry for {', '.join(unknown)}.")
    names = list(dict.fromkeys(asked)) or [own for own, entry in unit.sections.items() if entry["rerun"]]
    if changed := [own for own in names if unit.sections[own]["state"] == "stale" and not unit.sections[own]["rerun"]]:
        raise ValueError(f"No rerun can settle it: {changed_action(split, unit, changed)}.")
    if unproven := [own for own in names if "proof" not in saved["requirements"].get(own, {})]:
        raise ValueError(f"No test command is recorded for {', '.join(unproven)}: name a test as its proof, then run adopt prove.")
    return [{"section": own, "target_dir": str(unit.adopted), "checks": [saved["requirements"][own]["proof"]["argv"]], "keep_env": saved["requirements"][own]["proof"].get("keep_env", [])}
            for own in names]


def _again(project: Path, split: str, runs: list[dict[str, Any]], budget: float) -> tuple[list[dict[str, Any]], str]:
    """Prove each requirement again, those that share a command in one copy, and say what comes next."""
    reported, step = [], ""
    for argv, keep in dict.fromkeys((tuple(run["checks"][0]), tuple(run["keep_env"])) for run in runs):
        names = [run["section"] for run in runs if (tuple(run["checks"][0]), tuple(run["keep_env"])) == (argv, keep)]
        try:
            report = _proof.prove(Path(runs[0]["target_dir"]), str(project), split, [], list(argv), budget, list(keep), names)
        except _sealed.SealError as error:
            failed = error.code == "tests-fail-already"
            reported += [{"section": own, "outcome": "failed" if failed else "no_verdict", "checks": [], "error": str(error)} for own in names]
            step = step or ("" if failed else f"{error} Then rerun project-reverify")
            continue
        rows, left = report["requirements"], report["left"]
        for own in names:
            if rows.get(own, {}).get("state") in RAN:
                reported.append({"section": own, "outcome": "passed", "checks": []})
            elif own in left:  # The ledger says what to do about its changed code.
                reported.append({"section": own, "outcome": "changed", "checks": [], "error": left[own]})
            else:
                reported.append({"section": own, "outcome": "no_verdict", "checks": [], "error": "; ".join(rows[own]["why"]) if own in rows else "the time was up"})
                step = step or report["next_action"].rstrip(".")
    return reported, step


def reverify(args: Any, project: Path, unit: _ledger.Unit) -> tuple[dict[str, Any], int]:
    """`project-reverify` for an adopted area: list its recorded test commands, then run them once they are approved."""
    split = args.unit
    runs = _runs(unit, split, args.section, _observed.load(project / split))
    digest = _mutable_inputs.digest({"unit": split, "runs": runs})
    if runs and (args.approve or "").lower() != digest:
        return _ledger._approval(args, project, unit, runs, digest), 1
    reported, step = _again(project, split, runs, args.timeout)
    view = _ledger.project_ledger(project)
    unproven = [f"{entry['section']} {entry['outcome']}" for entry in reported if entry["outcome"] != "passed"]
    after = {"next_action": step} if step else {key: view[key] for key in ("next_action", "next_command") if key in view}
    if not runs:
        after["next_action"] = f"nothing to re-verify: no requirement of {split} waits for its tests alone; next, {after['next_action']}"
    return {"success": not unproven, "mode": _ledger.MODE, "planning_dir": str(project), "unit": split, "sections": reported,
            "requirements": [row for row in view["ledger"]["requirements"] if row["unit"] == split],
            **({"error": f"Re-verification of {split} did not pass: {', '.join(unproven)}."} if unproven else {}), **after}, 1 if unproven else 0


def status(folder: Path) -> dict[str, Any] | None:
    """What `status` answers for an area's own folder, or None for any other."""
    spec = folder / "spec.md"
    if not spec.is_file() or not _observed.is_observed(spec.read_text(encoding="utf-8")):
        return None
    return {"success": True, "mode": "adopted", "path": str(folder), "planning_dir": str(folder), "next_action": f"{folder.name} is an adopted area: adopt check says how it stands",
            "next_command": _output.shell_command(check_command(folder, _observed.target_of(folder, _observed.load(folder))))}
