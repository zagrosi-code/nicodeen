# Check event histories

Use this when the order of events matters. The scheduled updater should try again
after a host fails, skip duplicate checks after success and run again a month
later, even on the same day number.

Run from a nicodeen Git checkout on macOS or Linux. The
[driver](../examples/properties/driver.py) calls the real scheduled updater with
POSIX locks in a fresh home per history. It controls the clock, release lookup
and both clients. It checks exit codes, call counts, the path and count of state writes and the saved date.
It does not exercise the operating system scheduler or a live installation.

```sh
helper="$PWD/scripts/zagrosi_skills.py"
spec=examples/properties/schedule.json
python3 "$helper" properties explore --spec "$spec" --depth 2 --budget 40 --seed 7 -- python3 examples/properties/driver.py > ../schedule-run.json
python3 "$helper" properties status --report ../schedule-run.json --pretty
```

Expect 15 histories and 26 actions. The JSON `diagram` is the full expected
statechart in Mermaid syntax. The [spec](../examples/properties/schedule.json)
maps each legal action to `[next state, expected observation]`. For example,
`due` moves Waiting to Done and should return `checked`. Another `due` stays in
Done and should return `already_checked`.

## Restart a saved plan

The [resume driver](../examples/properties/resume.py) runs a real check in a
temporary project, records its green checkpoint and lets the helper exit.
A new process must recover the note and recommend review. Editing the owned
source instead requires revalidation. This simulates a break between commands,
not a process killed in the middle of a write.

```sh
python3 scripts/zagrosi_skills.py properties explore --spec examples/properties/resume.json \
  --depth 3 --budget 6 --seed 7 --timeout 120 -- python3 examples/properties/resume.py
```

The six histories include resuming twice and resuming after a change. Longer
histories require a repair and a fresh passing check before another green
checkpoint. Try `--depth 6 --budget 22 --timeout 360` to include the return to review. In a
disposable copy, change the expected `revalidate` to `review` to see the
shortest distinguishing history, `interrupt, edit, resume`.

## Try a browser history

Use a local Playwright installation with Chromium available. Set `PW` to
the absolute directory containing Playwright's `cli.js`. The two synthetic
tests only populate an HTML report. The [driver](../examples/properties/report.cjs)
tests the report's actual search UI. It opens fresh 390 and 1280 pixel
contexts per history and checks both result names and counts after filtering,
missing and clearing. No browser is needed for the default suite.

```sh
(
set -eu
helper="$PWD/scripts/zagrosi_skills.py"
demo=$(mktemp -d)
git init -q "$demo/report"
cp examples/properties/report.json examples/properties/report.cjs examples/properties/fixture.spec.cjs "$demo/report/"
cd "$demo/report"
NODE_PATH="$(dirname "$PW")" PLAYWRIGHT_HTML_OPEN=never node "$PW/cli.js" test --reporter html --workers 1
git add report.cjs report.json fixture.spec.cjs playwright-report/index.html
git -c user.name=Demo -c user.email=demo@example.test -c commit.gpgsign=false commit -qm fixture
python3 "$helper" properties explore --spec report.json --depth 2 --budget 12 --seed 7 \
  --timeout 120 -- node report.cjs "$PW"
)
```

Expect 12 histories and 21 actions, each tried at both sizes. In Playwright
1.66.0, changing the expected result for `filter` from `orders` to `all`
gave a one-step counterexample that reproduced on replay.

## Use a project driver

Set `helper` to the installed script and run in your project's Git root. Name
the property, initial state and transitions in a repository-relative JSON file.
Use short, public labels throughout. Each starts with an ASCII letter and uses
at most 48 letters, digits or underscores. A terminal state has an empty
action object. The spec allows 64 states and 32 KiB.

```json
{
  "property": "single_delivery",
  "initial": "Ready",
  "states": {
    "Ready": {"send": ["Sent", "delivered"], "fail": ["Ready", "retry"]},
    "Sent": {"send": ["Sent", "duplicate"]}
  }
}
```

Supply an explicitly reviewed command after `--`. It receives a single batch
on standard input, for example
`{"property":"single_delivery","histories":[["send"],["send","send"]]}`.
Reset the fixture for each history, drive the real feature, then print one row
of observed labels per history in order, such as
`[["delivered"],["delivered","duplicate"]]`. Exit zero when observations are
complete, even when a result looks wrong. Use a nonzero exit for driver
errors. Keep private data out of labels and scope descriptions.

The helper visits shorter histories first. The seed orders actions at each
state. Depth limits actions per history (1–16), budget limits histories
(1–1,024) and a seed fits in 32 unsigned bits. Defaults are 3, 100 and 0.
A pass covers only reachable histories through that depth. Exhausting the
budget early gives `incomplete`. A mismatch triggers one additional run on a
fresh copy with just the shortest differing prefix. A different result gives
`inconclusive`. The same mismatch gives `counterexample` and saves expected
and observed labels. These three outcomes exit nonzero.

To replay a counterexample, supply the same driver arguments explicitly.

```sh
python3 "$helper" properties replay --report ../schedule-run.json -- python3 examples/properties/driver.py
```

## Check a model separately

Choose a property and maintainer first. The optional `formal` object in the
[spec](../examples/properties/schedule.json) records the tool, owner, model
and implementation files, how their states correspond, bounds, assumptions
and exclusions. Inspect this mapping whenever the implementation changes.

```sh
python3 "$helper" properties formal --spec "$spec" -- python3 examples/properties/checker.py > ../schedule-model.json
```

The bundled [checker](../examples/properties/checker.py) explores all reachable
pairs of chart state and model date. It runs on Windows too. A `model_checked`
result covers that model under the stated assumptions. It establishes no
runtime result. For a `model_counterexample`, pass the model report to
`properties replay` with the real driver. Only an identical discrepancy counts
as a reproduced counterexample. A different result gives `not_reproduced`.

The default `project` adapter passes the spec as JSON on standard input.
Its checker must exit zero and return an object such as
`{"property":"single_delivery","tool":"dispatch","version":"1.2","result":"checked"}`.
The tool and property must match the spec. Other supported results are
`inconclusive` and `counterexample`. For the latter, also supply `history`
and `observed` arrays showing a discrepancy within 16 actions.

### Native tool output

The [delivery example](../examples/properties/delivery.py) tracks one item.
A failed attempt leaves it ready to retry. After a successful send, later
sends return `duplicate`. Both models check `single_delivery`, at most one
delivery under serial calls with a retained flag. Neither covers crashes,
concurrent writers, transport effects or eventual delivery.

Run from a nicodeen checkout with Lean 4 and Java on your path. Set
`TLA2TOOLS` to the absolute path of a trusted `tla2tools.jar`. The specs use
paths relative to the example, so the commands create a standalone Git
fixture. They keep the JSON reports outside it.

```sh
(
set -eu
helper="$PWD/scripts/zagrosi_skills.py"
demo=$(mktemp -d)
git init -q "$demo/project"
cp examples/properties/delivery.py examples/properties/lean.json examples/properties/tlc.json \
  examples/properties/Delivery.lean examples/properties/Delivery.tla examples/properties/Delivery.cfg "$demo/project/"
cd "$demo/project"
git add .
git -c user.name=Demo -c user.email=demo@example.test -c commit.gpgsign=false commit -qm fixture
python3 "$helper" properties explore --spec lean.json --depth 3 --seed 17 -- python3 delivery.py
python3 "$helper" properties formal --spec lean.json --adapter lean -- lean Delivery.lean > ../lean-report.json
python3 "$helper" properties formal --spec tlc.json --adapter tlc -- \
  java -cp "$TLA2TOOLS" tlc2.TLC -config Delivery.cfg Delivery.tla > ../tlc-report.json
python3 "$helper" properties status --report ../lean-report.json
python3 "$helper" properties status --report ../tlc-report.json
printf 'Example directory %s\n' "$demo"
)
```

The Python driver exercised nine histories and 20 actions. Both native
commands returned `model_checked`. The models and implementation remain
separate evidence. Review the correspondence in [lean.json](../examples/properties/lean.json)
and [tlc.json](../examples/properties/tlc.json) when changing either.

- [Lean 4.37.1](../examples/properties/Delivery.lean) proved the bound for
  every finite list of send and fail actions, even failures after delivery.
  The adapter requires a top-level theorem, a release version and an
  [axiom-free result](https://github.com/leanprover/lean4/blob/master/src/Lean/Elab/Print.lean)
  for the named theorem. Keep the final two output commands in the example.
- [TLC](../examples/properties/Delivery.tla) version `2026.12.16.022133`
  generated seven states, found four distinct states and emptied the queue.
  Fail is enabled only before delivery. The [configuration](../examples/properties/Delivery.cfg)
  must declare `INVARIANT single_delivery` on its own line without block
  comments. The adapter checks the
  [version and completed search](https://github.com/tlaplus/tlaplus/blob/master/tlatools/org.lamport.tlatools/src/tlc2/output/MP.java)
  with positive state counts.

Changing the duplicate branch to report a second delivery broke the Lean
proof and gave TLC a two-send counterexample. Both adapters returned `error`
on the nonzero exits. They also reject unsupported output or a timeout.
The same change in Python reproduced `send, send` with `properties explore`.
Editing either the implementation or the corresponding model made each
saved report `stale`. Use a project checker to translate native traces into
replayable actions.

## Keep evidence current

Save JSON outside the checkout. The helper compares HEAD and a digest of
the working tree, including nonignored untracked files. Generated
`implementation/code_review/review-packet.md` files are excluded from the
copy and its digest so building the packet again preserves the evidence. A change to
either makes the report stale. Rerun after reviewing the affected inputs.
The command digest binds driver replay to the same arguments. External
binaries and services can change independently. Local report digests detect
edits but cannot authenticate a rewritten report.

`status` and [`review-packet --property-report`](review-packet.md) inspect
reports without running any project command. Neither grants approval.
Explicit commands run in temporary copies without Git metadata, ignored
dependencies, links or submodules. Snapshots are limited to 50,000 files
and 128 MiB. Standard output is capped at 1 MiB. `--timeout` applies per
invocation and defaults to 60 seconds, with a maximum of 3,600. A copy
provides no OS sandbox. Use approved local fixtures and trusted commands.
