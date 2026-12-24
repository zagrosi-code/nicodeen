"""What a run leaves on its branch: only proven work is committed, and the rest is set aside so that it can come back."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path
import shlex
import shutil

import pytest

from attestation_support import commit, git, run
from test_answers import answer
from test_overnight_run import AUTH, BILLING, REPORTS, Night
from test_overnight_units import blocks
from test_project_ledger import SECTION, plan_auth, record

SECOND = "section-02-tokens"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def night(tmp_path, monkeypatch):
    return Night(tmp_path, monkeypatch)


def two_sections(night, owns: str = "src/auth.py"):
    """A plan of two sections for the first unit, the first of which owns this path."""
    night.unit = plan_auth(night.root, night.project, SECOND)
    first = night.unit / "sections" / f"{SECTION}.md"
    first.write_text(first.read_text(encoding="utf-8").replace("src/auth.py\n", f"{owns}\n", 1), encoding="utf-8")
    code, said = run(night.runtime, "implement-setup", "--sections-dir", str(night.unit / "sections"), "--target-dir", str(night.root),
                     "--flight", "off")
    assert code == 0, said
    commit(night.root, "Set up")


def test_a_proven_file_that_another_section_broke_is_no_longer_proven(night):
    two_sections(night)

    def proves_one_and_breaks_it_with_the_other():
        record(night.runtime, night.root, night.unit)
        commit(night.root, "feat: section 1, proven")
        write(night.root / "src/auth.py", "def sign_in(:\n    HALF DONE\n")
        blocks(night, section=SECOND)()

    night.go(proves_one_and_breaks_it_with_the_other, night.build(BILLING, REPORTS))
    assert "HALF DONE" not in git(night.root, "show", "HEAD:src/auth.py")
    assert night.state()["aside"][AUTH][0]["files"] == ["src/auth.py"]


def test_a_proven_folder_covers_its_files_whichever_unit_waits(night):
    two_sections(night, owns="src")

    def proves_one_and_blocks_the_other():
        record(night.runtime, night.root, night.unit)
        write(night.root / "tests/test_tokens.py", "def test_tokens():\n    assert False\n")
        blocks(night, section=SECOND)()

    night.go(proves_one_and_blocks_the_other, night.build(BILLING, REPORTS))
    assert "src/auth.py" in git(night.root, "ls-files") and "tests/test_tokens.py" not in git(night.root, "ls-files")


def test_files_brought_back_leave_what_was_built_there_since(night):
    write(night.root / "routes.py", "ROUTES = []\n")
    commit(night.root, "Routes")

    def stuck():
        write(night.root / "routes.py", "ROUTES = ['sign-in, half done']\n")
        write(night.root / "half.py", "HALF = True\n")

    def reports():
        write(night.root / "routes.py", "ROUTES = ['reports, proven']\n")
        return night.build(REPORTS)()

    _, rounds = night.go(stuck, reports)
    answer(rounds[0]["parked"], "a", path=night.project)
    commit(night.root, "Answer")

    def told():
        note, = (line for line in night.prompts[-1].splitlines() if "routes.py changed here since" in line)
        shown = run(night.runtime, *helper(note.partition("To see it: ")[2]))[1]
        assert "sign-in, half done" in str(shown)
        back, = (line for line in night.prompts[-1].splitlines() if "Bring it back" in line)
        assert run(night.runtime, *helper(back.partition("from it: ")[2]))[0] == 0
        assert (night.root / "half.py").exists() and "reports, proven" in (night.root / "routes.py").read_text(encoding="utf-8")
        return night.build(AUTH)()

    night.go(told, night.build(BILLING))


def helper(command: str) -> list[str]:
    words = shlex.split(command)
    return words[words.index("undo"):]


def test_files_set_aside_outlast_the_states_that_a_long_night_saves(night, monkeypatch):
    monkeypatch.setattr(night.runtime.undo_save, "KEEP", 3)

    def half():
        write(night.root / "half.py", "HALF = 'three hours of work'\n")

    def busy():
        for number in range(5):
            write(night.root / "work.py", f"N = {number}\n")
            night.runtime.undo_save.save(night.root, "command", f"rm {number}")
        (night.root / "work.py").unlink()
        return night.build(BILLING, REPORTS)()

    night.go(half, busy)
    states = run(night.runtime, "undo", "list", "--target-dir", str(night.root))[1]["states"]
    assert [state["label"] for state in states if state["kind"] == "aside"] == [f"what {AUTH} left unfinished"] and len(states) == 4
    store = night.runtime.undo_save.open_store(night.root)
    saved = night.runtime.undo_save.read_states(store)
    for state in saved["states"]:  # The user was away for a month.
        state["at"] = (datetime.fromisoformat(state["at"]) - timedelta(days=30)).isoformat()
    store.log.write_text(json.dumps(saved), encoding="utf-8")
    night.runtime.undo_save.save(night.root, "saved", "back again")
    back = night.runtime.overnight_tree.bring_back(night.root, night.state()["aside"][AUTH][0])
    assert run(night.runtime, *helper(back["command"]))[0] == 0 and (night.root / "half.py").exists()


def test_what_undo_cannot_keep_stays_where_it_is(night):
    def stuck():
        (night.root / "sample.bin").write_bytes(b"x" * (night.runtime.undo_scan.FILE_LIMIT + 1))

    night.go(stuck, night.build(BILLING, REPORTS))
    assert night.state()["aside"] == {} and (night.root / "sample.bin").exists()


def test_another_repository_in_the_checkout_stays_out_of_the_commits(night):
    def scaffolds():
        write(night.root / "app/main.py", "DONE = True\n")
        git(night.root / "app", "init", "-q")
        return night.build(AUTH, BILLING, REPORTS)()

    end, rounds = night.go(scaffolds)
    assert end.how == "complete" and "commit_error" not in rounds[0]
    assert git(night.root, "status", "--porcelain") == "?? app/" and f"src/{AUTH}.py" in git(night.root, "ls-files")


@pytest.mark.parametrize("before, after", [
    ({}, "staged-and-gone"), ({"tool": "#!/bin/sh\n"}, "file-to-folder"), ({"src/button.py": "OLD = True\n"}, "other-case")])
def test_every_change_can_be_set_aside(night, before, after):
    for name, text in before.items():
        write(night.root / name, text)
    commit(night.root, "Before")
    if after == "other-case" and not (night.root / "SRC").exists():
        pytest.skip("this disk tells upper and lower case apart")

    def stuck():
        if after == "staged-and-gone":
            write(night.root / "src/new/trial.py", "X = 1\n")
            git(night.root, "add", "src/new/trial.py")
            shutil.rmtree(night.root / "src")
        elif after == "file-to-folder":
            (night.root / "tool").unlink()
            write(night.root / "tool/main.py", "X = 1\n")
        else:
            git(night.root, "mv", "src/button.py", "src/Button.py")

    end, _ = night.go(stuck, night.build(BILLING, REPORTS))
    assert end.how == "waiting" and git(night.root, "status", "--porcelain") == ""
    assert {name: git(night.root, "show", f"HEAD:{name}") + "\n" for name in before} == before
    assert all((night.root / name).is_file() for name in before)


def test_a_folder_in_the_place_of_a_file_stays_where_git_ignores_something_in_it(night):
    write(night.root / "tool", "#!/bin/sh\n")
    write(night.root / ".gitignore", "*.lock\n*.db\n")
    commit(night.root, "Before")

    def stuck():
        (night.root / "tool").unlink()
        write(night.root / "tool/main.py", "X = 1\n")
        write(night.root / "tool/orders.db", "the only copy")

    assert night.go(stuck, night.build(BILLING, REPORTS))[0].how == "waiting"
    assert (night.root / "tool/orders.db").read_text(encoding="utf-8") == "the only copy" and not (night.root / "tool/main.py").exists()


def test_more_new_files_than_a_note_would_list_are_all_set_aside(night, monkeypatch):
    monkeypatch.setattr(night.runtime.handover, "MANY", 3)

    def many():
        for number in range(5):
            write(night.root / f"made/deep/f{number}.py", "HALF\n")

    night.go(many, night.build(BILLING, REPORTS))
    assert len(night.state()["aside"][AUTH][0]["files"]) == 5 and not (night.root / "made").exists()


def test_a_lock_that_git_left_behind_is_named(night, monkeypatch):
    tree = night.runtime.overnight_tree
    monkeypatch.setattr(tree, "WAIT", 0)
    assert tree.locked(night.root) is None
    (night.root / ".git/index.lock").touch()
    assert tree.locked(night.root).samefile(night.root / ".git/index.lock")
