# Track a project's requirements

A project splits a brief into units, and one unit owns each `REQ-*`. In a long build the brief changes and later units edit files earlier ones were checked against. The project ledger says what still holds in the checkout of the project folder.

## Read the ledger

Run `status` on the folder of `project-manifest.md`:

```bash
python3 scripts/zagrosi_skills.py status --path planning/shop --pretty
```

Follow `next_action`, with its `next_command` if any. Without `--pretty`, the JSON has `mode: "project"` and a `ledger`:

- `requirements`: each `REQ-*` in unit order, then source IDs no unit owns, with `unit`, `state` and the `sections` that name it: status and, once recorded, time, commit and receipt.
- `units`: state, requirements, dependencies, helper `commands` and, if unplanned, its `plan_command`.
- `summary`: requirements by state. `findings`: problems in the manifest.

Status writes nothing. A folder with a plan of its own keeps its usual status.

## States

A unit is `missing` (no spec), `unplanned`, `planning`, `building` (from implement setup on), `finishing` (every section recorded), `done`, `untracked` (Direct or state-first) or `unreadable`. It is `done` once its recorded whole-change review covers each deferred section review, and one checkout holds a record of every section and a passing integration run that started after the evidence each cites, or ran on the same tree, as a last section's `--integration` capture does.

A requirement takes the first state that applies. Before its unit is building, that is `changed`, else its unit's, or `unplanned` for a `missing` one. One no section names is `uncovered`, and a source ID without a unit `unowned`.

| State | Meaning |
|---|---|
| `changed` | The brief no longer says what its unit was specified or planned from: [settle it](#changed-requirements). |
| `failing` | Its last re-verification failed or timed out; `reverification` names the checks and the `record` of their output. |
| `invalid` | Its record no longer validates; `changed_contract` names what differs. Build what that touches and record the section again. |
| `blocked` | A blocked or disputed section waits for the user's ruling. |
| `pending` | Completion checks must be retried. |
| `in-progress` | A section, or an earlier one it follows, is not recorded. |
| `stale` | Files its evidence hashed changed; `stale_files` names them. If they are `gone`, record it again. |
| `unchecked` | Its record hashed no files. Record it again with `--file` for each file it rests on. |
| `verified` | Every section's evidence still matches. |

## Changed requirements

Project postflight saves the brief's wording of each requirement, and the text none covers, in `.zagrosi-project/brief.json`: commit it with the project. When the brief changes, status shows:

- `change` on the requirement: a `code`, what it `was` and is `now`, and the brief's lines. `affects` lists its sections' files and tests and the units after its own.
- `brief_changes`: the same for text no requirement covers, by heading.

A change stays open, and postflight fails, until you settle it by its code:

1. Update the unit's spec. For text no requirement covers, ask the user which requirements it touches and update their specs. New work first gets its own requirement, in the manifest and a unit's spec.
2. Run `next_command`: `project-settle` with `--respecified`, plus `--touches REQ-…` for each requirement such text touches. It refuses while a spec is unchanged.
3. Rework each unit that had a plan. The requirement stays `changed` until the sections that name it change. For a Direct or state-first unit, settle it again once it has a new plan or failing check and its final suite passes.

A requirement the brief dropped is not settled: as the user says, restore it, or drop it from the manifest and its unit, then run that unit's final suite again. A unit left without requirements goes too. If the user, never an agent, rules that nothing need change, settle with `--same-meaning "<their words>"` instead.

Moving text under another heading, caption or list item is a change, as is reordering numbered steps. Any other order, line breaks, numbering, ticks, bold and code marks are not. The next passing postflight saves requirements added later, or an older project's.

## Stale evidence

A section's evidence is the files its record hashed: its owned paths and any `--file` or `--test-file`. It is `stale` once one no longer matches the latest of:

- its own record;
- for a section with a captured check and no journeys, a later record in the unit that hashed the same path, once the unit's captured integration run tested it;
- its latest passing re-verification.

So a later section or Finish fix that edits a file without hashing it leaves an earlier section `stale`. Recording the later one with `--file` avoids that, unless the earlier one owns the whole folder. An unreadable path, or a folder or link in place of a re-verification record, also reads `stale`, with an error: repair it.

## Next action

`next_action` takes the first that applies:

1. Repair the manifest or session record.
2. Settle what changed in the brief, requirements first.
3. Rework a started unit for a settled change.
4. Find why a re-verification failed, with the [debug skill](../skills/debug/SKILL.md) in the unit's folder.
5. Re-verify a `done` unit whose evidence changed; repair or record again what no rerun can settle.
6. Build again a section whose spec changed; record again one whose record no longer validates.
7. Ask the user to rule on blocked or disputed sections.
8. Run project postflight for requirements that joined, left or changed units since the last.
9. Write, plan or continue the first unit not done.
10. Cover a requirement no section names, then give one without a unit an owner.

When none applies, the project is complete. Direct and state-first units count once their final suite passed (`finished`), though their records prove the tree, not each requirement. An open debug case in the project folder leads.

## Re-verify a unit

`project-reverify` reruns, in this checkout, the captured command and journeys of a unit's failing and stale sections, or of those you name with `--section`.

```bash
python3 scripts/zagrosi_skills.py project-reverify --planning-dir planning/shop --unit 01-auth
```

Records are editable files, so the first call runs nothing. It lists the checks as they will run here, full paths included, why each section reruns, and a `next_command` that approves exactly these by digest (`reverify-approval-needed`, exit 1). Run it once each check is a test command the unit's plan or journeys name and this checkout has its dependencies. Give it a host timeout above `--timeout` (540 seconds by default) times its checks, or run it in the background.

| Outcome | What happens |
|---|---|
| `passed` | The files' hashes become the section's evidence: `verified` until the next edit. |
| `failed`, `timed_out` | Its requirements read `failing` until a rerun passes or it is recorded again. |
| `changed` | Its evidence, or that of a section sharing its checks, moved during the run. Nothing is kept: rerun, or record it again if a check writes those files. |
| `no_verdict` | A check never ran, such as exit 127. Nothing is kept. |
| `manual` | Attested or inspected evidence: inspect and record it again. |

Each result goes to `implementation/verification/ledger/<section>.json` in the unit, which Git ignores, so it counts only here, and the one it replaces to `history/`. Section records and receipts never change. It exits 0 when every rerun passed or none was needed.

## Limits

- Compatibility pairs and red runs are not rerun.
- Files Git converts or leaves out read `stale` in another checkout: re-verify there.
- A target outside the project folder's checkout is read there while it exists.
- Where only the files show where a target went, as in a copy without Git, a changed one counts as `gone`.
- A unit's own status never reads re-verification. It goes on in [another checkout](../skills/implement/references/verification.md#another-checkout).
- A section whose check the unit's integration suite lacks can stay `verified` once a later one edits its files: rerun it with `--section`.
- A unit built detached (`--implementation-root`) reads `planning`: use its detached status.
- Evidence given by hand saves whole seconds: only a run a second later proves it.
- Outside Git, re-verification records change other units' snapshots of a shared tree: capture those units' receipts again.
