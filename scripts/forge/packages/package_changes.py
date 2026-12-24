"""Which packages a change brings into a project: new ones, other versions of old ones, and those that came along with them."""

from __future__ import annotations

import posixpath
from collections import defaultdict
from collections.abc import Iterator
from typing import NamedTuple

from ..core import wording as _wording
from . import npm_manifests as _npm
from . import package_files as _files
from . import package_locks as _locks
from . import package_projects as _projects
from . import package_rows as _rows
from . import version_ranges as _ranges


class Change(NamedTuple):
    """What a change brought in; `open` says where it may have brought in more than that, so that nobody can call the whole of it fine."""

    questions: list[_rows.Question]
    gaps: list[str]
    open: list[str]


def _all_held(project: _projects.Project) -> Iterator[tuple[_rows.Lock, _rows.Held]]:
    return ((lock, row) for lock in (*project.locks, *project.unused) for row in lock.held)


class _Comparison:
    def __init__(self, now: _projects.Project, before: _projects.Project, only: str) -> None:
        self.now, self.before, self.only = now, before, only
        self.direct = {(row.ecosystem, row.name) for row in now.wanted}
        self.had: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))  # By name and version, the hosts that supplied it.
        self.addresses: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        for _, row in _all_held(before):
            if row.local:
                self.addresses[row.ecosystem, row.name].add((row.local, row.mark))
            else:
                self.had[row.ecosystem, row.name][row.version].add(row.origin)
        self.found: dict[tuple[str, str, str], _rows.Question] = {}
        self.alone: dict[str, set[str]] = defaultdict(set)  # By what is missing, the packages of which nobody can tell what they bring along.
        self.apart: set[str] = set()  # Those of which no lockfile ever tells it.

    def add(self, question: _rows.Question) -> None:
        if not self.only or question.ecosystem == self.only:
            name = question.ecosystem, question.name
            until_now = tuple(reversed(_ranges.newest_first(question.ecosystem, self.had[name]))) if name in self.had else ()
            self.found.setdefault((*name, question.version or question.range), question._replace(before=until_now, direct=name in self.direct))

    def news(self, row: _rows.Held) -> str | None:
        """What is new about a package that a lockfile holds: "" for its version, else in words; None where nothing is."""
        name = row.ecosystem, row.name
        if row.local:
            known = self.addresses[name]
            return None if (row.local, row.mark) in known else "it comes from another address than before" if known else ""
        hosts = self.had[name].get(row.version)
        if hosts is None:
            return ""
        public = _rows.PUBLIC[row.ecosystem]
        same = not row.origin or "" in hosts or row.origin in hosts or row.origin in public and hosts & public
        return None if same else f"{row.origin} supplies it now, and {' and '.join(sorted(hosts))} did before"

    def holds(self) -> None:
        """What the lockfiles hold now and did not before."""
        for lock, row in _all_held(self.now):
            if lock.file in self.now.hidden or row.local in ("workspace", "file") or (note := self.news(row)) is None:
                continue
            self.add(_rows.Question(row.ecosystem, row.name, version=row.version, local=row.local, file=row.file, note=note))
            if not lock.whole and not note:
                self.alone[f"{lock.file} lists only what somebody wrote into it"].add(row.name)

    def asks(self) -> None:
        """What the manifests ask for now and did not before, as far as no lockfile followed them."""
        asked = {(row.ecosystem, row.name, row.range, row.local, row.mark) for row in self.before.wanted}
        for row in self.now.wanted:
            if (row.ecosystem, row.name, row.range, row.local, row.mark) in asked or row.local in ("workspace", "file") or not self.now.needed(row):
                continue
            lock, held = self.now.lock_of(row), self.now.installed(row)
            hidden = lock is not None and lock.file in self.now.hidden
            here = [other for other in lock.held if (other.ecosystem, other.name) == (row.ecosystem, row.name)] if lock and not hidden else []
            if row.local:
                follows = any(other.local for other in here)
            elif row.kind in _rows.PINS:  # It brings nothing in where the lockfile does not hold the package at all.
                follows = lock is not None and not hidden and all(_ranges.allows(row.grammar, row.range, other.version) is not False for other in here if not other.local)
            else:
                follows = bool(here) and held is not None and _ranges.allows(row.grammar, row.range, held.version) is not False
            if follows or row.kind == "peerDependencies" and row.optional and not held:
                continue  # Judged with what the lockfile holds, or it brings nothing in.
            version = held.version if held and hidden else ""
            self.add(_rows.Question(row.ecosystem, row.name, row.range, row.grammar, version, local=row.local, file=row.file))
            if row.local or row.kind in {*_rows.PINS, _npm.CONFIG} or self.only not in ("", row.ecosystem):
                continue
            if _projects.UNLOCKED.fullmatch(row.kind):
                self.apart.add(row.name)
                continue
            why = ("no lockfile holds it" if lock is None else f"Git ignores {lock.file}" if hidden else f"{lock.file} does not hold what {row.file} asks for" if lock.whole
                   else f"{lock.file} lists only what somebody wrote into it")
            self.alone[why].add(row.name)

    def unseen(self) -> Iterator[str]:
        """The files that changed and that nobody read."""
        def changed(file: str) -> bool:
            return file in self.before.changed or file not in self.before.files.names

        def ours(file: str) -> bool:
            kind = _files.manifest(file) or _locks.LOCKFILES.get(posixpath.basename(file), ("", "npm"))[1]
            return self.only in ("", kind)

        yield from (why for file, why in self.now.unread.items() if changed(file) and ours(file))
        if aside := [file for file in self.now.aside if changed(file) and ours(file)]:
            yield f"{_wording.plural(len(aside), 'file')} in folders for tests or examples changed and {'was' if len(aside) == 1 else 'were'} not read: {_wording.some(aside, 4)}"
        for file in self.before.files.names:
            if _files.lockfile(file) and file not in self.now.files.names and ours(file) and file not in self.before.aside:
                left = [lock.file for lock in self.now.locks if posixpath.dirname(lock.file) == posixpath.dirname(file) and lock.ecosystem == _locks.LOCKFILES[posixpath.basename(file)][1]]
                if not left:
                    yield f"{file} is gone, so nothing says which versions an install takes"
        if self.only:
            return
        if others := [f"{file} ({tool})" for file in self.now.files.names if (tool := _files.other(file)) and changed(file)]:
            yield f"only packages from npm and PyPI are looked up, and these files changed too: {_wording.some(others, 6)}"
        yield from (f"{folder} is a repository of its own and stands at another commit now, which was not read" for folder in self.now.files.nested
                    if folder in self.before.changed or folder not in self.before.files.nested)

    def run(self) -> Change:
        self.holds()
        self.asks()
        alone = [f"what {_wording.some(sorted(names), 6)} {'brings' if len(names) == 1 else 'bring'} along was not checked, because {why}" for why, names in self.alone.items()]
        still = [*alone, *self.unseen()]
        gaps = [f"{file} is ignored by Git, so only the packages that the manifests name were compared" for file in self.now.hidden]
        gaps += [f"{why.replace('was not read', 'could not be read as it was before', 1)}. All that takes its place counts as new"
                 for file, why in self.before.unread.items() if file not in self.now.unread and _files.lockfile(file)]
        gaps += [f"what {_wording.some(sorted(self.apart), 6)} brings along stands in no lockfile, since it only builds the project or serves Hatch"] * bool(self.apart)
        gaps += [gap for gap in self.now.gaps if gap not in self.before.gaps]
        rows = sorted(self.found.values(), key=lambda row: (not row.direct, row.ecosystem, row.name, row.version))
        return Change(rows, [gap for gap in dict.fromkeys(gaps) if gap not in still], list(dict.fromkeys(still)))


def compare(now: _projects.Project, before: _projects.Project, only: str = "") -> Change:
    """What the project holds or asks for now and did not before, and what could not be compared; `only` keeps to one ecosystem."""
    return _Comparison(now, before, only).run()
