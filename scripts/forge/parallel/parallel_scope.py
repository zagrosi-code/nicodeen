"""Which files are whose: those that hold a plan, which no worker's commit takes along, and those that a section owns."""

from __future__ import annotations

import os
from pathlib import Path
import re

from ..changes import provenance as _provenance
from ..checks import mutable_inputs as _mutable_inputs
from ..core import markdown as _markdown
from ..core import storage as _storage
from ..plan import ownership as _ownership
from ..plan import sections as _sections
from ..project import architecture as _architecture
from ..project import projects as _projects

MANIFEST = "project-manifest.md"
# What planning leaves beside the records that nicodeen's checks know.
DOCUMENTS = (".prompts", "sections/.prompts", "reviews/.prompts", "assumption-ledger.md", "differential-probes.json", _architecture.RECORD, MANIFEST)
# How a list item starts, before the names in it, and what stands between those: `a.py`, `b.py` and `c.py`.
ITEM = re.compile(r"\s*(?:[-*+]|\d+[.)])\s+(?:\[[ x]\]\s+)?(?:(?:add|change|create|delete|edit|extend|modify|move|new|remove|rename|replace|rewrite|tests?|update)\b:?\s+)?(\S.*)", re.IGNORECASE)
MARKED = re.compile(r"[*_]*`[^`]+`(?:[*_]*(?:\s*(?:,|&|\+|->|→|(?:and|to)\b))+\s*[*_]*`[^`]+`)*")
PLAIN = re.compile(r"\S+(?:(?:\s+(?:&|\+|->|→|and|to)|(?<=,))\s+\S+)*")
NOTE = re.compile(r"(?:\s+(?:#|//|\(|<?-+>?\s|[–—←→])|[:;,]\s).*$")  # What a line of a plain block says after its name, which may hold spaces.
PATTERN = re.compile(r"[*?{}]|^/|(?:^|/)\.\.(?:/|$)|//")  # In a name that no single file or folder of a checkout has.


def _named(target: Path, line: str, *, block: bool) -> list[str]:
    """The files that a line names: a line of a plain block, or the start of a list item. Other lines only talk of files."""
    item = ITEM.match(line)
    if (item or block or line.startswith(("    ", "\t"))) and (path := _ownership.standalone_owned_path(line)):
        return [path]
    if not item and not block:
        return []
    words = item[1] if item else line.strip()
    marked = MARKED.match(words)
    found = (re.findall(r"`([^`]+)`", marked[0]) if marked else [NOTE.sub("", words)] if block
             else re.split(r"\s+(?:(?:&|\+|->|→|and|to)\s+)?", PLAIN.findall(words)[0]))
    return [name for name in (name.strip("*:;,") for name in found)  # Else it is a word or a command.
            if "/" in name.partition(" ")[0] or re.search(r"^\S*\w\.\w+$", name) or os.path.lexists(target / name)]


def owned(target: Path, text: str) -> tuple[list[str], list[str]]:
    """The files and folders that a section's text says it owns, and what it names there that is no name of one, such as `src/*/api.py`.

    A plan's other checks pass over a folder with a slash after it, over a name with a note beside it, and over one with anything but letters,
    digits and dots, such as `app/[id]/page.tsx`. Two sections that own it would meet there without a word."""
    for body in _ownership._ownership_bodies(text):
        blocks, plain = _markdown.split_markdown_fences_with_closure(body)
        inside = [line for language, lines, closed in blocks if closed and language in {"", "text", "plaintext"} for line in lines]
        for lines, block in ((inside, True), (plain, False)):
            found = {re.sub(r"(?:/\*{0,2})+$", "", name.removeprefix("./")) for line in lines if line.strip() for name in _named(target, line, block=block)} - {""}
            if found:
                unclear = {name for name in found if PATTERN.search(name)}
                return sorted(found - unclear), sorted(unclear)
    return _ownership.extract_section_owned_paths(text), []


def plan_paths(planning: Path, target: Path, root: Path) -> list[str]:
    """The files and folders of a checkout that hold a plan and its project, from the checkout's root.

    A plan that has a folder to itself is everything in there now. One that lies among code, as when its brief was `docs/spec.md`, is only
    what nicodeen keeps there. What a section owns is work, and so is what somebody adds beside a plan later."""
    project = planning.parent
    home = project if (project / MANIFEST).is_file() and project.is_relative_to(root) else planning
    if not home.is_relative_to(root):
        return []
    folders = [home, *(_projects.split_specs(home)[0] if home == project else [])]
    known = {folder: {*_mutable_inputs.plan_files(folder, []), *(folder / name for name in DOCUMENTS), *_storage.entries(folder / "reviews", "*.md")}
             for folder in folders}
    if brief := _projects.requirement_source(home):
        known[home].add(brief)
    records = set().union(*known.values())
    sections = _sections.check_section_progress(planning).get("sections", [])
    work = {target / name for section in sections for name in owned(target, _storage.read_text(planning / "sections" / f"{section}.md"))[0]}
    tracked = {root / name for name in (_provenance.git(root, "ls-files", "-z", "--", str(home)) or "").split("\0") if name}
    code = {target, *work, *(path for path in tracked if not _mutable_inputs.covered(path, records))}
    found: set[Path] = set()
    for folder in folders:
        if folder != root and not any(path.is_relative_to(folder) for path in code):
            found.update(folder.iterdir())
        elif folder == planning:  # Its sections may link to documents that no commit has.
            links = {name.removeprefix("link:") for section in sections for name in _mutable_inputs.contract_inputs(planning, section)[0] if name.startswith("link:")}
            found |= {planning / name for name in links} - tracked
        found |= {path for path in known[folder] if path.is_relative_to(folder)}
    return sorted(path.relative_to(root).as_posix() for path in found - work if found.isdisjoint(path.parents))
