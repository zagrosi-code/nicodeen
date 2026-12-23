# Before the next edit

Examples use the arguments after `python3 /path/to/nicodeen/scripts/zagrosi_skills.py`. Run them in a Git project. Start with `team status`. A local note never grants ownership on a team board.

## Forecast a change

```text
workflow brief --file src/orders.py --file web/cart.tsx --base main
workflow checkpoint --owner claude --file src/orders.py --progress "tests pass" --decision "retain the batch API" --check "pytest"
workflow brief --file src/orders.py
```

The brief reads accepted examples from the merge base. It finds nearby public definitions, naming patterns, import counts and where their consumers live. Compare those implementations before creating a new abstraction. Python and TypeScript import tracing covers the current project, including static re-exports. Inspect feature-map matches, callers, likely tests, related benchmarks and deployment concerns. Check every reported gap. Reflection and external consumers can escape static analysis.

For a bounded prose edit the brief can suggest direct work. Most changes start lean. Broad changes, uncertain calls or frequent rework suggest standard. Deployment boundaries or `--high-risk` suggest deep. Honour the user's choice. A recommendation never changes approvals.

Checkpoints are local reports shared through the common Git directory. When the receiving snapshot differs, the copy is incomplete or an hour has passed, the report names checks to repeat. These are notes, never passing receipts. A fresh brief reads local notes and the cached team board. Run `team status` to refresh reservations before editing. Store no credentials or customer data. Only the latest 500 observations are consulted.

## Learn from corrections

```text
workflow record correction --file src/orders.py --case pr-30 --source reviewer --rule "Use the shared amount parser"
workflow record correction --file src/orders.py --case pr-35 --source user --rule "Use the shared amount parser"
workflow record adopt --file src/orders.py --case decision-7 --source user --rule "Use the shared amount parser"
workflow record clean --file src/orders.py --case pr-41 --source reviewer --rule "Use the shared amount parser"
```

Reuse the same short rule text. Two distinct cases make a proposal. Only record adoption after permission and a real rule change. Record each subsequent eligible case once as clean or corrected. Compare recurrences with the number of opportunities, never with unrelated PRs. Record `accepted` or `rework` without a rule to inform routing. A lower observed rate alone cannot establish causality.

## Check dependencies

Supply a trusted dated stable catalog to `workflow dependencies --catalog /tmp/versions.json`. Save versions from public registries and migration links from maintainers. No package names are transmitted. Refresh catalogs over seven days old.

```json
{"as_of":"2026-12-23","packages":{"npm:example":{"versions":["1.2.0","1.3.0","2.0.0"],"deprecated":{"1.2.0":"Use the maintained line"},"migration":"https://example.org/migrate"}}}
```

For npm and Python projects the inventory reads nested manifests and resolves package-lock and uv pins where unambiguous. Use `pypi:` with normalised names. Use numeric three-part stable versions. Complex ranges, prereleases and unlisted packages need manual review. Check the newest nondeprecated version, the newest satisfying the declared range and the supported runtime. Validate migrations with the actual package manager before editing a lock.

## Run independent checks

Write a trusted plan **outside** the checkout. `workflow checks --plan /tmp/checks.json --jobs 2` executes commands. Only include independent checks that can run in separate source copies. They share access to the host. Review the code before running it.

```json
{
  "base":"main",
  "checks":[["python3","-m","pytest","tests/test_orders.py"]],
  "integration":["python3","-m","pytest"],
  "workloads":[{"files":["src/order*.py"],"argv":["python3","bench/orders.py"],
    "budgets":{"queries":3,"network_calls":1,"memory_bytes":16000000,"slowdown_pct":10}}]
}
```

Identical probes run once. Reuse is off by default. Supply an `environment` string identifying the locked tools, environment, fixtures and independent inputs only for deterministic probes. Evidence expires after one hour and changes to the source, executable or environment invalidate it. Omit this field whenever inputs are uncertain.

Matching workloads run on both revisions. Emit a stable `workload`, identical `result` and integer counters including measured peak `memory_bytes`. An optional `elapsed_ms` measures application time. Unstable samples and changed answers cannot pass. Use `performance --max-memory-bytes` for a single probe. Git conversions from LF to CRLF alone do not schedule a workload. Probe receipts still bind the exact file bytes, command, tool contents and timeout. A valid plan runs integration once on the real target even if the copy or a probe fails. Incomplete evidence blocks success. The normal implementation verification receipt remains mandatory.

For deeper comparisons see [maintenance trials](maintenance.md), [design stress](design-stress.md) and [release checks](release-status.md).
