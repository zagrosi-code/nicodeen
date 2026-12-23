"""Compare what an adopted codebase's list says with the code: `adopt check` reads, `adopt record` binds an area to it.

The check fails for whatever makes the list untrue: a requirement whose code changed, a way in that no requirement names,
one that is gone, or a sentence that guesses. What is only unproven or in no area yet it says without failing."""

from __future__ import annotations

from collections import Counter
import difflib
from pathlib import Path
from typing import Any

from . import adopt_ways as _ways
from . import adopted as _adopted
from . import code_places as _places
from . import observed as _observed
from . import output as _output
from . import policy as _policy
from . import projects as _projects
from . import rule_sources as _rule_sources
from . import storage as _storage
from .adopt_ways import Way
from .adopted import Product
from .observed import Area, State

ORDER = ("failing", "stale", "pending", "partly-proven", "unproven", "verified")
SHOWN = 5
RULE_CHARS = 700


def _named(area: Area, name: str, ways: list[Way]) -> list[Way]:
    """The ways in that a name in a spec stands for."""
    exact = [way for way in ways if name in (way.name, way.label)]
    return exact or [way for way in ways if name in area.left_out and _ways.owns(name, way)]


def _owner(way: Way, boundaries: dict[str, list[str]]) -> str | None:
    """The area whose boundary covers a way in most closely."""
    covering = [(len(token), name) for name, tokens in boundaries.items() for token in tokens if _ways.owns(token, way)]
    return max(covering)[1] if covering else None


def _told(way: Way) -> str:
    return f"{way.name} ({way.behind or f'{way.file}:{way.line}'})"


def _coverage(product: Product, ways: list[Way]) -> tuple[dict[str, list[str]], dict[str, int], list[Way]]:
    """For each area what its list misses or names in vain; how many ways in wait in the others; and those in none."""
    findings: dict[str, list[str]] = {name: [] for name in product.areas}
    listed: set[Way] = set()
    lost: list[tuple[str, str, str]] = []
    for name, area in product.areas.items():
        for behavior in area.behaviors.values():
            files = {_split(cited) for cited in behavior.code}
            for one in behavior.ways:
                found = _named(area, one, ways)
                listed.update(found)
                if not found:
                    lost.append((name, behavior.id, one))
                elif len(found) > 1:
                    findings[name].append(f"{behavior.id} names {one}, which {len(found)} files have: {', '.join(way.name for way in found[:SHOWN])}.")
                elif found[0].behind and not files.intersection((found[0].file, found[0].behind.partition(":")[0])):
                    findings[name].append(f"{behavior.id} names {one}, which {found[0].behind} answers, but cites no code there.")
        for one in area.left_out:
            found = _named(area, one, ways)
            listed.update(found)
            if not found:
                lost.append((name, "Left out", one))
    boundaries = {name: area.boundary for name, area in product.areas.items()} | product.waiting
    new: dict[str | None, list[Way]] = {}
    for way in ways:
        if way not in listed:
            new.setdefault(_owner(way, boundaries), []).append(way)
    for name in product.areas:
        findings[name] += [f"New way in: {_told(way)}. Name it in a requirement, or under Left out with a reason." for way in new.get(name, [])]
    names = [way.label for some in new.values() for way in some]
    for name, own, one in lost:
        close = difflib.get_close_matches(one, names, 1, 0.6)
        findings[name].append(f"Gone: {own} names {one}, which is not there now." + (f" {close[0]} is new: has it a new name?" if close else ""))
    return findings, {name: len(new.get(name, [])) for name in product.waiting}, new.get(None, [])


def _split(cited: str) -> str:
    try:
        return _places.split(cited)[0]
    except ValueError:
        return ""


def _follow(state: State, saved: dict[str, Any] | None) -> str:
    """The command that shows what changed in a stale requirement's code."""
    commit = (saved or {}).get("commit")
    return f" See it with git diff {commit[:9]} -- {' '.join(state.changed)}." if commit and state.changed and not state.rerun else ""


def _area(product: Product, name: str, files: _places.Files, names: set[str], coverage: list[str]) -> dict[str, Any]:
    area = product.areas[name]
    findings, notes, rows = [*area.findings], [], {}
    try:
        saved = _observed.load(area.folder)
    except ValueError as error:
        return {"area": name, "requirements": {}, "findings": [str(error)], "notes": []}
    for own, (state, moved) in _observed.states(area, saved, files, product.said).items():
        behavior, held = area.behaviors[own], saved["requirements"].get(own)
        rows[own] = {"title": behavior.title, "state": state.state, "why": state.why}
        if problem := _observed.wording(own, product.said.get(own)):
            findings.append(problem)
        if state.state == "pending":
            findings += _unclear(files, own, [*behavior.code, *behavior.proof])
        elif state.state == "stale":
            lost = [there for cited in behavior.code if held and cited in held["code"] and _places.compare(files, cited, held["code"][cited]).state == "gone"
                    and (there := _places.elsewhere(files, sorted(names), cited, held["code"][cited]))]
            findings.append(f"{own} may no longer be true: {'; '.join(state.why)}.{f' The same code stands at {lost[0]} now.' if lost else ''}{_follow(state, held)}")
        elif state.state == "failing":
            findings.append(f"{own} fails its own tests: {state.why[0]}")
        findings += [f"{own} cites {file}, which Git ignores or spells differently." for file in sorted(set(map(_split, [*behavior.code, *behavior.proof]))) if file not in names and (product.target / file).is_file()]
        notes += [f"{own}: {one}; correct the spec." for one in moved]
    for odd in area.odd:
        findings += _unclear(files, odd.id, odd.code)
        if odd.ruling == "open":
            notes.append(f"{odd.id} waits for the user: {odd.what} Keep, fix or drop?")
        elif odd.requirement and odd.requirement not in (area.behaviors if odd.ruling == "keep" else product.said):
            findings.append(f"{odd.id} became {odd.requirement}, which {'has no entry here' if odd.ruling == 'keep' else 'the brief does not state'}.")
    return {"area": name, "requirements": rows, "findings": findings + coverage, "notes": notes}


def _unclear(files: _places.Files, own: str, cited: list[str]) -> list[str]:
    found = []
    for one in cited:
        try:
            _places.find(files, one)
        except ValueError as error:
            found.append(f"{own}: {error}")
    return found


def check(target: Path, given: str | None = None, only: str | None = None) -> dict[str, Any]:
    """What the list says that the code does not, and the reverse."""
    product = _adopted.read(target, given)
    if only is not None:
        _adopted.area(product, only, [])
    project, ways, gaps = _ways.find(target)
    coverage, waiting, nowhere = _coverage(product, ways)
    files, names = _places.Files(target), set(project.sources.names)
    areas = [_area(product, name, files, names, coverage[name]) for name in product.areas if only in (None, name)]
    owners = Counter(own for area in product.areas.values() for own in area.behaviors)
    findings = [f"{own} has an entry in {count} areas." for own, count in owners.items() if count > 1]
    if only is None:
        findings += [f"{own} stands in the brief, but no area and no planned unit has it." for own in product.said if own not in owners and own not in product.planned]
    clean = not findings and not any(area["findings"] for area in areas)
    return {"success": clean, "status": "clean" if clean else "findings", "folder": str(product.folder), "areas": areas, "findings": findings, "waiting": waiting,
            "in_no_area": {"ways": len(nowhere), "examples": [way.name for way in nowhere[:SHOWN]]}, "gaps": gaps, "next_action": _next(areas, waiting, nowhere, clean)}


def _next(areas: list[dict[str, Any]], waiting: dict[str, int], nowhere: list[Way], clean: bool) -> str:
    states = Counter(row["state"] for area in areas for row in area["requirements"].values())
    if not clean:
        return "Put the findings right in the spec or the brief. Record a requirement again only once you have read what changed and its sentence still holds."
    if states["unproven"] + states["partly-proven"]:
        return "Write or name tests for what is unproven, the riskiest first, then run adopt prove."
    if waiting:
        return f"Take over the next area: {next(iter(waiting))}."
    return "Give the ways in that are in no area one with adopt area." if nowhere else "Every way in is listed and every listed behavior is proven."


def _rule(product: Product, name: str, area: Area, saved: dict[str, Any]) -> Path | None:
    """The rule by which later plans, builds and reviews meet this area: keep what it does, or ask."""
    path = product.target / _rule_sources.OWN_RULE_FOLDER / f"observed-{name}.md"
    held = {own: area.behaviors[own] for own in saved["requirements"] if own in area.behaviors}
    paths = sorted({_places.split(cited)[0] for behavior in held.values() for cited in behavior.code})
    if not paths:
        path.unlink(missing_ok=True)
        return None
    told, left = "", len(held)
    for own, behavior in held.items():
        if len(told) + len(behavior.title) > RULE_CHARS:
            break
        told, left = f"{told}; {own} {behavior.title}" if told else f"{own} {behavior.title}", left - 1
    source = (_projects.requirement_source(product.folder) or product.folder / "requirements.md").relative_to(product.target).as_posix()
    quoted = "\n".join("      - '" + one.replace("'", "''") + "'" for one in paths)
    text = (f"---\nmetadata:\n  scope:\n    paths:\n{quoted}\n  actual:\n    status: active\n---\n# What {name} does today\n\nWritten by `adopt record`; do not edit.\n\n### Rules\n\n"
            f"- **OBSERVED-{name}** MUST: Keep what these files do today, as `{source}` words it: {told}{f'; and {left} more' if left else ''}. "
            f"Change one only when the user says so: reword it there, then run `adopt record` and `adopt prove` for it.\n")
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        _storage.write_bytes(path, text.encode(), new_mode=0o644)
    return path


def protect(product: Product, area: Area, saved: dict[str, Any]) -> Path | None:
    """What follows from a recorded area: its row in the manifest names its requirements, and a rule guards their code."""
    _adopted.set_cell(product.folder, product.target, area.folder.name, "requirements", ", ".join(area.behaviors) or "none yet")
    return _rule(product, area.folder.name, area, saved)


def record(target: Path, given: str | None, name: str | None, again: list[str]) -> dict[str, Any]:
    """Bind the requirements of an area to the code they cite: new ones, and stale ones that are named."""
    product = _adopted.read(target, given)
    area = _adopted.area(product, name, again)
    name, commit, bound = area.folder.name, _adopted.commit(target), []
    with _adopted.locked(target, name):
        saved, files = _observed.load(area.folder), _places.Files(target)
        for own, (state, _) in _observed.states(area, saved, files, product.said).items():
            behavior = area.behaviors[own]
            if state.state != "pending" and own not in again or _observed.wording(own, product.said.get(own)) or not behavior.code:
                continue
            try:
                saved["requirements"][own] = _observed.bound(files, behavior, product.said[own], commit, saved["requirements"].get(own))
            except ValueError:
                continue  # The check says why.
            bound.append(own)
        saved["requirements"] = {own: held for own, held in saved["requirements"].items() if own in area.behaviors}
        _observed.save(area.folder, target, saved)
    rule = protect(product, area, saved)
    return {**check(target, given, name), "recorded": bound, "rule": rule.relative_to(target).as_posix() if rule else None}


def text(payload: dict[str, Any]) -> list[str]:
    """Readable `adopt check` and `adopt record` output."""
    lines = [f"{_policy.PRODUCT} ADOPT", f"Status: {_output.plain_status(payload['success'])}"]
    if "error" in payload:
        return _output.printable_lines([*lines, payload["error"]])
    if "recorded" in payload:
        lines.append(f"Recorded: {', '.join(payload['recorded']) or 'nothing new'}")
    for area in payload["areas"]:
        counts = Counter(row["state"] for row in area["requirements"].values())
        lines.append(f"{area['area']}: {_output.plural(sum(counts.values()), 'requirement')}" + (": " + ", ".join(f"{counts[one]} {one}" for one in ORDER if counts[one]) if counts else ""))
        for own, row in area["requirements"].items():
            if row["state"] in ("partly-proven", "unproven"):
                lines.append(f"  {own} {row['title']}: {row['state']}. {'; '.join(row['why'][:3])}" + (f"; and {len(row['why']) - 3} more" if len(row["why"]) > 3 else ""))
        lines += [f"  ! {finding}" for finding in area["findings"]]
        lines += [f"  · {note}" for note in area["notes"]]
    lines += [f"! {finding}" for finding in payload["findings"]]
    lines += [f"{name}: not taken over yet, {_output.plural(count, 'way')} in" for name, count in payload["waiting"].items()]
    if payload["in_no_area"]["ways"]:
        lines.append(f"In no area: {_output.plural(payload['in_no_area']['ways'], 'way')} in, such as {', '.join(payload['in_no_area']['examples'])}")
    lines += [f"Not read: {gap}" for gap in payload["gaps"]]
    return _output.printable_lines([*lines, f"Next: {payload['next_action']}"])


def run(args: Any) -> int:
    try:
        target = _storage.existing_path(Path(args.target_dir))
        payload = record(target, args.planning_dir, args.area, args.req) if args.adopt_action == "record" else check(target, args.planning_dir, args.area)
    except ValueError as error:
        payload = {"success": False, "status": "invalid", "error": str(error)}
    return _output.print_json(payload, 0 if payload["success"] else 1, text=text)
