"""Which issues a plan came from: the record that ties its requirements to what people wrote, read without asking GitHub."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from ..core import command_args as _command_args
from ..core import output as _output
from ..core import storage as _storage

RECORD = ".zagrosi-project/issues.json"


def holder(planning_dir: Path) -> Path | None:
    """The folder whose record counts for a plan: its own, or that of the project it is a unit of."""
    if _storage.has_record(planning_dir / RECORD):
        return planning_dir
    project = planning_dir.parent
    return project if _storage.has_record(project / "project-manifest.md") and _storage.has_record(project / RECORD) else None


def load(folder: Path) -> dict[str, Any]:
    record = _storage.load_json(folder / RECORD)
    if not isinstance(record, dict) or record.get("version") != 1:
        raise ValueError(f"{folder / RECORD} is damaged, or a newer version wrote it. Delete it and run `issues keep` again.")
    return record


def save(folder: Path, record: dict[str, Any]) -> None:
    _storage.write_json(folder / RECORD, record)


def note(planning_dir: Path) -> dict[str, Any] | None:
    """What `status` says of the issues behind a plan: when they were last compared, and any change nobody has settled."""
    if (folder := holder(planning_dir)) is None:
        return None
    command = _output.pretty_command(_command_args.command("issues", "changes", "--planning-dir", str(folder), "--pretty"))
    try:
        record = load(folder)
    except (OSError, ValueError) as exc:
        return {"changed": False, "says": [str(exc)]}
    names = ", ".join(issue["name"] for issue in record["issues"])
    if changed := record["changed"]:
        return {"changed": True, "says": [f"Changed on GitHub since this was planned from {names}:", *(f"  {row}" for row in changed["says"])], "next_command": command}
    return {"changed": False, "says": [f"Planned from {names}, last compared with GitHub {_output.when(datetime.fromisoformat(record['compared_at']))}. "
                                       f"Before building more: {command}"]}
