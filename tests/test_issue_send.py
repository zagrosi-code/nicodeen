"""What a build left open, and the only command that writes to GitHub: it shows first, and sends what was approved, once."""

import json
from pathlib import Path
import sys
import time

import pytest

from stand_in_github import forge, github, issues, repo  # noqa: F401
from test_compact_plan import SECTION, make_plan
from test_undo import git, write

SPEC = """# Orders out

## REQ-001: Export orders as CSV

One order a line.

## Out of scope

- PDF export, which nobody asked for yet.

## Known limits

Files above 2 GB are cut off.

## Open questions

None
"""
REPORT = """# User test

| Finding | Severity | Status |
|---|---|---|
| The button has no label for screen readers | high | open |
| A typo on the page | low | fixed |
"""


@pytest.fixture
def no_waiting(monkeypatch):
    """The waits between two writes, which take no time here. Shorter ones belong to the programs a test runs."""
    waits, sleep = [], time.sleep
    monkeypatch.setattr("time.sleep", lambda seconds: waits.append(seconds) if seconds >= 1 else sleep(seconds))
    return waits


@pytest.fixture
def send(github, issues, repo, no_waiting):
    """Show or send drafts: `approve=True` first reads their codes, as the user would."""
    def run(drafts, *args, approve=False, code=0, **how):
        path = repo / ".nicodeen/issues/drafts.json"  # Where the skill puts them, beside what is kept of the issues.
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(drafts), encoding="utf-8")
        codes = [draft["code"] for draft in issues("send", "--from", path, *args)["drafts"]] if approve else []
        return issues("send", "--from", path, *args, *(["--approve", *codes] if approve else []), code=code, **how)

    return run


OPEN = {"do": "open", "title": "Export skips cancelled orders", "body": "Steps:\n\n1. Cancel an order.\n2. Export.\n", "labels": ["bug"]}


# What a build left open.

def test_what_a_build_left_open_is_listed_with_its_place(github, issues, repo):
    plan = make_plan(repo / "docs/plan")
    write(plan, {"spec.md": SPEC, "implementation/user-test/report.md": REPORT, "implementation/nicodeen-progress.json": json.dumps({"events": [
        {"section": SECTION, "stage": "blocked", "reason": "The shop's API has no cancelled orders.", "evidence": None},
        {"section": SECTION, "stage": "review", "notes": "Whole-change rulings: opus: Fixed: the header. Deferred: the export reads every order at once."}]})})
    write(repo, {"src/orders.py": "def orders():\n    # TODO: read them page by page\n    return []\n"})
    report = issues("left", "--planning-dir", plan)
    found = {row["text"]: (row["kind"], row["where"]) for row in report["left"]}
    assert found["PDF export, which nobody asked for yet."] == ("Out of scope", "docs/plan/spec.md:9")
    assert found["Files above 2 GB are cut off."] == ("Known limits", "docs/plan/spec.md:13")
    [finding] = [text for text in found if "screen readers" in text]
    assert found[finding] == ("Open finding", "docs/plan/implementation/user-test/report.md:5") and not any("typo" in text for text in found)
    [ruling] = [text for text in found if "reads every order at once" in text]
    assert found[ruling][0] == "Review" and SECTION in found[ruling][1] and "Fixed: the header" not in ruling
    [undone] = [text for text in found if "page by page" in text]
    assert found[undone] == ("Unfinished line", "src/orders.py:2") and not any(text == "None" for text in found)
    text = issues("left", "--planning-dir", plan, text=True)
    assert "docs/plan/spec.md:13" in text and "issues send --from" in text and github.asked == []


def test_blocked_work_and_an_open_bug_are_left_too(forge, issues, repo, capsys):
    plan = make_plan(repo / "docs/plan")
    write(plan, {"implementation/nicodeen-progress.json": json.dumps({"events": [
        {"section": SECTION, "stage": "blocked", "reason": "The shop's API has no cancelled orders.", "evidence": None}]})})
    assert forge.entrypoint.main(["debug-record", "--planning-dir", str(plan), "--target-dir", str(repo), "--symptom", "Totals are off by one cent", "--",
                                  sys.executable, "-c", "raise SystemExit(1)"]) == 0
    capsys.readouterr()
    report = issues("left", "--planning-dir", plan)
    assert {"kind": "Blocked section", "where": f"docs/plan/sections/{SECTION}.md", "text": "The shop's API has no cancelled orders."} in report["left"]
    assert any(row["kind"] == "Unsolved bug" and "Totals are off by one cent" in row["text"] and row["where"] == "docs/plan/implementation/debug.json" for row in report["left"])


def test_nothing_left_says_so(issues, repo):
    plan = make_plan(repo / "docs/plan")
    assert issues("left", "--planning-dir", plan)["left"] == [] and "left nothing open" in issues("left", "--planning-dir", plan, text=True)
    assert "no-such-plan" in issues("left", "--planning-dir", repo / "no-such-plan", code=1)["error"]


# Shown first, sent once.

def test_nothing_is_sent_without_the_digest(github, issues, send, repo):
    report = send([OPEN])
    [draft] = report["drafts"]
    assert github.sent == [] and report["sent"] is False and report["public"] is True and draft["code"] in report["next_command"]
    text = send([OPEN], text=True)
    assert "Nothing has been sent" in text and "anyone can read" in text and "| 1. Cancel an order." in text and "labelled bug" in text and github.sent == []
    refused = send([OPEN], "--approve", "0123456789", code=1)
    assert "0123456789" in refused["error"] and "show" in refused["error"] and github.sent == []
    sent = send([OPEN], "--approve", draft["code"])
    assert sent["sent"] is True and sent["drafts"][0]["url"] == "https://github.com/acme/shop/issues/1"
    assert github.sent == [("POST", "repos/acme/shop/issues", {"title": OPEN["title"], "body": OPEN["body"], "labels": ["bug"]})]
    # The same word sends nothing twice, and none for a text that was changed after it was shown.
    again = send([OPEN], "--approve", draft["code"])
    assert len(github.sent) == 1 and again["drafts"][0]["already"] == "https://github.com/acme/shop/issues/1"
    assert send([OPEN | {"body": "Something else"}], "--approve", draft["code"], code=1) and len(github.sent) == 1


def test_only_what_was_approved_is_sent(github, send, no_waiting):
    issue = github.issue("acme/shop", 7, "Export does nothing", "mallory", "It does nothing.", "NONE", labels=["export"])
    github.issue("acme/shop", 3, "Export is broken", "ada")
    drafts = [OPEN, {"do": "comment", "issue": 7, "body": "Which browser do you use?"}, {"do": "label", "issue": 7, "add": ["bug"], "remove": ["export"]},
              {"do": "assign", "issue": 7, "to": ["ada"]}, {"do": "close", "issue": 7, "as": "duplicate", "of": 3}, {"do": "close", "issue": 3, "as": "not planned"}]
    codes = [draft["code"] for draft in send(drafts)["drafts"]]
    report = send(drafts, "--approve", codes[1], codes[2], codes[3], codes[4])
    assert [(method, path.removeprefix("repos/acme/shop/")) for method, path, _ in github.sent] == [
        ("POST", "issues/7/comments"), ("POST", "issues/7/labels"), ("DELETE", "issues/7/labels/export"), ("POST", "issues/7/assignees"), ("PATCH", "issues/7")]
    assert github.sent[-1][2] == {"state": "closed", "state_reason": "duplicate", "duplicate_issue_id": 9003}
    assert (issue["state"], issue["labels"], issue["assignees"]) == ("CLOSED", ["bug"], ["ada"]) and len(no_waiting) == 4
    assert [draft["approved"] for draft in report["drafts"]] == [False, True, True, True, True, False]
    text = send(drafts, text=True)
    assert "close #7 “Export does nothing” as a duplicate of #3 “Export is broken”" in text and text.count("Already there") == 4


def test_what_github_leaves_out_is_told(github, send, monkeypatch):
    github.drops = ("labels", "assignees")
    text = send([OPEN | {"assignees": ["ada"]}], approve=True, text=True)
    assert "https://github.com/acme/shop/issues/1" in text and "GitHub left out: label bug, assignee ada" in text


def test_a_failure_stops_and_the_rest_can_follow(github, send):
    github.issue("acme/shop", 7, "Export does nothing", "mallory")
    drafts = [OPEN, {"do": "comment", "issue": 7, "body": "Which browser?"}, {"do": "close", "issue": 7, "as": "completed"}]
    github.fails["repos/acme/shop/issues/7/comments"] = "check gh auth status, the network and rate limits"
    report = send(drafts, approve=True, code=1)
    assert len(github.sent) == 2 and report["drafts"][0]["url"] and "may have arrived" in report["error"] and "network" in report["error"]
    github.fails.clear()
    report = send(drafts, "--approve", *(draft["code"] for draft in report["drafts"]))
    assert [method for method, *_ in github.sent] == ["POST", "POST", "POST", "PATCH"] and report["drafts"][0]["already"]


# What may not be sent.

@pytest.mark.parametrize(("draft", "why"), [
    ({"do": "delete", "issue": 7}, "open, comment, label, assign or close"),
    ({"do": "open", "title": "No text"}, "body"),
    ({"do": "open", "title": "x" * 257, "body": "Too long a title."}, "256"),
    ({"do": "open", "title": "Two\nlines", "body": "A title is one line."}, "one line"),
    ({"do": "open", "title": "Label", "body": "Unknown label.", "labels": ["enhancment"]}, "no label enhancment"),
    ({"do": "open", "title": "Export does nothing", "body": "Same title."}, "#7 has this title"),
    ({"do": "comment", "issue": 99, "body": "There is no such issue."}, "no issue #99"),
    ({"do": "comment", "issue": 7, "body": " "}, "body"),
    ({"do": "close", "issue": 7, "as": "wontfix"}, "completed, not planned or duplicate"),
    ({"do": "close", "issue": 7, "as": "duplicate"}, "of"),
    ({"do": "comment", "issue": 7, "body": "It runs with the key ghp_" + "a1B2" * 9 + "."}, "looks like a secret"),
    ({"do": "comment", "issue": 7, "body": "Hidden\u200b text"}, "invisible"),
    ({"do": "assign", "issue": 7, "to": []}, "lists of names"),
    ({"do": "label", "issue": 7}, "lists of names"),
    ({"do": "label", "issue": "7", "add": ["bug"]}, "number of an issue"),
])
def test_a_draft_that_cannot_be_sent_is_refused(github, send, draft, why):
    github.issue("acme/shop", 7, "Export does nothing", "mallory")
    report = send([OPEN, draft], code=1)
    assert why in report["drafts"][1]["problems"][0] and report["drafts"][0]["problems"] == [] and "next_command" not in report
    assert "a1B2" not in json.dumps(report)
    assert send([OPEN, draft], "--approve", report["drafts"][0]["code"], code=1) and github.sent == []


def test_a_draft_names_no_folder_of_this_computer(send, monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home/ada")
    report = send([OPEN | {"body": f"See {tmp_path / 'home/ada/shop/orders.py'}"}], code=1)
    assert "home folder" in report["drafts"][0]["problems"][0]


def test_who_is_told_is_named(send):
    body = "Thanks @mallory and @acme/shop-team.\n\n```\nnpm i @types/node\n```\nWrite to a@b.example or `@me`."
    text = send([OPEN | {"body": body}], text=True)
    assert "It notifies @mallory, @acme/shop-team." in text


def test_few_at_a_time(send):
    drafts = [OPEN | {"title": f"Issue {number}"} for number in range(26)]
    assert "25" in send(drafts, code=1)["error"]
    assert "list" in send({"do": "open"}, code=1)["error"]


@pytest.mark.parametrize(("facts", "drafts", "why"), [
    ({"isArchived": True}, [OPEN], "archived"),
    ({"viewerPermission": "READ"}, [OPEN], "cannot label"),
    ({"viewerPermission": "READ"}, [{"do": "close", "issue": 7, "as": "completed"}], "cannot close"),
])
def test_what_this_account_may_not_do_is_said_first(github, send, facts, drafts, why):
    github.issue("acme/shop", 7, "Export does nothing", "mallory")
    github.repositories["acme/shop"].facts.update(facts)
    report = send(drafts, code=1)
    assert why in " ".join([report["error"], *(problem for draft in report.get("drafts", ()) for problem in draft["problems"])]) and github.sent == []


# Private stays private.

def test_nothing_goes_from_a_private_checkout_to_a_public_place(github, send, repo):
    github.add("acme/tools")
    github.repositories["acme/shop"].facts["visibility"] = "PRIVATE"
    assert send([OPEN])["public"] is False
    error = send([OPEN], "--repo", "acme/tools", code=1)["error"]
    assert "acme/shop" in error and "private" in error and "acme/tools" in error
    # One that cannot be read may be private.
    github.repositories["acme/shop"].facts["visibility"] = "PUBLIC"
    git(repo, "remote", "add", "old", "https://github.com/acme/gone.git")
    assert "acme/gone" in send([OPEN], code=1)["error"] and github.sent == []


@pytest.mark.parametrize("how", ["read", "list", "keep"])
def test_words_of_a_private_issue_stay_there(github, issues, send, repo, how):
    tracker = github.add("acme/tracker", visibility="PRIVATE")
    said = "Our biggest customer Globex loses every invoice that was made before the first of March."
    issue = github.issue("acme/tracker", 5, "Invoices are lost", "me", said, "OWNER")
    if how == "keep":
        (repo / ".gitignore").write_text("private/\n")
        plan = make_plan(repo / "private/plan")
        (plan / "spec.md").write_text(f"# Invoices\n\n## REQ-001: Keep invoices\n\nKeep them. Source: {issue['url']}\n")
        issues("keep", "--planning-dir", plan)
    else:
        issues(how, *([5] if how == "read" else []), "--repo", "acme/tracker")
    problems = send([OPEN | {"body": f"Reported like this: {said.lower()}"}, OPEN | {"title": "Other", "body": "See acme/tracker#5."}], code=1)["drafts"]
    assert "acme/tracker#5" in problems[0]["problems"][0] and "private" in problems[0]["problems"][0] and "acme/tracker" in problems[1]["problems"][0]
    assert send([OPEN | {"body": said}], "--repo", "acme/tracker")["drafts"][0]["problems"] == [] and tracker.issues.keys() == {5}
