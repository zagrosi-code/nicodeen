---
name: nicodeen
description: Take a software request through the appropriate nicodeen workflow, from a brief or existing plan to verified code. Use when asked to build a feature, fix a bug, change code across files, or resume a nicodeen workflow. Not for typo fixes, one-line edits or questions about code.
allowed-tools:
  - Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/zagrosi_skills.py" team status *)
  - Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/zagrosi_skills.py" status *)
  - Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/zagrosi_skills.py" next-section *)
  - Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/zagrosi_skills.py" team status *)
  - Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/zagrosi_skills.py" status *)
  - Bash(python "${CLAUDE_PLUGIN_ROOT}/scripts/zagrosi_skills.py" next-section *)
  - Bash(py -3 "${CLAUDE_PLUGIN_ROOT}/scripts/zagrosi_skills.py" team status *)
  - Bash(py -3 "${CLAUDE_PLUGIN_ROOT}/scripts/zagrosi_skills.py" status *)
  - Bash(py -3 "${CLAUDE_PLUGIN_ROOT}/scripts/zagrosi_skills.py" next-section *)
---

# nicodeen

For help or standalone review, route straight to the matching read-only skill below. For a Git target, run
nicodeen’s `team status --target-dir "{target_dir}"` before work or resume and, unless it reports
`unconfigured`, follow [team coordination](references/collaboration.md), reusing one task across phases and
delegated agents.

Resolve `plugin_root` to an absolute path: the plugin folder two levels above this skill's, holding
`scripts/zagrosi_skills.py`, never the target repo. Claude Code fills it in here: `${CLAUDE_PLUGIN_ROOT}`. If
that is still literal text, derive the path; no such shell variable exists. Without `scripts/zagrosi_skills.py`
there, stop; ask the user to install nicodeen: https://github.com/zagrosi-code/nicodeen#install. Run the helper,
returned argv included, as `python3 "{plugin_root}/scripts/zagrosi_skills.py"` (Python 3.11+, `python` or
`py -3` on Windows), the form host pre-approvals match. Under `run_workflow.py`, use its supplied Python.

Choose the shortest route that completes the user's request. Inspect repository instructions, the working tree,
relevant callers/tests, and any existing nicodeen artifacts before creating new ones. Preserve unrelated work.

## Route once

| Starting point | Load |
|---|---|
| Help, examples or a question about available workflows | [Help](../help/SKILL.md), without starting work |
| Review an existing PR or diff without changes | [Review](../review/SKILL.md) |
| Several independent products or planning units | [Project](../project/SKILL.md), then each ready unit; resume from its ledger, below |
| Bug, failing test, crash or regression whose cause is unknown, or an unresolved `debug` case in `status` | [Debug](../debug/SKILL.md); it fixes through Plan and Implement, tied to a `REQ-*` |
| Feature, bug with a known cause, or coherent change without an admitted plan | At `lean`, the [lean route](references/lean-route.md) first; [Plan](../plan/SKILL.md), then Implement |
| Unfinished or unadmitted plan | [Plan](../plan/SKILL.md); finish its existing contract |
| Admitted plan or interrupted implementation | [Implement](../implement/SKILL.md); resume persisted progress |
| Small change the user routes to Direct, or a Direct `status.json` | [Direct](../implement/references/direct.md); convert in place if it outgrows Direct |
| Design, redesign or critique a page, screen or design system | [Design](../design/SKILL.md); several screens go through Plan |
| Simplify a repository or remove accumulated bad code, with no new feature, bug fix or intended behavior change | [Cleanup](../cleanup/SKILL.md) |
| Test a running project or a change as its users would | [User test](../usertest/SKILL.md) |
| Take back what an agent changed, or find lost files | [Undo](../undo/SKILL.md) |
| Block risky commands, or require passing tests before the agent stops | [Guardrails](../guardrails/SKILL.md) |

Load a phase by invoking its skill, such as `nicodeen:plan`, where the host supports it; otherwise read and
follow its `SKILL.md`.

Resume a project with `status --path "{project_dir}"`, the folder holding its `project-manifest.md`. Its ledger
gives each `REQ-*` its unit, state and evidence; follow the `next_action` each call returns, which takes failing
and stale evidence first, after any changed requirement. `project-reverify` first lists a unit's recorded checks:
approve only test commands the unit's plan or journeys name, asking the user about any other, by running its
`next_command` with a host timeout above `--timeout` times its checks, or in the background. Debug a failing rerun
in that unit's folder.

For a small change, keep one compact section; do not split it into a project. Use `lean` unless the user
requests `standard`/`deep` or material risk warrants more investigation, and briefly explain any depth change.
Every depth preserves the same behavior, ownership, and verification obligations.
[State-first](../implement/references/state-first.md) lean is opt-in: use it only when the user asks or a
state-first `status.json` exists. [Direct](../implement/references/direct.md) is opt-in too. When a change meets
all its criteria (a Git work tree; about 100 changed lines or fewer, no binary files; none of its risk triggers,
such as a public contract, schema, migration, auth or payments; one owner), say so in one line, naming each, and
keep the default route unless the user opts in.

An implementation request authorizes planning and implementation; continue without asking again at each phase. A
plan, audit, or review-only request stops at that deliverable. Ask only about unresolved decisions that
materially affect the result. Existing user authorization governs commits and publication.

## Quality and review

Apply the shared [engineering standard](../implement/references/engineering.md) throughout. Repair bad code on
the task's execution path, with before/after behavioral checks. Before delivery, review the changed code and
relevant callers once for unnecessary complexity and regressions, and record broader debt separately.

When the user requests multiple providers/models, or another provider's perspective addresses a concrete risk,
use [provider reviews](references/providers.md) with one primary writer. Never substitute another provider/model
silently or treat reviewer agreement as proof that tests pass. Run delegated agents on the
[model tier](references/providers.md) their role sets. Use `route-model` before delegating when preferences,
risk or model availability affect the choice ([examples](../../docs/routing.md)), and report the selected and
observed models separately.

| Need | Use |
|---|---|
| A PR that delivers part of a larger plan | [Section groups](../../docs/section-groups.md) |
| Stacked PRs or environment handoffs | [Delivery status](../../docs/delivery.md), citing each outcome |
| Reporting effort | [Build measurements](../../docs/build-measurements.md), naming missing observations |
| Binding a finished compact plan's evidence to its PR | [Attestations](../../docs/attestations.md) |

Finish with the result, actual verification, remaining limitations, and the saved artifact location. Name
runnable user-facing changes no user test exercised. Distinguish code completion, PR/CI state, and deployment.
