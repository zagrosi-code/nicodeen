"""How each property is written tells a change from what only follows: neither a wider menu nor a row that came explains what somebody wrote anew."""
import re

import pytest

from design_support import held, plain, site  # noqa: F401

APP = ".app{display:flex}.side{width:«200¦240»px;flex:none;background:#eef}main{flex:1;min-width:0;padding:20px;container-type:inline-size}"
MENU = "aside.side “Menu”: width 200px → 240px"


def both(body, style):
    """The two versions of a page that says «before¦now» wherever they differ."""
    return [plain(*(re.sub("«(.*?)¦(.*?)»", rf"\{side}", text) for text in (body, style))) for side in (1, 2)]


def beside_a_wider_menu(site, room, looks):
    """What is told of an edit next to a menu that takes 40 pixels from the room, but for the menu itself."""
    own, followed, _ = site(*both(f"<div class=app><aside class=side>Menu</aside><main>{room}</main></div>", APP + looks))
    assert any(line.startswith(MENU) for line in own), own
    return [line for line in own if not line.startswith(MENU)], followed


# Edits that come to as many pixels as the menu takes, or to half as many, and some that no property with a name of its own tells of.
EDITS = {
    "a mark in the flow": ("<div class=card>Boats</div>", ".card::before{content:'';display:block;height:«8¦4»px;background:#246}", "div.card::before: height 8px → 4px"),
    "the gap before a mark": ("<a class=go>Buy</a>", ".go{display:inline-block}.go::after{content:'→';margin-left:«8¦16»px}", "a.go::after “→”: margin 0px 0px 0px 8px → 0px 0px 0px 16px"),
    "a mark placed by hand": ("<p class=dot>Messages</p>", ".dot{position:relative}.dot::after{content:'';position:absolute;right:«8¦28»px;top:6px;width:12px;height:12px;background:#c33}", "p.dot::after: inset"),
    "a place in the style sheet": ("<p class=pin>Pinned</p>", ".pin{position:absolute;left:«900¦860»px;top:0}", "p.pin “Pinned”: inset 0px auto auto 900px → 0px auto auto 860px"),
    "a share in the page": ("<div class=share style='--share:«40¦60»%'><i></i></div>", ".share i{display:block;width:var(--share);height:6px;background:#246}", "i: width 40% → 60%"),
    "a width in the page": ("<div class=bar style='width:«1200¦1160»px'></div>", ".bar{height:6px;background:#ccc}", "div.bar: width 1200px → 1160px"),
    "where a headline breaks": ("<h3>Ship it «<br>¦»faster with «¦<br>»far less code</h3>", "", "“Ship it ↵ faster with far less code” → “Ship it faster with ↵ far less code”"),
    "a drawing": ("<svg width=100% height=100 viewBox='0 0 600 100' aria-label=Orders><path d='M0 80L300 «20¦60»L600 40' fill=none stroke=#246 /></svg>", "", "svg “Orders”: drawn differently"),
    "the hint in a field": ("<input class=field placeholder=Quay>", ".field::placeholder{color:«#999¦#c33»}", "input.field “Quay”: ::placeholder color #999999 → #cc3333"),
    "the mark of a list": ("<ul><li class=rope>Ropes</li></ul>", ".rope::marker{color:«#999¦#c33»}", "li.rope “Ropes”: ::marker color #999999 → #cc3333"),
    "the edge of letters": ("<p class=big>Quay</p>", ".big{-webkit-text-stroke:«1¦2»px #246}", "p.big “Quay”: -webkit-text-stroke-width 1px → 2px"),
    "a class with its value in brackets": ("<h4 class='type-[«32¦40»px]'>Rope</h4>", r".type-\[«32¦40»px\]{font-size:«32¦40»px}", "h4 “Rope”: font-size 32px → 40px"),
    "one that adds a mark": ("<h5 class='before:ink-[#«246¦c33»]'>Knot</h5>", r".before\:ink-\[\#«246¦c33»\]::before{content:'';display:block;height:4px;background:#«246¦c33»}", "h5::before: background-color #224466 → #cc3333"),
    "one for a state": ("<h6 class='data-[state=open]:bold' data-state=open>Hatch</h6>", r".data-\[state\=open\]\:bold[data-state=open]{letter-spacing:«1¦3»px}", "h6 “Hatch”: letter-spacing 1px → 3px"),
    "a rule for one part of the page": ("<div class=dock><b class=crane>Crane</b></div>", "@scope (.«dock¦deck»){.crane{padding-left:«40¦40»px}}", "b.crane “Crane”: padding 0px 0px 0px 40px → 0px"),
    "how full a bar is": ("<progress max=100 value=«40¦70»></progress>", "progress{width:100%}", "progress: shows 70%, was 40%"),
    "how much a gauge says": ("<meter max=100 value=«30¦80»></meter>", "meter{width:100%}", "meter: shows 80%, was 30%"),
    "where a knob stands": ("<input type=range value=«40¦70»>", "[type=range]{width:100%}", "input “70%”: “40%” → “70%”"),
    "the colour of a bar": ("<progress class=tide value=.4></progress>", ".tide{width:100%;appearance:none}.tide::-webkit-progress-value{background:«#246¦#c33»}", "progress.tide: ::-webkit-progress-value background-color #224466 → #cc3333"),
    "how far a plain ground reaches": ("<p class=ground>Pier</p>", ".ground{padding:8px;background-color:#cde;background-clip:«border-box¦content-box»}", "p.ground “Pier”: background-image none → none content-box"),
    "where a drawing's line runs": ("<svg class=route width=100% height=60 viewBox='0 0 600 60' aria-label=Route><path d='M0 50L300 «10¦40»L600 20' fill=none stroke=#246 /></svg><script>document.querySelector('.route path').style.strokeDasharray = 900</script>", "",
                                    "svg.route “Route”: drawn differently"),
    "where a card may break": ("<p class=whole>Stern</p>", ".whole{«¦break-inside:avoid»}", "p.whole “Stern”: break-inside not set → avoid"),
    "from where a list counts": ("<ol><li value=«3¦7»>Hawser</li></ol>", "", "li “Hawser”: value 3 → 7"),
    "a box that others measure themselves by": ("<div class=hold><b class=fit>Keel</b></div>", ".hold{width:50%;«container-type:inline-size¦»}.fit{font-size:4cqi}", "div.hold “Keel”: container-type inline-size → not set"),
    "what a rule asks a box for": ("<div class=tone><b class=mast>Mast</b></div>", ".tone{--tone:«calm¦wild»}@container style(--tone:wild){.mast{padding-left:12px}}", "b.mast “Mast”: padding 0px → 0px 0px 0px 12px"),
}


# What nearly every page has from Tailwind: rules that name the inside of a component beside the page, and that give the parts of a field what the page has.
BASE = """*,::before,::after,::file-selector-button{border:0 solid}html,:host{line-height:1.5;tab-size:4}input,button,::file-selector-button{font:inherit;color:inherit}ul{list-style:none}li::before{content:"– "}"""


@pytest.mark.parametrize("edit, told", [("body{font-size:«16¦18»px}", "body: font-size 16px → 18px"), ("body{color:«#111¦#c33»}", "body: color #111111 → #cc3333"), ("ul{line-height:«1.5¦1.8»}", "ul “Ada”: line-height 1.5 → 1.8, 48 → 58 px tall")])
def test_base_styles_that_reach_everything_change_with_nothing(site, edit, told):
    own, _, _ = site(*both("<ul><li>Ada</li><li>Ben</li></ul><input value=Quay><input type=file><button>Go</button>", BASE + edit))
    assert own == [told], own


COMPONENT = """<sea-button kind=«calm¦wild»><b>Go</b></sea-button><script>customElements.define("sea-button", class extends HTMLElement { connectedCallback() { this.attachShadow({mode: "open"}).innerHTML =
  "<style>:host([kind=wild]) u{padding-left:40px}::slotted(b){letter-spacing:3px}</style><u>Sail</u><i part=face>Hull</i><slot></slot>"; } });</script>"""


def test_a_component_is_told_by_the_rules_that_reach_into_it(site):
    own, _ = beside_a_wider_menu(site, COMPONENT, "sea-button::part(face){margin-left:«8¦48»px}")
    assert len(own) == 2 and "u “Sail”: padding 0px → 0px 0px 0px 40px" in own[0] and "i “Hull”: margin 0px 0px 0px 8px → 0px 0px 0px 48px" in own[1], own
    own, _ = beside_a_wider_menu(site, COMPONENT.replace("«calm¦wild»", "calm").replace("3px", "«3¦4»px"), "")
    assert len(own) == 1 and "b “Go”: letter-spacing 3px → 4px" in own[0], own


def test_an_edit_is_told_beside_another_that_could_explain_it(site):
    room, looks = ("".join(parts) for parts in zip(*((html, css) for html, css, _ in EDITS.values())))
    own, _ = beside_a_wider_menu(site, room, looks)
    assert len(own) == len(EDITS), own
    for name, (_, _, says) in EDITS.items():
        assert any(says in line for line in own), (name, own)
    # And without any of them, all of it only follows.
    assert beside_a_wider_menu(site, *(re.sub("«(.*?)¦.*?»", r"\1", text) for text in (room, looks)))[0] == []


# A state, a class or an attribute that a rule asks for besides a place among others. Each time something new stands there too, by which alone such a rule may fit others.
NEW = "«¦<li>New</li>»"
ASKED = {
    "a box that is ticked": ("<div>«¦<p>New</p>»<input type=checkbox«¦ checked»><label>Ropes</label></div>", "input:checked + label{color:#c33}", "label “Ropes”: color #111111 → #cc3333"),
    "more room between rows": (f"<ul class=rows-«4¦8»>{NEW}<li>Ada</li><li>Ben</li></ul>", ".rows-4>*+*{margin-top:16px}.rows-8>*+*{margin-top:32px}", "li:nth-of-type(3) “Ben”: margin 16px 0px 0px → 32px 0px 0px"),
    "a table that got stripes": ("<table class='«¦striped»'>«¦<tr><td>New</td></tr>»<tr><td>Cleo</td></tr><tr><td>Dora</td></tr></table>", ".striped tr:nth-child(even) td{background:#eef}", "td “Cleo”: background-color transparent → #eeeeff"),
    "a button that is open": ("<div>«¦<p>New</p>»<button aria-expanded=«false¦true»>More</button><p class=more>Words</p></div>", "[aria-expanded=true] + .more{padding-left:24px}", "p.more “Words”: padding 0px → 0px 0px 0px 24px"),
    "a row that holds what is ticked": ("<ul class=picks>«¦<li>New</li>»<li>Quay <input type=radio«¦ checked»></li></ul>", ".picks li:has(:checked){background:#efe}", "li:nth-of-type(2) “Quay”: background-color transparent → #eeffee"),
    "a badge without a number": ("<p>«¦<b>New</b> »<b class=badge>«3¦»</b> boats</p>", ".badge{display:inline-block;width:20px;height:20px;background:#246}.badge:empty{background:#c33}", "b.badge: "),
}


@pytest.mark.parametrize("name", ASKED)
def test_what_a_rule_asks_for_besides_a_place_is_no_place(site, name):
    body, looks, says = ASKED[name]
    own, _, _ = site(*both(body, "body{color:#111}ul,ol{padding:0;list-style:none}" + looks))
    assert any(says in line for line in own), own


# What a build names anew each time, for the same look.
BUILT = {"modules": ("<li class=row_{0}>", ".row_{0}"), "scoped": ("<li class='row svelte-{0}'>", ".row.svelte-{0}"), "marked": ("<li class=row data-v-{0}>", ".row[data-v-{0}]")}


@pytest.mark.parametrize("name", BUILT)
def test_a_build_that_names_its_classes_anew_changed_no_stripe(site, name):
    row, rule = BUILT[name]
    old, new = (plain(f"<ul>{''.join(row.format(build) + one for one in names)}</ul>", "li{list-style:none}" + f"{rule.format(build)}:nth-child(even){{background:#eef}}{rule.format(build)}:not(:last-child){{border-bottom:1px solid #ccc}}")
                for build, names in (("x7y8z9", ["Ada", "Ben"]), ("a1b2c3", ["Eve", "Ada", "Ben"])))
    own, followed, _ = site(old, new)
    assert len(own) == 1 and own[0].endswith("“Eve”: new") and sum("background-color" in line for line in followed) == 2, (own, followed)


# Ways to write one rule: for the letters in an element of that class, whose size goes by the room there is.
KINDS = {
    "plain": "p.plain>b{font-size:@}", "nested": ".nested{>b{font-size:@}}", "layer": "@layer base{.layer>b{font-size:@}}", "media": "@media(min-width:900px){.media>b{font-size:@}}", "supports": "@supports(display:grid){.supports>b{font-size:@}}",
    "container": "@container(min-width:900px){.container>b{font-size:@}}", "list": ":is(.list,.other)>b{font-size:@}", "md:w-1/2": r".md\:w-1\/2>b{font-size:@}", "attribute": "[title='a, b']>b{font-size:@}", "token": ".token{--size:@}.token>b{font-size:var(--size)}",
}
# The same in a component: in its own rules, in rules that reach out of it, and in a sheet that a script adopts.
PART = """<quay-boat><b>slotted</b></quay-boat><script>customElements.define("quay-boat", class extends HTMLElement { connectedCallback() { const root = this.attachShadow({mode: "open"}), sheet = new CSSStyleSheet();
  root.innerHTML = "<style>i{font-size:@}::slotted(b){font-size:@}</style><i>inside</i><u>adopted</u><slot></slot>"; sheet.replaceSync("u{font-size:@}"); root.adoptedStyleSheets = [sheet]; } });</script>"""


def test_letters_that_go_by_the_room_follow_however_their_rule_is_written(site):
    room = "".join(f"<p class='{name}' title='a, b'><b>{name}</b></p>" for name in KINDS) + "<p style='font-size:@' class=inline>inline</p>"
    looks = "".join(KINDS.values())
    assert beside_a_wider_menu(site, room.replace("@", "3cqi"), looks.replace("@", "3cqi"))[0] == []
    own, _ = beside_a_wider_menu(site, room.replace("@", "«3¦2.5»cqi"), looks.replace("@", "«3¦2.5»cqi"))
    assert len(own) == 1 and own[0].startswith(f"{len(KINDS) + 1} × ") and "font-size 36px → 29px" in own[0], own
    assert beside_a_wider_menu(site, PART.replace("@", "3cqi"), "")[0] == []
    own, _ = beside_a_wider_menu(site, PART.replace("@", "«3¦2.5»cqi"), "")
    assert len(own) == 1 and own[0].startswith("3 × ") and "font-size 36px → 29px" in own[0], own


def test_what_goes_by_the_type_size_follows_it_and_a_number_that_somebody_wrote_does_not(site):
    own, _, _ = site(*both("<p class=mark>Rope</p>", "body{line-height:«1.5¦1.6»}.mark::before{content:'+ '}"))
    assert own == ["body: line-height 1.5 → 1.6"], own  # Of what comes before a word the browser gives only pixels.
    looks = "html{font-size:«16¦18»px}.em{padding:1.5rem;border-radius:.5rem;box-shadow:0 .25rem 1rem #0003;letter-spacing:.02em}.em::before{content:'';display:block;width:1em;height:1em;background:#246}.own{padding:«24¦27»px}"
    own, _, _ = site(*both("<div class=em>Boats</div><div class=own>Quay</div>", looks))
    assert own == ["html: font-size 16px → 18px", "div.own “Quay”: padding 24px → 27px, 72 → 78 px tall"], own
