"""How many tests a captured run executed, read from the summary its test runner printed.

A check can exit 0 having run nothing: a filter that matches no test, files the runner never found, every test
skipped. Runners say so only in their summary, so this reads the summaries of the common ones. Output without a
summary it knows, such as a type check's, stays uncounted rather than guessed.
"""
from __future__ import annotations

import re

KINDS = ("passed", "failed", "skipped")
# Bytes of each stream kept for counting; a receipt keeps a far shorter tail.
LIMIT = 512 * 1024
# What each runner's own word for a result means here. An expected failure ran, and so did a test that passed on a
# retry. Words that count something else, such as warnings or deselected tests, are left out.
_WORDS = {
    "passed": ("passed", "pass", "passing", "succeeded", "xfailed", "xpassed", "expected fail", "expected failures",
               "flaky", "+"),
    "failed": ("failed", "fail", "failing", "failure", "failures", "error", "errors", "cancelled",
               "unexpected successes", "-"),
    "skipped": ("skipped", "skip", "skips", "ignored", "pending", "pendings", "omissions", "todo", "incomplete",
                "did not run", "~"),
}
_KIND = {word: kind for kind, words in _WORDS.items() for word in words}
_ANY = "|".join(sorted((word for word in _KIND if word.isalpha() or " " in word), key=len, reverse=True))
_ITEM = re.compile(rf"(?P<count>\d+) (?:tests? )?(?P<word>{_ANY})\b"
                   rf"|(?:\b(?P<name>{_ANY})\s*[:=]?\s*|(?P<sign>[+~-]))(?P<value>\d+)", re.I)
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_SECONDS = r"\d+(?:\.\d+)?"
_LISTED = r"\d+ [a-z]+(?: [a-z]+)?"

# One pattern per summary, each tied to a whole line or to words only its runner prints, so that an application's own
# output is not taken for one. `items` lists counts by result; `total` says how many there were in all, for runners
# that name only what did not pass; a pattern with neither says that nothing ran.
_SUMMARIES = [re.compile(pattern, re.M) for pattern in (
    # pytest: `== 1 failed, 2 passed in 0.12s ==` or `no tests ran in 0.01s`, and what --collect-only prints.
    rf"^(?:=+ )?(?P<items>(?:no tests ran|{_LISTED})(?:, {_LISTED})*) in {_SECONDS}s(?: \([\w:, ]+\))?(?: =+)?$",
    rf"^(?:=+ )?\d+/\d+ tests? collected(?: \([^)\n]*\))? in {_SECONDS}s(?: =+)?$",
    # unittest and Django.
    rf"^Ran (?P<total>\d+) tests? in {_SECONDS}s\s+(?:OK|FAILED|NO TESTS RAN)(?: \((?P<items>[^)\n]*)\))?$",
    # Jest, Vitest, then Pest and `artisan test`.
    r"^Tests: +(?P<items>(?:\d+ [a-z]+, )*)\d+ total$",
    rf"^ +Tests {{2}}(?P<items>no tests|{_LISTED}(?: \| {_LISTED})*)(?: \(\d+\))?$",
    r"^ +Tests: +(?P<items>\d+ [a-z]+(?:, \d+ [a-z]+)*) \(\d+ assertions?\)$",
    r"^No test(?:s| files) found, exiting with code \d+",
    # Mocha, Playwright and AVA: one indented line per result.
    r"^ {2}(?P<items>\d+ (?:passing|pending|failing|passed|failed|flaky|skipped|did not run|tests? (?:passed|failed|skipped)))"
    r"(?: \([^)\n]+\))?$",
    r"^Error: No tests found",
    # Bun, then Deno.
    r"^(?P<items>(?: *\d+ (?:pass|fail|skip|todo|filtered out|errors?|snapshots?[^\n]*|expect\(\) calls)\n){1,9})Ran \d+ tests? across ",
    r"^(?:ok|FAILED) \| (?P<items>\d+ passed[^\n]*) \([^)\n]*\)$",
    # cargo test, one line per binary, and cargo-nextest.
    r"^test result: (?:ok|FAILED)\. (?P<items>\d+ passed; \d+ failed; \d+ ignored)",
    rf"^ *Summary \[ *{_SECONDS}s\] \d+(?:/\d+)? tests? run: (?P<items>[^\n]+)$",
    # RSpec, minitest and Rails, test-unit, then ExUnit and Bats.
    r"^(?P<total>\d+) examples?, (?P<items>\d+ failures?(?:, \d+ pending)?(?:, \d+ errors? occurred outside of examples)?)$",
    r"^(?P<total>\d+) (?:runs|tests), \d+ assertions, (?P<items>\d+ failures, \d+ errors, \d+ (?:skips|pendings, \d+ omissions))",
    r"^(?:\d+ (?:doctests?|propert(?:y|ies)), )*(?P<total>\d+) tests?, (?P<items>\d+ failures?(?:, \d+ [a-z]+)*)$",
    # PHPUnit.
    r"^OK \((?P<total>\d+) tests?, \d+ assertions?\)$",
    r"^Tests: (?P<total>\d+), Assertions: \d+(?P<items>(?:, [A-Za-z ]+: \d+)*)\.$",
    r"^No tests executed!$",
    # dotnet test, whose summary has three layouts.
    r"^(?:Passed|Failed|Skipped)! +- (?P<items>Failed: +\d+, Passed: +\d+, Skipped: +\d+), Total: +\d+",
    r"^Test summary: total: \d+, (?P<items>failed: \d+, succeeded: \d+, skipped: \d+)",
    r"^Test run summary: [^\n]*\n +total: \d+\n(?P<items>(?: +(?:failed|succeeded|skipped): \d+\n?)+)",
    r"^No test (?:matches the given testcase filter|is available in )",
    # Maven: the line that sums up a module, which names no time or class.
    r"^(?:\[\w+\] )?Tests run: (?P<total>\d+), (?P<items>Failures: \d+, Errors: \d+, Skipped: \d+)(?:, Flakes: \d+)?$",
    r"^(?:\[\w+\] )?No tests to run[.!]$",
    # CTest.
    r"^\d+% tests passed, (?P<items>\d+ tests failed) out of (?P<total>\d+)$",
    r"^No tests were found!!!$",
    # XCTest, where only the outermost suite counts, then Swift Testing.
    r"^Test Suite '(?:All|Selected) tests' (?:passed|failed)[^\n]*\n\s*Executed (?P<total>\d+) tests?, with (?P<items>[^(\n]+)",
    r"Test run with (?P<total>\d+) tests? (?:in \d+ suites? )?(?:passed|failed) after",
    # Dart and Flutter.
    r"^\d\d:\d\d (?P<items>\+\d+(?: ~\d+)?(?: -\d+)?): (?:All tests passed!|Some tests failed\.)$",
    r"^No tests ran\.$",
)]
# node --test and tape. Node counts a file in which no test ran as one passing test, named after the file.
_NODE = re.compile(r"^(?:ℹ|#) tests +\d+\n(?P<items>(?:(?:ℹ|#) (?:suites|pass|fail|cancelled|skipped|todo) +\d+\n?)+)", re.M)
_NODE_FILE = re.compile(r"^(?:✔|ok \d+ -) \S+\.[cm]?[jt]sx?(?: \([\d.]+m?s\))?$", re.M)
# A test file that could not load, for Jest and Vitest, whose test counts leave it out.
_FILES = re.compile(r"^(?:Test Suites: | *Test Files {2})(?P<items>[^\n]+)$", re.M)
# go test, whose plain output names packages only; -v and -json name the tests.
_GO_TEST = re.compile(r'^(?:--- (?P<plain>PASS|FAIL|SKIP): '
                      r'|\{(?=[^\n]*"Action":"(?P<event>pass|fail|skip)")(?=[^\n]*"Test":"[^"/]+"))', re.M)
_GO_PACKAGE = re.compile(r"^(?:\?\s+\S+\s+\[no test files\]|(?:ok|FAIL)\s+\S+\s+(?:\(cached\)|[\d.]+s|\[\w+ failed\])"
                         r"(?P<ran>(?![^\n]*\[no tests to run\]))?)", re.M)


def _counts(match: re.Match) -> dict[str, int]:
    groups = match.groupdict()
    found = dict.fromkeys(KINDS, 0)
    for item in _ITEM.finditer(groups.get("items") or ""):
        found[_KIND[(item["word"] or item["name"] or item["sign"]).lower()]] += int(item["count"] or item["value"])
    if groups.get("total"):
        found["passed"] = max(int(groups["total"]) - found["failed"] - found["skipped"], 0)
    return found


def _go(text: str) -> tuple[bool, list[dict[str, int]]]:
    """Whether `go test` ran tests it did not count, and the counts it gave."""
    results = [(match["plain"] or match["event"]).lower() for match in _GO_TEST.finditer(text)]
    if results:
        return False, [{"passed": results.count("pass"), "failed": results.count("fail"), "skipped": results.count("skip")}]
    packages = list(_GO_PACKAGE.finditer(text))
    if any(match["ran"] is not None for match in packages):
        return True, []
    return False, [dict.fromkeys(KINDS, 0)] if packages else []


def read(*streams: str) -> dict[str, int] | None:
    """The tests that passed, failed and were skipped, over every summary in the output, or None when no runner known
    here printed one."""
    found = []
    for stream in streams:
        text = _ANSI.sub("", stream).replace("\r\n", "\n")
        uncounted, counts = _go(text)
        if uncounted:
            return None
        counts += [_counts(match) for pattern in _SUMMARIES for match in pattern.finditer(text)]
        for match in _NODE.finditer(text):
            node = _counts(match)
            files = len(_NODE_FILE.findall(text))
            counts.append({**node, "passed": max(node["passed"] - files, 0)})
        if not any(count["failed"] for count in counts):
            counts += [{**dict.fromkeys(KINDS, 0), "failed": _counts(match)["failed"]} for match in _FILES.finditer(text)]
        found += counts
    return {kind: sum(count[kind] for count in found) for kind in KINDS} if found else None


def executed(tests: dict[str, int]) -> int:
    """How many tests ran to a result; a skipped one did not."""
    return tests["passed"] + tests["failed"]


def problem(tests: dict[str, int] | None) -> str | None:
    """Why a run shows nothing: it says that no test ran. An uncounted run gets the benefit of the doubt."""
    if tests is None or executed(tests):
        return None
    skipped = tests["skipped"]
    return "the check ran no tests" + (f" and skipped {skipped}" if skipped else "")
