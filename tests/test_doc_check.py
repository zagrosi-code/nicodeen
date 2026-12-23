"""What a page says about a project is looked up in the project: paths, lines, links, commands and names."""

import json

import pytest

from forge_test_helpers import run_raw
from test_undo import git, write

APP = """import os


def load_config(path):
    return path.read_text()


def save(path, text):
    path.write_text(text)


CACHE = "cache.json"
"""


@pytest.fixture
def repo(tmp_path):
    root = (tmp_path / "app").resolve()
    write(root, {"src/app.py": APP, "src/util/io.ts": "export const readAll = 1\n", "web/package.json": '{"scripts": {"dev": "vite", "lint:css": "x"}}\n',
                 "package.json": '{"scripts": {"test": "vitest", "build": "tsc"}}\n', "scripts/release.sh": "echo\n", ".gitignore": "dist/\n.env.local\n",
                 "Makefile": "all: build\nbuild test: src\n\techo\nNAME := x\n", "docs/setup.md": "# Set up\n\n## First run\n\n## First run\n"})
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    return root


def check(repo, page, *, name="NOTE.md", args=(), code=0):
    """The report on one page, written beside the project unless its name starts with a slash."""
    path = repo / name[1:] if name.startswith("/") else repo.parent / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    run = run_raw("doc-check", str(path), "--target-dir", str(repo), *args)
    assert run.returncode == code, run.stdout + run.stderr
    return run.stdout if "--pretty" in args else json.loads(run.stdout)


def found(report):
    return [(item["kind"], item["line"], item["text"], item.get("hint")) for item in report["findings"]]


@pytest.mark.parametrize("line", [
    "`load_config()` in src/app.py:4 reads it, and `save` writes it at `src/app.py:8-9`.", "Look in `src/`, `util/io.ts` and `app.py`.",
    "See [setup](docs/setup.md#first-run-1), [the code](src/app.py:4) and [lines](src/app.py#L4-L9).", "Run `npm test`, `npm run build` and `make test`.",
    "Then `npm ci`, `npm install left-pad` and `yarn add x`, or `npx serve`.", "The build writes `dist/app.js` and reads `.env.local`.",
    "It keeps `cache.json` beside your files.", "Ask https://example.com/src/none.py:12 or `api.example.com/v1`.", "Copy `path/to/file.py` to `<name>.py` or `*.py`.",
    "Set `API_TOKEN` first.", "At 10:30 the ratio was 3:1 in v1.2:3.", "```python\nopen('src/none.py')\n```", "Run `bash scripts/release.sh` or `./scripts/release.sh`.",
    "<!-- src/none.py:1 -->", "[Report it](../../issues/new) or [write](mailto:a@example.com).", "`python -m http.server 80` and `node -e 1`.",
    "Run `pytest -q src/app.py::test_a src/util/`, `pytest --junitxml out/report.xml -k gone.py` or `npx vitest run io.ts --outputFile report.json`."])
def test_what_is_true_or_no_claim_at_all_passes(repo, line):
    assert found(check(repo, line + "\n")) == []


@pytest.mark.parametrize("line,finding", [
    ("Read `src/gone.py`.", ("no-such-file", "src/gone.py", None)), ("Read `lib/io.ts`.", ("no-such-file", "lib/io.ts", "src/util/io.ts")),
    ("It fails at src/gone.py:12.", ("no-such-file", "src/gone.py:12", None)), ("See src/app.py:90.", ("no-such-line", "src/app.py:90", "src/app.py has 12 lines")),
    ("See src/app.py:2.", ("empty-line", "src/app.py:2", None)), ("See src/app.py:9-4.", ("no-such-line", "src/app.py:9-4", "src/app.py has 12 lines")),
    ("`load_config()` lives at src/app.py:12.", ("moved-line", "src/app.py:12 beside `load_config`", "it is at line 4")),
    ("[Setup](docs/start.md)", ("broken-link", "docs/start.md", None)), ("[Setup](docs/setup.md#second-run)", ("broken-link", "docs/setup.md#second-run", "no such heading")),
    ("[IO](../util/io.ts)", ("broken-link", "../util/io.ts", "src/util/io.ts")), ("[Here](#nowhere)", ("broken-link", "#nowhere", "no such heading")),
    ("Run `npm run deploy`.", ("no-such-command", "npm run deploy", "no package.json has a script deploy")),
    ("Run `make deploy`.", ("no-such-command", "make deploy", "no makefile here has deploy")),
    ("Run `bash bin/release.sh`.", ("no-such-command", "bash bin/release.sh", "scripts/release.sh")),
    ("Run `python3 -m pytest tests/gone.py::test_a -q`.", ("no-such-command", "python3 -m pytest tests/gone.py::test_a -q", None)),
    ("Run `npx vitest run lib/io.ts`.", ("no-such-command", "npx vitest run lib/io.ts", "src/util/io.ts")),
    ("It calls `loadEverything()`.", ("no-such-name", "loadEverything()", None)), ("It sets `retry_count`.", ("no-such-name", "retry_count", None))])
def test_what_the_project_does_not_hold(repo, line, finding):
    [(kind, _, text, hint)] = found(check(repo, "# A\n\n" + line + "\n", name="/PAGE.md"))
    assert (kind, text, hint) == finding


def test_commands_in_a_shell_block_follow_the_folder_they_move_to(repo):
    page = "```bash\n$ cd web && npm run dev\nnpm run lint:css\nnpm run build:web\n```\n\n```bash\nnpm run build && npm run nope\n```\n"
    assert [(line, text) for _, line, text, _ in found(check(repo, page))] == [(4, "npm run build:web"), (8, "npm run nope")]


def test_a_page_in_a_folder_is_read_from_there(repo):
    assert found(check(repo, "See `io.ts`, `../app.py` and [it](io.ts).\n", name="/src/util/README.md")) == []
    assert found(check(repo, "[Setup](docs/setup.md)\n", name="/src/util/README.md"))[0][3] == "docs/setup.md"


def test_agent_instructions(repo):
    page = ("# Rules\n\n@docs/setup.md\n@docs/gone.md and `@docs/quoted.md`\nWrite to a@example.com.\n- Never force-push to main.\n"
            "- Run the tests and the linter before you finish.\n- Prefer small functions that do one thing and say so in their name.\n") + "x\n" * 200
    write(repo, {"AGENTS.md": page, "CLAUDE.md": "@AGENTS.md\n\n1. Prefer small functions that do one thing and say so in their name.\n",
                 "docs/adr/0001-old.md": "`src/gone.py`\n", "CHANGELOG.md": "`src/gone.py`\n"})
    report = json.loads(run_raw("doc-check", "--target-dir", str(repo)).stdout)
    assert report["pages"] == ["AGENTS.md", "CLAUDE.md", "docs/setup.md"] and report["checked"]["imports"] == 3
    assert found(report) == [("broken-import", 4, "@docs/gone.md", None)]
    first, second = report["instructions"]
    assert (first["long"], second["long"]) == (True, False)
    assert [(rule["line"], rule["option"]) for rule in first["could_be_hooks"]] == [(6, "--guardrails"), (7, "--check")]
    assert report["said_twice"] == [{"page": "CLAUDE.md", "line": 3, "text": "prefer small functions that do one thing and say so in their name.", "also": "AGENTS.md:8"}]
    assert report["too_much_for_codex"] is False
    text = run_raw("doc-check", "--target-dir", str(repo), "--pretty").stdout
    assert "over the 200 that agents follow well" in text and "a hook can hold this (--guardrails)" in text and "CLAUDE.md:3 repeats AGENTS.md:8" in text
    write(repo, {"AGENTS.md": "word " * 7000})
    assert json.loads(run_raw("doc-check", "--target-dir", str(repo)).stdout)["too_much_for_codex"]


def test_instructions_git_ignores_are_read_and_one_file_under_two_names_once(repo):
    write(repo, {"AGENTS.md": "Prefer small functions that do one thing and say so in their name.\n", ".git/info/exclude": "CLAUDE.md\nCLAUDE.local.md\n",
                 "CLAUDE.local.md": "`src/gone.py`\n"})
    try:
        (repo / "CLAUDE.md").symlink_to("AGENTS.md")
    except OSError:
        pytest.skip("needs symbolic links")
    report = json.loads(run_raw("doc-check", "--target-dir", str(repo)).stdout)
    assert report["pages"] == ["AGENTS.md", "CLAUDE.local.md", "docs/setup.md"] and report["said_twice"] == []
    assert [item["page"] for item in report["findings"]] == ["CLAUDE.local.md"]


def test_a_folder_without_git(tmp_path):
    write(tmp_path / "app", {"README.md": "`src/a.py` and `src/b.py`\n", "src/a.py": "a = 1\n"})
    report = json.loads(run_raw("doc-check", "--target-dir", str(tmp_path / "app")).stdout)
    assert [item["text"] for item in report["findings"]] == ["src/b.py"]


def test_the_text_says_what_was_looked_up(repo):
    text = check(repo, "`src/app.py` and `load_config`\n", args=("--pretty",))
    assert "looked up 1 path, 1 name" in text and "Every path, link, line and command leads somewhere." in text
    text = check(repo, "`src/gone.py` and `load_everything`\n", args=("--pretty",))
    assert "1: [no-such-file] src/gone.py" in text and "Names the code never uses" in text


def test_many_findings_are_counted_and_a_missing_page_is_an_error(repo):
    report = check(repo, "".join(f"`src/gone{number}.py`\n" for number in range(100)))
    assert (len(report["findings"]), report["more"]) == (80, 20)
    assert not json.loads(run_raw("doc-check", str(repo / "none.md"), "--target-dir", str(repo)).stdout)["success"]
    assert not json.loads(run_raw("doc-check", "--target-dir", str(repo / "none")).stdout)["success"]


def test_this_repository_keeps_its_own_word():
    """Paths and commands the public pages name exist, apart from ones that stand for the reader's own project."""
    from forge_test_helpers import ROOT
    report = json.loads(run_raw("doc-check", "--target-dir", str(ROOT)).stdout)
    assert not [item for item in report["findings"] if item["kind"] in ("broken-link", "broken-import", "no-such-line", "moved-line")]
