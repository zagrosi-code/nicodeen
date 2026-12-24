"""What a worker says is held against its files and its recorded runs, and each mismatch is named."""

from __future__ import annotations

import os
from pathlib import Path
import shlex

import pytest

from attestation_support import PLAN, forge as load, git, run
from parallel_support import Hosts, Part, desk, parallel, plan_repo, there, write_files
from runtime_support import runtime_scope

NAMES = ("one", "two", "three", "four", "five", "six")
SECTIONS = {name: f"section-0{number}-{name}" for number, name in enumerate(NAMES, 1)}
OLD_TEST = "def test_old():\n    assert add(1, 2) == 3\n    assert add(2, 2) == 4\n"


def owns(name: str) -> tuple[str, str]:
    return f"src/{name}.py", f"tests/test_{name}.py"


@pytest.fixture(scope="module")
def runtime():
    with runtime_scope():
        yield load()


class Desk:
    """A section in the hands of somebody who works on it with nicodeen's own commands."""

    def __init__(self, runtime, repo: Path, name: str):
        self.runtime, self.repo, self.section, self.owns = runtime, repo, SECTIONS[name], owns(name)
        self.folder = desk(repo, self.section)
        self.flags = ("--planning-dir", str(self.folder / PLAN))

    def write(self, **files: str) -> None:
        write_files(self.folder, {name.replace("__", "/"): text for name, text in files.items()})

    def make(self, *names: str, text: str = "value = 1\n") -> None:
        write_files(self.folder, dict.fromkeys(names or self.owns, text))

    def verify(self, *words: str, check: list[str] | None = None) -> dict:
        return run(self.runtime, "implement-verify", *self.flags, "--target-dir", str(self.folder), "--section", self.section, *words, "--", *(check or there(*self.owns)))[1]

    def build(self) -> None:
        """Everything as it should be: the test first, and it fails."""
        self.make(self.owns[1])
        self.verify()
        self.make(self.owns[0])
        self.verify()

    def report(self, *more: str, files: tuple[str, ...] | None = None, status: str = "done") -> dict[str, str]:
        """Report, and return what is open: the names of the mismatches and what they say."""
        said = run(self.runtime, "parallel", "report", *self.flags, "--status", status, "--summary", "It works as its section says.",
                   *(word for name in (self.owns if files is None else files) for word in ("--file", name)), *more)[1]
        return {row["id"]: row["says"] for row in said["open"]} if "open" in said else said


@pytest.fixture
def hand_out(runtime, tmp_path, monkeypatch):
    def hand_out(*names: str, text: str = "", **files: str):
        Hosts(tmp_path / "bin", monkeypatch)
        repo = plan_repo(tmp_path, {SECTIONS[name]: Part(owns(name), text=text) for name in names}, files={"tests/test_old.py": OLD_TEST}, ignore="*.log\n")
        parallel(runtime, repo, "start", "--host", "claude", "--workers", str(len(names)))
        return [Desk(runtime, repo, name) for name in names]
    return hand_out


def test_every_false_claim_is_named(runtime, hand_out):
    """Six workers say that they are done. Each says something that is not so."""
    honest, liar, stranger, stale, failing, weak = hand_out(*NAMES)
    honest.build()
    assert honest.report("--test", shlex.join(there(*honest.owns))) == {}

    liar.make()
    shown = shlex.join(there(*liar.owns))
    assert liar.report("--test", shown, "--test", "pytest tests/test_all.py") == {
        f"not-run:{shown}": f"its section asks for `{shown}`, and no recorded run shows it",
        "not-run:pytest tests/test_all.py": "it says that it ran `pytest tests/test_all.py`, and no recorded run shows it"}

    stranger.build()
    stranger.write(source__py="", shared__txt="mine\n", debug__log="", **{"src__one.py": "value = 9\n", "source.py": "value = 3\n"})
    stranger.verify()
    assert stranger.report(files=(*stranger.owns, "docs/guide.md", "debug/log")) == {
        "outside:shared/txt": "it changed shared/txt, which its section does not name",
        "outside:source/py": "it changed source/py, which its section does not name",
        "outside:source.py": "it changed source.py, which its section does not name",
        "outside:debug/log": "it changed debug/log, which its section does not name",
        "theirs:src/one.py": f"it changed src/one.py, which belongs to {SECTIONS['one']}",
        "unchanged:docs/guide.md": "it says that it changed docs/guide.md, and it did not"}

    stale.build()
    stale.make(stale.owns[0], text="value = 2\n")
    assert [name.partition(":")[0] for name in stale.report()] == ["stale"]

    failing.build()
    (failing.folder / failing.owns[0]).unlink()
    failing.verify()
    assert {name.partition(":")[0]: says for name, says in failing.report(files=failing.owns[1:]).items()} == {
        "failed": f"`{shlex.join(there(*failing.owns))}` did not pass in its last recorded run (exit 1)",
        "missing": f"its section names {failing.owns[0]}, which is not there"}

    weak.build()
    weak.write(**{"tests/test_old.py": "import pytest\n\n\n@pytest.mark.skip\n" + OLD_TEST.replace("    assert add(2, 2) == 4\n", "")})
    weak.make(weak.owns[0], text="def total(items):\n    raise NotImplementedError\n")
    weak.verify()
    found = weak.report("--file", "tests/test_old.py")
    assert set(found) == {"outside:tests/test_old.py", "weakened:tests/test_old.py", f"stand-in:{weak.owns[0]}"}, found
    assert "NotImplementedError" in found[f"stand-in:{weak.owns[0]}"]

    status = parallel(runtime, honest.repo, "check", code=1)
    assert {row["section"]: len(row["open"]) for row in status["sections"]} == {
        SECTIONS["one"]: 0, SECTIONS["two"]: 2, SECTIONS["three"]: 6, SECTIONS["four"]: 1, SECTIONS["five"]: 2, SECTIONS["six"]: 3}


def test_missing_evidence_is_named(runtime, hand_out):
    """A check that never failed shows nothing, and the answer says how to record that it does."""
    late, silent = hand_out("one", "two")
    late.make()
    late.verify()
    found = late.report()
    assert set(found) == {"no-red"} and "--before" in found["no-red"]
    words = shlex.split(found["no-red"].split("`")[-2])
    assert run(runtime, *words[2:])[1]["success"]
    late.verify()
    assert late.report() == {}
    silent.build()
    assert parallel(runtime, silent.repo, "check", "--section", "two", code=1)["sections"][0]["open"] == [
        {"id": "no-report", "says": "it ended without a report", "judged": False}]


def test_a_waiver_stands_in_for_a_check_that_cannot_fail_first(runtime, hand_out):
    worker, = hand_out("one")
    worker.make()
    worker.verify()
    assert worker.report("--red-waiver", "config", "Settings only, which no test can miss.") == {}


def test_a_branch_that_moved_is_named(runtime, hand_out):
    worker, = hand_out("one")
    worker.build()
    git(worker.folder, "switch", "-q", "-c", "mine")
    assert "branch" in worker.report()
    git(worker.folder, "switch", "-q", "nicodeen/feature/section-01-one")
    git(worker.folder, "reset", "-q", "--soft", "HEAD~1")
    assert "base-moved" in worker.report()


def test_a_plan_that_changed_since_is_named(runtime, hand_out):
    worker, other = hand_out("one", "two")
    worker.build()
    other.build()
    plan = worker.repo / PLAN / "sections" / f"{worker.section}.md"
    plan.write_text(plan.read_text() + "\nIt also counts sheep.\n")
    assert worker.report() == {"plan-changed": "the plan says something else about its section than it did at the hand-out"}
    assert other.report() == {}
    parallel(runtime, worker.repo, "check", "--section", "one", code=1)
    parallel(runtime, worker.repo, "resume", "--section", "one", "--say", "Count the sheep too.")
    page = (worker.folder / PLAN / f"implementation/verification/parallel/{worker.section}-worker.md").read_text(encoding="utf-8")
    assert "It also counts sheep." in page and "The coordinator says: Count the sheep too." in page and "The runs you recorded count no more." in page


def test_marks_of_a_conflict_are_named(runtime, hand_out):
    worker, = hand_out("one")
    worker.build()
    worker.make(worker.owns[0], text="<<<<<<< HEAD\nvalue = 1\n=======\nvalue = 2\n>>>>>>> other\n")
    worker.verify()
    assert worker.report() == {f"conflict:{worker.owns[0]}": f"{worker.owns[0]} still holds the marks of a conflict"}


def test_a_file_that_git_ignores_is_named(runtime, hand_out):
    worker, = hand_out("one")
    worker.build()
    worker.write(**{"run.log": "data"})
    assert worker.report(files=(*worker.owns, "run.log")) == {"hidden:run.log": "Git ignores run.log, so it would not come in"}


def test_what_git_was_told_to_pass_over_is_named(runtime, hand_out):
    """An agent can hide a change from Git. A file that a sparse checkout leaves out is not there either, and nobody deleted it."""
    worker, = hand_out("one")
    worker.build()
    git(worker.folder, "update-index", "--skip-worktree", "source.py")
    (worker.folder / "source.py").unlink()
    git(worker.folder, "update-index", "--assume-unchanged", "tests/test_old.py")
    worker.write(**{"tests/test_old.py": OLD_TEST.replace("    assert add(2, 2) == 4\n", "")})
    assert set(worker.report()) == {"outside:tests/test_old.py", "weakened:tests/test_old.py"} | {f"stale:{shlex.join(there(*worker.owns))}"}
    assert git(worker.folder, "ls-files", "-v", "tests/test_old.py").startswith("h "), "a look changes nothing"


def test_files_count_as_an_agent_names_them(runtime, hand_out):
    worker, = hand_out("one")
    worker.build()
    assert worker.report(files=(str(worker.folder / worker.owns[0]), f"./{worker.owns[1]}")) == {}


def test_many_files_of_one_folder_are_one_mismatch(runtime, hand_out):
    worker, = hand_out("one")
    worker.build()
    worker.write(**{f"dist/{number}.js": "made" for number in range(9)}, **{"node_modules/tool/index.js": "a tool's own"})
    worker.verify()
    found = worker.report()
    assert found == {"outside:dist/": "it changed 9 files in dist/, such as dist/0.js, which its section does not name"}
    parallel(runtime, worker.repo, "check", code=1)
    parallel(runtime, worker.repo, "check", "--section", "one", "--accept", "outside:dist/", "--reason", "The page is served from there.")
    worker.write(**{"dist/10.js": "made"})
    worker.verify()
    assert worker.report() == {}, "the reason is about the folder"


def test_a_reason_settles_what_can_be_judged(runtime, hand_out):
    worker, = hand_out("one")
    worker.build()
    worker.write(**{"shared.txt": "a line\n"})
    shown = shlex.join(there(*worker.owns))
    worker.report()
    assert len(parallel(runtime, worker.repo, "check", code=1)["sections"][0]["open"]) == 2
    accept = ("check", "--section", "one", "--accept")
    assert "No reason settles" in parallel(runtime, worker.repo, *accept, f"stale:{shown}", "--reason", "It is fine as it is.", code=1)["error"]
    assert "has no open mismatch" in parallel(runtime, worker.repo, *accept, "outside:other.txt", "--reason", "It is fine as it is.", code=1)["error"]
    assert "Say with --reason" in parallel(runtime, worker.repo, *accept, "outside:shared.txt", code=1)["error"]
    parallel(runtime, worker.repo, *accept, "outside:shared.txt", "--reason", "Both sections add a line there.", code=1)
    worker.verify()
    assert worker.report() == {}, "what was accepted stays accepted"
    assert parallel(runtime, worker.repo, "check")["success"]


def test_a_file_that_every_section_may_write_is_settled_once(runtime, hand_out):
    one, two = hand_out("one", "two")
    for worker in (one, two):
        worker.write(**{"shared.txt": f"{worker.section}\n"})
        worker.build()
        assert set(worker.report()) == {"outside:shared.txt"}
    parallel(runtime, one.repo, "start", "--share", "shared.txt", code=1)  # Nothing is left to hand out.
    assert parallel(runtime, one.repo, "check")["success"] and two.report() == {}


def test_a_question_stops_the_section(runtime, hand_out):
    worker, = hand_out("one")
    assert "Say with --question" in worker.report(status="blocked")["error"]
    assert worker.report("--question", "Which one is right?", status="blocked") == {}
    decide = parallel(runtime, worker.repo, "status")["decide"]
    assert decide[0]["says"] == "it asks: Which one is right?" and "--say '<the answer>'" in decide[0]["ways"]["answer"]


def test_only_a_worker_reports(runtime, tmp_path):
    repo = plan_repo(tmp_path, {SECTIONS["one"]: Part(owns("one"))})
    code, said = run(runtime, "parallel", "report", "--planning-dir", str(repo / PLAN), "--status", "done")
    assert code == 1 and "Only a worker reports" in said["error"]


@pytest.mark.parametrize(("ran", "check", "same"), (
    ("pytest a.py", "pytest a.py", True),
    ("uv run pytest a.py", "pytest a.py", True),
    ("pytest a.py", "uv run pytest a.py", True),
    ("uv run --with pytest --frozen -- python3 -m pytest a.py", "pytest a.py", True),
    ("/usr/bin/python3.12 -m pytest a.py", "python -m pytest a.py", True),
    ("./node_modules/.bin/vitest run", "npx --yes vitest run", True),
    ("env CI=1 npm test", "npm test", True),
    ("npm test", "env CI=1 npm test", os.name == "nt"),
    ("env PYTEST_ADDOPTS=-q pytest a.py", "env PYTEST_ADDOPTS=-q pytest a.py", True),
    ("env PYTEST_ADDOPTS=--collect-only pytest a.py", "pytest a.py", False),
    ("env PATH=stubs npm test", "npm test", False),
    ("pytest --collect-only a.py", "pytest a.py", False),
    ("pytest -q a.py", "pytest a.py", False),
    ("pytest a.py -k one", "pytest a.py", False),
    ("pytest a.py::test_one", "pytest a.py", False),
    ("pytest b.py a.py", "pytest a.py b.py", False),
    ("uv run --directory other pytest a.py", "pytest a.py", False),
    ("npm test", "npm test -- cart", False),
    ("echo npm test", "npm test", False),
    ("uv run", "pytest", False),
))
def test_whether_a_recorded_run_is_the_check(runtime, ran, check, same):
    assert runtime.parallel_checks.covers(ran.split(), check.split()) is same


@pytest.mark.parametrize("ran", (None, [], "pytest a.py", ["pytest", 1]))
def test_a_run_of_another_shape_is_no_check(runtime, ran):
    assert not runtime.parallel_checks.covers(ran, ["pytest", "a.py"])


def test_a_report_of_another_shape_counts_for_nothing(runtime, hand_out):
    worker, = hand_out("one")
    worker.build()
    path = worker.folder / PLAN / f"implementation/verification/parallel/{worker.section}-told.json"
    for damage in ("[]", "{", '{"status": "merged", "at": "2026-12-23T00:00:00+00:00"}', '{"status": "done", "at": "yesterday"}', '{"status": "done", "at": 3}'):
        path.write_text(damage)
        assert parallel(runtime, worker.repo, "check", code=1)["sections"][0]["open"][0]["id"] == "no-report", damage
    path.write_text('{"status": "done", "at": "2026-12-23T00:00:00Z", "files": 3, "tests": {"a": 1}}')
    assert parallel(runtime, worker.repo, "check")["success"]
