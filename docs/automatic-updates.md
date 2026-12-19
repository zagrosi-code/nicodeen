# Automatic updates on macOS

Paste this into Codex or Claude Code. One Mac account needs one setup, even if
you use both clients. You need Python 3.11+, Git, curl and at least one host CLI.

```text
On this Mac, use the latest stable GitHub release of https://github.com/zagrosi-code/nicodeen (0.9.1 or later). Follow docs/automatic-updates.md from that release to install or update nicodeen@zagrosi in Codex and Claude Code wherever available. Enable the bundled daily updater. Leave disabled installs and project settings alone. Verify each host and the loaded LaunchAgent, and tell me what was skipped.
```

## Set up from a release

1. Check the [latest published release](https://github.com/zagrosi-code/nicodeen/releases/latest).
   Use a stable `vX.Y.Z` tag. If the release predates 0.9.1, stop. Clone
   `https://github.com/zagrosi-code/nicodeen.git` at that tag into a fresh
   temporary directory with `git clone --depth 1 --branch <tag> <url> <directory>`.
   Confirm `git rev-parse HEAD` matches the official tag's commit and that both
   plugin manifests name nicodeen at that version. This works even when your
   installed copy predates the updater.
2. From outside any project, inspect the installed plugins and marketplaces in
   each available CLI with `codex plugin list`, `codex plugin marketplace list`,
   `claude plugin list` and `claude plugin marketplace list`. Keep existing scopes
   and disabled installs. If the zagrosi source points at a local checkout or a
   different repository, stop and ask before replacing it. For the old plugin
   name, follow the [migration guide](upgrading.md) first.
3. For **missing** installations only, use the matching commands below. Use
   the Git commit and tag from step 1 in place of the placeholders. If the
   official marketplace is already registered, skip the marketplace command
   only after verifying its checkout matches the release commit. If you cannot
   confirm that revision, stop before installing. Run Claude commands outside
   a project to avoid changing shared settings.

   ```sh
   codex plugin marketplace add zagrosi-code/nicodeen --ref "<commit>"
   codex plugin add nicodeen@zagrosi

   claude plugin marketplace add "zagrosi-code/nicodeen#<tag>" --scope user
   claude plugin install nicodeen@zagrosi --scope user
   ```

4. From the verified release directory run the following with a persistent
   Python installation. No administrator access is needed.

   ```sh
   python3 scripts/zagrosi_skills.py auto-update install
   python3 scripts/zagrosi_skills.py auto-update status
   ```

   Check that `installed` and `loaded` are true and that `state.version` and
   `state.commit` match the release. Check the install result's messages for
   each requested host. A single verified host can succeed while another is
   skipped. Confirm the enabled versions with each host's plugin list. Start
   fresh sessions to pick up new skills. You can remove the temporary checkout.

An installation that follows the `main` branch can be newer than the latest
release. The updater reports that copy as ahead, lists it in `state.ahead` and
leaves it as it is until a release catches up with it.

## What runs

Installation checks for updates immediately. The per-user LaunchAgent checks
at **09:00 local time** even when both apps are closed. It catches up on wake
or at the next login after 09:00. A successful check suppresses further scheduled
checks that day. After a scheduled failure it retries once after a minute, then
requests a macOS notification if that fails too.

The updater contacts GitHub for the latest published stable release, resolves
its tag and checks the packaged files against that commit. It never downgrades: a
copy ahead of that release, or left from a release withdrawn since, stays as it is.
Claude Code's copies share one marketplace, so while one of them is ahead, the
others stay as they are too.

Where no copy is ahead, it pins Codex's zagrosi marketplace to the commit and
Claude Code's to the tag, turning off Claude's separate auto-update for that
marketplace. It updates enabled registrations and only repairs stale Claude
project records when a verified linked worktree provides the matching version. It
leaves your project settings and team boards alone.

## Manage the job

Run the helper from a trusted installed plugin root or a verified release.

| Command after `python3 scripts/zagrosi_skills.py` | Effect |
| --- | --- |
| `auto-update status --pretty` | Show the job, the last successful check and the copies it found ahead, without contacting GitHub. |
| `auto-update check` | Update now, even if checked today, without creating a schedule. |
| `auto-update install` | Check now and install or refresh the standalone updater. Repeat after moving Python, a CLI or a profile. |
| `auto-update uninstall` | Unload the job and remove its plist and runner. Keep plugins, release pins, history and logs. |

Plugin updates leave the standalone runner in place. Run `auto-update install`
from a newer verified release to pick up changes to the runner itself. If the
daily job or `auto-update install` stops with `Refusing a downgrade`, its updater is
an older one that stops at a copy ahead of the latest release. Update that copy,
then run `auto-update install` from it.

The runner and last successful check live under
`~/.local/share/nicodeen-stable-update/`. The job is
`~/Library/LaunchAgents/com.zagrosi.nicodeen.stable-update.plist`.
Check `~/Library/Logs/nicodeen/stable-update.log` for scheduled errors.
A failed setup can leave a host updated or pinned even if the job did not load.
Correct the reported issue and repeat `install`. To resume following a branch
after uninstalling, change the marketplace refs in the hosts and restore your
preferred Claude marketplace auto-update setting.
