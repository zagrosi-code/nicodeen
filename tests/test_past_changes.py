"""Which lines past changes wrote, where those stand today, and what a change brought itself, in histories of every shape."""

import json
import os
import shutil

import pytest

from test_agent_ready import INVOICES, STOCK, ask, commit, forge, shop  # noqa: F401
from test_undo import git, write


def changes(forge, root, most=300):  # noqa: F811
    sources, history = forge.own_code.read(root), forge.past_changes.read(root)
    return {change.subject: change for change in forge.past_changes.requests(root, sources, history, most=most)[0]}


def test_a_change_to_two_files_is_found_by_either(shop):  # noqa: F811
    commit(shop, {"shop/stock.py": (shop / "shop/stock.py").read_text().replace("    return", "    item.count_what_was_promised()\n    return"),
                  "shop/mail.py": (shop / "shop/mail.py").read_text().replace("return address, text", "return address, text, promised_until(address)")}, "Hold what was promised to customers in letters")
    report = ask(shop)["measure"]
    assert report["search"]["within"] == 3 and report["changes"] == 4


def test_words_that_a_change_brought_itself_do_not_count(forge, shop):  # noqa: F811
    commit(shop, {"shop/stock.py": (shop / "shop/stock.py").read_text() + "\n\nrefunds = 1\nreturned = [item for item in SHELVES if item.returned_by_customer]\n"}, "Count refunds of returned parcels")
    change = changes(forge, shop)["Count refunds of returned parcels"]
    assert change.right.keys() == {"shop/stock.py"} and change.own["shop/stock.py"].said == {"refund": 1, "return": 2}
    assert "none of its words" in ask(shop)["measure"]["failed"][0]["why"]


def test_the_new_name_of_a_file_does_not_count_either(forge, shop):  # noqa: F811
    text = (shop / "shop/stock.py").read_text()
    git(shop, "mv", "shop/stock.py", "shop/warehouse.py")
    commit(shop, {"shop/warehouse.py": text.replace("return item.free", "return item.on_the_shelf + item.free")}, "Look on every shelf of the warehouse")
    change = changes(forge, shop)["Look on every shelf of the warehouse"]
    assert change.right.keys() == {"shop/warehouse.py"} and change.own["shop/warehouse.py"].named == {*forge.request_words.stems("warehouse")}


def test_files_that_moved_without_git_are_followed(shop):  # noqa: F811
    before = ask(shop)["measure"]["search"]
    (shop / "shop/billing").mkdir()
    shutil.move(shop / "shop/invoices.py", shop / "shop/billing/open_invoices.py")
    assert ask(shop)["measure"]["search"] == before


def test_a_user_may_have_set_git_to_print_otherwise(shop):  # noqa: F811
    commit(shop, {"shop/größe.py": "def size(parcel):\n    return parcel.width\n"}, "Measure parcels")
    commit(shop, {"shop/größe.py": "def size(parcel):\n    return parcel.width * parcel.height\n"}, "Use the height of parcels as well")
    before = ask(shop)["measure"]
    assert before["changes"] == 4
    for name, value in (("color.ui", "always"), ("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("core.quotePath", "true"), ("diff.algorithm", "histogram"), ("diff.renames", "false"),
                        ("log.showSignature", "true"), ("diff.context", "9"), ("grep.lineNumber", "true")):
        git(shop, "config", name, value)
    assert ask(shop)["measure"] == before


@pytest.mark.skipif(os.name == "nt", reason="Windows allows no such name")
def test_names_that_git_quotes(shop):  # noqa: F811
    for where, name in (("abroad", 'shop/a "quoted" name.py'), ("overseas", "shop/a\\b.py")):
        commit(shop, {name: "def price(parcel):\n    return parcel.weight\n"}, "Weigh parcels")
        commit(shop, {name: f"def price(parcel):\n    return parcel.weight * country_factor({where!r})\n"}, f"Parcels sent {where} cost more")
    report = ask(shop)["measure"]
    assert report["changes"] == 5 and not any("Parcels sent" in item["asked"] for item in report["failed"])


def test_a_project_of_one_file_keeps_its_changes(tmp_path):
    git(tmp_path, "init", "-q")
    text = '"""A shop in one file."""\n'
    for word in ("kettle", "ladder", "mirror", "napkin", "orange", "pillow", "quilt", "rocket", "saddle", "teapot", "umbrella", "violin", "window", "xylophone", "yacht", "zipper", "anchor", "basket",
                 "candle", "drum", "engine", "feather"):
        commit(tmp_path, {"shop.py": (text := text + f"\n\ndef sell_{word}(customer):\n    return customer.pays_for({word!r})\n")}, f"Sell every {word} on the shelf")
    assert ask(tmp_path)["measure"]["changes"] == 21


def test_a_file_that_nearly_every_change_edits_is_no_answer(shop):  # noqa: F811
    shelves = [f"{letter}{letter}shelf" for letter in "abcdefghijklmnopqrstuvwx"]
    commit(shop, {f"shop/{name}.py": f"def {name}(item): ...\n" for name in shelves} | {"shop/ledger.py": "HASHES = {}\n"}, "Put shelves up")
    for number, name in enumerate(shelves):
        commit(shop, {"shop/ledger.py": f"HASHES = measured_hashes(of_all={number})\n", f"shop/{name}.py": f"def {name}(item):\n    return item.stands_on({name!r})\n"}, f"Put items on {name}")
    commit(shop, {"shop/ledger.py": "HASHES = measured_hashes(of_all='them')\n"}, "Measure hashes only once")
    report = ask(shop)["measure"]
    assert (report["changes"], report["search"]["within"], report["left_out"]["edits only what nearly every change edits"]) == (27, 26, 1)


def test_a_shallow_clone_does_not_take_its_first_commit_for_a_change(shop, tmp_path):  # noqa: F811
    commit(shop, {"shop/stock.py": STOCK.replace("item.free >= count", "item.free - item.lost >= count")}, "Items that got lost can't be reserved")
    git(tmp_path, "clone", "-q", "--depth", "2", shop.as_uri(), "clone")
    report = ask(tmp_path / "clone")
    assert report["measure"]["changes"] == 1 and any("shallow clone" in gap for gap in report["not_looked_at"])
    assert "fetch-depth: 0" in ask(tmp_path / "clone", "--keep", code=1)["error"]


def test_what_a_sparse_checkout_leaves_out_is_named_and_keeps_its_ceiling(shop):  # noqa: F811
    commit(shop, {"desk/orders.py": '"""Orders."""\n' + "ORDER = 1\n" * 5000, "desk/README.md": "# Desk\n"}, "Take orders")
    ask(shop, "--keep")
    git(shop, "sparse-checkout", "set", "--no-cone", "/*", "!/desk/")
    assert not (shop / "desk").exists() and "1 file that this sparse checkout leaves out: desk/orders.py" in ask(shop)["not_looked_at"]
    ask(shop, "--keep")
    assert json.loads((shop / ".nicodeen/agent-ready.json").read_text())["sizes"] == {"desk/orders.py": 50_014}


def test_a_line_that_brings_something_in_does_not_make_another_file_right(forge, shop):  # noqa: F811
    commit(shop, {"shop/mail.py": '"""Letters to customers."""\nfrom shop.invoices import remind_customers_of_invoices\n\n\ndef send(address, text):\n    return address, text, remind_customers_of_invoices\n'}, "Send reminders as letters")
    commit(shop, {"shop/phone.py": '"""Calls."""\nfrom shop.invoices import remind_customers_of_invoices\n'}, "Call customers")
    assert changes(forge, shop)["Send reminders as letters"].right.keys() == {"shop/mail.py"}


def test_code_is_followed_to_where_it_went(forge, shop):  # noqa: F811
    commit(shop, {"shop/invoices.py": INVOICES.split("def remind")[0], "shop/letters.py": "def remind" + (shop / "shop/invoices.py").read_text().split("def remind")[1]}, "Move the reminders out")
    assert changes(forge, shop)["Remind customers of overdue invoices"].right.keys() == {"shop/letters.py"}


def test_what_an_ignore_rule_hides_counts_as_not_found(shop):  # noqa: F811
    write(shop, {".ignore": "shop/invoices.py\n"})
    report = ask(shop)
    assert report["measure"]["search"]["within"] == 1 and any("an ignore rule hides shop/invoices.py from rg" == item["why"] for item in report["measure"]["failed"])
    assert "1 file that .gitignore, .ignore or .rgignore hides from a search: shop/invoices.py" in report["not_looked_at"]


@pytest.mark.parametrize("name", ["HEAD", "main"])
def test_a_file_may_be_called_like_a_branch(shop, name):  # noqa: F811
    commit(shop, {name: "x\n"}, "Name a file badly")
    assert ask(shop)["measure"]["changes"] == 3
