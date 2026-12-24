"""Read accepted examples and forecast the cost and reach of a proposed edit."""
import ast
from collections import Counter
from pathlib import PurePosixPath
import re

from ..changes import change_snapshot, impact, leftovers
from ..core import markdown
from ..project import features, workflow_history
from ..review import review_diff
from ..team import team
from ..team.team_state import TeamError

DEPLOY = {
    r"(^|/)(migrations?|schema)(/|\.)|\.sql$": "Check data migration order, rollback and compatibility with the previous application.",
    r"(^|/)(deploy|infra|\.github/workflows)/|Dockerfile|\.tf$": "Check deployment targets, rollout and rollback.",
    r"(^|/)(auth|permissions|billing|payments)(/|\.)": "Check privilege or money boundaries and existing callers.",
    r"(^|/)(?:package(?:-lock)?\.json|npm-shrinkwrap\.json|pyproject\.toml|requirements[\w.-]*\.(?:in|txt)|"
    r"CMakeLists\.txt|pnpm-lock\.yaml|[^/]+\.lock)$": "Check dependency constraints, build and installation.",
}


def _symbols(name, text, *, reexports=False):
    if name.endswith(".py"):
        if reexports:
            return [symbol for symbol in review_diff._definitions(text) if not symbol.startswith("_")]
        return [node.name for node in ast.parse(text).body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.name.startswith("_")]
    symbols = review_diff.EXPORT.findall(text)
    return sorted(set(symbols).union(impact.exported_aliases(text))) if reexports else symbols


def _patterns(index, sources, paths, gaps):
    """Rank local precedents by direct use, keeping the import graph out of the response."""
    conventions, layers, examples = Counter(), Counter(), []
    folders = {PurePosixPath(path).parent for path in paths}
    for path, text in sources.items():
        if markdown.is_test_path(path) or PurePosixPath(path).parent not in folders:
            continue
        try:
            symbols = _symbols(path, text)
        except SyntaxError:
            gaps.append(f"Could not parse accepted example {path}.")
            continue
        for symbol in symbols:
            if "_" in symbol:
                conventions["snake_case"] += 1
            elif not symbol.islower():
                conventions["PascalCase" if symbol[0].isupper() else "camelCase"] += 1
        incoming = {link.path for link, _ in index.incoming.get(path, ())}
        layers.update(str(PurePosixPath(caller).parent) for caller in incoming)
        if symbols:
            examples.append({"path": path, "symbols": symbols[:8], "imported_by": len(incoming)})
    return {"conventions": dict(conventions.most_common()), "caller_folders": dict(layers.most_common(6)),
            "examples": sorted(examples, key=lambda item: (-item["imported_by"], item["path"]))[:8]}


def _forecast(index, sources, paths, gaps):
    callers = {}
    wildcard = False
    for path in paths:
        if path not in sources:
            if PurePosixPath(path).suffix not in change_snapshot.SOURCE_SUFFIXES:
                gaps.append(f"Static import analysis does not cover {path}.")
            continue
        if re.search(r"(?m)^\s*(?:export\s+(?:type\s+)?|from\s+[\w.]+\s+import\s+)\*", sources[path]):
            wildcard = True
            gaps.append(f"Inspect wildcard exports of {path}. Static tracing may miss consumers.")
        try:
            symbols = _symbols(path, sources[path], reexports=True)
        except SyntaxError:
            gaps.append(f"Check callers of {path} manually. Could not parse source.")
            continue
        for symbol in symbols:
            result = index.analyze(path, symbol)
            gaps.extend(result["gaps"])
            for caller in result["callers"]:
                callers[caller["path"], caller["line"], caller["symbol"]] = caller
    return list(callers.values()), wildcard


def _route(files, callers, history, risks, high_risk, wildcard):
    if high_risk or risks:
        return "deep", "Explicit risk or deployment boundary."
    if (wildcard or len(files) > 4 or len(callers) > 5 or any(row["confidence"] == "uncertain" for row in callers)
            or history["outcomes"].count("rework") > len(history["outcomes"]) / 4):
        return "standard", "Broad or uncertain reach, or frequent rework on these files."
    if len(files) == 1 and not callers and files[0].endswith((".md", ".txt")):
        return "direct", "One bounded prose edit without known callers."
    return "lean", "Limited reach and no known escalation."


def brief(root, args):
    paths = workflow_history.paths(args)
    start = leftovers.start_of(root, args.base)
    accepted = (change_snapshot.read(root, start.commit, sources_only=True) if start.tip
                else change_snapshot.Snapshot("unavailable"))
    current = change_snapshot.read(root)
    history = workflow_history.history(root, paths, current)
    gaps = history.pop("gaps")
    if start.note:
        gaps.append(start.note)
    try:
        if team.configured(root):
            with team.workspace(root) as context:
                board = team.roster(team._observe(context, offline=True))
            gaps.append("Check current reservations with team status. The brief only reads the local board cache.")
        else:
            board = team.roster(None)
    except (OSError, TeamError):
        board = {"status": "unavailable", "sessions": []}
        gaps.append("Check team reservations before editing.")
    trusted, working = accepted.sources(), current.sources()
    index = impact.Index(working, board["sessions"])
    examples = _patterns(index if working == trusted else impact.Index(trusted, []), trusted, paths, gaps)
    callers, wildcard = _forecast(index, working, paths, gaps)
    affected = set(paths) | {row["path"] for row in callers}
    deployment = [note for pattern, note in DEPLOY.items() if any(re.search(pattern, name, re.I) for name in affected)]
    route, reason = _route(paths, callers, history, deployment, args.high_risk, wildcard)
    try:
        rows, _ = features._load_map(root)
    except (OSError, ValueError):
        rows = []
        gaps.append("Check the feature map before editing.")
    tests = sorted(name for name in affected if markdown.is_test_path(name))
    workloads = sorted(name for name in current.files if re.search(r"(^|/)(benchmarks?|perf|workloads?)[/_.-]", name, re.I)
                       and any(PurePosixPath(target).stem.lower() in name.lower() for target in affected))
    return {"route": route, "reason": reason, "base": start.commit if start.tip else None,
            "board": board["status"], "board_observed_at": board.get("observed_at"),
            "reservations": [{key: row.get(key) for key in ("name", "paths", "stale")} for row in board["sessions"]],
            "features": [row["name"] for row in rows if affected.intersection(features._sources(row))],
            "deployment": deployment, "tests": tests, "workloads": workloads, "callers": callers,
            "risks": [f"Retest {path} against the changed interface." for path in sorted(affected - set(paths))],
            "gaps": sorted(set(gaps + current.gaps + accepted.gaps)), **examples, **history}
