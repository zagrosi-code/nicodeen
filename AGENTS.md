# Contributing to nicodeen

How to change this repository, for people and coding agents alike. Codex reads
this file directly; Claude Code also loads it through
[`.claude/CLAUDE.md`](.claude/CLAUDE.md).

## Layout

- `skills/`: the seventeen skills, each with a `SKILL.md`, a Codex listing in
  `agents/openai.yaml` and usually a `references/` folder read on demand.
  `nicodeen` routes a request through `project`, `plan` and `implement`; the others
  also run on their own.
- `agents/`: Claude Code's subagents `reviewer`, `test-author`, `user-tester` and
  `design-critic`.
- `scripts/zagrosi_skills.py`: the helper every skill runs, with its modules in
  `scripts/forge/`. It uses only the Python 3.11 standard library; add no
  dependencies.
- `tests/`: the pytest suite.
- `tools/`: release and manifest tools, the native host smoke test and the trial
  harnesses. `tools/package.json` pins the TypeScript compiler some tests use.
- `docs7/`: the [public guides](https://zagrosi-code-nicodeen.docs7.io/), which go
  live on every merge to `main`. `context7.json` picks what Context7 indexes.
- `docs/`: reference pages; `docs/releases.md` is the changelog. Git ignores
  `docs/development/`, which holds local plans and reports.
- `examples/`: the [first task](examples/first-task/README.md), example briefs and
  the plans `eval-suite` scores in CI.
- `evals/`: `claude plugin eval` cases that check which skill a request starts.
- `.claude-plugin/`, `.codex-plugin/`, `.agents/plugins/`, `gemini-extension.json`:
  host manifests and marketplaces.

## Checks

After editing runtime code or tests, run `python3 tools/update_runtime_manifest.py`.
After adding, removing or renaming packaged files, stage them, then run
`python3 tools/update_package_manifest.py`. Before opening a pull request:

```bash
python3 tools/update_runtime_manifest.py --check
python3 tools/update_package_manifest.py --check
python3 tools/check_docs7.py
npm ci --prefix tools
uv run --with pytest python -m pytest
python3 scripts/zagrosi_skills.py doctor --plugin-root . --strict --pretty
python3 scripts/zagrosi_skills.py release-check --plugin-root . --pretty
plugin-scanner verify .
claude plugin validate . --strict
```

To run the suite in parallel, as CI does, run
`uv run --with pytest --with pytest-xdist python -m pytest -n auto --dist loadgroup`.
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
`scripts/` or a file their Markdown links reach (linked `docs/` Markdown is followed
further). Regenerated manifest blocks do not count, and tests, tools and
unlinked docs need no release.

For a runtime change:

1. Raise `project.version` in `pyproject.toml` to the next free patch. If `main`
   takes it first, take the next one.
2. Run `python3 tools/sync_release.py` to copy it into `.claude-plugin/plugin.json`,
   `.codex-plugin/plugin.json`, `package.json` and `gemini-extension.json`.
3. Add a `## X.Y.Z — title` entry at the top of `docs/releases.md`.

Run `python3 tools/release_gate.py` on clean main. Add `--create` only with
release approval. It checks the latest main push and its final validate job for
that commit. The stable GitHub release triggers `.github/workflows/publish.yml`,
which rechecks the tag, version and CI before publishing to npm. It skips published
versions. Never move a tag or reuse a published version. Cut the next patch instead and recheck both host installations.

npm trusts this repository and that file name to publish, so no token is stored. If
the file is renamed or npm asks the workflow for a login, an owner of the package
replaces the one trust it keeps, naming the current file (npm 11.15 or newer):

```bash
npm trust list nicodeen
npm trust revoke nicodeen --id <id>
npm trust github nicodeen --repo zagrosi-code/nicodeen --file publish.yml --allow-publish
```

## Manifests

- **Runtime:** `tools/update_runtime_manifest.py` records SHA-256 hashes of
  `scripts/forge/**/*.py` in `scripts/zagrosi_skills.py` and of `tests/*.py` in
  `scripts/forge/sources.py`. The helper loads only modules whose hashes match.
- **Package:** `tools/update_package_manifest.py` writes
  `.codex-plugin/package-files.json`, the tracked files the helper's `install` copies:
  those under `.agents/`, `.claude-plugin/`, `.codex-plugin/`, `agents/`, `assets/`,
  `docs/`, `examples/`, `scripts/`, `skills/` and `tests/`, plus `README.md`,
  `NOTICE.md`, `LICENSE`, `package.json`, `pyproject.toml`, `gemini-extension.json`
  and the two tools `release-check` runs. npm ships the same files
  through the `files` list in `package.json`, and `tests/test_npm_package.py` fails
  when the two differ.

## Tests and CI shards

Each pull request runs every module on Linux with Python 3.12. Windows and macOS
also check installation, updates, host detection, paths, undo and rendering. macOS
runs the native process tests. Linux checks the CLI and TypeScript on Python 3.11
and the latest stable Python and Node.

Pushes to `main` run the full suite on all five combinations. To do that before
merging, choose **Actions → Validate nicodeen → Run workflow** and select the
branch. The required `validate` check waits for every scheduled job to pass.

List a new module in one pytest step of `.github/workflows/validate.yml`.
`tools/ci_matrix.py` groups those steps into jobs. Balance them using the step
times, especially on Windows. Split a slow job before it reaches 30 minutes.
`tests/test_ci_coverage.py` checks each schedule independently of the shards.
Update its job counts when splitting a job and its expected modules when
changing the targeted PR checks.

Explain Linux-only modules in `LINUX_ONLY` there and guard their step with
`runner.os == 'Linux'`. Modules that cannot run on Windows need a `POSIX_ONLY`
entry and belong in `Check POSIX-only modules`. Native processes have their own
step on Linux and macOS.

## Writing rules

- A change updates its docs in the same pull request by replacing and cutting, not
  by adding. Each topic has one home, and other pages link to it: `docs7/` says how a
  person uses a feature, `skills/*/references/` what an agent needs while it runs, and
  `docs/` the reference detail that fits neither.
- `tests/test_doc_limits.py` gives every page 1,000 words. Longer pages have a
  ceiling there that may only go down.
- Write nicodeen in lowercase, even at the start of a sentence; only `NICODEEN_*`
  markers are uppercase. Forge-era names appear only where the allowlist in
  `tests/test_release_identity.py` cites a reason. That test checks tracked docs,
  skills, manifests, issue templates and this guide.
- Keep the parody line as it is: the README ends with the parody warning and the
  non-affiliation line, word for word, and the Codex listing's `longDescription`
  repeats that line. It never appears in the art under `assets/`.
  `tests/test_zagrosi_skills.py` holds the exact text.
- Docs describe nicodeen on its own; they never compare it with other products.
- Each `SKILL.md` stays within 8,000 bytes, which is all Codex reads, and under
  1,000 words; its description says "Use when" and "Not for". Longer guidance
  belongs in `references/`. The README stays under 900 words.
- Commit messages start with a Conventional Commits type, such as `feat:`, `fix:`
  or `docs:`.
