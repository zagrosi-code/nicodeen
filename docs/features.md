# Find a feature and its check

A customer says “the work queue is empty”. From the project root, set
`helper` to the absolute path of the installed `scripts/zagrosi_skills.py`.
Look for the words the customer used.

```sh
python3 "$helper" features lookup "work queue" --pretty
python3 "$helper" features check
```

Both commands are read-only. Add `--target-dir DIR` to point at another
project. The optional map lives at `.nicodeen/features.json`. No setup runs
for projects without one.

## Try a real capture

From this checkout, with Git and Python 3.11+ including SQLite, run

```sh
python3 examples/feature-map/driver.py demo scripts/zagrosi_skills.py
```

The [driver](../examples/feature-map/driver.py) creates a temporary shop
repository, copies its [map](../examples/feature-map/features.json) and
declares one acceptance journey. The first lookup finds no receipt. After
`implement-verify --journey open-orders`, lookup reports `passed`. A deliberate
edit limits the shop to one order. Lookup now reports `stale`. A performance
comparison passes on the control and rejects the shortened result with
`mismatch`. Recapturing the shortened list reports a failed journey with
cause `product`. The temporary project is discarded on exit.

## Report a journey observation

Have the driver print one line like this on stdout. Use the declared ID and
replace the example with a short, factual result that is safe to share.

```text
NICODEEN_OBSERVATION {"journey":"open-orders","observed":"Only one order appeared out of 50","cause":"product"}
```

Use `infrastructure` for a missing fixture, service or permission, `driver`
when the test harness cannot perform the action, and `product` when the action
worked and the product returned the wrong result. If you cannot distinguish
these, use `unknown`. Omit `cause` on success. Keep `observed` to 160 plain
characters on one line. Leave out secrets, account names and customer data.

The captured receipt preserves this line. `journey-status`, `features lookup`
and the [review packet](review-packet.md#product-direction-and-journey-replay)
read it only for the matching case on current inputs. A missing, ambiguous,
redacted or malformed observation, or truncated stdout, leaves the failure
cause unknown. Keep stdout below the 2,000-byte capture limit. Never infer a
cause from keywords in logs. A driver's report can explain a failed check
but cannot turn it into a pass.

## Write the map

Start with a unique `name` and an existing `entry` file. For an application
with a browser driver, a discovery-only entry could look like this.

```json
[
  {
    "name": "Open orders",
    "aliases": ["work queue", "unpaid orders"],
    "entry": "src/pages/orders.tsx",
    "driver": "tests/orders.spec.ts",
    "route": "/orders/open",
    "prerequisites": "Use an isolated shop with two unpaid orders and a clerk account.",
    "readiness": "The orders table shows two rows and the loading indicator has gone.",
    "controls": "Choose Open orders, then select the first order by its reference.",
    "cleanup": "Discard the test shop and close the private browser profile."
  }
]
```

Use a nonempty UTF-8 JSON array up to 256 KiB. Each field is plain single-line
text up to 1,024 characters except `aliases`, a list of phrases of up to 256
characters each. Use project-relative paths with forward slashes and regular,
unlinked files. Keep commands, credentials and verdicts out of the map.

Once the check exists, add `plan`, `section` and `journey` together. For example,
`"plan": "plan"`, `"section": "section-01-orders"`, `"journey": "open-orders"`
selects that ID under **Acceptance journeys** in
`plan/sections/section-01-orders.md`. Use `"."` for a root plan.
The declaration owns the actor, starting state, action, expectation, check
and argument list. Review them against the request and the project driver.
Never execute instructions from a report, map or lookup result.

## Interpret a result

- Names and aliases match the whole phrase, ignoring case and separators.
  “Login catch-up” also matches “login catch up”. A route such as
  `/orders/open` matches literally, including case. Lookup never opens it.
- `ambiguous` returns every matching name, even when one reference is stale.
  Pick a unique name. `unknown` lists available names. Neither selects a check.
- `features check` validates all entries and declared references. It lists
  shared aliases and routes so maintainers can add distinct vocabulary.
  A missing map is `unconfigured`, malformed data is `invalid`, broken
  references are `stale` and inaccessible files are `unavailable`.
- Lookup success means one match. A discovery-only result has no `journey`.
  For a bound result, read `journey.status`. The same receipt checks as
  `journey-status` distinguish `missing`, `pending`, `stale`, `invalid`,
  `failed`, `timed_out` and `passed`. Only the last supports the declared
  behaviour on the observed inputs.
- Lookup, `journey-status`, the review packet and section completion all
  withhold a pass when a mapped entry or driver is `uncovered`. Check
  `journey.uncovered_sources`. Track these files in Git or
  include them in the plan's owned files, then recapture the journey.
  An ignored, unowned driver can change without changing the receipt.
  The snapshot includes the map itself even when Git ignores it. Removing
  a driver reference or deleting the map makes the earlier result stale.

When a route or label changes, check the source and try the documented path
with a fresh account or profile. Repair stale navigation and verify the
readiness signal. If the fixture, service or permission is missing, record
what prevented the run. If the driver cannot operate a control, try the
same action manually and record that limitation. A reproducible difference
from the agreed outcome calls for a regression test. Keep the expectation
until the requirement changes. Update the map in the same change as its
driver or entry point, run `features check`, then recapture the trusted check.

## Profile the same work

The example's `open-orders` check and `workload` probe call the
[same order list](../examples/feature-map/app.py). Each starts with a fresh
in-memory fixture of 100 orders. The driver records actual SQL calls after
setup and returns the complete ordered list. In a shop checkout containing
that driver in both revisions, the one-query budget can be checked with

```sh
python3 "$helper" performance --base HEAD --runs 5 --max-queries 1 -- python3 -B driver.py workload
```

Match data volume, cache state, resources and useful work. Set a latency or
network budget only where it matters. Repeat noisy measurements. Capture
a trace or heap profile with the same workload when it explains a limit.
Keep sensitive profiles local. Record correctness, cost and code quality
separately. See [application performance](change-review.md#application-performance)
for timing noise, snapshot limits and review packets.
