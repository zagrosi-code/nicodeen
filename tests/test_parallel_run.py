"""A whole plan built by several agents at once, with pretended hosts: what the user gets, decides and sees."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

import pytest

from attestation_support import PLAN, commit, forge as load, git, run
from forge_test_helpers import ROOT, run_raw
from parallel_support import Hosts, Part, desk, in_process, parallel, plan_repo, planned_project, record, records, until, write_files
from runtime_support import runtime_scope
from test_parallel_claims import Desk
from test_project_ledger import AUTH, BILLING

ONE, TWO, THREE, FOUR = "section-01-one", "section-02-two", "section-03-three", "section-04-four"
PARTS = {ONE: Part(("src/one.py", "tests/test_one.py")), TWO: Part(("src/two.py", "tests/test_two.py")),
         THREE: Part(("src/three.py", "tests/test_three.py"), after=(ONE,)), FOUR: Part(("src/four.py", "tests/test_four.py"), after=(TWO, THREE))}
PAIR = {name: PARTS[name] for name in (ONE, TWO)}


@pytest.fixture(scope="module")
def runtime():
    with runtime_scope():
        yield load()


@pytest.fixture
def hosts(runtime, tmp_path, monkeypatch):
    in_process(runtime, monkeypatch)
    return Hosts(tmp_path / "bin", monkeypatch)


def build(runtime, repo: Path, *args: str, code: int = 0) -> dict:
    return parallel(runtime, repo, "run", *args, code=code)


@contextmanager
def building(repo: Path, *args: str) -> Iterator[subprocess.Popen]:
    """The command that builds, as a process of its own that can be killed."""
    words = ["parallel", "run", "--planning-dir", str(repo / PLAN), "--target-dir", str(repo), *args]
    with subprocess.Popen([sys.executable, str(ROOT / "scripts/zagrosi_skills.py"), *words], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as coordinator:
        try:
            yield coordinator
        finally:
            coordinator.kill()


def answer(coordinator: subprocess.Popen) -> dict:
    return json.loads(coordinator.communicate(timeout=300)[0])


def do_git(shown: str) -> str:
    return subprocess.run(shlex.split(shown), capture_output=True, text=True, check=True).stdout


def do(runtime, shown: str, answer: str = "", code: int = 0) -> dict:
    """Run a command as it was shown, with an answer where it asks for one."""
    words = [answer if word.startswith("<") else word for word in shlex.split(shown)]
    got, said = run(runtime, *words[2:])
    assert got == code, said
    return said


def test_run_builds_the_whole_plan(runtime, tmp_path, monkeypatch):
    """Two agents of two hosts build four sections that wait for each other, through the real commands."""
    hosts, repo = Hosts(tmp_path / "bin", monkeypatch), plan_repo(tmp_path, PARTS)
    done = run_raw("parallel", "run", "--planning-dir", str(repo / PLAN), "--target-dir", str(repo), "--workers", "2", "--host", "claude", "--host", "codex",
                   "--model", "codex=fast", "--pretty", timeout=900)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = done.stdout.splitlines()
    assert lines[0].startswith("4 of 4 sections are in: ") and lines[0].endswith("4k tokens in (90% cached) and 200 out, at least $0.50 at API prices (no price from Codex)."), lines[0]
    assert [line.split(":")[0].strip() for line in lines[1:5]] == list(PARTS) and all(": in [" in line for line in lines[1:5])
    assert set(records(repo)) == set(PARTS) and [records(repo)[name]["model"] for name in (ONE, TWO)] == ["fake-model-1", "fast"]
    told = [line[6:] for line in done.stderr.splitlines() if line[2:3] == ":"]
    assert told.index(f"{ONE} came in as {records(repo)[ONE]['commit'][:9]}") < told.index(f"handing out {THREE}"), told
    assert not (repo.parent / "repo-workers").exists() and not git(repo, "branch", "--list", "nicodeen/*") and not git(repo, "status", "--porcelain", "-uno")
    assert [hosts.log(name)[0]["host"] for name in PARTS] == ["claude", "codex", "claude", "codex"]
    assert {hosts.log(name)[0]["worker"] for name in PARTS} == {"1", "2"} and all(len(hosts.log(name)) == 1 for name in PARTS)
    status = parallel(runtime, repo, "status")
    assert do(runtime, status["next_command"])["outcome"] == "passed", "what comes next is the check of the whole plan"


def test_interrupted_run_goes_on(runtime, hosts, tmp_path):
    """The command that builds is killed. Its agents work on, and the same command goes on with what they did."""
    repo = plan_repo(tmp_path, PARTS)
    hosts.play(one=["wait"], two=["wait"])
    with building(repo, "--workers", "2", "--host", "claude") as coordinator:
        until(lambda: hosts.log(ONE) and hosts.log(TWO))
        assert f"(process {coordinator.pid}) builds it" in parallel(runtime, repo, "status")["next_action"]
    status = parallel(runtime, repo, "status")
    assert [row["now"] for row in status["sections"]] == ["works", "works", "waits", "waits"] and "parallel run" in status["next_command"]
    (hosts.folder / "go").touch()
    until(lambda: all(row["now"] == "ended" for row in parallel(runtime, repo, "status")["sections"][:2]))
    assert build(runtime, repo)["state"] == "in" and set(records(repo)) == set(PARTS)
    assert all(len(hosts.log(name)) == 1 for name in PARTS), "no agent had to start again"


def test_a_decision_is_settled_while_the_others_go_on(runtime, hosts, tmp_path):
    """The command answers as soon as there is something to decide. Once it runs again, other commands get their turns, and it goes on with what they settle."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["ask", "build"], two=["wait"])
    report = build(runtime, repo, "--host", "claude", "--workers", "2", code=1)
    assert [item["section"] for item in report["decide"]] == [ONE] and report["next_action"].startswith("run this again at once"), report
    with building(repo) as coordinator:
        until(lambda: runtime.parallel_ledger.builder(runtime.parallel_ledger.find(repo / PLAN, repo)))
        beside = build(runtime, repo, "--tries", "3", code=1)  # The question is still open.
        assert f"(process {coordinator.pid}) builds it, and goes on with whatever is settled meanwhile" in beside["next_action"] and coordinator.poll() is None
        do(runtime, report["decide"][0]["ways"]["answer"], "The left one.")
        until(lambda: ONE in records(repo))
        assert coordinator.poll() is None and TWO not in records(repo)
        (hosts.folder / "go").touch()
        said = answer(coordinator)
    assert (said["state"], said["came_in"]) == ("in", [ONE, TWO])
    assert runtime.parallel_ledger.find(repo / PLAN, repo).options["tries"] == 3, "the other command only passed the word"


@pytest.mark.skipif(os.name == "nt", reason="Windows lets whoever owns a file read it")
def test_a_broken_section_keeps_nothing_from_the_others(runtime, hosts, tmp_path):
    """Nobody can read what one agent left, so nothing tells how its section stands. Whoever repairs that says so with the same command."""
    repo = plan_repo(tmp_path, {**PAIR, THREE: Part(PARTS[THREE].owns)})
    hosts.play(one=["closed"])
    report = build(runtime, repo, "--host", "claude", "--workers", "2", code=1)
    while set(records(repo)) != {TWO, THREE}:
        report = build(runtime, repo, code=1)
    assert [item["section"] for item in report["decide"]] == [ONE] and "secret.bin" in report["decide"][0]["says"], report["decide"]
    secret = desk(repo, ONE) / "data/secret.bin"
    secret.chmod(0o600)
    secret.unlink()
    hosts.play()
    assert do(runtime, report["decide"][0]["ways"]["try again"])["state"] == "in"


def test_an_agent_that_cleans_its_plan_away_gets_it_back(runtime, hosts, tmp_path):
    """Git ignores this plan, so that no commit has it, and none of the merges brings one."""
    repo = plan_repo(tmp_path, PAIR, ignore="planning/\n")
    hosts.play(one=["cleaned", "build"])
    assert build(runtime, repo, "--host", "claude", "--workers", "2")["state"] == "in" and len(hosts.log(ONE)) == 2
    assert not git(repo, "ls-files", "planning") and not git(repo, "status", "--porcelain")


def test_a_ruling_is_waited_for_by_name(runtime, hosts, tmp_path):
    """No agent can have the section, and its dependents neither, until the user ruled."""
    repo = plan_repo(tmp_path, {**PAIR, THREE: PARTS[THREE]})
    code, _ = run(runtime, "implement-progress", "--planning-dir", str(repo / PLAN), "--section", ONE, "--stage", "disputed", "--reason",
                  "REQ-001 contradicts the caller contract.", "--requirement", "REQ-001")
    assert code == 0
    report = build(runtime, repo, "--host", "claude", code=1)
    while TWO not in records(repo):
        report = build(runtime, repo, code=1)
    assert report["decide"][0]["says"].startswith(f"it waits for a ruling of the user: {ONE} disputed: REQ-001 contradicts the caller contract.")
    assert report["next_action"].startswith("settle these, and then go on") and not hosts.log(ONE)
    do(runtime, next(iter(report["decide"][0]["ways"].values())))
    assert build(runtime, repo)["state"] == "in" and set(records(repo)) == {ONE, TWO, THREE}


@pytest.mark.parametrize(("play", "says"), (("limit", "its host is at a limit: You've hit your usage limit."), ("login", "its host needs you first: Not logged in"),
                                            ("model", "its host needs you first: There's an issue with the selected model")))
def test_a_host_that_works_for_nobody_gets_no_more_sections(runtime, hosts, tmp_path, play, says):
    """The other named host takes them, and the conversation of the one that waits goes on once somebody says so."""
    repo = plan_repo(tmp_path, {**PAIR, THREE: Part(PARTS[THREE].owns)})
    hosts.play(one=[play, "build"])
    report = build(runtime, repo, "--host", "claude", "--host", "codex", "--workers", "2", code=1)
    assert report["decide"][0]["says"].startswith(says)
    while set(records(repo)) != {TWO, THREE}:
        report = build(runtime, repo, code=1)
    assert [hosts.log(name)[0]["host"] for name in (ONE, TWO, THREE)] == ["claude", "codex", "codex"] and len(hosts.log(ONE)) == 1
    do(runtime, report["decide"][0]["ways"]["go on"])
    assert build(runtime, repo)["state"] == "in" and hosts.log(ONE)[1]["host"] == "claude"


def test_a_question_is_answered(runtime, hosts, tmp_path):
    """The other section goes on meanwhile, and the answer reaches the agent that asked."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["ask", "build"])
    report = build(runtime, repo, "--host", "claude", code=1)
    assert report["decide"][0]["says"] == "it asks: Which one is right?"
    assert build(runtime, repo, code=1)["headline"].startswith("1 of 2 sections is in, 1 handed out")
    do(runtime, report["decide"][0]["ways"]["answer"], "The left one.")
    assert build(runtime, repo)["state"] == "in"
    asked = hosts.log(ONE)[1]
    assert asked["again"] and "You asked: Which one is right?" in asked["asked"] and "The coordinator says: The left one." in asked["asked"]


def test_a_lie_is_sent_back(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["lie", "build"])
    report = build(runtime, repo, "--host", "claude")
    first = report["sections"][0]
    assert first["sent_back"] == 1 and "no recorded run shows it" in hosts.log(ONE)[1]["asked"] and set(records(repo)) == set(PAIR)


def test_one_that_never_gets_there_is_shown(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["barred"])
    report = build(runtime, repo, "--host", "claude", "--tries", "1", code=1)
    decide = report["decide"][0]
    assert decide["says"].startswith("it tried again 1 time, and still its section asks for") and len(hosts.log(ONE)) == 2
    assert do_git(decide["ways"]["read it"]).splitlines()[-1] == "+test_one", "what it did can be read before that"
    assert decide["says"].endswith(". Its last words: Done. Its host did not allow it Bash(make fixtures)") and "'Bash(make fixtures)'" in decide["ways"]["allow it that"]
    do(runtime, decide["ways"]["allow it that"])
    build(runtime, repo, code=1)
    assert ["Bash(make fixtures)" in entry["args"] for entry in hosts.log(ONE)] == [False, False, True, True], "it keeps what it was allowed"
    hosts.play(one=["build"])
    do(runtime, decide["ways"]["give it to a new agent"])
    assert build(runtime, repo)["state"] == "in" and [entry["again"] for entry in hosts.log(ONE)] == [False, True, True, True, False]


@pytest.mark.parametrize(("play", "sent_back"), (("outside", [0, 0]), ("reword", [0, 1])))
def test_sections_that_meet_in_a_file_nobody_named(runtime, hosts, tmp_path, play, sent_back):
    """One answer settles the file for every section. Lines that both added stand side by side, and the agent that comes second settles any other clash."""
    repo = plan_repo(tmp_path, PAIR, files={"shared.txt": "start\n"})
    hosts.play(one=[play, "settle"], two=[play, "settle"])
    report = build(runtime, repo, "--host", "codex", "--workers", "2", code=1)
    while len(report["decide"]) < 2:  # The first one is told at once.
        report = build(runtime, repo, code=1)
    says = [item["says"] for item in report["decide"]]
    assert all("it changed shared.txt, which its section does not name. It says: It works as its section says." in item for item in says), says
    report = do(runtime, report["decide"][0]["ways"]["let every section write it"])
    assert report["state"] == "in" and {"start", "src/one.py", "src/two.py"} == set((repo / "shared.txt").read_text().split())
    assert sorted(row.get("sent_back", 0) for row in report["sections"]) == sent_back
    assert any("both added lines at one place in shared.txt" in note for note in report.get("notes", [])) is (play == "outside")


def test_a_limit_waits_for_somebody(runtime, hosts, tmp_path):
    """What nobody is at work on goes on with the same command, and with another host if that is named. Then the rest of the build does too."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["limit", "limit", "build"])
    report = build(runtime, repo, "--host", "claude", "--workers", "1", code=1)
    assert report["next_action"].startswith("settle these, and then go on with this"), "the same command would only answer the same"
    assert build(runtime, repo, code=1)["decide"][0]["says"] == report["decide"][0]["says"] and not hosts.log(TWO), "its only host works for nobody"
    assert do(runtime, report["decide"][0]["ways"]["go on with Codex from here on"])["state"] == "in"
    assert [entry["host"] for entry in (*hosts.log(ONE), *hosts.log(TWO))] == ["claude", "claude", "codex", "codex"]


def test_a_section_stays_with_the_host_it_was_given_to(runtime, hosts, tmp_path):
    """The others go on with those of the build."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["ask", "silent", "build"])
    build(runtime, repo, "--host", "claude", "--workers", "1", code=1)
    parallel(runtime, repo, "resume", "--section", "one", "--host", "codex", "--say", "The left one.")
    assert build(runtime, repo)["state"] == "in"
    assert [entry["host"] for entry in (*hosts.log(ONE), *hosts.log(TWO))] == ["claude", "codex", "codex", "claude"]


def test_the_last_word_about_a_file_counts(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PAIR, files={"shared.txt": "", "other.txt": ""})
    saved = lambda: [runtime.parallel_ledger.find(repo / PLAN, repo).options[name] for name in ("share", "apart")]  # noqa: E731
    shared = (repo / "shared.txt").as_posix()
    parallel(runtime, repo, "start", "--host", "claude", "--share", "shared.txt", "--share", "other.txt")
    parallel(runtime, repo, "start", "--apart", "shared.txt")
    assert saved() == [["other.txt"], ["shared.txt"]]
    assert "Say either --share or --apart of other.txt, not both." == parallel(runtime, repo, "start", "--share", "other.txt", "--apart", "other.txt", code=1)["error"]
    parallel(runtime, repo, "start", "--share", "./shared.txt")
    assert saved() == [["other.txt", "shared.txt"], []]
    parallel(runtime, repo, "start", "--apart", shared, "--share", "web")
    assert saved() == [["other.txt", "web"], [shared]], "by whichever name it goes"
    parallel(runtime, repo, "start", "--apart", "web/menu.txt")
    assert saved() == [["other.txt", "web"], [shared, "web/menu.txt"]], "what is said of a folder still holds for its other files"
    parallel(runtime, repo, "start", "--share", "web")
    assert saved() == [["other.txt", "web"], [shared]]
    parallel(runtime, repo, "start", "--apart", "web", "--share", "web/menu.txt")
    assert saved() == [["other.txt", "web/menu.txt"], [shared, "web"]], "both words of one command count, each for what it names"


def test_a_plan_that_somebody_changes_beside_the_builder(runtime, hosts, tmp_path, monkeypatch):
    """It may not hold for a moment then. The agents at work go on, and so does the command once it holds again."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["wait"])
    page = repo / PLAN / f"sections/{TWO}.md"
    whole = page.read_text(encoding="utf-8")
    with building(repo, "--host", "claude", "--workers", "1") as coordinator:
        until(lambda: hosts.log(ONE))
        page.write_text("# Two\n", encoding="utf-8")
        time.sleep(3)  # It looks every second.
        assert coordinator.poll() is None
        page.write_text(whole, encoding="utf-8")
        (hosts.folder / "go").touch()
        assert answer(coordinator)["came_in"] == [ONE, TWO]


def test_a_plan_that_broke_is_said_to(runtime, hosts, tmp_path, monkeypatch):
    repo = plan_repo(tmp_path, PAIR)
    page, turn = repo / PLAN / f"sections/{TWO}.md", runtime.parallel_build.Build.turn

    def broken(build) -> tuple[bool, str]:
        page.write_text("# Two\n", encoding="utf-8")
        return turn(build)
    whole = page.read_text(encoding="utf-8")
    with monkeypatch.context() as patch:
        patch.setattr(runtime.parallel_build.Build, "turn", broken)
        report = build(runtime, repo, "--host", "claude", "--workers", "1", code=1)
    assert report["decide"][0]["says"].startswith("it does not hold as it is now, so nothing more is handed out or merged: ") and not hosts.log(ONE)
    page.write_text(whole, encoding="utf-8")
    assert do(runtime, report["next_command"])["state"] == "in"


def test_an_agent_ends_when_its_section_is_recorded_here(runtime, hosts, tmp_path):
    """Somebody built it in this checkout meanwhile, so nobody needs what it still does."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["hang"])
    build(runtime, repo, "--host", "claude", "--workers", "1", "--wait", "0")
    until(lambda: hosts.log(ONE))
    record(runtime, repo, ONE, *PARTS[ONE].owns)
    commit(repo, "by hand")
    assert build(runtime, repo)["came_in"] == [TWO] and set(records(repo)) == set(PAIR) and len(hosts.log(ONE)) == 1
    found = runtime.parallel_ledger.find(repo / PLAN, repo)
    assert runtime.parallel_worker.pulse(found, found.workers[ONE]).why == "it was stopped"


def test_a_conversation_outlives_a_limit(runtime, hosts, tmp_path):
    """Codex ends a call at its limit without a word. What it built before that is still in the conversation, whose tokens count once."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["lie", "limit", "build"])
    build(runtime, repo, "--host", "codex", code=1)
    report = build(runtime, repo)
    first, second, third = hosts.log(ONE)
    assert [first["again"], second["again"], third["again"]] == [False, True, True] and second["args"][-2] == third["args"][-2]
    assert (report["sections"][0]["read"], report["sections"][0]["wrote"]) == (2000, 100), "two of its turns came to an end"


def test_words_for_a_host_stay_with_it(runtime, hosts, tmp_path):
    """Its options and its model reach no other host, and to add some takes none of the hosts away."""
    repo = plan_repo(tmp_path, PAIR)
    first = parallel(runtime, repo, "start", "--host", "claude", "--host", "codex", "--model", "codex=fast", "--workers", "2")["start"]
    said = parallel(runtime, repo, "start", "--host", "claude", "--model", "claude=small", "--", "--effort", "low")
    assert said["notes"][0] == "What comes after -- is for Claude Code. Claude Code and Codex go on taking turns."
    assert [row["section"] for row in said["start"]] == [ONE, TWO], "nobody used these lines yet, so it shows them again"
    ends = [row["terminal"].rpartition("says.")[2].replace('"', "'") for row in (*first, *said["start"])]
    assert ends == ["'", "' --model fast", "' --model small --effort low", "' --model fast"], ends
    assert all(len(worker.attempts) == 1 for worker in runtime.parallel_ledger.find(repo / PLAN, repo).workers.values())


def test_an_error_of_the_host_is_tried_again(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["broken", "build"], two=["silent", "build"])
    report = build(runtime, repo, "--host", "claude")
    assert report["state"] == "in" and report["notes"][0].startswith("One at a time: there is too little to build")
    assert len(hosts.log(ONE)) == 2 and "it ended without a report" in hosts.log(TWO)[1]["asked"]


@pytest.mark.parametrize("plays", (["build"], ["broken", "build"]))
def test_an_agent_that_ends_during_a_turn_is_looked_at_in_the_next_one(runtime, hosts, tmp_path, monkeypatch, plays):
    """The turn still saw it at work, and nobody else is."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=plays)
    step, late = runtime.parallel_build.Build.step, []

    def slow(self) -> bool:
        if not (did := step(self)) and not late:
            late.append(until(lambda: not any(runtime.parallel_worker.pulse(self.run, worker).at_work for worker in self.run.open_workers)))
        return did
    monkeypatch.setattr(runtime.parallel_build.Build, "step", slow)
    assert build(runtime, repo, "--host", "claude", "--workers", "1")["state"] == "in" and late


def test_a_command_can_answer_before_the_end(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["wait"], two=["wait"])
    report = build(runtime, repo, "--host", "claude", "--workers", "2", "--wait", "0")
    assert (report["success"], report["state"]) == (True, "works") and [row["now"] for row in report["sections"]] == ["works", "works"]
    (hosts.folder / "go").touch()
    assert build(runtime, repo)["state"] == "in" and len(hosts.log(ONE)) == 1


def test_stop_ends_the_command_that_builds(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["hang", "build"], two=["hang", "build"])
    with building(repo, "--host", "claude", "--workers", "2") as coordinator:
        until(lambda: all((path := desk(repo, name) / PARTS[name].owns[0]).is_file() and path.read_text() == "half\n" for name in PAIR))
        assert parallel(runtime, repo, "stop")["stopped"] == [ONE, TWO]
        said = answer(coordinator)
    assert (said["success"], said["state"]) == (True, "stopped") and "decide" not in said and said["next_action"].startswith("somebody stopped it")
    assert build(runtime, repo)["state"] == "in" and [entry["again"] for entry in hosts.log(ONE)] == [False, True]


@pytest.mark.parametrize("at", ("hand_out", "launch"))
def test_stop_starts_nothing_more(runtime, hosts, tmp_path, monkeypatch, at):
    """It comes while worktrees are being made, or while the first agent starts, which the ledger does not show yet."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["hang", "build"], two=["hang", "build"])
    module = runtime.parallel_packet if at == "hand_out" else runtime.parallel_worker
    real = getattr(module, at)

    def stopped(build, *args, **more):
        answer = real(build, *args, **more)
        (build.folder / "stop").touch()
        return answer
    with monkeypatch.context() as patch:
        patch.setattr(module, at, stopped)
        report = build(runtime, repo, "--host", "claude", "--workers", "2")
    assert (report["success"], report["state"]) == (True, "stopped") and "decide" not in report
    build_ = runtime.parallel_ledger.find(repo / PLAN, repo)
    assert len(build_.workers) == 2 and not any(runtime.parallel_worker.pulse(build_, worker).at_work for worker in build_.workers.values())
    assert [len(worker.attempts) for worker in build_.workers.values()] == ([0, 0] if at == "hand_out" else [1, 0])
    hosts.play()
    assert build(runtime, repo)["state"] == "in"


def test_stop_waits_for_a_command_that_is_busy(runtime, hosts, tmp_path, monkeypatch):
    """While a merge goes on, it says that the command ends after it, and gives nothing up."""
    repo = plan_repo(tmp_path, PAIR)
    parallel(runtime, repo, "start", "--host", "claude", "--workers", "1")
    assert parallel(runtime, repo, "stop", "--section", "one")["stopped"] == [ONE], "whoever started it says so"
    assert parallel(runtime, repo, "stop", "--section", "one")["notes"] == [f"No agent is at work on {ONE}."]
    monkeypatch.setattr(runtime.parallel_run, "STOP_SECONDS", 0)
    folder = runtime.parallel_ledger.find(repo / PLAN, repo).folder
    with (folder / "coordinator.lock").open("r+b") as handle, runtime.storage.exclusive_lock(handle.fileno(), 5, TimeoutError):
        said = parallel(runtime, repo, "stop", "--give-up", code=1)
    assert "ends once the merge or the hand-out that it is in is over" in said["notes"][-1] and "stop --planning-dir" in said["next_command"]
    assert "--give-up" in said["next_command"] and (folder / "stop").exists() and parallel(runtime, repo, "status")["sections"][0]["now"] != "in"


def test_sections_can_be_given_up(runtime, hosts, tmp_path):
    """They are free again, and what an agent wrote stays in its worktree."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["hang", "build"], two=["wait", "build"])
    build(runtime, repo, "--host", "claude", "--workers", "2", "--wait", "0")
    half = desk(repo, ONE)
    until(lambda: (half / "src/one.py").is_file() and (half / "src/one.py").read_text() == "half\n" and hosts.log(TWO))
    said = parallel(runtime, repo, "stop", "--give-up")
    assert said["stopped"] == [ONE, TWO] and said["not_in"] == {ONE: f"{half} stays, because it has changes that are not committed: src/one.py, tests/test_one.py"}
    assert not half.with_name(TWO).exists() and git(repo, "branch", "--list", "nicodeen/*", "--format=%(refname:short)") == f"nicodeen/feature/{ONE}"
    assert "with_agents" not in run(runtime, "status", "--path", str(repo / PLAN))[1] and runtime.parallel_marker.read(half) is None
    assert re.match(r"0 of 2 sections are in, 2 not handed out: .*tokens in", parallel(runtime, repo, "status")["headline"]), "what they took still counts"
    assert build(runtime, repo)["state"] == "in" and (half / "src/one.py").read_text() == "half\n"
    assert [entry["again"] for entry in hosts.log(ONE)] == [False, False] and not half.with_name(TWO).exists()


def test_agents_started_by_hand_go_on_by_hand(runtime, hosts, tmp_path):
    """Once the last one that was handed out is in, the next command hands out more. It does not merge nothing."""
    repo = plan_repo(tmp_path, {ONE: PARTS[ONE], TWO: Part(PARTS[TWO].owns, after=(ONE,))})
    parallel(runtime, repo, "start", "--host", "claude")
    assert "parallel merge" in parallel(runtime, repo, "status")["next_command"]
    worker = Desk(runtime, repo, "one")
    worker.build()
    assert worker.report() == {}
    assert "parallel start" in parallel(runtime, repo, "merge")["next_command"]
    status = parallel(runtime, repo, "status")
    assert "parallel start" in status["next_command"] and [row["now"] for row in status["sections"]] == ["in", "can start"]
    assert do(runtime, status["next_command"])["start"][0]["section"] == TWO


def test_what_is_said_for_an_agent_started_by_hand_stays_with_it(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PAIR)
    parallel(runtime, repo, "start", "--host", "claude", "--host", "codex", "--workers", "1")
    parallel(runtime, repo, "stop", "--section", "one")
    for given in (("--model", "small", "--", "--effort", "low"), ()):
        row, = parallel(runtime, repo, "resume", "--section", "one", *given)["start"]
        assert row["terminal"].endswith("--model small --effort low"), row
        parallel(runtime, repo, "stop", "--section", "one")


def test_an_old_report_says_nothing_of_what_its_agent_was_sent_back_for(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PAIR)
    parallel(runtime, repo, "start", "--host", "claude", "--workers", "1")
    worker = Desk(runtime, repo, "one")
    worker.build()
    assert worker.report() == {}
    parallel(runtime, repo, "resume", "--section", "one", "--say", "Do it another way.")
    parallel(runtime, repo, "stop", "--section", "one")
    assert "it was stopped" in parallel(runtime, repo, "merge", "--section", "one", code=1)["not_in"][ONE] and not records(repo)
    parallel(runtime, repo, "resume", "--section", "one")
    assert worker.report() == {} and parallel(runtime, repo, "merge")["came_in"] == [ONE]


def test_another_command_changes_how_many_go_on_at_once(runtime, hosts, tmp_path):
    """The one that builds takes over what a second one was told, although no plan changed."""
    repo = plan_repo(tmp_path, PAIR)
    hosts.play(one=["wait"], two=["wait"])
    with building(repo, "--host", "claude", "--workers", "1") as coordinator:
        until(lambda: hosts.log(ONE))
        said = build(runtime, repo, "--workers", "2")
        assert f"(process {coordinator.pid}) builds it" in said["next_action"] and not said["came_in"]
        until(lambda: hosts.log(TWO))
        (hosts.folder / "go").touch()
        assert answer(coordinator)["came_in"] == [ONE, TWO]


def test_the_users_own_changes_stop_only_the_next_hand_out(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, {ONE: PARTS[ONE], TWO: Part(PARTS[TWO].owns, after=(ONE,))})
    hosts.play(one=["wait"])
    build(runtime, repo, "--host", "claude", "--wait", "0")
    write_files(repo, {"mine.txt": "mine\n"})
    commit(repo, "my own commit")
    (hosts.folder / "go").touch()
    until(lambda: parallel(runtime, repo, "status")["sections"][0]["now"] == "ended")
    parallel(runtime, repo, "merge")
    (repo / "mine.txt").write_text("changed\n")
    report = build(runtime, repo, code=1)
    assert report["came_in"] == [] and "no agent can have it: no commit has your changes to mine.txt" in report["decide"][0]["says"]
    commit(repo, "my change")
    assert do(runtime, report["next_command"])["state"] == "in" and (repo / "mine.txt").read_text() == "changed\n"


def test_units_of_a_project_are_built_together(runtime, hosts, tmp_path):
    """The units that can go on are built at once, and the first one to finish is named."""
    repo, project = planned_project(tmp_path)
    where = ("--project-dir", str(project), "--target-dir", str(repo))
    code, report = run(runtime, "parallel", "run", *where, "--host", "claude", "--workers", "4")
    assert code == 0 and report["headline"].startswith("4 of 4 sections are in")
    assert f"{AUTH}/section-01-auth" in [row["section"] for row in report["sections"]] and (project / AUTH).as_posix() in report["next_command"]
    assert BILLING in str(run(runtime, "parallel", "status", *where)[1]["other_units"])


def test_every_way_out_of_a_decision_is_a_command(runtime, hosts, tmp_path):
    """What the output shows can be run as it stands."""
    repo = plan_repo(tmp_path, {**PAIR, THREE: Part(PARTS[THREE].owns)}, files={"shared.txt": ""})
    hosts.play(one=["outside"], two=["ask"], three=["limit"])
    while len(build(runtime, repo, "--host", "claude", "--workers", "3", code=1)["decide"]) < 3:
        pass  # It answers as soon as there is something new to decide.
    status, parser = parallel(runtime, repo, "status"), runtime.cli.build_parser()
    shown = [way for item in status["decide"] for way in item["ways"].values()] + [status["next_command"]]
    assert len(shown) >= 7, shown
    for command in shown:
        do_git(command) if command.startswith("git ") else parser.parse_args(shlex.split(command)[2:])


@pytest.mark.skipif(os.name == "nt", reason="A name with these characters cannot be made on Windows")
def test_a_plan_with_an_odd_name(runtime, hosts, tmp_path):
    """Spaces and quotes in the paths reach the agents, the commands and the branches whole."""
    folder = tmp_path / "it's a \"place\" $HOME"
    folder.mkdir()
    repo = plan_repo(folder, PAIR)
    odd = repo / "planning/my plan (new)"
    (repo / PLAN).rename(odd)
    commit(repo, "rename the plan")
    code, report = run(runtime, "parallel", "run", "--planning-dir", str(odd), "--target-dir", str(repo), "--host", "claude", "--host", "codex")
    assert code == 0 and report["state"] == "in" and all(len(hosts.log(name)) == 1 for name in PAIR), report


def test_help_names_the_parallel_commands(runtime, tmp_path):
    code, found = run(runtime, "help", "--target-dir", str(tmp_path), "--question", "Can four agents build this plan at once?")
    assert code == 0 and found["topic"] == "parallel" and {"parallel plan", "parallel run", "parallel status"} <= set(found["commands"]), found


@pytest.mark.parametrize("page", ["docs7/parallel.mdx", "skills/implement/references/parallel.md"])
def test_every_shown_command_parses(runtime, page, capsys):
    """Commands and options as the guide and the agent's reference write them, also in the middle of a sentence."""
    text = (ROOT / page).read_text(encoding="utf-8")
    shown = [line.removesuffix(" --pretty") for line in re.findall(r'^python3 "[^"]+" (parallel .+)$', text, re.MULTILINE)]
    inline = [f"{command} --planning-dir plan" for command in re.findall(r"`(parallel [a-z]+(?: -[^`]+)?)`", text)]
    assert len(shown) >= 3 and {line.split()[1] for line in [*shown, *inline]} >= {"plan", "run", "status", "start", "merge", "stop"}
    parser = runtime.cli.build_parser()
    for command in [*shown, *inline]:
        parser.parse_args([*shlex.split(command), *(["--section", "one"] if command.startswith("parallel resume --pl") else [])])
    for option in re.findall(r"`(--[a-z-]+ [^`]+)`", text):
        parser.parse_args(["parallel", "run", "--planning-dir", "plan", *shlex.split(option)])
    with pytest.raises(SystemExit):
        parser.parse_args(["parallel", "run", "--help"])
    assert set(re.findall(r"`(--[a-z-]+)`", text)) <= set(re.findall(r"--[a-z-]+", capsys.readouterr().out))
