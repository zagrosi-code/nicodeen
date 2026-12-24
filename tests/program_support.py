"""Run nicodeen's helper in the tests' own process as a Python of its own would run it, without that Python's start."""

from __future__ import annotations

import _thread
from contextlib import contextmanager
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import warnings

from runtime_support import ENTRYPOINT, load_entrypoint, runtime_scope

# What a Python reads once, when it starts: a command with other values for these needs one of its own.
AT_START = ("PYTHON", "LC_", "LANG", "TZ")
SIGNALS = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP", "SIGINT", "SIGALRM") if hasattr(signal, name)]


def runs_here(env: dict[str, str] | None) -> bool:
    """Whether this process can stand in for a new one with these variables. Signals and the folder belong to the main thread."""
    def at_start(variables) -> dict[str, str]:
        return {name: value for name, value in variables.items() if name.upper().startswith(AT_START)}

    return threading.current_thread() is threading.main_thread() and (env is None or at_start(env) == at_start(os.environ))


@contextmanager
def _streams(given: bytes, said: list[str]):
    """Files for the input and the output: of this process, and of the programs a command starts, which inherit 0, 1 and 2.
    Afterwards `said` holds the output and the error output."""
    spoken = {"encoding": sys.__stdout__.encoding, "closefd": False}
    before, kept = (sys.stdin, sys.stdout, sys.stderr), [os.dup(number) for number in range(3)]
    with tempfile.TemporaryFile() as told, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        told.write(given)
        told.seek(0)
        for number, file in enumerate((told, out, err)):
            os.dup2(file.fileno(), number)
        try:
            with (open(0, errors=sys.__stdout__.errors, **spoken) as sys.stdin, open(1, "w", errors=sys.__stdout__.errors, **spoken) as sys.stdout,
                  open(2, "w", errors="backslashreplace", buffering=1, **spoken) as sys.stderr):
                yield
        finally:
            sys.stdin, sys.stdout, sys.stderr = before
            for number, copy in enumerate(kept):
                os.dup2(copy, number)
                os.close(copy)
        for file in (out, err):
            file.seek(0)
            said.append(file.read().decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n"))


@contextmanager
def _new_process(argv: list[str], cwd: Path, env: dict[str, str] | None):
    """The arguments, folder, variables, warnings and signals a new process starts with; afterwards those of the tests again."""
    before = sys.argv, tempfile.tempdir, os.getcwd(), dict(os.environ)
    handlers = {number: handler for number in SIGNALS if (handler := signal.getsignal(number)) is not None}
    try:
        sys.argv, tempfile.tempdir = argv, None
        os.chdir(cwd)
        if env is not None:
            os.environ.clear()
            os.environ.update(env)
        with warnings.catch_warnings():
            warnings.resetwarnings()
            for category in (DeprecationWarning, PendingDeprecationWarning, ImportWarning, ResourceWarning):
                warnings.simplefilter("ignore", category)
            warnings.filterwarnings("default", category=DeprecationWarning, module=ENTRYPOINT)
            warnings.showwarning = lambda message, category, filename, lineno, file=None, line=None: sys.stderr.write(
                warnings.formatwarning(message, category, filename, lineno, line))
            yield
    finally:
        sys.argv, tempfile.tempdir, folder, variables = before
        os.chdir(folder)
        os.environ.clear()
        os.environ.update(variables)
        for number, handler in handlers.items():
            signal.signal(number, handler)


def _exit_code(run) -> int:
    """What the process would end with. Of an error nobody caught, Python writes a trace to the error output."""
    try:
        code = run()
    except SystemExit as stop:
        code = stop.code
    except Exception:
        sys.excepthook(*sys.exc_info())
        return 1
    if code is None or isinstance(code, int):
        return (code or 0) & 0xFF
    print(code, file=sys.stderr)
    return 1


@contextmanager
def _deadline(seconds: float, argv: list[str]):
    """End a command that hangs as Ctrl-C would, and fail its test with the place where it hung."""
    over = threading.Event()

    def stop() -> None:
        over.set()
        if os.name == "posix":  # Also wakes a system call.
            signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
        else:
            _thread.interrupt_main()

    timer = threading.Timer(seconds, stop)
    timer.start()
    try:
        yield
    except KeyboardInterrupt as error:
        if over.is_set():
            raise AssertionError(f"Command did not end within {seconds} s: {argv!r}") from error
        raise
    finally:
        timer.cancel()
        timer.join()


def run_here(script: Path, args: tuple[str, ...], cwd: Path, env: dict[str, str] | None, timeout: float,
             stdin: bytes = b"") -> subprocess.CompletedProcess[str]:
    """`python script args`, from sources verified anew."""
    argv, said = [str(script), *args], []
    with _streams(stdin, said), _new_process(argv, cwd, env), _deadline(timeout, argv), runtime_scope():
        code = _exit_code(lambda: load_entrypoint(script).run_program())
    return subprocess.CompletedProcess([sys.executable, *argv], code, *said)
