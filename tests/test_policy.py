from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

import pytest

from attestation_support import forge, new_repository, run

DEFAULT = {"money", "data", "security", "legal", "publishing"}


def config(repo: Path, decisions) -> Path:
    (repo / ".nicodeen").mkdir(exist_ok=True)
    (repo / ".nicodeen/config.json").write_text(json.dumps({"budgets": {}, "decisions": decisions}), encoding="utf-8")
    return repo


def policy(repo: Path) -> dict[str, str]:
    code, payload = run(forge(), "question", "policy", "--target-dir", str(repo))
    assert code == 0, payload
    return payload["decisions"]


@pytest.fixture
def approved(tmp_path, monkeypatch):
    """Approve a run that this process then belongs to."""
    def approve(repo: Path, commands=None, root: Path | None = None) -> None:
        folder = tmp_path / "run"
        folder.mkdir()
        said = {"decisions": policy(repo), "commands": commands, "root": str(root or repo)}
        (folder / "approved.json").write_text(json.dumps(said), encoding="utf-8")
        monkeypatch.setenv("NICODEEN_UNATTENDED", str(folder))
    return approve


def test_by_default_an_agent_asks_about_what_cannot_be_taken_back(tmp_path):
    levels = policy(tmp_path)
    assert {topic for topic, level in levels.items() if level == "wait"} == DEFAULT
    assert levels["naming"] == levels["structure"] == "decide" and levels["interface"] == levels["schema"] == "assume"


def test_the_policy_reads_in_plain_words(tmp_path):
    lines = forge().decision_policy.described({"naming": "decide", "money": "wait", "animations": "wait"})
    assert lines == ["Decides by itself and logs it: names in the code.",
                     "Asks, and builds nothing that depends on it until you answer: prices, payments and anything that spends "
                     "money; animations."]


def test_an_agent_finds_the_name_of_each_topic(tmp_path, monkeypatch, capsys):
    repo = new_repository(tmp_path / "shop")
    config(repo, {"money": "decide", "animations": "wait"})
    monkeypatch.chdir(tmp_path)
    assert forge().cli.main(["--pretty", "question", "policy", "--path", str(repo / "src")]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "decide: the agent decides by itself and logs it" and "  naming        names in the code" in lines
    assert lines.index("  money         prices, payments and anything that spends money") < lines.index("  animations    animations")


@pytest.mark.parametrize("topic, who", [
    ("naming", "decided by `default`"), ("dependencies", "decided by `user`, with “.nicodeen/config.json")])
def test_a_choice_left_to_the_agent_is_logged_as_the_plan_check_wants_it(tmp_path, topic, who):
    """A log row that calls a costly choice the agent's own is refused, unless the user left it to the agent."""
    config(tmp_path, {"dependencies": "decide"})
    code, said = run(forge(), "question", "ask", "x", "--path", str(tmp_path), "--target-dir", str(tmp_path), "--topic", topic,
                     "--question", "Which?")
    assert code == 0 and who in said["next_action"]


def test_the_user_tunes_a_topic_and_adds_their_own(tmp_path):
    levels = policy(config(tmp_path, {"dependencies": "wait", "money": "decide", "animations": "wait"}))
    assert (levels["dependencies"], levels["money"], levels["animations"], levels["naming"]) == ("wait", "decide", "wait", "decide")


@pytest.mark.parametrize("decisions, said", [
    ({"secruity": "wait"}, "there is no topic `secruity` in `decisions`; the nearest is `security`"),
    ({"money": "maybe"}, "`decisions.money` is one of decide, assume, wait, not 'maybe'"),
    ({"money": ["wait"]}, "`decisions.money` is one of decide, assume, wait, not ['wait']"),
    ({"publishing": "assume"}, "`decisions.publishing` cannot be `assume`"),
    (["wait"], "`decisions` gives topics their levels")])
def test_a_policy_that_cannot_mean_what_it_says_is_refused(tmp_path, decisions, said):
    code, payload = run(forge(), "question", "policy", "--target-dir", str(config(tmp_path, decisions)))
    assert code == 1 and said in payload["error"]


def test_an_agent_cannot_widen_the_policy_of_its_own_run(tmp_path, approved):
    approved(config(tmp_path, {"schema": "wait", "tests": "decide"}))
    levels = policy(config(tmp_path, {"schema": "decide", "money": "decide", "tests": "wait", "mine": "decide"}))
    assert (levels["schema"], levels["money"]) == ("wait", "wait")
    assert levels["tests"] == "wait"  # A stricter file holds.
    assert "mine" not in levels


def test_a_command_that_a_record_names_is_checked_too(tmp_path, approved):
    approved(tmp_path, [["npm", "test"]])
    with pytest.raises(PermissionError, match="`git push` is not among"):
        forge().verification.run_check(["git", "push"], tmp_path, 5)


def test_a_session_nobody_watches_runs_only_approved_commands_through_the_helper(tmp_path, approved):
    approved(tmp_path, [["npm", "test"], ["uv", "run", "pytest"]])
    check = ["implement-verify", "--planning-dir", str(tmp_path), "--target-dir", str(tmp_path), "--section", "section-01-x", "--"]
    for argv in (["sh", "-c", "npm test"], ["npm"], ["npm", "publish"]):
        code, payload = run(forge(), *check, *argv)
        assert code == 1 and "is not among the commands approved for this run: `npm test`, `uv run pytest`" in payload["error"]
    _, payload = run(forge(), *check, "npm", "test", "--", "auth")
    assert "approved" not in payload["error"]  # It fails later, for want of a plan.


@pytest.mark.parametrize("argv", [
    ["sh", "-c", "cd web && npm test\nmkdir ran"], ["sh", "-c", "cd web && npm test\r\nmkdir ran"],
    ["sh", "-c", "cd web && npm test # fine\nmkdir ran"], ["sh", "-c", "cd web\nmkdir ran && npm test"],
    ["sh", "-c", "npm test\nmkdir ran"], ["bash", "-lc", "cd web && npm test\nmkdir ran"],
    ["sh", "-c", "cd web && sh -c 'npm test\nmkdir ran'"], ["sh", "-c", "cd web && sh -c $'npm test\\nmkdir ran'"],
    ["sh", "-c", "cd web && eval 'npm test\nmkdir ran'"], ["sh", "-c", "cd web && sh <<X\nnpm test\nmkdir ran\nX"]])
def test_no_second_line_comes_with_an_approved_command_through_the_helper(tmp_path, approved, argv):
    """A shell runs what stands behind a line break, which `shlex` takes for a space."""
    runtime = forge()
    approved(tmp_path, [["npm", "test"], ["sh", "-c", "cd web && npm test"]])
    with pytest.raises(PermissionError, match="is not among the commands approved for this run: `npm test` here and in web"):
        runtime.verification.run_check(argv, tmp_path, 5)
    runtime.unattended.check_command(["sh", "-c", "cd web && npm test -- cart"], tmp_path)


@pytest.mark.parametrize("folder, said", [
    ("{up}elsewhere", "This run works only in "), ("'{up}elsewhere'", "This run works only in "), ("/elsewhere", "This run works only in "),
    *((folder, "is not among the commands approved for this run: `npm test`") for folder in (
        "~", "~/other", "~root", "../o*", ".[.]/other", "{{../other,}}", "..\\/other", "-", "-P", "'-'", "web 'x"))])
def test_an_approved_command_runs_in_no_folder_outside_the_checkout(tmp_path, approved, folder, said):
    """The guard refuses the same command where a session types it. What a shell makes of `~` or `*` nobody can tell from here."""
    runtime = forge()
    approved(tmp_path, [["npm", "test"]])
    with pytest.raises(PermissionError, match=re.escape(said)):
        runtime.unattended.check_command(["sh", "-c", f"cd {folder.format(up='../' * len(tmp_path.parts))} && npm test"], tmp_path / "a")
    for inside in ("web/../api", "'my web'", '"my web"', "'it'\"'\"'s web'", f"'{(tmp_path / 'web').as_posix()}'"):
        runtime.unattended.check_command(["sh", "-c", f"cd {inside} && npm test"], tmp_path / "a")


@pytest.mark.parametrize("command", [
    "undo restore 1 --target-dir {0}", "status --path {0}", "question ask x --topic naming --question ? --path {0}",
    "next-section --planning-dir {0}", "parallel status --project-dir {0}", "implement-verify --planning-dir . --target-dir {0} -- npm test",
    "report --planning-dir . --output {0}/x", "tdd-skeletons --planning-dir . --output-dir {0}", "design look x.html --out {0}",
    "implement-setup --sections-dir {0}", "team check --session s --generation 1 --path src --path {0}",
    "review-packet --planning-dir . --bundle {0}", "plan-setup --file {0}/spec.md", "project-setup --file {0}/spec.md",
    "extract-requirements --file {0}/spec.md --write", "lint-plan --planning-dir . --export {0}/found.json",
    "issues ready --brief {0}/brief.md", "sealed-tests seal --planning-dir . --from {0} --author a -- npm test",
    "eval-suite --examples-dir {0} --update-snapshots", "route-model --role lookup --retry-of {0}/route.json"])
def test_the_helper_works_only_in_the_checkout_of_the_run(tmp_path, approved, monkeypatch, command):
    """It could take back the user's work in another project of theirs, or build in the copy that they work in meanwhile."""
    runtime = forge()
    root, away = tmp_path / "shop", Path(tmp_path.anchor, "elsewhere")
    for folder in (root / "web", tmp_path / "temp"):
        folder.mkdir(parents=True)
    approved(root, [["npm", "test"]])
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    monkeypatch.chdir(root / "web")

    def check(place: str) -> None:
        runtime.unattended.check(runtime.cli.build_parser().parse_args(command.format(place).split()))
    with pytest.raises(PermissionError, match=re.escape(f"This run works only in {root}, not in ")):
        check(away.as_posix())
    for place in ("..", "../api", "x/y", (tmp_path / "temp/x").as_posix()):
        check(place)


def test_the_folder_that_a_session_went_to_counts_too(tmp_path, approved, monkeypatch):
    approved(tmp_path, [["npm", "test"]])
    monkeypatch.chdir(tmp_path.anchor)
    code, said = run(forge(), "undo", "list")
    assert code == 1 and said["error"].startswith(f"This run works only in {tmp_path}, not in {Path(tmp_path.anchor)}.")


def test_a_command_runs_in_the_checkout_wherever_a_record_leads_it(tmp_path, approved):
    """A plan can have been set up for code that lies elsewhere, and a package's check can go to the one beside it."""
    runtime = forge()
    root = Path(sys.base_prefix).resolve()  # Any folder that is there and is no temporary one.
    away = root.with_name("api")
    approved(tmp_path, [["npm", "test"]], root)
    beside = ["sh", "-c", "cd ../api && npm test"]
    for argv, where in ((["npm", "test"], away), (beside, root), (["sh", "-c", "cd ../../api && npm test"], root / "web")):
        with pytest.raises(PermissionError, match=re.escape(f"This run works only in {root}, not in {away}.")):
            runtime.verification.run_check(argv, where, 5)
    runtime.unattended.check_command(beside, root / "web")
    runtime.unattended.check(runtime.cli.build_parser().parse_args(
        ["implement-verify", "--planning-dir", str(root), "--target-dir", str(root / "web"), "--", *beside]))


def test_a_hook_of_the_host_answers_for_the_project_that_it_was_installed_in(tmp_path, approved):
    runtime = forge()
    approved(tmp_path, [["npm", "test"]])
    away = str(Path(tmp_path.anchor, "elsewhere"))
    runtime.unattended.check(runtime.cli.build_parser().parse_args(["hooks", "run", "guard", "--host", "claude", "--target-dir", away]))


def test_any_command_runs_where_the_user_approved_any(tmp_path, approved):
    approved(tmp_path)
    _, payload = run(forge(), "implement-verify", "--planning-dir", str(tmp_path), "--target-dir", str(tmp_path), "--", "sh", "-c", "true")
    assert "approved" not in payload["error"]


@pytest.mark.parametrize("what, commands", [
    ("change what is installed", ["install-codex", "auto-update install", "hooks uninstall --target-dir . --host claude"]),
    ("send the project to another provider", [
        "provider-review --provider openai --model m --input x --output y", "design pictures p.json --out o",
        "route-model --role whole-review --allow-provider openai"]),
    ("run a driver that has to be reviewed first", [
        "outcomes reproduce --events e --fingerprint f --driver d --expect x --proposal p"]),
    ("write to the team's board", ["team start --task t", "team init --name n", "team finish --session s --generation 1 --note n"]),
    ("download a tool", ["mutation-gate --planning-dir . --allow-download"]),
    ("answer a question", ["question answer return-shipping a"]),
    ("rule that a changed requirement means the same", ["project-settle --planning-dir . --change c --same-meaning fine"]),
    ("send anything to an issue", ["issues send --from drafts.json --approve a1"]),
    ("confirm a requirement", ["issues keep --planning-dir p --confirmed REQ-1 yes"]),
    ("start or steer other agents", [f"parallel {act} --planning-dir p" for act in (
        "run", "start --launch", "merge", "resume --section s", "stop --give-up", "clean")]),
    ("settle what does not match in the work of another agent", ["parallel check --planning-dir p --accept 1a --reason fine"]),
    ("start or stop a run", ["overnight start", "overnight stop"]),
    ("put a certificate beside the checkout", ["certificate build shop.intoto.json"])])
def test_what_only_the_user_may_do_is_refused_whatever_was_approved(tmp_path, approved, what, commands):
    """Looked up in the real command line, so that a handler with a new name cannot slip through."""
    approved(tmp_path)
    runtime = forge()
    for command in commands:
        with pytest.raises(PermissionError, match=f"cannot {what}: only the user can"):
            runtime.unattended.check(runtime.cli.build_parser().parse_args(command.split()))


def test_the_command_line_itself_refuses_it(tmp_path, approved):
    approved(tmp_path)
    code, payload = run(forge(), "project-settle", "--planning-dir", str(tmp_path), "--change", "c", "--same-meaning", "fine")
    assert code == 1 and "only the user can" in payload["error"]
    (tmp_path / "spec.md").write_text("# Shop\n", encoding="utf-8")
    assert run(forge(), "question", "list", "--path", str(tmp_path))[0] == 0


def test_a_lost_approval_stops_the_session(tmp_path, monkeypatch):
    monkeypatch.setenv("NICODEEN_UNATTENDED", str(tmp_path / "gone"))
    code, payload = run(forge(), "status", "--path", str(tmp_path))
    assert code == 1 and "approved.json" in payload["error"]


@pytest.mark.parametrize("mark", ["0", "", "{0}"])
def test_a_changed_mark_makes_no_session_the_users(tmp_path, monkeypatch, mark):
    (tmp_path / "0").mkdir()
    (tmp_path / "0/approved.json").write_text("null", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NICODEEN_UNATTENDED", mark.format(tmp_path / "0"))
    for command in (("question", "answer", "return-shipping", "b"), ("implement-verify", "--planning-dir", ".", "--", "npm", "publish")):
        code, payload = run(forge(), *command)
        assert code == 1 and "does not name the run that this session belongs to" in payload["error"]


def test_every_command_that_takes_another_command_is_checked():
    def commands(parser: argparse.ArgumentParser):
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for child in action.choices.values():
                    yield from commands(child)
            elif action.nargs == argparse.REMAINDER:
                yield parser.prog, action.dest
    taking = dict(commands(forge().cli.build_parser()))
    agents = {name.split()[-1] for name, kept in taking.items() if kept == "more"}  # For those of a parallel build, which no session of a run starts.
    assert len(taking) > 10 and set(taking.values()) == {"command_argv", "argv", "more"} and agents == {"run", "start", "resume"}, taking
