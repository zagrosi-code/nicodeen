"""Which issues a plan came from: the record that ties its requirements to what people wrote, read without asking GitHub."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core import command_args as _command_args
from ..core import storage as _storage
from ..core import wording as _wording

RECORD = ".zagrosi-project/issues.json"


def holder(planning_dir: Path) -> Path | None:
    """The folder whose record counts for a plan: its own, or that of the project it is a unit of."""
    if _storage.has_record(planning_dir / RECORD):
        return planning_dir
    project = planning_dir.parent
    return project if _storage.has_record(project / "project-manifest.md") and _storage.has_record(project / RECORD) else None


def load(folder: Path) -> dict[str, Any]:
    record = _storage.load_json(folder / RECORD)
    if not isinstance(record, dict) or record.get("version") != 1 or not {"issues", "requirements", "changed"} <= record.keys():
        raise ValueError(f"{folder / RECORD} is damaged, or a newer version wrote it. Delete it and run `issues keep` again.")
    return record


def save(folder: Path, record: dict[str, Any], was: dict[str, Any] | None) -> None:
    """Put a record in the place of the one it was made from: while GitHub is asked, another run may write its own."""
    if (load(folder) if _storage.has_record(folder / RECORD) else None) != was:
        raise ValueError(f"{folder / RECORD} changed while GitHub was asked, so nothing was saved: run it again.")
    if record != was:
        _storage.write_json(folder / RECORD, record)


def note(planning_dir: Path) -> dict[str, Any] | None:
    """What `status` says of the issues behind a plan, and any change there that nobody has settled."""
    if (folder := holder(planning_dir)) is None:
        return None
    command = _wording.pretty_command(_command_args.command("issues", "changes", "--planning-dir", str(folder), "--pretty"))
    try:
        record = load(folder)
    except (OSError, ValueError) as exc:
        return {"changed": False, "says": [str(exc)]}
    names = ", ".join(issue["name"] for issue in record["issues"])
    if changed := record["changed"]:
        return {"changed": True, "says": [f"Changed on GitHub since this was planned from {names}:", *(f"  {row}" for row in changed["says"])], "next_command": command}
    return {"changed": False, "says": [f"Planned from {names}. Before building more: {command}"]}
