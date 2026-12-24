"""Workers with nobody watching: how each host is started, what its output says, and what becomes of one that is stopped, killed or stuck."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

import pytest

from attestation_support import PLAN, forge as load
from forge_test_helpers import run_raw
from parallel_support import Hosts, Part, desk, parallel, plan_repo, until
from runtime_support import runtime_scope

ONE, TWO = "section-01-one", "section-02-two"
PARTS = {ONE: Part(("src/one.py", "tests/test_one.py"))}


@pytest.fixture(scope="module")
def runtime():
    with runtime_scope():
        yield load()


@pytest.fixture
def hosts(tmp_path, monkeypatch):
    return Hosts(tmp_path / "bin", monkeypatch)


@pytest.fixture
def repo(tmp_path):
    return plan_repo(tmp_path, PARTS)


def launch(runtime, repo: Path, *args: str, host: str = "claude") -> dict:
    return parallel(runtime, repo, "start", "--launch", "--host", host, *args)


def stage(runtime, repo: Path) -> dict:
    return parallel(runtime, repo, "status")["sections"][0]


def ended(runtime, repo: Path) -> dict:
    return until(lambda: (row := stage(runtime, repo))["now"] not in {"works", "quiet"} and row)


def half_built(runtime, repo: Path, hosts: Hosts) -> dict:
    """Wait until an agent wrote the first half of its section; what it told about itself."""
    until(lambda: (path := desk(repo, ONE) / "src/one.py").is_file() and path.read_text() == "half\n")
    return hosts.log(ONE)[-1]


def gone(process: int) -> bool:
    if os.name == "nt":
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {process}", "/NH"], capture_output=True, text=True).stdout
        return str(process) not in listed
    try:
        os.kill(process, 0)
    except ProcessLookupError:
        return True
    return False


def test_supervisor_outlives_the_command(runtime, repo, hosts):
    """The command that starts an agent ends at once, and the agent works on until it reports."""
    done = run_raw("parallel", "start", "--launch", "--host", "claude", "--planning-dir", str(repo / PLAN), "--target-dir", str(repo), "--model", "some-model",
                   "--", "--max-budget-usd", "3")
    assert done.returncode == 0, done.stdout + done.stderr
    row = ended(runtime, repo)
    assert (row["now"], row["models"], row["read"], row["cached"], row["wrote"], row["cost"]) == ("ended", ["fake-model-1"], 1000, 900, 50, 0.25)
    assert parallel(runtime, repo, "check")["sections"] == [{"section": ONE, "open": []}]
    log = hosts.log(ONE)
    assert len(log) == 1 and log[0]["worker"] == "1" and log[0]["args"][-4:] == ["--model", "some-model", "--max-budget-usd", "3"]


def test_an_agent_does_not_take_itself_for_its_coordinator(runtime, repo, hosts, monkeypatch):
    for name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR", "HOME_OF_TESTS"):
        monkeypatch.setenv(name, "1")
    launch(runtime, repo)
    ended(runtime, repo)
    assert hosts.log(ONE)[0]["own"] == ["CLAUDE_CONFIG_DIR"]
    assert set(runtime.parallel_hosts.environment(dict(os.environ))) >= {"ANTHROPIC_API_KEY", "HOME_OF_TESTS", "PATH"}


@pytest.mark.parametrize("host", ("claude", "codex"))
def test_killed_worker_is_dead_and_resumes(runtime, repo, hosts, host):
    """Its files stay, and the same conversation goes on with them."""
    hosts.play(one=["hang", "build"])
    launch(runtime, repo, host=host)
    first = half_built(runtime, repo, hosts)
    assert stage(runtime, repo)["now"] == "works"
    os.kill(first["pid"], getattr(signal, "SIGKILL", signal.SIGTERM))
    row = ended(runtime, repo)
    assert (row["now"], row["says"]) == ("goes on", "its agent is gone without a word")
    parallel(runtime, repo, "resume", "--section", "one", "--say", "Use small letters.")
    row = ended(runtime, repo)
    assert row["now"] == "ended" and parallel(runtime, repo, "check")["success"]
    first, second = hosts.log(ONE)
    assert second["again"] and "You were interrupted" in second["asked"] and "The coordinator says: Use small letters." in second["asked"]
    assert (first["args"][-1] in second["args"]) if host == "claude" else second["args"][-2].startswith("thread-")


def test_resume_can_start_over_with_another_host(runtime, repo, hosts):
    hosts.play(one=["hang", "build"])
    launch(runtime, repo)
    half_built(runtime, repo, hosts)
    refused = parallel(runtime, repo, "resume", "--section", "one", code=1)
    assert "is being built. Stop it first" in refused["error"]
    assert parallel(runtime, repo, "stop", "--section", "one")["stopped"] == [ONE]
    parallel(runtime, repo, "resume", "--section", "one", "--host", "codex", "--model", "other")
    ended(runtime, repo)
    second = hosts.log(ONE)[1]
    assert second["host"] == "codex" and not second["again"] and second["asked"].startswith("Read ") and "other" in second["args"]
    page = (desk(repo, ONE) / PLAN / f"implementation/verification/parallel/{ONE}-worker.md").read_text(encoding="utf-8")
    assert "## Still open" in page and "- You were interrupted. Go on from what is in your folder." in page


@pytest.mark.parametrize("deaf", (False, True))
def test_stop_ends_the_whole_group(runtime, repo, hosts, deaf):
    """An agent ends with what it started, also when it does not listen."""
    hosts.play(one=["deaf" if deaf else "hang"])
    launch(runtime, repo)
    first = half_built(runtime, repo, hosts)
    child = int(until(lambda: (path := hosts.folder / "child").is_file() and path.read_text()))
    assert not gone(first["pid"]) and not gone(child)
    assert parallel(runtime, repo, "stop")["stopped"] == [ONE]
    until(lambda: gone(first["pid"]) and gone(child), 10)
    row = stage(runtime, repo)
    assert (row["now"], row["says"]) == ("yours to decide", "it was stopped") and (desk(repo, ONE) / "src/one.py").read_text() == "half\n"


def test_an_agent_ends_when_its_time_is_over(runtime, repo, hosts):
    hosts.play(one=["hang"])
    launch(runtime, repo, "--minutes", "0.05")
    first = until(lambda: hosts.log(ONE))[0]
    row = ended(runtime, repo)
    assert (row["now"], row["says"]) == ("goes on", "its 0.05 minutes were over") and gone(first["pid"])


@pytest.mark.parametrize(("play", "now", "says"), (
    ("limit", "yours to decide", "its host is at a limit: You've hit your usage limit. It resets at 5pm."),
    ("broken", "goes on", "its host reports API Error: 500"),
    ("ask", "yours to decide", "it asks: Which one is right?"),
))
def test_what_an_agent_ended_with(runtime, repo, hosts, play, now, says):
    hosts.play(one=[play])
    launch(runtime, repo)
    row = ended(runtime, repo)
    assert (row["now"], row["says"]) == (now, says)


def test_a_silent_agent_is_shown_and_left_alone(runtime, repo, hosts, monkeypatch):
    hosts.play(one=["hang"])
    launch(runtime, repo)
    half_built(runtime, repo, hosts)
    monkeypatch.setattr(runtime.parallel_worker, "QUIET_MINUTES", 0)
    status = parallel(runtime, repo, "status")
    assert status["sections"][0]["now"] == "quiet" and list(status["decide"][0]["ways"]) == ["end it"]
    parallel(runtime, repo, "stop")


def test_a_host_that_cannot_start_is_named(runtime, repo, hosts, monkeypatch):
    broken = hosts.folder / ("claude.cmd" if os.name == "nt" else "claude")
    broken.write_text("@exit /b 3\n" if os.name == "nt" else "#!/bin/sh\necho 'no such option' >&2\nexit 3\n")
    launch(runtime, repo)
    row = ended(runtime, repo)
    assert row["now"] == "goes on" and row["says"].startswith("its agent is gone without a word") and (os.name == "nt" or "no such option" in row["says"])
    which = shutil.which
    monkeypatch.setattr(runtime.parallel_hosts.shutil, "which", lambda name, **more: None if name == "claude" else which(name, **more))
    assert "Claude Code is not installed here" in parallel(runtime, repo, "resume", "--section", "one", code=1)["error"]


# What a host prints

def told(runtime, tmp_path: Path, host: str, *events: dict | str, errors: str = ""):
    output = tmp_path / "out.jsonl"
    output.write_text("\n".join(event if isinstance(event, str) else json.dumps(event) for event in events), encoding="utf-8")
    (tmp_path / "err.log").write_text(errors)
    return runtime.parallel_hosts.read(host, output, tmp_path / "err.log")


def message(number: int, text: str = "", **usage) -> dict:
    return {"type": "assistant", "message": {"id": f"msg_{number}", "content": [{"type": "text", "text": text}] if text else [], "usage": usage}}


def test_what_claude_prints(runtime, tmp_path):
    init = {"type": "system", "subtype": "init", "session_id": "s-1", "model": "claude-x"}
    first = message(1, "Looking.", input_tokens=5, cache_read_input_tokens=10, output_tokens=1)
    said = told(runtime, tmp_path, "claude", init, first, message(1, input_tokens=5, cache_read_input_tokens=10, output_tokens=7), "not json", '{"type": "assist')
    assert (said.session, said.model, said.read, said.cached, said.wrote, said.said, said.over, said.begun) == ("s-1", "claude-x", 15, 10, 7, "Looking.", False, True)
    result = {"type": "result", "subtype": "success", "is_error": False, "result": "Done.", "total_cost_usd": 0.5, "session_id": "s-1",
              "usage": {"input_tokens": 1, "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3, "output_tokens": 4},
              "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "git commit"}}]}
    said = told(runtime, tmp_path, "claude", init, first, result)
    assert (said.read, said.cached, said.wrote, said.cost, said.said, said.error, said.over, said.refused) == (6, 3, 4, 0.5, "Done.", "", True, ("Bash(git commit)",))
    failed = {**result, "is_error": True, "result": "You've hit your session limit"}
    assert told(runtime, tmp_path, "claude", init, first, failed).limited
    assert told(runtime, tmp_path, "claude", {**failed, "result": "", "subtype": "error_max_turns"}).error == "error_max_turns"
    assert not told(runtime, tmp_path, "claude", {**result, "result": "I raised the rate limit of the API."}).limited


def test_what_codex_prints(runtime, tmp_path):
    begin, warning = {"type": "thread.started", "thread_id": "t-1"}, {"type": "item.completed", "item": {"type": "error", "message": "unstable"}}
    noise = "worker quit with fatal: Transport channel closed"
    said = told(runtime, tmp_path, "codex", begin, warning, errors=noise)
    assert (said.session, said.begun, said.error) == ("t-1", False, noise)
    word = {"type": "item.completed", "item": {"type": "agent_message", "text": "Built."}}
    said = told(runtime, tmp_path, "codex", begin, warning, word, errors=noise)
    assert (said.begun, said.error, said.said, said.over) == (True, "", "Built.", False)
    turn = {"type": "turn.completed", "usage": {"input_tokens": 10, "cached_input_tokens": 4, "output_tokens": 3}}
    said = told(runtime, tmp_path, "codex", begin, word, turn, turn)
    assert (said.read, said.cached, said.wrote, said.over) == (20, 8, 6, True)
    failed = told(runtime, tmp_path, "codex", begin, {"type": "turn.failed", "error": {"message": "You've hit your usage limit."}})
    assert failed.over and failed.limited


def test_what_gemini_prints(runtime, tmp_path):
    said = told(runtime, tmp_path, "gemini", {"type": "init", "session_id": "g-1", "model": "gemini-x"}, {"type": "message", "role": "user", "content": "Read it"},
                {"type": "message", "role": "assistant", "content": "Bu", "delta": True}, {"type": "message", "role": "assistant", "content": "ilt.", "delta": True},
                {"type": "result", "status": "success", "stats": {"input_tokens": 9, "cached": 2, "output_tokens": 1}})
    assert (said.session, said.model, said.said, said.read, said.cached, said.wrote, said.over, said.error) == ("g-1", "gemini-x", "Built.", 9, 2, 1, True, "")
    failed = told(runtime, tmp_path, "gemini", {"type": "result", "status": "error", "error": {"message": "Quota exceeded: 429"}})
    assert failed.limited


# How a host is started

def test_each_host_may_write_in_its_worktree_alone(runtime, hosts, monkeypatch):
    unattended = runtime.parallel_hosts.unattended
    monkeypatch.setattr(runtime.parallel_hosts, "installed", lambda host: host)
    checks = [["env", "CI=1", "npm", "test", "--", "cart"], [sys.executable, "-m", "pytest", "tests/test_a.py"]]
    claude = unattended("claude", session="s", again=False, model=None, checks=checks, more=["--effort", "low"])
    rules = claude[claude.index("--allowedTools") + 1:claude.index("--disallowedTools")]
    assert {"Bash(env CI=1 npm test -- cart)", "Bash(npm test -- cart)", "Bash(npm test *)"} < set(rules) and any(rule.endswith("-m pytest *)") for rule in rules)
    assert claude[claude.index("--permission-mode") + 1] == "acceptEdits" and claude[-4:] == ["--session-id", "s", "--effort", "low"]
    assert "Agent" in claude, "an agent starts no others"
    codex = unattended("codex", session="t", again=True, model="m", checks=checks, more=[])
    assert codex[:3] == ["codex", "exec", "resume"] and codex[-4:] == ["--model", "m", "t", "-"] and 'sandbox_mode="workspace-write"' in codex
    assert "t" not in unattended("codex", session="", again=False, model=None, checks=checks, more=[])
    gemini = unattended("gemini", session="g", again=True, model=None, checks=checks, more=[])
    assert gemini[gemini.index("--approval-mode") + 1] == "auto_edit" and gemini[gemini.index("--resume") + 1] == "g"


def test_options_for_a_host_need_one_host(runtime, repo, hosts):
    both = ("--host", "claude", "--host", "codex")
    assert "Say whose model fast is" in parallel(runtime, repo, "start", *both, "--model", "fast", code=1)["error"]
    assert "is for one host" in parallel(runtime, repo, "start", *both, "--", "--effort", "low", code=1)["error"]
    assert "come after --" in parallel(runtime, repo, "start", "--host", "claude", "fast", code=1)["error"]
    assert not (repo.parent / "repo-workers").exists()
