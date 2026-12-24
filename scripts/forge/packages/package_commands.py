"""The `packages` commands: `check` before a package is added, `outdated`, `upgrade` and `step` to renew what is there."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path
from typing import Any

from ..changes import leftovers as _leftovers
from ..core import markdown as _markdown
from ..core import output as _output
from ..core import storage as _storage
from . import package_changes as _changes
from . import package_facts as _facts
from . import package_projects as _projects
from . import package_rows as _rows
from . import package_sources as _sources
from . import package_verdicts as _verdicts
from . import python_manifests as _python
from . import registry_client as _client
from . import version_ranges as _ranges

SHOWN = 60
NEXT = {
    _verdicts.STOP: "Do not install what says stop. Tell the user why, and offer the version under `instead` or another package.",
    _verdicts.LOOK: "Settle each reason before you install: read the script, open the repository, or ask the user.",
    _verdicts.UNKNOWN: "Tell the user which packages were not checked, and why: that does not mean fine. Where only a company's mirror stands in the way, "
                       "--public looks the names up, once the user says that they are no secret.",
    _verdicts.FINE: "Install exactly these versions, lockfile first, then run `packages check --changed` on what came along.",
}


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("packages", help="Check packages before they are added, and upgrade them step by step.")
    actions = parser.add_subparsers(dest="packages_action", required=True)
    check = actions.add_parser("check", help="Say of each package: fine, look first, stop or not checked, and why.")
    check.add_argument("names", nargs="*", metavar="NAME", help="react, react@^19, requests==2.31, npm:chalk or pypi:rich")
    check.add_argument("--changed", action="store_true", help="Check every package that the lockfiles and manifests gained since --base.")
    check.add_argument("--base", help="Commit or branch to compare with; the one this branch left by default.")
    for command in (check,):
        command.add_argument("--target-dir", default=".")
        command.add_argument("--ecosystem", choices=("npm", "pypi"), help="Registry of names without a prefix, where the project has both.")
        command.add_argument("--public", action="store_true", help="The user said that these names are public: look them up beside a private registry too.")
        command.add_argument("--fresh", action="store_true", help="Ask again instead of using answers that are less than six hours old.")
        command.set_defaults(func=invoke_command, handler=("packages.package_commands", "run"))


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
            raise ValueError(f"{_markdown.brief(text, 80)} could be on npm or on PyPI: write npm:{_markdown.brief(text, 80)} or pypi:{_markdown.brief(text, 80)}.")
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
    raise ValueError(f"{_markdown.brief(text, 80)} names no package that {_verdicts.REGISTRIES[known]} could have.")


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
        start = _leftovers.start_of(root, args.base)
        changed, gaps = _changes.compare(project, _projects.read(root, start.commit))
        questions += [row for row in changed if row[:2] not in {asked[:2] for asked in questions}]
        report["compared_with"] = (start.ref or start.commit[:12]) if start.commit else None
        gaps = [*gaps, *([start.note] if start.note else [])]
    elif not questions:
        raise ValueError("Name a package, such as `packages check react`, or add --changed to check what this branch brought in.")
    bench = judge(project, args)
    verdicts = bench.answers(questions)
    bench.library.tidy()
    unread = sorted(project.unread) if args.changed else []
    verdicts.sort(key=lambda verdict: (-_verdicts.ORDER.index(verdict.word), not verdict.question.direct, verdict.question))
    worst = max([verdict.word for verdict in verdicts] + [_verdicts.UNKNOWN] * bool(unread), key=_verdicts.ORDER.index, default=_verdicts.FINE)
    shown = [verdict for verdict in verdicts if verdict.word != _verdicts.FINE or verdict.question.direct]
    dates = sorted(verdict.facts.asked for verdict in verdicts if verdict.facts and verdict.facts.asked)
    return {**report, "success": worst == _verdicts.FINE, "verdict": worst, "counts": dict(Counter(verdict.word for verdict in verdicts)),
            "packages": [_verdicts.row(verdict) for verdict in shown[:SHOWN]], "not_shown": len(verdicts) - len(shown[:SHOWN]), "gaps": gaps,
            "asked": {"first": dates[0], "last": dates[-1]} if dates else None, "next_action": NEXT[worst] if worst != _verdicts.FINE or args.names else "Every package that the change brought in is fine." if verdicts else "No package changed."}


def _when(asked: str) -> str:
    return asked[:16].replace("T", " ")


def _text(report: dict[str, Any]) -> list[str]:
    if "error" in report:
        return [report["error"]]
    lines = []
    for row in report["packages"]:
        name = row["package"] + (f" {row['version']}" if row["version"] else "") + (f" (was {', '.join(row['before'])})" if row.get("before") else "") + (", which came along" if row.get("came_along") else "")
        facts = row.get("facts") or {}
        origin = ("built from " if facts.get("repository_is", "").startswith("proven") else "its publisher names ") + facts["repository"] if facts.get("repository") else ""
        fine = list(filter(None, [f"published {facts['published']}", facts["licence"], origin, "no known vulnerability" * ("vulnerabilities" not in row)])) if facts else []
        lines.append(f"{row['verdict']}: {name}: " + "; ".join(row["reasons"] or fine))
        lines += [f"  better: {row['instead']}"] if row.get("instead") else []
        lines += [f'  its publisher says ({key}): "{text}"' for key, text in row.get("publisher_says", {}).items() if key in ("deprecated", "withdrawn", "status")]
        lines += [f"  {note}" for note in row.get("notes", [])]
    if more := report["not_shown"]:
        lines.append(f"{_output.plural(more, 'package')} more, which came along: fine." if more <= report["counts"].get(_verdicts.FINE, 0) and len(report["packages"]) < SHOWN
                     else f"{_output.plural(more, 'package')} more. In all: {', '.join(f'{count} {word}' for word, count in report['counts'].items())}.")
    lines += [f"Not covered: {gap}" for gap in report["gaps"]]
    if report["asked"]:
        lines.append(f"The registries answered on {_when(report['asked']['last'])} UTC" + (f", the oldest answer is from {_when(report['asked']['first'])}" if _when(report["asked"]["first"]) != _when(report["asked"]["last"]) else "") + ".")
    return [*lines, report["next_action"]]


ACTIONS = {"check": check}


def run(args: argparse.Namespace) -> int:
    try:
        report = ACTIONS[args.packages_action](args, _storage.resolve_path(args.target_dir))
    except (OSError, ValueError) as exc:
        report = {"success": False, "error": str(exc)}
    return _output.print_json(_markdown.shown(report), 0 if report["success"] else 1, text=_text)
