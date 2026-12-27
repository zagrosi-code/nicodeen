"""The guard answers long before the host stops waiting for it, however often a call repeats something."""

from __future__ import annotations

import json
import time

import pytest

from guard_support import bash, forge, guard, repo, root, tree


@pytest.fixture
def seconds(guard, repo, tmp_path, monkeypatch):
    """The processor time that the guard takes for a command, by day and in a session that nobody watches."""
    run = tmp_path / "run"
    run.mkdir()
    (run / "approved.json").write_text(json.dumps({"commands": [["npm", "test"]], "outside": [], "helper": "/opt/helper.py", "unsaved": [],
                                                   "uncopied": [], "decisions": {}, "root": str(repo)}), encoding="utf-8")

    def taken(command: str) -> float:
        started = time.process_time()
        for folder in ("", str(run)):
            monkeypatch.setenv("NICODEEN_UNATTENDED", folder)
            guard.decide(bash(command, repo), repo)
        return time.process_time() - started
    return taken


@pytest.mark.parametrize("command", [
    pytest.param("sed '" + " " * 20_000 + "Z' notes.md", id="blanks in a sed script")])
def test_a_long_command_takes_no_longer_than_reading_it(seconds, command):
    assert seconds(command) < 5  # Each took more than 20 seconds while its time grew with the square of its length.
