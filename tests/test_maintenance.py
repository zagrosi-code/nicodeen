"""The surprise only opens after freezing both implementations and preserving the old checks."""
import json
import sys

from forge_test_helpers import git_out
from test_workflow_brief import shop as shop, workflow


def test_maintenance_trial_requires_two_frozen_versions_and_blind_preference(shop):
    peer = shop.parent / "candidate2"
    git_out(shop, "worktree", "add", "--detach", str(peer))
    (peer / "src/orders.py").write_text("def load_order():\n    return 1\n")
    folder = shop.parent / "trial"
    original = json.dumps([sys.executable, "-c", "from src.orders import load_order; assert load_order()==1"])
    surprise = json.dumps([sys.executable, "-c", "from src.orders import load_order; assert load_order(3)==3"])
    def run(root, action, *args, status=0):
        return workflow(root, "trial", action, "--trial-dir", str(folder), *args, status=status)
    request = ("--task", "Accept an optional order number", "--command", surprise)
    run(shop, "freeze", "--candidate", "author_sun", "--command", original)
    assert (folder / "trial.json.lock").is_file()
    assert not (shop / "trial.json.lock").exists()
    assert "two" in run(shop, "reveal", *request, status=1)["error"]
    run(peer, "freeze", "--candidate", "author_moon", "--command", original)
    for root, name in ((shop, "author_sun"), (peer, "author_moon")):
        run(root, "reveal", "--candidate", name, "--agent", "editor-" + name, *request)
        (root / "src/orders.py").write_text("def load_order(n=1): return n\n")
        result = run(root, "measure", "--candidate", name)
        assert result["regressions"] == 0 and result["files"] == 1 and result["seconds"] >= 0
    comparison = run(shop, "compare")
    assert set(comparison["arms"]) == {"A", "B"}
    assert "author_sun" not in str(comparison) and "author_moon" not in str(comparison)
    assert "load_order" in (folder / "blind/A.diff").read_text()
    assert run(shop, "judge", "--preference", "A")["preferred"] in ("author_sun", "author_moon")
    assert "already" in run(shop, "judge", "--preference", "B", status=1)["error"]


def test_trial_refuses_to_create_a_lock_in_the_checkout(shop):
    folder = shop / "implementation"
    report = workflow(shop, "trial", "compare", "--trial-dir", str(folder), status=1)
    assert "external trial" in report["error"] and not folder.exists()


def test_unchanged_candidate_and_replaced_trial_scripts_are_refused(shop):
    peer = shop.parent / "peer"
    git_out(shop, "worktree", "add", "--detach", str(peer))
    folder = shop.parent / "sealed"
    baseline = shop.parent / "original.py"
    followup = shop.parent / "surprise.py"
    baseline.write_text("assert True")
    followup.write_text("from pathlib import Path\nassert Path('added').exists()")
    def run(root, stage, author, *args, status=0):
        return workflow(root, "trial", stage, "--trial-dir", str(folder), "--candidate", author, *args, status=status)
    for root, name in ((shop, "sun"), (peer, "moon")):
        run(root, "freeze", name, "--command", json.dumps([sys.executable, str(baseline)]))
    run(shop, "reveal", "sun", "--agent", "editor", "--task", "Make a marker",
        "--command", json.dumps([sys.executable, str(followup)]))
    assert "edit" in run(shop, "measure", "sun", status=1)["error"]
    (shop / "added").write_text("new marker")
    for script in (baseline, followup):
        old = script.read_text()
        script.write_text("print('different check')")
        assert "changed" in run(shop, "measure", "sun", status=1)["error"]
        script.write_text(old)
    assert run(shop, "measure", "sun")["success"]


def test_blind_patch_must_show_file_and_newline_changes():
    import pytest
    from forge_test_helpers import load_zagrosi_module

    runtime = load_zagrosi_module()
    snapshot = runtime.change_snapshot.Snapshot
    original = snapshot("first", {"marker": b"ready"})
    for changed in (snapshot("new", {"marker": b"ready\n"}), snapshot("new", {"marker": b"ready", "extra": b""}),
                    snapshot("new", {"marker": b"ready"}, {"marker"})):
        with pytest.raises(ValueError, match="blind patch"):
            runtime.maintenance._measure(original, changed)


def test_blind_patch_distinguishes_deletion_empty_content_and_ending_changes():
    from forge_test_helpers import load_zagrosi_module

    runtime = load_zagrosi_module()
    snapshot = runtime.change_snapshot.Snapshot
    before = snapshot("old", {"marker": b"ready\n"})
    def patch(files):
        return runtime.maintenance._measure(before, snapshot("new", files))[0]
    assert patch({}) != patch({"marker": b""})
    assert patch({"marker": b"done"}) != patch({"marker": b"done\n"})
