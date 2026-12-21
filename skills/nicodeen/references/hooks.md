# Project hooks

Opt-in hooks for Claude Code and Codex; install them only when the user asks. Each one runs
nicodeen's helper, which answers from the run's records or plain rules, never from a model. People
set them up with the [hooks](https://zagrosi-code-nicodeen.docs7.io/hooks) and
[guardrails](https://zagrosi-code-nicodeen.docs7.io/guardrails) guides.

| Hook | Claude Code | Codex | Answer |
|---|---|---|---|
| `permission` | `PermissionRequest`, matcher `Bash` | `PermissionRequest`, matcher `^Bash$` | Allow, or no decision |
| `compact` | `SessionStart`, matcher `compact` | `SessionStart`, matcher `^compact$` | The resume brief |
| `scope` | `UserPromptSubmit` | `UserPromptSubmit` | One scope line |
| `stop` | `Stop` | `Stop` | Block once, or nothing |
| `guard` | `PreToolUse`, matcher `^(Bash\|PowerShell\|Read\|Grep\|Write\|Edit\|MultiEdit\|NotebookEdit)$` | `PreToolUse`, matcher `^(Bash\|apply_patch)$` | Deny, or nothing; see [Guardrails](#guardrails) |
| `brief` | `PostToolUse`, matcher `^(Read\|Bash)$` | `PostToolUse`, matcher `^(Bash\|apply_patch)$` | The rules for the files read; see [Rule briefs](#rule-briefs) |
| `brief-reset` | `SessionStart`, matcher `compact` | `SessionStart`, matcher `compact` | Nothing; files get briefs again |

- **`permission`** allows a command whose words are exactly `python3`, this hook's helper or another
  version's in the same plugin cache, and `status`, `next-section`, `team status` or `resume`, then
  any arguments. Windows also takes `python` and `py -3`. Shell syntax, an unquoted backslash or a
  quoted first word means no decision. It never denies, and the host's deny rules still apply.
- **`compact`** adds the section, its stage and next action, `status` warnings, owned files, open
  rulings and the `status` command, in at most 4,000 characters. `resume --planning-dir
  "{planning_dir}"` prints the same brief, or names the `status` command for a run without one and
  the folder to pass for a file in a run.
- **`scope`** adds `nicodeen scope: <section> owns <files> (run <planning_dir>).` to each prompt while
  a section is active, and says when a blocked or disputed one waits for the user's ruling.
- **`stop`** blocks when a started section isn't recorded, a receipt is stale, or every section is
  recorded but the integration receipt or the rulings for a deferred review are missing. The reason
  ends with the command to run. It passes while the host reports `stop_hook_active` and in
  state-first, Direct and detached runs. Blocked and disputed sections only get a `systemMessage`.

Without a run, the first three hooks print nothing. On an error, they and the briefs exit 1, which
hosts report and move past. `stop`
blocks, also when a prepared team plan no longer validates. `guard` denies, or exits 2 when it can't
start, which blocks the call.

## Install

```bash
python3 "{plugin_root}/scripts/zagrosi_skills.py" hooks install --host claude --planning-dir "{planning_dir}" --target-dir "{target_dir}" --dry-run
python3 "{plugin_root}/scripts/zagrosi_skills.py" hooks install --host claude --planning-dir "{planning_dir}" --target-dir "{target_dir}"
python3 "{plugin_root}/scripts/zagrosi_skills.py" hooks self-test --host claude --target-dir "{target_dir}"
```

Show the user the `--dry-run` `content`, the exact file text, before writing it. `--pretty` before
`hooks` prints text instead of JSON.

| Option | Effect |
|---|---|
| `--host claude` | Merges into `.claude/settings.json` |
| `--host codex` | Writes `.codex/hooks.json` |
| `--planning-dir` | Installs `permission`, `compact` and `scope` for that run |
| `--stop-gate` | Adds `stop` |
| `--guardrails` | Adds `guard`, alone or with the others |
| `--rule-briefs` | Adds `brief` and `brief-reset`; `--brief-session-limit N` sets their limit |

- Install replaces only nicodeen's entries, Forge-era ones included, and leaves other settings and
  hooks alone. `changes` says whether the file changes, `written` whether it did, and
  `replaced_entries` how many entries changed or went. Follow `next_steps`.
- `hooks uninstall --host <host> --target-dir "{target_dir}"` removes nicodeen's entries, counted in
  `removed_entries`. Add `--guardrails` or `--rule-briefs` to remove only those.
- `hooks self-test` sends each installed entry sample events and compares its answers with
  nicodeen's own. It fails when an entry differs from a fresh install or part of a set is missing.

| Refusal | Cause |
|---|---|
| `nothing-to-install` | None of `--planning-dir`, `--guardrails` and `--rule-briefs` was given |
| `stop-gate-needs-planning-dir` | `--stop-gate` without `--planning-dir` |
| `brief-limit-needs-rule-briefs` | `--brief-session-limit` without `--rule-briefs` |
| `no-forge-run` | The planning directory holds no run |
| `no-resume-brief` | The run has no brief: a plan without saved progress, or a detached root |
| `unquotable-path` | Codex on Windows can't pass a project or helper path holding `"`, `%` or `!` |
| `other-copy-runs` | The entries run another copy of nicodeen; run the self-test command it gives |

Install also refuses user configuration (`~/.claude`, `$CLAUDE_CONFIG_DIR`, `~/.codex`,
`$CODEX_HOME`), a symbolic link or junction on the settings path, and a file that isn't a JSON object
of hook lists.

## Trust and updates

- Claude Code runs [project hooks](https://code.claude.com/docs/en/hooks) once the folder's workspace
  trust is accepted. Codex trusts [each hook](https://developers.openai.com/codex/hooks) by hash and
  skips a new or changed one until you review it. Check both in `/hooks`.
- Installed hooks follow updates. An entry installed from a plugin cache names its folder with `*`
  for the version, as in `~/.codex/plugins/cache/zagrosi/nicodeen/*/scripts/…`, and runs the newest
  complete one, or one Claude Code marked as replaced (`.orphaned_at`) when no other is left. Its text
  stays the same, so Codex keeps its trust. An entry installed from a checkout runs that copy.
- Run `hooks install` again for a new run, a moved checkout, or an entry from an older release, which
  stops once an update removes its version. In a Git project, `team status` finds such entries and
  gives the command as `hooks_notice`. Codex then asks for a new review.
- Without a copy to run, or with a `python3` that is too old, the guard blocks every call it checks
  and the other hooks exit 1. Run `hooks uninstall` before you remove
  nicodeen, or delete its entries afterwards.
- Entries name this machine's paths, so keep them out of shared commits.

## Guardrails

The `guard` hook denies a call with a reason or says nothing: it never allows or asks, so the host's
permissions still decide the rest. It catches honest mistakes. It is not a sandbox, so read its
[limits](#limits).

| Rule | Denies | To allow |
|---|---|---|
| `delete-outside-project` | A recursive or forced delete (`rm -r` or `-f`, `Remove-Item -Recurse` or `-Force`, `del /s`, `rd /s`, `rimraf`, `find -delete`, `xargs rm`, `rsync --delete`) of a root, the home folder, the project root, their parents, or a path outside the project or unknown | Add the path or a glob. Roots, home, the project and their parents can't be allowed |
| `push-remote` | `git push` to a URL that `allow` doesn't list | Add `host/path`, or a local repository's full path in its own case, `.git` included. A glob matches one segment, as in `github.com/acme/*` |
| `force-push-default` | Forcing or deleting the remote's default branch (`origin/HEAD`, else `main` and `master`) | Add `<url>:<branch>`, as in `github.com/acme/app:main`, or a bare branch for every remote. Either part may be a glob. A remote with several push URLs needs an entry matching each |
| `secret-read` | Reading `.env*` files other than `.env.example`, `.env.sample` and `.env.template`, private keys, or credential files in the home folder, in any case and through links, with `Read`, `Grep`, shell readers, network clients or Git paths | Add the path or a glob |
| `binary-commit` | A `git commit` that adds a new screenshot or other media file, or a binary of at least `max_bytes` (5 MiB) | Add a path glob, or raise `max_bytes` |
| `guard-tamper` | Writes to the guard's config, hook settings or nicodeen's copies in the plugin caches; `hooks uninstall`; `hooks install --guardrails`; and `git stash`, `reset`, `checkout`, `switch`, `restore` or `clean` when it would discard uncommitted changes to the config or those settings or write another revision's | Make the change yourself, or set `enabled` to false |

```text
nicodeen guardrails denied this Bash call:
- delete-outside-project: it deletes "/home/me", the home folder. To allow: the user runs it, or sets rules.delete-outside-project.enabled to false in /work/app/.nicodeen/guardrails.json.
Logged to /work/app/.nicodeen/guardrails/denials.jsonl.
```

Each rule gets one line. It names up to two more findings after `Also:`, then `and N more`, and the
hint names every entry they need.

Write commands plainly, since what the guard can't resolve counts as the worst case:

- **Deletes** strictly inside a temp folder (`$TMPDIR`, `$TEMP`, `$TMP`, `/tmp`) pass, unless that
  folder is a root or holds the home folder.
- **Pushes** are read as Git reads them: refspecs, `remote.<name>.push`, `push.default` and
  upstreams, with the branches and upstreams earlier commands in the call may set. A branch the guard
  can't name counts as the default one. So write `git switch X` or `git checkout X --`, not
  `git checkout X`, and name the remote and refspec, or set `branch.<name>.pushRemote` or
  `remote.pushDefault`. Dry runs pass, and so does `git switch feature && git push --force origin`.
- **Commits** are judged by what they take: the index, what `git add` stages earlier in the call, and
  the work tree with `-a` or paths. A file is binary when its first 8,000 bytes hold a NUL byte. A
  commit is denied after a command in the same call that may stage content the guard doesn't read,
  such as `git apply --index`, `update-index`, `read-tree`, `stash pop`, `merge`, `pull` or
  `cherry-pick`, or that changes how Git matches paths: run that command in an earlier call. Outside
  a Git work tree, `binary-commit` makes no decision.
- **Network clients** count as readers of the files they send: `file:` URLs, `@` files, uploads,
  cookie files and configs of curl, wget, `Invoke-WebRequest` and `Invoke-RestMethod`. A URL, file or
  config only the shell knows is denied, as in `curl "$URL"`, and so is a call that moves the configs
  with `CURL_HOME`, `HOME` or `WGETRC`. These pass: a literal scheme, as in
  `curl "https://$HOST/x"`; a value set earlier in the call; `--data-raw` and `--form-string`; and
  `curl -H "Authorization: Bearer $TOKEN"`.
- **Bulk changes** count by what they reach: `find . -name '*.pyc' -delete` passes and
  `find . -name '*.json' -delete` is denied, since it can match the settings.
- **Plugin caches:** reading a copy, copying it elsewhere and running its helper pass.
- **Windows** paths compare without case across drive letters, shares, separators and MSYS `/c/…`.
  `PowerShell` calls read as PowerShell, Claude Code's `Bash` calls as Git Bash, and Codex's as both.

Unreadable input, an error, or no answer within 20 seconds denies the call. When no copy of nicodeen
is left or the helper can't start, the hook exits 2 with the cause and the way out. While the runtime
files fail their integrity check, the guard denies every call until nicodeen is reinstalled or, in a
nicodeen checkout, `python3 tools/update_runtime_manifest.py` runs.

### Config

The guard reads `.nicodeen/guardrails.json` in the project on every call:

```json
{"version": 1, "rules": {
  "push-remote": {"allow": ["github.com/acme/app"]},
  "force-push-default": {"allow": ["github.com/acme/app:release-*"]},
  "delete-outside-project": {"allow": ["~/scratch", "../shared-build"]},
  "binary-commit": {"allow": ["docs/images/*.png"], "max_bytes": 10485760},
  "secret-read": {"enabled": false}
}}
```

Each rule takes `enabled`, true by default, and `allow`, a list of paths or globs; relative paths
start at the project root. Any other key, a wrong type or invalid JSON makes the guard ignore the
whole file: every rule stays on with nothing allowed, and each reason starts with `config ignored: <why>`.
Only users can edit it.

### Install the guard

Once the guard is on, only users can install or remove it, so give them the
[guide's commands](https://zagrosi-code-nicodeen.docs7.io/guardrails).

- Install creates the config while it is absent, names it in `guardrails_config`, and allows pushes to
  `origin`'s push URLs. `push_allow` lists what the config allows, `push_allow_unlisted` the `origin`
  URLs it lacks, and `push_allow_skipped` why install read none, which leaves an empty list that
  denies every push. An existing config never changes. `guardrails-config-failed` means the guard is
  on without a config and denies every push until an install with `--guardrails` creates one.
- Commit it, or ignore it in Git: while it is untracked, a `git clean` or `git stash -u` that reaches
  it is denied.
- A later install without `--guardrails` keeps the guard. Uninstall keeps the config and logs.
- `hooks self-test` runs 7 checks, one probe per rule and one harmless call, and lists the rules that denied in `rules`.
  An enabled rule that allows nothing but, in nicodeen's own answers, denied none of its probes fails
  the test, which lists that rule in `silent`. It proves the entry answers, not that the host loaded
  it. On a failure, follow `next_action`.

### Logs

Each denial appends a JSON line to `guardrails/denials.jsonl` in the run's state folder, else in
`.nicodeen/`: the time, host, session, tool, folder, rules and redacted input, cut to 2,000
characters. When the guard can't log, the reason ends `Not logged: <why>.` The folder ignores itself
in Git and refuses links and a `.gitignore` holding anything but `*`; delete that file to have it
written again.

### Limits

The guard is best effort. It never gives full protection:

- **Calls it never sees.** Codex Code Mode `exec` can run commands without PreToolUse
  ([openai/codex#23411](https://github.com/openai/codex/issues/23411)), and input sent to a running
  command with `write_stdin` goes unchecked. Codex sends `apply_patch` to PreToolUse only from 0.123
  ([openai/codex#16732](https://github.com/openai/codex/issues/16732)). Both hosts let a call through
  when they can't start `python3` at all or the hook runs past its 30 seconds.
- **Code it can't read.** It doesn't follow what scripts, interpreters (`python -c`, `node -e`), MCP tools,
  `su -c`, `docker run` or output piped into a shell, as in `curl … | sh`, do. There it judges only
  text naming the config, a settings file, `hooks uninstall` or `hooks install --guardrails`, so a
  `gh pr create --body` naming one is denied; use
  `--body-file`. A `git commit` message counts as text. Readers such as `grep` get the same check when
  the call sets a variable other than a locale or terminal one.
- **Secrets under other names.** `source .env && env` prints secrets, and copies made by
  unread programs carry them on. A recursive read, such as `grep -r key .`, passes unless the folder
  is itself secret, such as `~/.ssh`. Of programs that send files, it reads only curl, wget, the web
  cmdlets, `scp` and `rsync`, so `gh gist create .env` passes.
- **Values only the shell knows.** A path built as the command runs is unknown, and so is a folder
  after a skipped branch, a failed `cd`, a link or a `source`d file. Deletes, commits and relative
  reads that depend on one are denied. `secret-read` and `guard-tamper` deny it only when the command
  names a secret file, the config or a settings file, or runs `hooks` followed by a word only the shell knows.
  A virtual environment's activate script, as in `source .venv/bin/activate`, is safe.
- **Syntax it refuses.** A `trap`, an `alias`, `declare -n`, `enable`, `mapfile -C`, a `coproc` of a
  compound command, a Git alias starting with `!`, and quotes or `printf` text that shells read
  differently make it deny the call. Write the command out instead.
- **Git's own changes.** `git merge`, `pull`, `rebase`, `cherry-pick` and `stash apply` or `pop` can
  bring in the config or hook settings, and `git apply`, `checkout-index`, `read-tree -u` and
  `sparse-checkout` can change them. `binary-commit` misses files an earlier command in the call
  writes, commits these commands make on their own, and what a commit hook stages.
- **Git configuration the agent changes** with `git config` or `git remote` counts from the next call.
  Install trusts `origin` as it stands, so check the `push_allow` it reports. Git can also run
  programs the repository's configuration names, such as clean filters, so don't rely on the guard
  where an untrusted agent could change `.git/config`.
- **The guard itself.** It runs the newest version in its plugin cache folder. The host's plugin
  commands and nicodeen's own `install` put versions there, and a program the guard can't read
  can replace the guard by writing there, unless the host's sandbox or permissions stop it. A copy
  elsewhere, such as a checkout, isn't protected.
- **Shell start-up files.** It doesn't read them, so a `cd` that a profile wraps, or a `CDPATH` set
  there, can change folders without it knowing.
- **Windows.** The guard's command starts with `python`, which cmd and libuv look for in the working
  folder before `PATH`. It denies commands that name a file such as `python.exe` or `python.bat`
  there, unless they only read it or look it up, as `where` does. A share named by another address
  reads as another machine's path.
- `rsync --delete` to a remote destination isn't checked. Claude Code can label a successful run as a
  hook error ([anthropics/claude-code#17088](https://github.com/anthropics/claude-code/issues/17088));
  the answer still holds.
- Each matched call takes about 0.3 seconds.
- Users, not agents, run `hooks uninstall` and `hooks install --guardrails`; the guard denies agents
  that try.

## Rule briefs

The `brief` hook adds the [rules](../../../docs/rules.md) that govern each file the agent reads, as
[`rules select`](../../../docs/rules.md#selecting-rules) picks them. It only adds context: it never
denies or changes a tool's output.

- **When.** In Claude Code, after `Read` and after a `Bash` call that is one `cat`, `head`, `tail`,
  `sed -n`, `grep` or `rg` naming its files literally. In Codex, after the same shell reads and an
  `apply_patch`, but not after `Read`. A command with shell syntax, an unquoted special character or
  over 4,096 characters gets none: quote ranges, as in `sed -n '1,20p' FILE`. Neither does a path that
  leaves the project.
- **What.** At most 8 rules per file, cut to 600 characters each, then `+N more:` with the command
  listing them all, within 4,000 characters. The user sees a line such as
  `nicodeen brief: 2 rules for src/jobs/retry.py.` The rules quote the repository, not the user, and
  grant no permission.
- **How often.** Once per file while its rules stay the same, and again after compaction. The main
  agent and each subagent get 48,000 characters per session; `--brief-session-limit` changes that,
  with 0 for no limit, and a reinstall keeps it (`brief_session_limit`). At the limit, one notice
  names `rules select`.
- **Records.** One file per session and agent in `.nicodeen/briefs/`, the newest 256. The folder
  ignores itself in Git and refuses links, as the guard's log does.
- **Errors.** The hook prints the reason and exits 1 on every call until the cause is gone. To see why
  a file got a brief or none, start the host with `NICODEEN_BRIEF_DEBUG=1`; Claude Code shows it only
  with [debug logging](https://code.claude.com/docs/en/hooks#debug-hooks) on. The self-test doesn't
  check the records folder.

Each matched call takes about 0.15 seconds.
