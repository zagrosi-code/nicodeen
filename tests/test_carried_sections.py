"""A unit goes on in the checkout that holds its plan. Sections recorded in another one let the next be built there, and
each is proven there before Finish."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

import pytest

from attestation_support import RULINGS, commit, forge, git, new_repository, run
from forge_test_helpers import declare_test_command
from test_compatibility_checks import block
from test_compact_plan import SECTION
from test_hooks import run_hook
from test_project_ledger import AUTH, checkout as other_checkout, ledger, plan_auth, project_repo

UNIT = f"project/{AUTH}"
SECOND, THIRD = "section-02-session", "section-03-logout"
SOURCES = {SECTION: "src/auth.py", SECOND: "src/session.py", THIRD: "src/logout.py"}
RECORDS = f"{UNIT}/implementation"


def check(*files: str) -> list[str]:
    """A check that passes once these files are there."""
    return [sys.executable, "-c", "import os, sys; sys.exit(not all(map(os.path.isfile, sys.argv[1:])))", *files]


def unit_repo(tmp_path: Path, *sections: str, **edits: str) -> Path:
    """A repository with an admitted plan of these sections, each after the one before and owning its own source. `edits`
    adds text to a section, by its number."""
    repo, project = project_repo(tmp_path)
    unit = plan_auth(repo, project, *sections[1:])
    for number, section in enumerate(sections, 1):
        path = unit / "sections" / f"{section}.md"
        source = SOURCES[section]
        text = path.read_text().replace("src/auth.py", source).replace("tests/test_auth.py", f"tests/test_{Path(source).stem}.py")
        path.write_text(text + edits.get(f"section_{number}", ""))
    declare_test_command(unit, *check(*(SOURCES[section] for section in sections)))
    commit(repo, "plan the unit")
    return repo


def own(repo: Path, section: str, *paths: str) -> None:
    """A section owns these files in place of its own one."""
    page = repo / UNIT / "sections" / f"{section}.md"
    page.write_text(page.read_text().replace(SOURCES[section], "\n".join(paths)))


def checkout(repo: Path, kind: str) -> Path:
    """Another checkout that commits as the first does: a clone takes none of its settings along."""
    here = other_checkout(repo, kind)
    for key in ("user.email", "user.name", "commit.gpgsign"):
        git(here, "config", key, git(repo, "config", key))
    return here


def call(runtime, root: Path, command: str, *args: str, ok: bool = True) -> dict:
    """A command about the unit of a checkout, without a target: the unit knows it."""
    where = {"status": ("--path", str(root / UNIT)), "implement-setup": ("--sections-dir", str(root / UNIT / "sections")),
             "implement-record-section": ("--sections-dir", str(root / UNIT / "sections"))}
    code, payload = run(runtime, command, *where.get(command, ("--planning-dir", str(root / UNIT))), *args)
    assert (code == 0) is ok, payload
    return payload


def set_up(runtime, root: Path, *args: str) -> dict:
    return call(runtime, root, "implement-setup", "--target-dir", str(root), "--flight", "off", *args)


def capture(runtime, root: Path, section: str | None, argv: list[str], *options: str, ok: bool = True) -> dict:
    return call(runtime, root, "implement-verify", *(("--section", section) if section else ()), *options, "--", *argv, ok=ok)


def record(runtime, root: Path, section: str, *args: str, ok: bool = True) -> dict:
    """Records a section with its last run."""
    receipt = root / RECORDS / "verification" / f"{section}.json"
    return call(runtime, root, "implement-record-section", "--section", section, "--review-status", "pass", "--flight", "off",
                "--verification-receipt", str(receipt), *args, ok=ok)


def submit(runtime, root: Path, section: str, *args: str, ok: bool = True) -> dict:
    return record(runtime, root, section, "--file", SOURCES[section], *args, ok=ok)


def confirm(runtime, root: Path, section: str) -> dict:
    """Records a section that someone read."""
    return call(runtime, root, "implement-record-section", "--section", section, "--review-status", "pass", "--flight", "off",
                "--verification-source", "inspection", "--verification-outcome", "passed", "--verification", "Read the page aloud",
                "--file", SOURCES[section], "--red-waiver", "manual", "Only a reader can tell")


def write(root: Path, section: str) -> None:
    source = root / SOURCES[section]
    source.parent.mkdir(exist_ok=True)
    source.write_text(f"# {section}\n")


def build(runtime, root: Path, section: str, target: Path | None = None) -> dict:
    """Its check failing, its source, its check passing, its record."""
    capture(runtime, root, section, check(SOURCES[section]), ok=False)
    write(target or root, section)
    capture(runtime, root, section, check(SOURCES[section]))
    return submit(runtime, root, section)


def finish(runtime, root: Path, *sections: str) -> None:
    capture(runtime, root, None, check(*(SOURCES[section] for section in sections)))
    call(runtime, root, "implement-progress", "--section", sections[-1], "--stage", "review", "--notes", RULINGS)


def started(runtime, tmp_path: Path, *built: str, sections: tuple[str, ...] = (SECTION, SECOND), **edits: str) -> Path:
    """A committed unit of these sections, set up in the first checkout, which built some of them."""
    repo = unit_repo(tmp_path, *sections, **edits)
    set_up(runtime, repo)
    for section in built:
        build(runtime, repo, section)
    commit(repo, "build")
    return repo


def targets(payload: dict) -> set[str]:
    """The target of every command a payload returns."""
    argvs = payload.get("commands", {}).values()
    return {argv[index + 1] for argv in argvs for index, word in enumerate(argv) if word == "--target-dir"}


def follow(runtime, argv: list[str], *, ok: bool = True) -> dict:
    """Runs a returned helper command."""
    code, payload = run(runtime, *argv[2:])
    assert (code == 0) is ok, payload
    return payload


def to_prove(runtime, root: Path, section: str) -> dict:
    """The entry of the carried section that comes next, once a setup settled the plan in this checkout."""
    entry = call(runtime, root, "next-section")
    if "activate" in entry["commands"]:
        assert f"implement-setup --section {section}" in entry["next_action"]
        entry = follow(runtime, entry["commands"]["activate"])
    assert entry["next_section"] == section
    return entry


def prove(runtime, root: Path, section: str) -> dict:
    """Records a carried section again with the commands its entry gives, in their order."""
    entry = to_prove(runtime, root, section)
    assert entry["commands"]["verify_before"][-len(check("one")):] == check(SOURCES[section])
    follow(runtime, entry["commands"]["verify_before"])
    entry = call(runtime, root, "next-section")
    assert "verify_before" not in entry["commands"] and entry["next_action"].endswith("capture its check passing, review it and record it")
    follow(runtime, entry["commands"]["verify_section"])
    return submit(runtime, root, section)


def unit_state(runtime, root: Path) -> str:
    return ledger(runtime, root / "project")[0]["ledger"]["units"][0]["state"]


@pytest.mark.parametrize("kind", ["clone", "worktree"])
def test_a_half_built_unit_goes_on_in_another_checkout(tmp_path, kind):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION)
    here = checkout(repo, kind)
    status = call(runtime, here, "status")
    assert (status["next_section"], status["carried_sections"]) == (SECOND, {SECTION: str(repo / UNIT)})
    assert status["remaining_sections"] == [SECTION, SECOND], "the first still has to be recorded here"
    assert f"implement {SECOND}" in status["next_action"]
    reminder, = status["warnings"]
    assert reminder.startswith(f"This plan was last set up in {repo / UNIT}; here it works on {here}. Install the project's dependencies")
    entry = call(runtime, here, "next-section")
    assert entry["next_section"] == SECOND and targets(entry) == {str(here)}

    built = build(runtime, here, SECOND)
    assert (here / SOURCES[SECOND]).is_file() and not (repo / SOURCES[SECOND]).exists()
    assert not (repo / RECORDS / "verification" / f"{SECOND}.json").exists()
    assert (built["next_section"], built["carried_sections"], built["remaining_sections"]) == (
        SECTION, {SECTION: str(repo / UNIT)}, [SECTION])
    assert targets(built["entry"]) == {str(here)}
    entry = to_prove(runtime, here, SECTION)
    assert reminder in entry["warnings"] and "warnings" not in call(runtime, here, "status")
    assert follow(runtime, entry["commands"]["verify_before"])["before"]["changed"] == [SOURCES[SECTION]]


@pytest.mark.parametrize("kind", ["clone", "worktree"])
def test_finish_waits_until_every_section_is_proven_here(tmp_path, kind):
    """What another checkout ran counts neither at postflight nor in a statement, nor in the project's ledger."""
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION)
    here = checkout(repo, kind)
    set_up(runtime, here)
    build(runtime, here, SECOND)
    finish(runtime, here, SECTION, SECOND)
    commit(here, "build the second")
    assert unit_state(runtime, here) == "finishing"
    refused = call(runtime, here, "postflight", "--phase", "implement", "--strict", ok=False)
    assert refused["carried_sections"] == {SECTION: str(repo / UNIT)}
    assert f"Another checkout recorded {SECTION}: record each here too" in json.dumps(refused)
    assert refused["remaining_sections"] == [SECTION] and not refused["sections_recorded_complete"]
    refused = call(runtime, here, "attest-build", ok=False)
    assert refused["error_code"] == "incomplete-sections" and refused["carried_sections"] == {SECTION: str(repo / UNIT)}

    prove(runtime, here, SECTION)
    status = call(runtime, here, "status")
    assert status["remaining_sections"] == [] and "carried_sections" not in status
    finish(runtime, here, SECTION, SECOND)
    commit(here, "prove the first")
    call(runtime, here, "attest-build")
    call(runtime, here, "postflight", "--phase", "implement", "--strict")
    assert unit_state(runtime, here) == "done"


@pytest.mark.parametrize("kind", ["clone", "worktree"])
def test_a_finishing_unit_is_proven_in_another_checkout(tmp_path, kind):
    """With nothing left to build, status and next-section lead to the first section to prove."""
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, SECOND)
    finish(runtime, repo, SECTION, SECOND)
    commit(repo, "finish")
    here = checkout(repo, kind)
    assert unit_state(runtime, here) == "done", "a unit finished in one checkout is done in every other"
    before = {path: path.read_bytes() for path in (repo / UNIT).rglob("*") if path.is_file()}
    status = call(runtime, here, "status")
    assert status["next_section"] == SECTION and list(status["carried_sections"]) == [SECTION, SECOND]
    assert "commands" not in status or targets(status) == {str(here)}
    for section in (SECTION, SECOND):
        prove(runtime, here, section)
    entry = call(runtime, here, "next-section")
    assert entry["next_section"] is None and targets(entry) == {str(here)}
    finish(runtime, here, SECTION, SECOND)
    call(runtime, here, "postflight", "--phase", "implement", "--strict")
    assert before == {path: path.read_bytes() for path in before}, "nothing ran or was saved in the first checkout"


def test_a_suite_run_here_finishes_nothing_recorded_there(tmp_path):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, SECOND)
    here = checkout(repo, "clone")
    finish(runtime, here, SECTION, SECOND)
    assert unit_state(runtime, here) == "finishing"


def test_a_copied_run_proves_nothing_here(tmp_path):
    """Neither the receipt of the first checkout nor its failing run stands in for one made here."""
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, SECOND)
    here = checkout(repo, "clone")
    assert "inputs changed" in submit(runtime, here, SECTION, ok=False)["error"]
    capture(runtime, here, SECTION, check(SOURCES[SECTION]))
    assert submit(runtime, here, SECTION, ok=False)["error_code"] == "missing-red-run"
    assert call(runtime, here, "status")["remaining_sections"] == [SECTION, SECOND]


def test_a_section_whose_contract_or_code_did_not_come_along_is_built_here(tmp_path):
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    add(repo, "once")
    commit(repo, "a file of that name")
    git(repo, "rm", "-q", SOURCES[SECTION])
    commit(repo, "gone before the plan started")
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo, SECTION)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION, "--file", "src")
    git(repo, "add", "project")
    git(repo, "commit", "-q", "-m", "the plan alone")
    here = checkout(repo, "clone")
    source = here / SOURCES[SECTION]
    text = (repo / SOURCES[SECTION]).read_text()
    add(here, "other = 1", to="src/other.py")
    commit(here, "another file in that folder")
    status = call(runtime, here, "status")
    assert status["next_section"] == SECTION and "carried_sections" not in status
    assert SECOND in status["blocked_sections"]
    assert f"was recorded in {repo / UNIT}, but its change is not here" in status["next_action"]
    source.write_text(text + "# changed since, as a merge may\n")
    assert list(call(runtime, here, "status")["carried_sections"]) == [SECTION], "as in the checkout that recorded it"
    contract = here / UNIT / "sections" / f"{SECTION}.md"
    contract.write_text(contract.read_text() + "\nREQ-001 also trims tabs.\n")
    status = call(runtime, here, "status")
    assert status["next_section"] == SECTION and "carried_sections" not in status


def test_a_plan_committed_without_its_code_says_so(tmp_path):
    """Its files are here, but as they were before the plan started."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    write(repo, SECTION)
    (repo / "notes.txt").write_text("owned, but not changed\n")
    commit(repo, "older source")
    set_up(runtime, repo)
    argv = [sys.executable, "-c", f"import sys; sys.exit('new' not in open('{SOURCES[SECTION]}').read())"]
    capture(runtime, repo, SECTION, argv, ok=False)
    (repo / SOURCES[SECTION]).write_text("new = 1\n")
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION, "--file", "notes.txt")
    git(repo, "add", "project")
    git(repo, "commit", "-q", "-m", "the plan alone")
    here = checkout(repo, "clone")
    status = call(runtime, here, "status")
    assert status["next_section"] == SECTION and "carried_sections" not in status
    assert "but its change is not here" in status["next_action"]
    build(runtime, repo, SECOND)
    git(repo, "add", "project", SOURCES[SECOND])
    git(repo, "commit", "-q", "-m", "the second with its code")
    git(here, "pull", "-q", str(repo), "HEAD")
    status = call(runtime, here, "status")
    assert status["next_section"] == SECTION and "carried_sections" not in status, "the second changed nothing of the first"
    commit(repo, "the code")
    git(here, "pull", "-q", str(repo), "HEAD")
    assert list(call(runtime, here, "status")["carried_sections"]) == [SECTION, SECOND]


@pytest.mark.parametrize("option, name", [("--file", "src"), ("--test-file", "tests")])
def test_a_folder_that_did_not_come_along_is_missed(tmp_path, option, name):
    """The section recorded it as a whole, and only the plan was committed."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    own(repo, SECTION, name)
    commit(repo, "the first owns a folder")
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, says("one", folder=name), ok=False)
    add(repo, "one", to=f"{name}/test_one.py")
    capture(runtime, repo, SECTION, says("one", folder=name))
    record(runtime, repo, SECTION, option, name)
    git(repo, "add", "project")
    git(repo, "commit", "-q", "-m", "the plan alone")
    status = call(runtime, checkout(repo, "clone"), "status")
    assert "carried_sections" not in status and status["next_section"] == SECTION
    commit(repo, "its code")
    assert list(call(runtime, checkout(repo, "worktree"), "status")["carried_sections"]) == [SECTION]


def test_a_removal_that_did_not_come_along_is_missed(tmp_path):
    """The section only removed a file, and only the plan was committed. One that a later section wrote anew does not matter."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    own(repo, SECOND, SOURCES[SECTION], SOURCES[SECOND])
    add(repo, "older")
    commit(repo, "a file to remove")
    set_up(runtime, repo)
    gone = [sys.executable, "-c", f"import os, sys; sys.exit(os.path.exists({SOURCES[SECTION]!r}))"]
    capture(runtime, repo, SECTION, gone, ok=False)
    (repo / SOURCES[SECTION]).unlink()
    capture(runtime, repo, SECTION, gone)
    submit(runtime, repo, SECTION)
    git(repo, "add", "project")
    git(repo, "commit", "-q", "-m", "the plan alone")
    status = call(runtime, checkout(repo, "clone"), "status")
    assert "carried_sections" not in status and status["next_section"] == SECTION
    commit(repo, "the removal")
    here = checkout(repo, "worktree")
    assert list(call(runtime, here, "status")["carried_sections"]) == [SECTION]
    set_up(runtime, here)
    built(runtime, here, SECOND, "anew", "--file", SOURCES[SECOND])
    commit(here, "the second")
    git(here, "clone", "-q", "-c", "core.autocrlf=false", "-c", "core.longpaths=true", ".", str(tmp_path / "third"))
    assert sorted(call(runtime, tmp_path / "third", "status")["carried_sections"]) == [SECTION, SECOND]


@pytest.mark.parametrize("first, second", [("changes", "changes"), ("changes", "removes"), ("removes", "writes anew")])
@pytest.mark.parametrize("came", ["nothing", "the first", "both"])
def test_what_one_section_changed_does_not_vouch_for_another(tmp_path, first, second, came):
    """Two sections changed one file. All of their records came along, but not all of their code."""
    runtime = forge()
    repo = shared_repo(tmp_path)
    source = repo / SOURCES[SECTION]
    add(repo, "start")
    commit(repo, "a file to change")
    set_up(runtime, repo)
    states = []
    for section, does in ((SECTION, first), (SECOND, second)):
        argv = [sys.executable, "-c", f"import os, sys; sys.exit(os.path.exists({SOURCES[SECTION]!r}))"] if does == "removes" else says(section)
        source.parent.mkdir(exist_ok=True)
        capture(runtime, repo, section, argv, ok=False)
        source.unlink() if does == "removes" else add(repo, section)
        capture(runtime, repo, section, argv)
        submit(runtime, repo, section, "--file", SOURCES[SECTION])
        states.append(source.read_text() if source.exists() else None)
    git(repo, "add", "project")
    git(repo, "commit", "-q", "-m", "the plan alone")
    here = checkout(repo, "clone")
    target = here / SOURCES[SECTION]
    for state in states[:["nothing", "the first", "both"].index(came)]:
        target.parent.mkdir(exist_ok=True)
        target.unlink() if state is None else target.write_text(state)
        commit(here, "its code")
    status = call(runtime, here, "status")
    assert list(status.get("carried_sections", {})) == {"nothing": [], "the first": [SECTION], "both": [SECTION, SECOND]}[came]


@pytest.mark.parametrize("start", ["known", "gone"])
def test_tests_that_came_alone_are_no_sign_of_the_source(tmp_path, start):
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    set_up(runtime, repo)
    if start == "gone":
        forget_start(repo)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo, SECTION)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests/test_auth.py").write_text("def test_sign_in(): pass\n")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION, "--test-file", "tests/test_auth.py")
    git(repo, "add", "project", "tests")
    git(repo, "commit", "-q", "-m", "the plan and the tests")
    status = call(runtime, checkout(repo, "clone"), "status")
    assert status["next_section"] == SECTION and "carried_sections" not in status


def test_a_section_that_changed_nothing_is_carried_too(tmp_path):
    """As one that only confirms what is there."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    write(repo, SECTION)
    commit(repo, "older source")
    set_up(runtime, repo)
    confirm(runtime, repo, SECTION)
    commit(repo, "confirm")
    assert list(call(runtime, checkout(repo, "clone"), "status")["carried_sections"]) == [SECTION]


def test_records_of_several_checkouts_each_count_where_they_were_made(tmp_path):
    """The first checkout takes back what another one built on its work."""
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, sections=(SECTION, SECOND, THIRD))
    here = checkout(repo, "worktree")
    set_up(runtime, here)
    build(runtime, here, SECOND)
    commit(here, "build the second")
    git(repo, "merge", "-q", "--no-edit", git(here, "rev-parse", "HEAD"))
    status = call(runtime, repo, "status")
    assert (status["next_section"], status["carried_sections"]) == (THIRD, {SECOND: str(here / UNIT)})
    first = json.loads((repo / RECORDS / "zagrosi_implement_state.json").read_text())["completed_sections"][SECTION]
    assert runtime.mutable_inputs.recorded_move(repo / UNIT, first) is None, "it is back where it was made"
    third = checkout(repo, "clone")
    status = call(runtime, third, "status")
    assert (status["next_section"], status["carried_sections"]) == (THIRD, {SECTION: str(repo / UNIT), SECOND: str(here / UNIT)})
    git(repo, "worktree", "remove", "--force", str(here))
    assert list(call(runtime, repo, "status")["carried_sections"]) == [SECOND], "its folder may be gone"
    rows = ledger(runtime, third / "project")[1]["REQ-001"]["sections"]
    assert [(row["section"], row["state"]) for row in rows] == [
        (SECTION, "verified"), (SECOND, "verified"), (THIRD, "in-progress")]


def declared_pair() -> str:
    return block({"version": 1, "mode": "required", "source_paths": ["source.py"], "check_paths": ["callers.py"],
                  "check_provenance": {"source": "existing", "author": "Its callers"}})


PRESERVED = [sys.executable, "-B", "-c", "import callers"]


def pair_repo(runtime, tmp_path: Path, *, recorded: bool, mode: int = 0o644) -> Path:
    """A unit whose first section keeps a required pair, up to its baseline or to its record."""
    repo = unit_repo(tmp_path, SECTION, SECOND, section_1="\n" + declared_pair())
    (repo / "callers.py").write_text("import source\nassert source.value\n")
    commit(repo, "callers")
    (repo / "source.py").chmod(mode)
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, PRESERVED, "--stage", "baseline")
    if recorded:
        capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
        write(repo, SECTION)
        (repo / "source.py").write_text("value = 2\n")
        capture(runtime, repo, SECTION, PRESERVED, "--stage", "candidate")
        capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
        submit(runtime, repo, SECTION, "--file", "source.py")
    commit(repo, "build")
    return repo


@pytest.mark.parametrize("kind", ["clone", "worktree"])
def test_a_required_pair_begun_elsewhere_is_captured_again_here(tmp_path, kind):
    """Its original source is the one hashed there; its baseline and candidate have to be captured here."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=False)
    here = checkout(repo, kind)
    entry = call(runtime, here, "next-section")
    assert entry["compatibility"]["stage"] == "activate" and targets(entry) == {str(here)}
    call(runtime, here, "implement-verify", "--section", SECTION, "--stage", "candidate", "--", *PRESERVED, ok=False)
    entry = set_up(runtime, here, "--section", SECTION)
    assert entry["compatibility"]["stage"] == "baseline"
    path = Path(f"{RECORDS}/verification/{SECTION}-compatibility.json")
    first, pair = (json.loads((root / path).read_text()) for root in (repo, here))
    assert pair["origin"] == first["origin"] and "baseline" not in pair
    assert (pair["planning_dir"], pair["target_dir"]) == (str(here / UNIT), str(here))
    capture(runtime, here, SECTION, PRESERVED, "--stage", "baseline")
    capture(runtime, here, SECTION, check(SOURCES[SECTION]), ok=False)
    write(here, SECTION)
    assert "error" in submit(runtime, here, SECTION, ok=False), "no candidate yet"
    capture(runtime, here, SECTION, PRESERVED, "--stage", "candidate")
    capture(runtime, here, SECTION, check(SOURCES[SECTION]))
    assert submit(runtime, here, SECTION)["next_section"] == SECOND


@pytest.mark.parametrize("kind", ["clone", "worktree"])
def test_a_carried_section_with_a_required_pair_is_proven_here(tmp_path, kind):
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=True)
    here = checkout(repo, kind)
    assert call(runtime, here, "status")["next_section"] == SECOND
    build(runtime, here, SECOND)
    commit(here, "build the second")
    assert call(runtime, here, "next-section")["compatibility"]["stage"] == "activate"
    entry = to_prove(runtime, here, SECTION)
    assert list(entry["carried_sections"]) == [SECTION] and SECOND not in entry["remaining_sections"]
    assert "restore" not in entry["next_action"]
    whole = entry["commands"]
    for command in ("verify_baseline", "verify_before", "verify_candidate", "verify_section"):
        entry = call(runtime, here, "next-section")
        assert next(name for name in runtime.agent_view._NEXT_COMMANDS if name in entry["commands"]) == command
        assert entry["commands"][command] == whole[command]
        follow(runtime, whole[command])
    pair = json.loads((here / RECORDS / f"verification/{SECTION}-compatibility.json").read_text())
    assert pair["baseline"]["before"]["changed"] == ["source.py", SOURCES[SECTION], SOURCES[SECOND]]
    submit(runtime, here, SECTION, "--file", "source.py")
    finish(runtime, here, SECTION, SECOND)
    commit(here, "prove the first")
    call(runtime, here, "attest-build")
    call(runtime, here, "postflight", "--phase", "implement", "--strict")


@pytest.mark.parametrize("kind", ["clone", "worktree"])
def test_an_allowance_goes_on_with_what_it_spent(tmp_path, kind):
    runtime = forge()
    repo = started(runtime, tmp_path)
    capture(runtime, repo, SECTION, check("source.py"), "--allowance-seconds", "600")
    commit(repo, "spend")
    path = Path(f"{RECORDS}/verification/allowance.json")
    spent = json.loads((repo / path).read_text())
    here = checkout(repo, kind)
    other = ("--target-dir", str(new_repository(tmp_path / "other")))
    assert "allowance" in capture(runtime, here, SECTION, check("source.py"), *other, ok=False)["error"], "for another target"
    result = capture(runtime, here, SECTION, check("source.py"))
    assert result["allowance"]["limit_seconds"] == 600
    saved = json.loads((here / path).read_text())
    assert (saved["planning_dir"], saved["target_dir"]) == (str(here / UNIT), str(here))
    assert saved["measured_seconds"] > spent["measured_seconds"] > 0
    assert json.loads((repo / path).read_text()) == spent
    (here / path).write_text(json.dumps({**spent, "version": 2}))
    refused = capture(runtime, here, SECTION, check("source.py"), ok=False)
    assert "Malformed or mismatched" in refused["error"], "the place alone goes on"
    (here / path).write_text(json.dumps(saved))
    refused = call(runtime, here, "implement-verify", "--section", SECTION, "--allowance-seconds", "1", "--",
                   *check("source.py"), ok=False)
    assert "cannot decrease" in refused["error"]


def test_a_place_nothing_sure_tells_is_never_run_in(tmp_path):
    """A copy outside Git: only a setup says where its target is."""
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION)
    here = tmp_path / "copy"
    shutil.copytree(repo, here, ignore=shutil.ignore_patterns(".git"))
    status = call(runtime, here, "status")
    assert "implement-setup" in status["next_action"] and here.as_posix() in status["next_action"], status["next_action"]
    assert str(repo) not in targets(status)
    before = sorted((repo / RECORDS).rglob("*"))
    for command in ("next-section", "implement-verify"):
        argv = ("--section", SECOND, "--", *check(SOURCES[SECOND])) if command == "implement-verify" else ()
        assert "implement-setup" in json.dumps(call(runtime, here, command, *argv, ok=False)), command
    assert sorted((repo / RECORDS).rglob("*")) == before
    path = here / RECORDS / "zagrosi_implement_state.json"
    saved = json.loads(path.read_text())
    older = json.loads(path.read_text())
    del older["completed_sections"][SECTION]["input_snapshot"]  # As in the earliest records.
    path.write_text(json.dumps(older))
    assert unit_state(runtime, here) == "building", "reading runs nothing"
    path.write_text(json.dumps(saved))
    set_up(runtime, here)
    status = call(runtime, here, "status")
    assert (status["next_section"], list(status["carried_sections"])) == (SECOND, [SECTION])


def test_a_plan_moved_within_its_checkout_keeps_its_target(tmp_path):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION)
    set_up(runtime, repo)
    assert "earlier_targets" not in json.loads((repo / RECORDS / "zagrosi_implement_config.json").read_text())
    moved = (repo / "project").rename(repo / "plans")
    code, status = run(runtime, "status", "--path", str(moved / AUTH))
    assert code == 0 and not {"carried_sections", "warnings"} & status.keys() and status["remaining_sections"] == [SECOND]
    code, entry = run(runtime, "next-section", "--planning-dir", str(moved / AUTH))
    assert code == 0 and targets(entry) == {str(repo)}


@pytest.mark.skipif(sys.platform != "darwin", reason="needs a file system that ignores letter case")
def test_another_letter_case_is_no_other_checkout(tmp_path):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION)
    code, status = run(runtime, "status", "--path", str(repo).upper() + f"/{UNIT}")
    assert code == 0 and "carried_sections" not in status and status["remaining_sections"] == [SECOND]
    typed = Path(str(checkout(repo, "clone")).upper())
    capture(runtime, typed, SECTION, check(SOURCES[SECTION]), "--before")


def test_a_section_blocked_here_waits_for_the_user(tmp_path):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, SECOND)
    here = checkout(repo, "clone")
    (here / SOURCES[SECTION]).unlink()
    capture(runtime, here, SECTION, check(SOURCES[SECTION]), ok=False)
    call(runtime, here, "implement-progress", "--section", SECTION, "--stage", "blocked", "--reason",
         "Its check needs a service only the first machine runs", "--receipt",
         str(here / RECORDS / "verification" / f"{SECTION}.json"))
    status = call(runtime, here, "status")
    assert list(status["unproven_sections"]) == [SECTION] and "carried_sections" not in status
    assert SECOND in status["blocked_sections"] and status["next_action"].startswith(f"stop: {SECTION} is unproven")


def test_a_section_blocked_elsewhere_waits_for_the_user_here(tmp_path):
    """Setup leaves its pair as it is and returns the stop, as it does where the section was blocked."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=False)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    call(runtime, repo, "implement-progress", "--section", SECTION, "--stage", "blocked", "--reason",
         "Its check needs a service only the first machine runs", "--receipt", str(repo / RECORDS / "verification" / f"{SECTION}.json"))
    commit(repo, "blocked")
    here = checkout(repo, "clone")
    assert set_up(runtime, here)["next_action"].startswith(f"stop: {SECTION} is unproven")
    assert not git(here, "status", "--porcelain", "--", f"{RECORDS}/verification")


def test_waived_sections_are_proven_as_they_were(tmp_path):
    """Nothing fails first for docs or evidence by hand, and the check of a refactor passes before it too."""
    runtime = forge()
    repo = started(runtime, tmp_path)
    write(repo, SECTION)
    confirm(runtime, repo, SECTION)
    capture(runtime, repo, SECOND, check("source.py"))
    write(repo, SECOND)
    capture(runtime, repo, SECOND, check("source.py"))
    submit(runtime, repo, SECOND, "--red-waiver", "refactor", "Only moves code")
    commit(repo, "build")
    here = checkout(repo, "clone")
    entry = to_prove(runtime, here, SECTION)
    assert "verify_before" not in entry["commands"]
    assert "--red-waiver manual 'Only a reader can tell'" in entry["next_action"]
    confirm(runtime, here, SECTION)
    capture(runtime, here, SECOND, check("source.py"))
    entry = call(runtime, here, "next-section")
    assert entry["next_section"] == SECOND and "with --before" in entry["next_action"], "it ran on the finished source"
    refused = capture(runtime, here, SECOND, check(SOURCES[SECOND]), "--before", ok=False)
    assert f"does not pass without {SECOND}'s change" in refused["error"]
    (here / SOURCES[SECOND]).write_text("# polished here\n")
    result = follow(runtime, entry["commands"]["verify_before"])
    assert (result["outcome"], result["before"]["commit"]) == ("passed", git(repo, "rev-parse", "HEAD^")), "not the last edit alone"
    capture(runtime, here, SECOND, check("source.py"))
    submit(runtime, here, SECOND, "--red-waiver", "refactor", "Only moves code")
    assert call(runtime, here, "status")["remaining_sections"] == []


def test_a_check_leads_into_this_checkout(tmp_path):
    """A program of the first checkout, such as in its `.venv`, never proves a section here."""
    runtime = forge()
    repo = started(runtime, tmp_path)
    argv = [*check(SOURCES[SECTION]), str(repo / SOURCES[SECTION])]
    capture(runtime, repo, SECTION, argv, ok=False)
    write(repo, SECTION)
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION)
    build(runtime, repo, SECOND)
    commit(repo, "build")
    here = checkout(repo, "clone")
    shown = call(runtime, here, "next-section")["commands"]["verify_section"]
    assert shown[shown.index("--") + 1:] == [*check(SOURCES[SECTION]), str(here / SOURCES[SECTION])]


def test_parallel_work_starts_after_carried_sections(tmp_path):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION)
    here = checkout(repo, "clone")
    plan = call(runtime, here, "parallel-plan")
    assert plan["layers"] == [[SECOND]] and list(plan["carried_sections"]) == [SECTION]


def test_the_stop_gate_holds_only_work_done_here(tmp_path, capsys, monkeypatch):
    """A section another checkout recorded may wait for a later session; one whose proof began may not."""
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, SECOND)
    finish(runtime, repo, SECTION, SECOND)
    commit(repo, "finish")
    here = checkout(repo, "clone")

    def stop() -> dict | None:
        return run_hook(runtime, capsys, monkeypatch, "stop", {"hook_event_name": "Stop"}, here / UNIT)[1]

    assert stop() is None
    capture(runtime, here, SECOND, check(SOURCES[SECOND]), "--before")
    answer = stop()
    assert answer is not None and f"unrecorded sections: {SECOND}" in answer["reason"], answer


def test_a_unit_in_a_package_goes_on_in_that_package(tmp_path):
    """The target is not the root of the repository, and the plan lies beside it."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    (repo / "apps/web").mkdir(parents=True)
    (repo / "apps/web/package.json").write_text("{}\n")
    commit(repo, "package")
    call(runtime, repo, "implement-setup", "--target-dir", str(repo / "apps/web"), "--flight", "off")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo / "apps/web", SECTION)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION)
    commit(repo, "build")
    here = checkout(repo, "worktree")
    entry = call(runtime, here, "next-section")
    assert entry["next_section"] == SECOND and targets(entry) == {str(here / "apps/web")}
    assert entry["carried_sections"] == {SECTION: str(repo / UNIT)}


def test_a_target_outside_the_checkout_of_its_plan_stays(tmp_path):
    """Plans in a repository of their own: their clone works on the same code, so its records count there."""
    runtime = forge()
    repo, app = unit_repo(tmp_path, SECTION, SECOND), new_repository(tmp_path / "app")
    call(runtime, repo, "implement-setup", "--target-dir", str(app), "--flight", "off")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(app, SECTION)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION)
    commit(repo, "build")
    here = checkout(repo, "clone")
    entry = call(runtime, here, "next-section")
    assert entry["next_section"] == SECOND and targets(entry) == {str(app)}
    assert "carried_sections" not in entry and "warnings" not in entry


def test_a_setup_in_a_clone_leaves_the_records_made_here_alone(tmp_path):
    """Both work on the same code, so the setup that came back from there tells nothing of where these were made."""
    runtime = forge()
    repo, app = unit_repo(tmp_path, SECTION, SECOND, section_1="\n" + declared_pair()), new_repository(tmp_path / "app")
    (app / "callers.py").write_text("import source\nassert source.value\n")
    commit(app, "callers")
    call(runtime, repo, "implement-setup", "--target-dir", str(app), "--flight", "off")
    capture(runtime, repo, SECTION, PRESERVED, "--stage", "baseline")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(app, SECTION)
    capture(runtime, repo, SECTION, PRESERVED, "--stage", "candidate")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION)
    commit(repo, "build")
    here = checkout(repo, "clone")
    call(runtime, here, "implement-setup", "--target-dir", str(app), "--flight", "off")
    commit(here, "set up")
    git(repo, "pull", "-q", str(here), "HEAD")
    assert ledger(runtime, repo / "project")[1]["REQ-001"]["sections"][0]["state"] == "verified"
    assert runtime.compatibility.status(repo / UNIT, app, SECTION)["stage"] == "complete"
    status = call(runtime, repo, "status")
    assert status["remaining_sections"] == [SECOND] and "carried_sections" not in status


def test_a_shared_document_and_amendments_come_along_with_a_pair(tmp_path):
    """A contract names a document outside the plan by its full path, which differs here."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND, section_1="\nKeep [the limits](../../../limits.md).\n\n" + declared_pair())
    (repo / "limits.md").write_text("# Limits\n\nAuth stays short.\n")
    (repo / "callers.py").write_text("import source\nassert source.value\n")
    plan = repo / UNIT / "codex-plan.md"
    plan.write_text(plan.read_text().replace('"source": "spec.md"', '"source": "spec.md", "shared_documents": ["limits.md"]'))
    commit(repo, "share a document")
    set_up(runtime, repo)
    limits = repo / "limits.md"
    limits.write_text(limits.read_text().replace("short", "brief"))
    call(runtime, repo, "implement-progress", "--section", SECTION, "--stage", "amended", "--reason", "Review: brief, not short")
    commit(repo, "amend")
    here = checkout(repo, "clone")
    limits = here / "limits.md"
    limits.write_text(limits.read_text().replace("brief", "terse"))
    assert "amended" in json.dumps(call(runtime, here, "implement-setup", "--section", SECTION, "--flight", "off", ok=False))
    call(runtime, here, "implement-progress", "--section", SECTION, "--stage", "amended", "--reason", "Review: terse, not brief")
    entry = set_up(runtime, here, "--section", SECTION)
    assert entry["compatibility"]["stage"] == "baseline", entry["compatibility"]
    review = runtime.actions.whole_change_review(here / UNIT)
    assert [item["finding"] for item in review["amendments"]] == ["Review: brief, not short", "Review: terse, not brief"]
    capture(runtime, here, SECTION, PRESERVED, "--stage", "baseline")
    limits.write_text(limits.read_text().replace("terse", "curt"))
    call(runtime, here, "implement-progress", "--section", SECTION, "--stage", "amended", "--reason", "Review: curt, not terse")
    assert call(runtime, here, "next-section")["compatibility"]["stage"] == "candidate"


def test_the_ledger_leads_on_with_a_unit_set_up_here(tmp_path):
    """Its records from the first checkout stay readable once a setup names this one."""
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION)
    here = checkout(repo, "worktree")
    for _ in range(2):
        payload, rows = ledger(runtime, here / "project")
        assert payload["next_action"] == f"continue unit {AUTH} (building) as its status directs"
        assert [entry["state"] for entry in rows["REQ-001"]["sections"]] == ["verified", "in-progress"]
        set_up(runtime, here)
    (here / SOURCES[SECTION]).write_text("changed = True\n")
    assert ledger(runtime, here / "project")[1]["REQ-001"]["sections"][0]["stale_files"] == [SOURCES[SECTION]]


def test_a_begun_section_starts_over_with_runs_made_here(tmp_path):
    """Its failing run came along, but proves nothing here; whatever it changed already has to be set aside first."""
    runtime = forge()
    repo = started(runtime, tmp_path)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    call(runtime, repo, "implement-progress", "--section", SECTION, "--stage", "red", "--command", "check", "--result", "1 failed")
    commit(repo, "a failing check")
    here = checkout(repo, "worktree")
    action = call(runtime, here, "status")["next_action"]
    assert action.startswith(f"implement {SECTION}: capture its check failing first") and "do not count here" in action
    assert call(runtime, repo, "status")["next_action"] == f"implement {SECTION} until the recorded regression passes"
    refused = capture(runtime, here, SECTION, check("source.py"), "--before", ok=False)
    assert "changed nothing yet" in refused["error"]
    refused = capture(runtime, here, SECTION, check("source.py"), "--before", "HEAD", ok=False)
    assert "holds other source than here" in refused["error"]
    write(here, SECTION)
    assert capture(runtime, here, SECTION, check("source.py"), "--before")["outcome"] == "passed", "as for a refactor"
    capture(runtime, here, SECTION, check(SOURCES[SECTION]), "--before")
    assert call(runtime, here, "status")["next_action"] == f"implement {SECTION} until its captured red check passes"
    capture(runtime, here, SECTION, check(SOURCES[SECTION]))
    submit(runtime, here, SECTION)


def test_a_pair_whose_source_changed_already_takes_its_baseline_from_history(tmp_path):
    """The origin it recorded tells which commit holds that source, here two changes back."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=False)
    for value in (2, 3):
        (repo / "source.py").write_text(f"value = {value}\n")
        commit(repo, "change the source")
    here = checkout(repo, "clone")
    entry = set_up(runtime, here, "--section", SECTION)
    assert entry["compatibility"]["stage"] == "blocked" and "--stage baseline --before" in entry["next_action"]
    assert "--before" in entry["commands"]["verify_baseline"] and "with --before" in entry["compatibility"]["error"]
    assert "add --before" in capture(runtime, here, SECTION, PRESERVED, "--stage", "baseline", ok=False)["error"]
    assert "original source" in capture(runtime, here, SECTION, PRESERVED, "--stage", "baseline", "--before", "HEAD^", ok=False)["error"]
    capture(runtime, here, SECTION, PRESERVED, "--stage", "baseline", "--before")
    capture(runtime, here, SECTION, PRESERVED, "--stage", "candidate")


def test_a_baseline_that_failed_here_is_captured_again_the_same_way(tmp_path):
    """As for want of a dependency: nothing then asks to put the old source back over begun work."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=False)
    (repo / "source.py").write_text("value = 2\n")
    commit(repo, "change the source")
    here = checkout(repo, "clone")
    set_up(runtime, here, "--section", SECTION)
    capture(runtime, here, SECTION, [sys.executable, "-c", "import source, missing"], "--stage", "baseline", "--before", ok=False)
    entry = call(runtime, here, "next-section")
    assert "--stage baseline --before" in entry["next_action"] and "--before" in entry["commands"]["verify_baseline"]


def test_a_pair_whose_source_never_changed_takes_its_baseline_as_it_is(tmp_path):
    """Its section changed another file, which the callers do not read."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=False)
    (repo / "notes.py").write_text("note = 1\n")
    commit(repo, "notes")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo, SECTION)
    (repo / "notes.py").write_text("note = 2\n")
    capture(runtime, repo, SECTION, PRESERVED, "--stage", "candidate")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION, "--file", "notes.py")
    build(runtime, repo, SECOND)
    commit(repo, "build")
    here = checkout(repo, "clone")
    entry = to_prove(runtime, here, SECTION)
    assert "capture the baseline of its pair with --stage baseline, then capture its check with --before" in entry["next_action"]
    assert "--before" not in entry["commands"]["verify_baseline"]
    follow(runtime, [*entry["commands"]["verify_baseline"][:-len(PRESERVED) - 1], "--before", "--", *PRESERVED])
    follow(runtime, entry["commands"]["verify_baseline"])
    assert "with --before, which runs it" in call(runtime, here, "status")["next_action"]


def test_nothing_here_is_touched_and_only_source_goes_back(tmp_path):
    """The check runs in copies, where tests stay as they are and what Git ignores comes along."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    (repo / "src").mkdir()
    for name in ("local.ini", "test_auth.py"):
        (repo / "src" / name).write_text("before = 1\n")
    commit(repo, "before")
    set_up(runtime, repo)
    argv = [sys.executable, "-c", f"""import os, sys
if os.environ.get("REPORT"):
    names = ("src/test_auth.py", "src/cases.py", "src/local.ini", "build/lib", ".env", "nested/other/.git/HEAD", "nested/task/file")
    report = {{name: open(name).read() for name in names if os.path.exists(name)}}
    open(os.environ["REPORT"], "a").write(repr([os.path.exists("{SOURCES[SECTION]}"), report]) + "\\n")
sys.exit(not os.path.isfile("{SOURCES[SECTION]}"))"""]
    capture(runtime, repo, SECTION, argv, ok=False)
    write(repo, SECTION)
    git(repo, "rm", "-q", "--cached", "src/local.ini")
    (repo / ".gitignore").write_text("local.ini\nbuild/\n.env\nnested/\n")
    (repo / "src/test_auth.py").write_text("after = 1\n")
    (repo / "src/cases.py").write_text("cases = 1\n")
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION, "--file", "src", "--test-file", "src/cases.py")
    build(runtime, repo, SECOND)
    commit(repo, "build")
    here = checkout(repo, "clone")
    entry = to_prove(runtime, here, SECTION)
    mine = {"src/local.ini": "mine = 1\n", "build/lib": "built\n", ".env": "KEY=1\n", "notes.txt": "unfinished\n",
            SOURCES[SECOND]: "edited = 1\n", "nested/other/.git/HEAD": "a repository\n",
            "nested/task/.git": "gitdir: elsewhere\n", "nested/task/file": "a worktree\n"}
    for name, text in mine.items():
        (here / name).parent.mkdir(parents=True, exist_ok=True)
        (here / name).write_text(text)
    git(here, "add", SOURCES[SECOND])
    report = tmp_path / "report"

    def tree() -> dict[str, bytes]:
        return {str(path.relative_to(here)): path.read_bytes() for path in here.rglob("*")
                if path.is_file() and RECORDS not in path.as_posix()}

    before = tree()
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("REPORT", str(report))
        result = follow(runtime, entry["commands"]["verify_before"])
        first = Path(result["receipt_path"]).read_bytes()
        patch.setattr(runtime.project_copy, "IGNORED_COPY_BYTES", 3)
        follow(runtime, entry["commands"]["verify_before"])
    assert tree() == before
    assert first in [path.read_bytes() for path in (here / RECORDS / "verification/history" / SECTION).iterdir()]
    assert result["before"]["changed"] == [SOURCES[SECTION], "src/local.ini", SOURCES[SECOND]]
    tests, large, settings = ({"src/test_auth.py": "after = 1\n", "src/cases.py": "cases = 1\n"}, {"build/lib": "built\n"},
                              {".env": "KEY=1\n"})
    now, old = {"src/local.ini": "mine = 1\n"}, {"src/local.ini": "before = 1\n"}
    assert report.read_text().splitlines() == [repr(line) for line in (
        [False, tests | old | large | settings], [True, tests | now | large | settings],
        [False, tests | old | settings], [True, tests | settings])], "the last two over the budget for what Git ignores"


def test_a_copy_runs_the_installed_tools_on_its_own_source(tmp_path, monkeypatch):
    """Full paths lead into the copy, but for the virtual environment, which no copy holds."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    (repo / ".gitignore").write_text(".venv/\nnode_modules/\n")
    commit(repo, "ignore tools")
    set_up(runtime, repo)
    build(runtime, repo, SECTION)
    commit(repo, "build")
    here = checkout(repo, "clone")
    (here / ".venv/bin").mkdir(parents=True)
    (here / ".venv/tool.py").write_text("""import os, sys
if "GIT_DIR" in os.environ or not os.environ.get("SERVICE_TOKEN"):
    sys.exit("another repository, or no service")
print("source" if os.path.exists(sys.argv[1]) else "no source", os.path.exists(os.environ["ENTRY"]))
open(sys.argv[2], "w").close()
sys.exit(not os.path.exists(sys.argv[1]))
""")
    program = sys.executable
    if sys.platform != "win32":
        program = ".venv/bin/python"
        (here / program).symlink_to(sys.executable)
    monkeypatch.setenv("SERVICE_TOKEN", "local")
    monkeypatch.setenv("GIT_DIR", str(here / ".git"))
    monkeypatch.setenv("ENTRY", str(here / SOURCES[SECTION]))
    argv = [program, str(here / ".venv/tool.py"), str(here / SOURCES[SECTION]), str(here / "report.txt")]
    result = capture(runtime, here, SECTION, argv, "--before")
    assert (result["outcome"], result["stdout_tail"].strip()) == ("failed", "no source False")
    assert json.loads(Path(result["receipt_path"]).read_text())["command"] == argv
    assert not (here / "report.txt").exists(), "a new file goes into the copy too"


@pytest.mark.skipif(sys.platform == "win32", reason="needs links, which Windows gives only to some users")
def test_an_install_in_a_copy_leaves_the_packages_here(tmp_path):
    """A workspace's own package leads to its source in the copy, and the others to what is installed here."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    (repo / ".gitignore").write_text("node_modules/\n")
    commit(repo, "ignore packages")
    set_up(runtime, repo)
    build(runtime, repo, SECTION)
    commit(repo, "build")
    here = checkout(repo, "clone")
    for name in ("lib/index.js", "@scope/lib/index.js", ".prisma/client/index.js", ".cache/large", ".package-lock.json",
                 ".pnpm/lib@1/node_modules/lib/index.js", ".pnpm/node_modules/lib/index.js"):
        (here / "node_modules" / name).parent.mkdir(parents=True, exist_ok=True)
        (here / "node_modules" / name).write_text(name)
    (here / "node_modules/own").symlink_to("../src", target_is_directory=True)
    (here / "node_modules/@scope/own").symlink_to("../../src", target_is_directory=True)
    (here / "node_modules/loop").symlink_to("loop")

    def tree() -> list[str]:
        return sorted(path.as_posix() for path in (here / "node_modules").rglob("*"))

    before = tree()
    argv = [sys.executable, "-c", """import os, shutil, sys
from pathlib import Path
modules = Path("node_modules")
found = [name for name in ("lib/index.js", "@scope/lib/index.js", ".prisma/client/index.js", ".cache", ".package-lock.json")
         if (modules / name).exists()]
for installed in ("lib@1", "node_modules/lib"):
    (modules / ".pnpm" / installed).unlink()
own = [(modules / name / "auth.py").exists() for name in ("own", "@scope/own")]
(modules / ".prisma/client/index.js").write_text("generated")
linked = (modules / "lib").is_symlink()
for entry in modules.iterdir():
    entry.unlink() if entry.is_symlink() or entry.is_file() else shutil.rmtree(entry)
print(len(found), linked, *own)
sys.exit(not all(own))"""]
    result = capture(runtime, here, SECTION, argv, "--before")
    assert (result["outcome"], result["stdout_tail"].strip()) == ("failed", "4 True False False")
    assert tree() == before and (here / "node_modules/.prisma/client/index.js").read_text() == ".prisma/client/index.js"


def test_a_check_that_runs_no_test_in_a_copy_is_told_so(tmp_path):
    """And not that something is missing there, or read somewhere else."""
    runtime = forge()
    here = checkout(pair_repo(runtime, tmp_path, recorded=True), "clone")
    set_up(runtime, here, "--section", SECTION)
    argv = [sys.executable, "-c", "print('collected 0 items\\n\\n=== no tests ran in 0.01s ===')"]
    for stage in ((), ("--stage", "baseline")):
        refused = capture(runtime, here, SECTION, argv, *stage, "--before", ok=False)
        assert refused["error"].startswith("The check ran no tests, so it shows nothing."), refused


def test_a_check_that_reads_its_source_somewhere_else_shows_nothing(tmp_path, monkeypatch):
    """As from an installed package: a pass in the copy says nothing of the source there."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=True)
    installed = tmp_path / "installed"
    installed.mkdir()
    shutil.copy2(repo / "source.py", installed)
    here = checkout(repo, "clone")
    entry = set_up(runtime, here, "--section", SECTION)
    monkeypatch.setenv("PYTHONSAFEPATH", "1")
    argv = [sys.executable, "-c", f"import sys; sys.path[:] = [{str(installed)!r}, *sys.path]; import source; assert source.value"]
    refused = capture(runtime, here, SECTION, argv, "--stage", "baseline", "--before", ok=False)
    assert "they read them somewhere else" in refused["error"]
    follow(runtime, entry["commands"]["verify_baseline"])


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps no such modes")
@pytest.mark.parametrize("recorded", [True, False])
def test_an_origin_from_a_machine_with_other_modes_is_found(tmp_path, recorded):
    """Git keeps only whether a file runs, but a pair keeps the modes of the checkout that anchored it."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=recorded, mode=0o664)
    here = checkout(repo, "clone")
    (here / "source.py").chmod(0o644)
    entry = set_up(runtime, here, "--section", SECTION)
    assert entry["compatibility"]["stage"] == "blocked"
    capture(runtime, here, SECTION, PRESERVED, "--stage", "baseline", "--before")
    capture(runtime, here, SECTION, PRESERVED, "--stage", "candidate")


def test_outside_git_a_section_is_proven_by_hand(tmp_path):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, SECOND)
    here = tmp_path / "copy"
    shutil.copytree(repo, here, ignore=shutil.ignore_patterns(".git"))
    set_up(runtime, here)
    entry = call(runtime, here, "next-section")
    assert "Git, which refuses (" in follow(runtime, entry["commands"]["verify_before"], ok=False)["error"]
    capture(runtime, here, SECTION, [sys.executable, "-c", "raise SystemExit(1)"], ok=False)
    assert "with --before" in call(runtime, here, "status")["next_action"], "a failure on the finished source shows nothing"
    text = (here / SOURCES[SECTION]).read_text()
    (here / SOURCES[SECTION]).unlink()
    capture(runtime, here, SECTION, check(SOURCES[SECTION]), ok=False)
    (here / SOURCES[SECTION]).write_text(text)
    assert "with --before" not in call(runtime, here, "status")["next_action"]
    capture(runtime, here, SECTION, check(SOURCES[SECTION]))
    submit(runtime, here, SECTION)
    assert list(call(runtime, here, "status")["carried_sections"]) == [SECOND]


def test_a_plan_finished_elsewhere_says_that_nothing_is_left(tmp_path):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, SECOND)
    finish(runtime, repo, SECTION, SECOND)
    commit(repo, "finish")
    here = checkout(repo, "clone")
    status = call(runtime, here, "status")
    assert status["next_action"].startswith(f"this plan was finished in {repo / UNIT}, so nothing is left to do; ")
    assert "warnings" not in status, "nothing is to be installed for that"
    set_up(runtime, here)
    assert unit_state(runtime, here) == "done", "a setup alone changes nothing"
    prove(runtime, here, SECTION)
    assert unit_state(runtime, here) == "finishing" and "was finished in" not in call(runtime, here, "status")["next_action"]


def test_a_debug_run_spends_the_allowance_that_came_along(tmp_path):
    runtime = forge()
    repo = started(runtime, tmp_path)
    capture(runtime, repo, SECTION, check("source.py"), "--allowance-seconds", "600")
    commit(repo, "spend")
    here = checkout(repo, "worktree")
    result = call(runtime, here, "debug-record", "--symptom", "It fails", "--", sys.executable, "-c", "raise SystemExit(3)")
    assert result["entry"]["run"]["target"] == str(here) and result["allowance"]["limit_seconds"] == 600


def test_a_target_outside_the_plan_goes_on_before_anything_is_recorded(tmp_path):
    runtime = forge()
    repo, app = unit_repo(tmp_path, SECTION, SECOND), new_repository(tmp_path / "app")
    call(runtime, repo, "implement-setup", "--target-dir", str(app), "--flight", "off")
    capture(runtime, repo, SECTION, check("source.py"), "--allowance-seconds", "600")
    commit(repo, "set up")
    here = checkout(repo, "clone")
    entry = call(runtime, here, "next-section")
    assert targets(entry) == {str(app)}
    assert capture(runtime, here, SECTION, check("source.py"))["allowance"]["limit_seconds"] == 600
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    call(runtime, repo, "implement-progress", "--section", SECTION, "--stage", "red", "--command", "check", "--result", "1 failed")
    commit(repo, "a failing check")
    assert "do not count here" in call(runtime, checkout(repo, "worktree"), "status")["next_action"]


def test_a_unit_carried_past_a_removed_worktree_goes_on(tmp_path):
    """As once a session's worktree was removed after its half-built unit was merged."""
    runtime = forge()
    repo, _ = project_repo(tmp_path)
    git(repo, "worktree", "add", "-q", "--detach", ".claude/worktrees/first")
    first = repo / ".claude/worktrees/first"
    unit = plan_auth(first, first / "project", SECOND)
    second = unit / "sections" / f"{SECOND}.md"
    second.write_text(second.read_text().replace("src/auth.py", SOURCES[SECOND]))
    declare_test_command(unit, *check(SOURCES[SECTION], SOURCES[SECOND]))
    set_up(runtime, first)
    build(runtime, first, SECTION)
    commit(first, "build")
    git(repo, "merge", "-q", "--no-edit", git(first, "rev-parse", "HEAD"))
    git(repo, "worktree", "remove", "--force", str(first))
    status = call(runtime, repo, "status")
    assert (status["next_section"], status["carried_sections"]) == (SECOND, {SECTION: str(first / UNIT)})
    assert targets(call(runtime, repo, "next-section")) == {str(repo)}
    build(runtime, repo, SECOND)
    commit(repo, "build the second")
    prove(runtime, repo, SECTION)
    assert call(runtime, repo, "status")["remaining_sections"] == []


def test_a_plan_that_left_its_package_before_any_record_names_no_target(tmp_path):
    """The first checkout is gone, and both the root and the package may be the target."""
    runtime = forge()
    repo, _ = project_repo(tmp_path)
    git(repo, "worktree", "add", "-q", "--detach", str(tmp_path / "first"))
    first = tmp_path / "first/apps/web"
    first.mkdir(parents=True)
    (tmp_path / "first/project").rename(first / "project")
    unit = plan_auth(tmp_path / "first", first / "project")
    code, result = run(runtime, "implement-setup", "--sections-dir", str(unit / "sections"), "--target-dir", str(first), "--flight", "off")
    assert code == 0, result
    (first / "package.json").write_text("{}\n")
    commit(tmp_path / "first", "set up")
    git(tmp_path / "first", "mv", "apps/web/project", "project")
    commit(tmp_path / "first", "move the plan to the root")
    git(repo, "merge", "-q", "--no-edit", git(tmp_path / "first", "rev-parse", "HEAD"))
    git(repo, "worktree", "remove", "--force", str(tmp_path / "first"))
    assert "nothing sure tells" in call(runtime, repo, "next-section", ok=False)["error"]


def test_a_pair_is_read_by_the_folder_its_record_was_made_in(tmp_path):
    """The plan's folder moved, and a setup saw it, before the plan went on elsewhere."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=True)
    (repo / "docs").mkdir()
    git(repo, "mv", "project", "docs/project")
    moved = repo / "docs" / UNIT
    code, entry = run(runtime, "implement-setup", "--sections-dir", str(moved / "sections"), "--flight", "off")
    assert code == 0 and entry["carried_sections"] == {SECTION: str(repo / UNIT)}, entry
    commit(repo, "move the plan")
    for root in (repo, checkout(repo, "clone")):
        assert ledger(runtime, root / "docs/project")[1]["REQ-001"]["sections"][0]["state"] == "verified"
        code, status = run(runtime, "status", "--path", str(root / "docs" / UNIT))
        assert (status["next_section"], status["carried_sections"]) == (SECOND, {SECTION: str(repo / UNIT)})
        code, entry = run(runtime, "implement-setup", "--sections-dir", str(root / "docs" / UNIT / "sections"), "--section",
                          SECTION, "--flight", "off")
        assert code == 0, entry
        pair = json.loads((root / "docs" / RECORDS / f"verification/{SECTION}-compatibility.json").read_text())
        assert (pair["planning_dir"], pair["target_dir"]) == (str(root / "docs" / UNIT), str(root))


def test_a_declaration_changed_here_anchors_the_pair_here(tmp_path):
    """Review may change what a section begun elsewhere has to preserve before anything is set up here."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=False)
    here = checkout(repo, "worktree")
    section = here / UNIT / "sections" / f"{SECTION}.md"
    section.write_text(section.read_text().replace('["callers.py"]', '["callers.py", "more.py"]'))
    (here / "more.py").write_text("import source\n")
    assert call(runtime, here, "next-section")["compatibility"]["stage"] == "reanchor"
    call(runtime, here, "implement-reanchor", "--section", SECTION, "--reason", "Review: one more caller")
    pair = json.loads((here / RECORDS / "verification" / f"{SECTION}-compatibility.json").read_text())
    assert (pair["planning_dir"], pair["target_dir"], len(pair["reanchors"])) == (str(here / UNIT), str(here), 1)
    assert set_up(runtime, here, "--section", SECTION)["compatibility"]["stage"] == "baseline"


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.parametrize("since", ["as it was recorded", "polished"])
def test_source_goes_back_to_right_before_its_section(tmp_path, since, shared):
    """What earlier sections built stays, so that only the change of this one can make its check fail. A file that both
    changed says too little by its first change."""
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION)
    (repo / "src/test_more.py").write_text("more = 1\n")
    commit(repo, "a test beside the source")
    capture(runtime, repo, SECOND, check(SOURCES[SECOND]), ok=False)
    write(repo, SECOND)
    both = [SOURCES[SECTION], "src"] if shared else []
    for name in both[:1]:
        (repo / name).write_text("# both\n")
    capture(runtime, repo, SECOND, check(SOURCES[SECOND]))
    submit(runtime, repo, SECOND, *(word for name in both for word in ("--file", name)))
    if since == "polished":
        (repo / SOURCES[SECOND]).write_text("# polished since\n")
    commit(repo, "build the second")
    here = checkout(repo, "clone")
    prove(runtime, here, SECTION)
    entry = to_prove(runtime, here, SECOND)
    assert follow(runtime, entry["commands"]["verify_before"])["before"] == {
        "commit": git(repo, "rev-parse", "HEAD^"), "changed": [*both[:1], SOURCES[SECOND]]}


@pytest.mark.parametrize("committed", [True, False])
def test_of_the_work_of_two_sections_a_begun_one_changed_what_the_other_did_not_record(tmp_path, committed):
    runtime = forge()
    repo = shared_repo(tmp_path, "src/api.py")
    add(repo, "start", to="src/api.py")
    commit(repo, "a file to change")
    set_up(runtime, repo)
    built(runtime, repo, SECTION, "one")
    start = git(repo, "rev-parse", "HEAD")
    add(repo, "two", to="src/api.py")
    if committed:
        commit(repo, "the first, and the second as far as it is")
    assert capture(runtime, repo, SECOND, says("one", "two"), "--before")["before"] == {"commit": start, "changed": ["src/api.py"]}
    refused = capture(runtime, repo, SECOND, says("one"), "--before", ok=False)["error"]
    assert f"passes without any source in the files {SECOND} changed, so it tests other code" in refused


def make_independent(repo: Path) -> None:
    """The second section does not wait for the first."""
    index = repo / UNIT / "sections/index.md"
    index.write_text(index.read_text().replace(f"| {SECOND} | {SECTION} |", f"| {SECOND} | none |"))


def shared_repo(tmp_path: Path, *more: str, waits: bool = True) -> Path:
    """Two sections that own one file. The second waits for the first, or not."""
    repo = unit_repo(tmp_path, SECTION, SECOND)
    own(repo, SECOND, SOURCES[SECTION], *more)
    if not waits:
        make_independent(repo)
    commit(repo, "both own one file")
    return repo


def keep_records_out(repo: Path) -> None:
    """The plan's records are in no commit."""
    (repo / ".git/info/exclude").write_text(f"{RECORDS}/\n")


def test_a_change_committed_before_its_failing_run_is_found(tmp_path):
    runtime = forge()
    repo = shared_repo(tmp_path)
    set_up(runtime, repo)
    build(runtime, repo, SECTION)
    (repo / SOURCES[SECTION]).write_text("# formatted since it was recorded\n")
    commit(repo, "build the first")
    (repo / SOURCES[SECTION]).write_text("def sign_in(): pass\n")
    commit(repo, "build the second")
    (repo / SOURCES[SECTION]).write_text("def sign_in(): return\n")
    assert "somewhere else" in capture(runtime, repo, SECOND, check("source.py"), "--before", ok=False)["error"]
    argv = [sys.executable, "-c", f"import sys; sys.exit('def' not in open('{SOURCES[SECTION]}').read())"]
    result = capture(runtime, repo, SECOND, argv, "--before")
    assert (result["outcome"], result["undone"]) == ("passed", ["not committed yet"]), "the last edit alone breaks nothing"
    assert "name an older commit with --before <commit>" in result["next_action"]
    result = capture(runtime, repo, SECOND, argv, "--before", "HEAD^")
    assert result["before"] == {"commit": git(repo, "rev-parse", "HEAD^"), "changed": [SOURCES[SECTION]]}
    assert result["undone"] == [git(repo, "log", "-1", "--format=%h %s"), "not committed yet"] and "next_action" not in result
    assert capture(runtime, repo, SECOND, says("return"), "--before", "HEAD^")["outcome"] == "failed", "the change goes on uncommitted"
    capture(runtime, repo, SECOND, argv)
    submit(runtime, repo, SECOND, "--file", SOURCES[SECTION])


@pytest.mark.parametrize("records", ["with the code", "of independent sections", "before the code", "at the end", "in one commit", "never"])
def test_what_an_earlier_section_built_never_goes_back(tmp_path, records):
    """Else a check would fail for want of that and stand for a section that changed nothing."""
    runtime = forge()
    repo = shared_repo(tmp_path, waits=records != "of independent sections")
    if records == "never":
        keep_records_out(repo)
    start = git(repo, "rev-parse", "HEAD")
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo, SECTION)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION, "--file", "src")
    if records == "before the code":
        git(repo, "add", "project")
        git(repo, "commit", "-q", "-m", "the plan alone")
    if records != "in one commit":
        git(repo, "add", *(["src"] if records == "at the end" else ["-A"]))
        git(repo, "commit", "-q", "-m", "build the first")
    first = git(repo, "rev-parse", "HEAD")
    refused = capture(runtime, repo, SECOND, check(SOURCES[SECTION]), "--before", ok=False)
    assert "changed nothing yet" in refused["error"]
    refused = capture(runtime, repo, SECOND, check(SOURCES[SECTION]), "--before", start, ok=False)
    assert f"What {SECTION} built in the files of {SECOND} came after {start}" in refused["error"]
    argv = [sys.executable, "-c", f"import sys; sys.exit('def' not in open('{SOURCES[SECTION]}').read())"]
    capture(runtime, repo, SECOND, argv, ok=False)
    (repo / SOURCES[SECTION]).write_text("def sign_in(): pass\n")
    capture(runtime, repo, SECOND, argv)
    submit(runtime, repo, SECOND, "--file", "src")
    if records in ("in one commit", "at the end"):
        (repo / SOURCES[SECTION]).write_text("def sign_in(): return  # polished\n")
    commit(repo, "build the second")
    here = checkout(repo, "clone")
    if records == "never":
        shutil.copytree(repo / RECORDS, here / RECORDS)
    follow(runtime, to_prove(runtime, here, SECTION)["commands"]["verify_before"])
    capture(runtime, here, SECTION, check(SOURCES[SECTION]))
    submit(runtime, here, SECTION)
    commit(here, "prove the first, whose file is as the second left it")
    before = follow(runtime, call(runtime, here, "next-section")["commands"]["verify_before"])["before"]
    assert before == {"commit": first, "changed": [SOURCES[SECTION]]}
    assert capture(runtime, here, SECOND, argv, "--before", start)["before"]["commit"] == start, "as asked for"


def says(*marks: str, folder: str = "src") -> list[str]:
    """A check that these words are somewhere in the source."""
    return [sys.executable, "-B", "-c", """import pathlib, sys
text = "".join(path.read_text() for path in pathlib.Path(sys.argv[1]).rglob("*") if path.is_file())
sys.exit(not all(mark in text for mark in sys.argv[2:]))""", folder, *marks]


def add(root: Path, *marks: str, to: str = SOURCES[SECTION]) -> None:
    (root / to).parent.mkdir(parents=True, exist_ok=True)
    with (root / to).open("a") as file:
        file.write("".join(f"{mark}\n" for mark in marks))


def built(runtime, root: Path, section: str, mark: str, *options: str) -> None:
    """A section that adds a word to the first one's file, with its runs and its record."""
    capture(runtime, root, section, says(mark), ok=False)
    add(root, mark)
    capture(runtime, root, section, says(mark))
    submit(runtime, root, section, "--file", SOURCES[SECTION], *options)


@pytest.mark.parametrize("history", ["after another's edit", "in two commits", "formatted, its record apart", "formatted, its record in no commit",
                                     "recorded by its folder", "recorded by its folder alone, before the code", "in two parts, one not committed"])
@pytest.mark.parametrize("waits", [True, False])
def test_work_of_another_section_is_never_taken_for_its_own(tmp_path, history, waits):
    """The second section changed nothing yet, whatever became of the first one's work in their file."""
    runtime = forge()
    repo = shared_repo(tmp_path, waits=waits)
    add(repo, "start")
    commit(repo, "a file to change")
    if history == "formatted, its record in no commit":
        keep_records_out(repo)
    set_up(runtime, repo)
    if history == "after another's edit":
        add(repo, "edited")
        commit(repo, "an edit of someone else")
    if history in ("in two commits", "in two parts, one not committed"):
        add(repo, "part")
        commit(repo, "a part of the first")
    if history == "recorded by its folder alone, before the code":
        own(repo, SECTION, "src")
        commit(repo, "the first owns a folder")
        capture(runtime, repo, SECTION, says("one"), ok=False)
        add(repo, "one")
        capture(runtime, repo, SECTION, says("one"))
        record(runtime, repo, SECTION, "--file", "src")
        git(repo, "add", "project")
        git(repo, "commit", "-q", "-m", "the records")
    else:
        built(runtime, repo, SECTION, "one", *(("--file", "src") if history == "recorded by its folder" else ()))
    if history.startswith("formatted"):
        add(repo, "formatted")
        git(repo, "add", "src")
        git(repo, "commit", "-q", "-m", "as a commit hook left it")
    if history not in ("formatted, its record in no commit", "in two parts, one not committed"):
        commit(repo, "the first with its record")
    refused = capture(runtime, repo, SECOND, says("one"), "--before", ok=False)["error"]
    if not waits and history in ("after another's edit", "in two commits", "in two parts, one not committed"):
        # What came first may be the change of the second.
        assert f"The check fails with {SECOND}'s change alone too" in refused
        return
    assert "changed nothing yet" in refused
    if history == "in two commits":
        refused = capture(runtime, repo, SECOND, says("one"), "--before", "HEAD~2", ok=False)["error"]
        assert f"What {SECTION} built in the files of {SECOND} came after HEAD~2" in refused


@pytest.mark.parametrize("history", ["recorded with later work", "proven here first", "proven here first, in no commit", "committed together"])
def test_a_begun_change_is_found_beside_recorded_work(tmp_path, history):
    runtime = forge()
    repo = shared_repo(tmp_path)
    add(repo, "start")
    commit(repo, "a file to change")
    if history == "proven here first, in no commit":
        keep_records_out(repo)
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, says("one"), ok=False)
    add(repo, "one")
    if history == "recorded with later work":
        commit(repo, "the first")
    capture(runtime, repo, SECTION, says("one"))
    submit(runtime, repo, SECTION)
    if history.startswith("proven here first"):
        commit(repo, "the first with its record")
    add(repo, "two")
    commit(repo, "the second, not recorded yet")
    here = checkout(repo, "clone")
    if history == "proven here first, in no commit":
        shutil.copytree(repo / RECORDS, here / RECORDS)
    if history.startswith("proven here first"):
        set_up(runtime, here)
        capture(runtime, here, SECTION, says("one"), "--before")
        capture(runtime, here, SECTION, says("one"))
        submit(runtime, here, SECTION)
    if history == "proven here first":
        commit(here, "a second record, of the file as it is now")
    # No one but the agent can tell them apart there.
    named = ("HEAD^",) if history in ("committed together", "proven here first, in no commit") else ()
    if named:
        assert "changed nothing yet" in capture(runtime, here, SECOND, says("one", "two"), "--before", ok=False)["error"]
    result = capture(runtime, here, SECOND, says("one", "two"), "--before", *named)
    assert (result["outcome"], result["before"]["commit"]) == ("failed", git(repo, "rev-parse", "HEAD^"))
    assert result["undone"] == [git(repo, "log", "-1", "--format=%h %s")]


@pytest.mark.parametrize("recorded", ["other files, proven in a copy", "their folder", "the file as it was"])
def test_a_section_that_changed_none_of_the_files_does_not_matter(tmp_path, recorded):
    """Even where nothing in Git tells when it was done."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    keep_records_out(repo)
    own(repo, SECTION, *{"their folder": ["src"], "the file as it was": [SOURCES[SECTION], SOURCES[SECOND]]}.get(recorded, [SOURCES[SECTION]]))
    add(repo, "start", to=SOURCES[SECOND])
    commit(repo, "a file to change")
    set_up(runtime, repo)
    if recorded == "other files, proven in a copy":
        add(repo, "one")
        commit(repo, "the first")
        capture(runtime, repo, SECTION, says("one"), "--before")
        capture(runtime, repo, SECTION, says("one"))
        submit(runtime, repo, SECTION)
    else:
        built(runtime, repo, SECTION, "one")
        commit(repo, "the first")
    add(repo, "two", to=SOURCES[SECOND])
    commit(repo, "the second, not recorded yet")
    before = capture(runtime, repo, SECOND, says("one", "two"), "--before")["before"]
    assert before == {"commit": git(repo, "rev-parse", "HEAD^"), "changed": [SOURCES[SECOND]]}


def test_a_record_made_again_after_later_work_does_not_hide_that(tmp_path, monkeypatch):
    """The history holds only that record of the first section, with its files as the second left them. Records are dated to
    the second, here to the same one."""
    runtime = forge()
    monkeypatch.setattr(runtime.storage, "now_iso", lambda: "2026-01-01T00:00:00+00:00")
    repo = shared_repo(tmp_path, "notes.txt")
    add(repo, "start", to="notes.txt")
    commit(repo, "a file to change")
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, says("one"), ok=False)
    add(repo, "one")
    add(repo, "one", to="notes.txt")
    capture(runtime, repo, SECTION, says("one"))
    submit(runtime, repo, SECTION, "--file", "notes.txt")
    git(repo, "add", "src", "notes.txt")
    git(repo, "commit", "-q", "-m", "the first")
    capture(runtime, repo, SECOND, says("two"), ok=False)
    add(repo, "two")
    git(repo, "add", "src")
    git(repo, "commit", "-q", "-m", "the second")
    add(repo, "two", to="notes.txt")
    capture(runtime, repo, SECOND, says("two"))
    submit(runtime, repo, SECOND, "--file", "notes.txt")
    capture(runtime, repo, SECTION, says("one"))
    submit(runtime, repo, SECTION, "--file", "notes.txt")
    commit(repo, "its notes, and the records")
    result = capture(runtime, checkout(repo, "clone"), SECOND, says("two"), "--before")
    assert (result["outcome"], result["before"]["commit"]) == ("failed", git(repo, "rev-parse", "HEAD~2"))


@pytest.mark.parametrize("notes", ["new", "older"])
def test_an_edit_still_open_does_not_hide_a_committed_change(tmp_path, notes):
    runtime = forge()
    repo = shared_repo(tmp_path, "notes.txt")
    if notes == "older":
        add(repo, "start", to="notes.txt")
        commit(repo, "a file to change")
    set_up(runtime, repo)
    built(runtime, repo, SECTION, "one")
    commit(repo, "the first")
    add(repo, "two")
    commit(repo, "the second, not recorded yet")
    (repo / "notes.txt").write_text("an open edit\n")
    result = capture(runtime, repo, SECOND, says("one", "two"), "--before")
    assert result["before"] == {"commit": git(repo, "rev-parse", "HEAD^"), "changed": ["notes.txt", SOURCES[SECTION]]}


@pytest.mark.parametrize("history", ["over two commits", "formatted after another's edit", "over two commits after another's edit",
                                     "its test extended since", "changed since by a hook"])
def test_a_refactor_is_proven_wherever_its_change_is(tmp_path, history):
    runtime = forge()
    repo = shared_repo(tmp_path)
    add(repo, "start")
    (repo / "test_start.py").write_text("start\n")
    commit(repo, "a file to change")
    if history == "changed since by a hook":
        keep_records_out(repo)
    set_up(runtime, repo)
    argv = [sys.executable, "-B", "-c", "import sys; text = open('src/auth.py').read(); sys.exit(not all(line.strip() in text for line in open('test_start.py')))"]
    waiver = ("--red-waiver", "refactor", "Keeps what it does")
    if history.endswith("after another's edit"):
        add(repo, "edited")
        (repo / "test_start.py").write_text("start\nedited\n")
        commit(repo, "an edit of someone else")
    start = git(repo, "rev-parse", "HEAD")
    capture(runtime, repo, SECTION, argv)
    add(repo, "tidied")
    if history.startswith("over two commits"):
        commit(repo, "the code")
        (repo / "notes.txt").write_text("tidied\n")
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION, "--file", "notes.txt", *waiver)
    if history == "formatted after another's edit":
        add(repo, "formatted")
    commit(repo, "the first with its record")
    if history == "its test extended since":
        built(runtime, repo, SECOND, "two")
        (repo / "test_start.py").write_text("start\ntwo\n")
        commit(repo, "the second, tested in the same file")
    if history == "changed since by a hook":
        built(runtime, repo, SECOND, "two")
        add(repo, "formatted")
        commit(repo, "the second, as no record has it")
    here = checkout(repo, "clone")
    if history == "changed since by a hook":
        shutil.copytree(repo / RECORDS, here / RECORDS)
    result = capture(runtime, here, SECTION, argv, "--before")
    assert (result["outcome"], result["before"]["commit"]) == ("passed", start)


def test_a_refactor_that_no_commit_holds_as_recorded_is_proven(tmp_path):
    """A commit hook formatted it, and no commit has its record."""
    runtime = forge()
    repo = shared_repo(tmp_path)
    keep_records_out(repo)
    set_up(runtime, repo)
    built(runtime, repo, SECTION, "one")
    commit(repo, "the first")
    capture(runtime, repo, SECOND, says("one"))
    add(repo, "tidied")
    capture(runtime, repo, SECOND, says("one"))
    submit(runtime, repo, SECOND, "--red-waiver", "refactor", "Keeps what it does")
    add(repo, "formatted")
    commit(repo, "the second")
    here = checkout(repo, "clone")
    shutil.copytree(repo / RECORDS, here / RECORDS)
    result = capture(runtime, here, SECOND, says("one"), "--before")
    assert (result["outcome"], result["before"]["commit"]) == ("passed", git(repo, "rev-parse", "HEAD^"))


@pytest.mark.parametrize("name", ["openapi/spec.yaml", "packages/test-utils/index.js", "e2e/data.py"])
@pytest.mark.parametrize("option", ["--file", "--test-file"])
def test_a_section_that_changed_only_what_looks_like_tests_is_proven(tmp_path, name, option):
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    own(repo, SECTION, SOURCES[SECTION], name)
    commit(repo, "own it")
    set_up(runtime, repo)
    argv = says("one", folder=Path(name).parts[0])
    capture(runtime, repo, SECTION, argv, ok=False)
    add(repo, "one", to=name)
    capture(runtime, repo, SECTION, argv)
    record(runtime, repo, SECTION, option, name)
    commit(repo, "build")
    result = follow(runtime, to_prove(runtime, checkout(repo, "clone"), SECTION)["commands"]["verify_before"])
    assert (result["outcome"], result["before"]["changed"]) == ("failed", [name])


def test_a_test_named_as_source_stays_with_its_check(tmp_path):
    """The change extended it, so as it was before it would pass."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    test = "tests/test_auth.py"
    add(repo, "start")
    add(repo, "start", to=test)
    commit(repo, "a file and its test")
    set_up(runtime, repo)
    argv = [sys.executable, "-B", "-c", f"import sys; sys.exit(open({SOURCES[SECTION]!r}).read() != open({test!r}).read())"]
    add(repo, "one", to=test)
    capture(runtime, repo, SECTION, argv, ok=False)
    add(repo, "one")
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION, "--file", test)
    commit(repo, "build")
    result = follow(runtime, to_prove(runtime, checkout(repo, "clone"), SECTION)["commands"]["verify_before"])
    assert (result["outcome"], result["before"]["changed"]) == ("failed", [SOURCES[SECTION]])


def test_a_test_in_a_folder_of_tests_stays_with_its_check(tmp_path):
    """Its own name does not say so. Without it, the check would fail for want of itself."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    own(repo, SECTION, SOURCES[SECTION], "e2e/login.py")
    commit(repo, "own it")
    set_up(runtime, repo)
    add(repo, "irrelevant")
    add(repo, "pass", to="e2e/login.py")
    assert capture(runtime, repo, SECTION, [sys.executable, "e2e/login.py"], "--before")["outcome"] == "passed"


def test_a_pass_right_before_the_change_is_the_answer(tmp_path):
    """What fails on an older source may be the work of someone else. The agent sees what went back and may name a commit."""
    runtime = forge()
    repo = shared_repo(tmp_path, waits=False)
    add(repo, "start")
    commit(repo, "a file to change")
    set_up(runtime, repo)
    add(repo, "part")
    commit(repo, "the second begins")
    built(runtime, repo, SECTION, "one")
    commit(repo, "the first")
    add(repo, "two")
    commit(repo, "the second goes on")
    result = capture(runtime, repo, SECOND, says("part"), "--before")
    assert (result["outcome"], [line.partition(" ")[2] for line in result["undone"]]) == ("passed", ["the second goes on"])
    result = capture(runtime, repo, SECOND, says("part"), "--before", "HEAD~3")
    assert (result["outcome"], len(result["undone"])) == ("failed", 3)


def test_work_in_no_commit_yet_is_proven_in_a_copy_of_the_folder(tmp_path):
    runtime = forge()
    repo = shared_repo(tmp_path)
    add(repo, "start")
    commit(repo, "a file to change")
    set_up(runtime, repo)
    built(runtime, repo, SECTION, "one")
    built(runtime, repo, SECOND, "two")
    here = tmp_path / "copy"
    shutil.copytree(repo, here, symlinks=True)
    for section in (SECTION, SECOND):
        result = follow(runtime, to_prove(runtime, here, section)["commands"]["verify_before"])
        assert (result["outcome"], result["before"]["commit"]) == ("failed", git(repo, "rev-parse", "HEAD"))
        assert "undone" not in result, "its record tells what it changed"
        follow(runtime, call(runtime, here, "next-section")["commands"]["verify_section"])
        submit(runtime, here, section)


def commit_signed(repo: Path, message: str) -> None:
    """A commit with what looks like a signature."""
    commit(repo, message)
    signed = git(repo, "cat-file", "commit", "HEAD").replace(
        "\n\n", "\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n -----END PGP SIGNATURE-----\n\n", 1)
    made = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=repo, input=f"{signed}\n".encode(),
                          capture_output=True, check=True)
    git(repo, "update-ref", "HEAD", made.stdout.decode().strip())


def test_signatures_and_a_sparse_checkout_do_not_matter(tmp_path):
    runtime = forge()
    repo = shared_repo(tmp_path)
    add(repo, "start")
    add(repo, "guide", to="docs/guide.md")
    commit(repo, "a file to change")
    set_up(runtime, repo)
    built(runtime, repo, SECTION, "one")
    commit_signed(repo, "the first")
    add(repo, "two")
    commit_signed(repo, "the second, not recorded yet")
    git(repo, "config", "gpg.program", "git")
    git(repo, "config", "log.showSignature", "true")
    assert len(git(repo, "log", "-1", "--format=%H").splitlines()) > 1, "the setting shows here"
    git(repo, "sparse-checkout", "set", "src", "project")
    add(repo, "new", to="docs/new.md")
    result = capture(runtime, repo, SECOND, says("one", "two"), "--before")
    assert result["before"] == {"commit": git(repo, "rev-parse", "HEAD^"), "changed": [SOURCES[SECTION]]}
    assert [line.partition(" ")[2] for line in result["undone"]] == ["the second, not recorded yet"]


@pytest.mark.parametrize("ok", [True, False])
def test_a_copy_that_a_check_installed_is_named(tmp_path, monkeypatch, ok):
    """An active environment then leads to a folder that is gone. One that uv is to make stays in the copy."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    set_up(runtime, repo)
    write(repo, SECTION)
    environment = tmp_path / "environment"
    for name in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        monkeypatch.setenv(name, str(environment))
    argv = [sys.executable, "-c", """import os, pathlib, sys
place = pathlib.Path(os.environ["VIRTUAL_ENV"], "lib/python3/site-packages/demo-1.dist-info")
place.mkdir(parents=True, exist_ok=True)
(place / "direct_url.json").write_text(pathlib.Path.cwd().as_uri())
sys.exit("UV_PROJECT_ENVIRONMENT" in os.environ or not os.path.exists(sys.argv[1]))""", SOURCES[SECTION] if ok else "missing"]
    warning, = capture(runtime, repo, SECTION, argv, "--before", ok=ok)["warnings"]
    assert f"installed a copy, which is gone now, into {environment}" in warning


def test_a_project_whose_first_commit_holds_the_plan_goes_on(tmp_path):
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    settings = {key: git(repo, "config", key) for key in ("user.email", "user.name", "commit.gpgsign", "core.autocrlf", "core.longpaths")}
    (repo / ".git").rename(tmp_path / "the history before")
    git(repo, "init", "-q")
    for setting in settings.items():
        git(repo, "config", *setting)
    set_up(runtime, repo)
    build(runtime, repo, SECTION)
    commit(repo, "first commit")
    here = checkout(repo, "clone")
    build(runtime, here, SECOND)
    prove(runtime, here, SECTION)


@pytest.mark.skipif(sys.platform == "win32", reason="needs links, which Windows gives only to some users")
def test_links_and_folders_go_back_and_come_along(tmp_path):
    """A link that Git ignores comes into a copy, and what is a folder or a link to one now was something else before."""
    runtime = forge()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "set.csv").write_text("1\n")
    repo = unit_repo(tmp_path, SECTION)
    own(repo, SECTION, "bin/tool/main", "src/current")
    for name in ("bin/tool", "src/one/value", "src/two/value"):
        add(repo, name, to=name)
    (repo / "src/current").symlink_to("one", target_is_directory=True)
    (repo / "config").symlink_to("../outside")
    (repo / ".gitignore").write_text("data\nloop\n")
    commit(repo, "a tool and a link")
    set_up(runtime, repo)
    for name, leads in (("data", outside), ("loop", "loop")):
        (repo / name).symlink_to(leads)
    (repo / "bin/tool").unlink()
    add(repo, "bin/tool", to="bin/tool/main")
    (repo / "src/current").unlink()
    (repo / "src/current").symlink_to("two", target_is_directory=True)
    argv = [sys.executable, "-c", """import os, sys
print(os.path.isdir("bin/tool"), os.readlink("src/current"), os.path.exists("data/set.csv"), os.path.exists("config/set.csv"))
sys.exit(os.readlink("src/current") != "two")"""]
    result = capture(runtime, repo, SECTION, argv, "--before")
    assert result["stdout_tail"].split() == ["False", "one", "True", "True"]
    assert result["before"]["changed"] == ["bin/tool", "bin/tool/main", "src/current"]


def test_code_written_anew_under_another_name_is_no_failure_before(tmp_path):
    """Nothing tells where it was, but on the whole source of then the check passes."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    add(repo, *["ready = 1"] * 40, to="src/older.py")
    commit(repo, "the source to replace")
    set_up(runtime, repo)
    (repo / "src/older.py").unlink()
    add(repo, *["ready = True  # written anew"] * 9)
    assert capture(runtime, repo, SECTION, says("ready"), "--before")["outcome"] == "passed"


def test_only_the_change_of_a_section_goes_back(tmp_path):
    """What an earlier section removed stays removed, and a file that moved since is in one place."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    (repo / "old.py").write_text("old = 1\n")
    commit(repo, "to remove")
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo, SECTION)
    git(repo, "rm", "-q", "old.py")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION)
    commit(repo, "build the first")
    gone = [sys.executable, "-c", "import os, sys; sys.exit(os.path.exists('old.py'))"]
    assert "changed nothing yet" in capture(runtime, repo, SECOND, gone, "--before", ok=False)["error"]
    (repo / SOURCES[SECOND]).write_text("value = 1\n" * 9)
    commit(repo, "the source to polish")
    one = [sys.executable, "-c", "import glob, sys; sys.exit(sum('value' in open(name).read() for name in glob.glob('src/*.py')) != 1)"]
    capture(runtime, repo, SECOND, one)
    (repo / SOURCES[SECOND]).write_text("value = 1\n" * 9 + "polished = 1\n")
    (repo / "notes.txt").write_text("polished\n")
    capture(runtime, repo, SECOND, one)
    submit(runtime, repo, SECOND, "--file", "notes.txt", "--red-waiver", "refactor", "Only polishes")
    commit(repo, "build the second")
    git(repo, "mv", SOURCES[SECOND], "src/moved.py")
    commit(repo, "move it, in no section")
    here = checkout(repo, "clone")
    prove(runtime, here, SECTION)
    result = follow(runtime, to_prove(runtime, here, SECOND)["commands"]["verify_before"])
    assert (result["outcome"], result["before"]["commit"]) == ("passed", git(repo, "rev-parse", "HEAD~2"))


@pytest.mark.parametrize("since", ["built on it", "needed by its check"])
def test_a_check_that_passed_before_is_tried_on_either_source(tmp_path, since):
    """What was built on a change since breaks without it, so all goes back with it. What a check needs since is there only
    where the change goes back alone."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND, section_1="\n" + declared_pair())
    (repo / "helper.py").write_text("ready = True\n")
    (repo / "callers.py").write_text("import helper, source\nassert source.value and helper.ready\n")
    for name in (".env", "test_helper.py"):
        (repo / name).write_text("before = 1\n")
    commit(repo, "callers")
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, PRESERVED, "--stage", "baseline")
    capture(runtime, repo, SECTION, PRESERVED)
    (repo / "source.py").write_text("value = 2\n")
    capture(runtime, repo, SECTION, PRESERVED, "--stage", "candidate")
    capture(runtime, repo, SECTION, PRESERVED)
    submit(runtime, repo, SECTION, "--file", "source.py", "--red-waiver", "refactor", "Keeps what callers see")
    commit(repo, "build the first")
    build(runtime, repo, SECOND)
    if since == "built on it":
        (repo / "helper.py").write_text("import source\nready = source.value == 2\n")
    else:
        (repo / "helper.py").write_text("from settings import ready\n")
        (repo / "settings.py").write_text("ready = True\n")
        (repo / "callers.py").write_text("import helper, settings, source\nassert source.value and helper.ready\n")
    for name in (".env", "test_helper.py"):
        (repo / name).write_text("since = 1\n")
    commit(repo, "more, in no section")
    here = checkout(repo, "clone")
    entry = to_prove(runtime, here, SECTION)
    follow(runtime, entry["commands"]["verify_baseline"])
    result = follow(runtime, entry["commands"]["verify_before"])
    assert result["outcome"] == "passed" and not {".env", "test_helper.py"} & set(result["before"]["changed"])
    installed = tmp_path / "installed"
    installed.mkdir()
    shutil.copy2(repo / "source.py", installed)
    argv = [sys.executable, "-B", "-c", f"import sys; sys.path.insert(0, {str(installed)!r}); import source, helper; assert source.value"]
    if since == "built on it":
        refused = capture(runtime, here, SECTION, argv, "--before", ok=False)
        assert "in a copy it reads them somewhere else" in refused["error"], "whatever else went back"


@pytest.mark.parametrize("removed", [True, False])
def test_a_failure_before_is_found_where_a_later_section_took_the_code(tmp_path, removed):
    """The check passes with the section's own file as it was, since its code is in another one now. The whole source then
    has to go back, which a submodule removed since prevents."""
    runtime, local = forge(), ("-c", "protocol.file.allow=always")
    library = new_repository(tmp_path / "library")
    commit(library)
    repo = unit_repo(tmp_path, SECTION, SECOND)
    git(repo, *local, "submodule", "add", "-q", str(library), "vendor")
    commit(repo, "a library")
    set_up(runtime, repo)
    argv = [sys.executable, "-c", "import glob, sys; sys.exit(not any('sign_in' in open(name).read() for name in glob.glob('src/*.py')))"]
    capture(runtime, repo, SECTION, argv, ok=False)
    write(repo, SECTION)
    (repo / SOURCES[SECTION]).write_text("def sign_in(): pass\n")
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION)
    commit(repo, "build the first")
    build(runtime, repo, SECOND)
    (repo / SOURCES[SECTION]).write_text("# it is in the session now\n")
    (repo / SOURCES[SECOND]).write_text("def sign_in(): pass\n")
    if removed:
        git(repo, "rm", "-q", "vendor")
    commit(repo, "build the second")
    here = checkout(repo, "clone")
    git(here, *local, "submodule", "update", "--init", "-q")
    result = follow(runtime, to_prove(runtime, here, SECTION)["commands"]["verify_before"], ok=not removed)
    if removed:
        assert f"gives no failure of its own without {SECTION}'s change" in result["error"]
    else:
        assert result["before"] == {"commit": git(repo, "rev-parse", "HEAD~2"), "changed": [SOURCES[SECTION], SOURCES[SECOND]]}


@pytest.mark.parametrize("ways", ["in one file", "in files of their own"])
def test_a_check_of_what_a_later_section_built_shows_nothing_of_an_earlier_one(tmp_path, ways):
    """It fails without the earlier change too, as the later one goes back with it. With the earlier change alone it has to
    pass, unless it is the check that the section was recorded with, which failed before that change once."""
    runtime = forge()
    repo = shared_repo(tmp_path)
    source = SOURCES[SECTION] if ways == "in one file" else SOURCES[SECOND]
    set_up(runtime, repo)
    says = {name: [sys.executable, "-c", f"""import glob, os, sys
if "nicodeen-before-" in os.getcwd() and len(os.listdir("../..")) > 1:
    sys.exit("more than one copy")
sys.exit({name!r} not in "".join(open(source).read() for source in glob.glob("src/*.py")))"""]
            for name in ("sign_in", "sign_out", "sign")}
    capture(runtime, repo, SECTION, says["sign_in"], ok=False)
    (repo / "src").mkdir()
    (repo / SOURCES[SECTION]).write_text("def sign_in(): pass\n")
    capture(runtime, repo, SECTION, says["sign_in"])
    submit(runtime, repo, SECTION)
    commit(repo, "build the first")
    capture(runtime, repo, SECOND, says["sign_out"], ok=False)
    (repo / SOURCES[SECTION]).write_text("def sign_in(): pass\n" + ("def sign_out(): pass\n" if source == SOURCES[SECTION] else ""))
    if source != SOURCES[SECTION]:
        (repo / source).write_text("def sign_out(): pass\n")
    capture(runtime, repo, SECOND, says["sign_out"])
    submit(runtime, repo, SECOND, "--file", source)
    if ways == "in one file":
        refused = capture(runtime, repo, SECTION, says["sign_out"], "--before", ok=False)["error"]
        assert f"fails with {SECTION}'s change alone too" in refused, "nor before the later one is committed"
    commit(repo, "build the second")
    here = checkout(repo, "clone")
    before = to_prove(runtime, here, SECTION)["commands"]["verify_before"]
    refused = capture(runtime, here, SECTION, says["sign_out"], "--before", ok=False)["error"]
    assert f"fails with {SECTION}'s change alone too, on the source of {git(repo, 'rev-parse', 'HEAD^')[:12]}" in refused
    assert capture(runtime, here, SECTION, says["sign"], "--before")["before"]["changed"][0] == SOURCES[SECTION]
    follow(runtime, before)


def test_a_failure_for_want_of_other_work_is_not_taken_for_one_before(tmp_path):
    """Until a record tells that a section's check failed before its change, only that change goes back."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    set_up(runtime, repo)
    write(repo, SECTION)
    commit(repo, "a change that the check does not notice")
    (repo / "other.py").write_text("other = 1\n")
    commit(repo, "what it does notice")
    assert capture(runtime, repo, SECTION, check("other.py"), "--before")["outcome"] == "passed"
    capture(runtime, repo, SECTION, check("other.py"))
    assert submit(runtime, repo, SECTION, ok=False)["error_code"] == "missing-red-run"


@pytest.mark.parametrize("lists", ["its own file", "the teammate's too"])
def test_a_teammates_change_is_captured_beside_a_section_recorded_here(tmp_path, lists):
    """Also where that one names a file of the change, which it did not touch."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    make_independent(repo)
    commit(repo, "neither waits for the other")
    set_up(runtime, repo)
    write(repo, SECTION)
    commit(repo, "a teammate's change")
    capture(runtime, repo, SECOND, check(SOURCES[SECOND]), ok=False)
    write(repo, SECOND)
    capture(runtime, repo, SECOND, check(SOURCES[SECOND]))
    submit(runtime, repo, SECOND, *(("--file", SOURCES[SECTION]) if lists == "the teammate's too" else ()))
    commit(repo, "build the second")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), "--before", "HEAD~2")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION)


@pytest.mark.skipif(sys.platform == "win32", reason="needs links, which Windows gives only to some users")
def test_a_baseline_leaves_installed_packages_alone(tmp_path):
    """A link in a protected folder leads out of the copy: neither the control nor the modes tried reach through it."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND, section_1="\n" + declared_pair().replace('"source.py"', '"lib"'))
    (repo / "lib").mkdir()
    (repo / "lib/source.py").write_text("value = 1\n")
    (repo / "callers.py").write_text("import sys\nsys.path.insert(0, 'lib')\nimport source\nassert source.value\n")
    (repo / ".gitignore").write_text("node_modules/\n")
    commit(repo, "callers")
    set_up(runtime, repo)
    (repo / "lib/source.py").write_text("value = 2\n")
    commit(repo, "change the source")
    here = checkout(repo, "clone")
    tool = here / "lib/node_modules/tool/cli.js"
    tool.parent.mkdir(parents=True)
    tool.write_text("tool\n")
    (here / "lib/node_modules/.bin").mkdir()
    (here / "lib/node_modules/.bin/tool").symlink_to("../tool/cli.js")
    (here / "lib/link.js").symlink_to(tool)

    def seen() -> list:
        return [(path.name, path.stat().st_mode, path.stat().st_mtime_ns) for path in (tool, tool.parent, tool.parent.parent)]

    commit(here, "a link")
    before = seen()
    set_up(runtime, here, "--section", SECTION)
    capture(runtime, here, SECTION, PRESERVED, "--stage", "baseline", "--before", "HEAD", ok=False)
    capture(runtime, here, SECTION, PRESERVED, "--stage", "baseline", "--before")
    assert seen() == before and tool.read_text() == "tool\n"


def test_a_moved_file_goes_back_to_its_old_place(tmp_path):
    """Else the check of a refactor would fail on the source before it."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    (repo / "src").mkdir()
    (repo / "src/old.py").write_text("value = 1\n" * 60)
    commit(repo, "the source to move")
    set_up(runtime, repo)
    argv = [sys.executable, "-c", "import glob, sys; sys.exit(not any('value' in open(name).read() for name in glob.glob('src/*.py')))"]
    (repo / "src/old.py").rename(repo / SOURCES[SECTION])  # Git sees that one is gone, not where it went.
    result = capture(runtime, repo, SECTION, argv, "--before")
    assert (result["outcome"], result["before"]["changed"]) == ("passed", [SOURCES[SECTION], "src/old.py"])
    git(repo, "add", "-A")
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION, "--red-waiver", "refactor", "Only moves the file")
    commit(repo, "move it")
    here = checkout(repo, "clone")
    result = follow(runtime, to_prove(runtime, here, SECTION)["commands"]["verify_before"])
    assert (result["outcome"], result["before"]["changed"]) == ("passed", [SOURCES[SECTION], "src/old.py"])
    (repo / "src/new.py").write_text("newer = 1\n" * 60)
    commit(repo, "more to move")
    (repo / "src/new.py").replace(repo / SOURCES[SECTION])  # Over another file, and without telling Git.
    result = capture(runtime, repo, SECTION, [*argv[:2], argv[2].replace("value", "newer")], "--before", "HEAD")
    assert (result["outcome"], result["before"]["changed"]) == ("passed", [SOURCES[SECTION], "src/new.py"])


@pytest.mark.parametrize("kept", [True, False])
def test_a_submodule_does_not_go_back(tmp_path, kept):
    """A copy cannot hold another commit of it: one that moved on stays as it is, and a removed one is left to the agent."""
    runtime, local = forge(), ("-c", "protocol.file.allow=always")
    library = new_repository(tmp_path / "library")
    commit(library)
    repo = unit_repo(tmp_path, SECTION)
    git(repo, *local, "submodule", "add", "-q", str(library), "vendor")
    commit(repo, "a library")
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo, SECTION)
    if kept:
        commit(library, "a newer library")
        git(repo / "vendor", *local, "pull", "-q")
    else:
        git(repo, "rm", "-q", "vendor")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION, "--file", "vendor")
    commit(repo, "build")
    here = checkout(repo, "clone")
    git(here, *local, "submodule", "update", "--init", "-q")
    result = follow(runtime, to_prove(runtime, here, SECTION)["commands"]["verify_before"], ok=kept)
    if kept:
        assert result["before"]["changed"] == [SOURCES[SECTION]]
    else:
        assert "A copy cannot hold the earlier source (Submodule left out of the base copy: vendor)" in result["error"]


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX permissions that bind the caller")
def test_what_a_copy_cannot_hold_stops_no_other_check(tmp_path, monkeypatch):
    """As a folder where a database keeps its files, a large one, or the one that holds the copies. A check that needs one is told."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    (repo / ".gitignore").write_text("data/\nlarge/\nlarge.bin\nscratch/\nsecret.key\n.venv/\n")
    (repo / ".env").write_text("KEY=1\n")
    commit(repo, "ignore local files")
    set_up(runtime, repo)
    build(runtime, repo, SECTION)
    commit(repo, "build")
    here = checkout(repo, "clone")
    before = to_prove(runtime, here, SECTION)["commands"]["verify_before"]
    for name, size in (("large", 2 << 20), ("scratch", 1)):
        (here / name).mkdir()
        (here / name / "file").write_bytes(b" " * size)
    shutil.copy2(here / "large/file", here / "large.bin")
    (here / ".env").unlink()
    (here / "secret.key").touch(mode=0)
    (here / "data").mkdir(mode=0)
    monkeypatch.setattr(runtime.project_copy, "IGNORED_COPY_BYTES", 1 << 20)
    monkeypatch.setattr(tempfile, "tempdir", str(here / "scratch"))
    try:
        assert follow(runtime, before)["before"]["changed"] == [SOURCES[SECTION]], "local settings are not the section's"
        refused = capture(runtime, here, SECTION, check(SOURCES[SECTION], "scratch/file"), "--before", ok=False)
    finally:
        (here / "data").chmod(0o700)
    assert re.search(r"cannot be read: large\.bin, secret\.key: .*, data/, large/, scratch/\. If the check needs one", refused["error"])
    monkeypatch.undo()
    (here / ".venv").mkdir()
    argv = [sys.executable, "-c", "import os, sys; sys.exit(0 if os.path.isdir('.venv') else 127)"]
    assert "A copy holds no .git, cache or virtual environment" in capture(runtime, here, SECTION, argv, "--before", ok=False)["error"]
    assert [path.name for path in (here / "scratch").iterdir()] == ["file"]


def forget_start(repo: Path) -> None:
    """The commit that the plan started from is gone, as after a squash."""
    path = repo / RECORDS / "zagrosi_implement_config.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "base_commit": "1" * 40}))


def test_a_begun_change_is_not_guessed_where_nothing_tells_the_start(tmp_path):
    runtime = forge()
    repo = shared_repo(tmp_path)
    keep_records_out(repo)
    set_up(runtime, repo)
    forget_start(repo)
    add(repo, "two")
    commit(repo, "the second, not recorded yet")
    assert "changed nothing yet" in capture(runtime, repo, SECOND, says("two"), "--before", ok=False)["error"]
    assert capture(runtime, repo, SECOND, says("two"), "--before", "HEAD^")["outcome"] == "failed"


@pytest.mark.parametrize("section", [SECTION, SECOND])
def test_a_shallow_clone_says_how_to_get_its_history(tmp_path, section):
    """Its one commit looks as if it had brought everything."""
    runtime = forge()
    repo = shared_repo(tmp_path)
    set_up(runtime, repo)
    built(runtime, repo, SECTION, "one")
    commit(repo, "the first")
    add(repo, "two")
    commit(repo, "the second, not recorded yet")
    here = tmp_path / "shallow"
    git(tmp_path, "clone", "-q", "-c", "core.autocrlf=false", "-c", "core.longpaths=true", "--depth", "1", repo.as_uri(), str(here))
    argv = says("one") if section == SECTION else says("one", "two")
    assert "run git fetch --unshallow" in capture(runtime, here, section, argv, "--before", ok=False)["error"]
    git(here, "fetch", "-q", "--unshallow")
    assert capture(runtime, here, section, argv, "--before")["outcome"] == "failed"


@pytest.mark.parametrize("recorded", [True, False])
def test_a_squashed_history_still_shows_the_source_before(tmp_path, recorded):
    """The commit the plan started from is gone, so the files as recorded, or the plan's own records, tell. A section without a
    record is found too."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    write(repo, SECTION)
    commit(repo, "the source is older than the plan")
    start = git(repo, "rev-parse", "HEAD")
    set_up(runtime, repo)
    argv = [sys.executable, "-c", f"import sys; sys.exit('sign_in' not in open('{SOURCES[SECTION]}').read())"]
    capture(runtime, repo, SECTION, argv, ok=False)
    (repo / SOURCES[SECTION]).write_text("sign_in = 1\n")
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION)
    forget_start(repo)
    write(repo, SECOND)
    commit(repo, "squash")
    assert capture(runtime, repo, SECOND, check(SOURCES[SECOND]), "--before")["before"]["commit"] == start
    capture(runtime, repo, SECOND, check(SOURCES[SECOND]))
    submit(runtime, repo, SECOND)
    if not recorded:
        (repo / SOURCES[SECTION]).write_text("sign_in = 2\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--amend", "-m", "squash")
    entry = to_prove(runtime, checkout(repo, "clone"), SECTION)
    assert follow(runtime, entry["commands"]["verify_before"])["before"]["commit"] == start


def test_a_failure_for_want_of_a_dependency_shows_nothing(tmp_path):
    """As right after a checkout: neither here nor in a copy does it stand for the failure before the change."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    (repo / ".gitignore").write_text("vendor/\n")
    commit(repo, "ignore dependencies")
    set_up(runtime, repo)
    argv = check(SOURCES[SECTION], "vendor/lib")
    capture(runtime, repo, SECTION, argv, ok=False)
    write(repo, SECTION)
    (repo / "vendor").mkdir()
    (repo / "vendor/lib").write_text("lib\n")
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION)
    (repo / SOURCES[SECTION]).write_text("# polished since it was recorded\n")
    build(runtime, repo, SECOND)
    commit(repo, "build")
    here = checkout(repo, "worktree")
    before = to_prove(runtime, here, SECTION)["commands"]["verify_before"]
    capture(runtime, here, SECTION, argv, ok=False)
    refused = follow(runtime, before, ok=False)
    assert "does not pass in a copy of this checkout as it is" in refused["error"] and refused["exit_code"] == 1
    assert "with --before" in call(runtime, here, "status")["next_action"]
    shutil.copytree(repo / "vendor", here / "vendor")
    capture(runtime, here, SECTION, argv)
    assert submit(runtime, here, SECTION, ok=False)["error_code"] == "missing-red-run"
    (here / SOURCES[SECTION]).write_text("# polished\n")
    assert "with --before" in call(runtime, here, "status")["next_action"], "nor once the source changed again"
    other = check("vendor/lib", SOURCES[SECTION])
    capture(runtime, here, SECTION, other, "--before")
    assert call(runtime, here, "next-section")["commands"]["verify_section"][-len(other):] == other
    capture(runtime, here, SECTION, other)
    submit(runtime, here, SECTION)


def test_a_check_that_passes_without_the_change_proves_nothing(tmp_path, monkeypatch):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, SECOND)
    here = checkout(repo, "clone")
    to_prove(runtime, here, SECTION)
    refused = capture(runtime, here, SECTION, check("source.py"), "--before", ok=False)
    assert f"gives no failure of its own without {SECTION}'s change" in refused["error"] and refused["outcome"] == "passed"
    assert "nowhere names no commit here" in capture(runtime, here, SECTION, check(SOURCES[SECTION]), "--before", "nowhere",
                                                     ok=False)["error"]
    assert "goes with no option" in capture(runtime, here, SECTION, PRESERVED, "--stage", "candidate", "--before", ok=False)["error"]
    monkeypatch.setenv("EDITED", str(here / "source.py")[::-1])  # A path that nothing leads into the copy.
    edits = [sys.executable, "-c", f"import os, sys; open(os.environ['EDITED'][::-1], 'a').write('#'); "
             f"sys.exit(not os.path.isfile('{SOURCES[SECTION]}'))"]
    assert "changed while the check ran" in capture(runtime, here, SECTION, edits, "--before", ok=False)["error"]
    assert "with --before" in call(runtime, here, "status")["next_action"]


def test_a_run_for_the_first_checkout_proves_nothing_here(tmp_path):
    """Up to 0.10.0, status returned such runs: saved with the plan here, for the target there."""
    runtime = forge()
    repo = started(runtime, tmp_path, sections=(SECTION,))
    here = checkout(repo, "worktree")
    capture(runtime, here, SECTION, check(SOURCES[SECTION]), "--target-dir", str(repo), ok=False)
    assert call(runtime, here, "status")["next_action"].startswith(f"implement {SECTION}: capture its check failing first")
    write(here, SECTION)
    capture(runtime, here, SECTION, check(SOURCES[SECTION]))
    refused = submit(runtime, here, SECTION, ok=False)
    assert refused["error_code"] == "missing-red-run" and f"it ran in {repo}" in refused["error"]
    (here / SOURCES[SECTION]).unlink()
    build(runtime, here, SECTION)
    finish(runtime, here, SECTION)
    commit(here, "finish")
    statement = json.loads(Path(call(runtime, here, "attest-build")["statement_path"]).read_text())
    assert len(statement["predicate"]["sections"][SECTION]["red"]) == 1, "the other tree's run is no evidence"


def test_a_plan_set_up_here_for_the_first_checkout_says_how_to_go_on(tmp_path):
    """Up to 0.10.0, a setup in the next checkout kept the target of the first and anchored pairs there."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND, section_2="\n" + declared_pair())
    (repo / "callers.py").write_text("import source\nassert source.value\n")
    commit(repo, "callers")
    set_up(runtime, repo)
    build(runtime, repo, SECTION)
    commit(repo, "build")
    here = checkout(repo, "worktree")
    call(runtime, here, "implement-setup", "--target-dir", str(repo), "--flight", "off")
    capture(runtime, here, SECOND, PRESERVED, "--stage", "baseline", "--allowance-seconds", "600")
    entry = call(runtime, here, "next-section")
    assert targets(entry) == {str(repo)} and "carried_sections" not in entry
    warning, = call(runtime, here, "status")["warnings"]
    assert entry["warnings"] == [warning] and "another checkout that holds the plan too" in warning
    entry = follow(runtime, shlex.split(warning.partition(", run ")[2]))
    assert targets(entry) == {str(here)} and "another checkout that holds" not in json.dumps(entry["warnings"])
    assert (entry["next_section"], entry["carried_sections"]) == (SECOND, {SECTION: str(repo / UNIT)})
    assert entry["compatibility"]["stage"] == "baseline", "the one captured there does not count"
    path = here / RECORDS / "zagrosi_implement_state.json"
    saved = json.loads(path.read_text())
    saved["completed_sections"][SECTION]["verification_result"]["snapshot"]["planning_dir"] = str(here / UNIT)
    path.write_text(json.dumps(saved))
    assert call(runtime, here, "status")["carried_sections"] == {SECTION: str(repo)}, "saved here, but it ran there"
    assert capture(runtime, here, SECOND, PRESERVED, "--stage", "baseline")["allowance"]["limit_seconds"] == 600


def test_a_setup_for_another_target_takes_nothing_over(tmp_path):
    """Both packages hold the same names, so only the place tells them apart."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    for name in ("web", "api"):
        (repo / "apps" / name / "src").mkdir(parents=True)
        (repo / "apps" / name / SOURCES[SECTION]).write_text("start = 1\n")
    commit(repo, "packages")
    call(runtime, repo, "implement-setup", "--target-dir", str(repo / "apps/web"), "--flight", "off")
    capture(runtime, repo, SECTION, check("src/new.py"), ok=False)
    (repo / "apps/web/src/new.py").write_text("new = 1\n")
    capture(runtime, repo, SECTION, check("src/new.py"))
    submit(runtime, repo, SECTION)
    commit(repo, "build")
    here = checkout(repo, "clone")
    entry = call(runtime, here, "implement-setup", "--target-dir", str(here / "apps/api"), "--flight", "off")
    assert entry["next_section"] == SECTION and "carried_sections" not in entry
    entry = call(runtime, here, "implement-setup", "--target-dir", str(here / "apps/web"), "--flight", "off")
    assert (entry["next_section"], list(entry["carried_sections"])) == (SECOND, [SECTION])


def test_plan_and_code_that_were_both_cloned_go_on(tmp_path):
    """Each has a repository of its own, so only a setup tells where the code is now, and its files that it is the same."""
    runtime = forge()
    repo, app = unit_repo(tmp_path, SECTION, SECOND), new_repository(tmp_path / "app")
    call(runtime, repo, "implement-setup", "--target-dir", str(app), "--flight", "off")
    argv = check(str(app / SOURCES[SECTION]))
    capture(runtime, repo, SECTION, argv, ok=False)
    write(app, SECTION)
    capture(runtime, repo, SECTION, argv)
    submit(runtime, repo, SECTION)
    commit(repo, "build")
    commit(app, "build")
    here, code = checkout(repo, "clone"), tmp_path / "code"
    git(app, "clone", "-q", str(app), str(code))
    there = checkout(repo, "worktree")
    entry = call(runtime, there, "implement-setup", "--target-dir", str(new_repository(tmp_path / "other")), "--flight", "off")
    assert "carried_sections" not in entry, "it holds none of the files"
    git(repo, "worktree", "remove", "--force", str(there))
    for gone in (repo, app):
        gone.rename(tmp_path / f"{gone.name}-gone")
    assert "--target-dir '<target>'" in call(runtime, here, "status")["next_action"]
    entry = call(runtime, here, "implement-setup", "--target-dir", str(code), "--flight", "off")
    assert (entry["next_section"], entry["carried_sections"]) == (SECOND, {SECTION: str(repo / UNIT)})
    assert targets(call(runtime, here, "next-section")) == {str(code)}
    listed = run(runtime, "project-reverify", "--planning-dir", str(here / "project"), "--unit", AUTH, "--section", SECTION)[1]
    assert [run["checks"] for run in listed["runs"]] == [[check(str(code / SOURCES[SECTION]))]]
    build(runtime, here, SECOND, code)
    entry = call(runtime, here, "next-section")
    assert entry["commands"]["verify_section"][-1] == str(code / SOURCES[SECTION])
    follow(runtime, entry["commands"]["verify_before"])


@pytest.mark.parametrize("how", ["moved", "removed"])
@pytest.mark.parametrize("squashed", [True, False])
def test_a_file_that_a_later_section_moved_or_removed_is_not_missed(tmp_path, how, squashed):
    """Also where no commit holds it."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND)
    start = git(repo, "rev-parse", "HEAD")
    set_up(runtime, repo)
    build(runtime, repo, SECTION)
    commit(repo, "build the first")
    argv = [sys.executable, "-c", f"import os, sys; sys.exit(os.path.exists('{SOURCES[SECTION]}'))"]
    capture(runtime, repo, SECOND, argv, ok=False)
    if how == "moved":
        (repo / "lib").mkdir()
        (repo / SOURCES[SECTION]).rename(repo / "lib/auth.py")
    else:
        (repo / SOURCES[SECTION]).unlink()
    capture(runtime, repo, SECOND, argv)
    submit(runtime, repo, SECOND, "--file", "lib/auth.py" if how == "moved" else SOURCES[SECTION])
    if squashed:
        git(repo, "reset", "-q", "--soft", start)
    commit(repo, "build the second")
    assert list(call(runtime, checkout(repo, "clone"), "status")["carried_sections"]) == [SECTION, SECOND]


@pytest.mark.parametrize("committed", [True, False])
@pytest.mark.parametrize("how", ["moved", "removed"])
def test_a_file_that_came_along_may_be_moved_or_removed_here(tmp_path, how, committed):
    """The carried section added it. The next one goes on although nothing of that is left but the history."""
    runtime = forge()
    repo = shared_repo(tmp_path, SOURCES[SECOND])
    set_up(runtime, repo)
    built(runtime, repo, SECTION, "one")
    commit(repo, "the first adds a file")
    here = checkout(repo, "clone")
    set_up(runtime, here)
    gone = [sys.executable, "-c", f"import os, sys; sys.exit(os.path.exists({SOURCES[SECTION]!r}))"]
    capture(runtime, here, SECOND, gone, ok=False)
    git(here, *(("mv", SOURCES[SECTION], SOURCES[SECOND]) if how == "moved" else ("rm", "-q", SOURCES[SECTION])))
    if committed:
        commit(here, "the second, not recorded yet")
    assert list(call(runtime, here, "status")["carried_sections"]) == [SECTION]
    capture(runtime, here, SECOND, gone)
    submit(runtime, here, SECOND, "--file", SOURCES[SECTION])
    assert call(runtime, here, "status")["remaining_sections"] == [SECTION]


def test_a_pair_is_proven_with_its_checks_as_they_were(tmp_path):
    """A later section changed the callers, which no longer fit the source the pair protected."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=True)
    older = git(repo, "rev-parse", "HEAD")
    capture(runtime, repo, SECOND, check(SOURCES[SECOND]), ok=False)
    write(repo, SECOND)
    (repo / "callers.py").write_text("import source\nassert source.value == 2\n")
    capture(runtime, repo, SECOND, check(SOURCES[SECOND]))
    submit(runtime, repo, SECOND, "--file", "callers.py")
    commit(repo, "build the second")
    here = checkout(repo, "clone")
    entry = to_prove(runtime, here, SECTION)
    assert "callers.py changed since: if the baseline fails with that, save any edits of your own there" in entry["next_action"]
    baseline = entry["commands"]["verify_baseline"]
    follow(runtime, baseline, ok=False)
    git(here, "checkout", "-q", older, "--", "callers.py")
    follow(runtime, baseline)
    action = call(runtime, here, "status")["next_action"]
    assert "changed since" not in action and "record it, then restore callers.py, which is as it was then" in action
    for command in ("verify_before", "verify_candidate", "verify_section"):
        follow(runtime, call(runtime, here, "next-section")["commands"][command])
    submit(runtime, here, SECTION, "--file", "source.py")
    git(here, "checkout", "-q", "HEAD", "--", "callers.py")
    assert list(call(runtime, here, "status")["carried_sections"]) == [SECOND]


def test_a_check_file_that_was_never_committed_is_no_older_one(tmp_path):
    """The plan moved within its checkout, so its sections are proven again there, beside edits of the user's own."""
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=False)
    (repo / "callers.py").write_text("import source\nassert source.value == source.value\n")
    capture(runtime, repo, SECTION, PRESERVED, "--stage", "baseline")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo, SECTION)
    capture(runtime, repo, SECTION, PRESERVED, "--stage", "candidate")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION)
    build(runtime, repo, SECOND)
    (repo / "project").rename(repo / "plans")
    code, entry = run(runtime, "implement-setup", "--sections-dir", str(repo / "plans" / AUTH / "sections"), "--target-dir", str(repo),
                      "--section", SECTION, "--flight", "off")
    assert code == 0 and "with --before" in entry["next_action"] and "restore" not in entry["next_action"], entry


def test_the_origin_of_a_pair_tells_which_commit_holds_it(tmp_path):
    """An earlier section changed the same source, and no commit holds this one's files just as they were recorded."""
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION, SECOND, section_2="\n" + declared_pair())
    (repo / "callers.py").write_text("import source\nassert source.value\n")
    commit(repo, "callers")
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo, SECTION)
    (repo / "source.py").write_text("value = 2\n")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION, "--file", "source.py")
    commit(repo, "build the first")
    set_up(runtime, repo, "--section", SECOND)
    (repo / "source.py").write_text("value = 3\n")
    capture(runtime, repo, SECOND, PRESERVED, "--stage", "baseline", "--before")  # As it is committed here.
    capture(runtime, repo, SECOND, check(SOURCES[SECOND]), ok=False)
    write(repo, SECOND)
    capture(runtime, repo, SECOND, PRESERVED, "--stage", "candidate")
    capture(runtime, repo, SECOND, check(SOURCES[SECOND]))
    submit(runtime, repo, SECOND, "--file", "source.py")
    (repo / SOURCES[SECOND]).write_text("# polished since\n")
    commit(repo, "build the second")
    here = checkout(repo, "clone")
    entry = set_up(runtime, here, "--section", SECOND)
    follow(runtime, entry["commands"]["verify_baseline"])
    pair = json.loads((here / RECORDS / f"verification/{SECOND}-compatibility.json").read_text())
    assert pair["baseline"]["before"]["commit"] == git(repo, "rev-parse", "HEAD^")


def test_a_section_with_a_journey_is_proven_here(tmp_path):
    """Its journey runs again here, before the check that the record takes."""
    runtime = forge()
    argv = [sys.executable, "-c", "import sys; print(sys.argv[1])", "test_session"]
    journey = {"id": "session", "requirement": "REQ-001", "actor": "member", "starting_state": "A signed-out member",
               "action": "Sign in", "expected": "The member is signed in", "check": "test_session", "argv": argv}
    repo = unit_repo(tmp_path, SECTION, SECOND,
                     section_1=f"\n## Acceptance journeys\n\n```json\n{json.dumps([journey])}\n```\n")
    set_up(runtime, repo)
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]), ok=False)
    write(repo, SECTION)
    capture(runtime, repo, SECTION, argv, "--journey", "session")
    capture(runtime, repo, SECTION, check(SOURCES[SECTION]))
    submit(runtime, repo, SECTION)
    build(runtime, repo, SECOND)
    commit(repo, "build")
    here = checkout(repo, "clone")
    follow(runtime, to_prove(runtime, here, SECTION)["commands"]["verify_before"])
    assert ": capture each acceptance journey, capture its check passing," in call(runtime, here, "status")["next_action"]
    capture(runtime, here, SECTION, argv, "--journey", "session")
    status = call(runtime, here, "status")
    assert list(status["carried_sections"]) == [SECTION, SECOND] and "capture its check passing" in status["next_action"]
    assert [row["state"] for row in ledger(runtime, here / "project")[1]["REQ-001"]["sections"]] == ["verified", "verified"]
    capture(runtime, here, SECTION, check(SOURCES[SECTION]))
    submit(runtime, here, SECTION)
    capture(runtime, repo, SECTION, argv, "--journey", "session")
    commit(repo, "run it again")
    status = call(runtime, checkout(repo, "worktree"), "status")
    assert "carried_sections" not in status, "nor does the record hold where it was made"


def test_a_bug_found_in_the_first_checkout_is_fixed_here(tmp_path):
    """Its case goes on, but a fix still needs its check failing here first."""
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION)
    argv = [sys.executable, "-c", "import sys; sys.exit('fixed' not in open('source.py').read())"]
    call(runtime, repo, "debug-record", "--symptom", "It fails", "--", *argv)
    call(runtime, repo, "debug-record", "--hypothesis", "The word is missing", "--falsifier", "It is there")
    call(runtime, repo, "debug-record", "--evidence", "It is", "--about", "H1", "--verdict", "supports", "--", *argv)
    call(runtime, repo, "debug-record", "--cause", "The word is missing", "--cites", "E1")
    commit(repo, "an open case")
    here = checkout(repo, "worktree")
    assert call(runtime, here, "status")["debug"]["symptom"]["run"]["elsewhere"] and "elsewhere" not in json.dumps(
        call(runtime, repo, "status")["debug"])
    fix = ("--fix", "Add the word", "--req", "REQ-001", "--", *argv)
    assert "Capture the check failing first" in call(runtime, here, "debug-record", *fix, ok=False)["error"]
    call(runtime, here, "debug-record", "--evidence", "It fails here too", "--", *argv)
    (here / "source.py").write_text("value = 1  # fixed\n")
    assert call(runtime, here, "debug-record", *fix)["entry"]["outcome"] == "passed"
    wider = [sys.executable, "-c", "import sys; sys.exit('wide' not in open('source.py').read())"]
    call(runtime, here, "debug-record", "--fix", "It broke a wider check", "--failed")
    call(runtime, here, "debug-record", "--evidence", "A wider check fails", "--", *wider)
    commit(here, "one word")
    there = checkout(here, "clone")
    set_up(runtime, there)
    (there / "source.py").write_text("value = 1  # fixed, wide\n")
    call(runtime, there, "debug-record", "--evidence", "The reproduction passes", "--", *argv)
    commit(there, "both words")
    git(here, "pull", "-q", str(there), "HEAD")
    late = ("--fix", "Add both words", "--req", "REQ-001", "--", *wider)
    assert "Capture the reproduction after the fix" in call(runtime, here, "debug-record", *late, ok=False)["error"]


def test_evidence_that_names_no_folder_is_carried_past_a_setup(tmp_path):
    """Up to 0.9.17, evidence given by hand named only the target it was recorded for."""
    runtime = forge()
    repo = started(runtime, tmp_path)
    write(repo, SECTION)
    confirm(runtime, repo, SECTION)
    path = repo / RECORDS / "zagrosi_implement_state.json"
    saved = json.loads(path.read_text())
    del saved["completed_sections"][SECTION]["verification_result"]["planning_dir"]
    path.write_text(json.dumps(saved))
    commit(repo, "build")
    here = checkout(repo, "clone")
    for _ in range(2):
        assert call(runtime, here, "status")["carried_sections"] == {SECTION: str(repo / UNIT)}
        set_up(runtime, here)


def test_damaged_evidence_of_another_checkout_is_captured_anew(tmp_path):
    runtime = forge()
    repo = pair_repo(runtime, tmp_path, recorded=True)
    build(runtime, repo, SECOND)
    commit(repo, "build the second")
    here = checkout(repo, "clone")
    pair, saved = (here / RECORDS / name for name in (f"verification/{SECTION}-compatibility.json", "zagrosi_implement_state.json"))
    for damage in ({"declaration": {}}, {"baseline": {**json.loads(pair.read_text())["baseline"], "snapshot": {"version": 1}}, "section": None}):
        damaged = {key: value for key, value in {**json.loads(pair.read_text()), **damage}.items() if value is not None}
        pair.write_text(json.dumps(damaged))
        assert f"{SECTION} was recorded in" in call(runtime, here, "status")["next_action"]
    damaged = json.loads(saved.read_text())
    damaged["completed_sections"][SECTION]["input_snapshot"]["code"]["source.py"] = {"x": 1}
    saved.write_text(json.dumps(damaged))
    call(runtime, here, "status")
    assert "gives no failure" in capture(runtime, here, SECTION, PRESERVED, "--before", ok=False)["error"]


def test_a_record_whose_postflight_failed_elsewhere_needs_runs_made_here(tmp_path):
    runtime = forge()
    repo = started(runtime, tmp_path, SECTION, SECOND)
    path = repo / RECORDS / "zagrosi_implement_state.json"
    saved = json.loads(path.read_text())
    record = saved["completed_sections"].pop(SECOND)
    saved["pending_sections"] = {SECOND: {**record, "failed_postflight": {"success": False, "blocking_gates": ["lint-plan"]}}}
    path.write_text(json.dumps(saved))
    commit(repo, "the second waits")
    assert "do not count here" not in call(runtime, repo, "status")["next_action"]
    assert "do not count here" in call(runtime, checkout(repo, "clone"), "status")["next_action"]


def test_a_plan_that_left_its_package_keeps_its_target(tmp_path):
    """Nothing tells from the plan's new place, but the target never left this checkout."""
    runtime = forge()
    repo, _ = project_repo(tmp_path)
    (repo / "apps/web").mkdir(parents=True)
    (repo / "project").rename(repo / "apps/web/project")
    unit = plan_auth(repo, repo / "apps/web/project")
    code, result = run(runtime, "implement-setup", "--sections-dir", str(unit / "sections"), "--target-dir",
                       str(repo / "apps/web"), "--flight", "off")
    assert code == 0, result
    (repo / "apps/web/project").rename(repo / "project")
    assert targets(call(runtime, repo, "next-section")) == {str(repo / "apps/web")}


def test_a_clone_without_the_sealed_tests_says_how_to_get_them(tmp_path):
    runtime = forge()
    repo = unit_repo(tmp_path, SECTION)
    staged = tmp_path / "staged/tests/sealed"
    staged.mkdir(parents=True)
    (staged / "test_acceptance.py").write_text(
        "import unittest\n\n\nclass Acceptance(unittest.TestCase):\n"
        "    def test_edges(self):  # nicodeen-req: REQ-001\n        self.assertTrue(True)\n")
    code, sealed = run(runtime, "sealed-tests", "seal", "--planning-dir", str(repo / UNIT), "--target-dir", str(repo),
                       "--from", str(tmp_path / "staged"), "--author", "codex:test-model", "--", sys.executable, "-m",
                       "unittest", "discover", "-s", "tests/sealed")
    assert code == 0, sealed
    set_up(runtime, repo)
    commit(repo, "seal")
    here = checkout(repo, "clone")
    hint = re.search(r"git fetch origin refs/\S+:refs/\S+?(?=,)", json.dumps(call(runtime, here, "status")))
    assert hint is not None
    git(here, *shlex.split(hint[0])[1:])
    assert call(runtime, here, "status")["next_section"] == SECTION
