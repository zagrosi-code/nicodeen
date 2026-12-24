"""What `agent-ready --keep` writes down and `--check` holds: ceilings that only fall, and past changes that have to stay as easy to find."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from ..changes import integrity as _integrity
from ..core import markdown as _markdown
from ..core import output as _output
from ..core import policy as _policy
from ..core import storage as _storage
from . import obstacles as _obstacles
from . import purpose as _purpose
from .code_search import Sources
from .past_changes import History
from .replay import ONE_READ, Replay, replay

FILE = f"{_policy.STATE_DIRS[0]}/agent-ready.json"
VERSION = 1  # Of the file and of the measure behind it: a search that ranks otherwise finds other changes.
SPEAKING, ENOUGH = .8, 10  # The share of a language's files that say what they are for, and their number, from which a new one has to as well.
SLACK = .05  # How far a file may pass the size it was kept at. Without it, every seventh to third commit in projects with such files would fail.
GIVE = .1  # The share of the kept changes that may be lost to a project that grows. Replays of 600 to 900 later commits lost up to 5%.
LEAST = 3  # As many may always be lost.


@dataclass
class State:
    """What there is to hold: the size of each file that is too big to read at once, the folders and files a tool wrote that searches come up with, the
    number of files in each language that say nothing about themselves, and which changes a search finds."""
    sizes: dict[str, int]
    floods: list[str]
    silent: dict[str, int]
    found: list[str]
    missed: list[str]
    version: int = VERSION

    def as_dict(self) -> dict[str, Any]:
        return {"version": self.version, "sizes": self.sizes, "floods": self.floods, "silent": self.silent, "found": " ".join(self.found), "missed": " ".join(self.missed)}


def load(root: Path) -> State | None:
    if not _storage.has_record(path := root / FILE):
        return None
    held = _storage.load_json(path)
    try:
        return State({str(name): int(size) for name, size in held["sizes"].items()}, [str(name) for name in held["floods"]],
                     {str(kind): int(count) for kind, count in held["silent"].items()}, held["found"].split(), held["missed"].split(), int(held["version"]))
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{FILE} does not read as --keep writes it ({exc!r}). Restore it from Git, or delete it and run agent-ready --keep.") from exc


def pinned(state: State | None) -> set[str]:
    """The changes that were kept, unless another version of the measure judged them."""
    return {*state.found, *state.missed} if state and state.version == VERSION else set()


def _silent(sources: Sources) -> dict[str, list[str]]:
    """The files that say nothing about themselves, in the languages where nearly all others do."""
    files: dict[str, list[str]] = {}
    for path in sources.code:
        if path not in sources.made and (kind := PurePosixPath(path).suffix) in _integrity.CODE_SUFFIXES:
            files.setdefault(kind, []).append(path)
    mute = {kind: [path for path in sorted(paths) if not _purpose.purpose(path, sources.code[path])] for kind, paths in files.items() if len(paths) >= ENOUGH}
    return {kind: paths for kind, paths in mute.items() if len(paths) <= (1 - SPEAKING) * len(files[kind])}


def _state(done: Replay) -> State:
    fixes = _obstacles.worth(done, _obstacles.floods(done.sources, done.changes))
    results = done.kept or {change.sha: found for change, found in zip(done.changes, done.found)}
    return State({place.path: place.size for place in done.search.places
                  if place.size > ONE_READ and place.path not in done.sources.made and PurePosixPath(place.path).suffix in _integrity.CODE_SUFFIXES},
                 sorted(fix.path for fix in fixes), {kind: len(paths) for kind, paths in _silent(done.sources).items()},
                 [sha for sha, found in results.items() if found.within], [sha for sha, found in results.items() if not found.within])


def _moved(old: State, now: State, history: History, names: Collection[str]) -> dict[str, int]:
    """The ceilings by the names their files have today. One that was moved without Git's knowledge is known by its own name."""
    held, gone = {}, {}
    for path, size in old.sizes.items():
        if path in names:
            held[path] = size
        elif (new := history.moved.get(path)) in names:
            held[new] = size
        else:
            gone[PurePosixPath(path).name] = size
    return {path: size for path in now.sizes if (size := gone.get(PurePosixPath(path).name)) and path not in held} | held


def _newest(paths: list[str], history: History) -> list[str]:
    """Files by when they came, those that are not committed yet first."""
    known = {name for commit in history.commits for *_, name in commit.files}
    born = {name: age for age, commit in enumerate(history.commits) for status, _, name in commit.files if status == "A"}
    return sorted(paths, key=lambda path: (born.get(path, len(history.commits) if path in known else -1), path))


def _broken(old: State, now: State, done: Replay, sizes: dict[str, int]) -> list[dict[str, str]]:
    broken = [{"kind": "size", "path": path, "text": f"{size:,} bytes; " + (f"it was kept at {sizes[path]:,} and may pass that by {SLACK:.0%}" if path in sizes else f"one read shows {ONE_READ:,}")}
              for path, size in sorted(now.sizes.items()) if path not in sizes or size > sizes[path] * (1 + SLACK)]
    broken += [{"kind": "flood", "path": path, "text": "a tool wrote this, or it comes from elsewhere, and searches come up with it: keep it out of Git, or name it in .ignore"}
               for path in now.floods if not path.startswith(tuple(old.floods))]
    for kind, paths in _silent(done.sources).items():
        broken += [{"kind": "silent", "path": path, "text": "begin it with one sentence that says what it is for, as the other files here do"}
                   for path in _newest(paths, done.history)[:max(0, len(paths) - old.silent.get(kind, len(paths)))]]
    then, still = sum(sha in done.kept for sha in old.found), sum(found.within for found in done.kept.values())
    if then - still > max(LEAST, GIVE * len(done.kept)):
        lost = [change.subject for change in done.changes if change.sha in old.found and not done.kept[change.sha].within]
        broken.append({"kind": "found", "path": "", "text": f"searches find {still} of {len(done.kept)} kept changes in time; it was {then}. Lost, for example: {_markdown.some(lost, 3)}"})
    return broken


def since(done: Replay, old: State | None) -> dict[str, int] | None:
    """How the changes that were kept come out today."""
    if not old or not done.kept:
        return None
    return {"changes": len(done.kept), "then": sum(sha in done.kept for sha in old.found), "now": sum(found.within for found in done.kept.values())}


def _report(old: State, done: Replay, broken: list[dict[str, str]]) -> dict[str, Any]:
    return {"success": not broken, "file": FILE, "ceilings": {"sizes": len(old.sizes), "floods": len(old.floods), "silent": old.silent}, "since_kept": since(done, old), "broken": broken}


def check(root: Path) -> dict[str, Any]:
    old = load(root)
    if old is None:
        raise ValueError(f"There is no {FILE} to check against. Write it once with agent-ready --keep, and commit it.")
    done = replay(root, most=0, pinned=pinned(old))
    gone = pinned(old) - {commit.sha[:12] for commit in done.history.commits}
    if gone and done.history.shallow:
        raise ValueError("This clone holds only a part of the history that the kept changes come from. In GitHub Actions give actions/checkout fetch-depth: 0; "
                         "elsewhere run git fetch --unshallow.")
    now = _state(done)
    report = _report(old, done, _broken(old, now, done, _moved(old, now, done.history, done.sources.names)))
    stale = old.version != VERSION or len(gone) > len(pinned(old)) / 2
    return report | {"note": "Only sizes and first lines were compared, because the kept changes no longer tell anything. Run agent-ready --keep." if stale else ""}


def keep(root: Path, most: int) -> dict[str, Any]:
    """Write today's state down. Where there is one already, only what is lower takes its place."""
    old = load(root)
    if old is None:
        done = replay(root, most=most)
        old, broken = _state(done), []
    else:
        done = replay(root, most=0, pinned=pinned(old))
        now = _state(done)
        sizes = _moved(old, now, done.history, done.sources.names)
        broken = _broken(old, now, done, sizes)
        old.sizes = {path: min(size, now.sizes[path]) for path, size in sizes.items() if path in now.sizes}
        old.floods = [path for path in old.floods if path in now.floods]
        old.silent |= {kind: min(count, old.silent.get(kind, count)) for kind, count in now.silent.items()}
        if not broken:
            newer = _state(replay(root, most=most))
            old.found, old.missed, old.version = newer.found, newer.missed, VERSION
    _storage.write_json(root / FILE, old.as_dict())
    return _report(old, done, broken) | {"success": True, "written": True}


def text(report: dict[str, Any]) -> list[str]:
    held, written = report["ceilings"], "written" in report
    lines = [f"Wrote {report['file']}: commit it." if written else "Nothing got harder to find." if report["success"] else "This makes the code harder to find:"]
    lines += ["These are above what was kept, and that was not raised:"] if written and report["broken"] else []
    lines += [f"  [{item['kind']}] {item['path']}{': ' if item['path'] else ''}{item['text']}" for item in report["broken"]]
    if any(item["kind"] == "size" for item in report["broken"]):
        lines.append(f"Split such a file: agent-ready --split FILE. Where it has to be so big, a person raises its number in {report['file']}.")
    if since_kept := report["since_kept"]:
        lines.append(f"Of {_output.plural(since_kept['changes'], 'kept change')}, searches find {since_kept['now']} in time; it was {since_kept['then']}.")
    silent = "".join(f", {_output.plural(count, f'{kind} file')} that say nothing about themselves" for kind, count in sorted(held["silent"].items()) if count)
    floods = f", {_output.plural(held['floods'], 'place')} with generated files" if held["floods"] else ""
    lines.append(f"Held: {_output.plural(held['sizes'], 'file')} of more than {ONE_READ:,} bytes{silent}{floods}.")
    return lines + ([note] if (note := report.get("note")) else [])
