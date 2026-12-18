# Track a project's requirements

A project splits a brief into units, and each `REQ-*` has one owning unit. In a long build, later units edit files that earlier units verified their requirements against. The project ledger reads every unit's records and flags evidence that has changed since.

## Read the ledger

Run `status` on the project directory, the one holding `project-manifest.md`:

```bash
python3 scripts/zagrosi_skills.py status --path planning/shop --pretty
```

Without `--pretty`, the JSON has `mode: "project"` and a `ledger` with three lists and a count:

- `requirements`: one row per `REQ-*` the manifest table owns, in unit order, then each source ID no unit owns. A row gives the `id`, its `unit`, its `state` and its `sections`: each section of the unit's plan that names it, with its status and, once recorded, when, at which commit and with which receipt (`source`, `outcome`, `command`, `run_id`, `completed_at`).
- `units`: each unit's state, requirements, dependencies and helper `commands`: `status` for a unit past `unplanned`, and `reverify` when its evidence changed or a rerun failed. An unplanned unit gives its `plan_command` from the manifest instead.
- `summary`: an object counting the requirements in each state.
- `findings`: the manifest's format and ownership problems.

`next_action` names one step, and `next_command` its helper call when there is one. Status only reads: it hashes the files the units' records name, and writes nothing. A directory with a plan of its own keeps its usual status, which judges that plan as its Finish does and never reads re-verification: after a later edit it asks for fresh receipts, and a failing rerun does not show there. Use the project's ledger for both.

## States

A unit is `missing` (no spec yet), `unplanned`, `planning` (a plan, no implementation yet), `building` (from implement setup on), `finishing`, `done`, `untracked` or `unreadable`. A unit is `done` once every section is recorded, the whole-change review's rulings are recorded and cover each deferred section review, and its passing integration run started once the evidence each section record cites was taken, or ran on the very tree that evidence saw. A last section captured with `--integration` shares its run with Finish, so it counts. Until then a unit with every section recorded is `finishing`. An `untracked` unit also gives `finished`: whether its own record holds a captured final suite that passed and started after each of its sections was done, with, for Direct, its review.

A unit's state says how far its build got; its requirements say whether that evidence still holds, so a `done` unit can hold `stale` or `failing` requirements. Until its unit is building, a requirement reads `unplanned` (for a missing or unplanned unit), `planning`, `untracked` or `unreadable`. After that, a requirement no section names reads `uncovered`. Otherwise it takes the first of these states any of its sections reaches:

| State | Meaning |
|---|---|
| `failing` | Its last re-verification failed or timed out; `reverification` names each failed check, its exit code and the `record` holding its output. |
| `invalid` | Its record no longer validates, for example after a contract change. Record the section again. |
| `blocked` | A section ended blocked or disputed and waits for the user's ruling. |
| `pending` | Completion checks must be retried. |
| `in-progress` | A section is not recorded yet, or its record waits for an earlier section to be recorded again. |
| `stale` | Files its evidence hashed changed since; `stale_files` names them. |
| `unchecked` | Its record hashed no files: it was saved before input snapshots, or its section owned no path and named none with `--file`. Nothing reruns it; record it again with `--file` for each file its evidence rests on. |
| `verified` | Every section's evidence still matches. |

Source IDs no unit owns read `unowned`. With a split table, the manifest finding that lists them leads the next action; a manifest saved before split tables keeps the project open until each has an owner.

## Stale evidence

A section's evidence is the files its completion record hashed: its owned paths, plus any `--file` and `--test-file` given when it was recorded. A path reads changed when it differs from its latest evidence:

- the section's own record;
- a later section record in the same unit that hashed the same path, because it owned it or named it with `--file` or `--test-file`, once the unit's captured integration run tested that record. This holds only for a section whose evidence is a captured check, which the suite runs: no suite runs a journey, so a section that recorded journeys, or whose evidence was attested or inspected, answers to its own records alone, and so does every section when the integration evidence was given by hand;
- the section's latest passing re-verification.

Editing, deleting or creating one of those files marks the section and each requirement it covers `stale`, naming the files. Edits elsewhere leave it `verified`.

A suite run hashes nothing itself: it only lets a later record it tested count for the files that record hashed. So an earlier section reads `stale` after Finish when a later section edited its file without hashing it, when a later section edited a file inside a folder it owns, and when a Finish fix edited its file after it was recorded, until `project-reverify` reruns the section's own checks, or, for attested or inspected evidence, until the section is inspected and recorded again. For a section whose evidence is a captured check without journeys, recording the later section with `--file` for a file it edits avoids the first case.

A path that cannot be read, such as one that became a named pipe, reads `stale` with the error. So does a section whose re-verification record path holds a folder or a link instead of a file. Neither a rerun nor a new record settles either: repair the path the error names. A re-verification record that cannot be read is replaced by the next rerun instead.

## Next action

`next_action` takes the first of these:

1. Repair the project manifest, or the project's session record, when a finding blocks it.
2. Find why a failing re-verification failed, with the [debug skill](../skills/debug/SKILL.md) in the unit's folder, whose plan holds the requirement; once it is fixed, `next_command` lists the unit's checks again.
3. Re-verify a `done` unit whose evidence changed, or repair evidence no rerun can settle. A unit still building or finishing reaches changed evidence through its own Finish.
4. Record again a section whose record no longer validates.
5. Ask the user to rule on a blocked or disputed section.
6. Write, plan or continue the first unit, in manifest order, that is not done.
7. Cover a requirement no section names, then give an owner to one no unit owns.

When none applies, the project is complete. Direct and state-first units count once each passed its own final suite, though their records prove the tree, not each requirement, and the action says so; it also names each done unit's section whose record hashed no files. A debug case saved in the project folder that is still investigating, escalated or damaged leads, as it does in a plan's status, and `project-reverify` ends on that same step; a case in a unit's folder shows in that unit's status.

## Re-verify a unit

`project-reverify` reruns the recorded checks of a unit's failing sections and of the stale ones a rerun can settle, or of the recorded sections you name with `--section`. The checks are the captured command each section's completion record saved from its receipt, and each acceptance journey it recorded. The record, in the unit's implementation state, is what counts: editing the receipt file afterwards changes neither the rerun nor the ledger.

```bash
python3 scripts/zagrosi_skills.py project-reverify --planning-dir planning/shop --unit 01-auth
```

Records are editable files, so recorded commands never run unseen: the first call runs nothing. It lists every section's checks in full, why each section reruns (`reasons`: its state and changed files) and their digest, and returns `next_command`, the same call with `--approve` and that digest. The listing exits 1 with `error_code: "reverify-approval-needed"`, as other approval-gated helpers do; a digest that no longer matches gets a new listing that says so. Check that each is a test command the unit's plan or journeys name, then run `next_command`. A changed record or a new stale section needs a new approval; `--timeout` is not part of the digest. The digest binds what runs, not why: the same checks keep the same digest, so read `reasons` on each listing. Give that call a host timeout above `--timeout` times its checks, or run it in the background: a call the host stops keeps no record.

Approved, it runs each distinct command once in the unit's target directory under the unit's verification lock, `--timeout` seconds each (540 by default). It hashes each section's evidence before and after:

- `passed`: every check passed. Those hashes become the section's evidence, so it reads `verified` while the edit stands, and `stale` again after the next one.
- `failed` or `timed_out`: its requirements read `failing` until a later rerun passes or the section is recorded again.
- `changed`: its evidence or completion record changed during the run, or another section's files did while sharing one of its checks' runs, so no record is kept. Rerun once edits stop; where a check writes those files itself, record the section again instead.
- `no_verdict`: a check exited with a code that is no verdict, such as 127 for a program that never started, so no record is kept and the section keeps its state. Rerun once the checks can run, or record the section again with checks that do.
- `manual`: the section's evidence was attested or inspected, so nothing reruns. Inspect it again and record the section.

Each kept result goes to `implementation/verification/ledger/<section>.json` in the unit, bound to the digest of the completion record it re-verified; a copy of the one it replaces goes to `history/` before anything runs. The folder's `.gitignore`, which holds only `*`, keeps these records out of commits and out of other units' snapshots; a rerun refuses one that holds anything else. Re-verification never writes section receipts, journey receipts or completion records, so it never invalidates a section. The output lists each section's outcome, checks and record path, then the unit's refreshed requirement rows. It exits 0 only when every rerun passed, or when nothing needed one. A default run leaves out sections the ledger asks you to repair, and its next action then names them. A selected section whose evidence cannot be read, or whose record path cannot be written, stops it before anything runs.

## Resume a project

The [project skill](../skills/project/SKILL.md) and the nicodeen route resume a project with its ledger: they follow its `next_action`, which reruns stale units and finds the cause of failing checks before it continues the unit it names.

## Limits

- Direct and state-first units read `untracked`: their evidence covers the whole tree, not each requirement. Check them with their own status; they count toward completion once their own final suite passed.
- Compatibility pairs and red runs are not rerun; only the completion receipt's command and recorded journeys are.
- Taking a later record's hash assumes the unit's integration suite runs each section's captured check, as a targeted subset of it. A section whose check runs outside that suite can read `verified` after a later section edits its files; rerun it with `project-reverify --section`.
- A unit built detached (`--implementation-root`) keeps its records in that root, which its planning folder does not name, so the ledger reads it `planning`: check it with its detached status.
- A unit's verification time allowance does not apply to re-verification: each check gets `--timeout`.
- Captured runs save their start and finish to the microsecond. Evidence given by hand, and section marks of state-first units, save whole seconds, so a run proves them only once their second is over.
- Outside Git, that `.gitignore` does not apply: a re-verification record changes other units' snapshots of a shared tree, so capture again any receipt they took before it.
