"""Ask GitHub about issues through the user's own `gh`: where they are kept, one thread, and who may write. Queries only."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import suppress
import json
from pathlib import Path
import re
from typing import Any

from ..changes import provenance as _provenance
from ..core import git_files as _git_files
from ..pull_requests import pull_requests as _pull_requests

Place = tuple[str, str, str]  # Host, owner and name.
REFERENCE = re.compile(r"(?:https?://(?P<host>[\w.-]+)/(?P<path>[\w.-]+/[\w.-]+)/(?:issues|pull)/|(?:(?P<name>[\w.-]+/[\w.-]+(?:/[\w.-]+)?)?#)?)(?P<number>\d+)(?:[?#/]\S*)?")
ELSEWHERE = re.compile(r"(?!file:)(?:\w[\w+.-]*://(?:[^/@]*@)?([^/:]+)|(?:[^/@:]*@)?([^/:@]{2,}):)")  # The server in an address; one letter is a drive.
GONE = re.compile(r"an Issue with the number of (\d+)")
WRITES = ("ADMIN", "MAINTAIN", "WRITE")
PAGES = 5  # Of a hundred comments each: the newest ones of a longer thread.
ASKED = 25_000  # Characters of one query: it is a word of a command, which Windows takes up to 32,767 characters of.
NEWER = "blockedBy(first: 10) { nodes { state url } } subIssuesSummary { total completed } duplicateOf { url }"  # Older servers have none of these.
SAID = "body createdAt lastEditedAt viewerDidAuthor authorAssociation author { __typename login } editor { login }"
MOVES = """number url state stateReason updatedAt assignees(first: 10) { nodes { login isViewer } }
  closedByPullRequestsReferences(first: 10, includeClosedPrs: true) { nodes { state isDraft url viewerDidAuthor } } NEWER"""
FACTS = f"{MOVES} title {SAID} labels(first: 100) {{ nodes {{ name }} }} reactions {{ totalCount }}"
COMMENTS = f"totalCount pageInfo {{ hasPreviousPage startCursor }} nodes {{ url {SAID} isMinimized minimizedReason }}"
PLACE = """query Place($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  nameWithOwner visibility isArchived hasIssuesEnabled viewerPermission defaultBranchRef { name target { oid } } parent { nameWithOwner } } }"""
THREAD = f"""query Thread($owner: String!, $name: String!, $number: Int!, $before: String) {{ repository(owner: $owner, name: $name) {{
  issueOrPullRequest(number: $number) {{ __typename ... on PullRequest {{ closingIssuesReferences(first: 10) {{ nodes {{ number }} }} }}
  ... on Issue {{ {FACTS} comments(last: 100, before: $before) {{ {COMMENTS} }} }} }} }} }}"""
MERGES = """query Merges($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
  pullRequests(states: MERGED, last: 100) { nodes { mergedBy { login } } } } }"""


def named(reference: str, repository: str | None) -> tuple[str | None, int]:
    """The repository and number behind `42`, `#42`, `OWNER/NAME#42` or a link."""
    if (match := REFERENCE.fullmatch(reference)) is None:
        raise ValueError(f"Give the issue as a number, as OWNER/NAME#NUMBER or as its link, not {reference!r}.")
    name = f"{match['host']}/{match['path']}" if match["host"] else match["name"]
    if name and repository and not f"/{name}".lower().endswith(f"/{repository}".lower()):
        raise ValueError(f"{reference} is not in {repository}.")
    return name or repository, int(match["number"])


def look(root: Path, place: Place) -> dict[str, Any]:
    """What GitHub says about a repository, and what this checkout knows of it: the remote that is it, if one is, and the default branch
    as it was fetched last. Where no remote is it, that is GitHub's newest commit if it is here, as in a fork, or else another remote's branch."""
    about = _pull_requests._query(place, PLACE)
    remotes = [name for (name, way), other in _pull_requests._remotes(root).items() if way == "fetch" and "/".join(other).lower() == "/".join(place).lower()]
    own = [*(f"refs/remotes/{name}/{branch['name']}" for name in remotes), branch["target"]["oid"]] if (branch := about["defaultBranchRef"]) else []
    return about | {"remote": next(iter(remotes), None), "trunk": _git_files.first_ref(root, (*own, *_git_files.DEFAULT_REFS))}


def home(root: Path, name: str | None) -> tuple[Place, dict[str, Any]]:
    """The repository that keeps the issues, and what is known about it: a fork without any leaves them to its parent. `here` says that
    this checkout is one of it, whose commits name its issues by their bare numbers."""
    place = _pull_requests.repositories(root, name)[0]
    about = look(root, place)
    if about["parent"] and not about["hasIssuesEnabled"]:
        place = (place[0], *about["parent"]["nameWithOwner"].split("/"))
        about = look(root, place)
    if not about["hasIssuesEnabled"]:
        raise ValueError(f"Issues are turned off in {about['nameWithOwner']}. Name the repository that keeps them with --repo OWNER/NAME.")
    return place, about | {"here": name is None or about["remote"] is not None}


def ask(place: Place, query: str, **variables: str | int) -> dict[str, Any]:
    """A server older than one field refuses the whole query, so it is then asked without the newest fields."""
    try:
        return _pull_requests._query(place, query.replace("NEWER", NEWER), **variables)
    except ValueError as exc:
        if "doesn't exist on type" not in str(exc):
            raise
        return _pull_requests._query(place, query.replace("NEWER", ""), **variables)


def thread(place: Place, number: int) -> dict[str, Any]:
    """An issue with its newest comments, oldest first."""
    try:
        issue = ask(place, THREAD, number=number)["issueOrPullRequest"]
    except ValueError as exc:
        if "Could not resolve to an issue" in str(exc):
            raise ValueError(f"{'/'.join(place[1:])} has no issue {number} that this account can read.") from exc
        raise
    if issue["__typename"] == "PullRequest":
        closes = ", ".join(f"#{row['number']}" for row in issue["closingIssuesReferences"]["nodes"])
        raise ValueError(f"#{number} is a pull request: read it with `pr status {number} --repo {'/'.join(place)}`." + (f" It closes {closes}." if closes else ""))
    page = issue["comments"]
    comments, count = page["nodes"], page["totalCount"]
    for _ in range(PAGES - 1):
        if not page["pageInfo"]["hasPreviousPage"]:
            break
        page = ask(place, THREAD, number=number, before=page["pageInfo"]["startCursor"])["issueOrPullRequest"]["comments"]
        comments = page["nodes"] + comments
    return issue | {"comments": comments, "comment_count": count}


def several(place: Place, name: str, fields: str, numbers: list[int]) -> dict[int, dict[str, Any]]:
    """The same fields of many issues, without those that are gone. A query that would be too long is split, and one whose answer is, asked in halves."""
    if not numbers:
        return {}
    most = max(1, ASKED // (len(fields) + len(NEWER) + 50))
    if len(numbers) > most:
        return several(place, name, fields, numbers[:most]) | several(place, name, fields, numbers[most:])
    rows = " ".join(f"i{number}: issue(number: {number}) {{ {fields} }}" for number in numbers)
    try:
        answer = ask(place, f"query {name}($owner: String!, $name: String!) {{ repository(owner: $owner, name: $name) {{ {rows} }} }}")
        return {number: answer[f"i{number}"] for number in numbers}
    except _pull_requests.TooLong:
        if len(numbers) == 1:
            raise
        half = len(numbers) // 2
        return several(place, name, fields, numbers[:half]) | several(place, name, fields, numbers[half:])
    except ValueError as exc:
        gone = {int(number) for number in GONE.findall(str(exc))}
        if gone.isdisjoint(numbers):
            raise
        return several(place, name, fields, [number for number in numbers if number not in gone])


def private(place: Place) -> bool | None:
    """Whether a repository is private; None where this account cannot tell."""
    try:
        return _pull_requests._query(place, PLACE)["visibility"] != "PUBLIC"
    except ValueError:
        return None


def beside(root: Path, place: Place | None = None) -> Iterator[tuple[str, bool | None]]:
    """The repositories that this checkout is pulled from or pushed to, but for that one, and whether each is private: None where nobody can
    tell, as of one that is not on GitHub. A folder of this computer is no such place."""
    found: dict[Place | str, str] = {}
    for url in re.findall(r"^\S+\t(\S+) \((?:fetch|push)\)", _provenance.git(root, "remote", "-v", check=False) or "", re.MULTILINE):
        if other := _pull_requests._place(url):
            found[other] = "/".join(other[1:] if other[0] == "github.com" else other)
        elif server := ELSEWHERE.match(url):
            found[server[0]] = f"a repository at {server[1] or server[2]}"
    return ((name, private(other) if isinstance(other, tuple) else None) for other, name in found.items() if other != place)


def writers(place: Place, about: dict[str, Any], said: Iterable[dict[str, Any]]) -> dict[str, bool]:
    """Whether those who wrote or changed these texts may write to the repository, where that decides something and can be told: only an account
    that may write itself is shown it, and to any other a recent merge shows it."""
    names = {name for row in said for name in (login(row["author"]) if row["authorAssociation"] in ("MEMBER", "COLLABORATOR") else None,
                                               login(row["editor"]) if login(row["editor"]) != login(row["author"]) else None) if name}
    if not names:
        return {}
    if about["viewerPermission"] in WRITES:
        with suppress(ValueError):  # A token may lack the right to read them.
            return _access(place, sorted(names))
    merged = {login(pull["mergedBy"]) for pull in _pull_requests._query(place, MERGES)["pullRequests"]["nodes"]}
    return {name: True for name in names & merged}


def _access(place: Place, names: list[str]) -> dict[str, bool]:
    found = {}
    for some in (names[start:start + 50] for start in range(0, len(names), 50)):
        rows = " ".join(f"p{at}: collaborators(query: {json.dumps(name)}, first: 100) {{ edges {{ permission node {{ login }} }} }}" for at, name in enumerate(some))
        answer = _pull_requests._query(place, f"query Access($owner: String!, $name: String!) {{ repository(owner: $owner, name: $name) {{ {rows} }} }}")
        found |= {name: any(edge["node"]["login"] == name and edge["permission"] in WRITES for edge in answer[f"p{at}"]["edges"]) for at, name in enumerate(some)}
    return found


# What the answers mean.

def login(person: dict[str, Any] | None) -> str | None:
    return person["login"] if person else None


def state(issue: dict[str, Any]) -> str:
    reason = (issue["stateReason"] or "").lower().replace("_", " ")
    return issue["state"].lower() + (f" as {reason}" if issue["state"] == "CLOSED" and reason else "")


def short(url: str, beside: str) -> str:
    """An issue or pull request as `#50`, or as `acme/docs#50` where it is in another repository than the one beside it."""
    *_, owner, name, _, number = url.split("/")
    return f"#{number}" if beside.split("/")[3:5] == [owner, name] else f"{owner}/{name}#{number}"


def pulls(issue: dict[str, Any]) -> list[dict[str, Any]]:
    """The pull requests that close it, or would, without those that were turned down."""
    return [{"name": short(pull["url"], issue["url"]), "state": "draft" if pull["isDraft"] and pull["state"] == "OPEN" else pull["state"].lower(),
             "url": pull["url"], "own": pull["viewerDidAuthor"]} for pull in issue["closedByPullRequestsReferences"]["nodes"] if pull["state"] != "CLOSED"]


def around(issue: dict[str, Any]) -> dict[str, Any]:
    """What stands around an issue, and may change without a word in it."""
    other, whose = issue.get("duplicateOf"), {person["login"]: person["isViewer"] for person in issue["assignees"]["nodes"]}
    return {"state": state(issue), "assigned": list(whose), "taken_by": [] if any(whose.values()) else list(whose), "pulls": pulls(issue),
            "blocked_by": [short(row["url"], issue["url"]) for row in (issue.get("blockedBy") or {"nodes": []})["nodes"] if row["state"] == "OPEN"],
            "duplicate_of": short(other["url"], issue["url"]) if other else None, "sub_issues": issue.get("subIssuesSummary") or {"total": 0, "completed": 0}}


def closes(pull: dict[str, Any]) -> str:
    return f"{pull['name']} ({pull['state']}) {'closed' if pull['state'] == 'merged' else 'would close'}"

