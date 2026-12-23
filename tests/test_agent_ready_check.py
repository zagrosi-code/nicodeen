"""What keeps a codebase easy to find the way in: ceilings that only fall, and a check that says what broke them."""

import json

from forge_test_helpers import run_raw
from test_agent_ready import ask, shop  # noqa: F401
from test_undo import git, write


def test_ceilings_only_fall(shop):  # noqa: F811
    write(shop, {"shop/orders.py": '"""Orders."""\n' + "ORDER = 1\n" * 5000})
    git(shop, "add", "-A")
    git(shop, "commit", "-qm", "Take orders")
    kept = ask(shop, "--keep")
    file = shop / ".nicodeen/agent-ready.json"
    assert json.loads(file.read_text())["sizes"] == {"shop/orders.py": 50_014} and kept["success"]
    assert ask(shop, "--check")["success"]
    write(shop, {"shop/orders.py": '"""Orders."""\n' + "ORDER = 1\n" * 6000})
    report = ask(shop, "--check", code=1)
    assert [(item["kind"], item["path"]) for item in report["broken"]] == [("size", "shop/orders.py")]
    ask(shop, "--keep")
    assert json.loads(file.read_text())["sizes"] == {"shop/orders.py": 50_014}
    write(shop, {"shop/orders.py": '"""Orders."""\n' + "ORDER = 1\n" * 4500})
    ask(shop, "--keep")
    assert json.loads(file.read_text())["sizes"] == {"shop/orders.py": 45_014}


def test_the_check_runs_from_the_command_line(shop):  # noqa: F811
    run = run_raw("agent-ready", "--target-dir", str(shop), "--check", "--pretty")
    assert run.returncode == 1 and "--keep" in run.stdout
