"""A command run in the tests' own process answers as one with a Python of its own, and leaves nothing behind."""

from __future__ import annotations

import os
from pathlib import Path
import signal
import sys
import tempfile
import threading
import traceback
import warnings

import pytest

from forge_test_helpers import ROOT, SCRIPT, run_process
from program_support import run_here, runs_here

ENDING = "\n\nif __name__ == '__main__':\n    sys.exit(run_program())\n"


def both_ways(script: Path, *args: str, cwd: Path, env: dict[str, str] | None = None, stdin: bytes = b"") -> tuple[tuple, tuple]:
    """What a program of its own and this process answer: exit code, output and error output."""
    runs = (run_process([sys.executable, str(script), *args], cwd=cwd, env=env, stdin=stdin),
            run_here(script, args, cwd, env, 60, stdin))
    assert runs[0].args == runs[1].args
    return tuple((run.returncode, run.stdout, run.stderr) for run in runs)


@pytest.fixture
def program(tmp_path):
    def write(body: str) -> Path:
        script = tmp_path / "program.py"
        script.write_text("import os, signal, subprocess, sys, tempfile, warnings\n\n\ndef run_program():\n    "
                          + body.replace("\n", "\n    ") + ENDING, encoding="utf-8")
        return script
    return write


@pytest.mark.parametrize("body", [
    pytest.param("print(ascii(sys.argv[1:]), os.getcwd(), __file__)\nprint(repr(sys.stdin.buffer.read()))", id="arguments-folder-input"),
    pytest.param("print([(s.encoding, s.errors, s.isatty(), s.line_buffering) for s in (sys.stdin, sys.stdout, sys.stderr)])", id="streams"),
    pytest.param("print('naïve → \\udcff'.encode('utf-8', 'replace').decode(), file=sys.stderr)\nprint('→', file=sys.stderr)", id="any-character"),
    pytest.param("print('first', flush=True)\nsubprocess.run([sys.executable, '-c', 'import sys; print(2); print(3, file=sys.stderr)'])\nprint('last')",
                 id="a-child-writes-between"),
    pytest.param("subprocess.run([sys.executable, '-c', 'import sys; print(repr(sys.stdin.read()))'])", id="a-child-reads"),
    pytest.param("os.write(1, b'\\xff\\r\\nraw')", id="bytes"),
    pytest.param("print(eval(\"'\\\\\\\\d'\"))\nwarnings.warn('old', DeprecationWarning)\nwarnings.warn('seen')", id="warnings"),
    pytest.param("return None", id="nothing"),
    pytest.param("return True", id="true"),
    pytest.param("return 7", id="seven"),
    pytest.param("sys.exit(258 if os.name == 'posix' else 3)", id="beyond-a-byte"),
    pytest.param("print('so far')\nsys.exit('why it stopped')", id="words"),
    pytest.param("print([signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)] == [signal.SIG_DFL, signal.default_int_handler])", id="signals"),
])
def test_a_program_answers_the_same_both_ways(program, tmp_path, body):
    process, here = both_ways(program(body), "one", "--two", "drei → 3", cwd=tmp_path, stdin="\ufeffa note → \r\n".encode())
    assert here == process


def test_an_error_nobody_caught_is_told_the_same_way(program, tmp_path):
    process, here = both_ways(program("print('so far')\nraise ValueError('unexpected')"), cwd=tmp_path)
    assert here[:2] == process[:2] == (1, "so far\n")
    for error in (process[2], here[2]):
        assert error.startswith("Traceback (most recent call last):\n") and error.endswith("\nValueError: unexpected\n")
        assert "raise ValueError('unexpected')" in error


def test_the_given_variables_are_all_a_program_sees(program, tmp_path, monkeypatch):
    monkeypatch.setenv("NICODEEN_TEST_OUTSIDE", "outside")
    (tmp_path / "tmp").mkdir()
    env = {**os.environ, "NICODEEN_TEST_INSIDE": "inside", **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(tmp_path / "tmp"))}
    del env["NICODEEN_TEST_OUTSIDE"]
    asks = "print([os.environ.get(f'NICODEEN_TEST_{name}') for name in ('OUTSIDE', 'INSIDE')], tempfile.gettempdir())"
    script = program(f"{asks}\nsubprocess.run([sys.executable, '-c', \"import os, tempfile; {asks}\"])")
    process, here = both_ways(script, cwd=tmp_path, env=env)
    assert here == process and here[1].count("[None, 'inside']") == 2


def test_nothing_of_a_program_is_left_behind(program, tmp_path, monkeypatch, capfd):
    monkeypatch.setenv("NICODEEN_TEST_KEPT", "kept")
    (tmp_path / "elsewhere").mkdir()
    script = program("os.environ.update(NICODEEN_TEST_KEPT='changed', NICODEEN_TEST_NEW='new')\nos.chdir('elsewhere')\n"
                     "tempfile.tempdir = os.getcwd()\nsys.argv.append('more')\nsys.stdout = sys.stderr = sys.stdin = None\n"
                     "signal.signal(signal.SIGTERM, signal.SIG_IGN)\nwarnings.simplefilter('error')")

    def state():
        return (dict(os.environ), os.getcwd(), tempfile.gettempdir(), list(sys.argv), (sys.stdin, sys.stdout, sys.stderr),
                [signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)], list(warnings.filters), set(sys.modules),
                list(sys.meta_path), threading.active_count())

    run_here(script, (), tmp_path, None, 60)  # Imports what every run needs.
    before = state()
    run_here(script, (), tmp_path, None, 60)
    assert state() == before
    print("heard")
    assert capfd.readouterr() == ("heard\n", "")


@pytest.mark.parametrize("body", [
    pytest.param("import time\ntime.sleep(60)", id="itself"),
    pytest.param("subprocess.run([sys.executable, '-c', 'import time; time.sleep(60)'])", id="a-child"),
])
@pytest.mark.skipif(os.name != "posix", reason="Windows cannot wake a system call; CI's own limit ends such a job")
def test_a_program_that_hangs_fails_its_test_with_the_place(program, tmp_path, body):
    with pytest.raises(AssertionError, match=r"did not end within 0\.5 s: \[.*program\.py") as failure:
        run_here(program(body), (), tmp_path, None, 0.5)
    assert isinstance(failure.value.__cause__, KeyboardInterrupt)
    assert "in run_program" in "".join(traceback.format_exception(failure.value))


def test_a_command_gets_a_process_where_this_one_cannot_stand_in(monkeypatch):
    env = dict(os.environ)
    assert runs_here(None) and runs_here(env) and runs_here({**env, "HOME": "/elsewhere"})
    for name in ("PYTHONIOENCODING", "PYTHONPATH", "LC_ALL", "TZ"):
        assert not runs_here({**env, name: "other"})
    answers = []
    beside = threading.Thread(target=lambda: answers.append(runs_here(None)))
    beside.start()
    beside.join()
    assert answers == [False]


@pytest.mark.parametrize("args", [
    ("--help",), ("--version",), (), ("no-such-command",), ("commands", "--verbose"), ("implement-setup", "--help"), ("implement-evidence-handoff",),
    ("status", "--path", "examples/first-task"), ("--pretty", "status", "--path", "examples/first-task"), ("status", "--path", "missing"),
    ("doctor", "--plugin-root", ".", "--strict"), ("route-model", "--role", "lookup"), ("hooks", "run", "guard"), ("hooks", "run", "permission"),
], ids=" ".join)
def test_a_command_answers_the_same_both_ways(args):
    process, here = both_ways(SCRIPT, *args, cwd=ROOT)
    assert here == process
