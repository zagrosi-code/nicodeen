"""Show drafts for GitHub issues exactly as they would be sent, and send those the user approved, once. Nothing else here writes.

A draft's code is made from the place and the whole draft, so an approval holds for what was shown and for nothing else.
What stands on GitHub already is not sent again, which also settles a write whose answer never came.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
import json
from pathlib import Path
import re
import time
from typing import Any
from urllib.parse import quote

from ..core import markdown as _markdown
from ..core import redaction as _redaction
from ..core import storage as _storage
from ..pull_requests import pull_requests as _pull_requests
from . import issue_command as _issue_command
from . import issue_leads as _issue_leads
from . import issue_reader as _issue_reader
from . import issue_shelf as _issue_shelf
from . import issue_text as _issue_text

MOST = 25  # Drafts at a time, so that a person can read them all.
PAUSE = 1.0  # Seconds GitHub asks for between two writes.
TITLE, BODY = 256, 65_536  # Characters GitHub takes.
COPIED = 8  # Words in a row that show a copy.
SORTS = ("ADMIN", "MAINTAIN", "WRITE", "TRIAGE")  # Who may label, assign and close.
FIELDS = {"open": ({"title", "body"}, {"labels", "assignees"}), "comment": ({"issue", "body"}, set()), "label": ({"issue"}, {"add", "remove"}),
          "assign": ({"issue", "to"}, set()), "close": ({"issue", "as"}, {"of"})}
REASONS = ("completed", "not planned", "duplicate")
READERS = {"PUBLIC": "public: anyone can read", "INTERNAL": "internal: everyone in its enterprise can read", "PRIVATE": "private: those who can open it can read"}
CODE = re.compile(r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`\n]*`", re.DOTALL)
WHO = re.compile(r"(?<![\w/.@-])@[a-z\d][a-z\d-]{0,38}(?:/[\w-]+)?", re.IGNORECASE)
DRAFTS = """query Drafts($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  issues(states: OPEN, first: 100, orderBy: {field: CREATED_AT, direction: DESC}) { nodes { number title url viewerDidAuthor } } LABELS } }"""

Write = tuple[str, str, dict[str, Any] | None]  # The method, the path below the repository's, and what is sent.


def add_command(actions, invoke_command) -> None:
    command = _issue_command.add_action(actions, "send", "Show drafts as they would be sent: new issues, comments, labels, assignments, closings. Only --approve sends.",
                         ("issues.issue_send", "run"), invoke_command)
    command.add_argument("--from", dest="source", metavar="FILE", required=True, help="Drafts as a JSON list; - reads them from standard input.")
    command.add_argument("--approve", nargs="+", metavar="CODE", help="Send the drafts with these codes, which the user saw and said yes to.")


def run(args: argparse.Namespace) -> int:
    return _issue_command.answer(lambda: send(_storage.resolve_path(args.target_dir), args.repo, args.source, args.approve), _text)


def send(root: Path, repository: str | None, source: str, approved: list[str] | None) -> dict[str, Any]:
    place, about = _issue_reader.home(root, repository)
    drafts, name, public = _issue_command.given(source, "drafts"), about["nameWithOwner"], about["visibility"] == "PUBLIC"
    if not 0 < len(drafts) <= MOST:
        raise ValueError(f"Give 1 to {MOST} drafts at a time, so that a person can read them all; {source} holds {len(drafts)}.")
    if about["isArchived"]:
        raise ValueError(f"{name} is archived, so nothing can be sent there.")
    if public and (secret := _secret_here(root, place)):
        raise ValueError(f"This checkout belongs to {secret}, which is private or cannot be read, and {name} is public. Nothing goes from here to there: "
                         "the user can write it on GitHub.")
    desk = _Desk(root, place, about, drafts)
    rows = [desk.look(draft) for draft in drafts]
    report = {"success": True, "repository": name, "visibility": about["visibility"], "sent": False, "drafts": rows}
    if any(row["problems"] for row in rows):
        return report | {"success": False, "error": "Nothing can be sent until these drafts are put right"}
    if approved is None:
        return report | ({"next_action": "show the user all of this, and send the drafts they say yes to, by their codes",
                          "next_command": _issue_command.following(root, repository, "send", "--from", source, "--approve", "CODES")} if not all(row["already"] for row in rows) else {})
    if unknown := [code for code in approved if code not in {row["code"] for row in rows}]:
        raise ValueError(f"No draft has the code {', '.join(unknown)}: what {source} says now is not what was shown. Nothing was sent. Leave out --approve, and show the user the drafts again.")
    return report | _deliver(place, [row for row in rows if row["code"] in approved])


def _deliver(place: _issue_reader.Place, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Send these one at a time, and stop at the first that GitHub does not take."""
    sent = False
    for row in rows:
        row["approved"] = True
        if row["already"]:
            continue
        for method, path, body in row["writes"]:
            if sent:
                time.sleep(PAUSE)
            words = ("--input", "-") if body is not None else ()
            try:
                answer = json.loads(_pull_requests._gh(place[0], "api", "--method", method, f"repos/{'/'.join(place[1:])}/{path}", *words, prompt=json.dumps(body) if words else None))
            except ValueError as exc:
                return {"success": False, "sent": sent, "error": f"{exc}. It was to {row['says']}, which may have arrived all the same; the drafts after it were not sent. "
                                                                 "The same command goes on from there, and sends nothing that is on GitHub already"}
            sent = True
            row["url"] = answer.get("html_url", row["url"]) if isinstance(answer, dict) else row["url"]
            row["left_out"] += _left_out(answer, body or {})
    return {"sent": sent}


def _left_out(answer: Any, body: dict[str, Any]) -> list[str]:
    """What GitHub took without a word and did not do, as it does for an account that may not."""
    labels = answer if isinstance(answer, list) else answer.get("labels", ())
    has = {"label": {label["name"].lower() for label in labels}, "assignee": {who["login"].lower() for who in (answer.get("assignees", ()) if isinstance(answer, dict) else ())}}
    return [f"{kind} {name}" for kind, names in (("label", body.get("labels", ())), ("assignee", body.get("assignees", ()))) for name in names if name.lower() not in has[kind]]


class _Desk:
    """Checks drafts against what stands on GitHub, asked for once."""

    def __init__(self, root: Path, place: _issue_reader.Place, about: dict[str, Any], drafts: list[dict[str, Any]]) -> None:
        self.place, self.about, self.sorts = place, about, about["viewerPermission"] in SORTS
        labels = list(dict.fromkeys(label for draft in drafts for key in ("labels", "add") for label in _names(draft.get(key))))
        found = _pull_requests._query(place, DRAFTS.replace("LABELS", " ".join(f"l{at}: label(name: {json.dumps(label)}) {{ name }}" for at, label in enumerate(labels))))
        self.titles = {_plain(issue["title"]): issue for issue in reversed(found["issues"]["nodes"])}
        self.unknown = {label for at, label in enumerate(labels) if found[f"l{at}"] is None}
        numbers = list(dict.fromkeys(draft[key] for draft in drafts for key in ("issue", "of") if type(draft.get(key)) is int))
        self.issues = _issue_reader.several(place, "Issues", f"{_issue_reader.FACTS} databaseId comments(last: 20) {{ {_issue_reader.COMMENTS} }}", numbers)
        self.alike = _issue_leads.alike(_issue_shelf.load(_issue_shelf.shelf(root, place)))
        self.private = dict(_issue_shelf.held_back(root)) if about["visibility"] == "PUBLIC" else {}

    def look(self, draft: dict[str, Any]) -> dict[str, Any]:
        """A draft as it would be sent, with what stands in its way."""
        row: dict[str, Any] = {"code": "", "says": f"{draft.get('do')}", "body": None, "writes": [], "problems": [], "notes": [], "already": None, "approved": False, "url": None, "left_out": []}
        if wrong := _shape(draft):
            return row | {"problems": [wrong]}
        texts = {key: draft[key] for key in ("title", "body") if key in draft}
        row["problems"] = [f"its {key} {problem}" for key, text in texts.items() for problem in self._unfit(text)]
        row["body"] = _redaction.redact(draft["body"], note=True) if "body" in draft else None
        if missing := [number for number in (draft.get("issue"), draft.get("of")) if number is not None and number not in self.issues]:
            row["problems"] += [f"there is no issue #{number}" for number in missing]
            return row
        row["problems"] += [f"{self.about['nameWithOwner']} has no label {label}" for label in _names([*draft.get("labels", ()), *draft.get("add", ())]) if label in self.unknown]
        row |= getattr(self, "_" + draft["do"])(draft, row["problems"])
        row["notes"] += [f"It notifies {', '.join(who)}."] if (who := list(dict.fromkeys(WHO.findall(CODE.sub(" ", "\n".join(texts.values())))))) else []
        row["says"] = _redaction.redact(row["says"], note=True)
        if row["problems"]:
            row["writes"] = []
        else:
            row["code"] = _issue_text.digest(json.dumps([self.place, self.about["visibility"], draft], sort_keys=True))[:10]
        return row

    def _unfit(self, text: str) -> Iterator[str]:
        """Why a text may not leave this computer."""
        for number, (line, safe) in enumerate(zip(text.splitlines(), _redaction.redact(text, note=True).splitlines()), 1):
            if line != safe:
                yield f"looks like a secret in line {number}: {_markdown.brief(safe, 160)}"
                break
        if any(home in text for home in {str(Path.home()), Path.home().as_posix()}):
            yield "names your home folder: write the path from the project's own folder"
        if _issue_text.INVISIBLE.search(text):
            yield "has invisible characters, which nobody sees here: take them out"
        runs = {size: set(_runs(text, size)) for size in range(4, COPIED + 1)}
        for name, said in self.private.items():
            if name.partition("#")[0].lower() in text.lower():
                yield f"names {name.partition('#')[0]}, which is private"
                return
            for told in said:
                size = min(COPIED, len(_words(told)))
                if copied := next((run for run in _runs(told, size) if run in runs[size]), None) if size in runs else None:
                    yield f"repeats {name}, which is private: “{' '.join(copied)}”"
                    return

    # One method for each thing a draft can do: how to say it, what to write, and whether it stands there already.

    def _open(self, draft: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        labels, people, there = _names(draft.get("labels")), _names(draft.get("assignees")), self.titles.get(_plain(draft["title"]))
        if there and not there["viewerDidAuthor"]:
            problems.append(f"#{there['number']} has this title already, by someone else: comment there, or say in the title what differs")
        if (labels or people) and not self.sorts:
            problems.append(f"this account cannot label or assign in {self.about['nameWithOwner']}: leave that out")
        says = f"open “{draft['title']}”" + (f", labelled {', '.join(labels)}" if labels else "") + (f", assigned to {', '.join(people)}" if people else "")
        body = {"title": draft["title"], "body": draft["body"]} | ({"labels": labels} if labels else {}) | ({"assignees": people} if people else {})
        return {"says": says, "writes": [("POST", "issues", body)], "already": there["url"] if there else None,
                "notes": [f"It reads like {name}." for name in self.alike(draft["title"], draft["body"])] if not there else []}

    def _comment(self, draft: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        issue = self.issues[draft["issue"]]
        there = next((said["url"] for said in issue["comments"]["nodes"] if said["viewerDidAuthor"] and _plain(said["body"]) == _plain(draft["body"])), None)
        return {"says": f"comment on {_named(issue)}", "writes": [("POST", f"issues/{issue['number']}/comments", {"body": draft["body"]})], "already": there, "notes": [_followed(issue)]}

    def _label(self, draft: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        issue, has = self._sorted(draft, problems, "label"), {label["name"].lower() for label in self.issues[draft["issue"]]["labels"]["nodes"]}
        add, remove = _names(draft.get("add")), _names(draft.get("remove"))
        path, missing = f"issues/{issue['number']}/labels", [label for label in add if label.lower() not in has]
        says = " and ".join([*([f"add {', '.join(add)}"] if add else []), *([f"take off {', '.join(remove)}"] if remove else [])])
        writes = [*([("POST", path, {"labels": missing})] if missing else []), *(("DELETE", f"{path}/{quote(label, safe='')}", None) for label in remove if label.lower() in has)]
        return {"says": f"label {_named(issue)}: {says}", "writes": writes, "already": None if writes else issue["url"]}

    def _assign(self, draft: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        issue, people = self._sorted(draft, problems, "assign"), _names(draft["to"])
        there = {name.lower() for name in people} <= {who["login"].lower() for who in issue["assignees"]["nodes"]}
        return {"says": f"assign {_named(issue)} to {', '.join(people)}", "writes": [("POST", f"issues/{issue['number']}/assignees", {"assignees": people})],
                "already": issue["url"] if there else None}

    def _close(self, draft: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        issue, reason = self._sorted(draft, problems, "close"), draft["as"]
        body, how = {"state": "closed", "state_reason": reason.replace(" ", "_")}, f"as {reason}"
        if reason == "duplicate":
            other = self.issues[draft["of"]]
            body["duplicate_issue_id"], how = other["databaseId"], f"as a duplicate of {_named(other)}"
        return {"says": f"close {_named(issue)} {how}", "writes": [("PATCH", f"issues/{issue['number']}", body)], "already": issue["url"] if issue["state"] == "CLOSED" else None,
                "notes": [_followed(issue)]}

    def _sorted(self, draft: dict[str, Any], problems: list[str], what: str) -> dict[str, Any]:
        """The issue a draft is about, for what only those who sort issues, or its author when closing, may do."""
        issue = self.issues[draft["issue"]]
        if not (self.sorts or what == "close" and issue["viewerDidAuthor"]):
            problems.append(f"this account cannot {what} issues in {self.about['nameWithOwner']}")
        return issue


def _shape(draft: dict[str, Any]) -> str | None:
    """What is wrong with a draft before GitHub is looked at."""
    if not isinstance(do := draft.get("do"), str) or do not in FIELDS:
        return "its `do` must be open, comment, label, assign or close"
    needs, may = FIELDS[do]
    needs = needs | ({"of"} if draft.get("as") == "duplicate" else set())
    if wrong := (needs - draft.keys()) | (draft.keys() - needs - may - {"do"}):
        return f"{do} takes {', '.join(sorted(needs | may))}; missing or unknown: {', '.join(sorted(wrong))}"
    for key, most in (("title", TITLE), ("body", BODY)):
        if key in draft and not (isinstance(draft[key], str) and draft[key].strip() and len(draft[key]) <= most):
            return f"its {key} must be text of 1 to {most:,} characters"
    if len(draft.get("title", "").splitlines()) > 1:
        return "its title must be one line"
    if any(type(draft.get(key, 1)) is not int for key in ("issue", "of")):
        return "it takes the number of an issue"
    lists = [draft[key] for key in ("labels", "assignees", "add", "remove", "to") if key in draft]
    if any(names != [] and not _names(names) for names in lists) or do in ("label", "assign") and not any(lists):
        return "labels and people are lists of names"
    return "its `as` must be completed, not planned or duplicate" if do == "close" and draft["as"] not in REASONS else None


def _names(value: Any) -> list[str]:
    """A list of names as given; nothing where it is no such list."""
    return list(dict.fromkeys(value)) if isinstance(value, list) and all(isinstance(name, str) and name.strip() for name in value) else []


def _named(issue: dict[str, Any]) -> str:
    return f"#{issue['number']} “{_markdown.brief(issue['title'], 100)}”"


def _followed(issue: dict[str, Any]) -> str:
    """Who hears of it."""
    opened = None if issue["viewerDidAuthor"] else _issue_reader.login(issue["author"])
    return f"It notifies those who follow #{issue['number']}" + (f", such as {opened}, who opened it." if opened else ".")


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _runs(text: str, size: int) -> Iterator[tuple[str, ...]]:
    words = _words(text)
    return (tuple(words[at:at + size]) for at in range(len(words) - size + 1))


def _secret_here(root: Path, place: _issue_reader.Place) -> str | None:
    """A repository of this checkout that is not known to be public."""
    return next((name for name, private in _issue_reader.beside(root, place) if private is not False), None)


def _text(report: dict[str, Any]) -> Iterator[str]:
    yield f"{report['repository']} is {READERS[report['visibility']]} what is sent there." + ("" if report["sent"] else " Nothing has been sent.")
    for number, row in enumerate(report["drafts"], 1):
        yield ""
        yield f"{number}. [{row['code'] or 'not ready'}] {row['says']}"
        yield from (f"   Put right: {problem}" for problem in row["problems"])
        yield from (f"   {note}" for note in row["notes"])
        yield from _issue_text.quote(row["body"] or "", "   ")
        if row["already"]:
            yield f"   Already there: {row['already']}"
        elif row["url"]:
            yield f"   Sent: {row['url']}" + (f". GitHub left out: {', '.join(row['left_out'])}" if row["left_out"] else "")
    yield ""
    if "error" in report:
        yield f"{report['error']}."
    elif "next_command" in report:
        yield f"Next, {report['next_action']}: {report['next_command']}"
