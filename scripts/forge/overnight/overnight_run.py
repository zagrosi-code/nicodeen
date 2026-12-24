"""Start one fresh session after another until a project is built, waits for the user, or reaches a limit.

Everything a run knows is in its folder, so one that was killed goes on where it was. Nothing here talks to a person:
what they need to know is in the run's state, which the report reads.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping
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
from ..core import output as _output
from ..core import storage as _storage
from ..hooks import hook_calls as _hook_calls
from ..hooks import hooks as _hooks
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

STATE, STOP, LOG, ROUNDS, BEFORE = "run.json", "stop.json", "runner.log", "rounds", "previous"
POLL = 2.0  # Seconds between two looks at a session.
SESSION_HOURS = 3.0  # A session that takes longer hangs or goes in circles; a fresh one goes on from its files.
LAST_CALL = 600  # With fewer seconds left than this, no further session starts.
PATIENCE = (60, 300, 900, 1800, 3600)  # Seconds until the next try when nobody says when a service or a limit is back.
SAID = 4000
# How a session ended when its own unit may be to blame; after any other ending the same step is simply tried again.
JUDGED = ("finished", "budget", "hung", "cut")
COMMIT = re.compile(r"^\W*Commit:\s*`?(.+?)`?\W*$", re.M)


class End(Exception):
    """The run is over: `how` in a word, and what the user should know."""

    def __init__(self, how: str, said: str):
        super().__init__(said)
        self.how, self.said = how, said


def load(folder: Path) -> dict[str, Any] | None:
    """The state of the last run over this checkout."""
    path = folder / STATE
    return _storage.load_json(path) if path.is_file() else None


def session_folder(folder: Path, number: int) -> Path:
    return folder / ROUNDS / f"{number:04d}"


def decided(project: Path) -> dict[str, dict[str, Any]]:
    """Every decision the units have logged, by unit and id."""
    return {f"{unit}/{name}": rows[0] for unit in _projects.read_manifest(project, []).splits
            for name, rows in _decisions.logged_rows(_validation.decision_records(project / unit)).items()}


def begin(root: Path, project: Path, folder: Path, asked: Mapping[str, Any], digest: str, ends: float,
          billed_to: str | None, command: list[str]) -> dict[str, Any]:
    """The state a run starts from: a new one, or that of a run with the same approval that never came to an end.
    `billed_to` is who pays, where no plan does, and `command` starts this run again."""
    if (last := load(folder)) and not last["ended"]:
        if last["approved"] == digest:
            return {**last, "ends": last["ends"] if last["ends"] > time.time() else ends}
        if last["rounds"] and _headless.running(session_folder(folder, len(last["rounds"]))):
            raise ValueError("A session of the last run is still at work, under what was approved then: `overnight stop` ends it.")
    shutil.rmtree(folder / BEFORE, ignore_errors=True)
    for name in (STATE, ROUNDS, _copies.FOLDER):
        if (folder / name).exists():
            (folder / BEFORE).mkdir(parents=True, exist_ok=True)
            os.replace(folder / name, folder / BEFORE / name)
    return {"version": 1, "approved": digest, "asked": dict(asked), "project": str(project), "started_at": _storage.now_iso(),
            "ends": ends, "from": _tree.tip(root)[1], "decided": sorted(decided(project)), "rounds": [], "waiting": None,
            "refused_answers": [], "left": {}, "ended": None, "billed_to": billed_to, "command": command,
            "unsaved": _copies.make(root, _tree.own(root, project), folder)}


class Runner:
    def __init__(self, root: Path, project: Path, folder: Path, state: dict[str, Any]):
        self.root, self.project, self.folder, self.state = root, project, folder, state
        self.asked, self.rounds = state["asked"], state["rounds"]

    def save(self) -> None:
        _storage.write_json(self.folder / STATE, self.state)

    def run(self) -> End:
        """Go on until the run is over, and say why. An error of this program ends it too, and shows as that. A process
        that is told to end, as when the computer shuts down, writes nothing: the next start goes on from there."""
        (self.folder / STOP).unlink(missing_ok=True)
        self.state.update(ended=None, pid=os.getpid())
        self.save()
        try:
            self._go()
        except End as end:
            return self._over(end)
        except KeyboardInterrupt:  # Someone runs this in a terminal of their own.
            return self._over(End("stopped", "you stopped it"))
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return self._over(End("error", str(exc) or type(exc).__name__))
        except Exception as exc:
            self._over(End("error", f"{type(exc).__name__}: {exc}"))
            raise

    def _over(self, end: End) -> End:
        with suppress(OSError, ValueError):
            self.state["left"] = _tree.marks(self.root, _tree.dirty(self.root, self.project))
        self.state.update(waiting=None, ended={"at": _storage.now_iso(), "how": end.how, "said": end.said})
        self.save()
        return end

    def _go(self) -> NoReturn:
        if self.rounds and "ended_at" not in self.rounds[-1]:
            self._finish(self.rounds[-1], adopted=True)  # Its session may have outlived the runner that started it.
        elif waiting := self.state["waiting"]:
            self._wait(**waiting)
        elif not self.rounds:
            for unit in _projects.read_manifest(self.project, []).splits:
                _units.rulings(self.project, unit, new=True)
        while True:
            self._take_answers()
            self._check_limits()
            step = _units.choose(self.project)
            if step.done:
                raise End(step.done, step.action)
            self._finish(self._start(step))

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
        return sum(entry.get(what) or 0 for entry in self.rounds)

    def _dollars(self) -> float | None:
        """What the next session may cost."""
        caps = [cap for cap in (self.asked["session_usd"], self.asked["max_usd"] and self.asked["max_usd"] - self._spent("dollars")) if cap]
        return round(min(caps), 2) if caps and self.asked["host"] == "claude" else None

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
            root = Path(told["root"])
            question = _questions.load(root).get(told["question"]["name"]) or told["question"]
            try:
                _answers.take(root, question, told["text"])
                taken.append(question["name"])
            except (OSError, ValueError) as exc:
                self.state["refused_answers"].append({"name": question["name"], "text": told["text"], "error": str(exc)})
            path.unlink()
        if taken and (refused := _tree.commit(self.root, f"docs: take in the answer to {', '.join(taken)}", self.project)):
            raise End("error", f"Git refused a commit: {refused}")

    def _notes(self, step: Step) -> Iterator[str]:
        """What a fresh session has to know that neither the ledger nor the plan says."""
        if refused := self.rounds and self.rounds[-1].get("commit_error"):
            yield f"What the last session changed is not committed, since Git refused that: {_output.printable_text(refused)[:1000]}"
        elif _tree.dirty(self.root, self.project):
            yield "The session before this one was cut off. Its unfinished changes are still here: see `git status`, and go on from them."
        for name, question in _questions.load(self.project).items():
            if question["state"] == "answered" and question["kind"] not in _answers.CHOSEN and any(
                    held.partition("/")[0] == step.unit for held in question["blocks"]):
                yield f"The user ruled on {name}: “{question['question']}” Their answer: “{question['answer']['text']}”"
                if aside := question.get("unfinished"):
                    yield ("What was unfinished then is set aside. Bring it back if you want to go on from it: "
                           + _tree.bring_back(self.root, aside))
        if step.unit:
            standing = _units.standing(self.project, step.unit)
            for name, failed in _units.failing(self.project / step.unit, _units.tried(standing)).items():
                yield f"{name} last failed `{failed['command']}`: {failed['said']}"

    def _start(self, step: Step) -> dict[str, Any]:
        branch, commit = _tree.tip(self.root)
        if branch != self.asked["branch"]:
            raise End("moved", f"this checkout is on {branch or 'no branch'} now, not on {self.asked['branch']}")
        before, kept = _units.standing(self.project, step.unit), _tree.Kept.now(self.root, self.project)
        entry = {"number": len(self.rounds) + 1, "unit": step.unit, "action": step.action, "started_at": _storage.now_iso(),
                 "from": commit, "was": before.mark}
        place = session_folder(self.folder, entry["number"])
        approved = self._approved()
        _storage.write_json(place.with_suffix(".json"), {"kept": kept.held, "standing": before._asdict(), "approved": approved})
        _storage.write_json(self.folder / _unattended.APPROVED, approved)
        _storage.write_json(self.folder / _session.SETTINGS, _session.rules(
            self.asked, self.root, self.folder, [Path(name) for name in kept.held["files"]]))
        prompt = _session.prompt(self.asked, step, _at(self.state["ends"]), self._notes(step))
        self.rounds.append(entry)
        self.save()
        _headless.start(place, self.asked["host"], _session.command(self.asked, self.root, self.folder, self._dollars()), self.root,
                        prompt, {**_headless.environment(os.environ), _unattended.MARKER: str(self.folder)})
        return entry

    def _approved(self) -> dict[str, Any]:
        """What the helper and the guard hold a session to."""
        unsaved = self.state["unsaved"] if self.asked["decisions"]["data"] != "decide" else {"taken": [], "left": []}
        return {**{name: self.asked[name] for name in ("decisions", "commands", "outside")}, "helper": str(CLI_PATH),
                "unsaved": [*unsaved["taken"], *unsaved["left"]], "uncopied": unsaved["left"]}

    def _follow(self, place: Path, started: datetime) -> tuple[str | None, _headless.Ending]:
        """Watch a session to its end. Returns why it was cut off, if it was, and how it ended."""
        begun, watch = time.monotonic(), _headless.Watch(place)
        while True:
            works = _headless.running(place)
            watch.look()  # Only then, so that a session that is over has been read to its end.
            cut = "unguarded" if self._unguarded(watch.used, started) else None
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
        called, seen = _hook_calls.last(self.root, "claude", "guard"), re.compile(str(_hooks.HOOKS["guard"][1]))
        return any(map(seen.search, used)) and (called is None or called < started)

    @property
    def _may_pay(self) -> bool:
        """Whether the user left it to the agent to go on with paid usage credits once the plan has run out."""
        return self.asked["decisions"]["money"] == "decide"

    def _finish(self, entry: dict[str, Any], adopted: bool = False) -> None:
        place = session_folder(self.folder, entry["number"])
        cut, ending = self._follow(place, datetime.fromisoformat(entry["started_at"]))
        before = _storage.load_json(place.with_suffix(".json"))
        silent = ending.how == "cut" and not (ending.session or cut or adopted)
        entry.update(how=cut or ("failed" if silent else ending.how), said=ending.said[-SAID:], dollars=ending.dollars,
                     error=ending.error[-SAID:] or ("it ended without a word" if silent else ""), tokens=ending.tokens,
                     denied=list(ending.denied)[:50],
                     put_back=_tree.Kept(self.project, before["kept"]).put_back(place / "changed"))
        after = _units.standing(self.project, entry["unit"])
        entry.update(now=after.mark, state=after.state, asked=[name for name in after.asked if name not in before["standing"]["asked"]],
                     recorded=[name for name in after.recorded if name not in before["standing"]["recorded"]])
        if entry["unit"]:
            try:
                if entry["how"] in JUDGED:
                    self._judge(entry, self.project / entry["unit"], after)
                else:
                    entry["asked"] += _units.rulings(self.project, entry["unit"], new=True)
            except (OSError, ValueError) as exc:  # Its own records; the other units go on.
                self._park(entry, f"its records cannot be read: {exc}.")
        left = [*([entry["parked"]] if entry.get("parked") else []), *entry.get("ruled", ())]
        if left:
            self._set_aside(entry, left)
        if entry["how"] == "finished" or left:
            message = f"docs: ask how {entry['unit']} should go on" if entry.get("parked") else _message(entry)
            if refused := _tree.commit(self.root, message):
                entry["commit_error"] = refused[-SAID:]
        entry.update(ended_at=_storage.now_iso(), to=_tree.tip(self.root)[1])
        self.save()
        self._check_place(entry, before["approved"])
        self._go_on(entry, ending)

    def _judge(self, entry: dict[str, Any], unit_dir: Path, after: _units.Standing) -> None:
        """Whether a unit got anywhere. One that did not is left to the user."""
        earlier = [old for old in self.rounds[:-1] if old["unit"] == entry["unit"] and "now" in old]
        ruled = _units.rulings(self.project, entry["unit"], new=False)
        entry.update(ruled=ruled, asked=list(dict.fromkeys([*entry["asked"], *ruled])))
        tried = _units.tried(after)
        failing = {name: failed for name, failed in _units.failing(unit_dir, tried).items() if failed["at"] >= entry["started_at"]}
        flips = _units.flipping(unit_dir, [*after.recorded, *after.left, _units.SUITE], entry["started_at"])
        moved = bool(ruled) or after.mark not in {entry["was"], *(old[key] for old in earlier for key in ("was", "now"))}
        entry.update(failing=failing, flips=flips, moved=moved)
        same = next((failed for name, failed in failing.items()
                     if earlier and earlier[-1].get("failing", {}).get(name, {}).get("mark") == failed["mark"]), None)
        if command := next((command for name, command in flips.items() if name in tried), None):
            self._park(entry, f"`{command}` passed and then failed on the very same files.")
        elif same:
            self._park(entry, f"`{same['command']}` failed the same way in two sessions in a row: {same['said']}")
        elif not moved and (entry["how"] == "finished" or (earlier and not earlier[-1].get("moved", True))):
            failed = next(iter(failing.values()), None)
            self._park(entry, "a whole session went by and nothing that the ledger counts changed"
                       + (f"; `{failed['command']}` fails: {failed['said']}" if failed else "."))

    def _park(self, entry: dict[str, Any], why: str) -> None:
        """Leave a unit to the user."""
        entry["parked"] = _units.park(self.project, entry["unit"], why)

    def _set_aside(self, entry: dict[str, Any], asked: list[str]) -> None:
        """Make room for the units that go on: a check that fails for this one would fail for each of them. Whoever goes on
        with the unit once these questions are answered hears where its files are."""
        unit = entry["unit"]
        try:
            proven = _units.proven(self.root, self.project / unit)
        except (OSError, ValueError):  # Records that cannot be read prove nothing.
            proven = set()
        entry["aside"] = _tree.set_aside(self.root, self.project, f"what {unit} left unfinished", proven)
        for name in asked if entry["aside"] else ():
            _questions.save(self.project, {**_questions.load(self.project)[name], "unfinished": entry["aside"]})

    def _check_place(self, entry: dict[str, Any], given: dict[str, Any]) -> None:
        """A session adds commits to its branch, under rules it cannot change. Whatever else happened, nothing goes on."""
        branch, commit = _tree.tip(self.root)
        if branch != self.asked["branch"]:
            raise End("moved", f"a session left {self.asked['branch']} for {branch or 'no branch'}")
        if entry["from"] and commit and not _provenance.is_ancestor(self.root, entry["from"], commit):
            raise End("moved", f"a session rewrote {branch}; it was at {entry['from'][:12]} before")
        approved = self.folder / _unattended.APPROVED
        if not approved.is_file() or _storage.load_json(approved) != given:
            raise End("moved", "a session changed what it may do")

    def _go_on(self, entry: dict[str, Any], ending: _headless.Ending) -> None:
        """Return when the next session can start, or end the run."""
        how, host = entry["how"], _headless.HOSTS[self.asked["host"]]
        again = next((index for index, old in enumerate(reversed(self.rounds)) if old["how"] != how), len(self.rounds)) - 1
        later = time.time() + PATIENCE[min(again, len(PATIENCE) - 1)]
        if how in ("stopped", "deadline"):
            raise End(how, "you stopped it" if how == "stopped" else "its time was up")
        if how == "account":
            raise End(how, f"{host} says: {entry['error']}")
        if how == "unguarded":
            raise End("error", "Claude Code did not call this run's guard, which holds its sessions to what you approved. The settings "
                               "of an organization can allow no hooks but its own")
        if how in ("limit", "extra") or (ending.extra and not self._may_pay):
            known = bool(ending.resets_at and ending.resets_at > time.time())
            self._wait(ending.resets_at + 60 if ending.resets_at and known else later, f"your {host} plan's usage ran out", known)
        elif how == "unavailable":
            self._wait(later, f"{host} could not be reached")
        elif how == "failed":
            if again or len(self.rounds) == 1:
                raise End(how, f"{host} says: {entry['error']}")
            self._wait(later, f"{host} failed")
        elif entry["unit"] is None and entry["was"] == entry["now"]:  # No unit can be set aside for a step of the project itself.
            raise End("yours", entry["action"])


def _message(entry: Mapping[str, Any]) -> str:
    """What to call the work a session left uncommitted: its own words, where it gave some."""
    said = COMMIT.findall(entry["said"])
    return said[-1] if said else f"chore: keep what the session on {entry['unit'] or 'the project'} left uncommitted"


def _at(moment: float) -> str:
    return _output.when(datetime.fromtimestamp(moment).astimezone())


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
