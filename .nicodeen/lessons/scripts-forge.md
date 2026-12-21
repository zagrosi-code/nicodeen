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
`git ls-files --others` only warns about such a folder, naming it from the top of
the work tree, and exits 0. It opens a folder whose files alone it ignores, never
one it ignores whole. An ignore line to suggest starts with `/` and escapes `\ [ ] * ?`:
otherwise it matches at every depth, or reads as a comment or a negation.
Git writes a line break in a name as is and cuts a warning past 4096 bytes: count its
warnings, and show one it cannot parse with `!r`, so a name starts no line of its own.
Compare two paths for one file with `storage.same_file`: macOS keeps the letter case given.
`storage.looked_up` follows a final link: for an entry a listing names, such as a link
Git tracks, `os.lstat` it, since a loop there is the entry, not an error. Windows
refuses a name holding a line break with EINVAL, so nothing is there.
Run such tests on 3.12 and on 3.14 or later: the mutation gate's copy builds its own
environment with uv's default Python.
