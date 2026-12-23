"""Trusted plans may cache isolated probes, never the final integration suite."""
import json
import sys

from test_workflow_brief import shop, workflow  # noqa: F401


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
