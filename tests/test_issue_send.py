"""What a build left open, and the only command that writes to GitHub: it shows first, and sends what was approved, once."""

import io
import json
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
    assert "docs/plan/spec.md:13" in text and "issues send" in text and "--from DRAFTS.json" in text and github.asked == []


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


def test_what_could_not_be_looked_through_is_said(forge, issues, repo, monkeypatch):
    plan = make_plan(repo / "docs/plan")

    def broken(root):
        raise ValueError("fatal: bad object")

    monkeypatch.setattr(forge.leftovers, "scan", broken)
    assert "Unfinished lines were not looked for: fatal: bad object" in issues("left", "--planning-dir", plan, text=True)


def test_nothing_left_says_so(issues, repo):
    plan = make_plan(repo / "docs/plan")
    assert issues("left", "--planning-dir", plan)["left"] == [] and "left nothing open" in issues("left", "--planning-dir", plan, text=True)
    assert "no-such-plan" in issues("left", "--planning-dir", repo / "no-such-plan", code=1)["error"]


# Shown first, sent once.

def test_nothing_is_sent_without_the_digest(github, issues, send, repo):
    report = send([OPEN])
    [draft] = report["drafts"]
    assert github.sent == [] and report["sent"] is False and report["visibility"] == "PUBLIC" and "--approve CODES" in report["next_command"] and f"--target-dir {repo}" in report["next_command"]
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


def test_one_yes_sends_once(forge, github, issues, send, repo):
    [draft] = send([OPEN], approve=True)["drafts"]
    github.repositories["acme/shop"].issues[1].update(state="CLOSED", stateReason="NOT_PLANNED")  # So that no open issue has its title.
    text = send([OPEN], "--approve", draft["code"], text=True)
    assert "Sent before: https://github.com/acme/shop/issues/1" in text and len(github.sent) == 1
    [again] = send([OPEN])["drafts"]
    assert again["code"] != draft["code"] and send([OPEN], "--approve", again["code"])["sent"] is True and len(github.sent) == 2
    # The same draft twice in a file has one code, so one yes would send both.
    report = send([OPEN | {"title": "Twice"}, OPEN | {"title": "Twice"}], code=1)
    assert "the same as draft 1" in report["drafts"][1]["problems"][0]
    # Another run that is at it already sends it, and this one does not.
    two = OPEN | {"title": "Two at once"}
    [row] = send([two])["drafts"]
    forge.issue_shelf.shelf(repo, ("github.com", "acme", "shop")).change(lambda kept: kept["sent"].update({row["code"]: ""}))
    text = send([two], "--approve", row["code"], text=True)
    assert "GitHub's answer never came" in text and len(github.sent) == 2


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
    assert len(github.sent) == 2 and report["sent"] is True and report["drafts"][0]["url"] and "may have arrived" in report["error"] and "network" in report["error"]
    github.fails.clear()
    codes = [draft["code"] for draft in report["drafts"]]
    report = send(drafts, "--approve", *codes)
    assert [method for method, *_ in github.sent] == ["POST", "POST", "PATCH"] and report["drafts"][0]["already"]  # Nobody knows whether the comment arrived, so it takes a new yes.
    assert send(drafts, "--approve", report["drafts"][1]["code"])["sent"] is True and github.sent[-1][2] == {"body": "Which browser?"}
    # What GitHub refused has not arrived: the same yes still holds.
    late = OPEN | {"title": "Later"}
    github.fails["repos/acme/shop/issues"] = "gh: Validation Failed (HTTP 422)"
    report = send([late], approve=True, code=1)
    assert report["sent"] is False and "HTTP 422" in report["error"] and "may have arrived" not in report["error"]
    github.fails.clear()
    assert send([late], "--approve", report["drafts"][0]["code"])["sent"] is True
    # An answer that is lost says nothing about whether it arrived.
    last = OPEN | {"title": "Last"}
    github.fails["repos/acme/shop/issues"] = "unexpected end of JSON input"
    [code] = [draft["code"] for draft in send([last])["drafts"]]
    text = send([last], "--approve", code, code=1, text=True)
    assert "may have arrived" in text and "Nothing has been sent" not in text


def test_what_github_refuses_was_not_sent(forge, github, send, monkeypatch):
    """However long its answer is, and also where `gh` never asked: the yes still holds."""
    [code] = [draft["code"] for draft in send([OPEN])["drafts"]]
    answers = iter([(1, "gh: Validation Failed" + " and so on" * 40 + " (HTTP 422)"), (4, "please run: gh auth login"), (1, "gh: Bad credentials (HTTP 401)")])

    def refuse(host, *args, prompt=None):
        if "--method" not in args:
            return github.gh(host, *args, prompt=prompt)
        monkeypatch.setattr(forge.pull_requests._child_process, "execute", lambda *args, **options: dict(zip(("returncode", "stderr"), next(answers)), stdout=""))
        with monkeypatch.context() as patch:
            patch.setattr(forge.pull_requests.shutil, "which", lambda name: "/bin/gh")
            return github.real(host, *args, prompt=prompt)

    monkeypatch.setattr(forge.pull_requests, "_gh", refuse)
    for _ in range(3):
        report = send([OPEN], "--approve", code, code=1)
        assert report["sent"] is False and "may have arrived" not in report["error"] and report["drafts"][0]["code"] == code


def test_a_repository_goes_by_its_new_name(github, send):
    """GitHub sends a write under the old one on, which `gh` does not follow."""
    github.repositories["acme/store"] = github.repositories["acme/shop"]
    github.repositories["acme/shop"].facts["nameWithOwner"] = "acme/store"
    send([OPEN], approve=True)
    assert [path for _, path, _ in github.sent] == ["repos/acme/store/issues"]


def test_a_label_that_is_off_already_does_not_stop_the_rest(github, send):
    issue = github.issue("acme/shop", 7, "Export does nothing", "mallory", labels=["bug", "export"])
    draft, last = {"do": "label", "issue": 7, "remove": ["bug", "export"]}, "repos/acme/shop/issues/7/labels/export"
    github.fails[last] = "gh: You have exceeded a secondary rate limit (HTTP 403)"
    [row] = send([draft], approve=True, code=1)["drafts"]
    github.fails.clear()
    assert send([draft], "--approve", row["code"])["sent"] is True and issue["labels"] == []
    assert [path for _, path, _ in github.sent].count(last) == 2 and len(github.sent) == 3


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
    ({"do": ["open"], "title": "A list", "body": "No word."}, "open, comment, label, assign or close"),
])
def test_a_draft_that_cannot_be_sent_is_refused(github, send, draft, why):
    github.issue("acme/shop", 7, "Export does nothing", "mallory")
    report = send([OPEN, draft], code=1)
    assert why in report["drafts"][1]["problems"][0] and report["drafts"][0]["problems"] == [] and "next_command" not in report
    assert "a1B2" not in json.dumps(report)
    assert send([OPEN, draft], "--approve", report["drafts"][0]["code"], code=1) and github.sent == []


@pytest.mark.parametrize(("home", "own"), [
    ("/Users/ada", ["/Users/ada/shop/orders.py", "C:\\Users\\ada\\shop", "/c/Users/ada/shop", "/mnt/c/Users/ada/shop", "/System/Volumes/Data/Users/ada", "file:///Users/ada/shop"]),
    ("/home/ada", ["/home/ada/shop", "/var/home/ada/shop"]), ("/var/home/ada", ["/home/ada/shop", "/var/home/ada/shop"])])
def test_a_draft_names_no_folder_of_the_user(send, monkeypatch, home, own):
    """That of somebody else may be what the issue is about, so it is only pointed at."""
    monkeypatch.setattr("os.path.expanduser", lambda path: path.replace("~", home, 1))
    others = ["/Users/runner/work/shop", "/Users/adam-smith/shop", "/home/ci/shop", "/root/shop", "D:\\Users\\bo\\shop"]
    fine = ["app/root.tsx and the route /users/42", "https://shop.example/home/ada-lovelace"]
    report = send([OPEN | {"title": f"In {number}", "body": f"See {place}."} for number, place in enumerate([*own, *others, *fine])], code=1)
    said = [(bool(draft["problems"]), [note for note in draft["notes"] if "somebody's computer" in note]) for draft in report["drafts"]]
    assert all(problem for problem, _ in said[:len(own)]) and not any(problem for problem, _ in said[len(own):])
    assert [notes for _, notes in said[len(own):]] == [[f"It names {place}: see that this is no folder on somebody's computer."] for place in others] + [[]] * len(fine)


def test_who_is_told_is_named(send):
    body = "Thanks @mallory and @acme/shop-team.\n\n```\nnpm i @types/node\n```\nWrite to a@b.example or `@me`."
    text = send([OPEN | {"body": body}], text=True)
    assert "It notifies @mallory, @acme/shop-team." in text


def test_who_follows_an_issue_is_told_too(github, send):
    github.issue("acme/shop", 7, "Export does nothing", "mallory")
    github.issue("acme/shop", 8, "Ours", "me")
    text = send([{"do": "comment", "issue": 7, "body": "Which browser?"}, {"do": "close", "issue": 8, "as": "completed"}], text=True)
    assert "It notifies those who follow #7, such as mallory, who opened it." in text and "It notifies those who follow #8.\n" in text


def test_few_at_a_time(send):
    drafts = [OPEN | {"title": f"Issue {number}"} for number in range(26)]
    assert "25" in send(drafts, code=1)["error"]
    assert "list" in send({"do": "open"}, code=1)["error"]


def test_a_file_that_is_no_json_is_named(github, issues, repo):
    write(repo, {"drafts.json": "[{'do': 'open'}]"})
    assert "drafts.json is not valid JSON" in issues("send", "--from", repo / "drafts.json", code=1)["error"]


def test_standard_input_is_read_as_utf_8(issues, monkeypatch):
    raw = io.BytesIO(json.dumps([OPEN | {"title": "Café"}], ensure_ascii=False).encode())
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(raw, encoding="cp1252"))  # What Windows reads it as.
    assert "“Café”" in issues("send", "--from", "-")["drafts"][0]["says"]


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
    [seen] = send([OPEN])["drafts"]
    assert "acme/shop is private: those who can open it can read" in send([OPEN], text=True)
    github.repositories["acme/shop"].facts["visibility"] = "INTERNAL"
    assert "acme/shop is internal: everyone in its enterprise can read" in send([OPEN], text=True)
    # A yes for one place is none for another, nor for the same place once others can read it.
    for place, visibility in (("acme/shop", "PUBLIC"), ("acme/other", "PRIVATE")):
        github.add(place, visibility=visibility)
        assert seen["code"] in send([OPEN], "--repo", place, "--approve", seen["code"], code=1)["error"] and github.sent == []
    github.repositories["acme/shop"].facts["visibility"] = "PRIVATE"
    error = send([OPEN], "--repo", "acme/tools", code=1)["error"]
    assert "acme/shop" in error and "private" in error and "acme/tools" in error
    # Neither does it from one that is not on GitHub, which may be private; an address on this computer is no place at all.
    git(repo, "remote", "set-url", "origin", "git@gitlab.example:acme/web/shop.git")
    assert "a repository at gitlab.example" in send([OPEN], "--repo", "acme/tools", code=1)["error"]
    git(repo, "remote", "set-url", "origin", "git@codeberg.example:acme/shop.git")
    assert "belongs to codeberg.example/acme/shop, which is private or cannot be read, and acme/tools is public" in send([OPEN], "--repo", "acme/tools", code=1)["error"]
    git(repo, "remote", "set-url", "origin", str(repo.parent / "backup.git"))
    assert send([OPEN | {"labels": []}], "--repo", "acme/tools")["visibility"] == "PUBLIC"
    git(repo, "remote", "set-url", "origin", "https://github.com/acme/shop.git")
    # One that cannot be read may be private.
    github.repositories["acme/shop"].facts["visibility"] = "PUBLIC"
    git(repo, "remote", "add", "old", "https://github.com/acme/gone.git")
    assert "acme/gone" in send([OPEN], code=1)["error"] and github.sent == []


def test_a_comment_sent_from_here_is_no_news(github, issues, send, repo):
    """The user said yes to it, so it stops neither the plan that waits for its answer nor a new one."""
    issue = github.issue("acme/shop", 42, "Export", "me", "Export orders as CSV.", "OWNER")
    plan = make_plan(repo / "docs/plan")
    (plan / "spec.md").write_text(f"# Export\n\n## REQ-001: Export\n\nOne line for each order. Source: {issue['url']}\n")
    issues("read", 42)
    send([{"do": "comment", "issue": 42, "body": "With a header line?"}], approve=True)
    issues("keep", "--planning-dir", plan)
    send([{"do": "comment", "issue": 42, "body": "Semicolons or commas?"}], approve=True)
    report = issues("changes", "--planning-dir", plan)
    assert not report["changed"] and report["news"] == [] and len(issue["comments"]) == 2
    github.edit(issue, issue["comments"][0], body="With a footer?")  # On GitHub, so that nobody here knows of it.
    [row] = issues("changes", "--planning-dir", plan)["changes"]
    assert row["what"] == "has an edited comment by me" and row["now"] == "With a footer?"
    issues("keep", "--planning-dir", plan)
    github.comment("acme/shop", 42, "me", "Commas.", "OWNER")  # Written on GitHub, where nobody here saw it.
    [row] = issues("changes", "--planning-dir", plan)["changes"]
    assert row["what"] == "has a new comment by me" and row["now"] == "Commas."


def test_a_repository_is_named_only_where_it_is_public(github, send):
    github.add("acme/ops", visibility="PRIVATE")
    github.add("acme/ops-docs")
    bodies = ["Waits for acme/ops#7.", "Waits for https://github.com/acme/ops/pull/7.", "See acme/gone#1.", "See https://github.com/acme/ops.", "Clone git@github.com:acme/ops.git first.",
              "See acme/ops-docs#1, acme/shop#2, https://gitlab.example/acme/ops/issues/3, https://github.com/acme/ops-docs and https://github.com/orgs/acme/discussions/1."]
    report = send([OPEN | {"title": f"Issue {number}", "body": body} for number, body in enumerate(bodies)], code=1)
    named = [" ".join(draft["problems"]) for draft in report["drafts"]]
    assert ["names acme/ops, which is private or cannot be read" in said for said in named] == [True, True, False, True, True, False] and "acme/gone" in named[2] and named[5] == ""
    github.repositories["acme/shop"].facts["visibility"] = "PRIVATE"
    assert send([OPEN | {"body": bodies[0]}])["drafts"][0]["problems"] == []


@pytest.mark.parametrize("how", ["read", "list", "changes", "another tree", "hidden"])
@pytest.mark.parametrize("said", ["Our biggest customer Globex loses every invoice that was made before the first of March.", "最大の顧客であるグロベックス社は三月一日より前に作成された請求書をすべて失います"])
def test_words_of_a_private_issue_stay_there(github, issues, send, repo, how, said):
    tracker = github.add("acme/tracker", visibility="PRIVATE")
    issue = github.issue("acme/tracker", 5, "Invoices are lost", "me", f"Lost.\n<!-- {said} -->" if how == "hidden" else said, "OWNER")
    if how == "changes":  # Only what it says by now is what gets out.
        issue["body"] = "Some are lost."
        (repo / ".gitignore").write_text("private/\n")
        plan = make_plan(repo / "private/plan")
        (plan / "spec.md").write_text(f"# Invoices\n\n## REQ-001: Keep invoices\n\nKeep them. Source: {issue['url']}\n")
        issues("read", 5, "--repo", "acme/tracker")
        issues("keep", "--planning-dir", plan)
        github.edit(issue, issue, body=said)
        issues("changes", "--planning-dir", plan)
    elif how == "another tree":
        git(repo, "worktree", "add", "-q", str(repo.parent / "other"))
        issues("read", 5, "--repo", "acme/tracker", at=repo.parent / "other")
    else:
        issues("list" if how == "list" else "read", *(["5"] if how != "list" else []), "--repo", "acme/tracker")
    problems = send([OPEN | {"body": f"Reported like this: {said.lower()}"}, OPEN | {"title": "Other", "body": "See acme/tracker#5."}], code=1)["drafts"]
    assert "acme/tracker#5" in problems[0]["problems"][0] and "private" in problems[0]["problems"][0] and "acme/tracker" in problems[1]["problems"][0]
    assert send([OPEN | {"body": said}], "--repo", "acme/tracker")["drafts"][0]["problems"] == [] and tracker.issues.keys() == {5}
    assert send([OPEN | {"body": "See the package acme/tracker-client."}])["drafts"][0]["problems"] == []  # Another name that starts alike.
    tracker.facts["visibility"] = "PUBLIC"  # Then everyone can read it.
    assert send([OPEN | {"body": f"{said} See acme/tracker#5."}])["drafts"][0]["problems"] == []


def test_a_private_repository_may_have_a_public_namesake(github, issues, send):
    """The company's own server keeps the private issues, and GitHub the public ones."""
    shop, said = github.repositories["acme/shop"], "Our biggest customer Globex loses every invoice that was made in March."
    shop.facts["visibility"] = "PRIVATE"
    github.issue("acme/shop", 5, "Invoices are lost", "me", said, "OWNER")
    issues("read", "https://ghe.example/acme/shop/issues/5")
    shop.facts["visibility"] = "PUBLIC"
    assert "repeats acme/shop#5, which is private" in send([OPEN | {"body": said}], code=1)["drafts"][0]["problems"][0]


def test_a_few_words_in_common_are_no_copy(github, issues, send):
    github.add("acme/tracker", visibility="PRIVATE")
    for number, title in enumerate(("Login fails", "登录失败", "Export orders as CSV for the shop"), 1):
        github.issue("acme/tracker", number, title, "me", "", "OWNER")
    issues("list", "--repo", "acme/tracker")
    assert send([OPEN | {"title": "Login fails: 登录失败, and we export orders as CSV"}])["drafts"][0]["problems"] == []
