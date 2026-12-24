"""What `agent-ready --keep` writes down and `--check` holds: ceilings that only fall, and past changes that have to stay as easy to find."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
import math
from pathlib import Path, PurePosixPath
from typing import Any

from ..changes import diffs as _diffs
from ..changes import integrity as _integrity
from ..changes import provenance as _provenance
from ..core import policy as _policy
from ..core import storage as _storage
from ..core import wording as _wording
from . import obstacles as _obstacles
from . import purpose as _purpose
from .code_search import defined
from .own_code import Sources
from .past_changes import History
from .replay import ONE_READ, Replay, replay

FILE = f"{_policy.STATE_DIRS[0]}/agent-ready.json"
VERSION = 1  # Of the file and of the measure behind it: a search that ranks otherwise finds other changes.
SPEAKING, ENOUGH = .8, 10  # The share of a language's files that say what they are for, and their number, from which a new one has to as well.
SLACK = .05  # How far a file may pass the size it was kept at. Without it, every seventh to third commit in projects with such files would fail.
GIVE = .15  # The share of the kept changes that were found then which may be lost to a project that grows: 300 later commits took up to 13%, and 600 up to 17%.
CHANCE = 2  # Moving code about loses some changes and brings up others. Where both are as likely, their difference passes so many times the root of their number once in forty.
PARTIAL = ("This clone holds only a part of the history that past changes come from. In GitHub Actions give actions/checkout fetch-depth: 0; "
           "elsewhere run git fetch --unshallow.")
# What to do about each kind, and how a person accepts it all the same.
ADVICE = {"size": f"Split such a file: agent-ready --split FILE. Where it has to be so big, a person writes its size under sizes in {FILE}.",
          "flood": f"Where such files have to come up, a person adds the name to floods in {FILE}.",
          "silent": f"Where a file can't say what it is for, a person raises the number under silent in {FILE}.",
          "found": f"Look at what came first for the lost ones: agent-ready lists it. Where that can't be helped, a person deletes found and missed in {FILE} and runs agent-ready --keep."}


@dataclass
class State:
    """What there is to hold: the size of each file that is too big to read at once, the places where a tool wrote files, the number of files in
    each language that say nothing about themselves, and which changes a search finds."""
    sizes: dict[str, int] = field(default_factory=dict)
    floods: list[str] = field(default_factory=list)
    silent: dict[str, int] = field(default_factory=dict)
    found: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    version: int = VERSION

    def as_dict(self) -> dict[str, Any]:
        return {"version": self.version, "sizes": self.sizes, "floods": self.floods, "silent": self.silent, "found": " ".join(self.found), "missed": " ".join(self.missed)}

    @property
    def pinned(self) -> set[str]:
        """The changes that were kept, unless another version of the measure judged them."""
        return {*self.found, *self.missed} if self.version == VERSION else set()

    def holds(self, path: str) -> bool:
        """Whether a tool's file lies in a place that was known."""
        return any(path.startswith(name) if name.endswith("/") else path.endswith(name[1:]) if name.startswith("*") else path == name for name in self.floods)


def load(root: Path) -> State | None:
    if not _storage.has_record(path := root / FILE):
        return None
    held = _storage.load_json(path)
    shape = {"version": int, "sizes": dict, "floods": list, "silent": dict, "found": str, "missed": str}
    wrong = [name for name, kind in shape.items() if not isinstance(held, dict) or type(held.get(name, kind())) is not kind]
    wrong += [name for name in ("sizes", "silent") if name not in wrong and not all(type(number) is int for number in held.get(name, {}).values())]
    if wrong or not all(isinstance(name, str) for name in held.get("floods", [])):
        raise ValueError(f"{FILE} does not read as --keep writes it ({', '.join(wrong) or 'floods'}). Restore it from Git, or delete it and run agent-ready --keep.")
    return State(held.get("sizes", {}), held.get("floods", []), held.get("silent", {}), held.get("found", "").split(), held.get("missed", "").split(), held.get("version", 0))


def _sizes(done: Replay) -> dict[str, int]:
    return {place.path: place.size for place in done.search.places
            if place.size > ONE_READ and place.path not in done.sources.made and PurePosixPath(place.path).suffix in _integrity.CODE_SUFFIXES}


def _silent(sources: Sources) -> dict[str, tuple[list[str], int]]:
    """The files in each language that define something and say nothing about themselves, and how many files there are of it."""
    files: dict[str, list[str]] = {}
    for path in sources.code:
        if path not in sources.made and (kind := PurePosixPath(path).suffix) in _integrity.CODE_SUFFIXES:
            files.setdefault(kind, []).append(path)
    return {kind: ([path for path in sorted(paths) if not _purpose.purpose(path, text := sources.code[path]) and any(defined(line)[0] for line in text.split("\n"))], len(paths))
            for kind, paths in files.items() if len(paths) >= ENOUGH}


def _spoken(silent: dict[str, tuple[list[str], int]]) -> dict[str, int]:
    """The languages in which nearly all files say what they are for, with the number of those that don't."""
    return {kind: len(mute) for kind, (mute, files) in sorted(silent.items()) if len(mute) <= (1 - SPEAKING) * files}


def _results(done: Replay) -> tuple[list[str], list[str]]:
    return tuple([change.sha for change, found in zip(done.changes, done.found) if found.within is within] for within in (True, False))


def _moved(old: State, now: Collection[str], done: Replay) -> dict[str, int]:
    """The ceilings by the names their files have today. One that was moved without Git's knowledge is known by its own name."""
    held, gone = {}, []
    for path, size in old.sizes.items():
        new = path if done.sources.there(path) else done.history.moved.get(path, path)
        if done.sources.there(new):
            held[new] = size
        else:
            gone.append((PurePosixPath(path).name, size))
    for path in now:
        if path not in held and (ceiling := next((one for one in gone if one[0] == PurePosixPath(path).name), None)):
            gone.remove(ceiling)
            held[path] = ceiling[1]
    return held


def _newest(root: Path, paths: Iterable[str], history: History) -> list[str]:
    """Files by when they came, those that are not committed yet first."""
    listing = _provenance.git_bytes(root, "ls-tree", "-r", "-z", "--name-only", "HEAD", check=False) or b""
    committed = {_diffs._decoded(name) for name in listing.split(b"\0")}
    born = {file.now: age for age, commit in enumerate(history.commits) for file in commit.files if file.status == "A"}
    return sorted(paths, key=lambda path: (born.get(path, len(history.commits)) if path in committed else -1, path))


@dataclass
class _Compared:
    """Today next to what was kept."""
    sizes: dict[str, int]  # Today's, and the ceilings by today's names.
    ceilings: dict[str, int]
    silent: dict[str, tuple[list[str], int]]
    broken: list[dict[str, str]]


def _compared(root: Path, old: State, done: Replay) -> _Compared:
    sizes, silent = _sizes(done), _silent(done.sources)
    ceilings = _moved(old, sorted(sizes), done)
    broken = [{"kind": "size", "path": path, "text": f"{size:,} bytes; " + (f"it was kept at {ceilings[path]:,} and may pass that by {SLACK:.0%}" if path in ceilings else f"one read shows {ONE_READ:,}")}
              for path, size in sorted(sizes.items()) if path not in ceilings or size > ceilings[path] * (1 + SLACK)]
    for fix in _obstacles.worth(done, _obstacles.floods(done.sources, done.changes)):
        if new := sorted(path for path in fix.hides if not old.holds(path)):
            broken.append({"kind": "flood", "path": fix.path, "text": f"{_wording.plural(len(new), 'file')} that a tool wrote or that came from elsewhere, and searches bring up: put this into .ignore, or keep it out of Git"})
    for kind, most in old.silent.items():
        mute = silent.get(kind, ([], 0))[0]
        if len(mute) > most:
            broken += [{"kind": "silent", "path": path, "text": "begin it with one sentence that says what it is for, as the other files here do"}
                       for path in _newest(root, mute, done.history)[:len(mute) - most]]
    then, still = _then(old, done), done.score.within
    lost = [change.subject for change, found in zip(done.changes, done.found) if change.sha in old.found and not found.within]
    won = still - (then - len(lost))
    if then - still > GIVE * then and then - still >= CHANCE * math.sqrt(len(lost) + won):
        broken.append({"kind": "found", "path": "", "text": f"searches find {still} of {len(done.changes)} kept changes in time; it was {then}. Lost, for example: {_wording.some(lost, 3)}"})
    return _Compared(sizes, ceilings, silent, broken)


def _then(old: State, done: Replay) -> int:
    """How many of the kept changes that can still be judged were found when they were kept."""
    found = {*old.found}
    return sum(change.sha in found for change in done.changes)


def since(done: Replay, old: State | None) -> dict[str, int] | None:
    """How the changes that were kept come out today."""
    return {"changes": len(done.changes), "then": _then(old, done), "now": done.score.within} if old and done.changes else None


def _faded(old: State, done: Replay) -> bool:
    """Whether most of the kept changes can no longer be judged, because their lines are gone or another version of the measure kept them."""
    return len(done.changes) * 2 < len({*old.found, *old.missed}) or not done.changes


def _report(held: State, broken: list[dict[str, str]], compared: dict[str, int] | None) -> dict[str, Any]:
    return {"success": not broken, "file": FILE, "ceilings": {"sizes": len(held.sizes), "floods": len(held.floods), "silent": held.silent}, "since_kept": compared, "broken": broken}


def check(root: Path) -> dict[str, Any]:
    old = load(root)
    if old is None:
        raise ValueError(f"There is no {FILE} to check against. Write it once with agent-ready --keep, and commit it.")
    _, done = replay(root, most=0, pinned=old.pinned)
    if done.history.shallow and old.pinned - {commit.sha[:12] for commit in done.history.commits}:
        raise ValueError(PARTIAL)
    count = len({*old.found, *old.missed})
    note = (f"Only {len(done.changes)} of {_wording.plural(count, 'kept change')} can still be compared: run agent-ready --keep, which takes newer ones." if count else
            "No past change was kept, so only sizes, generated files and first lines are held: run agent-ready --keep once some can be replayed.")
    return _report(old, _compared(root, old, done).broken, since(done, old)) | {"note": note if _faded(old, done) else ""}


def keep(root: Path, most: int) -> dict[str, Any]:
    """Write today's state down. Where there is one already, only what is lower takes its place."""
    old = load(root)
    last, kept = replay(root, most=most, pinned=old.pinned if old else ())
    if last.history.shallow and len(last.changes) < most:
        raise ValueError(PARTIAL)
    today = sorted(fix.path for fix in _obstacles.floods(last.sources, last.changes))
    if old is None:
        held, broken, compared = State(_sizes(last), today, _spoken(_silent(last.sources)), *_results(last)), [], None
    else:
        now, compared = _compared(root, old, kept), since(kept, old)
        broken = now.broken
        # What was not read, such as a file that this checkout leaves out, keeps its ceiling.
        sizes = {path: min(size, now.sizes.get(path, size)) for path, size in now.ceilings.items() if path in now.sizes or path not in kept.sources.code}
        over = {item["path"] for item in broken if item["kind"] == "flood"}
        floods = [name for name in old.floods if any(State(floods=[name]).holds(path) for path in last.sources.names)]
        counts = {kind: len(mute) for kind, (mute, _) in now.silent.items()}
        silent = _spoken(now.silent) | {kind: min(count, counts.get(kind, count)) for kind, count in old.silent.items()}
        # Changes that were lost stay on the list, or small losses would add up from one time to the next.
        renew = all(item["kind"] != "found" for item in broken) and (_faded(old, kept) or kept.score.within >= _then(old, kept))
        held = State(dict(sorted(sizes.items())), sorted({*floods, *today} - over), dict(sorted(silent.items())), *(_results(last) if renew else (old.found, old.missed)))
    _storage.write_json(root / FILE, held.as_dict())
    return _report(held, broken, compared) | {"success": True, "written": True}


def text(report: dict[str, Any]) -> list[str]:
    held, written = report["ceilings"], "written" in report
    lines = [f"Wrote {report['file']}: commit it." if written else "Nothing got harder to find." if report["success"] else "This makes the code harder to find:"]
    lines += ["These are above what was kept, and that was not raised:"] if written and report["broken"] else []
    lines += [f"  [{item['kind']}] {item['path']}{': ' if item['path'] else ''}{item['text']}" for item in report["broken"]]
    lines += [advice for kind, advice in ADVICE.items() if any(item["kind"] == kind for item in report["broken"])]
    if compared := report["since_kept"]:
        lines.append(f"Of {_wording.plural(compared['changes'], 'kept change')}, searches find {compared['now']} in time; it was {compared['then']}.")
    silent = "".join(f", {_wording.plural(count, f'{kind} file')} that say nothing about themselves" for kind, count in sorted(held["silent"].items()) if count)
    floods = f", {_wording.plural(held['floods'], 'place')} with generated files" if held["floods"] else ""
    lines.append(f"Held: {_wording.plural(held['sizes'], 'file')} of more than {ONE_READ:,} bytes{silent}{floods}.")
    return lines + ([note] if (note := report.get("note")) else [])
