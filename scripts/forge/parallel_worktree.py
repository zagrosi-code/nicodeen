"""A worktree for one worker: made from a named commit, able to run the project's checks, and removed only once its work is in."""

from __future__ import annotations

from collections.abc import Collection, Generator, Iterable, Iterator
from contextlib import contextmanager
import fnmatch
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
from typing import NamedTuple

from . import child_process as _child_process
from . import mutable_inputs as _mutable_inputs
from . import output as _output
from . import parallel_ledger as _ledger
from . import policy as _policy
from . import provenance as _provenance
from . import storage as _storage
from .team_git import _REPOSITORY_ENV

INCLUDE = ".worktreeinclude"  # The ignored files that every new worktree gets, in the words of a .gitignore. Claude Code reads it too.
PLANS = f"{_policy.STATE_DIRS[0]}/plans"  # Where a worktree keeps a plan that lives outside the repository.
SET_UP_SECONDS, GIT_SECONDS, PROBE_SECONDS = 1200, 600, 180
NPM = ("npm", "ci", "--prefer-offline", "--no-audit", "--no-fund")
YARN = (("--immutable",), ("--frozen-lockfile",))  # From version 2 on, and before it.
# A lock file, what its install leaves beside it, and the command that installs exactly what the lock file says.
INSTALLS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("package-lock.json", ("node_modules",), NPM),
    ("npm-shrinkwrap.json", ("node_modules",), NPM),
    ("pnpm-lock.yaml", ("node_modules",), ("pnpm", "install", "--frozen-lockfile")),
    ("yarn.lock", ("node_modules", ".pnp.cjs"), ("yarn", "install")),
    ("bun.lock", ("node_modules",), ("bun", "install", "--frozen-lockfile")),
    ("bun.lockb", ("node_modules",), ("bun", "install", "--frozen-lockfile")),
    ("uv.lock", (".venv",), ("uv", "sync", "--frozen")),
    ("poetry.lock", (".venv",), ("poetry", "install")),
    ("Gemfile.lock", ("vendor/bundle",), ("bundle", "install")),
    ("composer.lock", ("vendor",), ("composer", "install")),
)
MISSED = (".env", ".env.*", ".venv", "venv", "node_modules")  # Ignored files and folders that checks often need.


class Install(NamedTuple):
    folder: str  # From the checkout's root; "." for the root itself.
    command: list[str]

    @property
    def shown(self) -> str:
        return _output.pretty_command(self.command) + ("" if self.folder == "." else f" in {self.folder}")


class SetUpError(ValueError):
    """A worktree that cannot be made or cannot run the project's checks."""


class Desk(NamedTuple):
    """Whose worktree a command runs in: its worker's number, the coordinator's checkout and the worktree."""
    number: int
    root: Path
    folder: Path


def _moved(part: str, desk: Desk) -> str:
    """A path into the coordinator's checkout as the same place in the worktree, where there is one."""
    real = os.path.realpath(part) if os.path.isabs(part) else part
    if real != str(desk.root) and not real.startswith(f"{desk.root}{os.sep}"):
        return part
    there = desk.folder / os.path.relpath(real, desk.root)
    return str(there) if there.exists() else part


def environment(desk: Desk | None = None) -> dict[str, str]:
    """What Git and a worker's commands run with. No variable leads Git to another repository, and nothing asks a question. With a virtual
    environment of the coordinator's checkout on PATH, checks in the worktree would test the coordinator's files: they get the worktree's."""
    kept = {key: value for key, value in os.environ.items() if key not in _REPOSITORY_ENV} | {"GIT_TERMINAL_PROMPT": "0"}
    if desk is None:
        return kept
    return {key: os.pathsep.join(_moved(part, desk) for part in value.split(os.pathsep)) for key, value in kept.items()} | {_ledger.NUMBER: str(desk.number)}


def run(folder: Path, command: list[str], *, seconds: float = GIT_SECONDS, desk: Desk | None = None) -> tuple[int, str]:
    """Run a command the way the user would; its exit code and the end of what it said."""
    env = environment(desk)
    if desk and (found := shutil.which(command[0], path=env.get("PATH"))):  # Else this process's own PATH is searched for the program.
        command = [found, *command[1:]]
    done = _child_process.execute(command, folder, timeout=seconds, env=env, inherit_env=False)
    said = "\n".join(filter(None, (done["stdout"].strip(), done["stderr"].strip())))
    return done["returncode"], f"it took longer than {seconds:g} seconds\n{said}" if done["timed_out"] else said


def git(folder: Path, *args: str, seconds: float = GIT_SECONDS) -> str:
    """What a Git command that changes something says; ValueError when it fails. The user's settings and hooks apply."""
    code, said = run(folder, ["git", *args], seconds=seconds)
    if code:
        raise ValueError(f"git {args[0]} failed: {_end(said)}")
    return said


def _end(said: str, lines: int = 12) -> str:
    return "\n".join(said.splitlines()[-lines:]) or "it said nothing"


def changed(folder: Path, leave_out: Iterable[str] = (), *, untracked: bool = True, staged: bool = True) -> list[str]:
    """The files that differ from the last commit, or only what is not staged, but none of the plan's."""
    out = [f":(exclude,top,literal){name}" for name in leave_out]
    listed = _provenance.git(folder, "status", "--porcelain=v1", "-z", f"--untracked-files={'all' if untracked else 'no'}", "--no-renames", "--", ":/", *out) or ""
    return sorted({entry[3:] for entry in listed.split("\0") if entry and (staged or entry[1] != " ")})


def plan_paths(planning: Path, target: Path, root: Path) -> list[str]:
    """The files and folders of a checkout that hold the plan and not code, from its root."""
    scope = {planning.parent} if (planning.parent / "project-manifest.md").is_file() and planning.parent != root else (
        _mutable_inputs.plan_scope(planning, target))
    return sorted(path.relative_to(root).as_posix() for path in scope if path.is_relative_to(root) and path != root)


# Making one

def installs(root: Path) -> list[Install]:
    """The installs that this checkout has and a fresh one lacks."""
    tracked = _provenance.git(root, "ls-files", "-z", "--", *(f":(glob)**/{name}" for name, *_ in INSTALLS)) or ""
    found: dict[str, Install] = {}
    for path in sorted(filter(None, tracked.split("\0"))):
        name, folder = PurePosixPath(path).name, PurePosixPath(path).parent
        for lock, leaves, command in INSTALLS:
            if name == lock and any(os.path.lexists(root / folder / item) for item in leaves):
                newer = (root / folder / ".yarnrc.yml").is_file()
                words = [*command, *(YARN[0 if newer else 1] if lock == "yarn.lock" else ())]
                found.setdefault(f"{folder}:{leaves[0]}", Install(str(folder), words))
    return list(found.values())


def _ignored(root: Path, *patterns: str) -> list[str]:
    return [name for name in (_provenance.git(root, "ls-files", "-z", "--others", "--ignored", *patterns) or "").split("\0") if name]


def included(root: Path) -> list[str]:
    """The ignored files that the project wants in every worktree."""
    if not (root / INCLUDE).is_file():
        return []
    wanted = _ignored(root, f"--exclude-from={root / INCLUDE}")
    ignored = _provenance.git_bytes(root, "check-ignore", "-z", "--stdin", data="\0".join(wanted).encode("utf-8", "surrogateescape"), check=False)
    return [os.fsdecode(name) for name in (ignored or b"").split(b"\0") if name]


def missed(root: Path, installed: Collection[Install], copied: Collection[str]) -> list[str]:
    """What this checkout has, a fresh one lacks, and checks often need: local settings and environments."""
    made = {str(PurePosixPath(item.folder) / leaf) for item in installed for lock, leaves, command in INSTALLS
            if command[0] == item.command[0] for leaf in leaves}
    return [name.rstrip("/") for name in _ignored(root, "--exclude-standard", "--directory")
            if any(fnmatch.fnmatch(PurePosixPath(name).name, pattern) for pattern in MISSED)
            and name.rstrip("/") not in made and name not in copied]


def _free(folder: Path, branch: str, root: Path) -> tuple[Path, str]:
    """A folder and a branch that are not there yet."""
    for number in range(1, 100):
        more = "" if number == 1 else f"-{number}"
        path, name = folder.with_name(folder.name + more), branch + more
        if not os.path.lexists(path) and _provenance.commit_id(root, f"refs/heads/{name}") is None:
            return path, name
    raise SetUpError(f"{folder} and 98 folders after it exist already: remove those that are done.")


def make(root: Path, start: str, folder: Path, branch: str, plan: list[str], planning: Path) -> tuple[Path, str, Path]:
    """A worktree at a commit, on a branch of its own, with the plan as it is now: its folder, its branch and its copy of the plan."""
    folder, branch = _free(folder, branch, root)
    try:
        folder.parent.mkdir(parents=True, exist_ok=True)
        _hide(root, folder.parent)
        git(root, "worktree", "add", "-b", branch, str(folder), start)
    except (OSError, ValueError) as exc:
        undo(root, folder, branch, start)
        raise SetUpError(f"no worktree could be made at {folder}: {exc}. Name another place with --worktrees.") from exc
    folder = folder.resolve()
    if (root / ".gitmodules").is_file() and re.search(r"^[ +U]", _provenance.git(root, "submodule", "status", check=False) or "", re.MULTILINE):
        git(folder, "submodule", "update", "--init", "--recursive")
    if planning.is_relative_to(root):
        for name in plan:
            _copy(root / name, folder / name)
        copy = folder / planning.relative_to(root)
    else:
        copy = folder / PLANS / planning.name
        _copy(planning, copy)
    for name in included(root):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / name, folder / name, follow_symlinks=False)
    return folder, branch, copy


def _hide(root: Path, folder: Path) -> None:
    """Keep worktrees that the user wants inside the checkout out of its commits."""
    if folder.resolve().is_relative_to(root) and _provenance.git(root, "check-ignore", "-q", "--", str(folder), check=False) is None:
        exclude = _ledger.common_dir(root) / "info/exclude"
        exclude.parent.mkdir(exist_ok=True)
        with exclude.open("a", encoding="utf-8") as handle:
            handle.write(f"\n# Worktrees of nicodeen's parallel workers.\n/{folder.resolve().relative_to(root).as_posix()}/\n")


def _copy(source: Path, place: Path) -> None:
    """The plan as it is, which may differ from the commit or not be in it at all."""
    if source.is_dir():
        shutil.rmtree(place, ignore_errors=True)
        shutil.copytree(source, place, symlinks=True, ignore=shutil.ignore_patterns("*.lock"))
    elif source.is_file():
        place.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, place)


def undo(root: Path, folder: Path, branch: str, start: str) -> None:
    """Take back a worktree that was just made and that nobody worked in."""
    if folder.exists():
        run(root, ["git", "worktree", "remove", "--force", str(folder)])
        shutil.rmtree(folder, ignore_errors=True)
    run(root, ["git", "worktree", "prune"])
    if _provenance.commit_id(root, f"refs/heads/{branch}") == start:
        run(root, ["git", "branch", "-D", branch])
    for parent in (folder.parent, folder.parent.parent):
        try:
            parent.rmdir()  # Only an empty one goes.
        except OSError:
            break


def set_up(desk: Desk, commands: Iterable[Install]) -> None:
    for item in commands:
        code, said = run(desk.folder / item.folder, item.command, seconds=SET_UP_SECONDS, desk=desk)
        if code:
            raise SetUpError(f"{item.shown} failed there: {_end(said)}")


def quickest(planning: Path) -> list[str]:
    """The quickest check that passed for this plan before, to try a new worktree with; empty when there is none."""
    found: list[tuple[float, list[str]]] = []
    folder = planning / "implementation/verification"
    for path in [*folder.glob("*.json"), *folder.glob("history/*/*.json")]:
        try:
            saved = _storage.load_json(path)
        except (OSError, ValueError):
            continue
        if saved.get("source") == "captured" and saved.get("outcome") == "passed" and isinstance(saved.get("seconds"), int | float):
            found.append((saved["seconds"], saved["command"]))
    seconds, command = min(found, key=lambda item: item[0], default=(0.0, []))
    return command if seconds < PROBE_SECONDS / 2 else []


def probe(desk: Desk, target: Path, command: list[str]) -> None:
    """Fail when a check does not pass in a new worktree although it passes in the coordinator's checkout."""
    code, said = run(target, command, seconds=PROBE_SECONDS, desk=desk)
    here = desk.root / target.relative_to(desk.folder)
    if code and run(here, command, seconds=PROBE_SECONDS)[0] == 0:
        raise SetUpError(f"a check that passes here fails there, so the worktree lacks something: {_output.pretty_command(command)}\n{_end(said)}")


# Its work

def _tracked(folder: Path, plan: Iterable[str]) -> list[str]:
    """The parts of the plan that are committed, as Git takes them."""
    return [f":(literal,top){name}" for name in plan if _provenance.git(folder, "ls-files", "-z", "--", f":(literal,top){name}")]


@contextmanager
def without(folder: Path, plan: Collection[str]) -> Generator[None]:
    """A worktree whose copy of the plan stands aside, so that Git can merge into it."""
    put_back(folder, plan)
    aside = folder.with_name(f"{folder.name}.plan")
    aside.mkdir()
    try:
        for number, name in enumerate(plan):
            if os.path.lexists(folder / name):
                os.replace(folder / name, aside / str(number))
        if tracked := _tracked(folder, plan):
            git(folder, "restore", "--staged", "--worktree", "--", *tracked)
        yield
    finally:
        put_back(folder, plan)


def put_back(folder: Path, plan: Collection[str]) -> None:
    """Give a worktree its copy of the plan again, also after a command that ended while it stood aside."""
    aside = folder.with_name(f"{folder.name}.plan")
    for number, name in enumerate(plan):
        if os.path.lexists(held := aside / str(number)):
            if (place := folder / name).is_dir():
                shutil.rmtree(place)
            place.unlink(missing_ok=True)
            place.parent.mkdir(parents=True, exist_ok=True)
            os.replace(held, place)
    if aside.is_dir():
        aside.rmdir()


def collect(folder: Path, branch: str, plan: Collection[str], base: str, message: str) -> str:
    """Commit everything a worker left, but nothing of the plan, on its own branch, as the user commits: with their name and hooks."""
    if (_provenance.git(folder, "symbolic-ref", "-q", "--short", "HEAD", check=False) or "").strip() != branch:
        raise ValueError(f"{folder} is not on {branch} any more: go back to it with git switch.")
    for again in (False, True):
        git(folder, "add", "--all", "--", ":/", *(f":(exclude,top,literal){name}" for name in plan))
        if plan:  # A worker that committed by itself may have taken its copy of the plan along.
            git(folder, "reset", "-q", base, "--", *(f":(literal,top){name}" for name in plan))
        if _provenance.git(folder, "diff", "--cached", "--quiet", check=False) is not None and not _provenance.commit_id(folder, "MERGE_HEAD"):
            break
        try:
            git(folder, "commit", "-q", *(["--no-edit", "--cleanup=strip"] if _provenance.commit_id(folder, "MERGE_HEAD") else ["-m", message]))
            break
        except ValueError:
            if again or not changed(folder, plan, staged=False):
                raise  # Else a hook, such as a formatter, changed files and wants them added again.
    return _provenance.commit_id(folder, "HEAD") or ""


def snapshot(folder: Path, plan: Collection[str]) -> str:
    """A commit of a worktree as it is now, on no branch and without touching its index, to try a merge with."""
    head = _provenance.commit_id(folder, "HEAD") or ""
    index = Path(os.path.join(folder, (_provenance.git(folder, "rev-parse", "--git-path", "index") or "").strip()))
    with tempfile.TemporaryDirectory(prefix="nicodeen-snapshot-", ignore_cleanup_errors=True) as temporary:
        copy = Path(temporary) / "index"
        shutil.copy2(index, copy)
        env = {**environment(), "GIT_INDEX_FILE": str(copy)}

        def step(*args: str) -> str:
            done = _child_process.execute(["git", *args], folder, timeout=GIT_SECONDS, env=env, inherit_env=False)
            if done["returncode"]:
                raise ValueError(f"git {args[0]} failed: {_end(done['stderr'])}")
            return done["stdout"].strip()

        step("add", "--all", "--", ":/", *(f":(exclude,top,literal){name}" for name in plan))
        tree = step("write-tree")
        if tree == (_provenance.git(folder, "rev-parse", "HEAD^{tree}") or "").strip():
            return head
        return step("-c", "user.name=nicodeen", "-c", "user.email=nicodeen@example.invalid", "commit-tree", tree, "-p", head, "-m", "a look ahead")


# Removing one

def _submodules(folder: Path) -> Iterator[Path]:
    listed = _provenance.git(folder, "ls-files", "-z", "--stage") or ""
    for entry in listed.split("\0"):
        if entry.startswith("160000 ") and (place := folder / entry.partition("\t")[2]).joinpath(".git").exists():
            yield place
            yield from _submodules(place)


def is_checkout(folder: Path) -> bool:
    """Whether a folder still is a worktree of its own. In one that Git half removed, its commands would reach the checkout around it."""
    return (folder / ".git").is_file() and _provenance.repo_root(folder) == folder


def unsaved(root: Path, folder: Path, branch: str, plan: Collection[str]) -> str:
    """What would be lost with a worktree, or nothing: its commits have to be in this checkout's branch and its files committed."""
    if not is_checkout(folder):
        return "it is no worktree any more, so what is left there is yours to look at"
    commits = [commit for name in ("HEAD", f"refs/heads/{branch}") if (commit := _provenance.commit_id(folder, name))]
    if not all(_provenance.is_ancestor(root, commit, "HEAD") for commit in commits):
        return "it has commits that are not merged"
    if left := changed(folder, plan):
        return f"it has changes that are not committed: {', '.join(left[:5])}" + (f" and {len(left) - 5} more" if len(left) > 5 else "")
    for place in _submodules(folder):
        inside = _provenance.git(place, "log", "--oneline", "-n1", "HEAD", "--not", "--remotes", check=False)
        if inside or changed(place):
            return f"its submodule {place.relative_to(folder)} has work that is nowhere else"
    return ""


def remove(root: Path, folder: Path, branch: str, plan: Collection[str]) -> str:
    """Remove a worktree whose work is in; why it stays, or nothing when it is gone."""
    if folder.is_dir():
        if why := unsaved(root, folder, branch, plan):
            return why
        if plan:  # The copy of the plan holds what its worker recorded, which counts for this worktree alone.
            if tracked := _tracked(folder, plan):
                git(folder, "restore", "--staged", "--worktree", "--", *tracked)
            git(folder, "clean", "-fdq", "--", *(f":(literal,top){name}" for name in plan))
        try:
            git(root, "worktree", "remove", *(["--force"] if any(_submodules(folder)) else []), str(folder))  # Git asks for it with submodules.
        except ValueError as exc:
            return str(exc)
    else:
        git(root, "worktree", "prune")
    if commit := _provenance.commit_id(root, f"refs/heads/{branch}"):
        if not _provenance.is_ancestor(root, commit, "HEAD"):
            return f"the branch {branch} has commits that are not merged"
        git(root, "branch", "-d", branch)
    for parent in (folder.parent, folder.parent.parent):
        try:
            parent.rmdir()
        except OSError:
            break
    return ""
