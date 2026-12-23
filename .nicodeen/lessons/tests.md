# Lessons for tests

## Your computer's settings hide failures that the runners show
paths: tests/**
applies_when: running new tests that use Git, compile Python or compare times, before pushing them
retire_when: the suite sets Git's configuration and Python's bytecode setting itself

A global Git identity, commit signing and `PYTHONDONTWRITEBYTECODE` made eleven tests pass here that failed on
GitHub. Run new ones with `env -u PYTHONDONTWRITEBYTECODE GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1`.
Records are dated to the second: two made on a fast runner tie, so compare when their runs ended too.
