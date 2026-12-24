"""Which files of today are those that ceilings were written for, so that each keeps its own under another name."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
import json
from pathlib import Path

from ..changes import change_snapshot as _change_snapshot
from ..changes import provenance as _provenance
from . import own_code as _own_code
from .past_changes import History
from .replay import ONE_READ, Replay

SLACK = .05  # How far a file may pass the size it was kept at. Without it, every seventh to third commit in projects with such files would fail.
HALF = .5  # The share of their lines from which on two files are one. Git, too, then calls one of them the other after a move.
CROWD = 20  # Files past which a line that all of them hold, such as one of a licence, doesn't tell which of them another one is.


def look(root: Path, commit: str | None, names: Collection[str]) -> _change_snapshot.Look:
    """Which of these files stood in a commit, and what those held that can be read."""
    return _change_snapshot.look(root, commit, first=names, others=False) if commit else _change_snapshot.Look()


def held(seen: _change_snapshot.Look) -> dict[str, str]:
    return {path: _own_code.text_of(_own_code.plain(data)) for path, data in seen.texts.items()}


def when_written(root: Path, file: str) -> str | None:
    """The commit that last wrote a file, or the last one of all where none did yet."""
    return (_provenance.git(root, "log", "-1", "--format=%H", "--", file, check=False) or "").strip() or _provenance.commit_id(root, "HEAD")


def since(root: Path, commit: str | None) -> set[str]:
    return {*_provenance.git(root, "rev-list", f"{commit}..HEAD").split()} if commit else set()


def _sizes_in(text: str) -> dict[str, int]:
    """The ceilings that a version of their file holds, none where it doesn't read as one."""
    try:
        return dict(json.loads(text)["sizes"])
    except (KeyError, RecursionError, TypeError, ValueError):
        return {}


@dataclass
class _Then:
    """The state of the project that ceilings were written for, as far as Git knows."""
    commit: str | None
    was: dict[str, str]  # What the files with a ceiling held.
    sure: set[str]  # Those of them that had it. Another file may have had the name of one whose ceiling was written later.
    names: dict[str, str]  # What the files are called today that have another name now.


def _back_then(root: Path, file: str, sizes: Mapping[str, int], history: History) -> _Then:
    """The state that the `sizes` in a file were written for. That one may have been committed with a move, after one or not at all. So the last state
    counts in which the most of its files were just as long as they may be, and the most of them stood there."""
    last = _provenance.commit_id(root, "HEAD")
    committed = held(look(root, last, {file})).get(file) == _own_code.text_of(_own_code.plain((root / file).read_bytes()))
    at = when_written(root, file) if committed else last
    passed = since(root, at)

    def state(commit: str | None) -> tuple[dict[str, str], dict[str, int]]:
        seen = look(root, commit, {*sizes, file})
        return held(seen), {name: len(seen.texts.get(name, b"")) for name in seen.names & sizes.keys()}

    def right(here: Mapping[str, int]) -> set[str]:
        return {name for name, size in here.items() if sizes[name] <= size <= sizes[name] * (1 + SLACK)}

    was, stood = state(at)
    here, best, apart, there = dict(stood), (len(right(stood)), len(stood)), {*passed}, at
    if best < (len(sizes), len(sizes)):
        older = [commit for commit in history.commits if commit.sha not in passed and any(edit.old in sizes or edit.new in sizes for edit in commit.files)]
        blobs = sorted({edit.before for commit in older for edit in commit.files if edit.old in sizes})
        weighed = _provenance.git_bytes(root, "cat-file", "--batch-check=%(objectsize)", data="".join(f"{blob}\n" for blob in blobs).encode()).split(b"\n")
        size_of = {blob: int(size) if size.isdigit() else 0 for blob, size in zip(blobs, weighed)}
        for commit in older:
            for edit in commit.files:
                here.pop(edit.new, None)
            here |= {edit.old: size_of[edit.before] for edit in commit.files if edit.old in sizes and edit.status != "A"}
            passed.add(commit.sha)
            if (now := (len(right(here)), len(here))) > best:
                best, apart, there = now, {*passed}, _provenance.commit_id(root, f"{commit.sha}^")
        if there != at:
            was, stood = state(there)
    known = _sizes_in(was.pop(file, ""))
    return _Then(there, was, right(stood) | {name for name in stood if known.get(name) == sizes[name]}, history.renamed(apart))


def _lines(text: str) -> Counter[str]:
    """The lines of a file that say something."""
    return Counter(line.strip() for line in text.split("\n") if any(map(str.isalnum, line)))


def _alike(was: Mapping[str, str], today: Mapping[str, str]) -> dict[str, dict[str, float]]:
    """For each file of today those of then that are one with it, by the share of their lines that both have, the greatest first."""
    then = {name: _lines(text) for name, text in was.items()}
    holding: dict[str, list[str]] = defaultdict(list)
    for name, lines in then.items():
        for line in lines:
            holding[line].append(name)
    found = {}
    for path, text in today.items():
        lines = _lines(text)
        telling = [line for line in lines if len(holding.get(line, ())) <= CROWD]
        near = sorted({name for line in telling or lines for name in holding.get(line, ())})
        shares = {name: (lines & then[name]).total() / max(lines.total(), then[name].total()) for name in near}
        found[path] = {name: share for name, share in sorted(shares.items(), key=lambda one: -one[1]) if share >= HALF}
    return found


def _dealt(ways: Mapping[str, Iterable[str]]) -> dict[str, str]:
    """One of its `ways` for each file, no two of them the same, so that as many as possible have one and the first come before the others."""
    has: dict[str, str] = {}
    holder: dict[str, str] = {}
    for path in ways:
        came: dict[str, str] = {}
        asking, end = [path], None
        for one in asking:  # Whoever holds what this one needs may do with another.
            for name in ways[one] if end is None else ():
                if name not in came:
                    came[name] = one
                    if name not in holder:
                        end = name
                        break
                    asking.append(holder[name])
        while end is not None:
            one = holder[end] = came[end]
            end, has[one] = has.get(one), end
    return has


def names_then(root: Path, file: str, sizes: Mapping[str, int], now: Mapping[str, int], done: Replay) -> dict[str, str]:
    """The names under which the ceilings of today's files are kept, `sizes` in that `file`. Each of those that are too long `now` needs a ceiling for
    itself: that of its name, or of a file that it is one with by its text or, where no commit holds that, by its size."""
    sources, code = done.sources, done.sources.code
    if all(map(sources.there, sizes)) and all(size <= sizes.get(path, 0) * (1 + SLACK) for path, size in now.items()):
        return {name: name for name in sizes}
    then = _back_then(root, file, sizes, done.history)
    own: dict[str, str] = {}
    for name in (name for name in (*then.names, *sizes) if name in sizes):  # What was moved last has its name now, whatever else was called so.
        own.setdefault(then.names.get(name, name), name)
    alike = _alike(then.was, {path: code[path] for path in now if path in code})
    ways, likely = {}, {}
    for path in dict.fromkeys([*now, *(path for path in own if sources.there(path) and path not in code)]):
        mine, size, like = own.get(path), now.get(path, 0), alike.get(path, {})
        near = [name for name in sizes if then.sure.isdisjoint(like) and (name not in then.sure or path not in code) and abs(size - sizes[name]) <= SLACK * sizes[name]]
        same = path if path in sizes and path not in then.sure else None  # It may be the one that was kept so, whatever Git says came of that name.
        likely[path] = [name for name in dict.fromkeys([*([mine] if mine in like or path not in code else []), *like, mine, same, *near]) if name]
        # What still says the most of what it said under its name is no other file, however long it got.
        ways[path] = [name for name in likely[path] if size <= sizes[name] * (1 + SLACK) and (name in (mine, same) or mine not in like or size <= sizes[mine] * (1 + SLACK))]
    share = {path: max(alike[path].values(), default=0) if path in alike else 1 for path in ways}
    order = sorted(ways, key=lambda path: (-share[path], alike.get(path, {}).get(own.get(path), 0) < share[path], path not in sizes, path))
    has = _dealt({path: ways[path] for path in order})
    for path in order:  # What is past them all is held to the one that it would have had.
        if path not in has and (name := next((name for name in likely[path] if name not in has.values()), None)):
            has[path] = name
    left = [name for name in sizes if name not in then.sure and name not in has.values()]
    bare = {path: code[path] for path in order if path not in has and path in code and then.sure.isdisjoint(alike[path])}
    if left and bare and then.commit:  # No commit shows whose these ceilings are. A file that stood there under another name is not new, so one of them may be its own.
        big = [name for name, size in _own_code.committed(root, then.commit).items() if size > ONE_READ and _own_code.is_program(name)]
        before = _alike(held(look(root, then.commit, big)), bare)
        has |= _dealt({path: [name for name in left if now[path] <= sizes[name] * (1 + SLACK)] for path in bare if before[path]})
    return has
