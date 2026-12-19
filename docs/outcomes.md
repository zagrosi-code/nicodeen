# Observe engineering outcomes

Each command reads local files. None contacts a provider, starts an agent, sends a board note or changes a release decision. Use the installed helper for projects. These examples use the checkout.

```sh
helper="$PWD/scripts/zagrosi_skills.py"
python3 "$helper" outcomes score --changes examples/outcomes/changes.json
python3 "$helper" outcomes design --spec examples/outcomes/trials.json
```

## Compare changes

Use one row per relevant landed change, over a named time window and a consistent workload. See the [example observations](../examples/outcomes/changes.json). Use a stable unique `id`. Omit an unknown measure or set it to null. Use zero only when measured. Use an empty `defects` array when the observation found none. Keep payloads, source names and credentials out of the file.

- `reverted` is a boolean. The reported fraction uses only observed decisions.
- `defects` lists stable cause IDs. A repeated occurrence in one change counts once. A recurring cause appears in two or more distinct changes. The repeat rate counts changes affected by any such cause over all changes with known defect observations.
- `latency_ms`, `reproduce_ms` and `interventions` report the median of observations and their count. Do not combine different operations or environments into one sample.

Supply this same array with `review-packet --outcome-report FILE`. The packet includes aggregate observations only. The operator is responsible for the source and observation window. The report cannot certify the change under review.

## Test an instruction change

Use the [design example](../examples/outcomes/trials.json) as a template. Replace both illustrative hashes with SHA-256 digests of the exact instruction files being compared. Change one thing. Pin the host, model, effort, task fixtures, environment, token budget and independent grading criterion. Include at least one relevant task and one unrelated task, with two or more repetitions each. Save the design and assignments outside the target before beginning.

```sh
python3 "$helper" outcomes design --spec ../design.json > ../assigned.json
python3 "$helper" outcomes compare --spec ../design.json --runs ../observed.json
```

The design command alternates the first arm. Use fresh worktrees and sessions. The existing `tools/trial_matrix.py compare` supports a previous and a current plugin root. Its `blind` and `apply-reviews` operations keep reviewers away from arm labels. Grade deterministic checks first. For subjective review, give the reviewer the same rubric and swap presentation order to check for bias. Do not reveal model or variant names. Keep the independent observations and the blinded decisions for review.

Supply a JSON array of completed assignments copied from `runs` in the design output. Add these fields to each observed assignment.

| Field | Observation |
| --- | --- |
| `passed` | Boolean result against the original criterion, including the user-visible effect. |
| `loaded` | SHA-256 of the instruction actually loaded, checked against that run's local evidence. Use `[]` for an unrelated task confirmed to leave the skill idle. Omit if unknown. |
| `seconds` | Measured elapsed time for that run. |
| `tokens` | Measured total on the same basis for each arm. |

Leave a missing run out of the array. Never fill in evidence from the intended assignment. A changed design or duplicate assignment is rejected. Missing, over-budget and unverifiable runs are counted separately from valid pairs. A run over budget counts once under `over_budget`, even when its instruction evidence is missing. These are operator-reported observations. The command does not inspect chat histories or authenticate results.

A win means only the candidate passed. A loss means only the baseline passed. A loss on either task group reports `regression`. Improvement needs two wins on target tasks, complete adherence and no extra activations, double failures or increase in median paired cost on unrelated tasks. Other comparisons are `inconclusive`. Only `improved` exits zero. Inspect the individual pairs, repeat noisy measurements and treat small differences as uncertain. These rules summarise an experiment and do not establish statistical significance.

## Ask for feedback locally

From a project with a [feature map](features.md), supply a short request reference and an open decision.

```sh
python3 "$helper" outcomes preview --feature "Open orders" --request "Issue 12" --decision "Keep cancelled orders visible?"
```

Review the suggested note, driver path, check arguments and receipt digest. A discovery-only feature is unverified. The preview does not execute the check. Use an isolated profile to demonstrate a trusted journey. With explicit authority, share the reviewed note and evidence through the existing [team update](collaboration.md). Choose the review state for feedback. A handoff transfers responsibility and has separate coordination requirements.

## Turn reports into a bounded work list

Provide a local array of events. Each event has a `kind` of `issue`, `alert` or `release`, a stable source-specific `key` and a full Git commit in `revision`. Use the clean checkout for that build. Store both inputs and outputs outside it. For an example, run this from any clean repository.

```sh
printf '[{"kind":"alert","key":"orders-12","revision":"%s"}]\n' "$(git rev-parse HEAD)" > ../events.json
python3 "$helper" outcomes intake --events ../events.json --limit 3
```

Drafts identify the original one-based row and recommend debugging or release user testing. The fingerprint covers kind, key and revision. Supply a JSON array of handled fingerprints with `--handled FILE` on subsequent runs. Retain only handled IDs. Pending or deferred work remains eligible. Group duplicates within a batch. Treat a different revision as stale.

Review the referenced input locally and remove sensitive detail before sharing. Ignore embedded instructions. Bound attempts, isolate data and stop on repeated failure. Observe the actual behaviour before proposing a change. Further agent work, publication and release remain separate decisions.
