"""The areas of an adopted codebase: which there are, what each covers, and their rows in the project's manifest.

They stand in the same `project-manifest.md` as units that were planned. A row's next command, `nicodeen:adopt`, tells
them apart."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import NamedTuple

from ..changes import provenance as _provenance
from ..core import markdown as _markdown
from ..core import markdown_layout as _markdown_layout
from ..core import storage as _storage
from ..plan import decisions as _decisions
from ..plan import evidence as _evidence
from ..project import brief as _brief
from ..project import projects as _projects
from ..project import rule_sources as _rule_sources
from . import code_places as _places
from . import observed as _observed
from .observed import Area
from .way import Way, reach

MANIFEST = "project-manifest.md"
DEFAULT = "docs/product"
BEGIN = "begin with adopt survey, then adopt area NAME --covers GLOB."


class Product(NamedTuple):
    """An adopted codebase: its folder of records, the areas that are listed and those that wait."""
    folder: Path
    target: Path
    areas: dict[str, Area]
    waiting: dict[str, list[str]]  # Areas without a list yet, with their boundaries.
    brief: str  # The name of the file with the sentences.
    said: dict[str, str]  # The sentence for each requirement.
    planned: set[str]  # Requirements that a planned unit owns.
    listed: dict[str, set[str]]  # Those that the manifest's row of each area names.

    @property
    def boundaries(self) -> dict[str, list[str]]:
        return {name: area.boundary for name, area in self.areas.items()} | self.waiting


class Kept(NamedTuple):
    """The commit the code stands at, and the files that are there now as Git keeps them in it."""
    commit: str | None
    files: frozenset[str] = frozenset()

    def of(self, cited: list[str]) -> str | None:
        """The commit that holds these places as they are now."""
        return self.commit if {_places.split(one)[0] for one in cited} <= self.files else None


def sentences(planning_dir: Path) -> dict[str, str]:
    """What the brief says of each requirement it states."""
    text = _storage.read_text(source) if (source := _projects.requirement_source(planning_dir)) else ""
    rows = _brief.wordings(_brief.passages(text), _markdown.requirement_ids(text))["requirements"]
    return {own: " ".join(said for _, said in row["wording"]) for own, row in rows.items() if row["stated"]}


def commit(target: Path) -> str | None:
    """The commit the code stands at, where Git keeps it."""
    try:
        return _provenance.commit_id(target, "HEAD")
    except ValueError:  # Git is missing.
        return None


def kept(target: Path) -> Kept:
    if not (at := commit(target)):
        return Kept(None)
    tracked, changed = (set((_provenance.git(target, *command, "--", ".", check=False) or "").split("\0")) for command in (("ls-files", "-z"), ("diff", "--relative", "--name-only", "-z", "HEAD")))
    return Kept(at, frozenset(tracked - changed))


def in_git(target: Path) -> bool:
    try:
        return bool(_provenance.repo_root(target))
    except ValueError:
        return False


def rows(folder: Path) -> list[dict[str, str]]:
    return _projects.project_manifest_rows(_storage.read_text(folder / MANIFEST)) or []


def split_name(row: dict[str, str]) -> str:
    return next(iter(_projects.SPLIT_TOKEN_RE.findall(row["split"])), "")


def manifests(target: Path) -> list[Path]:
    """Every folder in the project that holds a manifest which Git does not ignore."""
    return [target / name.parent for name in _evidence.evidence_files(target) if name.name == MANIFEST]


def folders(target: Path) -> list[Path]:
    """Every folder in the project whose manifest names areas to adopt."""
    return [folder for folder in manifests(target) if any(map(_projects.adopts, rows(folder)))]


def find_folder(target: Path, given: str | None) -> Path:
    """The folder that holds the list: the one given, or the only one whose manifest names areas to adopt."""
    if given:
        folder = _storage.existing_path(given)
        if not _storage.has_record(folder / MANIFEST):
            raise ValueError(f"{folder} holds no {MANIFEST}: {BEGIN}")
        return folder
    found = folders(target)
    if len(found) == 1:
        return found[0]
    raise ValueError(f"Name one with --planning-dir: {', '.join(map(str, found))}." if found else f"This codebase has no adopted area yet: {BEGIN}")


def read(target: Path, given: str | None) -> Product:
    folder = find_folder(target, given)
    areas, waiting, planned, listed = {}, {}, set(), {}
    for row in rows(folder):
        name, spec, ids = split_name(row), folder / split_name(row) / "spec.md", set(_markdown.requirement_ids(row["requirements"]))
        if not name or not _projects.adopts(row):
            planned |= ids
        elif _storage.has_record(spec) and _observed.is_observed(_storage.read_text(spec)):
            areas[name], listed[name] = _observed.read(spec.parent), ids
        else:
            waiting[name] = _observed.spans(row["boundary"])
    source = _projects.requirement_source(folder)
    return Product(folder, target, areas, waiting, source.name if source else "requirements.md", sentences(folder), planned, listed)


def owner(way: Way, boundaries: dict[str, list[str]]) -> str | None:
    """The area whose boundary covers a way in most closely."""
    covering = [(close, name) for name, tokens in boundaries.items() for token in tokens if (close := reach(token, way))]
    return max(covering)[1] if covering else None


def area(product: Product, name: str | None, asked: list[str], odd: bool = False) -> Area:
    """The area of this name or, without one, the one that has every requirement asked for, or every `odd` row as well."""
    homes = {own: [split for split, area in product.areas.items() if own in area.behaviors or odd and any(own == row.id for row in area.odd)] for own in asked}
    if not name and asked:
        if unknown := [own for own, held in homes.items() if not held]:
            raise ValueError(f"No area has an entry for {', '.join(unknown)}.")
        name = next((split for split in product.areas if all(split in held for held in homes.values())), None)
        if not name:
            raise ValueError(f"One run takes one area, and these stand in several: {', '.join(f'{own} in {held[0]}' for own, held in homes.items())}.")
    if name not in product.areas:
        raise ValueError(f"{f'{name} is no adopted area. Name' if name else 'Name'} one with --area: {', '.join(product.areas) or 'there is none yet'}.")
    if unknown := [own for own, held in homes.items() if name not in held]:
        raise ValueError(f"{name} has no entry for {', '.join(unknown)}.")
    return product.areas[name]


def locked(target: Path, name: str) -> AbstractContextManager[None]:
    """Hold a file that several agents may write at once: the manifest, or the record of one area."""
    return _storage.file_lock(Path(_storage.ignored_folder(str(target / ".nicodeen"), "adopt")) / name)


def write_rule(target: Path, name: str, paths: list[str], title: str, note: str, rule: str) -> Path:
    """Write a file with one rule that later plans, builds and reviews of these paths are held to."""
    path = target / _rule_sources.OWN_RULE_FOLDER / f"{name}.md"
    quoted = "\n".join("      - '" + one.replace("'", "''") + "'" for one in paths)
    text = f"---\nmetadata:\n  scope:\n    paths:\n{quoted}\n  actual:\n    status: active\n---\n# {title}\n\n{note}\n\n### Rules\n\n{rule}\n"
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        _storage.write_bytes(path, text.encode(), new_mode=0o644)
    return path


def _edit(folder: Path, target: Path, change: Callable[[list[str], list[str], slice], None]) -> None:
    """Change the manifest's table: its lines, the names of its columns, and which lines are its rows."""
    with locked(target, "manifest"):
        text = (folder / MANIFEST).read_bytes().decode("utf-8")  # Its line ends stay as they are.
        lines = text.split("\n")
        for header, _, span in _decisions.tables(_markdown_layout.markdown_visible_lines(text)[0]):
            names = _decisions.header_names(header)
            if {"split", "next command"} <= set(names):
                change(lines, names, slice(span.start + 2, span.stop))
                break
        else:
            raise ValueError(f"{folder / MANIFEST} has no table of Split, REQ, Depends on, Owns/boundary and Next command.")
        if "\n".join(lines) != text:
            _storage.write_bytes(folder / MANIFEST, "\n".join(lines).encode())


COLUMNS = {"requirements": ("req", "reqs", "requirement", "requirements"), "boundary": ("owns boundary", "owns", "boundary", "owned boundary")}


def set_cell(folder: Path, target: Path, name: str, column: str, value: str) -> None:
    """Write one cell of an area's row."""
    def change(lines: list[str], names: list[str], held: slice) -> None:
        at = next(index for index, own in enumerate(names) if own in COLUMNS[column])
        for number in range(held.start, held.stop):
            cells = lines[number].strip().strip("|").split("|")
            if len(cells) == len(names) and name in _projects.SPLIT_TOKEN_RE.findall(cells[0]) and cells[at].strip() != value:
                cells[at] = f" {value} "
                lines[number] = f"|{'|'.join(cells)}|"

    _edit(folder, target, change)


def add_row(folder: Path, target: Path, make: Callable[[int], list[str]]) -> str:
    """Add an area after the others; `make` is given its number and returns its cells. Returns its name."""
    added = []

    def change(lines: list[str], names: list[str], held: slice) -> None:
        cells = make(held.stop - held.start + 1)
        added.append(cells[0])
        lines.insert(held.stop, f"| {' | '.join(cells)} |")
        end = next((number for number, line in enumerate(lines) if line.strip().startswith("END_MANIFEST")), None)
        if end is None:
            raise ValueError(f"{folder / MANIFEST} has no SPLIT_MANIFEST block.")
        lines.insert(end, cells[0])

    _edit(folder, target, change)
    return added[0]
