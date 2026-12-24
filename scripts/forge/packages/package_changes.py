"""Which packages a change brings into a project: new ones, other versions of old ones, and those that came along with them.

Each lockfile is compared with itself as the base has it, never with the others: a version that another project of the repository has
long had is news for the one that takes it now.
"""

from __future__ import annotations

import posixpath
from collections import defaultdict
from collections.abc import Callable, Iterator
from typing import NamedTuple

from ..core import wording as _wording
from . import beside_manifests as _beside
from . import locked_requests as _locked
from . import npm_manifests as _npm
from . import one_project as _one
from . import package_files as _files
from . import package_rows as _rows
from . import package_settings as _settings
from . import package_sources as _sources
from . import version_ranges as _ranges

USUAL = "the usual registry"  # The public one, or the one that stands for it here, which most lockfiles don't name.
LIMITS = {"constraints", "constraint-dependencies"}  # They only say which versions others may take.
Name = tuple[str, str]  # Ecosystem and name.


class Change(NamedTuple):
    """What a change brought in; `open` says where it may have brought in more than that, so that nobody can call the whole of it fine."""

    questions: list[_rows.Question]
    gaps: list[str]
    open: list[str]
    apart: frozenset[Name] = frozenset()  # Packages of which no lockfile ever holds what they bring along.


class _Held(NamedTuple):
    """What the lockfiles that one goes on from hold: by name and version the hosts that supplied it, and the addresses that no registry stands behind."""

    versions: dict[Name, dict[str, set[str]]]
    addresses: dict[Name, set[tuple[str, str]]]


def _sign(row: _rows.Wanted) -> tuple[str, ...]:
    """What makes a request the same as one in the base, whatever list it stands in."""
    return (*row[:3], row.alias, row.local, row.mark, row.index, *((row.kind, row.only) if row.kind in _rows.PINS else ()))


class _Comparison:
    def __init__(self, now: _one.Project, before: _one.Project, only: str) -> None:
        self.now, self.before, self.only = now, before, only
        self.direct = {(row.ecosystem, row.name) for row in now.wanted}
        self.here = {lock.file for lock in (*now.locks, *now.unused)}
        self.older: dict[str, _Held] = {}  # By lockfile.
        self.usual: dict[str, set[str]] = {}  # By ecosystem, the registries that the base's own settings put in the place of the public one.
        self.placed = {(*row[:2], row.local, row.mark, row.index) for row in before.wanted if row.local or row.index}
        self.found: dict[tuple[object, ...], _rows.Question] = {}
        self.alone: dict[str, set[str]] = defaultdict(set)  # By what is missing, the packages of which nobody can tell what they bring along.
        self.apart: set[Name] = set()

    def changed(self, file: str) -> bool:
        """Whether a file is another one than in the base. One under an unusual name is known there only by what was read."""
        return file in self.before.changed or file not in self.before.files.names and file not in self.before.unread

    def _was(self, lock: _rows.Lock) -> _Held:
        """What the base holds in the same lockfile, or for a new one in those that are gone now or lay beside it."""
        if lock.file not in self.older:
            known = [old for old in (*self.before.locks, *self.before.unused) if old.ecosystem == lock.ecosystem]
            same = [old for old in known if old.file == lock.file] or [
                old for old in known if old.file not in self.here or posixpath.dirname(old.file) == posixpath.dirname(lock.file)]
            held = self.older[lock.file] = _Held(defaultdict(lambda: defaultdict(set)), defaultdict(set))
            for old in same:
                for row in old.held:
                    if row.local:
                        held.addresses[row.ecosystem, row.name].add((row.local, row.mark))
                    else:
                        held.versions[row.ecosystem, row.name][row.version].add(self._supplier(self.before, row))
        return self.older[lock.file]

    def _supplier(self, project: _one.Project, row: _rows.Held) -> str:
        """The host behind a held package, or USUAL; nothing for a requirements file, which never says it."""
        if row.file in project.requirements:
            return ""
        if not row.origin or row.origin in _rows.PUBLIC[row.ecosystem]:
            return USUAL
        if not self.usual:
            self.usual = {"npm": set(), "pypi": set()}
            for file in self.before.files.names:
                for line in _settings.of_file(self.before, file):
                    self.usual[line.ecosystem] |= {line.host} if line.key in (_settings.DEFAULT, _settings.MIRROR) else set()
        return USUAL if row.origin in self.usual[row.ecosystem] else row.origin

    def add(self, question: _rows.Question, lock: _rows.Lock | None) -> None:
        if not self.only or question.ecosystem == self.only:
            name = question.ecosystem, question.name
            until_now = tuple(reversed(_ranges.newest_first(question.ecosystem, self._was(lock).versions.get(name, ())))) if lock else ()
            asked = question._replace(before=until_now, direct=name in self.direct)
            self.found.setdefault((*name, question.version or question.range, until_now, question.note), asked)

    def news(self, lock: _rows.Lock, row: _rows.Held) -> str | None:
        """What is new about a package that a lockfile holds: "" for its version, else in words; None where nothing is."""
        name, was = (row.ecosystem, row.name), self._was(lock)
        if row.local:
            known = was.addresses.get(name, set())
            return None if (row.local, row.mark) in known else "it comes from another address than before" if known else ""
        hosts = was.versions.get(name, {}).get(row.version)
        if hosts is None:
            return ""
        host = self._supplier(self.now, row)
        return None if not host or "" in hosts or host in hosts else f"{row.origin or USUAL} supplies it now, and {' and '.join(sorted(hosts))} did before"

    def holds(self) -> None:
        """What the lockfiles hold now and did not before."""
        for lock in (*self.now.locks, *self.now.unused):
            for row in lock.held if lock.file not in self.now.hidden else ():
                if row.local in ("workspace", "file") or (note := self.news(lock, row)) is None:
                    continue
                self.add(_rows.Question(row.ecosystem, row.name, version=row.version, local=row.local, file=row.file, note=note), lock)
                if not lock.whole and lock.installs and not note:
                    self.alone[f"{lock.file} lists only what somebody wrote into it"].add(row.name)

    def _taken_over(self, lock: _rows.Lock, row: _rows.Wanted) -> bool:
        """Whether a lockfile followed a new address or a new index: what it holds of the package is then new as well."""
        held = [other for other in lock.held if other.name == row.name and bool(other.local) >= bool(row.local)]
        known = (*row[:2], row.local, row.mark, row.index) in self.placed
        return any(known or self.news(lock, other) is not None for other in held if other.local != "workspace")

    def follows(self, answers: _locked.Answers, row: _rows.Wanted) -> bool:
        """Whether a lockfile that Git keeps says already what an install takes for a row, or the row brings nothing in at all."""
        project, lock = answers.project, answers.project.lock_of(row)
        answer = answers.of(row)
        if row.kind == "peerDependencies" and answer == _locked.LACKS and (row.optional or lock is not None and lock.tool == "yarn"):
            return True  # yarn leaves it to the project to add its peers.
        if lock is None or lock.file in project.hidden:
            return False
        if row.local:
            held = [other for other in lock.held if other.name == (row.alias or row.name)]
            return not held if row.kind in _rows.PINS else project is self.before and any(other.local for other in held) or self._taken_over(lock, row)
        if row.kind in _rows.PINS:
            return answer == _locked.FOLLOWS
        if answer == _locked.LACKS:  # Compiled for one system, a requirements file leaves out what others need.
            return bool(row.marker) and lock.tool == "pip" and lock.whole and lock.file != row.file
        return lock.installs and answer == _locked.FOLLOWS and (not row.index or project is self.before or self._taken_over(lock, row))

    def asks(self) -> None:
        """What the manifests ask for now and did not before, or what a lockfile no longer answers, as far as none follows it."""
        now, then = _locked.Answers(self.now), _locked.Answers(self.before)
        asked = defaultdict(list)
        for row in self.before.wanted:
            asked[_sign(row)].append(row)
        there = {*self.now.files.names, *self.now.requirements}
        for row in self.now.wanted:
            if row.local in ("workspace", "file") or not self.now.needed(row) or self.follows(now, row):
                continue  # Judged with what the lockfile holds, or it brings nothing in.
            old = [other for other in asked.get(_sign(row), ()) if other.file == row.file or other.file not in there]
            if old and not any(self.follows(then, other) for other in old):
                continue  # The base left it as open.
            self.ask(row)

    def ask(self, row: _rows.Wanted) -> None:
        lock, held = self.now.lock_of(row), self.now.installed(row)
        hidden = lock is not None and lock.file in self.now.hidden
        limited = lock is not None and not lock.installs and row.kind not in _rows.PINS
        self.add(_rows.Question(row.ecosystem, row.name, row.range, row.grammar, held.version if held and (hidden or limited) else "", local=row.local, file=row.file), lock)
        if row.local or row.kind in {*LIMITS, _rows.NESTED, _npm.CONFIG} or self.only not in ("", row.ecosystem):
            return
        if _one.UNLOCKED.fullmatch(row.kind):
            self.apart.add((row.ecosystem, row.name))
            return
        why = ("no lockfile holds it" if lock is None else f"Git ignores {lock.file}" if hidden else f"{lock.file} only says which versions others may take" if limited
               else f"{lock.file} pins no version of it" if lock.whole and lock.file == row.file else f"{lock.file} does not hold what {row.file} asks for" if lock.whole
               else f"{lock.file} lists only what somebody wrote into it")
        self.alone[why].add(row.name)

    def registries(self) -> Iterator[str]:
        """The registries that the project's files name now and did not before, and those that they no longer name."""
        named: list[dict[tuple[str, ...], str]] = []
        for project in (self.before, self.now):  # By folder, so that a line which moved into another file there is no news.
            named.append({(posixpath.dirname(file), line.ecosystem, line.key, line.host): file for file in sorted({*project.files.names, *project.requirements}) if self.changed(file)
                          for line in _settings.of_file(project, file) if line.key in (_settings.DEFAULT, _settings.EXTRA, _settings.MIRROR, _settings.LOST) or line.key.startswith("@")})
        for mine, others, says in ((named[1], named[0], "names {} now"), (named[0], named[1], "no longer names {}")):
            for (_, ecosystem, key, host), file in mine.items():
                if key == _settings.LOST and mine is named[1] and self.only in ("", ecosystem):
                    yield f"{file} could not be read, and it may name another registry now"
                elif (posixpath.dirname(file), ecosystem, key, host) not in others and host not in _rows.PUBLIC[ecosystem] | _sources.OPEN and key != _settings.LOST and self.only in ("", ecosystem):
                    what = f"{_sources.shown(host)} as a source of {f'{key} packages' if key.startswith('@') else 'packages'}"
                    yield f"{file} {says.format(what)}, so every package that is installed anew can be another one than before"

    def unseen(self) -> Iterator[str]:
        """The files that changed and that nobody read, or not all of them."""
        def ours(file: str) -> bool:
            return self.only in ("", _files.manifest(file) or _files.lockfile(file) or "npm")

        yield from (why for file, why in self.now.unread.items() if self.changed(file) and ours(file))
        for file, gaps in self.now.odd.items():
            known = frozenset().union(*self.before.odd.get(file, {}).values())
            yield from (text for text, signs in gaps.items() if signs - known and ours(file))
        if aside := [file for file in self.now.aside if self.changed(file) and ours(file)]:
            yield f"{_wording.plural(len(aside), 'file')} in folders for tests or examples changed and {'was' if len(aside) == 1 else 'were'} not read: {_wording.some(aside, 4)}"
        yield from self._gone(ours)
        touched = sorted(self.before.changed | {file for file in self.now.files.names if self.changed(file)})
        lists = [file for file in touched if (kind := _beside.kind(file)) and self.only in ("", kind) and file not in self.now.aside
                 and (part := _beside.part(self.now, file)) and part != _beside.part(self.before, file)]
        if lists:
            yield f"{_wording.some(lists, 4)} {'installs' if len(lists) == 1 else 'install'} packages of {'its' if len(lists) == 1 else 'their'} own, which are not read here, and that part changed"
        if copies := [file for file in touched if "node_modules" in file.split("/")[:-1] and self.only != "pypi"]:
            folders = sorted({file[:file.index("node_modules/") + 12] for file in copies})
            yield f"{_wording.plural(len(copies), 'file')} that Git tracks in {_wording.some(folders, 3)} changed, and nobody looked at that code"
        if archives := [file for file in touched if (kind := _files.archive(file)) and self.only in ("", kind)]:
            yield (f"{_wording.plural(len(archives), 'archive')} from which packages are installed changed, and nobody looked inside: {_wording.some(archives, 3)}"
                   + (". `yarn install --check-cache` compares those in yarn's cache with the registry" if any(file.endswith(".zip") for file in archives) else ""))
        if self.only:
            return
        if others := [f"{file} ({tool})" for file in self.now.files.names if (tool := _files.other(file)) and self.changed(file)]:
            yield f"only packages from npm and PyPI are looked up, and these files changed too: {_wording.some(others, 6)}"
        yield from (f"{folder} is a repository of its own and stands at another commit now, which was not read" for folder in self.now.files.nested
                    if folder in self.before.changed or folder not in self.before.files.nested)

    def _gone(self, ours: Callable[[str], bool]) -> Iterator[str]:
        """Lockfiles that are gone while a manifest that they answered for is still there and has no other one."""
        homes = {(kind, posixpath.dirname(file)) for file in self.now.files.names if file not in self.now.aside and (kind := _files.manifest(file))}
        for file in self.before.files.names:
            kind = _files.lockfile(file)
            if not kind or file in self.now.files.names or file in self.before.aside or not ours(file):
                continue
            for ecosystem, folder in homes:
                answered = self.before.lock_in(kind, folder)
                if ecosystem == kind and self.now.lock_in(kind, folder) is None and (answered.file == file if answered else folder == posixpath.dirname(file)):
                    yield f"{file} is gone, so nothing says which versions an install takes"
                    break

    def run(self) -> Change:
        self.holds()
        self.asks()
        alone = [f"what {_wording.some(sorted(names), 6)} {'brings' if len(names) == 1 else 'bring'} along was not checked, because {why}" for why, names in self.alone.items()]
        still = [*self.registries(), *alone, *self.unseen()]
        gaps = [f"{file} is ignored by Git, so only the packages that the manifests name were compared" for file in self.now.hidden]
        gaps += [f"{why.replace('was not read', 'could not be read as it was before', 1)}. All that takes its place counts as new"
                 for file, why in self.before.unread.items() if file not in self.now.unread and _files.lockfile(file)]
        gaps += [gap for gap in self.now.gaps if gap not in self.before.gaps]
        rows = sorted(self.found.values(), key=lambda row: (not row.direct, row.ecosystem, row.name, row.version))
        return Change(rows, [gap for gap in dict.fromkeys(gaps) if gap not in still], list(dict.fromkeys(still)), frozenset(self.apart))


def compare(now: _one.Project, before: _one.Project, only: str = "") -> Change:
    """What the project holds or asks for now and did not before, and what could not be compared; `only` keeps to one ecosystem."""
    return _Comparison(now, before, only).run()
