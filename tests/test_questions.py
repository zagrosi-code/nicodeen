from __future__ import annotations

import json
from pathlib import Path

import pytest

from attestation_support import forge, run
from test_changed_requirements import edit, specified
from test_compact_plan import SECTION, make_plan
from test_policy import config
from test_project_ledger import AUTH, BILLING, SECOND, UNITS, approve, build_auth, ledger, plan_auth, project_repo, tree

SHIPPING, REPORTS = "03-shipping", "04-reports"
FOUR = (*UNITS, (SHIPPING, "REQ-003", BILLING, "src/shipping.py"), (REPORTS, "REQ-004", "none", "src/reports.py"))
SOURCE = "# Requirements\n\nREQ-001: Sign in.\nREQ-002: Bill.\nREQ-003: Ship.\nREQ-004: Report.\n"
PAYS = ("--question", "Who pays return shipping?", "--option", "The customer pays return shipping. :: No label service is needed.",
        "--option", "The shop pays return shipping. :: It needs a carrier account.")


def ask(path: Path, name: str = "return-shipping", topic: str = "money", *more: str, question=PAYS, repo: Path | None = None):
    return run(forge(), "question", "ask", name, "--path", str(path), "--target-dir", str(repo or path), "--topic", topic, *question, *more)


def answered(root: Path, name: str = "return-shipping") -> None:
    path = root / f".zagrosi-project/questions/{name}.json"
    question = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**question, "state": "answered", "answer": {"text": "The shop pays."}}), encoding="utf-8")


def four_units(tmp_path: Path) -> tuple[Path, Path]:
    return project_repo(tmp_path, FOUR, SOURCE)


def test_a_question_is_saved_with_its_options_and_what_it_holds_back(tmp_path):
    _, project = four_units(tmp_path)
    code, said = ask(project / BILLING, "return-shipping", "money", "--requirement", "REQ-002")
    assert code == 0 and said["level"] == "wait" and "go on with everything else: 02-billing waits" in said["next_action"]
    saved = json.loads((project / ".zagrosi-project/questions/return-shipping.json").read_text(encoding="utf-8"))
    assert (saved["state"], saved["blocks"], saved["requirements"]) == ("open", [BILLING], ["REQ-002"])
    assert saved["options"][1] == {"answer": "The shop pays return shipping.", "changes": "It needs a carrier account."}


def test_the_policy_decides_whether_a_question_is_asked_or_waits(tmp_path):
    repo, project = four_units(tmp_path)
    code, said = ask(project / BILLING, "file-names", "naming")
    assert code == 0 and not said["asked"] and "decide it yourself" in said["next_action"]
    code, said = ask(project / BILLING, "return-shipping", "interface", "--requirement", "REQ-002")
    assert code == 0 and said["question"]["state"] == "assumed" and "go on with “The customer pays return shipping.”" in said["next_action"]
    assert not (project / ".zagrosi-project/questions/file-names.json").exists()
    config(repo, {"naming": "wait"})
    assert ask(project / BILLING, "file-names", "naming", repo=repo)[1]["question"]["state"] == "open"


@pytest.mark.parametrize("given, said", [
    (("Return", "money"), "a few lowercase words joined by hyphens"), (("ok", "colour"), "the topics here are naming"),
    (("ok", "interface"), "name the --requirement it settles"), (("ok", "money", "--requirement", "REQ-009"), "has no such requirement"),
    (("ok", "money", "--blocks", "09-none"), "--blocks 09-none: there is no such unit"),
    (("ok", "money", "--blocks", f"{AUTH}/section-09-none"), "there is no such unit or UNIT/section"),
    (("ok", "money", "--option", " :: nothing"), "each a whole statement")])
def test_a_question_that_could_not_hold_back_what_it_means_is_refused(tmp_path, given, said):
    _, project = four_units(tmp_path)
    code, payload = ask(project, *given)
    assert code == 1 and said in payload["error"]
    assert not (project / ".zagrosi-project/questions").exists()


def test_asking_again_changes_an_open_question_and_never_an_answered_one(tmp_path):
    _, project = four_units(tmp_path)
    ask(project / BILLING)
    assert ask(project, "return-shipping", "money", "--blocks", REPORTS)[1]["question"]["blocks"] == [REPORTS]
    code, payload = ask(project, question=("--question", "Something else?"))
    assert code == 1 and "Another question has the name return-shipping" in payload["error"]
    answered(project)
    code, payload = ask(project)
    assert code == 0 and payload["answer"] == "The shop pays." and not payload["asked"]


def test_only_the_named_section_and_what_depends_on_it_wait(tmp_path):
    runtime = forge()
    repo, project = project_repo(tmp_path)
    unit = plan_auth(repo, project, SECOND)
    code, said = ask(unit, "return-shipping", "money", "--blocks", SECTION)
    assert code == 0 and said["question"]["blocks"] == [f"{AUTH}/{SECTION}"]
    _, ready = run(runtime, "next-section", "--planning-dir", str(unit), "--target-dir", str(repo))
    assert ready["next_action"].startswith(f"stop: {SECTION} waits: the user has yet to answer `return-shipping`")
    code, refused = run(runtime, "implement-progress", "--planning-dir", str(unit), "--section", SECTION, "--stage", "started")
    assert code == 1 and "is waiting: the user has yet to answer" in refused["error"]
    # Naming the later section alone leaves the first one to be built.
    ask(unit, "return-shipping", "money", "--blocks", SECOND)
    _, ready = run(runtime, "next-section", "--planning-dir", str(unit), "--target-dir", str(repo))
    assert ready["next_section"] == SECTION and not ready["next_action"].startswith("stop")
    answered(project)
    assert not runtime.questions.waiting(unit, [SECTION, SECOND])


def test_a_plan_on_its_own_keeps_its_questions_too(tmp_path):
    unit = tmp_path / "plan"
    make_plan(unit)
    code, said = ask(unit / "sections", "return-shipping", "money", "--blocks", SECTION)
    assert code == 0 and said["question"]["blocks"] == [SECTION]
    assert (unit / ".zagrosi-project/questions/return-shipping.json").is_file()
    assert list(forge().questions.waiting(unit, [SECTION])) == [SECTION] and not forge().questions.waiting(unit, [SECOND])
    assert ask(unit)[1]["question"]["blocks"] == ["."], "without --blocks, all of it waits"
    assert list(forge().questions.waiting(unit, [SECTION, SECOND])) == [SECTION, SECOND]


def test_the_ledger_goes_on_with_the_units_no_question_holds_back(tmp_path):
    runtime = forge()
    repo, project = four_units(tmp_path)
    build_auth(runtime, repo, project)
    status = ledger(runtime, project)[0]
    assert BILLING in status["next_action"]
    ask(project / BILLING)
    status = ledger(runtime, project)[0]
    waits = {unit["unit"]: unit.get("waits_for") for unit in status["ledger"]["units"]}
    assert waits == {AUTH: None, BILLING: ["return-shipping"], SHIPPING: None, REPORTS: None}
    assert REPORTS in status["next_action"] and SHIPPING not in status["next_action"]  # Shipping needs billing.
    ask(project, "chart-colours", "legal", "--blocks", REPORTS)
    waits = "ask the user: every unit left waits for the answer to chart-colours, return-shipping"
    assert ledger(runtime, project)[0]["next_action"] == waits


def test_what_depends_on_a_unit_goes_on_once_only_a_question_is_left_of_it(tmp_path):
    rows = [{"unit": "01-a", "state": "building", "depends_on": [], "waits_for": ["q"]},
            {"unit": "02-b", "state": "unplanned", "depends_on": ["01-a"]},
            {"unit": "03-c", "state": "unplanned", "depends_on": ["02-b"]}, {"unit": "04-d", "state": "done", "depends_on": []}]
    workable = forge().ledger.workable
    assert [row["unit"] for row in workable(rows)] == ["02-b", "03-c"]
    assert workable([{**rows[0], "state": "unplanned"}, *rows[1:]]) == []


def test_a_unit_that_waits_for_the_user_never_comes_next(tmp_path, monkeypatch):
    runtime = forge()
    repo, project = specified(runtime, tmp_path)
    build_auth(runtime, repo, project)
    (repo / "src/auth.py").write_text("changed = True\n", encoding="utf-8")
    monkeypatch.setenv("NICODEEN_TEST_EXIT", "1")
    approve(runtime, project)
    assert "failed with the Debug skill" in ledger(runtime, project)[0]["next_action"]
    ask(project, "auth-stuck", "money", "--blocks", AUTH)
    assert ledger(runtime, project)[0]["next_action"].startswith(f"plan unit {BILLING}")
    edit(project / "requirements.md", "Sign users in.", "Sign users in with a passkey.")
    found, rows = ledger(runtime, project)
    assert rows["REQ-001"]["state"] == "changed" and found["next_action"].startswith(f"plan unit {BILLING}")


def test_a_question_nobody_can_read_holds_back_everything(tmp_path):
    repo, project = project_repo(tmp_path)
    unit = plan_auth(repo, project)
    ask(unit)
    path = project / ".zagrosi-project/questions/return-shipping.json"
    for broken in ("{", "[]", '{"name": "other", "state": "answered"}'):
        path.write_text(broken, encoding="utf-8")
        assert "return-shipping.json" in forge().questions.waiting(unit, [SECTION])[SECTION]["reason"]
        assert run(forge(), "question", "list", "--path", str(project))[0] == 1


def test_a_question_makes_no_recorded_evidence_stale(tmp_path):
    runtime = forge()
    repo, project = project_repo(tmp_path)
    build_auth(runtime, repo, project)
    before = ledger(runtime, project)[1]["REQ-001"]
    kept = tree(repo)
    ask(project / BILLING)
    assert set(tree(repo)) - set(kept) == {"project/.zagrosi-project/questions/return-shipping.json"}
    assert ledger(runtime, project)[1]["REQ-001"] == before and before["state"] == "verified"


def test_a_question_reads_as_something_to_answer(tmp_path):
    runtime = forge()
    _, project = four_units(tmp_path)
    ask(project / BILLING, "return-shipping", "money", "--requirement", "REQ-002")
    ask(project / REPORTS, "report-format", "interface", "--requirement", "REQ-004", question=(
        "--question", "Which format?", "--option", "Reports are CSV files."))
    questions = runtime.questions.load(project)
    assert runtime.question_cli.shown(questions["return-shipping"]) == [
        "return-shipping (money, REQ-002; holds back 02-billing)", "  Who pays return shipping?",
        "    a  The customer pays return shipping. (recommended) No label service is needed.",
        "    b  The shop pays return shipping. It needs a carrier account."]
    assert runtime.question_cli.shown(questions["report-format"])[2] == "    a  Reports are CSV files. (assumed for now)"
    code, listed = run(runtime, "question", "list", "--path", str(project / BILLING))
    assert code == 0 and [question["name"] for question in listed["questions"]] == ["report-format", "return-shipping"]
