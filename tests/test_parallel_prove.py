"""What shows, on the merged result, that a section works, and what is left in the checkout when it does not."""

from __future__ import annotations

from collections.abc import Mapping
import json
from pathlib import Path
import sys

import pytest

from attestation_support import PLAN, forge as load, git
from parallel_support import Hosts, Part, in_process, parallel, plan_repo, records, there, write_files
from runtime_support import runtime_scope
from test_parallel_claims import Desk, owns, SECTIONS, settle

ONE, TWO = SECTIONS["one"], SECTIONS["two"]


@pytest.fixture(scope="module")
def runtime():
    with runtime_scope():
        yield load()


@pytest.fixture
def desks(runtime, tmp_path, monkeypatch):
    """Two sections in the hands of somebody, in a project with a runner of its own."""
    def desks(runner: str = "", options: tuple[str, ...] = (), files: Mapping[str, str] = {}, one: tuple[str, ...] = owns("one"), check=there) -> tuple[Desk, Desk]:
        Hosts(tmp_path / "bin", monkeypatch)
        in_process(runtime, monkeypatch)
        parts = {ONE: Part(one), TWO: Part(owns("two"))}
        repo = plan_repo(tmp_path, parts, files={"shared.txt": "", **({"check.py": runner} if runner else {}), **files}, ignore="__pycache__\nmade/\n", check=check)
        parallel(runtime, repo, "start", "--host", "claude", "--workers", "2", "--share", "shared.txt", *options)
        first, second = Desk(runtime, repo, "one"), Desk(runtime, repo, "two")
        first.owns = one
        return first, second
    return desks


def merge(runtime, repo: Path, *args: str, code: int = 0) -> dict:
    return parallel(runtime, repo, "merge", *args, code=code)


# Fails while a file is missing, and with the check of section one also while shared.txt lacks its line.
TOGETHER = """import pathlib, sys
missing = [name for name in sys.argv[1:] if not pathlib.Path(name).is_file()]
if "src/one.py" in sys.argv and pathlib.Path("shared.txt").read_text() and "one" not in pathlib.Path("shared.txt").read_text().split():
    missing.append("what one wrote in shared.txt")
print("missing:", *missing) if missing else print(len(sys.argv) - 1, "passed")
sys.exit(bool(missing))
"""


def clash(runtime, desks, *given, **files: tuple[str, str, str]) -> tuple[Desk, Desk]:
    """Two sections that changed the same files, one of them in, and both sides of each clash in the folder of the other."""
    both = {f"shared/{name}.txt": texts for name, texts in files.items()}
    one, two = desks(*given, options=("--share", "shared/"), files={name: before for name, (before, _, _) in both.items()})
    for number, worker in enumerate((one, two), 1):
        worker.build()
        write_files(worker.folder, {name: texts[number] for name, texts in both.items()})
        worker.verify()
        assert worker.report() == {}
    assert "it clashes with what came in" in merge(runtime, one.repo, code=1)["not_in"][TWO]
    parallel(runtime, one.repo, "resume", "--section", "two")
    return one, two


def test_what_a_settled_clash_lost_is_named(runtime, desks):
    """Its own side alone, both versions of one line, or a line back that the other had taken out: before its merge is committed, and after that."""
    _, two = clash(runtime, desks, names=("a\nb\nc\n", "b\nc\none\n", "a\nb\nc\ntwo\n"), version=("version = 1\n", "version = 2\n", "version = 3\n"), fine=("", "one\n", "two\n"))
    write_files(two.folder, {"shared/names.txt": "a\nb\nc\ntwo\n", "shared/version.txt": "version = 2\nversion = 3\n", "shared/fine.txt": "two\none\n"})
    names = ("shared/names.txt is not what both sides of a merge wanted: it has lines again that what came in had taken out: `a`; "
             "it lost 1 line of what came in: `one`")
    for own_commit in (False, True):
        if own_commit:
            git(two.folder, "add", "shared")
            git(two.folder, "commit", "-qm", "settle it")
        two.verify()
        found = two.report()
        assert found.pop("lost:shared/version.txt").endswith("wanted: has both versions of a line that each side changed: lines 2 and 1: `version = 3`")
        assert found == {"lost:shared/names.txt": names}, found
    write_files(two.folder, {"shared/names.txt": "b\nc\none\ntwo\n", "shared/version.txt": "version = 3\n"})
    two.verify()
    assert two.report() == {"lost:shared/version.txt": "shared/version.txt is not what both sides of a merge wanted: it lost 1 line of what came in: `version = 2`"}, (
        "only one of them can stay, and somebody has to say so")


def test_a_clash_that_is_settled_wrongly_does_not_come_in(runtime, desks):
    """The one that came second drops the other's line, and somebody takes that as meant. The other's check runs again, although its work has been in
    that folder for a while."""
    one, two = desks(TOGETHER)
    for worker in (one, two):
        worker.build()
        write_files(worker.folder, {"shared.txt": f"{worker.section.rpartition('-')[2]}\n"})
        worker.verify()
        assert worker.report("--file", "shared.txt") == {}
    assert "it clashes with what came in" in merge(runtime, one.repo, code=1)["not_in"][TWO]
    parallel(runtime, one.repo, "resume", "--section", "two")
    write_files(two.folder, {"shared.txt": "two\n"})
    two.verify()
    assert list(two.report()) == ["lost:shared.txt"]
    settle(runtime, two, "lost:shared.txt")
    report = merge(runtime, one.repo, code=1)
    assert "what one wrote in shared.txt" in report["not_in"][TWO] and set(records(one.repo)) == {ONE}
    assert runtime.parallel_ledger.find(one.repo / PLAN, one.repo).workers[TWO].trouble["kind"] == "breaks", "it broke that itself, so its tries count"
    write_files(two.folder, {"shared.txt": "one\ntwo\n"})
    parallel(runtime, one.repo, "resume", "--section", "two")
    two.verify()
    assert two.report() == {} and merge(runtime, one.repo)["came_in"] == [TWO]


def test_what_does_not_go_into_the_workers_folder_is_not_said_to_be_there(runtime, desks, monkeypatch):
    """Else its worker would be held to a base that it never got, and blamed for what came in."""
    one, two = desks(TOGETHER)
    for worker in (one, two):
        worker.build()
    write_files(two.folder, {"shared.txt": "two\n"})
    two.verify()
    assert one.report() == two.report("--file", "shared.txt") == {}
    worktree, real = runtime.parallel_worktree, runtime.parallel_worktree.run
    base = lambda: runtime.parallel_ledger.find(one.repo / PLAN, one.repo).workers[TWO].base  # noqa: E731
    before = base()
    with monkeypatch.context() as patch:
        patch.setattr(worktree, "run", lambda folder, words, **more: (1, "error: the disk is full") if folder == two.folder and words[:2] == ["git", "merge"]
                      else real(folder, words, **more))
        report = merge(runtime, one.repo, code=1)
    assert report["came_in"] == [ONE] and "fails, which came in since" in report["not_in"][TWO], report["not_in"]
    assert f"does not go into {two.folder}: error: the disk is full" in report["not_in"][TWO] and base() == before
    decide, = parallel(runtime, one.repo, "status")["decide"]
    assert decide["section"] == TWO and "try again" in decide["ways"]
    report = merge(runtime, one.repo, code=1)
    assert report["not_in"][TWO].endswith("What came in since it started is in its folder now.") and base() == git(one.repo, "rev-parse", "HEAD")


# Counts the tests that it finds in the files it is given, as `cargo test` does, and fails when one of them asks for what is not there.
INLINE = """import pathlib, re, sys
tests = [found for path in sorted(pathlib.Path(sys.argv[1]).rglob("*")) if path.is_file() for found in re.findall(r"assert (\\w+)", path.read_text())]
there = "".join(path.read_text() for path in pathlib.Path().rglob("*") if path.is_file() and path.suffix in {".rs", ".py"} and path.name != "check.py")
missing = [name for name in tests if f"fn {name}" not in there]
print("failed:", *missing) if missing else print(len(tests), "passed")
sys.exit(bool(missing))
"""


@pytest.mark.parametrize(("first", "then", "why"), (
    pytest.param({"src/one.rs": "#[test]\nassert trim\n"}, {"src/one.rs": "fn trim\n#[test]\nassert trim\n"}, "Its tests stand in the files of its source", id="in the source"),
    pytest.param({"tests/test_one.py": "assert old\nassert make\n"}, {"tests/test_one.py": "assert old\n"}, "It changes tests alone", id="tests alone"),
))
def test_a_section_whose_check_cannot_fail_here_first(runtime, desks, first, then, why):
    """No state here has its tests without its source. The failing run that its agent recorded does, and the record says so."""
    one, _ = desks(INLINE, files={"src/old.rs": "fn old\n"}, one=tuple(then), check=lambda *owned: [sys.executable, "check.py", owned[0].partition("/")[0]])
    check = [sys.executable, "check.py", next(iter(then)).partition("/")[0]]
    for files in (first, then):
        write_files(one.folder, files)
        one.verify(check=check)
    assert one.report() == {}
    report = merge(runtime, one.repo, "--section", "one")
    record = records(one.repo)[ONE]
    assert report["came_in"] == [ONE] and record["red_waiver"]["kind"] == "config" and record["red_waiver"]["reason"].startswith(why), record
    assert "Its agent recorded the check failing: exit 1, " in record["red_waiver"]["reason"] and "waived:config" in record["notes"]


def test_a_helper_for_tests_is_what_its_section_builds(runtime, desks):
    """Its own test fails without it, although both lie in the folder of the tests."""
    one, _ = desks(one=("tests/helpers.py", "tests/test_helpers.py"))
    one.build()
    assert one.report() == {} and merge(runtime, one.repo, "--section", "one")["came_in"] == [ONE]
    assert "red_run" in records(one.repo)[ONE]


def test_a_check_that_passes_without_the_change_goes_back(runtime, desks):
    """It failed in the worktree for another reason. Data for the test does not count as the change either."""
    one, _ = desks(one=("src/one.py", "tests/data.json", "tests/test_one.py"), check=lambda *owned: there(*(name for name in owned if name != "src/one.py")))
    check = there("tests/data.json", "tests/test_one.py")
    one.make("tests/test_one.py")
    one.verify(check=check)
    one.make(*one.owns)
    one.verify(check=check)
    assert one.report() == {}
    report = merge(runtime, one.repo, "--section", "one", code=1)
    assert "passes even without its change, so it tests nothing of it" in report["not_in"][ONE] and not records(one.repo)


INSTALL = "import pathlib, shutil\npathlib.Path('made').mkdir(exist_ok=True)\nshutil.copy('uv.lock', 'made/packages')\n"
PACKAGES = """import pathlib, sys
missing = [name for name in sys.argv[1:] if not pathlib.Path(name).is_file()]
if "tests/test_two.py" in sys.argv and "src/one.py" not in sys.argv and pathlib.Path("src/one.py").is_file():
    missing.append("two does not go with one")
print("missing:", *missing) if missing else print(len(sys.argv) - 1, "passed")
sys.exit(bool(missing))
"""


def test_packages_go_back_with_their_merge(runtime, desks):
    """What the next merge is checked with are the packages of this checkout's own lock file."""
    one, two = desks(PACKAGES, ("--setup", f'"{Path(sys.executable).as_posix()}" install.py', "--share", "uv.lock"), {"install.py": INSTALL, "uv.lock": "version 1\n"})
    one.build()
    write_files(two.folder, {"uv.lock": "version 2\n"})
    two.build()
    assert one.report() == {} and two.report("--file", "uv.lock") == {}
    report = merge(runtime, one.repo, code=1)
    assert report["came_in"] == [ONE] and "two does not go with one" in report["not_in"][TWO]
    assert (one.repo / "uv.lock").read_text() == (one.repo / "made/packages").read_text() == "version 1\n"


def test_a_checkout_that_makes_no_commit_is_not_the_workers_to_repair(runtime, desks):
    """Git signs each commit with a program that is not there, which no agent can put right in its section."""
    one, _ = desks()
    one.build()
    assert one.report() == {}
    git(one.repo, "config", "commit.gpgsign", "true")
    git(one.repo, "config", "gpg.program", str(one.repo / "no-such-program"))
    report = merge(runtime, one.repo, "--section", "one", code=1)
    assert "Git makes no commit in" in report["not_in"][ONE] and "no-such-program" in report["not_in"][ONE]
    assert "try again" in report["decide"][0]["ways"] and "send it back" not in report["decide"][0]["ways"]
    git(one.repo, "config", "commit.gpgsign", "false")
    assert merge(runtime, one.repo, "--section", "one")["came_in"] == [ONE]


def test_a_reason_from_the_coordinator_goes_into_the_record(runtime, desks):
    one, _ = desks()
    one.make()
    one.verify()
    one.report("--red-waiver", "config", "Settings only, which no test can miss.")
    settle(runtime, one, "waived:config")
    assert merge(runtime, one.repo, "--section", "one")["came_in"] == [ONE]
    record = records(one.repo)[ONE]
    assert record["red_waiver"] == {"kind": "config", "reason": "Settings only, which no test can miss."} and json.dumps(record).count("Somebody looked at it") == 1
