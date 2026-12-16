# Review a change without a plan

Ask “Review this diff and check the callers without editing anything.”
Claude Code exposes `/nicodeen:review`, Codex exposes `$nicodeen:review`.
[Other hosts](provider-workflows.md) can load the same skill by path.
Ask the [help skill](../skills/help/SKILL.md) for examples in your project.

Set `helper` to the absolute path of the installed `scripts/zagrosi_skills.py`.
Run these commands in the project root.

```sh
python3 "$helper" impact --file src/labels.py --symbol normalize
python3 "$helper" review-diff
python3 "$helper" review-diff --base main --head topic
python3 "$helper" review-diff --pr 42 --base main
```

Check the actual PR target branch first. The PR form reads the chosen
remote's base and pull ref into a disposable Git repository and compares the
merge base to the pinned head. It never publishes comments or checks out the PR
in your project. For other servers use two locally available revisions.
Local review defaults to HEAD against the working tree, including nonignored
untracked files. Inspect changes before sharing output. Excerpts can contain
private code. A successful helper run says the report was produced.

Follow imported names through re-exports. Check each consumer's actual
behaviour, tests and reservations before changing a shared type. Static matches
are leads. Dynamic imports and runtime uses need manual inspection. Check
unresolved items and large or unsupported files individually. The helper
bounds each snapshot at 128 MiB and 50,000 files.

## Reproduce a finding

In the [first task](../examples/first-task/README.md#worked-review), removing
the string guard lets another object run its own method. A narrow check
isolates that failure from the starter's unrelated whitespace bug.

```sh
python3 "$helper" review-diff -- python3 -m unittest discover -s tests -k test_non_string_methods_are_not_called
```

Use a trusted local command only. It runs on two temporary copies without
Git metadata or ignored dependencies. The copies are **not a sandbox**.
Review code and install requirements independently before running it.
Reading a remote PR never runs probes. A passing baseline followed by a
failing candidate warrants inspecting the assertion, input and cited line.
The [review skill](../skills/review/SKILL.md) produces a one-page verdict.

## Application performance

Supply the same trusted workload in both revisions. For example, a page
probe loads the same 100 records, counts actual database and network calls
and prints a single JSON object. Include a deterministic representation
of the **actual result**, such as a digest of the ordered response.

```json
{"workload":"page-100","result":{"rows":100,"total":527},"queries":2,"network_calls":1,"elapsed_ms":18}
```

```sh
python3 "$helper" performance --base main --runs 5 --max-queries 2 --max-network-calls 1 --max-slowdown-pct 15 -- python3 bench/page.py > ../page-cost.json
python3 "$helper" review-packet --planning-dir planning/page --performance-report ../page-cost.json
```

The budget is an absolute cap for each selected counter. A stable increase from
2 queries to 102 fails a cap of 2. A changed result or workload blocks the
comparison. Varying counts or a timing spread above 10% of either median make
that measurement inconclusive. Without application milliseconds the tool times
the process, including startup. Only a declared timing budget gates elapsed
time. Each side reuses its own copy for 3 to 25 runs, alternating order.
Reset fixtures inside the workload and avoid live services.

Keep the JSON outside the project. Review the chosen instrumentation and base
independently. A packet labels a report stale when the candidate digest no
longer matches the local files. An imported report is a local observation.

## Try a handoff locally

From this checkout, run `python3 examples/release-handoff/consumer.py`.
Two temporary clones share a local Git remote. An API change drops a field
another branch starts reading. The example finds the UI owner's reservation,
tests both branches alone and together, then sends a request tied to the
commit. The recipient acknowledges it and corrects the page. Watch the old
result go stale, the new rehearsal pass and a retried response appear once.
All repositories are discarded at exit. No GitHub account or provider is used.
