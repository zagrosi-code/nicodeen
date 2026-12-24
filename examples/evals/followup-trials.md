# Can someone else change it?

This compares two working versions of one request by what comes next. Two fresh editors get the same small
follow-up, and a person judges their patches without knowing whose version each started from. Run each stage from this
repository, with one trial folder for all of them: `python3 tools/followup_trials.py STAGE --target-dir WORKTREE
--trial-dir FOLDER`, followed by what the step names.

You need two worktrees, a follow-up that nobody knows yet, and two checks you trust, as scripts outside both
worktrees, named by absolute path. The first shows what works today. The second must fail on both versions and pass
once the follow-up is done. Exit code 0 counts as a pass and 1 as a failure. Python also ends with 1 when a script
can't start, so run both by hand first. Any other code stops the trial. The checks run in copies that can use the
packages installed in the worktree.

The trial folder holds copies of the source, the patches and who wrote what. Keep it private and out of both editors'
sight, and delete it after the review.

1. For each worktree, run `freeze --candidate author1 --command '["python3","/tmp/original.py"]'`, changing only the
   author's ID.
2. Run `reveal --candidate author1 --agent editor1 --task "Support a missing label" --command
   '["python3","/tmp/followup.py"]'`, and at once start a fresh agent with only that task and that worktree: not the
   author, the other version, the checks or what was said before. Do the same for the other version with another
   fresh editor, and the same tools, model and time. The ID records whom you assigned. It can't prove a fresh context.
3. When an editor hands over, run `measure --candidate author1` for that worktree. It gives the time since `reveal`, the
   files and lines touched, the lines repeated, and the result of both checks. Editors may add tests, but not change
   those that exist. A changed check, an unchanged version or a change that a text patch can't show stops it.
4. Run `compare`, look for details that give an author away, and show a person only `blind/A.diff` and
   `blind/B.diff`. Ask which change they would rather maintain, and why. Record the answer with `judge --preference A`,
   `B` or `tie`. That names the authors and closes the vote.

A version whose first check fails has lost, whatever the person prefers. Repeat it with several tasks: one editor's
speed, one count of repeated lines or one vote shows little.
