"""Plan-free review of local edits or a pinned pull request. Never publish a review."""
from __future__ import annotations

import ast
import difflib
import re
from pathlib import Path

from ..changes import change_snapshot, impact
from ..changes.provenance import git, repo_root
from ..core import output
from ..core.models import TeamError
from ..core.throwaway import ThrowawayFolder
from ..team import team
from ..testing import project_copy

EXPORT = re.compile(r"^\s*export\s+(?:default\s+)?(?:declare\s+)?(?:abstract\s+|async\s+)?"
                    r"(?:class|interface|function(?:\s*\*)?|type|const(?:\s+enum)?|let|var|enum|namespace)\s+([\w$]+)", re.MULTILINE)


def _impact_lines(result):
    lines = [f"{result['path']} · {result['symbol']}"]
    for caller in result["callers"]:
        peers = ", ".join(peer["name"] for peer in caller["peers"])
        lines.append(f"- {caller['path']}:{caller['line']} ({caller['confidence']})"
                     + (f" · reserved by {peers}" if peers else ""))
    return lines + [f"Check manually: {gap}" for gap in result["gaps"]]


def impact_command(args):
    try:
        root = repo_root(Path(args.target_dir))
        snapshot = change_snapshot.read(root, only=change_snapshot.is_source)
        files = snapshot.sources()
        if args.source not in files or not args.symbol.strip():
            raise ValueError("Supply a repository-relative source file and a nonempty symbol.")
        try:
            sessions = team.roster(team.read_context(root))["sessions"]
        except (OSError, TeamError):
            sessions = []
            snapshot.gaps.append("Team reservations are unavailable. Confirm ownership before editing.")
        result = impact.analyze(files, args.source, args.symbol, sessions)
        result["gaps"].extend(snapshot.gaps)
        return output.print_json({"success": True, **result}, text=_impact_lines)
    except (OSError, ValueError, RecursionError) as exc:
        return output.print_json({"success": False, "error": str(exc)}, 1)


def _snapshots(root, args):
    if args.pr is None:
        return change_snapshot.compare(root, args.base or "HEAD", args.head, whole=bool(args.argv))
    if args.pr < 1 or not args.base or not re.fullmatch(r"[\w.-]+", args.remote) or args.remote.startswith("-"):
        raise ValueError("Review a positive PR number with its target branch after --base and a named remote.")
    git(root, "check-ref-format", "refs/heads/" + args.base)
    url = git(root, "remote", "get-url", args.remote).strip()
    if Path(url).is_dir():
        url = str(Path(url).resolve())
    elif not re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)[\w.-]+/[\w.-]+/?", url):
        raise ValueError("Use a GitHub remote or local mirror, or review fetched revisions using --head.")
    # Fetch both names in a single negotiation. No FETCH_HEAD, ref, object or checkout in the source changes.
    with ThrowawayFolder(prefix="nicodeen-pr-") as directory:
        scratch = Path(directory)
        git(scratch, "init", "--bare", "--template=")
        git(scratch, "fetch", "--no-tags", "--no-recurse-submodules", "--", url,
            f"refs/heads/{args.base}:refs/heads/base", f"refs/pull/{args.pr}/head:refs/heads/proposal", timeout=120)
        common = git(scratch, "merge-base", "base", "proposal").strip()
        return change_snapshot.compare(scratch, common, "proposal")


def _definitions(text):
    names = {}
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[node.name] = node
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    names[alias.asname or alias.name] = node
    return names


def _guards(function):
    for node in function.body:
        if (isinstance(node, ast.If) and isinstance(node.test, ast.UnaryOp)
                and isinstance(node.test.op, ast.Not) and any(isinstance(n, ast.Raise) for n in node.body)):
            test = node.test.operand
            if (isinstance(test, ast.Call) and isinstance(test.func, ast.Name) and test.func.id == "isinstance"
                    and len(test.args) == 2 and isinstance(test.args[0], ast.Name)):
                yield test.args[0].id, ast.unparse(test.args[1]), node.lineno


def _weakened_guards(path, name, old, new, source):
    remaining = {(var, kind) for var, kind, _ in _guards(new)}
    for var, kind, line in _guards(old):
        if (var, kind) in remaining:
            continue
        for call in ast.walk(new):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                continue
            owner = call.func.value
            if isinstance(owner, ast.Name) and owner.id == var:
                yield {"path": path, "line": call.lineno, "confidence": "candidate", "symbol": name,
                       "evidence": source.splitlines()[call.lineno - 1].strip()[:180],
                       "reason": f"The {kind} check at base line {line} was removed. "
                                 f"{name} can call {var}.{call.func.attr}() on a different type.",
                       "check": f"Pass a non-{kind} object with a recording {call.func.attr} method. "
                                "Check the public error and zero calls."}
                break


def _inspect(path, before, after, findings, gaps):
    if path.endswith(".py"):
        try:
            old, new = _definitions(before), _definitions(after)
        except (SyntaxError, ValueError, RecursionError):
            gaps.append(f"Could not parse Python in {path}.")
            return []
        names = []
        for name, node in old.items():
            if name not in new or ast.dump(node) != ast.dump(new[name]):
                names.append(name)
                if name in new and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and isinstance(new[name], type(node)):
                    findings.extend(_weakened_guards(path, name, node, new[name], after))
        return names + sorted(new.keys() - old.keys())
    return sorted({*EXPORT.findall(before), *EXPORT.findall(after),
                   *impact.exported_aliases(before), *impact.exported_aliases(after)})


def _reproduce(root, base, head, args, gaps):
    if args.argv[:1] != ["--"] or len(args.argv) < 2:
        raise ValueError("Supply the trusted reproduction command after --.")
    argv = args.argv[1:]
    with ThrowawayFolder(prefix="nicodeen-review-") as directory:
        folders = [Path(directory) / label for label in ("before", "after")]
        for folder, snapshot in zip(folders, (base, head)):
            snapshot.materialize(folder)
        packages, note = project_copy.keep_apart(root, argv, folders[0], Path(directory) / "refused")
        before, after = (change_snapshot.probe(folder, argv, args.timeout, project=root, packages=packages) for folder in folders)
    if note:
        gaps.insert(0, note)
    if before["returncode"] or before["timed_out"] or after["timed_out"]:
        gaps.insert(0, "Probe timed out or the baseline failed. The result cannot isolate a regression.")
    return {"before": before["returncode"], "after": after["returncode"],
            "timed_out": before["timed_out"] or after["timed_out"],
            "diagnostic": (after["stderr"] or after["stdout"])[-1800:]}


def _page(changed, findings, analyses, gaps, reproduction):
    lines = [f"Review of {len(changed)} changed files"]
    for item in findings[:5]:
        lines.append(f"- {item['path']}:{item['line']} ({item['confidence']}) {item['reason']} {item['check']}")
    if not findings:
        lines.append("No automatic findings. Review the patch and caller contracts manually.")
    for confidence, label, limit in (("static", "Linked callers", 8), ("uncertain", "Possible matches", 3)):
        callers = sorted({f"{row['path']}:{row['line']}" for entry in analyses
                          for row in entry["callers"] if row["confidence"] == confidence})
        if callers:
            suffix = f" and {len(callers) - limit} more" if len(callers) > limit else ""
            lines.append(f"{label} · " + ", ".join(callers[:limit]) + suffix)
    if reproduction:
        lines.append(f"Probe exit codes before {reproduction['before']}, after {reproduction['after']}.")
    lines.extend(f"- Gap: {gap}" for gap in gaps[:6])
    if len(gaps) > 6:
        lines.append(f"See JSON for {len(gaps) - 6} additional gaps.")
    return "\n".join(lines)


def _review(args):
    root = repo_root(Path(args.target_dir))
    base, head = _snapshots(root, args)
    old, new = base.sources(), head.sources()
    changed = sorted(change_snapshot.changed(root, base, head))
    if not changed:
        if base.gaps or head.gaps:
            raise ValueError("Comparison incomplete. " + " ".join(dict.fromkeys(base.gaps + head.gaps)))
        raise ValueError("No changed files found between the selected revisions.")
    gaps, findings, analyses, patches = base.gaps + head.gaps, [], [], {}
    indexes = {}
    remaining = 64000
    for path in changed:
        contents = (base.content(path) or b"", head.content(path) or b"")
        if max(map(len, contents)) > 500000:
            gaps.append(f"Review oversized source {path} separately.")
            continue
        try:
            before, after = (data.decode("utf-8-sig") for data in contents)
        except UnicodeError:
            gaps.append(f"Inspect non-UTF-8 file {path} separately.")
            continue
        if "\0" in before or "\0" in after or Path(path).name.startswith(".env"):
            gaps.append(f"Inspect binary or private file {path} separately.")
            continue
        patch = "\n".join(difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm=""))
        if not patch:
            gaps.append(f"Check {path} for a mode, encoding, empty file or newline change.")
        if len(patch) > remaining:
            gaps.append(f"Patch excerpt truncated for {path}.")
        patches[path] = patch[:remaining]
        remaining -= len(patches[path])
        if path not in old and path not in new:
            gaps.append(f"Inspect {path} manually. No caller analysis for this file.")
            continue
        symbols = _inspect(path, before, after, findings, gaps)
        if not symbols:
            gaps.append(f"No changed declaration resolved in {path}. Check imports and side effects.")
        for name in symbols:
            if len(analyses) >= 100:
                gaps.append("Caller review limited to the first 100 declaration checks.")
                break
            for label, files in (("base", old), ("candidate", new)):
                if path not in files:
                    continue
                if label not in indexes:
                    indexes[label] = impact.Index(files, [])
                result = indexes[label].analyze(path, name)
                gaps.extend(result["gaps"])
                analyses.append({"revision": label, **result})
    if args.pr and args.argv:
        raise ValueError("Remote PR code is read-only. Inspect and trust it before probing a local --head.")
    reproduction = _reproduce(root, base, head, args, gaps) if args.argv else None
    if not reproduction:
        gaps.insert(0, "No check ran. Confirm each candidate with a targeted reproduction.")
    gaps = list(dict.fromkeys(gaps))
    return {"success": True, "base": base.revision, "head": head.revision, "digest": head.digest(),
            "changed": changed, "patches": patches, "findings": findings, "impact": analyses,
            "reproduction": reproduction, "gaps": gaps, "page": _page(changed, findings, analyses, gaps, reproduction)}


def run(args):
    try:
        return output.print_json(_review(args), text=lambda report: [f"{report['base']} → {report['head']}", report["page"]])
    except (OSError, ValueError, RecursionError) as exc:
        return output.print_json({"success": False, "error": str(exc)}, 1)
