# Guardrails

The opt-in [hook](hooks.md) that refuses risky calls.
It denies a call with a reason or says nothing, so the host's permissions still decide the rest. It catches honest
mistakes. It is not a sandbox, so read its [limits](guardrails-limits.md).

| Rule | Denies | To allow |
|---|---|---|
| `delete-outside-project` | A recursive or forced delete (`rm -r` or `-f`, `Remove-Item -Recurse` or `-Force`, `del /s`, `rd /s`, `rimraf`, `find -delete`, `xargs rm`, `rsync --delete`) of a root, the home folder, the project root, their parents, or a path outside the project or unknown | Add the path or a glob. Roots, home, the project and their parents can't be allowed |
| `push-remote` | `git push` to a URL that `allow` doesn't list | Add `host/path`, or a local repository's full path in its own case, with any `.git` suffix it has. A glob matches one segment, as in `github.com/acme/*` |
| `force-push-default` | Forcing or deleting the remote's default branch (`origin/HEAD`, else `main` and `master`) | Add `<url>:<branch>`, as in `github.com/acme/app:main`, or a bare branch for every remote. Either part may be a glob. A remote with several push URLs needs an entry matching each |
| `secret-read` | Reading `.env*` files other than `.env.example`, `.env.sample` and `.env.template`, private keys, or credential files in the home folder, in any case and through links, with `Read`, `Grep`, shell readers, network clients or Git paths | Add the path or a glob |
| `binary-commit` | A `git commit` that adds a new screenshot or other media file, or a binary of at least `max_bytes` (5 MiB) | Add a path glob, or raise `max_bytes` |
| `guard-tamper` | Writes to the guard's config, hook settings or nicodeen's copies in the plugin caches; `hooks uninstall`; `hooks install --guardrails`; and `git stash`, `reset`, `checkout`, `switch`, `restore` or `clean` when it would discard uncommitted changes to the config or those settings or write another revision's | Make the change yourself, or set `enabled` to false |

Each rule gets one line. It names two more findings after `Also:`, then `and N
more`, and, when all of them can be allowed, every entry they need.

Write commands plainly, since what the guard can't resolve counts as the worst case:

- **Deletes** strictly inside a temp folder (`$TMPDIR`, `$TEMP`, `$TMP`, `/tmp`) pass, unless that folder is a
  root or holds the home folder.
- **Pushes** are read as Git reads them: refspecs, `remote.<name>.push`, `push.default` and upstreams, with the
  branches and upstreams earlier commands in the call may set. `git checkout X` may name a file, so the branch
  the call starts on still counts: write `git switch X` or `git checkout X --`, and
  `git switch feature && git push --force origin` passes. A branch the guard can't name, as after
  `git switch -`, counts as the default one. Dry runs pass.
- **Commits** are judged by what they take: the index, what `git add` stages earlier in the call, and the work
  tree with `-a` or paths. A file is binary when its first 8,000 bytes hold a NUL byte. Run what may stage other
  content, such as `git apply --index`, `stash pop`, `merge`, `pull` or `cherry-pick`, in an earlier call, or the
  commit is denied.
- **Network clients** count as readers of the files they send: `file:` URLs, `@` files, uploads, cookie files
  and configs of curl, wget, `Invoke-WebRequest` and `Invoke-RestMethod`. A URL, file or config only the shell
  knows is denied, as in `curl "$URL"`. These pass: a literal scheme, as in `curl "https://$HOST/x"`; a value set
  earlier in the call; `--data-raw` and `--form-string`; and `curl -H "Authorization: Bearer $TOKEN"`.
- **Bulk changes** count by what they reach: `find . -name '*.pyc' -delete` passes and
  `find . -name '*.json' -delete` is denied, since it can match the settings.
- **Plugin caches:** reading, copying out and running a copy pass.

Unreadable input, an error, or no answer within 20 seconds denies the call. Without a copy to run, the hook exits 2 with the cause and the way out. A copy whose files fail their integrity check denies every call.

## Config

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

Each rule takes `enabled`, true by default, and `allow`, a list of paths or globs; relative paths start at the
project root. Any other key, a wrong type or invalid JSON makes the guard ignore the whole file: every rule
stays on with nothing allowed, and each reason starts with `config ignored: <why>`. Only users can edit it.

## Install the guard

Once the guard is on, only users can install or remove it, so give them the
[guide's commands](https://zagrosi-code-nicodeen.docs7.io/guardrails).

- Install creates the config while it is absent, names it in `guardrails_config`, and allows pushes to
  `origin`'s push URLs. `push_allow` lists what the config allows, `push_allow_unlisted` the `origin` URLs it
  lacks, and `push_allow_skipped` why install read none. An existing config never changes. After
  `guardrails-config-failed`, every push is denied until an install creates the config.
- Commit it, or ignore it in Git: while it is untracked, a `git clean` or `git stash -u` that reaches it is
  denied.
- A later install without `--guardrails` keeps the guard. Uninstall keeps the config and logs.
- `hooks self-test` runs 7 checks, one probe per rule and one harmless call, and lists the rules that denied in `rules`.
  An enabled rule that allows nothing but, in nicodeen's own answers, denied none of its probes fails the test, which
  lists that rule in `silent`. It proves the entry answers, not that the host loaded it.

## Logs

Each denial appends a JSON line to `guardrails/denials.jsonl` in the run's state folder, else in `.nicodeen/`:
the time, host, session, tool, folder, rules and redacted input. When the guard can't log, the reason ends
`Not logged: <why>.`
