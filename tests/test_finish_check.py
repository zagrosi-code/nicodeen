"""The finish check runs the project's own command when an agent stops after changing files, and hands a failure back."""

import io
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from forge_test_helpers import SCRIPT
from runtime_support import load_runtime
from test_undo import git, write

PYTHON = f'"{sys.executable}"' if os.name == "nt" else sys.executable
CHECK = f"{PYTHON} -B check.py"
# Notes each run beside the project, then passes when src/a.txt says so.
SCRIPT_TEXT = """import pathlib, sys
with pathlib.Path("..", "runs").open("a") as runs: runs.write("x")
said = pathlib.Path("src/a.txt").read_text().strip()
print(f"checked {said}")
if said == "many": print("word " * 4000)
sys.exit(said in ("bad", "many"))
"""


@pytest.fixture
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture(params=["git", "no git"])
def root(request, tmp_path, monkeypatch):
    for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        monkeypatch.delenv(name, raising=False)
    root = (tmp_path / "app").resolve()
    write(root, {"src/a.txt": "good\n", "check.py": SCRIPT_TEXT, "tests/test_a.py": "def test_a():\n    assert 1 + 1 == 2\n"})
    if request.param == "git":
        git(root, "init", "-q")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "first")
    return root


@pytest.fixture
def stop(forge, root, monkeypatch, capsys):
    """What the installed hook answers when the session stops, from the state install leaves."""
    def run(command=CHECK, *, again=False, session="s1", **event):
        capsys.readouterr()
        payload = {"hook_event_name": "Stop", "session_id": session, "cwd": str(root), "stop_hook_active": again, **event}
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode())))
        commands = [command] if isinstance(command, str) else command
        checks = [word for command in commands for word in ("--check", command)]
        assert forge.entrypoint.main(["hooks", "run", "check", "--host", "claude", "--target-dir", str(root), *checks]) == 0
        out = capsys.readouterr().out
        return json.loads(out) if out else None
    forge.finish_check.start(root, (CHECK,))
    return run


def runs(root):
    path = root.parent / "runs"
    return len(path.read_text()) if path.exists() else 0


def kinds(forge, root):
    return [state["kind"] for state in forge.undo._states(forge.undo.find_store(root))["states"]]


def test_the_check_runs_only_after_a_change_to_more_than_docs(root, stop):
    assert stop() is None and runs(root) == 0
    write(root, {"README.md": "new words\n", "docs/guide.rst": "x", ".nicodeen/handover/.gitignore": "*\n"})
    assert stop() is None and runs(root) == 0
    write(root, {"src/a.txt": "fine\n"})
    assert stop() is None and stop() is None and runs(root) == 1
    assert stop(stop_hook_active=True, hook_event_name="SubagentStop") is None


def test_a_failure_goes_back_to_the_agent_until_it_is_fixed(root, stop, forge):
    write(root, {"src/a.txt": "fine\n"})
    assert stop() is None
    write(root, {"src/a.txt": "bad\n"})
    told = stop()
    assert told["decision"] == "block"
    assert f"`{CHECK}` fails (exit 1), so this isn't finished.\n\nchecked bad\n\nIt passed at 2" in told["reason"]
    assert "not in the test" in told["reason"] and "attempt" not in told["reason"]
    write(root, {"src/a.txt": "better\n"})
    assert stop(again=True) is None and stop() is None
    assert kinds(forge, root) == ["passed", "passed"] and runs(root) == 3


def test_an_agent_that_stops_again_without_a_change_gets_through_and_the_user_hears(root, stop):
    write(root, {"src/a.txt": "bad\n"})
    assert stop()["decision"] == "block"
    assert stop(again=True) == {"systemMessage": f"nicodeen: `{CHECK}` fails (exit 1)."}
    assert stop() is None and runs(root) == 1
    write(root, {"src/b.txt": "more\n"})
    assert "It also failed when it last ran, before this change" in stop()["reason"]


def test_after_three_failures_in_one_turn_it_lets_go(root, stop):
    reasons = []
    for number in range(4):
        write(root, {"src/b.txt": f"try {number}\n", "src/a.txt": "bad\n"})
        reasons.append(stop(again=number > 0))
    assert [answer.get("decision") for answer in reasons] == ["block", "block", "block", None]
    assert "attempt 3 of 3" in reasons[2]["reason"] and "attempt" not in reasons[1]["reason"]
    assert reasons[3] == {"systemMessage": f"nicodeen: `{CHECK}` fails (exit 1)."}
    write(root, {"src/b.txt": "a new turn\n"})
    assert stop()["decision"] == "block"


def test_a_pass_that_weakens_the_tests_goes_back_once(root, stop):
    write(root, {"src/a.txt": "new\n", "tests/test_a.py": "import pytest\n\n@pytest.mark.skip\ndef test_a():\n    assert 1 + 1 == 2\n"})
    told = stop()["reason"]
    assert "passes, but this change weakens what it checks:\n- tests/test_a.py:3 (test-skip) @pytest.mark.skip" in told
    assert "It passed" not in told
    assert stop(again=True)["systemMessage"].endswith("the change weakens tests: tests/test_a.py:3 (test-skip) @pytest.mark.skip")
    assert stop() is None


def test_a_run_without_tests_proves_nothing(root, stop):
    write(root, {"check.py": "print('no tests ran in 0.01s')"})
    told = stop()
    assert told["decision"] == "block" and "exits 0, but the check ran no tests, so it proves nothing" in told["reason"]


def test_every_command_must_pass_and_long_output_is_cut(root, stop):
    other = f'{PYTHON} -c "print(1)"'
    write(root, {"src/a.txt": "many\n"})
    told = stop([other, CHECK])["reason"]
    assert told.startswith(f"`{CHECK}` fails") and "checked many" not in told and len(told) < 4000
    write(root, {"src/a.txt": "good again\n"})
    assert stop([other, CHECK], again=True) is None


def test_a_check_that_takes_too_long_is_reported_and_not_repeated(root, stop, forge, monkeypatch):
    monkeypatch.setattr(forge.finish_check, "SECONDS", 1)
    write(root, {"check.py": "import time; time.sleep(30)"})
    assert "did not finish within" in stop()["systemMessage"]
    assert stop() is None


def test_nothing_runs_while_a_subagent_works(root, stop):
    write(root, {"src/a.txt": "bad\n"})
    assert stop(background_tasks=[{"type": "subagent", "status": "running"}]) is None and runs(root) == 0
    assert stop(background_tasks=[{"type": "shell", "command": "npm run dev"}])["decision"] == "block"


def test_a_session_in_a_linked_worktree_is_checked_there(root, stop, tmp_path):
    if not (root / ".git").is_dir():
        pytest.skip("Worktrees need Git.")
    git(root, "worktree", "add", "-q", str(tmp_path / "tree"), "-b", "side")
    write(tmp_path / "tree", {"src/a.txt": "bad\n"})
    assert "checked bad" in stop(cwd=str(tmp_path / "tree/src"))["reason"]
    assert stop() is None  # The project itself did not change.


def test_going_back_to_the_last_files_that_passed(root, stop, forge, capsys):
    write(root, {"src/a.txt": "passes\n"})
    assert stop() is None
    write(root, {"src/a.txt": "bad\n"})
    forge.undo.save(root, "turn", "break it more")
    write(root, {"src/a.txt": "worse\n"})
    capsys.readouterr()
    assert forge.entrypoint.main(["undo", "restore", "--passed", "--target-dir", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["state"]["label"] == CHECK
    assert (root / "src/a.txt").read_text() == "passes\n"
    assert forge.entrypoint.main(["undo", "show", "--passed", "--target-dir", str(root)]) == 1
    assert "No other saved state passed" in json.loads(capsys.readouterr().out)["error"]


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_install_test_and_remove(root, forge, capsys, host):
    settings = root / (".claude/settings.json" if host == "claude" else ".codex/hooks.json")

    def hooks(action, *more, code=0):
        capsys.readouterr()
        assert forge.entrypoint.main(["hooks", action, "--host", host, "--target-dir", str(root), *more]) == code
        return json.loads(capsys.readouterr().out)

    if host == "codex" and os.name == "nt":
        assert hooks("install", "--check", CHECK, code=1)["error_code"] == "unquotable-path"
        return
    assert hooks("install", "--check", CHECK, "--dry-run")["checks"] == [CHECK] and not settings.exists()
    installed = hooks("install", "--check", CHECK, "--check", f"{PYTHON} --version")
    assert installed["hooks"] == [{"hook": "check", "event": "Stop", "matcher": None}] and "runs the check once" in installed["next_steps"][1]
    assert not hooks("install", "--check", CHECK, "--check", f"{PYTHON} --version")["changes"]
    [report] = hooks("self-test")["hooks"]
    assert report["passed"] and "check_fails_now" not in report and runs(root) == 1
    write(root, {"src/a.txt": "bad\n"})
    [report] = hooks("self-test")["hooks"]
    assert report["passed"] and report["check_fails_now"] == f"`{CHECK}` fails (exit 1)."
    assert hooks("uninstall", "--check")["removed_entries"] == 1
    assert hooks("install", "--check", "npm test\nrm -rf /", code=1)["error_code"] == "check-not-one-line"


def test_a_broken_event_never_holds_up_a_stop(root, forge, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"not json")))
    assert forge.entrypoint.main(["hooks", "run", "check", "--target-dir", str(root), "--check", CHECK]) == 1
    assert capsys.readouterr().err.startswith("nicodeen check hook: ")
    assert forge.entrypoint.main(["hooks", "run", "check", "--no-such-option"]) == 1


@pytest.mark.skipif(os.name != "posix", reason="Windows ends a hook without a signal.")
def test_ending_the_hook_ends_the_check(root, tmp_path):
    marker = tmp_path / "late"
    write(root, {"check.py": f"import pathlib, time\npathlib.Path(r'{tmp_path / 'began'}').touch()\ntime.sleep(3)\npathlib.Path(r'{marker}').touch()\n"})
    hook = subprocess.Popen([sys.executable, str(SCRIPT), "hooks", "run", "check", "--target-dir", str(root), "--check", CHECK],
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    hook.stdin.write(json.dumps({"hook_event_name": "Stop", "cwd": str(root)}).encode())
    hook.stdin.close()
    deadline = time.monotonic() + 60
    while not (tmp_path / "began").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    hook.send_signal(signal.SIGTERM)
    assert hook.wait(30) == 143
    time.sleep(3.5)
    assert not marker.exists()
