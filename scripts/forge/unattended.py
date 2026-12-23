"""What a session that nobody watches may do through the helper: only what the person approved before it started."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Any

from . import output as _output
from . import storage as _storage

MARKER = "NICODEEN_UNATTENDED"  # In the environment of a run's sessions: the run's folder.
APPROVED = "approved.json"  # There: the policy, and the commands a session may give the helper to run, or null for any.
LOOK = .5  # Seconds: another look at the same lock is over long before.
ANSWERS = "answers"  # There too: what the person answered while a session ran, which the runner takes in after it.


def folder(target: Path) -> Path:
    """Where a run over this checkout keeps its state: in Git's own folder, which both hosts keep a session from changing."""
    from . import provenance

    said = provenance.git(target, "rev-parse", "--absolute-git-dir")
    return Path(str(said).strip()) / "nicodeen/overnight"


def running(target: Path) -> Path | None:
    """The folder of the run that is going on in this checkout."""
    try:
        place = folder(target)
    except ValueError:  # Not a Git checkout.
        return None
    if not (place / "run.lock").exists():
        return None
    try:
        with _storage.file_lock(place / "run", LOOK):
            return None
    except TimeoutError:
        return place


def approval() -> dict[str, Any] | None:
    """What the person approved for the run this session belongs to; None where someone watches."""
    folder = os.environ.get(MARKER)
    return _storage.load_json(Path(folder) / APPROVED) if folder else None


def _beyond(args: argparse.Namespace) -> str | None:
    """What a command would do that only the person may: reach past the project, or lift what they said."""
    handler, given = ".".join(args.handler), vars(args)
    if (handler in ("installation.install_codex", "automatic_updates.run")
            or given.get("hooks_action") in ("install", "uninstall")):
        return "change what is installed"
    if handler in ("providers.provider_review", "design.pictures") or given.get("allow_provider"):
        return "send the project to another provider"
    if handler == "outcomes.run" and given["action"] == "reproduce":
        return "run a driver that has to be reviewed first"
    if handler == "team_cli.run" and given["team_action"] not in ("status", "inbox", "check"):
        return "write to the team's board"
    if given.get("question_action") == "answer":
        return "answer a question"
    if given.get("same_meaning") is not None:
        return "rule that a changed requirement means the same"
    if given.get("overnight_action") in ("start", "stop"):
        return "start or stop a run"
    return None


def covers(allowed: list[str], argv: list[str]) -> bool:
    """Whether an approved command, which stands for itself and whatever arguments follow it, covers this one."""
    return argv[:len(allowed)] == allowed


def check(args: argparse.Namespace) -> None:
    """Refuse a command that is the person's, or that hands the helper another command which the session could not run
    itself: the host decides on `helper implement-verify -- ANYTHING` by its first words."""
    if (approved := approval()) is None:
        return
    if what := _beyond(args):
        raise PermissionError(f"Nobody watches this session, so it cannot {what}: only the person can. Go on with the rest.")
    given = getattr(args, "command_argv", None) or getattr(args, "argv", None) or []
    _check(approved, given[1:] if given[:1] == ["--"] else given)


def check_command(argv: list[str]) -> None:
    """Refuse a command from a record or a plan, which a session can write, unless the person approved it."""
    if approved := approval():
        _check(approved, argv)


def _check(approved: dict[str, Any], argv: list[str]) -> None:
    commands = approved["commands"]
    if argv and commands is not None and not any(covers(allowed, argv) for allowed in commands):
        raise PermissionError(f"`{_output.pretty_command(argv)}` is not among the commands approved for this run: "
                              + ", ".join(f"`{_output.pretty_command(allowed)}`" for allowed in commands)
                              + ". Use one of them, or go on without it and say so in your last message.")
