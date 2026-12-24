"""Bring a worker's section into the coordinator's branch: merge it, show there that it works, and record it.

Whatever fails on the way takes the merge back, and says whether its worker can repair that.
"""

from __future__ import annotations

import argparse
from collections.abc import Collection
import os
from pathlib import Path, PurePosixPath
import re
import time
from typing import Any

from ..changes import provenance as _provenance
from ..checks import compatibility as _compatibility
from ..checks import red_runs as _red_runs
from ..checks import verification as _verification
from ..core import output as _output
from ..core import policy as _policy
from ..core import recognize_tests as _recognize_tests
from ..core import wording as _wording
from ..implement import state as _state
from ..project import journeys as _journeys
from ..pull_requests import pr_conflicts as _pr_conflicts
from . import parallel_checks as _checks
from . import parallel_claims as _claims
from . import parallel_collisions as _collisions
from . import parallel_cost as _cost
from . import parallel_ledger as _ledger
from . import parallel_marker as _marker
from . import parallel_packet as _packet
from . import parallel_scope as _scope
from . import parallel_worker as _worker
from . import parallel_worktree as _worktree

SECONDS = 540  # For one check, as implement-verify takes it.
DEFERRED = ["--review-status", _policy.DEFERRED_REVIEW]  # How a section is recorded whose review waits for the one of the whole change.
# Tests that stand in a source file: Rust's, its examples in comments, those of Python and Elixir, Vitest's, Zig's and D's.
INSIDE = re.compile(r"#\[(?:\w+::)*test\b|#\[cfg\(test\)\]|^\s*//[/!]\s*```|^[\s/#*!]*(?:>>>|iex(?:\(\d+\))?>) |\bimport\.meta\.vitest\b|^\s*(?:test \"[^\"]*\"|unittest)\s*\{")


class NotIn(ValueError):
    """Why a section is not in. `theirs` when its worker can repair that; else the coordinator has to."""

    def __init__(self, kind: str, says: str, *, theirs: bool = False):
        super().__init__(says)
        self.kind, self.theirs = kind, theirs


class _Merge:
    """One section on its way in."""

    def __init__(self, run: _ledger.Run, worker: _ledger.Worker, review: Collection[str], waiver: list[str] | None):
        self.run, self.worker, self.review = run, worker, review
        self.root, self.target, self.planning = Path(run.root), worker.home(run.root), Path(worker.planning)
        self.said, self.waiver = _claims.told(worker), waiver
        self.plan = _scope.plan_paths(self.planning, self.target, self.root)
        self.seconds = float(run.options.get("timeout") or SECONDS)
        self.before = self.after = ""
        self.changed: list[str] = []  # What came in with the merge, from the checkout's root.
        self.ran: list[list[str]] = []

    def here(self, argv: list[str]) -> list[str]:
        """A command from the worktree as it runs in this checkout."""
        return [word.replace(self.worker.worktree, str(self.root)) for word in argv]

    def capture(self, *words: str) -> dict[str, Any]:
        """Record a run of this section in the coordinator's checkout."""
        return _packet.helper("implement-verify", "--planning-dir", str(self.planning), "--target-dir", str(self.target), "--section", self.worker.short,
                              "--timeout", str(self.seconds), *words, folder=self.target, seconds=self.seconds + 180)[1]

    def passes(self, *words: str) -> None:
        """Record a run that has to pass."""
        answer = self.capture(*words)
        if not answer["success"]:
            argv = list(words[words.index("--") + 1:])
            self.fails(argv, "\n".join(filter(None, (answer.get("stdout_tail"), answer.get("stderr_tail")))) if "outcome" in answer else str(answer.get("error")))

    def fails(self, argv: list[str], said: str) -> None:
        """A check that passed in the worktree fails here: because of what came in since its worker saw it, or because of this checkout."""
        shown, end = _wording.pretty_command(argv), "\n".join(said.splitlines()[-15:])
        if self.worker.base != self.before:
            raise NotIn("together", f"with what came in since it started, `{shown}` fails:\n{end}", theirs=True)
        raise NotIn("here", f"`{shown}` passes in {self.worker.worktree} and fails in {self.root}, although the files are the same:\n{end}")

    # The steps

    def set_up(self) -> None:
        """What the plan notes of a section before its source changes: where it starts, and how its callers behaved."""
        if answer := _helped(self.target, "implement-setup", "--sections-dir", str(self.planning / "sections"), "--target-dir", str(self.target),
                             "--section", self.worker.short, "--flight", "off"):
            raise NotIn("plan", f"its plan cannot be set up in {self.root}: {answer}")
        pair = _compatibility.status(self.planning, self.target, self.worker.short)
        if pair["stage"] == "baseline":
            self.passes("--stage", "baseline", "--", *self.callers())

    def callers(self) -> list[str]:
        """The check of its callers, as its worker ran it."""
        pair = _compatibility.status(Path(self.worker.plan), Path(self.worker.target), self.worker.short)
        if not pair.get("command"):
            raise NotIn("callers", f"the check of its callers is not recorded in its worktree: {pair['error'] or pair['stage']}", theirs=True)
        return self.here(pair["command"])

    def merge(self) -> None:
        """Commit what the worker left on its branch, and merge that, unless a command that ended too early or the user did."""
        worker, root = self.worker, self.root
        self.before = head = _provenance.commit_id(root, "HEAD") or ""
        if _provenance.commit_id(root, "MERGE_HEAD"):
            raise NotIn("checkout", f"a merge is in progress in {root}: finish it, or take it back with git merge --abort")
        if left := _worktree.changed(root, self.plan, untracked=False):
            raise NotIn("checkout", f"{root} has changes that no commit has, so nothing can be merged there: {_wording.some(left)}. Commit them or set them aside")
        if worker.commit and self._merged(worker.commit):
            return
        self.set_up()
        try:
            commit = _worktree.collect(Path(worker.worktree), worker.branch, worker.leave_out, worker.base,
                                       _wording.brief(self.said.get("message", ""), 100) or f"Build {worker.section}")
        except ValueError as exc:
            if why := _worktree.refuses_commits(Path(worker.worktree)):
                raise NotIn("checkout", f"Git makes no commit in {worker.worktree}: {why}") from exc
            raise NotIn("commit", f"its files cannot be committed: {exc}", theirs=True) from exc
        if added := _claims.slipped_in(self.run, worker, commit):
            raise NotIn("commit", f"its commit holds more than what was checked, as a commit hook can add it: {'; '.join(item.says for item in added)}", theirs=True)
        self.worker = worker = _ledger.change(self.run, worker.section, commit=commit, merging=head)
        if self._merged(commit):
            return
        code, said = _worktree.run(root, ["git", "merge", "--no-ff", "--no-edit", worker.branch])
        if code and _provenance.git(root, "diff", "--name-only", "--diff-filter=U"):
            _worktree.git(root, "merge", "--abort")
            raise NotIn("conflict", self._clash(head), theirs=True)
        if code:
            _worktree.run(root, ["git", "merge", "--abort"])
            raise NotIn("checkout", f"Git does not merge it into {root}: {said}")
        self._merged(commit)

    def _merged(self, commit: str) -> bool:
        """Whether the worker's commit is in this branch, and since which merge."""
        if not (merge := _brought_in(self.root, self.worker.base, commit)):
            return False
        self.before, self.after = _provenance.commit_id(self.root, f"{merge}^1") or "", merge
        listed = _provenance.git(self.root, "diff", "--name-only", "--no-renames", "-z", self.before, self.after) or ""
        self.changed = [name for name in listed.split("\0") if name]
        return True

    def _clash(self, head: str) -> str:
        """Put a clash into the worktree, where its worker can settle it, and say what each side wanted."""
        folder, base = Path(self.worker.worktree), self.worker.base
        _follow(self.run, self.worker, head, commit=False)
        paths = [f":(literal,top){name}" for name in (_provenance.git(folder, "diff", "--name-only", "--diff-filter=U", "-z") or "").split("\0") if name]
        others = [other.section for other in self.run.workers.values() if other.merge and not _provenance.is_ancestor(self.root, other.merge, base)
                  and paths and _provenance.git(self.root, "diff", "--name-only", f"{other.merge}^1", other.merge, "--", *paths)]
        try:
            wanted = "\n".join(line for line in _pr_conflicts._text(_pr_conflicts.check(folder))[2:] if not line.startswith("Next: "))
        except (OSError, ValueError) as exc:
            wanted = f"git diff shows both sides ({exc})."
        return (f"it clashes with what came in since it started{' (' + _wording.some(others) + ')' if others else ''}. Both sides are in its folder now. Settle each "
                f"clash so that both keep what they wanted, take the marks out, and record the checks passing again:\n{wanted.strip()}")

    def install(self) -> None:
        """Give this checkout the packages of its lock file, where the merge changed that."""
        locks = {lock for names in _collisions.LOCKS.values() for lock in names}
        if not any(Path(name).name in locks for name in self.changed):
            return
        for item in _packet.set_up_commands(self.run):
            code, said = _worktree.run(self.root / item.folder, item.command, seconds=_worktree.SET_UP_SECONDS)
            if code:
                raise NotIn("here", f"{item.shown} fails in {self.root}: {said[-600:]}")

    def _put(self, commit: str, names: Collection[str]) -> None:
        """Give files of the section the state they had at a commit."""
        _worktree.git(self.root, "checkout", "-q", "--no-overlay", commit, "--", *(f":(literal,top){name}" for name in names))

    def fails_first(self, main: list[str], red: dict[str, Any] | None) -> None:
        """Record that a check fails here with the section's tests alone, so that the pass after it shows what its change does. Where no state has the
        one without the other, the failing run that its worker recorded has to do."""
        source = [name for name in self.changed if not _recognize_tests.is_test_path(name)]
        # A section that builds nothing but a helper for tests has that one put back.
        without = source or [name for name in self.changed if not _recognize_tests.is_test_path(PurePosixPath(name).name)]
        failed, answer = False, {"outcome": "passed"}
        if without:
            self._put(self.before, without)
            try:
                answer = self.capture("--", *main)
                failed = _red_runs.current_red(self.planning, self.worker.short, self.target) is not None
            finally:
                time.sleep(1.05 - time.time() % 1)  # Compiled files count as new for the whole second in which their source was written.
                self._put("HEAD", without)
        if failed or self.waiver:
            return
        why = "It changes tests alone, so no run here can lack what they test" if not without else (
            "Its tests stand in the files of its source, so no run here can lack the one without the other" if source and self._inside(source) else "")
        if red and why:
            reason = f"{why}. Its agent recorded the check failing: exit {red['exit_code']}, {red['finished_at']}."
            self.waiver = ["config", reason]
            self.worker = _ledger.change(self.run, self.worker.section, accepted={**self.worker.accepted, "waived:config": reason})
            return
        shown = "passes" if answer.get("outcome") == "passed" else f"shows nothing ({answer.get('error')})"
        raise NotIn("red", f"`{_wording.pretty_command(main)}` {shown} even without its change, so it tests nothing of it", theirs=True)

    def _inside(self, source: Collection[str]) -> bool:
        """Whether tests came in with these files."""
        text = _provenance.git(self.root, "diff", "--no-ext-diff", "--no-textconv", "--unified=0", self.before, self.after, "--",
                               *(f":(literal,top){name}" for name in source)) or ""
        return any(INSIDE.search(line[1:]) for line in text.splitlines() if line.startswith("+"))

    def prove(self) -> None:
        """Run every check of the section on the merged result, the one that failed first last: its run is the one that is recorded."""
        worker, inspected = self.worker, _checks.inspected(self.worker.plan, self.worker.short)
        # Each check the way its worker ran it last, such as through `uv run`.
        asked = [] if inspected else [(check, self.here(runs[-1]["command"]) if (runs := _claims.runs_of(worker, check)) else check)
                                      for check in _checks.checks(worker.plan, worker.short)]
        main, red = [], None
        if asked:
            reds = [run for run in _red_runs._receipts(Path(worker.plan), worker.short) if _red_runs.red_problem(run) is None]
            main, red = next(((ran, red) for red in reversed(reds) for check, ran in asked if _checks.covers(red["command"], check)), (asked[-1][1], None))
            if not (self.waiver or red) and len(given := self.said.get("waiver", [])) == 2:  # What its worker says counts only where no run does.
                self.waiver = given
            if not self.waiver or self.waiver[0] == "refactor":
                self.fails_first(main, red)
        for _, check in asked:
            if check != main:
                self.passes("--", *check)
                self.ran.append(check)
        for name, case in _journeys.for_section(self.planning, worker.short).items():
            self.passes("--journey", name, "--", *case["argv"])
            self.ran.append(case["argv"])
        if _compatibility.status(self.planning, self.target, worker.short)["stage"] == "candidate":
            self.passes("--stage", "candidate", "--", *(callers := self.callers()))
            self.ran.append(callers)
        if main:
            self.passes("--", *main)
            self.ran.append(main)
        self._others()
        _ledger.change(self.run, worker.section, proved=self.ran)  # Before its record, which may be the last thing that this command does.

    def _others(self) -> None:
        """Run the checks of the sections that came in since this one started. Its worker may have their work in its folder by now, but it does
        not run their checks."""
        ran = [(self.target, check) for check in self.ran]
        for other in self.run.workers.values():
            if other.merge and other.section != self.worker.section and not _provenance.is_ancestor(self.root, other.merge, self.worker.start):
                for check in other.proved:
                    if (what := (other.home(self.run.root), check)) not in ran:
                        ran.append(what)
                        code, said = _worktree.run(*what, seconds=self.seconds)
                        if code:
                            end = "\n".join(said.splitlines()[-15:])
                            knew = _provenance.is_ancestor(self.root, other.merge, self.worker.base)  # Then it broke that itself.
                            raise NotIn("breaks" if knew else "together", f"with it, `{_wording.pretty_command(check)}` of {other.section} fails, which came in "
                                                                          f"since it started:\n{end}", theirs=True)

    def record(self) -> None:
        """Record the section in the coordinator's checkout, with the runs that were captured there."""
        worker, planning = self.worker, self.planning
        files = [path.relative_to(self.target).as_posix() for path in (self.root / name for name in self.changed) if path.is_relative_to(self.target)]
        tests = [name for name in files if _recognize_tests.is_test_path(name)]
        spent = _cost.spent(self.run, worker)
        notes = "; ".join(f"{name}: {reason}" for name, reason in worker.accepted.items())
        waiver = self.waiver
        if _checks.inspected(worker.plan, worker.short):
            evidence = ["--verification-source", "inspection", "--verification-outcome", "passed", "--verification", self.said.get("summary", "")]
            waiver = waiver or ["manual", "Its section asks for an inspection."]
        else:
            evidence = ["--verification-receipt", str(_verification.receipt_path(planning, worker.short))]
        pending = worker.short in _state.load_implementation_state(planning).get("pending_sections", {})
        if (answer := _helped(self.target, "implement-record-section", "--sections-dir", str(planning / "sections"), "--section", worker.short, "--target-dir",
                             str(self.target), "--commit", self.after, "--flight", "strict" if pending else "off", *evidence, *self.review,
                             *(part for model in spent["models"] or ["host default"] for part in ("--model", model)),
                             *(part for name in files if name not in tests for part in ("--file", name)),
                             *(part for name in tests for part in ("--test-file", name)),
                             *(["--notes", f"Accepted: {notes}"] if notes else []), *(["--red-waiver", *waiver] if waiver else []))
            ) and not _recorded(planning, worker, self.target):  # It may stand although its command did not end well.
            raise NotIn("record", f"its record is refused: {answer}")

    def take_back(self) -> str:
        """Undo the merge while nothing builds on it, and the packages that came with it. What of it is still here, or nothing."""
        if not self.after:
            return ""
        if _provenance.commit_id(self.root, "HEAD") != self.after:
            return f"The merge {self.after[:9]} is still in {self.root}, where other commits follow it"
        code, said = _worktree.run(self.root, ["git", "reset", "--keep", self.before])
        if code:
            return f"The merge {self.after[:9]} is still in {self.root}, because Git does not take it back: {said}"
        self.after = ""
        try:
            self.install()
        except NotIn as exc:
            return f"The packages in {self.root} may still be the ones that came with it: {exc}"
        return ""


def _helped(folder: Path, *args: str) -> str:
    """Why one of nicodeen's commands refused, or nothing."""
    code, answer = _packet.helper(*args, folder=folder)
    findings = "; ".join(item["message"] for item in answer.get("findings") or [] if isinstance(item, dict) and "message" in item)
    return (f"{answer.get('error') or answer.get('next_action') or 'it gave no reason'}" + (f" {findings}" if findings else "")) if code else ""


def _brought_in(root: Path, base: str, commit: str) -> str:
    """The first commit of this branch, after a worker's base, that holds a commit of its own, or nothing."""
    listed = (_provenance.git(root, "rev-list", "--first-parent", "--reverse", f"{base}..HEAD") or "").split()
    return next((merge for merge in listed if _provenance.is_ancestor(root, commit, merge)), "") if commit != base else ""


def _follow(run: _ledger.Run, worker: _ledger.Worker, head: str, *, commit: bool = True) -> None:
    """Merge what came in since into a worker's own branch, so that it goes on from there."""
    folder = Path(worker.worktree)
    if not _provenance.is_ancestor(folder, head, "HEAD"):
        with _worktree.without(folder, worker.leave_out):
            _, said = _worktree.run(folder, ["git", "merge", "--no-ff", "--no-edit" if commit else "--no-commit", head])
        if not any(_provenance.is_ancestor(folder, head, side) for side in ("HEAD", "MERGE_HEAD")):
            raise NotIn("folder", f"What came in since it started does not go into {folder}: {said}")
    _ledger.change(run, worker.section, base=head)


def bring_in(run: _ledger.Run, worker: _ledger.Worker, review: Collection[str], waiver: list[str] | None = None) -> _ledger.Worker:
    """Merge a section, prove it on the merged result and record it. Else take the merge back, and keep and raise the reason."""
    step = _Merge(run, worker, review, waiver)
    try:
        step.merge()
        step.install()
        step.prove()
        step.record()
    except (OSError, ValueError) as exc:
        why = exc if isinstance(exc, NotIn) else NotIn("here", str(exc))
        says, left = [str(why)], step.take_back()
        if why.kind in {"together", "red"} and not left and step.before != worker.base:
            try:
                _follow(run, run.workers[worker.section], step.before)
                says.append("What came in since it started is in its folder now.")
            except (OSError, ValueError) as stuck:
                left = str(stuck)
        raise _keep(run, worker, NotIn(why.kind, "\n".join(filter(None, [*says, left])), theirs=why.theirs and not left), step.before if step.after else "") from exc
    return _is_in(run, worker, step.after)  # Its record stands from here on, so nothing takes the merge back any more.


def _is_in(run: _ledger.Run, worker: _ledger.Worker, merge: str) -> _ledger.Worker:
    """Note that a section came in, and count its agents' tokens in the usage of the plan."""
    worker = _ledger.change(run, worker.section, merge=merge, recorded_at=_ledger.now(), merging="", trouble={}, found=[], spent=_cost.spent(run, worker))
    for attempt in worker.attempts:
        _cost.link(attempt.host, _worker.told(run, worker, attempt).session, Path(worker.planning))
    return worker


def _keep(run: _ledger.Run, worker: _ledger.Worker, why: NotIn, merging: str = "") -> NotIn:
    """Note why a section is not in, for whoever has to settle it."""
    _ledger.change(run, worker.section, merging=merging, trouble={"kind": why.kind, "says": str(why), "theirs": why.theirs, "at": _ledger.now()})
    return why


def settle(run: _ledger.Run, worker: _ledger.Worker) -> str:
    """Put right what a command left that ended in the middle of a merge, and what somebody did by hand; what that was, or nothing."""
    root, folder, planning, head = Path(run.root), Path(worker.worktree), Path(worker.planning), worker.merging
    merge = _brought_in(root, worker.base, worker.commit) if worker.commit else ""
    if merge and (left := _worktree.changed(root, _scope.plan_paths(planning, worker.home(run.root), root), untracked=False)):
        if not _provenance.git(root, "diff", "--name-only", f"{merge}^1", "--", *(f":(literal,top){name}" for name in left)):
            _worktree.git(root, "checkout", "-q", "--no-overlay", "HEAD", "--", *(f":(literal,top){name}" for name in left))  # As `_put` left them.
    if _recorded(planning, worker, worker.home(run.root)):
        _is_in(run, worker, merge)
        return "it is recorded already"
    if not head:
        return ""
    if worker.commit and _provenance.commit_id(root, "MERGE_HEAD") == worker.commit:
        _worktree.git(root, "merge", "--abort")
    _worktree.put_back(folder, worker.leave_out)
    if worker.base != head and _provenance.commit_id(folder, "MERGE_HEAD") == head:
        return str(_keep(run, worker, NotIn("conflict", _Merge(run, worker, DEFERRED, None)._clash(head), theirs=True)))
    if worker.base != head and _provenance.is_ancestor(folder, head, "HEAD"):
        _ledger.change(run, worker.section, base=head)
    return ""


def _recorded(planning: Path, worker: _ledger.Worker, home: Path) -> bool:
    """Whether a record of a section holds, one made here or one that came with a merge. One from before its plan changed does not."""
    state = _state.load_implementation_state(planning)
    return worker.short in state.get("completed_sections", {}) and any(worker.short in found for found in _state.recorded_sections(planning, state, target_dir=home))


def _remove(run: _ledger.Run, worker: _ledger.Worker) -> str:
    """Remove a section's worktree and branch; what only they have, so that they stay, or nothing."""
    folder = Path(worker.worktree)
    if _worktree.is_checkout(folder) and (hidden := _claims.only_there(run, worker, _claims.told(worker))):
        return f"Git ignores {_wording.some(hidden)}, which is only there"
    return _worktree.remove(Path(run.root), folder, worker.branch, worker.leave_out)


def sweep(run: _ledger.Run, worker: _ledger.Worker) -> str:
    """Clean up after a section that is in; why its worktree stays, or nothing."""
    if worker.open:
        return "it is not in yet"
    if not (why := _remove(run, worker)):
        _ledger.change(run, worker.section, cleaned_at=_ledger.now())
        for attempt in worker.attempts:
            if attempt.folder:
                for name in (_worker.OUTPUT, _worker.ERRORS, _worker.PROMPT):
                    try:
                        os.unlink(run.files(worker, attempt) / name)
                    except OSError:
                        pass
    return why


def give_up(run: _ledger.Run, worker: _ledger.Worker) -> str:
    """Free a section, so that anybody can build it, and take back a merge that nothing proved. Where its work stays, or nothing."""
    step, folder, says = _Merge(run, worker, DEFERRED, None), Path(worker.worktree), []
    if worker.commit and step._merged(worker.commit) and (stays := step.take_back()):
        says.append(stays)
    if why := _remove(run, worker):
        says.append(f"{folder if folder.is_dir() else worker.branch} stays, because {why}")
        _marker.clear(folder)
    _ledger.free(run, worker, _cost.spent(run, worker))
    return "; ".join(says)


def clean(args: argparse.Namespace) -> int:
    """Remove the worktrees of sections that are in, and name those of sections that were given up. Nothing that is nowhere else goes."""
    with _ledger.coordinate(args) as run:
        kept, removed = {}, []
        for folder in sorted(_worktree.beside(Path(run.root), _packet.base(run)) - {Path(worker.worktree) for worker in run.workers.values()}):
            remove = run.git("worktree", "remove", folder.as_posix())
            kept[str(folder)] = f"its section was given up, and what it has is yours to look at. This removes it: {remove}"
        for worker in [worker for worker in run.workers.values() if not worker.cleaned_at]:
            if why := sweep(run, worker):
                kept[worker.section] = f"{worker.worktree} stays, because {why}"
            else:
                removed.append(worker.section)
        return _output.print_json({"success": True, "removed": removed, "not_in": kept}, text=lambda answer: [
            *(f"  {name}: removed" for name in removed), *(f"  {name}: {why}" for name, why in kept.items())] or ["No worktree is left."])
