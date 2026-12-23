"""Exercise decisions and learning across real checkouts through the public command."""
import json

import pytest

from forge_test_helpers import git_out, run_raw


@pytest.fixture
def shop(tmp_path):
    git_out(tmp_path, "init", "-q", "-b", "main")
    for name, source in {
        "src/orders.py": "def load_order(): return 1\n",
        "src/forms.py": "class Form: pass\n\ndef load_form(): return Form()\n",
        "tests/test_order.py": "from src.orders import load_order\nassert load_order()\n",
        "ui.py": "from src.orders import load_order\nprint(load_order())\n",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(source)
    git_out(tmp_path, "add", ".")
    git_out(tmp_path, "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "commit", "-qm", "start")
    return tmp_path


def workflow(root, action, *argv, status=0):
    result = run_raw("workflow", action, "--target-dir", str(root), *argv)
    assert result.returncode == status, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_forecast_uses_accepted_patterns_and_real_callers_before_editing(shop):
    (shop / "src/forms.py").write_text("class Unreviewed: pass\n")
    brief = workflow(shop, "brief", "--file", "src/orders.py")
    assert {x["path"] for x in brief["callers"]} >= {"ui.py", "tests/test_order.py"}
    assert "tests/test_order.py" in brief["tests"]
    assert "Form" in str(brief["examples"]) and "Unreviewed" not in str(brief["examples"])
    assert "snake_case" in brief["conventions"]
    assert brief["route"] == "lean"
    risky = workflow(shop, "brief", "--file", "migrations/001.sql")
    assert risky["deployment"] and risky["route"] == "deep"


def test_checkpoints_cross_worktrees_and_changed_files_invalidate_checked_state(shop, tmp_path):
    other = tmp_path.parent / (tmp_path.name + "-peer")
    git_out(shop, "worktree", "add", "--detach", str(other))
    args = ("--file", "src/orders.py")
    workflow(shop, "checkpoint", *args, "--owner", "claude", "--progress", "checked", "--decision", "keep the interface",
             "--check", "pytest")
    peer = workflow(other, "brief", *args)["worktrees"][0]
    assert peer["owner"] == "claude" and peer["decision"] == "keep the interface"
    assert peer["progress"] == "checked" and not peer["invalidated"]
    (other / "ui.py").write_text("# changed")
    assert workflow(other, "brief", *args)["worktrees"][0]["invalidated"] == ["pytest"]


def test_repeat_corrections_need_distinct_cases_and_explicit_adoption(shop):
    def event(kind, case):
        workflow(shop, "record", kind, "--case", case, "--rule", "use shared Form", "--source", "user", "--file", "src/orders.py")
    def advice():
        return workflow(shop, "brief", "--file", "src/orders.py")
    event("correction", "a")
    event("correction", "a")
    assert not advice()["proposals"]
    event("correction", "b")
    assert advice()["proposals"][0]["state"] == "proposed"
    event("adopt", "c")
    event("clean", "d")
    event("correction", "e")
    rule = advice()["proposals"][0]
    assert (rule["state"], rule["recurrences"], rule["opportunities"]) == ("adopted", 1, 2)
    event("rework", "f")
    assert advice()["route"] == "standard"
    assert not (shop / "AGENTS.md").exists()


def test_edit_in_sending_checkout_invalidates_report_for_unchanged_peer(shop):
    peer = shop.parent / "reader"
    git_out(shop, "worktree", "add", "--detach", str(peer))
    scope = ("--file", "src/orders.py")
    workflow(shop, "checkpoint", *scope, "--owner", "codex", "--progress", "passing", "--check", "orders")
    (shop / "ui.py").write_text("# sender changed\n")
    report, = workflow(peer, "brief", *scope)["worktrees"]
    assert report["invalidated"] == ["orders"] and report["source_changed"]
    git_out(shop, "worktree", "remove", str(peer))


def test_new_commands_are_in_the_helper_catalog():
    rows = json.loads(run_raw("commands", "--verbose").stdout)["commands"]
    assert {"workflow", "design"} <= {row["name"] for row in rows}


def test_reexported_python_and_typescript_names_find_downstream_consumers(shop):
    for path, text in {
        "src/__init__.py": "from .orders import load_order as fetch",
        "payments/client.py": "from src import fetch\nfetch()",
        "user.ts": "export class User {}",
        "entry.ts": "export { User as Member } from './user'",
        "tests/member.ts": "import { Member } from '../entry'\nnew Member()",
    }.items():
        (shop / path).parent.mkdir(exist_ok=True)
        (shop / path).write_text(text)
    brief = workflow(shop, "brief", "--file", "src/__init__.py", "--file", "entry.ts")
    assert {row["path"] for row in brief["callers"]} >= {"payments/client.py", "tests/member.ts"}
    assert brief["route"] == "deep" and "tests/member.ts" in brief["tests"]


def test_missing_main_and_unborn_history_offer_no_accepted_precedents(shop):
    git_out(shop, "branch", "-m", "topic")
    fresh = shop.parent / "unborn"
    fresh.mkdir()
    git_out(fresh, "init", "-q", "-b", "main")
    for checkout in (shop, fresh):
        brief = workflow(checkout, "brief", "--file", "src/orders.py")
        assert brief["base"] is None and not brief["examples"] and brief["gaps"]


@pytest.mark.parametrize("name,expected", [("requirements.txt", "deep"), ("CMakeLists.txt", "deep"),
                                          ("clock.py", "lean"), ("uv.lock", "deep"), ("README.md", "direct")])
def test_workflow_route_treats_build_inputs_separately_from_prose(shop, name, expected):
    assert workflow(shop, "brief", "--file", name)["route"] == expected


def test_brief_never_refreshes_the_team_board_implicitly(shop, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import Mock
    from forge_test_helpers import load_zagrosi_module

    module = load_zagrosi_module().workflow_brief
    context = {}
    observe = Mock(return_value=None)
    monkeypatch.setattr(module.team, "configured", lambda root: True)
    monkeypatch.setattr(module.team, "workspace", lambda root: nullcontext(context))
    monkeypatch.setattr(module.team, "_observe", observe)
    module.brief(shop, SimpleNamespace(workflow_files=["ui.py"], high_risk=False, base=None))
    observe.assert_called_once_with(context, offline=True)


@pytest.mark.parametrize("path,source", [("entry.ts", "export * from './user'"), ("src/__init__.py", "from .orders import *")])
def test_wildcard_exports_are_explicitly_uncertain(shop, path, source):
    (shop / path).write_text(source)
    brief = workflow(shop, "brief", "--file", path)
    assert brief["route"] == "standard" and any("wildcard" in gap.lower() for gap in brief["gaps"])
