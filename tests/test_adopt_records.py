"""An adopted area is bound to its code: what changes, moves, vanishes or is new is said, and nothing else is."""

from __future__ import annotations

import json
import shutil

import pytest

from adopt_support import APP, BRIEF, CART, ENTRIES, adopt, adopted_shop, edit, helper, shop, shown
from test_undo import write

SPEC, PRODUCT = "docs/product/01-cart/spec.md", "docs/product/requirements.md"


@pytest.fixture
def root(tmp_path):
    return adopted_shop(tmp_path)


def found(root, *args):
    """The findings of the cart, and those of no area."""
    report = adopt(root, "check", *args)[1]
    return [*report["areas"][0]["findings"], *report["findings"]]


def states(root):
    return {own: row["state"] for own, row in adopt(root, "check")[1]["areas"][0]["requirements"].items()}


def test_an_area_begins_with_a_row_and_a_spec_that_agree(tmp_path):
    shop(tmp_path)
    code, noted = adopt(tmp_path, "area", "Sign in", "--covers", "/health", "--later")
    assert code == 0 and noted["area"] == "01-sign-in" and noted["spec"] is None
    code, begun = adopt(tmp_path, "area", "cart", "--covers", "/cart", "--covers", "`src/cart.ts`")
    assert code == 0 and [one["name"] for one in begun["list"]] == ["DELETE /cart", "POST /cart"]
    manifest, spec = (tmp_path / "docs/product/project-manifest.md").read_text(encoding="utf-8"), (tmp_path / "docs/product/02-cart/spec.md").read_text(encoding="utf-8")
    assert "01-sign-in\n02-cart\nEND_MANIFEST" in manifest
    assert "| 02-cart | none yet | none | `/cart`, `src/cart.ts` | /nicodeen:adopt @docs/product/02-cart/spec.md |" in manifest
    assert "\nBoundary: `/cart`, `src/cart.ts`\n" in spec and "\nDependencies: none\n" in spec
    assert adopt(tmp_path, "check")[1]["waiting"] == {"01-sign-in": 1}
    assert adopt(tmp_path, "area", "cart", "--covers", "/cart")[0] == 0  # A border that the user corrects changes in both places.
    assert "| `/cart` |" in (tmp_path / "docs/product/project-manifest.md").read_text(encoding="utf-8") and "\nBoundary: `/cart`\n" in (tmp_path / "docs/product/02-cart/spec.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("args,error", [
    (("cart",), "Say what belongs to it, as in --covers '/api/cart' --covers 'src/cart/**' --covers 'table Cart*'."),
    (("cart", "--covers", "/carts"), "/carts covers no way in and no file. Try it with adopt survey --covers '/carts'."),
    (("cart", "--covers", "/(cart|x)"), "'/(cart|x)' can't stand in a table: write a * for what it holds."),
    (("!", "--covers", "/cart"), "Give the area a name that a product person would use, such as sign-in.")])
def test_an_area_that_would_cover_nothing_is_refused(tmp_path, args, error):
    shop(tmp_path)
    assert adopt(tmp_path, "area", *args) == (1, {"success": False, "status": "invalid", "error": error})
    assert not (tmp_path / "docs").exists()


def test_a_clean_area_passes(root):
    code, report = adopt(root, "check")
    assert (code, report["status"], report["findings"], report["areas"][0]["findings"]) == (0, "clean", [], [])
    assert states(root) == {"REQ-CART-01": "unproven", "REQ-CART-02": "unproven"}
    assert report["in_no_area"] == {"ways": 1, "examples": ["GET /health"]}
    said = shown(root, "check")
    assert "01-cart: 2 requirements: 2 unproven" in said and "  REQ-CART-02 Empty the cart: unproven. no test calls it yet" in said
    assert "| 01-cart | REQ-CART-01, REQ-CART-02 | none |" in (root / "docs/product/project-manifest.md").read_text(encoding="utf-8")


def test_changed_code_makes_its_requirement_stale(root):
    since = json.loads((root / "docs/product/01-cart/observed.json").read_text(encoding="utf-8"))["requirements"]["REQ-CART-01"]["commit"]
    edit(root, "src/cart.ts", "count > 10", "count > 100")
    assert states(root) == {"REQ-CART-01": "stale", "REQ-CART-02": "unproven"}
    assert found(root) == [f"REQ-CART-01 may no longer be true: src/cart.ts#addItem changed since {since[:9]}. See it with git diff {since[:9]} -- src/cart.ts tests/cart.test.ts."]
    code, report = adopt(root, "record", "--area", "01-cart")  # Nobody said that they looked at it.
    assert code == 1 and report["recorded"] == []
    edit(root, PRODUCT, "at most ten", "at most a hundred")
    code, report = adopt(root, "record", "--area", "01-cart", "--req", "REQ-CART-01")
    assert (code, report["recorded"]) == (0, ["REQ-CART-01"])


def test_comments_layout_and_other_code_change_nothing(root):
    write(root, {"src/cart.ts": "// The cart.\nconst first = 1;\n" + CART.replace("  await db.items.insert({ id, count });", "\n  // Keep it.\n  await db.items.insert({\n    id,\n    count,\n  });")})
    assert adopt(root, "check")[0] == 0


@pytest.mark.parametrize("change,finding", [
    (lambda root: edit(root, PRODUCT, "at most ten", "at most nine"), "its sentence in the brief changed since"),
    (lambda root: edit(root, "src/cart.ts", "function addItem", "function putItem"), "src/cart.ts defines no addItem, but was recorded"),
    (lambda root: edit(root, SPEC, "`src/cart.ts#addItem`", "`src/cart.ts#addItem`, `src/app.ts#app`"), "src/app.ts#app was not recorded"),
    (lambda root: edit(root, SPEC, "`src/cart.ts#emptyCart`", "`src/app.ts#L6`"), "src/app.ts#L6 was not recorded; src/cart.ts#emptyCart is no longer cited"),
    (lambda root: (root / "src/cart.ts").unlink(), "src/cart.ts is not there, but was recorded")])
def test_whatever_a_requirement_rests_on_counts(root, change, finding):
    change(root)
    assert any("may no longer be true" in one and finding in one for one in found(root)), found(root)


def test_code_that_moved_says_where_it_went(root):
    write(root, {"src/cart.ts": 'export * from "./items";\n', "src/items.ts": CART})
    assert "The same code stands at src/items.ts#addItem now." in found(root)[0]


def test_lines_that_only_shifted_stay_true_and_say_so(root):
    edit(root, SPEC, "`src/cart.ts#emptyCart`", "`src/cart.ts#L10-L13`")
    assert adopt(root, "check")[0] == 0  # The same code by another name.
    assert adopt(root, "record", "--area", "01-cart", "--req", "REQ-CART-02")[0] == 0
    write(root, {"src/cart.ts": "const first = 1;\n" + CART})
    code, report = adopt(root, "check")
    assert (code, report["areas"][0]["notes"]) == (0, ["REQ-CART-02: src/cart.ts#L10-L13 is now src/cart.ts#L11-L14; correct the spec."])


def test_new_and_vanished_ways_in_are_found(root):
    edit(root, "src/app.ts", 'app.delete("/cart", emptyCart);', 'app.delete("/cart/all", emptyCart);\napp.put("/cart", addItem);')
    assert found(root) == ["New way in: DELETE /cart/all (src/cart.ts:10). Name it in a requirement, or under Left out with a reason.",
                           "New way in: PUT /cart (src/cart.ts:3). Name it in a requirement, or under Left out with a reason.",
                           "Gone: REQ-CART-02 names DELETE /cart, which is not there now. DELETE /cart/all is new: has it a new name?"]
    edit(root, SPEC, "## Left out\n", "## Left out\n\n- `PUT /cart`: the old app still sends it, see src/app.ts\n- `/cart/*`: nothing links to it\n")
    edit(root, SPEC, "- Ways in: `DELETE /cart`", "- Ways in: `DELETE /cart/all`")
    assert found(root) == []


def test_a_way_in_has_to_lead_to_the_cited_code(root):
    edit(root, SPEC, "- Ways in: `POST /cart`", "- Ways in: `POST /cart`, `GET /health`")
    write(root, {"src/health.ts": "export function health(req, res) { res.end(); }\n", "src/app.ts": APP.replace("(req, res) => res.end()", "health").replace('from "./cart";', 'from "./cart";\nimport { health } from "./health";')})
    assert found(root) == ["REQ-CART-01 names GET /health, which src/health.ts:1 answers, but cites no code there."]


@pytest.mark.parametrize("sentence,finding", [
    ("Adding a product probably puts it into the cart.", "REQ-CART-01 guesses (probably): read the code or run it, then say what happens, or list it as odd."),
    ("Adding a product should put it into the cart.", "REQ-CART-01 says what is wanted (should), not what happens today."),
    ("Adding a product to the cart is handled correctly.", "REQ-CART-01 says 'correctly': say what happens instead."),
    ("Adds products.", "REQ-CART-01 says too little: who does what, and what happens then?"),
    ('A cart that is full shows "You might want to pay first" and stays as it is.', None)])
def test_a_sentence_says_what_happens(root, sentence, finding):
    write(root, {PRODUCT: BRIEF.replace("Whoever posts a product and a count of at most ten gets it into the cart and the answer 201.", sentence)})
    assert (finding in found(root)) if finding else not any("guesses" in one for one in found(root))


@pytest.mark.parametrize("old,new,finding", [
    ("- Code: `src/cart.ts#emptyCart`\n", "", "REQ-CART-02: say where it lives, as in Code: `src/cart.ts#addItem`."),
    ("- Proof: none: no test calls it yet", "- Proof: none", "REQ-CART-02: name the test that proves it, or write Proof: none, and why."),
    ("### REQ-CART-02 Empty the cart", "### REQ-CART-02", "REQ-CART-02: give it a title of a few words."),
    ("### REQ-CART-02 Empty the cart", "### REQ-CART-01 Empty the cart", "REQ-CART-01 has two entries."),
    ("### REQ-CART-02 Empty the cart", "### REQ-CART-03 Empty the cart", "REQ-CART-03 has no line in the brief: say there in one sentence what the product does."),
    ("### REQ-CART-02 Empty the cart", "### REQ-CART-03 Empty the cart", "REQ-CART-02 stands in the brief, but no area and no planned unit has it."),
    ("- Proof: none: no test calls it yet", "- Proof: none: no test calls it yet\n- Break: `deleteAll` to `delete`", "REQ-CART-02: write a break as `old text` -> `new text`, both in backticks."),
    ("## Left out\n", "## Left out\n\n- `GET /health`\n", "Under Left out, write each way in with its reason, as in - `GET /debug`: only answers in development. This does not: - `GET /health`")])
def test_an_entry_that_says_too_little_is_named(root, old, new, finding):
    edit(root, SPEC, old, new)
    assert finding in found(root)


ODD = "|---|---|---|---|---|\n"


@pytest.mark.parametrize("row,finding,note", [
    ("| ODD-CART-01 | Emptying needs no sign-in. | `src/cart.ts#emptyCart` | open | |", None, "ODD-CART-01 waits for the user: Emptying needs no sign-in. Keep, fix or drop?"),
    ("| ODD-CART-01 | Emptying needs no sign-in. | `src/cart.ts#emptyCart` | keep: REQ-CART-02 | it is a kiosk |", None, None),
    ("| ODD-CART-01 | Emptying needs no sign-in. | `src/cart.ts#emptyCart` | keep: REQ-CART-02 | |", "ODD-CART-01: only the user rules on odd behavior; quote their words.", None),
    ("| ODD-CART-01 | Emptying needs no sign-in. | `src/cart.ts#emptyCart` | fix | do it |", "ODD-CART-01: name the requirement that its ruling became, as in fix: REQ-CART-07.", None),
    ("| ODD-CART-01 | Emptying needs no sign-in. | `src/cart.ts#emptyCart` | fix: REQ-CART-09 | do it |", "ODD-CART-01 became REQ-CART-09, which the brief does not state.", None),
    ("| ODD-CART-01 | Emptying needs no sign-in. | `src/cart.ts#gone` | open | |", "ODD-CART-01: src/cart.ts defines no gone.", None),
    ("| 1 | Emptying needs no sign-in. | `src/cart.ts#emptyCart` | later | |", "1 under Odd behavior needs an ID such as ODD-CART-01 and a ruling: open, keep, fix or drop.", None)])
def test_odd_behavior_waits_for_the_user(root, row, finding, note):
    write(root, {SPEC: (root / SPEC).read_text(encoding="utf-8").replace(ODD, f"{ODD}{row}\n")})
    code, report = adopt(root, "check")
    assert report["areas"][0]["findings"] == ([finding] if finding else []) and code == bool(finding)
    assert note is None or note in report["areas"][0]["notes"]


def test_a_later_change_meets_the_area_as_a_rule(root):
    def met(touched):
        rules = json.loads(helper("rules", "select", "--target-dir", str(root), "--touched", touched)[1])["rules"]
        return [one for one in rules if one["id"] == "OBSERVED-01-cart"]

    [rule] = met("src/cart.ts")
    assert rule["level"] == "MUST" and "REQ-CART-01 Put a product in the cart; REQ-CART-02 Empty the cart" in rule["text"] and "`docs/product/requirements.md`" in rule["text"]
    assert met("src/app.ts") == []
    write(root, {SPEC: (root / SPEC).read_text(encoding="utf-8").replace(ENTRIES, "")})
    adopt(root, "record", "--area", "01-cart")
    assert not list((root / ".nicodeen/rules").glob("observed-*"))


def test_a_record_of_another_release_is_refused_not_overwritten(root):
    path = root / "docs/product/01-cart/observed.json"
    text = path.read_text(encoding="utf-8").replace('"version": 1', '"version": 9')
    path.write_text(text, encoding="utf-8")
    assert "is no record this release of nicodeen can read" in found(root)[0]
    code, report = adopt(root, "record", "--area", "01-cart")
    assert code == 1 and "is no record this release" in report["error"] and path.read_text(encoding="utf-8") == text


def test_the_list_works_from_another_checkout_and_without_git(root, tmp_path_factory):
    other = tmp_path_factory.mktemp("other") / "shop"
    shutil.copytree(root, other, ignore=shutil.ignore_patterns(".git"))
    code, report = adopt(other, "check")
    assert code == 0, report
    edit(other, "src/cart.ts", "count > 10", "count > 11")
    assert adopt(other, "check")[0] == 1
