# Track a project's requirements

A project splits a brief into units, and each `REQ-*` has one owning unit. In a long build the brief changes and later units edit files that earlier units were checked against. The project ledger reads every unit's records and says what still holds.

## Read the ledger

Run `status` on the directory that holds `project-manifest.md`:

```bash
python3 scripts/zagrosi_skills.py status --path planning/shop --pretty
```

Follow `next_action`; `next_command` is its helper call when there is one. Without `--pretty`, the JSON has `mode: "project"` and a `ledger`:

- `requirements`: each `REQ-*` in unit order, then source IDs no unit owns, with `unit`, `state` and the `sections` that name it: status and, once recorded, when, at which commit and with which receipt.
- `units`: state, requirements, dependencies and helper `commands`; an unplanned unit gives its `plan_command`.
- `summary`: requirements counted by state. `findings`: problems in the manifest.

Status writes nothing. A directory with a plan of its own keeps its usual status, which never reads re-verification.

## States

A unit is `missing` (no spec), `unplanned`, `planning`, `building` (from implement setup on), `finishing` (every section recorded), `done`, `untracked` (Direct or state-first) or `unreadable`. It is `done` once its whole-change review is recorded and covers each deferred section review, and a passing integration run started after the evidence each section record cites, or ran on the same tree, as a last section's `--integration` capture does.

A `done` unit can hold requirements whose evidence lapsed. A requirement takes the first state that applies. Before its unit is building, that is `changed`, else what its unit is, or `unplanned` for a `missing` one. One no section names reads `uncovered`, and a source ID without a unit `unowned`.

| State | Meaning |
|---|---|
| `changed` | The brief says something else than its unit was specified or planned from. See [Changed requirements](#changed-requirements). |
| `failing` | Its last re-verification failed or timed out; `reverification` names the checks and the `record` of their output. |
| `invalid` | Its record no longer validates; `changed_contract` names what differs. Build what that touches and record the section again. |
| `blocked` | A blocked or disputed section waits for the user's ruling. |
| `pending` | Completion checks must be retried. |
| `in-progress` | A section, or an earlier one it follows, is not recorded. |
| `stale` | Files its evidence hashed changed; `stale_files` names them. |
| `unchecked` | Its record hashed no files. Record it again with `--file` for each file it rests on. |
| `verified` | Every section's evidence still matches. |

## Changed requirements

Project postflight saves how the brief words each requirement, and the text no requirement covers, in `.zagrosi-project/brief.json`: commit it with the project. When the brief later says something else, status shows:

- `change` on the requirement: a `code`, what it `was` and is `now`, and the brief's lines. `affects` lists the files and tests its sections own and the units after its unit.
- `brief_changes`: the same for text no requirement covers, one change per heading.

A change stays open, and postflight fails, until you settle it by its code:

1. Update the unit's spec. For text no requirement covers, ask the user which requirements it touches and update their specs. New work first gets a requirement of its own, in the manifest and a unit's spec.
2. Run `next_command`: `project-settle` with `--respecified`, plus `--touches REQ-…` for each requirement such text touches. It refuses while a spec is unchanged.
3. Rework each unit that already had a plan. The requirement stays `changed` until the sections that name it change. For a Direct or state-first unit, settle it again once it has a new plan or failing check and its final suite passes.

A requirement the brief dropped is not settled: drop it from the manifest and its unit, or restore it, as the user says. After dropping one, run the unit's final suite again; a unit left without requirements goes too. If the user rules that nothing has to change, settle with `--same-meaning "<their words>"` instead. An agent never makes that ruling.

Moving text under another heading, caption or list item is a change, and so is another order of numbered steps. Any other order, line breaks, numbering, ticks, bold and code marks are not. A requirement added later, like those of an older project, is saved by the next postflight that passes.

## Stale evidence

A section's evidence is the files its record hashed: its owned paths and any `--file` or `--test-file`. It goes `stale` when one of them no longer matches the latest of:

- the section's own record;
- a later record in the unit that hashed the same path, once the unit's captured integration run tested it. This counts only for sections with a captured check and no journeys;
- the section's latest passing re-verification.

So a section can read `stale` after Finish when a later section or a Finish fix edited its file without hashing it. Recording the later section with `--file` avoids that, unless the earlier one owns the whole folder. A path that cannot be read, or a re-verification record path that holds a folder or link, also reads `stale`, with an error: repair the path.

## Next action

`next_action` takes the first that applies:

1. Repair the manifest or the project's session record.
2. Settle what changed in the brief: requirements, then text no requirement covers.
3. Rework a started unit for a settled change; one not started waits its turn.
4. Find why a re-verification failed, with the [debug skill](../skills/debug/SKILL.md) in the unit's folder.
5. Re-verify a `done` unit whose evidence changed, or repair evidence no rerun can settle.
6. Build again a section whose spec changed; record again one whose record no longer validates.
7. Ask the user to rule on a blocked or disputed section.
8. Run project postflight for a requirement that joined, left or changed units since the last one.
9. Write, plan or continue the first unit that is not done.
10. Cover a requirement no section names, then give an owner to one no unit owns.

When none applies, the project is complete. Direct and state-first units count once their own final suite passed (`finished`), though their records prove the tree, not each requirement. An open debug case in the project folder leads.

## Re-verify a unit

`project-reverify` reruns the recorded checks of a unit's failing and stale sections, or of those you name with `--section`: each section's captured command and its recorded journeys.

```bash
python3 scripts/zagrosi_skills.py project-reverify --planning-dir planning/shop --unit 01-auth
```

Records are editable files, so the first call runs nothing. It lists the checks, why each section reruns, and a `next_command` that approves exactly these checks by digest (`reverify-approval-needed`, exit 1). Run it once each check is a test command the unit's plan or journeys name. Give it a host timeout above `--timeout` (540 seconds by default) times its checks, or run it in the background.

| Outcome | What happens |
|---|---|
| `passed` | The files' hashes become the section's evidence: `verified` until the next edit. |
| `failed`, `timed_out` | Its requirements read `failing` until a rerun passes or the section is recorded again. |
| `changed` | Its evidence, or that of a section sharing its checks, moved during the run. Nothing is kept; rerun, or record the section again if a check writes those files. |
| `no_verdict` | A check never ran, such as exit 127. Nothing is kept. |
| `manual` | Attested or inspected evidence: inspect it and record the section again. |

Each result goes to `implementation/verification/ledger/<section>.json` in the unit, which Git ignores, and the one it replaces to `history/`. Re-verification never changes section records or receipts. It exits 0 when every rerun passed or none was needed.

## Limits

- Compatibility pairs and red runs are not rerun.
- A section whose check runs outside the unit's integration suite can read `verified` after a later section edits its files: rerun it with `--section`.
- A unit built detached (`--implementation-root`) reads `planning`: use its detached status.
- Evidence given by hand saves whole seconds, so a run proves it only once that second is over.
- Outside Git, re-verification records change other units' snapshots of a shared tree: capture again any receipt they took before.
