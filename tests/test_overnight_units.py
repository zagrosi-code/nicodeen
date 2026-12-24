from __future__ import annotations

import shlex

import pytest

from attestation_support import commit, git, run
from test_answers import answer
from test_overnight_run import AUTH, BILLING, REPORTS, Night
from test_project_ledger import SECTION, capture, finish, plan_auth, record
from test_questions import ask


@pytest.fixture
def night(tmp_path, monkeypatch):
    """A night on whose first unit a plan is ready: one section whose check exits as a session says."""
    night = Night(tmp_path, monkeypatch)
    night.unit = plan_auth(night.root, night.project)
    code, said = run(night.runtime, "implement-setup", "--sections-dir", str(night.unit / "sections"), "--target-dir", str(night.root),
                     "--flight", "off")
    assert code == 0, said
    commit(night.root, "Set up")
    return night


def checks(night, *codes, **how):
    """A session that runs the section's check, which ends with each of these exit codes."""
    def session():
        for code in codes:
            capture(night.runtime, night.root, night.unit, code, "--section", SECTION)
        return how
    return session


def blocks(night, *before: str, section: str = SECTION):
    """A session that ends a section blocked, after the stages that lead there."""
    def session():
        for stage in (*before, "blocked"):
            why = ("--reason", "The signing key is missing.", "--requirement", "REQ-001") if stage == "blocked" else ()
            code, said = run(night.runtime, "implement-progress", "--planning-dir", str(night.unit), "--section", section,
                             "--stage", stage, *why)
            assert code == 0, said
    return session


def test_the_same_failure_in_two_sessions_leaves_the_unit_to_the_user(night):
    end, rounds = night.go(checks(night, 1, how="budget"), checks(night, 1, how="budget"), night.build(BILLING, REPORTS))
    assert end.how == "waiting" and "parked" not in rounds[0]
    asked = night.question(rounds[1]["parked"])["question"]
    assert "failed the same way in two sessions in a row: check exited 1" in asked
    assert "section-01-normalize last failed" in night.prompts[1] and "check exited 1" in night.prompts[1]


def test_a_check_that_fails_after_it_passed_on_the_same_files_leaves_the_unit_to_the_user(night):
    _, rounds = night.go(checks(night, 1, 0, how="budget"), checks(night, 1), night.build(BILLING, REPORTS))
    assert not rounds[0]["flips"] and "parked" not in rounds[0]  # What it needed may have been installed in between.
    assert rounds[1]["flips"] and "passed and then failed on the very same files" in night.question(rounds[1]["parked"])["question"]


def test_a_blocked_section_is_asked_about_and_a_ruling_that_did_not_help_again(night):
    end, rounds = night.go(blocks(night), night.build(BILLING, REPORTS))
    name = f"{AUTH}-01-normalize"
    assert end.how == "waiting" and rounds[0]["asked"] == [name]
    asked = night.question(name)
    assert asked["blocks"] == [f"{AUTH}/{SECTION}"] and "is blocked: The signing key is missing." in asked["question"]
    assert answer(name, "Use", "a", "test", "key.", path=night.project)[0] == 0
    commit(night.root, "Answer")
    end, rounds = night.go(blocks(night, "started"))
    assert "“Use a test key.”" in night.prompts[-1]
    assert end.how == "waiting" and night.question(name)["state"] == "open"


def test_what_a_blocked_section_left_does_not_fail_the_units_that_go_on(tmp_path, monkeypatch):
    night, second = Night(tmp_path, monkeypatch), "section-02-tokens"
    night.unit = plan_auth(night.root, night.project, second)
    code, said = run(night.runtime, "implement-setup", "--sections-dir", str(night.unit / "sections"), "--target-dir", str(night.root),
                     "--flight", "off")
    assert code == 0, said
    commit(night.root, "Set up")

    def proves_one_and_blocks_the_other():
        record(night.runtime, night.root, night.unit)
        (night.root / "tests/test_tokens.py").write_text("def test_tokens():\n    assert False\n", encoding="utf-8")
        blocks(night, section=second)()

    def billing():
        assert (night.root / "src/auth.py").exists() and not (night.root / "tests/test_tokens.py").exists()
        return night.build(BILLING, REPORTS)()

    end, rounds = night.go(proves_one_and_blocks_the_other, billing)
    assert end.how == "waiting" and rounds[0]["aside"]["files"] == ["tests/test_tokens.py"] and "parked" not in rounds[0]
    assert git(night.root, "show", "--format=", "--name-only", rounds[0]["to"], "--", "src", "tests").splitlines() == [
        "src/auth.py", "tests/test_auth.py"]
    assert answer(f"{AUTH}-02-tokens", "Tokens", "last", "a", "day.", path=night.project)[0] == 0
    commit(night.root, "Answer")

    def goes_on():
        note = next(line for line in night.prompts[-1].splitlines() if "is set aside" in line)
        helper = shlex.split(note.partition("from it: ")[2])
        assert run(night.runtime, *helper[helper.index("undo"):])[0] == 0
        assert (night.root / "tests/test_tokens.py").exists() and (night.root / f"src/{REPORTS}.py").exists()
        return {"how": "stopped"}

    night.go(goes_on)


def test_a_section_blocked_before_the_run_is_asked_about_and_the_rest_is_built(night):
    blocks(night)()
    commit(night.root, "Blocked")
    end, rounds = night.go(night.build(BILLING, REPORTS))
    assert end.how == "waiting" and [entry["unit"] for entry in rounds] == [BILLING]


def test_a_section_blocked_just_before_the_plan_ran_out_is_asked_about(night):
    def spent():
        blocks(night)()
        return {"how": "limit", "resets_at": night.now + 60}

    end, rounds = night.go(spent, night.build(BILLING, REPORTS))
    assert end.how == "waiting" and rounds[0]["asked"] == [f"{AUTH}-01-normalize"]


def test_a_unit_whose_suite_fails_names_the_check(night):
    record(night.runtime, night.root, night.unit)
    commit(night.root, "Record")

    def suite():
        capture(night.runtime, night.root, night.unit, 1)

    _, rounds = night.go(suite, night.build(BILLING, REPORTS))
    asked = night.question(rounds[0]["parked"])["question"]
    assert "nothing that the ledger counts changed" in asked and "fails: check exited 1" in asked


def test_each_session_can_take_one_step_only(tmp_path, monkeypatch):
    night = Night(tmp_path, monkeypatch, each="section")
    night.unit = night.project / AUTH

    def built():
        record(night.runtime, night.root, night.unit)

    def finished():
        finish(night.runtime, night.root, night.unit)

    end, rounds = night.go(lambda: plan_auth(night.root, night.project) and None, built, finished, night.build(BILLING, REPORTS))
    assert end.how == "complete" and [entry["state"] for entry in rounds] == ["planning", "finishing", "done", "done"]
    assert f"Take unit {AUTH} of the project in project one step further, then stop" in night.prompts[0]


def test_an_assumed_answer_does_not_stop_a_unit(night):
    def assumes():
        code, said = ask(night.project / BILLING, "return-shipping", "interface", "--requirement", "REQ-002", repo=night.root)
        assert code == 0 and said["question"]["state"] == "assumed", said
        return night.build(BILLING, REPORTS)()

    end, rounds = night.go(night.build(AUTH), assumes)
    assert end.how == "complete" and rounds[1]["asked"] == ["return-shipping"]


def test_a_step_of_the_project_itself_that_goes_nowhere_ends_the_run(night):
    manifest = night.project / "project-manifest.md"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("REQ-003", "REQ-002"), encoding="utf-8")
    commit(night.root, "Two units own REQ-002")
    end, rounds = night.go(lambda: None)
    assert end.how == "yours" and "REQ-002 has multiple split owners" in end.said and rounds[0]["unit"] is None
    assert "Take the next step of the project in project, and only that one" in night.prompts[0]
