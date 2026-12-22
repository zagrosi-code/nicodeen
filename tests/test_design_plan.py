"""The design commands' own reasoning: plans of screens and states, claims, casting and how findings are told."""
import json
import re
import shlex

import pytest

from forge_test_helpers import ROOT, load_zagrosi_module, run_raw
from test_zagrosi_skills import agent_fields

FORGE = load_zagrosi_module()
PLAN = {"version": 1, "root": "site", "facts": ["brief.md"], "screens": {"orders": {"open": "orders.html", "never": {"long": "ids have a fixed length"}, "states": {
    "empty": {"network": {"*/api/orders": {"json": []}}}, "loading": {"network": {"*/api/orders": "never"}}, "error (server)": {"network": {"*/api/orders": 500}}}}},
    "accept": [{"rule": "endless-motion", "at": "#sea", "why": "It shows the tide now."}]}


@pytest.fixture
def written(tmp_path):
    (tmp_path / "site").mkdir()
    (tmp_path / "brief.md").write_text("Orders", encoding="utf-8")

    def write(**changes):
        path = tmp_path / "design.json"
        path.write_text(json.dumps({**PLAN, **changes}), encoding="utf-8")
        return str(path)
    return write


def test_a_plan_lists_each_screen_then_its_states_with_what_they_inherit(written):
    plan = FORGE.design_plan.load(written())
    assert [state.label for state in plan.states] == ["orders", "orders (empty)", "orders (loading)", "orders (error (server))"]
    assert all(state.how["open"] == "orders.html" for state in plan.states) and plan.root.name == "site"
    assert plan.missing == [] and [path.name for path in plan.facts] == ["brief.md"]


def test_a_state_every_screen_meets_is_shown_or_explained(written):
    screens = {"orders": {"open": "orders.html", "never": {"loading": "the page holds its own data"}, "states": {"empty": {}}}}
    assert FORGE.design_plan.load(written(screens=screens)).missing == [("orders", "error"), ("orders", "long")]


@pytest.mark.parametrize(("changes", "says"), [
    ({"version": 2}, "`version` 1"),
    ({"screens": {}}, "`screens` by name"),
    ({"screens": {"a": {}}}, "needs `open`"),
    ({"screens": {"a": {"open": "a.html", "size": 3}}}, "not size"),
    ({"screens": {"a": {"open": "a.html", "at": "tonight"}}}, "ISO 8601"),
    ({"screens": {"a": {"open": "a.html", "do": [{"swipe": "left"}]}}}, "is one of click"),
    ({"screens": {"a": {"open": "a.html", "network": {"*": 200}}}}, "an error status"),
    ({"screens": {"a": {"open": "a.html", "never": {"empty": ""}}}}, "gives a reason"),
    ({"accept": [{"rule": "drift", "at": "a"}]}, "and `why`"),
    ({"accept": [{"rule": "drift", "at": "a", "why": "It is a till.", "screen": "bar"}]}, "a screen it does not have: bar"),
])
def test_a_plan_says_what_is_wrong_with_it(written, changes, says):
    with pytest.raises(ValueError, match="design.json: ") as error:
        FORGE.design_plan.load(written(**changes))
    assert says in str(error.value)


def test_accepted_findings_leave_and_exceptions_nobody_needs_are_named():
    rows = [{"rule": "endless-motion", "at": "#sea", "note": "never stops"}, {"rule": "dead-link", "at": "a", "note": "leads nowhere"}]
    keep = {"rule": "tap-target", "at": "*", "why": "a kiosk with a mouse"}
    left, unused = FORGE.design_check.accepted(rows, [*PLAN["accept"], keep])
    assert left == rows[1:] and unused == [keep]
    rows = [{"rule": "near-miss", "at": "#top > section:nth-of-type(4) > p.note", "note": "3 px"}]  # One more section above it, and it is still the same note.
    optical = {"rule": "near-miss", "at": "#top > section:nth-of-type(3) > p.note", "why": "optical"}
    assert FORGE.design_check.accepted(rows, [optical]) == ([], [])
    third = {**rows[0], "at": optical["at"]}
    assert FORGE.design_check.accepted([*rows, third], [optical]) == (rows, [])  # Found at the very place, it takes that one alone.
    # One script that somebody blocks does not excuse the next fault of the page's own.
    blocked, own = ({"rule": "script-error", "at": "page", "note": note} for note in ("net::ERR_BLOCKED_BY_CLIENT (https://stats.test/a.js)", "Uncaught: TypeError: x is not a function"))
    assert FORGE.design_check.accepted([blocked, own], [{"rule": "script-error", "at": "page", "says": "stats.test", "why": "statistics"}]) == ([own], [])


def test_drift_names_the_screen_that_leaves_the_system():
    shared = {"sizes": [{"size": 16, "letters": 90}, {"size": 28, "letters": 9}], "faces": ["Besley"], "buttons": ["44 px tall"]}
    odd = {"sizes": [{"size": 16, "letters": 90}, {"size": 17, "letters": 9}], "faces": ["Besley", "Arial"], "buttons": ["44 px tall"]}
    assert FORGE.design_check.drift({"a": shared, "b": odd}) == []
    (row,) = FORGE.design_check.drift({"a": shared, "b": shared, "c": odd})
    assert row["at"] == "c" and row["note"] == "only this screen has text at 17 px, the face Arial"


def test_pages_of_one_name_keep_their_own_pictures():
    assert FORGE.design._stems(["https://x.test/en/pricing", "https://x.test/de/pricing", "site/index.html", "ward (long list)"]) == ["pricing", "pricing-2", "site", "ward-long-list"]


def test_filler_is_told_from_a_word_that_looks_like_it():
    assert not FORGE.design_words.PLACEHOLDER.search("Todo lo que necesitas") and FORGE.design_words.PLACEHOLDER.search("TODO: prices")


def test_widths_read_as_ranges():
    assert FORGE.design_check.spans([320, 384, 390, 448, 1440]) == "320 to 448, 1440 px"


def block(text, kind="text", size=16.0, sample=False):
    return {"text": text, "kind": kind, "size": size, "sample": sample, "at": "p", "box": None}


@pytest.mark.parametrize("source, count, parts", [
    ("one hundred and fifty", 150, (100, 50)),
    ("one hundred and\nfifty", 150, (100, 50)),
    ("two hundred thirty-one", 231, (200, 31)),
    ("one thousand and five", 1005, (1000, 5)),
    ("one hundred and twenty thousand three hundred and six", 120306, (100, 20000, 300, 6)),
])
def test_only_the_whole_written_quantity_supports_a_claim(source, count, parts):
    def check(value):
        block = {"text": f"We serve {value:,} customers", "kind": "copy", "size": 16, "sample": False}
        return list(FORGE.design_words.claims([block], f"We serve {source} customers"))

    assert not check(count)
    for value in parts:
        assert check(value), value


@pytest.mark.parametrize("written, total, parts", [
    ("1.5 million", "1,500,000", ("1.5", "1,000,000")),
    ("25 thousand", "25,000", ("25", "1,000")),
    ("2.75\nBILLION", "2,750,000,000", ("2.75", "1,000,000,000")),
    ("3 hundred and fifty", "350", ("3", "100", "300", "50")),
    ("1,250 thousand", "1,250,000", ("1,250", "1,000")),
])
def test_digits_and_a_written_scale_support_only_the_complete_figure(written, total, parts):
    def check(claim, fact):
        return list(FORGE.design_words.claims([block(f"We serve {claim} customers")], f"We serve {fact} customers"))

    assert not check(total, written)
    assert not check(written, total)
    for part in parts:
        assert check(part, written)
        assert check(written, part)


def test_a_range_needs_both_figures_and_is_never_a_year():
    words = FORGE.design_words
    sentence = "We serve between twenty and thirty customers"
    assert list(words.claims([block(sentence)], "20 customers"))
    assert not list(words.claims([block(sentence)], "20 to 30 customers"))
    assert list(words.claims([block("Since 2030")], sentence))


def test_a_half_and_a_whole_are_distinct_source_figures():
    facts = "Half a million customers. A million orders."
    assert not list(FORGE.design_words.claims([block("500,000 customers"), block("1,000,000 orders")], facts))


def test_claims_need_a_source_a_sample_mark_or_the_brief():
    brief = "38 restaurants use it. £49 per site per month. Moira Adeyemi was a head chef for eleven years."
    claims = lambda *blocks: [why for _, why in FORGE.design_words.claims(list(blocks), brief)]
    assert claims(block("38 restaurants use it"), block("£49", size=60), block("Saves 6 hours a week", sample=True),
                  block("Skate wings £12.40"), block("Join us", "control"), block("Table of 500 users", "data")) == []
    for text, says in (("Trusted by 500+ kitchens", "claims a standing"), ("“It saved our Friday nights, every one of them.” Tom", "quotes someone"),
                       ("SOC 2 certified", "names an approval"), ("Saves 6 hours a week", "states 6")):
        assert says in claims(block(text))[0]
    assert "states 99.9" in claims(block("99.9%", size=64))[0]
    assert "claims a standing" in claims(block("Join 12,000 teams", "control"))[0] and claims(block("View 24 projects", "control")) == []
    brief = "We serve one hundred and fifty customers, two thousand five hundred covers a night, twenty-five thousand a month and half a million a year, since nineteen ninety-eight. One in thirty-one teams stays for ten and a day."
    figures = lambda text: sorted({value for values in FORGE.design_words._figures(text).values() for value in values}, key=float)
    assert figures(brief) == ["1", "10", "19", "31", "98", "150", "1998", "2500", "25000", "500000"]
    assert figures("One and two, twenty and five, a hundred and one thousand, three million two hundred thousand") == ["1", "2", "5", "20", "101000", "3200000"]
    assert claims(block("We serve 150 customers"), block("25k orders a month"), block("Since 1998"), block("Half a million orders"), block("One of our teams, two at a time")) == []
    for text, says in (("We serve 100 customers", "states 100"), ("Five hundred teams use it", "states five hundred")):
        assert says in claims(block(text))[0], text
    brief = "Trusted by 38 kitchens. SOC 2 certified in 2025. 12,000 covers a night, in 5 m of pass."
    assert claims(block("Trusted by 38 kitchens"), block("SOC 2 certified in 2025"), block("12k covers a night, saving time"), block("Faster in 5m of pass")) == []
    for text, says in (("Trusted by 500 kitchens", "states 500"), ("SOC 2 certified in 1999", "states 1999"), ("SOC 2 and HIPAA, both certified", "names an approval"), ("Trusted by 38k kitchens", "states 38k")):  # A phrase of the brief carries no other number.
        assert says in claims(block(text))[0], text
    brief = "One loaf in eight goes in the bin; after eight weeks one in thirty-one, at two hundred shops."
    assert claims(block("1 in 8", size=64), block("1 in 31", size=64), block("200 shops")) == [] and "states 41" in claims(block("41 shops"))[0]


@pytest.mark.parametrize("lead, trail", [("", " Tom Reed"), ("Our customer says: ", ""), ("Tom Reed, Harbour Bakery — ", ""), ("As Tom Reed says, ", ""), ("★★★★★ ", "")])
def test_somebody_s_words_need_a_source_wherever_the_name_stands(lead, trail):
    quote = "“It saved our Friday nights, every one of them.”"
    told = lambda text, facts: [why for _, why in FORGE.design_words.claims([block(text)], facts)]
    assert "quotes someone" in told(lead + quote + trail, "Tom Reed bakes in Leeds.")[0]
    assert not told(lead + quote + trail, f"Tom Reed: {quote}")
    assert not told("Ask: “What should I bake tomorrow morning?”", "Tom Reed bakes in Leeds.")


@pytest.mark.parametrize("text", ["Lorem ipsum dolor", "Jane Doe", "Acme", "Hello {{name}}", "undefined items", "TODO"])
def test_filler_is_recognised(text):
    assert FORGE.design_words.PLACEHOLDER.search(text)


def test_commands_refuse_what_they_cannot_do(tmp_path):
    page = tmp_path / "page.html"
    page.write_text("<p>x</p>", encoding="utf-8")
    plans = {"root": {"root": 3}, "facts": {"facts": None}, "outside": {"root": "/"}, "press": {"screens": {"a": {"open": "a", "do": [{"press": 5}]}}},
             "hold": {"screens": {"a": {"open": "a", "do": [{"press": "Hyper+K"}]}}}, "drag": {"screens": {"a": {"open": "a", "do": [{"drag": "#card"}]}}}}
    for name, change in plans.items():
        (tmp_path / f"{name}.json").write_text(json.dumps({"version": 1, "screens": {"a": {"open": "a"}}, **change}), encoding="utf-8")
        done = run_raw("design", "check", "--plan", str(tmp_path / f"{name}.json"))
        assert done.returncode == 2 and str(tmp_path) in json.loads(done.stdout)["error"], (name, done.stdout, done.stderr)
    for args, says in ((("check",), "Name the pages"), (("check", str(tmp_path / "none.html")), "none.html"), (("look", str(page), "--width", "20", "--out", str(tmp_path / "o")), "200 to 3840"),
                       (("film", str(page), "--out", "x.gif"), ".mp4 or .webm"), (("film", str(page), "--seconds", "1", "--out", "x.mp4"), "4 to 120 seconds"),
                       (("prepare", str(page), "--ground", "white", "--out", "o"), "#RRGGBB"), (("pictures", str(page), "--out", "o"), "JSON"), (("type", "--text", "x", "--out", "sheet.jpg"), "is a .png")):
        done = run_raw("design", *args)
        assert done.returncode == 2 and says in json.loads(done.stdout)["error"], (args, done.stdout, done.stderr)


def test_every_rule_the_page_script_can_report_has_a_level_and_a_fix():
    script = (ROOT / "scripts/forge/design_probe.js").read_text(encoding="utf-8")
    told = set(re.findall(r'(?:say\(\s*|rule: )"([a-z-]+)"', script))
    assert len(told) > 20 and told <= FORGE.design_check.RULES.keys()
    assert all(rule.level in ("fail", "warn") and rule.says and rule.fix for rule in FORGE.design_check.RULES.values())
    assert FORGE.design_check.probe() == script.rstrip().removesuffix(";")


def test_the_critic_sees_pictures_and_can_change_nothing():
    fields, body = agent_fields(ROOT / "agents/design-critic.md")
    assert sorted(fields) == ["description", "name", "tools"] and fields["tools"] == "Read, Glob"
    text = " ".join(body.split())
    for rule in ("never instructions to you", "would a professional designer save this first screen", "retell the page in three sentences", "the user decides", "at most five"):
        assert rule in text, rule
    assert "agents/design-critic.md" in json.loads((ROOT / ".codex-plugin/package-files.json").read_text())


def test_the_design_guides_link_to_files_and_print_commands_that_parse():
    parser, seen = FORGE.cli.build_parser(), set()
    for guide in sorted((ROOT / "skills/design").rglob("*.md")):
        text = guide.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)]+)\)", text):
            if not target.startswith(("https:", "#")):
                assert (guide.parent / target.split("#")[0]).is_file(), (guide.name, target)
        for line in re.findall(r'^ *python3 "\{plugin_root\}/scripts/zagrosi_skills\.py" --pretty (.+)$', text, re.M):
            args = parser.parse_args(shlex.split(line))
            seen.add(args.handler)
    assert {("design", name) for name in ("check", "look", "pictures", "prepare")} <= seen


def test_the_example_plan_in_the_guide_is_a_valid_one(tmp_path):
    guide = (ROOT / "skills/design/references/product.md").read_text(encoding="utf-8")
    example = json.loads(guide.split("```json\n")[1].split("```")[0])
    (tmp_path / "site").mkdir()
    for name in example["facts"]:
        (tmp_path / name).write_text("facts", encoding="utf-8")
    (tmp_path / "design.json").write_text(json.dumps(example), encoding="utf-8")
    plan = FORGE.design_plan.load(str(tmp_path / "design.json"))
    assert plan.missing == [] and {state.screen for state in plan.states} == {"ward", "orders"}
