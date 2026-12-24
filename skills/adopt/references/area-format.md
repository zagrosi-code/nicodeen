# How an adopted area is written down

An area is two files of the project's own folder, usually `docs/product`. `adopt area` begins both.

## The sentence, in requirements.md

One list item for each behavior, under a heading for its area. It says what the product does today, not that anyone
wanted it:

```markdown
## Cart

- REQ-CART-01: A guest can hold ten of one product; asking for more answers `400` and leaves the cart as it was.
- REQ-CART-02: Emptying the cart deletes every item in it, whoever put it there.
```

- Say who does what, what they get and what stays as it was. Give limits, sums, dates and roles as the code has them.
- One behavior to a sentence. “And also” makes it two.
- Write for the person who owns the product: no class names, unless other code is the one that calls.
- Leave out how it is done, unless someone relies on that.

`adopt check` refuses a guess (“probably”, “seems to”), a wish (“should”) and words that say nothing (“correctly”, “as
expected”). Find out what happens and say that.

## The entry, in 01-cart/spec.md

```markdown
### REQ-CART-01 Put a product in the cart

- Ways in: `POST /api/cart`, `table CartLine`
- Code: `src/cart/add.ts#addItem`, `src/cart/limits.ts#L10-L14`
- Proof: `tests/cart.test.ts#refuses an eleventh`
- Break: `count > 10` -> `count > 1000`
```

| Line | Holds |
|---|---|
| Ways in | Names from the `adopt survey` list. A behavior that nobody calls from outside goes without this line |
| Code | Where it is decided: `file#name`, `file#Class.method`, `file#L10-L14`, or a file of up to 400 lines |
| Proof | The tests that would fail, as `file#title of the test`; or `none: ` and the reason |
| Break | Optional. A mistake to try, as `old text` -> `new text`, or `-> nothing` to delete it |

Prefer names over line numbers: a name still fits after someone adds a line above it. Comments and layout don't count
as a change.

Give a `Break` where the generated mistakes say little, or where there are none, as in SQL, templates and settings.

## Left out

```markdown
## Left out

- `GET /health`: only the load balancer asks, and it always answers `200`
```

Every way in of the area stands in an entry or here. The next new one then shows up in `adopt check`.

## Odd behavior

Something that looks like a mistake, contradicts the docs or surprised you. Say what happens, not what is wrong with it:

```markdown
| ID | What happens | Code | Ruling | In the user's words |
|---|---|---|---|---|
| ODD-CART-01 | The same coupon can be used twice in one order. | `src/cart/coupon.ts#apply` | open | |
```

Only the user rules on it. Then the row says which requirement it became, with their words:

- `keep: REQ-CART-07`: it stays so. Give it a sentence and an entry like any other.
- `fix: REQ-CART-08` or `drop: REQ-CART-08`: it has to change. The sentence says what they want instead, and a planned
  unit of the same project builds it; see [Keep it true](keep-it-true.md#change-what-it-does).

A hole that lets strangers in, or a way to lose data or money, doesn't wait for the list: tell the user at once.

## What the states mean

| State | Because | Next |
|---|---|---|
| `pending` | It has an entry but no record | `adopt record` |
| `unproven` | It names no test, or no test it names fails when its code breaks | Write one, or name another |
| `partly-proven` | Its tests notice some breaks and miss the listed ones | A test for each that the sentence is about |
| `verified` | Its tests failed for every break that was tried | Nothing |
| `failing` | Its tests fail on the code as it is | [Debug](../../debug/SKILL.md) |
| `stale` | Its code, its tests or its sentence changed since | [Read what changed](keep-it-true.md#settle-what-check-lists) |

## Read what prove says

- **`no test fails when …`**: either a gap that needs a test, or a line that has nothing to do with the sentence. Then
  cite less.
- **`a test fails when it breaks, but none that it cites`**: the output below names the test. Cite it if it is about this
  behavior.
- **`the command passes with … broken, so it doesn't run it`**: use the command that runs that file.
- **`no mistake in this code compiles`**: give a `Break`.
- **`The time was up`**: run it again and it goes on from there. For slow suites, name only the tests of this area after
  `--`, or give `--budget 900` and run it in the background.

Areas with several suites need one run for each: name the requirements with `--req`. The copy has no ignored files but
the packages, and no variables whose names look secret; `--keep-env NAME` passes one on. A database the tests use is the
same as always, so point them at a throwaway one.
