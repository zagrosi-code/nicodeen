"""What every `issues` action shares: the arguments it takes, the JSON it reads and the way it answers."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterable
import json
from pathlib import Path
import sys
from typing import Any

from ..core import command_args as _command_args
from ..core import output as _output
from ..core import storage as _storage


def add_action(actions, name: str, text: str, handler: tuple[str, str], invoke_command) -> argparse.ArgumentParser:
    action = actions.add_parser(name, help=text)
    action.add_argument("--target-dir", default=".")
    action.add_argument("--repo", help="OWNER/NAME, or HOST/OWNER/NAME. Defaults to the repository that this one's remotes point at.")
    action.set_defaults(func=invoke_command, handler=handler)
    return action


def answer(find: Callable[[], dict[str, Any]], text: Callable[[dict[str, Any]], Iterable[str]]) -> int:
    """Print what an action found, or why it could not."""
    try:
        report = find()
    except (OSError, ValueError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=lambda shown: _output.printable_lines([shown["error"]]))
    return _output.print_json(report, 0 if report["success"] else 1, text=lambda shown: _output.printable_lines(list(text(shown))))


def following(root: Path, repository: str | None, action: str, *words: str) -> str:
    """The command that comes next, for the same project and repository wherever it is run."""
    where = () if root == Path.cwd() else ("--target-dir", str(root))
    return _output.pretty_command(_command_args.command("issues", action, *where, *(("--repo", repository) if repository else ()), *words))


def given(source: str, what: str) -> list[dict[str, Any]]:
    """What the agent wrote: a JSON list of objects, in a file or, as `-`, on standard input."""
    rows = json.loads(sys.stdin.read()) if source == "-" else _storage.load_json(Path(source))
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"Give the {what} as a JSON list of objects.")
    return rows
