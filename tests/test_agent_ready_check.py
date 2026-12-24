"""What keeps a codebase easy to find the way in: ceilings that only fall, and a check that says what broke them."""

import json

import pytest

from forge_test_helpers import run_raw
from test_agent_ready import ask, commit, shop  # noqa: F401
from test_undo import git, write

FILE = ".nicodeen/agent-ready.json"


def orders(lines):
    return '"""Orders."""\n' + "ORDER = 1\n" * lines


def broken(root):
    return [(item["kind"], item["path"]) for item in ask(root, "--check", code=1)["broken"]]


def test_ceilings_only_fall(shop):  # noqa: F811
    commit(shop, {"shop/orders.py": orders(5000)}, "Take orders")
    kept = ask(shop, "--keep")
    file = shop / FILE
    assert json.loads(file.read_text())["sizes"] == {"shop/orders.py": 50_014} and kept["success"]
    assert ask(shop, "--check")["success"]
    write(shop, {"shop/orders.py": orders(6000)})
    assert broken(shop) == [("size", "shop/orders.py")]
    ask(shop, "--keep")
    assert json.loads(file.read_text())["sizes"] == {"shop/orders.py": 50_014}
    write(shop, {"shop/orders.py": orders(4500)})
    ask(shop, "--keep")
    assert json.loads(file.read_text())["sizes"] == {"shop/orders.py": 45_014}


def test_the_check_runs_from_the_command_line(shop):  # noqa: F811
    run = run_raw("agent-ready", "--target-dir", str(shop), "--check", "--pretty")
    assert run.returncode == 1 and "--keep" in run.stdout
    run = run_raw("agent-ready", "--target-dir", str(shop), "--keep", "--pretty")
    assert run.returncode == 0 and FILE in run.stdout and (shop / FILE).is_file()
    write(shop, {"shop/orders.py": orders(5000)})
    run = run_raw("agent-ready", "--target-dir", str(shop), "--check", "--pretty")
    assert run.returncode == 1 and "[size] shop/orders.py: 50,014 bytes; one read shows 40,000" in run.stdout and "--split" in run.stdout


def test_a_file_may_grow_a_little_and_move(shop):  # noqa: F811
    commit(shop, {"shop/orders.py": orders(5000)}, "Take orders")
    ask(shop, "--keep")
    commit(shop, {"shop/orders.py": orders(5200)}, "Take orders by phone")
    assert ask(shop, "--check")["success"]
    (shop / "desk").mkdir()
    git(shop, "mv", "shop/orders.py", "desk/orders.py")
    assert ask(shop, "--check")["success"]
    git(shop, "commit", "-qm", "Move the desk")
    assert ask(shop, "--check")["success"]
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["sizes"] == {"desk/orders.py": 50_014}


def test_a_new_file_says_what_it_is_for_where_all_others_do(shop):  # noqa: F811
    commit(shop, {f"shop/part{number}.py": f'"""Part {number} of the shop and what it sells."""\n' for number in range(12)}, "Sell parts")
    assert ask(shop, "--keep")["ceilings"]["silent"] == {".py": 1}  # The version.
    commit(shop, {"shop/spoken.py": '"""What a customer said on the phone."""\n'}, "Write calls down")
    assert ask(shop, "--check")["success"]
    write(shop, {"shop/mute.py": "def dial(): ...\n"})
    assert broken(shop) == [("silent", "shop/mute.py")]


def test_what_a_tool_writes_does_not_creep_in(shop):  # noqa: F811
    ask(shop, "--keep")
    words = "// remind customers of overdue invoices, reserve only free items\n"
    commit(shop, {f"shop/static/dist/chunk{number}.js": words + "var a=1;" * 9000 for number in range(3)}, "Add the front end")
    assert broken(shop) == [("flood", "shop/static/dist/")]


def test_changes_that_can_no_longer_be_found_fail_the_check(shop):  # noqa: F811
    things = ["kettle", "ladder", "mirror", "napkin", "orange", "pillow"]
    commit(shop, {f"shop/{thing}.py": f'"""Sell every {thing} we have."""\nPRICE = 1\n' for thing in things}, "Sell things")
    for thing in things:
        commit(shop, {f"shop/{thing}.py": f'"""Sell every {thing} we have."""\nPRICE = 1\nWEIGHT = measured("{thing}", unit="gram")\n'}, f"Weigh the {thing} before sending")
    kept = ask(shop, "--keep")
    assert ask(shop, "--check")["since_kept"] == {"changes": 9, "then": 8, "now": 8} and kept["written"]
    write(shop, {f"shop/old/{number}.py": "# weigh kettle ladder mirror napkin orange pillow sending\n" * 600 for number in range(4)})
    report = ask(shop, "--check", code=1)
    assert [item["kind"] for item in report["broken"]] == ["found"] and "it was 8" in report["broken"][0]["text"]


def test_a_check_that_cannot_compare_says_why(shop, tmp_path):  # noqa: F811
    ask(shop, "--keep")
    commit(shop, {}, "Keep it easy to find the way")
    git(tmp_path, "clone", "-q", "--depth", "1", shop.as_uri(), "clone")
    assert "fetch-depth: 0" in ask(tmp_path / "clone", "--check", code=1)["error"]
    file = shop / FILE
    held = json.loads(file.read_text())
    file.write_text(json.dumps(held | {"version": 0}))
    report = ask(shop, "--check")
    assert report["success"] and "--keep" in report["note"] and report["since_kept"] is None
    ask(shop, "--keep")
    assert json.loads(file.read_text()) == held
    file.write_text(json.dumps(held | {"sizes": 3}))
    assert FILE in ask(shop, "--check", code=1)["error"]


@pytest.mark.parametrize("args", [["--keep", "--check"], ["--split", "a.py", "--issues"]])
def test_one_thing_at_a_time(shop, args):  # noqa: F811
    assert "not allowed with" in run_raw("agent-ready", "--target-dir", str(shop), *args).stderr
