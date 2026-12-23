"""A note for the next session: what it keeps, what it refuses to pass on, and what it says has changed since."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

from forge_test_helpers import SCRIPT, run_cmd, run_raw
from runtime_support import load_runtime
from test_undo import git, write

NOTE = """## Goal
Let a customer cancel an order.

## Did not work
- `refundOrder()` in `src/refunds.js`: it needs an admin.

## Next
Call `cancelOrder()` from `src/orders.js`, then run `npm test`.
"""


@pytest.fixture
def repo(tmp_path):
    root = (tmp_path / "shop").resolve()
    write(root, {"src/orders.js": "export function cancelOrder() {}\n", "package.json": '{"scripts": {"test": "node --test"}}\n'})
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "Add orders")
    return root


def save(root, note=NOTE, code=0, **options):
    run = subprocess.run([sys.executable, str(SCRIPT), "handover", "save", "--target-dir", str(root), "--note", "-"],
                         input=note.encode(), capture_output=True, check=False, **options)
    assert run.returncode == code, run.stdout + run.stderr
    return json.loads(run.stdout)


def show(root, *args, code=0):
    run = run_raw("handover", "show", "--target-dir", str(root), *args)
    assert run.returncode == code, run.stdout + run.stderr
    return json.loads(run.stdout) if "--pretty" not in args else run.stdout


def commit(root, files, message="change"):
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-qm", message)


def test_a_note_is_kept_for_its_branch_and_out_of_git(repo):
    git(repo, "switch", "-qc", "feature/cancel")
    write(repo, {"src/orders.js": "export function cancelOrder(id) {}\n"})
    saved = save(repo)
    assert saved["path"] == ".nicodeen/handover/feature/cancel.md" and saved["to_settle"] == [] and saved["uncommitted"] == ["src/orders.js"]
    assert git(repo, "status", "--porcelain") == " M src/orders.js\n"
    text = (repo / saved["path"]).read_text(encoding="utf-8")
    assert text.startswith("# Handover: feature/cancel\n\nSaved 2") and "“Add orders”, with 1 file not committed.\n\n## Goal" in text
    report = show(repo)
    assert report["note"] == NOTE and not any(report[name] for name in ("commits", "changed", "missing", "rewritten"))
    assert report["next_action"].startswith("Take the note's next step.") and "needs a yes" in report["next_action"]
    shown = show(repo, "--pretty")
    assert "Call `cancelOrder()`" in shown and "  Nothing changed.\n" in shown and "nicodeen-handover" not in shown


def test_what_changed_since_is_told_and_what_was_only_committed_is_not(repo):
    write(repo, {"src/orders.js": "export function cancelOrder(id) {}\n", "draft.txt": "a\n", "keep.txt": "same\n"})
    save(repo)
    commit(repo, {"draft.txt": "b\n"}, "Cancel by id")
    write(repo, {"new.txt": "n\n"})
    report = show(repo)
    assert [line.split(" ", 1)[1] for line in report["commits"]] == ["Cancel by id"] and report["changed"] == ["draft.txt", "new.txt"]
    assert report["missing"] == [] and report["next_action"].startswith("Hold the note against what changed")
    commit(repo, {"src/orders.js": "export function dropOrder(id) {}\n", "package.json": "{}\n"}, "Rename")
    report = show(repo)
    assert [(item["line"], item["text"]) for item in report["missing"]] == [(8, "cancelOrder()"), (8, "npm test")]
    shown = show(repo, "--pretty")
    assert "  Commits (2)\n" in shown and "  No longer in the project (2)\n    line 8: cancelOrder()" in shown


def test_names_that_are_wrong_when_it_is_saved_are_told_then_and_not_again(repo):
    saved = save(repo, NOTE.replace("`cancelOrder()`", "`cancelOrders()`").replace("## Goal\n", "Goal: \n").replace("## Next", "## Later"))
    assert [item["kind"] for item in saved["to_settle"]] == ["no-goal", "no-next", "no-such-name"] and "Correct" in saved["next_action"]
    assert saved["to_settle"][2] == {"kind": "no-such-name", "line": 8, "text": "cancelOrders()"}
    assert show(repo)["missing"] == []
    assert save(repo, NOTE + "word " * 1300)["to_settle"][0]["kind"] == "long"


def test_a_secret_never_reaches_the_file(repo):
    secret = "sk-" + "ant-api03-" + "a1B2" * 12
    saved = save(repo, NOTE + f"\nThe key is {secret}.\n")
    assert [item["kind"] for item in saved["to_settle"]] == ["secret"] and secret not in (repo / saved["path"]).read_text(encoding="utf-8")


def test_a_saved_note_can_be_changed_and_saved_again(repo):
    path = repo / save(repo)["path"]
    path.write_text(path.read_text(encoding="utf-8").replace("Let a customer", "Let any customer"), encoding="utf-8")
    assert run_cmd("handover", "save", "--target-dir", str(repo), "--note", str(path))["success"]
    text = path.read_text(encoding="utf-8")
    assert text.count("# Handover:") == text.count("nicodeen-handover") == 1 and show(repo)["note"] == NOTE.replace("Let a", "Let any")


def test_a_note_from_another_branch_or_checkout_is_found_but_not_compared(repo):
    save(repo)
    git(repo, "worktree", "add", "-q", "-b", "side", str(repo.parent / "side"))
    missing = show(repo.parent / "side", code=1)
    assert missing["error"] == "No note is saved for side." and [note["branch"] for note in missing["others"]] == ["main"]
    assert Path(missing["others"][0]["path"]) == repo / ".nicodeen/handover/main.md"
    git(repo, "switch", "-qc", "other")
    report = show(repo, "--branch", "main")
    assert report["note"] == NOTE and "changed" not in report and "main, and other is checked out" in report["next_action"]
    assert "Not compared: another branch is checked out." in show(repo, "--branch", "main", "--pretty")
    assert "no name for a branch" in show(repo, "--branch", "../../x", code=1)["error"]


def test_a_history_that_was_rewritten(repo):
    commit(repo, {"a.txt": "a\n"})
    save(repo)
    git(repo, "commit", "--amend", "-qm", "reworded")
    report = show(repo)
    assert report["rewritten"] and report["changed"] == [] and "no longer in this branch's history" in show(repo, "--pretty")


def test_before_the_first_commit_and_without_git(tmp_path):
    fresh = tmp_path / "fresh"
    write(fresh, {"src/orders.js": "export function cancelOrder() {}\n", "package.json": '{"scripts": {"test": "x"}}\n'})
    assert save(fresh)["path"] == ".nicodeen/handover/HEAD.md"
    report = show(fresh)
    assert report["note"] == NOTE and "changed" not in report and report["missing"] == []
    assert "Without Git, only names were looked up" in show(fresh, "--pretty")
    git(fresh, "init", "-q", "-b", "main")
    assert save(fresh)["path"] == ".nicodeen/handover/main.md"
    commit(fresh, {"new.txt": "n\n"}, "First")
    report = show(fresh)
    assert [line.split(" ", 1)[1] for line in report["commits"]] == ["First"] and report["changed"] == ["new.txt"]


def test_a_check_that_passed_then_counts_only_for_the_same_files(repo, monkeypatch):
    handover = load_runtime(SCRIPT).handover
    proof = {"commands": ["npm test"], "passed": "2026-12-23 09:00"}
    monkeypatch.setattr(handover._finish_check, "proof", lambda target: proof)
    handover.save(repo, NOTE)
    assert "npm test passed on these files." in (repo / ".nicodeen/handover/main.md").read_text(encoding="utf-8")
    assert "npm test passed then, on the files as they are now." in "\n".join(handover._text(handover.show(repo, None)))
    monkeypatch.setattr(handover._finish_check, "proof", lambda target: None)
    assert "npm test passed then. Run it again: the files changed." in "\n".join(handover._text(handover.show(repo, None)))


def test_many_and_large_files_are_told_by_size_and_time(repo, monkeypatch):
    handover = load_runtime(SCRIPT).handover
    monkeypatch.setattr(handover, "MANY", 1)
    write(repo, {"a.bin": "a\n", "b.bin": "b\n"})
    handover.save(repo, NOTE)
    assert handover.show(repo, None)["changed"] == []
    write(repo, {"b.bin": "bigger\n"})
    assert handover.show(repo, None)["changed"] == ["b.bin"]


@pytest.mark.parametrize("damage,said", [
    (lambda text: text.split("<!--")[0], "has lost its last line"), (lambda text: text.replace('"saved"', '"when"'), "this version can't read")])
def test_a_note_without_its_facts_is_not_guessed_at(repo, damage, said):
    path = repo / save(repo)["path"]
    path.write_text(damage(path.read_text(encoding="utf-8")), encoding="utf-8")
    assert said in show(repo, code=1)["error"]
    assert run_cmd("help", "--target-dir", str(repo))["notes"] == []


def test_an_empty_note_and_a_missing_file_are_refused(repo):
    assert "The note is empty." in save(repo, "## Next\n", code=1)["error"]
    assert run_raw("handover", "save", "--target-dir", str(repo), "--note", str(repo / "none.md")).returncode == 1
    assert show(repo, code=1)["next_action"].startswith("Ask the user where the work stopped.")


def test_help_offers_the_note_when_there_is_no_plan(repo):
    save(repo)
    result = run_cmd("help", "--target-dir", str(repo))
    assert result["topic"] == "resume" and "go on from the note" in result["prompt"] and [note["branch"] for note in result["notes"]] == ["main"]
    assert "Read it with handover show." in run_raw("help", "--target-dir", str(repo), "--pretty").stdout
