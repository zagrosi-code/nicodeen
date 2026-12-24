"""The guard hook: rules that stop a dangerous command before an agent runs it.

Start with `guardrails`, which decides each call. `guard_shell` reads the command line and `guard_data` judges
commands that wipe data.
"""
