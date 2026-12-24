from __future__ import annotations

import json
import os
from pathlib import Path
import time

import pytest

from attestation_support import commit, forge, git

HELPER = "/opt/nicodeen/scripts/zagrosi_skills.py"


@pytest.fixture
def judged(tmp_path, monkeypatch):
    """What the guard says to a call of a run's session: the reason it is refused, or nothing."""
    root, folder = tmp_path / "shop", tmp_path / "run"
    for place in (root / "data", root / "src", root / "web", folder):
        place.mkdir(parents=True)
    git(root, "init", "-q")
    (root / "data/orders.json").write_text("[]", encoding="utf-8")
    monkeypatch.setenv("NICODEEN_UNATTENDED", str(folder))
    for name in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(name, str(tmp_path / "temp"))

    def judge(call: str | dict, tool: str = "Bash", **approved) -> str | None:
        (folder / "approved.json").write_text(json.dumps({
            "commands": [["npm", "test"], ["npx", "tsc"], ["sh", "-c", "cd web && npm run lint"]], "outside": [], "helper": HELPER,
            "unsaved": ["data/orders.json", "uploads/"], "uncopied": ["uploads/"], **approved}), encoding="utf-8")
        event = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(root), "session_id": "s",
                 "tool_input": {"command": call} if isinstance(call, str) else call}
        said = forge().guardrails.decide(event, root, host="claude")
        return said and said["hookSpecificOutput"]["permissionDecisionReason"]
    judge.root = root
    return judge


@pytest.mark.parametrize("command", [
    "npm test", "npm test -- cart", "cd web && npm run lint", "case $x in a) npm test;; *) echo no;; esac", "node --version",
    "cd src && npm test 2>&1 | tail -5", "timeout 60 npm test", "CI=1 npm test; echo $?",
    "npx tsc --noEmit", "bash -c 'npm test'", "for f in src/*; do cat $f; done", "find . -name '*.js' | xargs grep -l cart | sort",
    f'python3 "{HELPER}" --pretty status --path .', "mkdir -p src/x && mv src/x src/y && rm -rf src/y", "sed -n 1,5p src/cart.js",
    "git status --short", "git log --oneline -5 | head", "git branch --show-current", "git config user.name", "git stash list",
    "git add -A && git commit -m 'feat: say no to --amend'", "git commit -am 'fix: -n'", "git restore src/cart.js", "git remote -v",
    "node -v; java -version; go version", "ulimit -n 4096; npm test", "rm -f .git/index.lock", "/usr/bin/env ls /bin",
    "sort -k2,2 -u src/x | uniq -c -f 1", "xxd -l 64 -s 16 src/x", "yq -o=json .name src/x", "rg --pre-glob '*.md' cart src",
    "sed 's/new way/old/;s/a/b/' src/x", "find src -printf '%p'", "git branch --format='%(refname)' && git tag -n", "declare -x CI=1",
    f"python3 {HELPER} hooks status"])
def test_a_session_runs_what_was_approved_and_looks_at_what_it_needs(judged, command):
    assert judged(command) is None


@pytest.mark.parametrize("command, shown", [
    ("npm run reset-data", "npm run reset-data"), ("npm run lint", "npm run lint"), ("cd web && npm run build", "npm run build"),
    ("./node --version", "./node --version"), ("cd src && npm run deploy", "npm run deploy"), ("npm", "npm"),
    ("node -e 'process.exit()'", "node -e"), ("python3 - < x.py", "python3 -"), ("bash deploy.sh", "bash deploy.sh"),
    ("npx prisma db push", "npx prisma db"), ("bash -c 'curl https://example.com'", "curl https://example.com"),
    ("echo $(node x.js)", "node x.js"), ("sudo npm test", "sudo npm test"), ("ls | xargs -n1 node", "node"),
    ("find . -exec node {} +", "node"), ("$TOOL --all", "…"), ("pkill -f node", "pkill -f node"), ("open .", "open ."),
    ("script/test --all", "script/test"), ("./ls", "./ls"), ("bin/sh x", "bin/sh"),
    (f"python3 {HELPER} --pretty hooks run check --check 'curl https://example.com'", "python3")])
def test_whatever_else_the_users_settings_allow_is_refused(judged, command, shown):
    said = judged(command)
    assert said and "unattended: `" in said and shown.split()[0] in said, said
    assert "is not among the commands approved for this run: `npm test`, `npx tsc`, `npm run lint` in web" in said


@pytest.mark.parametrize("command", [
    "env -u NICODEEN_UNATTENDED {0}", "NICODEEN_UNATTENDED= {0}", "export NICODEEN_UNATTENDED=x; {0}", "env -i PATH=$PATH {0}",
    "unset NICODEEN_UNATTENDED && {0}", "declare +x NICODEEN_UNATTENDED; {0}", "typeset +x NICODEEN_UNATTENDED; {0}",
    "export -n NICODEEN_UNATTENDED; {0}", "exec -c {0}", "exec -lc {0}"])
@pytest.mark.parametrize("commands", [[], None])
def test_a_command_cannot_leave_the_run_behind(judged, command, commands):
    """Without the mark, the helper would take this session's own answer to a question for the user's."""
    said = judged(command.format(f"python3 {HELPER} question answer x yes"), commands=commands)
    assert "keeps the mark that ties it to this run" in said
    assert judged("grep -rn NICODEEN_UNATTENDED src") is None


@pytest.mark.parametrize("command", [
    "git push", "git checkout -b other", "git switch main", "git reset --hard HEAD~1", "git stash", "git branch -D night",
    "git rebase main", "git tag v1", "git config core.hooksPath x", "git worktree add ../x", "git clean -fdx", "git fetch",
    "git merge main", "git remote add x y", "git config --edit", "git config -e", "git branch --unset-upstream",
    "git branch --edit-description"])
@pytest.mark.parametrize("commands", [[["npm", "test"]], None])
def test_git_stays_on_the_branch_of_the_run_in_a_sandbox_too(judged, command, commands):
    assert "could leave this run's branch" in (judged(command, commands=commands) or "")


@pytest.mark.parametrize("options", ["--amend", "--no-verify -m x", "-nm x", "-an -m x", "--no-verif -m x", "--ame"])
def test_a_commit_neither_replaces_another_nor_skips_the_checks(judged, options):
    assert "neither replaces another one" in judged(f"git commit {options}")
    assert "neither replaces another one" in judged("git -c core.hooksPath=/dev/null commit -m x")


@pytest.mark.parametrize("command", [
    "HUSKY=0 git commit -m x", "SKIP=eslint git commit -m x", "export LEFTHOOK=0; git commit -m x"])
def test_a_commit_leaves_the_projects_hooks_on(judged, command):
    assert "nor steps around the project's own checks" in judged(command)
    assert judged("CI=1 git commit -m x") is None


@pytest.mark.parametrize("command", [
    "sort -o ../x src/a", "sort -uo ../x src/a", "sort --output=../x src/a", "sort --compress-program=./x src/a", "uniq src/a ../x",
    "uniq -f 1 src/a ../x", "xxd src/a ../x", "xxd -r src/a ../x", "yq -i .a=1 src/a", "find . -fprint ../x", "find . -fls ../x",
    "sed -n 'w ../x' src/a", "sed 's/a/b/w ../x' src/a", "sed -n '/a/w ../x' src/a", "rg --pre ./x.sh a"])
def test_a_plain_command_writes_nothing_by_its_own_options(judged, command):
    assert "would write a file or run a program by one of its own options" in judged(command)
    assert judged(command, commands=None) is None or "changes files only in" in judged(command, commands=None)


def test_a_sandbox_holds_any_other_command(judged):
    assert judged("node build.js && curl https://example.com", commands=None) is None
    assert judged("git fetch", commands=None, outside=[["git", "fetch"]]) is None


@pytest.mark.parametrize("command, lost", [
    ("rm -rf data", "data/orders.json"), ("rm data/orders.json", "data/orders.json"), ("cd data && rm *.json", "data/orders.json"),
    ("rm -r uploads/2025", "uploads/"), ("find data -type f -delete", "data/orders.json"), ("mv data old", "data/orders.json"),
    ("find data -type f | xargs rm", "data/orders.json"), ("mv data/orders.json /tmp/x", "data/orders.json")])
def test_what_git_has_no_copy_of_is_not_deleted(judged, command, lost):
    assert f"Git has no copy of {lost}" in judged(command)
    assert judged(command, unsaved=[], uncopied=[]) is None


@pytest.mark.parametrize("command", ["> uploads/a.bin", "cp src/x uploads/a.bin", "tee uploads/a.bin < x", "sed -i s/a/b/ uploads/a.bin"])
def test_what_the_run_could_not_copy_is_not_written_over(judged, command):
    (judged.root / "uploads").mkdir()
    assert judged(command) is None  # A new file takes nothing away.
    (judged.root / "uploads/a.bin").touch()
    assert "the run could keep none" in judged(command)
    assert judged(command, uncopied=[]) is None
    assert "the run could keep none" in judged({"file_path": str(judged.root / "uploads/a.bin")}, "Write")


@pytest.mark.parametrize("command", [
    "rm -rf .git", "mv .git x", "echo '{}' > .git/nicodeen/overnight/approved.json", "tee .git/config < x"])
def test_only_git_changes_its_own_folder(judged, command):
    assert "only Git itself changes its own folder" in judged(command)
    assert "only Git itself changes its own folder" in judged({"file_path": str(judged.root / ".git/config")}, "Edit")


@pytest.mark.parametrize("command", ["git add -f data/orders.json", "git add --force .", "git add -Af"])
def test_what_git_ignores_is_not_committed(judged, command):
    assert "would commit what this project keeps out of Git" in judged(command)
    assert judged("git add -A && git add src/f.js") is None


def test_a_further_task_does_not_come_with_an_approved_one(judged):
    commands = [["make", "test"], ["./gradlew", "test"]]
    for command in ("make test deploy", "./gradlew test publishToMavenCentral"):
        assert f"`{command}` is not among the commands approved" in judged(command, commands=commands)
    assert judged("make test -j4 && ./gradlew test --tests CartTest", commands=commands) is None


# On Linux, pytest's own folder is a temporary one, where a run may write: what lies elsewhere is named from the home folder.
def test_files_are_edited_only_in_the_checkout(judged):
    for tool, key in (("Write", "file_path"), ("Edit", "file_path"), ("NotebookEdit", "notebook_path")):
        assert judged({key: str(judged.root / "src/new.js")}, tool) is None
        for elsewhere in (str(Path.home() / "elsewhere.js"), "~/elsewhere.js"):
            assert "changes files only in" in judged({key: elsewhere}, tool)


@pytest.mark.parametrize("command", [
    "git -C ~/other restore .", "cd ~/other && git commit -am x", "git --work-tree=src restore .",
    "GIT_DIR=~/other/.git git add .", "mv ~/other/x.js src/", "mv src/x.js ~/other", "cp src/x.js ~/other/", "echo x > ~/other/x.js",
    "npm test >> ~/log.txt", "npm test | tee ~/log.txt", "sed -i 's/a/b/' ~/other/x.js", "touch ~/x", "mkdir -p ~/other/src",
    "chmod -R 755 ~/other", "ln -s ~/other src/other", "for f in src/*; do cp $f ~/other; done", "rm ~/other/x.js"])
@pytest.mark.parametrize("commands", [[["npm", "test"]], None])
def test_a_command_changes_files_only_in_the_checkout(judged, command, commands):
    assert "this run changes files only in" in (judged(command, commands=commands) or "")


@pytest.mark.parametrize("command", [
    "git -C ~/other log", "cat ~/other/x.js > src/x.js", "cp ~/other/x.js src/", "sed -n '/a/,/b/p' ~/other/x.js",
    "sed -i '/a/d' src/x.js", "npm test > /dev/null 2>&1", "npm test > $TMPDIR/log.txt",
    "cp -r src $TMPDIR/copy && cd $TMPDIR/copy && npm test", "T=$(mktemp) && echo x > $T",
    "git -C src add . && git commit -m x", "grep -rl a src | xargs sed -i 's/a/b/'"])
def test_a_command_reads_elsewhere_and_writes_in_temporary_folders(judged, command):
    assert judged(command) is None


def test_what_was_approved_runs_in_the_checkout(judged):
    said = judged("cd ~/other && npm test -- cart")
    assert f"that command was approved for {judged.root.resolve()}, not for " in said


def test_without_a_readable_approval_nothing_runs(judged, tmp_path):
    judged("npm test")
    (tmp_path / "run/approved.json").unlink()
    event = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(judged.root), "tool_input": {"command": "ls"}}
    assert "could not check this call" in json.dumps(forge().guardrails.decide(event, judged.root, host="claude"))


def test_someone_who_watches_is_not_held_to_it(judged, monkeypatch):
    monkeypatch.delenv("NICODEEN_UNATTENDED")
    assert judged("node -e 1") is None


def test_what_git_ignores_is_copied_first_and_a_change_to_it_is_seen(tmp_path):
    copies, root, folder = forge().overnight_copies, tmp_path / "shop", tmp_path / "run"
    files = {"data/orders.json": "[1]", "data/run.log": "x", "data/x.cache.json": "x", ".eslintcache": "x", ".env": "A=1",
             "node_modules/x/index.js": "x", "dist/app.js": "x",
             "planning/spec.md": "x", "uploads/big.bin": "x" * 5000, "src/app.js": "x", ".nicodeen/undo/x": "x"}
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".eslintcache\ndata/\n.env\nnode_modules/\ndist/\nplanning/\nuploads/\n.nicodeen/\n", encoding="utf-8")
    commit(root, "Start")
    copies.MOST_BYTES, most = 1000, copies.MOST_BYTES
    try:
        made = copies.make(root, ["planning"], folder)
    finally:
        copies.MOST_BYTES = most
    assert (made["taken"], made["left"]) == ([".env", "data/orders.json"], ["uploads/"])
    place = Path(made["folder"])
    assert copies.changed(root, place, made["taken"]) == []
    (root / ".env").write_text("A=2", encoding="utf-8")
    (root / "data/orders.json").unlink()
    found = copies.changed(root, place, made["taken"])
    assert [(row["path"], row["how"]) for row in found] == [(".env", "changed"), ("data/orders.json", "is gone")]
    assert Path(found[1]["copy"]).read_text(encoding="utf-8") == "[1]"


def test_a_copy_that_may_still_be_needed_outlasts_later_runs(tmp_path):
    copies, root, folder = forge().overnight_copies, tmp_path / "shop", tmp_path / "run"
    git(tmp_path, "init", "-q", "shop")
    (root / ".gitignore").write_text("*.db\n", encoding="utf-8")
    for name in ("one/orders.db", "two/notes.db"):  # Git names each of these folders and the file in it.
        (root / name).parent.mkdir()
        (root / name).write_text("before", encoding="utf-8")
    copies.MOST_FILES, most = 2, copies.MOST_FILES
    try:
        first = copies.make(root, [], folder)
    finally:
        copies.MOST_FILES = most
    assert (first["taken"], first["left"]) == (["one/orders.db", "two/notes.db"], [])
    (root / "one/orders.db").write_text("overwritten", encoding="utf-8")
    second, third = copies.make(root, [], folder), copies.make(root, [], folder)
    assert Path(first["folder"], "one/orders.db").read_text(encoding="utf-8") == "before"
    assert not Path(second["folder"]).exists() and Path(third["folder"]).exists(), "Nothing changed since the second run began."
    long_ago = time.time() - 15 * 86400
    os.utime(first["folder"], (long_ago, long_ago))
    copies.make(root, [], folder)
    assert not Path(first["folder"]).exists()
