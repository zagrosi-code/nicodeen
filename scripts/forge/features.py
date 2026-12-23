"""Read a project's feature map and the areas of an adopted codebase. A journey declaration owns its check and evidence."""
from __future__ import annotations

import json
from pathlib import Path
import re
from subprocess import TimeoutExpired
import unicodedata

from . import output, policy, storage

MAP = ".nicodeen/features.json"
SHOWN = 5  # Requirements of an adopted area that --pretty shows in full.
BINDING = {"plan", "section", "journey"}
FIELDS = BINDING | {"name", "aliases", "entry", "area", "driver", "route", "controls", "prerequisites",
                    "readiness", "cleanup"}


def add_commands(sub, invoke_command):
    command = sub.add_parser("features", help="Find a project entry point and its current journey evidence.")
    actions = command.add_subparsers(dest="feature_action", required=True)
    for action, help_text in (("check", "Check the map's paths and journey references without running checks."),
                              ("lookup", "Find a name, alias or exact UI route without running the driver.")):
        parser = actions.add_parser(action, help=help_text)
        parser.set_defaults(func=invoke_command, handler=("features", "run"))
        parser.add_argument("--target-dir", default=".", help=f"Project root holding {MAP}.")
        if action == "lookup":
            parser.add_argument("query", help="Full feature name, alias or route, or an adopted area, way in or requirement.")


def _key(text: str) -> str:
    # Route punctuation and case can change the destination.
    text = text.strip()
    if text.startswith("/"):
        return text
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold()))


def _index(rows) -> dict[str, list[dict]]:
    from .team_state import is_plain_text

    if not isinstance(rows, list) or not rows:
        raise ValueError("Supply a nonempty array of features.")
    index = {}
    names = set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not {"name", "entry"} <= row.keys():
            raise ValueError(f"Feature {i} needs a name and entry.")
        if extra := row.keys() - FIELDS:
            raise ValueError(f"Feature {i} has unsupported fields: {', '.join(sorted(extra))}.")
        if BINDING.intersection(row) and not BINDING <= row.keys():
            raise ValueError(f"Feature {i} needs plan, section and journey together.")
        for field in row.keys() - {"aliases"}:
            if not is_plain_text(row[field], 1024):
                raise ValueError(f"Feature {i} needs plain text in {field}.")
        aliases = row.get("aliases", [])
        if not isinstance(aliases, list) or not all(is_plain_text(name, 256) for name in aliases):
            raise ValueError(f"Feature {i} needs a list of aliases.")
        keys = {_key(name) for name in [row["name"], *aliases]}
        if "" in keys or any(key.startswith("/") for key in keys):
            raise ValueError(f"Feature {i} needs names and aliases containing words. Use route for paths.")
        if (route := row.get("route")) is not None:
            if not re.fullmatch(r"/(?!/)[^\s\\]*", route):
                raise ValueError(f"Feature {i} needs a local route such as /orders.")
            keys.add(route)
        if _key(row["name"]) in names:
            raise ValueError(f"Feature {i} repeats a feature name.")
        names.add(_key(row["name"]))
        for key in keys:
            index.setdefault(key, []).append(row)
    return index


def _declaration(target: Path, row: dict) -> dict | None:
    from . import change_snapshot, journeys, markdown, observed
    from .verification import _check_managed_path

    def require(path):
        if not _check_managed_path(target, path, single_link=True):
            raise ValueError(f"Missing {path.relative_to(target)}. Repair its reference in {MAP}.")

    def resolve(field):
        try:
            return target / change_snapshot._path(row[field])
        except ValueError as exc:
            raise ValueError(f"Use a project-relative {field} path instead of {row[field]!r}.") from exc

    require(resolve("entry"))
    if "driver" in row:
        require(resolve("driver"))
    if "area" in row:
        require(spec := resolve("area") / "spec.md")
        if not observed.is_observed(storage.read_text(spec)):
            raise ValueError(f"{row['area']} is no adopted area. Repair its reference in {MAP}.")
    if "plan" not in row:
        return None
    planning = target if row["plan"] == "." else resolve("plan")
    section, name = row["section"], row["journey"]
    # The manifest loader reads every listed section, including siblings of this one.
    folder = planning / "sections"
    index = folder / "index.md"
    require(index)
    members, _ = markdown.parse_numbered_manifest(storage.read_text(index), "SECTION_MANIFEST",
                                                  policy.SECTION_RE, prefix="section-")
    for member in members:
        require(folder / f"{member}.md")
    cases = journeys.for_section(planning, section)
    if name not in cases:
        raise ValueError(f"Declare journey {name} in {section} or repair the map.")
    return cases[name]


def _load_map(target: Path) -> tuple[list[dict], dict[str, list[dict]]]:
    from . import team_git, verification

    path = target / MAP
    if not verification._check_managed_path(target, path, single_link=True):
        return [], {}
    raw = storage.read_no_follow(str(path), 256 * 1024)
    rows = json.loads(raw.decode("utf-8"), object_pairs_hook=team_git._object)
    return rows, _index(rows)


def _sources(row: dict) -> tuple[str, ...]:
    return tuple(row[field] for field in ("entry", "driver") if field in row)


def journey_sources(planning: Path, target: Path, rows: list[dict] | None = None
                    ) -> dict[tuple[str, str], set[str] | None] | None:
    """Union all bindings for this plan. None means an unreadable map or an unsafe or missing case input."""
    from . import change_snapshot, verification

    if not planning.is_relative_to(target):
        return {}
    if rows is None:
        try:
            rows, _ = _load_map(target)
        except (OSError, ValueError, RecursionError):
            return None
    sources = {}
    for row in rows:
        if "plan" not in row or target / row["plan"] != planning:
            continue
        key = row["section"], row["journey"]
        required = sources.setdefault(key, set())
        if required is None:
            continue
        try:
            for name in _sources(row):
                path = target / change_snapshot._path(name)
                if not verification._check_managed_path(target, path, single_link=True):
                    sources[key] = None
                    break
                required.add(name)
        except (OSError, ValueError):
            sources[key] = None
    return sources


def _keys(behavior) -> set[str]:
    """What finds a requirement: its ID, and each of its ways in with and without the method."""
    named = [behavior.id, *behavior.ways, *(way.partition(" ")[2] for way in behavior.ways if " /" in way)]
    return {key for name in named if (key := _key(name))}


def _join(target: Path, rows: list[dict], index: dict[str, list[dict]]) -> dict[str, tuple]:
    """Let the areas of an adopted codebase be found too, each by its name, requirements and ways in, where the map does
    not use these already. Returns the areas by folder."""
    from . import adopted

    known, areas = set(index), {}
    for folder in adopted.folders(target):
        product = adopted.read(target, str(folder))
        for split, area in product.areas.items():
            where, name = (folder / split).relative_to(target).as_posix(), split[3:].replace("-", " ")
            row = next((row for row in rows if row.get("area", where) == where and (_key(row["name"]) == _key(name) or "area" in row)), None)
            if row is None:
                rows.append(row := {"name": name, "entry": f"{where}/spec.md"})
            row["area"], areas[where] = where, (product, area)
            for key in {_key(name)}.union(*map(_keys, area.behaviors.values())) - known:
                index.setdefault(key, []).append(row)
    return areas


def _requirements(product, area, query: str) -> list[dict]:
    """The requirements that a query names, or all of the area."""
    from . import code_places, observed

    states = observed.states(area, observed.load(area.folder), code_places.Files(product.target), product.said)
    asked = [own for own, behavior in area.behaviors.items() if _key(query) in _keys(behavior)]
    return [{"id": own, "title": area.behaviors[own].title, "state": states[own][0].state, "why": states[own][0].why,
             "says": product.said.get(own), "code": area.behaviors[own].code, "proof": area.behaviors[own].proof} for own in asked or area.behaviors]


def _report(target: Path, query: str | None) -> dict:
    from . import journeys

    rows, index = _load_map(target)
    areas = _join(target, rows, index) if query is not None else {}
    if not rows:
        return {"status": "unconfigured", "error": f"No {MAP} in this project."}
    names = [row["name"] for row in rows]
    selected = rows
    if query is not None:
        matches = index.get(_key(query), [])
        if not matches:
            return {"status": "unknown", "choices": names, "error": "Use a listed name or an exact alias or route."}
        if len(matches) > 1:
            return {"status": "ambiguous", "choices": [row["name"] for row in matches],
                    "error": "Choose a more specific name."}
        selected = matches
    errors = []
    for row in selected:
        try:
            case = _declaration(target, row)
        except ValueError as exc:
            message = f"{row['name']}: {exc}"
            if query is not None:
                return {"status": "stale", "error": message}
            errors.append(message)
            continue
        if query is not None:
            match = {"status": "matched", "feature": row}
            if row.get("area") in areas:
                match["requirements"] = _requirements(*areas[row["area"]], query)
            if case:
                planning = target / row["plan"]
                # One check can serve several features. Every mapped entry and driver must be covered.
                coverage = journeys.source_coverage(planning, target, rows)
                match["journey"], = journeys.observed(planning, target, row["section"], {case["id"]: case},
                                                      coverage=coverage)
            return match
    return {"status": "stale" if errors else "valid", "features": names, "errors": errors,
            "ambiguous": {key: [row["name"] for row in group] for key, group in index.items() if len(group) > 1}}


def _text(report: dict) -> list[str]:
    lines = [f"Feature map {report['status']}"]
    if "feature" in report:
        row = report["feature"]
        lines += [f"{row['name']} · {row['entry']}"]
        for field in ("driver", "prerequisites", "route", "readiness", "controls", "cleanup"):
            if field in row:
                lines.append(f"{field.title()}: {row[field]}")
        if case := report.get("journey"):
            lines += [f"{row['plan']}/{row['section']} · {case['id']} ({case['status']})",
                      f"{case['actor']} · {case['starting_state']}", case["action"], f"Expected: {case['expected']}",
                      f"Observed: {case.get('observed', 'unknown')}"]
            if cause := case.get("cause"):
                lines.append(f"Failure cause: {cause}")
            lines.append(f"Declared argv: {json.dumps(case['argv'])}")
            if missing := case.get("uncovered_sources"):
                lines.append(f"Include {', '.join(missing)} in source control or section ownership and rerun the check.")
    for own in (asked := report.get("requirements", [])):
        lines.append(f"{own['id']} {own['title']} · {own['state']}")
        if len(asked) <= SHOWN:
            lines += [f"  {line}" for line in (own["says"], f"Code: {', '.join(own['code'])}", f"Proof: {', '.join(own['proof']) or 'none'}") if line]
    if "error" in report:
        lines.append(report["error"])
    lines.extend(report.get("errors", []))
    lines.extend(report.get("choices", report.get("features", [])))
    for key, names in report.get("ambiguous", {}).items():
        lines.append(f"{key} matches {', '.join(names)}")
    return output.printable_lines(lines)


def lookup(target: Path, query: str | None) -> dict:
    """Resolve one name, or validate the complete map when query is None. Never run a check."""
    try:
        report = _report(storage.existing_path(target), query)
    except (ValueError, RecursionError, TypeError) as exc:
        report = {"status": "invalid", "error": f"Check {MAP} and its journey declarations: {exc}"}
    except (OSError, RuntimeError, TimeoutExpired) as exc:
        report = {"status": "unavailable", "error": str(exc)}
    success = report["status"] in {"matched", "valid"}
    return {"success": success, **report}


def run(args):
    report = lookup(Path(args.target_dir), getattr(args, "query", None))
    return output.print_json(report, 0 if report["success"] else 1, text=_text)
