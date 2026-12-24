"""The `packages` commands: `check` before a package is added, `outdated`, `upgrade` and `step` to renew what is there."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path
from typing import Any

from ..changes import change_range as _change_range
from ..core import output as _output
from ..core import storage as _storage
from ..core import wording as _wording
from . import package_changes as _changes
from . import package_facts as _facts
from . import package_projects as _projects
from . import package_reports as _reports
from . import package_rows as _rows
from . import package_sources as _sources
from . import package_upkeep as _upkeep
from . import package_uses as _uses
from . import package_verdicts as _verdicts
from . import python_manifests as _python
from . import registry_client as _client
from . import step_checks as _checks
from . import upgrade_steps as _steps
from . import version_ranges as _ranges


def question(text: str, project: _projects.Project, ecosystem: str | None) -> _rows.Question:
    """The package that somebody typed: `react@^19`, `npm:react`, `requests>=2,<3` or `pypi:requests==2.31`."""
    prefix, colon, rest = text.partition(":")
    known = prefix if colon and prefix in ("npm", "pypi") else ecosystem
    text = rest if colon and prefix in ("npm", "pypi") else text.strip()
    npm = re.fullmatch(r"((?:@[^/@\s]+/)?[^/@\s=<>~!;\[]+)(?:@(.*))?", text)
    python = _python.requirement(text, "", "") if not npm or known == "pypi" and not npm[2] else None
    if known is None:
        name = npm[1] if npm else python.name if python else ""
        asked = {row.ecosystem for row in project.wanted if row.name in (name, _rows.python_name(name))}
        written = {"npm"} if text.startswith("@") else {"pypi"} if not npm else set()
        guesses = [written, asked, project.ecosystems, {"npm"} if npm and npm[2] is not None else set()]
        guess = next((found for found in guesses if len(found) == 1), None)
        if guess is None:
            raise ValueError(f"{_wording.brief(text, 80)} could be on npm or on PyPI: write npm:{_wording.brief(text, 80)} or pypi:{_wording.brief(text, 80)}.")
        [known] = guess
    if known == "npm" and npm and _rows.valid("npm", npm[1]):
        wanted = (npm[2] or "").strip()
        if _ranges.readable("npm", wanted) or re.fullmatch(r"[A-Za-z][\w.-]*", wanted):
            return _rows.Question("npm", npm[1], wanted, "npm")
    if known == "pypi":
        if npm and npm[2] and _rows.valid("pypi", npm[1]):  # `requests@2.31`, as uv takes it.
            wanted = "" if npm[2] == "latest" else f"=={npm[2]}"
            if _ranges.readable("pypi", wanted):
                return _rows.Question("pypi", _rows.python_name(npm[1]), wanted, "pypi")
        python = python or _python.requirement(text, "", "")
        if python and not python.local:
            return _rows.Question("pypi", python.name, python.range, "pypi")
    raise ValueError(f"{_wording.brief(text, 80)} names no package that {_verdicts.REGISTRIES[known]} could have.")


def _here(asked: _rows.Question, project: _projects.Project) -> _rows.Question:
    """The question about the version that the project already has, where it names none itself."""
    if asked.range:
        return asked
    held = [row for wanted in project.wanted if (wanted.ecosystem, wanted.name) == asked[:2] and (row := project.installed(wanted))]
    return asked._replace(version=held[0].version, file=held[0].file) if held else asked


def judge(project: _projects.Project, args: argparse.Namespace) -> _verdicts.Judge:
    """What every command needs: the project, who supplies its names, and the registries, which are asked about public names alone."""
    sources = _sources.read(project)
    client = _client.Client(lambda ecosystem, name: sources.judge(ecosystem, name, public=args.public).word == "public")
    return _verdicts.Judge(project, sources, _facts.Library(client, _facts.cache_folder(), fresh=args.fresh), public=args.public)


def check(args: argparse.Namespace, root: Path) -> dict[str, Any]:
    project = _projects.read(root)
    report: dict[str, Any] = {}
    gaps, questions = [], list(dict.fromkeys(_here(question(name, project, args.ecosystem), project) for name in args.names))
    if args.changed:
        start = _change_range.start_of(root, args.base)
        changed, gaps = _changes.compare(project, _projects.read(root, start.commit))
        questions += [row for row in changed if row[:2] not in {asked[:2] for asked in questions}]
        report["compared_with"] = (start.ref or start.commit[:12]) if start.commit else None
        gaps = [*gaps, *([start.note] if start.note else [])]
    elif not questions:
        raise ValueError("Name a package, such as `packages check react`, or add --changed to check what this branch brought in.")
    bench = judge(project, args)
    verdicts = bench.answers(questions)
    bench.library.tidy()
    unread = list(project.unread.values())  # Whether a package fits this project cannot be told without them, nor all that a change brought in.
    verdicts.sort(key=lambda verdict: (-_verdicts.ORDER.index(verdict.word), not verdict.question.direct, verdict.question))
    worst = max([verdict.word for verdict in verdicts] + [_verdicts.UNKNOWN] * bool(args.changed and unread), key=_verdicts.ORDER.index, default=_verdicts.FINE)
    shown = [verdict for verdict in verdicts if verdict.word != _verdicts.FINE or verdict.question.direct]
    dates = sorted(verdict.facts.asked for verdict in verdicts if verdict.facts and verdict.facts.asked)
    return {**report, "success": worst == _verdicts.FINE, "verdict": worst, "counts": dict(Counter(verdict.word for verdict in verdicts)),
            "packages": [_verdicts.row(verdict) for verdict in shown[:_reports.SHOWN]], "not_shown": len(verdicts) - len(shown[:_reports.SHOWN]),
            "gaps": [*unread, *(gap for gap in gaps if gap not in unread)],
            "asked": {"first": dates[0], "last": dates[-1]} if dates else None, "next_action": _reports.after_check(worst, bool(args.names), len(verdicts))}


def _known(bench: _verdicts.Judge, text: str, ecosystem: str | None) -> tuple[str, str]:
    """The package that somebody typed, without a version: `next`, `npm:next` or `pypi:django`."""
    asked = question(text, bench.project, ecosystem)
    if asked.range:
        raise ValueError(f"Name the package without a version: {asked.name}. `packages upgrade {asked.name} --to VERSION` takes one.")
    return asked.ecosystem, asked.name


def upgrade(args: argparse.Namespace, root: Path) -> dict[str, Any]:
    bench = judge(_projects.read(root), args)
    name = _known(bench, args.name, args.ecosystem)
    rows = [row for row in bench.project.wanted if (row.ecosystem, row.name) == name]
    if not rows and any((row.ecosystem, row.name) == name and not row.local for row in bench.project.held):
        if args.to:
            raise ValueError(f"{name[1]} came along with other packages, whose ranges decide its version. Upgrade what brings it in, or ask the user about an override.")
        found = _upkeep.brought_in(bench, name)
        bench.library.tidy()
        return {"success": not any(row["verdict"] == _verdicts.UNKNOWN for row in found["packages"]), "package": ":".join(name), "came_along": found,
                "gaps": bench.project.gaps, "next_action": _reports.AFTER_RENEWAL}
    report = _steps.plan(bench, *name, args.to or "")
    bench.library.tidy()
    if not report["steps"]:
        return {"success": True, **report, "next_action": _reports.STUCK if report["in_use"] else f"{name[1]} {report['now']} is the newest version to move to. Nothing to do."}
    release = bench.library.facts(*name).releases.get(report["now"])
    report["uses"] = _uses.uses(root, rows, release.bins if release else ())
    return {"success": True, **report, "next_action": _reports.AFTER_UPGRADE}


def outdated(args: argparse.Namespace, root: Path) -> dict[str, Any]:
    bench = judge(_projects.read(root), args)
    names = [_known(bench, text, args.ecosystem) for text in args.names]
    if missing := [name for ecosystem, name in names if (ecosystem, name) not in {(row.ecosystem, row.name) for row in bench.project.wanted}]:
        raise ValueError(f"No manifest of this project names {', '.join(missing)}.")
    report, known = _upkeep.outdated(bench, names)
    bench.library.tidy()
    if args.catalog:
        path = _storage.resolve_path(args.catalog)
        _storage.write_json(path, _upkeep.catalogue(known, bench.now.date().isoformat()))
        report["catalog"] = str(path)
    return {**report, "gaps": bench.project.gaps, "asked": max((verdict.facts.asked for verdict in known if verdict.facts), default=None), "next_action": _reports.after_outdated(report)}


def step(args: argparse.Namespace, root: Path) -> dict[str, Any]:
    if args.when == "end" and args.check:
        raise ValueError("The checks were named when the step began. To take others, begin again.")
    report = _checks.begin(root, args.check, args.timeout) if args.when == "begin" else _checks.end(root)
    return {**report, "next_action": _reports.after_step(args.when, report)}


ACTIONS = {"check": check, "outdated": outdated, "upgrade": upgrade, "step": step}


def run(args: argparse.Namespace) -> int:
    try:
        report = ACTIONS[args.packages_action](args, _storage.resolve_path(args.target_dir))
    except (OSError, ValueError) as exc:
        report = {"success": False, "error": str(exc)}
    return _output.print_json(_wording.shown(report), 0 if report["success"] else 1, text=lambda shown: _reports.text(args.packages_action, shown))
