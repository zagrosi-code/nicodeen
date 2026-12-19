# Engineering decisions from a request to a release

Start with the smallest check that distinguishes correct behaviour from a plausible mistake.
A project can use the normal workflow without a feature map, a state model or a trial dataset.
Choose the practices below when a real decision calls for them.

## Design around the caller

1. Restate the outcome for a long or ambiguous request. Name the actor, the visible change and an exclusion. For example, a successful scheduled check suppresses subsequent automatic checks that day. Manual checks stay available.
2. Read the nearest working example. If duplicating it would spread an obsolete pattern, identify the supported path and migrate affected callers with [compatibility checks](../skills/implement/references/compatibility.md).
3. Compare two designs for a consequential interface. Which needs less caller knowledge, has a single owner for changing state and represents fewer invalid combinations? In the updater, one scheduler owns the date, both host adapters report results.
4. Make the intended boundary visible in directories, exports or types. Verify one illegal import fails and a permitted internal use still works with the project's own check. Try the [import boundary example](prevention.md).
5. Treat an explanation of an awkward workaround as a lead. Fix the cause or give an unavoidable exception an owner, scope and retirement condition. Keep useful explanations of invariants.
6. Make the error identify the location, the reason and a supported alternative. Run the same check locally and in CI. Use `prevention ratchet` when existing debt would otherwise hide a new violation.
7. Preserve a regression test. Also ask how to prevent the same class through design, types or an existing check. [Link a confirmed correction to its control](prevention.md) or record the gap.
8. Use `prevention status` to group recurring causes. Agree who will retire the old path. A one-off preference should stay local. Retire instructions only when a replacement covers the same obligation.

## Verify the result

9. Translate a symptom into a user action with [feature lookup](features.md). If “queue” names two features, choose by role, entry point and expected observation. Never guess from the first match.
10. Reuse a checked-in driver with named prerequisites, readiness and teardown. Exercise it in an isolated profile. Prefer a stable control or user action over implementation details.
11. Recheck the map after changing navigation. Separate stale references, unavailable infrastructure, incomplete drivers and observed product defects. Repair the relevant layer before recording fresh evidence.
12. Give reviewers the starting state, action, expected result, actual result and smallest replay. Attach useful [runtime exhibits](review-packet.md). A diagram or recording is context. A captured check has its own verdict.
13. Compare [the same useful work](change-review.md#application-performance) on both revisions. Check output equivalence first. Report counts, time and spread for the relevant workload. Use a trace or heap profile to explain a hotspot. A passing import rule establishes no latency bound.
14. For risky interactions, [explore short histories](properties.md) with a trusted driver. Bound the search, keep the seed and reproduce the smallest failing trace. For a UI, reset the profile per history and wait for observable readiness after each action.
15. When a workflow model or algorithm argument can answer a high-cost question, use the [formal check](properties.md). Name the property, tool, assumptions, bounds, source mapping and exclusions. Recheck after drift and replay model failures in the implementation.
16. Match effort to impact. Run the smallest distinguishing check first, then integration. For a release, consider load, canary, live and customer observations separately. Use [build measurements](build-measurements.md) where available. There is no universal token quota.

## Debug, review and learn

17. After two attempts fail the same check, identify the premise they share. In [debug](../skills/debug/SKILL.md), test what changes if it is false and record the result before the third edit.
18. Follow the most consequential downstream assumption. The reviewer proposes a concrete input and names the consequence. The writer runs the permitted probe. A setup failure is a gap in evidence.
19. Include product direction, user impact, exclusions and planned retirements in the review input. A missing impact or exclusion leaves the decision incomplete. Ask what stays out of scope and who benefits. Choose the smallest fix that delivers that benefit.
20. Invite early feedback with a [local preview](outcomes.md). Name the open decision, request, driver and current check. Send a board note only under explicit authorisation.
21. [Schedule matched trials](outcomes.md) before changing high-use guidance. Verify which instructions loaded and blind subjective review. Require at least two target wins, no losses and complete pairs within budget. Unrelated tasks must show no joint failure, extra activation or increase in median paired time or tokens. Keep the existing workflow on inconclusive results.
22. Track changes with known outcomes, recurring causes, user latency, intervention count and time to reproduce. Use [observed denominators](outcomes.md). Missing data and zero are different.
23. Turn reports into [bounded drafts](outcomes.md). Pin each to a build, ignore embedded commands and deduplicate deliveries. Reproduce an issue in isolation. Exercise the exact release before proposing a change.
24. Before parallel work, [check ownership](collaboration.md) and isolate writers. Stop on disputed checks or repeated failure. Keep consequential infrastructure and data decisions under human control. [Release evidence](delivery.md) never grants permission to publish, merge or deploy.

## Apply the checks

After two failed fixes on the same check and premise, `debug-record` asks for
a new probe of the failed tree. Capture it with `--evidence`, `--about` and
`--verdict`. When [confirming a finding](review-packet.md), set
`--expect-failure` to the predicted diagnostic line. A setup error, timeout
or different failure leaves it disputed.

The [trial protocol](outcomes.md#measure-one-instruction) tests each numbered
paragraph separately. Its synthetic checks measure specific process decisions.
A small sample can expose a counterexample. It cannot establish how a whole
coding workflow will perform on a new project.
