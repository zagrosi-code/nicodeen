"""The other packages that a project asks for, as far as they bear on moving one: who holds it back, what it needs, and what moves along."""

from __future__ import annotations

import json
import posixpath
from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import Any

from ..core import storage as _storage
from . import manager_commands as _managers
from . import package_facts as _facts
from . import package_flaws as _flaws
from . import package_projects as _projects
from . import package_verdicts as _verdicts
from . import python_manifests as _python
from . import version_ranges as _ranges

BEFORE, TOGETHER = "before this step", "together with this step"


def demands(bench: _verdicts.Judge, facts: _facts.Facts, version: str) -> dict[str, list[str]]:
    """What a version asks of the packages beside it: npm's peers, or all that a Python package requires, with several ranges where its markers differ."""
    if facts.ecosystem == "npm":
        return {peer: [wanted] for peer, wanted in facts.releases[version].peers} if version in facts.releases else {}
    found = defaultdict(list)
    for line in bench.library.page(facts.name, version)[1]:
        if (row := _python.requirement(line, "", "")) and not row.local and "extra" not in row.marker:
            found[row.name].append(row.range)
    return dict(found)


def _own_word(project: _projects.Project, name: str) -> tuple[str, dict[str, Any]]:
    """The version and the peers of an npm package as its installed copy states them, for those whose registry is not asked."""
    root = project.root.resolve()
    for folder in {folder: None for row in project.wanted if (row.ecosystem, row.name) == ("npm", name) for folder in _projects.above(posixpath.dirname(row.file))}:
        try:
            place = (root / folder / "node_modules" / name / "package.json").resolve(strict=True)  # pnpm links to its store, which stands in the project too.
            data = json.loads(_storage.read_no_follow(str(place), 1024 * 1024)) if place.is_relative_to(root) else None
        except (OSError, ValueError, RecursionError):
            continue
        if isinstance(data, dict) and isinstance(data.get("version"), str):
            peers = data.get("peerDependencies")
            return data["version"], peers if isinstance(peers, dict) else {}
    return "", {}


class Neighbours:
    """`has` holds the version that the project has of each other package, `demands` the ranges of ours that it works with."""

    def __init__(self, bench: _verdicts.Judge, ecosystem: str, name: str) -> None:
        self.bench, self.ecosystem, self.name = bench, ecosystem, name
        self.facts: dict[str, _facts.Facts] = {}
        self.has: dict[str, str] = {}
        self.demands: dict[str, list[str]] = {}
        self.unasked: list[str] = []
        others = sorted({row.name for row in bench.project.wanted if row.ecosystem == ecosystem and row.name != name and not row.local and row.kind not in _managers.PINS})
        self.has = {other: versions[-1] for other in others if (versions := bench.has(ecosystem, other))}
        public = [other for other in self.has if bench.sources.judge(ecosystem, other, public=bench.public).word == "public"]
        for other in self.has.keys() - set(public):
            version, peers = _own_word(bench.project, other) if ecosystem == "npm" else ("", {})
            if not version:
                self.unasked.append(other)
            elif isinstance(wanted := peers.get(name), str):
                self.demands[other] = [wanted]
        client = bench.library.client
        self.facts = dict(zip(public, client.each(lambda other: bench.library.facts(ecosystem, other, self.has[other]), public), strict=True))
        self.unasked = sorted([*self.unasked, *(other for other, facts in self.facts.items() if facts.why)])
        for other, wanted in zip(public, client.each(lambda other: demands(bench, self.facts[other], self.has[other]), public), strict=True):
            if name in wanted:
                self.demands[other] = wanted[name]

    def works(self, wanted: Iterable[str], version: str) -> bool:
        """Whether one of these ranges takes a version; a range that cannot be read holds nobody back."""
        return any(_ranges.allows(self.ecosystem, text, version) is not False for text in wanted)

    def _ready(self, other: str, fits: Callable[[str], bool], *, newest: bool = False) -> str:
        """The newest version that fits, of the first line above the one in use which has one; with `newest`, only the newest of all is tried."""
        facts, at = self.facts.get(other), _ranges.parse(self.ecosystem, self.has[other])
        if facts is None or at is None:
            return ""
        newer = [number for number in _ranges.newest_first(self.ecosystem, facts.releases)
                 if (parsed := _ranges.parse(self.ecosystem, number)) and parsed > at and self.bench.good(facts, number, _flaws.Found())]
        fitting = [number for number in (newer[:1] if newest else newer) if fits(number)]
        line = _ranges.line(self.ecosystem, fitting[-1]) if fitting else ""
        return next((number for number in fitting if _ranges.line(self.ecosystem, number) == line), "")

    def holders(self, version: str, before: str) -> list[dict[str, Any]]:
        """Who does not work with a version of our package yet, and which version of theirs does."""
        rows = []
        for other, wanted in self.demands.items():
            if self.works(wanted, version):
                continue
            # On PyPI each version is a question of its own, so only the newest is asked about.
            ready = self._ready(other, lambda number, other=other: self.works(self._theirs(other, number) or ["*"], version), newest=self.ecosystem == "pypi")
            when = (BEFORE if self.works(self._theirs(other, ready) or ["*"], before) else TOGETHER) if ready else ""
            rows.append(self._row(other, wanted, ready, when))
        return rows

    def _theirs(self, other: str, version: str) -> list[str]:
        return demands(self.bench, self.facts[other], version).get(self.name, [])

    def needs(self, facts: _facts.Facts, version: str, before: str) -> list[dict[str, Any]]:
        """What a version of our package asks of the others that the project does not give it yet."""
        rows, present = [], demands(self.bench, facts, before)
        for other, wanted in demands(self.bench, facts, version).items():
            held = self.bench.has(self.ecosystem, other)
            if not held or any(self.works(wanted, number) for number in held) or other not in self.has:
                continue
            ready = self._ready(other, lambda number, wanted=wanted: self.works(wanted, number))
            when = (BEFORE if self.works(present.get(other, ["*"]), ready) else TOGETHER) if ready else ""
            rows.append(self._row(other, wanted, ready, when))
        return rows

    def _row(self, other: str, wanted: list[str], ready: str, when: str) -> dict[str, Any]:
        missing = "no newer version of it fits yet" if other in self.facts else "its registry was not asked"
        return {"package": f"{self.ecosystem}:{other}", "has": self.has[other], "range": " or ".join(dict.fromkeys(wanted)), "ready": ready or None, "when": when or missing}

    def along(self, facts: _facts.Facts, now: str, version: str) -> dict[str, str]:
        """Those that move in the same step: parts of the same project with the same version, and the types of our package."""
        found, types, line = {}, "@types/" + self.name.removeprefix("@").replace("/", "__"), _ranges.line(self.ecosystem, version)
        for other, theirs in self.facts.items():
            if self.has[other] == now and facts.repository and theirs.repository == facts.repository and version in theirs.releases:
                found[other] = version
            elif other == types and (number := self._ready(other, lambda number: _ranges.line(self.ecosystem, number) == line)):
                found[other] = number
        return found
