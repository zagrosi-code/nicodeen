"""A green CI run alone cannot prove a release reached consumers."""
import importlib
import json
from pathlib import Path

import pytest

from forge_test_helpers import ROOT


@pytest.fixture
def release_status(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    assert (ROOT / "tools/release_status.py").exists()
    return importlib.import_module("release_status")


def test_release_rollup_checks_every_surface_and_refuses_stale_evidence(release_status):
    tool = release_status
    checks = {name: lambda: "evidence" for name in tool.SURFACES}
    assert tool.collect(checks)["complete"]
    for name in tool.SURFACES:
        assert not tool.collect(checks | {name: lambda: None})["complete"]
    checks["npm"] = lambda: (_ for _ in ()).throw(OSError("offline"))
    report = tool.collect(checks)
    assert not report["complete"] and report["checks"]["npm"]["state"] == "unavailable"
    assert report["checks"]["docs7"]["state"] == "verified"


def test_context_evidence_must_identify_the_same_release_and_project(release_status, tmp_path):
    path = tmp_path / "context.json"
    data = {"library": "/zagrosi-code/nicodeen", "text": "nicodeen release 0.12.0", "source": "https://github.com/zagrosi-code/nicodeen/blob/main/docs7/workflow.mdx"}
    path.write_text(json.dumps(data))
    assert release_status.indexed(path, "0.12.0")
    for change in ({"text": "nicodeen release 0.12.01"}, {"source": "https://example.org"}, {"library": "/other/nicodeen"}):
        path.write_text(json.dumps(data | change))
        assert not release_status.indexed(path, "0.12.0")


def test_market_requires_both_the_listing_and_host_version(release_status):
    def read(path):
        return json.loads((ROOT / path).read_text(encoding="utf-8"))
    for host in ("codex", "claude"):
        assert release_status.market(host, read("package.json")["version"], read)
        assert not release_status.market(host, "0.0.1", read)
        assert not release_status.market(host, "0.0.1", lambda _: {"plugins": []})


def test_green_historical_commit_does_not_verify_a_different_main(release_status, monkeypatch):
    from types import SimpleNamespace

    tool = release_status
    monkeypatch.setattr(tool, "run", lambda *args: "a" * 40)
    monkeypatch.setattr(tool, "api", lambda path: {"sha": "b" * 40})
    monkeypatch.setattr(tool, "validated", lambda sha: {"html_url": "green"})
    monkeypatch.setattr(tool, "_text", lambda url: "{}")
    args = SimpleNamespace(context7=None, codex_root=None, claude_root=None)
    assert "main" in tool.inspect(args)["next"]
    monkeypatch.setattr(tool, "api", lambda path: {"sha": "a" * 40})
    assert "main" not in tool.inspect(args)["next"]
