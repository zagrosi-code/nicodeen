"""Take back what an agent changed: saved states of a project's files, kept apart from its Git history.

A hook saves one before each prompt and before a shell command that can discard work; a build saves one after each
section. A state is a Git tree in a repository of nicodeen's own, `nicodeen/undo` inside the project's Git folder, or
`.nicodeen/undo` in a project without Git, so the project's index, branches and history never change.

Going back saves the present first, so it can be taken back too, and it never overwrites or removes a file whose
present content no state holds.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import pairwise
from pathlib import Path
from typing import Any

from . import git_listing as _git_listing
from . import hook_calls as _hook_calls
from . import output as _output
from . import policy as _policy
from . import storage as _storage
from .team_git import _REPOSITORY_ENV

FILE_LIMIT = 20 * 1024 * 1024  # A larger file is left out, and named.
IGNORED_LIMIT = 1024 * 1024  # Git-ignored files outside ignored folders, such as .env, are kept up to this size.
IGNORED_FILES = 200
KEEP, KEEP_DAYS = 200, 14  # Git keeps objects nothing names for 14 days, and states borrow the project's.
STORE_LIMIT = 1024 * 1024  # KiB of saved content; past it, the older half of the states goes.
TIDY_EVERY = 20  # States between looks at the store's size.
LABEL, SHOWN = 80, 12
DIFF_LIMIT = 200_000
LOCK_SECONDS, GIT_SECONDS = 10.0, 120
CLOSED = re.compile("Operation not permitted|Permission denied|Read-only file system")
RESCUE = ("look for a lost file with undo find FILE, which reads Git's stashes and lost commits, the records of your sessions "
          "and your editor's history")
# What an undo leaves alone: the host's settings, which hold its hooks and permissions, and nicodeen's hook state.
_HOOK_STATE = "|".join(map(re.escape, ("guardrails.json", *(f"{name}/" for name in _policy.HOOK_FOLDERS))))
PROTECTED = re.compile(rf"(?:.*/)?(?:(?:{'|'.join(map(re.escape, _policy.STATE_DIRS))})/(?:{_HOOK_STATE})"
                       r"|\.claude/settings(?:\.local)?\.json$|\.codex/(?:hooks\.json|config\.toml)$)", re.I)
# Dependencies and build output, for a project without Git, whose .gitignore files may not name them.
HEAVY = ("node_modules/", ".venv/", "venv/", "__pycache__/", ".next/", ".nuxt/", ".gradle/", "Pods/", ".tox/", ".DS_Store")
# A shell command that can discard work. A state costs little, so this errs towards saving.
DISCARDS = re.compile(
    r"\bgit\b.*?\b(?:reset|checkout|restore|clean|stash|switch|rebase|merge|pull|cherry-pick|revert|am|apply|rm|mv)\b"
    r"|(?:^|[\s;&|(`])(?:rm|mv|unlink|shred|truncate|rmdir|del|erase|rd|ri|rimraf|dd|Remove-Item|Move-Item|Clear-Content"
    r"|Set-Content)(?:\.exe)?\s"
    r"|\s-delete\b|\b(?:sed|perl|ruby)\b[^|;&]*\s-[a-zA-Z]*i|\brsync\b.*--delete|(?<![0-9&>])>(?![>&])", re.I | re.S)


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
        command.add_argument("--target-dir", default=".", help="The project folder.")
        command.set_defaults(func=invoke_command, handler=("undo", "run"))
        if action == "save":
            command.add_argument("--label", default="", help="What the state is, for the list.")
        if action in ("show", "restore"):
            command.add_argument("id", nargs="?", type=int,
                                 help="A saved state from the list; by default, the start of the last turn that changed files.")
            command.add_argument("--passed", action="store_true",
                                 help="The newest saved state in which the finish check passed.")
            command.add_argument("--path", dest="only", action="append", default=[], metavar="PATH",
                                 help="Only this file or folder, from the project folder; repeat for more.")
        if action == "show":
            command.add_argument("--diff", action="store_true", help="Add the changes as a patch, to undo part of a file by hand.")
    from . import lost_files

    lost_files.add_command(actions, invoke_command)


# The store.

@dataclass(frozen=True)
class Store:
    """The saved states of one project folder. Every worktree of a repository shares its objects, and each has its own
    index and list."""
    root: Path
    folder: Path
    in_git: bool

    @property
    def key(self) -> str:
        return hashlib.sha256(os.path.normcase(str(self.root)).encode("utf-8", "surrogateescape")).hexdigest()[:16]

    @property
    def index(self) -> Path:
        return self.folder / f"index-{self.key}"

    @property
    def log(self) -> Path:
        return self.folder / f"states-{self.key}.json"

    @property
    def refs(self) -> str:
        return f"refs/undo/{self.key}"

    def git(self, *args: str, data: bytes | None = None, index: Path | None = None) -> bytes:
        return _git(self.root, *args, data=data, env=self.environment(index))

    def word(self, *args: str, data: bytes | None = None) -> str:
        return self.git(*args, data=data).decode("ascii").strip()

    def environment(self, index: Path | None = None) -> dict[str, str]:
        return {"GIT_DIR": str(self.folder), "GIT_WORK_TREE": str(self.root), "GIT_INDEX_FILE": str(index or self.index)}


def _git(root: Path, *args: str, data: bytes | None = None, env: dict[str, str] | None = None,
         unopened: list[OSError] | None = None) -> bytes:
    environment = {key: value for key, value in os.environ.items() if key not in _REPOSITORY_ENV}
    environment |= {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1", "LC_ALL": "C", **(env or {})}
    command = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.splitIndex=false",
               "-c", "core.longpaths=true", "-c", "core.quotePath=false", *args]
    try:
        result = subprocess.run(command, cwd=root, env=environment, input=data, capture_output=True, timeout=GIT_SECONDS,
                                check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise UndoError("undo-needs-git", f"Undo keeps its states with Git, which did not run: {exc}") from exc
    if result.returncode:
        raise UndoError("undo-git-failed", result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed.")
    if unopened is not None:
        unopened.extend(_git_listing.unopened(root, result.stderr, environment))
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


def _located(target: str | os.PathLike[str]) -> Store:
    """Where the project's states are, or will be."""
    root = _storage.resolve_path(target)
    if not root.is_dir():
        raise UndoError("undo-no-project", f"No project folder at {root}.")
    if root in (Path(root.anchor), Path.home().resolve()):
        raise UndoError("undo-not-a-project", f"{root} is not a project folder; pass one with --target-dir.")
    common = _asked(root, "rev-parse", "--git-common-dir")  # From older Git too, relative to the folder.
    if common and _asked(root, "check-ignore", "--quiet", "--", ".") is None:
        return Store(root, (root / common).resolve() / "nicodeen/undo", True)
    return Store(root, root / _policy.STATE_DIRS[0] / "undo", False)  # No repository, or one that ignores the folder.


def find_store(target: str | os.PathLike[str]) -> Store | None:
    store = _located(target)
    return store if (store.folder / "HEAD").is_file() else None


def open_store(target: str | os.PathLike[str]) -> Store:
    """The project's store, made when missing."""
    store = _located(target)
    folder = store.folder
    if (folder / "HEAD").is_file():
        return store
    if not store.in_git:
        _storage.ignored_folder(str(folder.parent), folder.name)
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        folder.chmod(0o700)  # States may hold ignored files, such as .env.
    (folder / "info").mkdir(exist_ok=True)
    # The last word on conversions: every file is stored as its bytes stand on disk.
    (folder / "info/attributes").write_text("* -text -ident -filter -working-tree-encoding\n", encoding="utf-8")
    hashing = "sha1"
    if store.in_git:  # Content the project's own Git holds is read from there, not stored twice.
        hashing = _asked(store.root, "rev-parse", "--show-object-format") or hashing
        objects = _asked(store.root, "rev-parse", "--git-path", "objects")
        if objects and "\n" not in (path := str((store.root / objects).resolve())) and not path.startswith(('"', "#")):
            (folder / "objects/info").mkdir(parents=True, exist_ok=True)
            _storage.write_bytes(folder / "objects/info/alternates", os.fsencode(path) + b"\n")
    else:
        (folder / "info/exclude").write_text("".join(f"{name}\n" for name in HEAVY), encoding="utf-8")
    # Last, as its HEAD marks a store as whole.
    _git(store.root, "init", "--quiet", "--template=", f"--object-format={hashing}",
         env={"GIT_DIR": str(folder), "GIT_DEFAULT_REF_FORMAT": "files"})
    store.git("config", "core.bare", "false")
    return store


def _clear_lock(path: Path) -> None:
    """Remove the lock of a Git command that was killed; a live one ends within the time limit."""
    lock = path.with_name(f"{path.name}.lock")
    try:
        if time.time() - lock.stat().st_mtime > GIT_SECONDS:
            lock.unlink()
    except OSError:
        pass  # There is none, or another process removed it.


# Saving.

def _listed(store: Store) -> tuple[list[str], list[str], dict[str, str]]:
    """The project's files as its Git sees them, tracked or not ignored; its ignored paths, a folder as one; and the
    folders Git could not open."""
    closed: list[OSError] = []
    # Without a repository, one with no index lists every file as untracked, by the project's own ignore files.
    env = None if store.in_git else store.environment(store.folder / "no-index")

    def listing(*args: str) -> list[str]:
        return _names(_git(store.root, "ls-files", "-z", *args, "--exclude-standard", env=env, unopened=closed))

    files = dict.fromkeys(listing("--cached", "--others"))
    ignored = [name for name in listing("--others", "--ignored", "--directory") if name != "./"]
    folders = [Path(error.filename) for error in closed if error.filename]
    return list(files), ignored, {folder.relative_to(store.root).as_posix(): "unreadable" for folder in folders
                                  if folder.is_relative_to(store.root)}


def _scan(store: Store) -> tuple[list[str], dict[str, Any]]:
    """The paths a state takes in, and what it says about the others: `ignored`, files Git ignores that it keeps;
    `hidden`, ignored paths it does not; `left_out`, files too large or unreadable, with why; and `modes`, the
    permissions Git would lose."""
    files, ignored, left_out = _listed(store)
    links: dict[str, bool] = {"": False}
    modes: dict[str, int] = {}
    taken: list[str] = []
    kept: list[str] = []
    hidden: list[str] = []
    for name in files:
        path = store.root / name
        # Git still tracks a file whose folder became a link; what stands there belongs elsewhere.
        if PROTECTED.match(name) or _through_link(store, os.path.dirname(name.rstrip("/")), links):
            continue
        try:
            info = path.lstat()
        except OSError:
            continue  # Tracked and deleted: the state does not hold it.
        if stat.S_ISDIR(info.st_mode):
            left_out[name.rstrip("/")] = "a repository of its own"
        elif not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
            left_out[name] = "not a regular file"
        elif info.st_size > FILE_LIMIT:
            left_out[name] = f"over {FILE_LIMIT // 1024 // 1024} MB"
        elif stat.S_ISREG(info.st_mode) and not os.access(path, os.R_OK):
            left_out[name] = "unreadable"
        else:
            taken.append(name)
            _note_mode(name, info, modes)
    for name in ignored:
        path = store.root / name
        try:
            info = path.lstat()
        except OSError:
            continue
        if PROTECTED.match(name):
            continue
        if (len(kept) < IGNORED_FILES and stat.S_ISREG(info.st_mode) and info.st_size <= IGNORED_LIMIT
                and os.access(path, os.R_OK)):
            kept.append(name)
            _note_mode(name, info, modes)
        else:
            hidden.append(name)
    return [*taken, *kept], {"ignored": kept, "hidden": hidden, "left_out": left_out, "modes": modes}


def _through_link(store: Store, folder: str, links: dict[str, bool]) -> bool:
    if folder not in links:
        links[folder] = _through_link(store, os.path.dirname(folder), links) or _storage.linked(store.root / folder)
    return links[folder]


def _note_mode(name: str, info: os.stat_result, modes: dict[str, int]) -> None:
    if os.name == "posix" and stat.S_ISREG(info.st_mode) and not stat.S_IMODE(info.st_mode) & 0o044:
        modes[name] = stat.S_IMODE(info.st_mode)  # Closed to other users; Git would write it open to them.


def _tree(store: Store, taken: list[str]) -> str:
    """The files as a Git tree. The index stays between states, so Git rereads only files that changed since."""
    _clear_lock(store.index)
    present = set(taken)
    gone = [name for name in _names(store.git("ls-files", "-z")) if name not in present] if store.index.exists() else []
    if gone:  # First, so that a file can take the place of a folder.
        store.git("update-index", "--force-remove", "-z", "--stdin", data=_lines(gone))
    store.git("update-index", "--add", "--remove", "--replace", "-z", "--stdin", data=_lines(taken))
    return store.word("write-tree")


def _observe(store: Store) -> tuple[str, dict[str, Any]]:
    """The present state's tree, and its facts as `_scan` gives them."""
    try:
        taken, facts = _scan(store)
        return _tree(store, taken), facts
    except UndoError as exc:
        if exc.code != "undo-git-failed" or CLOSED.search(str(exc)):
            raise
        # A file that changed while Git read it, or an index whose objects are gone: read everything once more.
        store.index.unlink(missing_ok=True)
        taken, facts = _scan(store)
        return _tree(store, taken), facts


def _label(text: str) -> str:
    from .verification import redact

    line = " ".join(redact(next((line for line in text.splitlines() if line.strip()), "")).split())
    return line if len(line) <= LABEL else line[:LABEL - 1].rstrip() + "…"


def _states(store: Store) -> dict[str, Any]:
    if not store.log.exists():
        return {"version": 1, "root": str(store.root), "next": 1, "states": []}
    saved = _storage.load_json(store.log)
    if not isinstance(saved, dict) or saved.get("version") != 1 or not isinstance(saved.get("states"), list):
        raise UndoError("undo-list-unreadable", f"{store.log} is not a list of saved states; move it aside to start again.")
    return saved


def _facts(store: Store, state: dict[str, Any]) -> dict[str, Any]:
    return json.loads(store.git("cat-file", "blob", state["facts"]))


def _save(store: Store, saved: dict[str, Any], kind: str, label: str = "",
          session: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Save the present state and return it with its facts. A state that holds the same files stands for a command or
    for the present before going back, and a turn that changed nothing gives its place to the next one. The caller holds
    the lock."""
    tree, facts = _observe(store)
    said = store.word("hash-object", "-w", "--stdin", data=json.dumps(facts, sort_keys=True).encode())
    latest = saved["states"][-1] if saved["states"] else None
    fields = {"at": _storage.now_iso(), "kind": kind, "label": _label(label), "head": store.in_git and
              _asked(store.root, "rev-parse", "--verify", "--quiet", "HEAD") or None, "session": session}
    if latest and latest["tree"] == tree and (kind in ("command", "undo")
                                              or kind == "turn" and latest["kind"] in ("turn", "command")):
        if kind != "turn" and latest["facts"] == said:
            return latest, facts
        state = latest
        if kind == "turn":
            state.update(fields)
            state.pop("undone", None)
    else:
        state = {"id": saved["next"], **fields, "tree": tree}
        saved["next"] += 1
        saved["states"].append(state)
    state["facts"] = said
    holder = store.word("mktree", data=f"100644 blob {said}\tfacts\n040000 tree {tree}\tfiles\n".encode())
    _clear_lock(store.folder / store.refs / str(state["id"]))
    store.git("update-ref", f"{store.refs}/{state['id']}", holder)
    _storage.write_json(store.log, saved)
    _tidy(store, saved)
    return state, facts


def _tidy(store: Store, saved: dict[str, Any]) -> None:
    """Drop states past the limits, with the content only they held. The newest always stays."""
    states, newest = saved["states"], saved["states"][-1]
    oldest = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    keep = [state for state in states[-KEEP:] if state is newest or datetime.fromisoformat(state["at"]) >= oldest]
    full = newest["id"] % TIDY_EVERY == 0 and _kilobytes(store) > STORE_LIMIT
    if full:
        keep = keep[-max(1, len(keep) // 2):]
    if len(keep) == len(states):
        return
    old = time.time() - saved.get("pruned", 0) > 86400
    saved["states"] = keep
    if full or old:
        saved["pruned"] = int(time.time())
    _storage.write_json(store.log, saved)
    names = {f"{store.refs}/{state['id']}" for state in keep}
    _clear_lock(store.folder / "packed-refs")
    gone = [name for name in store.git("for-each-ref", "--format=%(refname)", store.refs).decode("ascii").split() if name not in names]
    store.git("update-ref", "--stdin", data="".join(f"delete {name}\n" for name in gone).encode("ascii"))
    if full or old:
        store.git("prune", *([] if full else ["--expire=1.day.ago"]))


def _kilobytes(store: Store) -> int:
    counts = dict(line.split(": ", 1) for line in store.git("count-objects", "-v").decode("utf-8", "replace").splitlines() if ": " in line)
    return int(counts.get("size", 0)) + int(counts.get("size-pack", 0))


def save(target: str | os.PathLike[str], kind: str, label: str = "",
         session: str | None = None) -> tuple[dict[str, Any], dict[str, Any], Store]:
    store = open_store(target)
    with _storage.file_lock(store.log, LOCK_SECONDS):
        return *_save(store, _states(store), kind, label, session), store


# Going back.

def _changes(store: Store, now: str, then: str, names: Iterable[str] = ()) -> dict[str, str]:
    """Each path that differs, and whether going back changes it, brings it back or removes it."""
    raw = _names(store.git("--literal-pathspecs", "diff-tree", "-r", "-z", "--no-renames", "--name-status", now, then, "--", *names))
    return {name: {"A": "back", "D": "removed"}.get(status, "changed") for status, name in zip(raw[::2], raw[1::2])}


def _under(name: str, folders: Iterable[str]) -> bool:
    return any(name == folder.rstrip("/") or name.startswith(folder.rstrip("/") + "/") for folder in folders)


def _chosen(store: Store, paths: list[str]) -> list[str]:
    names = []
    for raw in paths:
        path = Path(os.path.normpath(store.root / raw))
        if not path.is_relative_to(store.root) or path == store.root:
            raise UndoError("undo-path-outside", f"{raw} is not a file or folder inside {store.root}.")
        names.append(path.relative_to(store.root).as_posix())
    return names


def _pick(store: Store, saved: dict[str, Any], number: int | None, now: str, names: list[str], passed: bool = False) -> dict[str, Any]:
    """The state to go back to: the one named, the newest that `passed` the finish check, else the start of the last turn
    that changed files, this session's own where it has one. A path that is gone comes from the newest state that holds
    it, such as the one from just before a command deleted it."""
    states = saved["states"]
    if number is not None:
        if state := next((state for state in states if state["id"] == number), None):
            return state
        raise UndoError("undo-unknown-state", f"No saved state {number}. See them with undo list.")
    gone = names and not any(os.path.lexists(store.root / name) for name in names)
    earlier = [state for state in reversed(states) if state["tree"] != now and (passed and state["kind"] == "passed" or
                                                                               not passed and not state.get("undone"))]
    if not gone and not passed:
        earlier = [state for state in earlier if state["kind"] == "turn"] or [
            state for state in earlier if state["kind"] in ("section", "saved")]
        if session := _session():
            earlier = [state for state in earlier if state.get("session") == session] or earlier
    for state in earlier:
        if not names or (found := _changes(store, now, state["tree"], names)) and (not gone or "back" in found.values()):
            return state
    raise UndoError("undo-nothing-to-undo", "No other saved state passed the finish check; hooks install --check runs one." if passed
                    else f"No saved state holds another version of {', '.join(names)}." if names else
                    "No earlier saved state differs from the present one.", next_action=RESCUE)


def _session() -> str | None:
    from . import usage

    current = usage._session()
    return current[1] if current else None


def _plan(store: Store, state: dict[str, Any], now: str, facts: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """What going back to `state` would do. A file stays as it is where its present content is not saved, where the
    state could not tell whether it was there, or where Git ignores it and nobody named it."""
    then = _facts(store, state)
    unknown = [*then["hidden"], *then["left_out"]]
    ignored = {*then["ignored"], *facts["ignored"]}
    changes = _changes(store, now, state["tree"], names)
    plan: dict[str, Any] = {"changed": [], "back": [], "removed": [], "kept": {}}
    for name, change in changes.items():
        if change == "removed" and _under(name, unknown):
            plan["kept"][name] = "it was there then, but its content was not saved"
        elif change != "back" and name in ignored and not names:
            plan["kept"][name] = "Git ignores it; name it with --path to undo it too"
        elif change != "back":
            plan[change].append(name)
    removed = set(plan["removed"])
    for name in (name for name, change in changes.items() if change == "back"):
        if blocker := _in_the_way(store, name, removed):
            plan["kept"][name] = f"{blocker} stands in its place, and its content is not saved" if blocker != name else (
                "its present content is not saved")
        else:
            plan["back"].append(name)
    return plan


def _in_the_way(store: Store, name: str, removed: set[str]) -> str | None:
    """What stands where a file comes back, once the files in `removed` are gone, or None."""
    path = store.root / name
    for folder in reversed(path.relative_to(store.root).parents[:-1]):
        at = store.root / folder
        if os.path.lexists(at) and (_storage.linked(at) or not at.is_dir()):
            return None if folder.as_posix() in removed else folder.as_posix()
    if not os.path.lexists(path):
        return None
    if path.is_dir() and not _storage.linked(path):
        inside = (Path(folder, item).relative_to(store.root).as_posix() for folder, folders, files in os.walk(path)
                  for item in (*files, *(sub for sub in folders if _storage.linked(Path(folder, sub)))))
        return next((item for item in inside if item not in removed), None)
    # On a disk that ignores case, a file whose name changed only in case is the one that goes.
    same = [store.root / other for other in removed if other.casefold() == name.casefold()]
    return None if any(os.path.samestat(path.lstat(), other.lstat()) for other in same if os.path.lexists(other)) else name


def _describe(store: Store, saved: dict[str, Any], state: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    since = [other for other in saved["states"] if other["id"] >= state["id"]]
    warnings = []
    if len({other["session"] for other in since if other.get("session")}) > 1:
        warnings.append("Several sessions worked here since; this takes back what each of them changed in these files.")
    if state.get("head") and _asked(store.root, "rev-parse", "--verify", "--quiet", "HEAD") != state["head"]:
        warnings.append("Commits made since stay: only files change, so Git then shows the difference.")
    return {"state": _public(state), **plan, **({"warnings": warnings} if warnings else {})}


def _public(state: dict[str, Any]) -> dict[str, Any]:
    return {key: state[key] for key in ("id", "at", "kind", "label", "undone") if key in state}


def show(store: Store, number: int | None, paths: list[str], patch: bool = False, passed: bool = False) -> dict[str, Any]:
    names = _chosen(store, paths)
    with _storage.file_lock(store.log, LOCK_SECONDS):
        saved = _states(store)
        now, facts = _observe(store)
        state = _pick(store, saved, number, now, names, passed)
        result = _describe(store, saved, state, _plan(store, state, now, facts, names))
        if patch:
            text = store.git("--literal-pathspecs", "diff-tree", "-r", "-p", "--no-renames", "--no-ext-diff", "--no-textconv", now,
                             state["tree"], "--", *names).decode("utf-8", "replace")
            result["diff"] = text[:DIFF_LIMIT]
            if len(text) > DIFF_LIMIT:
                result.setdefault("warnings", []).append("The patch is cut short; name files with --path for the rest.")
        return result


def restore(store: Store, number: int | None, paths: list[str], passed: bool = False) -> dict[str, Any]:
    names = _chosen(store, paths)
    with _storage.file_lock(store.log, LOCK_SECONDS):
        saved = _states(store)
        state = _pick(store, saved, number, _observe(store)[0], names, passed)
        before, facts = _save(store, saved, "undo", f"the files before going back to {state['id']}")
        plan = _plan(store, state, before["tree"], facts, names)
        result = {**_describe(store, saved, state, plan), "saved_before": before["id"]}
        moving = _names(store.git("diff-files", "--name-only", "-z"))
        if moving := [name for name in moving if name in (*plan["changed"], *plan["removed"])]:
            raise UndoError("undo-files-moving", f"{', '.join(moving[:SHOWN])} changed while undo was reading, so no file "
                            "was touched. Stop what is writing there, then run it again.")
        missed, problem = _apply(store, state, plan)
        if missed:
            raise UndoError("undo-incomplete", f"These files did not go back: {', '.join(missed[:SHOWN])}. {problem}".strip(),
                            next_action="close what holds these files, then run it again", **result)
        for name, change in _changes(store, _observe(store)[0], state["tree"], names).items():
            if change != "back":  # With the ignore rules of then, Git sees it; undo itself never saw it.
                result["kept"].setdefault(name, "it was not saved, as Git ignored it until now")
        if not names:
            for other in saved["states"]:
                other.pop("undone", None)
                if other["id"] > state["id"]:
                    other["undone"] = True
            _storage.write_json(store.log, saved)
        return result


def _apply(store: Store, state: dict[str, Any], plan: dict[str, Any]) -> tuple[list[str], str]:
    """Put the files back, going on past one that refuses; returns those that did not go back and the first reason."""
    missed, reasons = [], []
    for name in plan["removed"]:
        path = store.root / name
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            missed.append(name)
            reasons.append(str(exc))
            continue
        for folder in path.parents[:len(Path(name).parts) - 1]:
            try:
                folder.rmdir()  # Only an empty folder goes.
            except OSError:
                break
    if names := [*plan["changed"], *plan["back"]]:
        scratch = store.folder / f"index-{store.key}-going-back"
        _clear_lock(scratch)
        scratch.unlink(missing_ok=True)
        try:
            store.git("read-tree", state["tree"], index=scratch)
            store.git("checkout-index", "--force", "--index", "-z", "--stdin", data=_lines(names), index=scratch)
        except UndoError as exc:
            reasons.append(str(exc))
        wrong = {*_names(store.git("diff-files", "--name-only", "-z", index=scratch))}
        scratch.unlink(missing_ok=True)
        missed += [name for name in names if name in wrong]
        modes = _facts(store, state)["modes"]
        for name in names:
            if name in modes and name not in wrong:
                (store.root / name).chmod(modes[name])
    return missed, reasons[0] if reasons else ""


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
    from . import command_args

    def command(number: int, *more: str) -> str:
        return _output.shell_command(command_args.command("undo", "restore", str(number), "--target-dir", str(root), *more))

    root = _storage.resolve_path(args.target_dir)
    if args.undo_action == "save":
        state, facts, store = save(root, "saved", args.label, _session())
        return {"state": _public(state), "store": str(store.folder), "left_out": facts["left_out"]}, _saved_text
    store = find_store(root)
    if store is None or not (saved := _states(store))["states"]:
        raise UndoError("undo-nothing-saved", "Nothing is saved for this project yet.", next_action=RESCUE)
    if args.undo_action == "list":
        return {"states": _history(store, saved["states"]), "store": str(store.folder)}, _list_text
    if args.undo_action == "show":
        result = show(store, args.id, args.only, args.diff, args.passed)
        only = [part for path in args.only for part in ("--path", path)]
        return {"applied": False, **result, "next_command": command(result["state"]["id"], *only)}, _change_text
    result = restore(store, args.id, args.only, args.passed)
    return {"applied": True, **result, "take_back": command(result["saved_before"])}, _change_text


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
    at = datetime.fromisoformat(state["at"]).astimezone()
    today = at.date() == datetime.now().astimezone().date()
    label = state["label"]
    said = {"turn": f"before “{label}”" if label else "before a prompt",
            "command": f"before running “{label}”" if label else "before a command",
            "passed": f"passed {label}",
            "saved": f"saved as “{label}”" if label else "saved by hand"}.get(state["kind"], label)
    return " · ".join((str(state["id"]), at.strftime("%H:%M" if today else "%Y-%m-%d %H:%M"), said)) + (
        " (taken back)" if state.get("undone") else "")


def _some(names: list[str], count: int) -> str:
    return ", ".join(names) + (f", +{count - len(names)} more" if count > len(names) else "")


def _saved_text(payload: dict[str, Any]) -> list[str]:
    return _output.printable_lines([_title(payload["state"]),
                                    *(f"  left out: {name} ({why})" for name, why in payload["left_out"].items())])


def _list_text(payload: dict[str, Any]) -> list[str]:
    lines = []
    for state in payload["states"]:
        lines.append(_title(state))
        if (then := state.get("then_changed")) and then["files"]:
            lines.append(f"    then changed: {_some(then['first'], then['files'])}")
    return _output.printable_lines(lines)


def _change_text(payload: dict[str, Any]) -> list[str]:
    done = payload["applied"]
    lines = [f"{'Went' if done else 'Going'} back to {_title(payload['state'])}"]
    for key, words in (("changed", "back to how they were"), ("back", "returned"), ("removed", "removed, new since then")):
        if names := payload[key]:
            lines.append(f"  {_output.plural(len(names), 'file')} {words}: {_some(names[:SHOWN], len(names))}")
    if not any(payload[key] for key in ("changed", "back", "removed")):
        lines.append("  No file changes.")
    lines.extend(f"  left alone: {name} ({why})" for name, why in list(payload["kept"].items())[:SHOWN])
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


def _folders(target: str, cwd: Any) -> list[str]:
    """The project a hook saves, and with it the checkout the session is in where that is another one: a worktree of the
    same repository, or a repository inside the project, which the project's own states leave out."""
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return [target]
    here, there = (_asked(folder, "rev-parse", "--show-toplevel") for folder in (cwd, target))
    if not here or here == there:
        return [target]
    common = [os.path.realpath(os.path.join(folder, _asked(folder, "rev-parse", "--git-common-dir") or ""))
              for folder in (cwd, target)]
    root = _storage.resolve_path(target)
    if not (there and common[0] == common[1] or _storage.resolve_path(here).is_relative_to(root)):
        return [target]
    return [target, here]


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
    if args.hook == "undo-command" and text and not DISCARDS.search(text):
        return 0
    session = event.get("session_id")
    try:
        for folder in _folders(args.target_dir, event.get("cwd")):
            save(folder, "turn" if args.hook == "undo" else "command", text, session if isinstance(session, str) else None)
    except (OSError, ValueError) as exc:
        print(f"{_policy.PRODUCT} {args.hook} hook: this state was not saved: {exc}", file=sys.stderr)
        return 1
    return 0


def mark(args: Any) -> None:
    """Save the state a build reaches at its start and after each recorded section, so that one section can be undone."""
    if tuple(args.handler) not in (("workflows", "deep_implement_setup"), ("workflows", "deep_implement_record_section")) or getattr(
            args, "implementation_root", None):
        return
    from . import mutable_inputs, state

    try:
        planning = _storage.resolve_path(args.sections_dir).parent
        target = mutable_inputs.target_directory(planning, args.target_dir)
        if args.handler[1] == "deep_implement_record_section":
            label = f"after {args.section}"
        elif state.load_implementation_state(planning).get("completed_sections"):
            return
        else:
            label = f"before the build of {planning.name}"
        if _located(target).in_git:
            save(target, "section", label, _session())
    except (OSError, ValueError) as exc:
        print(f"{_policy.PRODUCT}: this state was not saved for undo: {exc}", file=sys.stderr)
