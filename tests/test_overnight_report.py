from __future__ import annotations

import pytest

from attestation_support import commit, forge, run
from test_answers import LOG, answer
from test_overnight_run import AUTH, BILLING, REPORTS, Night, nothing
from test_project_ledger import SECTION, build_auth, plan_auth
from test_questions import ask


@pytest.fixture
def night(tmp_path, monkeypatch):
    return Night(tmp_path, monkeypatch)


def report(night, *options: str):
    code, said = run(forge(), "overnight", "report", "--path", str(night.project), *options)
    assert code == 0, said
    return said


def text(night, capsys) -> str:
    assert forge().cli.main(["--pretty", "overnight", "report", "--path", str(night.project)]) == 0
    return capsys.readouterr().out


def test_the_page_says_what_was_built_what_waits_and_what_was_decided(night, capsys):
    def auth():
        build_auth(night.runtime, night.root, night.project)
        section = night.project / AUTH / "sections" / f"{SECTION}.md"
        # The host refuses some commands only for the way they are written, which nobody can allow.
        denied = [("Bash", "cd src &&\n npm install left-pad"), ("Bash", "npm install left-pad"), ("Bash", "echo 'never closed"),
                  ("Bash", 'pytest "$PWD" | tail; git status'), ("WebFetch", "https://example.com")]
        return {"dollars": 2.5, "tokens": 1200, "denied": denied, "said": section.name}

    def billing():
        ask(night.project / BILLING, "return-shipping", "money", "--requirement", "REQ-002")
        (night.root / "src/billing.py").write_text("HALF = True\n", encoding="utf-8")

    def reports():
        ask(night.project / REPORTS, "report-format", "interface", "--requirement", "REQ-003", question=(
            "--question", "Which format?", "--option", "Reports are CSV files.", "--option", "Reports are PDF files."))
        spec = night.project / REPORTS / "spec.md"
        spec.write_text(spec.read_text(encoding="utf-8") + LOG.replace("REQ-002", "REQ-003"), encoding="utf-8")
        return night.build(REPORTS, dollars=None)()

    night.go(auth, billing, reports)
    said = report(night)
    units = {row["unit"]: row for row in said["units"]}
    assert units[AUTH]["requirements"] == [{"id": "REQ-001", "state": "verified", "proof": "proven"}]
    assert units[REPORTS]["requirements"][0]["proof"] == "checked" and units[BILLING]["requirements"][0]["proof"] is None
    assert [question["name"] for question in said["waits_for_you"]] == ["return-shipping"]
    assert said["assumed"][0]["would_build_again"] == [REPORTS]
    assert [(row["id"], row["unit"], row["decision"]) for row in said["decided"]] == [("DEC-007", REPORTS, "Amounts are floats")]
    assert said["refused"] == {"npm install left-pad": 2, "WebFetch https://example.com": 1}
    assert said["cost"] == {"sessions": 3, "tokens": 1220, "dollars": 3.5, "silent": 1, "not_counted_yet": 0, "billed_to": None}
    assert said["run"]["how"] == "waiting"
    page = text(night, capsys)
    print(page)
    assert page.startswith("2 of 3 units built, 1 question for you.\n") and len(page.splitlines()) < 50
    for line in ("  return-shipping (money, REQ-002; holds back 02-billing)",
                 "    b  The shop pays return shipping. It needs a carrier account.",
                 "  01-auth: REQ-001 proven", "  02-billing: not started; waits for return-shipping", "  03-reports: REQ-003 checked",
                 "  Proven: a test failed before the change and passes now.",
                 "  report-format: “Reports are CSV files.” until you say otherwise. Another answer builds again: 03-reports.",
                 "  DEC-007 in 03-reports: Amounts are floats (reversible). Quick", "  `npm install left-pad`, 2 times",
                 "Next: answer what waits for you, then let it go on."):
        assert line in page, line


def test_a_project_without_a_run_says_where_it_is(night, capsys):
    said = report(night)
    assert said["run"] is None and said["cost"] is None and said["next_action"].startswith(f"plan unit {AUTH}")
    assert "overnight" not in (said["next_command"] or "")
    assert text(night, capsys).startswith("0 of 3 units built.\n\nBuilt\n  01-auth: not started\n")


def test_what_was_set_aside_and_put_back_is_named_with_the_way_back(night, capsys):
    def nowhere():
        (night.root / "src").mkdir(exist_ok=True)
        (night.root / "src/half.py").write_text("HALF = True\n", encoding="utf-8")
        (night.project / "requirements.md").write_text("Anything goes.\n", encoding="utf-8")

    night.go(nowhere, night.build(BILLING, REPORTS))
    said = report(night)
    assert said["set_aside"][0]["files"] == ["src/half.py"] and "undo restore" in said["set_aside"][0]["bring_back"]
    page = text(night, capsys)
    assert "1 file of 01-auth: " in page and "requirements.md changed: " in page


def test_a_run_shows_what_it_does_while_it_goes_on(night, capsys):
    seen = []

    def looks():
        seen.append(report(night))
        seen.append(text(night, capsys))
        assert "takes it in after" in answer("DEC-007", "Whole", "cents.", path=night.project)[1]["next_action"]
        return night.build(AUTH, BILLING, REPORTS)()

    spec = night.project / BILLING / "spec.md"
    spec.write_text(spec.read_text(encoding="utf-8") + LOG, encoding="utf-8")
    commit(night.root, "Decide")
    night.go(looks)
    said, page = seen
    assert (said["run"]["state"], said["run"]["unit"]) == ("going on", AUTH) and "overnight stop" in said["next_command"]
    assert f"The run is going on, with {AUTH} since " in page and "Next: leave it to work, or end it." in page
    assert "The first session is not counted yet." in page
    done = report(night)
    assert done["next_command"].startswith("git log --stat ") and text(night, capsys).startswith("Everything is built.")


def test_a_run_that_was_cut_off_or_waits_says_so(night, capsys):
    night.go(nothing(how="limit", resets_at=night.now + 9 * 3600))
    state = night.state()
    night.keep({**state, "ended": None})
    assert report(night)["run"]["state"] == "cut off" and "Start it again, and it goes on where it was." in text(night, capsys)


def test_an_answer_that_fits_nowhere_is_not_lost(night, capsys):
    brief = night.project / "requirements.md"
    brief.write_text(brief.read_text(encoding="utf-8") + "\n```\nan example whose code block never ends\n", encoding="utf-8")
    commit(night.root, "Leave a block open")

    def asks():
        ask(night.project / BILLING, "return-shipping", "money", "--requirement", "REQ-002")
        assert answer("return-shipping", "b", path=night.project)[0] == 0
        return night.build(AUTH)()

    night.go(asks, night.build(REPORTS))
    said = report(night)
    assert said["not_taken_in"][0]["name"] == "return-shipping" and "Add this line where it belongs" in said["not_taken_in"][0]["error"]
    assert said["waits_for_you"] and "Your answer could not be taken in" in text(night, capsys)


def test_a_section_recorded_without_a_run_only_claims(night):
    unit = plan_auth(night.root, night.project)
    build_state = {"completed_sections": {SECTION: {"verification_result": {"source": "manual"}, "red_run": {}}}}
    (unit / "implementation").mkdir(exist_ok=True)
    report_module = night.runtime.overnight_report
    night.patch.setattr(report_module._state, "load_implementation_state", lambda folder: build_state)
    row = {"id": "REQ-001", "unit": AUTH, "state": "verified", "sections": [{"section": SECTION}]}
    assert report_module._proof(night.project, row, True) == "claimed"
