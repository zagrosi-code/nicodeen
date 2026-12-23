# Verify a release from start to finish

Keep a clean checkout of the intended main commit. Run `python3 tools/release_gate.py`. The latest main push on that commit and its final job must pass. A workflow run started by hand only tests a branch.

After the release owner approves publication, add `--create` once. This creates the tag and stable GitHub release, which starts npm publication. If a tag exists, inspect the release and its commit before proceeding. Never replace the tag. Check status independently at any point.

```bash
python3 tools/release_status.py --codex-root "$CODEX_PLUGIN_ROOT" --claude-root "$CLAUDE_PLUGIN_ROOT" --context7 "$CONTEXT7_EXCERPT"
```

Use plugin paths from the two hosts, excluding their parent cache folders. The command only reads. It reports each observation, returns 1 while anything is unverified and lists the outstanding checks in `next`. Omit unavailable inputs and repeat after propagation.

- **Main and GitHub** verify the commit, validation attempt, tag and stable release.
- **npm** verifies the public latest version and records the registry integrity value.
- **Marketplaces** verify each listing on GitHub main points to the plugin and its manifest carries this version. A local marketplace cache can still lag.
- **Docs7** looks for the release marker in the published workflow guide.
- **Context7** uses an operator-supplied excerpt. Query the indexed library for the release marker in the workflow guide. Save the returned library ID, verbatim text and GitHub source link as JSON keys `library`, `text` and `source`. A missing, stale or unrelated excerpt leaves this check open. This records the operator's evidence and cannot authenticate its origin.
- **Installations** hash the packaged files at both supplied paths against the commit. This verifies files on disk. Restart each host and inspect skill discovery separately to establish what a running session loaded.

Keep the JSON with the release notes. Rerun only the failed publishing or refresh operation after diagnosing it. A missing docs excerpt is never a reason to republish npm.
