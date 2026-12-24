"""Take back what an agent changed: saved states of a project's files, kept apart from its Git history.

A hook saves one before each prompt and before a shell command that can discard work; a build saves one after each
section. A state is a Git tree of the whole project in a repository of nicodeen's own, `nicodeen/undo` inside the
project's Git folder, or `.nicodeen/undo` in a project without Git, so the project's index, branches and history never
change. That repository holds all its content itself: the project's own Git drops what nothing there names.

Going back saves the present first, so it can be taken back too, and it never overwrites or removes a file whose
present content no state holds. What it cannot bring back, it names.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import cached_property
from itertools import pairwise, takewhile
from pathlib import Path
from typing import Any, NamedTuple

from ..changes import git_listing as _git_listing
from ..core import output as _output
from ..core import policy as _policy
from ..core import storage as _storage
from ..hooks import hook_calls as _hook_calls
from ..team.team_git import _REPOSITORY_ENV

FILE_LIMIT = 20 * 1024 * 1024  # A larger file is left out, and named.
IGNORED_LIMIT = 1024 * 1024  # Git-ignored files outside ignored folders, such as .env, are kept up to this size,
IGNORED_FILES = 200  # and up to this many, the smallest first.
KEEP, KEEP_DAYS = 200, 14
STORE_LIMIT = 1024 * 1024 * 1024  # Bytes that only states before the newest need; past it, the older half of them goes.
TIDY_EVERY = 20  # States between looks at those bytes.
# Content that nothing names stays for so long, as the finish check may have noted it for a turn; in a store that is full
# only as long as a save of another worktree, which may be about to name it, can take.
GRACE, FULL_GRACE = "1.day.ago", "15.minutes.ago"
LABEL, SHOWN, FIRST = 80, 12, 5
DIFF_LIMIT = 200_000
LOCK_SECONDS, GIT_SECONDS = 10.0, 120
CLOSED = re.compile("Operation not permitted|Permission denied|Read-only file system")
RESCUE = ("look for a lost file with undo find FILE, which reads Git's stashes and lost commits, the records of your sessions "
          "and your editor's history")
# What an undo leaves alone: nicodeen's hook state, and the host's settings, which hold its hooks and permissions.
_STATE = "|".join(map(re.escape, _policy.STATE_DIRS))
HOOK_STATE = re.compile(rf"(?:.*/)?(?:{_STATE})/(?:{'|'.join(map(re.escape, _policy.HOOK_FOLDERS))})/", re.I)
SETTINGS = re.compile(rf"(?:.*/)?(?:(?:{_STATE})/guardrails\.json|\.claude/settings(?:\.local)?\.json"
                      r"|\.codex/(?:hooks\.json|config\.toml))$", re.I)
# Dependencies and build output, for a project without Git, whose .gitignore files may not name them.
HEAVY = ("node_modules/", ".venv/", "venv/", "__pycache__/", ".next/", ".nuxt/", ".gradle/", "Pods/", ".tox/", ".DS_Store")
UNREADABLE = "unreadable"
IGNORED = "Git ignores it; name it with --path to undo it too"
# A shell command that can discard work, however it is spelled: `/bin/rm`, `\rm`, or inside `bash -c "…"`. A state costs
# little, so this errs towards saving. A word that also turns up in searches and messages counts only where a command starts.
_REST = r"(?>\\\n|'[^'\n]{0,300}'|\"[^\"\n]{0,300}\"|[^;&|\n]){0,300}?(?<![\w-])"  # The rest of a command, quoted text passed over.
_START = (r"(?:^|[;&|({`]|\s-\w*c\s+[\"']?|/c\s+[\"']?|\b(?:sudo|xargs|env|command|exec|npx|time|then|do|else)\s)[ \t]*"
          r"(?:[\w.~/-]*/|\\)?")
DISCARDS = re.compile("|".join((
    rf"\b(?:git|gh|hg|svn|jj)\b{_REST}(?:reset|checkout|restore|clean|stash|switch|rebase|merge|pull|cherry-pick|revert|am|apply"
    r"|rm|mv|update|purge|undo|abandon|bisect|gc|prune|reflog|filter-repo|filter-branch|read-tree|checkout-index|sparse-checkout"
    r"|worktree\s+(?:remove|move)|submodule\s+deinit)\b",
    r"(?<![\w.-])(?:rm|mv|cp|ln|dd|tee|srm|unlink|rmdir|shred|truncate|unzip|gunzip|gzip|rsync|rimraf|xcopy|robocopy"
    r"|(?:Remove|Move|Copy|Rename|Clear|New)-Item|(?:Clear|Set)-Content|Out-File)(?:\.exe)?(?![\w./=-])",
    rf"{_START}(?:del|erase|rd|ri|rni|mi|cpi|clc|copy|move|ren|rename|patch|install|trash|clean|reset|purge|wipe)(?:\.\w+)?(?![\w./=-])",
    rf"\b(?:npm|pnpm|yarn|bun|make|just|rake|cargo|gradlew?|mvn|go|rails)\b{_REST}(?:clean|reset|purge|wipe|nuke)\b",
    rf"\s-delete\b|\bg?(?:sed|perl|ruby|awk|yq)\b{_REST}-[a-zA-Z]*i",
    rf"\btar\b{_REST}(?:-?[a-zA-Z]*x|--extract|--get)|\b(?:curl|wget|sort)\b{_REST}-(?:[a-zA-Z]*o|-output)\b(?!\s*/dev/null)",
    r"rmtree|unlinkSync|rmSync|rmdirSync|writeFile|copyFile|renameSync|write_text|write_bytes|\.unlink\(|\bos\.(?:remove|rename|replace)"
    r"|\bshutil\.|\bFileUtils\b|\bopen\([^)\n]{0,200}[\"'][wx]b?\+?[\"']|\bIO\.(?:File|Directory)\]::",
    # A redirection that replaces a file, by any descriptor; not `>>`, an arrow, or one to another stream or nowhere.
    r"(?<![>=-])>(?![>=])(?:\||&(?![\d-]))?\s*(?!/dev/(?:null|stdout|stderr|tty|fd)|\$null|nul\b)[^\s&]")), re.I | re.M)
# Over the user's own: some would have Git miss changes, or write a link as a file.
GIT_SETTINGS = ("core.hooksPath=/dev/null", "core.fsmonitor=false", "core.splitIndex=false", "core.longpaths=true", "core.quotePath=false",
                "core.ignoreStat=false", "core.checkStat=default", "core.trustctime=true", "core.symlinks=true",
                "core.logAllRefUpdates=false", "log.showRoot=true", "log.showSignature=false")
# In the settings of a store, any section but those `git init` fills. Git runs the programs others name, such as filters and hooks.
OTHER_SETTINGS = re.compile(r"\[(?!(?:core|extensions|receive)\])", re.I)
LONG = 20_000  # A longer command writes files, as with a heredoc, so it is not searched.
REMOVED_WORKTREE = re.compile(r"\bworktree\s+remove\s+(?:-\S+\s+)*(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|\"')]+))")


class UndoError(ValueError):
    def __init__(self, code: str, message: str, **details: Any):
        super().__init__(message)
        self.code, self.details = code, details


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("undo", help="List a project's saved states, or put files back as one of them holds them.")
    actions = parser.add_subparsers(dest="undo_action", required=True)
    for action, text in (("list", "Show the saved states, newest first, and what changed after each."),
                         ("show", "Show what going back would change, without changing it."),
                         ("restore", "Save the present state, then put the files back."),
                         ("save", "Save the present state now.")):
        command = actions.add_parser(action, help=text)
        command.add_argument("--target-dir", default=".", help="The project folder; in a Git work tree, any folder of it.")
        command.set_defaults(func=invoke_command, handler=("undo.undo", "run"))
        if action == "save":
            command.add_argument("--label", default="", help="What the state is, for the list.")
        if action in ("show", "restore"):
            command.add_argument("id", nargs="?", type=int,
                                 help="A saved state from the list; by default, the start of the last turn that changed files.")
            command.add_argument("--passed", action="store_true",
                                 help="The newest saved state in which the finish check passed.")
            command.add_argument("--path", dest="only", action="append", default=[], metavar="PATH",
                                 help="Only this file or folder; repeat for more, each of which goes back to the last turn that "
                                      "changed it.")
        if action == "show":
            command.add_argument("--diff", action="store_true", help="Add the changes as a patch, to undo part of a file by hand.")
    from . import lost_files

    lost_files.add_command(actions, invoke_command)


# The store.

@dataclass(frozen=True)
class Store:
    """The saved states of one project: a Git work tree from its top, whichever folder of it was `asked` for, or a folder
    without Git. The worktrees of a repository share the objects, and each has its own index and list, under the name Git
    knows it by and the time it was made, so that they stay with a project that is moved or spelled another way, and not
    with a worktree that gets the name of one that is gone."""
    root: Path
    folder: Path
    in_git: bool
    asked: Path
    worktree: str = ""

    @property
    def key(self) -> str:
        return hashlib.sha256(os.fsencode(self.worktree)).hexdigest()[:16]

    @property
    def index(self) -> Path:
        return self.folder / f"index-{self.key}"

    @property
    def log(self) -> Path:
        return self.folder / f"states-{self.key}.json"

    @property
    def refs(self) -> str:
        return f"refs/undo/{self.key}"

    def git(self, *args: str, data: bytes | None = None, index: Path | None = None, **env: str) -> bytes:
        return _git(self.root, *args, data=data, env={**self.environment(index), **env})

    def word(self, *args: str, data: bytes | None = None, index: Path | None = None) -> str:
        return self.git(*args, data=data, index=index).decode("ascii").strip()

    def environment(self, index: Path | None = None) -> dict[str, str]:
        return {"GIT_DIR": str(self.folder), "GIT_WORK_TREE": str(self.root), "GIT_INDEX_FILE": str(index or self.index)}

    @cached_property
    def folds(self) -> bool:
        """Whether the disk takes names that differ only in letter case for one, as those of macOS and Windows do."""
        return os.path.lexists(self.root / (".GIT" if self.in_git else _policy.STATE_DIRS[0].upper()))

    def same(self, name: str) -> str:
        """A name as the disk compares it."""
        return _fold(name) if self.folds else name


def _fold(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _git(root: Path, *args: str, data: bytes | None = None, env: dict[str, str] | None = None,
         closed: list[str] | None = None) -> bytes:
    environment = {key: value for key, value in os.environ.items() if key not in _REPOSITORY_ENV}
    environment |= {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1", "LC_ALL": "C", **(env or {})}
    command = ["git", *(part for setting in GIT_SETTINGS for part in ("-c", setting)), *args]
    try:
        result = subprocess.run(command, cwd=root, env=environment, input=data, capture_output=True, timeout=GIT_SECONDS,
                                check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise UndoError("undo-needs-git", f"Undo keeps its states with Git, which did not run: {exc}") from exc
    if result.returncode:
        raise UndoError("undo-git-failed", result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed.")
    if closed is not None:
        closed.extend(_git_listing.closed(result.stderr))
    return result.stdout


def _asked(folder: str | os.PathLike[str], *args: str) -> str | None:
    """Git's answer about the repository that holds a folder, or None when there is none."""
    try:
        return os.fsdecode(_git(Path(folder), *args)).rstrip("\r\n")
    except UndoError as exc:
        if exc.code != "undo-git-failed":
            raise
        return None


def _names(data: bytes) -> list[str]:
    return [name for name in os.fsdecode(data).split("\0") if name]


def _lines(names: Iterable[str]) -> bytes:
    return os.fsencode("".join(f"{name}\0" for name in names))


def _above(name: str) -> Iterator[str]:
    """Each folder above a path, the nearest first."""
    while name := name.rstrip("/").rpartition("/")[0]:
        yield name


def _lineage(name: str) -> list[str]:
    return [name.rstrip("/"), *_above(name)]


def _folders(names: Iterable[str]) -> set[str]:
    """The folders among some paths and above them, each with a slash at the end."""
    nearest = {name[:name.rfind("/") + 1] for name in names}
    return {f"{folder}/" for name in nearest if name for folder in _lineage(name)}


def _located(target: str | os.PathLike[str]) -> Store:
    """Where the project's states are, or will be. A store that has settings undo did not make, or takes them from elsewhere,
    is refused: it may have come with the project's files."""
    store = _placed(target)
    config = store.folder / "config"
    if (config.is_file() and OTHER_SETTINGS.search(config.read_text(encoding="utf-8", errors="replace"))
            or any(os.path.lexists(store.folder / name) for name in ("commondir", "config.worktree"))):
        raise UndoError("undo-store-not-own", f"{store.folder} has settings that undo did not make, by which Git could run a program. "
                        "It may have come with the project. Move that folder aside, then run this again.")
    return store


def _placed(target: str | os.PathLike[str]) -> Store:
    """A Git work tree is saved from its top, so that going back covers all a turn changed, whichever folder was asked for.
    One its repository ignores keeps its states in its own state folder, as a folder without Git does, and goes on there
    when `git init` makes a repository of it."""
    asked = _storage.resolve_path(target)
    if not asked.is_dir():
        raise UndoError("undo-no-project", f"No project folder at {asked}.")
    no_projects = Path(asked.anchor), Path.home().resolve()
    if asked in no_projects:
        raise UndoError("undo-not-a-project", f"{asked} is not a project folder; pass one with --target-dir.")
    if _begun(own := _beside(asked, asked)):
        return own
    said = _asked(asked, "rev-parse", "--show-toplevel", "--git-common-dir", "--git-dir")
    if said is None:
        if _asked(asked, "rev-parse", "--git-dir") is not None:
            raise UndoError("undo-not-a-project", f"{asked} has a repository but no files of it; pass a checkout with --target-dir.")
        return own
    top, *folders = map(Path, said.split("\n"))
    if len(folders) != 2:
        raise UndoError("undo-not-a-project", f"Undo cannot save a project whose path holds a line break: {str(asked)!r}.")
    # A repository of the whole home folder, as some keep their settings in, is not the project either.
    if top in no_projects or not _storage.same_file(top, asked) and _asked(asked, "check-ignore", "--quiet", "--", ".") is not None:
        return own
    if _begun(earlier := _beside(top, asked)):
        return earlier
    common, git_folder = (asked / folder for folder in folders)  # The first relative to the folder, from older Git too.
    return Store(top, common.resolve() / "nicodeen/undo", True, asked, "" if _storage.same_file(common, git_folder) else
                 f"{git_folder.name} {(git_folder / 'commondir').stat().st_mtime_ns}")  # Git writes that file once.


def _beside(root: Path, asked: Path) -> Store:
    """The store of a project without Git."""
    return Store(root, root / _policy.STATE_DIRS[0] / "undo", False, asked)


def _begun(store: Store) -> bool:
    """Whether a store beside a project holds its states. One that Git tracks came with a clone, and all it takes in would
    go into the next commit."""
    return store.log.exists() and not _asked(store.root, "ls-files", "--cached", "--", f":(icase){_policy.STATE_DIRS[0]}/undo")


def find_store(target: str | os.PathLike[str]) -> Store | None:
    store = _located(target)
    return store if (store.folder / "HEAD").is_file() else None


def open_store(target: str | os.PathLike[str]) -> Store:
    """The project's store, made when missing."""
    store = _located(target)
    folder = store.folder
    if not store.in_git:
        _storage.ignored_folder(str(folder.parent), folder.name)
    with _storage.file_lock(folder / "store", LOCK_SECONDS):  # Every worktree uses it, and several may begin at once.
        if (folder / "HEAD").is_file():
            return store
        if os.name == "posix":
            folder.chmod(0o700)  # States may hold ignored files, such as .env.
        (folder / "info").mkdir(exist_ok=True)
        # The last word on conversions: every file is stored as its bytes stand on disk.
        (folder / "info/attributes").write_text("* -text -ident -filter -working-tree-encoding\n", encoding="utf-8")
        if not store.in_git:
            (folder / "info/exclude").write_text("".join(f"{name}\n" for name in HEAVY), encoding="utf-8")
        hashing = store.in_git and _asked(store.root, "rev-parse", "--show-object-format") or "sha1"
        # Last, as its HEAD marks a store as whole.
        _git(store.root, "init", "--quiet", "--template=", f"--object-format={hashing}",
             env={"GIT_DIR": str(folder), "GIT_DEFAULT_REF_FORMAT": "files"})
        store.git("config", "core.bare", "false")
        return store


def _stock(store: Store, present: set[str]) -> None:
    """Copy what the project's Git holds of the files present into the store, as one pack: writing them one by one would
    take the first save several times as long, and twice the space."""
    objects = store.in_git and _asked(store.root, "rev-parse", "--git-path", "objects")
    lent = {"GIT_ALTERNATE_OBJECT_DIRECTORIES": str((store.root / objects).resolve())} if objects else {}
    if not lent or os.pathsep in lent["GIT_ALTERNATE_OBJECT_DIRECTORIES"]:
        return
    there = {*present, *(folder for name in present for folder in _above(name))}  # A sparse checkout has few of them.
    with suppress(UndoError):  # What cannot be copied, the save writes itself.
        rows = _names(_git(store.root, "ls-files", "--stage", "-z")) + (
            _asked(store.root, "ls-tree", "-r", "-d", "-z", "HEAD") or "").split("\0")
        wanted = {max(said.split(" "), key=len) for said, _, name in (row.partition("\t") for row in rows) if name in there}
        # Asked for objects it lacks, Git looks everywhere anew for each, so it lists what it has instead.
        wanted -= {*store.git("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").decode("ascii").split()}
        if copied := [name for name, size in _sizes(store.git, wanted, **lent).items() if size <= FILE_LIMIT]:
            store.git("pack-objects", "--quiet", "--window=0", str(store.folder / "objects/pack/pack"),
                      data="".join(f"{name}\n" for name in copied).encode("ascii"), **lent)


def _sizes(git: Callable[..., bytes], objects: Iterable[str], what: str = "objectsize", **env: str) -> dict[str, int]:
    """The size of each object, by the name asked for; one the repository lacks has none."""
    objects = list(objects)
    said = git("cat-file", f"--batch-check=%({what})", data=os.fsencode("".join(f"{name}\n" for name in objects)), **env)
    return {name: int(size) for name, size in zip(objects, said.splitlines()) if size.isdigit()}


def blob_id(data: bytes, like: str) -> str:
    """Git's name for content, in the hash that made the name `like`."""
    named = hashlib.new("sha1" if len(like) == 40 else "sha256", b"blob %d\0" % len(data), usedforsecurity=False)
    named.update(data)
    return named.hexdigest()


def _name(store: Store, reference: str, tree: str) -> None:
    """Have a reference keep a tree. This process holds the list's own lock, so one on the reference is of a killed run."""
    with suppress(OSError):
        (store.folder / f"{reference}.lock").unlink()
    store.git("update-ref", reference, tree)


def _forget(store: Store, below: str, keep: Iterable[str] = ()) -> None:
    """Drop the references below a name, but for those to keep."""
    gone = [name for name in store.git("for-each-ref", "--format=%(refname)", below).decode("ascii").split() if name not in keep]
    lock = store.folder / "packed-refs.lock"
    with suppress(OSError):  # Every worktree uses this one: a live command that holds it ends within the time limit.
        if time.time() - lock.stat().st_mtime > GIT_SECONDS:
            lock.unlink()
    store.git("update-ref", "--stdin", data="".join(f"delete {name}\n" for name in gone).encode("ascii"))


@contextmanager
def _scratch(store: Store) -> Iterator[Path]:
    """The path of an index for one step, in a folder of its own: a Git command that outlives a killed run writes nowhere
    else. What such runs left goes, but for those that keep another index and hold another lock, as the finish check does."""
    for left in store.folder.glob(f"scratch-{store.index.name}.*"):
        shutil.rmtree(left, ignore_errors=True)
    folder = tempfile.mkdtemp(prefix=f"scratch-{store.index.name}.", dir=store.folder)
    try:
        yield Path(folder, "index")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# Saving.

class Entry(NamedTuple):
    """What Git's tree says of a file: its mode, and the name of its content."""
    mode: str
    blob: str

    @property
    def content(self) -> tuple[bool, str]:
        """Whether it is a link, and the name."""
        return self.mode == "120000", self.blob


class Folders:
    """What the project's folders hold, as the disk spells it, each read once."""

    def __init__(self, root: Path):
        self.root = root
        self.read: dict[str, dict[str, bool] | None] = {}
        self.folded: dict[str, dict[str, str]] = {}
        self.known = {"": ""}

    def entries(self, folder: str) -> dict[str, bool] | None:
        """The names in a folder, each with whether it is a folder too; None when it cannot be read."""
        if folder not in self.read:
            try:
                with os.scandir(self.root / folder) as listing:
                    self.read[folder] = {entry.name: entry.is_dir(follow_symlinks=False) for entry in listing}
            except OSError:
                self.read[folder] = None
        return self.read[folder]

    def spelled(self, name: str) -> str:
        """The path of something that is there, as the disk spells it. Where a disk takes names in another letter case,
        or with accents written another way, for the same, Git lists a file renamed that way under its old name, or
        under both."""
        above, _, last = name.rpartition("/")
        if above not in self.known:
            self.known[above] = self.spelled(above)
        folder = self.known[above]
        entries = self.entries(folder) or {}
        if last not in entries:
            if folder not in self.folded:
                self.folded[folder] = {_fold(entry): entry for entry in entries}
            last = self.folded[folder].get(_fold(last), last)
        return f"{folder}/{last}" if folder else last

    def empty(self, listed: Iterable[str]) -> list[str]:
        """The folders that hold nothing at all, which Git passes over; `listed` is what it did not."""
        listed = {name.rstrip("/") for name in listed}
        holding = {"", *(folder for name in listed for folder in _above(name))}
        waiting, found = list(holding), []
        while waiting:
            folder = waiting.pop()
            entries = self.entries(folder)
            if folder and entries == {}:
                found.append(f"{folder}/")
            for name in (name for name, is_folder in (entries or {}).items() if is_folder and name != ".git"):
                path = f"{folder}/{name}" if folder else name
                if path not in holding and path not in listed and not _storage.linked(self.root / path):
                    waiting.append(path)
        return sorted(found)


def _listed(store: Store) -> tuple[dict[str, bool], list[str], list[str]]:
    """The project's files as its Git sees them, tracked or not ignored, each with whether it is a repository of its own;
    its ignored paths, a folder as one; and the folders Git could not open."""
    closed: list[str] = []
    # Without a repository, one with no index lists every file as untracked, by the project's own ignore files.
    env = None if store.in_git else store.environment(store.folder / "no-index")

    # A repository that came from another disk may take two names for one that are two files here.
    apart = () if store.folds else ("-c", "core.ignorecase=false")

    def listing(*args: str) -> list[str]:
        return _names(_git(store.root, *apart, "ls-files", "-z", *args, "--exclude-standard", env=env, closed=closed))

    files = {}
    for entry in listing("-t", "--stage", "--cached", "--others"):
        if entry.startswith("? "):
            files[entry[2:]] = entry.endswith("/")
        else:
            said, _, name = entry.partition("\t")
            files[name] = said.split(" ")[1] == "160000"
    ignored = listing("--others", "--ignored", "--directory")
    # A folder that holds only ignored files, but is not ignored itself, comes before each of them.
    ignored = [name for name, after in pairwise([*ignored, ""]) if name != "./" and not (name.endswith("/") and after.startswith(name))]
    if "." in closed:
        raise UndoError("undo-closed-folder", f"{store.root} cannot be listed; make it readable.")
    return files, ignored, closed


def _scan(store: Store, barred: dict[str, str] | None = None) -> tuple[list[str], dict[str, Any]]:
    """The paths a state takes in, and its facts: `ignored`, those of them that Git ignores; `left_out`, the others, with
    why, and `stamps`, the size and time of each of those that is a file; `modes`, the permissions of files and folders, of
    which Git keeps two; and `empty`, the folders that hold nothing. What is `barred` is left out for the reason given."""
    files, ignored, closed = _listed(store)
    disk, links, hidden, top = Folders(store.root), {"": False}, set(ignored), f"{store.root}{os.sep}"
    left_out = dict.fromkeys(closed, UNREADABLE)
    seen: dict[str, os.stat_result] = {}
    small: list[tuple[int, str]] = []
    replaced: set[str] = set()
    for name in (*files, *ignored):
        if HOOK_STATE.match(name):
            continue
        try:
            # Git still tracks a file whose folder became a link; what stands there belongs elsewhere.
            if _through_link(store, name.rstrip("/").rpartition("/")[0], links):
                continue
            info = os.lstat(top + name)
        except (FileNotFoundError, NotADirectoryError):
            continue  # Tracked and deleted: the state does not hold it.
        except OSError:  # In a folder closed to this user, so nobody can tell what is there.
            left_out[next((f"{folder}/" for folder in _above(name) if os.path.lexists(top + folder)), name)] = UNREADABLE
            continue
        is_folder = stat.S_ISDIR(info.st_mode)
        if is_folder and not files.get(name, True):
            replaced.add(name)  # Tracked as a file: Git lists what the folder in its place holds, if anything.
            continue
        spelled = disk.spelled(name.rstrip("/")) + ("/" if is_folder else "")
        if spelled in seen:
            continue
        seen[spelled] = info
        why = barred and next((barred[part] for part in map(store.same, _lineage(spelled)) if part in barred), None)
        if why := why or _left_out(top + spelled, spelled, info, name in hidden):
            left_out[spelled] = why
        elif name in hidden:
            small.append((info.st_size, spelled))
    for _, name in sorted(small)[IGNORED_FILES:]:
        left_out[name] = f"ignored by Git, beyond the {IGNORED_FILES} smallest"
    taken, modes = [name for name in seen if name not in left_out], {}
    empty = disk.empty(name for name in (*files, *ignored, *left_out) if name not in replaced)
    if os.name == "posix":
        modes = {name: stat.S_IMODE(seen[name].st_mode) for name in taken if stat.S_ISREG(seen[name].st_mode)}
        for folder in _folders((*taken, *empty)):
            with suppress(OSError):  # Gone meanwhile.
                modes[folder] = stat.S_IMODE(os.lstat(top + folder).st_mode)
    return taken, {"ignored": sorted(name for _, name in small if name not in left_out), "left_out": left_out,
                   "stamps": {name: [seen[name].st_size, seen[name].st_mtime_ns] for name in left_out
                              if name in seen and not name.endswith("/")},
                   "modes": _permissions(modes), "empty": empty}


def _left_out(path: str, name: str, info: os.stat_result, hidden: bool) -> str | None:
    """Why a state does not take a path in, or None when it does."""
    if SETTINGS.match(name):
        return "settings of the agent, which undo leaves alone"
    if stat.S_ISDIR(info.st_mode):
        return "a folder Git ignores" if hidden else "a repository of its own"
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
        return "not a regular file"
    if info.st_size > FILE_LIMIT:
        return f"over {FILE_LIMIT // 1024 // 1024} MB"
    if hidden and info.st_size > IGNORED_LIMIT:
        return f"ignored by Git and over {IGNORED_LIMIT // 1024 // 1024} MB"
    # Asking costs more than all else here, so only where not everyone may read; `_observe` finds the rest.
    if stat.S_ISREG(info.st_mode) and info.st_mode & 0o444 != 0o444 and not os.access(path, os.R_OK):
        return UNREADABLE
    return None


def _through_link(store: Store, folder: str, links: dict[str, bool]) -> bool:
    if folder not in links:
        links[folder] = _through_link(store, folder.rpartition("/")[0], links) or _storage.linked(store.root / folder)
    return links[folder]


def _permissions(found: dict[str, int]) -> dict[str, Any]:
    """The permissions: the `usual` ones of a plain and of a runnable file, which Git tells apart, and of a folder, and the
    `other` ones by path."""
    kinds = {name: 2 if name.endswith("/") else mode & 0o100 != 0 for name, mode in found.items()}
    usual = []
    for kind in range(3):
        common = Counter(mode for name, mode in found.items() if kinds[name] == kind).most_common(1)
        usual.append(common[0][0] if common else None)
    return {"usual": usual, "other": {name: mode for name, mode in found.items() if mode != usual[kinds[name]]}}


def _tree(store: Store, taken: list[str]) -> str:
    """The files as a Git tree. The index stays between states, so Git rereads only files that changed since."""
    present = set(taken)
    with _scratch(store) as index:
        if store.index.exists():
            shutil.copy2(store.index, index)  # With its time, by which Git tells which files may have changed as it read them.
            if gone := [name for name in _names(store.git("ls-files", "-z", index=index)) if name not in present]:
                # First, so that a file can take the place of a folder.
                store.git("update-index", "--force-remove", "-z", "--stdin", data=_lines(gone), index=index)
        else:
            _stock(store, present)
        store.git("update-index", "--add", "--remove", "--replace", "-z", "--stdin", data=_lines(taken), index=index)
        tree = store.word("write-tree", index=index)
        # So that tidying another worktree's states leaves the content this index goes by.
        _name(store, f"refs/present/{store.index.name}", tree)
        if index.exists():
            os.replace(index, store.index)
    return tree


def _observe(store: Store, left_out: dict[str, str] | None = None) -> tuple[str, dict[str, Any]]:
    """The present state's tree, and its facts as `_scan` gives them; what an earlier run `left_out` stays so."""
    barred = {store.same(name.rstrip("/")): why for name, why in (left_out or {}).items()}
    for tries_left in (2, 1, 0):
        taken, facts = _scan(store, barred)
        try:
            return _tree(store, taken), facts
        except UndoError as exc:
            # Only reading a file shows that another program keeps it to itself, as one can on Windows.
            locked = {name for name in taken if not _opens(store.root / name)} if exc.code == "undo-git-failed" else set()
            if not tries_left or not locked and (exc.code != "undo-git-failed" or CLOSED.search(str(exc))):
                raise
            barred |= {store.same(name): UNREADABLE for name in locked}
            if not locked:  # A file changed while Git read it, or the index goes by content that is gone: read everything anew.
                store.index.unlink(missing_ok=True)
    raise AssertionError("unreachable")


def _opens(path: Path) -> bool:
    try:
        if not path.is_symlink():
            path.open("rb").close()
    except FileNotFoundError:
        pass  # Deleted meanwhile, which is no reason to leave it out.
    except OSError:
        return False
    return True


def _label(text: str) -> str:
    from ..core.redaction import redact

    line = " ".join(redact(next((line for line in text.splitlines() if line.strip()), "")).split())
    return line if len(line) <= LABEL else line[:LABEL - 1].rstrip() + "…"


def _states(store: Store) -> dict[str, Any]:
    return _load(store.log) if store.log.exists() else {"version": 1, "root": str(store.root), "next": 1, "states": []}


def _load(log: Path) -> dict[str, Any]:
    saved = _storage.load_json(log)
    if not isinstance(saved, dict) or saved.get("version") != 1 or not isinstance(saved.get("states"), list):
        raise UndoError("undo-list-unreadable", f"{log} is not a list of saved states; move it aside to start again.")
    return saved


def _facts(store: Store, state: dict[str, Any]) -> dict[str, Any]:
    return json.loads(store.git("cat-file", "blob", state["facts"]))


def _holds_all(store: Store, state: dict[str, Any], tree: str, facts: dict[str, Any]) -> bool:
    """Whether a state is of the same files. One left out may be written to all the time, as a log is."""
    try:
        return state["tree"] == tree and {**_facts(store, state), "stamps": None} == {**facts, "stamps": None}
    except UndoError:
        return False  # What it said of them is lost.


def _save(store: Store, saved: dict[str, Any], kind: str, label: str = "", session: str | None = None,
          present: tuple[str, dict[str, Any]] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Save the present state and return it with its facts. A state that holds the same files stands for a command or
    for the present before going back, and a turn that changed nothing gives its place to the session's next one. The caller
    holds the lock."""
    tree, facts = present or _observe(store)
    states, number = saved["states"], saved["next"]
    alike = takewhile(lambda state: _holds_all(store, state, tree, facts), reversed(states))
    if kind in ("command", "undo") and (latest := next(alike, None)):
        return latest, facts
    if kind == "turn":  # Other sessions' turns may stand between its own two.
        for state in [state for place, state in enumerate(alike) if
                      (state["kind"], state["session"]) == ("turn", session) or state["kind"] == "command" and not place]:
            number = state["id"] if state is states[-1] else number
            states.remove(state)
    said = store.word("hash-object", "-w", "--stdin", data=json.dumps(facts, sort_keys=True).encode())
    _name(store, f"{store.refs}/{number}", store.word("mktree", data=f"100644 blob {said}\tfacts\n040000 tree {tree}\tfiles\n".encode()))
    state = {"id": number, "at": _storage.now_iso(), "kind": kind, "label": _label(label), "session": session, "head": _head(store),
             "tree": tree, "facts": said}
    states.append(state)
    saved |= {"next": max(saved["next"], number + 1), "root": str(store.root)}  # A project that moved takes its states along.
    _storage.write_json(store.log, saved)
    return state, facts


def _head(store: Store) -> str | None:
    return _asked(store.root, "rev-parse", "--verify", "--quiet", "HEAD") or None


def _tidy(store: Store, saved: dict[str, Any]) -> None:
    """Drop states past the limits, with the content only they held; failing to is no reason to fail a save. The newest
    stays, and so do those of an undo that has not finished."""
    states, newest, stopped = saved["states"], saved["states"][-1], _stopped(saved)
    oldest = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    recent = {state["id"] for state in states if datetime.fromisoformat(state["at"]) >= oldest}
    spared = {newest["id"], stopped.get("first"), *(goal for goal, _ in stopped.get("picks", ())),
              *(state["id"] for state in states if state["kind"] == "aside" and state["id"] in recent)}  # Only they hold that work.
    keep = [state for number, state in enumerate(states, KEEP - len(states))
            if state["id"] in spared or number >= 0 and state["id"] in recent]
    try:
        full = newest["id"] % TIDY_EVERY == 0 and _older(store, newest) > STORE_LIMIT
        if full:
            keep = [state for number, state in enumerate(keep) if state["id"] in spared or number >= len(keep) // 2]
        dropped = len(keep) < len(states)
        due = full or (dropped or saved.get("waste")) and time.time() - saved.get("pruned", 0) > 86400
        if not dropped and not due:
            return
        # Git keeps what looks recent, so the content dropped now may only go with the next day's.
        saved |= {"states": keep, "waste": dropped, **({"pruned": int(time.time())} if due else {})}
        _storage.write_json(store.log, saved)
        _forget(store, store.refs, {f"{store.refs}/{state['id']}" for state in keep})
        if due:
            _forget_removed(store)
            store.git("gc", "--quiet", f"--prune={FULL_GRACE if full else GRACE}")
    except (OSError, ValueError) as exc:
        print(f"{_policy.PRODUCT}: older saved states were not tidied: {exc}", file=sys.stderr)


def _older(store: Store, newest: dict[str, Any]) -> int:
    """The bytes the store holds only for the states before the newest."""
    said = store.git("rev-list", "--objects", f"--glob={store.refs}/*", "--not", f"{store.refs}/{newest['id']}")
    return sum(_sizes(store.git, {line.split(b" ")[0].decode("ascii") for line in said.splitlines()}, "objectsize:disk").values())


def there(log: Path, root: str) -> bool:
    """Whether the project of a list is still where it says, and not a worktree made since in the same place."""
    try:
        return _placed(root).log == log
    except UndoError as exc:
        if exc.code == "undo-needs-git":
            raise
        return False


def _forget_removed(store: Store) -> None:
    """Drop what is left of each worktree that has been gone for longer than states are kept."""
    for log in store.folder.glob("states-*.json"):
        if log == store.log or time.time() - log.stat().st_mtime < KEEP_DAYS * 86400 or there(log, _load(log)["root"]):
            continue
        key = log.stem.removeprefix("states-")
        for below in (f"refs/undo/{key}", f"refs/present/index-{key}*"):
            _forget(store, below)
        for left in store.folder.glob(f"*-{key}*"):
            shutil.rmtree(left) if left.is_dir() else left.unlink(missing_ok=True)


def save(target: str | os.PathLike[str], kind: str, label: str = "",
         session: str | None = None) -> tuple[dict[str, Any], dict[str, Any], Store]:
    store = open_store(target)
    with _storage.file_lock(store.log, LOCK_SECONDS):
        saved = _states(store)
        state, facts = _save(store, saved, kind, label, session)
        _tidy(store, saved)
        return state, facts, store


# Going back.

class Change(NamedTuple):
    """What going back does to a path that differs, and Git's entry for it now and then, None where it is not there."""
    verb: str
    now: Entry | None
    then: Entry | None


@dataclass
class Plan:
    """What going back does. A folder, which holds nothing, is named with a slash at the end."""
    does: dict[str, str] = field(default_factory=dict)  # `changed`, `back` or `removed`, by path.
    now: dict[str, Entry] = field(default_factory=dict)  # The content it takes away,
    then: dict[str, Entry] = field(default_factory=dict)  # and the content it writes.
    modes: dict[str, int] = field(default_factory=dict)  # The permissions it sets.
    kept: dict[str, str] = field(default_factory=dict)  # Why each other path that differs stays as it is.
    ignored: set[str] = field(default_factory=set)  # The files Git ignores.
    stays: set[str] = field(default_factory=set)  # The folders that were there with nothing in them.

    def add(self, other: Plan) -> None:
        for mine, theirs in zip(vars(self).values(), vars(other).values()):
            mine.update(theirs)


@dataclass
class Present:
    """The project as it stands, and how each saved state differs from it."""
    store: Store
    tree: str
    facts: dict[str, Any]
    changed: dict[str, dict[str, Change]] = field(default_factory=dict)
    planned: dict[tuple[int, tuple[str, ...]], Plan] = field(default_factory=dict)
    read: dict[str, tuple[bool, str] | None] = field(default_factory=dict)

    @cached_property
    def entries(self) -> dict[str, Entry]:
        return _entries(self.store, self.tree)

    @cached_property
    def folders(self) -> set[str]:
        return _folders((*self.entries, *self.facts["empty"]))

    def changes(self, tree: str) -> dict[str, Change]:
        if tree not in self.changed:
            self.changed[tree] = _changes(self.store, self.tree, tree)
        return self.changed[tree]

    def holds(self, name: str, entry: Entry) -> bool:
        """Whether a path that was left out stands as an entry has it."""
        if name not in self.read:
            self.read[name] = _standing(self.store.root / name, entry.blob)
        return self.read[name] == entry.content

    def plan(self, state: dict[str, Any], names: Iterable[str] = ()) -> Plan:
        key = state["id"], tuple(names)
        if key not in self.planned:
            self.planned[key] = _plan(self, state, key[1])
        return self.planned[key]


def _entries(store: Store, tree: str) -> dict[str, Entry]:
    rows = (row.split("\t", 1) for row in _names(store.git("ls-tree", "-r", "-z", tree)))
    return {name: Entry(*said.split(" ")[::2]) for said, name in rows}


def _changes(store: Store, now: str, then: str) -> dict[str, Change]:
    raw = _names(store.git("diff-tree", "-r", "-z", "--raw", "--no-abbrev", "--no-renames", now, then)) if now != then else []
    found = {}
    for said, name in zip(raw[::2], raw[1::2]):
        mode, mode_then, blob, blob_then, status = said[1:].split(" ")
        verb = {"A": "back", "D": "removed"}.get(status, "changed")
        found[name] = Change(verb, None if verb == "back" else Entry(mode, blob), None if verb == "removed" else Entry(mode_then, blob_then))
    return found


def _plan(present: Present, state: dict[str, Any], names: tuple[str, ...]) -> Plan:
    """What going back to `state` would do. A path stays as it is where its present content is not saved, where the state
    could not tell whether it was there, or where Git ignores it and nobody named it."""
    store, now, then = present.store, present.facts, _facts(present.store, state)
    changes = present.changes(state["tree"])
    asked = {store.same(name) for name in names}
    unsaved_then, unsaved = ({name.rstrip("/"): why for name, why in facts["left_out"].items()} for facts in (then, now))
    plan = Plan(ignored={*then["ignored"], *now["ignored"]}, stays={name.rstrip("/") for name in then["empty"]})

    def covered(name: str) -> bool:
        return not asked or any(store.same(part) in asked for part in _lineage(name))

    def shut(name: str) -> bool:
        return any(unsaved.get(folder) == UNREADABLE for folder in _above(name))

    for name, change in changes.items():
        if not covered(name):
            continue
        if change.verb == "removed" and (why := next((unsaved_then[part] for part in _lineage(name) if part in unsaved_then), None)):
            plan.kept[name] = f"perhaps there then, but not saved: {why}"
        elif change.verb != "back" and name in plan.ignored and not names:
            plan.kept[name] = IGNORED
        else:
            plan.does[name] = change.verb
    leaving: dict[str, set[str]] = {}
    for name in (name for name, verb in plan.does.items() if verb == "removed"):
        leaving.setdefault(_fold(name), set()).add(name)
    for name in then["empty"]:
        if covered(name) and (not os.path.lexists(store.root / name.rstrip("/")) or name.rstrip("/") in plan.does):
            plan.does[name] = "back"
    for name in [name for name, verb in plan.does.items() if verb == "back"]:
        if why := _in_the_way(store, name.rstrip("/"), leaving, unsaved):
            del plan.does[name]
            if name not in changes or not present.holds(name, changes[name].then):
                plan.kept[name] = why
    for name, change in changes.items():
        if name not in plan.does:
            continue
        if change.now:
            plan.now[name] = change.now
        if change.then:
            plan.then[name] = change.then
            if (mode := _mode(then, name, change.then)) is not None:
                plan.modes[name] = mode
    links = {"": False}
    for folder in _folders(name for name, verb in plan.does.items() if verb != "removed") - present.folders:
        made = _through_link(store, folder.rstrip("/"), links) or not (store.root / folder).is_dir()
        if made and (mode := _mode(then, folder)) is not None:
            plan.modes[folder] = mode
    for name, mode, hidden in _other_modes(present, then, changes, plan.ignored):
        if name not in changes and covered(name):
            if hidden and not names:
                plan.kept[name] = IGNORED
            else:
                plan.does[name], plan.modes[name] = "changed", mode
    # What was there then. Any other folder without files is new, and so is anything else that is not saved.
    known = {store.same(part) for name in (*unsaved_then, *then["empty"], *(name for name, change in changes.items() if change.then))
             for part in _lineage(name)}
    for name in now["empty"]:
        if covered(name) and store.same(name.rstrip("/")) not in known:
            plan.does[name] = "removed"
    for name, why in then["left_out"].items():
        if covered(name) and not shut(name):
            stamps = [facts["stamps"].get(name) for facts in (then, now)]
            if not os.path.lexists(store.root / name.rstrip("/")):
                plan.kept.setdefault(name, f"deleted since, and never saved: {why}")
            elif all(stamps) and stamps[0] != stamps[1]:
                plan.kept.setdefault(name, f"changed since, and never saved: {why}")
    for name, why in now["left_out"].items():
        if covered(name) and store.same(name.rstrip("/")) not in known and unsaved_then.keys().isdisjoint(_above(name)):
            plan.kept.setdefault(name, f"new since, and not saved: {why}")
    for name in names:
        if why := next((some[part] for part in _above(name) for some in (unsaved_then, unsaved) if part in some), None):
            plan.kept.setdefault(name, f"never saved, as it is in {why}" if why.startswith("a ") else f"never saved: {why}")
    return plan


def _in_the_way(store: Store, name: str, leaving: dict[str, set[str]], unsaved: dict[str, str]) -> str | None:
    """Why something cannot come back once the files `leaving`, listed by their folded names, are gone; None when it can."""
    path, blocked = store.root / name, "something undo leaves alone stands in its place"

    def leaves(item: str) -> bool:
        return item in leaving.get(_fold(item), ())

    for folder in reversed(list(_above(name))):
        at = store.root / folder
        if os.path.lexists(at) and (_storage.linked(at) or not at.is_dir()):
            return None if leaves(folder) else blocked
        if os.path.lexists(at) and not os.access(at, os.R_OK | os.X_OK):  # Git tells of one only if it does not ignore it.
            return "its folder cannot be read"
    if not os.path.lexists(path):
        return None
    if path.is_dir() and not _storage.linked(path):
        shut: list[OSError] = []
        items = [Path(folder, item).relative_to(store.root).as_posix() for folder, folders, files in _storage.walk(path, closed=shut.append)
                 for item in (*files, *(sub for sub in folders if _storage.linked(Path(folder, sub))))]
        return blocked if shut or not all(map(leaves, items)) else None
    # On a disk that ignores case, a file whose name changed only in case is the one that goes.
    twins = (store.root / other for other in leaving.get(_fold(name), ()))
    if any(os.path.lexists(twin) and os.path.samestat(path.lstat(), twin.lstat()) for twin in twins):
        return None
    why = next((unsaved[part] for part in _lineage(name) if part in unsaved), None)
    return f"its present content is not saved: {why}" if why else blocked


def _mode(facts: dict[str, Any], name: str, entry: Entry | None = None) -> int | None:
    """The permissions a file, or without an entry a folder, has in a state; None for a link, and on Windows."""
    if entry and entry.mode == "120000":
        return None
    modes = facts["modes"]
    return modes["other"].get(name, modes["usual"][entry.mode == "100755" if entry else 2])


def _other_modes(present: Present, then: dict[str, Any], changes: dict[str, Change], ignored: set[str]) -> Iterator[tuple[str, int, bool]]:
    """The files and folders whose permissions differ, with those they had, and whether Git ignores the file, or all that a
    folder holds."""
    before, now = then["modes"], present.facts["modes"]
    stood: set[str] = set()
    seen: set[str] = set()
    for name in (*before["other"], *now["other"]) if before["usual"] == now["usual"] else (*present.entries, *present.folders):
        entry = present.entries.get(name)
        if not entry and name not in present.folders:
            continue
        mode = _mode(then, name, entry)
        if mode is None or mode == _mode(present.facts, name, entry):
            continue
        if entry:
            yield name, mode, name in ignored
            continue
        if not stood:
            files = {*present.entries, *changes}
            stood = _folders((*then["empty"], *(file for file in files if file not in changes or changes[file].then)))
            seen = _folders((*present.facts["empty"], *(files - ignored)))
        if name in stood:  # One that is new since has none to go back to.
            yield name, mode, name not in seen


Pick = tuple[dict[str, Any], list[str]]  # A state to go back to, and the paths it is for; none for the whole project.


def _picks(present: Present, saved: dict[str, Any], number: int | None, names: list[str], passed: bool) -> list[Pick]:
    """The states to go back to: the one named, the newest that `passed` the finish check, or for everything, or each path
    on its own, what `_last` finds."""
    states = saved["states"]
    if number is not None:
        if state := next((state for state in states if state["id"] == number), None):
            return [(state, names)]
        raise UndoError("undo-unknown-state", f"No saved state {number}. See them with undo list.")
    if passed:
        state = next((state for state in reversed(states) if state["kind"] == "passed"), None)
        if state and present.plan(state, names).does:
            return [(state, names)]
        raise UndoError("undo-nothing-to-undo", f"The files are as the finish check last passed them, in state {state['id']}; undo list shows "
                        "older ones." if state else "No saved state passed the finish check; hooks install --check runs one.", next_action=RESCUE)
    found: dict[int, Pick] = {}
    for name in names or [None]:
        if state := _last(present, states, name):
            found.setdefault(state["id"], (state, []))[1].extend([name] if name else [])
    if not found:
        raise _nothing_to_undo(present, states, names)
    return [found[number] for number in sorted(found, reverse=True)]


def _last(present: Present, states: list[dict[str, Any]], name: str | None) -> dict[str, Any] | None:
    """Where undoing a path, or everything, leads: the start of the last turn that changed it, this session's own where it
    has one; or, where a turn changed it and lost that again, the newest state from in between. A path that is gone comes
    from the newest state that holds it, such as the one from just before a command deleted it."""
    names = [name] if name else []
    ready = [state for state in reversed(states) if not _taken_back(present.store, state, name)]
    if name and not os.path.lexists(present.store.root / name):
        taken = [state for state in reversed(states) if _taken_back(present.store, state, name)]
        return next((state for state in (*ready, *taken) if "back" in present.plan(state, names).does.values()), None)
    session = _session()
    for some in ([state for state in ready if session and state.get("session") == session], ready):
        between = None
        for state in some:
            if _would_change(present, state, names):
                if state["kind"] == "turn":
                    return state
                between = between or state
            if between and state["kind"] == "turn":
                break
        if between:
            return between
    return None


def _would_change(present: Present, state: dict[str, Any], names: list[str]) -> bool:
    """Whether going back to a state changes anything but paths taken back from it on their own."""
    marked = {*state.get("undone_for", ())}
    return any(marked.isdisjoint(map(present.store.same, _lineage(name))) for name in present.plan(state, names).does)


def _taken_back(store: Store, state: dict[str, Any], name: str | None) -> bool:
    return bool(state.get("undone")) or name is not None and store.same(name) in state.get("undone_for", ())


def _nothing_to_undo(present: Present, states: list[dict[str, Any]], names: list[str]) -> UndoError:
    """Says why, with what differs all the same: a state that was taken back, and content no state holds."""
    said = f"No saved state holds another version of {', '.join(names)}." if names else "No earlier saved state differs from the present one."
    if later := next((state["id"] for state in reversed(states) if present.plan(state, names).does), None):
        said += f" State {later} does, but it was taken back."
    kept = by_reason(_kept(present, states, names))
    return UndoError("undo-nothing-to-undo", " ".join((said, *(f"Undo leaves alone {line}." for line in reasons(kept)))),
                     next_action=RESCUE, **({"kept": kept} if kept else {}))


def _kept(present: Present, states: list[dict[str, Any]], names: list[str]) -> dict[str, str]:
    """What undo leaves alone, with why, as the newest state tells that has any such thing."""
    return next((plan.kept for state in reversed(states) if (plan := present.plan(state, names)).kept), {})


def _session() -> str | None:
    from ..implement import usage

    current = usage._session()
    return current[1] if current else None


def _chosen(store: Store, states: list[dict[str, Any]], paths: list[str]) -> list[str]:
    """The paths named, from the project's top. One is looked for in the folder asked for first, as it is now and in the
    saved states, and is else from the top."""
    names: list[str] = []
    for raw in paths:
        places = [name for name in dict.fromkeys(inside(store.root, raw, folder) for folder in (store.asked, store.root)) if name not in (None, ".")]
        if not places:
            raise UndoError("undo-path-outside", f"{raw} is not a file or folder inside {store.root}.")
        name = next((name for name in places[:-1] if os.path.lexists(store.root / name)
                     or _sizes(store.git, [f"{state['tree']}:{name}" for state in states])), places[-1])
        names.append(Folders(store.root).spelled(name) if os.path.lexists(store.root / name) else name)
    return [name for name in dict.fromkeys(names) if not any(folder in names for folder in _above(name))]


def inside(root: Path, raw: str | os.PathLike[str], base: str | os.PathLike[str]) -> str | None:
    """A path as named from the project's top, or None for one outside. It may spell the project through a link, as macOS
    does for /tmp, or in another letter case."""
    path = Path(os.path.normpath(os.path.join(base, raw)))
    if not path.is_relative_to(root):
        path = Path(os.path.realpath(path.parent), path.name)
    if path.is_relative_to(root):
        return path.relative_to(root).as_posix()
    top = next((folder for folder in (path, *path.parents) if _storage.same_file(folder, root)), None)
    return path.relative_to(top).as_posix() if top else None


def _describe(present: Present, saved: dict[str, Any], picks: list[Pick], names: list[str], plan: Plan, *, chosen: bool) -> dict[str, Any]:
    """What an undo does, or would do, and what to know about it."""
    session, head, warnings = _session(), _head(present.store), []
    if len({other["session"] for other in saved["states"] if other["id"] >= picks[-1][0]["id"] and other.get("session")}) > 1:
        warnings.append("Several sessions worked here since; this takes back what each of them changed in these files.")
    turns = [state for state in saved["states"] if state["kind"] == "turn" and session and state.get("session") == session]
    if not chosen and turns and picks[0][0] is turns[-1]:
        earlier = _last(present, [state for state in saved["states"] if state["id"] < turns[-1]["id"]], next(iter(picks[0][1]), None))
        warnings.append("This is the start of the turn you are in" + (f"; what came before it starts at state {earlier['id']}." if earlier else "."))
    if any(state["head"] != head for state, _ in picks):
        warnings.append("Commits made since stay: only files change, so Git then shows the difference.")
    kept = dict(plan.kept)
    for name in names:
        state = next((state for state, some in picks if name in some), None)
        if not state:
            kept |= _kept(present, saved["states"], [name]) or {name: "no saved state holds another version"}
        elif not (alone := present.plan(state, [name])).does and not alone.kept:
            kept[name] = "it is as that state holds it"
    return {"state": _public(picks[0][0]),
            **({"states": [{**_public(state), "paths": some} for state, some in picks]} if len(picks) > 1 else {}),
            **({"paths": [name for _, some in picks for name in some]} if names else {}),
            **{verb: sorted(name for name, does in plan.does.items() if does == verb) for verb in ("changed", "back", "removed")},
            "kept": by_reason(kept), **({"warnings": warnings} if warnings else {})}


def _public(state: dict[str, Any]) -> dict[str, Any]:
    return {key: state[key] for key in ("id", "at", "kind", "label", "undone") if key in state}


def by_reason(names: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Paths undo leaves alone, by the reason: how many, and the first few."""
    found: dict[str, list[str]] = {}
    for name, why in sorted(names.items()):
        found.setdefault(why, []).append(name)
    return {why: {"files": len(some), "first": some[:FIRST]} for why, some in found.items()}


def show(store: Store, number: int | None, paths: list[str], patch: bool = False, passed: bool = False) -> dict[str, Any]:
    with _storage.file_lock(store.log, LOCK_SECONDS):
        saved = _states(store)
        present, names, picks, _ = _begin(store, saved, number, paths, passed)
        plan = _whole(present, picks)
        result = _describe(present, saved, picks, names, plan, chosen=passed or number is not None)
        if patch:
            _add_patch(store, plan, names, result)
        return result


def _begin(store: Store, saved: dict[str, Any], number: int | None, paths: list[str],
           passed: bool) -> tuple[Present, list[str], list[Pick], dict[str, Any]]:
    """The project as it stands, the paths asked for, where to go back to, and what to note of it until it is done. Asked
    again, an undo that stopped halfway leads where it was going, and still leaves alone what it did at `first`, though
    the ignore files that told it may be back already."""
    names, stopped = _chosen(store, saved["states"], paths), _stopped(saved)
    states = {state["id"]: state for state in saved["states"]}
    first = _facts(store, states[stopped["first"]]) if stopped else {"left_out": {}, "ignored": []}
    tree, facts = _observe(store, first["left_out"])
    present = Present(store, tree, {**facts, "ignored": sorted({*facts["ignored"], *first["ignored"]})})
    note: dict[str, Any] = {"asked": [number, [*map(store.same, names)], passed]}
    picks = ([(states[goal], some) for goal, some in stopped["picks"]] if stopped.get("asked") == note["asked"]
             else _picks(present, saved, number, names, passed))
    note["picks"] = [[state["id"], some] for state, some in picks]
    goals, earlier = ([(goal, {*map(store.same, some)}) for goal, some in noted.get("picks", ())] for noted in (note, stopped))
    return present, names, picks, note | ({"first": stopped["first"]} if goals == earlier else {})


def _stopped(saved: dict[str, Any]) -> dict[str, Any]:
    """What was noted of an undo that was killed or refused halfway, until something else is saved."""
    stopped, kinds = saved.get("unfinished"), {state["id"]: state["kind"] for state in saved["states"]}
    if not stopped or not {stopped["first"], *(goal for goal, _ in stopped["picks"])} <= kinds.keys():
        return {}
    return stopped if all(kind == "undo" for number, kind in kinds.items() if number > stopped["first"]) else {}


def _whole(present: Present, picks: list[Pick]) -> Plan:
    plan = Plan()
    for state, names in picks:
        plan.add(present.plan(state, names))
    return plan


def _add_patch(store: Store, plan: Plan, names: list[str], result: dict[str, Any]) -> None:
    """The lines going back changes. Those of a file Git ignores, which may be secrets, show only when it was named."""
    named = {store.same(name) for name in names}
    unsaid = {name for name in plan.does if name in plan.ignored and store.same(name) not in named}
    trees = []
    for side in (plan.now, plan.then):
        with _scratch(store) as index:
            _fill(store, index, {name: entry for name, entry in side.items() if name not in unsaid})
            trees.append(store.word("write-tree", index=index))
    text = store.git("diff-tree", "-r", "-p", "--no-renames", "--no-ext-diff", "--no-textconv", *trees).decode("utf-8", "replace")
    result["diff"] = text[:DIFF_LIMIT]
    warnings = ["The patch is cut short; name files with --path for the rest."] if len(text) > DIFF_LIMIT else []
    if unsaid:
        warnings.append(f"Not in the patch: {_some(sorted(unsaid)[:FIRST], len(unsaid))}. Git ignores what may hold secrets; name a file with "
                        "--path to see its lines.")
    if warnings:
        result["warnings"] = [*result.get("warnings", []), *warnings]


def _fill(store: Store, index: Path, entries: dict[str, Entry]) -> None:
    store.git("update-index", "-z", "--index-info", index=index,
              data=_lines(f"{entry.mode} {entry.blob}\t{name}" for name, entry in entries.items()))


def restore(store: Store, number: int | None, paths: list[str], passed: bool = False) -> dict[str, Any]:
    with _storage.file_lock(store.log, LOCK_SECONDS):
        saved = _states(store)
        present, names, picks, note = _begin(store, saved, number, paths, passed)
        goals = note["picks"]
        before, _ = _save(store, saved, "undo", f"the files before going back to {', '.join(str(goal) for goal, _ in goals)}",
                          present=(present.tree, present.facts))
        first = next(state for state in saved["states"] if state["id"] == note.setdefault("first", before["id"]))
        plan = _whole(present, picks)
        result = {**_describe(present, saved, picks, names, plan, chosen=passed or number is not None), "saved_before": first["id"]}
        if since := sorted(plan.now.keys() & present.changes(first["tree"]).keys()):
            result.setdefault("warnings", []).append(f"Changed after this undo stopped halfway: {_some(since[:SHOWN], len(since))}. State "
                                                     f"{before['id']} holds that.")
        _require(store, plan)
        # Noted before any file changes, so that the same undo, run again after it was killed, goes on where it stopped.
        _mark(store, saved, picks)
        saved["unfinished"] = note
        _storage.write_json(store.log, saved)
        if failed := _apply(store, plan):
            why = next(iter(failed.values())).splitlines()[0]
            raise UndoError("undo-incomplete", f"{_some(list(failed)[:SHOWN], len(failed))} did not go back: {why}", **result,
                            next_action="close what holds these files, then run the next command; it goes on where this one stopped",
                            next_command=_command(store, goals[0][0] if len(goals) == 1 else None, goals[0][1] if len(goals) == 1 else names))
        _tidy(store, saved)
        del saved["unfinished"]
        _storage.write_json(store.log, saved)
        return result


def _command(store: Store, number: int | None, names: list[str]) -> str:
    from ..core import command_args

    return _output.shell_command(command_args.command("undo", "restore", *([str(number)] if number else []), "--target-dir", str(store.root),
                                                      *(f"--path={name}" for name in names)))


def _require(store: Store, plan: Plan) -> None:
    """Refuse to touch a file whose content the store lacks, or that changed since it was read."""
    held = _sizes(store.git, {entry.blob for side in (plan.now, plan.then) for entry in side.values()})
    if lost := [name for name, entry in plan.then.items() if entry.blob not in held]:
        raise UndoError("undo-content-missing", f"The saved content of {_some(sorted(lost)[:SHOWN], len(lost))} is gone from {store.folder}, "
                        "so no file was touched. Name other files with --path, or take another state.", next_action=RESCUE)
    moving = [name for name in _names(store.git("diff-files", "--name-only", "-z")) if name in plan.now]
    if unsaved := [name for name, entry in plan.now.items() if entry.blob not in held]:
        store.index.unlink(missing_ok=True)  # It goes by content that is gone; the next run reads every file anew.
        moving += unsaved
    if moving:
        raise UndoError("undo-files-moving", f"{_some(moving[:SHOWN], len(moving))} changed while undo was reading, so no file was touched. "
                        "Stop what is writing there, then run it again.")


def _mark(store: Store, saved: dict[str, Any], picks: list[Pick]) -> None:
    """Note what is taken back from the states after those gone back to, so that the next undo goes further."""
    for state, paths in picks:
        names = {*map(store.same, paths)}
        for other in saved["states"]:
            later, marked = other["id"] > state["id"], {*other.pop("undone_for", ())}
            if not names:
                other.pop("undone", None)
                other |= {"undone": True} if later else {}
            elif marked := marked | names if later else marked - names:
                other["undone_for"] = sorted(marked)


def _apply(store: Store, plan: Plan) -> dict[str, str]:
    """Put the files back, going on past one that refuses; returns those that did not go back, with why."""
    failed, links = _take_away(store, plan) | _bring_back(store, plan), {"": False}
    # Folders last, and each after those inside, as its own permissions may close it.
    for name, mode in sorted(plan.modes.items(), key=lambda item: (item[0].endswith("/"), -item[0].count("/"))):
        path = store.root / name
        if name in failed or _through_link(store, name.rstrip("/"), links) or name.endswith("/") and not path.is_dir():
            continue  # It did not come back, or a link stands there that did not go.
        try:
            path.chmod(mode)
        except OSError as exc:
            failed[name] = str(exc)
    return failed


def _take_away(store: Store, plan: Plan) -> dict[str, str]:
    needed = {folder for name, verb in plan.does.items() if verb != "removed" for folder in _above(name)}
    if store.folds:  # A folder that was renamed only in case gets its name back.
        disk = Folders(store.root)
        for folder in sorted(needed, key=len):
            if (there := disk.spelled(folder)) != folder:
                with suppress(OSError):
                    (store.root / there).rename(store.root / folder)
    failed, gone = {}, [name for name, verb in plan.does.items() if verb == "removed"]
    for name in gone:
        path = store.root / name
        try:
            path.rmdir() if name.endswith("/") else path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            failed[name] = str(exc)
    stays = {store.same(folder) for folder in (*needed, *plan.stays)}
    for folder in sorted({folder for name in gone for folder in _above(name)}, key=lambda folder: -folder.count("/")):
        if store.same(folder) not in stays:
            with suppress(OSError):  # Only an empty folder goes.
                (store.root / folder).rmdir()
    for path in (store.root / name for name in plan.then):  # One that stands where a file was makes way for it.
        if os.path.isdir(path) and not _storage.linked(path):
            for folder, _, _ in os.walk(path, topdown=False):
                with suppress(OSError):
                    os.rmdir(folder)
    return failed


def _bring_back(store: Store, plan: Plan) -> dict[str, str]:
    failed, coming, refused = {}, {}, {}
    made = [name for name, verb in plan.does.items() if verb == "back" and name.endswith("/")]
    for folder in {name.rpartition("/")[0] for name in (*made, *plan.then)}:
        try:
            (store.root / folder).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            refused[folder] = str(exc)
    for name, entry in (*dict.fromkeys(made).items(), *plan.then.items()):
        path = store.root / name
        if why := refused.get(name.rpartition("/")[0]):
            failed[name] = why
        elif entry and os.path.lexists(path) and (plan.does[name] == "back" or path.is_dir() and not path.is_symlink()):
            # Git would replace it, even a folder with all it holds.
            failed[name] = "what stands in its place is new, or did not go"
        elif entry:
            coming[name] = entry
    if coming:
        try:
            with _scratch(store) as index:
                _fill(store, index, coming)
                store.git("checkout-index", "--all", "--force", index=index)
        except (OSError, UndoError) as exc:
            failed |= {name: str(exc) for name, entry in coming.items() if _standing(store.root / name, entry.blob) != entry.content}
    return failed


def _standing(path: Path, like: str) -> tuple[bool, str] | None:
    """What stands at a path, as `Entry.content` says it; None for what no state holds, or nobody can read."""
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            return True, blob_id(os.fsencode(os.readlink(path)), like)
        return (False, blob_id(path.read_bytes(), like)) if stat.S_ISREG(info.st_mode) and info.st_size <= FILE_LIMIT else None
    except OSError:
        return None


# The command.

def run(args: argparse.Namespace) -> int:
    try:
        payload, text = _answer(args)
        return _output.print_json({"success": True, **payload}, text=text)
    except TimeoutError:
        failed = UndoError("undo-busy", "Another session is saving or restoring this project; run it again.")
    except UndoError as exc:
        failed = exc
    except (OSError, ValueError) as exc:
        failed = UndoError("undo-failed", str(exc))
    if CLOSED.search(str(failed)) and failed.code in ("undo-git-failed", "undo-failed"):
        failed = UndoError("undo-store-closed", f"The saved states could not be written: {failed}", next_action="run the same "
                           "command again with the user's approval, since a sandbox may keep the Git folder read-only")
    return _output.print_json({"success": False, "error_code": failed.code, "error": str(failed), **failed.details}, 1)


def _answer(args: argparse.Namespace) -> tuple[dict[str, Any], Any]:
    if args.undo_action == "save":
        state, facts, store = save(args.target_dir, "saved", args.label, _session())
        return {"state": _public(state), "store": str(store.folder), "left_out": by_reason(facts["left_out"])}, _saved_text
    store = _located(args.target_dir)
    if not (saved := _states(store))["states"]:
        others = " and ".join(sorted(_neighbours(store)))
        raise UndoError("undo-nothing-saved", "Nothing is saved for this project yet" + (
            f"; there are saved states for {others}, to pass with --target-dir." if others else "."), next_action=RESCUE)
    if args.undo_action == "list":
        return {"states": _history(store, saved["states"]), "store": str(store.folder)}, _list_text
    if args.undo_action == "show":
        result = show(store, args.id, args.only, args.diff, args.passed)
        return {"applied": False, **result, "next_command": _command(
            store, None if "states" in result else result["state"]["id"], result.get("paths", []))}, _change_text
    result = restore(store, args.id, args.only, args.passed)
    return {"applied": True, **result, "take_back": _command(store, result["saved_before"], result.get("paths", []))}, _change_text


def _neighbours(store: Store) -> set[str]:
    """The other projects with saved states: checkouts of the same repository, and folders this one is in."""
    return {*(root for log in store.folder.glob("states-*.json") if log != store.log and there(log, root := _load(log)["root"])),
            *(str(folder) for folder in store.root.parents if _beside(folder, folder).log.exists())}


def _history(store: Store, states: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The states, newest first, each with the files that changed between it and the next one."""
    pairs = [f"{state['tree']} {after['tree']}" for state, after in pairwise(states)]
    found: dict[str, list[str]] = {}
    for line in store.git("diff-tree", "--stdin", "-r", "--no-renames", "--name-only",
                          data="".join(f"{pair}\n" for pair in pairs).encode("ascii")).decode("utf-8", "replace").splitlines():
        if line in pairs:
            names = found.setdefault(line, [])
            names.clear()  # The same pair, come back to: Git lists it again.
        else:
            names.append(line)
    listed = [{**_public(state), "then_changed": {"files": len(names := found.get(pair, [])), "first": names[:3]}}
              for state, pair in zip(states, pairs)]
    return [_public(states[-1]), *reversed(listed)]


def _title(state: dict[str, Any]) -> str:
    label = state["label"]
    said = {"turn": f"before “{label}”" if label else "before a prompt",
            "command": f"before running “{label}”" if label else "before a command",
            "passed": f"passed {label}",
            "aside": f"with {label}",
            "saved": f"saved as “{label}”" if label else "saved by hand"}.get(state["kind"], label)
    return " · ".join((str(state["id"]), _output.when(datetime.fromisoformat(state["at"])), said)) + (
        " (taken back)" if state.get("undone") else "")


def _some(names: list[str], count: int) -> str:
    return ", ".join(names) + (f", +{count - len(names)} more" if count > len(names) else "")


def reasons(groups: dict[str, dict[str, Any]]) -> list[str]:
    """What `by_reason` found, a line for each."""
    return [f"{_some(group['first'], group['files'])} ({why})" for why, group in groups.items()]


def _saved_text(payload: dict[str, Any]) -> list[str]:
    return _output.printable_lines([_title(payload["state"]), *(f"  left out: {line}" for line in reasons(payload["left_out"]))])


def _list_text(payload: dict[str, Any]) -> list[str]:
    lines = []
    for state in payload["states"]:
        lines.append(_title(state))
        if (then := state.get("then_changed")) and then["files"]:
            lines.append(f"    then changed: {_some(then['first'], then['files'])}")
    return _output.printable_lines([*lines, f"Kept in {payload['store']}"])


def _change_text(payload: dict[str, Any]) -> list[str]:
    done = payload["applied"]
    lines = [f"{'Went' if done else 'Going'} back to {_title(state)}{': ' + ', '.join(state['paths']) if 'paths' in state else ''}"
             for state in payload.get("states", [payload["state"]])]
    for key, words in (("changed", "changed back"), ("back", "returned"), ("removed", "removed, new since then")):
        if names := payload[key]:
            lines.append(f"  {_output.plural(len(names), 'file')} {words}: {_some(names[:SHOWN], len(names))}")
    if not any(payload[key] for key in ("changed", "back", "removed")):
        lines.append("  No file changes.")
    lines.extend(f"  left alone: {line}" for line in reasons(payload["kept"]))
    lines.extend(f"Note: {warning}" for warning in payload.get("warnings", []))
    lines.append(f"To take this back: {payload['take_back']}" if done else
                 f"Nothing changed yet. To go back: {payload['next_command']}")
    lines.extend(line.expandtabs() for line in payload.get("diff", "").splitlines())
    return _output.printable_lines(lines)


# Saving on its own: the hooks and a build's sections.

def current(target: str | os.PathLike[str]) -> bool:
    """Whether the newest saved state is the present one."""
    if (store := find_store(target)) is None:
        return False
    with _storage.file_lock(store.log, LOCK_SECONDS):
        states = _states(store)["states"]
        return bool(states) and states[-1]["tree"] == _observe(store)[0]


def _checkouts(target: str, places: Iterable[Any]) -> list[str]:
    """The project a hook saves, and with it any other checkout one of the places is in: a worktree of the same repository,
    or a repository inside the project, which the project's own states leave out."""
    found, root = [target], _storage.resolve_path(target)
    places = [place for place in places if isinstance(place, str) and os.path.isdir(place) and _storage.resolve_path(place) != root]
    there = _asked(target, "rev-parse", "--show-toplevel") if places else None
    for place in places:
        here = _asked(place, "rev-parse", "--show-toplevel")
        if here and here not in (there, *found):
            common = [os.path.realpath(os.path.join(folder, _asked(folder, "rev-parse", "--git-common-dir") or "")) for folder in (place, target)]
            if there and common[0] == common[1] or _storage.resolve_path(here).is_relative_to(_storage.resolve_path(there or root)):
                found.append(here)
    return found


def run_hook(args: argparse.Namespace, limit: int) -> int:
    """Save for one host event: a prompt, or a shell command that can discard work. The host gets no answer, and exit 1
    on an error, which it reports without holding up the prompt or the command."""
    try:
        event = json.loads(sys.stdin.buffer.read(limit).decode("utf-8"))
    except ValueError:  # Too long, or no text: save all the same.
        event = {}
    event = event if isinstance(event, dict) else {}
    _hook_calls.note(event, args.target_dir, args.host, args.hook)
    given = event.get("tool_input")
    text = event.get("prompt") if args.hook == "undo" else given.get("command") if isinstance(given, dict) else None
    text = text if isinstance(text, str) else ""
    places = [event.get("cwd")]
    if args.hook == "undo-command" and text and len(text) <= LONG:
        if not DISCARDS.search(text):
            return 0
        places += [os.path.join(str(places[0] or ""), "".join(path)) for path in REMOVED_WORKTREE.findall(text)]
    session = event.get("session_id")
    try:
        for folder in _checkouts(args.target_dir, places):
            save(folder, "turn" if args.hook == "undo" else "command", text, session if isinstance(session, str) else None)
    except (OSError, ValueError) as exc:
        print(f"{_policy.PRODUCT} {args.hook} hook: this state was not saved: {exc}", file=sys.stderr)
        return 1
    return 0


def mark(args: Any) -> None:
    """Save the state a build reaches at its start and after each recorded section, so that one section can be undone."""
    builds = ("implement.workflows", "deep_implement_setup"), ("implement.workflows", "deep_implement_record_section")
    if tuple(args.handler) not in builds or getattr(args, "implementation_root", None):
        return
    from ..checks import mutable_inputs
    from ..implement import state

    try:
        planning = _storage.resolve_path(args.sections_dir).parent
        if args.target_dir is None and not state.load_implementation_config(planning).get("target_dir"):
            return  # Setup, which notes the project that a plan builds, never ran, and the current folder may be another.
        target = mutable_inputs.target_directory(planning, args.target_dir)
        if args.handler[1] == "deep_implement_record_section":
            label = f"after {args.section}"
        elif state.load_implementation_state(planning).get("completed_sections"):
            return
        else:
            label = f"before the build of {planning.name}"
        store = _located(target)
        if store.in_git or store.log.exists():  # Else it would make a folder in the project, unasked.
            save(target, "section", label, _session())
    except (OSError, ValueError) as exc:
        print(f"{_policy.PRODUCT}: this state was not saved for undo: {exc}", file=sys.stderr)
