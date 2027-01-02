# Lessons for scripts/forge

## Path checks changed in Python 3.13 and 3.14
id: python-path-checks
level: SHOULD
paths: scripts/forge/**
applies_when: checking paths that may be links, loops or unreadable
retire_when: the helper requires Python 3.14 or later

From Python 3.14, `Path.is_file`, `is_dir` and `is_symlink` return False on any
OSError, so an unreadable path looks absent; `exists` and `is_file` call a link
that loops absent on every Python. Use `storage.resolve_path` for a path the user
passes and `storage.looked_up` before an absent record decides anything: both raise
the system's error, also below a link that loops, which Windows reads as missing.
`storage.has_record` refuses a dangling link, a folder or a pipe there as well.
Use `storage.real_path` for a path read from saved records, so that `status` keeps
reading the run. Before 3.13, `Path.resolve` raises RuntimeError on a link that loops,
and `resolve(strict=True)` words one differently by version: use `storage.existing_path`.
`Path.glob` and `os.walk` take a folder they cannot list for an empty one: use
`storage.entries` or `storage.walk`, and `storage.listed` before a walk of the target.
Git passes over such a folder too and exits 0: `ls-files --others` only warns, `status`,
`diff` and `add` miss changes to the files it tracks there, `diff BASE` a file added since,
and a closed submodule gets no word. Before trusting their silence, call
`git_listing.refuse_unseen` for `status` and `git_listing.untracked` for `add` or `diff`,
from the top unless `--relative`. A listing of your own takes `git_listing.C_LOCALE`, then
`refuse_unopened` for its stderr and `look_up_entry` for each tracked name and submodule's
`.git`; `status`, `diff` and `add` keep the user's locale, for their clean filters.
Compare two paths for one file with `storage.same_file`: macOS keeps the letter case given.
`storage.looked_up` follows a final link; `look_up_entry` does not, since a link Git
tracks is the entry, even one that loops.
Run such tests on 3.12 and on 3.14 or later: the mutation gate's copy builds its own
environment with uv's default Python.

## Tell which text belongs to what with the shared Markdown reader
paths: scripts/forge/**
applies_when: deciding which heading, list item or requirement a line of a brief or plan belongs to
retire_when: briefs and plans stop being free Markdown

`markdown.markdown_lines` gives each line's block, quotes and list items; a second reader misread
fences in lists, quotes and tables. People also write compact Markdown, where `Later:` right under a
list is no part of its last item. Reviews find such shapes one at a time: instead, write documents in
every combination of common styles, apply edits that must show and edits that must not, and count.
`test_every_common_style_shows_what_changed_and_nothing_else` keeps a small version.

## On macOS a refused group signal does not mean a process is running
paths: scripts/forge/**
applies_when: stopping a process group or asking whether one is gone
retire_when: macOS answers ESRCH for a group whose processes have all ended

`os.killpg` answers EPERM, not ESRCH, while every process in the group has ended but one is not
reaped yet, which can take a busy Mac a while. Reap your own child first, then ask again with signal 0
for a moment before calling it a failure, as `child_process._terminate` does. A test can hold that
state still: a helper outside the group that is slow to reap the child it put there.

## Place every other section's work before asking what one changed
paths: scripts/forge/checks/own_change.py, scripts/forge/checks/before_runs.py, scripts/forge/changes/merged_upstream.py
applies_when: telling from Git which commits, files or flags are a section's or a branch's own
retire_when: commits name the section they belong to

Judging commits one by one, by their records or the files they hold, failed with formatters, squashes,
records committed apart, sections recorded again and edits of other people. First find where each recorded
section's files came in, then take what is left, and refuse where one cannot be placed. Reviews find such
histories one at a time: play random ones whose truth is known, and count the wrong answers. Keep lines that
read the same far apart in them, since Git pairs such lines up within one hunk.
