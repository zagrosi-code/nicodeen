"""Which packages a change brings into a project: new ones, other versions of old ones, and those that came along with them."""

from __future__ import annotations

from collections import defaultdict

from . import package_projects as _projects
from . import package_rows as _rows
from . import version_ranges as _ranges


def compare(now: _projects.Project, before: _projects.Project) -> tuple[list[_rows.Question], list[str]]:
    """What the project holds or asks for now and did not before, and what could not be compared."""
    direct = {(row.ecosystem, row.name) for row in now.wanted}
    had: dict[tuple[str, str], set[str]] = defaultdict(set)
    odd = {(row.ecosystem, row.name, row.local) for row in before.held if row.local}
    for row in before.held:
        if not row.local:
            had[row.ecosystem, row.name].add(row.version)
    found: dict[tuple[str, str, str], _rows.Question] = {}
    for row in now.held:
        name = (row.ecosystem, row.name)
        if row.file in now.hidden or row.local in ("workspace", "bundled", "file") or (row.version in had[name] if not row.local else (*name, row.local) in odd):
            continue
        until_now = tuple(reversed(_ranges.newest_first(row.ecosystem, had[name])))
        found.setdefault((*name, row.version), _rows.Question(*name, version=row.version, before=until_now, direct=name in direct, local=row.local, file=row.file))
    asked = {(row.ecosystem, row.name, row.range, row.local) for row in before.wanted}
    for row in now.wanted:
        if (row.ecosystem, row.name, row.range, row.local) in asked or row.kind == "overrides" or row.local in ("workspace", "file"):
            continue
        held = now.installed(row)
        if row.kind == "peerDependencies" and row.optional and not held:
            continue  # It brings nothing in.
        if held and held.file not in now.hidden:
            continue  # Judged above, as the lockfile has it.
        version = held.version if held else ""
        found.setdefault((row.ecosystem, row.name, version or row.range),
                         _rows.Question(row.ecosystem, row.name, row.range, row.grammar, version, direct=True, local=row.local, file=row.file))
    gaps = [f"{file} is ignored by Git, so only the packages that the manifests name were compared" for file in now.hidden]
    return sorted(found.values(), key=lambda row: (not row.direct, row.ecosystem, row.name, row.version)), gaps + [gap for gap in now.gaps if gap not in before.gaps]
