---
name: nicodeen
description: Build a feature or fix a bug end to end, with a plan, tests first, code review and saved progress. Use when asked to build a feature, fix a bug, change code across files, resume saved work, or when the user names nicodeen. Not for typo fixes, one-line edits or questions about code.
license: MIT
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

# Plan, build, test and review a change

“Use nicodeen to …” means this skill: pick the task's route below.

For a Git target, run nicodeen’s `team status --target-dir "{target_dir}"` before work or resume and, unless it
reports `unconfigured`, follow [team coordination](references/collaboration.md), reusing one task across phases
and delegated agents. Read-only routes skip it.

Resolve `plugin_root` to an absolute path: the plugin folder two levels above this skill's, holding
`scripts/zagrosi_skills.py`, never the target repo. Claude Code fills it in here: `${CLAUDE_PLUGIN_ROOT}`. If that
is still literal text, derive the path; no such shell variable exists. Without `scripts/zagrosi_skills.py` there,
use `~/nicodeen`; without that too, stop and ask the user to install nicodeen
(https://github.com/zagrosi-code/nicodeen#install) or to let you
`git clone https://github.com/zagrosi-code/nicodeen ~/nicodeen`. Run the helper, returned argv included, as
`python3 "{plugin_root}/scripts/zagrosi_skills.py"` (Python 3.11+, `python` or `py -3` on Windows), the form host
pre-approvals match. Under `run_workflow.py`, use its supplied Python.

Choose the shortest route that completes the request. Read the repository's instructions, working tree,
callers/tests and nicodeen artifacts first. Preserve unrelated work.

## Route once

| Starting point | Load |
|---|---|
| What nicodeen can do | [Help](../help/SKILL.md) |
| Review an existing PR or diff without changes | [Review](../review/SKILL.md) |
| Several products or planning units | [Project](../project/SKILL.md), then each ready unit |
| Bug, failing test or crash of unknown cause, or an unresolved `debug` case in `status` | [Debug](../debug/SKILL.md); it fixes through Plan and Implement, tied to a `REQ-*` |
| Feature, bug with a known cause, or coherent change without an admitted plan | At `lean`, the [lean route](references/lean-route.md) first; [Plan](../plan/SKILL.md), then Implement |
| Unfinished or unadmitted plan | [Plan](../plan/SKILL.md); finish its existing contract |
| Admitted plan or interrupted implementation | [Implement](../implement/SKILL.md); resume persisted progress |
| Small change the user routes to Direct, or a Direct `status.json` | [Direct](../implement/references/direct.md); convert in place if it outgrows Direct |
| Design, redesign or critique a page, screen or design system | [Design](../design/SKILL.md); several screens go through Plan |
| Simplify code or remove an agent's leftovers, with no new feature, bug fix or intended behavior change | [Cleanup](../cleanup/SKILL.md) |
| Write tests, or find what they miss | [Write tests](../write-tests/SKILL.md) |
| Test a running project as its users would | [User test](../user-testing/SKILL.md) |
| Take back an agent's changes, or find lost files | [Undo](../undo/SKILL.md) |
| Block risky commands, or hold an agent until tests pass | [Guardrails](../guardrails/SKILL.md) |
| Ready a pull request, answer its review, fix its CI | [Pull request](../pull-request/SKILL.md) |
| Check an app's security before launch | [Security check](../security-check/SKILL.md) |
| Explain a codebase or a change | [Explain code](../explain-code/SKILL.md) |
| Fix `AGENTS.md`, `CLAUDE.md` or docs, or keep a rule | [Agent instructions](../agents-md/SKILL.md) |

Load a phase by invoking its skill, such as `nicodeen:plan`, where the host supports it; otherwise follow
its `SKILL.md`.

Resume a project with `status --path "{project_dir}"`, the folder of its `project-manifest.md`. Its ledger
gives each `REQ-*` its unit, state and evidence; follow each call's `next_action`, which takes failing
and stale evidence first, after any changed requirement. `project-reverify` first lists a unit's recorded checks:
approve only test commands the unit's plan or journeys name, asking the user about any other, by running its
`next_command` with a host timeout above `--timeout` times its checks, or in the background. Debug a failing rerun
in that unit's folder.

Keep a small change to one compact section. Use `lean` unless the user requests `standard`/`deep` or material risk
warrants it, and explain a depth change. Every depth keeps the same obligations.
[State-first](../implement/references/state-first.md) lean is opt-in: use it only when the user asks or a
state-first `status.json` exists. [Direct](../implement/references/direct.md) is opt-in too. When a change meets
all its criteria (a Git work tree; about 100 changed lines or fewer, no binary files; none of its risk triggers,
such as a public contract, schema, migration, auth or payments; one owner), say so in one line, naming each, and
keep the default route unless the user opts in.

A request to build covers planning and implementation; don't ask again at each phase. A
plan, audit, or review-only request stops there. Ask only about decisions that
materially affect the result. The user's authorization governs commits and publishing.

## Quality and review

Apply the shared [engineering standard](../implement/references/engineering.md) throughout. Repair bad code on
the task's path, with before/after checks. Before delivery, review the changed code and
its callers once for regressions and needless complexity; record other debt separately.

When the user requests multiple providers/models, or another provider's perspective addresses a concrete risk,
use [provider reviews](references/providers.md) with one primary writer. Never substitute a provider/model
silently or treat reviewer agreement as proof. Run delegated agents on the
[model tier](references/providers.md) their role sets. Use `route-model` before delegating when preferences,
risk or availability affect the choice ([examples](../../docs/routing.md)); report selected and observed models
separately.

| Need | Use |
|---|---|
| A PR that delivers part of a larger plan | [Section groups](../../docs/section-groups.md) |
| Stacked PRs or environment handoffs | [Delivery status](../../docs/delivery.md), citing each outcome |
| Reporting effort | [Build measurements](../../docs/build-measurements.md), naming missing observations |
| Binding a plan's evidence to its PR | [Attestations](../../docs/attestations.md) |

Finish with the result, what was checked, what remains and where it is saved. Name
runnable user-facing changes no user test exercised. Tell code completion, PR/CI state and deployment apart.
