"""A captured check counts the tests its runner reports, and one that ran none is no evidence."""

import json
import sys
import time

import pytest

from forge_test_helpers import ROOT
from runtime_support import load_runtime
from test_compact_plan import SECTION
from test_verification_receipts import passing_plan

NODE = "ℹ tests {}\nℹ suites 0\nℹ pass {}\nℹ fail {}\nℹ cancelled 0\nℹ skipped {}\nℹ todo 0\nℹ duration_ms 33.8"
# What each runner printed for a real run, or its documented layout, and its passed, failed and skipped tests.
SUMMARIES = {
    "pytest": ("=== 1 failed, 2 passed, 1 skipped, 3 warnings in 0.12s ===", (2, 1, 1)),
    "pytest quiet": ("2 passed, 2 skipped in 0.00s", (2, 0, 2)),
    "pytest colored": ("\x1b[32m\x1b[1m3 passed\x1b[0m\x1b[32m in 0.01s\x1b[0m", (3, 0, 0)),
    "pytest long": ("======= 3 passed, 1 xfailed in 75.10s (0:01:15) =======", (4, 0, 0)),
    "pytest error": ("1 error in 0.05s", (0, 1, 0)),
    "pytest filter": ("\n4 deselected in 0.00s", (0, 0, 0)),
    "pytest none": ("no tests ran in 0.01s", (0, 0, 0)),
    "pytest collect": ("4 tests collected in 0.00s", (0, 0, 0)),
    "pytest collect filter": ("2/4 tests collected (2 deselected) in 0.00s", (0, 0, 0)),
    "unittest": ("Ran 4 tests in 0.000s\n\nOK (skipped=2)", (2, 0, 2)),
    "unittest failing": ("Ran 4 tests in 0.000s\n\nFAILED (failures=1, errors=1, skipped=1, expected failures=1)", (1, 2, 1)),
    "unittest none": ("Ran 0 tests in 0.000s\n\nOK", (0, 0, 0)),
    "unittest none, 3.12": ("Ran 0 tests in 0.000s\n\nNO TESTS RAN", (0, 0, 0)),
    "unittest windows": ("Ran 4 tests in 0.000s\r\n\r\nOK (skipped=2)\r\n", (2, 0, 2)),
    "jest": ("Test Suites: 1 passed, 1 total\nTests:       1 failed, 2 skipped, 1 todo, 3 passed, 7 total", (3, 1, 3)),
    "jest filter": ("Test Suites: 1 skipped, 0 of 1 total\nTests:       5 skipped, 5 total", (0, 0, 5)),
    "jest unloadable": ("Test Suites: 1 failed, 1 total\nTests:       0 total", (0, 1, 0)),
    "jest none": ("No tests found, exiting with code 0", (0, 0, 0)),
    "vitest": (" Test Files  1 passed (1)\n      Tests  2 passed | 1 expected fail | 1 skipped (4)", (3, 0, 1)),
    "vitest skipped": (" Test Files  1 skipped (1)\n      Tests  3 skipped (3)", (0, 0, 3)),
    "vitest unloadable": (" Test Files  1 failed (1)\n      Tests  no tests", (0, 1, 0)),
    "node": ("✔ one (0.2ms)\n﹣ two (0.03ms) # SKIP\n✔ none.test.js (21.0ms)\n" + NODE.format(3, 2, 0, 1), (1, 0, 1)),
    "node none": ("✔ a.test.js (29.4ms)\n✔ none.test.js (22.2ms)\n" + NODE.format(2, 2, 0, 0), (0, 0, 0)),
    "node tap": ("ok 1 - none.test.js\n1..1\n" + NODE.format(1, 1, 0, 0).replace("ℹ", "#"), (0, 0, 0)),
    "tape": ("# tests 3\n# pass  3\n\n# ok", (3, 0, 0)),
    "mocha": ("\n  3 passing (5ms)\n  1 pending\n  2 failing\n", (3, 2, 1)),
    "mocha none": ("\n\n  0 passing (1ms)\n", (0, 0, 0)),
    "playwright": ("  1 failed\n    [chromium] › a.spec.ts:3:5 › shows 3 failed items\n  1 flaky\n  2 passed (2.1s)", (3, 1, 0)),
    "playwright skipped": ("Running 3 tests using 1 worker\n\n  3 skipped", (0, 0, 3)),
    "bun": (" 3 pass\n 1 skip\n 0 fail\n 5 expect() calls\nRan 4 tests across 1 file. [10.00ms]", (3, 0, 1)),
    "deno": ("\nok | 1 passed (2 steps) | 0 failed | 1 ignored (2ms)\n", (1, 0, 1)),
    "deno filter": ("ok | 0 passed | 0 failed | 2 filtered out (1ms)", (0, 0, 0)),
    "cargo": ("test result: ok. 1 passed; 0 failed; 1 ignored; 0 measured; 0 filtered out; finished in 0.00s\n   Doc-tests a\n"
              "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out", (2, 0, 1)),
    "cargo filter": ("test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 41 filtered out; finished in 0.00s", (0, 0, 0)),
    "nextest": ("     Summary [   0.005s] 3 tests run: 3 passed, 1 skipped", (3, 0, 1)),
    "rspec": ("3 examples, 1 failure, 1 pending", (1, 1, 1)),
    "rspec none": ("0 examples, 0 failures", (0, 0, 0)),
    "rspec unloadable": ("0 examples, 0 failures, 1 error occurred outside of examples", (0, 1, 0)),
    "minitest": ("3 runs, 5 assertions, 0 failures, 0 errors, 1 skips", (2, 0, 1)),
    "test-unit": ("3 tests, 5 assertions, 0 failures, 0 errors, 1 pendings, 0 omissions, 0 notifications", (2, 0, 1)),
    "exunit": ("1 doctest, 3 tests, 0 failures, 1 excluded, 1 skipped", (2, 0, 1)),
    "bats": ("3 tests, 1 failure, 1 skipped", (1, 1, 1)),
    "phpunit": ("OK (3 tests, 5 assertions)", (3, 0, 0)),
    "phpunit issues": ("OK, but some tests were skipped!\nTests: 3, Assertions: 5, Skipped: 1.", (2, 0, 1)),
    "phpunit none": ("No tests executed!", (0, 0, 0)),
    "pest": ("\n  Tests:    1 skipped, 2 passed (3 assertions)\n  Duration: 0.1s", (2, 0, 1)),
    "dotnet": ("Passed!  - Failed:     0, Passed:     3, Skipped:     1, Total:     4, Duration: 5 ms - a.dll", (3, 0, 1)),
    "dotnet logger": ("Test summary: total: 4, failed: 1, succeeded: 2, skipped: 1, duration: 1.2s", (2, 1, 1)),
    "dotnet platform": ("Test run summary: Passed! - a.dll (net9.0|arm64)\n  total: 4\n  failed: 0\n  succeeded: 3\n  skipped: 1",
                        (3, 0, 1)),
    "dotnet filter": ("No test matches the given testcase filter `x` in a.dll", (0, 0, 0)),
    "maven": ("[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.01 s -- in a.B\n"
              "[INFO] Results:\n[INFO] \n[INFO] Tests run: 4, Failures: 0, Errors: 1, Skipped: 1\n", (2, 1, 1)),
    "maven none": ("[INFO] No tests to run.", (0, 0, 0)),
    "ctest": ("100% tests passed, 0 tests failed out of 3", (3, 0, 0)),
    "ctest none": ("No tests were found!!!", (0, 0, 0)),
    "xctest": ("Test Suite 'a' passed at x\n\t Executed 2 tests, with 0 failures (0 unexpected) in 0.001 (0.002) seconds\n"
               "Test Suite 'All tests' passed at 2026-12-23.\n"
               "\t Executed 2 tests, with 1 test skipped and 0 failures (0 unexpected) in 0.001 (0.002) seconds", (1, 0, 1)),
    "swift testing": ("✔ Test run with 3 tests in 1 suite passed after 0.001 seconds.", (3, 0, 0)),
    "flutter": ("00:01 +3 ~1: All tests passed!", (3, 0, 1)),
    "flutter failing": ("00:01 +3 ~1 -2: Some tests failed.", (3, 2, 1)),
    "go none": ("ok  \texample.com/a\t0.055s [no tests to run]\n?   \texample.com/a/b\t[no test files]", (0, 0, 0)),
    "go verbose": ("--- SKIP: TestSkip (0.00s)\n--- PASS: TestOne (0.00s)\n    --- PASS: TestOne/sub (0.00s)\nPASS", (1, 0, 1)),
    "go json": ('{"Action":"pass","Package":"a","Test":"TestOne","Elapsed":0}\n'
                '{"Action":"pass","Package":"a","Test":"TestOne/sub","Elapsed":0}\n{"Action":"pass","Package":"a"}', (1, 0, 0)),
    # Nothing to count: a runner that names packages only, other checks, and an application's own words.
    "go": ("ok  \texample.com/a\t0.155s\n?   \texample.com/a/b\t[no test files]", None),
    "go cached": ("ok  \texample.com/a\t(cached)", None),
    "go unbuildable": ("FAIL\texample.com/a [build failed]\nFAIL", None),
    "silent": ("", None),
    "ruff": ("All checks passed!", None),
    "eslint": ("✖ 3 problems (2 errors, 1 warning)", None),
    "mypy": ("Success: no issues found in 41 source files", None),
    "application": ("Processed 12 passed 3 failed records in 4s\nno tests ran on 0 servers", None),
}


@pytest.fixture(scope="module")
def forge():
    return load_runtime(ROOT / "scripts/zagrosi_skills.py")


@pytest.fixture
def ws(forge, tmp_path):
    """A repository whose check prints what `says.txt` holds and exits with the code in `code.txt`."""
    planning, target = passing_plan(tmp_path / "plan"), tmp_path / "repo"
    target.mkdir()
    (target / "check.py").write_text(
        "import pathlib, sys\nsys.stdout.reconfigure(encoding='utf-8')\n"
        "print(pathlib.Path('says.txt').read_text(encoding='utf-8'))\nsys.exit(int(pathlib.Path('code.txt').read_text()))\n")
    return forge, planning, target


CHECK = [sys.executable, "check.py"]


def says(ws, text, code=0):
    (ws[2] / "says.txt").write_text(text, encoding="utf-8")
    (ws[2] / "code.txt").write_text(str(code))


def call(ws, capsys, *args):
    code = ws[0].entrypoint.main([str(arg) for arg in args])
    return code, json.loads(capsys.readouterr().out)


def verify(ws, capsys):
    return call(ws, capsys, "implement-verify", "--planning-dir", ws[1], "--target-dir", ws[2], "--section", SECTION, "--", *CHECK)


def record(ws, capsys, *extra):
    receipt = ws[1] / "implementation/verification" / f"{SECTION}.json"
    return call(ws, capsys, "implement-record-section", "--sections-dir", ws[1] / "sections", "--target-dir", ws[2], "--section",
                SECTION, "--review-status", "pass", "--flight", "off", "--verification-receipt", receipt, *extra)


@pytest.mark.parametrize("name", SUMMARIES)
def test_each_runners_summary_is_counted(forge, name):
    text, expected = SUMMARIES[name]
    counts = forge.run_counts.read(text, "")
    assert (None if counts is None else tuple(counts.values())) == expected


def test_counts_add_up_over_every_summary_and_both_streams(forge):
    out = "2 passed in 0.10s\nno tests ran in 0.01s\n"
    assert forge.run_counts.read(out, "Ran 3 tests in 0.001s\n\nOK (skipped=1)\n") == {"passed": 4, "failed": 0, "skipped": 1}


@pytest.mark.parametrize("line, count", [
    ("a", 1), ("12 ", 1), ("  3 passed\n", 1), (" 3 pass\n", 1), ("ok 1 - a.js\n", 1), ("ℹ pass 1\n", 1), ("1 passed, ", 1),
    ("=", 1), ("Test run summary: \n", 1), ("1 doctest, ", 1), ("+3 ", 1), ("{\"Action\":\"pass\" ", 1),
])
def test_a_full_buffer_is_read_quickly(forge, line, count):
    text = (line * (forge.run_counts.LIMIT // len(line.encode())))[:forge.run_counts.LIMIT]
    started = time.perf_counter()
    forge.run_counts.read(text)
    assert time.perf_counter() - started < 5  # Milliseconds here; a pattern that backtracks takes minutes.


@pytest.mark.parametrize("text", [
    "3 skipped in 0.01s", "Ran 0 tests in 0.000s\n\nOK", SUMMARIES["cargo filter"][0], SUMMARIES["node none"][0],
], ids=["all skipped", "none found", "filter matches nothing", "empty files"])
def test_a_pass_that_ran_no_test_is_refused(ws, capsys, text):
    says(ws, "1 failed in 0.01s", 1)
    assert verify(ws, capsys)[1]["tests"] == {"passed": 0, "failed": 1, "skipped": 0}
    says(ws, text)
    code, result = verify(ws, capsys)
    assert code == 1 and result["outcome"] == "failed" and result["exit_code"] == 0
    assert result["error"].startswith("The check ran no tests")
    code, result = record(ws, capsys)
    assert code == 1 and SECTION not in ws[0].state.completed_sections(ws[1])


def test_a_failure_that_ran_no_test_is_no_red_run(ws, capsys):
    says(ws, "no tests ran in 0.01s", 5)
    code, result = verify(ws, capsys)
    assert code == 1 and "ran no tests" in result["error"]
    says(ws, "1 passed in 0.01s")
    assert verify(ws, capsys)[0] == 0
    code, result = record(ws, capsys)
    assert code == 1 and result["error_code"] == "missing-red-run"


def test_a_counted_red_and_green_are_recorded_with_their_counts(ws, capsys):
    says(ws, "1 failed, 2 passed in 0.01s", 1)
    verify(ws, capsys)
    says(ws, "3 passed, 1 skipped in 0.01s")
    code, result = verify(ws, capsys)
    assert code == 0 and result["tests"] == {"passed": 3, "failed": 0, "skipped": 1} and "warnings" not in result
    code, result = record(ws, capsys)
    assert code == 0, result
    assert result["record"]["verification_result"]["tests"] == {"passed": 3, "failed": 0, "skipped": 1}


def test_a_check_without_a_summary_stays_uncounted(ws, capsys):
    says(ws, "All checks passed!")
    code, result = verify(ws, capsys)
    assert code == 0 and "tests" not in result and result["error"] is None


def test_a_summary_after_long_output_is_still_counted(ws, capsys):
    says(ws, "log line\n" * 100_000 + "2 passed in 0.10s")
    code, result = verify(ws, capsys)
    assert code == 0 and result["tests"]["passed"] == 2
    assert result["stdout_truncated"] is True and len(result["stdout_tail"].encode()) <= 2000


def test_zero_tests_are_not_judged_from_part_of_the_output(ws, capsys):
    says(ws, "2 passed in 0.10s\n" + "log line\n" * 100_000 + "no tests ran in 0.01s")
    code, result = verify(ws, capsys)
    assert code == 0 and "tests" not in result


def test_a_rerun_with_fewer_tests_says_so(ws, capsys):
    says(ws, "1 failed, 4 passed in 0.01s", 1)
    verify(ws, capsys)
    says(ws, "3 passed, 2 skipped in 0.01s")
    code, result = verify(ws, capsys)
    assert code == 0
    assert result["warnings"] == ["This check ran 3 tests; its previous capture ran 5. Name the tests that are gone or skipped, and why."]


def test_a_symptom_that_ran_no_test_is_not_recorded(ws, capsys):
    says(ws, "no tests ran in 0.01s", 5)
    code, result = call(ws, capsys, "debug-record", "--planning-dir", ws[1], "--target-dir", ws[2], "--symptom", "Labels fail",
                        "--", *CHECK)
    assert code == 1 and "the check ran no tests" in result["error"]
    assert not (ws[1] / "implementation/debug.json").exists()
