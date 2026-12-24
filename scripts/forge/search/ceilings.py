"""What `agent-ready --keep` writes down and `--check` holds: ceilings that only fall, and past changes that have to stay as easy to find."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
import math
from pathlib import Path, PurePosixPath
from typing import Any

from ..changes import change_snapshot as _change_snapshot
from ..changes import integrity as _integrity
from ..changes import leftovers as _leftovers
from ..changes import provenance as _provenance
from ..core import policy as _policy
from ..core import storage as _storage
from ..core import wording as _wording
from . import obstacles as _obstacles
from . import own_code as _own_code
from . import past_changes as _past_changes
from . import purpose as _purpose
from .code_search import defined
from .own_code import Sources
from .replay import ONE_READ, Replay, judged, replay

FILE = f"{_policy.STATE_DIRS[0]}/agent-ready.json"
VERSION = 1  # Of the file and of the measure behind it: a search that ranks otherwise finds other changes.
MUTE, ENOUGH = 5, 10  # Where at most one in so many files of a language doesn't say what it is for, and there are so many of them, a new one has to say it as well.
SLACK = .05  # How far a file may pass the size it was kept at. Without it, every seventh to third commit in projects with such files would fail.
GIVE = .15  # The share of the kept changes that were found then which may be lost to a project that grows: 300 later commits took up to 13%, and 600 up to 17%.
CHANCE = 2  # Moving code about loses some changes and brings up others. Where both are as likely, their difference passes so many times the root of their number once in forty.
PARTIAL = ("This clone holds only a part of the history that past changes come from. In GitHub Actions give actions/checkout fetch-depth: 0; "
           "elsewhere run git fetch --unshallow.")
SPARSE = "This sparse checkout leaves out {} with code, so what is kept here would fail where those are. Run git sparse-checkout disable first, or --keep in another clone."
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


def _sizes(root: Path, done: Replay) -> dict[str, int]:
    """The files that people wrote and that are too big for one read, whether or not they could be read here."""
    return {place.path: place.size for place in done.search.places
            if place.size > ONE_READ and place.path not in done.sources.made and PurePosixPath(place.path).suffix in _integrity.CODE_SUFFIXES
            } | _own_code.unseen(root, done.sources, _integrity.CODE_SUFFIXES, ONE_READ)


def _mute(path: str, text: str) -> bool:
    """Whether a file defines something and says nothing about itself."""
    return not _purpose.purpose(path, text) and any(defined(line)[0] for line in text.split("\n"))


def _silent(sources: Sources) -> dict[str, tuple[list[str], int]]:
    """The files in each language that define something and say nothing about themselves, and how many files there are of it."""
    files: dict[str, list[str]] = {}
    for path in sources.code:
        if path not in sources.made and (kind := PurePosixPath(path).suffix) in _integrity.CODE_SUFFIXES:
            files.setdefault(kind, []).append(path)
    return {kind: ([path for path in sorted(paths) if _mute(path, sources.code[path])], len(paths)) for kind, paths in files.items() if len(paths) >= ENOUGH}


def _spoken(sources: Sources, silent: dict[str, tuple[list[str], int]], old: dict[str, int]) -> dict[str, int]:
    """How many files may say nothing about themselves: in the `old` languages no more than before, and in others where nearly all do say something."""
    held = dict(old)
    unread = Counter(PurePosixPath(path).suffix for path in sources.skipped if path not in sources.code and sources.written(path))  # Each may be a silent one.
    for kind, (mute, files) in silent.items():
        if kind in old:
            held[kind] = min(old[kind], len(mute) + unread[kind])
        elif len(mute) * MUTE <= files and not unread[kind]:
            held[kind] = len(mute)
    return dict(sorted(held.items()))


def _results(done: Replay) -> tuple[list[str], list[str]]:
    return tuple([change.sha for change, found in zip(done.changes, done.found) if found.within is within] for within in (True, False))


def _look(root: Path, commit: str | None, names: Collection[str]) -> _change_snapshot.Look:
    """Which of these files stood in a commit, and what those held that can be read."""
    return _change_snapshot.look(root, commit, first=names, others=False) if commit else _change_snapshot.Look()


def _held(root: Path, commit: str | None, names: Collection[str]) -> dict[str, str]:
    """What files held in a commit."""
    return {path: _own_code.text_of(_own_code.plain(data)) for path, data in _look(root, commit, names).texts.items()}


def _when_kept(root: Path) -> str | None:
    """The commit that last wrote the ceilings, or the last one of all where none did yet."""
    return (_provenance.git(root, "log", "-1", "--format=%H", "--", FILE, check=False) or "").strip() or _provenance.commit_id(root, "HEAD")


def _since(root: Path, commit: str | None) -> set[str]:
    return {*_provenance.git(root, "rev-list", f"{commit}..HEAD").split()} if commit else set()


def _lines(text: str) -> Counter[str]:
    """The lines of a file that say something."""
    return Counter(line.strip() for line in text.split("\n") if any(map(str.isalnum, line)))


def _alike(one: Counter[str], other: Counter[str]) -> float:
    """The share of their lines that two files have in common. From a half on Git, too, calls one of them the other after a move."""
    return (one & other).total() / max(one.total(), other.total(), 1)


def _names(root: Path, old: State, done: Replay) -> dict[str, str]:
    """What files are called today by the names they had when the ceilings were written, as far as Git knows."""
    history, last, kept = done.history, _provenance.commit_id(root, "HEAD"), _when_kept(root)
    if _held(root, last, {FILE}).get(FILE) == _own_code.text_of(_own_code.plain((root / FILE).read_bytes())):
        names = old.sizes.keys()
        # Where more of them went with the commit of the ceilings than came with it, that moved its files after these were written.
        return history.renamed(_since(root, kept) | {commit.sha for commit in history.commits if commit.sha == kept and len(commit.before & names) > len(commit.after & names)})
    # They were written since, or never committed. The most of those files had their names then.
    apart = history.apart(old.sizes, [*filter(done.sources.there, old.sizes)], _look(root, last, old.sizes).names)
    return {} if apart is None else history.renamed(apart)


def _moved(root: Path, old: State, now: Mapping[str, int], done: Replay) -> dict[str, int]:
    """The ceilings by the names their files have today. One that was moved without Git's knowledge, that left a short file in its place, or whose
    name another one took, is known by what it says."""
    names, code, held, gone, called = _names(root, old, done), done.sources.code, {}, {}, {}
    taken = {*names.values()}
    for path, size in old.sizes.items():
        new = names.get(path, "" if path in taken else path)
        if new in now or done.sources.there(new) and new not in code:
            held[new], called[new] = size, path
        else:
            gone[path] = size
    over = [path for path, size in now.items() if path in held and path in code and size > held[path] * (1 + SLACK)]
    new = [path for path in now if path not in held and path in code]
    if over or gone and new:
        kept = _when_kept(root)  # The move may be a part of that commit.
        known = {*gone, *(called[path] for path in over)}
        looks = [_held(root, commit, known) for commit in dict.fromkeys((kept, _provenance.commit_id(root, f"{kept}^"), _provenance.commit_id(root, "HEAD")))]
        # What is past the ceiling of its name is not what that was written for.
        was = {name: [_lines(text) for text in {look[name] for look in looks if name in look} if len(text.encode()) <= old.sizes[name] * (1 + SLACK)] for name in known}
        today = {path: _lines(code[path]) for path in (*over, *new)}

        def same(name: str, path: str) -> float:
            return max((_alike(lines, today[path]) for lines in was[name]), default=0)

        others = {path: called[path] for path in over if same(called[path], path) < .5}
        free = gone | {name: held.pop(path) for path, name in others.items()}
        for path in (*others, *new):
            if free and same(name := max(free, key=lambda name: same(name, path)), path) >= .5:
                held[path] = free.pop(name)
        # What is like none of them keeps the ceiling of its name, unless that went elsewhere.
        held |= {path: free[name] for path, name in others.items() if path not in held and name in free}
    return held


def _fell_silent(root: Path, mute: Collection[str], done: Replay) -> list[str]:
    """Those files that said something about themselves when the ceilings were written, or were not there, as far as Git knows. The one that changed
    last comes first."""
    kept = _when_kept(root)
    before = {path: name for name, path in done.history.renamed(_since(root, kept)).items()}
    was = _held(root, kept, {before.get(path, path) for path in mute})
    found = [path for path in mute if (name := before.get(path, path)) not in was or not _mute(name, was[name])] or mute
    committed, changed = _held(root, _provenance.commit_id(root, "HEAD"), found), {}
    for age, commit in enumerate(done.history.commits):
        for file in commit.files:
            changed.setdefault(file.now, age)
    return sorted(found, key=lambda path: (changed.get(path, len(done.history.commits)) if committed.get(path) == done.sources.code[path] else -1, path))


@dataclass
class _Compared:
    """Today next to what was kept."""
    sizes: dict[str, int]  # Today's, and the ceilings by today's names.
    ceilings: dict[str, int]
    silent: dict[str, tuple[list[str], int]]
    broken: list[dict[str, Any]]


def _known(old: State, sources: Sources) -> dict[str, set[str]]:
    """For each file of a tool that a search brings up, the places that were known in which it lies: folders, endings and the file itself."""
    places, endings = {*old.floods}, [name for name in old.floods if name.startswith("*")]
    return {path: places & {path, *(f"{folder}/" for folder in PurePosixPath(path).parents)} | {name for name in endings if path.endswith(name[1:])} for path in sources.made}


def _unknown(old: State, sources: Sources) -> set[str]:
    return {path for path, places in _known(old, sources).items() if not places}


def _worse(then: int, now: int, lost: int) -> bool:
    """Whether fewer of the kept changes are found by more than a project loses as it grows, and by more than chance."""
    won = now - (then - lost)
    return then - now > GIVE * then and then - now >= CHANCE * math.sqrt(lost + won)


def _compared(root: Path, old: State, done: Replay, last: Replay) -> _Compared:
    """The kept changes `done` again, and the `last` ones, which tell whether what a tool wrote since comes up in searches."""
    sizes, silent = _sizes(root, done), _silent(done.sources)
    ceilings = _moved(root, old, dict(sorted(sizes.items())), done)
    broken = [{"kind": "size", "path": path, "text": f"{size:,} bytes; " + (f"it was kept at {ceilings[path]:,} and may pass that by {SLACK:.0%}" if path in ceilings else f"one read shows {ONE_READ:,}")}
              for path, size in sorted(sizes.items()) if path not in ceilings or size > ceilings[path] * (1 + SLACK)]
    unknown = _unknown(old, last.sources)
    for fix in _obstacles.worth(root, last, _obstacles.floods(last.sources, last.changes)) if unknown else ():
        if new := fix.hides & unknown:
            ways = _obstacles.hiding(fix)
            broken.append({"kind": "flood", "path": fix.path, "text": f"{_wording.plural(len(new), 'file')} that a tool wrote or that came from elsewhere, and searches bring up{_obstacles.unsigned(fix)}. "
                           f"Put {ways['line']} into .ignore" + (f" ({ways['but']} leaves one of those in searches)" if "but" in ways else "") + ", or keep what a tool wrote out of Git"} | ways)
    for kind, most in old.silent.items():
        mute = silent.get(kind, ([], 0))[0]
        if len(mute) > most:
            broken += [{"kind": "silent", "path": path, "text": "begin it with one sentence that says what it is for, as the other files here do"}
                       for path in _fell_silent(root, mute, done)[:len(mute) - most]]
    then, still = _then(old, done), done.score.within
    lost = [change.subject for change, found in zip(done.changes, done.found) if change.sha in old.found and not found.within]
    if _worse(then, still, len(lost)):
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


def _report(held: State, broken: list[dict[str, Any]], compared: dict[str, int] | None, sources: Sources) -> dict[str, Any]:
    return {"success": not broken, "file": FILE, "ceilings": {"sizes": len(held.sizes), "floods": len(held.floods), "silent": held.silent}, "since_kept": compared, "broken": broken,
            "not_looked_at": _leftovers.few([f"{path}: {why}" for path, why in sources.skipped.items()])}


def check(root: Path, most: int) -> dict[str, Any]:
    old = load(root)
    if old is None:
        raise ValueError(f"There is no {FILE} to check against. Write it once with agent-ready --keep, and commit it.")
    sources, history = _own_code.read(root), _past_changes.read(root)
    last, done = judged(root, sources, history, most=most if _unknown(old, sources) else 0, pinned=old.pinned)
    if done.history.shallow and old.pinned - {commit.sha[:12] for commit in done.history.commits}:
        raise ValueError(PARTIAL)
    count = len({*old.found, *old.missed})
    note = (f"Only {len(done.changes)} of {_wording.plural(count, 'kept change')} can still be compared: run agent-ready --keep, which takes newer ones." if count else
            "No past change was kept, so sizes and first lines are held, but not how code is found: run agent-ready --keep once some can be replayed.")
    return _report(old, _compared(root, old, done, last).broken, since(done, old), sources) | {"note": note if _faded(old, done) else ""}


def keep(root: Path, most: int) -> dict[str, Any]:
    """Write today's state down. Where there is one already, only what is lower takes its place."""
    old = load(root)
    last, kept = replay(root, most=most, pinned=old.pinned if old else ())
    if last.history.shallow and len(last.changes) < most:
        raise ValueError(PARTIAL)
    if last.sources.outside:
        raise ValueError(SPARSE.format(_wording.plural(len(last.sources.outside), "file")))
    if old is None:
        places = sorted(fix.path for fix in _obstacles.floods(last.sources, last.changes))
        silent = _spoken(last.sources, _silent(last.sources), {})
        held, broken, compared = State(dict(sorted(_sizes(root, last).items())), places, silent, *_results(last)), [], None
    else:
        now, compared = _compared(root, old, kept, last), since(kept, old)
        broken = now.broken
        # What was not read, such as a file that is closed to this user, keeps its ceiling.
        sizes = {path: min(size, now.sizes.get(path, size)) for path, size in now.ceilings.items() if path in now.sizes or path not in kept.sources.code}
        # A place that a search no longer sees is known no more, and a new one is not taken for granted, or it could never be told of.
        floods = sorted(set().union(*_known(old, last.sources).values()))
        silent = _spoken(kept.sources, now.silent, old.silent)
        # Changes that were lost stay on the list, or small losses would add up from one time to the next.
        renew = all(item["kind"] != "found" for item in broken) and (_faded(old, kept) or kept.score.within >= _then(old, kept))
        held = State(dict(sorted(sizes.items())), floods, silent, *(_results(last) if renew else (old.found, old.missed)))
    _storage.write_json(root / FILE, held.as_dict())
    return _report(held, broken, compared, last.sources) | {"success": True, "written": True}


def text(report: dict[str, Any]) -> list[str]:
    held, written = report["ceilings"], "written" in report
    lines = [f"Wrote {report['file']}: commit it." if written else "Nothing is past its ceiling." if report["success"] else "This makes the code harder to find:"]
    lines += ["These are above what was kept, and that was not raised:"] if written and report["broken"] else []
    lines += [f"  [{item['kind']}] {item['path']}{': ' if item['path'] else ''}{item['text']}" for item in report["broken"]]
    lines += [advice for kind, advice in ADVICE.items() if any(item["kind"] == kind for item in report["broken"])]
    if compared := report["since_kept"]:
        lines.append(f"Of {_wording.plural(compared['changes'], 'kept change')}, searches find {compared['now']} in time; it was {compared['then']}.")
    silent = "".join(f", {_wording.plural(count, f'{kind} file')} that say nothing about themselves" for kind, count in sorted(held["silent"].items()) if count)
    floods = f", {_wording.plural(held['floods'], 'place')} with generated files" if held["floods"] else ""
    lines.append(f"Held: {_wording.plural(held['sizes'], 'file')} of more than {ONE_READ:,} bytes{silent}{floods}.")
    return lines + [f"Not looked at: {gap}" for gap in report["not_looked_at"]] + ([note] if (note := report.get("note")) else [])
