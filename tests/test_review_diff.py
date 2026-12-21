"""Review a change without enrolling it in a plan or mutating its checkout."""
import json
import shutil
import sys
from types import SimpleNamespace

import pytest
from forge_test_helpers import ROOT, git_out, load_zagrosi_module, run_raw
from test_project_commands import BOUND_BY_PERMISSIONS, link_to_itself, unreadable


def test_windows_snapshot_paths_on_every_python_version(monkeypatch):
    snapshot = load_zagrosi_module().change_snapshot
    # Exercise the Windows branch without changing the host's pathlib implementation.
    monkeypatch.setattr(snapshot, "os", SimpleNamespace(name="nt"))
    for name in ("labels.py", "src/CONtext.py", "lib/COM10/foo.ts", "my project/café.txt"):
        assert snapshot._path(name).as_posix() == name
    for name in ("NUL.txt", "con/index.ts", "lib/Lpt1.log/a", "src/a:b", "src./a", "src/label ", "src/what?"):
        with pytest.raises(ValueError, match="unsafe Git path"):
            snapshot._path(name)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "labels"
    shutil.copytree(ROOT / "examples/first-task", root)
    git_out(root, "init", "-q")
    git_out(root, "config", "user.name", "Test")
    git_out(root, "config", "user.email", "test@example.invalid")
    git_out(root, "add", ".")
    git_out(root, "-c", "commit.gpgsign=false", "commit", "-qm", "starter")
    (root / "labels.py").write_text('''def normalize(value):
    try:
        return value.strip()
    except AttributeError:
        raise TypeError("label must be a string")
''')
    return root


def review(root, *args):
    run = run_raw("review-diff", "--target-dir", str(root), *args)
    assert run.returncode == 0, run.stdout + run.stderr
    return json.loads(run.stdout)


def test_existing_diff_has_caller_evidence_and_a_verified_counterexample(project):
    original = git_out(project, "status", "--porcelain")
    result = review(project)
    assert result["gaps"] and "labels.py:3" in result["page"]
    assert any("tests/test_labels.py" in str(row) for row in result["impact"])
    assert result["findings"][0]["confidence"] == "candidate"
    checked = review(project, "--", sys.executable, "-m", "unittest", "discover", "-s", "tests",
                     "-k", "test_non_string_methods_are_not_called")
    assert checked["reproduction"]["before"] == 0 and checked["reproduction"]["after"] == 1
    assert "test_non_string_methods_are_not_called" in checked["reproduction"]["diagnostic"]
    assert git_out(project, "status", "--porcelain") == original
    assert not (project / "__pycache__").exists()


def test_pr_review_uses_remote_head_without_creating_local_refs(project, tmp_path):
    remote = tmp_path / "team.git"
    git_out(tmp_path, "init", "--bare", str(remote))
    git_out(project, "remote", "add", "origin", str(remote))
    git_out(project, "push", "origin", "HEAD:refs/heads/main")
    git_out(project, "-c", "commit.gpgsign=false", "commit", "-am", "change")
    git_out(project, "push", "origin", "HEAD:refs/pull/7/head")
    before = git_out(project, "show-ref")
    (project / "labels.py").write_text("local changes")
    result = review(project, "--base", "main", "--pr", "7")
    assert result["head"] == git_out(project, "rev-parse", "HEAD")
    assert "labels.py:3" in result["page"]
    assert git_out(project, "show-ref") == before
    assert (project / "labels.py").read_text() == "local changes"


def test_impact_reads_reexports_and_flags_untracked_consumer(project):
    (project / "api.py").write_text("from labels import normalize as clean\n")
    (project / "caller.py").write_text("from api import clean\nclean('test')\n")
    result = run_raw("impact", "--target-dir", str(project), "--file", "labels.py", "--symbol", "normalize")
    assert result.returncode == 0, result.stderr
    assert "caller.py" in {row["path"] for row in json.loads(result.stdout)["callers"]}


def test_impact_never_reads_a_file_of_the_same_name_in_the_working_directory(project, tmp_path):
    link_to_itself(tmp_path / "labels.py")
    result = run_raw("impact", "--target-dir", str(project), "--file", "labels.py", "--symbol", "normalize", cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@BOUND_BY_PERMISSIONS
def test_impact_says_when_team_records_cannot_be_read(project):
    (project / ".nicodeen").mkdir()
    with unreadable(project / ".nicodeen"):
        result = run_raw("impact", "--target-dir", str(project), "--file", "labels.py", "--symbol", "normalize")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Team reservations are unavailable. Confirm ownership before editing." in json.loads(result.stdout)["gaps"]


def test_removed_reexports_and_non_code_changes_are_reviewable(project):
    from test_impact import workspace

    for name, text in {**workspace(), "api.py": "from labels import normalize as clean\n",
                       "service.py": "from api import clean\n"}.items():
        path = project / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)
    git_out(project, "add", ".")
    git_out(project, "-c", "commit.gpgsign=false", "commit", "-qm", "exports")
    (project / "packages/lib/src/index.ts").write_text("export {}")
    (project / "api.py").write_text("")
    (project / "CHANGELOG.md").write_text("Breaking change")
    (project / ".env.local").write_text("PRIVATE=hidden")
    report = review(project)
    paths = {row["path"] for item in report["impact"] for row in item["callers"]}
    assert {"packages/ui/screen.tsx", "service.py"} <= paths
    assert "+Breaking change" in report["patches"]["CHANGELOG.md"]
    assert "PRIVATE=hidden" not in str(report)


def test_skipped_gitlink_does_not_hide_changes(project):
    git_out(project, "restore", "labels.py")
    head = git_out(project, "rev-parse", "HEAD")
    git_out(project, "update-index", "--add", "--cacheinfo", f"160000,{head},dependency")
    git_out(project, "-c", "commit.gpgsign=false", "commit", "-qm", "gitlink")
    run = run_raw("review-diff", "--target-dir", str(project), "--base", head, "--head", "HEAD")
    error = json.loads(run.stdout)["error"]
    assert run.returncode and "incomplete" in error and "dependency" in error
