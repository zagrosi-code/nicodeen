"""Compare what an adopted codebase's list says with the code: `adopt check` reads, `adopt record` binds an area to it.

The check fails for whatever makes the list untrue: a requirement whose code changed, a way in that no requirement names,
one that is gone, or a sentence that guesses. What is only unproven or in no area yet it says without failing."""

from __future__ import annotations

from collections import Counter
import difflib
from pathlib import Path
from typing import Any

from ..core import output as _output
from ..core import policy as _policy
from ..core import storage as _storage
from ..core import wording as _wording
from ..project import projects as _projects
from ..project import rule_sources as _rule_sources
from . import adopt_structure as _structure
from . import adopt_ways as _ways
from . import adopted as _adopted
from . import code_places as _places
from . import observed as _observed
from .adopted import Product
from .observed import Area, State
from .way import Way, owns

ORDER = ("failing", "stale", "pending", "partly-proven", "unproven", "verified")
SHOWN, LISTED = 5, 12
RULE_CHARS = 700


def _named(area: Area, name: str, ways: list[Way]) -> list[Way]:
    """The ways in that a name in a spec stands for."""
    exact = [way for way in ways if name in (way.name, way.label)]
    return exact or [way for way in ways if name in area.left_out and owns(name, way)]


def _told(way: Way) -> str:
    return f"{way.name} ({way.behind or f'{way.file}:{way.line}'})"


def _coverage(product: Product, ways: list[Way]) -> tuple[dict[str, list[str]], dict[str, int], list[Way]]:
    """For each area what its list misses or names in vain; how many ways in wait in the others; and those in none."""
    findings: dict[str, list[str]] = {name: [] for name in product.areas}
    known = {name: _known(area) for name, area in product.areas.items()}
    listed: set[Way] = set()
    lost: list[tuple[str, str, str]] = []
    for name, area in product.areas.items():
        for behavior in area.behaviors.values():
            for one in behavior.ways:
                found = _named(area, one, ways)
                listed.update(found)
                if not found and behavior.ways[one]:
                    if not (product.target / behavior.ways[one]).is_file():
                        findings[name].append(f"{behavior.id} names {one} in {behavior.ways[one]}, which is not there.")
                elif not found:
                    lost.append((name, behavior.id, one))
                elif len(found) > 1:
                    findings[name].append(f"{behavior.id} names {one}, which {len(found)} files have: {', '.join(way.name for way in found[:SHOWN])}.")
        for one in area.left_out:
            found = _named(area, one, ways)
            listed.update(found)
            if not found:
                lost.append((name, "Left out", one))
    boundaries = product.boundaries
    addresses = {label.partition(" ")[2]: name for name, labels in known.items() for label in labels if " /" in label}
    new: dict[str | None, list[Way]] = {}
    for way in ways:
        if way not in listed:
            own = _adopted.owner(way, boundaries)
            beside = addresses.get(way.own)
            new.setdefault(beside if own is None and beside and way.label not in known[beside] else own, []).append(way)
    for name in product.areas:
        open_ = [way for way in new.get(name, []) if way.label in known[name]]
        findings[name] += [f"New way in: {_told(way)}. Name it in a requirement, or under Left out with a reason." for way in new.get(name, []) if way not in open_]
        if open_:
            findings[name].append(f"{_wording.plural(len(open_), 'way')} in with no requirement yet: {', '.join(way.label for way in open_[:LISTED])}{f' and {len(open_) - LISTED} more' if len(open_) > LISTED else ''}. "
                                  "Name each in one, or under Left out with a reason.")
    for name, own, one in lost:
        if one in known[name]:
            close = difflib.get_close_matches(one, [way.label for some in new.values() for way in some], 1, 0.6)
            findings[name].append(f"Gone: {own} names {one}, which is not there now." + (f" {close[0]} is new: has it a new name?" if close else ""))
        else:
            close = difflib.get_close_matches(one, [way.label for way in ways], 1, 0.6)
            findings[name].append(f"{own} names {one}, which adopt survey does not list." + (f" It has {close[0]}." if close else "")
                                  + ("" if own == "Left out" else " If it is a way in all the same, add its file, as in `z` (`templates/bash.txt`)."))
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
    findings, notes, rows, unbound = [*area.findings], [], {}, {}
    try:
        saved = _observed.load(area.folder)
    except ValueError as error:
        return {"area": name, "requirements": {}, "mistakes": {}, "findings": [str(error)], "notes": []}
    for own, (state, moved) in _observed.states(area, saved, files, product.said).items():
        behavior, held = area.behaviors[own], saved["requirements"].get(own)
        rows[own] = {"title": behavior.title, "state": state.state, "why": state.why, "rerun": state.rerun}
        unclear = _unclear(files, own, [*(behavior.code if state.state == "pending" else ()), *behavior.proof])
        findings += (wrong := [*filter(None, [_observed.wording(own, product.said.get(own), product.brief)]), *unclear])
        if state.state == "pending" and not wrong and behavior.code:
            unbound.setdefault(state.why[0], []).append(own)
        elif state.state == "stale" and state.rerun and not unclear:
            findings.append(f"{own} has to be proven again: {'; '.join(state.why)}. Run adopt prove.")
        elif state.state == "stale" and not state.rerun:
            lost = [there for cited in behavior.code if held and cited in held["code"] and _places.compare(files, cited, held["code"][cited]).state == "gone"
                    and (there := _places.elsewhere(files, sorted(names), cited, held["code"][cited]))]
            findings.append(f"{own} may no longer be true: {'; '.join(state.why)}.{f' The same code stands at {lost[0]} now.' if lost else ''}{_follow(state, held)}")
        elif state.state == "failing":
            findings.append(f"{own} fails its own tests: {state.why[0]}")
        findings += [f"{own} cites {file}, which Git ignores or spells differently." for file in sorted(set(map(_split, [*behavior.code, *behavior.proof]))) if file not in names and (product.target / file).is_file()]
        notes += [f"{own}: {one}; correct the spec." for one in moved]
        if behavior.gaps:
            notes.append(f"{own} accepts {_wording.plural(len(behavior.gaps), 'gap')} in its tests: {'; '.join(dict.fromkeys(behavior.gaps.values()))}")
    wrong, told = _odd(product, area, saved, files, unbound)
    findings, notes = findings + wrong, notes + told
    findings += [f"{', '.join(owns)}: {why}. Run adopt record --area {name}." for why, owns in unbound.items()]
    if not unbound and product.listed[name] != area.behaviors.keys():
        findings.append(f"The row of {name} in {_adopted.MANIFEST} names other requirements than its spec: adopt record --area {name} puts that right.")
    met = [held["proof"] for own, row in rows.items() if row["state"] in ("verified", "partly-proven") and (held := saved["requirements"][own])]
    return {"area": name, "requirements": rows, "mistakes": {field: sum(proof[field] for proof in met) for field in ("noticed", "tried", "possible")}, "findings": findings + coverage, "notes": notes}


def _odd(product: Product, area: Area, saved: dict[str, Any], files: _places.Files, unbound: dict[str, list[str]]) -> tuple[list[str], list[str]]:
    """What is wrong with the rows of odd behavior, and what to tell of them. Those to record join `unbound`."""
    findings, notes, waiting = [], [], _observed.odd_states(area, saved, files)
    for odd in area.odd:
        if odd.id not in waiting:
            if odd.requirement and odd.requirement not in (area.behaviors if odd.ruling == "keep" else product.said):
                findings.append(f"{odd.id} became {odd.requirement}, which has no {'entry here' if odd.ruling == 'keep' else f'sentence in {product.brief}'}.")
            continue
        state, moved = waiting[odd.id]
        if state and state.state == "pending":
            findings += (unclear := _unclear(files, odd.id, odd.code))
            if odd.code and not unclear:
                unbound.setdefault(state.why[0], []).append(odd.id)
        elif state:
            notes.append(f"{odd.id} may no longer happen: {'; '.join(state.why)}. If it still does, run adopt record --req {odd.id}. If not, take its row out.")
        notes += [f"{odd.id}: {one}; correct the spec." for one in moved]
        notes.append(f"{odd.id} waits for the user: {odd.what} Keep, fix or drop?")
    return findings, notes


def _unclear(files: _places.Files, own: str, cited: list[str]) -> list[str]:
    found = []
    for one in cited:
        try:
            _places.find(files, one)
        except ValueError as error:
            found.append(f"{own}: {error}")
    return found


def _known(area: Area) -> list[str]:
    """The ways in that an area had when its list was begun."""
    try:
        return _observed.load(area.folder)["ways"]
    except ValueError:
        return []  # The area's own findings say why.


def _listed(area: Area, ways: list[Way]) -> set[str]:
    """What an area's list calls the ways in that are there."""
    named = {one for behavior in area.behaviors.values() for one in behavior.ways} | area.left_out.keys()
    return {one for one in named if _named(area, one, ways)}


def check(target: Path, given: str | None = None, only: str | None = None) -> dict[str, Any]:
    """What the list says that the code does not, and the reverse."""
    if not given and only is None and not _adopted.folders(target):
        return {"success": True, "status": "not-started", "next_action": f"Nothing of this codebase is taken over yet: {_adopted.BEGIN}"}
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
        findings += [f"{own} stands in {product.brief}, but no area and no planned unit has it." for own in product.said if own not in owners and own not in product.planned]
        broken, unread = _structure.broken(target, project)
        findings, gaps = findings + broken, gaps + unread
    clean = not findings and not any(area["findings"] for area in areas)
    return {"success": clean, "status": "clean" if clean else "findings", "folder": str(product.folder), "areas": areas, "findings": findings, "waiting": waiting,
            "in_no_area": {"ways": len(nowhere), "examples": [way.name for way in nowhere[:SHOWN]]}, "gaps": gaps, "next_action": _next(areas, waiting, nowhere, clean, product.brief)}


def _next(areas: list[dict[str, Any]], waiting: dict[str, int], nowhere: list[Way], clean: bool, brief: str) -> str:
    states = Counter(row["state"] for area in areas for row in area["requirements"].values())
    if not clean:
        changed = " Record what changed again only once you have read it and its sentence still holds." if states["stale"] else ""
        return f"Put right what each line with ! names, in the area's spec.md or in {brief}.{changed}"
    if untried := next((area["area"] for area in areas if any(row["rerun"] for row in area["requirements"].values())), None):
        return f"Show that its tests notice a break: adopt prove --area {untried} -- TEST COMMAND."
    if states["unproven"]:
        return "Write or name tests for what is unproven, the riskiest first, then run adopt prove."
    if states["partly-proven"]:
        return "Write a test for each line above that a sentence is about, then run adopt prove with --req and its ID."
    if waiting:
        return f"Take over the next area with adopt area {next(iter(waiting))}."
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
    return _adopted.write_rule(
        product.target, path.stem, paths, f"What {name} does today", "Written by `adopt record`; do not edit.",
        f"- **OBSERVED-{name}** MUST: Keep what these files do today, as `{source}` words it: {told}{f'; and {left} more' if left else ''}. "
        "Change one only when the user says so: reword it there, then run `adopt record` and `adopt prove` for it.")


def protect(product: Product, area: Area, saved: dict[str, Any]) -> Path | None:
    """What follows from a recorded area: its row in the manifest names its requirements, and a rule guards their code."""
    _adopted.set_cell(product.folder, product.target, area.folder.name, "requirements", ", ".join(area.behaviors) or "none yet")
    return _rule(product, area.folder.name, area, saved)


def record(target: Path, given: str | None, name: str | None, again: list[str]) -> dict[str, Any]:
    """Bind the requirements and the odd rows of an area to the code they cite: new ones, and those that are named."""
    product = _adopted.read(target, given)
    area = _adopted.area(product, name, again, odd=True)
    name, kept, bound, listed = area.folder.name, _adopted.kept(target), [], _listed(area, _ways.find(target)[1])
    with _adopted.locked(target, name):
        saved, files = _observed.load(area.folder), _places.Files(target)
        saved["ways"] = sorted(listed.union(saved["ways"]))
        for own, (state, _) in _observed.states(area, saved, files, product.said).items():
            behavior = area.behaviors[own]
            if state.state != "pending" and own not in again or _observed.wording(own, product.said.get(own), product.brief) or not behavior.code:
                continue
            try:
                saved["requirements"][own] = _observed.bound(files, behavior, product.said[own], kept.of(behavior.code), saved["requirements"].get(own))
            except ValueError:
                continue  # The check says why.
            bound.append(own)
        saved["requirements"] = {own: held for own, held in saved["requirements"].items() if own in area.behaviors}
        waiting, code = _observed.odd_states(area, saved, files), {odd.id: odd.code for odd in area.odd}
        odd = {own: held for own, held in saved.pop("odd", {}).items() if own in waiting}
        for own, (state, _) in waiting.items():
            if (own in again or state and state.state == "pending") and code[own] and not _unclear(files, own, code[own]):
                odd[own] = {"code": _observed.placed(files, code[own]), "commit": kept.of(code[own])}
                bound.append(own)
        _observed.save(area.folder, target, {**saved, **({"odd": odd} if odd else {})})
    rule = protect(product, area, saved)
    return {**check(target, given, name), "recorded": bound, "not_recorded": [own for own in (*area.behaviors, *waiting) if own not in {**saved["requirements"], **odd} or own in again and own not in bound],
            "rule": rule.relative_to(target).as_posix() if rule else None}


def text(payload: dict[str, Any]) -> list[str]:
    """Readable `adopt check` and `adopt record` output."""
    if payload["status"] == "not-started":
        return _wording.printable_lines([f"{_policy.PRODUCT} ADOPT", f"Next: {payload['next_action']}"])
    lines = [f"{_policy.PRODUCT} ADOPT", f"Status: {_wording.plain_status(payload['success'])}"]
    if "error" in payload:
        return _wording.printable_lines([*lines, payload["error"]])
    if "recorded" in payload:
        lines.append(f"Recorded: {', '.join(payload['recorded']) or 'nothing new'}")
        if payload["not_recorded"]:
            lines.append(f"Not recorded, for what the lines below say: {', '.join(payload['not_recorded'])}")
    for area in payload["areas"]:
        counts, met = Counter(row["state"] for row in area["requirements"].values()), area["mistakes"]
        lines.append(f"{area['area']}: {_wording.plural(sum(counts.values()), 'requirement')}" + (": " + ", ".join(f"{counts[one]} {one}" for one in ORDER if counts[one]) if counts else "")
                     + (f". Their tests noticed {met['noticed']} of {_wording.plural(met['tried'], 'mistake')} ({met['possible']} possible)" if met.get("tried") else ""))
        alike: dict[tuple[str, ...], list[str]] = {}
        for own, row in area["requirements"].items():
            if row["state"] in ("partly-proven", "unproven"):
                alike.setdefault((row["state"], *row["why"]), []).append(own)
        for (state, *why), ids in alike.items():
            if len(ids) > 1:
                lines.append(f"  {len(ids)} {state}, each because {'; '.join(why)}: {', '.join(ids)}")
            else:
                lines.append(f"  {ids[0]} {area['requirements'][ids[0]]['title']}: {state}. {'; '.join(why[:3])}" + (f"; and {len(why) - 3} more" if len(why) > 3 else ""))
        lines += [f"  ! {finding}" for finding in area["findings"]]
        lines += [f"  · {note}" for note in area["notes"]]
    lines += [f"! {finding}" for finding in payload["findings"]]
    lines += [f"{name}: not taken over yet, {_wording.plural(count, 'way')} in" for name, count in payload["waiting"].items()]
    if payload["in_no_area"]["ways"]:
        lines.append(f"In no area: {_wording.plural(payload['in_no_area']['ways'], 'way')} in, such as {', '.join(payload['in_no_area']['examples'])}")
    lines += [f"Not read: {gap}" for gap in payload["gaps"]]
    return _wording.printable_lines([*lines, f"Next: {payload['next_action']}"])


def run(args: Any) -> int:
    try:
        target = _storage.existing_path(Path(args.target_dir))
        payload = record(target, args.planning_dir, args.area, args.req) if args.adopt_action == "record" else check(target, args.planning_dir, args.area)
    except ValueError as error:
        payload = {"success": False, "status": "invalid", "error": str(error)}
    return _output.print_json(payload, 0 if payload["success"] else 1, text=text)
