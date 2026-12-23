"""`undo find` brings back lost versions of a file from wherever this computer still holds them, and touches nothing."""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from forge_test_helpers import SCRIPT
from runtime_support import load_runtime
from test_undo import disk, git, write

NOW = datetime.now(timezone.utc).isoformat()
SESSION = "0aa1b2c3-0000-0000-0000-000000000000"


@pytest.fixture
def forge(monkeypatch, tmp_path):
    """The home folder, with the hosts' and editors' records, is the test's own."""
    home = tmp_path / "home"
    home.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.setenv("APPDATA", str(home / "AppData"))
    for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    return load_runtime(SCRIPT)


@pytest.fixture
def root(tmp_path):
    root = (tmp_path / "app").resolve()
    write(root, {"src/a.txt": "one\n", "other.txt": "x\n"})
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    return root


@pytest.fixture
def find(forge, root, tmp_path, capsys):
    def run(*names, code=0, out="found"):
        capsys.readouterr()
        before = disk(root)
        assert forge.entrypoint.main(["undo", "find", *names, "--target-dir", str(root), "--out", str(tmp_path / out)]) == code
        payload = json.loads(capsys.readouterr().out)
        assert disk(root) == before
        return payload
    return run


def bodies(payload):
    """Each file's versions, newest first, as the source and the text of its copy."""
    return {file["path"]: [(version["source"], Path(version["copy"]).read_text(encoding="utf-8")) for version in file["versions"]]
            for file in payload["files"]}


def records(path, *rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows) + '{"cut off', encoding="utf-8")


def claude(root, *rows, folder=None):
    slug = "".join(letter if letter.isalnum() and letter.isascii() else "-" for letter in str(root))
    records(Path.home() / ".claude/projects" / (folder or slug) / f"{SESSION}.jsonl",
            *({"sessionId": SESSION, "timestamp": NOW, "cwd": str(root), **row} for row in rows))


def test_git_still_holds_a_dropped_stash_a_discarded_commit_and_its_untracked_files(root, find):
    write(root, {"src/a.txt": "stashed\n", "src/new.txt": "untracked\n"})
    git(root, "stash", "-u")
    git(root, "stash", "drop")
    write(root, {"src/a.txt": "committed, then reset\n"})
    git(root, "commit", "-qam", "second")
    git(root, "reset", "-q", "--hard", "HEAD~")
    found = bodies(find("src"))
    assert {text for _, text in found["src/a.txt"]} == {"one\n", "stashed\n", "committed, then reset\n"}
    assert [(source.partition(" ")[0], text) for source, text in found["src/new.txt"]] == [("Git", "untracked\n")]


def test_content_staged_and_never_committed_is_offered_without_a_name(root, find):
    write(root, {"src/plan.txt": "only ever staged\n"})
    git(root, "add", "-A")
    git(root, "reset", "-q", "--hard")
    lost = find("src/plan.txt")
    assert not lost["files"] and lost["unnamed"]["count"] == 1
    assert [path.read_text() for path in Path(lost["unnamed"]["folder"]).iterdir()] == ["only ever staged\n"]


def test_a_saved_state_is_found_by_a_bare_name_and_a_glob(forge, root, find):
    write(root, {".env": "KEY=1\n"})
    forge.undo.save(root, "turn", "x")
    (root / ".env").unlink()
    assert bodies(find(".env")) == {".env": [("saved state 1", "KEY=1\n")]}
    assert list(bodies(find("*.txt", out="globbed"))) == ["other.txt", "src/a.txt"]


def test_claude_code_sessions_give_what_was_written_edited_and_read(root, find):
    lost, name = str(root / "src/lost.txt"), "src/lost.txt"
    claude(root, {"toolUseResult": {"type": "create", "filePath": lost, "content": "first\n", "originalFile": None}, "timestamp": "2026-12-01T10:00:00Z"},
           {"toolUseResult": {"filePath": lost, "originalFile": "first, by hand\n", "oldString": "hand", "newString": "tool", "replaceAll": False},
            "timestamp": "2026-12-01T11:00:00Z"},
           {"toolUseResult": {"type": "text", "file": {"filePath": lost, "content": "whole\n", "startLine": 1, "numLines": 1, "totalLines": 1}},
            "timestamp": "2026-12-01T12:00:00Z"},
           {"toolUseResult": {"type": "text", "file": {"filePath": lost, "content": "a part\n", "startLine": 1, "numLines": 1, "totalLines": 9}}},
           {"toolUseResult": {"filePath": str(root.parent / "elsewhere/lost.txt"), "content": "not ours"}},
           {"toolUseResult": ["odd"]}, {"snapshot": {"trackedFileBackups": {name: None, "src/x": {"backupFileName": "../../lost.txt"}}}})
    found = bodies(find(name))[name]
    assert [text for _, text in found] == ["whole\n", "first, by tool\n", "first, by hand\n", "first\n"]
    assert found[0][0] == f"read in Claude Code session {SESSION[:8]}"


def test_claude_code_checkpoints_and_a_session_started_in_a_folder_above(root, find):
    config = Path.home() / ".claude"
    copy = config / "file-history" / SESSION / "abc123@v2"
    copy.parent.mkdir(parents=True)
    copy.write_text("checkpointed\n")
    above = "".join(letter if letter.isalnum() else "-" for letter in str(root.parent))
    claude(root.parent, {"snapshot": {"trackedFileBackups": {"app/src/lost.txt": {"backupFileName": "abc123@v2", "backupTime": NOW}}}}, folder=above)
    assert bodies(find("lost.txt")) == {"src/lost.txt": [("Claude Code's checkpoint", "checkpointed\n")]}


def test_codex_sessions_give_added_and_deleted_files(root, find):
    patch = "*** Begin Patch\n*** Add File: src/lost.txt\n+one\n+two\n*** Update File: src/a.txt\n@@\n-one\n+1\n*** End Patch"
    records(Path.home() / ".codex/sessions/2026/12/01/rollout-2026-12-01T10-00-00-x.jsonl",
            {"timestamp": NOW, "type": "session_meta", "payload": {"cwd": str(root)}},
            {"timestamp": "2026-12-01T10:00:00Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch", "input": patch}},
            {"timestamp": "2026-12-01T11:00:00Z", "type": "event_msg", "payload": {"type": "patch_apply_end", "changes": {
                "src/lost.txt": {"type": "delete", "content": "as it was deleted\n"}, "src/a.txt": {"type": "update", "unified_diff": "@@"}}}})
    assert bodies(find("src/lost.txt"))["src/lost.txt"] == [
        ("delete in Codex session 2026-12-01T10-00-00", "as it was deleted\n"), ("added in Codex session 2026-12-01T10-00-00", "one\ntwo\n")]


def test_an_editor_s_local_history_is_read(root, find):
    base = {"darwin": "Library/Application Support", "win32": "AppData"}.get(sys.platform, ".config")
    history = Path.home() / base / "Cursor/User/History/1a2b"
    write(history, {"x1.txt": "typed by hand\n", "entries.json": json.dumps({
        "version": 1, "resource": (root / "src/lost.txt").as_uri(), "entries": [{"id": "x1.txt", "timestamp": time.time() * 1000}, {"id": "gone.txt"}]})})
    assert bodies(find("src/lost.txt")) == {"src/lost.txt": [("Cursor local history", "typed by hand\n")]}


def test_the_copy_equal_to_the_present_file_is_marked_and_old_records_are_left(root, find, forge, capsys):
    claude(root, {"toolUseResult": {"filePath": str(root / "src/a.txt"), "content": "from a session\n"}, "timestamp": "2100-01-01T00:00:00Z"})
    [file] = find("src/a.txt")["files"]
    assert file["present"] and [version.get("same_as_present", False) for version in file["versions"]] == [False, True]
    for path in Path.home().rglob("*.jsonl"):
        os.utime(path, (time.time() - 90 * 86400,) * 2)
    assert len(find("src/a.txt", out="again")["files"][0]["versions"]) == 1
    assert "not a new or empty folder" in find("src/a.txt", code=1)["error"]


def test_a_place_that_cannot_be_read_is_named_and_the_others_still_count(root, find, forge, monkeypatch):
    def broken(search):
        raise ValueError("no such luck")
        yield

    monkeypatch.setitem(forge.lost_files.PLACES, "Codex sessions", broken)
    found = find("src/a.txt")
    assert found["not_read"] == {"Codex sessions": "no such luck"} and found["files"] and "Codex sessions" not in found["looked_in"]


def test_a_project_without_git_is_searched_too(forge, tmp_path, capsys):
    root = tmp_path / "plain"
    write(root, {"keep.txt": "x"})
    claude(root.resolve(), {"toolUseResult": {"filePath": str(root.resolve() / "lost.txt"), "content": "back\n"}})
    assert forge.entrypoint.main(["--pretty", "undo", "find", "lost.txt", "none.txt", "--target-dir", str(root)]) == 0
    text = capsys.readouterr().out
    copy = next(line.strip() for line in text.splitlines() if line.strip().endswith(".txt"))
    assert text.startswith("lost.txt (missing)\n") and Path(copy).read_text() == "back\n"
    if os.name == "posix":
        assert Path(copy).parents[1].stat().st_mode & 0o077 == 0
    assert subprocess.run(["git", "status"], cwd=root, capture_output=True, check=False).returncode  # Still no repository.
