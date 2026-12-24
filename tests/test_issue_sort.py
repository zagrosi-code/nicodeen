"""Sorting a tracker: what is read again, what shows a verdict, and the list that is ready to build."""

import json

import pytest

from stand_in_github import forge, github, issues, repo  # noqa: F401
from test_undo import git, write


@pytest.fixture
def tracker(github, repo):
    """Six open issues and a closed one; ada can write, mallory cannot."""
    github.repositories["acme/shop"].access["ada"] = "WRITE"
    github.issue("acme/shop", 1, "Export orders as CSV", "ada", "One order a line.")
    github.issue("acme/shop", 2, "Export button does nothing for empty orders", "mallory", "The export button does nothing when there are no orders.", "NONE")
    github.issue("acme/shop", 3, "Empty orders: export button does nothing", "bo", "Clicking the export button without orders does nothing at all.", "NONE")
    github.issue("acme/shop", 4, "Refuse an empty order", "ada", "An empty order must be refused.")
    github.issue("acme/shop", 5, "Rewrite billing", "ada", "- [x] invoices\n- [ ] refunds\n- [ ] taxes")
    github.issue("acme/shop", 6, "Raise prices", "ada", "By how much?")
    github.issue("acme/shop", 7, "Export orders as a CSV file", "zed", "", "NONE", state="CLOSED", stateReason="NOT_PLANNED")
    write(repo, {"tests/test_orders.py": "def test_an_empty_order_is_refused():\n    assert True\n"})
    git(repo, "commit", "-qam", "fix: refuse an empty order (#4)")
    return github


ADA = "https://github.com/acme/shop/issues/1"
READY = {"issue": 1, "pile": "ready", "goal": "Export orders as CSV", "done_when": [{"text": "the file has one line for each order", "from": ADA}]}
VERDICTS = [READY, {"issue": 2, "pile": "ask", "question": "Which browser is it?", "whom": "mallory"}, {"issue": 3, "pile": "same", "as": 2},
            {"issue": 4, "pile": "done", "shown_by": "tests/test_orders.py::test_an_empty_order_is_refused"},
            {"issue": 5, "pile": "large", "split": ["refunds", "taxes"]}, {"issue": 6, "pile": "person", "why": "prices are the owner's to set"}]


@pytest.fixture
def sort(issues, tmp_path):
    def run(verdicts, *args, **how):
        path = tmp_path / "verdicts.json"
        path.write_text(json.dumps(verdicts))
        return issues("sort", "--from", path, *args, **how)

    return run


def names(github):
    return [name if "numbers" not in asked else (name, asked["numbers"]) for name, asked in github.asked]


def test_only_what_moved_is_read_again(tracker, issues):
    report = issues("list")
    assert names(tracker) == ["Place", "Numbers", ("Issues", [6, 5, 4, 3, 2, 1]), "Access", "Closed"]
    assert (report["open"], report["listed"], report["read"], report["unsorted"]) == (6, 6, 6, 6) and [row["number"] for row in report["issues"]] == [6, 5, 4, 3, 2, 1]
    tracker.asked.clear()
    assert issues("list")["read"] == 0 and names(tracker) == ["Place", "Numbers"]
    tracker.asked.clear()
    tracker.comment("acme/shop", 2, "mallory", "Still so.")
    report = issues("list")
    assert report["read"] == 1 and names(tracker) == ["Place", "Numbers", ("Issues", [2]), "Closed"]
    assert report["issues"][0]["number"] == 2 and report["issues"][0]["parts"][-1]["text"] == "Still so."


def test_a_large_tracker_names_its_cap(github, issues, forge, monkeypatch):
    for number in range(1, 251):
        github.issue("acme/shop", number, f"Issue {number}", "ada", "x" * 3000, labels=["bug"] if number % 2 else [])
    text = issues("list", "--max", 120, text=True)
    assert "120 of 250 open issues, those updated last" in text and "--max 250" in text
    assert [name for name, _ in github.asked if name == "Numbers"] == ["Numbers"] * 2
    assert [asked["numbers"][0] for name, asked in github.asked if name == "Issues"] == [250, 225, 200, 175, 150]
    assert 20_000 < len(text) < 30_000 and "acme/shop#250 " in text and "acme/shop#131 " not in text and "issues sort --from" in text
    assert "125 of 125 open issues labelled bug" in issues("list", "--label", "bug", text=True)
    # A batch whose answer is too long is asked for in halves.
    github.issue("acme/shop", 251, "Long", "ada", "")
    github.issue("acme/shop", 252, "Longer", "ada", "")
    whole = github.gh

    def gh(host, *args, prompt=None):
        if sum("i252: issue(" in word and "i251: issue(" in word for word in args):
            raise forge.pull_requests.TooLong("long")
        return whole(host, *args, prompt=prompt)

    monkeypatch.setattr(forge.pull_requests, "_gh", gh)
    assert issues("list", "--max", 5)["read"] == 2


def test_each_issue_comes_with_leads(tracker, issues, repo):
    shop = tracker.repositories["acme/shop"]
    shop.issues[1].update(pulls=[tracker.pull("acme/shop", 50), tracker.pull("acme/shop", 49, "CLOSED")], assignees=["bo"])
    shop.issues[6]["blockedBy"] = [{"state": "OPEN", "url": "https://github.com/acme/shop/issues/5"}]
    tracker.comment("acme/shop", 2, "ada", "Which browser is it?", "MEMBER")
    rows = {row["number"]: row["leads"] for row in issues("list")["issues"]}
    commit = git(repo, "rev-parse", "--short", "HEAD").strip()
    assert "reads like #3 (open)" in rows[2] and "reads like #2 (open)" in rows[3] and "reads like #7 (closed as not planned)" in rows[1]
    assert f"commit {commit} on main names it: fix: refuse an empty order (#4)" in rows[4]
    assert "ada asked something there on 2026-12-01, and mallory has not answered" in rows[2]
    assert "1 of 3 boxes ticked" in rows[5] and rows[6] == []
    text = issues("list", text=True)
    for said in ("#50 (open) would close it", "Assigned to bo", "Blocked by #5", "It gives you no orders", "\n| By how much?"):
        assert said in text
    assert "is older than GitHub's" in text  # The stand-in's main is at a commit that this checkout does not have.


def test_leads_are_only_found_where_they_are(tracker, issues, repo):
    tracker.add("acme/tracker")
    tracker.issue("acme/tracker", 4, "Something else", "zed", "", "NONE")
    write(repo, {"README.md": "# Shop\n"})
    git(repo, "commit", "-qam", "docs: say less, see acme/tracker#4 and acme/other#4")
    [row] = issues("list", "--repo", "acme/tracker")["issues"]
    assert len(row["leads"]) == 1 and "say less" in row["leads"][0]
    assert not any("say less" in lead for row in issues("list")["issues"] for lead in row["leads"])


@pytest.mark.parametrize("verdict, why", [
    ({**READY, "issue": 99}, "is not on the list"), ({"issue": 1, "pile": "later"}, "ready, ask, same, done, large or person"), ({**READY, "gaol": "x"}, "gaol"),
    ({**READY, "done_when": []}, "done_when"), ({**READY, "goal": " "}, "goal"),
    ({**READY, "issue": 2, "done_when": [{"text": "t", "from": "https://github.com/acme/shop/issues/2"}]}, "a report, by mallory (no write access)"),
    ({**READY, "done_when": [{"text": "t", "from": "https://github.com/acme/shop/issues/1#issuecomment-5"}]}, "no such comment"),
    ({**READY, "done_when": [{"text": "t", "from": "README.md:99"}]}, "README.md:99"), ({**READY, "done_when": [{"text": "t", "from": "because"}]}, "because"),
    ({"issue": 2, "pile": "ask", "question": "Which browser? Which page?", "whom": "mallory"}, "one question"),
    ({"issue": 2, "pile": "ask", "question": "Tell more", "whom": "mallory"}, "one question"), ({"issue": 2, "pile": "ask", "question": "Which?"}, "whom"),
    ({"issue": 3, "pile": "same", "as": 3}, "itself"), ({"issue": 3, "pile": "same", "as": 88}, "#88"),
    ({"issue": 4, "pile": "done", "shown_by": "0123456789"}, "0123456789"), ({"issue": 4, "pile": "done", "shown_by": "src/orders.py"}, "test"),
    ({"issue": 4, "pile": "done", "shown_by": "tests/test_orders.py::test_nothing"}, "test_nothing"),
    ({"issue": 5, "pile": "large", "split": ["one"]}, "split"), ({"issue": 6, "pile": "person"}, "why")])
def test_a_verdict_needs_what_shows_it(tracker, issues, sort, verdict, why):
    issues("list")
    report = sort([verdict], code=1)
    assert why in report["refused"][0]["why"] and report["sorted"] == 0
    assert f"Not kept, #{verdict['issue']}: " in sort([verdict], code=1, text=True)


def test_a_ready_issue_is_nobody_elses(tracker, issues, sort):
    issue = tracker.repositories["acme/shop"].issues[1]
    issue["pulls"] = [tracker.pull("acme/shop", 50)]
    issues("list")
    assert "#50 (open) would close it" in sort([READY], code=1)["refused"][0]["why"]
    issue.update(pulls=[], assignees=["bo"])
    issues("list")
    assert "assigned to bo" in sort([READY], code=1)["refused"][0]["why"]
    issue.update(assignees=["bo", "me"])
    issues("list")
    assert sort([READY])["sorted"] == 1


def test_what_a_project_shows_or_the_user_says_carries_a_report(tracker, issues, sort, repo):
    issues("list")
    verdict = {"issue": 2, "pile": "ready", "goal": "Say that there is nothing to export",
               "done_when": [{"text": "the button says so", "from": "README.md:3"}, {"text": "and sends a mail", "from": "user: yes, a mail as well"}]}
    assert sort([verdict])["sorted"] == 1
    done = {"issue": 4, "pile": "done", "shown_by": git(repo, "rev-parse", "--short", "HEAD").strip()}
    assert sort([done])["sorted"] == 2
    assert f"is shown by {done['shown_by']} “fix: refuse an empty order (#4)”" in issues("sort", text=True)  # Anyone sees whether that fits.


def test_a_requirement_may_rest_on_a_comment_that_the_list_left_out(tracker, issues, sort):
    tracker.repositories["acme/shop"].facts["visibility"] = "PRIVATE"  # What is read there is kept, in the file the verdicts are in.
    for number in range(8):
        tracker.comment("acme/shop", 1, "ada", f"Column {number}, please.", "MEMBER")
    [first] = [row for row in issues("list")["issues"] if row["number"] == 1]
    assert [part["text"] for part in first["parts"][1:]] == [f"Column {number}, please." for number in range(3, 8)]
    done_when = [{"text": "column 0 is there", "from": "#issuecomment-101"}, {"text": "column 7 is there", "from": f"{ADA}#issuecomment-108"}]
    [row] = sort([{**READY, "done_when": done_when}])["piles"]["ready"]
    assert [item["from"] for item in row["done_when"]] == [f"{ADA}#issuecomment-101", f"{ADA}#issuecomment-108"]


def test_six_piles_and_what_is_left(tracker, issues, sort):
    issues("list")
    assert sort(VERDICTS[:1])["unsorted"] == [6, 5, 4, 3, 2]
    text = sort(VERDICTS[1:5], text=True)  # The piles are for the end: with each batch they would only cost.
    assert "5 sorted, 1 to go. Ready to build: 1. Needs an answer first: 1." in text and "Which browser" not in text and "issues list --pretty" in text
    text = issues("sort", text=True)
    assert "Not sorted yet: #6" in text
    text = sort(VERDICTS[5:], text=True)
    order = [text.index(pile) for pile in ("Ready to build", "Needs an answer first", "The same as another", "Already done", "Too large for one piece of work", "Not work for an agent")]
    assert order == sorted(order) and "Not sorted yet" not in text
    for said in ("#1 “Export orders as CSV”", "the file has one line for each order", "from mallory: Which browser is it?", "is the same as #2", "tests/test_orders.py::test_an_empty_order_is_refused",
                 "1. refunds", "prices are the owner's to set"):
        assert said in text
    assert issues("list")["issues"] == [] and tracker.sent == []


def test_a_verdict_falls_when_the_issue_changes(tracker, issues, sort):
    issues("list")
    sort(VERDICTS)
    shop = tracker.repositories["acme/shop"]
    tracker.edit(shop.issues[1], shop.issues[1], labels=["bug"])
    tracker.comment("acme/shop", 2, "me", "Which browser is it?", "OWNER")  # The question itself, asked there.
    report = issues("list")
    assert report["read"] == 2 and report["unsorted"] == 0
    tracker.comment("acme/shop", 2, "mallory", "Firefox.")
    tracker.edit(shop.issues[5], shop.issues[5], body="- [x] all")
    assert [row["number"] for row in issues("list")["issues"]] == [5, 2]


def test_two_issues_cannot_be_the_same_as_each_other(tracker, issues, sort):
    issues("list")
    report = sort([{"issue": 2, "pile": "same", "as": 3}, {"issue": 3, "pile": "same", "as": 2}], code=1)
    assert report["sorted"] == 1 and report["refused"][0]["issue"] == 3 and "comes back" in report["refused"][0]["why"]


def test_ready_issues_become_a_brief(forge, tracker, issues, sort, repo):
    issues("list")
    second = {"issue": 2, "pile": "ready", "goal": "Say that there is nothing to export", "done_when": [
        {"text": "the button says so", "from": "README.md:3"}, {"text": "and sends a mail", "from": "user: yes, a mail as well"}]}
    extra = [{"issue": number, "pile": "ready", "goal": f"Goal {number}", "done_when": [{"text": "t", "from": f"https://github.com/acme/shop/issues/{number}"}]} for number in (4, 5, 6)]
    sort([second, *extra, READY])
    shop = tracker.repositories["acme/shop"]
    shop.issues[2]["blockedBy"] = [{"state": "OPEN", "url": ADA}]
    shop.issues[6]["blockedBy"] = [{"state": "OPEN", "url": "https://github.com/acme/shop/issues/3"}]
    tracker.edit(shop.issues[4], shop.issues[4], state="CLOSED", stateReason="COMPLETED")
    tracker.comment("acme/shop", 5, "ada", "Not now.", "MEMBER")
    brief = repo / "docs/plan/requirements.md"
    report = issues("ready", "--brief", brief)
    assert [row["issue"] for row in report["ready"]] == [1, 2] and report["ready"][1]["after"] == [1]  # What another waits for goes first.
    assert report["ready"][0]["done_when"] == [{"id": "REQ-1-1", "text": "the file has one line for each order", "from": ADA}]
    assert {row["issue"]: row["why"] for row in report["dropped"]} == {4: "it is closed as completed", 5: "it changed since it was sorted", 6: "it waits for #3, which is open and not ready"}
    text = brief.read_text(encoding="utf-8")
    assert "## Issue 1: Export orders as CSV" in text and "### REQ-2-1\n\nDone when the button says so. Source: https://github.com/acme/shop/issues/2, shown by README.md:3" in text
    assert "Export button does nothing" not in text  # A stranger's title is no goal.
    assert "already exists" in issues("ready", "--brief", brief, code=1)["error"]
    # The brief names its sources the way `keep` checks them.
    assert report["next_command"].endswith(forge.output.pretty_command(["--confirmed", "REQ-2-2", "yes, a mail as well"]))
    kept = issues("keep", "--planning-dir", brief.parent, "--confirmed", "REQ-2-2", "yes, a mail as well")["requirements"]
    assert kept["REQ-2-1"]["shown_by"] == "README.md:3" and kept["REQ-2-2"]["confirmed"] == "yes, a mail as well" and kept["REQ-1-1"]["parts"] == [ADA]
    write(repo, {"docs/plan/requirements.md": text.replace("README.md:3", "README.md:33")})
    assert "README.md:33" in issues("keep", "--planning-dir", brief.parent, "--confirmed", "REQ-2-2", "yes, a mail as well", code=1)["error"]


def test_nothing_listed_yet_says_what_to_run(github, issues):
    for action in ("sort", "ready"):
        assert "issues list" in issues(action, code=1)["error"]
