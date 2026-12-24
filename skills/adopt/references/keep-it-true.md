# Keep an adopted codebase's list true

The list is worth what it is held to. Run `adopt check` when you begin work on an adopted codebase and before you hand a
change over. It only reads, takes seconds, and fails when the list and the code no longer agree, so CI can run it too.

## Settle what check lists

| It says | So |
|---|---|
| `may no longer be true` | Read the difference it names. If the sentence still holds, `adopt record --req ID` and `adopt prove --req ID`. If not, someone changed what the product does: see below |
| `fails its own tests` | [Debug](../../debug/SKILL.md) it: the behavior is broken, or its test is |
| `Gone` | The way in has a new name, was removed on purpose, or got lost. Correct the entry, take it out with the user's yes, or bring it back |
| `New way in` | Give it a requirement, or a line under Left out |
| `ARCH-…` | The code left a rule that the user confirmed. Put the code right or, if they accept it, name the place in the rule's sentence after “apart from” |
| `correct the spec` | The lines moved and still say the same. Update the numbers, or cite a name |

**Never record a requirement again just to silence the check.** `--req` says that you read the change and that its sentence
is still true. A behavior that changed without anyone asking for it is a regression: tell the user, and fix the code instead
of the sentence.

When only the surroundings changed, such as a dependency, nothing is stale. Run the recorded tests again with
`project-reverify --planning-dir docs/product --unit 01-cart`.

## Change what it does

The area's rule, `OBSERVED-01-cart`, reaches every plan and review that touches its code. A request that changes a listed
behavior is a reason to ask, unless the user already named that behavior: quote the sentence, say what it would become.

**A small change:** reword the sentence, change the test and see it fail, change the code, then record and prove that
requirement with `--req`.

**Something larger** is a unit of the same project, with a spec, a plan and evidence like any other:

1. Add its requirements to `docs/product/requirements.md`, reword each old one it changes, and
   [split them](../../project/SKILL.md) with that file as `--file`. Units join the areas in one manifest.
2. Give each changed requirement to the new unit's row, and take its entry out of the area. Its way in goes under the
   area's Left out, with where it went: “`POST /api/cart`: REQ-CART-01, in 04-gift-cards”.
3. [Plan](../../plan/SKILL.md) and build. The ledger, `status --path docs/product`, shows both kinds together: what was
   observed, and what was built.

Behavior that must survive the change keeps its entry. Its tests are the change's compatibility checks.

## Take over the rest

`adopt check` ends with the next step and lists the areas that wait, so a new session needs no notes. Work through them
in the order of their risk, and stop where the user would no longer pay for the next one: an area that waits is honest,
one that was skimmed is not.

Several agents can each take one area. Give each its area, this skill and the test command; one of them runs
`adopt structure`, once most areas are in.

## Find something in it

`features lookup "empty the cart"` finds areas, ways in and requirement IDs by the words people use, with the code, the
tests and the state of each.
