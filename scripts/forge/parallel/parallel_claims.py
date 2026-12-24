"""Hold what a worker says against its files, its recorded runs and its change: its words count for nothing by themselves."""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
import os
from pathlib import Path, PurePosixPath
import re
from typing import Any, NamedTuple

from ..changes import change_snapshot as _change_snapshot
from ..changes import integrity as _integrity
from ..changes import leftovers as _leftovers
from ..changes import provenance as _provenance
from ..checks import compatibility as _compatibility
from ..checks import mutable_inputs as _mutable_inputs
from ..checks import red_runs as _red_runs
from ..core import markdown as _markdown
from ..core import output as _output
from ..core import storage as _storage
from ..core.command_args import command
from ..plan import sections as _sections
from ..project import journeys as _journeys
from . import parallel_checks as _checks
from . import parallel_collisions as _collisions
from . import parallel_ledger as _ledger
from . import parallel_packet as _packet
from . import parallel_worktree as _worktree

DONE, BLOCKED = "done", "blocked"
OUTSIDE, THEIRS, HIDDEN = "outside", "theirs", "hidden"  # A file that no section names, one that another section does, and one that Git ignores.
MANY = 8  # More files than this of one folder are named by the folder.
MARKED = re.compile(r"[<>]{7} \S")  # Git's marks around the two sides of a conflict.


class Finding(NamedTuple):
    """One thing that a worker's words and its work disagree on."""
    kind: str
    at: str  # The file or the command it is about.
    says: str
    judged: bool = False  # A good reason settles it too. Otherwise only a change does.

    @property
    def name(self) -> str:
        return f"{self.kind}:{self.at}" if self.at else self.kind

    def row(self) -> dict[str, Any]:
        return {"id": self.name, "says": self.says, "judged": self.judged}


def told_path(worker: _ledger.Worker) -> Path:
    return _packet.folder(worker) / f"{worker.short}-told.json"


def told(worker: _ledger.Worker) -> dict[str, Any]:
    """What a worker reported last, or nothing. Another program wrote it, so only what has the right shape counts."""
    try:
        saved = _storage.load_json(told_path(worker))
        at = datetime.fromisoformat(saved["at"]).astimezone(UTC).isoformat()
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    texts = {name: value if isinstance(value := saved.get(name), str) else "" for name in ("status", "summary", "message", "question")}
    lists = {name: [item for item in value if isinstance(item, str)] if isinstance(value := saved.get(name), list) else [] for name in ("files", "tests", "waiver", "told")}
    return {**texts, **lists, "at": at} if texts["status"] in {DONE, BLOCKED} else {}


def compare(run: _ledger.Run, worker: _ledger.Worker, said: dict[str, Any]) -> list[Finding]:
    """Everything in a worker's worktree that its words or its section contradict, without what was settled with a reason."""
    if not said:
        return [Finding("no-report", "", "it ended without a report")]
    try:
        text = _diff(worker)
        # Moved files under both names, as the plan names files.
        changed = sorted({_from_target(worker, path) for change in _integrity.parse_diff(text) for path in (change.path, change.old_path) if path})
        found = [*_branch(worker), *_files(run, worker, said, changed), *_runs(worker, said, changed), *_change(worker, text)]
    except _integrity.IntegrityError as exc:
        raise ValueError(str(exc)) from exc
    return sorted((item for item in dict.fromkeys(found) if item.name not in worker.accepted), key=lambda item: item.judged)


def _branch(worker: _ledger.Worker) -> Iterator[Finding]:
    root = Path(worker.worktree)
    if (on := _ledger.branch(root) or "no branch") != worker.branch:
        yield Finding("branch", "", f"its worktree is on {on} and not on {worker.branch}, which it was given")
    elif not any(_provenance.is_ancestor(root, worker.base, side) for side in ("HEAD", "MERGE_HEAD")):  # The second while it settles a clash.
        yield Finding("base-moved", "", f"its branch no longer holds {worker.base[:9]}, the commit it was to build on")
    if _packet.contract(worker.plan, worker.short) != _packet.contract(worker.planning, worker.short):
        yield Finding("plan-changed", "", "the plan says something else about its section than it did at the hand-out")


# Its files

def _diff(worker: _ledger.Worker) -> str:
    """The worktree as it is, and as it would be committed, against the commit it builds on."""
    root = Path(worker.worktree)
    with _worktree.scratch_index(root, worker.leave_out, "--intent-to-add") as env:
        env.pop("GIT_DIFF_OPTS", None)  # It could widen the hunks, which are read one by one.
        ran = _integrity._git(root, "-c", f"core.bigFileThreshold={_change_snapshot.MAX_TEXT}", "diff", "--no-color", "--no-ext-diff", "--no-textconv",
                              "--unified=1", "--inter-hunk-context=0", "--find-renames", "--src-prefix=a/", "--dst-prefix=b/", "--submodule=short", worker.base,
                              "--", *_worktree.besides(worker.leave_out), env=env)
    return _integrity._checked(ran, "compare the worktree").stdout.decode("utf-8", "replace")


def _from_target(worker: _ledger.Worker, path: str) -> str:
    """A path from the checkout's root as the plan names it, from the folder it builds in. One outside that folder starts with a slash."""
    inside = PurePosixPath(Path(worker.target).relative_to(worker.worktree).as_posix())
    return str(PurePosixPath(path).relative_to(inside)) if PurePosixPath(path).is_relative_to(inside) else f"/{path}"


def _reported(worker: _ledger.Worker, said: dict[str, Any]) -> set[str]:
    """The files that a worker names, as the plan names files: it may give them in full, or from the root of its worktree."""
    top, target, found = Path(worker.worktree), Path(worker.target), set()
    for name in said.get("files", []):
        place = next((path for path in (target / name, top / name) if os.path.lexists(path)), target / name)
        place = Path(os.path.realpath(place.parent), place.name)  # The file itself may be a link.
        found.add(_from_target(worker, place.relative_to(top).as_posix()) if place.is_relative_to(top) else name)
    return found


def only_there(run: _ledger.Run, worker: _ledger.Worker, said: dict[str, Any]) -> list[str]:
    """What a section owns, its worker names or its settings got new that Git ignores, so that it does not come in and its worktree alone has it."""
    accepted = {name.partition(":")[2] for name in worker.accepted if name.startswith(f"{HIDDEN}:")}
    settings = {_from_target(worker, name) for name in _worktree.settings_changed(Path(run.root), Path(worker.worktree))}
    places = {os.path.join(worker.worktree, name[1:]) if name.startswith("/") else os.path.join(worker.target, name): name
              for name in sorted({*worker.owned, *_reported(worker, said), *accepted, *settings})}
    there = "\0".join(filter(os.path.lexists, places)).encode("utf-8", "surrogateescape")
    ignored = _provenance.git_bytes(Path(worker.target), "check-ignore", "-z", "--stdin", check=False, data=there)
    return [places[place.decode("utf-8", "surrogateescape")] for place in (ignored or b"").split(b"\0") if place]


def _may_write(run: _ledger.Run, worker: _ledger.Worker, path: str) -> bool:
    """Whether a section may write a file: it owns it or its folder, the hand-out named it, every section may, or it is the snapshot of a test
    that it owns."""
    place = PurePosixPath(path)
    return (_collisions._owns([*worker.owned, *run.options.get("share", [])], path) or path in worker.meets
            or place.parent.name == "__snapshots__" and any(place.name.startswith(PurePosixPath(name).stem) for name in worker.owned))


def _others_files(run: _ledger.Run, worker: _ledger.Worker) -> list[tuple[str, list[str]]]:
    """The other sections, of its plan or in other hands, with the files that belong to each."""
    planning = Path(worker.planning)
    return [*((name, _sections.section_metrics(name, planning / "sections" / f"{name}.md", {})["files"])
              for name in _sections.check_section_progress(planning).get("sections", []) if name != worker.short),
            *((other.section, other.owned) for other in run.open_workers if other.section != worker.section)]


def _strangers(run: _ledger.Run, worker: _ledger.Worker, changed: Iterable[str]) -> list[Finding]:
    """The files among those that changed which the section may not write and that nobody accepted, many of one folder by its name."""
    strange = [path for path in changed if not _may_write(run, worker, path)]
    others, folders = _others_files(run, worker) if strange else [], tuple(name for name in worker.accepted if name.endswith("/"))
    groups: dict[tuple[str, str], list[str]] = {}
    for path in strange:
        whose = next((name for name, files in others if _collisions._owns(files, path)), "")
        if not (name := f"{THEIRS if whose else OUTSIDE}:{path}").startswith(folders) and name not in worker.accepted:
            top, inside, _ = path.lstrip("/").partition("/")
            groups.setdefault((whose, top if inside else path), []).append(path)
    found = []
    for (whose, _), paths in groups.items():
        kind, which = (THEIRS, f"belongs to {whose}") if whose else (OUTSIDE, "its section does not name")
        if len(paths) > MANY:
            folder = os.path.commonpath(paths).replace(os.sep, "/") + "/"
            found.append(Finding(kind, folder, f"it changed {len(paths)} files in {folder}, such as {paths[0]}, which {which}", True))
        else:
            found += [Finding(kind, path, f"it changed {path}, which {which}", True) for path in paths]
    return found


def slipped_in(run: _ledger.Run, worker: _ledger.Worker, commit: str) -> list[Finding]:
    """What a commit of a worker's work holds beyond its section, as a commit hook can add it."""
    listed = _provenance.git(Path(worker.worktree), "diff", "--name-only", "--no-renames", "-z", worker.base, commit) or ""
    return _strangers(run, worker, [_from_target(worker, name) for name in listed.split("\0") if name])


def _files(run: _ledger.Run, worker: _ledger.Worker, said: dict[str, Any], changed: list[str]) -> Iterator[Finding]:
    if not changed:
        yield Finding("nothing-changed", "", "it changed no file")
        return
    yield from _strangers(run, worker, changed)
    hidden = only_there(run, worker, said)
    for path in hidden:
        yield Finding(HIDDEN, path, f"Git ignores {path}, so it would not come in", True)
    for path in sorted(_reported(worker, said) - {*changed, *hidden}):
        if not any(_collisions._owns([path], name) for name in changed):  # It may name a folder.
            yield Finding("unchanged", path, f"it says that it changed {path}, and it did not", True)
    for path in worker.owned:
        if not (Path(worker.target) / path).exists() and path not in changed:
            yield Finding("missing", path, f"its section names {path}, which is not there", True)


# Its runs

def runs_of(worker: _ledger.Worker, check: list[str]) -> list[dict[str, Any]]:
    """The recorded runs of a check in a worker's worktree, oldest first."""
    return [receipt for receipt in _red_runs._receipts(Path(worker.plan), worker.short) if _checks.covers(receipt.get("command"), check)]


def _runs(worker: _ledger.Worker, said: dict[str, Any], changed: list[str]) -> Iterator[Finding]:
    planning, target = Path(worker.plan), Path(worker.target)
    if _checks.inspected(worker.plan, worker.short):
        if not _markdown.substantive(said.get("summary")):
            yield Finding("no-evidence", "", "its section asks for an inspection, and its report does not say what it saw")
        return
    now = _mutable_inputs.verification_snapshot(planning, target, worker.short)
    checks = _checks.checks(worker.plan, worker.short)
    for check in checks:
        yield from _ran(worker, check, now, "its section asks for")
    for claim in filter(None, map(_checks.words, said["tests"])):
        if not any(_checks.covers(claim, check) for check in checks):
            yield from _ran(worker, claim, now, "it says that it ran")
    greens = [run for check in checks for run in runs_of(worker, check)[-1:] if _red_runs._passes(run) and run["snapshot"] == now]
    if greens and (why := _no_red(worker, greens, said, changed)):
        yield Finding("no-red", "", why)
    for row in _journeys.observed(planning, target, worker.short, _journeys.for_section(planning, worker.short)):
        if row["status"] != "passed":
            yield Finding("journey", row["id"], f"the acceptance journey {row['id']} is {row['status']}")
    pair = _compatibility.status(planning, target, worker.short)
    if pair["stage"] not in {None, "complete"}:
        yield Finding("callers", "", f"the check of its callers before and after the change is not recorded{': ' + pair['error'] if pair['error'] else ''}")


def _ran(worker: _ledger.Worker, check: list[str], now: dict[str, Any], who: str) -> Iterator[Finding]:
    shown = _output.pretty_command(check)
    runs = runs_of(worker, check)
    if not runs:
        yield Finding("not-run", shown, f"{who} `{shown}`, and no recorded run shows it")
    elif not _red_runs._passes(runs[-1]):
        yield Finding("failed", shown, f"`{shown}` did not pass in its last recorded run (exit {runs[-1].get('exit_code')})")
    elif runs[-1]["snapshot"] != now:
        yield Finding("stale", shown, f"something changed after `{shown}` passed, so that run shows nothing of the files as they are")


def _no_red(worker: _ledger.Worker, greens: list[dict[str, Any]], said: dict[str, Any], changed: list[str]) -> str:
    """Why no check of a section shows that its change made the difference, or nothing when one does."""
    planning, target = Path(worker.plan), Path(worker.target)
    changed = [path for path in changed if not path.startswith("/")]
    waiver = said["waiver"] if len(said["waiver"]) == 2 else None
    why = ""
    for green in greens:
        record = {"verification_result": green, "files_changed": changed, "test_files": [path for path in changed if _markdown.is_test_path(path)]}
        try:
            _red_runs.proof(planning, target, worker.short, record, waiver)
            return ""
        except _red_runs.RedRunError as exc:
            shown = _output.pretty_command(green["command"])
            why = str(exc) if exc.code != "missing-red-run" else (
                f"no recorded run shows `{shown}` failing before the change. This records one in a copy: `"
                + _output.shell_command(command("implement-verify", "--planning-dir", worker.plan, "--target-dir", worker.target, "--section", worker.short,
                                                "--before", worker.base[:12], "--", *green["command"])) + "`. Then record the check passing again")
    return why


# Its change

def _change(worker: _ledger.Worker, text: str) -> Iterator[Finding]:
    for change in _integrity.parse_diff(text):
        if any(MARKED.match(line) for hunk in change.hunks for _, line in hunk.added):
            yield Finding("conflict", _from_target(worker, change.path), f"{change.path} still holds the marks of a conflict")
    weaker: dict[str, list[str]] = {}
    for flag in _integrity.weakened(text):
        weaker.setdefault(flag["path"], []).append(flag["kind"] + (f" at line {flag['line']}" if flag["line"] else ""))
    for path, flags in weaker.items():
        yield Finding("weakened", _from_target(worker, path), f"checks in {path} say less than before: {_markdown.some(flags, 3)}", True)
    files, project = _leftovers.changed_files(Path(worker.worktree), worker.base, None)
    stand_ins: dict[str, _leftovers.Finding] = {}
    for item in _leftovers.judge([file for file in files if not _collisions._owns(worker.leave_out, file.path)], project):
        if item.kind == "placeholder":
            stand_ins.setdefault(item.path, item)
    for path, item in stand_ins.items():
        yield Finding("stand-in", _from_target(worker, path), f"{path}:{item.line} holds a stand-in for real work: {_markdown.brief(item.text, 100)}", True)


# The commands

def look(run: _ledger.Run, worker: _ledger.Worker) -> list[Finding]:
    """Compare a worker's words with its work, and keep what was found."""
    found = compare(run, worker, told(worker))
    with _ledger.edit(run) as saved:
        saved.workers[worker.section].found = [item.row() for item in found]
        saved.workers[worker.section].checked = _ledger.now()
    return found


def report(args: argparse.Namespace) -> int:
    """A worker says that it is done or cannot go on. The answer names what its files and recorded runs contradict."""
    planning = _storage.resolve_path(args.planning_dir)
    if (mine := _ledger.mine(planning)) is None:
        raise ValueError("Only a worker reports, from the worktree that parallel start or parallel run made for it.")
    run, worker = mine
    if args.status == BLOCKED and not args.question:
        raise ValueError("Say with --question what keeps you from going on.")
    said = {"status": args.status, "summary": args.summary or "", "files": args.changed, "tests": args.ran, "message": args.message or "",
            "question": args.question or "", "waiver": args.red_waiver or [], "at": _ledger.now()}
    found = compare(run, worker, said) if args.status == DONE else []
    _storage.write_json(told_path(worker), {**said, "told": [item.name for item in found]})
    return _output.print_json({"success": not found, "section": worker.section, "open": [item.row() for item in found],
                               "next_action": ("Settle each of these, and report again. If one is meant, say why in --summary." if found else
                                               "You are done: end here." if args.status == DONE else "End here. The coordinator reads your question.")},
                              1 if found else 0, text=_told_text)


def _told_text(answer: dict[str, Any]) -> list[str]:
    return [*(f"- {item['says']}" for item in answer["open"]), answer["next_action"]]


def accept(run: _ledger.Run, worker: _ledger.Worker, names: Iterable[str], reason: str) -> None:
    """Settle mismatches that are as they should be. A run that is missing or failed is settled by a run alone."""
    found = {row["id"]: row for row in worker.found}
    for name in names:
        if name not in found:
            raise ValueError(f"{worker.section} has no open mismatch {name}: {', '.join(found) or 'none is open'}.")
        if not found[name]["judged"]:
            raise ValueError(f"No reason settles {name}: {found[name]['says']}. Send it back with parallel resume.")
    if not _markdown.substantive(reason):
        raise ValueError("Say with --reason why this is as it should be.")
    with _ledger.edit(run) as saved:
        kept = saved.workers[worker.section]
        kept.accepted |= {name: reason.strip() for name in names}
        kept.found = [row for row in kept.found if row["id"] not in kept.accepted]


def check(args: argparse.Namespace) -> int:
    """Hold what the workers say against what they did, or settle a mismatch with a reason."""
    with _ledger.coordinate(args) as run:
        chosen = [run.worker(args.section)] if args.section else run.open_workers
        if args.accept:
            if not args.section:
                raise ValueError("Say with --section whose mismatch this is.")
            accept(run, chosen[0], args.accept, args.reason or "")
        else:
            for worker in chosen:
                look(run, worker)
        rows = [{"section": worker.section, "open": run.workers[worker.section].found} for worker in chosen if not worker.recorded_at]
        good = not any(row["open"] for row in rows)
        return _output.print_json({"success": good, "sections": rows}, 0 if good else 1, text=_check_text)


def _check_text(answer: dict[str, Any]) -> list[str]:
    lines = []
    for row in answer["sections"]:
        lines += [f"{row['section']}: {'' if row['open'] else 'nothing is open'}", *(f"  {item['id']}: {item['says']}" for item in row["open"])]
    return lines or ["Nothing is handed out."]
