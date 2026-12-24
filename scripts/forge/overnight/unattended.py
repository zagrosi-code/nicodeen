"""What a session that nobody watches may do through the helper: only what the user approved before it started."""
from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import re
import shlex
from typing import Any

from ..core import headless as _headless
from ..core import storage as _storage
from ..core import wording as _wording

MARKER = "NICODEEN_UNATTENDED"  # In the environment of a run's sessions: the run's folder.
APPROVED = "approved.json"  # There: the policy, and the commands a session may give the helper to run, or null for any.
LOOK = .5  # Seconds: another look at the same lock is over long before.
# A name that says it reaches others or throws data away, as in `deploy:test` or `reset-test-db`.
UNSAFE = re.compile(r"(?:^|[\s/:_-])(?:deploy|publish|release|upload|push|reset|drop|wipe|purge|destroy|prune|seed|migrate|prod|production)"
                    r"(?:$|[\s:._A-Z-])")
# Programs whose arguments are further tasks: `make test deploy` does both.
TASKS = ("make", "gmake", "gradle", "gradlew", "mvn", "mvnw", "ant", "rake", "just", "task", "nox", "invoke", "bazel")
STATE, ROUNDS = "run.json", "rounds"  # There too: how far the run is, and a folder for each of its sessions.
VERSION = 1  # Of that state.
ANSWERS = "answers"  # And what the user answered while a session ran, which the runner takes in after it.


def folder(target: Path) -> Path:
    """Where a run over this checkout keeps its state: in Git's own folder, which both hosts keep a session from changing."""
    said = _storage.git(["rev-parse", "--absolute-git-dir"], target)
    if said.returncode:
        raise ValueError(f"{target} is not in a Git checkout.")
    return Path(said.stdout.removesuffix("\n")) / "nicodeen/overnight"


def away(target: Path) -> str | None:
    """The branch that the last run here built on, where another one is checked out now."""
    try:
        state = load(folder(target))
        here = _storage.git(["symbolic-ref", "-q", "--short", "HEAD"], target).stdout.removesuffix("\n")
    except (OSError, ValueError):
        return None
    return branch if state and (branch := state["asked"]["branch"]) != here else None


def running(target: Path) -> Path | None:
    """The folder of the run that is going on in this checkout."""
    try:
        place = folder(target)
    except (OSError, ValueError):  # Not a Git checkout, or no Git.
        return None
    if not (place / "run.lock").exists():
        return None
    try:
        with _storage.file_lock(place / "run", LOOK):
            return None
    except TimeoutError:
        return place
    except PermissionError:  # A sandbox can keep Git's folder as it is, such as that of a Codex session that someone watches.
        return place if _headless.held(place / "run.lock") else None


def load(folder: Path) -> dict[str, Any] | None:
    """The state of the last run over a checkout."""
    path = folder / STATE
    state = _storage.load_json(path) if path.is_file() else None
    if state is not None and state.get("version") != VERSION:
        raise ValueError(f"Another version of nicodeen wrote {path}. Go on with that one, or move the file away to start anew.")
    return state


def session_folder(folder: Path, number: int) -> Path:
    return folder / ROUNDS / f"{number:04d}"


def at_work(target: Path) -> bool:
    """Whether a session of a run builds here, or is about to, so that what the user says has to wait until it is over."""
    try:
        place = folder(target)
    except (OSError, ValueError):
        return False
    state = load(place)
    if state and state["ended"]:
        return False
    return bool(running(target) or state and _headless.running(session_folder(place, len(state["rounds"]))))  # It can outlive its run.


@contextmanager
def alone(target: Path, state: Path) -> Iterator[Path]:
    """One answer at a time, and none while a run takes some in: each would write the brief without the others. Gives the
    folder of the runs here; without Git, or where a sandbox closes its folder and no run is unfinished, one in `state`."""
    try:
        place: Path | None = folder(target)
    except (OSError, ValueError):
        place = None
    with ExitStack() as held:
        if place:
            try:
                held.enter_context(_storage.file_lock(place / "answer"))
            except PermissionError:
                if running(target) or (last := load(place)) and not last["ended"]:
                    raise PermissionError(f"The run here is not over, and takes answers in from {place}, where this sandbox lets "
                                          "nobody write: run the same command outside of it.") from None
                place = None
        if not place:
            place = Path(_storage.ignored_folder(str(state), ANSWERS))
            held.enter_context(_storage.file_lock(place / "answer"))
        yield place


def built_elsewhere(project: Path) -> Path | None:
    """The same project in another checkout, where a run is building it."""
    return next((other for other in elsewhere(project) if (state := load(folder(other))) and Path(state["project"]) == other), None)


def elsewhere(target: Path) -> list[Path]:
    """The same folder in each other checkout of this repository in which a run is going on."""
    try:
        said = [_storage.git(asked, target) for asked in (["rev-parse", "--show-toplevel"], ["worktree", "list", "--porcelain"])]
    except OSError:  # No Git.
        return []
    if any(answer.returncode for answer in said):
        return []
    own = Path(said[0].stdout.removesuffix("\n"))
    others = [Path(line.removeprefix("worktree ")) for line in said[1].stdout.split("\n") if line.startswith("worktree ")]
    inner = _storage.git(["rev-parse", "--show-prefix"], target).stdout.removesuffix("\n")  # As Git spells it, whatever this disk takes.
    return [other / inner for other in others if not _storage.same_file(other, own) and other.is_dir() and running(other)]


def approval() -> dict[str, Any] | None:
    """What the user approved for the run this session belongs to; None where someone watches."""
    folder = os.environ.get(MARKER)
    return _storage.load_json(Path(folder) / APPROVED) if folder else None


def _beyond(args: argparse.Namespace) -> str | None:
    """What a command would do that only the user may: reach past the project, or lift what they said."""
    handler, given = ".".join(args.handler), vars(args)
    if (handler in ("install.installation.install_codex", "install.automatic_updates.run")
            or given.get("hooks_action") in ("install", "uninstall")):
        return "change what is installed"
    if handler in ("review.providers.provider_review", "design.design.pictures") or given.get("allow_provider"):
        return "send the project to another provider"
    if handler == "delivery.outcomes.run" and given["action"] == "reproduce":
        return "run a driver that has to be reviewed first"
    if handler == "team.team_commands.run" and given["team_action"] not in ("status", "inbox", "check"):
        return "write to the team's board"
    if given.get("allow_download"):
        return "download a tool"
    if given.get("question_action") == "answer":
        return "answer a question"
    if given.get("same_meaning") is not None:
        return "rule that a changed requirement means the same"
    if given.get("overnight_action") in ("start", "stop"):
        return "start or stop a run"
    return None


def covers(allowed: list[str], argv: Sequence[str | None]) -> bool:
    """Whether an approved command, which stands for itself and whatever arguments follow it, covers this one. A further task
    that reaches others or throws data away does not come with it."""
    return argv[:len(allowed)] == allowed and not (
        allowed[0].rpartition("/")[2] in TASKS and any(word and UNSAFE.search(word) for word in argv[len(allowed):]))


def words(text: str) -> list[str]:
    """The words of a command that someone wrote down. `cd web && npm test` stays one command for that folder."""
    given = shlex.split(text)
    return placed(given[1], given[3:]) if given[:1] == ["cd"] and given[2:3] == ["&&"] and given[3:] else given


def placed(folder: str, words: list[str]) -> list[str]:
    """A command for a folder of the checkout, or for any where that is empty, the way `in_folder` reads it."""
    return ["sh", "-c", f"cd {shlex.quote(folder)} && {shlex.join(words)}"] if folder else words


def in_folder(command: list[str]) -> tuple[str, list[str]]:
    """The folder of the checkout that an approved command is for, and its words there: a check of a subfolder reads
    `sh -c 'cd web && npm test'`, and a session that went there runs `npm test`."""
    if command[:2] == ["sh", "-c"] and len(command) == 3 and re.fullmatch(r"cd [^;&|<>$`]+ && [^;&|<>$`]+", command[2]):
        words = shlex.split(command[2])
        if words[2] == "&&":
            return words[1], words[3:]
    return "", command


def listed(commands: Iterable[list[str]]) -> str:
    """The commands in a line of text, each once with the folders of the checkout that it is for."""
    places: dict[str, list[str]] = {}
    for folder, words in map(in_folder, commands):
        places.setdefault(_wording.pretty_command(words), []).append(folder)
    return ", ".join(f"`{text}`" + _where(folders) for text, folders in places.items()) or "none"


def _where(folders: list[str]) -> str:
    below = [folder for folder in folders if folder]
    more = f" and {_wording.plural(len(below) - 3, 'more folder')}" if len(below) > 3 else ""
    return (" here and" if below and "" in folders else "") + (f" in {', '.join(below[:3])}{more}" if below else "")


def check(args: argparse.Namespace) -> None:
    """Refuse a command that is the user's, or that hands the helper another command which the session could not run
    itself: the host decides on `helper implement-verify -- ANYTHING` by its first words."""
    if (approved := approval()) is None:
        return
    if what := _beyond(args):
        raise PermissionError(f"Nobody watches this session, so it cannot {what}: only the user can. Go on with the rest.")
    given = getattr(args, "command_argv", None) or getattr(args, "argv", None) or []
    _check(approved, given[1:] if given[:1] == ["--"] else given)


def check_command(argv: list[str]) -> None:
    """Refuse a command from a record or a plan, which a session can write, unless the user approved it."""
    if approved := approval():
        _check(approved, argv)


def _check(approved: dict[str, Any], argv: list[str]) -> None:
    commands, (folder, given) = approved["commands"], in_folder(argv)
    if argv and commands is not None and not any(place in ("", folder) and covers(allowed, given)
                                                 for place, allowed in map(in_folder, commands)):
        raise PermissionError(f"`{_wording.pretty_command(argv)}` is not among the commands approved for this run: {listed(commands)}. "
                              "Use one of them, or go on without it and say so in your last message.")
