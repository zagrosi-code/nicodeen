"""Start one fresh session after another until a project is built, waits for the user, or reaches a limit.

Everything a run knows is in its folder, so one that was killed goes on where it was. Nothing here talks to a person:
what they need to know is in the run's state, which the report reads.
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from typing import Any, NoReturn

from .. import CLI_PATH
from ..changes import provenance as _provenance
from ..core import headless as _headless
from ..core import storage as _storage
from ..core import wording as _wording
from ..hooks import hook_calls as _hook_calls
from ..hooks import hook_table as _hook_table
from ..plan import decisions as _decisions
from ..plan import validation as _validation
from ..project import answers as _answers
from ..project import projects as _projects
from ..project import questions as _questions
from . import overnight_copies as _copies
from . import overnight_session as _session
from . import overnight_tree as _tree
from . import overnight_units as _units
from . import unattended as _unattended
from .overnight_units import Step

STOP, LOG, BEFORE = "stop.json", "runner.log", "previous"
POLL = 2.0  # Seconds between two looks at a session.
SESSION_HOURS = 3.0  # A session that takes longer hangs or goes in circles; a fresh one goes on from its files.
LAST_CALL = 600  # With fewer seconds left than this, no further session starts.
PATIENCE = (60, 300, 900, 1800, 3600)  # Seconds until the next try when nobody says when a service or a limit is back.
SAID = 4000
# How a session ended when its own unit may be to blame; after any other ending the same step is simply tried again.
JUDGED = ("finished", "budget", "hung", "cut")
LINGER = 35 * 60  # Seconds that Claude Code may wait for a command in the background once a turn is over; then it hangs.
COMMIT = re.compile(r"^\W*Commit:\s*`?(.+?)`?\W*$", re.M)


class End(Exception):
    """The run is over: `how` in a word, and what the user should know."""

    def __init__(self, how: str, said: str):
        super().__init__(said)
        self.how, self.said = how, said


def decided(project: Path) -> dict[str, dict[str, Any]]:
    """Every decision the units have logged, by unit and id."""
    return {f"{unit}/{name}": rows[0] for unit in _projects.read_manifest(project, []).splits
            for name, rows in _decisions.logged_rows(_validation.decision_records(project / unit)).items()}


def begin(root: Path, project: Path, folder: Path, asked: Mapping[str, Any], digest: str, ends: float,
          billed_to: str | None, command: list[str]) -> dict[str, Any]:
    """The state a run starts from: a new one, or that of a run with the same approval that never came to an end.
    `billed_to` is who pays, where no plan does, and `command` starts this run again. Until the new state is written, the last
    run's stands: it knows what is set aside, and where."""
    if (last := _unattended.load(folder)) and not last["ended"]:
        if last["approved"] == digest:
            return {**last, "ends": last["ends"] if last["ends"] > time.time() else ends}
        if last["rounds"] and _headless.running(_unattended.session_folder(folder, len(last["rounds"]))):
            raise ValueError("A session of the last run is still at work, under what was approved then: `overnight stop` ends it.")
    state = {"version": _unattended.VERSION, "approved": digest, "asked": dict(asked), "project": str(project),
             "started_at": _storage.now_iso(), "ends": ends, "from": _tree.tip(root)[1], "decided": sorted(decided(project)),
             "rounds": [], "waiting": None, "refused_answers": [], "left": {}, "ended": None, "billed_to": billed_to, "command": command,
             **({name: last[name] for name in ("aside", "unfinished")} if last and last["project"] == str(project) else
                {"aside": {}, "unfinished": None}),
             "unsaved": _copies.make(root, _tree.own(root, project), folder)}
    shutil.rmtree(folder / BEFORE, ignore_errors=True)
    if last:
        _storage.write_json(folder / BEFORE / _unattended.STATE, last)
    if (folder / _unattended.ROUNDS).exists():
        (folder / BEFORE).mkdir(exist_ok=True)
        os.replace(folder / _unattended.ROUNDS, folder / BEFORE / _unattended.ROUNDS)
    _storage.write_json(folder / _unattended.STATE, state)
    return state


def of_the_user(root: Path, folder: Path, last: Mapping[str, Any] | None, names: list[str]) -> list[str]:
    """Which of these changed files no session of the last run left behind."""
    if last is None or not last["ended"] and not last["rounds"]:
        return names
    if last["ended"]:
        return [name for name, mark in _tree.marks(root, names).items() if last["left"].get(name) != mark]
    place = _unattended.session_folder(folder, len(last["rounds"]))
    return [] if _headless.running(place) else [name for name in names if _tree.touched(root / name, _headless.last_word(place))]


class Runner:
    def __init__(self, root: Path, project: Path, folder: Path, state: dict[str, Any]):
        self.root, self.project, self.folder, self.state = root, project, folder, state
        self.asked, self.rounds = state["asked"], state["rounds"]

    def save(self) -> None:
        _storage.write_json(self.folder / _unattended.STATE, self.state)

    def run(self) -> End:
        """Go on until the run is over, and say why. An error of this program ends it too, and shows as that. A process
        that is told to end, as when the computer shuts down, writes nothing: the next start goes on from there."""
        (self.folder / STOP).unlink(missing_ok=True)
        self.state.update(ended=None, pid=os.getpid())
        self.save()
        while True:
            try:
                self._go()
            except End as exc:
                end = exc
            except KeyboardInterrupt:  # Someone runs this in a terminal of their own.
                end = End("stopped", "you stopped it")
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                end = End("error", str(exc) or type(exc).__name__)
            except Exception as exc:
                self._over(End("error", f"{type(exc).__name__}: {exc}"))
                raise
            if self._over(end):
                return end

    def _over(self, end: End) -> bool:
        """Write down that the run is over, unless an answer that came in just now gives it more to do. Once the user has
        acted on the branch, nothing is written there, and what is not committed counts as theirs."""
        with _unattended.alone(self.root, self.folder):  # An answer given from here on goes straight into the project.
            self.state["to"] = next((entry["to"] for entry in reversed(self.rounds) if entry.get("to")), self.state["from"])
            with suppress(OSError, ValueError):
                if end.how != "moved" and not self._strayed():
                    with suppress(OSError, ValueError, End):
                        self._take_answers()
                        if end.how == "waiting" and not _units.choose(self.project).done:
                            return False
                    self.state["to"] = _tree.tip(self.root)[1]
                    self.state["left"] = _tree.marks(self.root, _tree.dirty(self.root, self.project))
            self.state.update(waiting=None, ended={"at": _storage.now_iso(), "how": end.how, "said": end.said})
            self.save()
        return True

    def _go(self) -> NoReturn:
        if self.rounds and "ended_at" not in self.rounds[-1]:
            self._finish(self.rounds[-1], adopted=True)  # Its session may have outlived the runner that started it.
        elif waiting := self.state["waiting"]:
            self._wait(**waiting)
        elif not self.rounds:
            for unit in _projects.read_manifest(self.project, []).splits:
                _units.rulings(self.project, unit)
        while True:
            if end := self._strayed():
                raise end
            with _unattended.alone(self.root, self.folder):
                self._take_answers()
            self._check_limits()
            self._finish(self._start(self._next()))

    def _next(self) -> Step:
        """What comes next; ends the run when that is nothing."""
        step = _units.choose(self.project)
        if step.done == "waiting" and (again := _units.another_try(self.project, self.rounds)):
            self._commit(f"docs: try {', '.join(again)} again after what other units changed")
            step = _units.choose(self.project)
        if step.done:
            raise End(step.done, step.action)
        return step

    def _commit(self, message: str) -> None:
        if refused := _tree.commit(self.root, message, self.project):
            raise End("error", f"Git refused a commit: {refused}")

    # What stops a run.

    def _asked_to_stop(self, *, now: bool) -> bool:
        path = self.folder / STOP
        return path.is_file() and (not now or not _storage.load_json(path).get("after_session"))

    def _check_limits(self) -> None:
        if self._asked_to_stop(now=False):
            raise End("stopped", "you stopped it")
        left = self.state["ends"] - time.time()
        if left <= 0 or self.rounds and left < LAST_CALL:
            raise End("deadline", "its time was up")
        if (most := self.asked["max_usd"]) and most - self._spent("dollars") < min(1, most):
            raise End("budget", f"it reached the {most:g} dollars you set")
        if (most := self.asked["max_tokens"]) and self._spent("tokens") >= most:
            raise End("budget", f"it reached the {most:,} tokens you set")

    def _spent(self, what: str) -> float:
        """A session that ended too early to say what it cost counts with all it was allowed."""
        return sum(entry.get(what) or (entry.get("cap") if what == "dollars" and entry.get(what) is None else 0) or 0
                   for entry in self.rounds)

    def _wait(self, until: float, why: str, known: bool = False) -> None:
        if until >= self.state["ends"] - LAST_CALL:
            raise End("limit", f"{why}, and that is back only at {_at(until)}") if known else End("deadline", f"its time was up; {why}")
        self.state["waiting"] = {"until": until, "why": why, "known": known}
        self.save()
        while time.time() < until:  # By the clock on the wall: a computer that slept has waited, too.
            if self._asked_to_stop(now=False):
                raise End("stopped", "you stopped it")
            time.sleep(min(POLL, max(0, until - time.time())))
        self.state["waiting"] = None
        self.save()

    # One round: a session from its start to what it changed.

    def _take_answers(self) -> None:
        """Take in what the user answered since the last session began."""
        taken = []
        for path in _storage.entries(self.folder / _unattended.ANSWERS, "*.json"):
            told = _storage.load_json(path)
            name = told["question"]["name"]
            refused = [row for row in self.state["refused_answers"] if row["name"] != name]
            try:
                _answers.take_in(told)
                taken.append(name)
            except (OSError, ValueError) as exc:
                refused.append({"name": name, "text": told["text"], "at": _storage.now_iso(), "error": str(exc)})
            self.state["refused_answers"] = refused
            self.save()  # Before it leaves the queue: a run that is killed right here has not lost what the user said.
            path.unlink()
        if taken:
            self._commit(f"docs: take in the answer to {', '.join(taken)}")

    def _notes(self, step: Step) -> Iterator[str]:
        """What a fresh session has to know that neither the ledger nor the plan says."""
        if refused := self.rounds and self.rounds[-1].get("commit_error"):
            yield f"What the last session changed is not committed, since Git refused that: {_wording.printable_text(refused)[:1000]}"
        elif _tree.dirty(self.root, self.project):
            yield "The session before this one was cut off. Its unfinished changes are still here: see `git status`, and go on from them."
        for name, question in _questions.load(self.project).items():
            if question["state"] == "answered" and step.unit in _questions.units(question["blocks"]):
                yield f"The user was asked about {name}: “{question['question']}” Their answer: “{question['answer']['text']}”"
        for aside in self.state["aside"].get(step.unit, ()):
            back = _tree.bring_back(self.root, aside)
            if back["command"]:
                yield f"What a session left unfinished here is set aside. Bring it back if you want to go on from it: {back['command']}"
            if back["since"]:
                yield (f"Of what is set aside, {_wording.some(back['since'])} changed here since, so take over by hand what is still "
                       f"missing. To see it: {back['look']}")
        if step.unit:
            standing = _units.standing(self.project, step.unit)
            for name, failed in _units.failing(self.project / step.unit, _units.tried(standing)).items():
                yield f"{name} last failed `{failed['command']}`: {failed['said']}"

    def _start(self, step: Step) -> dict[str, Any]:
        if (left := self.state["unfinished"]) and left != step.unit:  # An answer can send a run to another unit.
            self._make_room(left)
        before, kept = _units.standing(self.project, step.unit), _tree.Kept.now(self.root, self.project)
        entry = {"number": len(self.rounds) + 1, "unit": step.unit, "action": step.action, "started_at": _storage.now_iso(),
                 "from": _tree.tip(self.root)[1], "was": before.mark, "whole": _units.whole(self.project),
                 "cap": _session.cap(self.asked, self._spent("dollars")),
                 "told": [aside["state"] for aside in self.state["aside"].get(step.unit, ())]}
        place = _unattended.session_folder(self.folder, entry["number"])
        approved = self._approved(kept.paths())
        _storage.write_json(place.with_suffix(".json"), {"kept": kept.held, "standing": before._asdict(), "approved": approved})
        _storage.write_json(self.folder / _unattended.APPROVED, approved)
        _storage.write_json(self.folder / _session.SETTINGS, _session.rules(self.asked, self.root, self.folder, kept.paths()))
        prompt = _session.prompt(self.asked, step, _at(self.state["ends"]), self._notes(step))
        self.rounds.append(entry)
        self.state["unfinished"] = step.unit
        self.save()
        _headless.start(place, self.asked["host"], _session.command(self.asked, self.root, self.folder, entry["cap"]), self.root,
                        prompt, {**_headless.environment(os.environ), _unattended.MARKER: str(self.folder)})
        return entry

    def _approved(self, held: Iterable[Path]) -> dict[str, Any]:
        """What the helper and the guard hold a session to."""
        unsaved = self.state["unsaved"] if self.asked["decisions"]["data"] != "decide" else {"taken": [], "left": []}
        return {**{name: self.asked[name] for name in ("decisions", "commands", "outside")}, "helper": str(CLI_PATH),
                "unsaved": [*unsaved["taken"], *unsaved["left"]], "uncopied": unsaved["left"],
                "held": [path.relative_to(self.root).as_posix() for path in held if path.is_relative_to(self.root)]}

    def _follow(self, place: Path, started: datetime) -> tuple[str | None, _headless.Ending]:
        """Watch a session to its end. Returns why it was cut off, if it was, and how it ended."""
        begun, watch = time.monotonic(), _headless.Watch(place)
        while True:
            works = _headless.running(place)
            watch.look()  # Only then, so that a session that is over has been read to its end.
            cut = "unguarded" if self._unguarded(watch.used, started) else None
            if works and not cut and watch.over and time.monotonic() - watch.over > LINGER:
                _headless.stop(place)
                works = False
            if works and not cut:
                cut = ("stopped" if self._asked_to_stop(now=True) else "deadline" if time.time() >= self.state["ends"] else
                       "extra" if watch.paying and not self._may_pay else
                       "hung" if time.monotonic() - begun > SESSION_HOURS * 3600 else None)
                try:
                    time.sleep(0 if cut else POLL)
                except KeyboardInterrupt:
                    cut = "stopped"
            if cut:
                _headless.stop(place)
            if cut or not works:
                return cut, _headless.read(place)

    def _unguarded(self, used: set[str], started: datetime) -> bool:
        """Whether a session has used a tool that the guard has to see first, and the guard was not called."""
        called, seen = _hook_calls.last(self.root, "claude", "guard"), re.compile(str(_hook_table.HOOKS["guard"][1]))
        return any(map(seen.search, used)) and (called is None or called < started)

    @property
    def _may_pay(self) -> bool:
        """Whether the user left it to the agent to go on with paid usage credits once the plan has run out."""
        return self.asked["decisions"]["money"] == "decide"

    def _finish(self, entry: dict[str, Any], adopted: bool = False) -> None:
        place = _unattended.session_folder(self.folder, entry["number"])
        # What changed after the last word of a session that was over before this process began is the user's own work.
        ended = _headless.last_word(place) if adopted and not _headless.running(place) else None
        cut, ending = self._follow(place, datetime.fromisoformat(entry["started_at"]))
        before = _storage.load_json(place.with_suffix(".json"))
        silent = ending.how == "cut" and not (ending.session or cut or adopted)
        how = cut or ("failed" if silent else "cut" if ending.how == "failed" and ending.worked else ending.how)
        entry.update(how=how, said=ending.said[-SAID:], tokens=ending.tokens, extra=ending.extra,
                     dollars=ending.dollars if ending.session else 0,  # One that never said a word had not begun.
                     denied=list(ending.denied)[:50], error=ending.error[-SAID:] or ("it ended without a word" if silent else ""))
        end = self._strayed(entry["from"])
        if not end:
            entry["put_back"] = _tree.Kept(self.project, before["kept"]).put_back(place / "changed", self.asked["decisions"], ended)
            end = self._overstepped(before["approved"])
        if not end:
            self._judge(entry, _units.Standing(**before["standing"]))
            self._keep(entry)
        entry.update(ended_at=_storage.now_iso(), to=_tree.tip(self.root)[1])
        self.save()
        if end:
            raise end
        self._go_on(entry, ending)

    def _strayed(self, since: str | None = None) -> End | None:
        """A run adds commits to one branch. Whoever left that or rewrote it, nothing is written from then on."""
        branch, commit = _tree.tip(self.root)
        if branch != self.asked["branch"]:
            return End("moved", f"this checkout is on {branch or 'no branch'} now, not on {self.asked['branch']}")
        if since and commit and not _provenance.is_ancestor(self.root, since, commit):
            return End("moved", f"{branch} was rewritten; it was at {since[:12]} before")
        return None

    def _overstepped(self, given: dict[str, Any]) -> End | None:
        approved = self.folder / _unattended.APPROVED
        same = approved.is_file() and _storage.load_json(approved) == given
        return None if same else End("moved", "a session changed what it may do")

    def _judge(self, entry: dict[str, Any], before: _units.Standing) -> None:
        """What a session brought its unit. One that gets nowhere is left to the user."""
        unit, after = entry["unit"], _units.standing(self.project, entry["unit"])
        entry.update(now=after.mark, state=after.state, asked=[name for name in after.asked if name not in before.asked],
                     recorded=[name for name in after.recorded if name not in before.recorded])
        if unit is None:
            return
        # What it was told of is done with once the unit is, or nothing of it is left to bring back.
        aside = [aside for aside in self.state["aside"].get(unit, ()) if aside["state"] not in entry["told"]
                 or after.state != "done" and _tree.bring_back(self.root, aside)["command"]]
        self.state["aside"] = {name: rows for name, rows in {**self.state["aside"], unit: aside}.items() if rows}
        try:
            entry["ruled"] = _units.rulings(self.project, unit, entry["started_at"])
            verdict = {"stuck": None}
            if entry["how"] in JUDGED:
                verdict = _units.verdict(self.project / unit, entry, self.rounds[:-1], before, after)
        except (OSError, ValueError) as exc:  # Its own records; the other units go on.
            verdict = {"stuck": f"its records cannot be read: {exc}."}
        why = verdict.pop("stuck")
        entry.update(verdict, asked=list(dict.fromkeys([*entry["asked"], *entry.get("ruled", ())])))
        if why:
            entry["parked"] = _units.park(self.project, unit, why)

    def _keep(self, entry: dict[str, Any]) -> None:
        """Commit what a session built. Unfinished work stays for the unit's next session, unless another unit goes on first."""
        unit, step, message = entry["unit"], _units.choose(self.project), _message(entry)
        done, stuck = entry["state"] == "done", entry.get("parked") or entry.get("ruled")
        whole = done or entry["how"] == "finished"
        if unit and not done and (stuck or step.done or step.unit not in (None, unit)) and (
                stuck or not whole or _units.halfway(self.project, unit, _units.standing(self.project, unit),
                                                     _tree.dirty(self.root, self.project))):
            self._make_room(unit)
            whole, message = False, f"docs: ask how {unit} should go on" if entry.get("parked") else message
        elif not whole and not entry["recorded"]:
            return
        proven = () if whole else _units.proven(self.root, self.project, _tree.dirty(self.root, self.project))
        if refused := _tree.commit(self.root, message, None if whole else self.project, proven):
            entry["commit_error"] = refused[-SAID:]
        if done or not _tree.dirty(self.root, self.project):
            self.state["unfinished"] = None

    def _make_room(self, unit: str) -> None:
        """Set aside what a unit left unfinished: a check that fails for this one would fail for each that goes on. Its next
        session hears where it is."""
        proven = _units.proven(self.root, self.project, _tree.dirty(self.root, self.project))
        if aside := _tree.saved(self.root, self.project, f"what {unit} left unfinished", proven):
            self.state["aside"].setdefault(unit, []).append(aside)
            self.save()  # Before anything goes: a run that is killed right here knows where it all is.
            _tree.clear(self.root, aside["files"])
        self.state["unfinished"] = None

    def _go_on(self, entry: dict[str, Any], ending: _headless.Ending) -> None:
        """Return when the next session can start, or end the run."""
        with _unattended.alone(self.root, self.folder):  # They decide whether anything is left to do.
            self._take_answers()
        how, host = entry["how"], _headless.HOSTS[self.asked["host"]]
        again = next((index for index, old in enumerate(reversed(self.rounds)) if old["how"] != how), len(self.rounds)) - 1
        later = time.time() + PATIENCE[min(again, len(PATIENCE) - 1)]
        if how == "unguarded":
            raise End("error", "Claude Code did not call this run's guard, which holds its sessions to what you approved. The settings "
                               "of an organization can allow no hooks but its own")
        if how in ("stopped", "deadline") and _units.choose(self.project).done != "complete":
            raise End(how, "you stopped it" if how == "stopped" else "its time was up")
        self._next()  # Nothing is worth waiting for once nothing is left to do.
        if how == "account":
            raise End(how, f"{host} says: {entry['error']}")
        if how in ("limit", "extra") or (ending.extra and not self._may_pay):
            known = bool(ending.resets_at and ending.resets_at > time.time())
            self._wait(ending.resets_at + 60 if ending.resets_at and known else later, f"your {host} plan's usage ran out", known)
        elif how == "unavailable":
            self._wait(later, f"{host} could not be reached")
        elif how == "failed":
            if again or len(self.rounds) == 1:
                raise End(how, f"{host} says: {entry['error']}")
            self._wait(later, f"{host} failed")
        elif entry["unit"] is None and entry["was"] == entry["now"] and (how == "finished" or again):
            raise End("yours", entry["action"])  # No unit can be set aside for a step of the project itself.


def _message(entry: Mapping[str, Any]) -> str:
    """What to call the work a session left uncommitted: its own words, where it gave some."""
    said = COMMIT.findall(entry["said"])
    return said[-1] if said else f"chore: keep what the session on {entry['unit'] or 'the project'} left uncommitted"


def _at(moment: float) -> str:
    return _wording.when(datetime.fromtimestamp(moment).astimezone())


@contextmanager
def awake() -> Iterator[None]:
    """Keep the computer from falling asleep by itself, for as long as this process runs."""
    pid, helper = str(os.getpid()), None
    argv = {"darwin": ["caffeinate", "-is", "-w", pid],
            "linux": ["systemd-inhibit", "--what=idle:sleep", "--who=nicodeen", "--why=An unattended build is running.",
                      "tail", f"--pid={pid}", "-f", "/dev/null"]}.get(sys.platform)
    if argv and shutil.which(argv[0]):
        with suppress(OSError):
            helper = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)  # Continuous, system required; ends with this thread.
    try:
        yield
    finally:
        if helper:
            helper.terminate()
            helper.wait()


def go(root: Path, project: Path, asked: Mapping[str, Any], digest: str, ends: float, billed_to: str | None, command: list[str]) -> End:
    """Run here until it is over. Only one run at a time works on a checkout."""
    folder = _unattended.folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with _storage.file_lock(folder / "run", 2 * _unattended.LOOK), awake():
            return Runner(root, project, folder, begin(root, project, folder, asked, digest, ends, billed_to, command)).run()
    except TimeoutError as exc:
        raise ValueError(f"A run over {root} is going on already: `overnight report` shows it, `overnight stop` ends it.") from exc
