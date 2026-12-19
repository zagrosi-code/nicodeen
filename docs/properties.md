# Check event histories

Use this when the order of events matters. The scheduled updater should try again
after a host fails, skip duplicate checks after success and run again a month
later, even on the same day number.

Run from a nicodeen Git checkout on macOS or Linux. The
[driver](../examples/properties/driver.py) calls the real scheduled updater with
POSIX locks in a fresh home per history. It controls the clock, release lookup
and both clients. It checks exit codes, call counts and what was saved to disk.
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

With a trusted, already installed toolchain, set `formal.tool` to the adapter
name and `formal.model` to the final file argument. These examples assume the
project supplies the named files and a property called `single_delivery`.

```sh
python3 "$helper" properties formal --spec delivery.json --adapter tlc -- java -cp /opt/tla2tools.jar tlc2.TLC -config Delivery.cfg Delivery.tla
python3 "$helper" properties formal --spec proof.json --adapter lean -- lean Delivery.lean
```

- For [TLC](https://github.com/tlaplus/tlaplus/blob/master/tlatools/org.lamport.tlatools/src/tlc2/TLC.java),
  declare `INVARIANT single_delivery` on its own line in a standalone `.cfg`
  without block comments. Review the finite bounds and selected invariant. The helper checks the
  [version banner and completed search](https://github.com/tlaplus/tlaplus/blob/master/tlatools/org.lamport.tlatools/src/tlc2/output/MP.java)
  with positive state counts and an empty queue.
- For Lean 4, use a top-level `theorem single_delivery`. End the file with
  `#eval IO.println ("Lean " ++ Lean.versionString)` and
  [`#print axioms single_delivery`](https://github.com/leanprover/lean4/blob/master/src/Lean/Elab/Print.lean).
  This narrow adapter expects only the release version and the exact
  theorem's axiom-free result on stdout. Review the theorem statement separately.

Both native adapters require a zero exit and recognised output. A failure,
unsupported output or timeout returns an error. Use a project checker to
translate a tool-specific counterexample into replayable actions.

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
