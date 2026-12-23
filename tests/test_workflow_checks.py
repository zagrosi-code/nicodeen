"""Trusted plans may cache isolated probes, never the final integration suite."""
import json
import os
import sys

from forge_test_helpers import git_out

from test_workflow_brief import shop as shop, workflow


def test_exact_probe_reuse_and_forced_integration(shop):
    plan = shop.parent / (shop.name + ".json")
    flag = plan.with_suffix(".count")
    check = [sys.executable, "-c", "import src.orders"]
    other = [sys.executable, "-c", "import src.forms"]
    suite = [sys.executable, "-c", f"open({str(flag)!r}, 'a').write('x')"]
    config = dict(environment="locked-python", checks=[check, check, other], integration=suite)
    plan.write_text(json.dumps(config))
    def run():
        return workflow(shop, "checks", "--plan", str(plan))
    first = run()
    assert len(first["checks"]) == 2 and first["duplicates"] == 1 and not any(r["reused"] for r in first["checks"])
    assert all(r["reused"] for r in run()["checks"])
    assert flag.read_text() == "xx"
    (shop / "ui.py").write_text("# edited\n")
    assert not any(r["reused"] for r in run()["checks"])
    plan.write_text(json.dumps(config | {"environment": "new-lock"}))
    assert not any(r["reused"] for r in run()["checks"])
    assert flag.read_text() == "xxxx"


def test_failing_probe_and_changed_outputs_cannot_turn_green(shop):
    plan = shop.parent / (shop.name + ".json")
    good = [sys.executable, "-c", "pass"]
    bad = [sys.executable, "-c", "raise SystemExit(3)"]
    for config in (dict(checks=[bad], integration=good), dict(checks=[good], integration=bad)):
        plan.write_text(json.dumps(config))
        report = workflow(shop, "checks", "--plan", str(plan), status=1)
        assert report["success"] is False and report["integration"]["exit"] == (0 if config["checks"] == [bad] else 3)


def test_matching_workload_compares_memory_time_queries_and_network(shop):
    plan = shop.parent / (shop.name + ".json")
    command = [sys.executable, "-c", """import json
from pathlib import Path
changed = Path("src/orders.py").read_text().startswith("#")
print(json.dumps(dict(workload="orders", result=2, queries=1, network_calls=0, elapsed_ms=100, memory_bytes=200 if changed else 100)))"""]
    workload = {"files": ["src/*.py"], "argv": command, "budgets": {"queries": 1, "network_calls": 0, "slowdown_pct": 5, "memory_bytes": 150}}
    plan.write_text(json.dumps(dict(integration=[sys.executable, "-c", "pass"], base="HEAD", workloads=[workload])))
    assert not workflow(shop, "checks", "--plan", str(plan))["workloads"]
    (shop / "src/orders.py").write_text("# changed")
    report = workflow(shop, "checks", "--plan", str(plan), status=1)
    comparison, = report["workloads"]
    assert comparison["timing"]["status"] == "passed" and comparison["status"] == "regression"
    assert comparison["counters"]["memory_bytes"]["before"] == 100
    assert comparison["counters"]["memory_bytes"]["after"] == 200


def test_unavailable_probe_still_runs_the_integration_check(shop):
    plan = shop.parent / "unavailable.json"
    plan.write_text(json.dumps(dict(checks=[["no-such-probe-z9"]], integration=[sys.executable, "-c", "pass"])))
    report = workflow(shop, "checks", "--plan", str(plan), status=1)
    assert report["checks"][0]["exit"] != 0 and report["integration"]["exit"] == 0


def test_probe_reuse_never_crosses_a_changed_environment(shop, monkeypatch):
    plan = shop.parent / "environment.json"
    plan.write_text(json.dumps(dict(environment="python3", checks=[[sys.executable, "-c",
        "import os; assert os.environ.get('TRIAL_MODE') == 'one'"]], integration=[sys.executable, "-c", "pass"])))
    monkeypatch.setenv("TRIAL_MODE", "one")
    assert workflow(shop, "checks", "--plan", str(plan))["success"]
    monkeypatch.setenv("TRIAL_MODE", "two")
    report = workflow(shop, "checks", "--plan", str(plan), status=1)
    assert not report["checks"][0]["reused"]


def test_bad_receipt_is_replaced_and_a_new_timeout_forces_a_fresh_run(shop):
    plan = shop.parent / "probe.json"
    marker = shop.parent / "runs"
    suite = [sys.executable, "-c", f"open({str(marker)!r}, 'a').write('x')"]
    plan.write_text(json.dumps(dict(environment="known-tools", checks=[[sys.executable, "-c", "pass"]], integration=suite)))
    def check(timeout):
        return workflow(shop, "checks", "--plan", str(plan), "--timeout", str(timeout))["checks"][0]
    first = check(60)
    assert not first["reused"]
    receipt = shop / ".git" / "nicodeen-workflow" / "checks" / (first["key"] + ".json")
    receipt.write_text("{")
    assert not check(60)["reused"]
    assert check(60)["reused"]
    assert not check(30)["reused"]
    assert marker.read_text() == "xxxx"


def test_git_normalised_crlf_does_not_schedule_an_unchanged_workload(shop):
    git_out(shop, "config", "core.autocrlf", "true")
    target = shop / "src/orders.py"
    target.write_bytes(b"def load_order(): return 2\r\n")
    git_out(shop, "add", "src/orders.py")
    git_out(shop, "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "commit", "-qm", "LF")
    assert not git_out(shop, "status", "--porcelain", "--", "src/orders.py")
    plan = shop.parent / "crlf.json"
    probe = [sys.executable, "-c", "import json; print(json.dumps(dict(workload='orders', result=1, queries=1)))"]
    spec = dict(files=["src/orders.py"], argv=probe, budgets={"queries": 1})
    plan.write_text(json.dumps(dict(workloads=[spec], integration=[sys.executable, "-c", "pass"])))
    assert workflow(shop, "checks", "--plan", str(plan))["workloads"] == []
    target.write_bytes(b"def load_order(): return 3\r\n")
    assert len(workflow(shop, "checks", "--plan", str(plan))["workloads"]) == 1


def test_an_incomplete_copy_still_runs_integration_and_cannot_certify_probes(shop):
    # A Git submodule is incomplete in a source-only copy, even without local symlink support.
    (shop / "vendor").mkdir()
    head = git_out(shop, "rev-parse", "HEAD")
    git_out(shop, "update-index", "--add", "--cacheinfo", f"160000,{head},vendor")
    plan = shop.parent / "links.json"
    marker = shop.parent / "integrations"
    suite = [sys.executable, "-c", f"open({str(marker)!r}, 'a').write('x')"]
    plan.write_text(json.dumps(dict(checks=[[sys.executable, "-c", "pass"]], integration=suite)))
    report = workflow(shop, "checks", "--plan", str(plan), status=1)
    assert report["integration"]["exit"] == 0 and marker.read_text() == "x"
    assert not report["current"] and not report["checks"] and report["error"]


def test_preserving_the_tool_timestamp_does_not_preserve_the_result(shop):
    tool = shop.parent / "checker.py"
    tool.write_text("#!/bin/sh\nexit 0\n" if os.name == "posix" else "raise SystemExit(0)\n")
    tool.chmod(0o755)
    check = [str(tool)] if os.name == "posix" else [sys.executable, str(tool)]
    previous = tool.stat()
    plan = shop.parent / "executables.json"
    plan.write_text(json.dumps(dict(environment="local", checks=[check], integration=[sys.executable, "-c", "pass"])))
    assert workflow(shop, "checks", "--plan", str(plan))["success"]
    tool.write_text(tool.read_text().replace("0", "1"))
    os.utime(tool, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    result = workflow(shop, "checks", "--plan", str(plan), status=1)
    assert not result["checks"][0]["reused"] and result["checks"][0]["exit"] == 1


def test_system_temporary_directory_accepts_external_inputs_only(shop):
    import tempfile
    from datetime import date
    from pathlib import Path

    directory = Path("/tmp") if sys.platform == "darwin" else shop.parent
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
        path = Path(handle.name)
    try:
        command = [sys.executable, "-c", "pass"]
        path.write_text(json.dumps(dict(integration=command)))
        assert workflow(shop, "checks", "--plan", str(path))["success"]
        path.write_text(json.dumps(dict(as_of=date.today().isoformat(), packages={})))
        assert workflow(shop, "dependencies", "--catalog", str(path))["success"]
    finally:
        path.unlink()
    with tempfile.TemporaryDirectory(dir=directory) as folder:
        assert workflow(shop, "trial", "freeze", "--candidate", "one", "--trial-dir", folder,
                        "--command", json.dumps(command))["frozen"] == 1
    alternate = shop.with_name(shop.name.swapcase())
    spelling = alternate if alternate.exists() and alternate.samefile(shop) else shop
    local = spelling / "plan.json"
    local.write_text(json.dumps(dict(integration=command)))
    assert "outside" in workflow(shop, "checks", "--plan", str(local), status=1)["error"]


def test_invalid_receipt_values_never_prevent_integration_or_grant_reuse(shop):
    plan = shop.parent / "values.json"
    marker = shop.parent / "calls"
    integration = [sys.executable, "-c", f"open({str(marker)!r}, 'a').write('x')"]
    plan.write_text(json.dumps(dict(environment="py", checks=[[sys.executable, "-c", "pass"]], integration=integration)))
    def run():
        return workflow(shop, "checks", "--plan", str(plan))["checks"][0]
    first = run()
    receipt = shop / ".git" / "nicodeen-workflow" / "checks" / (first["key"] + ".json")
    valid = json.loads(receipt.read_text())
    for replacement in ({"at": 10**400}, {"exit": False}):
        receipt.write_text(json.dumps(valid | replacement))
        assert not run()["reused"]
    assert marker.read_text() == "xxx"


def test_index_modes_distinguish_real_changes_on_filesystems_without_execute_bits(shop):
    from forge_test_helpers import load_zagrosi_module

    runtime = load_zagrosi_module()
    git_out(shop, "config", "core.filemode", "false")
    git_out(shop, "update-index", "--chmod=+x", "src/orders.py")
    git_out(shop, "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "commit", "-qm", "mode")
    base = runtime.change_snapshot.read(shop, "HEAD")
    current = runtime.change_snapshot.read(shop)
    assert "src/orders.py" not in runtime.workflow_checks._changed(shop, base, current)
    git_out(shop, "update-index", "--chmod=-x", "src/orders.py")
    assert "src/orders.py" in runtime.workflow_checks._changed(shop, base, current)
