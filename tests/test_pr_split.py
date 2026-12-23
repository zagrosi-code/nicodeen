"""A branch split into steps: what the check proves, what it asks a person to look at, and that the project stays as it was."""

import json
import sys

import pytest

from forge_test_helpers import run_raw
from test_undo import git, write

CONFTEST = "import pathlib, sys\nsys.path.insert(0, str(pathlib.Path(__file__).parents[1] / 'src'))\n"
CHECK = ("--", sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider")
MONEY = {"src/money.py": "def money(value):\n    return f'${value:.2f}'\n",
         "tests/test_money.py": "from money import money\n\n\ndef test_money():\n    assert money(2) == '$2.00'\n"}
CART = {"src/cart.py": "from money import money\n\n\ndef total(rows):\n    return money(sum(rows))\n",
        "tests/test_cart.py": "from cart import total\n\n\ndef test_total():\n    assert total([1, 2]) == '$3.00'\n"}


@pytest.fixture
def repo(tmp_path):
    root = (tmp_path / "shop").resolve()
    write(root, {"src/cart.py": "def total(rows):\n    return sum(rows)\n", "tests/conftest.py": CONFTEST, "README.md": "Shop\n",
                 "tests/test_cart.py": "from cart import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n"})
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    return root


def step(root, name, start, files, *gone):
    """A branch that starts at another one and holds one commit with these files."""
    git(root, "switch", "-qc", name, start)
    write(root, files)
    if gone:
        git(root, "rm", "-q", *gone)
    git(root, "add", "-A")
    git(root, "commit", "-qm", name, "--allow-empty")


def split(root, whole, *steps, args=(), check=(), code=0):
    named = [part for name in steps for part in ("--step", name)]
    run = run_raw("pr", "split", "--target-dir", str(root), "--whole", whole, *named, *args, *check)
    assert run.returncode == code, run.stdout + run.stderr
    return json.loads(run.stdout) if "--pretty" not in args else run.stdout


def looks(report):
    return [[lead["kind"] for lead in row["look_at"]] for row in report["steps"]]


def lines(count, word="value"):
    return "".join(f"{word}_{number} = {number}\n" for number in range(count))


def test_a_good_split_holds_all_of_it_and_each_step_passes(repo):
    step(repo, "whole", "main", MONEY | CART)
    step(repo, "one", "main", MONEY)
    step(repo, "two", "one", CART)
    git(repo, "switch", "-q", "whole")
    write(repo, {"notes.txt": "mine\n"})

    def state():
        return [git(repo, *command) for command in (("show-ref",), ("status", "--porcelain"), ("worktree", "list"), ("count-objects", "-v"),
                                                    ("reflog", "--all"), ("config", "--list", "--local"))]

    before = state()
    report = split(repo, "whole", "one", "two", check=CHECK)
    assert report["same"] and not report["findings"] and state() == before
    assert [(row["name"], row["commits"], row["files"], row["check"]["passed"], row["check"]["tests"]["passed"]) for row in report["steps"]] == [
        ("one", 1, 2, True, 2), ("two", 1, 2, True, 2)]
    assert looks(report) == [[], []] and report["uncommitted"] == ["notes.txt"] and "yes" in report["next_action"]
    shown = split(repo, "whole", "one", "two", args=["--pretty"], check=CHECK)
    assert "2. two · 1 commit · 2 files · 7 changed lines · passes, 2 tests" in shown
    assert "Nothing is lost: the steps end in exactly what whole holds." in shown and "Not committed, so in no step: notes.txt" in shown


def test_without_a_check_it_says_what_it_did_not_look_at(repo):
    step(repo, "whole", "main", MONEY | CART)
    step(repo, "one", "main", MONEY)
    step(repo, "two", "one", CART)
    report = split(repo, "whole", "one", "two")
    assert report["same"] and "command" not in report and "check" not in report["steps"][0] and "Add --" in report["next_action"]


def test_a_step_that_needs_a_later_one_fails(repo):
    step(repo, "whole", "main", MONEY | CART)
    step(repo, "one", "main", CART)
    step(repo, "two", "one", MONEY)
    report = split(repo, "whole", "one", "two", check=CHECK, code=1)
    assert report["same"] and [row["check"]["passed"] for row in report["steps"]] == [False, True] and report["before"]["passed"]
    assert "No module named 'money'" in report["steps"][0]["check"]["output"]
    assert report["findings"] == [{"kind": "step-fails", "step": 1, "text": "Step 1, one, doesn't pass on its own."}]
    assert report["next_action"] == "Give step 1 what it needs from a later one, or join it with step 2. Then run this again."


def test_a_check_that_never_passed_or_ran_nothing_proves_nothing(repo):
    step(repo, "whole", "main", MONEY | CART)
    step(repo, "one", "main", MONEY)
    step(repo, "two", "one", CART)
    broken = split(repo, "whole", "one", "two", check=("--", sys.executable, "-c", "raise SystemExit(3)"), code=1)
    assert not broken["before"]["passed"] and "before the first step too" in broken["next_action"]
    empty = split(repo, "whole", "one", "two", check=("--", sys.executable, "-c", "print('collected 0 items\\n\\n==== 3 deselected in 0.01s ====')"), code=1)
    assert empty["steps"][0]["check"]["problem"].startswith("the check ran no tests")


def test_a_last_step_that_fails_is_the_branchs_own_fault(repo):
    wrong = CART | {"src/cart.py": "def total(rows):\n    return 0\n"}
    step(repo, "whole", "main", MONEY | wrong)
    step(repo, "one", "main", MONEY)
    step(repo, "two", "one", wrong)
    report = split(repo, "whole", "one", "two", check=CHECK, code=1)
    assert report["next_action"].startswith("The last step fails, and it is the same as whole")


def test_what_is_missing_and_what_is_extra_is_named_and_no_check_runs(repo):
    step(repo, "whole", "main", MONEY | CART)
    step(repo, "one", "main", MONEY | {"left.py": "x = 1\n"})
    step(repo, "two", "one", {"src/cart.py": CART["src/cart.py"]})
    report = split(repo, "whole", "one", "two", check=CHECK, code=1)
    assert not report["same"] and "check" not in report["steps"][0] and report["findings"][0]["text"].endswith("2 files differ.")
    assert report["differs"] == [{"path": "left.py", "missing": 0, "extra": 1}, {"path": "tests/test_cart.py", "missing": 1, "extra": 1}]
    shown = split(repo, "whole", "one", "two", args=["--pretty"], code=1)
    assert "  left.py: 1 line that the branch doesn't have" in shown
    assert "  tests/test_cart.py: 1 line in no step, 1 line that the branch doesn't have" in shown


def test_a_step_that_conflicts_with_the_ones_before_it(repo):
    step(repo, "whole", "main", CART | MONEY)
    step(repo, "one", "main", {"src/cart.py": CART["src/cart.py"]} | MONEY)
    step(repo, "two", "main", {"src/cart.py": "def total(rows):\n    return 7\n"})
    report = split(repo, "whole", "one", "two", check=CHECK, code=1)
    assert report["steps"][1]["conflicts"] == ["src/cart.py"] and "same" not in report
    assert report["findings"][0]["text"] == "Step 2, two, conflicts with what comes before it in src/cart.py."
    assert report["next_action"].startswith("Start two from one")
    assert "2. two · conflicts in src/cart.py" in split(repo, "whole", "one", "two", args=["--pretty"], code=1)


def test_steps_beside_each_other_need_no_stack(repo):
    step(repo, "whole", "main", MONEY | {"README.md": "Shop\n\nOpen daily.\n"})
    step(repo, "one", "main", MONEY)
    step(repo, "two", "main", {"README.md": "Shop\n\nOpen daily.\n"})
    report = split(repo, "whole", "one", "two", check=CHECK)
    assert report["same"] and [row["files"] for row in report["steps"]] == [2, 1]


@pytest.mark.parametrize("newer", ["whole", "steps"])
def test_work_that_landed_since_counts_for_nobody(repo, newer):
    git(repo, "branch", "old")
    step(repo, "landed", "main", {"other.py": lines(3)})
    git(repo, "branch", "-f", "main", "landed")
    step(repo, "whole", "main" if newer == "whole" else "old", MONEY | CART)
    step(repo, "one", "main" if newer == "steps" else "old", MONEY)
    step(repo, "two", "one", CART)
    step(repo, "later", "main", {"unrelated.py": lines(3)})
    git(repo, "branch", "-f", "main", "later")
    report = split(repo, "whole", "one", "two", check=CHECK)
    assert report["same"] and [row["files"] for row in report["steps"]] == [2, 2]
    assert report["base"]["commit"] == git(repo, "rev-parse", "landed").strip()


def test_a_branch_that_conflicts_with_its_newer_base_is_named(repo):
    git(repo, "branch", "old")
    step(repo, "landed", "main", {"src/cart.py": "def total(rows):\n    return 9\n"})
    git(repo, "branch", "-f", "main", "landed")
    step(repo, "whole", "old", MONEY | CART)
    step(repo, "one", "main", MONEY)
    report = split(repo, "whole", "one", code=1)
    assert "whole conflicts with the main that the steps start from, in src/cart.py" in report["error"]
    assert git(repo, "rev-parse", "old").strip()[:12] in report["error"]


def test_what_a_reviewer_would_read_twice(repo):
    step(repo, "whole", "main", {"src/rates.py": lines(30, "rate"), "src/keep.py": lines(30)})
    step(repo, "one", "main", {"src/rates.py": lines(30, "draft"), "src/keep.py": lines(30)})
    step(repo, "two", "one", {"src/rates.py": lines(30, "rate")})
    report = split(repo, "whole", "one", "two")
    assert looks(report) == [["rewritten"], []] and report["steps"][0]["look_at"][0]["lines"] == 30
    assert "Step 2 changes or removes 30 lines of src/rates.py that this step writes." in report["steps"][0]["look_at"][0]["text"]


def test_lines_that_only_moved_were_not_written_twice(repo):
    step(repo, "old", "main", {"src/big.py": lines(40)})
    git(repo, "branch", "-f", "main", "old")
    changed = lines(40).replace("= ", "= 1 + ")
    step(repo, "whole", "main", {"src/small.py": changed}, "src/big.py")
    step(repo, "one", "main", {"src/small.py": lines(40)}, "src/big.py")
    step(repo, "two", "one", {"src/small.py": changed})
    assert looks(split(repo, "whole", "one", "two")) == [[], []]


def test_a_function_taken_out_of_a_file_was_not_written_twice(repo):
    step(repo, "old", "main", {"src/big.py": lines(40)})
    git(repo, "branch", "-f", "main", "old")
    tail = "".join(lines(40).splitlines(True)[20:])
    step(repo, "whole", "main", {"src/big.py": lines(20), "src/small.py": tail.replace("= ", "= 1 + ")})
    step(repo, "one", "main", {"src/big.py": lines(20), "src/small.py": tail})
    step(repo, "two", "one", {"src/small.py": tail.replace("= ", "= 1 + ")})
    assert looks(split(repo, "whole", "one", "two")) == [[], []]


def test_a_move_with_changes_a_large_step_and_an_empty_one(repo):
    step(repo, "old", "main", {"src/big.py": lines(40)})
    git(repo, "branch", "-f", "main", "old")
    moved = lines(40).replace("value_1", "other_1")
    step(repo, "whole", "main", {"src/small.py": moved, "src/new.py": lines(401)}, "src/big.py")
    step(repo, "one", "main", {"src/small.py": moved}, "src/big.py")
    step(repo, "two", "one", {})
    step(repo, "three", "two", {"src/new.py": lines(401)})
    report = split(repo, "whole", "one", "two", "three")
    assert looks(report) == [["moved-and-changed"], ["empty"], ["large"]]
    assert report["steps"][0]["look_at"][0]["text"] == "src/big.py becomes src/small.py and changes 22 lines: move it in a step of its own."


@pytest.mark.parametrize("code,test,found", [
    ("src/money.py", "tests/test_money.py", True), ("src/Money.java", "src/test/MoneyTest.java", True), ("src/money.ts", "src/money.test.ts", True),
    ("src/money-format.ts", "e2e/moneyFormat.spec.ts", True), ("lib/money.rb", "spec/money_spec.rb", True), ("src/latest.py", "tests/test_late.py", False),
    ("src/cart/index.ts", "src/cart/index.test.ts", True), ("src/cart/index.ts", "src/money/index.test.ts", False)])
def test_a_test_that_comes_after_its_code(repo, code, test, found):
    step(repo, "whole", "main", {code: "a\n", test: "b\n"})
    step(repo, "one", "main", {code: "a\n"})
    step(repo, "two", "one", {test: "b\n"})
    assert looks(split(repo, "whole", "one", "two")) == [["test-apart"] if found else [], []]
    step(repo, "first", "main", {test: "b\n"})
    step(repo, "second", "first", {code: "a\n"})
    assert looks(split(repo, "whole", "first", "second")) == [[], []]


def test_packages_that_a_later_step_brings_are_named(repo):
    manifest = {"package.json": '{"dependencies": {"left-pad": "1.0.0"}}\n'}
    step(repo, "whole", "main", MONEY | manifest)
    step(repo, "one", "main", MONEY)
    step(repo, "two", "one", manifest)
    report = split(repo, "whole", "one", "two", check=CHECK)
    assert looks(report) == [["packages"], []] and "A later step changes package.json" in report["steps"][0]["look_at"][0]["text"]


@pytest.mark.parametrize("args,said", [
    (("whole", "one", "one"), "Name the whole branch once and each step once"), (("whole", "whole"), "Name the whole branch once"),
    (("whole", "nowhere"), "nowhere names no commit here."), (("main", "one"), "main already holds all of main.")])
def test_what_it_refuses(repo, args, said):
    step(repo, "whole", "main", MONEY)
    step(repo, "one", "main", MONEY)
    assert said in split(repo, *args, code=1)["error"]


def test_it_needs_a_base_and_a_shared_history(repo):
    step(repo, "whole", "main", MONEY)
    git(repo, "switch", "-q", "--orphan", "alone")
    write(repo, MONEY)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "alone")
    assert "alone shares no history with the base." in split(repo, "whole", "alone", code=1)["error"]
    git(repo, "branch", "-m", "main", "trunk")
    assert "Say with --base" in split(repo, "whole", "alone", code=1)["error"]
    step(repo, "again", "trunk", MONEY)
    assert split(repo, "whole", "again", args=["--base", "trunk"])["same"]
