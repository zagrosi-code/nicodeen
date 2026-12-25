# Contributing to nicodeen

How to change this repository. Codex reads this file directly, Claude Code through
[`.claude/CLAUDE.md`](.claude/CLAUDE.md).

## Layout

- `skills/`: each skill's `SKILL.md`, its Codex listing in `agents/openai.yaml` and
  usually a `references/` folder.
- `agents/`: Claude Code's subagents.
- `scripts/zagrosi_skills.py`: the helper every skill runs, with
  [its modules](#modules) in `scripts/forge/`. It uses only the Python 3.11
  standard library; add no dependencies.
- `tests/`: the pytest suite.
- `tools/`: release and manifest tools, the native smoke test and trial harnesses. `tools/package.json` pins the TypeScript compiler some tests use.
- `docs7/`: the [public guides](https://zagrosi-code-nicodeen.docs7.io/), which go
  live on every merge to `main`. `context7.json` picks what Context7 indexes.
- `docs/`: reference pages and the changelog, `docs/releases.md`. Git ignores
  `docs/development/`, for local plans and reports.
- `examples/`: the [first task](examples/first-task/README.md), briefs and
  the plans `eval-suite` scores in CI.
- `assets/`: the icon and two README pictures. The rest are at `refs/readme/media`.
- `evals/`: `claude plugin eval` cases: which skill a request starts.
- `.claude-plugin/`, `.codex-plugin/`, `.agents/plugins/`, `gemini-extension.json`:
  host manifests and marketplaces.

### Modules

Each folder of `scripts/forge/` but `stable_update` names the module to open first in
its `__init__.py`:

- `core`: files, output, Markdown, running programs; imports no other folder
- `guard`: commands an agent may not run
- `hooks`: host hooks, rule briefs, the finish check
- `undo`: saved states and lost files
- `project`, `plan`, `implement`: the skills' phases
- `parallel`: one plan, built by several agents
- `overnight`: unattended builds
- `adopt`: code that nicodeen never planned
- `checks`: a plan's checks and their receipts
- `testing`: planted mistakes, sealed tests, generated inputs
- `changes`: what changed in Git, by whom and why
- `review`: diffs, findings, packets, providers
- `pull_requests`: readiness, splits, merges
- `issues`: GitHub issues read, sorted, filed
- `delivery`: stacks, attestations, outcomes
- `team`: shared work on a board in Git
- `design`: pages in a real browser
- `security`: a web project's open doors
- `search`: finding the code to change
- `packages`: safe additions and upgrades
- `detached`: builds from a frozen plan
- `install`: hosts, updates, `doctor`; it schedules `stable_update`

To find a command's code, search for `add_parser("undo"`: `handler` below it names the
module and function. Aliases stand beside the name. For a module's tests, search `tests/`
for `.undo`.

## Checks

After editing runtime code or tests, run `python3 tools/update_runtime_manifest.py`.
After adding, removing or renaming packaged files, stage them, then run
`python3 tools/update_package_manifest.py`. Before opening a pull request:

```bash
python3 tools/update_runtime_manifest.py --check
python3 tools/update_package_manifest.py --check
python3 tools/check_docs7.py
npm ci --prefix tools
uv run --with pytest --with pytest-xdist python -m pytest -n auto --dist loadgroup
python3 scripts/zagrosi_skills.py doctor --plugin-root . --strict --pretty
python3 scripts/zagrosi_skills.py release-check --plugin-root . --pretty
plugin-scanner verify .
claude plugin validate . --strict
```

To try a change in a host, start Claude Code with `claude --plugin-dir "$PWD"`, or
install the checkout into Codex with `python3 scripts/zagrosi_skills.py install --pretty`.

A `mutation-gate` test command here must regenerate the runtime manifest first, or
each mutant fails the hash check and counts as killed:
`sh -c 'python3 tools/update_runtime_manifest.py >/dev/null && exec uv run --with pytest python -m pytest -q tests/test_red_runs.py'`.
Leave out tests that read this checkout's Git, such as
`tests/test_release_identity.py`: the gate's copy has no `.git`. A full-suite
`implement-verify --integration` capture can take over 30 minutes, so pass
`--timeout 3600`.

## Releases

Claude Code refreshes an install only when the plugin version changes, so every
pull request runs `python tools/sync_release.py --check --base origin/<base>`.
It fails when the version stayed the same but a change touched `agents/`, `skills/`,
`scripts/` or a file their Markdown links reach. Tests, tools, unlinked docs and
regenerated manifests need no release.

For a runtime change:

1. Raise `project.version` in `pyproject.toml` to the next free patch. If `main`
   takes it first, take the next one.
2. Run `python3 tools/sync_release.py` to copy it into `docs7/index.mdx`, `package.json`,
   `gemini-extension.json` and both `plugin.json` files.
3. Add a `## X.Y.Z — title` entry at the top of `docs/releases.md`.

To release, run `python3 tools/release_gate.py --create --notes-file FILE` on clean main.
It needs that commit's green push run. The release starts
`.github/workflows/publish.yml`, which checks again before npm gets it and whose first
lines say how npm trusts it. Never move a tag or reuse a version: fix a bad release with
the next patch. `tools/release_status.py` shows how far it has come; `--help` says more.

## Manifests

- **Runtime:** `tools/update_runtime_manifest.py` records SHA-256 hashes of
  `scripts/forge/**/*.py` in `scripts/zagrosi_skills.py` and of `tests/*.py` in
  `scripts/forge/detached/test_hashes.py`. The helper loads only modules whose hashes match.
- **Package:** `tools/update_package_manifest.py` writes
  `.codex-plugin/package-files.json`, the tracked files the helper's `install` copies.
  npm ships the same files through `files` in `package.json`;
  `tests/test_npm_package.py` fails when they differ.

## Tests and CI shards

Each pull request runs every module on Linux with Python 3.12. Windows and macOS
also check installation, updates, host detection, paths, undo and rendering. macOS
runs the native process tests.

Pushes to `main` run the full suite on all five combinations. To do that before
merging, choose **Actions → Validate nicodeen → Run workflow** and select the
branch. The required `validate` check waits for every job.

List a new test module in one pytest step of `.github/workflows/validate.yml`.
`tools/ci_matrix.py` groups those steps into jobs. Balance them by step times, and
split a slow job before it reaches 30 minutes. `tests/test_ci_coverage.py` checks each
schedule independently of the shards: update its job counts when splitting a job, its
expected modules when changing the targeted PR checks, and `LINUX_ONLY` or `POSIX_ONLY`
for modules other systems cannot run. Guard a Linux-only step with
`runner.os == 'Linux'`; modules Windows cannot run go in `Check POSIX-only modules`.

## Writing rules

- A change updates its docs in the same pull request by replacing and cutting, not
  by adding. Each topic has one home, and other pages link to it: `docs7/` says how a
  person uses a feature, `skills/*/references/` what an agent needs while it runs, and
  `docs/` the reference detail that fits neither.
- `tests/test_doc_limits.py` gives every page 1,000 words, and
  `tests/test_code_layout.py` every module 500 lines. Longer ones have a ceiling there
  that may only go down.
- Write nicodeen in lowercase, even to start a sentence; only `NICODEEN_*`
  markers are uppercase. Forge-era names appear only where the allowlist in
  `tests/test_release_identity.py` cites a reason.
- Keep the parody line as it is: the README ends with the parody warning and the
  non-affiliation line, word for word, and the Codex listing's `longDescription`
  repeats that line, as `tests/test_zagrosi_skills.py` holds. It never appears in the art.
- Docs never compare nicodeen with other products.
- Each `SKILL.md` stays within 8,000 bytes, which is all Codex reads, and under
  1,000 words; its description says "Use when" and "Not for". Longer guidance
  belongs in `references/`. The README stays under 900 words.
- Commit messages start with a Conventional Commits type, such as `feat:`.
