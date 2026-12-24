"""How each property is written tells a change from what only follows: neither a wider menu nor a row that came explains what somebody wrote anew."""
import re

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
}


def test_an_edit_is_told_beside_another_that_could_explain_it(site):
    room, looks = ("".join(parts) for parts in zip(*((html, css) for html, css, _ in EDITS.values())))
    own, _ = beside_a_wider_menu(site, room, looks)
    assert len(own) == len(EDITS), own
    for name, (_, _, says) in EDITS.items():
        assert any(says in line for line in own), (name, own)
    # And without any of them, all of it only follows.
    assert beside_a_wider_menu(site, *(re.sub("«(.*?)¦.*?»", r"\1", text) for text in (room, looks)))[0] == []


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
    looks = "html{font-size:«16¦18»px}.em{padding:1.5rem;border-radius:.5rem;box-shadow:0 .25rem 1rem #0003;letter-spacing:.02em}.em::before{content:'';display:block;width:1em;height:1em;background:#246}.own{padding:«24¦27»px}"
    own, _, _ = site(*both("<div class=em>Boats</div><div class=own>Quay</div>", looks))
    assert own == ["html: font-size 16px → 18px", "div.own “Quay”: padding 24px → 27px, 72 → 78 px tall"], own
