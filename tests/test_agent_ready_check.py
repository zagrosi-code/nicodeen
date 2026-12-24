"""What keeps a codebase easy to find the way in: ceilings that only fall, and a check that says what broke them."""

import json
import re
import shutil

import pytest

from forge_test_helpers import ROOT, run_raw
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
    shutil.move(shop / "desk/orders.py", shop / "orders.py")  # Git has not heard of this one.
    assert ask(shop, "--check")["success"]


def test_a_new_file_says_what_it_is_for_where_all_others_do(shop):  # noqa: F811
    commit(shop, {f"shop/part{number}.py": f'"""Part {number} of the shop and what it sells."""\n' for number in range(12)}, "Sell parts")
    assert ask(shop, "--keep")["ceilings"]["silent"] == {".py": 1}  # The version.
    commit(shop, {"shop/spoken.py": '"""What a customer said on the phone."""\n'}, "Write calls down")
    assert ask(shop, "--check")["success"]
    commit(shop, {"shop/__init__.py": "from .spoken import *\n"}, "Pass on what was said")  # It holds nothing itself.
    assert ask(shop, "--check")["success"]
    commit(shop, {"shop/mute.py": "def dial(): ...\n"}, "Dial")
    assert broken(shop) == [("silent", "shop/mute.py")]
    write(shop, {"shop/another.py": "def hang_up(): ...\n"})  # The newest are named first, as many as there are too many.
    assert broken(shop) == [("silent", "shop/another.py"), ("silent", "shop/mute.py")]
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["silent"] == {".py": 1}


def test_what_a_tool_writes_does_not_creep_in(shop):  # noqa: F811
    chunk = "// remind customers of overdue invoices, reserve only free items\n" + "var a=1;" * 9000
    commit(shop, {"desk/dist/chunk0.js": chunk}, "Build the desk")
    assert json.loads((shop / FILE).read_text())["floods"] == ["desk/dist/chunk0.js"] if ask(shop, "--keep") else False
    commit(shop, {f"shop/static/dist/chunk{number}.js": chunk for number in range(3)}, "Add the front end")
    assert broken(shop) == [("flood", "shop/static/dist/")]
    ask(shop, "--keep")  # Which raises nothing. A person may.
    assert broken(shop) == [("flood", "shop/static/dist/")]
    held = json.loads((shop / FILE).read_text())
    (shop / FILE).write_text(json.dumps(held | {"floods": ["desk/dist/chunk0.js", "shop/static/dist/"]}))
    assert ask(shop, "--check")["success"]


def test_changes_that_can_no_longer_be_found_fail_the_check(shop):  # noqa: F811
    things = ["kettle", "ladder", "mirror", "napkin", "orange", "pillow"]
    sold = {f"shop/{thing}.py": f'"""Weigh every {thing} we have before sending."""\nPRICE = 1\n' for thing in things}
    commit(shop, sold, "Sell things")
    for thing, (path, text) in zip(things, sold.items()):
        commit(shop, {path: f'{text}WEIGHT = measured("{thing}", unit="gram")\n'}, f"Weigh the {thing} before sending")
    kept = ask(shop, "--keep")
    assert ask(shop, "--check")["since_kept"] == {"changes": 9, "then": 8, "now": 8} and kept["written"]

    def bury(*names):
        write(shop, {f"shop/old/{name}{number}.py": f"# weigh the {name} before sending\n" * 1100 for name in names for number in range(3)})

    bury(*things[:3])  # A project that grows loses some.
    report = ask(shop, "--check")
    assert report["success"] and report["since_kept"] == {"changes": 9, "then": 8, "now": 5}
    ask(shop, "--keep")  # They stay on the list, or small losses would add up.
    bury(*things[:4])
    report = ask(shop, "--check", code=1)
    assert [item["kind"] for item in report["broken"]] == ["found"] and "find 4 of 9 kept changes in time; it was 8" in report["broken"][0]["text"]
    # Four lost and two that were not found before may be chance.
    held = json.loads((shop / FILE).read_text())
    found = held["found"].split()
    write(shop, {FILE: json.dumps(held | {"found": " ".join(found[2:]), "missed": " ".join([held["missed"], *found[:2]])})})
    report = ask(shop, "--check")
    assert report["success"] and report["since_kept"] == {"changes": 9, "then": 6, "now": 4}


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
    for wrong in ({"sizes": 3}, {"sizes": {"shop/mail.py": "big"}}, {"silent": {".py": True}}, {"floods": [1]}, {"found": ["a"]}, {"version": "1"}):
        file.write_text(json.dumps(held | wrong))
        assert FILE in ask(shop, "--check", code=1)["error"]
    file.write_text(json.dumps(held | {"found": "", "missed": ""}))
    assert "No past change was kept" in ask(shop, "--check")["note"]


@pytest.mark.parametrize("args", [["--keep", "--check"], ["--split", "a.py", "--issues"]])
def test_one_thing_at_a_time(shop, args):  # noqa: F811
    assert "not allowed with" in run_raw("agent-ready", "--target-dir", str(shop), *args).stderr


def test_the_guide_for_ci_names_a_release_that_has_this_check():
    entries = re.split(r"(?m)^## (\d+\.\d+\.\d+)\b", (ROOT / "docs/releases.md").read_text(encoding="utf-8"))
    first = [version for version, text in zip(entries[1::2], entries[2::2]) if "agent-ready --check" in text][-1]
    named = re.findall(r"--branch v([\d.]+) ", (ROOT / "docs7/ci.mdx").read_text(encoding="utf-8"))
    assert named and all([*map(int, version.split("."))] >= [*map(int, first.split("."))] for version in named)
