"""Whether a lockfile is as its tool would write it for what the manifests ask, or lags behind them."""

from __future__ import annotations

from collections import defaultdict

from . import one_project as _one
from . import package_rows as _rows
from . import version_ranges as _ranges

FOLLOWS, DIFFERS, LACKS = "follows", "differs", "lacks"  # LACKS: it holds nothing of that name, which can be right too.
OVERRIDES = {"overrides", "override-dependencies"}


class Answers:
    """What the lockfiles of one project say to each of its requests."""

    def __init__(self, project: _one.Project) -> None:
        self.project = project
        self.forced: dict[tuple[str, str], list[_rows.Wanted]] = defaultdict(list)  # By lockfile and name, the overrides that decide about it.
        self.lists: set[tuple[str, str, str]] = set()  # By lockfile, file and kind, the lists of which it holds anything.
        for row in project.wanted:
            lock = project.lock_of(row)
            if lock and row.kind in OVERRIDES:
                self.forced[lock.file, row.alias or row.name].append(row)
            elif lock and project.versions(lock, row.name):
                self.lists.add((lock.file, row.file, row.kind))

    def of(self, row: _rows.Wanted) -> str:
        """What the lockfile says to a row that no address answers: FOLLOWS, DIFFERS or LACKS."""
        lock = self.project.lock_of(row)
        if lock is None:
            return LACKS
        return self._of_override(row, lock) if row.kind in _rows.PINS else self._of_request(row, lock)

    def _of_override(self, row: _rows.Wanted, lock: _rows.Lock) -> str:
        """An override or a constraint brings nothing in by itself: the lockfile follows it where it holds nothing that it speaks of."""
        mine = [version for version in self.project.versions(lock, row.alias or row.name) if not row.only or _ranges.allows(row.grammar, row.only, version) is not False]
        fitting = [version for version in mine if _ranges.allows(row.grammar, row.range, version) is not False]
        if row.kind == _rows.NESTED:  # Whether it speaks of any of them hangs on what asks for them.
            return FOLLOWS if not mine or fitting or row.alias and self.project.versions(lock, row.name) else DIFFERS
        if row.alias or row.local:  # Something else takes the place of all of them.
            return DIFFERS if mine else FOLLOWS
        return FOLLOWS if len(fitting) == len(mine) else DIFFERS

    def _of_request(self, row: _rows.Wanted, lock: _rows.Lock) -> str:
        forced, held = self.forced.get((lock.file, row.alias or row.name), []), self.project.installed(row)
        if held and _ranges.allows(row.grammar, row.range, held.version) is not False:
            # yarn looks for the very text of a range, and asks the registry again for one that it does not find.
            known = lock.tool != "yarn" or forced or row.kind == "peerDependencies" or _one.entry(row) in lock.picks
            return FOLLOWS if known else DIFFERS
        if forced and all(self._of_override(other, lock) == FOLLOWS for other in forced) and any(
                other.local or self.project.versions(lock, other.name) for other in forced):
            return FOLLOWS
        return DIFFERS if self.project.versions(lock, row.name) else LACKS

    def may_lack(self, row: _rows.Wanted) -> bool:
        """Whether a lockfile that holds nothing of a row can still be as its tool wrote it: for another system, optional, or in a list that it leaves out."""
        lock = self.project.lock_of(row)
        whole_list = lock is not None and lock.tool in ("pdm", "pip") and row.kind not in ("dependencies", "requirements") and (lock.file, row.file, row.kind) not in self.lists
        return bool(row.marker or row.optional or row.kind == "peerDependencies" or whole_list)

    def lagging(self) -> list[str]:
        """Where a lockfile does not hold what a manifest asks for, as after an edit that was not locked."""
        found = []
        for row in self.project.wanted:
            lock = self.project.lock_of(row)
            if lock is None or not lock.whole or row.local or row.kind in ("peerDependencies", _rows.NESTED, "constraints"):
                continue
            answer = self.of(row)
            if answer == FOLLOWS or answer == LACKS and self.may_lack(row):
                continue
            held = self.project.installed(row)
            versions = [held.version] if held else _ranges.newest_first(row.ecosystem, self.project.versions(lock, row.alias or row.name))
            fits = held and _ranges.allows(row.grammar, row.range, held.version) is not False
            wants = f"{row.file} {'puts' if row.kind in OVERRIDES else 'asks for'} {row.name}{' ' * bool(row.range)}{row.range}"
            wants += f" in the place of {row.alias}" if row.kind in OVERRIDES and row.alias else " in the place of every other version" if row.kind in OVERRIDES else ""
            found.append(f"{wants}, and {lock.file} {'has no entry for that range' if fits and row.kind not in _rows.PINS else 'holds ' + (' and '.join(versions) or 'none')}")
        return found

    def held_back(self, before: _one.Project) -> list[str]:
        """The requests that somebody changed since, and that an override answers with the version that they no longer take."""
        old, found = {(row.file, row.kind, row.alias or row.name, row.range) for row in before.wanted}, []
        for row in self.project.wanted:
            lock, name = self.project.lock_of(row), row.alias or row.name
            forced = self.forced.get((lock.file, name), []) if lock else []
            held = self.project.installed(row) if forced and row.kind not in _rows.PINS and (row.file, row.kind, name, row.range) not in old else None
            if lock and held and _ranges.allows(row.grammar, row.range, held.version) is False:
                found.append(f"{row.file} asks for {name} {row.range} now, but {forced[0].kind} in {forced[0].file} still decide, so {lock.file} holds {held.version}")
        return found


def disagreeing(project: _one.Project, before: _one.Project | None) -> list[str]:
    """Why the lockfiles of a project do not hold what its manifests ask for, after a step from `before`."""
    answers = Answers(project)
    return [*answers.lagging(), *(answers.held_back(before) if before else [])]
