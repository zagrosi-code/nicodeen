"""Keep a run that nobody watches on its own branch: what a session left there, and what was never its to change."""
from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
import os
from pathlib import Path, PurePosixPath
import time
from typing import Any

from ..changes import provenance as _provenance
from ..core import storage as _storage
from ..core import wording as _wording
from ..core.command_args import command
from ..guard import guard_config as _guard_config
from ..implement import usage as _usage
from ..project import handover as _handover
from ..project import projects as _projects
from ..project import questions as _questions
from ..undo import undo_pick as _undo_pick
from ..undo import undo_plan as _undo_plan
from ..undo import undo_save as _undo_save
from ..undo import undo_scan as _undo_scan
from ..undo import undo_store as _undo_store

PATHS = 200  # Per Git command, well under every system's limit.
WAIT = 3  # Seconds that a Git command of someone else may take before its lock looks left behind.
RECORDS = PurePosixPath(_questions.FOLDER).parts[0]
SHARED = ("main", "master", "trunk", "develop", "development", "production")
HOOKS = (".claude/settings.json", ".claude/settings.local.json")  # What these name runs in the next session, outside every rule.


def tip(root: Path) -> tuple[str | None, str | None]:
    """The branch checked out here, and its last commit."""
    return _handover._branch(root), _provenance.commit_id(root, "HEAD")


def locked(root: Path) -> Path | None:
    """The lock that a Git command takes to write its index, where it stays for longer than most commands do."""
    lock = root / str(_provenance.git(root, "rev-parse", "--git-path", "index.lock")).removesuffix("\n")
    until = time.monotonic() + WAIT
    while lock.exists():
        if time.monotonic() > until:
            return lock
        time.sleep(.1)
    return None


def shared(root: Path, branch: str) -> bool:
    """Whether this branch is the project itself to others, by its name or since there is no other here."""
    head = _provenance.git(root, "symbolic-ref", "-q", "refs/remotes/origin/HEAD", check=False)
    return (branch in SHARED or (head or "").strip() == f"refs/remotes/origin/{branch}"
            or str(_provenance.git(root, "for-each-ref", "--format=%(refname)", "refs/heads")).split() == [f"refs/heads/{branch}"])


def holds(root: Path, commit: str) -> bool:
    """Whether the branch checked out here has all that a commit brings, by itself or squashed into one of its own."""
    if _provenance.is_ancestor(root, commit, "HEAD"):
        return True
    merged = _provenance.git(root, "merge-tree", "--write-tree", "HEAD", commit, check=False)  # Git before 2.38 cannot tell.
    return merged is not None and merged == _provenance.git(root, "rev-parse", "HEAD^{tree}")


def unable(root: Path) -> str | None:
    """Why Git could add no commit here, such as a missing name or a key that does not sign. It makes one that nothing
    points at to see that."""
    if not (tree := _provenance.git(root, "rev-parse", "--verify", "-q", "HEAD^{tree}", check=False)):
        return None  # The first commit will show it.
    try:
        _provenance.git(root, "commit-tree", *(["-S"] if signed(root) else []), "-p", "HEAD", "-m", "Can Git commit here?", tree.strip())
    except ValueError as exc:
        return str(exc)
    return None


def signed(root: Path) -> bool:
    return (_provenance.git(root, "config", "--type=bool", "commit.gpgsign", check=False) or "").strip() == "true"


def own(root: Path, project: Path) -> list[str]:
    """Where a project keeps its brief, plans and records: its folder, or its own part of it where that is the checkout."""
    manifest = _projects.read_manifest(project, [])
    mine = [project] if project != root else [*(root / unit for unit in manifest.splits), root / RECORDS, manifest.path]
    return [name for path in (*mine, manifest.source) if path and (name := _undo_pick.inside(root, path, root))]


def within(root: Path, names: Iterable[str], paths: Iterable[str]) -> set[str]:
    """Which of these names are one of the paths or lie in it, as this disk tells names apart: most of those on a Mac take
    letter case and accents that are spelled otherwise for the same."""
    same = _undo_store.fold_name if os.path.lexists(root / ".GIT") else str
    places = {same(path.rstrip("/")) for path in paths}
    return {name for name in names if not places.isdisjoint(map(same, _undo_scan.lineage(name)))}


def dirty(root: Path, project: Path | None, never: Iterable[str] = ()) -> list[str]:
    """Every file that differs from the last commit, but for those of a project given here and those `never` to be committed.
    Another repository in here ends with a slash."""
    names = _handover._changed(root)
    out = within(root, names, [*(own(root, project) if project else ()), *never])
    return [name for name in names if name not in out]


def committed(root: Path, since: str | None, names: Collection[str]) -> set[str]:
    """Which of these files the commits after one changed: all of them, where that commit is gone."""
    if not since or not _provenance.commit_id(root, since):
        return {*names}
    return {*_literally(root, names, "diff", "--name-only", "-z", "--no-renames", since, "HEAD").split("\0")} - {""}


def exposed(root: Path, names: Collection[str]) -> dict[str, bool]:
    """Which files under these paths, all of which Git ignored once, it does not ignore now, and whether someone has committed
    each of them."""
    known = {*_literally(root, [name.rstrip("/") for name in names], "ls-files", "-z").split("\0")} - {""}
    return {name: name in known for name in sorted(known | within(root, _handover._changed(root), names))}


def marks(root: Path, names: Collection[str]) -> dict[str, str]:
    """What stands at each path, so that a later look can tell whether anyone changed it."""
    return {name: _handover._mark(root / name, len(names) > _handover.MANY) for name in names}


def touched(path: Path, moment: float) -> bool:
    """Whether what stands at a path was written after this time, or deleted, which only the folder it was in can tell."""
    while not os.path.lexists(path):
        path = path.parent
    return path.lstat().st_mtime > moment


def commit(root: Path, message: str, project: Path | None = None, also: Iterable[str] = (), never: Iterable[str] = ()) -> str | None:
    """Commit every change that Git does not ignore, or only what is a project's own `also` with some other files, but nothing
    of what is `never` to be committed. Returns why not, such as what a hook said. Another repository in here stays out of it:
    Git would keep its name, and none of its files."""
    locked(root)  # Another Git command may be about to end.
    try:
        if project:
            _provenance.git(root, "reset", "--quiet")  # What a session had staged of the rest is not for this commit.
        names = [name for name in _handover._changed(root) if not name.endswith("/")]
        if out := within(root, names, never) | _foreign(root, names):
            _literally(root, out, "reset", "--quiet", "HEAD")
        only = within(root, names, [*own(root, project), *also]) if project else {*names}
        _commit(root, message, sorted(only - out))
    except ValueError as exc:
        return str(exc)
    return None


def _commit(root: Path, message: str, names: list[str]) -> None:
    for again in (False, True):
        there = [name for name in names if os.path.lexists(root / name)]
        _literally(root, there, "add", "--all")
        _literally(root, sorted({*names} - {*there}), "rm", "--quiet", "--cached", "--ignore-unmatch")  # Even where that is staged.
        if _provenance.git(root, "diff", "--cached", "--quiet", check=False) is not None:
            return
        try:
            _provenance.git(root, "commit", "--quiet", "--message", message, timeout=1800)
            return
        except ValueError:  # A hook that formats what it is given refuses that once, and takes what it made of it.
            if again or not _literally(root, names, "diff", "--name-only"):
                raise


def _foreign(root: Path, names: Iterable[str]) -> set[str]:
    """Which of these are repositories of their own that someone staged, and that the last commit does not know."""
    folders = {name for name in names if (root / name).is_dir() and not (root / name).is_symlink()}
    return folders - _in_head(root, folders)


def _in_head(root: Path, names: Collection[str]) -> set[str]:
    """What the last commit has at these paths."""
    return {*_literally(root, names, "ls-tree", "-r", "-z", "--name-only", "--full-tree", "HEAD").split("\0")}


def _literally(root: Path, names: Collection[str], *args: str) -> str:
    """What Git says about these paths, none of them taken for a pattern."""
    listed = list(names)
    return "".join(str(_provenance.git(root, "--literal-pathspecs", *args, "--", *listed[start:start + PATHS]))
                   for start in range(0, len(listed), PATHS))


def saved(root: Path, label: str, names: Iterable[str]) -> dict[str, Any] | None:
    """Have `undo` keep these files, so that `clear` can take them out of the way. None where it can keep none of them."""
    if not (names := list(names)):
        return None
    state, facts, store = _undo_save.save(root, "aside", label)
    out = {store.same(name.rstrip("/")) for name in facts["left_out"]}
    names = [name for name in names if out.isdisjoint(map(store.same, _undo_scan.lineage(name)))]
    return {"state": state["id"], "files": names, "at": tip(root)[1]} if names else None


def clear(root: Path, names: Collection[str]) -> None:
    """Put these files back as the last commit has them. What is not in it goes first: a folder can stand where a file was.
    Where such a folder holds more than these files, it stays, since Git would take away what it ignores in there too."""
    _literally(root, names, "reset", "--quiet", "HEAD")
    known = _in_head(root, names)
    for path in (root / name for name in names if name not in known):
        path.unlink(missing_ok=True)
        for folder in path.parents:
            if folder == root or folder.is_dir() and any(folder.iterdir()):
                break
            if folder.is_dir():
                folder.rmdir()
    _literally(root, [name for name in names if name in known and ((root / name).is_symlink() or not (root / name).is_dir())],
               "checkout", "--quiet", "HEAD")


def bring_back(root: Path, aside: Mapping[str, Any]) -> dict[str, Any]:
    """The command that puts back those of the files that nobody has changed since, and those that someone did, with the
    command that shows what they were: putting them back whole would take away what was built since. None of that where
    undo no longer has them."""
    if _held(root, aside) is None:
        return {"command": None, "since": [], "look": None}
    since = {*_handover._changed(root), *committed(root, aside["at"], aside["files"])}

    def said(action: str, names: list[str], *more: str) -> str | None:
        return _wording.shell_command(command("undo", action, str(aside["state"]), *more, "--target-dir", str(root),
                                             *(f"--path={name}" for name in names))) if names else None

    changed = [name for name in aside["files"] if name in since]
    return {"command": said("restore", [name for name in aside["files"] if name not in since]), "since": changed,
            "look": said("show", changed, "--diff")}


def _held(root: Path, aside: Mapping[str, Any]) -> dict[str, Any] | None:
    """The state in which undo keeps this, which it drops once it is too old."""
    if (store := _undo_store.find_store(root)) is None:
        return None
    return next((state for state in _undo_save.read_states(store)["states"] if state["id"] == aside["state"]), None)


def lay_out(root: Path, aside: Mapping[str, Any], place: Path) -> list[str]:
    """Write what is set aside into a folder, each file under its own path, for a session whose sandbox closes Git's folder,
    where undo keeps it. Returns the files that this work had deleted."""
    store, state = _undo_store.open_store(root), _held(root, aside)
    assert state is not None
    there = {store.same(name): name for name in _undo_plan.tree_entries(store, state["tree"])}
    with _undo_store.scratch_index(store) as index:
        store.git("read-tree", state["tree"], index=index)
        store.git("checkout-index", "--quiet", "--force", f"--prefix={place.as_posix()}/", "-z", "--stdin", index=index,
                  data=_undo_store.join_names(there[key] for name in aside["files"] if (key := store.same(name)) in there))
    return [name for name in aside["files"] if store.same(name) not in there]


class Kept:
    """What a session must leave as it was: the user's settings, the brief, and what they have or have not answered.
    `held` is plain data, so that a run that was killed can still tell what a session changed."""

    def __init__(self, project: Path, held: Mapping[str, Any]):
        self.project, self.held = project, held

    @classmethod
    def now(cls, root: Path, project: Path, unit: str | None = None) -> Kept:
        """What stands there now. A session on one unit leaves the list of all units alone, too."""
        manifest = _projects.read_manifest(project, [])
        files = [root / _usage.CONFIG, Path(_guard_config.config_path(root)), *(root / name for name in HOOKS), manifest.source,
                 manifest.path if unit else None]
        return cls(project, {"files": {str(path): cls._content(path) for path in files if path}, "questions": _questions.load(project)})

    def paths(self) -> list[Path]:
        """The files that a session may not write to; the questions it asks go through the helper."""
        return [*map(Path, self.held["files"]), _questions.Place(self.project).folder]

    def put_back(self, aside: Path, levels: Mapping[str, str], ended: float | None = None) -> list[str]:
        """Undo what changed of that while a session ran, and say what it was. The changed files go into the folder
        `aside`: the user may have edited one. `levels` is the policy that says which questions may be assumed. What was
        written after the session `ended`, where that was a while ago, is the user's and stays."""
        found = []
        for name, content in self.held["files"].items():
            path = Path(name)
            if (now := self._content(path)) != content and not (ended is not None and now is not None and touched(path, ended)):
                if now is not None:
                    _storage.write_bytes(aside / path.name, now.encode("latin-1"))
                if content is None:
                    path.unlink()
                else:
                    _storage.write_bytes(path, content.encode("latin-1"))
                found.append(f"{path.name} changed: {aside / path.name} is that version" if now is not None else f"{path.name} was gone")
        return [*found, *self._questions_back(aside, levels, ended)]

    def _questions_back(self, aside: Path, levels: Mapping[str, str], ended: float | None) -> Iterator[str]:
        folder, before = _questions.Place(self.project).folder, self.held["questions"]
        theirs = {path for path in _storage.entries(folder, "*.json") if ended is not None and touched(path, ended)}
        for path in _storage.entries(folder, "*.json"):
            if path in theirs:
                continue
            now, earlier = self._question(path), before.get(path.stem)
            if now is None and earlier is None:
                _storage.write_bytes(aside / path.name, path.read_bytes())
                path.unlink()
                yield f"{path.name} was no question that anyone could read: {aside / path.name} is that file"
            elif now and now["state"] != "open" and (
                    earlier is None and (now["state"] == "answered" or levels.get(now["topic"]) != "assume")):
                _questions.save(self.project, {**now, "state": "open", "answer": None})
                yield f"a session {now['state']} what only you can say about {path.stem}"
        for name, question in before.items():
            now = self._question(path := folder / f"{name}.json")
            if path not in theirs and (now is None or not _questions.only_added(question, now)):
                gone = not path.exists()
                _questions.save(self.project, question)
                yield f"the question {name} was {'gone' if gone else 'changed'}"

    @staticmethod
    def _content(path: Path) -> str | None:
        """A file's bytes in a form that JSON can hold."""
        return path.read_bytes().decode("latin-1") if path.is_file() else None

    @staticmethod
    def _question(path: Path) -> dict[str, Any] | None:
        try:
            question = _storage.load_json(path)
        except (OSError, ValueError):
            return None
        return question if _questions.sound(question, path.stem) else None
