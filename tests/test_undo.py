"""Saved states: what undo puts back, what it leaves alone, and that nothing unsaved is ever lost."""

import io
import json
import os
import random
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from forge_test_helpers import MANUAL_WAIVER, SCRIPT, run_raw
from runtime_support import load_runtime
from test_compact_plan import SECTION, invoke
from test_workflow_admission import two_sections

POSIX = pytest.mark.skipif(os.name != "posix", reason="POSIX permissions and links")


@pytest.fixture
def forge():
    return load_runtime(SCRIPT)


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout


def write(root, files):
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if isinstance(body, bytes) else body.encode())


def disk(root):
    """Every file and link outside Git's and nicodeen's folders, with its bytes."""
    found = {}
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if name.split("/")[0] in (".git", ".nicodeen"):
            continue
        if path.is_symlink():
            found[name] = os.readlink(path)
        elif path.is_file():
            found[name] = path.read_bytes()
    return found


@pytest.fixture(params=["git", "plain"])
def project(request, tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    write(root, {"src/a.txt": "one\n", "src/b.txt": "keep\n", ".env": "KEY=1\n", ".gitignore": ".env\n*.log\nbuild/\n",
                 "build/out.js": "built"})
    if request.param == "git":
        git(root, "init", "-q")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "first")
    return root


@pytest.fixture
def repo(project):
    if not (project / ".git").is_dir():
        pytest.skip("needs a repository")
    return project


def hook(forge, monkeypatch, capsys, name, root, event, code=0):
    """One host event, as the installed hook gets it; returns what it said on stderr."""
    event = {"session_id": "s1", "cwd": str(root), **event}
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(event).encode())))
    assert forge.entrypoint.main(["hooks", "run", name, "--host", "claude", "--target-dir", str(root)]) == code
    said = capsys.readouterr()
    assert not said.out  # An answer would reach the model or hold up the call.
    return said.err


@pytest.fixture
def prompt(forge, monkeypatch, capsys, project):
    return lambda text="go on", session="s1", code=0: hook(
        forge, monkeypatch, capsys, "undo", project,
        {"hook_event_name": "UserPromptSubmit", "prompt": text, "session_id": session}, code)


@pytest.fixture
def command(forge, monkeypatch, capsys, project):
    return lambda text: hook(forge, monkeypatch, capsys, "undo-command", project, {
        "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": text}})


@pytest.fixture
def undo(forge, capsys, project):
    def run(*args, code=0):
        capsys.readouterr()
        assert forge.entrypoint.main(["undo", *args, "--target-dir", str(project)]) == code
        return json.loads(capsys.readouterr().out)
    return run


def test_a_turn_can_be_undone_and_the_undo_taken_back(project, prompt, undo):
    before = disk(project)
    prompt("make a two")
    write(project, {"src/a.txt": "two\n", "src/new/deep.txt": "new\n"})
    (project / "src/b.txt").unlink()
    after = disk(project)
    prompt("undo that")
    shown = undo("show")
    assert (shown["changed"], shown["back"], shown["removed"]) == (["src/a.txt"], ["src/b.txt"], ["src/new/deep.txt"])
    assert disk(project) == after and not shown["applied"]
    done = undo("restore")
    assert done["state"]["label"] == "make a two" and disk(project) == before and not (project / "src/new").exists()
    assert undo("restore", str(done["saved_before"]))["applied"] and disk(project) == after


def test_the_project_git_is_untouched(repo, prompt, undo):
    write(repo, {"src/a.txt": "staged\n", "src/c.txt": "added\n"})
    git(repo, "add", "-A")
    write(repo, {"src/a.txt": "and changed\n"})
    index, refs = (repo / ".git/index").read_bytes(), git(repo, "for-each-ref")
    prompt("change more")
    write(repo, {"src/a.txt": "more\n"})
    undo("restore")
    assert (repo / "src/a.txt").read_bytes() == b"and changed\n"
    assert (repo / ".git/index").read_bytes() == index
    assert git(repo, "for-each-ref") == refs and not git(repo, "stash", "list") and git(repo, "log", "--oneline").count("\n") == 1
    git(repo, "clean", "-fdxq")
    assert undo("list")["states"]  # The states are out of reach of git clean.


def test_each_undo_goes_one_turn_further_back(project, prompt, undo):
    for text in ("two", "three"):
        prompt(f"make it {text}")
        write(project, {"src/a.txt": f"{text}\n"})
    prompt("undo that")
    assert undo("restore")["state"]["label"] == "make it three" and (project / "src/a.txt").read_text() == "two\n"
    prompt("and the one before")
    assert undo("restore")["state"]["label"] == "make it two" and (project / "src/a.txt").read_text() == "one\n"
    prompt("start over")
    assert undo("restore", code=1)["error_code"] == "undo-nothing-to-undo"
    write(project, {"src/a.txt": "again\n"})
    prompt("undo that")
    assert undo("restore")["state"]["label"] == "start over" and (project / "src/a.txt").read_text() == "one\n"


def test_a_turn_that_changed_nothing_gives_its_place_to_the_next(project, prompt, undo):
    prompt("what is this?")
    prompt("add a file")
    write(project, {"src/c.txt": "c"})
    prompt()
    listed = undo("list")["states"]
    assert [state["label"] for state in listed] == ["go on", "add a file"]
    assert listed[1]["then_changed"] == {"files": 1, "first": ["src/c.txt"]} and "then_changed" not in listed[0]


def test_a_saved_state_keeps_the_start_of_the_turn_that_follows(project, prompt, undo):
    """The next turn begins with the files as saved, and undoing it must not reach past that point."""
    prompt("build it")
    write(project, {"src/a.txt": "built\n"})
    undo("save", "--label", "it works")
    prompt("restyle it")
    write(project, {"src/a.txt": "restyled\n"})
    prompt("undo that")
    assert undo("restore")["state"]["label"] == "restyle it" and (project / "src/a.txt").read_text() == "built\n"


@pytest.mark.parametrize("text", [
    "git reset --hard", "git checkout -- .", "git -C app restore src", "cd app && git clean -fdx", "git stash", "git pull",
    "rm -rf src", "cd x; rm a", "sudo rm a", "find . -name '*.txt' -delete", "sed -i '' s/a/b/ src/a.txt", "mv a b",
    "echo hi > src/a.txt", "npx rimraf dist", "Remove-Item -Recurse src", "del /s src", "perl -pi -e s/a/b/ x",
    "rsync -a --delete a/ b/", "(rm a)", "python x.py | xargs rm "])
def test_a_command_that_can_discard_work_is_preceded_by_a_state(forge, text):
    assert forge.undo.DISCARDS.search(text)


@pytest.mark.parametrize("text", ["ls -la", "git status", "git log --oneline", "pytest -q", "npm test 2>&1 | tail", "cat a.txt",
                                  "git diff", "curl -s x 2>/dev/null", "npm run format"])
def test_an_ordinary_command_saves_nothing(forge, text):
    assert not forge.undo.DISCARDS.search(text)


def test_work_a_command_destroyed_inside_a_turn_comes_back(project, prompt, command, undo):
    prompt("write the parser")
    write(project, {"src/parser.txt": "an hour of work\n", "src/a.txt": "wip\n"})
    command("ls")
    command("git checkout -- . && git clean -fdx")
    (project / "src/parser.txt").unlink()
    (project / ".env").unlink()
    write(project, {"src/a.txt": "one\n"})
    assert [state["kind"] for state in undo("list")["states"]] == ["command", "turn"]
    found = undo("restore", "--path", "src/parser.txt", "--path", ".env")
    assert found["state"]["kind"] == "command" and found["back"] == [".env", "src/parser.txt"]
    assert (project / "src/parser.txt").read_text() == "an hour of work\n" and (project / ".env").read_text() == "KEY=1\n"
    assert (project / "src/a.txt").read_text() == "one\n"  # Not named, so not touched.


def test_one_path_goes_back_alone_to_the_last_turn_that_changed_it(project, prompt, undo):
    prompt("change a")
    write(project, {"src/a.txt": "two\n"})
    prompt("change b")
    write(project, {"src/b.txt": "other\n"})
    prompt("undo a")
    done = undo("restore", "--path", "src/a.txt")
    assert done["state"]["label"] == "change a" and done["changed"] == ["src/a.txt"]
    assert (project / "src/b.txt").read_text() == "other\n"
    assert "not a file or folder inside" in undo("show", "--path", "../x", code=1)["error"]


def test_a_patch_shows_what_going_back_changes(project, prompt, undo):
    prompt()
    write(project, {"src/a.txt": "two\n"})
    assert "-two\n+one\n" in undo("show", "--diff")["diff"]


def test_files_come_back_byte_for_byte_and_no_filter_runs(repo, prompt, undo):
    git(repo, "config", "core.autocrlf", "true")
    git(repo, "config", "filter.spy.clean", "touch spied; cat")
    git(repo, "config", "filter.spy.smudge", "touch spied; cat")
    before = {"src/dos.txt": b"a\r\nb\r\n", "src/mixed.txt": b"a\r\nb\n", "src/bin": bytes(range(256)), "src/id.txt": b"$Id$\n"}
    write(repo, {".gitattributes": "* text=auto eol=crlf filter=spy ident\n", **before})
    prompt()
    write(repo, dict.fromkeys(before, "gone"))
    undo("restore")
    assert {name: (repo / name).read_bytes() for name in before} == before and not (repo / "spied").exists()


def test_an_ignored_file_goes_back_only_when_named(project, prompt, undo):
    prompt()
    write(project, {".env": "KEY=2\n", "src/a.txt": "two\n", "new.log": "x"})
    done = undo("restore")
    assert done["changed"] == ["src/a.txt"] and set(done["kept"]) == {".env", "new.log"} and "--path" in done["kept"][".env"]
    assert (project / ".env").read_text() == "KEY=2\n"
    undo("restore", str(done["state"]["id"]), "--path", ".env", "--path", "new.log")
    assert (project / ".env").read_text() == "KEY=1\n" and not (project / "new.log").exists()


def test_what_no_state_holds_is_never_touched(forge, project, prompt, undo, monkeypatch):
    monkeypatch.setattr(forge.undo, "FILE_LIMIT", 100)
    write(project, {"video.bin": "v" * 200})
    prompt("rename things")
    assert undo("save")["left_out"] == {"video.bin": "over 0 MB"}
    write(project, {"video.bin": "w" * 300, "src/a.txt": "x" * 200, ".gitignore": "", "build/out.js": "rebuilt"})
    done = undo("restore")
    assert (project / "video.bin").read_text() == "w" * 300 and (project / "build/out.js").read_text() == "rebuilt"
    assert done["kept"] == {"build/out.js": "it was there then, but its content was not saved",
                            "src/a.txt": "its present content is not saved"}
    assert (project / "src/a.txt").read_text() == "x" * 200 and (project / ".gitignore").read_text().startswith(".env")


def test_files_ignored_since_are_named_when_the_rules_go_back(project, prompt, undo):
    prompt()
    write(project, {".gitignore": ".env\n*.log\nbuild/\ncache/\n", "cache/x": "new"})
    assert undo("restore")["kept"] == {"cache/x": "it was not saved, as Git ignored it until now"}
    assert (project / "cache/x").exists()


def test_a_repository_inside_is_named_and_left_alone(project, prompt, undo):
    (project / "lib").mkdir()
    git(project / "lib", "init", "-q")
    write(project, {"lib/x.txt": "x"})
    assert undo("save")["left_out"] == {"lib": "a repository of its own"}
    write(project, {"lib/x.txt": "y", "src/a.txt": "two\n"})
    prompt()
    assert undo("restore")["changed"] == ["src/a.txt"] and (project / "lib/x.txt").read_text() == "y"


def test_a_hook_saves_the_other_checkout_the_session_works_in(forge, monkeypatch, capsys, repo, tmp_path):
    """A linked worktree and a repository inside the project have states of their own; an unrelated one has none."""
    tree, inner, other = tmp_path / "tree", repo / "lib", tmp_path / "other"
    git(repo, "worktree", "add", "-q", str(tree))
    for root in (inner, other):
        root.mkdir()
        git(root, "init", "-q")
    for cwd in (tree / "src", inner, other):
        hook(forge, monkeypatch, capsys, "undo", repo, {"prompt": "go", "cwd": str(cwd)})
    assert [bool(store and store.log.exists()) for store in map(forge.undo.find_store, (repo, tree, inner, other))] == [
        True, True, True, False]


def test_host_settings_and_the_guard_never_go_back(project, prompt, undo):
    write(project, {".claude/settings.json": "{}", ".nicodeen/guardrails.json": "{}", ".codex/hooks.json": "{}",
                    ".claude/agents/x.md": "one", ".nicodeen/lessons.md": "one"})
    prompt()
    changed = {".claude/settings.json": "{1}", ".nicodeen/guardrails.json": "{1}", ".codex/hooks.json": "{1}"}
    write(project, {**changed, ".claude/agents/x.md": "two", ".nicodeen/lessons.md": "two"})
    assert undo("restore")["changed"] == [".claude/agents/x.md", ".nicodeen/lessons.md"]
    assert {name: (project / name).read_text() for name in changed} == changed


@POSIX
def test_permissions_links_and_kinds_come_back(project, prompt, undo):
    write(project, {"key.pem": "k", "run.sh": "r", "thing/inside": "i", "plain": "p"})
    (project / "key.pem").chmod(0o600)
    (project / "run.sh").chmod(0o755)
    (project / "to-a").symlink_to("src/a.txt")
    (project / "to-none").symlink_to("missing")
    prompt()
    for name in ("key.pem", "run.sh", "to-a", "to-none", "plain"):
        (project / name).unlink()
    shutil.rmtree(project / "thing")
    write(project, {"thing": "now a file", "plain/now": "a folder", "to-a": "a file"})
    undo("restore")
    assert (project / "key.pem").stat().st_mode & 0o777 == 0o600 and os.access(project / "run.sh", os.X_OK)
    assert os.readlink(project / "to-a") == "src/a.txt" and os.readlink(project / "to-none") == "missing"
    assert (project / "thing/inside").read_text() == "i" and (project / "plain").read_text() == "p"


@POSIX
def test_nothing_is_written_through_a_link(project, prompt, undo, tmp_path):
    write(tmp_path, {"elsewhere/a.txt": "not ours"})
    prompt()
    shutil.rmtree(project / "src")
    (project / "src").symlink_to(tmp_path / "elsewhere")
    done = undo("restore")
    assert (tmp_path / "elsewhere/a.txt").read_text() == "not ours"
    assert not (project / "src").is_symlink() and (project / "src/a.txt").read_text() == "one\n" and not done["kept"]


def test_a_file_renamed_only_in_case_comes_back(repo, prompt, undo):
    prompt()
    (repo / "src/a.txt").rename(repo / "src/A.txt")
    git(repo, "rm", "-q", "--cached", "src/a.txt")
    undo("restore")
    assert (repo / "src/a.txt").read_text() == "one\n" and "a.txt" in os.listdir(repo / "src")


def test_several_sessions_get_their_own_turn_and_a_warning(forge, project, prompt, undo, monkeypatch):
    first, second = (f"{digit * 8}-0000-0000-0000-000000000000" for digit in "12")
    prompt("mine", session=first)
    write(project, {"src/a.txt": "two\n"})
    prompt("theirs", session=second)
    write(project, {"src/b.txt": "two\n"})
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", first)
    shown = undo("show")
    assert shown["state"]["label"] == "mine" and "Several sessions" in shown["warnings"][0]
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", second)
    assert undo("show")["state"]["label"] == "theirs"


def test_commits_stay(repo, prompt, undo):
    prompt()
    write(repo, {"src/a.txt": "two\n"})
    git(repo, "commit", "-qam", "second")
    assert "Commits made since stay" in undo("restore")["warnings"][0]
    assert git(repo, "log", "--oneline").count("\n") == 2 and git(repo, "status", "--short") == " M src/a.txt\n"


def test_a_file_changing_meanwhile_stops_the_undo(forge, project, prompt, undo, monkeypatch):
    prompt()
    write(project, {"src/a.txt": "two\n", "src/b.txt": "two\n"})
    plan = forge.undo._plan

    def slow(*args):
        write(project, {"src/a.txt": "written while undo was reading\n"})
        return plan(*args)

    monkeypatch.setattr(forge.undo, "_plan", slow)
    assert undo("restore", code=1)["error_code"] == "undo-files-moving"
    assert (project / "src/a.txt").read_text().startswith("written") and (project / "src/b.txt").read_text() == "two\n"


def test_labels_are_one_short_line_without_secrets(project, prompt, undo):
    prompt("\n  use token ghp_" + "a" * 36 + " to deploy\nsecond line")
    write(project, {"x": "x"})
    prompt("a" * 200)
    longest, secret = undo("list")["states"]
    assert "ghp_" not in secret["label"] and "second" not in secret["label"] and len(longest["label"]) == 80


def test_a_lock_left_by_a_killed_git_is_cleared_once_it_is_old(forge, project, prompt):
    prompt()
    store = forge.undo.find_store(project)
    lock = store.index.with_name(f"{store.index.name}.lock")
    write(project, {"src/a.txt": "two\n"})
    lock.touch()
    assert "was not saved" in prompt(code=1)
    os.utime(lock, (time.time() - 600,) * 2)
    prompt()
    assert not lock.exists()


def test_old_states_and_their_content_go(forge, repo, prompt, undo, monkeypatch):
    for number in range(5):
        write(repo, {"src/a.txt": f"{number}\n" * 50})
        prompt(f"turn {number}")
    store = forge.undo.find_store(repo)
    saved = json.loads(store.log.read_text())
    past = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
    for state in saved["states"][:3]:
        state["at"] = past
    store.log.write_text(json.dumps(saved))
    write(repo, {"src/a.txt": "last\n"})
    prompt("turn 5")
    assert [state["label"] for state in undo("list")["states"]] == ["turn 5", "turn 4", "turn 3"]
    assert len(store.git("for-each-ref").splitlines()) == 3
    monkeypatch.setattr(forge.undo, "STORE_LIMIT", -1)  # Full: the older half goes, content included, at once.
    monkeypatch.setattr(forge.undo, "TIDY_EVERY", 1)
    old = saved["states"][3]["tree"]
    write(repo, {"src/a.txt": "one more\n"})
    prompt("turn 6")
    assert [state["label"] for state in undo("list")["states"]] == ["turn 6", "turn 5"]
    assert subprocess.run(["git", "--git-dir", store.folder, "cat-file", "-e", old], capture_output=True, check=False).returncode
    undo("restore")
    assert (repo / "src/a.txt").read_text() == "last\n"


def test_the_index_is_rebuilt_when_its_content_is_gone(forge, project, prompt, undo):
    prompt()
    store = forge.undo.find_store(project)
    write(project, {"src/a.txt": "two\n"})
    store.index.write_bytes(b"not an index")
    prompt("next")
    undo("restore")
    assert (project / "src/a.txt").read_text() == "one\n"


def test_refusals(forge, project, undo, capsys, monkeypatch, tmp_path):
    assert undo("restore", code=1)["error_code"] == undo("list", code=1)["error_code"] == "undo-nothing-saved"
    assert forge.undo.find_store(project) is None  # Looking makes nothing.
    undo("save")
    assert undo("show", "7", code=1)["error_code"] == "undo-unknown-state"
    monkeypatch.setenv("HOME", str(project))
    monkeypatch.setenv("USERPROFILE", str(project))
    assert undo("save", code=1)["error_code"] == "undo-not-a-project"
    for target, code in ((Path(project.anchor), "undo-not-a-project"), (tmp_path / "none", "undo-no-project")):
        assert forge.entrypoint.main(["undo", "save", "--target-dir", str(target)]) == 1
        assert json.loads(capsys.readouterr().out)["error_code"] == code


@POSIX
def test_a_closed_store_says_to_ask_for_approval(forge, project, prompt, undo):
    if os.geteuid() == 0:
        pytest.skip("root opens every folder")
    prompt()
    folder = forge.undo.find_store(project).folder
    write(project, {"src/a.txt": "two\n"})
    for path in (folder, folder / "objects"):
        path.chmod(0o500)
    try:
        failed = undo("restore", code=1)
    finally:
        for path in (folder, folder / "objects"):
            path.chmod(0o700)
    assert failed["error_code"] == "undo-store-closed" and "approval" in failed["next_action"]


def test_a_garbled_event_still_saves(forge, monkeypatch, capsys, project):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"{not json")))
    assert forge.entrypoint.main(["hooks", "run", "undo", "--host", "codex", "--target-dir", str(project)]) == 0
    assert forge.undo.find_store(project)


def test_a_failing_hook_says_why_and_blocks_nothing(forge, monkeypatch, capsys, tmp_path):
    said = hook(forge, monkeypatch, capsys, "undo", tmp_path / "gone", {"prompt": "x"}, code=1)
    assert said.startswith("nicodeen undo hook: this state was not saved") and said.count("\n") == 1


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_the_hooks_install_prove_themselves_and_leave_the_states(project, host, tmp_path):
    where = ("--host", host, "--target-dir", str(project))
    installed = json.loads(run_raw("hooks", "install", *where, "--undo").stdout)
    assert installed["success"] and installed["undo_state"] == 1 and Path(installed["undo_store"]).is_dir()
    settings = json.loads(Path(installed["path"]).read_text())["hooks"]
    assert sorted(settings) == ["PreToolUse", "UserPromptSubmit"]
    tested = run_raw("hooks", "self-test", *where)
    report = json.loads(tested.stdout)
    assert report["success"] and [item["hook"] for item in report["hooks"]] == ["undo", "undo-command"], report
    removed = json.loads(run_raw("hooks", "uninstall", *where, "--undo").stdout)
    assert removed["removed_entries"] == 2 and Path(installed["undo_store"]).is_dir()


def test_install_leaves_the_settings_when_nothing_can_be_saved(project, tmp_path):
    env = {**os.environ, "PATH": str(tmp_path)}
    refused = json.loads(run_raw("hooks", "install", "--host", "claude", "--target-dir", str(project), "--undo", env=env).stdout)
    assert refused["error_code"] == "undo-cannot-save" and not (project / ".claude").exists()


def test_a_build_saves_its_start_and_each_section(repo, forge, capsys, undo, tmp_path):
    plan = two_sections(tmp_path / "labels")
    build = ("--sections-dir", str(plan / "sections"), "--target-dir", str(repo), "--flight", "off")
    checked = ("--review-status", "pass", "--verification-outcome", "passed", "--verification-source", "attestation",
               "--verification", "pytest -q", *MANUAL_WAIVER)
    assert invoke(forge, capsys, "implement-setup", *build)[0] == 0
    for number, section in enumerate((SECTION, "section-02-consumer"), 1):
        write(repo, {"src/a.txt": f"section {number}\n"})
        code, payload = invoke(forge, capsys, "implement-record-section", *build, "--section", section, *checked)
        assert code == 0, payload
    assert [state["label"] for state in undo("list")["states"]] == ["after section-02-consumer", f"after {SECTION}", "before the build of labels"]
    done = undo("restore")
    assert done["state"]["label"] == f"after {SECTION}" and (repo / "src/a.txt").read_text() == "section 1\n"


def test_a_build_outside_a_repository_or_beside_a_closed_one_goes_on(forge, project, capsys, monkeypatch, tmp_path):
    """Saving is a convenience there: it makes no folder in a project without Git, and never fails the build."""
    plan = two_sections(tmp_path / "labels")
    if (project / ".git").is_dir():
        def closed(*args):
            raise PermissionError(1, "Operation not permitted")
        monkeypatch.setattr(forge.undo, "save", closed)
    code, payload = invoke(forge, capsys, "implement-setup", "--sections-dir", str(plan / "sections"), "--target-dir", str(project), "--flight", "off")
    assert code == 0, payload
    assert forge.undo.find_store(project) is None


def test_the_list_reads_as_text(project, prompt, forge, capsys):
    prompt("make a two")
    write(project, {"src/a.txt": "two\n"})
    prompt("undo that")
    forge.entrypoint.main(["--pretty", "undo", "list", "--target-dir", str(project)])
    first, second, changed = capsys.readouterr().out.splitlines()
    assert first.endswith("before “undo that”") and second.endswith("before “make a two”") and changed.strip() == "then changed: src/a.txt"


NAMES = ("a", "b", "d/x", "d/y", "d/e/z", "build/out", "notes.log", "k.env", "é.txt", "sp ace", "-dash", "d", "build", "*.star")


def work(rng, root):
    """One random change, as an agent might make it."""
    path = root / rng.choice(NAMES)
    draw = rng.random()

    def clear():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)

    try:
        if draw < .55:
            if path.is_dir() and rng.random() < .5:
                return
            clear()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(rng.choice([b"", b"x\r\n", b"y\n" * 40, b"z" * 700, b"w" * 5000]) + rng.randbytes(2))
        elif draw < .75:
            clear()
        elif draw < .83 and os.name == "posix":
            clear()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(rng.choice(["a", "d", "nowhere"]))
        elif draw < .93:
            (root / ".gitignore").write_text("\n".join(rng.sample(["build/", "*.log", "*.env", "d/", "/a"], rng.randint(0, 3))) + "\n")
        elif (root / ".git").is_dir():
            git(root, "add", "-A")
            git(root, "commit", "-qm", "x", "--allow-empty")
    except OSError:  # A file where a folder would go.
        pass


@pytest.mark.parametrize("seed", range(4))
def test_random_work_is_never_lost(forge, project, monkeypatch, seed):
    """After each undo, every file is as it was, or saved; and as the state holds it, or named."""
    for name, limit in (("FILE_LIMIT", 4000), ("IGNORED_LIMIT", 600), ("IGNORED_FILES", 3)):
        monkeypatch.setattr(forge.undo, name, limit)
    rng = random.Random(seed)
    store = forge.undo.save(project, "turn")[2]

    def held(state):
        rows = (row.split(b"\t", 1) for row in store.git("ls-tree", "-r", "-z", state["tree"]).split(b"\0") if row)
        return {os.fsdecode(name): store.git("cat-file", "blob", head.split()[2].decode()) for head, name in rows}

    for _ in range(10):
        for _ in range(rng.randint(1, 5)):
            work(rng, project)
        if rng.random() < .5:
            forge.undo.save(project, rng.choice(["turn", "command", "section"]))
            continue
        states = forge.undo._states(store)["states"]
        before = {name: os.fsencode(body) if isinstance(body, str) else body for name, body in disk(project).items()}
        try:
            done = forge.undo.restore(store, rng.choice([None, rng.choice(states)["id"]]), [])
        except forge.undo.UndoError as exc:
            assert exc.code == "undo-nothing-to-undo"
            continue
        after = {name: os.fsencode(body) if isinstance(body, str) else body for name, body in disk(project).items()}
        states = {state["id"]: state for state in forge.undo._states(store)["states"]}
        then, saved = held(states[done["state"]["id"]]), held(states[done["saved_before"]])
        assert all(after.get(name) == body or saved.get(name) == body for name, body in before.items())
        assert all(after.get(name) == body for name, body in then.items() if name not in done["kept"])
