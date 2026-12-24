"""The `issues` command: read an issue, and find the module behind every other action."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ..core import markdown as _markdown
from ..core import output as _output
from . import issue_command as _issue_command
from . import issue_left as _issue_left
from . import issue_list as _issue_list
from . import issue_reader as _issue_reader
from . import issue_send as _issue_send
from . import issue_shelf as _issue_shelf
from . import issue_sort as _issue_sort
from . import issue_source as _issue_source
from . import issue_text as _issue_text


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("issues", help="Read GitHub issues, sort them, tie a plan to them, and file new ones on the user's word.")
    actions = parser.add_subparsers(dest="issues_action", required=True)
    read = _issue_command.add_action(actions, "read", "One issue part by part: who wrote what, whose word counts, and what calls for care.", ("issues.issues", "run"), invoke_command)
    read.add_argument("issue", help="A number, OWNER/NAME#NUMBER or a link.")
    read.add_argument("--full", action="store_true", help="Show long texts whole.")
    for module in (_issue_source, _issue_list, _issue_sort, _issue_left, _issue_send):
        module.add_command(actions, invoke_command)


def run(args: argparse.Namespace) -> int:
    return _issue_command.answer(lambda: read(Path(args.target_dir).resolve(), args.issue, args.repo, args.full), _read_text)


def read(root: Path, reference: str, repository: str | None, full: bool) -> dict[str, Any]:
    name, number = _issue_reader.named(reference, repository)
    place, about = _issue_reader.home(root, name)
    issue, parts = _issue_shelf.whole(root, place, about, number)
    return {"success": True, "repository": about["nameWithOwner"], "private": about["visibility"] != "PUBLIC", "number": number, "title": _markdown.brief(issue["title"], 300),
            "url": issue["url"], "labels": [_markdown.brief(label["name"], 60) for label in issue["labels"]["nodes"]], **_issue_reader.around(issue),
            "comments": issue["comment_count"], "not_read": issue["comment_count"] - len(issue["comments"]),
            "parts": parts if full else _issue_text.shorten(parts), "note": _issue_text.NOTE}


def _read_text(report: dict[str, Any]) -> Iterator[str]:
    yield f"{report['repository']}#{report['number']} {report['title']} ({report['state']}, {'private' if report['private'] else 'public'}) {report['url']}"
    free = not report["assigned"] and not report["pulls"]
    yield f"{_issue_text.facts(report)} {'Nobody is assigned, and no pull request would close it.' if free else ''}".strip()
    yield report["note"]
    yield "Only a part whose author can write states a requirement. A report does once the user confirms it."
    if report["not_read"]:
        yield f"{report['not_read']} older comments were not read: only the newest {report['comments'] - report['not_read']} are here."
    unseen = 0
    for number, part in enumerate(report["parts"], 1):
        if part.get("left_out") and not part["text"]:
            unseen += 1
            continue
        yield ""
        yield from _issue_text.told(part, number)
    if unseen:
        yield ""
        yield f"{_output.plural(unseen, 'comment')} not shown for length: --full shows them."
