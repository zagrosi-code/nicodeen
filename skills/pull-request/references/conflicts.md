# Merge a branch and settle its conflicts

A clash is two people wanting something of the same lines. The aim is a result that does what both wanted, not a file
without markers. A line that gets lost here shows up nowhere: no conflict, no diff that anyone reads, and often no
failing test.

## Before you merge

```bash
python3 "{plugin_root}/scripts/zagrosi_skills.py" --pretty pr conflicts --target-dir "{target_dir}" --base origin/main
```

It changes nothing. For each clash it shows what stood there before, what each side made of it and the commits that
did. Under *No clash for Git* stands what merges by itself and still breaks, such as a call to a function that the
other side renamed.

1. **Commit or set aside what is open**, after asking. Bring the base up to date with `git fetch`.
2. **Read why.** Open the commits it names and their pull requests. Say for each clash what either side wanted, in one
   line each.
3. **Merge the way the project does**, `git merge origin/main` unless its rules or the user say rebase.

## Settle each clash

- Write the version that does both. A guard that one side added stays, a rename goes through to the lines the other
  side wrote, and a line that one side deleted on purpose stays away.
- If both can't hold, such as two prices or two behaviors for one button, stop and ask the user, with both versions
  and who wrote them. Never pick one quietly.
- Never take one side for a whole file with `--ours`, `--theirs` or `git checkout`, unless a tool writes that file.
  Such files, like lock files, are made anew with their tool once the rest is settled.
- Two migrations with the same number: the one that has run anywhere keeps it, and the other gets the next.
- Change nothing else on the way. If it becomes a mess, `git merge --abort` or `git rebase --abort` brings back the
  start.

## Check before you commit

Add the files and run `pr conflicts --target-dir "{target_dir}"` again, without `--base`. It counts the lines both
sides wrote and names each one that is missing:

| It says | Do |
|---|---|
| `gone` | Put the line back, or say why neither side needs it now |
| `back, though … had removed it` | Take it out again, unless the other side still uses it |
| `stands 2 times` | Keep one |
| `1 } missing`, `1 { too many` | Read where both functions end; Git shares one brace between them |
| `written in the merge, on neither side` | Fine if you wrote it to join both; the user should hear of it |
| `Put together by hand` | Read the line once more |
| `uses`, `calls` or `imports` something the other side changed | Change that line to what is there now |

Then run the tests that both sides came with, not only yours. Commit, and name in the message what you chose where both
could not stay. Push only as far as the user asked.

## Rebase, cherry-pick, and merges that are done

- **Rebase and cherry-pick:** run it at every stop, before `git rebase --continue`. Once a rebase is through, hold the
  whole branch against where it stood with `--before ORIG_HEAD`, or its old commit from `git reflog`. A rebased branch needs a
  force push: ask first, and use `--force-with-lease`.
- **A merge from last week:** `--commit MERGE` checks it. Use it when something that worked is gone since.
- **Several agents' branches:** merge them one at a time, with this check and the tests after each. The second branch
  has never seen the first.
