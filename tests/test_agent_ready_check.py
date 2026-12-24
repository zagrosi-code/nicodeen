"""What keeps a codebase easy to find the way in: ceilings that only fall, and a check that says what broke them."""

import json
import os
import re
import shutil
import subprocess
import time

import pytest

from forge_test_helpers import ROOT, run_raw
from search_support import STOCK, ask, commit, forge, shop
from test_undo import git, write

FILE = ".nicodeen/agent-ready.json"


def orders(lines):
    return '"""Orders."""\n' + "ORDER = 1\n" * lines


def broken(root):
    return [(item["kind"], item["path"]) for item in ask(root, "--check", code=1)["broken"]]


def test_ceilings_only_fall(shop):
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


def test_the_check_runs_from_the_command_line(shop):
    run = run_raw("agent-ready", "--target-dir", str(shop), "--check", "--pretty")
    assert run.returncode == 1 and "--keep" in run.stdout
    run = run_raw("agent-ready", "--target-dir", str(shop), "--keep", "--pretty")
    assert run.returncode == 0 and FILE in run.stdout and (shop / FILE).is_file()
    write(shop, {"shop/orders.py": orders(5000)})
    run = run_raw("agent-ready", "--target-dir", str(shop), "--check", "--pretty")
    assert run.returncode == 1 and "[size] shop/orders.py: 50,014 bytes; one read shows 40,000" in run.stdout and "--split" in run.stdout
    assert "Of 3 kept changes, searches find 2 in time; it was 2." in run.stdout


def test_a_file_may_grow_a_little_and_move(shop):
    commit(shop, {"shop/orders.py": orders(5000)}, "Take orders")
    ask(shop, "--keep")
    commit(shop, {"shop/orders.py": orders(5200)}, "Take orders by phone")
    assert ask(shop, "--check")["success"]
    (shop / "desk").mkdir()
    git(shop, "mv", "shop/orders.py", "desk/orders.py")
    assert ask(shop, "--check")["success"]
    git(shop, "commit", "-qm", "Move the desk")
    assert ask(shop, "--check")["success"]
    commit(shop, {"desk/orders.py": orders(5200).replace("ORDER", "CALLS")}, "Call them calls")
    assert ask(shop, "--check")["success"]
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["sizes"] == {"desk/orders.py": 50_014}
    shutil.move(shop / "desk/orders.py", shop / "taken.py")  # Git has not heard of this one.
    assert ask(shop, "--check")["success"]
    shutil.copy(shop / "taken.py", shop / "twice.py")  # One of them is new.
    assert broken(shop) == [("size", "twice.py")]


def test_a_short_file_left_in_its_place_does_not_keep_the_ceiling(shop):
    commit(shop, {"shop/orders.py": orders(5000)}, "Take orders")
    ask(shop, "--keep")
    write(shop, {"shop/desk/orders.py": orders(5000), "shop/orders.py": "from shop.desk.orders import *\n"})
    assert ask(shop, "--check")["success"]
    commit(shop, {}, "Move the orders to the desk")
    assert ask(shop, "--check")["success"]
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["sizes"] == {"shop/desk/orders.py": 50_014}
    write(shop, {"shop/orders.py": orders(5000)})  # It has none to come back to.
    assert broken(shop) == [("size", "shop/orders.py")]


DESK, MAIL = '"""The desk."""\n' + "DESK = 1\n" * 5000, '"""The mail."""\n' + "MAIL = 1\n" * 9000


@pytest.fixture
def two(shop):
    """A shop with two long files under ceilings that are committed."""
    commit(shop, {"shop/desk.py": DESK, "shop/new_desk.py": MAIL}, "Write a desk, and a new one")
    ask(shop, "--keep")
    commit(shop, {}, "Keep it so")
    return shop


@pytest.mark.parametrize("told", ["not at all", "in one commit", "in two"])
@pytest.mark.parametrize("old", ["set aside", "gone"])
def test_a_file_that_takes_the_name_of_another_brings_its_ceiling(two, told, old):
    if old == "gone":
        (two / "shop/desk.py").unlink()
    else:
        (two / "shop/desk.py").rename(two / "shop/old_desk.py")
    if told == "in two":
        commit(two, {}, "Clear the desk")
    (two / "shop/new_desk.py").rename(two / "shop/desk.py")
    if told != "not at all":
        commit(two, {}, "Take the new desk")
    assert ask(two, "--check")["success"]
    write(two, {"shop/desk.py": MAIL + "MAIL = 1\n" * 600})
    assert broken(two) == [("size", "shop/desk.py")]
    ask(two, "--keep")
    assert json.loads((two / FILE).read_text())["sizes"] == {"shop/desk.py": len(MAIL)} | ({"shop/old_desk.py": len(DESK)} if old == "set aside" else {})


def test_a_file_that_grew_is_no_other_one(two):
    write(two, {"shop/desk.py": DESK + "DESK = 1\n" * 5000})
    assert broken(two) == [("size", "shop/desk.py")]
    commit(two, {}, "Fill the desk")
    assert broken(two) == [("size", "shop/desk.py")]
    # Nor is one that says something else now, whether the other one is still there or not.
    write(two, {"shop/desk.py": '"""Trips."""\n' + "TRIP = 1\n" * 9000})
    for _ in range(2):
        [grown] = ask(two, "--check", code=1)["broken"]
        assert grown["path"] == "shop/desk.py" and f"it was kept at {len(DESK):,} and may pass that by 5%" in grown["text"]
        (two / "shop/new_desk.py").unlink(missing_ok=True)


@pytest.mark.parametrize("kept", ["committed", "not committed"])
def test_names_that_files_had_before_do_not_lead_astray(shop, kept):
    commit(shop, {"shop/desk.py": DESK}, "Write a desk")
    git(shop, "mv", "shop/desk.py", "shop/old_desk.py")
    git(shop, "commit", "-qm", "Set the desk aside")
    commit(shop, {"shop/desk.py": MAIL}, "Write another")
    ask(shop, "--keep")
    if kept == "committed":
        commit(shop, {}, "Keep it so")
    assert ask(shop, "--check")["success"]
    git(shop, "mv", "shop/desk.py", "shop/till.py")
    git(shop, "commit", "-qm", "Call it a till")
    assert ask(shop, "--check")["success"]
    git(shop, "mv", "shop/old_desk.py", "shop/desk.py")
    git(shop, "commit", "-qm", "Take the old desk again")
    assert ask(shop, "--check")["success"]
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["sizes"] == {"shop/desk.py": len(DESK), "shop/till.py": len(MAIL)}


@pytest.mark.parametrize("told", ["in one commit with the ceilings", "there, where another one went", "before them", "not at all"])
def test_a_file_that_was_moved_before_it_was_kept_may_be_rewritten(shop, told):
    commit(shop, {"shop/desk.py": "LAMPS = 1\n" * 20}, "Write a desk")
    git(shop, "mv", "shop/desk.py", "shop/lamp.py")
    git(shop, "commit", "-qm", "Make a lamp of it")
    commit(shop, {"shop/orders.py": MAIL, "shop/calls.py": orders(5000)}, "Take orders")
    git(shop, "mv", "shop/orders.py", "shop/desk.py")
    if told == "before them":
        git(shop, "commit", "-qm", "Call it a desk")
    ask(shop, "--keep")
    if told == "there, where another one went":
        (shop / "shop/calls.py").unlink()
    if told != "not at all":
        commit(shop, {}, "Keep it so")
    (shop / "shop/calls.py").unlink(missing_ok=True)
    assert ask(shop, "--check")["success"]
    write(shop, {"shop/desk.py": DESK})
    assert ask(shop, "--check")["success"]


def test_a_ceiling_goes_to_no_file_that_has_one_or_was_not_read(forge, shop, monkeypatch):
    commit(shop, {"shop/orders.py": orders(6000), "shop/calls.py": orders(5000)}, "Take orders")
    ask(shop, "--keep")
    (shop / "shop/orders.py").unlink()
    write(shop, {"shop/calls.py": orders(5800)})
    assert broken(shop) == [("size", "shop/calls.py")]
    write(shop, {"shop/calls.py": orders(5000), "shop/trips.py": orders(20_000)})
    monkeypatch.setattr(forge.change_snapshot, "MAX_BYTES", 100_000)
    assert [item["path"] for item in forge.ceilings.check(shop, 300)["broken"]] == ["shop/trips.py"]


@pytest.mark.parametrize("told", [True, False])
@pytest.mark.parametrize(("same", "found"), [(0, [("size", "travel/orders.py")]), (2499, [("size", "travel/orders.py")]), (2500, [])])
def test_only_a_file_with_half_the_lines_takes_over_a_ceiling(shop, told, same, found):
    commit(shop, {"shop/orders.py": orders(4999)}, "Take orders")
    ask(shop, "--keep")
    (shop / "shop/orders.py").unlink()
    write(shop, {"travel/orders.py": '"""Trips."""\n' + "ORDER = 1\n" * same + "TRIP = 1\n" * (4999 - same)})
    if told:
        commit(shop, {}, "Sell trips instead")
    assert [(item["kind"], item["path"]) for item in ask(shop, "--check", code=1 if found else 0)["broken"]] == found


def test_a_file_that_no_commit_knows_leaves_its_ceiling_to_one_of_its_size(shop):
    write(shop, {"shop/orders.py": orders(6000)})
    ask(shop, "--keep")
    (shop / "shop/orders.py").rename(shop / "orders.py")
    assert ask(shop, "--check")["success"]
    (shop / "orders.py").unlink()
    write(shop, {"travel/orders.py": '"""Trips."""\n' + "TRIP = 1\n" * 5000})
    assert broken(shop) == [("size", "travel/orders.py")]


def test_a_project_without_commits_has_ceilings_too(tmp_path):
    git(tmp_path, "init", "-q")
    write(tmp_path, {"shop/orders.py": orders(6000)})
    ask(tmp_path, "--keep")
    (tmp_path / "shop/orders.py").rename(tmp_path / "orders.py")
    assert ask(tmp_path, "--check")["success"]
    write(tmp_path, {"orders.py": orders(5000)})
    assert broken(tmp_path) == [("size", "orders.py")]  # Nothing shows any more that it is the one that was kept.


@pytest.mark.parametrize("told", ["not at all", "after them", "with them", "before them"])
def test_two_files_may_change_names(shop, told):
    commit(shop, {"shop/desk.py": DESK, "shop/mail.py": MAIL}, "Write a desk and mail")
    ask(shop, "--keep")
    if told in ("not at all", "after them"):
        commit(shop, {}, "Keep it so")
    write(shop, {"shop/desk.py": MAIL, "shop/mail.py": DESK})
    if told == "before them":
        git(shop, "commit", "-qam", "Change their names")  # Which leaves the ceilings out, as Git does not know them yet.
    if told != "not at all":
        commit(shop, {}, "Keep it so")
    assert ask(shop, "--check")["success"]
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["sizes"] == {"shop/desk.py": len(MAIL), "shop/mail.py": len(DESK)}
    write(shop, {"shop/mail.py": DESK * 2})
    assert broken(shop) == [("size", "shop/mail.py")]


@pytest.mark.parametrize("known", ["kept for the first time", "lowered"])
def test_a_move_may_be_committed_before_the_ceilings(shop, known):
    commit(shop, {"shop/desk.py": DESK if known != "lowered" else DESK + "DESK = 1\n" * 200, "shop/mail.py": MAIL}, "Write a desk")
    ask(shop, "--keep")
    if known == "lowered":
        commit(shop, {}, "Keep it so")
        write(shop, {"shop/desk.py": DESK})
        ask(shop, "--keep")
    git(shop, "mv", "shop/desk.py", "shop/counter.py")
    git(shop, "commit", "-qm", "Call it a counter", "--", "shop")
    git(shop, "mv", "shop/mail.py", "shop/desk.py")
    git(shop, "commit", "-qm", "Take the mail to the desk", "--", "shop")
    assert ask(shop, "--check")["success"]
    commit(shop, {}, "Keep it so")
    assert ask(shop, "--check")["success"]
    write(shop, {"shop/counter.py": DESK.replace("DESK", "BELL")})
    assert ask(shop, "--check")["success"]
    write(shop, {"shop/counter.py": DESK + "DESK = 1\n" * 600})
    [grown] = ask(shop, "--check", code=1)["broken"]
    assert grown["path"] == "shop/counter.py" and f"it was kept at {len(DESK):,} as shop/desk.py and may pass that by 5%" in grown["text"]


def test_the_new_one_of_two_files_is_told(shop):
    commit(shop, {"shop/till.py": DESK, "shop/mail.py": MAIL}, "Write a till")
    ask(shop, "--keep")
    git(shop, "mv", "shop/till.py", "shop/till2.py")
    commit(shop, {}, "Move and hold")
    write(shop, {"shop/bar.py": DESK})  # A copy is new, wherever its name stands in the alphabet.
    assert broken(shop) == [("size", "shop/bar.py")]
    (shop / "shop/bar.py").unlink()
    # So is what stands in the place of a file that went elsewhere.
    (shop / "shop/mail.py").rename(shop / "shop/post.py")
    write(shop, {"shop/mail.py": '"""Trips."""\n' + "TRIP = 1\n" * 6000})
    assert broken(shop) == [("size", "shop/mail.py")]


def test_a_new_file_takes_no_ceiling_from_one_that_moved(two):
    git(two, "mv", "shop/desk.py", "shop/till.py")
    ask(two, "--keep")  # No commit knows what the till holds.
    write(two, {"shop/answers.py": '"""Answers."""\n' + "ANSWER = 1\n" * 4000})
    assert broken(two) == [("size", "shop/answers.py")]
    ask(two, "--keep")
    assert json.loads((two / FILE).read_text())["sizes"] == {"shop/new_desk.py": len(MAIL), "shop/till.py": len(DESK)}
    (two / "shop/answers.py").unlink()
    (two / "shop/new_desk.py").rename(two / "shop/answers.py")  # Nor does one that is known by what it says, and that grew to the size of the till.
    write(two, {"shop/answers.py": MAIL + "MAIL = 1\n" * 600, "shop/till.py": '"""The till."""\n' + "DESK = 1\n" * 9500})
    ask(two, "--keep")
    assert [item["path"] for item in ask(two, "--check", code=1)["broken"]] == ["shop/answers.py", "shop/till.py"]


def test_files_may_move_again_before_their_ceilings_are_committed(two):
    git(two, "mv", "shop/new_desk.py", "shop/till.py")
    git(two, "mv", "shop/desk.py", "shop/new_desk.py")
    ask(two, "--keep")
    git(two, "mv", "shop/till.py", "shop/desk.py")
    assert ask(two, "--check")["success"]  # The last commit holds something else under the name that one of them was kept by.
    ask(two, "--keep")
    assert json.loads((two / FILE).read_text())["sizes"] == {"shop/desk.py": len(MAIL), "shop/new_desk.py": len(DESK)}


def test_a_file_may_move_on_after_it_took_the_name_of_another(two):
    (two / "shop/new_desk.py").replace(two / "shop/desk.py")
    ask(two, "--keep")
    git(two, "mv", "shop/desk.py", "shop/till.py")
    commit(two, {}, "Make a till of the new desk")
    assert ask(two, "--check")["success"]  # What Git holds under the kept name is the desk that is gone.


def test_files_that_changed_names_between_their_ceilings_and_the_commit(two):
    commit(two, {"shop/client.py": '"""Clients."""\n' + "CLIENT = 1\n" * 6000}, "Write clients")
    ask(two, "--keep")
    held = json.loads((two / FILE).read_text())
    held["sizes"]["shop/client.py"] = (two / "shop/client.py").stat().st_size
    commit(two, {FILE: json.dumps(held)}, "Let it be so big")
    git(two, "mv", "shop/client.py", "shop/clients.py")
    ask(two, "--keep")
    for old, new in (("desk", "aside"), ("new_desk", "desk"), ("aside", "new_desk")):
        (two / f"shop/{old}.py").rename(two / f"shop/{new}.py")
    commit(two, {}, "Change the names of three files at once")
    assert ask(two, "--check")["success"]  # The commit before it holds only two of the three names, but both of them as they were kept.


def test_a_ceiling_that_no_commit_explains_may_be_that_of_a_file_without_one(shop):
    client, desk, mail = (f'"""The {name}."""\n' + f"{name.upper()} = 1\n" * lines for name, lines in (("client", 6000), ("desk", 5500), ("mail", 5200)))
    commit(shop, {"shop/client.py": client, "shop/desk.py": desk, "shop/mail.py": mail}, "Write clients, a desk and mail")
    (shop / "shop/mail.py").replace(shop / "shop/desk.py")
    (shop / "shop/client.py").rename(shop / "shop/till.py")
    ask(shop, "--keep")
    write(shop, {"shop/desk.py": client, "shop/till.py": mail[:-4000]})  # The two change names, and one gets much shorter.
    assert ask(shop, "--check")["success"]
    write(shop, {"shop/answers.py": '"""Answers."""\n' + "ANSWER = 1\n" * 4000})
    assert broken(shop) == [("size", "shop/answers.py")]


def test_a_person_may_raise_the_ceiling_of_a_file_that_moved(two):
    git(two, "mv", "shop/desk.py", "shop/till.py")
    write(two, {"shop/till.py": DESK + "DESK = 1\n" * 1000})
    assert broken(two) == [("size", "shop/till.py")]
    held = json.loads((two / FILE).read_text())
    held["sizes"]["shop/till.py"] = len(DESK) + 9000  # Beside that of its old name.
    write(two, {FILE: json.dumps(held)})
    assert ask(two, "--check")["success"]


def test_a_file_that_grew_a_little_before_it_was_kept_again_moves_with_its_ceiling(shop):
    held = {f"shop/{name}.py": f'"""The {name}."""\n' + f"{name.upper()} = 1\n" * 5000 for name in ("client", "desk", "mail", "new_client")}
    commit(shop, held, "Write clients, a desk and mail")
    ask(shop, "--keep")
    commit(shop, {}, "Keep it so")
    commit(shop, {path: held[path] + "MORE = 1\n" * 100 for path in ("shop/desk.py", "shop/mail.py")}, "Do a little more at the desk")
    for old, new in (("client", "old_client"), ("new_client", "client")):
        git(shop, "mv", f"shop/{old}.py", f"shop/{new}.py")
        git(shop, "commit", "-qm", "Take the new client")
    git(shop, "rm", "-q", "shop/old_client.py")
    ask(shop, "--keep")
    commit(shop, {}, "Keep what is left")
    git(shop, "mv", "shop/desk.py", "shop/till.py")
    assert ask(shop, "--check")["success"]  # The client did not change, and once another file was called so.
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["sizes"] == {f"shop/{new}.py": len(held[f"shop/{old}.py"]) for old, new in (("new_client", "client"), ("mail", "mail"), ("desk", "till"))}


def test_many_files_that_share_most_lines_are_told_apart_in_no_time(forge):
    shared = [f"result_{number} = look_up({number})\n" for number in range(1000)]
    held = {f"shop/table{number}.py": "".join([*shared, *(f"value_{number}_{line} = 1\n" for line in range(100))]) for number in range(250)}
    began = time.process_time()
    found = forge.moved_files._alike(held, {path.replace("shop/", "desk/"): text for path, text in held.items()} | {"licence.py": "".join(shared)})
    assert time.process_time() - began < 10  # It takes half a second. Going through all that hold a line, for each line of each file, took a minute.
    assert {path.replace("desk/", "shop/"): names for path, names in found.items() if path != "licence.py"} == {path: {path: 1.0} for path in held}
    assert len(found["licence.py"]) == 250  # It has no line of its own, by which it could be told.


def test_a_new_file_says_what_it_is_for_where_all_others_do(shop):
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
    write(shop, {f"shop/{name}.py": f'"""What the shop needs to {name}."""\nneeded = 1\n' for name in ("version", "mute", "another")})
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["silent"] == {".py": 0}


@pytest.mark.parametrize(("sources", "old", "held"), [
    ({"unread": {"shop/till.py": "Permission denied"}}, {}, {}), ({"unread": {"shop/till.py": "Permission denied"}}, {".py": 3}, {".py": 2}),
    ({"unread": {"shop/till.py": "all past its first 16 MiB"}, "code": {"shop/till.py": ""}}, {}, {".py": 1}),  # Its start was read.
    ({"unread": {"shop/till.py": "Permission denied"}, "hidden": {"shop/till.py"}}, {}, {".py": 1}), ({"unread": {"shop/till.py": "not text"}}, {".py": 3}, {".py": 1}),
    ({"unread": {"dist/till.py": "Permission denied"}}, {}, {".py": 1}), ({"unread": {"shop/till.go": "Permission denied"}}, {}, {".py": 1})])
def test_first_lines_are_held_where_all_were_read(forge, sources, old, held):
    assert forge.ceilings._spoken(forge.own_code.Sources(**sources), {".py": (["shop/version.py"], 12)}, old) == held


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs POSIX permissions that bind the caller")
def test_a_file_that_is_closed_to_this_user_may_say_nothing(shop):
    commit(shop, {f"shop/part{number}.py": f'"""Part {number} of the shop and what it sells."""\n' for number in range(12)}, "Sell parts")
    write(shop, {"shop/orders.py": orders(5000)})
    closed = [shop / "shop/version.py", shop / "shop/orders.py"]  # Both say too little, and the size of the second shows from outside.
    for first in (True, False):
        for path in closed:
            path.chmod(0)
        try:
            report = ask(shop, "--keep")
        finally:
            for path in closed:
                path.chmod(0o644)
        assert report["ceilings"] == {"sizes": 1, "floods": 0, "silent": {} if first else {".py": 2}} and len(report["not_looked_at"]) == 2
        assert ask(shop, "--check")["success"] and ask(shop, "--keep")["ceilings"]["silent"] == {".py": 2}


@pytest.mark.parametrize(("spoken", "mute", "held"), [(8, 2, {".go": 2}), (7, 3, {}), (9, 0, {})])
def test_first_lines_are_held_from_ten_files_and_four_in_five_on(shop, spoken, mute, held):
    commit(shop, {f"desk/part{number}.go": ("// Sells what a customer asks for.\n" if number < spoken else "") + f"package desk\n\nfunc sell{number}() {{}}\n" for number in range(spoken + mute)}, "Sell parts")
    assert ask(shop, "--keep")["ceilings"]["silent"] == held


def test_a_silent_file_that_moved_with_the_ceilings_is_not_blamed(shop):
    commit(shop, {f"shop/part{number}.py": f'"""Part {number} of the shop and what it sells."""\n' for number in range(12)}, "Sell parts")
    git(shop, "mv", "shop/version.py", "shop/release.py")
    ask(shop, "--keep")
    commit(shop, {}, "Keep it so")
    commit(shop, {"shop/part3.py": "def sell3(): ...\n"}, "Say less")
    commit(shop, {"shop/release.py": "VERSION = 2\n\n\ndef version(): ...\n"}, "Tell the version")
    assert broken(shop) == [("silent", "shop/part3.py")]


def test_the_file_that_fell_silent_is_named(shop):
    commit(shop, {f"shop/part{number}.py": f'"""Part {number} of the shop and what it sells."""\n\n\ndef sell{number}(): ...\n' for number in range(12)}, "Sell parts")
    ask(shop, "--keep")
    commit(shop, {}, "Keep it so")
    write(shop, {"shop/part3.py": "def sell3(): ...\n"})
    assert broken(shop) == [("silent", "shop/part3.py")]
    commit(shop, {}, "Say less")
    # These changed later, but they said as little before, one of them in another place.
    commit(shop, {"shop/version.py": "VERSION = 2\n\n\ndef version(): ...\n"}, "Tell the version")
    assert broken(shop) == [("silent", "shop/part3.py")]
    (shop / "desk").mkdir()
    git(shop, "mv", "shop/version.py", "desk/version.py")
    git(shop, "commit", "-qm", "Tell it at the desk")
    assert broken(shop) == [("silent", "shop/part3.py")]
    # Of more than there are too many, the one that changed last is named.
    commit(shop, {"desk/version.py": '"""Which version this shop sells."""\nVERSION = 3\n'}, "Say what it is")
    assert ask(shop, "--check")["success"]
    commit(shop, {"shop/part7.py": "def sell7(): ...\n"}, "Say less of another one")
    commit(shop, {"shop/part1.py": (shop / "shop/part1.py").read_text() + "\n\nopen = True\n"}, "Open a part")
    assert broken(shop) == [("silent", "shop/part7.py")]


@pytest.mark.parametrize("told", [True, False])
def test_a_silent_file_may_change_its_language(shop, told):
    said = "// Sells what a customer asks for.\nexport function sell() {}\n"
    commit(shop, {f"web/part{number}.{kind}": said for number in range(12) for kind in ("js", "ts")} | {"web/cart.js": "export function total() {}\n", "web/desk.ts": "export function open() {}\n"}, "Build the web shop")
    ask(shop, "--keep")
    commit(shop, {}, "Keep it so")
    git(shop, "mv", "web/cart.js", "web/cart.ts")
    if told:
        git(shop, "commit", "-qm", "Give the cart types")
    assert ask(shop, "--check")["success"]
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["silent"] == {".js": 0, ".ts": 2}
    commit(shop, {}, "Keep that")
    commit(shop, {"web/desk.ts": "export function open() { return 1 }\n"}, "Open the desk")
    assert ask(shop, "--check")["success"]
    write(shop, {"web/till.ts": "export function pay() {}\n"})
    assert broken(shop) == [("silent", "web/till.ts")]


def test_what_a_tool_writes_does_not_creep_in(shop):
    chunk = "// remind customers of overdue invoices, reserve only free items\n" * 9 + "var a=1;" * 9000
    commit(shop, {"desk/dist/chunk0.js": chunk}, "Build the desk")
    assert json.loads((shop / FILE).read_text())["floods"] == ["desk/dist/chunk0.js"] if ask(shop, "--keep") else False
    commit(shop, {f"shop/static/dist/chunk{number}.js": chunk for number in range(3)}, "Add the front end")
    assert broken(shop) == [("flood", "shop/static/dist/")]
    ask(shop, "--keep")  # Which raises nothing. A person may.
    assert broken(shop) == [("flood", "shop/static/dist/")]
    held = json.loads((shop / FILE).read_text())
    (shop / FILE).write_text(json.dumps(held | {"floods": ["desk/dist/chunk0.js", "shop/static/dist/"]}))
    assert ask(shop, "--check")["success"]
    write(shop, {".ignore": "/desk/\n"})
    ask(shop, "--keep")  # What a search no longer sees is known no more, and so it may not come back.
    assert json.loads((shop / FILE).read_text())["floods"] == ["shop/static/dist/"]
    (shop / ".ignore").unlink()
    assert broken(shop) == [("flood", "desk/dist/chunk0.js")]


@pytest.mark.parametrize("told", ["not yet", "after the ceilings", "before them"])
def test_what_a_tool_wrote_may_move(shop, told):
    chunk = "// remind customers of overdue invoices, reserve only free items\n" * 9 + "var a=1;" * 9000
    client = "# Code generated by a tool. DO NOT EDIT.\n" + "# remind customers of overdue invoices, reserve only free items\n" * 1200
    commit(shop, {f"desk/dist/chunk{number}.js": chunk for number in range(3)} | {"api/client.py": client, "api/till.py": "OPEN = 1\n"}, "Build the desk")
    assert ask(shop, "--keep")["ceilings"]["floods"] == 2
    if told == "after the ceilings":
        commit(shop, {}, "Keep it so")
    git(shop, "mv", "desk", "counter")
    git(shop, "mv", "api/client.py", "shop/client.py")
    if told != "not yet":
        git(shop, "commit", "-qm", "Call the desk a counter")
    if told == "before them":
        commit(shop, {}, "Keep it so")
    assert ask(shop, "--check")["success"]
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["floods"] == ["counter/dist/", "shop/client.py"]
    commit(shop, {}, "Keep that")
    assert ask(shop, "--check")["success"]
    write(shop, {"counter/dist/chunk3.js": chunk, "shop/server.py": client})  # The folder was the tool's, and the shop is not.
    assert broken(shop) == [("flood", "shop/server.py")]


def test_keeping_again_takes_no_new_place_for_granted(shop):
    ask(shop, "--keep")
    commit(shop, {f"api/client{number}.py": "# Code generated by a tool. DO NOT EDIT.\nzebra = 1\n" for number in range(3)}, "Bring the interface")
    assert ask(shop, "--check")["success"]  # No past change came across them.
    ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["floods"] == []
    code = "# Code generated by a tool. DO NOT EDIT.\n" + "# remind customers of overdue invoices, reserve only free items\n" * 1200
    commit(shop, {f"api/client{number}.py": code for number in range(3)} | {"api/routes.json": '{"routes": ["invoice"]}\n'}, "Bring more of the interface")
    [flood] = ask(shop, "--check", code=1)["broken"]
    assert (flood["path"], flood["line"], flood["others"], flood["but"]) == ("api/", "/api/", ["api/routes.json"], "/api/*, !api/routes.json")
    assert "files that came in before it" in run_raw("agent-ready", "--target-dir", str(shop), "--check", "--pretty").stdout
    assert "Put /api/ into .ignore (/api/*, !api/routes.json leaves one of those in searches)" in flood["text"]


def test_what_a_tool_writes_is_held_against_newer_changes_too(shop):
    ask(shop, "--keep")
    commit(shop, {"shop/customs.py": "# taxes and duties\nbase = 0\n", "shop/till.py": "# coins and notes\nbase = 0\n"}, "Begin with taxes and the till")
    commit(shop, {"shop/customs.py": "# taxes and duties\nbase = 0\nrate_of_import = 20\n"}, "Taxes and duties")
    commit(shop, {"shop/till.py": "# coins and notes\nbase = 0\nlargest_accepted = 50\n"}, "Coins and notes")
    assert ask(shop, "--check")["success"]
    commit(shop, {f"generated/client{number}.py": "# taxes and duties, coins and notes\n" * 1200 for number in range(3)}, "Publish the client")
    assert broken(shop) == [("flood", "generated/")]


def test_sizes_are_those_on_disk(shop):
    commit(shop, {"shop/orders.py": orders(5000)}, "Take orders")
    ask(shop, "--keep")
    (shop / "shop/colors.py").write_bytes('"""Farben für Stoffe."""\n'.encode("latin-1") + ("# " + "é" * 90 + "\n").encode("latin-1") * 400)
    write(shop, {"shop/trips.py": orders(3998) + "# one\n"})
    assert ask(shop, "--check")["success"]  # 37 KB, though it takes twice as many bytes in UTF-8, and 40,000 bytes, which one read shows.
    write(shop, {"shop/orders.py": orders(1_700_000)})  # Too long to be read to its end.
    [grown] = ask(shop, "--check", code=1)["broken"]
    assert grown["path"] == "shop/orders.py" and grown["text"].startswith("17,000,014 bytes; it was kept at 50,014")


def test_programs_are_held_whatever_their_ending_looks_like(shop):
    long = "x = 1\n" * 8000
    write(shop, {f"shop/{name}": long for name in ("ORDERS.PY", "orders.html", "orders.css", "orders.sql", "orders.pl", "test_orders.py")})
    (shop / "shop/trips.py").write_bytes(long.encode("utf-16"))
    kept = ask(shop, "--keep")
    assert json.loads((shop / FILE).read_text())["sizes"] == {"shop/ORDERS.PY": 48_000} and kept["not_looked_at"] == ["shop/trips.py: not text"]
    assert ask(shop, "--check")["not_looked_at"] == kept["not_looked_at"]


@pytest.mark.parametrize(("module", "limit", "why"), [
    ("own_code", {"LONGEST": 1_100_000}, "all past its first 1 MiB"), ("change_snapshot", {"MAX_BYTES": 40_000, "MAX_TEXT": 2 << 20}, "beyond the first 0 MiB of text")])
def test_what_is_not_read_to_its_end_is_held_all_the_same(forge, shop, monkeypatch, module, limit, why):
    """Of more than 16 MiB only the start is read, and past 128 MiB of code nothing is."""
    for name, value in limit.items():
        monkeypatch.setattr(getattr(forge, module), name, value)
    commit(shop, {"shop/orders.py": orders(120_000)}, "Take orders")
    report = forge.ceilings.keep(shop, 300)
    assert json.loads((shop / FILE).read_text())["sizes"] == {"shop/orders.py": 1_200_014} and report["not_looked_at"] == [f"shop/orders.py: {why}"]
    assert forge.ceilings.check(shop, 300)["success"]
    (shop / "shop/orders.py").rename(shop / "shop/calls.py")
    assert forge.ceilings.check(shop, 300)["success"]  # By its size, since what it says is not read.
    # The first is too long, and one read shows the second. A tool wrote the others, as their name or first line says, but for a film.
    write(shop, {"shop/calls.py": orders(130_000).replace("ORDER", "CALLS"), "shop/trips.py": orders(3998) + "# one\n", "shop/dist/pack.py": "zebra = 1\n" * 120_000,
                 "shop/client.py": "# Code generated by a tool. DO NOT EDIT.\n" + "zebra = 1\n" * 120_000, "shop/dump.sql": "INSERT INTO zebras VALUES (1);\n" * 50_000})
    (shop / "shop/clip.ts").write_bytes(b"\0G" * 600_000)
    report = forge.ceilings.check(shop, 300)
    assert [(item["kind"], item["path"], item["text"]) for item in report["broken"]] == [("size", "shop/calls.py", "1,300,014 bytes; one read shows 40,000")]
    assert {f"shop/{name}: {why}" for name in ("calls.py", "client.py", "dist/pack.py", "dump.sql")} <= {*report["not_looked_at"]}
    assert f"Not looked at: shop/calls.py: {why}" in forge.ceilings.text(report)


def test_a_file_of_just_the_longest_that_is_read_is_read_whole(forge, shop, monkeypatch):
    write(shop, {"shop/orders.py": orders(120_000)})
    for longest, gaps in ((1_200_014, []), (1_200_013, ["shop/orders.py: all past its first 1 MiB"])):
        monkeypatch.setattr(forge.own_code, "LONGEST", longest)
        assert forge.own_code.read(shop).not_read == gaps


def test_only_so_much_of_the_long_files_is_read(forge, shop, monkeypatch):
    monkeypatch.setattr(forge.change_snapshot, "MAX_BYTES", 1_200_000)
    write(shop, {f"shop/{name}.py": orders(120_000) for name in ("calls", "orders", "trips")})
    report = forge.ceilings.keep(shop, 300)
    assert report["not_looked_at"] == ["shop/orders.py: after 1 MiB of other long files", "shop/trips.py: after 1 MiB of other long files"]
    assert json.loads((shop / FILE).read_text())["sizes"] == {f"shop/{name}.py": 1_200_014 for name in ("calls", "orders", "trips")}


def test_what_a_tool_writes_floods_a_search_at_any_length(forge, shop, monkeypatch):
    monkeypatch.setattr(forge.own_code, "LONGEST", 1_100_000)
    forge.ceilings.keep(shop, 300)
    write(shop, {"desk/dist/app.js": "// remind customers of overdue invoices, reserve only free items\n" * 9 + "var a=1;" * 150_000})
    assert [(item["kind"], item["path"]) for item in forge.ceilings.check(shop, 300)["broken"]] == [("flood", "desk/dist/app.js")]


def test_changes_that_can_no_longer_be_found_fail_the_check(shop):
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
    write(shop, {FILE: json.dumps(held | {"found": held["found"][2:], "missed": [*held["missed"], *held["found"][:2]]})})
    report = ask(shop, "--check")
    assert report["success"] and report["since_kept"] == {"changes": 9, "then": 6, "now": 4}


@pytest.mark.parametrize(("then", "now", "lost", "worse"), [
    (280, 250, 30, False), (280, 230, 50, True),  # A project that grows loses some.
    (20, 16, 4, True), (20, 16, 6, False), (280, 235, 150, True), (280, 235, 300, False),  # Where others were won, it takes more to be sure.
    (0, 0, 0, False), (3, 3, 1, False), (3, 4, 0, False)])
def test_more_must_be_lost_than_by_growth_or_chance(forge, then, now, lost, worse):
    assert forge.ceilings._worse(then, now, lost) is worse


@pytest.mark.parametrize("side", ["--ours", "--theirs"])
def test_what_two_branches_kept_comes_together(two, side):
    git(two, "switch", "-qc", "other")
    git(two, "mv", "shop/desk.py", "shop/till.py")
    commit(two, {"shop/stock.py": STOCK.replace("item.free", "item.free_on_the_shelf")}, "Reserve what stands on the shelf")
    ask(two, "--keep")
    commit(two, {}, "Keep the till")
    git(two, "switch", "-q", "main")
    commit(two, {"shop/desk.py": DESK[:-900], "shop/mail.py": (two / "shop/mail.py").read_text() + "stamp = 1\n"}, "Put stamps on letters to customers")
    ask(two, "--keep")
    commit(two, {}, "Keep a smaller desk")
    with pytest.raises(subprocess.CalledProcessError):
        git(two, "merge", "-q", "other")
    for args in ([], ["--check"], ["--keep"]):
        assert f"{FILE} holds a merge conflict" in ask(two, *args, code=1)["error"]
    git(two, "checkout", side, FILE)
    ask(two, "--keep")
    git(two, "add", "-A")
    git(two, "commit", "-qm", "Bring both together")
    held = json.loads((two / FILE).read_text())
    assert ask(two, "--check")["success"] and held["sizes"] == {"shop/new_desk.py": len(MAIL), "shop/till.py": len(DESK) - 900}
    # Each change on a line of its own and in one order, so that Git brings most of them together by itself.
    lines = (two / FILE).read_text().split("\n")
    assert held["found"] == sorted(held["found"]) and [sum(sha in line for line in lines) for sha in held["found"]] == [1] * len(held["found"])


def test_a_check_that_cannot_compare_says_why(shop, tmp_path):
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
    for wrong in ({"sizes": 3}, {"sizes": {"shop/mail.py": "big"}}, {"sizes": {"shop/mail.py": -1}}, {"sizes": {"shop/mail.py": 10 ** 400}}, {"silent": {".py": True}},
                  {"floods": [1]}, {"found": "a"}, {"missed": [1]}, {"version": "1"}):
        file.write_text(json.dumps(held | wrong))
        assert FILE in ask(shop, "--check", code=1)["error"]
    file.write_text(json.dumps(held | {"found": [], "missed": []}))
    assert "No past change was kept" in ask(shop, "--check")["note"]


@pytest.mark.parametrize("args", [["--keep", "--check"], ["--split", "a.py", "--issues"]])
def test_one_thing_at_a_time(shop, args):
    assert "not allowed with" in run_raw("agent-ready", "--target-dir", str(shop), *args).stderr


def test_the_guide_for_ci_names_a_release_that_has_this_check():
    entries = re.split(r"(?m)^## (\d+\.\d+\.\d+)\b", (ROOT / "docs/releases.md").read_text(encoding="utf-8"))
    first = [version for version, text in zip(entries[1::2], entries[2::2]) if "agent-ready --check" in text][-1]
    named = re.findall(r"--branch v([\d.]+) ", (ROOT / "docs7/ci.mdx").read_text(encoding="utf-8"))
    assert named and all([*map(int, version.split("."))] >= [*map(int, first.split("."))] for version in named)
