"""Past changes of a project as requests: the words that asked for each, and where the lines it wrote stand today."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
import math
from pathlib import Path
import re

from ..changes import provenance as _provenance
from .code_search import MADE, Sources, count, is_code
from .request_words import asked

COMMITS = 3000  # How far back to read; some thousand hold the few hundred changes that can be judged.
FILES = 8  # A change to more code files than this asks for several places at once.
SWEEP = 20  # Files past which a commit says little about any of them.
KEPT_BY_ALL = .4  # The share of all changes that touches a file which only keeps books, such as a list of hashes.
SPREAD = 3  # Files past which a line says nothing about where it went.
LOG = ("-c", "core.quotePath=false", "-c", "diff.renames=true", "-c", "diff.renameLimit=2000", "log", "--no-ext-diff", "--no-textconv", "--no-color")
COMMIT = re.compile(r"\x1e([0-9a-f]{40,64})\x1f([^\x1f]*)\x1f([^\x1d]*)\x1d")
BOT = re.compile(r"\[bot\]|\b(?:dependabot|renovate|github-actions|greenkeeper|snyk)\b|[-_ ]bot$|^bot[-_ ]", re.IGNORECASE)
# Subjects that ask for no place in the code: releases, merges, reverts, other people's versions, work on something else than code, and work
# that says nothing about itself.
ROUTINE = re.compile(
    r"^\W*(?:(?:docs?|style|ci|tests?|build)(?:\([^)]*\))?!?:|merge\b|revert\b|bump\b|release\b|v?\d+\.\d+|version\b|prepare\b.*\brelease|wip\b|typos?\b|changelog\b|back-?port\b|cherry-?pick"
    r"|update (?:the )?(?:changelog|dependenc|lock|snapshots?|contributors|translations?)|(?:chore|build|fix)\((?:deps|release)[^)]*\)|deps?\b"
    r"|\[?automated|auto-?update|sync\b|(?:fix|apply|address)\w*\b.*\b(?:review|suggestions?|feedback|comments?)\b)"
    r"|\bbump(?:s|ing|ed)?\b.*\b(?:from|to) v?\d", re.IGNORECASE)


@dataclass(frozen=True)
class Commit:
    sha: str
    author: str
    subject: str
    files: tuple[tuple[str, str, str], ...]  # What Git says became of each, its name after the commit and the one it has now.

    @property
    def by_bot(self) -> bool:
        return bool(BOT.search(self.author))


@dataclass(frozen=True)
class Change:
    """A commit that can be replayed: what it asked for, and where to look for it today."""
    sha: str
    subject: str
    words: tuple[str, ...]
    right: dict[str, int]  # Each file it edited, and how many bytes into it the middle one of its lines stands.
    own: dict[str, Counter[str]]  # The words that its own lines brought to a file, which nobody could have searched for.
    absent: frozenset[str]  # Files it created, which were not there to be found.
    age: int  # How many commits are newer.


@dataclass
class History:
    commits: list[Commit]  # The newest first, without merges, since those repeat what their branches say.
    shallow: bool
    moved: dict[str, str]  # What a file is called now that had this name once.


def _log(root: Path, *args: str, data: bytes | None = None) -> bytes | None:
    """What `git log` says, or None where a partial clone left out the older versions of files that it needs."""
    try:
        return _provenance.git_bytes(root, *LOG, *args, data=data)
    except ValueError as exc:
        if "promisor" not in str(exc):
            raise
        return None


def read(root: Path, most: int = COMMITS) -> History:
    if _provenance.commit_id(root, "HEAD") is None:  # Nothing is committed yet.
        return History([], False, {})
    # A partial clone still knows the files that moved as they were.
    raw = next(filter(None, (_log(root, "-z", "--no-merges", moved, f"-{most}", "--name-status", "--format=%x1e%H%x1f%an%x1f%s%x1d", "HEAD") for moved in ("-M", "-M100%"))), b"")
    commits: list[Commit] = []
    waiting = _provenance.git(root, "diff", "-M", "--name-status", "-z", "--diff-filter=R", "HEAD", "--") or ""
    today = dict(zip(*[iter(waiting.split("\0")[at] for at in range(waiting.count("\0")) if at % 3)] * 2))  # So far only moves that are not committed.
    parts = COMMIT.split(raw.decode("utf-8", "replace"))[1:]
    for sha, author, subject, rest in zip(*(parts[at::4] for at in range(4))):
        names, files, moved = iter(rest.strip("\0\n").split("\0")), [], {}
        for status in filter(None, names):
            old = next(names, "")
            new = next(names, "") if status[0] in "RC" else old
            files.append((status[0], new, today.get(new, new)))
            if status[0] == "R":
                moved[old] = today.get(new, new)
        today |= moved
        commits.append(Commit(sha, author, subject, tuple(files)))
    shallow = (_provenance.git(root, "rev-parse", "--is-shallow-repository") or "").strip() == "true"
    return History(commits, shallow, today)


def _source(name: str) -> bool:
    return is_code(name) and not MADE.search(name)


def _bookkeeping(commits: Iterable[Commit]) -> set[str]:
    """Files that most changes touch whatever they are about."""
    changes = [{now for *_, now in commit.files if _source(now)} for commit in commits if len(commit.files) <= SWEEP]
    touched = Counter(name for names in changes for name in names)
    judged = sum(map(bool, changes))
    return {name for name, times in touched.items() if judged >= 20 and times > KEPT_BY_ALL * judged}


@dataclass(frozen=True)
class _Asking:
    """A commit that asks for something, with its words and the source files it touched."""
    age: int
    commit: Commit
    words: tuple[str, ...]
    files: list[tuple[str, str, str]]
    newest: bool  # Whether it counts among the last ones, or only because it is asked for by name.


def _asking(history: History, most: int, pinned: Collection[str], said: Mapping[str, str], left_out: Counter[str]) -> list[_Asking]:
    """The commits that can be replayed, the newest first."""
    books, seen, found = _bookkeeping(history.commits), set(), []
    for age, commit in enumerate(history.commits):
        kept, full = commit.sha[:12] in pinned, len(seen) >= most
        if full and not kept:
            continue
        files = [file for file in commit.files if file[0] != "D" and _source(file[1]) and file[2] not in books]
        words = asked(said.get(commit.sha[:12], commit.subject))
        why = ("made by a bot" if commit.by_bot else "a release, a merge or housekeeping" if ROUTINE.search(commit.subject)
               else "edits no code that was there before" if not any(status in "MR" for status, *_ in files)
               else f"touches more than {FILES} code files" if len(files) > FILES
               else "says too little to search for" if len(words) < 2 else "says the same as a newer one" if frozenset(words) in seen else "")
        if why and not full:
            left_out[why] += 1
        if not why or kept:
            found.append(_Asking(age, commit, words, files, not why and not full))
        if not why:
            seen.add(frozenset(words))
    return found


def _wrote(root: Path, commits: Iterable[Commit]) -> dict[str, dict[str, set[str]]]:
    """The lines each commit wrote to each file, as they are told apart: without the spaces around them, and only those that say something."""
    shas = "\n".join(commit.sha for commit in commits).encode()
    raw = _log(root, "--no-walk=unsorted", "--stdin", "-M", "-p", "--unified=0", "--format=%x1e%H", data=shas) if shas else b""
    if raw is None:
        raise ValueError("This partial clone lacks the older versions of files that past changes are read from. Fetch them once: git fetch --refetch --no-filter")
    wrote: dict[str, dict[str, set[str]]] = {}
    parts = re.split(r"(?m)^\x1e([0-9a-f]{40,64})$", raw.decode("utf-8", "replace"))[1:]
    for sha, body in zip(parts[::2], parts[1::2]):
        files, lines = wrote.setdefault(sha, {}), None
        for line in body.split("\n"):
            if line.startswith("+++ "):
                name = line[4:].rstrip("\t\r").strip('"')
                lines = files.setdefault(name[2:], set()) if name.startswith("b/") and _source(name) else None
            elif line.startswith("+") and lines is not None and telling(line := line[1:].strip()):
                lines.add(line)
    return wrote


def telling(line: str) -> bool:
    """Whether a line is particular enough to be followed to another file."""
    return len(line) >= 12 and len(re.findall(r"\w{2,}", line)) >= 2


def _standing(sources: Sources, wanted: set[str]) -> dict[str, list[tuple[str, int]]]:
    """Where each of these lines stands today: the file and the byte at which the line starts."""
    found: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for path, text in sources.code.items():
        at = 0
        for line in text.split("\n"):
            if (bare := line.strip()) in wanted:
                found[bare].append((path, at))
            at += len(line) + 1 if line.isascii() else len(line.encode()) + 1
    return found


def requests(root: Path, sources: Sources, history: History, *, most: int, pinned: Collection[str] = (),
             said: Mapping[str, str] = {}) -> tuple[list[Change], list[Change], Counter[str]]:
    """The last changes that can be judged, newest first, those `pinned` by the start of their names wherever they are, and why others were left
    out. What a change is asked for with is its subject, unless `said` holds something else."""
    left_out: Counter[str] = Counter()
    # Some lines are gone by now, and their changes with them, so look at more than are needed.
    asking = _asking(history, most * 2, pinned, said, left_out)
    wrote = _wrote(root, (item.commit for item in asking))
    standing = _standing(sources, {line for files in wrote.values() for lines in files.values() for line in lines})
    newest: list[Change] = []
    kept: list[Change] = []
    for item in asking:
        wanted = item.newest and len(newest) < most
        if not wanted and item.commit.sha[:12] not in pinned:
            continue
        lines = wrote.get(item.commit.sha, {})
        right = _right([(now, lines.get(new, set())) for status, new, now in item.files if status in "MR"], standing)
        right = {path: at for path, at in right.items() if path not in sources.made}
        if not right:
            left_out["what it wrote is gone, or a tool wrote it"] += wanted
            continue
        touched = {now for *_, now in item.files} | right.keys()
        own: dict[str, Counter[str]] = defaultdict(Counter)
        for line in set().union(*lines.values()):
            for path, _ in standing.get(line, ()):
                if path in touched:
                    own[path] += count(line, item.words)
        absent = frozenset(now for status, _, now in item.files if status in "AC") - right.keys()
        sha = item.commit.sha[:12]
        change = Change(sha, said.get(sha, item.commit.subject), item.words, right, dict(own), absent, item.age)
        if wanted:
            newest.append(change)
        if change.sha in pinned:
            kept.append(change)
    return newest, kept, +left_out


def _right(files: list[tuple[str, set[str]]], standing: dict[str, list[tuple[str, int]]]) -> dict[str, int]:
    """The files that hold what a change wrote to files that were there before, wherever that code went since, with its middle line in each."""
    found: dict[str, int] = {}
    for name, lines in files:
        places: dict[str, list[int]] = defaultdict(list)
        votes: Counter[str] = Counter()
        for line in lines:
            homes = {path for path, _ in standing.get(line, ())}
            if name in homes:
                homes = {name}
            if len(homes) <= SPREAD:
                votes.update(homes)
                for path, at in standing.get(line, ()):
                    if path in homes:
                        places[path].append(at)
        for path, count_ in votes.items():
            if count_ * 3 >= max(votes.values()):
                found[path] = sorted(places[path])[len(places[path]) // 2]
    return found


class Past:
    """What people called the things that older changes touched."""

    def __init__(self, history: History):
        self.commits = history.commits
        self.by_word: dict[str, list[int]] = defaultdict(list)
        for age, commit in enumerate(self.commits):
            for word in {*asked(commit.subject)} if len(commit.files) <= SWEEP and not commit.by_bot else ():
                self.by_word[word].append(age)

    def rarity(self, word: str) -> float:
        times = len(self.by_word.get(word, ()))
        return math.log(1 + (len(self.commits) - times + .5) / (times + .5))

    def alike(self, words: Iterable[str], newer: int = -1) -> dict[int, float]:
        """How much of what the words say each change asked for as well, from 0 to 1, among those older than one that has so many `newer` ones."""
        shared: Counter[int] = Counter()
        whole = 0.
        for word in words:
            weight = self.rarity(word)
            whole += weight
            ages = self.by_word.get(word, ())
            for age in ages[bisect_right(ages, newer):]:
                shared[age] += weight
        return {age: weight / whole for age, weight in shared.items()}

    def like(self, words: Iterable[str], newer: int = -1) -> dict[str, float]:
        """The files of those changes: the more alike and the fewer the files, the more it counts."""
        found: dict[str, float] = defaultdict(float)
        for age, share in self.alike(words, newer).items():
            files = self.commits[age].files
            for *_, path in files:
                found[path] += share ** 2 / math.sqrt(len(files))
        return found
