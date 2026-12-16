#!/usr/bin/env python3
"""Replay an upgrade to the packaged checkout in disposable macOS Codex and Claude Code profiles.

Requires both native CLIs and an earlier stable Git tag in this checkout. Git serves
a local candidate, curl serves its release metadata, and a launchctl stand-in records
the job. Execute the plist's command directly to exercise the installed runner.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from native_plugin_smoke import inventory, mismatches, run
from plugin_layout import ROOT, marketplace, plugin, plugin_id, skills

REPOSITORY = "zagrosi-code/nicodeen"
LABEL = "com.zagrosi.nicodeen.stable-update"
# Fail closed if an absolute executable or a PATH change bypasses the stand-ins.
SANDBOX = """(version 1)
(allow default)
(deny network*)
(deny process-exec (literal "/bin/launchctl") (literal "/usr/bin/osascript"))
(deny file-write* (subpath (param "REAL_HOME")))
(deny file-read* (subpath (string-append (param "REAL_HOME") "/.codex"))
                 (subpath (string-append (param "REAL_HOME") "/.claude")))
"""
LAUNCHCTL = f"""#!/bin/sh
set -eu
domain="gui/$(id -u)"
label="{LABEL}"
job="$HOME/Library/LaunchAgents/$label.plist"
loaded="$HOME/loaded"
case "$1:$2" in
    print:"$domain/$label")
        test -e "$loaded" || {{ echo "Could not find service $label" >&2; exit 113; }}
        echo "path = $job" ;;
    bootstrap:"$domain")
        test "$3" = "$job" && test -f "$job" && test ! -e "$loaded" || exit 1
        touch "$loaded" ;;
    bootout:"$domain/$label") rm "$loaded" ;;
    *) exit 64 ;;
esac
"""
CURL = f"""#!/bin/sh
set -eu
for url do :; done
test "$url" = "https://api.github.com/repos/{REPOSITORY}/releases/latest"
echo check >> "$HOME/lookups"
cat "$HOME/latest.json"
"""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def trial_environment(home):
    tools = home / ".local/bin"
    for directory in (tools, home / ".codex", home / ".claude", home / "tmp"):
        directory.mkdir(parents=True)
    for name in ("codex", "claude", "git"):
        binary = shutil.which(name)
        require(binary, f"Install {name} before running this trial")
        (tools / name).symlink_to(Path(binary).resolve())
    for name, script in (("launchctl", LAUNCHCTL), ("curl", CURL)):
        (tools / name).write_text(script)
        (tools / name).chmod(0o700)
    return {
        "HOME": str(home),
        "CODEX_HOME": str(home / ".codex"),
        "CLAUDE_CONFIG_DIR": str(home / ".claude"),
        "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "file",
        "PATH": f"{tools}:/usr/bin:/bin",
        "LANG": "en_US.UTF-8",
        "TMPDIR": str(home / "tmp"),
        # Model a login after 09:00 regardless of the wall clock.
        "TZ": f"UTC{time.gmtime().tm_hour - 12:+d}",
    }


def earlier_tag(command, version, requested):
    candidate = tuple(map(int, version.split(".")))
    tags = command("git", "-C", ROOT, "tag", "--sort=-version:refname").splitlines()
    for tag in tags:
        if requested and requested != tag:
            continue
        if re.fullmatch(r"v\d+\.\d+\.\d+", tag) and tuple(map(int, tag[1:].split("."))) < candidate:
            return tag
    raise ValueError(f"Fetch a stable tag earlier than v{version} for --base-tag")


def stage_releases(home, command, base_tag):
    version = json.loads((ROOT / ".codex-plugin/plugin.json").read_text())["version"]
    tag = f"v{version}"
    base_tag = earlier_tag(command, version, base_tag)
    mirror = home / "upstream"
    baseline = home / "baseline"
    command("git", "init", "-q", "-b", "main", mirror)
    config = ("git", "config", "--file", home / ".gitconfig")
    command(*config, "user.name", "Trial")
    command(*config, "user.email", "trial@example.invalid")
    command("git", "fetch", "-q", "--no-tags", ROOT, f"refs/tags/{base_tag}:refs/tags/{base_tag}", cwd=mirror)
    command("git", "worktree", "add", "-q", "--detach", baseline, base_tag, cwd=mirror)
    # Parent the candidate on the baseline, but populate the mirror from the package inventory alone.
    command("git", "reset", "-q", "--mixed", base_tag, cwd=mirror)
    for name in json.loads((ROOT / ".codex-plugin/package-files.json").read_text()):
        require((mirror / name).resolve().is_relative_to(mirror), f"Unsafe package path {name}")
        (mirror / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, mirror / name)
    command("git", "add", "-f", "-A", cwd=mirror)
    command("git", "commit", "-qm", "Packaged candidate", cwd=mirror)
    command("git", "tag", tag, cwd=mirror)
    for source in (
        f"https://github.com/{REPOSITORY}.git",
        f"https://github.com/{REPOSITORY}",
        f"git@github.com:{REPOSITORY}.git",
    ):
        command(*config, "--add", f"url.{mirror.as_uri()}.insteadOf", source)
    (home / "latest.json").write_text(
        json.dumps(
            {
                "tag_name": tag,
                "draft": False,
                "prerelease": False,
                "published_at": "2020-01-01T12:00:00Z",
            }
        )
    )
    return baseline, mirror


def install_baseline(home, command, baseline):
    sha = command("git", "rev-parse", "HEAD", cwd=baseline)
    tag = command("git", "describe", "--tags", "--exact-match", cwd=baseline)
    command("codex", "plugin", "marketplace", "add", REPOSITORY, "--ref", sha)
    command("codex", "plugin", "add", plugin_id())
    command("claude", "plugin", "marketplace", "add", f"{REPOSITORY}#{tag}", "--scope", "user")
    command("claude", "plugin", "install", plugin_id(), "--scope", "user")
    project = home / "project with spaces"
    command("git", "init", "-q", "-b", "main", project)
    command("claude", "plugin", "install", plugin_id(), "--scope", "project", cwd=project)
    command("git", "add", "-f", ".claude/settings.json", cwd=project)
    command("git", "commit", "-qm", "Shared project settings", cwd=project)
    projects = [project, project / ".claude/worktrees/feature", home / "sibling"]
    for checkout in projects[1:]:
        command("git", "worktree", "add", "--detach", checkout, cwd=project)
        command("claude", "plugin", "install", plugin_id(), "--scope", "project", cwd=checkout)
    return projects


def verify_hosts(home, command, source, projects):
    version = json.loads((source / ".codex-plugin/plugin.json").read_text())["version"]
    members = json.loads((source / ".codex-plugin/package-files.json").read_text())
    sha = command("git", "rev-parse", "HEAD", cwd=source)
    listing = json.loads(command("codex", "plugin", "list", "--marketplace", marketplace(), "--json"))
    enabled = [row for row in listing["installed"] if row["pluginId"] == plugin_id() and row["enabled"]]
    require(
        len(enabled) == 1 and enabled[0]["version"] == version,
        f"Codex did not enable {plugin_id()} {version}",
    )
    snapshot = Path(enabled[0]["source"]["path"]).resolve()
    require(snapshot.is_relative_to(home), f"Unexpected Codex marketplace {snapshot}")
    require(command("git", "rev-parse", "HEAD", cwd=snapshot) == sha, "Stale Codex marketplace")
    cache = home / ".codex/plugins/cache" / marketplace() / plugin() / version
    registry = home / ".claude/plugins/installed_plugins.json"
    rows = json.loads(registry.read_text())["plugins"][plugin_id()]
    expected = {("user", None), *(("project", str(p)) for p in projects)}
    actual = {(row["scope"], row.get("projectPath")) for row in rows}
    require(len(rows) == len(expected) and actual == expected, f"Unexpected Claude registrations {actual}")
    packages = {cache}
    for row in rows:
        require((row["version"], row["gitCommitSha"]) == (version, sha), f"Stale registration {row}")
        packages.add(Path(row["installPath"]))
    for package in packages:
        require(package.resolve().is_relative_to(home), f"Unexpected cache location {package}")
        changed = mismatches(source, package, members)
        require(not changed, f"Package differs from {sha} in {package}: {changed}")
    for project in projects:
        details = command("claude", "plugin", "details", plugin(), cwd=project)
        require(details.splitlines()[0] == f"{plugin()} {version}", f"Unexpected Claude version in {project}")
        require(
            inventory(details, "Skills") == sorted(skills(source).values()), f"Missing skills in {project}"
        )
    print(
        f"Verified {version} in Codex and all {len(rows)} Claude registrations ({len(members)} files)",
        flush=True,
    )
    return cache


def scheduled_checks(home, command, env, job, runner):
    argv = job["ProgramArguments"]
    require(job["RunAtLoad"] and job["StartCalendarInterval"] == {"Hour": 9, "Minute": 0}, "Wrong schedule")
    require(str(runner) in argv and "--scheduled" in argv, f"Unexpected scheduled command {argv}")
    scheduled = {**env, **job["EnvironmentVariables"]}
    for key in ("HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME"):
        require(scheduled[key] == env[key], f"Scheduled {key} would leave the temporary home")
    state = runner.with_name("last-release.json")
    lookups = home / "lookups"
    records = [state, home / ".claude/plugins/installed_plugins.json", lookups]
    before = {p: p.read_bytes() for p in records}
    require(before[lookups] == b"check\n", "Install must check the release once")
    skipped = json.loads(command(*argv, environment=scheduled))
    require(skipped["outcome"] == "already_checked", f"Unexpected duplicate trigger: {skipped}")
    require(
        all(p.read_bytes() == data for p, data in before.items()), "Duplicate scheduled check changed state"
    )

    state.write_text(json.dumps({**json.loads(before[state]), "last_success_date": "2000-01-01"}))
    caught_up = json.loads(command(*argv, environment=scheduled))
    require(
        caught_up["outcome"] == "checked" and lookups.read_bytes() == b"check\ncheck\n",
        "Missed login catch-up",
    )
    require(state.read_bytes() == before[state], "Scheduled run did not restore today's stamp")


def replay(home, base_tag):
    env = trial_environment(home)

    def command(*args, cwd=home, environment=env):
        wrapper = ["/usr/bin/sandbox-exec", "-D", f"REAL_HOME={Path.home()}", "-p", SANDBOX]
        return run([*wrapper, *args], cwd, environment, timeout=180).strip()

    def updater(source, operation):
        output = command(sys.executable, "-B", source / "scripts/zagrosi_skills.py", "auto-update", operation)
        result = json.loads(output)
        require(result["success"], f"{operation} failed: {result}")
        return result

    baseline, candidate = stage_releases(home, command, base_tag)
    projects = install_baseline(home, command, baseline)
    settings = [p / ".claude/settings.json" for p in projects]
    originals = {p: p.read_bytes() for p in settings}
    verify_hosts(home, command, baseline, projects)

    with tempfile.TemporaryDirectory(dir=home) as installer:
        source = Path(installer) / "plugin"
        shutil.copytree(candidate, source, ignore=shutil.ignore_patterns(".git"))
        updater(source, "install")
    cache = verify_hosts(home, command, candidate, projects)
    status = updater(cache, "status")
    require(status["installed"] and status["loaded"], f"Missing LaunchAgent: {status}")
    require(
        status["state"]["commit"] == command("git", "rev-parse", "HEAD", cwd=candidate), "Wrong saved commit"
    )
    plist = home / f"Library/LaunchAgents/{LABEL}.plist"
    job = plistlib.loads(plist.read_bytes())
    runner = home / ".local/share/nicodeen-stable-update/updater.pyz"
    scheduled_checks(home, command, env, job, runner)
    updater(cache, "check")
    require((home / "lookups").read_bytes() == b"check\n" * 3, "Manual check did not refresh exactly once")
    updater(cache, "install")
    require(plistlib.loads(plist.read_bytes()) == job, "Reinstall changed the LaunchAgent")
    updater(cache, "uninstall")
    status = updater(cache, "status")
    require(not status["installed"] and not status["loaded"], f"Uninstall left the service active: {status}")
    for path in (plist, runner, home / "loaded"):
        require(not path.exists(), f"Uninstall left {path}")
    verify_hosts(home, command, candidate, projects)
    require(all(p.read_bytes() == data for p, data in originals.items()), "Project settings changed")
    print("Verified standalone login catch-up, same-day skip, manual check, reinstall and uninstall")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-tag", help="Local stable tag to upgrade from (default: latest earlier release)"
    )
    options = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("This trial requires macOS and sandbox-exec")
    with tempfile.TemporaryDirectory(prefix="nicodeen-smoke-", dir="/tmp") as temporary:
        replay(Path(temporary).resolve(), options.base_tag)
