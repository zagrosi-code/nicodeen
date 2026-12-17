## Plan commands can wait on a verification capture
applies_when: running plan commands during implement-verify
retire_when: all commands immediately report a running capture
`review-findings check` returns at once. Run review-map, review-packet, review-findings confirm, implement-record-section and other state writers after capture releases its verification lock.

## Usage links need a fallback on read-only Git and Windows
applies_when: storing usage links or writing shared JSON while unlocked readers are active
retire_when: the Git common directory is writable everywhere and readers take the store lock
Codex sandboxes can deny writes to .git. Windows readers can block replacement, so retry there for up to 2 s. On permission or read-only errors, store usage in the plan's self-ignoring `implementation/verification/usage/`. Readers merge both stores.

## Read-only commands must not need a temporary file
applies_when: starting child processes in status, next-section, Finish or other viewers
retire_when: child_process.execute passes stdin without a temporary file
Sandboxes can deny temp access. Use pipes as in `provenance.git`. A store lookup through `team_git._run` had to be reverted.

## JSON nested too deep raises RecursionError before Python 3.14
applies_when: parsing external JSON, including transcripts, telemetry, receipts and config
retire_when: requires-python is 3.14 or later
Catch it alongside ValueError. Python 3.14 raises ValueError for both cases.

## Find paths in JSON files by parsed value
applies_when: checking paths in saved JSON
retire_when: tests no longer run on Windows
Raw text misses escaped Windows paths.

## Sealed release tests can lose a version to main
applies_when: sealing tests for a named release
retire_when: sealed tests derive the release from main and version policy
Main took 0.8.4 and 0.8.5 before a plan landed. Test the policy to avoid resealing for each bump.

## Git before 2.31 echoes --path-format
applies_when: using git rev-parse in delivery or store lookups
retire_when: nicodeen requires Git 2.31 or later
Older Git echoes the unknown option before its answer and exits 0. Omit it and resolve relative paths against Git's working directory.

## Wrong versions can overstate changed-line coverage
applies_when: editing wrong_versions or review_map._index_mutants for handwritten rows
retire_when: kills are isolated to changed lines, errored rows have a count test and rows has a distinct name
A mutation on an unchanged line can kill a pair and credit its changed partner. The 20-row cap and missing receipt have tests. Counting only edited changed lines for errored rows still needs one. In `_hunk` and `apply`, local lists shadow the `rows()` helper.

## Other-language wrong versions can miss the no-op control
applies_when: changing mutation._commented or non-Python controls
retire_when: every file gets a no-op control or the gate refuses unmarkable files
Without comment syntax a suite that checks file bytes could kill every mutation unnoticed.

## Native process and team tests are sensitive to machine load
applies_when: reaping, team or mutation termination tests fail during concurrent suite runs
retire_when: these tests reliably pass under concurrent xdist load
Failures at load averages near 100 to 180 on 18 cores passed alone. Check `uptime`, isolate the failure and repeat the capture after load falls.

## Keep large parameters out of pytest test IDs
applies_when: parametrizing tests with large values
retire_when: pytest 9 or later is required and shortens string IDs
pytest 8 puts whole strings into PYTEST_CURRENT_TEST. Above 128 KiB, Linux refuses child processes with E2BIG. Use `pytest.param(..., id=...)`.

## Sealed checks match unittest by spelling and words
applies_when: changing sealed.py discovery or nested run warnings
retire_when: discovery compares folder identity and inspects spawned commands
After resolve(), case still matters. `-s Tests` can be refused or warned about on macOS and Windows. Word and skip matching can miss a loop or flag a narrowed nested run.

## implement-setup activates before checking context size
applies_when: running implement-setup --section near the word cap
retire_when: setup checks packet size before activating the compatibility pair
Leave headroom. Trimming after an oversized packet fails setup needs `implement-progress --stage amended`.

## Push rules use the initial HEAD and repository
applies_when: changing force-push-default or Git variable handling
retire_when: push checks track failed and successful switches, both Codex call readings and the destination repo's default
Keep moved GIT_DIR and HOME as guard errors. With push-remote off, a default other than main or master could be missed. A failed `git checkout -b tmp` followed by a separate force push of HEAD may still target the default. `git checkout main --` switches branches.

## Shell syntax must never hide later commands
applies_when: extending guard_shell with conditionals, arrays or arithmetic
retire_when: the parser matches bash and dash under sh
A quoted or redirected `[[` once swallowed later commands. Process substitution runs in tests and arrays. Dash reads `[[` and `((` as commands and subshells. Compare new forms with previous denials.

## Clean filters may store original bytes
applies_when: changing binary-commit for filtered files
retire_when: only pointer drivers such as Git LFS count as stored small
Drivers like cat or git-crypt still commit large binaries.

## Guard gaps left open by the whole-change re-review
applies_when: changing the delete, push, secret or tamper rules of the guard
retire_when: each item below is fixed with a test
Remove-Item pipelines judge only the first operand of a feeding Get-ChildItem or Get-Item; URL push destinations compare remote URLs without insteadOf; wrappers with their own write options, such as `time -o`, are skipped; brace alternatives past the candidate cap go untested; `_GET_ITEM_VALUES` repeats `_REMOVE_ITEM_VALUES`; hooks.md still words the self-ignoring log folder loosely; the drift answer exits 1, so the call passes, on RecursionError or OSError while reading stdin.

## Mutation runs here regenerate the runtime manifest first
applies_when: running mutation-gate or another mutant run over scripts/forge modules
retire_when: the helper's runtime integrity check ignores mutation copies
The helper refuses modules whose hashes no longer match, so mutants die for that reason alone and the score overstates the tests. Start the test command with `python3 tools/update_runtime_manifest.py`.

## Diverging folders and variables have unknown values
applies_when: changing guard_shell state joins or rules resolving paths
retire_when: every rule checks all possible paths and values
Deny any protected path an unknown value could reach. Earlier secret-read and guard-tamper checks missed paths after conditional directory changes. After sourcing anything except a virtual environment activation script, an unread eval or a .ps1 script, deny relative deletes, reads and Git commands. Values that cannot name guarded files or secrets still pass.

## v1 attestations allow extra section fields
applies_when: checking timestamps or reading v2 fields such as reanchors
retire_when: v1 verification ends or its section schema closes extra properties
Check for v2 before reading reanchored_at. A v1 section may include unrelated reanchors data that once caused KeyError.

## Re-anchor bases need Git 2.41 for --attr-source
applies_when: changing how `implement-reanchor --base` reads a base, or the Git versions tests and CI run
retire_when: nicodeen requires Git 2.41 or later
Older Git refuses the global option, so `--base` is refused there, naming Git 2.41, where earlier releases read the base with the work tree's attributes on any Git. `git cat-file --batch --filters` cannot replace the checkout: its headers give unfiltered sizes.

## A singular check must not match its plural
applies_when: a test asserts how a count reads, such as `in 1 file` or `1 requirement`
retire_when: output tests compare whole rendered lines by default
`"in 1 file" in text` also passes on `in 1 files`; compare a whole line from `text.splitlines()`.

## A killed command can leave atomic-write temp files
applies_when: staging plans after an interrupted write or changing storage._atomic_write
retire_when: leftover temp files stay out of git add -A without hiding user files
Inspect `.<name>.<random>` beside the state file before committing. Outside implementation/ there is no ignore file. Broad patterns can hide user files.

## Plan lock changes need caller and workflow tests
applies_when: changing plan lock files or adding callers of review_findings._state_lock or scheduling._save_amendment
retire_when: tests discover every caller and share one definition of lock machinery
Add a command reaching each new caller to plan_run_locks. The path passed by confirm or review-packet could otherwise change unnoticed. Refused commands may leave only locks and their ignore file. Check `test_team_workflows.files()` and run tests/test_team_workflows.py in the affected section.

## Identify mutation survivors from the receipt
applies_when: reproducing a survivor or proving a new test kills it
retire_when: the survivor list includes IDs and mutated lines
Several edits on one line may share a description, such as two or-to-and replacements. Use the exact `id` and `mutated` line from the receipt's `mutants`.

## Git timeouts stop git, not the filters it starts
applies_when: changing `attestation._run_git`, or a Git call that runs filters, such as the re-anchor base checkout
retire_when: `_run_git` stops the whole process tree when its timeout passes
On timeout `subprocess.run` kills git alone; on Windows it then waits on pipes a stuck smudge filter still holds, so the base checkout can outlast its ten-minute cap there. `child_process.execute` stops the tree, but tests fake Git through `subprocess.run`.

## Re-anchor restores depend on WIP commits and local hooks
applies_when: changing re-anchor save and restore, resume, status or Stop hints
retire_when: restores no longer commit and resume or status shows the save, restore and return steps
Only implement-reanchor prints these steps in next_action. A resumed session can see base sources and a WIP commit at HEAD. Hooks may reformat or reject the commit. On rejection next_action undoes the save and asks the user. A scratch index with git add -A and git write-tree would need to preserve sparse checkout skip-worktree marks to avoid saving absent files as deleted.

## Edited amendment histories may save a pair twice
applies_when: changing progress_steps, lost_amendments or lost_reanchors
retire_when: chain positions admit events without a step
Runs count amended events with compatibility objects by chain position. Stripping the last object causes another save, whose copy Finish drops by its run notes. Stripping an earlier one causes amendment-conflict on later amendments and re-anchors. Re-anchors match superseded receipts and repeat saves when that field is absent.

## A plan may lie outside the target, and one folder can be spelled two ways
applies_when: adding a command or page that reads a plan, prints its paths or checks whether one folder holds another
retire_when: command tests run on both layouts by default and every such check goes through `storage.holds`
Plans often sit beside several repositories or in a worktree's Git data. Try both, as `tests/test_external_plans.py` does, and show no path that could name an account. On macOS `resolve()` keeps the letter case a path was given, so `is_relative_to` may refuse a path but never vouch that it lies outside.
