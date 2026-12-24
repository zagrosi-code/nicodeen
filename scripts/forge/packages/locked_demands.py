"""What the packages of a lockfile ask of each other, as far as it keeps the ranges: who holds an old copy, and whom a change leaves with a peer that does not fit."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator

from ..core import wording as _wording
from . import package_projects as _projects
from . import package_rows as _rows
from . import package_verdicts as _verdicts
from . import version_ranges as _ranges


def holding(project: _projects.Project, name: str, has: str, better: Collection[str]) -> tuple[list[_rows.Asked], bool]:
    """Who asks for a package of npm's with a range that takes the version in use and none of the better ones, and whether nobody lets that copy move."""
    asks = {(ask.by, ask.version, ask.range): ask for lock in project.locks if has in project.versions(lock, name) for ask in lock.asks
            if ask.name == name and _ranges.allows("npm", ask.range, has) is not False}
    refusing = [ask for _, ask in sorted(asks.items()) if all(_ranges.allows("npm", ask.range, version) is False for version in better)]
    return refusing, bool(refusing) and len(refusing) == len(asks)


def _met(project: _projects.Project, lock: _rows.Lock, ask: _rows.Asked) -> bool:
    """Whether some version in the lockfile suits whoever asks; also where it holds none at all, or the range cannot be read."""
    versions = project.versions(lock, ask.name)
    return not versions or any(_ranges.suits("npm", [ask.range], version) for version in versions)


def broken(now: _projects.Project, before: _projects.Project) -> Iterator[tuple[_rows.Lock, _rows.Asked]]:
    """The demands for a package beside another one that no version in the lockfile meets any longer, or that came with the change."""
    known = {lock.file: lock for lock in before.locks}
    for lock in now.locks:
        old = known.get(lock.file)
        unmet = {(ask.by, ask.name) for ask in old.asks if ask.beside and not _met(before, old, ask)} if old else set()
        for ask in lock.asks:
            if ask.beside and (ask.by, ask.name) not in unmet and not _met(now, lock, ask):
                yield lock, ask


def tell(project: _projects.Project, verdicts: Iterable[_verdicts.Verdict], rows: Iterable[tuple[_rows.Lock, _rows.Asked]]) -> None:
    """Say it of the package that moved away from those which ask for it, or else of the one that asks."""
    about = {(verdict.question.name, verdict.version): verdict for verdict in verdicts if verdict.question.ecosystem == "npm" and not verdict.question.again}
    left: dict[tuple[str, str, str], dict[str, None]] = defaultdict(dict)
    for lock, ask in rows:
        by, wanted, held = f"{ask.by} {ask.version}".rstrip(), _verdicts.shown_range("npm", ask.range), list(project.versions(lock, ask.name))
        if moved := next((version for version in held if (ask.name, version) in about), ""):
            left[ask.name, moved, lock.file][f"{by} works with {wanted}"] = None
        elif (verdict := about.get((ask.by, ask.version))) and not any(reason.kind == "peer" and reason.about == ask.name for reason in verdict.reasons):
            verdict.add(_verdicts.LOOK, "peer", f"it needs {ask.name} {wanted}, and {lock.file} has {' and '.join(held)}", ask.name)
    for (name, version, file), askers in left.items():
        about[name, version].add(_verdicts.LOOK, "peer", f"no version of it in {file} suits those that need it beside them: {_wording.some(list(askers), 4)}")
