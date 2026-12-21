# Automatic updates on macOS

Paste this into Codex or Claude Code. One Mac account needs one setup, even with both clients. You need
Python 3.11+, Git, curl and at least one host CLI.

```text
On this Mac, use the latest stable GitHub release of https://github.com/zagrosi-code/nicodeen (0.9.1 or later). Follow docs/automatic-updates.md from that release to install or update nicodeen@zagrosi in Codex and Claude Code wherever available. Enable the bundled daily updater. Leave disabled installs and project settings alone. Verify each host and the loaded LaunchAgent, and tell me what was skipped.
```

To run, check, pause or repair updates yourself, use the
[update guide](https://zagrosi-code-nicodeen.docs7.io/update).

## Set up from a release

1. Find the [latest release](https://github.com/zagrosi-code/nicodeen/releases/latest), a stable `vX.Y.Z` tag;
   stop if it predates 0.9.1. Clone it into a fresh temporary folder with `git clone --depth 1 --branch <tag>
   https://github.com/zagrosi-code/nicodeen.git <directory>`. Check that `git rev-parse HEAD` is the tag's commit
   and that both plugin manifests name nicodeen at that version.
2. Outside any project, run `codex plugin list`, `codex plugin marketplace list`, `claude plugin list` and
   `claude plugin marketplace list` for each CLI. Keep existing scopes and disabled installs. If the zagrosi
   source is a local checkout or another repository, stop and ask. For the old plugin name, follow the
   [migration guide](upgrading.md) first.
3. Install only what is **missing**, still outside any project. If the official marketplace is already
   registered, skip its command, but only once its checkout matches the release commit; if you can't confirm
   that, stop.

   ```sh
   codex plugin marketplace add zagrosi-code/nicodeen --ref "<commit>"
   codex plugin add nicodeen@zagrosi

   claude plugin marketplace add "zagrosi-code/nicodeen#<tag>" --scope user
   claude plugin install nicodeen@zagrosi --scope user
   ```

4. From the release folder, run these with a persistent Python installation, not as an administrator:

   ```sh
   python3 scripts/zagrosi_skills.py auto-update install
   python3 scripts/zagrosi_skills.py auto-update status
   ```

   Check that `installed` and `loaded` are true, that `state.version` and `state.commit` match the release, and
   what the install messages say about each host. Confirm the versions in each plugin list, then start fresh
   sessions. You can delete the temporary folder.

## What runs

- The job checks at **09:00 local time**, even with both apps closed, and catches up on wake or at login. After a
  success it waits until the next day. After a failure it retries once a minute later, then asks macOS for a
  notification.
- It resolves the latest stable release's tag and checks the packaged files against that commit. It never
  downgrades: a copy newer than the release stays, listed in `state.ahead`, and so do Claude Code's other copies,
  which share its marketplace.
- Otherwise it pins Codex's zagrosi marketplace to the commit and Claude Code's to the tag, which turns off
  Claude's own auto-update for that marketplace, and updates enabled installs. It repairs a stale Claude project
  record only when a verified linked worktree has the version, and leaves project settings and team boards alone.

## Manage the job

| Command after `python3 scripts/zagrosi_skills.py` | Effect |
| --- | --- |
| `auto-update status --pretty` | Shows the job, the last successful check and copies ahead of it, without contacting GitHub |
| `auto-update check` | Updates now, without a schedule |
| `auto-update install` | Checks now, then installs or refreshes the standalone updater, which plugin updates leave alone |
| `auto-update uninstall` | Removes the job and its runner. Plugins, release pins, history and logs stay |

The runner and its state live in `~/.local/share/nicodeen-stable-update/`, the job in
`~/Library/LaunchAgents/com.zagrosi.nicodeen.stable-update.plist` and the log in
`~/Library/Logs/nicodeen/stable-update.log`. A failed setup can leave a host updated or pinned: fix the reported
problem and run `install` again. To follow a branch after uninstalling, change the marketplace refs and restore
Claude's marketplace auto-update setting.
