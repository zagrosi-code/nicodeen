"""Matched workloads require identical results and reproducible counters."""
import json
import os
import sys

import pytest
from forge_test_helpers import git_out, install_editable, load_zagrosi_module, run_raw, write_program
from test_project_commands import BOUND_BY_PERMISSIONS, unreadable


@pytest.fixture
def page(tmp_path):
    repo = tmp_path / "shop"
    repo.mkdir()
    git_out(repo, "init", "-q")
    git_out(repo, "config", "user.name", "Test")
    git_out(repo, "config", "user.email", "test@example.invalid")
    script = repo / "page.py"
    script.write_text("""import json
from pathlib import Path
Path('ran').touch()
print(json.dumps(dict(workload="page-100", result=list(range(100)), queries=2, network_calls=1, elapsed_ms=50)))
""")
    git_out(repo, "add", ".")
    git_out(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "base")

    def measure(*args):
        command = run_raw("performance", "--target-dir", str(repo), "--base", "HEAD", *args,
                          "--", sys.executable, "page.py")
        assert not (repo / "ran").exists()
        result = json.loads(command.stdout)
        assert result["success"] == (command.returncode == 0)
        return result

    return repo, script, measure


def test_query_budget_and_packet_are_bound_to_the_candidate(page, tmp_path):
    repo, script, measure = page
    script.write_text(script.read_text().replace("queries=2", "queries=102"))
    report = measure("--max-queries", "2", "--max-network-calls", "1")
    assert report["status"] == "regression"
    assert report["counters"]["queries"] == {"before": 2, "after": 102, "limit": 2, "status": "regression"}
    assert report["counters"]["network_calls"]["status"] == "passed"
    assert "page-100" not in str(report)
    path = tmp_path / "cost.json"
    path.write_text(json.dumps(report))
    packet = load_zagrosi_module().performance.packet(path, repo)
    assert "102" in packet and "regression" in packet
    nested = repo / "web"
    nested.mkdir()
    assert load_zagrosi_module().performance.packet(path, nested) == packet
    path.write_text(json.dumps({**report, "counters": None}))
    with pytest.raises(ValueError):
        load_zagrosi_module().performance.packet(path, repo)
    path.write_text(json.dumps(report))
    script.write_text("pass")
    assert "stale" in load_zagrosi_module().performance.packet(path, repo)


@pytest.mark.parametrize("change", ["range(99)", "range(101)"])
def test_cheaper_incorrect_result_cannot_pass(page, change):
    _, script, measure = page
    script.write_text(script.read_text().replace("range(100)", change).replace("queries=2", "queries=1"))
    assert measure("--max-queries", "2")["status"] == "mismatch"


def test_noisy_timing_cannot_prove_a_budget(page):
    _, script, measure = page
    script.write_text(script.read_text().replace("elapsed_ms=50", "elapsed_ms=500 if Path('odd').exists() else 1")
                      + "\nPath('odd').touch()\n")
    assert measure("--max-slowdown-pct", "5")["status"] == "inconclusive"


def test_stable_counts_and_failure_paths(page):
    _, script, measure = page
    assert measure("--max-network-calls", "1", "--max-slowdown-pct", "0")["success"]
    for value in ("True", "None", "-1", "1.5"):
        script.write_text(f'print(\'{{"workload":"test","result":true,"queries":{value}}}\')')
        assert not measure("--max-queries", "2")["success"]
    script.write_text("raise SystemExit(42)")
    assert not measure("--max-queries", "2")["success"]


@pytest.fixture
def compare(page):
    """Compare a package that is installed from a folder of the project before and after a change to it."""
    repo, _, _ = page

    def run(folder, name, finder, start=lambda python: [python]):
        code = repo / folder / "__init__.py"
        code.parent.mkdir(parents=True, exist_ok=True)
        code.write_text("queries = 2\n")
        (repo / ".gitignore").write_text(".venv\n")
        git_out(repo, "add", ".")
        git_out(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "package")
        install_editable(repo, "tools/code", finder="tools")  # Not used, so it doesn't matter.
        python, _ = install_editable(repo, folder, finder=name if finder else "")
        code.write_text("queries = 102\n")
        uses = f"import json, logging, {name} as own; logging.getLogger(); print(json.dumps(dict(workload='own', result=1, queries=own.queries)))"
        return json.loads(run_raw("performance", "--target-dir", str(repo), "--base", "HEAD", "--max-queries", "200", "--", *start(python), "-c", uses).stdout)
    return run


@pytest.mark.parametrize("folder, name, finder", [("packages/cart/src/cart", "cart", False), ("packages/cart/cart", "cart", True),
                                                  ("packages/log/acme/logging", "acme.logging", True)])
def test_each_side_runs_its_own_code_of_a_package_that_is_installed_from_the_project(compare, folder, name, finder):
    """An editable install leads to the project's folder, which holds the changed version alone."""
    report = compare(folder, name, finder)
    assert report["success"] and report["counters"]["queries"] == {"before": 2, "after": 102, "limit": 200, "status": "passed"}, report


@pytest.mark.skipif(os.name == "nt", reason="Tools are linked to on POSIX only")
def test_each_side_runs_its_own_code_behind_a_link_to_a_program_of_another_environment(compare, tmp_path):
    """As `uv tool install --editable` and pipx link their programs into ~/.local/bin."""
    def linked(python):
        tool, link = tmp_path / "tools/own", tmp_path / "own"
        tool.parent.mkdir()
        (tmp_path / "shop/.venv").rename(tool)
        (tool / "bin/own").write_text(f"#!/bin/sh\nexec '{tool}/bin/python' \"$@\"\n")
        (tool / "bin/own").chmod(0o755)
        link.symlink_to(tool / "bin/own")
        return [str(link)]

    report = compare("packages/cart/src/cart", "cart", False, linked)
    assert report["success"] and report["counters"]["queries"] == {"before": 2, "after": 102, "limit": 200, "status": "passed"}, report


@pytest.mark.parametrize("option, refused", [("-I", True), ("-BE", True), ("-B", False)])
def test_a_python_that_cannot_be_led_to_the_packages_of_a_copy_is_refused(compare, option, refused):
    report = compare("packages/cart/src/cart", "cart", False, lambda python: [python, "-W", "error::EncodingWarning", option])
    assert ("with -I or -E" in report.get("error", "")) == refused != report["success"], report


@pytest.mark.parametrize("folder, name", [("packages/cart/code", "cart"), (".", "shop")])
def test_a_package_that_both_sides_would_share_is_refused(compare, folder, name):
    """A finder leads to it by a name that no folder of a copy has."""
    report = compare(folder, name, True)
    assert report["status"] == "error" and f"An editable install finds {name} in " in report["output"], report


COST = "import json\nprint(json.dumps(dict(workload='own', result=1, queries={})))\n"


@pytest.fixture
def cost(page, monkeypatch):
    """Compare a command that finds programs in `bin`, where `cost` makes 102 queries instead of the two that Git holds."""
    repo, _, _ = page
    write_program(repo / "bin", "cost", COST.format(2))
    (repo / ".gitignore").write_text("build\n")
    git_out(repo, "add", ".")
    git_out(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "cost")
    (repo / "bin/cost.py").write_text(COST.format(102))
    others = os.environ["PATH"]

    def run(*command, path="bin", pretty=()):
        monkeypatch.setenv("PATH", os.pathsep.join([str(repo / path), others]))
        monkeypatch.setenv("NODE_PATH", str(repo / path))
        monkeypatch.setenv("COST_OPTIONS", f"-v --from={repo / path}")
        said = run_raw(*pretty, "performance", "--target-dir", str(repo), "--base", "HEAD", "--max-queries", "200", "--", *command).stdout
        return said if pretty else json.loads(said)
    return repo, run


@pytest.mark.parametrize("command", [["cost"], *([sys.executable, "-c", f"import os, sys; sys.path.insert(0, os.environ[{name!r}].split('=')[-1]); import cost"]
                                                 for name in ("NODE_PATH", "COST_OPTIONS"))], ids=["PATH", "NODE_PATH", "options"])
def test_each_side_runs_its_own_code_behind_a_variable_that_leads_into_the_project(cost, command):
    report = cost[1](*command)
    assert report["success"] and report["counters"]["queries"] == {"before": 2, "after": 102, "limit": 200, "status": "passed"}, report


@pytest.mark.parametrize("text", ["python3 ~/shop/bin/cost.py", "cd $HOME/shop && bin/cost", "cd ${{HOME}} && python3 shop/bin/cost.py", "%USERPROFILE%/shop/bin/cost.py",
                                  "cd {home} && python3 shop/bin/cost.py",
                                  pytest.param("cd {home}/sh\\op && bin/cost", marks=pytest.mark.skipif(os.name == "nt", reason="There it parts folders"))])
def test_what_still_leads_into_the_project_is_refused(cost, monkeypatch, text):
    """Both sides would use the same file, which holds the change."""
    repo, run = cost
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(repo.parent))
    report = run("sh", "-c", text.format(home=repo.parent))
    assert "The command leads to " in report["error"] and "counters" not in report, report
    monkeypatch.setenv("BENCH", f"python3 {repo / 'bin/cost.py'}")
    assert "BENCH leads to " in run("cost")["error"]


def test_copies_in_a_temporary_folder_of_the_project_are_not_taken_for_it(cost, monkeypatch):
    repo, run = cost
    (repo / "build").mkdir()
    for name in ("TMPDIR", "TMP", "TEMP"):
        monkeypatch.setenv(name, str(repo / "build"))
    report = run("cost")
    assert report["success"] and report["counters"]["queries"]["after"] == 102 and "note" not in report, report


def test_a_program_that_the_base_lacks_is_not_borrowed_from_the_project(cost):
    """Although no commit holds it yet, both sides would run the same one, with the changed code beside it."""
    repo, run = cost
    write_program(repo / "new", "fresh", COST.format(102))
    assert "missing" in run("fresh", path="new")["error"]
    assert "exit code 2" in run(sys.executable, str(repo / "new/fresh.py"))["error"]


def test_a_build_of_the_project_is_no_program_to_compare(cost):
    repo, run = cost
    write_program(repo / "build", "fresh", COST.format(102))
    for command in ("fresh", str(repo / "build" / ("fresh.cmd" if os.name == "nt" else "fresh"))):
        report = run(command, path="build")
        assert "Git ignores build/fresh" in report["error"] and "counters" not in report
    data = [sys.executable, "-c", "import runpy, sys; runpy.run_path(sys.argv[1])", str(repo / "build/fresh.py")]
    note = "Git ignores {}build/fresh.py, so each copy used the project's own."
    assert run(*data)["note"] == note.format("")
    assert note.format("build, ") in run(*data, path="build", pretty=["--pretty"])  # PATH and NODE_PATH lead there too.


@BOUND_BY_PERMISSIONS
def test_what_git_ignores_is_told_also_in_a_closed_folder(cost, monkeypatch):
    """Such as the data of a local database, which belongs to another user."""
    repo, run = cost
    (repo / ".git/info/exclude").write_text(".venv\n")
    python, _ = install_editable(repo, "build/libs/kit", finder="kit")  # Not used, so it may be out of reach.
    monkeypatch.setenv("PGDATA", str(repo / "build/data"))
    monkeypatch.setenv("LAST", f"{repo}/bin/cost {'x' * 300}")  # Too long for a name.
    (repo / "build").mkdir()
    with unreadable(repo / "build"):
        report = run(python, "-c", "import json, os; print(json.dumps(dict(workload='own', result=os.environ['PGDATA'], queries=2)))")
        assert report["success"] and report["note"] == "Git ignores build/data, so each copy used the project's own.", report
        assert "Permission denied" in run("build/tool")["output"]


def test_sqlite_workload_counts_queries_and_reaches_the_human_packet(tmp_path):
    from test_review_packet import body, finished, packet

    forge = load_zagrosi_module()
    repo = finished(forge, tmp_path)
    workload = """import json, sqlite3
with sqlite3.connect(':memory:') as db:
    db.execute('CREATE TABLE orders (id INT)')
    db.executemany('INSERT INTO orders VALUES (?)', [(n,) for n in range(100)])
    statements = []
    db.set_trace_callback(statements.append)
    count = db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]
    rows = db.execute('SELECT id FROM orders ORDER BY id').fetchall()
    if __import__('pathlib').Path('src/labels.py').exists():
        rows = [db.execute('SELECT id FROM orders WHERE id=?', row).fetchone() for row in rows]
    print(json.dumps(dict(workload='orders', result=[count, rows], queries=len(statements))))
"""
    run = run_raw("performance", "--target-dir", str(repo), "--base", "HEAD^",
                  "--max-queries", "2", "--", sys.executable, "-c", workload)
    assert run.returncode == 1 and json.loads(run.stdout)["status"] == "regression", run.stdout
    report = tmp_path / "page.json"
    report.write_text(run.stdout)
    code, result = packet(forge, repo, "--performance-report", str(report))
    assert code == 0, result
    assert "queries 2 → 102 (limit 2, regression)" in body(repo)


def test_the_highest_peak_of_memory_counts_though_it_varies(page):
    repo, script, measure = page
    script.write_text(script.read_text().replace("queries=2", "queries=2, memory_bytes=500 + peak").replace(
        "print(", "Path('peak').open('a').write('x')\npeak = Path('peak').stat().st_size\nprint("))
    assert "for memory_bytes" in measure("--max-memory-bytes", "900")["error"]  # The base did not measure it.
    git_out(repo, "-c", "commit.gpgsign=false", "commit", "-qam", "measure the peak")
    report = measure("--max-memory-bytes", "503")
    assert report["status"] == "passed" and report["counters"]["memory_bytes"] == {"before": 503, "after": 503, "limit": 503, "status": "passed"}
    assert measure("--max-memory-bytes", "502")["status"] == "regression"
