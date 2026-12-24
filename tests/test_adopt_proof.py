"""A requirement counts as proven once the tests it cites fail when its code breaks, and never for another reason."""

from __future__ import annotations

import json
import sys

import pytest

from adopt_support import adopt, commit, edit, forge, git, shown
from test_undo import write

CART = """def add(items, price):
    if price < 0:
        raise ValueError("negative")
    items.append(price)
    return len(items)


def total(prices, member):
    subtotal = sum(prices)
    if member:
        subtotal = subtotal * 90 / 100
    return subtotal


def clear(items):
    items.clear()
"""
TESTS = """import unittest
from cart import add, total


class CartTest(unittest.TestCase):
    def test_add(self):
        items = []
        self.assertEqual(add(items, 0), 1)
        self.assertEqual(items, [0])
        with self.assertRaises(ValueError):
            add(items, -1)

    def test_total(self):
        self.assertEqual(total([10, 20], False), 30)
"""
BRIEF = """# What the shop does today

- REQ-CART-01: Adding a price puts it at the end of the items and answers how many there are; a negative one raises ValueError.
- REQ-CART-02: The total is the sum of the prices, and a member pays ninety percent of it.
- REQ-CART-03: Clearing takes every item out of the list.
"""
ENTRIES = """
### REQ-CART-01 Add a price

- Code: `cart.py#add`
- Proof: `test_cart.py#CartTest.test_add`

### REQ-CART-02 Total for members

- Code: `cart.py#total`
- Proof: `test_cart.py#CartTest.test_total`

### REQ-CART-03 Clear the cart

- Code: `cart.py#clear`
- Proof: none: nobody wrote a test
"""
SPEC, RECORD = "docs/product/01-cart/spec.md", "docs/product/01-cart/observed.json"
UNITTEST = (sys.executable, "-m", "unittest")


def area(root, files, brief, entries, *covers):
    """A project with one area whose list is written and not recorded yet."""
    write(root, files)
    for command in (["init", "-q"], ["config", "user.email", "a@example.com"], ["config", "user.name", "A"]):
        git(root, *command)
    commit(root)
    assert adopt(root, "area", "cart", *(part for glob in covers for part in ("--covers", glob)))[0] == 0
    write(root, {"docs/product/requirements.md": brief})
    edit(root, SPEC, "\n## Left out\n", f"{entries}\n## Left out\n")
    return root


@pytest.fixture
def root(tmp_path):
    return area(tmp_path, {"cart.py": CART, "test_cart.py": TESTS}, BRIEF, ENTRIES, "cart.py")


def prove(root, *options, command=UNITTEST):
    code, report = adopt(root, "prove", "--area", "01-cart", *options, "--", *command)
    assert code == (not report["success"])
    return report


def states(root):
    return {own: row["state"] for own, row in adopt(root, "check")[1]["areas"][0]["requirements"].items()}


def proofs(root):
    saved = json.loads((root / RECORD).read_text(encoding="utf-8"))["requirements"] if (root / RECORD).exists() else {}
    return {own: held["proof"] for own, held in saved.items() if "proof" in held}


def test_a_test_that_notices_every_break_proves_it(root):
    before = {name: (root / name).read_bytes() for name in ("cart.py", "test_cart.py")}
    report = prove(root)
    rows = report["requirements"]
    assert {own: (row["state"], row["tried"] - row["noticed"]) for own, row in rows.items()} == {"REQ-CART-01": ("verified", 0), "REQ-CART-02": ("partly-proven", 1)}
    assert rows["REQ-CART-01"]["noticed"] >= 5 and rows["REQ-CART-02"]["why"] == ["cart.py:11 `subtotal = subtotal * 90 / 100`: no test fails when this line is gone"]
    assert states(root) == {"REQ-CART-01": "verified", "REQ-CART-02": "partly-proven", "REQ-CART-03": "pending"}
    assert {name: (root / name).read_bytes() for name in before} == before
    assert "OBSERVED-01-cart" in (root / ".nicodeen/rules/observed-01-cart.md").read_text(encoding="utf-8")
    assert prove(root)["requirements"] == {}  # Nothing changed, so nothing runs again.


def test_what_nobody_tests_yet_shows_which_test_would_notice(root):
    report = prove(root, "--req", "REQ-CART-03")
    assert report["requirements"]["REQ-CART-03"]["state"] == "unproven" and "write a test for each line" in report["next_action"]
    edit(root, "test_cart.py", "from cart import add, total\n", "from cart import add, clear, total\n")
    write(root, {"test_cart.py": (root / "test_cart.py").read_text(encoding="utf-8") + "\n    def test_clear(self):\n        items = [1]\n        clear(items)\n        self.assertEqual(items, [])\n"})
    report = prove(root, "--req", "REQ-CART-03")
    assert report["requirements"]["REQ-CART-03"]["why"] == ["cart.py:16 `items.clear()`: only “test_clear (test_cart.CartTest.test_clear)” fails when this line is gone, and the proof does not cite it"]
    assert report["next_action"].startswith("For REQ-CART-03: add the test that a line names to the proof if it is about the sentence, write a test for each other line")
    assert states(root)["REQ-CART-03"] == "unproven" and "REQ-CART-03" not in proofs(root)
    edit(root, SPEC, "Proof: none: nobody wrote a test", "Proof: `test_cart.py#test_clear`")
    assert prove(root)["requirements"]["REQ-CART-03"]["state"] == "verified"


def test_the_failing_test_has_to_be_the_cited_one(root):
    edit(root, SPEC, "`test_cart.py#CartTest.test_add`", "`test_other.py#test_unused`")
    write(root, {"test_other.py": "import unittest\n\n\nclass Other(unittest.TestCase):\n    def test_unused(self):\n        self.assertTrue(True)\n"})
    row = prove(root)["requirements"]["REQ-CART-01"]
    assert (row["state"], row["noticed"]) == ("unproven", 0) and all("only “test_add (test_cart.CartTest.test_add)” fails when" in why for why in row["why"])
    assert "only “test_add (test_cart.CartTest.test_add)” fails when" in shown(root, "check", "--area", "01-cart")
    assert states(root)["REQ-CART-01"] == "unproven"


def test_a_passing_test_of_that_name_proves_nothing(root):
    """Runners name the tests that pass as well, and another file can have a test of the same name."""
    write(root, {"test_other.py": "import unittest\n\n\nclass CartTest(unittest.TestCase):\n    def test_add(self):\n        self.assertTrue(True)\n"})
    edit(root, SPEC, "`test_cart.py#CartTest.test_add`", "`test_other.py#CartTest.test_add`")
    row = prove(root, "--req", "REQ-CART-01", command=(*UNITTEST, "-v"))["requirements"]["REQ-CART-01"]
    assert (row["state"], row["noticed"]) == ("unproven", 0)
    edit(root, SPEC, "`test_other.py#CartTest.test_add`", "`test_cart.py`")  # A whole file is every test in it.
    assert prove(root, "--req", "REQ-CART-01", command=(*UNITTEST, "-v"))["requirements"]["REQ-CART-01"]["state"] == "verified"


def test_a_file_of_tests_that_does_not_load_proves_nothing(root):
    edit(root, "test_cart.py", "from cart import add, total\n", "from cart import MOST, add, total\n")
    edit(root, "cart.py", "def add(items, price):", "MOST = max(1, 2)\n\n\ndef add(items, price):")
    edit(root, SPEC, "`cart.py#clear`\n- Proof: none: nobody wrote a test", "`cart.py#MOST`\n- Proof: `test_cart.py`")
    row = prove(root, "--req", "REQ-CART-03")["requirements"]["REQ-CART-03"]
    assert row["noticed"] == 0 and not any("this line is gone" in why for why in row["why"])


def test_an_output_that_names_no_test_needs_a_command_that_does(root):
    write(root, {"run.py": "import subprocess, sys\nsys.exit(subprocess.run([sys.executable, '-m', 'unittest', *sys.argv[1:]], capture_output=True).returncode)\n"})
    report = prove(root, "--req", "REQ-CART-01", command=(sys.executable, "run.py"))
    row = report["requirements"]["REQ-CART-01"]
    assert row["state"] == "unproven" and all("a test fails that the output doesn't name when" in why for why in row["why"])
    assert report["next_action"].startswith("Give a command that runs only the tests that REQ-CART-01 cites")
    edit(root, SPEC, "`test_cart.py#CartTest.test_add`", "`test_cart.py`")
    assert prove(root, "--req", "REQ-CART-01", command=(sys.executable, "run.py", "test_cart.py"))["requirements"]["REQ-CART-01"]["state"] == "verified"


def test_a_command_that_leaves_the_cited_tests_out_proves_nothing(root):
    write(root, {"test_other.py": "import unittest\n\n\nclass Other(unittest.TestCase):\n    def test_other(self):\n        self.assertTrue(True)\n"})
    report = prove(root, command=(sys.executable, "-m", "unittest", "test_other"))
    assert report["requirements"]["REQ-CART-01"]["state"] == "not-run"
    assert report["requirements"]["REQ-CART-01"]["why"] == ["the command passes with test_cart.py broken, so it doesn't run it"]
    assert proofs(root) == {}


CHECK = """import re, sys
text = open("cart.go").read()
if "audit(count)" not in text:
    print("./cart.go:3:5: undefined: audit\\nFAIL shop [build failed]")
    sys.exit(1)
for name, wanted in {"TestAdd": "count > limit", "TestSave": "save(count)"}.items():
    if wanted not in text or "!(" in text:
        print("--- FAIL: " + name)
        sys.exit(1)
print("ok")
"""
GO = """package shop

func Add(count int, limit int) int {
	if count > limit {
		return -1
	}
	save(count)
	audit(count)
	return count
}
"""


def test_a_mistake_that_does_not_compile_proves_nothing(tmp_path):
    entries = "\n### REQ-CART-01 Add\n\n- Code: `cart.go#Add`\n- Proof: `check.py`\n"
    root = area(tmp_path, {"cart.go": GO, "check.py": CHECK, "go.mod": "module shop\n"}, "- REQ-CART-01: Adding more than the limit answers minus one and saves nothing.\n", entries, "cart.go")
    row = prove(root, command=(sys.executable, "check.py"))["requirements"]["REQ-CART-01"]
    assert (row["state"], row["tried"], row["noticed"]) == ("verified", 3, 3)
    edit(root, SPEC, "`cart.go#Add`", "`cart.go#L8`")
    row = prove(root, "--req", "REQ-CART-01", command=(sys.executable, "check.py"))["requirements"]["REQ-CART-01"]
    assert (row["state"], row["tried"]) == ("untried", 0) and row["why"][0].startswith("no mistake in this code compiles.")


@pytest.mark.parametrize("given,state,why", [
    ("`CHECK (count < 100)` -> `CHECK (count < 900)`", "verified", []),
    ("`CHECK (count < 100)` -> nothing", "verified", []),
    ("`-- a remark` -> nothing", "unproven", ["cart.sql:3 `count int CHECK (count < 100) -- a remark`: no test fails when “-- a remark” is gone"]),
    ("`price` -> `cost`", "unclear", ["The break `price` stands nowhere in the code that REQ-CART-01 cites."]),
    ("`count` -> `amount`", "unclear", ["`count` stands more than once in cart.sql#item: quote more of the line in the break."]),
    (None, "untried", ["cart.sql#item: nicodeen can't make mistakes in this kind of file. Add a break to its entry, as in - Break: `old text` -> `new text`"])])
def test_a_spec_can_say_what_to_break(tmp_path, given, state, why):
    sql = "CREATE TABLE item (\n  id int,\n  count int CHECK (count < 100) -- a remark\n);\n"
    check = "import sys\nsys.exit(0 if 'CHECK (count < 100)' in open('cart.sql').read() else 'test_count failed')\n"
    entries = "\n### REQ-CART-01 Limit\n\n- Code: `cart.sql#item`\n- Proof: `test_count.py`\n" + (f"- Break: {given}\n" if given else "")
    root = area(tmp_path, {"cart.sql": sql, "test_count.py": check}, "- REQ-CART-01: The database refuses an item with a count of a hundred or more.\n", entries, "cart.sql")
    row = prove(root, command=(sys.executable, "test_count.py"))["requirements"]["REQ-CART-01"]
    assert (row["state"], row["why"]) == (state, why)


def test_tests_that_fail_anyway_prove_nothing(root):
    write(root, {"test_cart.py": TESTS.replace("), 30)", "), 31)")})
    report = prove(root)
    assert report["error_code"] == "tests-fail-already" and "31" in report["stderr_tail"] and report["failing"] == [] and proofs(root) == {}


def test_a_proof_that_fails_now_makes_its_requirement_fail(root):
    prove(root)
    commit(root)
    edit(root, "cart.py", "    items.append(price)\n", "    items.insert(0, price + 1)\n")
    report = prove(root, "--req", "REQ-CART-01")
    assert report["error_code"] == "tests-fail-already" and report["failing"] == ["REQ-CART-01"]
    assert states(root) == {"REQ-CART-01": "failing", "REQ-CART-02": "partly-proven", "REQ-CART-03": "pending"}
    edit(root, "cart.py", "    items.insert(0, price + 1)\n", "    items.append(price)\n")
    assert states(root) == {"REQ-CART-01": "verified", "REQ-CART-02": "partly-proven", "REQ-CART-03": "pending"}  # Its code is as it was proven.
    assert prove(root)["requirements"] == {}  # What was proven stands.


def test_only_what_the_failing_tests_name_reads_as_failing(root):
    prove(root)
    edit(root, "cart.py", "subtotal * 90 / 100", "subtotal * 90 / 100\n    subtotal += 1")
    report = prove(root, "--req", "REQ-CART-02", command=(sys.executable, "-m", "unittest", "-q"))
    assert report["error_code"] == "tests-fail-already" and report["failing"] == []  # Another command proved them.
    assert prove(root, "--req", "REQ-CART-02")["failing"] == ["REQ-CART-02"]


def test_code_that_changed_while_its_tests_failed_is_read_again_first(root):
    write(root, {"run.py": "import pathlib, subprocess, sys\nif pathlib.Path('down').exists():\n    sys.exit('test_cart.py: no database')\nsys.exit(subprocess.run([sys.executable, '-m', 'unittest', 'test_cart']).returncode)\n"})
    command = (sys.executable, "run.py")
    prove(root, command=command)
    edit(root, "cart.py", "if price < 0:", "if price <= -1:")
    write(root, {"down": ""})
    assert prove(root, "--req", "REQ-CART-02", command=command)["failing"] == ["REQ-CART-01", "REQ-CART-02"]
    (root / "down").unlink()
    report = prove(root, command=command)
    assert report["passing_again"] == ["REQ-CART-01", "REQ-CART-02"] and report["left"]["REQ-CART-01"].startswith("its code or its sentence changed.")
    assert states(root) == {"REQ-CART-01": "stale", "REQ-CART-02": "partly-proven", "REQ-CART-03": "pending"}


def test_a_test_that_fails_by_chance_proves_nothing(root):
    runs = (root.parent / f"{root.name}-runs").as_posix()
    write(root, {"test_cart.py": TESTS + f"\n    def test_chance(self):\n        with open('{runs}', 'a+') as file:\n            file.write('x')\n            self.assertLess(file.tell(), 4)\n"})
    report = prove(root)
    assert report["error_code"] == "tests-unstable" and proofs(root) == {}


def test_changed_code_is_proven_again_only_by_name(root):
    prove(root)
    commit(root)
    edit(root, "cart.py", "if price < 0:", "if price <= -1:")
    report = prove(root)
    assert report["requirements"] == {} and report["left"]["REQ-CART-01"].startswith("its code or its sentence changed.")
    assert states(root)["REQ-CART-01"] == "stale"
    assert prove(root, "--req", "REQ-CART-01")["requirements"]["REQ-CART-01"]["state"] in ("verified", "partly-proven")
    assert states(root)["REQ-CART-01"] != "stale"


def test_changed_tests_run_again_without_being_named(root):
    prove(root)
    edit(root, "test_cart.py", "self.assertEqual(total([10, 20], False), 30)", "self.assertEqual(total([10, 20], False), 30)\n        self.assertEqual(total([100], True), 90)")
    assert states(root) == {"REQ-CART-01": "verified", "REQ-CART-02": "stale", "REQ-CART-03": "pending"}
    assert "REQ-CART-02 has to be proven again: test_cart.py#CartTest.test_total changed since" in shown(root, "check")
    report = prove(root)
    assert list(report["requirements"]) == ["REQ-CART-02"] and report["requirements"]["REQ-CART-02"]["state"] == "verified"


def test_a_requirement_that_names_another_test_only_waits_for_its_proof(root):
    prove(root)
    edit(root, "docs/product/01-cart/spec.md", "`test_cart.py#CartTest.test_total`", "`test_cart.py#CartTest.test_total`, `test_cart.py#CartTest.test_add`")
    code, report = adopt(root, "check", "--area", "01-cart")
    assert report["areas"][0]["requirements"]["REQ-CART-02"] == {"title": "Total for members", "state": "unproven", "why": ["it names other tests now, which have not met broken code yet"]}
    assert (code, report["areas"][0]["findings"]) == (0, [])  # The code is as it was, so nothing is wrong.
    assert list(prove(root)["requirements"]) == ["REQ-CART-02"]
    edit(root, "docs/product/01-cart/spec.md", ", `test_cart.py#CartTest.test_add`", ", `test_cart.py#CartTest.test_gone`")
    assert "test_cart.py defines no CartTest.test_gone" in shown(root, "check")


def test_a_guess_is_not_proven(root):
    write(root, {"docs/product/requirements.md": BRIEF.replace("Adding a price puts", "Adding a price probably puts")})
    report = prove(root, "--req", "REQ-CART-01")
    assert report["requirements"] == {} and report["left"] == {"REQ-CART-01": "REQ-CART-01 guesses (probably): read the code or run it, then say what happens, or list it as odd."}


def test_a_run_that_is_cut_off_goes_on_from_there(root, monkeypatch):
    clock = [0.0]
    execute = forge.mutation_gaps._child_process.execute

    def slowly(*args, **options):
        clock[0] += 5
        return {**execute(*args, **options), "seconds": 5}

    monkeypatch.setattr(forge.mutation_gaps.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(forge.mutation_gaps._child_process, "execute", slowly)
    report = prove(root, "--budget", "50")
    assert list(report["requirements"]) == ["REQ-CART-01"] and report["waiting"] == ["REQ-CART-02"]
    assert report["next_action"] == "The time was up; one run of these tests takes 5.0 seconds. Run it again in the background with --budget 100, and it goes on with REQ-CART-02."
    assert "Status: UNFINISHED: 1 verified, 1 not tried yet" in forge.adopt_proof.text(report)
    assert list(prove(root, "--budget", "50")["requirements"]) == ["REQ-CART-02"]
    monkeypatch.setattr(forge.mutation_gaps._child_process, "execute", lambda *args, **options: {"returncode": -9, "timed_out": True, "seconds": 50, "stdout": "", "stderr": ""})
    report = prove(root, "--req", "REQ-CART-01", "--budget", "50")
    assert report["error"].endswith("took more than the 50 seconds there were. Run it in the background with --budget 1800, or name only the tests of this area.")


def test_the_report_reads_well(root):
    said = shown(root, "prove", "--area", "01-cart", "--", *UNITTEST)
    assert "REQ-CART-01 Add a price: verified, its tests noticed" in said and "REQ-CART-02 Total for members: partly-proven" in said
    assert "\nStatus: GAPS: 1 verified, 1 partly-proven\n" in said
    assert "Pass the test command after --" in shown(root, "prove", "--area", "01-cart")
    assert "Nothing is no adopted area. Name one with --area: 01-cart." in shown(root, "prove", "--", "true")
