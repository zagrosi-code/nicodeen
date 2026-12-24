"""Show that tests notice when the code behind an adopted requirement breaks: `adopt prove`.

It runs them in a copy, as the code is and then with one small mistake at a time in the code that a requirement cites. A
mistake counts only when a cited test fails for it: one that doesn't compile, or that keeps the tests busy, proves nothing."""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Iterator
from itertools import chain, zip_longest
import math
from pathlib import Path, PurePosixPath
import re
import subprocess
import time
from typing import Any, NamedTuple

from . import adopt_check as _check
from . import adopted as _adopted
from . import code_places as _places
from . import failed_tests as _failed_tests
from . import integrity as _integrity
from . import mutants as _mutants
from . import mutation as _mutation
from . import mutation_gaps as _gaps
from . import mutation_workspace as _mutation_workspace
from . import observed as _observed
from . import output as _output
from . import policy as _policy
from . import sealed as _sealed
from . import security_doors as _security_doors
from . import storage as _storage
from . import verification as _verification
from .adopted import Product
from .failed_tests import Failed, Finder
from .observed import Area, Behavior, State

TROUBLE = (OSError, ValueError, subprocess.SubprocessError, _integrity.IntegrityError)  # What keeps a copy from being made or read.
NOTHING, LEFT = "Nothing here waits for a proof.", "Put right what the lines above say, then prove them."
SLOW = ("The first run of the tests, which also builds whatever the copy lacks, took more than the {budget:g} seconds there were. Run it in the background with --budget {more:g}, "
        "or name only the tests of this area.")
EACH = 8  # Mistakes that are tried for one requirement.
CODE = 100  # Characters of a line that is shown.
UNBUILT = re.compile(r"\[(?:build|setup) failed\]|could not compile `|\berror(?:\[E\d{4}\]| (?:TS|CS|BC|FS)\d{3,5})\b|COMPILATION ERROR|[Cc]ompilation (?:failed|error)|"
                     r"Execution failed for task '[^'\n]*[cC]ompile|^\S+:\d+(?::\d+)?: (?:fatal )?error: |Parse error: syntax error|Transform failed with \d+ error|"
                     r"\bERROR collecting |Failed to import test module|Test suite failed to run|An error occurred while loading ", re.MULTILINE)  # A file of tests that doesn't load.


class Mistake(NamedTuple):
    """What to break on one line of the code that a requirement cites, and what else to try there."""
    cited: str
    at: int  # Lines after the first of the cited ones.
    file: str
    code: str
    made: list[tuple[str, tuple[int, int, str]]]


class Met(NamedTuple):
    """What the tests made of one mistake."""
    result: str  # `passed`, `failed`, or `nothing` where it doesn't compile or never ends.
    failed: list[Failed] = []
    tail: str = ""  # The end of what a run printed that names no test that failed.


class Verdict(NamedTuple):
    """What the tests said of one requirement."""
    state: str
    why: list[str]
    tried: int = 0
    noticed: int = 0
    unnoticed: tuple[dict[str, Any], ...] = ()
    tail: str = ""


class _Late(Exception):
    """The time is up."""


def _line(text: str, at: int) -> str:
    return " ".join(_verification.redact(text[text.rfind("\n", 0, at) + 1:].partition("\n")[0]).split())[:CODE]


def _named(source: _gaps.Source, place: _places.Place, behavior: Behavior) -> Iterator[Mistake]:
    """The breaks that a spec names, in the lines of one place."""
    starts = [0, *(match.end() for match in re.finditer("\n", source.text)), len(source.text) + 1]
    begin, end = starts[place.first - 1], starts[min(place.last, len(starts) - 1)] - 1
    for old, new in behavior.breaks:
        at = source.text.find(old, begin, end)
        if at >= 0:
            if source.text.find(old, at + 1, end) >= 0:
                raise ValueError(f"`{old}` stands more than once in {place.cited}: quote more of the line in the break.")
            what = f"“{old}” is “{new}”" if new else f"“{old}” is gone"
            yield Mistake(place.cited, source.text.count("\n", begin, at), place.file, _line(source.text, at), [(what, (at, at + len(old), new))])


class _Prover:
    """One test command in one copy, and what it said about each mistake so far."""

    def __init__(self, workspace: _mutation_workspace.Workspace, tests: _gaps._Tests, about: dict[str, Any], target: Path, argv: list[str]) -> None:
        self.workspace, self.tests, self.about = workspace, tests, about
        self.files = _places.Files(workspace.copy)  # What is saved is what the tests met.
        self.finder = _finder(self.files, target, argv)
        self.sources: dict[str, _gaps.Source] = {}
        self.known: dict[tuple[str, tuple[int, int, str]], Met] = {}
        self.loads: dict[str, bool] = {}
        self.unsure = False  # Whether a test failed since they last passed as they are.

    def source(self, file: str) -> _gaps.Source:
        if file not in self.sources:
            if (raw := self.workspace.read(file)) is None:
                raise ValueError(f"{file} is left out of the copy that the tests run in")
            self.sources[file] = _gaps._source(raw, file.lower().endswith(".py"))
        return self.sources[file]

    def mistakes(self, behavior: Behavior) -> tuple[list[Mistake], list[str]]:
        """What to break for a requirement, from each of its places in turn, and why some of them can't be broken."""
        named: list[Mistake] = []
        places: list[list[Mistake]] = []
        why = []
        for cited in behavior.code:
            place = _places.find(self.files, cited)
            source = self.source(place.file)
            named += (given := list(_named(source, place, behavior)))
            try:
                found = _gaps._broken(place.file, source, set(range(place.first, place.last + 1)))
            except ValueError as error:
                why += [] if given else [f"{cited}: {error}. Add a break to its entry, as in - Break: `old text` -> `new text`"]
                continue
            rows = [Mistake(cited, line - place.first, place.file, _line(source.text, made[0][1][0]), made) for line, made in sorted(found.items())]
            places.append([row for _, row in sorted(enumerate(rows), key=lambda item: item[0] * 0.6180339887 % 1)])  # Spread over all of it.
        if lost := [old for old, _ in behavior.breaks if not any(old == one.made[0][0][1:].partition("”")[0] for one in named)]:
            raise ValueError(f"The break `{lost[0]}` stands nowhere in the code that {behavior.id} cites.")
        return [*named, *filter(None, chain.from_iterable(zip_longest(*places)))], why

    def _meets(self, file: str, edit: tuple[int, int, str]) -> Met:
        if (file, edit) not in self.known:
            self.known[file, edit] = self._met(file, edit)
        return self.known[file, edit]

    def _met(self, file: str, edit: tuple[int, int, str]) -> Met:
        text = self.source(file).edited(*edit)
        if file.lower().endswith(".py") and not _mutants.compiles(text):
            return Met("nothing")
        if (passed := self.tests.passes(file, self.source(file).encoded(text))) is None:
            raise _Late
        if passed:
            return Met("passed")
        self.unsure = True
        said = f"{self.tests.last['stdout']}\n{self.tests.last['stderr']}"
        if self.tests.last["timed_out"] or UNBUILT.search(said):
            return Met("nothing")
        failed = _failed_tests.read(said)
        return Met("failed", failed, "" if failed else _verification.redact(said).strip()[-1500:])

    def _runs(self, file: str) -> bool:
        """Whether the command fails when a whole file of tests is broken; one that passes doesn't run it."""
        if file not in self.loads:
            self.source(file)
            broken = self.tests.passes(file, _gaps.BROKEN.get(PurePosixPath(file).suffix.lower(), "}}} broken on purpose\n").encode())
            if broken is None:
                raise _Late
            self.unsure |= not broken
            self.loads[file] = not broken
        return self.loads[file]

    def _settled(self) -> None:
        """Run the tests once more on the code as it is: what failed for a mistake has to pass without it."""
        if self.unsure:
            if (passed := self.tests.passes()) is None:
                raise _Late
            if not passed:
                raise self.tests.unstable(self.about)
            self.unsure = False

    def judge(self, behavior: Behavior) -> Verdict:
        """Whether the tests that a requirement cites fail when its code breaks."""
        mistakes, why = self.mistakes(behavior)
        noticed, missed, tail = 0, [], ""
        waiting = deque((one, 0) for one in mistakes)
        while waiting and noticed + len(missed) < EACH:
            one, index = waiting.popleft()
            what, edit = one.made[index]
            met = self._meets(one.file, edit)
            others = [(one, index + 1)] if index + 1 < len(one.made) else []
            if met.result == "nothing":
                waiting.extendleft(others)
            elif met.result == "failed" and any(self.finder.among(met.failed, cited) for cited in behavior.proof):
                noticed += 1
                waiting.extend(others)  # A subtler one on this line comes after every line had its first.
            else:
                by = {"by": [_verification.redact(test.id)[:CODE] for test in met.failed[:4]]} if met.result == "failed" else {}
                missed.append({"cited": one.cited, "at": one.at, "code": one.code, "what": what, **by})
                tail = tail or met.tail
        if not (tried := noticed + len(missed)):
            return Verdict("untried", why or ["no mistake in this code compiles. Add a break to its entry, as in - Break: `old text` -> `new text`"])
        if behavior.proof and not noticed:
            files = list(dict.fromkeys(_places.split(test)[0] for test in behavior.proof))
            if not any(map(self._runs, files)):
                return Verdict("not-run", [f"the command passes with {' and '.join(files)} broken, so it doesn't run {'it' if len(files) == 1 else 'them'}"], tried)
        self._settled()
        why = [f"{one} was not tried" for one in why]
        state = "unproven" if not noticed else "partly-proven" if missed or why else "verified"
        return Verdict(state, why, tried, noticed, tuple(missed), tail)


def _finder(files: _places.Files, target: Path, argv: list[str]) -> Finder:
    def tests() -> list[str]:
        sources = _security_doors.Sources(target)
        return [*sources.tests, *(name for name, text in sources.code.items() if name.endswith(".rs") and "#[test]" in text)]

    return Finder(files, tests, argv)


def _due(area: Area, states: dict[str, tuple[State, list[str]]], product: Product, asked: list[str], only: list[str] | None) -> tuple[list[str], dict[str, str]]:
    """The requirements to prove, and why the others are not. Whoever asks for one has checked its sentence; `only` just
    leaves the others out."""
    due, left = [], {}
    for own, (state, _) in states.items():
        if asked and own not in asked or only is not None and own not in only:
            continue
        behavior = area.behaviors[own]
        if problem := _observed.wording(own, product.said.get(own), product.brief):
            left[own] = problem
        elif not behavior.code:
            left[own] = "it cites no code."
        elif asked:
            due.append(own)
        elif state.state == "stale" and not state.rerun:
            left[own] = "its code or its sentence changed. Read what changed, then name it with --req if the sentence still holds."
        elif state.state == "pending" and behavior.proof or state.rerun or only is not None:
            due.append(own)
        elif state.state == "partly-proven":
            left[own] = "nothing changed since its tests last ran. Name it with --req to try others."
    return due, left


def _save(area: Area, target: Path, own: str, held: dict[str, Any]) -> None:
    """Keep what one requirement came to, so that a run that is cut off goes on from there."""
    with _adopted.locked(target, area.folder.name):
        saved = _observed.load(area.folder)
        saved["requirements"][own] = held
        _observed.save(area.folder, target, saved)


def prove(target: Path, given: str | None, name: str | None, asked: list[str], argv: list[str], budget: float, keep: list[str], only: list[str] | None = None) -> dict[str, Any]:
    started = time.monotonic()
    product = _adopted.read(target, given)
    area = _adopted.area(product, name, asked)

    def waiting_in(files: _places.Files) -> tuple[list[str], dict[str, str]]:
        return _due(area, _observed.states(area, _observed.load(area.folder), files, product.said), product, asked, only)

    due, left = waiting_in(_places.Files(target))
    report: dict[str, Any] = {"success": True, "area": area.folder.name, "command": argv, "requirements": {}, "left": left}
    if not due:
        return {**report, "next_action": NOTHING if not left else LEFT}
    kept, git = _adopted.kept(target), _adopted.in_git(target)
    limits = _mutation.COPY_LIMITS if git else _mutation_workspace.LIMITS
    with _gaps._copied(target, argv, keep, git) as (workspace, command, env, about):
        tests = _gaps._Tests(workspace, command, env, started + budget, time.monotonic() - started + _gaps.SPARE)
        prover = _Prover(workspace, tests, about, target, argv)
        if tests.left() <= 0:
            raise _sealed.SealError("copy-too-slow", f"Copying the project took {time.monotonic() - started:.0f} of the {budget:g} seconds there were. Give more time with --budget.", **about)
        try:
            tests.begin(budget, about, limits)
        except _sealed.SealError as error:
            if error.code == "tests-fail-already":
                error.details["failing"] = _failing(area, target, argv, error.details["exit_code"], f"{tests.last['stdout']}\n{tests.last['stderr']}")
            if error.code == "tests-too-slow":
                raise _sealed.SealError(error.code, SLOW.format(budget=budget, more=max(1800, round(budget * 10, -2))), **error.details) from None
            raise
        if again := _passes_again(area, target, argv):  # Its proof stands, unless its code changed, which only a reader can vouch for.
            due, left = waiting_in(prover.files)
            report |= {"passing_again": again, "left": left}
            if not due:
                return {**report, "next_action": NOTHING if not left else LEFT}
        file = _places.split(area.behaviors[due[0]].code[0])[0]
        tests.settle(file, prover.source(file), about)
        waiting, begun = list(due), time.monotonic()
        for own in due:
            behavior = area.behaviors[own]
            try:
                held = _observed.bound(prover.files, behavior, product.said[own], kept.of(behavior.code), _observed.load(area.folder)["requirements"].get(own))
                proof = {cited: _places.find(prover.files, cited).saved() for cited in behavior.proof}
                verdict = prover.judge(behavior)
            except _Late:
                break
            except _sealed.SealError:
                raise
            except ValueError as error:
                verdict = Verdict("unclear", [str(error)])
            waiting.remove(own)
            row = {"title": behavior.title, "state": verdict.state, "tried": verdict.tried, "noticed": verdict.noticed, "why": verdict.why}
            if verdict.state in ("verified", "partly-proven", "unproven"):
                held.pop("failed", None)
                if behavior.proof:
                    held["proof"] = {"argv": argv, **({"keep_env": keep} if keep else {}), "tests": proof, "state": verdict.state, "why": verdict.why, "tried": verdict.tried, "noticed": verdict.noticed,
                                     "unnoticed": list(verdict.unnoticed), "commit": kept.of(behavior.proof), "at": _storage.now_iso()}
                _save(area, target, own, held)
                row["why"] = verdict.why + _observed._missed(prover.files, behavior, held["code"], list(verdict.unnoticed))
                named = [bool(one["by"]) for one in verdict.unnoticed if "by" in one]
                row |= {"others_notice": any(named), "unnamed": not all(named), **({"failed_with": verdict.tail} if verdict.tail else {})}
            report["requirements"][own] = row
    _check.protect(product, area, _observed.load(area.folder))
    ended = time.monotonic()
    each = (ended - begun) / done if (done := len(report["requirements"])) else (EACH + 2) * tests.usual
    needed = 100 * math.ceil(1.5 * (begun - started + each * len(waiting)) / 100)  # The copy and its first build again, and room for slower ones.
    return {**report, **about, "waiting": waiting, "seconds": round(ended - started, 1), "each_run": round(tests.usual, 1), "next_action": _next(report["requirements"], waiting, max(needed, budget), tests.usual)}


def _proven_by(area: Area, saved: dict[str, Any], argv: list[str]) -> list[str]:
    return [own for own, held in saved["requirements"].items() if own in area.behaviors and held.get("proof", {}).get("argv") == argv]


def _failing(area: Area, target: Path, argv: list[str], code: int, printed: str) -> list[str]:
    """Mark the requirements that this command proved and that fail now: those whose tests it names or, when it names
    none, all of them. They read so until their code or tests change or the command passes."""
    with _adopted.locked(target, area.folder.name):
        saved, files, failed = _observed.load(area.folder), _places.Files(target), _failed_tests.read(printed)
        proven, finder = _proven_by(area, saved, argv), _finder(files, target, argv)
        failing = [own for own in proven if any(finder.among(failed, cited) for cited in area.behaviors[own].proof)] or proven
        for own in failing:
            saved["requirements"][own]["failed"] = {"why": f"{_output.shell_command(argv)} exits {code} on the code as it is", "met": _observed.met(files, area.behaviors[own]), "at": _storage.now_iso()}
        if failing:
            _observed.save(area.folder, target, saved)
    return failing


def _passes_again(area: Area, target: Path, argv: list[str]) -> list[str]:
    """Take back that this command fails, and for which requirements."""
    with _adopted.locked(target, area.folder.name):
        saved = _observed.load(area.folder)
        failed = [own for own in _proven_by(area, saved, argv) if saved["requirements"][own].pop("failed", None)]
        if failed:
            _observed.save(area.folder, target, saved)
    return failed


def _next(rows: dict[str, dict[str, Any]], waiting: list[str], needed: float, usual: float) -> str:
    if waiting:
        return f"The time was up; one run of these tests takes {usual:.1f} seconds. Run it again in the background with --budget {needed:g}, and it goes on with {', '.join(waiting)}."
    if any(row["state"] in ("untried", "unclear", "not-run") for row in rows.values()):
        return "Put right what the lines above say, then prove those again."
    if not (open_ := [own for own, row in rows.items() if row["state"] != "verified"]):
        return "Commit the list with its records."
    if unnamed := [own for own in open_ if rows[own]["unnamed"]]:
        return f"Give a command that runs only the tests that {', '.join(unnamed)} cites, so that it is clear which one fails, and prove it again."
    named = any(rows[own]["others_notice"] for own in open_)
    return (f"For {', '.join(open_)}: {'add the test that a line names to the proof if it is about the sentence, ' if named else ''}write a test for each {'other ' if named else ''}line "
            "that the sentence is about, or cite less code. If no line is about the sentence, say what to break, as in - Break: `old text` -> `new text`. Then prove it again.")


def text(payload: dict[str, Any]) -> list[str]:
    """Readable `adopt prove` output."""
    states, waiting = Counter(row["state"] for row in payload.get("requirements", {}).values()), payload.get("waiting", [])
    status = "UNFINISHED" if waiting else "GAPS" if states.keys() - {"verified"} else _output.plain_status(payload["success"])
    counts = ", ".join([f"{count} {state}" for state, count in states.most_common()] + ([f"{len(waiting)} not tried yet"] if waiting else []))
    lines = [f"{_policy.PRODUCT} ADOPT PROVE", f"Status: {status}" + (f": {counts}" if counts else "")]
    if not payload["success"]:
        tail = f"{payload.get('stdout_tail', '')}{payload.get('stderr_tail', '')}".strip()
        failing = [f"Failing now: {', '.join(payload['failing'])}"] if payload.get("failing") else []
        return _output.printable_lines([*lines, payload["error"], *failing, *payload.get("copy_notes", []), *(["", *tail.splitlines()[-20:]] if tail else [])])
    if payload.get("passing_again"):
        lines.append(f"Passing again: {', '.join(payload['passing_again'])}")
    for own, row in payload["requirements"].items():
        lines.append(f"{own} {row['title']}: {row['state']}" + (f", its tests noticed {row['noticed']} of {_output.plural(row['tried'], 'mistake')}" if row["tried"] else ""))
        lines += [f"  {why}" for why in row["why"]]
        lines += [f"    {line}" for line in row.get("failed_with", "").splitlines()[-12:]]
    lines += [f"{own}: left out, {why}" for own, why in payload["left"].items()]
    return _output.printable_lines([*lines, f"Next: {payload['next_action']}"])


def run(args: Any) -> int:
    argv = args.command_argv[1:] if args.command_argv[:1] == ["--"] else args.command_argv
    try:
        if not argv or not all(argv):
            raise ValueError("Pass the test command after --, such as -- npm test.")
        if not 0 < args.budget <= 86400:
            raise ValueError("Give --budget from 1 to 86400 seconds.")
        _mutation._check_keep(args.keep_env)
        payload = prove(_storage.existing_path(Path(args.target_dir)), args.planning_dir, args.area, args.req, argv, args.budget, args.keep_env)
    except _sealed.SealError as error:
        payload = {"success": False, "error_code": error.code, "error": str(error), **error.details}
    except TROUBLE as error:
        payload = {"success": False, "status": "invalid", "error": str(error)}
    return _output.print_json(payload, 0 if payload["success"] else 1, text=text)
