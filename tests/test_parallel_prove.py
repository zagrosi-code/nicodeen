"""What shows, on the merged result, that a section works, and what is left in the checkout when it does not."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import json
from pathlib import Path
import shlex
import subprocess
import sys

import pytest

from attestation_support import PLAN, commit, forge as load, git
from parallel_support import Hosts, Part, in_process, parallel, plan_repo, records, there, write_files
from runtime_support import runtime_scope
from test_parallel_claims import Desk, owns, SECTIONS, settle
from test_parallel_merge import die_at, Killed, POINTS

ONE, TWO = SECTIONS["one"], SECTIONS["two"]


@pytest.fixture(scope="module")
def runtime():
    with runtime_scope():
        yield load()


@pytest.fixture
def desks(runtime, tmp_path, monkeypatch):
    """Two sections in the hands of somebody, in a project with a runner of its own."""
    def desks(runner: str = "", options: tuple[str, ...] = (), files: Mapping[str, str] = {}, one: tuple[str, ...] = owns("one"), check=there,
              prepare: Callable[[Path], None] = lambda repo: None) -> tuple[Desk, Desk]:
        Hosts(tmp_path / "bin", monkeypatch)
        in_process(runtime, monkeypatch)
        parts = {ONE: Part(one), TWO: Part(owns("two"))}
        repo = plan_repo(tmp_path, parts, files={"shared.txt": "", **({"check.py": runner} if runner else {}), **files}, ignore="__pycache__\nmade/\n", check=check)
        prepare(repo)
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
        if found := worker.report():
            settle(runtime, worker, *found)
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
    one, two = desks(TOGETHER, files={"shared.txt": "0\n"})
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


# What a merge finds in the checkout, and what it leaves there

def killed(runtime, monkeypatch, repo: Path, point: str) -> None:
    """End the command that brings section one in at this point."""
    module, name, after, when = POINTS[point]
    with monkeypatch.context() as patch:
        die_at(patch, getattr(runtime, module), name, after=after, when=when or (lambda *args, **more: True))
        with pytest.raises(Killed):
            merge(runtime, repo, "--section", "one")


def test_a_merge_that_nothing_proved_is_taken_back_before_the_next_one(runtime, desks, monkeypatch):
    """Else a section would be proved on top of code that nobody saw working."""
    one, two = desks()
    for worker in (one, two):
        worker.build()
        assert worker.report() == {}
    before = git(one.repo, "rev-parse", "HEAD")
    killed(runtime, monkeypatch, one.repo, "before the record")
    assert git(one.repo, "rev-parse", "HEAD~1") == before
    assert merge(runtime, one.repo, "--section", "two")["came_in"] == [TWO]
    assert git(one.repo, "rev-parse", "HEAD~1") == before and not (one.repo / one.owns[0]).exists() and set(records(one.repo)) == {TWO}
    assert merge(runtime, one.repo)["came_in"] == [ONE]


def test_a_repair_comes_in_after_a_merge_that_others_follow(runtime, desks, monkeypatch):
    """The merge stays where it is, as the user went on from there. The record holds all of the section, and shows it failing without any of it."""
    one, _ = desks(TOGETHER)
    one.build()
    assert one.report() == {}
    killed(runtime, monkeypatch, one.repo, "after the merge")
    write_files(one.repo, {"shared.txt": "mine\n"})
    commit(one.repo, "something of the user")
    report = merge(runtime, one.repo, "--section", "one", code=1)
    assert "what one wrote in shared.txt" in report["not_in"][ONE] and "where other commits follow it" in report["not_in"][ONE] and not records(one.repo)
    parallel(runtime, one.repo, "resume", "--section", "one")
    one.write(**{"shared.txt": "one\n", one.owns[0]: "value = 2\n"})
    one.verify()
    assert one.report("--file", "shared.txt") == {}
    assert merge(runtime, one.repo, "--section", "one")["came_in"] == [ONE]
    assert records(one.repo)[ONE]["files_changed"] == ["shared.txt", one.owns[0]] and records(one.repo)[ONE]["test_files"] == [one.owns[1]]
    assert (one.repo / one.owns[0]).read_text() == "value = 2\n" and (one.repo / "shared.txt").read_text() == "mine\none\n"


def test_a_command_that_is_interrupted_leaves_no_merge_that_nothing_proved(runtime, desks, monkeypatch):
    """Ctrl+C is an answer of its own. It says where the build stands, and that has to be so."""
    one, _ = desks()
    one.build()
    assert one.report() == {}
    before = git(one.repo, "rev-parse", "HEAD")

    def interrupted(*args) -> None:
        raise KeyboardInterrupt
    with monkeypatch.context() as patch:
        patch.setattr(runtime.parallel_merge._Merge, "prove", interrupted)
        report = parallel(runtime, one.repo, "run", "--host", "claude")
    assert (report["state"], report["came_in"]) == ("works", []) and git(one.repo, "rev-parse", "HEAD") == before
    assert merge(runtime, one.repo, "--section", "one")["came_in"] == [ONE]


def test_what_somebody_saves_while_a_check_runs_is_kept(runtime, desks, monkeypatch):
    """The check that has to fail runs with the old file in place. Whoever opens that then, and saves it, has to get their words back."""
    one, _ = desks("import pathlib, sys\nsys.exit('two' not in pathlib.Path('source.py').read_text() and 'missing: two')\n", one=("source.py", "tests/test_one.py"))
    one.make("tests/test_one.py")
    one.verify()
    one.make("source.py", text="two = 2\n")
    one.verify()
    assert one.report() == {}
    red = runtime.red_runs.current_red

    def saved(*args):
        if (one.repo / "source.py").read_text() == "value = 1\n" and (one.repo / one.owns[1]).exists():  # The section's test, without its source.
            (one.repo / "source.py").write_text("value = 1\nmine = 3\n")
        return red(*args)
    with monkeypatch.context() as patch:
        patch.setattr(runtime.red_runs, "current_red", saved)
        report = merge(runtime, one.repo, "--section", "one")
    assert report["came_in"] == [ONE] and (one.repo / "source.py").read_text() == "two = 2\n"
    note, = [note for note in report["notes"] if note.startswith("source.py changed in ")]
    assert subprocess.run(shlex.split(note.partition("is kept: ")[2]), capture_output=True, text=True, check=True).stdout == "value = 1\nmine = 3\n"


def test_a_file_that_git_ignores_here_is_not_written_over(runtime, desks):
    """Git would do that without a word, and remove it if the merge is taken back."""
    one, _ = desks(options=("--share", ".gitignore"))
    write_files(one.repo, {"made/settings.json": "mine"})
    one.write(**{".gitignore": "__pycache__\nmade/other/\n", "made/settings.json": "theirs"})
    one.build()
    assert set(one.report()) == {"outside:made/settings.json"}
    settle(runtime, one, "outside:made/settings.json")
    report = merge(runtime, one.repo, "--section", "one", code=1)
    assert "a merge would write over what is there without a word" in report["not_in"][ONE] and (one.repo / "made/settings.json").read_text() == "mine"
    assert "try again" in report["decide"][0]["ways"]
    (one.repo / "made/settings.json").unlink()
    assert merge(runtime, one.repo, "--section", "one")["came_in"] == [ONE] and (one.repo / "made/settings.json").read_text() == "theirs"


def test_a_submodule_comes_along(runtime, desks, tmp_path, monkeypatch):
    """A merge leaves the folder of one as it was. The checks here have to see what the section has, also a commit that nobody pushed."""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")

    def add(folder: Path, text: str, message: str) -> None:
        git(folder, "config", "user.name", "nicodeen tests")
        git(folder, "config", "user.email", "nicodeen@example.test")
        write_files(folder, {"a.txt": text})
        commit(folder, message)

    def prepare(repo: Path) -> None:
        git(tmp_path, "init", "-q", "library")
        add(tmp_path / "library", "1\n", "one")
        git(repo, "submodule", "add", "-q", str(tmp_path / "library"), "vendor/lib")
        commit(repo, "a library")
    one, two = desks(options=("--share", "vendor/lib"), prepare=prepare)
    here, there_ = one.repo / "vendor/lib/a.txt", one.folder / "vendor/lib"
    write_files(there_, {"a.txt": "2\n"})
    for worker in (one, two):
        worker.build()
    assert set(one.report()) == {"hidden:vendor/lib"} and two.report() == {}, "no commit has it"
    add(there_, "2\n", "two")
    one.verify()
    assert one.report() == {}
    with monkeypatch.context() as patch:
        patch.setattr(runtime.parallel_merge._Merge, "prove", lambda step: step.passes("--", sys.executable, "-c", "raise SystemExit(open('vendor/lib/a.txt').read())"))
        report = merge(runtime, one.repo, "--section", "one", code=1)
    assert report["not_in"][ONE].rstrip().endswith("2") and here.read_text() == "1\n", "its check saw what the section has"
    parallel(runtime, one.repo, "resume", "--section", "one")
    one.verify()
    assert one.report() == {}
    assert merge(runtime, one.repo)["came_in"] == [ONE, TWO] and here.read_text() == "2\n"
    assert not git(one.repo, "status", "--porcelain", "--untracked-files=no")


# Sections that write to one file

BASE = "a: 1\nb: 2\n"


@pytest.mark.parametrize(("ours", "theirs", "both"), (
    ("a: 1\nb: 2\none: 1\n", "a: 1\nb: 2\ntwo: 1\n", None),  # The number may be the next one of a row.
    ("a: 1\nb: 2\none: x\n", "a: 1\nb: 2\ntwo: x\n", "a: 1\nb: 2\none: x\ntwo: x\n"),
    ("a: 1\none: x\nb: 2\nlast\n", "a: 1\ntwo: x\nb: 2\nend\n", "a: 1\none: x\ntwo: x\nb: 2\nlast\nend\n"),
    ("a: 1\nb: 2\none: x\n", "a: 1\nb: 2\none: y\n", None),  # Two values of one name.
    ("a: 1\nb: 2\n\ndef one():\n    return x\n", "a: 1\nb: 2\n\ndef two():\n    return x\n",
     "a: 1\nb: 2\n\ndef one():\n    return x\n\ndef two():\n    return x\n"),
    ("a: 1\nb: 2\n\ndef one():\n    return x\n", "a: 1\nb: 2\n\ndef one():\n    return y\n", None),
    ("a: 1\nb: 2\nfunction one() {\n  go();\n}\n", "a: 1\nb: 2\nfunction two() {\n  go();\n}\n",
     "a: 1\nb: 2\nfunction one() {\n  go();\n}\nfunction two() {\n  go();\n}\n"),
    ("a: 1\nb: 3\n", "a: 1\nb: 4\n", None),  # Both changed a line that was there.
    ("a: 1\nb: 3\none: x\n", "a: 1\nb: 2\ntwo: x\n", None),
    ("a: 1\nb: 2\nimport x\none\n", "a: 1\nb: 2\nimport x\ntwo\n", None),
    ("a: 1\r\nb: 2\r\none: x\r\n", "a: 1\r\nb: 2\r\ntwo: x\r\n", "a: 1\r\nb: 2\r\none: x\r\ntwo: x\r\n"),
))
def test_lines_that_both_sides_added_stand_side_by_side(runtime, tmp_path, ours, theirs, both):
    base = BASE.replace("\n", "\r\n") if "\r" in ours else BASE
    env = runtime.parallel_worktree.environment()
    assert runtime.parallel_join._both(base.encode(), ours.encode(), theirs.encode(), env) == (both and both.encode())
    without = runtime.parallel_join._both(base.strip().encode(), ours.strip().encode(), theirs.strip().encode(), env)
    assert without is None or without.decode().split() == both.split(), "no line runs into the next one where a file ends without an end of line"


def test_sections_that_add_lines_at_one_place_both_come_in(runtime, desks):
    one, two = desks(files={"shared.txt": "first\n"})
    for worker in (one, two):
        worker.build()
        worker.write(**{"shared.txt": f"first\n{worker.section}\n"})
        worker.verify()
        assert worker.report() == {}
    assert "ahead" not in parallel(runtime, one.repo, "status", "--ahead")
    report = merge(runtime, one.repo)
    assert report["came_in"] == [ONE, TWO] and (one.repo / "shared.txt").read_text() == f"first\n{ONE}\n{TWO}\n"
    assert report["notes"] == [f"{TWO} and what came in since it started both added lines at one place in shared.txt, which now holds them one after the other."]
    assert git(one.repo, "log", "-1", "--format=%s") == "Merge branch 'nicodeen/feature/section-02-two'" and git(one.repo, "rev-list", "--count", "HEAD^2..HEAD^1")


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
