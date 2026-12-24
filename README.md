# nicodeen: Claude Code and Codex plugin for TDD and spec-driven development

[![Release](https://img.shields.io/github/v/release/zagrosi-code/nicodeen)](docs/releases.md)
[![Validate](https://github.com/zagrosi-code/nicodeen/actions/workflows/validate.yml/badge.svg)](https://github.com/zagrosi-code/nicodeen/actions/workflows/validate.yml)
[![npm](https://img.shields.io/npm/v/nicodeen)](https://www.npmjs.com/package/nicodeen)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<p>
<picture>
  <source media="(max-width: 600px)" srcset="assets/readme-hero-mobile.svg" />
  <img src="assets/readme-hero.svg" alt="nicodeen: pixel wordmark whose cursor is a lit cigarette. Highly habit-forming. Runs in Codex, Claude Code and more." width="100%" />
</picture>
</p>

**Highly habit-forming.** Say “use nicodeen to …” and your coding agent takes the task from
brief to tested, reviewed change. nicodeen plans, builds test-first, reviews and debugs, tries
your app as its users would, undoes changes, blocks dangerous commands and gets
pull requests ready. It works in Claude Code, Codex and
[eight other coding CLIs](docs/provider-workflows.md).

[Install](#install) · [Guides](https://zagrosi-code-nicodeen.docs7.io/) · [Prompts to copy](https://zagrosi-code-nicodeen.docs7.io/prompts) · [For agents](#for-agents)

## Say what you need

| Use nicodeen to… | You get | Skill |
|---|---|---|
| add CSV export to the reports page | A plan, tests written first, the code, a fresh review | [`nicodeen`](https://zagrosi-code-nicodeen.docs7.io/build) |
| find out why this test fails | The cause, reproduced, before any fix | [`debug`](https://zagrosi-code-nicodeen.docs7.io/debug) |
| review this pull request | What breaks, and the caller it breaks; no edits | [`review`](https://zagrosi-code-nicodeen.docs7.io/review) |
| write the tests my cart is missing | The lines no test guards, then those tests | [`write-tests`](https://zagrosi-code-nicodeen.docs7.io/write-tests) |
| undo your last turn | Your files back, once undo is on | [`undo`](https://zagrosi-code-nicodeen.docs7.io/undo) |
| keep agents from losing my files | Risky commands refused, each turn saved, no “done” while tests fail | [`guardrails`](https://zagrosi-code-nicodeen.docs7.io/guardrails) |
| try this app as a new customer | Where people get stuck; confirmed bugs fixed | [`user-testing`](https://zagrosi-code-nicodeen.docs7.io/user-testing) |
| check this app is safe to launch | Every way in, tried as a stranger | [`security-check`](https://zagrosi-code-nicodeen.docs7.io/security-check) |
| design our landing page | A page that tells your story, checked in a browser | [`design`](https://zagrosi-code-nicodeen.docs7.io/design) |
| clean up after the last change | Less code, same behavior | [`cleanup`](https://zagrosi-code-nicodeen.docs7.io/cleanup) |
| get this branch ready for review | An honest description, conflicts settled, comments answered | [`pull-request`](https://zagrosi-code-nicodeen.docs7.io/pull-request) |
| explain this change | Plain words, with the lines that prove them | [`explain-code`](https://zagrosi-code-nicodeen.docs7.io/explain-code) |
| check CLAUDE.md matches the code | False commands, paths and rules, corrected | [`agents-md`](https://zagrosi-code-nicodeen.docs7.io/agents-md) |
| split this PRD into parts | Ordered specs that trace every requirement | [`project`](https://zagrosi-code-nicodeen.docs7.io/large-projects) |
| keep building tonight without questions | Progress, and one page of results and questions | [`nicodeen`](https://zagrosi-code-nicodeen.docs7.io/overnight) |
| carry on where we left off | The saved plan or note, in any session | [`nicodeen`](https://zagrosi-code-nicodeen.docs7.io/resume) |

Prefer commands? Type `/nicodeen:review` in Claude Code, `$nicodeen:review` in Codex.

## Install

Tell your agent:

```text
Read https://zagrosi-code-nicodeen.docs7.io/agents.md and install nicodeen for me.
```

Or run the commands, then start a fresh session. Needs Python 3.11+.

```bash
# Claude Code 2.1.292 or newer
claude plugin install nicodeen --marketplace zagrosi-code/nicodeen
```

```bash
# Codex
codex plugin marketplace add zagrosi-code/nicodeen
codex plugin add nicodeen@zagrosi
```

```bash
# Gemini CLI
gemini extensions install https://github.com/zagrosi-code/nicodeen
gemini --include-directories ~/.gemini/extensions/nicodeen
```

For VS Code, Cursor, Copilot, Windows and others, see
[where it works](https://zagrosi-code-nicodeen.docs7.io/where-it-works), or run
`npx skills add zagrosi-code/nicodeen`. [Updates](https://zagrosi-code-nicodeen.docs7.io/update)
can run daily. [Coming from Forge?](docs/upgrading.md)

## What it catches

In a [first task](examples/first-task/README.md), a one-line fix passed
the 4 starter tests and 21 sealed ones, hidden from the builder. The
fresh review still broke it, with an object posing as text. After the fix:

> **Proof map:** 100% proven · 2 proven · 0 weak · 0 unproven of 2 changed code lines · 0 surviving mutants. Coverage: captured.

[Evaluations](examples/evals/README.md#session-break-protocol) include runs where it lost. Skip it
for one-line fixes.

## How it works

<p>
<picture>
  <source media="(max-width: 600px)" srcset="assets/readme-workflow-mobile.svg" />
  <img src="assets/readme-workflow.svg" alt="Five phases, one row each: project, plan, implement, user test, cleanup." width="100%" />
</picture>
</p>

- **Plans** name requirements, owned files and the tests that prove them.
- **Builds** go test-first. For proof, add [sealed tests, a mutation gate](https://zagrosi-code-nicodeen.docs7.io/verification),
  [attestations](docs/attestations.md) and a [page for whoever approves](docs/review-packet.md).
- **Depth** is `lean` unless you ask for `standard`, `deep` or, for small changes,
  [Direct](skills/implement/references/direct.md). Checks never weaken.
- **Other models** can review: “independent Codex and Claude reviews, one writer”
  ([setup](https://zagrosi-code-nicodeen.docs7.io/models)).
- **Teams** share plans and reserve work with [one committed file](https://zagrosi-code-nicodeen.docs7.io/team).

## For agents

Read [agents.md](https://zagrosi-code-nicodeen.docs7.io/agents.md): install steps, which skill fits,
what needs your user's yes. Add `.md` to any guide's address for plain text;
[llms.txt](https://zagrosi-code-nicodeen.docs7.io/llms.txt) lists them.

## Privacy and data

nicodeen has no telemetry, accounts or servers; its helper is a standard-library
Python script on your machine. [Every file and network call](https://zagrosi-code-nicodeen.docs7.io/files-and-privacy).

- **Local:** plans, records, notes and undo copies stay in your project and its `.git`.
- **Teams (opt-in):** after you join, commands fetch `refs/heads/nicodeen/team` from your
  remote, and team updates push [what teammates see](docs/collaboration.md#what-teammates-see).
- **Reviews (opt-in):** `provider-review` sends up to 256 KiB to the CLI or model server you
  choose. Custom `--adapter` programs run with your permissions. Keep credentials out of
  packets.
- **Design:** checks open your page in a hidden browser with an empty profile;
  `design type` loads Google Fonts; `design pictures` uses your Codex CLI.
- **Permissions:** skills pre-approve only `status`, `next-section` and `team status`,
  which never push, run checks or call models; other commands keep your host's prompt.

[Get help](https://github.com/zagrosi-code/nicodeen/issues) · [Contribute](AGENTS.md) · [MIT License](LICENSE) · [Attribution](NOTICE.md)

PARODY WARNING: highly habit-forming. Contains code, not tobacco.

nicodeen is parody branding for a software plugin. It is not affiliated with, and does not sell or promote, tobacco or nicotine products.
