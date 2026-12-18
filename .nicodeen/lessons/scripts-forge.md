# Lessons for scripts/forge

## Path checks changed in Python 3.13 and 3.14
id: python-path-checks
level: SHOULD
paths: scripts/forge/**
applies_when: checking paths that may be links, loops or unreadable
retire_when: the helper requires Python 3.14 or later

From Python 3.14, `Path.is_file`, `is_dir` and `is_symlink` return False on any
OSError, so an unreadable path looks absent; use `os.lstat` or `Path.stat` in a
try block when it must be a problem. Before 3.13, `Path.resolve` raises
RuntimeError on a link that loops. Run such tests on 3.12 and on 3.14 or later:
the mutation gate's copy builds its own environment with uv's default Python.
