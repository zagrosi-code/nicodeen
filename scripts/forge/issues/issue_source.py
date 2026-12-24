"""Tie a plan's requirements to the issues they come from, and tell what changed there since.

A requirement names its source in the brief, as the link of an issue or a comment. `keep` checks whose words those are and
saves their hash; `changes` compares them with GitHub. Once the brief follows such a change, the project's ledger, or the
plan's own contract check, says what has to be built again.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Iterator
import json
from pathlib import Path
import re
from typing import Any

from ..changes import provenance as _provenance
from ..core import markdown as _markdown
from ..core import storage as _storage
from ..plan import artifacts as _artifacts
from ..project import brief as _brief
from ..project import projects as _projects
from ..pull_requests import pull_requests as _pull_requests
from . import issue_command as _issue_command
from . import issue_leads as _issue_leads
from . import issue_reader as _issue_reader
from . import issue_record as _issue_record
from . import issue_shelf as _issue_shelf
from . import issue_text as _issue_text

LINK = re.compile(r"https?://(?P<host>[\w.-]+)/(?P<name>[\w.-]+/[\w.-]+)/issues/(?P<number>\d+)(?:#issuecomment-(?P<comment>\d+))?")
SHOWN = re.compile(r"\b(?:shown by|source:) `?((?!https?:)[^\s`]+:\d+)", re.IGNORECASE)  # A line of the project that shows what no one with a say asked for.
SETTLE = ("Tell the user what changed. Where it alters a requirement, alter that in the brief; a report alters one only when the user confirms it. "
          "Then tie the plan to its issues again")
NEWS = "No requirement rests on the news: tell the user of it in a line each, and let it stop nothing"


def add_command(actions, invoke_command) -> None:
    keep = _issue_command.add_action(actions, "keep", "Tie each requirement of a plan's brief to the issue or comment it comes from.", ("issues.issue_source", "run"), invoke_command)
    keep.add_argument("--confirmed", nargs=2, action="append", default=[], metavar=("REQ", "WORDS"),
                      help="Requirements, with commas between, that no one with write access asked for, and the user's own words that confirm them.")
    changes = _issue_command.add_action(actions, "changes", "What changed in a plan's issues since then, and which requirements rest on it.", ("issues.issue_source", "run"), invoke_command)
    for action in (keep, changes):
        action.add_argument("--planning-dir", required=True)


def run(args: argparse.Namespace) -> int:
    folder, root = _storage.resolve_path(args.planning_dir), _storage.resolve_path(args.target_dir)
    if args.issues_action == "keep":
        confirmed = {req_id: words for ids, words in args.confirmed for req_id in re.split(r"[\s,]+", ids.strip())}
        return _issue_command.answer(lambda: keep(root, folder, confirmed), _keep_text)
    return _issue_command.answer(lambda: changes(root, folder), _changes_text)


# What GitHub holds now.

def _read(root: Path, name: str, number: int) -> dict[str, Any]:
    """An issue as the record holds it, with the whole text of every part."""
    place, about = _issue_reader.home(root, name)
    issue, parts = _issue_shelf.whole(root, place, about, number)
    return {"name": f"{about['nameWithOwner']}#{number}", "place": name, "number": number, "url": issue["url"], "title": _markdown.brief(issue["title"], 300),
            "private": about["visibility"] != "PUBLIC", **_mark(issue, issue["comment_count"]), "whole": len(issue["comments"]) == issue["comment_count"], "parts": parts,
            "digest": _issue_text.digest(json.dumps([issue["state"], *([part["url"], part["sha256"]] for part in parts)]))}


def _mark(issue: dict[str, Any], comments: int) -> dict[str, Any]:
    """What tells whether an issue moved: its time, which GitHub changes with every edit, and how many comments it has, as some may go."""
    around = _issue_reader.around(issue)
    return {"state": around["state"], "updated_at": issue["updatedAt"], "comments": comments, "pulls": around["pulls"]}


# Tying a plan to its issues.

def keep(root: Path, folder: Path, confirmed: dict[str, str]) -> dict[str, Any]:
    folder = _issue_record.holder(folder) or folder
    source = _brief_file(folder)
    requirements = _requirements(_storage.read_text(source))
    if unknown := sorted(confirmed.keys() - requirements.keys()):
        raise ValueError(f"{source.name} has no requirement {', '.join(unknown)}.")
    links = {req_id: list(LINK.finditer(said)) for req_id, said in requirements.items()}
    wanted = dict.fromkeys(_target(link) for found in links.values() for link in found)
    if not wanted:
        raise ValueError(f"No requirement in {source.name} names an issue: put the link of the issue or comment it comes from into each one's text.")
    issues = {target: _read(root, *target) for target in wanted}
    before = _issue_record.load(folder) if _storage.has_record(folder / _issue_record.RECORD) else None
    if before and (unseen := _unseen(before, issues.values())):
        raise ValueError(f"{', '.join(unseen)} changed and nobody has seen how: run `issues changes` first.")
    rows, open_questions = {}, []
    for req_id, said in requirements.items():
        told, missing = _named(links[req_id], issues)
        place, wording = SHOWN.search(said), _issue_text.digest(said)
        shown = {"at": place[1], "says": _issue_leads.in_project(root, place[1])} if place else None
        words = confirmed.get(req_id) or _still(before, req_id, wording)
        rows[req_id] = {"parts": [part["url"] for part in told], "confirmed": words, "shown_by": shown, "wording": wording}
        if missing:
            open_questions.append(f"{req_id} names a comment that is not there: {', '.join(missing)}")
        elif shown and not shown["says"]:
            open_questions.append(f"{req_id} names {shown['at']}, which is no line of the default branch")
        elif not (words or shown or any(part["counts"] for part in told)):
            open_questions.append(f"{req_id} rests only on a report, by " + ", ".join(dict.fromkeys(f"{part['by']} ({part['standing']})" for part in told)) if told
                                  else f"{req_id} names no issue or comment")
    if open_questions:
        raise ValueError("; ".join(open_questions) + ". Ask the user in one message which of these they want, take out the others, and pass their words with "
                         "--confirmed REQ \"WORDS\".")
    if (secret := [issue["name"] for issue in issues.values() if issue["private"]]) and (public := _carried_to(root, folder)):
        raise ValueError(f"{', '.join(secret)} is private, and Git would carry this plan to {public}, which may be public. Keep {folder} out of Git first, "
                         "with a line in .gitignore, and name the issue in no commit, branch or pull request.")
    into, used = _pulls_into(root), {url for row in rows.values() for url in row["parts"]}
    record = {"version": 1, "requirements": rows, "changed": None,
              "issues": [issue | {"closes": _closing(issue, into), "parts": _kept(issue["parts"], used)} for issue in issues.values()]}
    _issue_record.save(folder, record)
    return {"success": True, "record": str(folder / _issue_record.RECORD), "requirements": rows,
            "issues": [{key: issue[key] for key in ("name", "url", "title", "state", "private", "closes", "pulls")} for issue in record["issues"]]}


def _brief_file(folder: Path) -> Path:
    found = _projects.requirement_source(folder) or _artifacts.requirement_source_spec(folder) or folder / "spec.md"
    if not found.is_file():
        raise ValueError(f"{folder} holds no brief: write it there as spec.md, with the link of the issue or comment behind each requirement.")
    return found


def _requirements(text: str) -> dict[str, str]:
    """What the brief says of each requirement, with the links it names."""
    said: dict[str, list[str]] = {}
    for passage in _brief.passages(text):
        for req_id in sorted(passage.ids):
            said.setdefault(req_id, []).append(f"{passage.under} {passage.text}")
    return {req_id: "\n".join(rows) for req_id, rows in said.items()}


def _target(link: re.Match[str]) -> tuple[str, int]:
    return f"{link['host']}/{link['name']}".lower(), int(link["number"])


def _named(links: list[re.Match[str]], issues: dict[tuple[str, int], dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """The parts these links lead to, and the links that lead nowhere."""
    told, missing = {}, []
    for link in links:
        body, *comments = issues[_target(link)]["parts"]
        part = next((part for part in comments if part["url"].endswith(f"#issuecomment-{link['comment']}")), None) if link["comment"] else body
        if part:
            told[part["url"]] = part
        else:
            missing.append(link[0])
    return list(told.values()), missing


def _kept(parts: list[dict[str, Any]], used: set[str]) -> list[dict[str, Any]]:
    """What is saved of each part: whose it is and its hash, and its words only where a requirement rests on them."""
    return [{key: part[key] for key in ("url", "by", "standing", "counts", "at", "sha256", *(("text",) if part["url"] in used else ()))} for part in parts]


def _still(before: dict[str, Any] | None, req_id: str, wording: str) -> str | None:
    """What the user said earlier of this requirement, while it is worded as it was then."""
    row = before["requirements"].get(req_id) if before else None
    return row["confirmed"] if row and row["wording"] == wording else None


def _unseen(before: dict[str, Any], issues: Iterable[dict[str, Any]]) -> list[str]:
    seen = {issue["name"]: {issue["digest"], ((before["changed"] or {}).get("digests") or {}).get(issue["name"])} for issue in before["issues"]}
    return [issue["name"] for issue in issues if issue["name"] in seen and issue["digest"] not in seen[issue["name"]]]


# What may be said where.

def _pulls_into(root: Path) -> tuple[str, bool] | None:
    """The repository a pull request from here goes to, and whether it is private."""
    try:
        place = _pull_requests.repositories(root, None)[0]
    except ValueError:  # No remote points at GitHub.
        return None
    return "/".join(place[1:]), _issue_reader.private(place) is True


def _closing(issue: dict[str, Any], into: tuple[str, bool] | None) -> str | None:
    """The line that has a pull request close the issue; None where it would name a private issue in public."""
    name, _, number = issue["name"].partition("#")
    if into and name.lower() == into[0].lower():
        return f"Closes #{number}"
    return None if issue["private"] and not (into and into[1]) else f"Closes {issue['name']}"


def _carried_to(root: Path, folder: Path) -> str | None:
    """A repository that is not known to be private and that Git would carry this folder to."""
    try:
        top = _provenance.repo_root(folder)
    except ValueError:  # Git holds no plan outside a repository.
        return None
    if _provenance.git(top, "check-ignore", "-q", str(folder / _issue_record.RECORD), check=False) is not None:
        return None
    return next((name for name, private in _issue_reader.beside(top) if private is not True), None)


# Telling what changed since.

def changes(root: Path, folder: Path) -> dict[str, Any]:
    if (held := _issue_record.holder(folder)) is None:
        raise ValueError(f"The plan in {folder} is not tied to an issue: `issues keep` does that.")
    record = _issue_record.load(held)
    used = {url for row in record["requirements"].values() for url in row["parts"]}
    rows, news, digests = [], [], {}
    for name in dict.fromkeys(issue["place"] for issue in record["issues"]):
        issues = [issue for issue in record["issues"] if issue["place"] == name]
        place, _ = _issue_reader.home(root, name)
        marks = _issue_reader.several(place, "Marks", f"{_issue_reader.MOVES} comments {{ totalCount }}", [issue["number"] for issue in issues])
        for issue in issues:
            if issue["number"] not in marks:
                rows.append({"issue": issue["name"], "what": "is gone from GitHub, deleted or moved", "url": issue["url"], "requirements": _resting(record, issue["parts"])})
                continue
            mark = marks[issue["number"]]
            now = _mark(mark, mark["comments"]["totalCount"])
            found = list(_surroundings(issue, now))
            if (now["updated_at"], now["comments"]) != (issue["updated_at"], issue["comments"]):
                read = _read(root, name, issue["number"])
                digests[issue["name"]] = read["digest"]
                found += _compared(record, issue, read)
                if not any(map(_matters, found)):  # A label, a report nothing rests on, one's own merge: told once at most, and read once.
                    issue |= read | {"parts": _kept(read["parts"], used)}
            if any(map(_matters, found)):
                rows += found
            else:
                news += found
    record["changed"] = {"digests": digests, "says": [_says(row) for row in rows]} if rows else None
    _issue_record.save(held, record)
    return {"success": True, "changed": bool(rows), "issues": [issue["name"] for issue in record["issues"]], "changes": rows, "news": news,
            **({"next_action": SETTLE, "next_command": _issue_command.following(root, None, "keep", "--planning-dir", str(held))} if rows else {"next_action": NEWS} if news else {})}


def _matters(row: dict[str, Any]) -> bool:
    """Whether the user has to settle it before more is built: whatever a requirement rests on, and all that someone with a say wrote or did."""
    return bool(row["requirements"]) or row.get("counts", True)


def _resting(record: dict[str, Any], parts: Iterable[dict[str, Any]]) -> list[str]:
    """The requirements that rest on any of these parts."""
    urls = {part["url"] for part in parts}
    return [req_id for req_id, row in record["requirements"].items() if urls.intersection(row["parts"])]


def _surroundings(issue: dict[str, Any], now: dict[str, Any]) -> Iterator[dict[str, Any]]:
    built = now["state"] == "closed as completed" and any(pull["own"] and pull["state"] == "merged" for pull in now["pulls"])
    if now["state"] != issue["state"] and not built:  # The user's own merge closed it, which is no news.
        yield {"issue": issue["name"], "what": f"is {now['state']} now; it was {issue['state']}", "url": issue["url"], "requirements": []}
    for pull in now["pulls"]:
        if pull not in issue["pulls"] and not pull["own"]:
            yield {"issue": issue["name"], "what": "has a pull request that " + ("closed" if pull["state"] == "merged" else "would close") + f" it, {pull['name']} ({pull['state']})",
                   "url": pull["url"], "requirements": []}


def _compared(record: dict[str, Any], issue: dict[str, Any], read: dict[str, Any]) -> Iterator[dict[str, Any]]:
    kept, now = ({part["url"]: part for part in found["parts"]} for found in (issue, read))
    oldest = "" if read["whole"] else read["parts"][1]["at"]
    for url, part in kept.items():
        if url not in now and part["at"] >= oldest:  # An older one may only be beyond what was read.
            yield {"issue": issue["name"], "what": f"lost a comment by {part['by']}", "url": url, "standing": part["standing"], "counts": part["counts"], "was": part.get("text"),
                   "requirements": _resting(record, [part])}
    for url, part in now.items():
        row = {"issue": issue["name"], "url": url, "by": part["by"], "standing": part["standing"], "counts": part["counts"], "requirements": _resting(record, [part])}
        if url not in kept:
            yield row | {"what": f"has a new comment by {part['by']}", "now": _markdown.brief(part["text"], 1200)}
        elif part["sha256"] != kept[url]["sha256"]:
            was, new = _brief.excerpt([["", kept[url]["text"]]], [["", part["text"]]]) if "text" in kept[url] else (None, _markdown.brief(part["text"], 1200))
            yield row | {"what": f"has an edited {'text' if url == issue['url'] else 'comment'} by {part['by']}", "was": was, "now": new}


# What a person reads.

def _says(row: dict[str, Any]) -> str:
    ids = row["requirements"]
    return (f"{row['issue']} {row['what']}" + (f" ({row['standing']})" if "standing" in row else "") + ("" if row.get("counts", True) else ", a report")
            + (f"; {', '.join(ids)} rest{'s' if len(ids) == 1 else ''} on it" if ids else ""))


def _keep_text(report: dict[str, Any]) -> Iterator[str]:
    for issue in report["issues"]:
        yield f"{issue['name']} {issue['title']} ({issue['state']}, {'private' if issue['private'] else 'public'})"
        yield (f"  For the pull request, on a line of its own; it closes the issue once merged into the default branch: {issue['closes']}" if issue["closes"] else
               "  It is private: name it and repeat what it says in no commit, branch, test or public pull request, and close it by hand.")
        yield from (f"  Careful: {_issue_reader.closes(pull)} it already: {pull['url']}" for pull in issue["pulls"])
    for req_id, row in report["requirements"].items():
        shown = row["shown_by"]
        yield (f"{req_id}: {', '.join(row['parts']) or 'no issue'}" + (f", shown by {shown['at']} “{_markdown.brief(shown['says'], 160)}”" if shown else "")
               + (f", confirmed: {row['confirmed']}" if row["confirmed"] else ""))
    yield f"Saved in {report['record']}"


def _changes_text(report: dict[str, Any]) -> Iterator[str]:
    rows, news = report["changes"], report["news"]
    if not rows:
        yield f"Nothing changed in {', '.join(report['issues'])}" + (" that the plan rests on." if news else ".")
    if rows or news:
        yield _issue_text.NOTE
    for row in rows:
        yield from _row_text(row)
    if rows:
        yield f"{report['next_action']}: {report['next_command']}"
    if news:
        yield f"{NEWS}:"
    for row in news:
        yield from _row_text(row)


def _row_text(row: dict[str, Any]) -> Iterator[str]:
    yield f"{_says(row)}: {row['url']}"
    for when in ("was", "now"):
        if row.get(when):
            yield f"  {when}:"
            yield from _issue_text.quote(row[when], "  ")
