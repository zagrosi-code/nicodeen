"""Keep a run that nobody watches on its own branch: what a session left there, and what was never its to change."""
from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from ..changes import provenance as _provenance
from ..core import output as _output
from ..core import storage as _storage
from ..core.command_args import command
from ..guard import guardrails as _guardrails
from ..implement import usage as _usage
from ..project import handover as _handover
from ..project import projects as _projects
from ..project import questions as _questions
from ..undo import undo as _undo

PATHS = 200  # Per Git command, well under every system's limit.
RECORDS = PurePosixPath(_questions.FOLDER).parts[0]


def tip(root: Path) -> tuple[str | None, str | None]:
    """The branch checked out here, and its last commit."""
    return _handover._branch(root), _provenance.commit_id(root, "HEAD")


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


def dirty(root: Path, project: Path) -> list[str]:
    """Every file that differs from the last commit, but for the project's own."""
    mine = own(root, project)
    return [name for name in _handover._dirty(root) if not any(name == path or name.startswith(f"{path}/") for path in mine)]


def marks(root: Path, names: Collection[str]) -> dict[str, str]:
    """What stands at each path, so that a later look can tell whether anyone changed it."""
    return {name: _handover._mark(root / name, False) for name in names}


def commit(root: Path, message: str, project: Path | None = None) -> str | None:
    """Commit everything that Git does not ignore, or only what is a project's own. Returns why not, such as what a hook said."""
    try:
        paths = [path for path in (own(root, project) if project else ["."])
                 if _provenance.git(root, "--literal-pathspecs", "status", "--porcelain", "--", path)]
        if paths:
            _literally(root, paths, "add", "--all")
            _provenance.git(root, "--literal-pathspecs", "commit", "--quiet", "--message", message, *(["--", *paths] if project else []),
                            timeout=1800)
    except ValueError as exc:
        return str(exc)
    return None


def _literally(root: Path, names: Collection[str], *args: str) -> str:
    """What Git says about these paths, none of them taken for a pattern."""
    listed = list(names)
    return "".join(str(_provenance.git(root, "--literal-pathspecs", *args, "--", *listed[start:start + PATHS]))
                   for start in range(0, len(listed), PATHS))


def set_aside(root: Path, project: Path, label: str, proven: Collection[str] = ()) -> dict[str, Any] | None:
    """Take a session's unfinished changes out of the way of the next unit, but for what is proven. `undo` keeps them."""
    if not set(dirty(root, project)).difference(proven):
        return None
    state, facts, _ = _undo.save(root, "undo", label)
    names = [name for name in dirty(root, project) if name not in facts["left_out"] and name not in proven and not name.endswith("/")]
    _literally(root, names, "reset", "--quiet", "HEAD")
    committed = set(_literally(root, names, "ls-tree", "-r", "-z", "--name-only", "--full-tree", "HEAD").split("\0"))
    _literally(root, [name for name in names if name in committed], "checkout", "--quiet", "HEAD")
    for name in names:
        if name not in committed:
            (root / name).unlink(missing_ok=True)
            for folder in (root / name).parents:
                if folder == root or any(folder.iterdir()):
                    break
                folder.rmdir()
    return {"state": state["id"], "files": names}


def bring_back(root: Path, aside: Mapping[str, Any]) -> str:
    """The command that puts just these files back, whatever was built since."""
    return _output.shell_command(command("undo", "restore", str(aside["state"]), "--target-dir", str(root),
                                         *(f"--path={name}" for name in aside["files"])))


class Kept:
    """What a session must leave as it was: the user's settings, the brief, and what they have or have not answered.
    `held` is plain data, so that a run that was killed can still tell what a session changed."""

    def __init__(self, project: Path, held: Mapping[str, Any]):
        self.project, self.held = project, held

    @classmethod
    def now(cls, root: Path, project: Path) -> Kept:
        files = [root / _usage.CONFIG, Path(_guardrails.config_path(root)), _projects.read_manifest(project, []).source]
        return cls(project, {"files": {str(path): cls._content(path) for path in files if path}, "questions": _questions.load(project)})

    def put_back(self, aside: Path) -> list[str]:
        """Undo what changed of that while a session ran, and say what it was. The changed files go into the folder
        `aside`: the user may have edited one."""
        found = []
        for name, content in self.held["files"].items():
            path = Path(name)
            if (now := self._content(path)) != content:
                if now is not None:
                    _storage.write_bytes(aside / path.name, now.encode("latin-1"))
                if content is None:
                    path.unlink()
                else:
                    _storage.write_bytes(path, content.encode("latin-1"))
                found.append(f"{path.name} changed: {aside / path.name} is that version" if now is not None else f"{path.name} was gone")
        folder, before = _questions.Place(self.project).folder, self.held["questions"]
        for path in _storage.entries(folder, "*.json"):
            if path.stem not in before and self._state(path) == "answered":
                _storage.write_json(path, {**_storage.load_json(path), "state": "open", "answer": None})
                found.append(f"a session answered its own question {path.stem}")
        for name, question in before.items():
            now = self._state(folder / f"{name}.json")
            if now is None or now == "answered" != question["state"]:
                _questions.save(self.project, question)
                found.append(f"a session {'removed' if now is None else 'answered'} the question {name}")
        return found

    @staticmethod
    def _content(path: Path) -> str | None:
        """A file's bytes in a form that JSON can hold."""
        return path.read_bytes().decode("latin-1") if path.is_file() else None

    @staticmethod
    def _state(path: Path) -> str | None:
        try:
            question = _storage.load_json(path)
        except (OSError, ValueError):
            return None
        return question.get("state") if isinstance(question, dict) else None
