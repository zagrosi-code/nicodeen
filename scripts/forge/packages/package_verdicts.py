"""One answer for each package: fine, look first, stop, or not checked, with the reasons.

A fact that nobody gave never counts as good news. Only what the registries record decides: dates, versions, names, scripts, build
records and OSV's list. What a publisher wrote is handed on as a quotation.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from . import package_facts as _facts
from . import package_flaws as _flaws
from . import package_names as _names
from . import package_projects as _projects
from . import package_rows as _rows
from . import package_sources as _sources
from . import version_ranges as _ranges

FINE, UNKNOWN, LOOK, STOP = "fine", "not checked", "look first", "stop"
ORDER = (FINE, UNKNOWN, LOOK, STOP)
FRESH = datetime.timedelta(days=1)  # Most malicious releases of good packages are found and taken away within a day.
NEW = datetime.timedelta(days=90)
MONTH = datetime.timedelta(days=30)
SETTLED, VERSIONS = datetime.timedelta(days=365), 10  # A history that nobody can make up afterwards.
STALE = datetime.timedelta(days=730)
REGISTRIES = {"npm": "npm", "pypi": "PyPI"}
ENGINES = {"npm": "Node", "pypi": "Python"}
SHARED_ALIKE = re.compile(r"\bA?GPL|GNU (?:Affero )?General Public", re.IGNORECASE)
RESTRICTED = re.compile(r"\b(?:BUSL|SSPL|Elastic-|PolyForm|CC-BY-NC|Commons.Clause|Business Source|Proprietary)", re.IGNORECASE)
FAMILIES = {"agpl": "agpl|affero", "lgpl": "lgpl|lesser", "gpl": "gpl|general public", "mpl": "mpl|mozilla", "apache": "apache", "bsd": "bsd", "mit": r"\bmit\b", "isc": r"\bisc\b",
            "psf": "psf|python software"}
URGENT = {"malware", "vulnerable", "withdrawn", "gone", "missing", "absent", "deprecated", "status"}  # Reasons to leave a version that is in use.
OF_THE_VERSION = {"absent", "withdrawn", "malware", "vulnerable", "fresh", "new script", "deprecated", "engine", "peer"}  # Another version could be free of these.


class Reason(NamedTuple):
    word: str  # The verdict that it stands for.
    kind: str
    text: str


@dataclass
class Verdict:
    """The answer about one question."""

    question: _rows.Question
    version: str = ""
    reasons: list[Reason] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    facts: _facts.Facts | None = None
    flaws: list[_flaws.Flaw] = field(default_factory=list)
    licence: str = ""
    proven: str = ""  # The repository in the registry's build record.
    similar: str = ""
    instead: str = ""

    @property
    def word(self) -> str:
        return max((reason.word for reason in self.reasons), key=ORDER.index, default=FINE)

    def add(self, word: str, kind: str, text: str) -> None:
        self.reasons.append(Reason(word, kind, text))


def _day(at: str) -> str:
    return at[:10]


def _licences(text: str) -> list[str]:
    """The licences to choose from in `(MIT OR GPL-3.0-only)`."""
    return [part.strip(" ()") for part in re.split(r"\s+OR\s+", text)]


def same_licence(one: str, other: str) -> bool:
    """Whether two texts name the same licences: PyPI says `BSD License` of an old version and `BSD-3-Clause` of a new one."""
    def families(text: str) -> set[str]:
        return {next((name for name, pattern in FAMILIES.items() if re.search(pattern, part, re.IGNORECASE)), part.lower()) for part in _licences(text)}
    return families(one) == families(other)


class Judge:
    """Weighs the packages of one project."""

    def __init__(self, project: _projects.Project, sources: _sources.Sources, library: _facts.Library, *, public: bool = False) -> None:
        self.project, self.sources, self.library, self.public = project, sources, library, public
        self.now = library.client.now
        self.floors = {"npm": self._floor("npm", "npm"), "pypi": self._floor("pypi", "poetry")}  # Poetry's grammar holds Python's own.

    def _floor(self, ecosystem: str, grammar: str) -> tuple[list[str], str]:
        """The oldest Node or Python that the project supports, as versions to try, and the words that say so; the topmost files decide."""
        stated = self.project.runtimes[ecosystem]
        top = min((file.count("/") for file in stated), default=0)
        lowest = {low: (wanted, file) for file, wanted in stated.items() if file.count("/") == top and _ranges.readable(grammar, wanted) and (low := _ranges.lowest(grammar, wanted))}
        oldest = next(reversed(_ranges.newest_first(ecosystem, lowest)), "")
        if oldest in ("", "0", "0.0.0"):
            return [], ""
        wanted, file = lowest[oldest]
        # Who writes `>=20` runs the newest 20, so a package for Node 20.9 fits. Python's tools take the range at its word.
        last = f"{oldest.partition('.')[0]}.999.999"
        return [oldest, *([last] if ecosystem == "npm" and _ranges.allows(grammar, wanted, last) else [])], f"{wanted} ({file})"

    def _age(self, at: str) -> datetime.timedelta:
        return self.now - datetime.datetime.fromisoformat(at)

    def _runs(self, ecosystem: str, release: _facts.Release) -> bool:
        """Whether a version works with the oldest Node or Python of the project; True where either is not stated."""
        floor, _ = self.floors[ecosystem]
        return not floor or any(_ranges.allows(ecosystem, release.engine, version) is not False for version in floor)

    def settled(self, facts: _facts.Facts) -> bool:
        """Whether a package is well known or has a history that took years to make."""
        if _names.known(facts.ecosystem, facts.name):
            return True
        dates = [release.at for release in facts.releases.values() if release.at]
        return len(dates) >= VERSIONS and self._age(min(dates)) >= SETTLED

    def version(self, question: _rows.Question, facts: _facts.Facts) -> str:
        """The version that the lockfile chose, or that an install would take now; one that is named but gone is still the one in question."""
        if question.version:
            return question.version
        wanted = facts.tags.get(question.range) or question.range
        avoid = [number for number, release in facts.releases.items() if release.deprecated or release.yanked]
        # Python's tools pass over versions that need another Python; npm and its kin take the newest and at most warn.
        unfit = [number for number, release in facts.releases.items() if facts.ecosystem == "pypi" and not self._runs("pypi", release)]
        return _ranges.pick(question.grammar or facts.ecosystem, wanted, facts.releases, latest=facts.latest, avoid=avoid, unfit=unfit) or _projects.pinned(question)

    def answers(self, questions: Iterable[_rows.Question]) -> list[Verdict]:
        """A verdict for every question. What several need is asked for once, and many names at a time."""
        found = [Verdict(question) for question in questions]
        asking = []
        for verdict in found:
            question = verdict.question
            if question.local:
                self._elsewhere(verdict, question)
                continue
            source = self.sources.judge(question.ecosystem, question.name, public=self.public)
            if source.word == "public":
                asking.append(verdict)
            else:
                verdict.add(UNKNOWN, "private", f"it was not looked up, because {source.reason}")
        client = self.library.client
        known = client.each(lambda verdict: self.library.facts(*verdict.question[:2], verdict.question.version), asking)
        for verdict, facts in zip(asking, known, strict=True):
            verdict.facts = facts
            verdict.version = self.version(verdict.question, facts) if facts.releases and not facts.gone else verdict.question.version
        versions = _flaws.within(self.library, ((*verdict.question[:2], verdict.version) for verdict in asking if verdict.version))
        client.each(lambda pair: self._weigh(*pair, versions.get((*pair[0].question[:2], pair[0].version))), zip(asking, known, strict=True))
        return found

    @staticmethod
    def _elsewhere(verdict: Verdict, question: _rows.Question) -> None:
        """A package that no registry supplies."""
        where = {"git": "a Git repository", "url": "a plain address", "another registry": "a registry that its entry names", "catalog": "a catalog that has no such entry"}
        verdict.add(LOOK if question.local in ("git", "url") else UNKNOWN, "elsewhere",
                    f"it comes from {where.get(question.local, 'a place that cannot be read')} ({question.file}), so no registry can say anything about it")

    def _weigh(self, verdict: Verdict, facts: _facts.Facts, flaws: _flaws.Found | None) -> None:
        question, registry = verdict.question, REGISTRIES[verdict.question.ecosystem]
        if facts.why:
            verdict.add(UNKNOWN, "network", f"{registry} gave no answer: {facts.why}")
        elif facts.missing or facts.gone or not verdict.version:
            self._absent(verdict, facts, registry)
        else:
            self._release(verdict, facts, facts.releases.get(verdict.version), registry)
        if flaws is None and (facts.missing or facts.gone):  # OSV keeps the records of malware that the registries took away.
            found = _flaws.of(self.library, question.ecosystem, question.name)
            flaws = _flaws.Found(tuple(flaw for flaw in found.flaws if flaw.malware), found.why)
        self._flawed(verdict, flaws)
        if any(reason.kind in OF_THE_VERSION for reason in verdict.reasons) and not facts.gone:
            verdict.instead = self.instead(verdict, facts)

    def _absent(self, verdict: Verdict, facts: _facts.Facts, registry: str) -> None:
        """A package or version that an install would not get."""
        question = verdict.question
        if facts.gone:
            verdict.add(STOP, "gone", facts.gone)
        elif facts.missing:
            members = ", or only members of its scope can see it" if question.name.startswith("@") else ""
            verdict.add(UNKNOWN if question.version and members else STOP, "missing", f"{registry} has no package of this name{members}")
        else:
            newest = f"; the newest version is {facts.latest}" if facts.latest else ""
            floor, _ = self.floors[question.ecosystem]
            needs = f" that runs on Python {floor[0]}" if question.ecosystem == "pypi" and floor else ""
            verdict.add(STOP, "absent", f"{registry} has no version for {question.range or 'any range'}{needs}{newest}")
        if close := _names.lookalike(question.ecosystem, question.name):
            verdict.similar = close[0]
            verdict.add(LOOK, "name", f"perhaps {close[0]} was meant: the names differ by {close[1]}")

    def _release(self, verdict: Verdict, facts: _facts.Facts, release: _facts.Release | None, registry: str) -> None:
        question, version = verdict.question, verdict.version
        if release is None:
            verdict.add(STOP, "absent", f"{registry} no longer has {version}: it was taken away" if version in facts.removed else f"{registry} does not have version {version}")
            return
        famous, settled = _names.known(question.ecosystem, question.name), self.settled(facts)
        for gap in facts.unknown:
            verdict.add(UNKNOWN, "network", f"not known: {gap}")
        self._dates(verdict, facts, release, registry, settled)
        self._scripts(verdict, facts, release, famous, settled)
        if release.yanked:
            verdict.add(STOP, "withdrawn", f"its publisher withdrew {version}")
        if not settled and (close := _names.lookalike(question.ecosystem, question.name)):
            verdict.similar = close[0]
            verdict.add(LOOK, "name", f"its name differs from the well-known {close[0]} only by {close[1]}")
        if question.direct:
            self._kept_up(verdict, facts, release, famous)
            self._origin(verdict, facts, settled)
            self._licence(verdict, facts, release)
            self._fits(verdict, release)

    def _dates(self, verdict: Verdict, facts: _facts.Facts, release: _facts.Release, registry: str, settled: bool) -> None:
        dates = [row.at for row in facts.releases.values() if row.at]
        if not release.at:
            verdict.add(UNKNOWN, "date", f"{registry} does not say when {verdict.version} came out")
            return
        if self._age(release.at) < FRESH:
            verdict.add(LOOK, "fresh", f"{verdict.version} came out less than a day ago ({release.at[:16].replace('T', ' ')} UTC), and bad releases of good packages are mostly found within a day")
        if not settled and self._age(min(dates)) < NEW:
            verdict.add(LOOK, "new", f"it is new: its first version is from {_day(min(dates))}")

    def _scripts(self, verdict: Verdict, facts: _facts.Facts, release: _facts.Release, famous: bool, settled: bool) -> None:
        """Code that runs on installing, before anybody has looked at it."""
        if not release.scripts:
            if not release.built and not settled:
                verdict.add(LOOK, "script", "it exists as source only, so its own setup code runs when it is installed")
            elif not release.built:
                verdict.notes.append("exists as source only, so its own setup code runs when it is installed")
            return
        before = [number for number in verdict.question.before if number in facts.releases] or self._older(facts, verdict.version, release)
        added = [script for script in release.scripts if before and not any(script in facts.releases[number].scripts for number in before)]
        names = " and ".join(added or release.scripts)
        if added:
            verdict.add(LOOK, "new script", f"{verdict.version} runs a script when it is installed ({names}), which {before[-1]} did not")
        elif not famous and verdict.question.direct or not settled:
            verdict.add(LOOK, "script", f"it runs a script when it is installed ({names})")
        else:
            verdict.notes.append(f"runs {names} when it is installed")

    def _older(self, facts: _facts.Facts, version: str, release: _facts.Release) -> list[str]:
        """The version below this one that had stood for a month when it came out: a thief may publish several within an hour."""
        at, since = _ranges.parse(facts.ecosystem, version), self._age(release.at) + MONTH if release.at else None
        below = (number for number in _ranges.newest_first(facts.ecosystem, facts.releases) if at and since and (row := facts.releases[number]).at and self._age(row.at) >= since
                 and not _ranges.early(facts.ecosystem, number) and (other := _ranges.parse(facts.ecosystem, number)) and other < at)
        return [number for number in [next(below, "")] if number]

    @staticmethod
    def given_up(verdict: Verdict, facts: _facts.Facts, release: _facts.Release) -> None:
        """What its publisher or the registry says against using it any longer."""
        if release.deprecated:
            newer = facts.releases.get(facts.latest)
            whole = newer is None or bool(newer.deprecated)
            verdict.add(LOOK, "deprecated", "its publisher gave it up (deprecated)" if whole else f"its publisher advises against {verdict.version} (deprecated)")
        if facts.status:
            verdict.add(LOOK, "status", f"{REGISTRIES[facts.ecosystem]} marks it as {facts.status.partition(':')[0]}")

    def _kept_up(self, verdict: Verdict, facts: _facts.Facts, release: _facts.Release, famous: bool) -> None:
        self.given_up(verdict, facts, release)
        dates = [row.at for row in facts.releases.values()]
        if not famous and all(dates) and self._age(max(dates)) > STALE:
            verdict.add(LOOK, "stale", f"its last release is from {_day(max(dates))}")

    def _origin(self, verdict: Verdict, facts: _facts.Facts, settled: bool) -> None:
        """Whether the repository that it links is its own."""
        verdict.proven = self.library.built_in(facts, verdict.version)
        if verdict.proven or settled:
            return
        if not facts.repository:
            verdict.add(LOOK, "repository", "it links no repository where its code could be read")
            return
        if verdict.similar and self.sources.judge(facts.ecosystem, verdict.similar, public=self.public).word == "public":
            other = self.library.facts(facts.ecosystem, verdict.similar)
            if other.repository.lower() == facts.repository.lower():
                verdict.add(LOOK, "repository", f"the repository that it links, {facts.repository}, is that of {verdict.similar}")
                return
        verdict.add(LOOK, "repository", f"only its publisher says that it comes from {facts.repository}: see whether the project there names it")

    def _licence(self, verdict: Verdict, facts: _facts.Facts, release: _facts.Release) -> None:
        text, why = release.licence, ""
        if facts.ecosystem == "pypi" and verdict.version != facts.latest:
            text, _, why = self.library.page(facts.name, verdict.version)
        verdict.licence, choices = text, _licences(text)
        if why:
            verdict.add(UNKNOWN, "network", f"not known: its licence ({why})")
        elif text.upper() in ("", "NONE", "UNKNOWN", "N/A"):
            verdict.add(LOOK, "licence", "it states no licence")
        elif text.upper() == "UNLICENSED":
            verdict.add(LOOK, "licence", "its publisher allows nobody to use it (UNLICENSED)")
        elif text.upper().startswith("SEE LICENSE"):
            verdict.add(LOOK, "licence", "its licence is one of its own: read it")
        elif all(RESTRICTED.search(choice) for choice in choices):
            verdict.add(LOOK, "licence", f'its licence, "{text}", limits what it may be used for')
        elif all(SHARED_ALIKE.search(choice) and "exception" not in choice.lower() for choice in choices) and not any(map(SHARED_ALIKE.search, self.project.licences)):
            verdict.add(LOOK, "licence", f'its licence, "{text}", can oblige you to publish your own code')

    def _fits(self, verdict: Verdict, release: _facts.Release) -> None:
        ecosystem = verdict.question.ecosystem
        if not self._runs(ecosystem, release):
            verdict.add(LOOK, "engine", f"{verdict.version} needs {ENGINES[ecosystem]} {release.engine}, and this project supports {self.floors[ecosystem][1]}")
        for peer, wanted, has in self.unmet(ecosystem, release.peers):
            verdict.add(LOOK, "peer", f"it needs {peer} {wanted}, and this project has {has}")

    def has(self, ecosystem: str, name: str) -> list[str]:
        """The versions of a package that the project's own files ask for and its lockfiles chose, the newest first."""
        return _ranges.newest_first(ecosystem, {row.version for asked in self.project.wanted if (asked.ecosystem, asked.name) == (ecosystem, name) and (row := self.project.installed(asked))})

    def unmet(self, ecosystem: str, demands: Iterable[tuple[str, str]]) -> list[tuple[str, str, str]]:
        """Those of a package's demands on others that the project breaks: the name, the range, and the version that the project has."""
        return [(name, wanted, held[0]) for name, wanted in demands
                if (held := self.has(ecosystem, name)) and not any(_ranges.allows(ecosystem, wanted, version) is not False for version in held)]

    def stood(self, release: _facts.Release) -> bool:
        """Whether a version has been out for a day, the time in which most bad ones are found."""
        return bool(release.at) and self._age(release.at) >= FRESH

    def good(self, facts: _facts.Facts, number: str, found: _flaws.Found) -> bool:
        """Whether a version is one to move to: finished, a day old, in use, for this project's Node or Python, without a flaw that matters."""
        release = facts.releases[number]
        return (not _ranges.early(facts.ecosystem, number) and not release.deprecated and not release.yanked and self._runs(facts.ecosystem, release)
                and self.stood(release) and not any(flaw.malware or flaw.weight != "low" for flaw in _flaws.in_version(found, facts.ecosystem, number)))

    def _flawed(self, verdict: Verdict, found: _flaws.Found | None) -> None:
        if found is None:
            return
        if found.why:
            verdict.add(UNKNOWN, "network", f"known vulnerabilities could not be asked for: {found.why}")
            return
        verdict.flaws = list(found.flaws)
        ecosystem = verdict.question.ecosystem
        if any(flaw.malware for flaw in found.flaws):
            verdict.add(STOP, "malware", f"OSV lists it as malware ({next(flaw.id for flaw in found.flaws if flaw.malware)})")
            return
        # What came along with another package is only worth a word from moderate up. What the version before had too is no news, and stops nothing.
        flaws = [flaw for flaw in found.flaws if verdict.question.direct or flaw.weight != "low"]
        old = [flaw for flaw in flaws if any(flaw.hits(ecosystem, number) for number in verdict.question.before)]
        before = f", which {verdict.question.before[-1]} did not have" if verdict.question.before else ""
        for rows, has, new in (([flaw for flaw in flaws if flaw not in old], "has", before), (old, "still has", "")):
            if not rows:
                continue
            worst, ends = rows[0].weight or "of unstated weight", [flaw.mended(ecosystem, verdict.version) for flaw in rows]
            mended = f"mended in {_ranges.newest_first(ecosystem, ends)[0]}" if all(ends) else "not all of them are mended yet" if any(ends) else "which nothing mends yet"
            count = f"{len(rows)} known vulnerabilities, the worst {worst}" if len(rows) > 1 else f"a known vulnerability, {worst}"
            verdict.add(STOP if worst in ("critical", "high") and rows is not old else LOOK, "vulnerable", f"{verdict.version} {has} {count} ({rows[0].id}){new}, {mended}")

    def instead(self, verdict: Verdict, facts: _facts.Facts) -> str:
        """Another version without this one's faults: the newest that the range allows, else the newest of the same line, else that of the next line up."""
        ecosystem, question = facts.ecosystem, verdict.question
        found = _flaws.of(self.library, ecosystem, question.name)
        quiet = any(reason.kind == "new script" for reason in verdict.reasons)

        ordered = [number for number in _ranges.newest_first(ecosystem, facts.releases) if number != verdict.version and self.good(facts, number, found)
                   and not (quiet and facts.releases[number].scripts) and not any(flaw.hits(ecosystem, number) for flaw in verdict.flaws)]
        inside = [number for number in ordered if _ranges.allows(question.grammar or ecosystem, question.range, number)] if question.range and question.range not in facts.tags else []
        at = _ranges.parse(ecosystem, verdict.version) if verdict.version else None
        above = [number for number in ordered if at and (other := _ranges.parse(ecosystem, number)) and other > at]
        near = [[number for number in above if _ranges.line(ecosystem, number) == _ranges.line(ecosystem, version)] for version in (verdict.version, *above[-1:])]
        return next((numbers[0] for numbers in (inside, *near, ordered) if numbers), "") if not found.why else ""


def row(verdict: Verdict) -> dict[str, Any]:
    """The verdict as the command prints it."""
    question, facts = verdict.question, verdict.facts
    line: dict[str, Any] = {"package": f"{question.ecosystem}:{question.name}", "version": verdict.version or None, "verdict": verdict.word,
                            "reasons": [reason.text for reason in sorted(verdict.reasons, key=lambda reason: -ORDER.index(reason.word))]}
    if question.before:
        line["before"] = list(question.before)
    if not question.direct:
        line["came_along"] = True
    if verdict.instead:
        line["instead"] = verdict.instead
    if verdict.similar:
        line["similar"] = verdict.similar
    release = facts.releases.get(verdict.version) if facts else None
    if facts and release and question.direct:
        dates = [row.at for row in facts.releases.values() if row.at]
        line["facts"] = {"published": _day(release.at), "first_published": _day(min(dates, default="")), "last_published": _day(max(dates, default="")), "versions": len(facts.releases),
                         "well_known": _names.known(facts.ecosystem, facts.name), "licence": verdict.licence, "repository": verdict.proven or facts.repository,
                         "repository_is": "proven by the registry's build record" if verdict.proven else "claimed by the publisher" if facts.repository else "not stated",
                         "needs": f"{ENGINES[facts.ecosystem]} {release.engine}" if release.engine else "",
                         "peers": {peer: wanted for peer, wanted in release.peers if peer not in release.soft}}
    if verdict.notes and question.direct:
        line["notes"] = verdict.notes
    if verdict.flaws:
        line["vulnerabilities"] = [{"id": flaw.id, "weight": "malware" if flaw.malware else flaw.weight or "not stated", "mended_in": flaw.mended(question.ecosystem, verdict.version) or None}
                                   for flaw in verdict.flaws]
    words = {"summary": facts.summary if facts and question.direct else "", "deprecated": release.deprecated if release else "", "withdrawn": release.yanked if release else "",
             "status": facts.status if facts else "", "vulnerability": verdict.flaws[0].summary if verdict.flaws else ""}
    if any(words.values()):
        line["publisher_says"] = {key: text for key, text in words.items() if text}
    if facts:
        line["asked"] = facts.asked
    return line
