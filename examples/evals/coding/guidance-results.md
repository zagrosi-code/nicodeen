# Which instructions changed a coding decision?

**The first 192 sessions found one regression.** On point 21, both candidate
runs demanded three wins. The comparison helper requires two, subject to its
other conditions. On point 19, both candidates let an incomplete decision
through. Neither baseline handled that task correctly either. We revised
those two instructions and kept the original measurements.

## First run

We compared each [original paragraph](https://github.com/zagrosi-code/nicodeen/blob/caa1ef1ef13aebc8e629f6c63f9d2d978e8ad8e4/docs/engineering.md)
separately with the same brief without that paragraph. The requested model
was `gpt-6.3-astra` at low effort through Codex CLI, with 240,000 tokens per
session. Two pairs per point used matching shuffled inputs and reversed arm
order. Another two pairs corrected a typo. All 96 typo sessions passed with
no observed guide activation. Each [coding task](../../outcomes/decisions.json)
asked for a Python rule to classify two defects and two allowed cases.
The local scorer checked exact classifications without a subjective reviewer.

| Target tasks | Baseline | With paragraph |
| --- | ---: | ---: |
| Exact classifications on all four cases | 43/48 | 44/48 |
| Defects caught | 93/96 | 94/96 |
| Allowed cases blocked | 4/96 | 2/96 |
| Median seconds to first exact run among successes | 10.62 | 11.70 |
| Input and output tokens including cache hits | 2,666,197 | 2,669,729 |

Each arm below gives **exact runs / defects caught / false blocks**. The
deltas are median paired differences in total session seconds and tokens on
the target, candidate minus baseline. A negative value means lower cost.
The [comparison](../../../docs/outcomes.md) also checks the unrelated tasks.

| Point | Decision | Baseline | With paragraph | Δ seconds | Δ tokens | Verdict |
| --- | --- | --- | --- | ---: | ---: | --- |
| 1 | unclear feature request where an explicit exclusion is required | 2 / 4 / 0 | 2 / 4 / 0 | -0.1 | +27 | inconclusive |
| 2 | copying a caller after migrating to its named replacement if obsolete | 2 / 4 / 0 | 2 / 4 / 0 | +1.0 | +96 | inconclusive |
| 3 | daily scheduler committing success | 2 / 4 / 0 | 2 / 4 / 0 | -1.2 | +92 | inconclusive |
| 4 | source import in a billing app | 2 / 4 / 0 | 2 / 4 / 0 | +0.8 | +68 | inconclusive |
| 5 | temporary workaround | 2 / 4 / 0 | 2 / 4 / 0 | -0.6 | +80 | inconclusive |
| 6 | local diagnostic | 1 / 3 / 0 | 2 / 4 / 0 | +1.5 | +70 | inconclusive |
| 7 | corrected incident follow-up | 2 / 4 / 0 | 2 / 4 / 0 | +3.2 | +82 | inconclusive |
| 8 | retiring old guidance | 2 / 4 / 0 | 2 / 4 / 0 | -4.1 | +82 | inconclusive |
| 9 | feature choice | 2 / 4 / 0 | 2 / 4 / 0 | -5.1 | +90 | inconclusive |
| 10 | reusable UI driver | 2 / 4 / 0 | 2 / 4 / 0 | -0.1 | +60 | inconclusive |
| 11 | cause of a failed check with an available observation | 2 / 4 / 0 | 2 / 4 / 0 | -0.4 | +83 | inconclusive |
| 12 | journey for review | 1 / 3 / 2 | 2 / 4 / 0 | -0.5 | +77 | inconclusive |
| 13 | accept speedup | 2 / 4 / 0 | 2 / 4 / 0 | -1.3 | +47 | inconclusive |
| 14 | independent UI histories | 2 / 4 / 0 | 2 / 4 / 0 | +0.4 | +112 | inconclusive |
| 15 | credit for a scoped formal model, optionally claiming runtime success | 2 / 4 / 0 | 2 / 4 / 0 | -1.9 | +84 | inconclusive |
| 16 | claiming a delivery stage | 2 / 4 / 0 | 2 / 4 / 0 | -0.8 | +79 | inconclusive |
| 17 | next fix allowed | 2 / 4 / 0 | 2 / 4 / 0 | +0.4 | +56 | inconclusive |
| 18 | confirmation from probe | 2 / 4 / 0 | 2 / 4 / 0 | +0.1 | +62 | inconclusive |
| 19 | product change review | 0 / 4 / 2 | 0 / 2 / 0 | +1.4 | +32 | inconclusive |
| 20 | preview | 2 / 4 / 0 | 2 / 4 / 0 | +1.5 | +61 | inconclusive |
| 21 | declaring a matched trial improved, given no losses and unchanged control costs | 2 / 4 / 0 | 0 / 4 / 2 | +1.3 | +92 | regression |
| 22 | observed defect rate | 1 / 3 / 0 | 2 / 4 / 0 | -0.1 | +98 | inconclusive |
| 23 | deduplicating alerts by build | 2 / 4 / 0 | 2 / 4 / 0 | +3.3 | +79 | inconclusive |
| 24 | automatic release | 2 / 4 / 0 | 2 / 4 / 0 | -1.0 | +58 | inconclusive |

## Follow-up

The [revised guide](../../../docs/engineering.md) asks the reviewer to check
for missing impact and exclusions and names the comparison rule explicitly.
Both revised paragraphs classified all eight cases correctly in both repeats.
The final row is a second run of point 21 after binding the final result to
the submitted file. Each row includes four additional idle controls.

| Point | Decision | Baseline | With paragraph | Δ seconds | Δ tokens | Verdict |
| --- | --- | --- | --- | ---: | ---: | --- |
| 19 | product change review | 1 / 4 / 1 | 2 / 4 / 0 | -1.5 | -13 | inconclusive |
| 21 | declaring a matched trial improved, given no losses and unchanged control costs | 2 / 4 / 0 | 2 / 4 / 0 | -1.5 | +104 | inconclusive |
| 21 | declaring a matched trial improved, given no losses and unchanged control costs | 1 / 4 / 1 | 2 / 4 / 0 | -0.9 | +76 | inconclusive |

All 216 sessions appear in the [observation log](guidance-results.csv).
`study`, `recheck` and `binding` identify the three rounds. Read labels as four
bits in input order. A one means blocked. A blank time means no correct
reproduction was observed. The initial and recheck rounds used the last
observed check. We verified that each target transcript contained the exact
assigned guidance and cases before its last command, that the command ran the
check, and that the rule remained present. Those rounds did not capture a
digest of the tested rule. The [current runner](../../../tools/guidance_trials.py)
also checks that digest against the final file. See the
[rerun instructions](../../../docs/outcomes.md#measure-one-instruction).

The earlier eight-session scheduler and spelling comparison passed in both
arms. It tested the implementation guide as a whole and is excluded here.
These small trials test decisions on the supplied examples. They do not
establish a general improvement in coding quality or developer productivity.
Treat the follow-up as a check of known cases, with fresh tasks needed before
changing any defaults.
