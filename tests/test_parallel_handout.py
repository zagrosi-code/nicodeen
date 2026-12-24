"""What a worker of a parallel build is handed: a worktree that can run the checks, and one page with what its section needs."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import shlex
import sys

import pytest

from attestation_support import PLAN, commit, forge as load, git, run
from forge_test_helpers import run_text
from parallel_support import Hosts, Part, desk, parallel, plan_repo, planned_project, there, write_files
from runtime_support import runtime_scope
from test_project_ledger import AUTH, BILLING

ONE, TWO, THREE = "section-01-one", "section-02-two", "section-03-three"
PARTS = {ONE: Part(("src/one.py", "tests/test_one.py")), TWO: Part(("src/two.py", "tests/test_two.py")),
         THREE: Part(("src/three.py",), after=(ONE,), text="\nOnly the third section knows about zebras.\n")}


@pytest.fixture(scope="module")
def runtime():
    with runtime_scope():
        yield load()


@pytest.fixture
def hosts(tmp_path, monkeypatch):
    return Hosts(tmp_path / "bin", monkeypatch)


def start(runtime, repo: Path, *args: str, code: int = 0) -> dict:
    return parallel(runtime, repo, "start", "--host", "claude", *args, code=code)


def page(repo: Path, section: str) -> str:
    return (desk(repo, section) / PLAN / f"implementation/verification/parallel/{section}-worker.md").read_text(encoding="utf-8")


def ledger(repo: Path) -> dict:
    return json.loads(next((repo / ".git/nicodeen-parallel").glob("*/run.json")).read_text(encoding="utf-8"))


def test_worktree_can_run_the_checks(runtime, hosts, tmp_path):
    """The worktree gets the installs and the local files that the checkout has, and the plan as it is now."""
    installs = Path(hosts.folder) / ("npm.cmd" if os.name == "nt" else "npm")
    installs.write_text("@mkdir node_modules\n@echo %*> node_modules\\ran\n@echo again> package-lock.json\n" if os.name == "nt" else
                        '#!/bin/sh\nmkdir node_modules && echo "$@" > node_modules/ran && echo again > package-lock.json\n')
    installs.chmod(0o755)
    repo = plan_repo(tmp_path, PARTS, files={"web/package-lock.json": "{}", ".worktreeinclude": "*.env\n"}, ignore="node_modules/\n*.env\n.cache/\n")
    write_files(repo, {"web/node_modules/there": "", "local.env": "PORT=1\n", ".cache/big": "big", "notes.txt": "mine"})
    (repo / PLAN / "sections" / f"{TWO}.md").write_text((repo / PLAN / "sections" / f"{TWO}.md").read_text() + "\nNobody committed this line.\n")
    git(repo, "checkout", "-q", "--detach")
    report = start(runtime, repo, "--workers", "2")
    assert [row["section"] for row in report["start"]] == [ONE, TWO] and list(report["not_in"]) == [THREE]
    assert "on no branch" in report["notes"][0] and "notes.txt" in report["notes"][1], report["notes"]
    for number, section in enumerate((ONE, TWO), 1):
        folder = desk(repo, section)
        assert (folder / "web/node_modules/ran").read_text().split()[0] == "ci"
        assert (folder / "local.env").read_text() == "PORT=1\n" and not (folder / ".cache").exists() and not (folder / "notes.txt").exists()
        assert git(folder, "rev-parse", "HEAD", "--abbrev-ref", "HEAD").split() == [git(repo, "rev-parse", "HEAD"), f"nicodeen/feature/{section}"]
        assert not git(folder, "status", "--porcelain", "--", ":/", f":(exclude,top){PLAN}"), "only the plan differs from the commit"
        assert f"You are worker {number}." in page(repo, section) and f"port {4000 + number}" in page(repo, section)
    assert "Nobody committed this line." in page(repo, TWO) and "Nobody committed" not in page(repo, ONE)
    assert "zebras" not in page(repo, ONE) + page(repo, TWO), "a page holds its own section alone"
    folder = desk(repo, ONE)
    write_files(folder, {name: "" for name in PARTS[ONE].owns})
    code, ran = run(runtime, "implement-verify", "--planning-dir", str(folder / PLAN), "--target-dir", str(folder), "--section", ONE, "--", *there(*PARTS[ONE].owns))
    assert (code, ran["outcome"]) == (0, "passed"), ran


def test_failed_set_up_leaves_nothing(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PARTS)
    broken = f'"{sys.executable}" -c "raise SystemExit(\'no network\')"'
    report = start(runtime, repo, "--workers", "2", "--setup", broken, code=1)
    assert set(report["not_in"]) >= {ONE, TWO} and "no network" in report["not_in"][ONE] and not report["start"]
    assert not (repo.parent / "repo-workers").exists() and not ledger(repo)["workers"]
    assert git(repo, "branch", "--format=%(refname:short)").split() == [git(repo, "branch", "--show-current")]
    assert len(git(repo, "worktree", "list").splitlines()) == 1
    assert len(start(runtime, repo, "--setup", f'"{sys.executable}" --version')["start"]) == 2


class Killed(BaseException):
    """The coordinator's process ends here."""


@pytest.mark.parametrize("how", (OSError("no space left"), Killed()))
def test_a_worktree_that_is_half_made_goes(runtime, hosts, tmp_path, monkeypatch, how):
    """What fails is taken back at once, and what a killed command leaves by the next one."""
    repo = plan_repo(tmp_path, PARTS)
    with monkeypatch.context() as patch:
        def fail(*args):
            if isinstance(how, Killed):  # Git holds one that it is still making.
                (repo / ".git/worktrees" / ONE / "locked").write_text("initializing\n")
            raise how
        patch.setattr(runtime.parallel_worktree, "give_plan", fail)
        if isinstance(how, Killed):
            with pytest.raises(Killed):
                start(runtime, repo, "--workers", "1")
            assert desk(repo, ONE).is_dir() and parallel(runtime, repo, "status")["sections"][0]["now"] == "being set up"
        else:
            assert start(runtime, repo, "--workers", "1", code=1)["not_in"][ONE] == "no space left"
            assert not (repo.parent / "repo-workers").exists() and not ledger(repo)["workers"]
            assert not git(repo, "branch", "--list", "nicodeen/*")
    report = start(runtime, repo, "--workers", "1")
    assert report["start"][0]["worktree"] == str(desk(repo, ONE)) and len(git(repo, "worktree", "list").splitlines()) == 2
    assert git(repo, "branch", "--list", "nicodeen/*", "--format=%(refname:short)") == f"nicodeen/feature/{ONE}"


def test_a_worktree_that_lacks_something_is_not_handed_out(runtime, hosts, tmp_path):
    """A check that passed for this plan before is tried in the first worktree."""
    repo = plan_repo(tmp_path, PARTS, ignore="settings.local\n")
    write_files(repo, {"settings.local": "x"})
    run(runtime, "implement-verify", "--planning-dir", str(repo / PLAN), "--target-dir", str(repo), "--section", ONE, "--", *there("settings.local"))
    report = start(runtime, repo, "--workers", "1", code=1)
    assert "the worktree lacks something" in report["not_in"][ONE] and "settings.local" in report["not_in"][ONE]


def test_start_lines_fit_each_host(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, {name: Part(part.owns) for name, part in PARTS.items()})
    gemini = hosts.folder / ("gemini.cmd" if os.name == "nt" else "gemini")
    gemini.write_text("")
    gemini.chmod(0o755)
    report = parallel(runtime, repo, "start", "--workers", "3", "--host", "claude", "--host", "codex", "--host", "gemini")
    lines = {row["section"]: row["terminal"] for row in report["start"]}
    for section, host in ((ONE, "claude"), (TWO, "codex -C"), (THREE, "gemini -i")):
        row = next(row for row in report["start"] if row["section"] == section)
        file = desk(repo, section) / PLAN / f"implementation/verification/parallel/{section}-worker.md"
        assert row["agent"] == f"Read {file} and do exactly what it says." and row["worktree"] == str(desk(repo, section))
        assert host in lines[section] and str(desk(repo, section)) in lines[section] and str(file) in lines[section]
    text = run_text("parallel", "status", "--planning-dir", str(repo / PLAN), "--target-dir", str(repo), "--pretty")
    assert text.splitlines()[0] == "0 of 3 sections are in, 3 handed out."
    assert f"  {ONE}: not started, nothing shows that anybody works on it [claude]" in text.splitlines()


def test_the_word_of_whoever_started_an_agent_ends_it(runtime, hosts, tmp_path):
    """Nothing here sees the end of an agent that somebody else started: what they say counts, and a long silence does."""
    repo = plan_repo(tmp_path, PARTS)
    start(runtime, repo, "--workers", "2")
    for section in (ONE, TWO):
        write_files(desk(repo, section), {PARTS[section].owns[0]: "half\n"})
    assert "is being built. Stop it first" in parallel(runtime, repo, "resume", "--section", "one", code=1)["error"]
    said = parallel(runtime, repo, "stop", "--section", "one")
    assert said["stopped"] == [ONE] and "End it there too" in said["notes"][0]
    decide, = parallel(runtime, repo, "status")["decide"]
    assert (decide["section"], decide["says"]) == (ONE, "it was stopped") and "--launch" in decide["ways"]["start an agent on it"]
    row, = parallel(runtime, repo, "resume", "--section", "one")["start"]
    assert str(desk(repo, ONE)) in row["terminal"] and "You were interrupted" in page(repo, ONE)

    build, long_ago = runtime.parallel_ledger.find(repo / PLAN, repo), datetime.now(UTC) - timedelta(hours=2)
    runtime.parallel_ledger.change(build, TWO, attempts=[replace(build.workers[TWO].attempts[0], started_at=long_ago.isoformat())])
    for path in filter(Path.is_file, desk(repo, TWO).rglob("*")):
        os.utime(path, (long_ago.timestamp() + 60,) * 2)
    decide, = parallel(runtime, repo, "status")["decide"]
    assert (decide["section"], decide["says"]) == (TWO, "nothing shows that anybody works on it")
    said = parallel(runtime, repo, "stop", "--give-up", "--section", "two")
    assert said["not_in"] == {TWO: f"{desk(repo, TWO)} stays, because it has changes that are not committed: src/two.py"}
    assert list(ledger(repo)["workers"]) == [ONE] and [row["section"] for row in start(runtime, repo, "--workers", "3")["start"]] == [TWO]


def test_workers_hand_out_nothing(runtime, hosts, tmp_path, monkeypatch):
    repo = plan_repo(tmp_path, PARTS)
    start(runtime, repo, "--workers", "1")
    folder = desk(repo, ONE)
    for action in ("start", "run", "merge", "stop", "clean"):
        code, said = run(runtime, "parallel", action, "--planning-dir", str(folder / PLAN), "--target-dir", str(folder))
        assert code == 1 and f"This worktree is for {ONE} alone" in said["error"], action
    monkeypatch.setenv("NICODEEN_WORKER", "1")
    assert "A worker starts no other workers" in start(runtime, repo, code=1)["error"]


def test_the_coordinator_claims_the_files_on_a_team_board(runtime, hosts, tmp_path):
    """Without a claim nothing is handed out. With one, its workers need none of their own."""
    repo, board = plan_repo(tmp_path, PARTS), ("--target-dir", str(tmp_path / "repo"))
    git(tmp_path, "init", "-q", "--bare", "shared.git")
    git(repo, "remote", "add", "origin", str(tmp_path / "shared.git"))
    git(repo, "push", "-q", "origin", "HEAD")
    assert run(runtime, "team", "init", *board, "--remote", "origin", "--name", "Alex")[0] == 0
    commit(repo, "share a board")
    refused = start(runtime, repo, code=1)
    assert refused["error_code"] == "team-binding-required" and not (repo.parent / "repo-workers").exists()
    code, claim = run(runtime, "team", "start", *board, "--task", "Build the plan", "--host", "codex", "--planning-dir", str(repo / PLAN))
    assert code == 0, claim
    assert [row["section"] for row in start(runtime, repo, "--workers", "2")["start"]] == [ONE, TWO]
    folder = desk(repo, ONE)
    write_files(folder, {name: "" for name in PARTS[ONE].owns})
    code, ran = run(runtime, "implement-verify", "--planning-dir", str(folder / PLAN), "--target-dir", str(folder), "--section", ONE, "--", *there(*PARTS[ONE].owns))
    assert (code, ran["outcome"]) == (0, "passed"), ran


def test_the_coordinators_hooks_leave_a_worker_alone(runtime, hosts, tmp_path, monkeypatch):
    """They speak of the whole plan. A worker has its own page, and stops when its section is done."""
    repo = plan_repo(tmp_path, PARTS)
    run(runtime, "implement-setup", "--sections-dir", str(repo / PLAN / "sections"), "--target-dir", str(repo))
    run(runtime, "implement-verify", "--planning-dir", str(repo / PLAN), "--target-dir", str(repo), "--section", TWO, "--", *there("source.py"))
    start(runtime, repo, "--workers", "1")
    for hook, more in (("stop", {}), ("compact", {"source": "compact"})):
        event = {"hook_event_name": runtime.hooks.HOOKS[hook][0], **more}
        monkeypatch.chdir(repo)
        assert runtime.hooks.answer(hook, event, repo / PLAN), hook
        monkeypatch.chdir(desk(repo, ONE) / "planning")
        assert runtime.hooks.answer(hook, event, repo / PLAN) is None, hook


def test_a_coordinator_that_forgot_is_told_of_its_agents(runtime, hosts, tmp_path):
    """After a compaction or in a new session, the plan's status leads back to the build, not to a section that an agent holds."""
    repo = plan_repo(tmp_path, PARTS)
    run(runtime, "implement-setup", "--sections-dir", str(repo / PLAN / "sections"), "--target-dir", str(repo))
    before = run(runtime, "status", "--path", str(repo / PLAN))[1]
    start(runtime, repo, "--workers", "1")
    for asked in (("status", "--path", str(repo / PLAN)), ("next-section", "--planning-dir", str(repo / PLAN))):
        code, now = run(runtime, *asked)
        assert code == 0 and (now["with_agents"], now["command_at_work"], now["next_section"]) == ([ONE], False, None), now
        assert now["next_action"] == f"see how the parallel build stands: agents hold {ONE}. Build, commit and record nothing here meanwhile"
        stands = run(runtime, *shlex.split(now["next_command"])[2:])[1]
        assert "parallel merge" in stands["next_command"], "its agents were started by hand, so no headless ones join them"
    brief = runtime.hooks.answer("compact", {"hook_event_name": "SessionStart", "source": "compact"}, repo / PLAN)["hookSpecificOutput"]["additionalContext"]
    assert "- Section: none active\n- Next action: see how the parallel build stands" in brief
    assert runtime.hooks.answer("scope", {"hook_event_name": "UserPromptSubmit"}, repo / PLAN) is None, "no section is the coordinator's own"
    stop = runtime.hooks.answer("stop", {"hook_event_name": "Stop"}, repo / PLAN)
    assert stop["decision"] == "block" and "is not finished. If its agents are at work and nothing waits for you, end again. Else see how" in stop["reason"]
    build = runtime.parallel_ledger.find(repo / PLAN, repo)
    with (build.folder / "coordinator.lock").open("r+b") as handle, runtime.storage.exclusive_lock(handle.fileno(), 5, TimeoutError):
        assert runtime.hooks.answer("stop", {"hook_event_name": "Stop"}, repo / PLAN) is None, "the command that builds ends by itself"
    folder = desk(repo, ONE)
    assert "with_agents" not in run(runtime, "status", "--path", str(folder / PLAN))[1], "the worker's copy of the plan is no build's"
    book, = (repo / ".git/nicodeen-parallel").glob("*/run.json")
    saved = book.read_text(encoding="utf-8")
    book.write_text("{", encoding="utf-8")
    assert "it is the ledger of a parallel build, and damaged" in run(runtime, "status", "--path", str(repo / PLAN))[1]["next_action"]
    book.write_text(saved, encoding="utf-8")
    git(repo, "worktree", "remove", "--force", str(folder))
    assert run(runtime, "status", "--path", str(repo / PLAN))[1]["next_action"] == before["next_action"], "it was given up"


def test_one_command_coordinates_at_a_time(runtime, hosts, tmp_path):
    """The lock is held by the process, so that nothing is left to clear after one that was killed."""
    repo = plan_repo(tmp_path, PARTS)
    start(runtime, repo, "--workers", "1")
    build = runtime.parallel_ledger.find(repo / PLAN, repo)
    with runtime.parallel_ledger._alone(build.folder / "coordinator.lock", repo / PLAN):
        said = parallel(runtime, repo, "merge", code=1)["error"]
        assert "Another command is building feature with several agents since" in said and f"(process {os.getpid()})" in said
        assert parallel(runtime, repo, "status")["next_action"] == "A command builds it now: wait for that."
    assert start(runtime, repo, "--workers", "1", code=1)["not_in"][TWO] == "every worker is busy", "its agent may have just begun"
    assert start(runtime, repo, "--workers", "2")["start"][0]["section"] == TWO


def test_one_checkout_takes_one_build(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PARTS)
    with (repo / ".git/nicodeen-coordinator.lock").open("a+b") as handle, runtime.storage.exclusive_lock(handle.fileno(), 5, TimeoutError):
        assert "Another command is building with several agents here" in start(runtime, repo, code=1)["error"], "also before it hands anything out"
    start(runtime, repo, "--workers", "1")
    other = repo / "planning/other"
    (repo / PLAN).rename(other)
    commit(repo, "move the plan")
    code, said = run(runtime, "parallel", "start", "--planning-dir", str(other), "--target-dir", str(repo), "--host", "claude")
    assert code == 1 and "is being built with several agents in this checkout too" in said["error"]


def test_a_build_stays_on_its_branch(runtime, hosts, tmp_path):
    """Nothing is merged where it does not belong. A branch under a new name is the same one, and giving up works anywhere."""
    repo = plan_repo(tmp_path, PARTS)
    start(runtime, repo, "--workers", "1")
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "-c", "other")
    for action in ("merge", "start"):
        said = parallel(runtime, repo, action, code=1)["error"]
        assert said == f"feature is being built into the branch {branch}, and this checkout is on other: go back with git switch {branch}."
    git(repo, "branch", "-q", "-m", branch, "renamed")
    assert start(runtime, repo, "--workers", "2")["start"][0]["section"] == TWO
    git(repo, "commit", "-q", "--amend", "-m", "another history")
    assert f"{ONE}, {TWO} builds on commits that other does not have" in parallel(runtime, repo, "merge", code=1)["error"]
    assert parallel(runtime, repo, "stop", "--give-up")["success"] and not ledger(repo)["workers"]


@pytest.mark.parametrize("damage", ("{", '{"version": 1, "workers": {}}', '{"version": 99}'))
def test_a_damaged_ledger_is_named(runtime, hosts, tmp_path, damage):
    repo = plan_repo(tmp_path, {ONE: PARTS[ONE]})
    start(runtime, repo)
    path = next((repo / ".git/nicodeen-parallel").glob("*/run.json"))
    path.write_text(damage)
    code, said = run(runtime, "parallel", "status", "--planning-dir", str(repo / PLAN), "--target-dir", str(repo))
    assert code == 1 and str(path) in said["error"]


def test_changes_that_no_commit_has_stop_the_hand_out(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PARTS)
    (repo / "source.py").write_text("value = 2\n")
    report = start(runtime, repo, code=1)
    assert "no commit has your changes to source.py" in report["not_in"][ONE] and not (repo.parent / "repo-workers").exists()
    commit(repo)
    assert start(runtime, repo)["start"]


def test_a_worktree_that_somebody_removed_is_made_again(runtime, hosts, tmp_path):
    repo = plan_repo(tmp_path, PARTS)
    start(runtime, repo, "--workers", "1")
    git(repo, "worktree", "remove", "--force", str(desk(repo, ONE)))
    report = start(runtime, repo, "--workers", "1")
    assert [row["section"] for row in report["start"]] == [ONE] and (desk(repo, ONE) / "check.py").is_file()


def test_plan_and_code_in_places_of_their_own(runtime, hosts, tmp_path):
    """A plan outside the repository, code in a folder of it, and worktrees inside the checkout."""
    repo = plan_repo(tmp_path, PARTS)
    (repo / "app").mkdir()
    git(repo, "mv", "check.py", "source.py", "app/")
    away = tmp_path / "plans/feature"
    away.parent.mkdir()
    (repo / PLAN).rename(away)
    commit(repo, "move both")
    code, report = run(runtime, "parallel", "start", "--planning-dir", str(away), "--target-dir", str(repo / "app"), "--host", "claude", "--worktrees", "tmp/work", "--workers", "1")
    folder = repo / "tmp/work/feature" / ONE
    assert code == 0 and report["start"][0]["worktree"] == str(folder)
    assert not git(repo, "status", "--porcelain"), "Git does not list the worktrees"
    copy = folder / ".nicodeen/plans/feature"
    assert (copy / f"implementation/verification/parallel/{ONE}-worker.md").is_file()
    write_files(folder / "app", {name: "" for name in PARTS[ONE].owns})
    code, ran = run(runtime, "implement-verify", "--planning-dir", str(copy), "--target-dir", str(folder / "app"), "--section", ONE, "--", *there(*PARTS[ONE].owns))
    assert (code, ran["outcome"]) == (0, "passed"), ran


def test_units_of_a_project_are_handed_out_together(runtime, hosts, tmp_path):
    repo, project = planned_project(tmp_path)
    where = ("--project-dir", str(project), "--target-dir", str(repo))
    code, report = run(runtime, "parallel", "start", *where, "--host", "claude", "--workers", "3")
    assert code == 0 and [row["section"] for row in report["start"]] == [f"{AUTH}/section-01-auth", f"{AUTH}/section-02-auths", "03-search/section-01-search"]
    folder = repo.parent / "repo-workers/project/03-search/section-01-search"
    assert report["start"][2]["worktree"] == str(folder)
    assert (folder / "project/03-search/implementation/verification/parallel/section-01-search-worker.md").is_file()
    code, status = run(runtime, "parallel", "status", *where)
    assert status["other_units"][BILLING] == f"waits for {AUTH}" and "--project-dir" in status["next_command"]


@pytest.mark.parametrize(("text", "expected"), (
    ("Test command: `pytest tests/test_a.py`.", [["pytest", "tests/test_a.py"]]),
    ("- **Command:** npm test -- cart", [["npm", "test", "--", "cart"]]),
    ("Command: `pytest tests/test_a.py`\nCommand: `pytest tests/test_b.py`", [["pytest", "tests/test_a.py"], ["pytest", "tests/test_b.py"]]),
    ("Run `go test ./cart` and look at `cart.go`.", [["go", "test", "./cart"]]),
    ("Command: eslint .", [["eslint", "."]]),
    ("Command: pytest tests/test_a.py.", [["pytest", "tests/test_a.py"]]),
    ("Command: `pytest 'unfinished`", []),
    ("Nothing is said about checks.", []),
))
def test_the_checks_that_a_section_names(runtime, text, expected):
    assert runtime.parallel_checks.named(text) == expected


@pytest.mark.parametrize(("line", "argv"), (
    ("CI=1 pytest tests/test_a.py", ["env", "CI=1", "pytest", "tests/test_a.py"]),
    (r'"C:\Program Files\node.exe" tests\cart.js', [r"C:\Program Files\node.exe", r"tests\cart.js"]),
    ("cd api && pytest", ["sh", "-c", "cd api && pytest"]),
    ("CI=1", []),
))
def test_a_line_as_a_program_gets_it(runtime, line, argv):
    assert runtime.parallel_checks.words(line) == argv
