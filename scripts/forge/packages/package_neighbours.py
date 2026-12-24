"""The other packages that a project asks for, as far as they bear on moving one: who holds it back, what it needs, and what moves along."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Any

from . import installed_copies as _copies
from . import package_facts as _facts
from . import package_flaws as _flaws
from . import package_rows as _rows
from . import package_verdicts as _verdicts
from . import python_manifests as _python
from . import version_ranges as _ranges

BEFORE, TOGETHER = "before this step", "together with this step"
ROUNDS = 3  # What moves along may be held by others, which move along too.
MOST = 60  # New packages that are looked up for one plan.
Demands = dict[str, list[str]]


def demands(bench: _verdicts.Judge, facts: _facts.Facts, version: str) -> Demands | None:
    """What a version asks of the packages beside it: npm's peers, or all that a Python package requires, with several ranges where its markers differ.

    None where nobody said: that is no sign that it asks for nothing.
    """
    version = _ranges.spelled(facts.ecosystem, _ranges.public(version), facts.releases)
    if version not in facts.releases:
        return None
    if facts.ecosystem == "npm":
        return {peer: [wanted] for peer, wanted in facts.releases[version].peers}
    _, lines, why = bench.library.page(facts.name, version)
    found, lowest = defaultdict(list), next(iter(bench.floors["pypi"][0]), "")
    for line in lines:
        if (row := _python.requirement(line, "", "")) and not row.local and "extra" not in row.marker and _python.ever(row.marker, lowest):
            found[row.name].append(row.range)
    return None if why else dict(found)


def brings(bench: _verdicts.Judge, moving: Iterable[tuple[_facts.Facts, str]]) -> list[str]:
    """What speaks against the packages that these versions bring into a Python project and that no lockfile holds yet, and against what those bring in turn.

    Python's tools build a package without a wheel to learn what it needs, so its code runs before anybody can look at the lockfile. npm's kind writes it without that.
    """
    here = {row.name for row in (*bench.project.wanted, *bench.project.held) if row.ecosystem == "pypi"}
    found: dict[str, _verdicts.Verdict] = {}
    todo, lines, cut = [pair for pair in moving if pair[0].ecosystem == "pypi"], [], False
    while todo and not cut:
        asks = bench.library.client.each(lambda pair: demands(bench, *pair), todo)
        lines += [f"nobody says what {facts.name} {version} asks for, so what it brings in was not looked up" for (facts, version), wanted in zip(todo, asks, strict=True) if wanted is None]
        new = {name: ranges[-1] for wanted in asks for name, ranges in (wanted or {}).items() if name not in here and name not in found}
        cut = len(found) + len(new) > MOST
        verdicts = bench.answers([_rows.Question("pypi", name, wanted, "pypi", direct=False) for name, wanted in sorted(new.items())[:MOST - len(found)]])
        found |= {verdict.question.name: verdict for verdict in verdicts}
        todo = [(verdict.facts, verdict.version) for verdict in verdicts if verdict.facts and verdict.version]
    lines += [f"{f'{name} {verdict.version}'.rstrip()} would come along and stands in no lockfile yet, so look at it before the command runs: {'; '.join(reason.text for reason in verdict.reasons)}"
              for name, verdict in found.items() if verdict.reasons]
    return [*lines, *([f"more than {MOST} packages would come along that stand in no lockfile yet, and only so many were looked up"] if cut else [])]


class Neighbours:
    """`has` holds the version that the project has of each other package, `wants` what that version asks of the others, `unasked` those of which nobody can say it."""

    def __init__(self, bench: _verdicts.Judge, ecosystem: str, name: str) -> None:
        self.bench, self.ecosystem, self.name = bench, ecosystem, name
        others = {row.name: row for row in bench.project.wanted if row.ecosystem == ecosystem and row.name != name and not row.local and row.kind not in _rows.PINS}
        self.has = {other: versions[-1] for other in sorted(others) if (versions := bench.has(ecosystem, other))}
        self.wants: dict[str, Demands] = {}
        unasked = set()
        public = [other for other in self.has if bench.sources.judge(ecosystem, other).word == "public"]
        for other in self.has.keys() - set(public):
            row = others[other]  # Its registry is not asked, but the copy on the disk names its peers.
            copy = _copies.of_npm(bench.project.root, row.file, row.alias or other) if ecosystem == "npm" else {}
            peers = copy.get("peerDependencies")
            if copy:
                self.wants[other] = {peer: [wanted] for peer, wanted in peers.items() if isinstance(wanted, str)} if isinstance(peers, dict) else {}
            else:
                unasked.add(other)
        client = bench.library.client
        self.facts = dict(zip(public, client.each(lambda other: bench.library.facts(ecosystem, other, self.has[other]), public), strict=True))
        for other, wanted in zip(public, client.each(lambda other: demands(bench, self.facts[other], self.has[other]), public), strict=True):
            if wanted is None:
                unasked.add(other)
            else:
                self.wants[other] = wanted
        self.unasked = sorted(unasked)

    def _works(self, wanted: Iterable[str], version: str) -> bool:
        """Whether one of these ranges takes a version; a range that cannot be read holds nobody back."""
        return any(_ranges.allows(self.ecosystem, text, version) is not False for text in wanted)

    def _fits(self, other: str, number: str, moving: Mapping[str, str]) -> bool:
        """Whether a version of another package works with all that moves; one that says nothing about them does, one of which nobody can say it does not."""
        asked = demands(self.bench, self.facts[other], number)
        return asked is not None and all(self._works(asked.get(name, ["*"]), version) for name, version in moving.items())

    def _ready(self, other: str, fits: Callable[[str], bool], *, start: str = "", newest: bool = False) -> str:
        """The newest version that fits, of the first line above the one in use which has one; with `newest`, only the newest of all is tried."""
        facts, at = self.facts.get(other), _ranges.parse(self.ecosystem, start or self.has[other])
        if facts is None or at is None:
            return ""
        newer = [number for number in _ranges.newest_first(self.ecosystem, facts.releases)
                 if (parsed := _ranges.parse(self.ecosystem, number)) and parsed > at and self.bench.good(facts, number, _flaws.Found())]
        fitting = [number for number in (newer[:1] if newest else newer) if fits(number)]
        line = _ranges.line(self.ecosystem, fitting[-1]) if fitting else ""
        return next((number for number in fitting if _ranges.line(self.ecosystem, number) == line), "")

    def _refusing(self, moving: Mapping[str, str]) -> dict[str, tuple[str, list[str]]]:
        """Who does not work with what moves, and which package it refuses with which ranges."""
        found = {}
        for other, wanted in self.wants.items():
            refused = next((name for name, version in moving.items() if name in wanted and not self._works(wanted[name], version)), None)
            if refused and other not in moving:
                found[other] = refused, wanted[refused]
        return found

    def holders(self, version: str, before: str, along: Mapping[str, str]) -> list[dict[str, Any]]:
        """Who does not work with a version of our package or with what moves along, and which version of theirs does."""
        rows, moving = [], {self.name: version, **along}
        for other, (refused, wanted) in self._refusing(moving).items():
            # On PyPI each version is a question of its own, so only the newest is asked about.
            ready = self._ready(other, lambda number, other=other: self._fits(other, number, moving), newest=self.ecosystem == "pypi")
            now = {self.name: before, **{name: self.has[name] for name in along}}
            when = (BEFORE if self._fits(other, ready, now) else TOGETHER) if ready else ""
            rows.append({**self._row(other, self.has[other], " or ".join(dict.fromkeys(wanted)), ready, when), **({"of": refused} if refused != self.name else {})})
        return rows

    def needs(self, facts: _facts.Facts, version: str, before: str, along: Mapping[str, str]) -> list[dict[str, Any]]:
        """What our package and those that move with it ask of the others in their new versions, and what the project does not give them yet."""
        found = {}
        for about, old, new in [(facts, before, version), *((self.facts[other], self.has[other], number) for other, number in along.items())]:
            for row in self._needs(about, old, new, {self.name, *along}):
                found.setdefault(row["package"], row if about is facts else {**row, "for": about.name})
        return list(found.values())

    def _needs(self, facts: _facts.Facts, before: str, version: str, moving: Collection[str]) -> list[dict[str, Any]]:
        rows, present, wanted = [], demands(self.bench, facts, before) or {}, demands(self.bench, facts, version) or {}
        soft = facts.releases[version].soft if version in facts.releases else ()
        for other, text, has, _ in self.bench.unmet(self.ecosystem, facts.name, wanted, soft):
            if not has and other not in present and other not in moving:
                rows.append({"package": f"{self.ecosystem}:{other}", "has": None, "range": text, "ready": None, "when": f"add it {TOGETHER}"})
            elif has and other in self.has and other not in moving:
                ready = self._ready(other, lambda number, other=other: self._works(wanted[other], number), start=has)
                when = (BEFORE if self._works(present.get(other, ["*"]), ready) else TOGETHER) if ready else ""
                rows.append(self._row(other, has, text, ready, when))
        return rows

    def _row(self, other: str, has: str, wanted: str, ready: str, when: str) -> dict[str, Any]:
        missing = "its registry was not asked" if other not in self.facts else "nobody says whether a newer version of it fits" if other in self.unasked else "no newer version of it fits yet"
        shown = wanted if " or " in wanted else _verdicts.shown_range(self.ecosystem, wanted)
        return {"package": f"{self.ecosystem}:{other}", "has": has, "range": shown, "ready": ready or None, "when": when or missing}

    def along(self, facts: _facts.Facts, now: str, version: str) -> dict[str, str]:
        """Those that move in the same step: parts of the same project with the same version, the types of our package, and what would hold either of them."""
        found, types, line = {}, "@types/" + self.name.removeprefix("@").replace("/", "__"), _ranges.line(self.ecosystem, version)
        for other, theirs in self.facts.items():
            if self.has[other] == now and facts.repository and theirs.repository == facts.repository and version in theirs.releases:
                found[other] = version
            elif other == types and (number := self._ready(other, lambda number: _ranges.line(self.ecosystem, number) == line)):
                found[other] = number
        for _ in range(ROUNDS if self.ecosystem == "npm" else 0):
            moving = {self.name: version, **found}
            ready = {other: self._ready(other, lambda number, other=other, moving=moving: self._fits(other, number, moving)) for other, (refused, _) in self._refusing(moving).items()
                     if refused != self.name and other in self.facts}
            if not any(ready.values()):
                break
            found |= {other: number for other, number in ready.items() if number}
        return found
