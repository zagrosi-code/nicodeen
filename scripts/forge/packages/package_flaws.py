"""Known vulnerabilities and malware in packages, as the OSV database lists them, and the versions that mend them."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any, NamedTuple

from . import package_facts as _facts
from . import package_rows as _rows
from . import version_ranges as _ranges

ECOSYSTEMS = {"npm": "npm", "pypi": "PyPI"}
WEIGHTS = ("critical", "high", "moderate", "low", "")  # The last is for records that state none.
MOST = 1_000  # Packages in one question; OSV takes no more.
PAGES = 20
Wanted = tuple[str, str, str]  # Ecosystem, name, version.


class Flaw(NamedTuple):
    """One record. `spans` holds the versions it covers: from, the first mended one, the last known bad one; "" for an open end."""

    id: str
    aliases: tuple[str, ...]
    weight: str
    malware: bool
    summary: str
    spans: tuple[tuple[str, str, str], ...]
    versions: tuple[str, ...]

    def _span(self, ecosystem: str, version: str) -> tuple[str, str, str] | None:
        at = _ranges.parse(ecosystem, version)
        for span in self.spans if at else ():
            first, mended, last = (_bound(ecosystem, text) for text in span)
            if at and (first is None or first <= at) and (mended is None or at < mended) and (last is None or at <= last):
                return span
        return None

    def hits(self, ecosystem: str, version: str) -> bool:
        return version in self.versions or self._span(ecosystem, version) is not None

    def mended(self, ecosystem: str, version: str) -> str:
        """The version that mends it for those who have `version`; nothing where none does."""
        span = self._span(ecosystem, version)
        return span[1] if span else ""


def _bound(ecosystem: str, text: str) -> _ranges.Version | None:
    """An end of a span; some records write npm versions short, as `13.0`."""
    parts = text.count(".") if re.fullmatch(r"\d+(?:\.\d+)?", text) else 2
    return _ranges.parse(ecosystem, text + ".0" * (2 - parts)) if text else None


class Found(NamedTuple):
    """What is known about one package or version; with `why`, nothing is."""

    flaws: tuple[Flaw, ...] = ()
    why: str = ""


def _spans(events: object) -> Iterator[tuple[str, str, str]]:
    """The spans in a list of events, which OSV gives in order."""
    first = None
    for event in events if isinstance(events, list) else ():
        if not isinstance(event, dict):
            continue
        if isinstance(event.get("introduced"), str):
            if first is not None:
                yield first, "", ""
            first = "" if event["introduced"] == "0" else event["introduced"]
        elif first is not None and isinstance(end := event.get("fixed") or event.get("last_affected"), str):
            yield (first, end, "") if event.get("fixed") else (first, "", end)
            first = None
    if first is not None:
        yield first, "", ""


def _flaw(ecosystem: str, name: str, record: dict[str, Any]) -> Flaw | None:
    """A record as far as it concerns this package; None where it does not, or was withdrawn."""
    known, spans, versions = record.get("id"), [], []
    if not isinstance(known, str) or record.get("withdrawn"):
        return None
    for entry in record.get("affected") or []:
        package = entry.get("package") if isinstance(entry, dict) else None
        title = package.get("name") if isinstance(package, dict) and package.get("ecosystem") == ECOSYSTEMS[ecosystem] else None
        if not isinstance(title, str) or (_rows.python_name(title) if ecosystem == "pypi" else title) != name:
            continue
        versions += [version for version in entry.get("versions") or [] if isinstance(version, str)]
        for each in entry.get("ranges") or []:
            if isinstance(each, dict) and each.get("type") in ("SEMVER", "ECOSYSTEM"):
                spans += _spans(each.get("events"))
    if not spans and not versions:
        return None
    details = record.get("database_specific")
    details = details if isinstance(details, dict) else {}
    weight = str(details.get("severity") or "").lower().replace("medium", "moderate")
    return Flaw(_facts.said(known, 40), tuple(alias for alias in record.get("aliases") or [] if isinstance(alias, str)), weight if weight in WEIGHTS else "",
                known.startswith("MAL-") or "CWE-506" in (details.get("cwe_ids") or []), _facts.said(record.get("summary") or record.get("details")),
                tuple(dict.fromkeys(spans)), tuple(dict.fromkeys(versions)))


def of(library: _facts.Library, ecosystem: str, name: str) -> Found:
    """Every flaw on record for a name, whichever versions it is in. OSV also keeps the records of packages that are gone."""
    key = f"flaws {ecosystem} {name}"
    if saved := library.saved(key):
        return Found(tuple(Flaw(known, tuple(aliases), weight, malware, summary, tuple((a, b, c) for a, b, c in spans), tuple(versions))
                           for known, aliases, weight, malware, summary, spans, versions in saved["facts"]["flaws"]))
    flaws, token = [], ""
    for _ in range(PAGES):
        body: dict[str, Any] = {"package": {"name": name, "ecosystem": ECOSYSTEMS[ecosystem]}}
        answer = library.client.ask("osv", "/v1/query", [(ecosystem, name)], body=body | ({"page_token": token} if token else {}))
        if answer.data is None:
            return Found(why=answer.why or "OSV does not know the question")
        records = answer.data.get("vulns")
        flaws += [flaw for record in records if isinstance(record, dict) and (flaw := _flaw(ecosystem, name, record))] if isinstance(records, list) else []
        token = answer.data.get("next_page_token") or ""
        if not token:
            break
    library.save(key, {"flaws": flaws})
    return Found(tuple(flaws))


def within(library: _facts.Library, wanted: Iterable[Wanted]) -> dict[Wanted, Found]:
    """The flaws in each of these versions, the worst first. One question covers a thousand packages, so whole lockfiles are cheap."""
    rows, found = list(dict.fromkeys(wanted)), {}
    hit: dict[Wanted, list[str]] = {}
    for start in range(0, len(rows), MOST):
        part = rows[start:start + MOST]
        queries = [{"package": {"name": name, "ecosystem": ECOSYSTEMS[ecosystem]}, "version": version} for ecosystem, name, version in part]
        answer = library.client.ask("osv", "/v1/querybatch", [(ecosystem, name) for ecosystem, name, _ in part], body={"queries": queries})
        results = answer.data.get("results") if answer.data else None
        if not isinstance(results, list) or len(results) != len(part):
            found |= dict.fromkeys(part, Found(why=answer.why or "OSV's answer does not fit the question"))
            continue
        for row, result in zip(part, results, strict=True):
            found[row] = Found() if isinstance(result, dict) else Found(why="OSV's answer does not fit the question")
            records = result.get("vulns") if isinstance(result, dict) else None
            if records or isinstance(result, dict) and result.get("next_page_token"):  # Where more pages follow, the first may be empty.
                hit[row] = [record["id"] for record in records or () if isinstance(record, dict) and isinstance(record.get("id"), str)]
    names = list(dict.fromkeys((ecosystem, name) for ecosystem, name, _ in hit))
    known = dict(zip(names, library.client.each(lambda name: of(library, *name), names), strict=True))
    for row, ids in hit.items():
        if not ids and known[row[:2]].why:
            found[row] = known[row[:2]]
            continue
        listed = {flaw.id: flaw for flaw in known[row[:2]].flaws}
        # OSV has said that these hit, so one whose record did not come still counts, with nothing known about it but its name.
        flaws = [listed.get(known_as) or Flaw(_facts.said(known_as, 40), (), "", known_as.startswith("MAL-"), "", (), ()) for known_as in ids]
        flaws += [flaw for flaw in listed.values() if flaw.id not in ids and flaw.hits(row[0], row[2])]
        found[row] = Found(tuple(_once(flaws)))
    return found


def _once(flaws: Iterable[Flaw]) -> list[Flaw]:
    """The flaws without those that another database lists a second time, the worst first."""
    kept: list[Flaw] = []
    for flaw in sorted(flaws, key=lambda flaw: (not flaw.malware, WEIGHTS.index(flaw.weight), flaw.id)):
        names = {flaw.id, *flaw.aliases}
        if not any(names & {other.id, *other.aliases} for other in kept):
            kept.append(flaw)
    return kept


def in_version(found: Found, ecosystem: str, version: str) -> list[Flaw]:
    """Those of a name's flaws that a version has, the worst first."""
    return _once(flaw for flaw in found.flaws if flaw.hits(ecosystem, version))
