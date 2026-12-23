"""A pull request before review and after: what the text claims, what the project asks, and what GitHub says blocks it."""

import json
import shutil
import subprocess

import pytest

from forge_test_helpers import SCRIPT, run_raw
from runtime_support import load_runtime
from test_undo import git, write

CONTRIBUTING = """# Contributing

Thanks for helping. We read every patch, and it
must link an issue. Please keep one thing per pull request.

- Every change needs a changelog entry, so please add one.
- Commits must be signed off (DCO).
- AI help is welcome. Disclose the tool
  you used in the description.

```bash
you must never quote this test
```
"""


@pytest.fixture
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def repo(tmp_path):
    root = (tmp_path / "app").resolve()
    write(root, {"src/app.py": "def load(path):\n    return path.read_text()\n", "tests/test_app.py": "def test_load():\n    assert load\n",
                 "package.json": '{"dependencies": {"react": "19"}}\n', ".github/pull_request_template.md": "## Why\n\n<!-- # Not this -->\n## How to test\n"})
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    return root


def commit(root, files, message="change", *options):
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-qm", message, *options)


def branch(root, files, message="change", *options):
    git(root, "switch", "-qc", "side")
    commit(root, files, message, *options)


def ready(repo, *args, body=None, code=0):
    if body is not None:
        text = repo.parent / "body.md"
        text.write_text(body, encoding="utf-8")
        args = (*args, "--body-file", str(text))
    run = run_raw("pr", "ready", "--target-dir", str(repo), *args)
    assert run.returncode == code, run.stdout + run.stderr
    return json.loads(run.stdout) if "--pretty" not in args else run.stdout


def kinds(report):
    return [problem["kind"] for problem in report["problems"]]


GOOD = "## Why\nEmpty files crash `load()` in `src/app.py`.\n\n## How to test\nRun `pytest tests/test_app.py`.\n"
CHANGE = {"src/app.py": "def load(path):\n    return path.read_text() or None\n", "tests/test_app.py": "def test_load():\n    assert load\n    assert 1\n"}


def test_a_clear_text_about_a_tested_change_has_nothing_to_settle(repo):
    branch(repo, CHANGE)
    report = ready(repo, body=GOOD)
    assert report["problems"] == [] and report["leftovers"] == [] and report["lines"] == {"code": 2, "tests": 1} and report["checked"] is None


def test_the_projects_rules_are_quoted_whole_with_their_place(repo):
    commit(repo, {"CONTRIBUTING.md": CONTRIBUTING})
    branch(repo, CHANGE)
    report = ready(repo, body=GOOD)
    assert [(rule["about"], rule["line"], rule["text"]) for rule in report["rules"]["rules"]] == [
        ("ai", 8, "AI help is welcome."), ("ai", 8, "Disclose the tool you used in the description."),
        ("changelog", 6, "Every change needs a changelog entry, so please add one."),
        ("issue", 3, "We read every patch, and it must link an issue."),
        ("sign-off", 7, "Commits must be signed off (DCO)."),
        ("scope", 4, "Please keep one thing per pull request.")]
    assert kinds(report) == ["no-changelog", "no-sign-off", "no-issue"]
    assert report["problems"][0]["where"] == "CONTRIBUTING.md:6"
    commit(repo, {"CHANGELOG.md": "- load\n"}, "log\n\nSigned-off-by: T <t@example.com>")
    git(repo, "commit", "--amend", "-qm", "log", "-m", "Signed-off-by: T <t@example.com>")
    assert kinds(ready(repo, body=GOOD + "Fixes #12\n")) == ["no-sign-off"]


@pytest.mark.parametrize("line,kind", [
    ("It also fixes `src/missing.py`.", "no-such-file"), ("See `package.json`.", "untouched-file"), ("Calls `loadEverything()`.", "no-such-name"),
    ("All tests pass.", "claim"), ("No breaking changes.", "claim"), ("Tested locally on a Mac.", "claim"),
    ("A comprehensive and robust solution.", "vague"), ("Signed-off-by: A <a@example.com>", "signature"),
    ("Generated with Claude Code", "signature"), ("- [x] I read the guide", "ticked-box"), ("word " * 700, "long")])
def test_what_the_text_says_is_held_against_the_change(repo, line, kind):
    branch(repo, CHANGE)
    assert kinds(ready(repo, body=f"{GOOD}\n{line}\n")) == [kind]


def test_a_text_without_the_template_and_an_empty_one(repo):
    branch(repo, CHANGE)
    [problem] = ready(repo, body="It fixes a crash.")["problems"]
    assert problem["kind"] == "template" and "why, how to test" in problem["text"]
    git(repo, "switch", "-q", "main")
    git(repo, "rm", "-q", ".github/pull_request_template.md")
    git(repo, "commit", "-qm", "no template")
    git(repo, "switch", "-qc", "other")
    commit(repo, CHANGE)
    assert kinds(ready(repo, body="\n")) == ["no-text"] and kinds(ready(repo)) == []


def test_what_the_text_leaves_out(repo):
    branch(repo, {**CHANGE, "package.json": '{"dependencies": {"left-pad": "1", "react": "19"}}\n', "db/migrations/001.sql": "create table a (b int);\n",
                  ".github/workflows/ci.yml": "on: push\n"})
    git(repo, "rm", "-q", "src/app.py")
    git(repo, "commit", "-qm", "drop")
    report = ready(repo, body=GOOD)
    said = [problem["text"] for problem in report["problems"] if problem["kind"] == "unsaid"]
    assert report["dependencies"] == ["left-pad"] and [text.split(",")[0] for text in said] == [
        "The change adds the dependency left-pad", "The change touches a database migration", "The change touches a CI workflow", "The change deletes 1 file"]
    assert not [kind for kind in kinds(ready(repo, body=GOOD + "Adds left-pad and a migration, removes the loader and its CI step.")) if kind == "unsaid"]


def test_the_branch_itself(repo):
    branch(repo, {"src/app.py": "# As requested\ndef load(path):\n    return path\n", "src/big.py": "".join(f"value_{n} = {n}\n" for n in range(500))})
    git(repo, "switch", "-q", "main")
    commit(repo, {"src/app.py": "def load(path):\n    return path.read_bytes()\n"})
    git(repo, "switch", "-q", "side")
    write(repo, {"notes.txt": "x"})
    report = ready(repo)
    assert kinds(report) == ["conflict", "uncommitted", "no-tests", "large"] and "src/app.py" in report["problems"][0]["text"]
    assert [lead["kind"] for lead in report["leftovers"]] == ["chat-note"]
    text = ready(repo, "--pretty")
    assert "To settle" in text and "Left behind" in text and "[chat-note] src/app.py:1" in text


def test_weaker_tests_and_a_new_test_that_skips_a_platform(repo):
    branch(repo, {"tests/test_app.py": "import pytest\n\n@pytest.mark.skip\ndef test_load():\n    assert load\n",
                  "tests/test_new.py": "import pytest\n\n@pytest.mark.skipif(1, reason='windows')\ndef test_new():\n    assert load\n"})
    [problem] = ready(repo)["problems"]
    assert problem["kind"] == "weaker-tests" and problem["where"] == "tests/test_app.py:3"


def test_a_round_of_fixes_keeps_what_reviewers_saw(repo):
    branch(repo, {**CHANGE, "src/extra.py": "a = 1\n", "src/kept.py": "b = 1\n"})
    seen = git(repo, "rev-parse", "HEAD").strip()
    commit(repo, {"src/extra.py": "\n"})
    git(repo, "rm", "-q", "src/kept.py")
    git(repo, "commit", "-qm", "clear the finding")
    assert [(problem["kind"], problem["where"]) for problem in ready(repo, "--since", seen)["problems"]] == [("lost", "src/kept.py"), ("lost", "src/extra.py")]
    git(repo, "commit", "--amend", "-qm", "again")
    git(repo, "reset", "-q", "--soft", "main")
    git(repo, "commit", "-qm", "squashed")
    assert kinds(ready(repo, "--since", seen)) == ["rewritten"]
    assert "names no commit" in ready(repo, "--since", "nowhere", code=1)["error"]


def test_a_finish_check_that_passed_on_these_files_backs_the_claim(repo, forge):
    branch(repo, CHANGE)
    body = GOOD + "\nAll tests pass.\n"
    store = forge.undo.open_store(repo)
    record = store.folder / f"check-{store.key}.json"
    record.write_text(json.dumps({"version": 1, "commands": ["npm test"], "tree": "x", "passed": "2026-12-23T01:00:00Z",
                                  "passed_tree": forge.finish_check._present(store)}))
    report = ready(repo, body=body)
    assert report["checked"] == {"commands": ["npm test"], "passed": "2026-12-23T01:00:00Z"} and report["problems"] == []
    commit(repo, {"README.md": "words\n"})
    assert ready(repo, body=body)["checked"]
    commit(repo, {"src/app.py": "load = 1\n"})
    assert ready(repo, body=body)["checked"] is None


def test_nothing_to_check(repo):
    assert "Nothing is committed here" in ready(repo, code=1)["error"]


# GitHub.

def pull(number, **changes):
    row = {"number": number, "title": f"Change {number}", "url": f"https://github.com/acme/app/pull/{number}", "state": "OPEN", "isDraft": False,
           "mergeable": "MERGEABLE", "reviewDecision": "REVIEW_REQUIRED", "headRefName": "side", "headRefOid": "a" * 40, "baseRefName": "main",
           "author": {"login": "ana"}, "createdAt": f"2026-12-{number:02}T00:00:00Z", "updatedAt": "2026-12-20T00:00:00Z", "additions": 10,
           "deletions": 2, "changedFiles": 1, "bodyText": "It fixes a crash when the file is empty, seen in production.",
           "files": {"nodes": [{"path": "src/app.py", "additions": 10, "deletions": 2, "changeType": "MODIFIED"},
                               {"path": "tests/test_app.py", "additions": 1, "deletions": 0, "changeType": "MODIFIED"}]},
           "closingIssuesReferences": {"totalCount": 1}, "reviewThreads": {"totalCount": 0, "nodes": []},
           "comments": {"totalCount": 0, "nodes": []}, "reviews": {"totalCount": 0, "nodes": []},
           "commits": {"nodes": [{"commit": {"oid": "a" * 40, "statusCheckRollup": None}}]}}
    return row | changes


def checks(*items, state="FAILURE", beyond=0):
    """A head commit's checks, each a name, its conclusion or None while it runs, the job and perhaps the workflow; GitHub counts `beyond` more."""
    nodes = [{"__typename": "CheckRun", "name": name, "status": "COMPLETED" if conclusion else "IN_PROGRESS", "conclusion": conclusion,
              "detailsUrl": f"https://github.com/acme/app/actions/runs/1/job/{job}", "databaseId": job,
              "checkSuite": {"app": {"name": "GitHub Actions"}, "workflowRun": {"event": "push", "workflow": {"name": (*workflow, "CI")[0]}}}}
             for name, conclusion, job, *workflow in items]
    nodes.append({"__typename": "StatusContext", "context": "deploy", "state": "SUCCESS", "targetUrl": None})
    return {"nodes": [{"commit": {"oid": "a" * 40, "statusCheckRollup": {"state": state, "contexts": {"totalCount": len(nodes) + beyond, "nodes": nodes}}}}]}


def words(text, by="ana", url="https://github.com/acme/app/pull/7#r1"):
    return {"author": {"__typename": "User", "login": by}, "body": text, "createdAt": "2026-12-20T10:00:00Z", "url": url}


def thread(text="Why?", **changes):
    return {"id": "T1", "isResolved": False, "isOutdated": False, "path": "src/app.py", "line": 2, "originalLine": 2,
            "comments": {"totalCount": 1, "nodes": [words(text)]}} | changes


@pytest.fixture
def github(forge, repo, monkeypatch, capsys):
    """Answers in GitHub's place, and what was asked."""
    asked = []

    def answer(pulls=(), found=(), log="", beyond=0):
        def gh(host, *args):
            asked.append((host, args))
            if args[1] != "graphql":
                return log
            query = next(word for word in args if word.startswith("query="))
            rows = {"totalCount": len(pulls) + beyond, "nodes": list(pulls)} if "states: OPEN" in query else {"nodes": list(found)}
            data = {"pullRequest": pulls[0] if pulls else None} if "pullRequest(number: $number)" in query else {"pullRequests": rows}
            return json.dumps({"data": {"repository": data}})
        monkeypatch.setattr(forge.pull_requests, "_gh", gh)

    def run(*args, code=0):
        capsys.readouterr()
        assert forge.entrypoint.main(["pr", *args, "--target-dir", str(repo)]) == code
        return capsys.readouterr().out if "--pretty" in args else json.loads(capsys.readouterr().out)

    git(repo, "remote", "add", "origin", "git@github.com:fork/app.git")
    git(repo, "remote", "add", "upstream", "https://github.com/acme/app")
    run.answer, run.asked = answer, asked
    return run


def test_status_names_what_blocks_the_pull_request(github, repo):
    robot = {"author": {"__typename": "Bot", "login": "robot"}, "body": "This loses the error. " + "x" * 3000, "createdAt": "2026-12-20", "url": "u"}
    told = thread(isOutdated=True, line=None, originalLine=7, comments={"totalCount": 1, "nodes": [robot]})
    github.answer([pull(7, mergeable="CONFLICTING", reviewDecision="CHANGES_REQUESTED", commits=checks(("test", "FAILURE", 5), ("test", "SUCCESS", 4), ("lint", None, 6)),
                        reviewThreads={"totalCount": 2, "nodes": [told, told | {"isResolved": True}]},
                        reviews={"totalCount": 2, "nodes": [{**robot, "state": "CHANGES_REQUESTED", "commit": {"oid": "b" * 40}, "submittedAt": "2026-12-19", "createdAt": None},
                                                            {**robot, "state": "COMMENTED", "body": "", "commit": None}]})],
                  log="2026-12-20T00:00:00.1Z start\n2026-12-20T00:00:00.1Z E   assert 1 == 2\n2026-12-20T00:00:00.1Z ##[error]Process exited 1\n2026-12-20T00:00:00.1Z cleanup\n")
    report = github("status", "7", "--logs")
    assert report["blocked_by"] == ["conflicts with the base", "1 failing check", "1 open review thread", "changes requested", "1 check(s) still running"]
    assert report["checks"]["failed"][0]["log"] == "start\nE   assert 1 == 2\n##[error]Process exited 1" and report["checks"]["passed"] == 1
    [open_thread] = report["threads"]
    assert (open_thread["line"], open_thread["outdated"], open_thread["comments"][0]["bot"]) == (7, True, True)
    assert len(open_thread["comments"][0]["text"]) == 2001 and [(review["state"], review["on_head"]) for review in report["reviews"]] == [("changes_requested", False)]
    assert report["here"] is False and github.asked[0][0] == "github.com" and "owner=acme" in github.asked[0][1]
    assert all("mutation" not in word for _, args in github.asked for word in args)


def test_status_prints_all_that_people_said_and_where(github, repo):
    git(repo, "switch", "-qc", "side")
    head = git(repo, "rev-parse", "HEAD").strip()
    review = {**words("The migration drops a column.", "lea", "https://github.com/acme/app/pull/7#review-9"), "state": "COMMENTED", "submittedAt": "2026-12-20T10:00:00Z", "commit": {"oid": "b" * 40}}
    comment = words("Please cover partial refunds.", "sam", "https://github.com/acme/app/pull/7#issue-3")
    talk = thread(comments={"totalCount": 40, "nodes": [words("Fees come back too?"), words("They do\nnot.", "ben")]})
    github.answer([pull(7, headRefOid=head, reviewDecision=None, reviewThreads={"totalCount": 101, "nodes": [talk] + [thread(isResolved=True)] * 99},
                        reviews={"totalCount": 33, "nodes": [review] * 30}, comments={"totalCount": 31, "nodes": [comment] * 30})])
    text = github("status", "7", "--pretty")
    for part in ("https://github.com/acme/app/pull/7\nside into main, open\n", f"Head commit {head}, which is checked out here\n", "src/app.py:2\n  ana, 2026-12-20 https://github.com/acme/app/pull/7#r1\n    Fees come back too?\n",
                 "    They do\n    not.\n  38 more in this thread, not read.\n", "Review\n  lea commented, on an earlier commit, 2026-12-20 https://github.com/acme/app/pull/7#review-9\n    The migration drops a column.\n",
                 "Comment\n  sam, 2026-12-20 https://github.com/acme/app/pull/7#issue-3\n    Please cover partial refunds.\n", "Not read: 1 review thread, older than the 100 read.\n",
                 "Not read: 3 reviews, older than the 30 read.\n", "Not read: 1 comment, older than the 30 read.\n", "Blocked by: 1 open review thread\n"):
        assert part in text, part
    commit(repo, {"src/app.py": "load = 1\n"})
    report = github("status", "7")
    assert report["here"] is False and report["not_read"] == ["1 review thread, older than the 100 read", "3 reviews, older than the 30 read", "1 comment, older than the 30 read"]
    assert f"while {git(repo, 'rev-parse', 'HEAD')[:12]} is checked out here" in github("status", "7", "--pretty")


def test_a_very_long_talk_is_cut_with_a_word(github):
    github.answer([pull(7, comments={"totalCount": 30, "nodes": [words("word " * 700)] * 30}, reviewThreads={"totalCount": 9, "nodes": [thread("word " * 700)] * 9})])
    text = github("status", "7", "--pretty")
    assert len(text) < 70_000 and "10 more threads, reviews and comments are not shown here: leave out --pretty, or read them on GitHub." in text


@pytest.mark.parametrize("items,options,failed,blocked", [
    ([("test", "FAILURE", 5), ("test", "SUCCESS", 9, "Docs")], {}, ["CI / test (push)"], "1 failing check"),  # Two workflows may name a job alike.
    ([("test", "FAILURE", 5), ("test", "SUCCESS", 9)], {}, [], None), ([("test", "SUCCESS", 5), ("test", "FAILURE", 9)], {}, ["CI / test (push)"], "1 failing check"),
    ([("lint", "SUCCESS", 1)], {"beyond": 40}, [], "a failing check that GitHub did not list"), ([("lint", "SUCCESS", 1)], {"beyond": 40, "state": "SUCCESS"}, [], None)])
def test_no_failing_check_is_hidden_by_another(github, items, options, failed, blocked):
    github.answer([pull(7, reviewDecision=None, commits=checks(*items, **options))])
    report = github("status", "7")
    assert [check["name"] for check in report["checks"]["failed"]] == failed and report["blocked_by"] == ([blocked] if blocked else [])
    assert report["not_read"] == ([f"{options['beyond']} checks beyond the 100 that GitHub listed"] if "beyond" in options else [])
    assert github("queue")["pulls"][0]["pile"] == ("waiting for the author" if blocked else "quick read")


def test_only_the_first_logs_are_read_and_the_report_says_so(github):
    github.answer([pull(7, commits=checks(*((f"part {number}", "FAILURE", number) for number in range(1, 6))))], log="2026-12-20T00:00:00.1Z broken\n")
    text = github("status", "7", "--logs", "--pretty")
    assert text.count("\n  broken\n") == 3 and "Not read: the logs of 2 failing checks, which only the links show.\n" in text
    assert "Not read" not in github("status", "7", "--pretty")


def test_what_github_sends_is_cleaned_before_it_is_shown(github):
    key, clear = "sk_" + "live_" + "a1B2" * 6, "\x1b[2K\x1b[1A"
    # The key stands where a comment is cut, and another where the log is.
    github.answer([pull(7, title=f"Pay {clear}\u202egnp.exe", commits=checks(("test", "FAILURE", 5)), reviewThreads={"totalCount": 1, "nodes": [thread("x" * 1990 + f" {key} {clear}hidden")]},
                        comments={"totalCount": 1, "nodes": [words(f"It is {key}{clear}")]})], log=f"2026-12-20T00:00:00.1Z {key} \x1b[31mred\x1b[0m\n" + "y" * 2990 + "\n##[error]Process exited 1\n")
    for text in (github("status", "7", "--logs", "--pretty"), json.dumps(github("status", "7", "--logs")), github("queue", "--pretty"), json.dumps(github("queue"))):
        assert "Pay" in text and not [word for word in (key, key[:12], "\x1b", "\\u001b", "\u202e", "\\u202e") if word in text]
    assert "It is [REDACTED]" in github("status", "7", "--pretty")


def test_only_a_log_may_be_cut_short(forge, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/gh")
    monkeypatch.setattr(forge.child_process, "execute", lambda *args, **options: {"returncode": 0, "stdout": "the end", "stderr": "", "stdout_truncated": True})
    assert forge.pull_requests._gh("github.com", "api", "repos/a/b/actions/jobs/1/logs") == "the end"
    with pytest.raises(ValueError, match="longer than this command reads"):
        forge.pull_requests._gh("github.com", "api", "graphql", "-f", "query=x")


def test_status_finds_the_branchs_own_pull_request(github, repo):
    git(repo, "switch", "-qc", "side")
    github.answer([pull(9)], found=[{"number": 3, "state": "MERGED", "headRefOid": "c"}, {"number": 9, "state": "OPEN", "headRefOid": "a"}])
    assert github("status")["blocked_by"] == ["review required"] and "number=9" in github.asked[-1][1]
    github.answer([], found=[])
    assert "No pull request comes from the branch side" in github("status", code=1)["error"]
    git(repo, "switch", "-q", "--detach")
    assert "give the pull request's number" in github("status", code=1)["error"]


def test_queue_sorts_by_who_acts_next_and_what_a_mistake_would_cost(github):
    risky = [{"path": "src/auth/session.py", "additions": 9, "deletions": 0, "changeType": "MODIFIED"},
             {"path": "tests/test_old.py", "additions": 0, "deletions": 9, "changeType": "DELETED"}]
    github.answer([pull(1, isDraft=True), pull(2, commits=checks(("test", "FAILURE", 1))), pull(3, files={"nodes": risky}), pull(4), pull(5, bodyText="fix"),
                   pull(6, reviewThreads={"totalCount": 1, "nodes": [{"isResolved": False}]}), pull(8, files={"nodes": [{"path": "README.md", "additions": 900, "deletions": 0, "changeType": "MODIFIED"}]})])
    report = github("queue", "--repo", "acme/app")
    assert [(row["number"], row["pile"]) for row in report["pulls"]] == [
        (3, "read closely"), (4, "quick read"), (8, "quick read"), (5, "ask the author first"), (1, "waiting for the author"),
        (2, "waiting for the author"), (6, "waiting for the author")]
    first = report["pulls"][0]
    assert first["why"] == ["sign-in or permissions", "deleted tests"] and first["look_at"] == ["src/auth/session.py"]
    assert report["pulls"][1]["same_files_as"] == [1, 2, 5, 6]


def test_queue_says_what_it_did_not_read(github):
    rust = {"path": "src/lib.rs", "additions": 9, "deletions": 0, "changeType": "MODIFIED"}
    github.answer([pull(1, files={"nodes": [rust]}), pull(2, changedFiles=130), pull(3, reviewThreads={"totalCount": 70, "nodes": [{"isResolved": True}] * 50})])
    assert [(row["number"], row["pile"], row["why"]) for row in github("queue")["pulls"]] == [
        (2, "read closely", ["128 files not read"]), (3, "read closely", ["20 older threads not read"]), (1, "quick read", [])]
    logins = {"nodes": [{**rust, "path": f"src/auth/{name}.go"} for name in "abcdefg"]}
    github.answer([pull(number, files=logins, changedFiles=7) for number in range(1, 9)] + [pull(9, files={"nodes": [{**rust, "path": "src/one.rs"}]}), pull(10, files={"nodes": [{**rust, "path": "src/one.rs"}]})],
                  beyond=87)
    text = github("queue", "--pretty")
    assert text.startswith("acme/app: 97 open; the 10 oldest are sorted here, and the 87 newer were not read\n") and "    changes files that #10 changes too\n" in text
    assert "    look at src/auth/a.go, src/auth/b.go, src/auth/c.go, src/auth/d.go, src/auth/e.go and 2 more; changes files that #2, #3, #4, #5, #6 and 2 more change too\n" in text


@pytest.mark.parametrize("url,place", [
    ("https://github.com/acme/app.git", ("github.com", "acme", "app")), ("ssh://git@github.com:22/acme/app", ("github.com", "acme", "app")),
    ("https://token@ghe.acme.com/team/app.js/", ("ghe.acme.com", "team", "app.js")), ("/srv/git/app.git", None)])
def test_repositories_come_from_remotes(forge, repo, url, place):
    git(repo, "remote", "add", "origin", url)
    if place:
        assert forge.pull_requests.repositories(repo, None) == [place]
    else:
        with pytest.raises(ValueError, match="No remote here"):
            forge.pull_requests.repositories(repo, None)
    for name in ("acme", "acme/..", "a/b/c/d", "acme/app;rm"):
        with pytest.raises(ValueError, match="OWNER/NAME"):
            forge.pull_requests.repositories(repo, name)


def test_github_that_does_not_answer(forge, github, repo, monkeypatch):
    monkeypatch.setattr(forge.pull_requests, "_gh", lambda *args: json.dumps({"data": {"repository": None}}))
    assert "that this account can read" in github("queue", code=1)["error"]
    monkeypatch.setattr(forge.pull_requests, "_gh", lambda *args: json.dumps({"data": {"repository": {"pullRequests": {}}}}))
    assert "not what this version" in github("queue", code=1)["error"]
    monkeypatch.undo()
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(ValueError, match="needs the GitHub CLI"):
        forge.pull_requests._gh("github.com", "api")
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/gh")
    monkeypatch.setattr(forge.child_process, "execute", lambda *args, **options: {"returncode": 1, "stdout": "", "stderr": "HTTP 401:\n Bad credentials"})
    with pytest.raises(ValueError, match="HTTP 401: Bad credentials"):
        forge.pull_requests._gh("github.com", "api")


def test_the_queries_are_valid_graphql_reads(forge):
    for query in (forge.pull_requests.STATUS, forge.pull_requests.FIND, forge.pull_requests.QUEUE):
        assert query.startswith("query(") and query.count("{") == query.count("}") and query.count("(") == query.count(")")
    assert subprocess.run(["git", "--version"], check=False).returncode == 0
