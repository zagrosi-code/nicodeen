"""The branch of a run: what sessions committed there by themselves, other projects of the checkout, and a user who goes elsewhere."""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess

import pytest

from attestation_support import commit, git, run
from test_answers import answer
from test_overnight_report import report, text
from test_overnight_run import AUTH, BILLING, REPORTS, Night, killed_after
from test_overnight_tree import SECOND, two_sections, write
from test_overnight_units import blocks
from test_project_ledger import record
from test_questions import ask


@pytest.fixture
def night(tmp_path, monkeypatch):
    return Night(tmp_path, monkeypatch)


def second_project(night) -> Path:
    other = night.root / "second"
    shutil.copytree(night.project, other)
    commit(night.root, "A second project")
    return other


def refused(night, project: Path, branch: str = "night") -> str:
    """Why a start for this project does not even ask the user."""
    with pytest.raises(ValueError) as found:
        night.runtime.overnight_start._check(night.root, project, night.folder, {**night.asked, "project": project.name, "branch": branch})
    return str(found.value)


def half(night, name: str = "half.py", **how):
    def session():
        write(night.root / name, "def half(:\n    THIS IS BROKEN\n")
        return how
    return session


def test_what_a_stuck_session_committed_by_itself_is_named_until_someone_takes_it_back(night, capsys):
    def stuck():
        write(night.root / "src/half.py", "def half(:\n    THIS IS BROKEN\n")
        commit(night.root, "wip: half of the sign-in")
        write(night.root / "src/rest.py", "REST = True\n")

    def billing():
        assert (f"{AUTH} is not done, and this branch has work on it that nothing proves: {wip()} (src/half.py). Where that breaks"
                in night.prompts[-1])
        return night.build(BILLING, REPORTS)()

    def wip() -> str:
        return git(night.root, "log", "--format=%H", "--grep=^wip").strip()[:10]

    night.go(stuck, billing)
    assert night.aside[AUTH][0]["files"] == ["src/rest.py"]
    assert f"stays on the branch, though nothing proves it: {wip()} (src/half.py)." in night.question(f"{AUTH}-stuck")["question"]
    row, = report(night)["unproven_commits"]
    assert row["unit"] == AUTH and row["commit"].startswith(wip()) and row["files"] == ["src/half.py"]
    assert f"takes one back\n  {AUTH}: {row['commit'][:12]} (src/half.py)\n" in text(night, capsys)
    assert answer(f"{AUTH}-stuck", "a", path=night.project)[0] == 0
    commit(night.root, "Answer")

    def takes_it_back():
        assert (f"committed work on this unit that nothing proves yet: {wip()} (src/half.py). Go on from it, or take it back"
                in night.prompts[-1])
        git(night.root, "revert", "--no-edit", row["commit"])

    night.go(takes_it_back)
    assert report(night)["unproven_commits"] == [] and "nothing proves it" not in night.question(f"{AUTH}-stuck")["question"]


@pytest.mark.parametrize("then", ["proven", "undone by hand"])
def test_what_a_session_committed_is_no_longer_named_once_that_changed(night, then):
    two_sections(night)

    def commits_and_gets_stuck():
        write(night.root / "src/auth.py", "HALF = True\n")
        commit(night.root, "wip")

    def goes_on():
        if then == "proven":
            record(night.runtime, night.root, night.unit)
            blocks(night, section=SECOND)()
        else:
            (night.root / "src/auth.py").unlink()
            commit(night.root, "Take it back")

    _, rounds = night.go(commits_and_gets_stuck, night.build(BILLING, REPORTS))
    assert [row["files"] for row in report(night)["unproven_commits"]] == [["src/auth.py"]]
    answer(rounds[0]["parked"], "a", path=night.project)
    commit(night.root, "Answer")
    night.go(goes_on)
    assert report(night)["unproven_commits"] == []


def test_what_a_session_committed_itself_with_a_proven_section_needs_no_word(night):
    two_sections(night)

    def proves_and_commits():
        record(night.runtime, night.root, night.unit)
        commit(night.root, "feat: section 1, proven")
        blocks(night, section=SECOND)()

    night.go(proves_and_commits, night.build(BILLING, REPORTS))
    assert report(night)["unproven_commits"] == [] and "nothing proves" not in "".join(night.prompts)


def test_what_one_project_set_aside_outlasts_a_run_of_another(night):
    other = second_project(night)
    night.go(half(night), night.build(BILLING, REPORTS))
    before = report(night)["set_aside"]
    assert before[0]["files"] == ["half.py"]
    first, night.project = night.project, other
    night.asked["project"] = other.name
    night.go(night.build(AUTH, BILLING, REPORTS))
    assert night.aside == {} and report(night)["set_aside"] == []
    night.project = first
    night.asked["project"] = first.name
    assert report(night)["set_aside"] == before
    assert answer(f"{AUTH}-stuck", "a", path=night.project)[0] == 0
    commit(night.root, "Answer")
    night.go(night.build(AUTH))
    assert before[0]["bring_back"] in night.prompts[-1] and night.aside == {}


def test_a_run_begins_on_no_other_project_while_the_last_one_left_work_open(night):
    other = second_project(night)
    night.go(half(night, how="deadline"))
    assert refused(night, other) == ("The last run left half.py unfinished, for project on night. Go on with that first, or commit or "
                                     "delete it.")
    (night.root / "mine.py").write_text("MINE = True\n", encoding="utf-8")
    assert "Commit your own changes first" in refused(night, other) and "half.py" not in refused(night, other)
    (night.root / "mine.py").unlink()
    night.go(night.build(AUTH), night.build(BILLING, REPORTS))
    assert "half.py" in git(night.root, "ls-files"), "Its own project goes on with it."


def test_unfinished_work_that_stands_on_another_branch_is_gone_on_with_there(night):
    git(night.root, "branch", "main", "HEAD")
    night.go(night.build(AUTH), half(night, how="deadline"))
    git(night.root, "switch", "-q", "main")
    assert refused(night, night.project, "overnight/project") == (
        "The last run left half.py unfinished, for project on night. Go on with that first after `git switch night`, or commit or delete it.")


def test_what_a_run_that_was_cut_off_left_is_gone_on_with_on_its_branch(night):
    """Even where that branch has no commit that this one lacks: elsewhere nobody could tell its files from the user's."""
    git(night.root, "branch", "main", "HEAD")
    killed_after(night, half(night))
    os.utime(night.root / "half.py", (night.now - 600, night.now - 600))
    git(night.root, "switch", "-q", "main")
    assert refused(night, night.project, "overnight/project") == (
        "The last run left half.py unfinished, for project on night. Go on with that first after `git switch night`, or commit or delete it.")
    (night.root / "half.py").unlink()
    night.patch.setattr(night.runtime.overnight_start, "_account", lambda host: None)
    asked = {**night.asked, "branch": "overnight/project"}
    assert night.runtime.overnight_start._check(night.root, night.project, night.folder, asked) is None


def test_a_branch_that_was_deleted_comes_back_by_the_command_on_the_page(night, capsys):
    git(night.root, "branch", "main", "HEAD")
    night.go(night.build(AUTH), night.build(BILLING, REPORTS))
    built = night.state()["to"]
    git(night.root, "switch", "-q", "main")
    git(night.root, "branch", "-q", "-D", "night")
    back = f"git switch --create night {built[:12]}"
    assert report(night)["elsewhere"] == {"branch": "night", "gone": True, "command": back}
    page = text(night, capsys)
    assert page.startswith("0 of 3 units built.\n") and "\n  01-auth: not started\n" in page
    assert f"\nIts branch night was deleted, and not all it built is here. This brings it back: {back}\n" in page
    subprocess.run(shlex.split(back), cwd=night.root, check=True, capture_output=True)
    assert text(night, capsys).startswith("Everything is built.\n")


def test_a_project_that_only_the_runs_branch_has_is_looked_for_there(night, monkeypatch):
    """The user never committed the brief on their own branch, so only the run did."""
    git(night.root, "switch", "-q", "--orphan", "main")
    write(night.root / "README.md", "Hello\n")
    commit(night.root, "First")
    git(night.root, "switch", "-q", "night")
    ask(night.project / BILLING, "return-shipping", "money", "--requirement", "REQ-002")
    commit(night.root, "Ask")
    night.go(night.build(AUTH), night.build(REPORTS))
    git(night.root, "switch", "-q", "main")
    monkeypatch.chdir(night.root)
    there = "The last run here built project on night: `git switch night`, then "
    for where in ((), ("--path", str(night.project))):
        for command, then in ((("overnight", "report"), "ask again."), (("overnight", "start"), "ask again."),
                              (("question", "answer", "return-shipping", "b"), "answer again.")):
            code, said = run(night.runtime, *command, *where)
            assert code == 1 and there + then in said["error"], (command, where, said)
    git(night.root, "switch", "-q", "night")
    assert run(night.runtime, "question", "answer", "return-shipping", "b")[0] == 0


def test_the_branch_with_the_whole_run_needs_no_other(night):
    """However the user took it over: with a rebase, or squashed beside work of their own."""
    git(night.root, "branch", "main", "HEAD")
    night.go(night.build(AUTH), night.build(BILLING, REPORTS))
    git(night.root, "switch", "-q", "main")
    write(night.root / "mine.py", "MINE = True\n")
    commit(night.root, "Mine")
    git(night.root, "cherry-pick", "main~1..night")
    assert report(night)["elsewhere"] is None and report(night)["complete"]
    git(night.root, "branch", "-q", "-D", "night")
    assert report(night)["elsewhere"] is None
