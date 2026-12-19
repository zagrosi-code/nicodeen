# Learn from a correction

For a confirmed failure, keep the regression test. Ask what copying the fix ten
times would spread. Find the competing path in the code, identify its callers
and test compatibility before removing it. Could a single owner, an interface
that rejects invalid states, or the existing type checker prevent the whole
class of mistake? Keep comments that explain a real constraint. Give an
unavoidable workaround a narrow scope, owner and removal condition.

These optional commands read local evidence. They never run a command from a
report or change a verdict, approval or deployment. Plans without prevention
notes need no migration.

## Pair a finding with a control

Suppose a customer pastes ` Ada  Lovelace `. A formatter collapses the two
internal spaces. A probe exercises the public formatter, checks the expected
name and also checks a blank label. It prints the failure line below and exits
nonzero on the broken version. It prints the control line only after both
assertions pass. Choose the expected lines and review the probe **before** the
first run. Use a trusted project test and keep its arguments unchanged.

Run these examples from the target root. Replace `helper` with
`python3 /path/to/nicodeen/scripts/zagrosi_skills.py`. Use a section plan and a
[numbered review](review-packet.md) saved below its
`implementation/code_review` directory.

```sh
P=planning/feature
R="$P/implementation/code_review/whole-change-review.md"
helper review-findings check --planning-dir "$P" --report "$R"
helper review-findings confirm --planning-dir "$P" --target-dir . \
  --report "$R" --finding F1 --expect-failure 'internal spaces were collapsed' \
  -- python3 tests/probe_labels.py
```

Choose the exact expected product error before running the probe. Use the same
line when recording prevention. Check the reported input and consequence. After
fixing the formatter and keeping the regression, capture the rerun.

```sh
helper implement-verify --planning-dir "$P" --section section-01-normalize \
  -- python3 tests/probe_labels.py
helper prevention record --planning-dir "$P" --report "$R" --finding F1 \
  --cause 'normalising all spaces' --area labels --owner 'editor team' \
  --method regression --gap 'Only plain text is covered' \
  --expect-failure 'internal spaces were collapsed' \
  --section section-01-normalize --expect-pass 'internal spaces and blank input preserved'
helper prevention status --planning-dir "$P"
```

Use `architecture`, `types`, `static` or `regression` for a paired check.
For `judgement` or `deferred`, omit `--section` and `--expect-pass`. Explain
what remains in `--gap`, who owns it and when to revisit it. A quote or a
preference alone cannot start a record. Keep one-off guidance local.

* A confirmation that passed leaves the counterexample **surviving**. A
  timeout, a recognised setup error or a missing failure line cannot establish
  the intended failure. Investigate a disputed result before recording.
* A **paired** result requires the latest failing confirmation and a later,
  current, passing section capture with identical arguments in the same checkout.
  Repeat older confirmations that lack a recorded checkout identity. Use exact lines
  of at least eight characters visible in the redacted output tails. Keep all
  fields short, single-line and free of secrets. The failure line must
  disappear from the passing run. Keep each output stream within 2,000 bytes
  so truncation cannot hide a failure.
* Record each control while its capture is current. Running a different
  command in the same section moves the first receipt into history.
  `status` and review packets follow its exact digest and recheck the
  source, contract and checkout. Both checks can count towards recurrence.
* **Stale** links explain what changed. Replacing a report or confirmation,
  changing sources or contracts, or rerunning the same command calls for
  rechecking the link. A later failure still supersedes the earlier pass
  after both have moved into history. Record the link again only after
  inspecting the evidence. A stale link never counts towards recurrence.

The evidence is local and editable. Matching output cannot establish that an
assertion is meaningful, detect every environment error, or show that the
probe body stayed unchanged. The original confirmation has no saved source
snapshot. Review the actual failure, the diff and the control. A focused
section capture replaces the current receipt. Run the section's required
checks and full integration as usual, and keep their outcomes separate.

`implementation/code_review/prevention.json` stores one entry per finding
summary and location in this plan, even if reported again under a new number.
Recording again replaces that entry. Use consistent cause and area names.
`status` lists recurring groups with owners and finding references when two
or more current entries share those fields. A successful status read says
only that the notes could be read. [Review packets](review-packet.md) show
these links separately from machine verification.

## Stop new violations while working down old ones

Find the project's existing compiler, linter or dependency check. Run the
same trusted check on the approved base and the candidate, locally and in
CI. Have the project convert **complete** results to JSON in this form.

```json
{
  "check": "billing-api.v1",
  "complete": true,
  "diagnostics": [
    {
      "rule": "private-import",
      "path": "ui/cart.py",
      "line": 9,
      "anchor": "checkout: from billing.private import charge",
      "why": "Billing internals can change without notice.",
      "use": "Import the public function from billing.api."
    }
  ]
}
```

Keep the same project, scope, tooling and rule version in `check`. Use a
repository-relative path with forward slashes and a stable anchor such as the
enclosing symbol plus the forbidden operation. Line numbers locate the
problem. They may move without changing its identity. Distinct sites need
distinct anchors. Repeated identical anchors count by multiplicity.

```sh
helper prevention ratchet --baseline approved.json --current candidate.json
```

The command reports `new`, `resolved` and a count of `retained` violations.
New occurrences or invalid inputs exit 1. Removing one import cannot pay for
another with a different rule, path or anchor. Protect the approved baseline
in CI and refresh it from the accepted base as debt falls. The comparison
cannot tell whether a producer omitted files or chose weak anchors.

The [small Python example](../examples/prevention/imports.py) scans absolute
imports in a source tree. It permits billing's own code to import
`billing.private` and directs other callers to `billing.api`. Run it as
`python3 examples/prevention/imports.py path/to/src > candidate.json`. It
illustrates one local policy. Dynamic imports and other dependency patterns
need the project's own checker.
