"""What a change leaves behind: each kind of junk is found, and ordinary code is left alone."""

import json
import subprocess

import pytest

from forge_test_helpers import SCRIPT, run_raw
from runtime_support import load_runtime
from test_undo import git, write


@pytest.fixture
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def repo(tmp_path):
    root = (tmp_path / "app").resolve()
    write(root, {"src/app.py": "import json\n\n\ndef load(path):\n    return json.loads(path.read_text())\n",
                 "src/app.ts": "export const one = 1;\n", "package.json": '{"dependencies": {"react": "19"}}\n', "tests/test_app.py": ""})
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    return root


def leads(forge, repo, files):
    write(repo, files)
    return [(item["kind"], item["path"], item["line"]) for item in forge.leftovers.scan(repo)["findings"]]


COMMENTS = [
    ("chat-note", ["# As requested, retry three times", "# Now uses the shared client", "x = 1  # Fixed: off by one", "# Moved to utils",
                   "# Per the reviewer's feedback, keep the lock", "# Before this change it returned None", "# UPDATED: new signature",
                   "# Instead of the old implementation, ask the cache", "# Improved version", "# \u2705 Works"]),
    ("placeholder", ["# In a real app, this would call the API", "# ... rest of the code", "# For now, return a constant",
                     "# Simulate an API call", "# TODO placeholder until the service is ready", "# Your code here"]),
    ("restates", ["# Load the user settings", "# Increment user settings"]),
]


@pytest.mark.parametrize("kind,comment", [(kind, text) for kind, texts in COMMENTS for text in texts])
def test_comments_that_help_no_reader(forge, repo, kind, comment):
    assert leads(forge, repo, {"src/new.py": f"{comment}\nuser_settings = load(path)\n"}) == [(kind, "src/new.py", 1)]


@pytest.mark.parametrize("comment", [
    "# Settings may hold tokens, so never log them", "# Renamed files count on both sides", "# Added in version 3.2", "# fixed-string search",
    "# The user requested a refund before it shipped", "# Load user settings before the plugins read them", "# type: ignore[attr]",
    "# The reviewer approves each payment", "# After the fix is recorded, the case closes", "#!/usr/bin/env python3", "# Settings"])
def test_comments_with_something_to_say_stay(forge, repo, comment):
    assert leads(forge, repo, {"src/new.py": f"{comment}\nuser_settings = load(path)\n"}) == []


@pytest.mark.parametrize("name,text,line", [
    ("src/new.py", "a = 1\n# old = load(path)\n# save(old)\nb = 2\n", 2),
    ("src/new.ts", "const a = 1;\n// const old = load(path);\n// save(old);\n", 2),
    ("src/new.tsx", "return <p>\n  {/* <OldBanner /> */}\n</p>;\n", 2),
    ("src/app.ts", "// export const one = 1;\nexport const two = 2;\n", 1)])
def test_commented_out_code(forge, repo, name, text, line):
    assert leads(forge, repo, {name: text}) == [("dead-code", name, line)]


def test_prose_in_comments_is_not_code(forge, repo):
    assert leads(forge, repo, {"src/new.py": "# The queue drains in order (oldest first):\n# a job that fails goes back once.\na = 1\n",
                               "src/new.ts": "// Sizes are in pixels.\n// The grid snaps to eight.\nexport const grid = 8;\n"}) == []


@pytest.mark.parametrize("name,text,found", [
    ("src/new.ts", "export function a() {\n  console.log(value);\n}\n", True),
    ("src/new.ts", "export function a() {\n  debugger;\n}\n", True),
    ("src/new.py", "def a():\n    breakpoint()\n", True),
    ("src/new.py", "def a():\n    print(value)\n", True),
    ("src/new.rs", "fn a() {\n    dbg!(value);\n}\n", True),
    ("scripts/new.ts", "const a = 1;\nconsole.log(a);\n", False),
    ("src/new.py", "import argparse\nprint('done')\n", False),
    ("tests/new.test.ts", "const a = 1;\nconsole.log(a);\n", False)])
def test_debug_output(forge, repo, name, text, found):
    assert leads(forge, repo, {name: text}) == ([("debug", name, 2)] if found else [])


def test_a_file_that_already_logs_may_log_more(forge, repo):
    write(repo, {"src/log.ts": "console.log('ready');\n"})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "log")
    assert leads(forge, repo, {"src/log.ts": "console.log('ready');\nconsole.log(user);\n"}) == []


@pytest.mark.parametrize("name,text,found", [
    ("src/new.py", "try:\n    a()\nexcept Exception:\n    pass\n", 3),
    ("src/new.py", "try:\n    a()\nexcept: pass\n", 3),
    ("src/new.ts", "try {\n  a();\n} catch (error) {\n}\n", 3),
    ("src/new.ts", "\n\nfetch(url).catch(() => {});\n", 3),
    ("src/new.py", "try:\n    a()\nexcept Exception:  # The cache is optional.\n    pass\n", None),
    ("src/new.py", "try:\n    a()\nexcept FileNotFoundError:\n    pass\n", None),
    ("src/new.ts", "try {\n  a();\n} catch (error) {\n  report(error);\n}\n", None)])
def test_errors_hidden_without_a_word(forge, repo, name, text, found):
    assert leads(forge, repo, {name: text}) == ([("swallowed-error", name, found)] if found else [])


def test_stand_ins_in_code(forge, repo):
    assert leads(forge, repo, {
        "src/new.ts": 'const key = process.env.KEY ?? "your-api-key";\nconst text = "Lorem ipsum dolor";\n',
        "src/new.py": "def pay():\n    raise NotImplementedError\n",
        "src/base.py": "class Shape:\n    def area(self):\n        raise NotImplementedError\n\n\nclass Square(Shape):\n    side = 1\n",
        "tests/test_pay.py": "# Mock data\nkey = 'your-api-key'\n"}) == [
            ("placeholder", "src/new.py", 2), ("placeholder", "src/new.ts", 1), ("placeholder", "src/new.ts", 2)]


def test_files_nobody_asked_for(forge, repo):
    stray = ["IMPLEMENTATION_SUMMARY.md", "debug_login.py", "docs/FIX_NOTES.md", "screen.png", "src/app.py.bak", "src/app_new.py", "test_quick.py"]
    kept = ["CHANGELOG.md", "docs/summary.md", "docs/screen.png", "src/new.py", "src/plan_v2.py", "tests/test_quick.py"]
    assert leads(forge, repo, {name: b"\0" if name.endswith("png") else "a = 1\n" for name in stray + kept}) == [
        ("stray-file", name, None) for name in stray]


BLOCK = "".join(f"    total_{number} = price_of(item_{number}) * quantity_of(item_{number})\n" for number in range(8))


def test_code_that_exists_elsewhere(forge, repo):
    write(repo, {"src/prices.py": f"def prices():\n{BLOCK}", "src/dates.ts": "export function formatDate(day: Date, zone: string) {\n"
                 "  const text = new Intl.DateTimeFormat(locale, { zone }).format(day);\n  return text;\n}\n"})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "prices")
    write(repo, {"src/cart.py": f"def cart():\n    basket = []\n{BLOCK}", "tests/test_cart.py": BLOCK, "src/card.ts":
                 "const formatDate = (day: Date, zone: string) => {\n  const text = new Intl.DateTimeFormat(locale, { zone }).format(day);\n"
                 "  return text.trim();\n};\n", "src/other.ts": "function formatDate(rows) {\n  return rows.map((row) => row.cells.join('-'));\n}\n"})
    found = forge.leftovers.scan(repo)["findings"]
    assert [(item["kind"], item["path"], item["line"]) for item in found] == [("repeats", "src/card.ts", 1), ("repeats", "src/cart.py", 3)]
    assert found[1]["text"] == "lines 3-10 match src/prices.py:2-9" and found[0]["text"].endswith("is also defined in src/dates.ts:1")


def test_moved_code_is_not_a_copy(forge, repo):
    write(repo, {"src/prices.py": f"def prices():\n{BLOCK}"})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "prices")
    (repo / "src/prices.py").unlink()
    assert leads(forge, repo, {"src/cart.py": f"import json\n\n\ndef prices():\n{BLOCK}"}) == []


@pytest.mark.parametrize("name,before,after", [
    ("package.json", '{"dependencies": {"react": "19"}}\n', '{"dependencies": {"left-pad": "1", "react": "19"}}\n'),
    ("requirements.txt", "requests==2\n", "requests==2\nleft-pad>=1\n"),
    ("pyproject.toml", '[project]\ndependencies = ["requests>=2"]\n', '[project]\ndependencies = ["requests>=2", "left-pad>=1"]\n'),
    ("Cargo.toml", '[dependencies]\nserde = "1"\n', '[dependencies]\nserde = "1"\nleft-pad = { version = "1" }\n'),
    ("Gemfile", "gem 'rails'\n", "gem 'rails'\ngem 'left-pad'\n")])
def test_new_packages_are_named(forge, repo, name, before, after):
    write(repo, {name: before})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "manifest", "--allow-empty")
    write(repo, {name: after})
    [found] = forge.leftovers.scan(repo)["findings"]
    assert (found["kind"], found["path"], found["text"]) == ("dependency", name, "left-pad") and found["line"]


def test_generated_files_and_unchanged_lines_are_left_out(forge, repo):
    write(repo, {"src/app.py": "# Now uses json\nimport json\n"})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "old junk")
    assert leads(forge, repo, {"src/app.py": "# Now uses json\nimport json\nimport os\n", "dist/app.js": "// Added for now\n"}) == []


def test_a_branch_is_compared_with_where_it_left_the_default_branch(repo):
    git(repo, "switch", "-qc", "side")
    write(repo, {"src/new.py": "# As requested\na = 1\n"})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "side")
    write(repo, {"src/more.py": "# Per your request, two\nb = 2\n"})

    def scan(*args, code=0):
        run = run_raw("leftovers", "--target-dir", str(repo / "src"), *args)
        assert run.returncode == code, run.stdout + run.stderr
        return run.stdout

    both = json.loads(scan())
    assert [item["path"] for item in both["findings"]] == ["src/more.py", "src/new.py"] and both["counts"] == {"chat-note": 2}
    assert [item["path"] for item in json.loads(scan("--base", "main", "--head", "HEAD"))["findings"]] == ["src/new.py"]
    assert [item["path"] for item in json.loads(scan("--base", "HEAD"))["findings"]] == ["src/more.py"]
    assert "Comments about the change or the chat" in scan("--pretty") and "src/new.py:1  As requested" in scan("--pretty")
    assert "names no commit" in json.loads(scan("--base", "nowhere", code=1))["error"]


def test_a_whole_project_is_read_as_if_all_of_it_were_new(repo):
    write(repo, {"src/old.py": "def total(rows):\n    # In a real app, this would call the API\n    return 0\n"})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "stand-in")
    assert json.loads(run_raw("leftovers", "--target-dir", str(repo)).stdout)["findings"] == []
    report = json.loads(run_raw("leftovers", "--target-dir", str(repo), "--all").stdout)
    assert ("placeholder", "src/old.py") in [(item["kind"], item["path"]) for item in report["findings"]]
    assert run_raw("leftovers", "--target-dir", str(repo), "--all", "--base", "main").returncode == 2


def test_a_new_repository_and_a_folder_without_git(forge, tmp_path):
    root = (tmp_path / "fresh").resolve()
    write(root, {"a.py": "# As requested\nb = 1\n"})
    assert "Git" in json.loads(run_raw("leftovers", "--target-dir", str(root)).stdout)["error"]
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    assert [item["kind"] for item in forge.leftovers.scan(root)["findings"]] == ["chat-note"]
