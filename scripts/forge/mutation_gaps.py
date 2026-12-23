"""Which lines could break without a test noticing: one small mistake at a time in a copy, for any change or file.

It needs no plan and keeps no record. The mutation gate scores a planned change; this names the lines that need a test."""

from __future__ import annotations

import argparse
from collections import deque
from pathlib import Path
import re
import subprocess
import tempfile
import time
from typing import Any

from . import child_process as _child_process
from . import integrity as _integrity
from . import leftovers as _leftovers
from . import line_mutants as _line_mutants
from . import mutants as _mutants
from . import mutation as _mutation
from . import mutation_stryker as _mutation_stryker
from . import output as _output
from . import policy as _policy
from . import provenance as _provenance
from . import run_counts as _run_counts
from . import sealed as _sealed
from . import storage as _storage

SHOWN = 40
TAIL = 64 * 1024  # Of the test run's output; its last lines hold the count.
PLACE = re.compile(r"(?P<name>.+?)(?::(?P<first>\d+)(?:-(?P<last>\d+))?)?")
# The Python mistakes in the order they are tried on a line, and what is then the case.
PYTHON = {"call": "this line is gone", "statement": "this line is gone", "loop": "the loop never runs", "condition": "the condition is turned around",
          "return": "it returns None", "not": "“not” is gone", "compare": "", "boolean": "", "arithmetic": "", "constant": "", "swap": "these lines are swapped"}
BROKEN = {".py": 'raise RuntimeError("broken on purpose")\n', ".rb": 'raise "broken on purpose"\n', ".php": '<?php throw new \\Exception("broken on purpose");\n'}


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("test-gaps", help="Make small mistakes in changed lines, in a copy, and list those no test notices.")
    parser.add_argument("--target-dir", default=".")
    parser.add_argument("--base", help="Where the change starts. Defaults to where the branch left the default branch.")
    parser.add_argument("--file", dest="places", action="append", default=[], metavar="PATH[:FIRST-LAST]",
                        help="Try this whole file, or these lines of it, instead of the change. Repeat for more.")
    parser.add_argument("--budget", type=float, default=100, help="Seconds to spend. The default ends before Claude Code stops a command.")
    parser.add_argument("--keep-env", action="append", default=[], metavar="NAME",
                        help="Pass this variable to the copy although its name looks secret; repeat for more.")
    parser.add_argument("command_argv", nargs=argparse.REMAINDER, help="The test command, after --.")
    parser.set_defaults(func=invoke_command, handler=("mutation_gaps", "run"))


def _asked(target: Path, places: list[str]) -> dict[str, set[int]]:
    """The lines of the files that were named."""
    lines: dict[str, set[int]] = {}
    for place in places:
        found = PLACE.fullmatch(place)
        path = (target / found["name"]).resolve() if found else target
        if not found or not path.is_file() or not path.is_relative_to(target):
            raise ValueError(f"{place} is no file in {target}.")
        count = len(_mutants.split_lines(path.read_text(encoding="utf-8", errors="replace")))
        first = int(found["first"] or 1)
        last = int(found["last"] or found["first"] or count)
        lines.setdefault(path.relative_to(target).as_posix(), set()).update(range(first, min(last, count) + 1))
    return lines


def _python(text: str, lines: set[int]) -> dict[int, list[tuple[str, str]]]:
    """The mistakes for lines of Python, as `line_mutants.mistakes` gives them for other languages."""
    order = list(PYTHON)
    found: dict[int, list[tuple[str, str]]] = {}
    for mutant in sorted(_mutants.mutants(text, lines), key=lambda item: order.index(item["operator"])):
        start, end, new = mutant["edit"]
        number = mutant["operator"] == "constant" and new.lstrip("-").isdigit()
        if number and not _line_mutants.NUMBER.match(text, start):
            continue
        source, _, compiles = _mutants.build(text, mutant)
        if compiles:
            found.setdefault(mutant["line"], []).append((PYTHON[mutant["operator"]] or f"“{text[start:end]}” is “{new}”", source))
    return found


def _mistakes(copy: Path, changed: dict[str, set[int]]) -> tuple[list[tuple[str, int, list[tuple[str, str]]]], list[str]]:
    """The mistakes to try, line by line, spread so that a short run still sees every part; and files nothing can be done with."""
    rows, unread = [], []
    for name, lines in changed.items():
        suffix = Path(name).suffix.lower()
        try:
            text = (copy / name).read_text(encoding="utf-8")
            if suffix != ".py" and suffix not in _line_mutants.SUFFIXES:
                raise ValueError(name)
            found = _python(text, lines) if suffix == ".py" else _line_mutants.mistakes(text, suffix, lines)
        except (OSError, SyntaxError, ValueError, RecursionError):
            unread.append(name)
            continue
        rows += [(name, line, made) for line, made in sorted(found.items())]
    return [row for _, row in sorted(enumerate(rows), key=lambda item: item[0] * 0.6180339887 % 1)], unread


def find(target: Path, argv: list[str], changed: dict[str, set[int]], *, budget: float, keep: list[str]) -> dict[str, Any]:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"{_policy.PRODUCT}-gaps-", ignore_cleanup_errors=True) as temporary:
        copy = Path(temporary).resolve() / "target"
        notes = _mutation._copy(target, None, copy)
        packages = sorted(path.parent for path in copy.rglob("package.json"))  # Each may keep packages of its own.
        _mutation_stryker.link_packages(target, copy, [{"package": str(package.relative_to(copy))} for package in packages])
        env, dropped, _ = _mutation._environment(copy, keep, target)
        command = _mutation._program(argv, copy, target)
        about = {**({"copy_notes": notes[:10]} if notes else {}), **({"dropped_env": dropped} if dropped else {})}

        def passes(name: str | None = None, text: str = "") -> bool:
            if name is None:
                return _mutation._passed(_mutation._run(command, copy, env, limit))
            return _mutation._passed(_mutation._altered(copy, [name], lambda _name, _raw: text.encode("utf-8"), command, env, limit))

        first = _child_process.execute(command, copy, timeout=budget, env=env, inherit_env=False, output_limit=TAIL)
        tests = _run_counts.read(first["stdout"], first["stderr"], root=copy)
        about |= {key: value[-2000:] if isinstance(value, str) else value for key, value in _mutation._tails(first).items()}
        if first["timed_out"]:
            raise _sealed.SealError("tests-too-slow", f"One run of the tests took more than the {budget:g} seconds there were. Name the tests that "
                                    "belong to this code instead of all of them, or give more time with --budget.", **about)
        if not _mutation._passed(first):
            raise _sealed.SealError("tests-fail-already", f"The tests fail in the copy before anything is changed. {_mutation.COPY_LIMITS}", **about)
        if nothing := _run_counts.problem(tests):
            raise _sealed.SealError("no-tests-ran", f"It passed, but {nothing}. Name a command that runs the tests.", **about)
        about = {key: value for key, value in about.items() if key in {"copy_notes", "dropped_env"}}
        limit = first["seconds"] * 3 + 10
        rows, unread = _mistakes(copy, changed)
        waiting, noticed, unnoticed, tried = deque(rows), {name: 0 for name in changed}, [], 0
        loaded: dict[str, bool] = {}
        while waiting and budget - (time.monotonic() - started) > 2 * first["seconds"]:  # The last run is without a mistake.
            name, line, made = waiting.popleft()
            if not loaded.get(name, True):
                continue
            what, text = made.pop(0)
            tried += 1
            if not passes(name, text):
                noticed[name] += 1
                if made:  # A subtler one on this line comes after every line had its first.
                    waiting.append((name, line, made))
                continue
            if not noticed[name] and name not in loaded:
                loaded[name] = not passes(name, BROKEN.get(Path(name).suffix.lower(), "}}} broken on purpose\n"))
            if loaded.get(name, True):
                unnoticed.append((name, line, what))
        if tried and not passes():
            raise _sealed.SealError("tests-unstable", "The unchanged tests failed on a later run: they depend on files, databases or counters that an "
                                    "earlier run left behind, so nothing here can be trusted.", **about)
        left = {(name, line) for name, line, _ in waiting if loaded.get(name, True)}
        code = {name: (copy / name).read_text(encoding="utf-8", errors="replace").split("\n") for name, _, _ in unnoticed}
    return {"success": True, "command": argv, "tests": tests, "seconds": round(time.monotonic() - started, 1), "files": len(changed),
            "lines": sum(map(len, changed.values())), "tried": tried, "noticed": sum(noticed.values()),
            "unnoticed": [{"path": name, "line": line, "when": what, "code": " ".join(code[name][line - 1].split())[:160]}
                          for name, line, what in sorted(unnoticed)],
            "not_loaded": sorted(name for name, is_loaded in loaded.items() if not is_loaded), "lines_left": len(left), "cannot_change": unread, **about}


def _text(report: dict[str, Any]) -> list[str]:
    if not report["success"]:
        tail = report.get("stdout_tail", "") + report.get("stderr_tail", "")
        return [report["error"], *(["", *tail.strip().splitlines()[-20:]] if tail.strip() else [])]
    if "tried" not in report:
        return [report["note"]]
    missed = report["unnoticed"]
    lines = [f"{_output.plural(report['tried'], 'small mistake')} in {_output.plural(report['files'], 'file')}, one at a time: "
             f"the tests noticed {report['noticed']} ({report['seconds']:.0f} s)."]
    if missed:
        lines += ["", "No test notices when", *(f"  {item['path']}:{item['line']}  {item['when']}: {item['code']}" for item in missed[:SHOWN]),
                  *([f"  and {len(missed) - SHOWN} more"] if len(missed) > SHOWN else [])]
    if report["not_loaded"]:
        lines += ["", "No test loads", *(f"  {name}" for name in report["not_loaded"]),
                  "  With the whole file broken, the tests still pass. They may load another copy, such as an installed one."]
    left = ([f"  {_output.plural(report['lines_left'], 'line')} of the change: the time was up. Give it more with --budget."] if report["lines_left"] else [])
    left += [f"  {name}: {_policy.PRODUCT} can't make mistakes in this kind of file." for name in report["cannot_change"][:SHOWN]]
    return lines + (["", "Not tried to the end", *left] if left else [])


def run(args: argparse.Namespace) -> int:
    try:
        target = _storage.resolve_path(args.target_dir)
        _provenance.repo_root(target)
        argv = args.command_argv[1:] if args.command_argv[:1] == ["--"] else args.command_argv
        if not argv or not all(argv):
            raise ValueError("Pass the test command after --, such as -- npm test.")
        if not 0 < args.budget <= 86400:
            raise ValueError("Give --budget from 1 to 86400 seconds.")
        _mutation._check_keep(args.keep_env)
        about: dict[str, Any] = {}
        if args.places:
            changed = _asked(target, args.places)
        else:
            base = _leftovers.base_commit(target, args.base)
            changed, generated = _mutation.changed_lines(None, target, _sealed.Archive("", {}, [], [], 0.0, base))
            about = {"base": base, **({"generated": generated} if generated else {})}
        if not changed:
            about |= {"success": True, "note": "No line of code changed outside the tests. Name a file with --file to try one anyway."}
        else:
            about |= find(target, argv, changed, budget=args.budget, keep=args.keep_env)
    except _sealed.SealError as exc:
        return _output.print_json({"success": False, "error_code": exc.code, "error": str(exc), **exc.details}, 1, text=_text)
    except (OSError, ValueError, subprocess.SubprocessError, _integrity.IntegrityError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=_text)
    return _output.print_json(about, text=_text)
