"""How easily an agent finds its way: past changes replayed as searches, what held them up, and what was not looked at."""

import json

import pytest

from forge_test_helpers import load_zagrosi_module, run_raw
from test_undo import git, write

INVOICES = '''"""Invoices: what a customer owes and when to say so."""


def total(invoice):
    return sum(line.price for line in invoice.lines)


def remind(customer, invoice):
    return f"{customer}: invoice {invoice} is due"
'''
STOCK = '''"""Stock: what lies in the warehouse."""


def reserve(item, count):
    return item.free >= count
'''
MAIL = '''"""Letters to customers."""


def send(address, text):
    return address, text
'''


@pytest.fixture(scope="module")
def forge():
    return load_zagrosi_module()


def commit(root, files, message, author="Ada <ada@example.com>"):
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-qm", message, "--author", author)


@pytest.fixture
def shop(tmp_path):
    root = (tmp_path / "shop").resolve()
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    commit(root, {"shop/invoices.py": INVOICES, "shop/stock.py": STOCK, "shop/mail.py": MAIL, "shop/version.py": 'VERSION = "1.0.0"\n',
                  "tests/test_invoices.py": "from shop.invoices import remind, total\n\n\ndef test_total(): ...\n", "README.md": "# Shop\n"}, "Open the shop")
    commit(root, {"shop/invoices.py": INVOICES.replace("is due", "is overdue") + "    # sent again after two weeks\n"}, "Remind customers of overdue invoices")
    commit(root, {"shop/stock.py": STOCK.replace("item.free >= count", "item.free - item.held >= count")}, "fix(warehouse): reserve only free items (#12)")
    commit(root, {"shop/mail.py": MAIL + '\n\nthingamajig = "wholesalers get theirs first"\n'}, "Give wholesalers a faster thingamajig")
    commit(root, {"shop/version.py": 'VERSION = "1.1.0"\n'}, "Release 1.1.0")
    commit(root, {"shop/version.py": 'VERSION = "1.1.1"\n'}, "Pin the version of the shop", "dependabot[bot] <bot@example.com>")
    commit(root, {"README.md": "# Shop\n\nReminders go out twice.\n"}, "Explain how reminders go out")
    return root


def ask(root, *args, code=0):
    run = run_raw("agent-ready", "--target-dir", str(root), *args)
    assert run.returncode == code, run.stdout + run.stderr
    return json.loads(run.stdout)


def test_past_changes_are_replayed_as_searches(shop):
    report = ask(shop)
    measure = report["measure"]
    assert (measure["changes"], measure["search"]["within"], measure["search"]["first"]) == (3, 2, 2)
    # Its words stand in the lines that the change itself brought, which nobody could have searched for.
    assert [(item["asked"], item["files"]) for item in measure["failed"]] == [("Give wholesalers a faster thingamajig", ["shop/mail.py"])]
    assert "none of its words" in measure["failed"][0]["why"]
    assert measure["left_out"] == {"edits no code that was there before": 2, "a release, a merge or housekeeping": 1, "made by a bot": 1}
    assert report["answer"].startswith("For 2 of the last 3 changes")
    assert ask(shop) == report


def test_what_floods_a_search_comes_first(shop):
    words = "remind customers of overdue invoices, reserve only free items\n"
    write(shop, {f"shop/static/vendor/editor{number}.js": f"// {words}" + "var a = 1;\n" * 5000 for number in range(3)})
    git(shop, "add", "-A")
    git(shop, "commit", "-qm", "Add the editor")
    before = ask(shop)
    assert before["measure"]["search"]["within"] == 0
    first = before["obstacles"][0]
    assert (first["kind"], first["path"], first["files"], first["finds"]) == ("flood", "shop/static/vendor/", 3, 2)
    assert first["saves"] > 0 and ".ignore" in first["fix"]
    write(shop, {".ignore": "shop/static/vendor/\n"})
    after = ask(shop)
    assert after["measure"]["search"]["within"] == 2 and not [item for item in after["obstacles"] if item["kind"] == "flood"]


def test_it_says_what_it_did_not_look_at(shop):
    write(shop, {"shop/huge.py": "# invoices\n" * 120_000})
    git(shop, "add", "-A")
    assert any("shop/huge.py" in item for item in ask(shop)["not_looked_at"])
