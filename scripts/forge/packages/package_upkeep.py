"""Which packages of a project are behind: what to fix first, what can move together, and what needs a step of its own.

It also writes the versions of those packages down with their date, for tools that compare without asking a registry.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any, NamedTuple

from . import manager_commands as _managers
from . import package_facts as _facts
from . import package_flaws as _flaws
from . import package_neighbours as _neighbours
from . import package_rows as _rows
from . import package_verdicts as _verdicts
from . import version_ranges as _ranges

Name = tuple[str, str]  # Ecosystem and name.


class Behind(NamedTuple):
    """One package that the project asks for: the version it has, the newest of the same line, and the newest of all."""

    name: Name
    has: str
    near: str
    newest: str
    lines: int  # That begin after the one it has.
    home: str  # The repository that its publisher names.


def _behind(bench: _verdicts.Judge, facts: _facts.Facts, has: str, found: _flaws.Found) -> Behind:
    """How far one package is behind, counting only versions that are good to move to."""
    ecosystem, at, latest = facts.ecosystem, _ranges.parse(facts.ecosystem, has), _ranges.parse(facts.ecosystem, facts.latest)
    ahead = [number for number in _ranges.newest_first(ecosystem, facts.releases)
             if at and (parsed := _ranges.parse(ecosystem, number)) and parsed > at and (not latest or parsed <= latest) and bench.good(facts, number, found)]
    line = _ranges.line(ecosystem, has)
    near = next((number for number in ahead if _ranges.line(ecosystem, number) == line), has)
    return Behind((ecosystem, facts.name), has, near, ahead[0] if ahead else has, len({_ranges.line(ecosystem, number) for number in ahead} - {line}), facts.repository)


def _asked_for(bench: _verdicts.Judge, names: Collection[Name]) -> list[_rows.Question]:
    """A question for each package that the project asks for, about the oldest version it has, or about its range where no lockfile holds it."""
    questions: dict[Name, _rows.Question] = {}
    for row in bench.project.wanted:
        name = (row.ecosystem, row.name)
        if row.local or row.kind in _managers.PINS or name in questions or names and name not in names:
            continue
        held = bench.has(*name)
        if held or row.kind != "peerDependencies":  # A peer that nobody installed is for those who use this project.
            questions[name] = _rows.Question(*name, "" if held else row.range, row.grammar, held[-1] if held else "", direct=False)
    return [questions[name] for name in sorted(questions)]


def _brought_in(bench: _verdicts.Judge, asked: Collection[_rows.Question]) -> list[_rows.Question]:
    """What else the lockfiles hold with a flaw that matters. One question to OSV covers them all."""
    known = {(question.ecosystem, question.name, question.version) for question in asked}
    rows = {(row.ecosystem, row.name, row.version) for row in bench.project.held if not row.local} - known
    found = _flaws.within(bench.library, sorted(row for row in rows if bench.sources.judge(*row[:2], public=bench.public).word == "public"))
    return [_rows.Question(*row[:2], version=row[2], direct=False) for row, flaws in sorted(found.items()) if any(flaw.malware or flaw.weight != "low" for flaw in flaws.flaws)]


def outdated(bench: _verdicts.Judge, names: Collection[Name] = ()) -> tuple[dict[str, Any], list[_verdicts.Verdict]]:
    """The packages of a project in the order in which to renew them, and what is known of those that it asks for."""
    asked = _asked_for(bench, names)
    brought = [] if names else _brought_in(bench, asked)
    verdicts = bench.answers([*asked, *brought])
    mine, others = verdicts[: len(asked)], verdicts[len(asked):]
    known = [verdict for verdict in mine if verdict.facts and verdict.facts.releases and verdict.version]
    flaws = bench.library.client.each(lambda verdict: _flaws.of(bench.library, *verdict.question[:2]), known)
    behind: dict[Name, Behind] = {}
    for verdict, found in zip(known, flaws, strict=True):
        assert verdict.facts is not None
        _given_up(bench, verdict)
        behind[verdict.question.ecosystem, verdict.question.name] = _behind(bench, verdict.facts, verdict.version, found)
    near = {name: row.near for name, row in behind.items() if row.near != row.has}
    pairs = [(verdict.facts, verdict.version) for verdict in known if verdict.facts]
    asks = bench.library.client.each(lambda pair: _neighbours.demands(bench, *pair), pairs) if any(row.lines for row in behind.values()) else []
    far = [(row, _held_by(behind, asks, row)) for row in behind.values() if row.lines]
    report = {
        "success": not any(reason.kind == "network" for verdict in verdicts for reason in verdict.reasons),
        "fix_first": [_urgent(verdict, behind) for verdict in sorted(mine, key=_worst_first) if any(reason.kind in _verdicts.URGENT for reason in verdict.reasons)],
        "came_along": came_along(bench, [verdict for verdict in others if verdict.reasons]),
        "together": {"packages": [{"package": ":".join(name), "has": behind[name].has, "to": version} for name, version in sorted(near.items())],
                     "do": _managers.moves(bench.project, near, {name: row.newest for name, row in behind.items()})} if near else {},
        "one_at_a_time": [{"package": ":".join(row.name), "has": row.has, "newest": row.newest, "lines": row.lines, **({"held_by": holders} if holders else {})}
                          for row, holders in sorted(far, key=lambda pair: (bool(pair[1]), pair[0].lines, pair[0].name))],
        "current": sum(row.newest == row.has for row in behind.values()),
        "not_checked": [{"package": ":".join(verdict.question[:2]), "why": reason.text} for verdict in verdicts for reason in verdict.reasons if reason.word == _verdicts.UNKNOWN]}
    return report, known


def came_along(bench: _verdicts.Judge, verdicts: Collection[_verdicts.Verdict]) -> dict[str, Any]:
    """Packages that others brought in, with the commands that renew them inside the ranges of those others, and the ones that name who that is."""
    names = {(verdict.question.ecosystem, verdict.question.name) for verdict in verdicts}
    return {"packages": [_urgent(verdict, {}) for verdict in sorted(verdicts, key=_worst_first)],
            "do": _managers.renewals(bench.project, names), "brought_in_by": _managers.why(bench.project, names)} if verdicts else {}


def brought_in(bench: _verdicts.Judge, name: Name) -> dict[str, Any]:
    """Every copy of one package that no manifest asks for."""
    versions = {row.version for row in bench.project.held if (row.ecosystem, row.name) == name and not row.local}
    verdicts = bench.answers(_rows.Question(*name, version=version, direct=False) for version in _ranges.newest_first(name[0], versions))
    for verdict in verdicts:
        _given_up(bench, verdict)
    return came_along(bench, verdicts)


def _given_up(bench: _verdicts.Judge, verdict: _verdicts.Verdict) -> None:
    """Add what the publisher says against a version, and the one to move to instead."""
    if verdict.facts and (release := verdict.facts.releases.get(verdict.version)):
        bench.given_up(verdict, verdict.facts, release)
        if any(reason.kind in _verdicts.URGENT for reason in verdict.reasons):
            verdict.instead = verdict.instead or bench.instead(verdict, verdict.facts)


def _worst_first(verdict: _verdicts.Verdict) -> tuple[int, str]:
    return -_verdicts.ORDER.index(verdict.word), verdict.question.name


def _held_by(behind: dict[Name, Behind], asks: Iterable[dict[str, list[str]]], row: Behind) -> list[str]:
    """The packages of the project that refuse the newest version of another one, without those that move in the same step."""
    ecosystem, name = row.name
    return [other.name[1] for other, asked in zip(behind.values(), asks, strict=True)
            if other.name[0] == ecosystem and not (other.home and (other.home, other.has) == (row.home, row.has))
            and name in asked and not any(_ranges.allows(ecosystem, wanted, row.newest) is not False for wanted in asked[name])]


def _urgent(verdict: _verdicts.Verdict, behind: dict[Name, Behind]) -> dict[str, Any]:
    name = (verdict.question.ecosystem, verdict.question.name)
    line = {"package": ":".join(name), "has": verdict.version or None, "verdict": verdict.word, "why": [reason.text for reason in verdict.reasons if reason.word != _verdicts.UNKNOWN],
            "mended_by": verdict.instead or None}
    if verdict.instead and name in behind:
        line["how"] = "together" if verdict.instead == behind[name].near else "one at a time"
    return line


def catalogue(known: Iterable[_verdicts.Verdict], today: str) -> dict[str, Any]:
    """The versions of each package from the one in use on, those that somebody advises against, and its notes, with the day of the look-up."""
    packages = {}
    for verdict in known:
        facts = verdict.facts
        if facts is None:
            continue
        ecosystem, at = facts.ecosystem, _ranges.parse(facts.ecosystem, verdict.version)
        stable = [number for number in reversed(_ranges.newest_first(ecosystem, facts.releases))
                  if not _ranges.early(ecosystem, number) and at and (parsed := _ranges.parse(ecosystem, number)) and parsed >= at]
        against = {number: words for number in stable if (words := facts.releases[number].deprecated or facts.releases[number].yanked)}
        packages[f"{ecosystem}:{facts.name}"] = {"versions": stable, **({"deprecated": against} if against else {}), **({"migration": links[0]} if (links := _facts.notes(facts)) else {})}
    return {"as_of": today, "packages": packages}
