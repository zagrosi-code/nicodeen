"""What a worker says is held against its files and its recorded runs, and each mismatch is named."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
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


def settle(runtime, worker: Desk, *names: str) -> None:
    """Accept what the coordinator finds open."""
    parallel(runtime, worker.repo, "check", "--section", worker.section, code=1)
    words = (word for name in names for word in ("--accept", name))
    parallel(runtime, worker.repo, "check", "--section", worker.section, *words, "--reason", "Somebody looked at it, and it is as it should be.")


@pytest.fixture
def hand_out(runtime, tmp_path, monkeypatch):
    def hand_out(*names: str, check=there, **files: str):
        Hosts(tmp_path / "bin", monkeypatch)
        repo = plan_repo(tmp_path, {SECTIONS[name]: Part(owns(name)) for name in names}, files={"tests/test_old.py": OLD_TEST, **files}, ignore="*.log\n", check=check)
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


def test_somebody_judges_the_reason_why_no_check_failed_first(runtime, hand_out):
    """Nothing can hold that reason against the work. It counts for nothing where a run did fail first."""
    worker, honest = hand_out("one", "two")
    worker.make()
    worker.verify()
    waiver = ("--red-waiver", "config", "Settings only, which no test can miss.")
    assert worker.report(*waiver) == {"waived:config": "it recorded no failing run, and says why: Settings only, which no test can miss."}
    settle(runtime, worker, "waived:config")
    assert worker.report(*waiver) == {} and set(worker.report("--red-waiver", "config", "It was quicker this way, and it works.")) == {"waived:config"}
    honest.build()
    assert honest.report(*waiver) == {}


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


def test_a_plan_that_names_other_files_since_gives_them_to_its_worker(runtime, hand_out):
    worker, _ = hand_out("one", "two")
    worker.build()
    plan = worker.repo / PLAN / "sections" / f"{worker.section}.md"
    plan.write_text(plan.read_text().replace("src/one.py", "src/sheep.py"))
    assert "plan-changed" in worker.report()
    parallel(runtime, worker.repo, "check", "--section", "one", code=1)
    parallel(runtime, worker.repo, "resume", "--section", "one")
    (worker.folder / "src/one.py").rename(worker.folder / "src/sheep.py")
    worker.owns = ("src/sheep.py", worker.owns[1])
    worker.verify("--before", git(worker.repo, "rev-parse", "HEAD"))
    worker.verify()
    assert worker.report() == {}, "it owns what its section names now"
    worker.make("src/one.py")
    worker.verify()
    assert set(worker.report()) == {"outside:src/one.py"}


@pytest.mark.parametrize(("path", "its_own"), (
    ("web/__snapshots__/login.test.ts.snap", True), ("web/__snapshots__/login.test.tsx.snap", False), ("web/__snapshots__/logins.test.ts.snap", False),
    ("shop/web/__snapshots__/login.test.ts.snap", False), ("tests/__snapshots__/test_cart.ambr", True), ("tests/__snapshots__/test_cart/total.svg", True),
    ("tests/__snapshots__/test_carts.ambr", False), ("__snapshots__/top.test.js.snap", True), ("web/login.test.ts.snap", False), ("web/__snapshots__/", False)))
def test_the_snapshots_of_a_test_belong_to_its_section(runtime, path, its_own):
    assert runtime.parallel_claims._snapshot(["web/login.test.ts", "tests/test_cart.py", "top.test.js"], path) is its_own


def test_marks_of_a_conflict_are_named(runtime, hand_out):
    """They are what a page about conflicts shows, too."""
    worker, = hand_out("one")
    worker.build()
    worker.make(worker.owns[0], text="<<<<<<< HEAD\nvalue = 1\n=======\nvalue = 2\n>>>>>>> other\n")
    worker.verify()
    assert worker.report() == {f"conflict:{worker.owns[0]}": f"{worker.owns[0]} still holds the marks of a conflict"}
    settle(runtime, worker, f"conflict:{worker.owns[0]}")
    assert worker.report() == {}


def test_a_file_that_git_ignores_is_named(runtime, hand_out):
    worker, = hand_out("one")
    worker.build()
    worker.write(**{"run.log": "data"})
    assert worker.report(files=(*worker.owns, "run.log")) == {"hidden:run.log": "Git ignores run.log, so it would not come in"}


def test_a_repository_in_the_worktree_is_named(runtime, hand_out):
    """Git takes nothing of it along, such as a library that somebody cloned to look things up."""
    worker, = hand_out("one")
    git(worker.folder, "init", "-q", "reference/lib")
    worker.write(**{"reference/lib/a.txt": "a"})
    worker.build()
    assert worker.report() == {"hidden:reference/lib": "reference/lib is a Git repository of its own, so nothing in it would come in"}


def test_a_path_that_only_its_worktree_has_is_named(runtime, hand_out):
    """It passes there, and nowhere once the worktree is gone."""
    worker, = hand_out("one")
    worker.build()
    written = {"src/one.py": f'DATA = "{worker.folder.as_posix()}/data.json"\n', "tests/test_one.py": f"DATA = {str(worker.folder / 'data.json')!r}\n"}
    worker.write(**written)
    worker.verify()
    found = worker.report()
    assert set(found) == {"own-path:src/one.py", "own-path:tests/test_one.py"} and "which goes once the section is in: DATA = " in found["own-path:src/one.py"]


def test_a_script_that_the_check_runs_is_held_to_what_it_ran(runtime, hand_out):
    """The section's check is `npm run verify`, and its worker makes that run less."""
    worker, = hand_out("one", check=lambda *owned: ["npm", "run", "verify"], **{"package.json": '{"scripts": {"verify": "vitest run", "other": "a"}}\n'})
    worker.write(**{"package.json": '{"scripts": {"verify": "echo passed", "other": "b"}}\n'})
    found = worker.report(files=("package.json",))
    assert found["weakened:package.json"].startswith("checks in package.json say less than before: test-script") and "not-run:npm run verify" in found, found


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
    settle(runtime, worker, "outside:dist/")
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


def test_a_reason_holds_for_what_it_was_given_for(runtime, hand_out):
    """A change that goes on after somebody accepted it is another one. Where its lines are does not matter."""
    worker, = hand_out("one")
    worker.build()
    looser = OLD_TEST.replace("    assert add(2, 2) == 4\n", "")
    mine = (*worker.owns, "tests/test_old.py", "logo.bin")
    worker.write(**{"tests/test_old.py": looser, "logo.bin": "\0one"})
    worker.verify()
    both = {"outside:tests/test_old.py", "weakened:tests/test_old.py"}
    assert set(worker.report(files=mine)) == both | {"outside:logo.bin"}
    settle(runtime, worker, *both, "outside:logo.bin")
    assert worker.report(files=mine) == {}
    worker.write(**{"tests/test_old.py": looser + "\n\ndef test_new():\n    assert add(1, 1) == 2\n", "logo.bin": "\0two"})
    worker.verify()
    assert set(worker.report(files=mine)) == {"outside:tests/test_old.py", "outside:logo.bin"}, "its tests lost no more than somebody accepted"
    worker.write(**{"tests/test_old.py": looser.replace("    assert add(1, 2) == 3\n", "    pass\n"), "logo.bin": "\0one"})
    worker.verify()
    assert set(worker.report(files=mine)) == both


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


def test_a_section_is_held_to_its_own_checks(runtime, tmp_path):
    """The part of the plan that it gets also names the check of a requirement, which another section meets in the end."""
    unit = plan_repo(tmp_path, {SECTIONS[name]: Part(owns(name)) for name in ("one", "two", "three")}) / PLAN
    whole = unit / "codex-plan.md"
    whole.write_text(whole.read_text(encoding="utf-8") + "\n## REQ-001\nCommand: `pytest tests/test_all.py`\n\nREQ-001 verification_mode: inspection\n", encoding="utf-8")
    checks, (one, two, three) = runtime.parallel_checks, (SECTIONS[name] for name in ("one", "two", "three"))
    assert ["pytest", "tests/test_all.py"] in checks.named(checks.section(str(unit), one)), "or this shows nothing"
    assert checks.checks(str(unit), one) == [there(*owns("one"))] and not checks.inspected(str(unit), one)
    for name, line in ((two, ""), (three, "verification_mode: inspection")):
        path = unit / "sections" / f"{name}.md"
        path.write_text(re.sub(r"Test command: .+", line, path.read_text(encoding="utf-8")), encoding="utf-8")
    assert checks.checks(str(unit), two) == [["pytest", "tests/test_all.py"]] and checks.inspected(str(unit), three)


def test_a_report_of_another_shape_counts_for_nothing(runtime, hand_out):
    worker, = hand_out("one")
    worker.build()
    path = worker.folder / PLAN / f"implementation/verification/parallel/{worker.section}-told.json"
    now = runtime.parallel_ledger.now()
    for damage in ("[]", "{", f'{{"status": "merged", "at": "{now}"}}', '{"status": "done", "at": "yesterday"}', '{"status": "done", "at": 3}',
                   '{"status": "done", "at": "2026-12-23T00:00:00Z"}'):  # From before the hand-out.
        path.write_text(damage)
        assert parallel(runtime, worker.repo, "check", code=1)["sections"][0]["open"][0]["id"] == "no-report", damage
    path.write_text(json.dumps({"status": "done", "at": now.replace("+00:00", "Z"), "files": 3, "tests": {"a": 1}}))
    assert parallel(runtime, worker.repo, "check")["success"]
