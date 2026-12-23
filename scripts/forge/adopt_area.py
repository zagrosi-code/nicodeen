"""Note an area of a codebase that is being taken over, and begin its list: `adopt area`.

It keeps the mechanical parts right, such as the manifest's row and the lines a spec repeats of it. What the area does
is for the agent to read and for the user to correct."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from . import adopt_survey as _survey
from . import adopt_ways as _ways
from . import adopted as _adopted
from . import hosts as _hosts
from . import observed as _observed
from . import output as _output
from . import policy as _policy
from . import projects as _projects
from . import provenance as _provenance
from . import rule_sources as _rule_sources
from . import storage as _storage

BRIEF = """# What {name} does today

Each line says what the product does, as its code and its tests show. None says that anyone asked for it.
"""
MANIFEST = """<!-- NICODEEN_META
{{"artifact_type": "project_manifest", "depth_mode": "lean", "source": "{source}"}}
END_NICODEEN_META -->
# {name}, area by area

<!-- SPLIT_MANIFEST
END_MANIFEST -->

| Split | REQ | Depends on | Owns/boundary | Next command |
|---|---|---|---|---|

An area says what the code does today. What is to be built gets a row of its own, with a spec and `{plan}` as its next command.

- Execution order: areas in any order, then the units that change what they do.
- Parallel: several agents can each take over an area at the same time.
- Cross-cutting: behavior that several areas share belongs to the one that has its code.
"""
SPEC = """# {split}

What this part of the product does today. The sentences stand in [{source}](../{source}); this says where each behavior lives and what proves it.

Dependencies: none
Boundary: {boundary}
Observed: {commit}

## Left out

## Odd behavior

| ID | What happens | Code | Ruling | In the user's words |
|---|---|---|---|---|
"""


def _folder(target: Path, given: str | None) -> Path:
    """Where the list stands or shall stand: a project that nicodeen planned a part of takes its other parts too."""
    if given:
        folder = _storage.real_path(given)
        if not _storage.holds(_repository(target), folder):
            raise ValueError(f"{folder} lies outside this repository: the list belongs to the code.")
        return folder
    adopted = _adopted.folders(target) or _adopted.manifests(target)
    if len(adopted) > 1:
        raise ValueError(f"Name one with --planning-dir: {', '.join(map(str, adopted))}.")
    return adopted[0] if adopted else target / _adopted.DEFAULT


def _repository(target: Path) -> Path:
    try:
        return _provenance.repo_root(target)
    except ValueError:
        return target


def _covers(tokens: list[str], ways: list[_ways.Way], names: list[str]) -> list[str]:
    """The parts of a boundary, each of which has to cover something."""
    tokens = list(dict.fromkeys(token.strip().strip("`") for token in tokens))
    for token in tokens:
        if not token or re.search(r"[|`\n]", token):
            raise ValueError(f"{token!r} can't stand in a table: write a * for what it holds.")
        if not any(_ways.owns(token, way) for way in ways) and not any(_rule_sources.glob_match(token.rstrip("/"), name) for name in names):
            raise ValueError(f"{token} covers no way in and no file. Try it with adopt survey --covers '{token}'.")
    return tokens


def _begin(folder: Path, target: Path) -> str:
    """The brief and the manifest, made where they are missing. Returns the brief's name."""
    name = target.name
    if (source := _projects.requirement_source(folder)) is None:
        source = folder / "requirements.md"
        _storage.write_bytes(source, BRIEF.format(name=name).encode(), new_mode=0o644)
    if not _storage.has_record(folder / _adopted.MANIFEST):
        _storage.write_bytes(folder / _adopted.MANIFEST, MANIFEST.format(name=name, source=source.name, plan=_policy.skill_ref("plan")).encode(), new_mode=0o644)
    return source.name


def _command(spec: str) -> str:
    skill = _policy.skill_ref("adopt")
    return f"Use ${skill} on @{spec}" if _hosts.detect_host() == "codex" else f"/{skill} @{spec}"


def area(target: Path, given: str | None, name: str, covers: list[str], later: bool) -> dict[str, Any]:
    """Add an area, or begin the list of one that waits."""
    own = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^\d{2}-", "", name.strip().lower())).strip("-")
    if not own:
        raise ValueError("Give the area a name that a product person would use, such as sign-in.")
    project, ways, _ = _ways.find(target)
    folder = _folder(target, given)
    rows = {_adopted.split_name(row): row for row in _adopted.rows(folder)} if _storage.has_record(folder / _adopted.MANIFEST) else {}
    split = next((one for one in rows if one[3:] == own), None)
    if split and not _projects.adopts(rows[split]):
        raise ValueError(f"{split} is a unit that was planned here: give the area another name.")
    if not split and not covers:
        raise ValueError("Say what belongs to it, as in --covers '/api/cart' --covers 'src/cart/**' --covers 'table Cart*'.")
    tokens = _covers(covers or _observed.spans(rows[split]["boundary"]), ways, project.sources.names)
    boundary = ", ".join(f"`{token}`" for token in tokens)
    source = _begin(folder, target)
    if not split:
        base = folder.relative_to(target).as_posix() if _storage.holds(target, folder) else str(folder)
        split = _adopted.add_row(folder, target, lambda number: [f"{number:02d}-{own}", "none yet", "none", boundary, _command(f"{base}/{number:02d}-{own}/spec.md")])
    elif covers:
        _adopted.set_cell(folder, target, split, "boundary", boundary)
    spec = folder / split / "spec.md"
    if _storage.has_record(spec):
        if covers:
            text = spec.read_bytes().decode("utf-8")
            _storage.write_bytes(spec, re.sub(r"(?im)^([ \t]*boundary[ \t]*:[ \t]*)[^\r\n]*", lambda match: match[1] + boundary, text, count=1).encode())
    elif not later:
        commit = _adopted.commit(target)
        _storage.write_bytes(spec, SPEC.format(split=split, source=source, boundary=boundary, commit=commit[:12] if commit else _observed.WITHOUT_GIT).encode(), new_mode=0o644)
        _observed.save(spec.parent, target, _observed.load(spec.parent))  # It says where the code is.
    rated = [one for one in _survey.rate(project, ways) if any(_ways.owns(token, one.way) for token in tokens)]
    begun = _storage.has_record(spec)
    return {"success": True, "status": "noted" if later or not begun else "begun", "folder": str(folder), "area": split, "spec": str(spec) if begun else None, "brief": str(folder / source),
            "list": [_survey.listed(one) for one in rated], "next_action": (
                f"Read the code behind these, then give each behavior an entry in {split}/spec.md and its sentence in {source}, and run adopt record --area {split}." if begun
                else f"Take it over with adopt area {split}.")}


def text(payload: dict[str, Any]) -> list[str]:
    """Readable `adopt area` output."""
    lines = [f"{_policy.PRODUCT} ADOPT AREA"]
    if not payload["success"]:
        return _output.printable_lines([*lines, payload["error"]])
    lines += [f"{payload['area']} in {payload['folder']}", *map(_survey.line, payload["list"])]
    return _output.printable_lines([*lines, f"Next: {payload['next_action']}"])


def run(args: Any) -> int:
    try:
        payload = area(_storage.existing_path(Path(args.target_dir)), args.planning_dir, args.name, args.covers or [], args.later)
    except ValueError as error:
        payload = {"success": False, "status": "invalid", "error": str(error)}
    return _output.print_json(payload, 0 if payload["success"] else 1, text=text)
