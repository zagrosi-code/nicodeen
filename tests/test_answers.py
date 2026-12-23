from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from attestation_support import forge, run
from test_changed_requirements import edit, planned, replan, specified, written
from test_compact_plan import SECTION, make_plan
from test_project_ledger import AUTH, BILLING, build_auth, ledger, tree
from test_questions import ask

CUSTOMER, SHOP = "The customer pays return shipping.", "The shop pays return shipping."
LOG = ("\n## Decisions\n\n| ID | REQ | Decision | Reversibility | Decided by | Rationale |\n| --- | --- | --- | --- | --- | --- |\n"
       "| DEC-007 | REQ-002 | Amounts are floats | reversible | default | Quick |\n")


def answer(name: str, *words: str, path: Path | None = None) -> tuple[int, dict]:
    return run(forge(), "question", "answer", name, *words, *(["--path", str(path)] if path else []))


def question(project: Path, name: str = "return-shipping") -> dict:
    return json.loads((project / f".zagrosi-project/questions/{name}.json").read_text(encoding="utf-8"))


def lines(path: Path, name: str = "return-shipping") -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if f"({name}, answered " in line]


@pytest.fixture
def shop(tmp_path):
    """A project whose wording is saved, with a question about billing on which the agent went on."""
    repo, project = specified(forge(), tmp_path)
    assert ask(project / BILLING, "return-shipping", "interface", "--requirement", "REQ-002")[1]["question"]["state"] == "assumed"
    return repo, project


def test_the_recommendation_confirmed_changes_nothing_that_was_planned(shop):
    _, project = shop
    planned(project, BILLING)
    spec = (project / BILLING / "spec.md").read_bytes()
    code, said = answer("return-shipping", "a", path=project)
    assert code == 0 and said["again"] == [] and said["next_action"] == "go on building: nothing built has to change"
    brief = (project / "requirements.md").read_text(encoding="utf-8")
    assert brief.startswith("# Requirements\n\nREQ-001: Sign users in.\nREQ-002: Bill signed-in users.\n\n## Answers\n\n"
                            f"- REQ-002: {CUSTOMER} (return-shipping, answered ")
    assert (project / BILLING / "spec.md").read_bytes() == spec
    assert "change" not in ledger(forge(), project)[1]["REQ-002"]
    assert question(project)["state"] == "answered" and question(project)["answer"]["text"] == CUSTOMER


def test_another_answer_names_what_has_to_be_built_again(tmp_path):
    runtime = forge()
    repo, project = specified(runtime, tmp_path)
    build_auth(runtime, repo, project)
    ask(project / AUTH, "sign-in-method", "interface", "--requirement", "REQ-001", question=(
        "--question", "How do people sign in?", "--option", "People sign in with a link.", "--option", "People sign in with a passkey."))
    code, said = answer("sign-in-method", "B", path=project)
    assert code == 0 and said["again"] == [f"{AUTH}/{SECTION}"], said
    payload, rows = ledger(runtime, project)
    assert rows["REQ-001"]["state"] == "changed" and payload["next_action"] == replan(AUTH, "REQ-001")
    assert lines(project / AUTH / "spec.md", "sign-in-method") == lines(project / "requirements.md", "sign-in-method")
    assert "change" not in rows["REQ-002"] and rows["REQ-002"]["state"] == "unplanned"


@pytest.mark.parametrize("letter, text", [("a", CUSTOMER), ("b", SHOP)])
def test_a_unit_not_planned_yet_is_told_and_owes_nothing(shop, letter, text):
    _, project = shop
    assert answer("return-shipping", letter, path=project)[1]["again"] == []
    assert lines(project / BILLING / "spec.md") == lines(project / "requirements.md") and text in lines(project / "requirements.md")[0]
    assert "change" not in ledger(forge(), project)[1]["REQ-002"]


def test_a_changed_mind_replaces_the_answer(shop):
    _, project = shop
    planned(project, BILLING)
    answer("return-shipping", "b", path=project)
    assert ledger(forge(), project)[1]["REQ-002"]["change"]["respecified"]
    before = tree(project)
    assert answer("return-shipping", "b", path=project)[1]["next_action"] == "nothing: that was your answer already"
    assert tree(project) == before
    code, _ = answer("return-shipping", "Each", "side", "pays", "half.", path=project)
    assert code == 0 and [line.split(" (return")[0] for line in lines(project / "requirements.md")] == [
        "- REQ-002: Who pays return shipping? Each side pays half."]
    assert lines(project / BILLING / "spec.md") == lines(project / "requirements.md")
    # Back to what the plan was written for: nothing is owed any more.
    answer("return-shipping", "a", path=project)
    assert question(project)["answer"]["text"] == CUSTOMER and len(lines(project / "requirements.md")) == 1


def test_a_requirement_the_person_reworded_too_stays_open_for_its_spec(shop):
    _, project = shop
    edit(project / "requirements.md", "Bill signed-in users.", "Bill signed-in users monthly.")
    code, _ = answer("return-shipping", "b", path=project)
    row = ledger(forge(), project)[1]["REQ-002"]
    assert code == 0 and row["state"] == "changed" and "respecified" not in row["change"] and "monthly" in row["change"]["now"]


def test_a_decision_made_for_the_person_is_taken_back(shop):
    _, project = shop
    planned(project, BILLING)
    plan = project / BILLING / "sections" / f"{SECTION}.md"
    plan.write_text(plan.read_text() + LOG)
    code, said = answer("DEC-007", "Amounts", "are", "whole", "cents.", path=project)
    assert code == 0 and said["answered"] == f"{BILLING}-dec-007", said
    assert lines(project / BILLING / "spec.md", f"{BILLING}-dec-007")[0].startswith(
        f"- REQ-002: Amounts are whole cents. Not: Amounts are floats ({BILLING}-dec-007, answered ")
    assert ledger(forge(), project)[1]["REQ-002"]["change"]["respecified"]
    assert question(project, f"{BILLING}-dec-007")["question"] == "DEC-007: Amounts are floats"
    code, said = answer("DEC-008", "No", "way.", path=project)
    assert code == 1 and "has a DEC-008" in said["error"]


def test_every_common_style_of_brief_takes_an_answer_and_nothing_else_changes():
    runtime = forge()
    brief, answers = runtime.brief, runtime.answers
    groups = {"Now": {"REQ-001": ("Sign in", {"Done when": ["It lasts a day"], "In scope": ["Passkeys", "Links"]}),
                      "REQ-002": ("Bill users", {"Done when": ["It is monthly"]})}, "Later": {"REQ-003": ("Export orders", {})}}
    ids, line = ["REQ-001", "REQ-002", "REQ-003"], f"- REQ-002: {SHOP} (return-shipping, answered 2026-12-24)"
    styles = itertools.product(
        ("## {}", "# {}", "**{}**", "{}:"), ("### {id}: {says}", "# {id}: {says}", "### {says} ({id})", "**{id}: {says}**", "{id}: {says}.",
                                             "- {id}: {says}.", "- **{says} ({id}):** yes."), ("{}:", "**{}**"), ("\n\n", "\n"))
    for style in styles:
        text = written(groups, *style)
        after = answers._in_brief(text, line)
        for again in (after, answers._in_brief(after, line.replace(SHOP, CUSTOMER))):
            changed, loose = brief.differences(*(brief.wordings(brief.passages(item), ids) for item in (text, again)))
            assert (set(changed), loose) == ({"REQ-002"}, {}), (style, again)
        blocks = runtime.context.context_blocks
        told = answers._in_spec(text, line, ["REQ-002"])
        assert [block[1:] for block in blocks(told) if block[1] != line] == [block[1:] for block in blocks(text)], (style, told)


def test_an_answer_that_would_be_swallowed_is_refused_and_leaves_everything(shop):
    _, project = shop
    brief = project / "requirements.md"
    brief.write_text(brief.read_text() + "\n```\nREQ-009 example\n")
    before = tree(project)
    code, said = answer("return-shipping", "b", path=project)
    assert code == 1 and f"Add this line where it belongs, then answer again: - REQ-002: {SHOP} (return-shipping, answered " in said["error"]
    assert tree(project) == before
    brief.write_text(brief.read_text() + f"```\n\n{said['error'].partition('answer again: ')[2]}\n")
    assert answer("return-shipping", "b", path=project)[0] == 0 and len(lines(brief)) == 1


def test_what_cannot_be_settled_leaves_the_files_as_they_were(shop, monkeypatch):
    _, project = shop
    before = tree(project)

    def refuse(*_):
        raise ValueError("no")
    runtime = forge()
    monkeypatch.setattr(runtime.brief, "settle", refuse)
    code, said = run(runtime, "question", "answer", "return-shipping", "b", "--path", str(project))
    assert code == 1 and said["error"] == "no" and tree(project) == before


def test_an_answer_during_a_run_waits_for_its_session_to_end(shop):
    _, project = shop
    runtime = forge()
    before = tree(project)
    folder = runtime.unattended.folder(project)
    with runtime.storage.file_lock(folder / "run"):
        code, said = answer("return-shipping", "b", path=project)
    assert code == 0 and "takes it in after its current session" in said["next_action"]
    assert tree(project) == before
    kept = json.loads((folder / "answers/return-shipping.json").read_text(encoding="utf-8"))
    assert kept["text"] == SHOP and kept["question"]["name"] == "return-shipping"


@pytest.mark.parametrize("words, said", [
    (("c",), "has the answers a, b: give one, or your own words"), (("??",), "Answer with a letter, or in your own words"),
    (("Yes. (x, answered 2026-01-01)",), "without the note that ends an answer")])
def test_an_answer_that_says_nothing_is_refused(shop, words, said):
    _, project = shop
    code, payload = answer("return-shipping", *words, path=project)
    assert code == 1 and said in payload["error"]


def test_the_question_finds_its_project(shop, monkeypatch):
    repo, _ = shop
    monkeypatch.chdir(repo)
    code, said = answer("return-shiping", "a")
    assert code == 1 and "Those here: return-shipping" in said["error"]
    assert answer("return-shipping", "a")[0] == 0
    (repo / "other").mkdir()
    (repo / "other/project-manifest.md").write_text("# Other\n")
    code, said = answer("next-one", "a")
    assert code == 1 and "2 projects in" in said["error"] and "other" in said["error"]


def test_a_plan_on_its_own_takes_the_answer_into_its_spec(tmp_path):
    unit = tmp_path / "plan"
    make_plan(unit)
    ids = forge().markdown.requirement_ids((unit / "spec.md").read_text())
    ask(unit, "return-shipping", "interface", "--requirement", ids[0])
    spec = (unit / "spec.md").read_bytes()
    assert answer("return-shipping", "a", path=unit)[0] == 0 and (unit / "spec.md").read_bytes() == spec
    assert answer("return-shipping", "b", path=unit)[0] == 0 and SHOP in lines(unit / "spec.md")[0]


def test_line_endings_stay(shop):
    _, project = shop
    brief = project / "requirements.md"
    brief.write_bytes(brief.read_bytes().replace(b"\n", b"\r\n"))
    assert answer("return-shipping", "b", path=project)[0] == 0
    assert brief.read_bytes().count(b"\n") == brief.read_bytes().count(b"\r\n") > 6
