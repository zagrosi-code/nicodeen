"""Lines no test guards: the mistakes made in each language, and what a run says about the tests."""

import json
import os
from pathlib import Path
import shutil
import sys

import pytest

from forge_test_helpers import SCRIPT, run_raw
from runtime_support import load_runtime
from test_mutation_gate import symlinks_work
from test_undo import disk, git, write

CART = """FREE_FROM = 50


def total(prices, member=False):
    subtotal = sum(prices)
    if member and subtotal > FREE_FROM:
        subtotal = subtotal * 90 / 100
    return subtotal


def add(items, price):
    if price < 0:
        raise ValueError("negative")
    items.append(price)
    return len(items)
"""
TESTS = """import unittest
from cart import add, total


class CartTest(unittest.TestCase):
    def test_cart(self):
        self.assertEqual(total([10, 20]), 30)
        self.assertEqual(total([100], member=True), 90)
        self.assertEqual(add([], 3), 1)
"""
UNITTEST = (sys.executable, "-m", "unittest")


@pytest.fixture
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def repo(tmp_path):
    root = (tmp_path / "shop").resolve()
    write(root, {"cart.py": CART, "test_cart.py": TESTS})
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    return root


def gaps(root, *options, command=UNITTEST, exit_code=0):
    result = run_raw("test-gaps", "--target-dir", str(root), *options, "--", *command)
    assert result.returncode == exit_code, result.stdout + result.stderr
    return json.loads(result.stdout)


def tried(forge, suffix, text, line=None):
    """What each mistake makes of the line, in the order they are tried."""
    number = line or 1
    found = forge.line_mutants.mistakes(text, suffix, {number}).get(number, [])
    return [(what, new.split("\n")[number - 1].strip()) for what, new in found]


GONE, TURNED = "this line is gone", "the condition is turned around"


@pytest.mark.parametrize("suffix,line,mistake", [
    (".ts", "this.items.push(item);", (GONE, ";")),
    (".tsx", "await store.save({ id, name });", (GONE, ";")),
    (".js", "this.saved = false;", (GONE, ";")),
    (".js", "throw new Error('no (stock');", (GONE, ";")),
    (".go", "c.items = append(c.items, price)", (GONE, ";")),
    (".go", "defer file.Close()", (GONE, ";")),
    (".rb", "raise ArgumentError, \"negative\" if price < 0", (GONE, "nil")),
    (".rb", "@saved = true", (GONE, "nil")),
    (".swift", "items.append(price)", (GONE, "_ = 0")),
    (".java", "this.items.add(price);", (GONE, ";")),
    (".php", "$this->items[] = $price;", (GONE, ";")),
    (".ts", "if (total > 50 && member) {", (TURNED, "if (!(total > 50 && member)) {")),
    (".ts", "} else if (isEmpty(list)) return 0;", (TURNED, "} else if (!(isEmpty(list))) return 0;")),
    (".go", "if err := save(a, b); err != nil {", (TURNED, "if err := save(a, b); !(err != nil) {")),
    (".rs", "x if x < 10 => small(),", (TURNED, "x if !(x < 10) => small(),")),
    (".swift", "guard count == 1, let first = items.first else { return }", (TURNED, "guard !(count == 1), let first = items.first else { return }")),
    (".swift", "guard fits(a, b), c else { return }", (TURNED, "guard !(fits(a, b)), c else { return }")),
    (".go", "for i := range items { if ready { run() } }", (TURNED, "for i := range items { if !(ready) { run() } }")),
    (".rb", "return 0 if prices.empty?", (TURNED, "return 0 if !(prices.empty?)")),
    (".rb", "while left > 0 do", (TURNED, "while !(left > 0) do")),
    (".ts", "return total;", ("it returns null", "return null;")),
    (".ts", "const same = a === b;", ("“===” is “!==”", "const same = a !== b;")),
    (".kt", "val old = age >= 18", ("“>=” is “>”", "val old = age > 18")),
    (".kt", "val old = age >= 18", ("“18” is “19”", "val old = age >= 19")),
    (".ts", "const price = net + tax;", ("“+” is “-”", "const price = net - tax;")),
    (".cs", "var open = true;", ("“true” is “false”", "var open = false;")),
])
def test_mistakes_in_other_languages(forge, suffix, line, mistake):
    assert mistake in tried(forge, suffix, line)


@pytest.mark.parametrize("suffix,text,line", [
    (".ts", "// total(1 > 2);", 1), (".ts", "/*\nsave(item);\n*/", 2), (".rb", "# save(item)", 1), (".php", "# save($item);", 1),
    (".ts", "console.log(total);", 1), (".go", 'fmt.Println("done")', 1), (".rs", 'println!("{}", total);', 1), (".rb", "puts total", 1),
    (".ts", "import * as path from 'node:path';", 1), (".rb", "class Cart < Base", 1), (".ts", "const label = 'a > b && c';", 1),
    (".ts", "const text = `\n  save(item);\n`;", 2), (".ts", "const link = /a > b && c/;", 1), (".ts", "function save(item) {", 1), (".ts", "x".join(["save(", ");"]) * 80, 1),
    (".ts", "while (left(\n  a)) {", 1), (".ts", "const all = [\n  load(1 , 2)\n];", 2), (".ts", "items\n  .map(save);", 2), (".ts", "const add = (a) =>\n  save(a);", 2), (".go", "\treturn nil", 1), (".swift", "guard let first = items.first else {", 1)])
def test_lines_with_nothing_to_break(forge, suffix, text, line):
    assert tried(forge, suffix, text, line) == []


def test_only_the_line_changes_and_the_grossest_mistake_comes_first(forge):
    text = 'const quote = "it\'s // not a comment";\r\nif (a > 1 && b) { /* a > 1 */ save(a); }\r\nconst after = 3;\r\n'
    made = forge.line_mutants.mistakes(text, ".ts", {2})[2]
    assert [what for what, _ in made] == ["the condition is turned around", "“>” is “>=”", "“&&” is “||”", "“1” is “2”"]
    for _, new in made:
        before, after = text.split("\r\n"), new.split("\r\n")
        assert [index for index in range(4) if before[index] != after[index]] == [1] and "/* a > 1 */ save(a); }" in after[1]


def test_lines_no_test_guards(repo):
    report = gaps(repo, "--file", "cart.py")
    assert [(item["line"], item["when"]) for item in report["unnoticed"]] == [
        (1, "“50” is “51”"), (4, "“False” is “True”"), (6, "“>” is “>=”"), (12, "“<” is “<=”"), (13, "this line is gone")]
    assert report["unnoticed"][-1]["code"] == 'raise ValueError("negative")'
    assert report["tried"] == report["noticed"] + 5 and report["tests"]["passed"] == 1
    assert report["not_loaded"] == report["cannot_change"] == [] and report["lines_left"] == 0
    assert git(repo, "status", "--porcelain") == ""


def test_better_tests_close_the_gap(repo):
    write(repo, {"test_cart.py": TESTS + """        self.assertEqual(add([], 0), 1)
        with self.assertRaises(ValueError):
            add([], -1)
"""})
    assert {item["line"] for item in gaps(repo, "--file", "cart.py")["unnoticed"]} == {1, 4, 6}


def test_only_what_changed_since_the_branch_began_is_tried(repo):
    git(repo, "switch", "-qc", "feature")
    write(repo, {"cart.py": CART + "\n\ndef remove(items):\n    items.pop()\n    return len(items)\n", "test_new.py": "x = 1\n", "notes.sql": "select 1;\n"})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "remove")
    write(repo, {"late.py": "def late():\n    return 1\n"})
    report = gaps(repo)
    assert report["base"] == git(repo, "rev-parse", "main").strip() and report["files"] == 3
    assert {(item["path"], item["line"]) for item in report["unnoticed"]} == {("cart.py", 19), ("cart.py", 20)}
    assert report["not_loaded"] == ["late.py"] and report["cannot_change"] == ["notes.sql"]


def test_named_lines(repo):
    assert {item["line"] for item in gaps(repo, "--file", "cart.py:11-12", "--file", "cart.py:4")["unnoticed"]} == {4, 12}


def test_nothing_changed(repo):
    assert "No line of code changed" in gaps(repo)["note"]


@pytest.mark.parametrize("command,code", [
    ((sys.executable, "-m", "unittest", "missing"), "tests-fail-already"),
    ((sys.executable, "-c", "print('Ran 0 tests in 0.000s\\n\\nNO TESTS RAN')"), "no-tests-ran")])
def test_tests_that_cannot_judge(repo, command, code):
    assert gaps(repo, "--file", "cart.py", command=command, exit_code=1)["error_code"] == code


def test_tests_that_depend_on_an_earlier_run(repo):
    write(repo, {"test_cart.py": TESTS + "\n\nif Path('ran').exists():\n    raise RuntimeError('again')\nPath('ran').write_text('')\n".replace("Path", "__import__('pathlib').Path")})
    assert gaps(repo, "--file", "cart.py", exit_code=1)["error_code"] == "tests-unstable"


@pytest.mark.parametrize("place,command,said", [
    ("nothing.py", UNITTEST, "nothing.py is no file in"), ("../outside.py", UNITTEST, "../outside.py is no file in"), ("cart.py", (), "Pass the test command after --")])
def test_wrong_use(repo, place, command, said):
    write(repo.parent, {"outside.py": "x = 1\n"})
    assert said in gaps(repo, "--file", place, command=command, exit_code=1)["error"]


def test_a_folder_without_git(tmp_path):
    write(tmp_path, {"cart.py": CART})
    assert "Git" in gaps(tmp_path, "--file", "cart.py", exit_code=1)["error"]


def test_time_runs_out(forge, repo, monkeypatch):
    clock = [0.0]

    def execute(argv, workspace, **options):
        clock[0] += 5
        return {"returncode": 0 if (workspace / "cart.py").read_text() == CART else 1, "seconds": 5.0, "stdout": "", "stderr": "", "timed_out": clock[0] > options["timeout"]}

    monkeypatch.setattr(forge.mutation_gaps.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(forge.mutation_gaps._child_process, "execute", execute)
    monkeypatch.setattr(forge.mutation, "execute", execute)
    lines = {"cart.py": set(range(1, 16))}
    report = forge.mutation_gaps.find(repo, ["test"], lines, budget=30, keep=[])
    assert report["tried"] == 3 and report["seconds"] == 25 and report["lines_left"] > 4  # The first and the last run change nothing.
    with pytest.raises(forge.sealed.SealError, match="more than the 3 seconds"):
        forge.mutation_gaps.find(repo, ["test"], lines, budget=3, keep=[])


def test_what_people_read(repo):
    shown = run_raw("test-gaps", "--target-dir", str(repo), "--file", "cart.py:12-13", "--pretty", "--", *UNITTEST).stdout.splitlines()
    assert shown[0].startswith("3 small mistakes in 1 file, one at a time: the tests noticed 1 (")
    assert shown[1:] == ["", "No test notices when", "  cart.py:12  “<” is “<=”: if price < 0:", "  cart.py:13  this line is gone: raise ValueError(\"negative\")"]


def test_tests_that_install_leave_the_projects_packages_alone(repo):
    write(repo, {".gitignore": "node_modules\n", "node_modules/pad/index.js": "pad\n", "node_modules/@shop/tax/index.js": "tax\n"})
    before = disk(repo)
    install = """import pathlib, shutil, unittest
for entry in pathlib.Path("node_modules").iterdir():
    shutil.rmtree(entry) if entry.is_dir() and not entry.is_symlink() else entry.unlink()
unittest.main(module=None, argv=["unittest"])"""
    assert gaps(repo, "--file", "cart.py", command=(sys.executable, "-c", install))["noticed"] and disk(repo) == before


def packages(tmp_path):
    """A project and a copy of it whose packages came with npm, pnpm, a link to a folder nearby and a workspace."""
    target, copy = (tmp_path / name for name in ("shop", "copy"))
    write(target, {f"node_modules/{name}": f"{name}\n" for name in (
        "pad/index.js", ".pnpm/tax@1/node_modules/tax/index.js", ".prisma/client/index.js", ".cache/build/one", ".package-lock.json")}
        | {"packages/cart/index.js": "the project's\n"})
    write(tmp_path, {"near/index.js": "near\n", "copy/packages/cart/index.js": "the step's\n"})
    for name, to in (("cart", "../packages/cart"), ("@shop/cart", target / "packages/cart"), ("tax", ".pnpm/tax@1/node_modules/tax"), ("near", "../../near"),
                     (".pnpm/node_modules/tax", "../tax@1/node_modules/tax"), (".bin/pad", "../pad/index.js")):
        link = target / "node_modules" / name
        link.parent.mkdir(exist_ok=True)
        link.symlink_to(Path(to), target_is_directory=not name.startswith(".bin"))
    return target.resolve(), copy.resolve()


@pytest.mark.parametrize("links", [True, False])
def test_where_each_package_in_the_copy_leads(forge, tmp_path, monkeypatch, links):
    if not symlinks_work(tmp_path):
        pytest.skip("Links are unavailable")
    target, copy = packages(tmp_path)
    if not links:  # Windows can refuse them; there a tool in .bin is a file.
        (target / "node_modules/.bin/pad").unlink()
        monkeypatch.setattr(forge.mutation_stryker.Path, "symlink_to", lambda *_args, **_options: (_ for _ in ()).throw(OSError("no right to")))
    forge.mutation_stryker.link_packages(target, copy, [{"package": "."}])
    held = copy / "node_modules"
    assert not held.is_symlink() and not (held / ".cache").exists() and (held / ".package-lock.json").read_text() == ".package-lock.json\n"
    said = {name: (held / name / "index.js").read_text().strip() for name in ("pad", "tax", ".pnpm/node_modules/tax", ".prisma/client", "cart", "@shop/cart", "near")}
    assert said == {"pad": "pad/index.js", "tax": ".pnpm/tax@1/node_modules/tax/index.js", ".pnpm/node_modules/tax": ".pnpm/tax@1/node_modules/tax/index.js",
                    ".prisma/client": ".prisma/client/index.js", "cart": "the step's", "@shop/cart": "the step's", "near": "near"}
    shutil.rmtree(held)
    assert (target / "node_modules/.pnpm/node_modules/tax/index.js").exists() and (tmp_path / "near/index.js").exists()


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_a_workspace_package_with_its_own_dependencies(tmp_path):
    root = (tmp_path / "shop").resolve()
    write(root, {".gitignore": "node_modules\n", "package.json": '{"private": true, "workspaces": ["packages/*"]}', "packages/cart/package.json": '{"name": "cart", "type": "module"}',
                 "packages/cart/node_modules/tax/index.js": "export const rate = 2;\n", "packages/cart/node_modules/tax/package.json": '{"name": "tax", "type": "module", "main": "index.js"}',
                 "packages/cart/cart.js": 'import { rate } from "tax";\n\nexport class Cart {\n  items = [];\n  add(price) {\n    this.items.push(price * rate);\n    this.saved = false;\n    return this.items[0];\n  }\n}\n',
                 "packages/cart/cart.test.js": 'import test from "node:test";\nimport assert from "node:assert";\nimport { Cart } from "./cart.js";\ntest("adds", () => assert.equal(new Cart().add(3), 6));\n'})
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    report = gaps(root, "--file", "packages/cart/cart.js", command=("node", "--test", "packages/cart/cart.test.js"))
    assert [(item["line"], item["when"]) for item in report["unnoticed"]] == [(7, "this line is gone")]
    assert report["tests"]["passed"] == 1 and report["noticed"] >= 4


@pytest.mark.skipif(os.name != "nt", reason="only Windows needs a command's full name")
def test_a_windows_command_script(repo, tmp_path, monkeypatch):
    write(tmp_path, {"bin/checkcart.cmd": f'@"{sys.executable}" -m unittest\r\n'})
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    assert len(gaps(repo, "--file", "cart.py", command=("checkcart",))["unnoticed"]) == 5
