"""Starting, stopping and killing a real run, whose sessions are a stand-in for the host's program."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from attestation_support import commit, forge, git, run
from forge_test_helpers import SCRIPT
from test_headless import wait_until
from test_policy import config
from test_project_ledger import AUTH, BILLING, SECTION, plan_auth, project_repo

HOST = '''
import json, pathlib, sys, time
here, args = pathlib.Path(__file__).parent, sys.argv[1:]
if args[0] in ("auth", "login"):
    print((here / "account").read_text())
    raise SystemExit
prompt = sys.stdin.buffer.read().decode("utf-8")
with (here / "calls").open("a", encoding="utf-8") as calls:
    calls.write(json.dumps([args, prompt]) + "\\n")
print(json.dumps({"type": "system", "subtype": "init", "session_id": "s"}), flush=True)
if (here / "tool").exists():
    print(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "1", "name": "Bash", "input": {}}]}}))
    print(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "1", "content": "ok"}]}}), flush=True)
while (here / "gate").exists():
    time.sleep(.05)
unit = prompt.partition("Build unit ")[2].split()[0]
status = {"version": 1, "mode": "state-first", "final": {"source": "captured", "outcome": "passed"}}
(pathlib.Path("project") / unit / "status.json").write_text(json.dumps(status), encoding="utf-8")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": f"Commit: feat: build {unit}",
                  "session_id": "s", "total_cost_usd": .5}))
'''
PLAN = '{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "max"}'


class House:
    """A project on its own branch, and a host program that builds a unit whenever it is asked to."""

    def __init__(self, tmp_path: Path, monkeypatch):
        self.root, self.project = project_repo(tmp_path)
        (self.root / ".gitignore").write_text("*.lock\n", encoding="utf-8")
        (self.root / "package.json").write_text('{"scripts": {"test": "node --test"}}', encoding="utf-8")
        git(self.root, "switch", "-q", "-c", "night")
        commit(self.root, "Start")
        self.hosts = tmp_path / "hosts"
        self.hosts.mkdir()
        (self.hosts / "host.py").write_text(HOST, encoding="utf-8")
        for name in ("claude", "codex"):
            if os.name == "nt":
                (self.hosts / f"{name}.cmd").write_text(f'@"{sys.executable}" "{self.hosts / "host.py"}" %*\n', encoding="utf-8")
            else:
                (self.hosts / name).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.hosts / "host.py"}" "$@"\n', encoding="utf-8")
                (self.hosts / name).chmod(0o755)
        self.account(PLAN)
        monkeypatch.setenv("PATH", f"{self.hosts}{os.pathsep}{os.environ['PATH']}")
        for name in ("ANTHROPIC_API_KEY", "CODEX_SANDBOX", "SANDBOX_RUNTIME"):
            monkeypatch.delenv(name, raising=False)

    def account(self, said: str) -> None:
        (self.hosts / "account").write_text(said, encoding="utf-8")

    def start(self, *options: str) -> tuple[int, dict]:
        return run(forge(), "overnight", "start", "--path", str(self.project), *options)

    def helper(self, *args: str) -> dict:
        """As an agent or a terminal runs it: a process that is over long before the run is."""
        done = subprocess.run([sys.executable, str(SCRIPT), "overnight", args[0], "--path", str(self.project), *args[1:]],
                              capture_output=True, text=True, encoding="utf-8", timeout=180)
        return json.loads(done.stdout)

    def approved(self, *options: str) -> list[str]:
        return [*options, "--approve", self.start(*options)[1]["next_command"].split()[-1]]

    def calls(self) -> list:
        path = self.hosts / "calls"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    @property
    def state(self) -> dict:
        return json.loads((self.root / ".git/nicodeen/overnight/run.json").read_text(encoding="utf-8"))

    def over(self) -> bool:
        return wait_until(lambda: self.state["ended"] and forge().unattended.running(self.root) is None, 120)


@pytest.fixture
def house(tmp_path, monkeypatch):
    return House(tmp_path, monkeypatch)


def test_nothing_starts_before_the_user_agrees_to_exactly_what_it_may_do(house):
    code, said = house.start("--until", "07:00")
    assert code == 1 and said["error_code"] == "approval-required" and not house.calls()
    assert said["units_left"] == [AUTH, BILLING] and said["first_step"].startswith(f"plan unit {AUTH}")
    assert said["may"][1] == "run `npm run test`, `npm test`, with any arguments" and "push, release, deploy or publish" in said["never"]
    assert "07:00" in said["ends"][0] and "--max-budget-usd 20" in said["session_command"]
    assert any("cannot install packages" in note for note in said["notes"])
    agreed = said["next_command"].split()[-1]
    code, other = house.start("--until", "07:00", "--allow", "npm install", "--approve", agreed)
    assert code == 1 and "That approval is for something else" in other["error"] and not house.calls()
    assert other["may"][1] == "run `npm install`, `npm run test`, `npm test`, with any arguments"
    assert other["next_command"].split()[-1] != agreed


def test_a_yes_covers_no_other_limit_host_or_way_to_work(house):
    agreed = house.approved("--until", "07:00")
    for more in (["--max-usd", "50"], ["--max-tokens", "1000"], ["--session-usd", "5"], ["--model", "opus"], ["--each", "section"],
                 ["--sandbox"], ["--until", "08:00"], ["--host", "codex"], ["--host", "codex", "--network"]):
        code, said = house.start(*agreed, *more)
        assert code == 1 and "That approval is for something else" in said["error"], (more, said)
    assert not house.calls()


def test_a_yes_to_what_the_plan_pays_for_is_none_to_a_bill(house):
    agreed = house.approved("--max-usd", "2")
    house.account('{"loggedIn": true, "authMethod": "api_key"}')
    code, said = house.start(*agreed)
    assert code == 1 and "That approval is for something else" in said["error"] and not house.calls()
    assert "Every token is billed to your api_key account." in said["notes"]


def test_the_printed_command_means_the_same_wherever_it_is_typed(house, monkeypatch):
    house.account("Logged in using ChatGPT")
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "t")
    printed = house.start("--hours", "1.23456789")[1]["next_command"]
    monkeypatch.delenv("CODEX_THREAD_ID")
    assert " --host codex " in printed and house.start("--host", "codex", "--hours", "1.23456789")[1]["next_command"] == printed
    assert " --hours 1.23456789 " in printed


def test_a_repository_with_a_team_board_is_left_to_the_team(house):
    (house.root / ".nicodeen").mkdir()
    (house.root / ".nicodeen/team.json").write_text("{}", encoding="utf-8")
    commit(house.root, "Join the team")
    code, said = house.start()
    assert code == 1 and "team board, where work is claimed" in said["error"]


def test_what_the_users_own_settings_let_out_of_a_sandbox_is_named(house, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    for path, sandbox in ((tmp_path / "claude/settings.json", {"excludedCommands": ["docker *"], "enabled": True}),
                          (house.root / ".claude/settings.json", {"network": {"allowedDomains": ["example.com"]}})):
        path.parent.mkdir()
        path.write_text(json.dumps({"sandbox": sandbox, "permissions": {"allow": ["Bash(secret *)"]}}), encoding="utf-8")
    commit(house.root, "Settings")
    notes = " ".join(house.start("--sandbox")[1]["notes"])
    assert "Your own Claude Code settings let more out of the sandbox: `docker *`, example.com." in notes and "secret" not in notes
    assert "out of the sandbox" not in " ".join(house.start()[1]["notes"])


def test_a_run_of_another_version_is_left_to_it(house):
    folder = house.root / ".git/nicodeen/overnight"
    folder.mkdir(parents=True)
    (folder / "run.json").write_text('{"version": 2, "ended": null, "sessions": []}', encoding="utf-8")
    for action in ("start", "stop", "report"):
        code, said = run(forge(), "overnight", action, "--path", str(house.project))
        assert code == 1 and "Another version of nicodeen wrote" in said["error"], said


def test_a_run_goes_on_by_itself_and_tells_what_it_did(house):
    git(house.root, "branch", "-m", "main")
    git(house.root, "branch", "overnight/project")  # The last run's, merged since.
    assert house.start()[1]["may"][0].endswith("commit on overnight/project-2, a new branch from main")
    assert git(house.root, "branch", "--show-current") == "main"
    said = house.helper("start", *house.approved())
    assert said["started"] and "overnight stop" in said["stop_command"], said
    assert house.over(), house.state
    assert house.state["ended"]["how"] == "complete" and [entry["unit"] for entry in house.state["rounds"]] == [AUTH, BILLING]
    assert git(house.root, "log", "-2", "--format=%s").splitlines() == [f"feat: build {BILLING}", f"feat: build {AUTH}"]
    (args, prompt), _ = house.calls()
    assert args[0] == "-p" and str(house.root / ".git/nicodeen/overnight/settings.json") in args and AUTH in prompt
    report = house.helper("report")
    assert report["run"]["how"] == "complete" and report["cost"]["dollars"] == 1.0 and report["run"]["branch"] == "overnight/project-2"
    code, said = house.start()
    assert code == 1 and "nothing to build now" in said["error"]


def test_a_killed_run_goes_on_with_the_session_that_outlived_it(house):
    gate = house.hosts / "gate"
    gate.touch()
    go = house.approved()
    house.helper("start", *go)
    assert wait_until(house.calls)
    os.kill(house.state["pid"], signal.SIGTERM)
    assert wait_until(lambda: forge().unattended.running(house.root) is None)
    assert house.helper("report")["run"] | {"state": "cut off", "session_still_works": True} == house.helper("report")["run"]
    deadline = house.state["ends"]
    unit = plan_auth(house.root, house.project)  # A half-written plan already names commands nobody was asked about.
    section = unit / "sections" / f"{SECTION}.md"
    section.write_text(section.read_text(encoding="utf-8") + "\nCommand: `node other.js`\n", encoding="utf-8")
    assert house.start("--hours", "3", *go)[1]["error_code"] == "approval-required"
    assert house.helper("start", *go)["started"]
    gate.unlink()
    assert house.over() and house.state["ended"]["how"] == "complete"
    assert [entry["how"] for entry in house.state["rounds"]] == ["finished", "finished"] and len(house.calls()) == 2
    assert house.state["ends"] == deadline


def test_a_run_is_stopped_together_with_its_session(house):
    (house.hosts / "gate").touch()
    go = house.approved()
    house.helper("start", *go)
    assert wait_until(house.calls)
    assert "is going on here already" in house.helper("start", *go)["error"]
    other = house.root / "other"
    other.mkdir()
    (other / "project-manifest.md").write_text("# Other\n", encoding="utf-8")
    code, said = run(forge(), "overnight", "stop", "--path", str(other))
    assert code == 1 and f"The run here builds {house.project}" in said["error"]
    assert house.helper("stop")["stopped"] and house.state["ended"]["how"] == "stopped"
    folder = house.root / ".git/nicodeen/overnight/rounds/0001"
    assert not forge().headless.running(folder) and house.state["rounds"][0]["how"] == "stopped"
    assert house.helper("stop")["next_action"].startswith("nothing to stop")


def test_a_run_in_a_terminal_can_let_its_session_finish(house):
    (house.hosts / "gate").touch()
    process = subprocess.Popen([sys.executable, str(SCRIPT), "overnight", "start", "--path", str(house.project), *house.approved(),
                                "--foreground"], stdout=subprocess.PIPE)
    assert wait_until(house.calls)
    assert not house.helper("stop", "--after-session")["stopped"]
    (house.hosts / "gate").unlink()
    said = json.loads(process.communicate(timeout=120)[0])
    assert said["ended"] == "stopped" and [entry["how"] for entry in house.state["rounds"]] == ["finished"]


def changed(house) -> None:
    (house.root / "notes.txt").write_text("Mine.\n", encoding="utf-8")


@pytest.mark.parametrize("prepare, options, said", [
    (lambda house: (git(house.root, "branch", "-m", "main"), git(house.root, "switch", "-q", "-c", "overnight/project"),
                    git(house.root, "commit", "-q", "--allow-empty", "-m", "Last night"), git(house.root, "switch", "-q", "main")), (),
     "overnight/project holds work that main does not: go on there with `git switch overnight/project`, or merge it first."),
    (lambda house: git(house.root, "switch", "-q", "--detach"), (), "No branch is checked out here"),
    (changed, (), "Commit your own changes first, or put them where Git ignores them, since sessions commit what they find: notes.txt"),
    (lambda house: os.environ.update(CODEX_SANDBOX="seatbelt"), (), "itself runs in a sandbox"),
    (lambda house: house.account('{"loggedIn": false}'), (), "run `claude auth login` first"),
    (lambda house: house.account('{"loggedIn": true, "authMethod": "api_key"}'), (),
     "billed to your api_key account: say the most it may use with --max-usd"),
    (lambda house: os.environ.update(ANTHROPIC_API_KEY="set"), (), "billed to ANTHROPIC_API_KEY"),
    (None, ("--allow", "git push"), "`git push` reaches others, and what is published waits for you"),
    (None, ("--allow", "*"), "--allow takes the words a command starts with"),
    (None, ("--until", "late"), "--until takes a time such as 07:00"), (None, ("--hours", "0"), "--hours takes up to 168"),
    (None, ("--network",), "--network opens Codex's sandbox"), (None, ("--host", "codex", "--sandbox"), "--sandbox is Claude Code's"),
    (None, ("--host", "codex", "--allow", "npm test"), "--allow is for Claude Code"),
    (None, ("--host", "codex", "--max-usd", "5"), "use --max-tokens instead")])
def test_what_cannot_go_well_is_refused_before_anything_runs(house, monkeypatch, prepare, options, said):
    monkeypatch.setattr(os, "environ", os.environ.copy() if os.name == "nt" else os.environ)
    for name in ("CODEX_SANDBOX", "ANTHROPIC_API_KEY"):  # Set again by a case, and gone with the test.
        monkeypatch.setenv(name, "")
    if prepare:
        prepare(house)
    code, payload = house.start(*options)
    assert code == 1 and said in payload["error"], payload
    assert not (house.root / ".git/nicodeen/overnight/run.json").exists()


def test_what_the_user_wrote_is_committed_before_the_first_session(house):
    question = house.project / "notes.md"
    question.write_text("Written tonight.", encoding="utf-8")
    hook = house.root / ".git/hooks/commit-msg"
    hook.write_text("#!/bin/sh\necho 'no ticket number' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    approved = house.approved("--foreground")
    code, said = house.start(*approved)
    assert code == 1 and "Git refuses that here" in said["error"] and "no ticket number" in said["error"] and not house.calls()
    hook.unlink()
    assert house.start(*approved)[0] == 0
    first = git(house.root, "log", "--format=%H %s", "--reverse", "--grep=^docs: keep project as it was").splitlines()[0]
    assert "project/notes.md" in git(house.root, "show", "--name-only", "--format=", first.split()[0])


def test_a_plan_on_its_own_is_no_run(house):
    unit = house.root / "alone"
    unit.mkdir()
    (unit / "spec.md").write_text("REQ-001: Build it.\n", encoding="utf-8")
    code, said = run(forge(), "overnight", "start", "--path", str(unit))
    assert code == 1 and "is no project: a run builds one unit after another" in said["error"]


def test_the_policy_decides_whether_sessions_may_publish(house):
    config(house.root, {"publishing": "decide", "money": "decide"})
    commit(house.root, "Let it publish")
    _, said = house.start("--allow", "git push")
    assert said["error_code"] == "approval-required" and "`git push`" in said["may"][1]
    assert not any("push, release" in line for line in said["never"])
    assert any("your policy leaves money to the agent" in note for note in said["notes"])


def test_a_changed_policy_needs_the_users_yes_again(house):
    go = house.approved()
    house.helper("start", *go)
    assert house.over()
    (house.project / BILLING / "status.json").unlink()
    config(house.root, {"security": "decide"})
    commit(house.root, "Again")
    code, said = house.start(*go)
    assert code == 1 and said["changed_since_last_run"] == [
        "sign-in, permissions, secrets and personal data: it decides by itself and logs it"]


def test_a_codex_run_works_in_its_sandbox_and_leaves_the_commit_to_the_run(house):
    house.account("Logged in using ChatGPT")
    _, said = house.start("--host", "codex")
    assert ("run any command in a sandbox, which writes only in this checkout and in temporary folders, and reaches no network"
            in said["may"])
    assert "codex exec --json -s workspace-write" in said["session_command"].replace(str(house.hosts) + os.sep, "")
    asked = {"host": "codex", "project": "project", "each": "unit", "commands": None, "network": False}
    session = forge().overnight_session
    prompt = session.prompt(asked, forge().overnight_units.Step(AUTH, "plan it"), "07:00")
    assert "skills/nicodeen/SKILL.md and follow it" in prompt.replace(os.sep, "/") and "`Commit: `" in prompt
    house.account("Logged in using an API key")
    assert "say the most it may use with --max-tokens" in house.start("--host", "codex")[1]["error"]


def test_the_checks_a_plan_names_are_offered_without_what_they_ran_on(house):
    unit = plan_auth(house.root, house.project)
    section = unit / "sections" / f"{SECTION}.md"
    section.write_text(section.read_text(encoding="utf-8") + "\nCommand: `node --test test/cart.test.js`\nCommand: <test command>\n",
                       encoding="utf-8")
    session = forge().overnight_session
    found = session.commands(house.root, house.project)
    assert ["node", "--test"] in found[0] and ["npm", "run", "test"] in found[0]
    section.write_text(section.read_text(encoding="utf-8") + "\ntest_command: TODO\n", encoding="utf-8")
    assert session.commands(house.root, house.project) == found


@pytest.mark.parametrize("line, stem", [
    ("pytest tests/test_a.py -q", "pytest"), ("uv run pytest -q tests", "uv run pytest"),
    ("python -m unittest tests.test_a", "python -m unittest"),
    ("./gradlew test --tests CartTest", "./gradlew test"), ("npx tsc --noEmit", "npx tsc"), ("go test ./cart/...", "go test"),
    ("vendor/bin/phpunit tests/CartTest.php", "vendor/bin/phpunit"), ("python manage.py test shop", "python manage.py test"),
    # Without the word that makes them a check, these would allow anything.
    *((line, line) for line in (
        "pnpm --filter @shop/api test", "npm --prefix web/app test", "make -C web/app test", "timeout 60 scripts/test.sh",
        "uv run scripts/check.py", "docker compose -f x.yml run --rm app npm test", "psql -f tests/check.sql",
        "node --import tsx --test-name-pattern=a deploy.js"))])
def test_a_check_is_cut_only_after_the_word_that_makes_it_one(line, stem):
    assert forge().overnight_session._stem(line.split()) == stem.split()


def test_scripts_that_reach_others_or_throw_data_away_wait_for_the_user(house):
    scripts = ["test", "build", "typecheck", "dev", "deploy:test", "reset-test-db", "release:check"]
    (house.root / "package.json").write_text(json.dumps({"scripts": dict.fromkeys(scripts, "x")}), encoding="utf-8")
    offered, others = forge().overnight_session.commands(house.root, house.project)
    assert [argv[-1] for argv in offered if argv[:2] == ["npm", "run"]] == ["build", "test", "typecheck"]
    assert [argv[-1] for argv in others] == ["deploy:test", "dev", "release:check", "reset-test-db"]
    commit(house.root, "More scripts")
    notes = " ".join(house.start()[1]["notes"])
    assert "Sessions may not run `npm run deploy:test`, `npm run dev`, " in notes and "add it with --allow" in notes


def test_a_check_of_many_folders_is_named_once():
    commands = [["npm", "test"], *(["sh", "-c", f"cd packages/{name} && npm test"] for name in "abcde"),
                ["sh", "-c", "cd web && npm run lint"]]
    assert forge().unattended.listed(commands) == (
        "`npm test` here and in packages/a, packages/b, packages/c and 2 more folders, `npm run lint` in web")


def test_a_session_gets_its_rules_from_the_run(house):
    runtime = forge()
    asked = {"commands": [["npm", "test"], ["sh", "-c", "cd web && npm run lint"]], "outside": [], "sandbox": False, "host": "claude",
             "decisions": runtime.decision_policy.read(house.root)}
    folder, brief = house.root / ".git/nicodeen/overnight", house.project / "requirements.md"
    rules = runtime.overnight_session.rules(asked, house.root, folder, [brief])
    allow, deny = rules["permissions"]["allow"], rules["permissions"]["deny"]
    assert {"Bash(npm test *)", "Bash(npm run lint *)"} <= set(allow) and not any("sh -c" in rule for rule in allow)
    assert f'Bash(python3 "{SCRIPT}" *)' in allow and "Bash(git commit *)" in allow
    assert "Bash(git push *)" in deny and "mcp__*" in deny and rules["disableAllHooks"] is False
    assert any(rule.startswith("Edit(//") and rule.endswith("/project/requirements.md)") for rule in deny)
    assert rules["hooks"]["PreToolUse"] and "sandbox" not in rules
    asked |= {"commands": None, "outside": [["docker", "compose"]], "sandbox": True}
    sandbox = runtime.overnight_session.rules(asked, house.root, folder, [brief])["sandbox"]
    assert sandbox["allowUnsandboxedCommands"] is False and sandbox["excludedCommands"] == ["docker compose *"]
    assert sandbox["filesystem"]["denyWrite"] == [str(folder)]


def test_a_session_whose_guard_stays_silent_is_ended_at_once(house):
    (house.hosts / "tool").touch()
    (house.hosts / "gate").touch()  # It would go on, and on.
    house.helper("start", *house.approved())
    assert house.over() and house.state["ended"]["how"] == "error", house.state
    assert "did not call this run's guard" in house.state["ended"]["said"] and len(house.state["rounds"]) == 1
    (house.hosts / "gate").unlink()
    forge().hook_calls.note({}, house.root, "claude", "guard")
    assert not forge().overnight_run.Runner(house.root, house.project, house.root, house.state)._unguarded(
        {"Bash"}, datetime.fromisoformat(house.state["started_at"]))


def test_what_git_cannot_bring_back_is_named_before_the_run_and_after_it(house):
    (house.root / ".gitignore").write_text("*.lock\n/data\n", encoding="utf-8")
    commit(house.root, "Ignore the data")
    (house.root / "data").mkdir()
    (house.root / "data/orders.json").write_text("[1]", encoding="utf-8")
    assert any("Git ignores 1 file that it could not bring back: data/orders.json. " in note for note in house.start()[1]["notes"])
    gate = house.hosts / "gate"
    gate.touch()
    house.helper("start", *house.approved())
    assert wait_until(house.calls)
    (house.root / "data/orders.json").write_text("[]", encoding="utf-8")
    gate.unlink()
    assert house.over()
    lost, = house.helper("report")["not_in_git"]
    assert (lost["path"], lost["how"]) == ("data/orders.json", "changed") and Path(lost["copy"]).read_text(encoding="utf-8") == "[1]"


def test_the_time_a_run_ends_is_the_next_one_on_the_clock():
    until, now = forge().overnight_start._until, time.time()
    assert all(now < until(f"{hour:02}:30").timestamp() <= now + 25 * 3600 for hour in range(24))
