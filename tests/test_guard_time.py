"""The guard answers long before the host stops waiting for it, however long a call is and whatever it repeats."""

from __future__ import annotations

import base64
import json
import random
import time

import pytest

from guard_support import bash, forge, guard, repo, root, tree

PICTURE = base64.b64encode(random.Random(1).randbytes(150_000)).decode()  # Thousands of slashes, as in a path.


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
    pytest.param(f"curl -d 'data:image/png;base64,{PICTURE}' https://example.com/look", id="a picture for curl"),
    pytest.param(f"python3 -c 'show(\"{PICTURE}\")'", id="a picture in a script"),
    pytest.param("touch ~/" + "a/" * 2_000, id="a deep path"),
    pytest.param("cd ~" + "/a" * 2_000 + " && ls", id="a folder far down"),
    pytest.param("ls" + " | cat" * 6_000, id="a long pipeline"),
    pytest.param("git switch -c x main && git push origin x\n" * 250, id="many pushes"),
    pytest.param("sed '" + " " * 40_000 + "Z' notes.md", id="blanks in a sed script"),
    pytest.param("ls " + "[" * 80_000, id="brackets that stay open"),
    pytest.param("psql -c 'drop table x' '" + "a" * 60_000 + "'", id="a long word for a database"),
    pytest.param("psql -c 'select 1;" + "\n" * 40_000 + "select 2'", id="blank lines in a query"),
    pytest.param("psql -c 'drop table x' -h '${a=" + "a" * 60_000 + "'", id="a variable without an end")])
def test_a_long_command_is_judged_in_time(seconds, command):
    # A few seconds at most. The time of each grew with the square of its length: 80 seconds for a picture, when the guard gives itself 20.
    assert seconds(command) < 10
