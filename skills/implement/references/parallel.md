# Build one plan with several agents at once

For a request such as “build this plan with four agents at once”. You coordinate. nicodeen hands each ready section
to an agent in a worktree of its own, holds what the agent says against its files and recorded runs, merges what
holds into your branch, and records it there. The [guide](https://zagrosi-code-nicodeen.docs7.io/parallel) is for the user.

`plugin_root` is the one the loaded nicodeen skill resolved.

## Before you start

- The plan is admitted. For a project of several, `--project-dir` in place of `--planning-dir` takes its ready units together.
- The user's changes are committed: workers start from `HEAD`. The plan itself need not be.
- You are on the branch that the work should land on, not on `main`: each section becomes a merge commit there.
- See what can go on at once, and whether it pays:

```bash
python3 "{plugin_root}/scripts/zagrosi_skills.py" parallel plan --planning-dir "{planning_dir}" --target-dir "{target_dir}" --workers 4 --pretty
```

Where it does not pay, say so and build one section after the other, unless the user wants it anyway. Each worker is
a session of its own on the user's account. Start as many as the user named, on the hosts and models they named.

## Build

```bash
python3 "{plugin_root}/scripts/zagrosi_skills.py" parallel run --planning-dir "{planning_dir}" --target-dir "{target_dir}" --workers 4 --pretty
```

Workers run on your own host. `--host claude --host codex` lets both take turns, and `--model codex=NAME` picks a
model. Later calls remember all of it. The command works until everything is in or something has to be decided, which
can take an hour:

- In Claude Code, run it in the background and wait for the notice that it ended.
- In Codex, ask for approval to run it outside the sandbox: it writes beside the project and in `.git`, and starts
  agents that need the network. Add `--wait 8`, and run it again until it is done.

The agents go on between two calls. After a compaction, a restart or a command that was killed, the same command goes
on where it was, and `parallel status` shows the picture at any time. Meanwhile edit, commit and record nothing in
this checkout, and leave the workers' folders alone.

## Decide

The command ends with exit code 1 and names what is yours to decide, each with the commands that settle it. The other
sections go on. Settle these, then run it again.

| It says | What to do |
|---|---|
| It changed a file that its section does not name | Read that change. Small and needed: accept it with the reason. A file that every section adds a line to: let them all write it. Else send it back, and say what to do instead |
| It asks something | Answer from the spec, the architecture and the code. Ask the user only where the answer changes what they get |
| It went back twice, and still something is open | Read its change and its words. Say what to do, or give it to a new agent. A plan that is wrong is yours to [amend](verification.md); the worker then gets the new one |
| The depth of its plan asks for a review | Have a [fresh reviewer](../../nicodeen/references/providers.md) read the change. Send findings back with `parallel resume --section NAME --say TEXT`, else bring it in with `parallel merge`, the review's status, artifact and model |
| Its host is at a limit | The user chooses: wait for the limit to end, or take another host |
| No sign of life | Look into its folder: a long test run is no fault. Else stop it with `parallel stop --section NAME`, and run again |
| It could not start | Repair the cause: commit changes, name the install command with `--setup`, or list a file that Git ignores and the checks need in `.worktreeinclude` |
| Its host did not allow it something | If the section needs it, allow it with the command shown. For every worker, add it to `parallel run --host claude` after `--`, as in `-- --allowedTools "Bash(npx prisma *)"` |

Accept nothing only to get on. Never edit a worker's files, or merge or record its section by hand.

## Agents that you or the user start

For a host that cannot run alone, or a user who wants to watch: `parallel start` makes the worktrees, and prints one
sentence for a subagent and one line for a terminal for each. Give each subagent its sentence, word for word, all in one message. In
Claude Code the user first types the `/add-dir` line that it prints. Once they report:

```bash
python3 "{plugin_root}/scripts/zagrosi_skills.py" parallel merge --planning-dir "{planning_dir}" --target-dir "{target_dir}" --pretty
```

It brings in what holds and says what is open in the rest. `parallel resume` gives one the words to go on, and
`parallel start` hands out the next. nicodeen cannot see such an agent end: if one is gone without a report, say so
with `parallel stop --section NAME`.

## Finish

Once everything is in, the answer names the check of the whole plan. Go on with *Finish* in the
[implement skill](../SKILL.md): that check, the whole-change review, which also covers sections recorded as `deferred`,
and postflight. `parallel clean` removes worktrees that are left, and keeps each that holds something found nowhere else.
To build the rest yourself, free it first with `parallel stop --give-up`, or one of them with
`parallel stop --give-up --section NAME`. A worktree stays while it holds work.

Tell the user what came in, which claims were false, what you accepted and why, and what it took: time, tokens and cost
are in the first line of `parallel status`.
