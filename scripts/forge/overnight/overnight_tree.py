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
from ..undo import undo_save as _undo_save

PATHS = 200  # Per Git command, well under every system's limit.
WAIT = 3  # Seconds that a Git command of someone else may take before its lock looks left behind.
RECORDS = PurePosixPath(_questions.FOLDER).parts[0]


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
    """Whether others take this branch for the project itself."""
    head = _provenance.git(root, "symbolic-ref", "-q", "refs/remotes/origin/HEAD", check=False)
    return branch in ("main", "master") or (head or "").strip() == f"refs/remotes/origin/{branch}"


def own(root: Path, project: Path) -> list[str]:
    """Where a project keeps its brief, plans and records: its folder, or its own part of it where that is the checkout."""
    manifest = _projects.read_manifest(project, [])
    mine = [project] if project != root else [*(root / unit for unit in manifest.splits), root / RECORDS, manifest.path]
    if (brief := manifest.source) and brief.is_relative_to(root) and not any(brief.is_relative_to(path) for path in mine):
        mine.append(brief)
    return [path.relative_to(root).as_posix() for path in mine]


def dirty(root: Path, project: Path | None) -> list[str]:
    """Every file that differs from the last commit, but for those of a project given here. Another repository in here ends with
    a slash."""
    mine = own(root, project) if project else []
    return [name for name in _handover._changed(root) if not _in(name, mine)]


def marks(root: Path, names: Collection[str]) -> dict[str, str]:
    """What stands at each path, so that a later look can tell whether anyone changed it."""
    return {name: _handover._mark(root / name, len(names) > _handover.MANY) for name in names}


def touched(path: Path, moment: float) -> bool:
    """Whether what stands at a path was written after this time, or deleted, which only the folder it was in can tell."""
    while not os.path.lexists(path):
        path = path.parent
    return path.lstat().st_mtime > moment


def commit(root: Path, message: str, project: Path | None = None, also: Iterable[str] = ()) -> str | None:
    """Commit every change that Git does not ignore, or only what is a project's own `also` with some other files. Returns why
    not, such as what a hook said. Another repository in here stays out of it: Git would keep its name, and none of its files."""
    try:
        if project:
            _provenance.git(root, "reset", "--quiet")  # What a session had staged of the rest is not for this commit.
        only = [*own(root, project), *also] if project else None
        _literally(root, [name for name in _handover._changed(root) if not name.endswith("/") and (only is None or _in(name, only))],
                   "add", "--all")
        if _provenance.git(root, "diff", "--cached", "--quiet", check=False) is None:
            _provenance.git(root, "commit", "--quiet", "--message", message, timeout=1800)
    except ValueError as exc:
        return str(exc)
    return None


def _in(name: str, paths: Iterable[str]) -> bool:
    return any(name == path or name.startswith(f"{path}/") for path in paths)


def _literally(root: Path, names: Collection[str], *args: str) -> str:
    """What Git says about these paths, none of them taken for a pattern."""
    listed = list(names)
    return "".join(str(_provenance.git(root, "--literal-pathspecs", *args, "--", *listed[start:start + PATHS]))
                   for start in range(0, len(listed), PATHS))


def saved(root: Path, project: Path, label: str, proven: Collection[str] = ()) -> dict[str, Any] | None:
    """Have `undo` keep a session's unfinished changes, but for what is proven, so that `clear` can take them out of the way.
    None where there are none, or none that it can keep."""
    if not (names := [name for name in dirty(root, project) if name not in proven and not name.endswith("/")]):
        return None
    state, facts, _ = _undo_save.save(root, "aside", label)
    names = [name for name in names if name not in facts["left_out"]]
    return {"state": state["id"], "files": names, "at": tip(root)[1]} if names else None


def clear(root: Path, names: Collection[str]) -> None:
    """Put these files back as the last commit has them. What is not in it goes first: a folder can stand where a file was.
    Where such a folder holds more than these files, it stays, since Git would take away what it ignores in there too."""
    _literally(root, names, "reset", "--quiet", "HEAD")
    committed = set(_literally(root, names, "ls-tree", "-r", "-z", "--name-only", "--full-tree", "HEAD").split("\0"))
    for path in (root / name for name in names if name not in committed):
        path.unlink(missing_ok=True)
        for folder in path.parents:
            if folder == root or folder.is_dir() and any(folder.iterdir()):
                break
            if folder.is_dir():
                folder.rmdir()
    _literally(root, [name for name in names if name in committed and ((root / name).is_symlink() or not (root / name).is_dir())],
               "checkout", "--quiet", "HEAD")


def bring_back(root: Path, aside: Mapping[str, Any]) -> dict[str, Any]:
    """The command that puts back those of the files that nobody has changed since, and those that someone did, with the
    command that shows what they were: putting them back whole would take away what was built since."""
    since = {*_handover._changed(root), *aside["files"]}
    if aside["at"] and _provenance.commit_id(root, aside["at"]):
        since = {*_handover._changed(root),
                 *_literally(root, aside["files"], "diff", "--name-only", "-z", "--no-renames", aside["at"], "HEAD").split("\0")}

    def said(action: str, names: list[str], *more: str) -> str | None:
        return _wording.shell_command(command("undo", action, str(aside["state"]), *more, "--target-dir", str(root),
                                             *(f"--path={name}" for name in names))) if names else None

    changed = [name for name in aside["files"] if name in since]
    return {"command": said("restore", [name for name in aside["files"] if name not in since]), "since": changed,
            "look": said("show", changed, "--diff")}


class Kept:
    """What a session must leave as it was: the user's settings, the brief, and what they have or have not answered.
    `held` is plain data, so that a run that was killed can still tell what a session changed."""

    def __init__(self, project: Path, held: Mapping[str, Any]):
        self.project, self.held = project, held

    @classmethod
    def now(cls, root: Path, project: Path) -> Kept:
        files = [root / _usage.CONFIG, Path(_guard_config.config_path(root)), _projects.read_manifest(project, []).source]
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
            if (now := self._content(path)) != content and not (ended and now is not None and touched(path, ended)):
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
        theirs = {path for path in _storage.entries(folder, "*.json") if ended and touched(path, ended)}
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
