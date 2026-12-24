"""Project ledger: each requirement of a project manifest with its owning unit, its state and its evidence."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
import re
import subprocess
from typing import Any, NamedTuple

from . import (actions, brief, journeys, markdown, models, mutable_inputs, output, ownership, projects, sections,
               state, state_first, storage, usage, verification)
from .command_args import command

MODE = "project"
# A covered requirement reads the first of these states that any of its sections reaches.
PRECEDENCE = ("failing", "invalid", "blocked", "pending", "in-progress", "stale", "unproven", "partly-proven", "unchecked", "verified")
NOT_STARTED = {"missing", "unplanned", "planning"}
# What a unit's requirements read before section records can judge them.
UNIT_READS = {"missing": "unplanned", "unplanned": "unplanned", "planning": "planning", "untracked": "untracked",
              "unreadable": "unreadable"}
# What a section without a valid record gives the requirements it covers.
SECTION_READS = {"pending": "pending", "invalid": "invalid", "blocked": "blocked", "disputed": "blocked",
                 "unrecorded": "in-progress"}
RECEIPT_FIELDS = ("source", "outcome", "command", "run_id", "completed_at")
# The section states that lead the next action, in the order it takes them.
EVIDENCE_ORDER = ("failing", "stale", "invalid", "blocked")
APPROVAL = "reverify-approval-needed"
RERUN_OUTCOMES = ("passed", "failed", "timed_out")  # The outcomes a kept re-verification record holds.
DIGEST = re.compile(r"[0-9a-f]{64}")  # A listing's checks_sha256.
TAIL_LINES = 5  # Of each output stream of a check that did not pass, in --pretty.
SHOWN = 2  # Reasons why an adopted requirement is not verified, in --pretty.
SECOND = timedelta(seconds=1)  # How long a time saved in whole seconds may run on.


class Unit(NamedTuple):
    state: str
    sections: dict[str, dict[str, Any]]  # Each section's entry, in plan order.
    covers: dict[str, set[str]]  # The requirement IDs each section's visible text names.
    error: str | None = None
    finished: bool = False  # A Direct or state-first unit whose own record holds a passing final suite.
    adopted: Path | None = None  # Where an adopted area's code is. Its sections are its requirements.


def _receipt(result: Any) -> dict[str, Any] | None:
    return {key: result.get(key) for key in RECEIPT_FIELDS} if isinstance(result, dict) else None


def _recorded(record: dict[str, Any]) -> dict[str, Any]:
    return {"recorded_at": record.get("completed_at"), "commit": record.get("commit"),
            "receipt": _receipt(record.get("verification_result"))}


def _hashed(record: Any) -> tuple[str, dict[str, Any]] | None:
    """The target and per-file hashes a completion record saved, or None when it hashed no file."""
    snapshot = record.get("input_snapshot") if isinstance(record, dict) else None
    if (isinstance(snapshot, dict) and isinstance(snapshot.get("target_dir"), str)
            and isinstance(snapshot.get("code"), dict) and snapshot["code"]):
        return snapshot["target_dir"], snapshot["code"]
    return None


class _Integration(NamedTuple):
    """The unit's passing integration run: when it started, the source and contract digests of its tree, whether it was
    captured, as only a captured run stands in for the checks of the records it tested, and the target it ran in."""
    started: datetime
    tree: tuple[str, str]
    captured: bool
    target: str | None = None


def _moment(value: Any) -> datetime | None:
    """A saved time with its zone, or None for anything else, which no ordering can trust."""
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return moment if moment is not None and moment.tzinfo is not None else None


def _tree(receipt: Any) -> tuple[str, str] | None:
    snapshot = receipt.get("snapshot") if isinstance(receipt, dict) else None
    if (isinstance(snapshot, dict) and isinstance(snapshot.get("source_digest"), str)
            and isinstance(snapshot.get("contract_digest"), str)):
        return snapshot["source_digest"], snapshot["contract_digest"]
    return None


def _integration(unit_dir: Path) -> _Integration | None:
    """The unit's integration run, from its receipt as the unit's own Finish accepts it. The tree is never hashed
    here: each section answers for the files its record hashed."""
    try:
        receipt = storage.load_json(verification.receipt_path(unit_dir))
        if verification.result_error(receipt) is not None:
            return None
        # A captured run saves its start; evidence given by hand stands for the moment it was recorded.
        started, tree = _moment(receipt.get("started_at")) or _moment(receipt.get("completed_at")), _tree(receipt)
        if started is None or tree is None:
            return None
        if receipt["source"] == "captured" and not verification.runs_declared_command(
                receipt["command"], verification.integration_command(unit_dir)[1]):
            return None
    except (OSError, ValueError):
        return None
    return _Integration(started, tree, receipt["source"] == "captured", receipt["snapshot"].get("target_dir"))


def _saved_at(record: dict[str, Any]) -> str:
    return str(record.get("completed_at") or "")


def _verified_by(record: dict[str, Any]) -> datetime | None:
    """The latest moment the evidence a record cites could have been taken: its run's finish, which a capture saves to
    the microsecond, else the end of the whole second its receipt, or for evidence given by hand the record, was
    saved in."""
    result = record.get("verification_result")
    result = result if isinstance(result, dict) else {}
    if finished := _moment(result.get("finished_at")):
        return finished
    saved = _moment(result.get("completed_at")) or _moment(record.get("completed_at"))
    return saved + SECOND if saved else None


def _integration_tested(record: dict[str, Any], integration: _Integration | None) -> bool:
    """Whether the unit's passing integration run tested what a valid record verified: it ran on the very tree the
    record's receipt saw, as the run `--integration` shares with a section's capture does, or it started once that
    evidence was taken."""
    if integration is None:
        return False
    if _tree(record.get("verification_result")) == integration.tree:
        return True
    verified = _verified_by(record)
    return verified is not None and verified <= integration.started


def _baselines(records: dict[str, Any], valid: list[str],
               integration: _Integration | None) -> dict[tuple[str, str], tuple[str, Any]]:
    """When the latest valid record the unit's integration run tested hashed each path, and that hash. That run tested
    what such a record saw, so where a later section's record hashed an earlier section's file, its hash holds as
    evidence for both; a file no later record hashed answers to the earlier record alone."""
    latest: dict[tuple[str, str], tuple[str, Any]] = {}
    if integration is None or not integration.captured:  # Evidence given by hand ran no check here.
        return latest
    for name in sorted(valid, key=lambda name: _saved_at(records[name])):
        if _integration_tested(records[name], integration) and (hashed := _hashed(records[name])):
            target, code = hashed
            latest.update(((target, path), (_saved_at(records[name]), value)) for path, value in code.items())
    return latest


def _one_checkout(records: Iterable[dict[str, Any]], integration: _Integration | None) -> bool:
    """Whether one checkout holds all of a unit's evidence. A unit that went on in another one is finished once that has
    proven each section itself."""
    targets = {snapshot.get("target_dir") for record in records if isinstance(snapshot := record.get("input_snapshot"), dict)}
    return len(targets | ({integration.target} if integration else set())) < 2


def _suite_covers(record: dict[str, Any]) -> bool:
    """Whether the unit's passing integration run stands in for a record's checks, so a later record's hash can hold
    as its evidence: a captured check, which the unit's suite runs, and no acceptance journey, which no suite runs.
    Attested or inspected evidence answers to its section alone."""
    result = record.get("verification_result")
    return isinstance(result, dict) and result.get("source") == "captured" and not record.get("journeys")


def _ledger_folder(unit_dir: Path) -> Path:
    """Where re-verification records go: beside the unit's receipts, which its own snapshots never read, in a folder
    Git never lists, so other units' snapshots of a shared work tree never read them either."""
    return verification.receipt_path(unit_dir).parent / "ledger"


def reverification_path(unit_dir: Path, section: str) -> Path:
    """A section's latest re-verification record."""
    return _ledger_folder(unit_dir) / f"{section}.json"


class _Unreplaceable(ValueError):
    """Something other than a plain file stands where a rerun writes a section's record, so no rerun can replace it."""


def _replaceable(unit_dir: Path, section: str) -> bool:
    """Whether the section's record is there, once nothing but folders and a plain file stand where a rerun archives
    and writes it."""
    path = reverification_path(unit_dir, section)
    try:
        verification._check_managed_path(unit_dir, path.parent / "history" / path.stem, directory=True)
        return verification._check_managed_path(unit_dir, path)
    except ValueError as exc:
        raise _Unreplaceable(str(exc)) from None


def _reverification(unit_dir: Path, name: str, record: dict[str, Any]) -> dict[str, Any] | None:
    """The latest re-verification of this very record: a new completion record outdates every earlier one."""
    path = reverification_path(unit_dir, name)
    if not _replaceable(unit_dir, name):
        return None
    try:
        verification._check_managed_path(unit_dir, path, single_link=True)  # Another link could change it unseen.
        saved = storage.load_json(path)
    except ValueError as exc:
        raise ValueError(f"Re-verification record is unreadable: {path}: {exc}") from None
    if not (isinstance(saved, dict) and saved.get("section") == name and saved.get("outcome") in RERUN_OUTCOMES
            and isinstance(saved.get("code"), dict) and isinstance(saved.get("completed_at"), str)
            and isinstance(saved.get("checks"), list) and all(isinstance(check, dict) for check in saved["checks"])):
        raise ValueError(f"Re-verification record is malformed: {path}")
    return saved if saved.get("record_digest") == mutable_inputs.digest(record) else None


def _evidence(unit_dir: Path, record: dict[str, Any], baselines: dict[tuple[str, str], tuple[str, Any]], changed: bool,
              rerun: dict[str, Any] | None = None) -> dict[str, Any]:
    """Whether the files a valid record hashed, in the checkout that holds the unit, still match the latest evidence of
    each: the record itself, a later record an integration run followed, or the section's own passing re-verification;
    `changed` is recording status's verdict against the record. They are `gone` when none is left, or when those found
    differ where nothing sure tells their place: a pass there would prove nothing."""
    hashed = _hashed(record)
    if hashed is None:
        return {"state": "unchecked"}
    target, own = hashed
    code = {}
    for path, value in own.items():
        saved_at, later = baselines.get((target, path), ("", value))
        at, code[path] = (saved_at, later) if saved_at >= _saved_at(record) else (_saved_at(record), value)
        if rerun is not None and rerun["completed_at"] >= at and path in rerun["code"]:
            code[path] = rerun["code"][path]
    if code == own and not changed:
        return {"state": "verified"}
    try:
        place, sure = mutable_inputs.recorded_target(unit_dir, record)
        observed = mutable_inputs.code_observations(place, code) if place else {}
    except (OSError, ValueError) as exc:
        return {"state": "stale", "error": str(exc)}
    stale = sorted(path for path, value in code.items() if observed.get(path, "") != value)
    if not stale:
        return {"state": "verified"}
    gone = not sure or any(own.values()) and not any(observed.values())
    return {"state": "stale", "stale_files": stale, **({"gone": True} if gone else {})}


def _changed_contract(unit_dir: Path, name: str, record: dict[str, Any]) -> list[str]:
    """What a record's saved contract no longer matches, such as `spec` or `section:` and its name."""
    try:
        saved, moved = record["input_snapshot"]["contract"], mutable_inputs.recorded_move(unit_dir, record)
        current, shown = (mutable_inputs.contract_inputs(unit_dir, name, then)[0] for then in (moved, None))
        now = dict(zip(current, shown))  # A document outside the unit shows by its path now.
        return sorted(now.get(key, key) for key in saved.keys() | current.keys() if saved.get(key) != current.get(key))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []  # A section gone, or a snapshot of another shape.


class _Records(NamedTuple):
    """What a unit's section entries are read from."""
    unit_dir: Path
    saved: dict[str, Any]
    recording: dict[str, Any]
    baselines: dict[tuple[str, str], Any]
    graph: dict[str, list[str]]


def _section(name: str, unit: _Records) -> dict[str, Any]:
    recording, record = unit.recording, unit.saved.get("completed_sections", {}).get(name)
    if name in recording["recorded_sections"]:
        entry = {"section": name, "status": "recorded", **_recorded(record)}
        try:
            rerun = _reverification(unit.unit_dir, name, record)
        except _Unreplaceable as exc:
            return {**entry, "state": "stale", "error": str(exc)}  # Repaired by hand: no rerun can write there.
        except (OSError, ValueError) as exc:  # Re-verifying the section replaces the record it cannot read.
            return {**entry, "state": "stale", "reverification": {"error": str(exc)}}
        baselines, changed = unit.baselines if _suite_covers(record) else {}, name in recording["changed_code_sections"]
        if rerun is not None:
            entry["reverification"] = {key: rerun[key] for key in ("outcome", "completed_at")}
            if rerun["outcome"] != "passed":  # Failing until a later rerun passes or the section is recorded again.
                evidence = _evidence(unit.unit_dir, record, baselines, changed)
                if "gone" in evidence or not mutable_inputs.recorded_target(unit.unit_dir, record)[1]:
                    return {**entry, "stale_files": [], **evidence, "state": "stale", "gone": True}  # No rerun settles it.
                failed = [{key: check.get(key) for key in ("command", "outcome", "exit_code")}
                          for check in rerun["checks"] if check.get("outcome") != "passed"]
                entry["reverification"].update(checks=failed, record=str(reverification_path(unit.unit_dir, name)))
                return {**entry, "state": "failing"}
        return {**entry, **_evidence(unit.unit_dir, record, baselines, changed, rerun)}
    findings = (state.completion_evidence_findings(unit.unit_dir, name, record) if isinstance(record, dict) and (
        name in recording["unproven_sections"] or name in recording["invalid_completed_sections"]) else [])
    unread = next((finding.message for finding in findings if finding.code == state.UNREADABLE_CONTRACT), None)
    if name in recording["unproven_sections"] and unread is None:
        # A ruling the user owes outranks the record it stopped, but for one that may hold again once its contract
        # is restored, outranking the ruling in turn.
        status = recording["unproven_sections"][name]["outcome"]
    elif name in recording["pending_sections"]:
        status = "pending"
    elif name in recording["invalid_completed_sections"] or unread is not None:
        status = "invalid"
    else:
        status = "unrecorded"
    entry = {"section": name, "status": status, "state": SECTION_READS[status]}
    if status != "invalid" or not isinstance(record, dict):
        return entry
    entry.update(_recorded(record))
    if any(finding.code == state.CHANGED_CONTRACT for finding in findings):
        entry["changed_contract"] = _changed_contract(unit.unit_dir, name, record)
    waiting = [dependency for dependency in unit.graph.get(name, [])
               if dependency not in recording["recorded_sections"]]
    if waiting and not findings:
        # Its own record holds; it lapses until those earlier sections are recorded, so nothing needs recording again.
        entry.update(state="in-progress", waiting_on=waiting)
    elif unread is not None:
        entry["error"] = unread
    return entry


def planned_unit(unit_dir: Path) -> Unit:
    progress = sections.check_section_progress(unit_dir)
    if progress["state"] == "no_index" and not any((unit_dir / name).is_file() for name in usage.PLAN_CONFIGS):
        return Unit("unplanned", {}, {})
    if progress["state"] == "invalid_index":
        raise ValueError(f"{unit_dir / 'sections/index.md'} is invalid: {'; '.join(progress.get('errors', []))}")
    if not (state.implementation_state_path(unit_dir).is_file() or state.load_implementation_config(unit_dir)):
        return Unit("planning", {}, {})
    saved = state.load_implementation_state(unit_dir)
    recording = state.implementation_recording_status(unit_dir, saved)
    completed, valid = saved.get("completed_sections", {}), recording["recorded_sections"]
    integration = _integration(unit_dir)
    records = _Records(unit_dir, saved, recording, _baselines(completed, valid, integration),
                       sections.dependency_graph(unit_dir, recording["section_progress"]))
    entries: dict[str, dict[str, Any]] = {}
    covers: dict[str, set[str]] = {}
    for name in recording["section_progress"].get("sections", []):
        path = unit_dir / "sections" / f"{name}.md"
        text = storage.read_text(path) if path.is_file() else ""
        covers[name] = set(markdown.requirement_ids(markdown.visible_markdown(text)))
        entries[name] = _section(name, records)
    if not recording["sections_recorded_complete"]:
        return Unit("building", entries, covers)
    # As postflight's whole-change-review gate: deferred section reviews wait for rulings that declare each.
    review = actions.whole_change_review(unit_dir)
    if review["state"] == "unreadable":
        return Unit("unreadable", {}, {}, f"{review['path']}: {review['error']}")
    done = (review["state"] == "done" and not review.get("uncovered_sections")
            and all(_integration_tested(completed[name], integration) for name in valid)
            and _one_checkout((completed[name] for name in valid), integration))
    return Unit("done" if done else "finishing", entries, covers)


def _final_passed(unit_dir: Path, mode: str) -> bool:
    """Whether a Direct or state-first unit's own record holds a captured final suite that passed after every section
    it lists was done and, for Direct, its review. Its tree is not hashed here: the unit's own status says whether that
    suite still matches."""
    try:
        saved = storage.load_json(unit_dir / state_first.STATUS)
    except (OSError, ValueError):
        return False
    final = saved.get("final") if isinstance(saved, dict) else None
    rows = saved.get("sections", {}) if isinstance(saved, dict) else None
    if not (isinstance(final, dict) and final.get("source") == "captured" and final.get("outcome") == "passed"
            and isinstance(rows, dict) and all(isinstance(row, dict) and row.get("state") == "done" for row in rows.values())
            and (mode == "state-first" or isinstance(saved.get("review"), dict))):
        return False
    marks = [row["completed_at"] for row in rows.values() if "completed_at" in row]
    done = [moment for mark in marks if (moment := _moment(mark))]
    started = _moment(final.get("started_at")) or _moment(final.get("at"))
    # A section is marked done in whole seconds: the suite proves it only once that second is over.
    return not marks or (len(done) == len(marks) and started is not None and max(done) + SECOND <= started)


def read_unit(unit_dir: Path, adopted: bool = False) -> Unit:
    """A unit's state and its sections' entries; it reads records and hashes only the paths they recorded. The spec of
    an adopted area says what code does already; without one, it waits to be taken over."""
    try:
        if not storage.looked_up(unit_dir / "spec.md").is_file():
            return Unit("missing", {}, {})
        spec = storage.read_text(unit_dir / "spec.md")  # As the unit's own status does, through its plan.
        if adopted:
            from . import adopt_ledger, observed

            return Unit(**adopt_ledger.unit(unit_dir, projects.sentences(unit_dir.parent))) if observed.is_observed(spec) else Unit("missing", {}, {})
        if mode := state_first.record_mode(unit_dir):  # Its evidence covers the tree, not each requirement.
            return Unit("untracked", {}, {}, finished=_final_passed(unit_dir, mode))
        return planned_unit(unit_dir)
    except (OSError, ValueError) as exc:
        return Unit("unreadable", {}, {}, str(exc))


def _change(change: brief.Change) -> dict[str, Any]:
    return {key: value for key in ("code", "was", "now", "source", "respecified") if (value := getattr(change, key))}


def _affects(project_dir: Path, split: str, entries: list[dict[str, Any]], manifest: projects.Manifest) -> dict[str, list[str]]:
    """What a changed requirement reaches: the files and tests its sections own, and every unit after its own."""
    folder = project_dir / split / "sections"
    owned = sorted({path for entry in entries
                    for path in ownership.extract_section_owned_paths(storage.read_text(folder / f"{entry['section']}.md"))})
    after = {split}
    while more := {name for name, needs in manifest.ownership.dependencies.items() if name not in after and after & set(needs)}:
        after |= more
    return {"files": [path for path in owned if not markdown.is_test_path(path)],
            "tests": [path for path in owned if markdown.is_test_path(path)],
            "units": [name for name in manifest.splits if name in after - {split}]}


def _requirement(req_id: str, split: str, unit: Unit, change: brief.Change | None = None) -> dict[str, Any]:
    entries = [entry for name, entry in unit.sections.items() if req_id in unit.covers[name]]
    if change is not None:
        req_state = "changed"
    elif unit.state in UNIT_READS:
        req_state = UNIT_READS[unit.state]
    elif not entries:
        req_state = "uncovered"
    else:
        req_state = min((entry["state"] for entry in entries), key=PRECEDENCE.index)
    row = {"id": req_id, "unit": split, "state": req_state, "sections": entries}
    if change is not None:
        row["change"] = _change(change)
    if stale := sorted({path for entry in entries for path in entry.get("stale_files", [])}):
        row["stale_files"] = stale
    return row


def _rerunnable(entry: dict[str, Any]) -> bool:
    """Whether rerunning a section's checks can settle it: they failed, its files changed, or its re-verification
    record cannot be read. Evidence that cannot be read is restored first, and evidence that is gone recorded again.
    An adopted requirement says so itself."""
    if "rerun" in entry:
        return entry["rerun"]
    return entry["state"] == "failing" or (entry["state"] == "stale" and "gone" not in entry and bool(
        entry.get("stale_files") or entry.get("reverification", {}).get("error")))


def _unit_commands(project_dir: Path, split: str, unit: Unit) -> dict[str, list[str]]:
    commands = {}
    if unit.adopted:
        from . import adopt_ledger

        commands["status"] = adopt_ledger.check_command(project_dir / split, unit.adopted)
    elif unit.state not in {"missing", "unplanned"}:
        commands["status"] = command("status", "--path", str(project_dir / split))
    if any(_rerunnable(entry) for entry in unit.sections.values()):
        commands["reverify"] = command("project-reverify", "--planning-dir", str(project_dir), "--unit", split)
    return commands


def _unit_row(project_dir: Path, split: str, unit: Unit, manifest: projects.Manifest) -> dict[str, Any]:
    ownership = manifest.ownership
    row = {"unit": split, "state": unit.state, "requirements": sorted(ownership.requirements.get(split, ())),
           "depends_on": ownership.dependencies.get(split, []), "commands": _unit_commands(project_dir, split, unit)}
    if split in ownership.adopted:
        row.update({"adopted": True, **({"state": "waiting", "adopt_command": ownership.commands[split]} if unit.state == "missing" else {})})
    if unit.state == "unplanned" and (plan := ownership.commands.get(split, "").replace("`", "").strip()):
        row["plan_command"] = plan
    if unit.state == "untracked":
        row["finished"] = unit.finished
    if unit.error:
        row["error"] = unit.error
    return row


def _failing(project_dir: Path, split: str, listed: str) -> str:
    """The step for a failing rerun: a Debug case in the unit's own folder, whose plan holds the requirement."""
    return (f"find why the re-verification of {split}'s {listed} failed with the Debug skill in {project_dir / split}, "
            "fix it, then rerun project-reverify")


def _restore(split: str, names: list[str], error: str) -> str:
    """The step for evidence no rerun or new record can settle: files it cannot read, or a record path it cannot
    write."""
    return f"repair what {split}'s {', '.join(names)} cannot read or write: {error}"


def _lapsed(split: str, unit: Unit, names: list[str]) -> str:
    """The step for stale sections no rerun can settle."""
    if unit.adopted:
        from . import adopt_ledger

        return adopt_ledger.changed_action(split, unit.sections, names)
    if gone := [name for name in names if "gone" in unit.sections[name]]:
        return f"record {split}'s {', '.join(gone)} again: the files hashed as evidence are gone, or may be others"
    return _restore(split, names, unit.sections[names[0]]["error"])


def _settle_action(project_dir: Path, changes: list[brief.Change]) -> tuple[str, list[str] | None] | None:
    """The step for the requirements the brief changed, else for the text no requirement covers."""
    opened = [change for change in changes if not change.respecified]
    if not opened:
        return None
    action, settling = brief.step([change for change in opened if change.id] or opened)
    return action, command("project-settle", "--planning-dir", str(project_dir), *settling) if settling else None


def _repair_action(unit: dict[str, Any]) -> tuple[str, list[str] | None]:
    return f"repair unit {unit['unit']}'s records: {unit['error']}", unit["commands"]["status"]


def _rework_action(project_dir: Path, splits: list[str],
                   changes: list[brief.Change]) -> tuple[str, list[str] | None] | None:
    """The step for the first of these units that has yet to follow a settled change."""
    for split in splits:
        if owed := [change for change in changes if change.respecified and change.split == split]:
            ids = ", ".join(str(change.id) for change in owed)
            again = " ".join(f"--change {change.code}" for change in owed)
            action = (f"rework {split} for the new {ids}, from its plan or a failing check to its final suite, then settle it "
                      f"again with project-settle {again} --respecified: its own records do not show each requirement"
                      if state_first.record_mode(project_dir / split) else
                      f"revise {split}'s plan for the new {ids}, then build what that changes: the plan is from before the change")
            return action, command("status", "--path", str(project_dir / split))
    return None


def _evidence_action(project_dir: Path,
                     units: list[tuple[str, Unit, dict[str, Any]]]) -> tuple[str, list[str] | None] | None:
    """The first step section evidence asks for, across units in manifest order: a failing rerun, changed evidence
    of a done unit, a record that no longer validates, then a section waiting for the user's ruling. A unit still
    building or finishing reaches changed evidence through its own Finish, whose integration run follows its last
    record."""
    for wanted in EVIDENCE_ORDER:
        for split, unit, row in units:
            if wanted == "stale" and unit.state != "done":
                continue
            names = [name for name, entry in unit.sections.items() if entry["state"] == wanted]
            if not names:
                continue
            listed = ", ".join(names)
            if wanted == "failing":
                return _failing(project_dir, split, listed), row["commands"]["reverify"]
            if wanted == "stale":
                if rerun := [name for name in names if _rerunnable(unit.sections[name])]:
                    files = sorted({path for name in rerun for path in unit.sections[name].get("stale_files", [])})
                    changed = (f"files its evidence hashed changed ({', '.join(files)})" if files
                               else "its re-verification record cannot be read")
                    return f"re-verify {split}: {changed}", row["commands"]["reverify"]
                return _lapsed(split, unit, names), row["commands"]["status"]
            if wanted == "invalid":
                if unread := [name for name in names if "error" in unit.sections[name]]:
                    return _restore(split, unread, unit.sections[unread[0]]["error"]), row["commands"]["status"]
                if respecified := [name for name in names if "spec" in unit.sections[name].get("changed_contract", ())]:
                    return (f"revise {split}'s plan for its changed spec.md and build again what that touches in "
                            f"{', '.join(respecified)}, then record {'it' if len(respecified) == 1 else 'them'} again"),\
                        row["commands"]["status"]
                reason = "its record no longer validates" if len(names) == 1 else "their records no longer validate"
                return f"record {split}'s {listed} again: {reason}", row["commands"]["status"]
            return f"ask the user to rule on {split}'s blocked or disputed {listed}", row["commands"]["status"]
    return None


def _unsaved_action(project_dir: Path, units: list[dict[str, Any]],
                    unsaved: list[str]) -> tuple[str, list[str] | None] | None:
    """The step for requirements that joined, left or changed units since the last postflight, which needs every spec."""
    if not unsaved:
        return None
    ids = ", ".join(unsaved)
    if missing := next((unit["unit"] for unit in units if unit["state"] == "missing"), None):
        return f"write {missing}/spec.md: project postflight needs it, to take in what the manifest changed about {ids}", None
    return (f"run project postflight from the repository's root, to take in what the manifest changed about {ids}: until then "
            "no change to it in the brief shows"), command("postflight", "--phase", "project", "--planning-dir", str(project_dir), "--strict")


def _unit_action(units: list[dict[str, Any]], requirements: list[dict[str, Any]],
                 unchecked: list[str]) -> tuple[str, list[str] | None]:
    """The first unit not done in manifest order. Once every unit is, a requirement no section covers, then one no
    unit owns. A Direct or state-first unit counts as done once its own final suite passed, though its records do not
    prove each requirement; `unchecked` names done units' sections whose records hashed no files. An area that waits to
    be taken over comes after every unit to build."""
    waiting = min((unit for unit in units if unit["state"] != "done" and not unit.get("finished")),
                  key=lambda unit: unit["state"] == "waiting", default=None)
    if waiting is None:
        if uncovered := [row for row in requirements if row["state"] == "uncovered"]:
            split = uncovered[0]["unit"]
            ids = [row["id"] for row in uncovered if row["unit"] == split]
            owner = next(unit for unit in units if unit["unit"] == split)
            them = "them" if len(ids) > 1 else "it"
            return f"cover {', '.join(ids)} in {split}'s plan: no section names {them}", owner["commands"]["status"]
        if unowned := [row["id"] for row in requirements if row["state"] == "unowned"]:
            return (f"give {', '.join(unowned)} an owning unit in the project manifest's split table: no unit owns "
                    f"{'it' if len(unowned) == 1 else 'them'}"), None
        notes = []
        if untracked := [unit["unit"] for unit in units if unit["state"] == "untracked"]:
            suites = "its own final suite" if len(untracked) == 1 else "their own final suites"
            head = f"project complete: every other unit is done and {', '.join(untracked)} passed {suites}"
            notes.append("Direct and state-first records prove the tree, not each requirement")
        else:
            head = "project complete: every unit is done"
        if unchecked:
            it, rests = ("it", "it rests") if len(unchecked) == 1 else ("them", "they rest")
            notes.append(f"{', '.join(unchecked)} hashed no files, so the ledger cannot see that evidence change: "
                         f"record {it} again with --file for each file {rests} on")
        if unproven := sum(row["state"] in {"unproven", "partly-proven"} for row in requirements):
            notes.append(f"{output.plural(unproven, 'requirement')} of adopted areas {'is' if unproven == 1 else 'are'} not fully proven: "
                         "adopt check names what no test notices")
        return ("; ".join([head, *notes]) if notes else f"{head} and no recorded evidence changed"), None
    split, unit_state = waiting["unit"], waiting["state"]
    if unit_state == "waiting":
        return f"take over the next area, {split}: {waiting['adopt_command']}", None
    if unit_state == "missing":
        return f"write {split}/spec.md: the project's unit specs are unfinished", None
    if unit_state == "unplanned":
        plan = waiting.get("plan_command")
        return (f"plan unit {split}: {plan}" if plan else f"plan unit {split} from {split}/spec.md"), None
    if unit_state == "unreadable":
        return _repair_action(waiting)
    return f"continue unit {split} ({unit_state}) as its status directs", waiting["commands"]["status"]


def project_ledger(project_dir: Path) -> dict[str, Any]:
    """The status of a project directory: each requirement's unit, state and evidence, read without writing."""
    findings: list[models.Finding] = []
    units: list[tuple[str, Unit, dict[str, Any]]] = []
    requirements: list[dict[str, Any]] = []
    changes: list[brief.Change] = []
    unsaved: list[str] = []
    if session := projects.session_finding(project_dir):
        findings.append(session)  # As manifest lint, nothing reads past an unreadable session.
    else:
        manifest = projects.read_manifest(project_dir, findings)
        if compared := projects.compare_brief(project_dir, manifest, findings):
            changes, unsaved = compared.changes, compared.unsaved
        changed = {(change.split, change.id): change for change in changes}
        for split in manifest.splits:
            unit = read_unit(project_dir / split, split in manifest.ownership.adopted)
            row = _unit_row(project_dir, split, unit, manifest)
            units.append((split, unit, row))
            for req_id in row["requirements"]:
                requirement = _requirement(req_id, split, unit, changed.get((split, req_id)))
                if "change" in requirement:
                    requirement["affects"] = _affects(project_dir, split, requirement["sections"], manifest)
                requirements.append(requirement)
        requirements.extend({"id": req_id, "unit": None, "state": "unowned", "sections": []}
                            for req_id in manifest.source_ids if req_id not in manifest.ownership.owners)
    rows = [row for _, _, row in units]
    if blocking := [item for item in findings if item.severity in {"critical", "high"}]:
        broken = "session" if blocking[0].code == "invalid-project-session" else "manifest"
        action, argv = (f"repair the project {broken}: {blocking[0].message}",
                        command("lint-project-manifest", "--planning-dir", str(project_dir)))
    else:
        unchecked = [f"{split}'s {name}" for split, unit, row in units if row["state"] == "done"
                     for name, entry in unit.sections.items() if entry["state"] == "unchecked"]
        # A unit whose records cannot be read is repaired before its change can be settled, and one not started is
        # reworked when its turn comes.
        unread = {split: row for split, unit, row in units if unit.state == "unreadable"}
        held = [_repair_action(unread[change.split]) for change in changes if change.split in unread and not change.respecified]
        started = [split for split, unit, _ in units if unit.finished or
                   unit.state not in NOT_STARTED | {"unreadable", "untracked"}]
        turn = [split for split, unit, row in units if row["state"] not in {"done", "waiting"} and not unit.finished][:1]
        turn = [split for split in turn if split not in unread]
        action, argv = (_settle_action(project_dir, [change for change in changes if change.split not in unread])
                        or next(iter(held), None) or _rework_action(project_dir, started, changes) or _evidence_action(project_dir, units)
                        or _rework_action(project_dir, turn, changes)
                        or _unsaved_action(project_dir, rows, unsaved) or _unit_action(rows, requirements, unchecked))
    loose = [_change(change) for change in changes if change.id is None]
    return {"mode": MODE,
            "ledger": {"requirements": requirements, "units": rows,
                       "summary": dict(Counter(row["state"] for row in requirements)),
                       **({"brief_changes": loose} if loose else {}),
                       "findings": [item.to_dict() for item in findings]},
            "next_action": action, **({"next_command": output.shell_command(argv)} if argv else {})}


def _eligible(project_dir: Path, split: str, adopted: bool = False) -> Unit:
    unit = read_unit(project_dir / split, adopted)
    if unit.state == "untracked":
        raise ValueError(f"{split} is a Direct or state-first unit, whose evidence covers the whole tree: rerun its "
                         "checks through its own status.")
    if unit.state not in {"building", "finishing", "done"}:
        detail = f"{unit.state}: {unit.error}" if unit.error else unit.state
        raise ValueError(f"{split} has no section records to re-verify ({detail}).")
    return unit


# A full path inside a word of a command, such as after `--root=` or `cd `. In quotes it goes on over a blank, unless that
# starts another path or an option.
_START = r"""(?:~|\$HOME|\$\{HOME\}|"\$HOME"|"\$\{HOME\}")?/(?!/)"""
_PATH = rf"""(?<=['"]){_START}(?:(?!\s+[-~/$])[^'"`:;\n])+(?=['"])|(?<![\w.~/-]){_START}(?:\\.|[^\s'"`\\:;,&|()<>])+"""


def _leads(path: Path, folder: Path) -> bool:
    """Whether a path leads to a folder. One the system refuses to look up, such as a long pattern, does not."""
    with suppress(OSError):
        return path.samefile(folder)
    return False


def _escaped(path: Path) -> str:
    """A path as a shell script spells it outside quotes."""
    return re.sub(r"[ ()&;'\"$]", r"\\\g<0>", str(path))


def _led(argv: list[str], moved: mutable_inputs.Moved) -> list[str]:
    """A recorded command with each full path into the folder that came along with a plan led to where that is now, so
    that no program or file, such as of a `.venv`, comes from another checkout."""

    def led(path: Path) -> Path | None:
        """Where a path leads now, also one spelled through a link or in another letter case."""
        root = next((folder for folder in (path, *path.parents) if _leads(folder, moved.then)), None)
        return moved.now / path.relative_to(root) if root else None

    def written(match: re.Match[str], script: bool) -> str:
        path = re.sub(r"\\(.)", r"\1", re.sub(r'^"?\$\{?HOME\}?"?', "~", match[0]))
        now = moved.now if match[1] else led(storage.expand_home(path))
        quoted = len(re.findall(r"(?<!\\)['\"]", match.string[:match.start()])) % 2
        return match[0] if now is None else _escaped(now) if script and not quoted else str(now)

    def spelled(word: str) -> str:
        script = " " in paths.sub("", word)  # A blank outside every path.
        now = paths.sub(lambda match: written(match, script), word)
        whole = led(Path(word)) if now == word and Path(word).is_absolute() else None  # One path, which may hold blanks.
        return str(whole or now)

    paths = re.compile(rf"(?<![\w.-])({re.escape(str(moved.then))})(?![\w.-])|{_PATH}")
    return [spelled(word) for word in argv]


def led(argv: list[str], moved: mutable_inputs.Moved | None, target: str) -> list[str]:
    """A recorded command as it runs where its target is now: its full paths lead there, also those into a target of its
    own, which did not come along with the plan's folder."""
    if moved is None or str(moved.target) == target:
        return argv
    argv, own = _led(argv, moved), Path(target)
    return argv if moved.target is None or own.is_relative_to(moved.then) else _led(argv, moved._replace(then=own, now=moved.target))


def _checks(unit_dir: Path, name: str, record: dict[str, Any]) -> list[list[str]]:
    """A section's recorded checks: its completion receipt's captured command, then each acceptance journey it
    recorded, as they run in the checkout that holds the unit. Evidence recorded as attestation or inspection has none."""
    result = record.get("verification_result")
    if not isinstance(result, dict) or result.get("source") != "captured":
        return []
    cases = journeys.for_section(unit_dir, name) if record.get("journeys") else {}
    moved, target = mutable_inputs.recorded_move(unit_dir, record), record["input_snapshot"]["target_dir"]
    checks: list[list[str]] = []
    for argv in (result.get("command"), *(cases.get(case, {}).get("argv") for case in record.get("journeys") or {})):
        if not (isinstance(argv, list) and verification._argv(argv)):
            raise ValueError(f"{name}'s record names a check that is not an argument list: {argv!r}")
        argv = led(argv, moved, target)
        if argv not in checks:
            checks.append(argv)
    return checks


def _bound(unit_dir: Path, name: str, record: dict[str, Any]) -> str:
    """The target a rerun checks, in the checkout that holds the unit; only a record that hashed its files names one."""
    if _hashed(record) is None:
        raise ValueError(f"{name} hashed no files when it was recorded: record it again to bind its evidence.")
    target, sure = mutable_inputs.recorded_target(unit_dir, record)
    if not sure:
        raise ValueError(f"{name} cannot be re-verified here: only its unchanged files show where they are now, so a rerun "
                         "might check others. Record it again to run its checks.")
    return str(target)


def _runs(unit_dir: Path, names: list[str], records: dict[str, Any]) -> list[dict[str, Any]]:
    """What each section's rerun runs, as the listing shows it and its approval digest binds it."""
    return [{"section": name, "record_digest": mutable_inputs.digest(records[name]),
             "target_dir": _bound(unit_dir, name, records[name]), "checks": _checks(unit_dir, name, records[name])}
            for name in names]


def _observed(unit_dir: Path, runs: list[dict[str, Any]], records: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each rerun section's evidence as it stands before anything runs. Evidence that cannot be read, or a record path
    no rerun can write, stops the whole rerun before it starts."""
    before = {}
    for run in runs:
        if not run["checks"]:
            continue
        name = run["section"]
        _, recorded = _hashed(records[name])
        try:
            _replaceable(unit_dir, name)
            before[name] = mutable_inputs.code_observations(Path(run["target_dir"]), recorded)
        except (OSError, ValueError) as exc:
            raise ValueError(f"{name} cannot be re-verified, so nothing ran: {exc}. Repair that first.") from None
    return before


def _prepare(unit_dir: Path, names: list[str]) -> None:
    """Before any check runs: the ledger folder, which Git never lists, and a copy in history of each record the rerun
    may replace. Whatever stops either stops the rerun before it starts."""
    folder = _ledger_folder(unit_dir)
    try:
        storage.ignored_folder(str(folder.parent), folder.name)
        verification._archive_receipts(unit_dir, [reverification_path(unit_dir, name) for name in names])
    except (OSError, ValueError) as exc:
        raise ValueError(f"Re-verification records cannot be kept, so nothing ran: {exc}") from None


def _moved(target: str, before: dict[str, Any]) -> tuple[list[str], str | None]:
    """The files that differ from what they were before the run; every one, with the error, when they cannot be read."""
    try:
        after = mutable_inputs.code_observations(Path(target), before)
    except (OSError, ValueError) as exc:
        return sorted(before), str(exc)
    return sorted(path for path, value in before.items() if after.get(path) != value), None


def _summary(result: dict[str, Any]) -> dict[str, Any]:
    tails = () if result["outcome"] == "passed" else ("stdout_tail", "stderr_tail")
    return {key: result[key] for key in ("command", "outcome", "exit_code", "seconds", "run_id", "tests", *tails) if key in result}


def _outcome(checks: list[dict[str, Any]]) -> str:
    """A rerun's outcome: a timeout or a check's own failure decides it, while a run that is no verdict, such as a
    program that never started or a filter that matches no test, proves nothing either way."""
    for outcome in ("timed_out", "failed"):
        if any(check["outcome"] == outcome and not verification.no_verdict(check) for check in checks):
            return outcome
    return "passed" if all(check["outcome"] == "passed" for check in checks) else "no_verdict"


def _drift(unit_dir: Path, runs: list[dict[str, Any]], before: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each section whose evidence or completion record moved while the checks ran, and how."""
    current = state.load_implementation_state(unit_dir).get("completed_sections", {})
    moved = {}
    for run in runs:
        if run["checks"]:
            files, error = _moved(run["target_dir"], before[run["section"]])
            record_moved = mutable_inputs.digest(current.get(run["section"])) != run["record_digest"]
            if files or record_moved:
                moved[run["section"]] = {"changed_files": files, **({"error": error} if error else {}),
                                         **({"record_changed": True} if record_moved else {})}
    return moved


def _rerun(unit_dir: Path, runs: list[dict[str, Any]], before: dict[str, dict[str, Any]],
           timeout: float) -> list[dict[str, Any]]:
    """Run each distinct check once, then keep a record for each section whose checks ran while every section that
    shares them held its evidence and record still."""
    keys = {run["section"]: [(run["target_dir"], tuple(argv)) for argv in run["checks"]] for run in runs}
    results: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
    for run in runs:
        for key in keys[run["section"]]:
            if key not in results:
                results[key] = verification._capture(list(key[1]), Path(key[0]), timeout)
    moved = _drift(unit_dir, runs, before)
    reported = []
    for run in runs:
        name = run["section"]
        if not run["checks"]:
            reported.append({"section": name, "outcome": "manual", "checks": [], "record_path": None})
            continue
        checks = [results[key] for key in keys[name]]
        entry = {"section": name, "checks": [_summary(check) for check in checks], "record_path": None}
        sharers = [other for other in moved
                   if other != name and moved[other]["changed_files"] and set(keys[other]) & set(keys[name])]
        if name in moved or sharers:  # A run another section's moving files fed proves nothing for either.
            files = sorted({path for other in (name, *sharers) for path in moved.get(other, {}).get("changed_files", [])})
            reported.append({**entry, **moved.get(name, {}), "outcome": "changed", "changed_files": files,
                             **({"shared_with": sharers} if sharers else {})})
            continue
        if (outcome := _outcome(checks)) == "no_verdict":
            reported.append({**entry, "outcome": outcome})
            continue
        path = reverification_path(unit_dir, name)  # `_prepare` archived the record it replaces.
        storage.write_json(path, {"version": 1, "section": name, "record_digest": run["record_digest"],
                                  "target_dir": run["target_dir"], "code": before[name], "checks": checks,
                                  "outcome": outcome, "completed_at": storage.now_iso()})
        reported.append({**entry, "outcome": outcome, "record_path": str(path)})
    return reported


def _approval(args, project_dir: Path, unit: Unit, runs: list[dict[str, Any]], digest: str) -> dict[str, Any]:
    """What the rerun would run and why, and the command that approves exactly these checks by their digest."""
    split = args.unit
    argv = command("project-reverify", "--planning-dir", str(project_dir), "--unit", split,
                   *(part for name in dict.fromkeys(args.section) for part in ("--section", name)),
                   "--timeout", f"{args.timeout:g}", "--approve", digest)
    if not args.approve:
        error = "Recorded checks never run unseen: check what these run, then run next_command."
    elif not DIGEST.fullmatch(args.approve.lower()):
        error = "--approve takes a listing's checks_sha256, 64 hex digits: check this listing, then run next_command."
    else:
        error = ("The approved digest does not match these checks: they changed since that listing, or the digest was "
                 "mistyped. Check this listing, then run next_command.")
    reasons = {run["section"]: {key: unit.sections[run["section"]][key] for key in ("state", "stale_files")
                                if key in unit.sections[run["section"]]} for run in runs}
    return {"success": False, "mode": MODE, "error_code": APPROVAL, "error": error, "unit": split,
            "checks_sha256": digest, "runs": runs, "reasons": reasons, "next_command": output.shell_command(argv)}


def _rerun_action(project_dir: Path, split: str, reported: list[dict[str, Any]],
                  ledger: dict[str, Any]) -> tuple[str, str | None]:
    def named(*outcomes: str) -> list[dict[str, Any]]:
        return [entry for entry in reported if entry["outcome"] in outcomes]

    def listed(entries: list[dict[str, Any]]) -> str:
        return ", ".join(entry["section"] for entry in entries)

    status = output.shell_command(command("status", "--path", str(project_dir / split)))
    again = output.shell_command(command("project-reverify", "--planning-dir", str(project_dir), "--unit", split))
    if not reported:
        after = f"; next, {ledger['next_action']}" if ledger.get("next_action") else ""
        return f"nothing to re-verify: no section of {split} is failing or stale{after}", ledger.get("next_command")
    if failed := named("failed", "timed_out"):
        return _failing(project_dir, split, listed(failed)), again
    if changed := named("changed"):
        files = sorted({path for entry in changed for path in entry["changed_files"]})
        moved = f"files changed while the checks ran ({', '.join(files)})" if files else "their records changed"
        return (f"rerun project-reverify once edits stop: {moved} for {split}'s {listed(changed)}; where a check writes "
                "those files itself, record its section again instead"), again
    if blind := named("no_verdict"):
        reasons = sorted({reason for entry in blind for check in entry["checks"]
                          if check["outcome"] != "passed" and (reason := verification.no_verdict(check))})
        return (f"rerun project-reverify once {split}'s checks can run, or record {listed(blind)} again with checks "
                f"that do: {listed(blind)} gave no verdict ({'; '.join(reasons)})"), again
    if manual := named("manual"):
        record, its = ("it", "its") if len(manual) == 1 else ("them", "their")
        return ((f"inspect {split}'s {listed(manual)} again and record {record}: {its} evidence was attested or "
                 "inspected, so nothing reruns"), status)
    return ledger["next_action"], ledger.get("next_command")


def _reverify(args, again: Callable[..., tuple[dict[str, Any], int]]) -> tuple[dict[str, Any], int]:
    project = storage.resolve_path(args.planning_dir)
    if not 0 < args.timeout <= 86400:
        raise ValueError("Use a timeout from 1 to 86400 seconds.")
    if not storage.has_record(project / "project-manifest.md"):
        raise ValueError(f"{project} holds no project-manifest.md: project-reverify re-verifies a project's units.")
    if session := projects.session_finding(project):
        raise ValueError(session.message)
    manifest = projects.read_manifest(project, [])
    split, unit_dir = args.unit, project / args.unit
    if split not in manifest.splits:
        raise ValueError(f"{split} is not a unit of {manifest.path}; its units: {', '.join(manifest.splits) or 'none'}.")
    # Before the lock, which writes into the unit's implementation folder.
    if (unit := _eligible(project, split, split in manifest.ownership.adopted)).adopted:
        return again(args, project, unit)
    with verification._verification_lock(unit_dir):
        unit = _eligible(project, split)
        recorded = [name for name, entry in unit.sections.items() if entry["status"] == "recorded"]
        for name in args.section:
            if name in recorded:
                continue
            entry = unit.sections.get(name)
            reason = (f"{name} is not a section of {split}" if entry is None else
                      _restore(split, [name], entry["error"]).removesuffix(".") if "error" in entry else
                      f"{name}'s record no longer validates: record it again" if entry["status"] == "invalid" else
                      f"{name} has no section record yet ({entry['state']})")
            raise ValueError(f"{reason}. Only valid section records re-verify; {split}'s recorded sections: "
                             f"{', '.join(recorded) or 'none'}.")
        names = list(dict.fromkeys(args.section)) or [name for name, entry in unit.sections.items()
                                                      if _rerunnable(entry)]
        if lapsed := [name for name, entry in unit.sections.items() if entry["state"] == "stale" and (
                "gone" in entry if name in names else not names)]:
            raise ValueError(f"Nothing can re-verify {', '.join(lapsed) if names else split}: {_lapsed(split, unit, lapsed)}.")
        records = state.load_implementation_state(unit_dir).get("completed_sections", {})
        runs = _runs(unit_dir, names, records)
        before = _observed(unit_dir, runs, records)
        digest = mutable_inputs.digest({"unit": split, "runs": runs})
        if any(run["checks"] for run in runs) and (args.approve or "").lower() != digest:
            return _approval(args, project, unit, runs, digest), 1
        if before:
            _prepare(unit_dir, list(before))
        reported = _rerun(unit_dir, runs, before, args.timeout) if runs else []
    ledger = project_ledger(project)
    action, shown = _rerun_action(project, split, reported, ledger)
    unproven = [f"{entry['section']} {entry['outcome']}" for entry in reported if entry["outcome"] != "passed"]
    payload = {"success": not unproven, "mode": MODE, "planning_dir": str(project), "unit": split,
               "sections": reported, "requirements": [row for row in ledger["ledger"]["requirements"]
                                                      if row["unit"] == split],
               **({"error": f"Re-verification of {split} did not pass: {', '.join(unproven)}."} if unproven else {}),
               "next_action": action, **({"next_command": shown} if shown else {})}
    from .status import _with_debug  # Status reads this module's ledger; its debug case leads here as there.

    return _with_debug(payload, project, True), 1 if unproven else 0


def reverify(args, again: Callable[..., tuple[dict[str, Any], int]]) -> int:
    """List a unit's recorded checks, then rerun them once their digest comes back approved. `again` does so for an
    adopted area."""
    try:
        payload, code = _reverify(args, again)
    except (OSError, ValueError) as exc:
        return output.print_json({"success": False, **output.error_fields(exc)}, 1)
    return output.print_json(payload, code, text=rerun_text)


def settle(args) -> int:
    """`project-settle`: take the brief's new wording for the changes named, and give the project's next step."""
    project = storage.resolve_path(args.planning_dir)
    try:
        if not storage.has_record(project / "project-manifest.md"):
            raise ValueError(f"{project} holds no project-manifest.md: project-settle settles changes in a project's brief.")
        if session := projects.session_finding(project):
            raise ValueError(session.message)
        if args.same_meaning is not None and not markdown.substantive(args.same_meaning):
            raise ValueError("--same-meaning needs the user's own words: only they can rule that the meaning is the same.")
        if args.same_meaning is not None and args.touches:
            raise ValueError("--touches goes with --respecified: a change that keeps the meaning touches no requirement.")
        settled = brief.settle(project, projects.read_manifest(project, []), args.change, args.same_meaning, args.touches)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:  # The last where Git cannot list a unit's tree.
        return output.print_json({"success": False, "settled": [], **output.error_fields(exc)}, 1)
    view = project_ledger(project)
    return output.print_json({"success": True, "settled": [change.id or change.source for change in settled],
                              **{key: view[key] for key in ("next_action", "next_command") if key in view}},
                             text=lambda view: _closing([f"Settled: {', '.join(view['settled'])}"], view))


def text(payload: dict[str, Any]) -> list[str]:
    """`status --pretty` for a project: one line per unit and per requirement, then the next action."""
    ledger = payload["ledger"]
    lines = [f"Project ledger · {payload['planning_dir']}"]
    verified = Counter(row["unit"] for row in ledger["requirements"] if row["state"] == "verified")
    for unit in ledger["units"]:
        after = f" · after {', '.join(unit['depends_on'])}" if unit["depends_on"] else ""
        state_text = unit["state"] + (" (final suite passed)" if unit.get("finished") else " (adopted)" if unit.get("adopted") else "")
        if unit.get("adopted") and unit["state"] == "done":  # Its list is, whatever is proven.
            state_text = f"listed, {verified[unit['unit']]} of {len(unit['requirements'])} verified (adopted)"
        lines.append(f"Unit {unit['unit']} · {state_text} · {', '.join(unit['requirements']) or 'no requirements'}{after}")
    for row in ledger["requirements"]:
        errors = [error for entry in row["sections"]
                  if (error := entry.get("error") or entry.get("reverification", {}).get("error"))]
        failed = [f"{entry['section']} {_verdict(check)}" for entry in row["sections"]
                  for check in entry.get("reverification", {}).get("checks", [])]
        why = [reason for entry in row["sections"] for reason in entry.get("why", [])]  # Of an adopted requirement.
        why[SHOWN:] = [f"and {len(why) - SHOWN} more"] if len(why) > SHOWN else []
        changed = [f"changed: {', '.join(row['stale_files'])}"] if row.get("stale_files") and not why else []
        detail = "".join(f" · {part}" for part in ("; ".join(failed), *changed, "; ".join([*errors, *why])) if part)
        if "change" in row:
            affects = row["affects"]
            lines.extend(_reworded(f"{row['id']} · {row['unit']}", row["change"], detail))
            if reached := [*affects["files"], *affects["tests"], *(f"unit {unit}" for unit in affects["units"])]:
                lines.append(f"  affects: {', '.join(reached)}")
            continue
        lines.append(f"{row['id']} · {row['unit'] or 'no unit'} · {row['state']}{detail}")
    for change in ledger.get("brief_changes", []):
        lines.extend(_reworded("No requirement", change))
    lines.extend(f"Finding: {item['severity']} {item['code']} · {item['message']}" for item in ledger["findings"])
    return _closing(lines, payload)


def _reworded(what: str, change: dict[str, Any], detail: str = "") -> list[str]:
    state_text = "changed (respecified)" if change.get("respecified") else "changed"
    return [f"{what} · {state_text} · {change['source']} · {change['code']}{detail}",
            *(f"  {key}: {change[key]}" for key in ("was", "now") if key in change)]


def rerun_text(payload: dict[str, Any]) -> list[str]:
    """`project-reverify --pretty`: every check a listing asks to approve, in full, or each section's rerun."""
    approval = payload.get("error_code") == APPROVAL
    lines = [f"Project re-verification · {payload['unit']}" + (" · approval needed" if approval else "")]
    for run in payload.get("runs", []):
        reason = payload.get("reasons", {}).get(run["section"], {})
        files = f": {', '.join(reason['stale_files'])}" if reason.get("stale_files") else ""
        why = f" · {reason['state']}{files}" if reason.get("state") else ""
        lines.append(f"{run['section']}{why} · in {run['target_dir']}" + ("" if run["checks"] else " · nothing reruns"))
        lines.extend(f"  {output.pretty_command(argv)}" for argv in run["checks"])
    for entry in payload.get("sections", []):
        changed = f" · changed: {', '.join(entry['changed_files'])}" if entry.get("changed_files") else ""
        lines.append(f"{entry['section']} · {entry['outcome']}{changed}")
        if entry.get("record_changed"):
            lines.append("  Its completion record changed during the run.")
        if entry.get("shared_with"):
            lines.append(f"  Its checks ran for {', '.join(entry['shared_with'])} too, whose files moved.")
        if entry.get("error"):
            lines.append(f"  {entry['error']}")
        for check in entry["checks"]:
            lines.append(f"  {output.pretty_command(check['command'])} · {_verdict(check)}")
            lines.extend(f"    {line}" for key in ("stderr_tail", "stdout_tail")
                         for line in str(check.get(key) or "").splitlines()[-TAIL_LINES:])
        if entry.get("record_path"):
            lines.append(f"  Record: {entry['record_path']}")
    lines.extend(f"{row['id']} · {row['state']}" for row in payload.get("requirements", []))
    if approval:
        lines.append(f"Checks digest: {payload['checks_sha256']}")
    if payload.get("error"):
        lines.append(f"{'Approval' if approval else 'Error'}: {payload['error']}")
    return _closing(lines, payload)


def _verdict(check: dict[str, Any]) -> str:
    """A rerun check's outcome as --pretty shows it: a run that is no verdict is named as such."""
    code = check.get("exit_code")
    if check["outcome"] == "passed":
        return "passed"
    if reason := verification.no_verdict(check):
        return f"no verdict (exit {code}: {reason})"
    return check["outcome"] if code is None else f"{check['outcome']} (exit {code})"


def _closing(lines: list[str], payload: dict[str, Any]) -> list[str]:
    """The next step and usage, with any line that would not print as itself shown escaped."""
    if payload.get("next_action"):
        lines.append(f"Next action: {payload['next_action']}")
    if payload.get("next_command"):
        lines.append(f"Next command: {payload['next_command']}")
    lines.extend(output.format_usage(payload.get("usage")))
    return output.printable_lines(lines)
