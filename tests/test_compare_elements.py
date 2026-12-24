"""What `design compare` says of one change to a page: each fault is planted alone, and nothing but it may be told."""
import pytest

from design_support import FORGE, LAPTOP, PHONE, held, server  # noqa: F401

PAGE = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width"><title>Team</title><link rel=stylesheet href=styles.css>
<header class=bar><a class=brand href=#>Harbour</a><button class="button primary">Invite</button></header>
<main><h1>Team</h1><p class=lead>Everyone here.</p>
<ul class=people><li class=person><b>Ada Brook</b><button class=button>Edit</button></li><li class=person><b>Ben Moss</b><button class=button>Edit</button></li><li class=person><b>Cleo Reed</b><button class=button>Edit</button></li></ul>
<section class=cards><article class=card><h2>Starter</h2><p>One berth.</p></article><article class=card><h2>Quay</h2><p>Ten berths.</p></article><article class=card><h2>Port</h2><p>All berths.</p></article></section>
<canvas id=chart width=600 height=160></canvas><img src=map.svg width=200 height=100 alt="The harbour"><p class=note>Saved as you go.</p></main>
<script>const pen = chart.getContext("2d"); pen.fillStyle = "#3a6"; [30, 60, 45, 90].forEach((v, i) => pen.fillRect(i * 100, 160 - v, 60, v));</script></html>"""
STYLE = """:root{--brand:#1f6feb;--line:#dfe3ea}*{box-sizing:border-box;margin:0;padding:0}body{font:16px/24px sans-serif;color:#16181d}
.bar{display:flex;justify-content:space-between;padding:12px 24px;border-bottom:1px solid var(--line)}main{width:min(100%,960px);margin:0 auto;padding:32px 24px}h1{margin:0 0 8px;font-size:32px;line-height:40px}h2{font-size:18px}
.button{width:96px;height:40px;border:1px solid var(--line);border-radius:8px;background:#fff;font:inherit}.primary{background:var(--brand);color:#fff}.lead{margin:0 0 24px}
.people{list-style:none;margin:0 0 32px}.person{display:flex;justify-content:space-between;align-items:center;height:64px;border-top:1px solid var(--line)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;margin:0 0 32px}.card{padding:20px;border:1px solid var(--line);border-radius:12px;box-shadow:0 1px 3px #0001}canvas{max-width:100%;display:block}"""
MAP = '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><rect width="200" height="100" fill="#cde"/><circle cx="60" cy="50" r="20" fill="#246"/></svg>'
FILES = {"index.html": PAGE, "styles.css": STYLE, "map.svg": MAP}
SOURCES = {"page": "index.html", "style": "styles.css", "map": "map.svg"}


def swap(name, old, new):
    """An edit of one file, in one place."""
    assert FILES[SOURCES[name]].count(old) == 1, old
    return {SOURCES[name]: FILES[SOURCES[name]].replace(old, new)}


def add(rule):
    return {"styles.css": STYLE + rule}


BEN = "<li class=person><b>Ben Moss</b><button class=button>Edit</button></li>"
CARDS = PAGE[PAGE.index("<section"):PAGE.index("</section>") + 10]
# One change to the page each, with the lines that tell of it: what changed, what only followed, and what is wrong now.
FAULTS = {
    "nothing": ({}, [], []),
    "names, wrappers and notes": ({"index.html": PAGE.replace("lead", "intro").replace("<ul", "<!-- note --><div class=box><ul").replace("</ul>", "</ul></div>"), "styles.css": STYLE.replace("lead", "intro") + "/* note */"}, [], []),
    "what nobody sees": (swap("page", "<p class=note>", "<p hidden>Secret</p><p class=note>"), [], []),
    "another unit": (add("h2{font-size:1.125rem}"), [], []),
    "a phone's rule on a laptop": (add("@media(max-width:600px){h1{font-size:24px}}"), [], []),
    "a colour that is used twice": ({"styles.css": swap("style", "#1f6feb", "#2673ed")["styles.css"] + "h1{border-top:4px solid var(--brand);margin-top:-4px}"},
                                    ["button.primary “Invite”: background-color #1f6feb → #2673ed", "h1 “Team”: border none → top 4px solid #2673ed, right none, bottom none, left none, margin 0px 0px 8px → -4px 0px 8px, 40 → 44 px tall"], []),
    "words": (swap("page", "Invite", "Ask in"), ["button.primary “Ask in”: “Invite” → “Ask in”"], []),
    "a row that went": (swap("page", BEN, ""), ["li.person:nth-of-type(2) “Ben Moss”: gone"], ["What lies around it moved 64 px up"]),
    "a row that came": (swap("page", BEN, BEN + BEN.replace("Ben Moss", "Dora Finch")), ["li.person:nth-of-type(3) “Dora Finch”: new"], ["What lies around it moved 64 px down", "The page is 26 px taller"]),
    "another place": ({"index.html": PAGE.replace(CARDS, "").replace("<ul", CARDS + "<ul")}, ["section.cards “Starter”: moved up 224 px"], ["What lies around it moved 122 px down"]),
    "another order": (add(".card:first-child{order:1}"), ["article.card:nth-of-type(1) “Starter”: order 0 → 1, moved right 619 px"], ["What lies around it moved 309 px to the left"]),
    "what a script draws": (swap("page", "45, 90", "45, 70"), ["#chart: drawn differently"], []),
    "a picture of the same name": (swap("map", 'r="20"', 'r="26"'), ["img “The harbour”: drawn differently"], []),
    "a larger picture": (swap("page", "width=200 height=100", "width=260 height=130"), ["img “The harbour”: width 200px → 260px, height 100px → 130px, 200 × 100 → 260 × 130 px"], ["What lies around it moved 30 px down"]),
    # The curves of the picture below lie across the squares the browser draws in, and come out a few shades off.
    "borders that push": (swap("style", ".card{padding:20px;border:1px", ".card{padding:20px;border:3px"),
                          ["3 × article.card (such as “Starter”, “Quay” and “Port”): border 1px solid #dfe3ea → 3px solid #dfe3ea, 4 px taller"], ["What lies around it moved 4 px down"]),
    "a margin": (swap("style", "h1{margin:0 0 8px", "h1{margin:0 0 20px"), ["h1 “Team”: margin 0px 0px 8px → 0px 0px 20px"], ["What lies around it moved 12 px down"]),
    "a shadow": (swap("style", "0 1px 3px #0001", "0 8px 24px #0003"),
                 ["3 × article.card (such as “Starter”, “Quay” and “Port”): box-shadow #000000 at 7% 0px 1px 3px 0px → #000000 at 20% 0px 8px 24px 0px"], []),
    "a ground": (add(".card{background:linear-gradient(120deg,#fff,#f2f6ff 40%,#e8eefc)}"),
                 ["3 × article.card (such as “Starter”, “Quay” and “Port”): background-image none → linear-gradient(120deg, #ffffff, #f2f6ff 40%, #e8eefc)"], []),
    "the size all others follow": (add("html{font-size:17px}h2{font-size:1.125rem}"), ["html: font-size 16px → 17px"], []),
    "a typeface": (swap("style", "24px sans-serif", "24px serif"), ["body: font-family sans-serif → serif"], []),
    "words a rule adds": (add(".note::before{content:'Note '}"), ["main > p.note::before “Note”: new"], []),
    "a field": (swap("page", "<p class=note>", "<input value=Ada><p class=note>"), ["input “Ada”: new"], []),
    "one over another": (add(".note{position:relative;top:-60px;background:#fff}"),
                         ["p.note “Saved as you go.”: background-color transparent → #ffffff, position static → relative, moved up 60 px"], []),
}


@pytest.mark.parametrize("name", FAULTS)
def test_one_change_is_told_and_nothing_else(site, name):
    new, own, followed = FAULTS[name]
    assert site(FILES, {**FILES, **new}) == (own, followed, [])


REACH = {"index.html": """<!doctype html><meta charset=utf-8><title>Till</title><link rel=stylesheet href=styles.css><h1>Hygge type</h1><ul><li class=choice>Bread</li><li>Milk</li></ul>
<div class=deck><article class=card>Loaf<b class=flag>New</b></article></div><div class=bare><img src=map.svg width=200 height=100 alt="The harbour"></div><p class=end>End</p>""", "map.svg": MAP,
    "styles.css": "*{box-sizing:border-box;margin:0}body{font:16px/24px sans-serif;padding:40px}h1{font-size:96px;line-height:60px}ul{padding:16px 40px}.card{position:relative;width:300px;height:120px;margin:80px 0;padding:20px;"
                  "background:#fff;box-shadow:0 24px 80px #0008}.flag{position:absolute;top:-30px;right:-40px;padding:8px;background:#246;color:#fff}.bare{position:relative;height:0}.bare img{position:absolute;left:400px;top:-180px}"}


@pytest.mark.parametrize("rule, own", [
    ("h1{color:#c00}", "h1 “Hygge type”: color #000000 → #cc0000"),  # Its letters are taller than its lines.
    (".choice{color:#c00}", "li.choice “Bread”: color #000000 → #cc0000"),  # The mark stands before the item.
    (".card{opacity:.5}", "article.card “Loaf”: opacity 1 → 0.5"),  # Its flag and its shadow lie outside of it.
    (".card{box-shadow:none}", "article.card “Loaf”: box-shadow #000000 at 53% 0px 24px 80px 0px → none"),
    (".bare{opacity:.5}", "div.bare “The harbour”: opacity 1 → 0.5"),  # No box of its own to look at.
    ("h1{margin-bottom:30px}", "h1 “Hygge type”: margin 0px → 0px 0px 30px"),
])
def test_what_an_element_draws_outside_its_box_belongs_to_it(site, rule, own):
    changed = {**REACH, "styles.css": REACH["styles.css"] + rule}
    assert site(REACH, changed)[0] == [own]


ICONS = {"index.html": PAGE.replace("<p class=note>", "<p class=note><svg viewBox='0 0 20 20' width=20 height=20><circle cx=10 cy=10 r=8 fill=currentColor /></svg><svg viewBox='0 0 20 20' width=20 height=20><circle class=dot cx=10 cy=10 r=8 /></svg>"),
         "styles.css": STYLE, "map.svg": MAP.replace("#cde", "none")}


@pytest.mark.parametrize("files, own, followed", [
    (add("body{color:#246}"), ["body: color #16181d → #224466"], ["Drawn differently with it: svg:nth-of-type(1)"]),  # It takes the ink of the text.
    (add(".dot{fill:#c00}"), ["svg:nth-of-type(2): drawn differently"], []),
    (add("body{background:#eef}"), ["body: background-color transparent → #eeeeff"], ["Drawn differently with it: svg:nth-of-type(1), svg:nth-of-type(2), #chart and img"]),  # They let the ground through.
    ({**add("body{background:#eef}"), "map.svg": ICONS["map.svg"].replace('r="20"', 'r="30"')}, ["body: background-color transparent → #eeeeff", "img “The harbour”: drawn differently"], ["Drawn differently with it: svg:nth-of-type(1), svg:nth-of-type(2) and #chart"]),
])
def test_a_picture_that_looks_different_with_what_holds_it_follows(site, files, own, followed):
    told = site(ICONS, {**ICONS, **files})
    assert (told[0], [line for line in told[1] if line.startswith("Drawn")]) == (own, followed)


DRAWINGS = "".join(f"<svg viewBox='0 0 24 24' width={size} height={size} fill=none stroke=#333 stroke-width=1.5>{shape}</svg>" for size in (16, 24, 40) for shape in (
    "<path d='M5 12h14M13 6l6 6-6 6'/>", "<circle cx=12 cy=12 r=3 /><path d='M12 2v4M12 18v4M4.9 4.9l2.8 2.8M2 12h4M18 12h4'/>", "<path d='M2 12c2-8 4-8 6 0s4 8 6 0 4-8 6 0'/>", "<text x=2 y=17 font-size=14 fill=#333 stroke=none>Ag9</text>"))


def test_a_drawing_at_another_part_of_a_pixel_is_the_same_drawing_until_its_ink_changes(site):
    old = {"index.html": f"<!doctype html><meta charset=utf-8><title>Icons</title><link rel=stylesheet href=styles.css><p class=above>Above</p><div class=row>{DRAWINGS}</div>", "styles.css": ".above{height:40px;background:#eee}"}
    lower = {**old, "styles.css": old["styles.css"].replace("40px", "52.4px")}
    own, followed, _ = site(old, lower)
    assert own == ["p.above “Above”: height 40px → 52.4px, 40 → 52 px tall"] and followed == ["What lies around it moved 12 px down"]
    own, _, _ = site(old, {**lower, "styles.css": lower["styles.css"] + "svg:first-child *{stroke:#666}"})
    assert own[1:] == ["svg:nth-of-type(1): drawn differently"]
    assert site(old, {**old, "styles.css": old["styles.css"] + "text{fill:#555}"})[0] == ["3 × svg (such as “Ag9”): drawn differently"]


def test_what_is_wrong_now_is_told_first(site):
    own, followed, wrong = site(FILES, {**FILES, **swap("style", "canvas{max-width:100%", "canvas{")}, PHONE)
    assert own == ["#chart: max-width 100% → none, 342 × 91 → 600 × 160 px"] and followed == ["What lies around it moved 69 px down"]
    assert wrong == ["runs 234 px past the edge of its screen"]
    assert site(FILES, {**FILES, **swap("page", "const pen", "queueMicrotask(() => { throw new Error('gone wrong'); }); const pen")}) == ([], [], ["logs Uncaught: Error: gone wrong"])
    assert site(FILES, {**FILES, **add("@media(max-width:600px){h1{font-size:24px}}")}, PHONE)[0] == ["h1 “Team”: font-size 32px → 24px"]


SCENE = """<!doctype html><meta charset=utf-8><title>Dive</title><link rel=stylesheet href=styles.css><header class=bar><b id=depth>0 m</b><i class=far></i></header><h1>Down</h1>
<section class=scene><div class=held><img src=map.svg width=200 height=100 alt="The harbour"><p>One</p><p>Two</p><p>Three</p><div class=late hidden>Deep</div></div></section><p class=end>There</p>
<script>const scene = document.querySelector(".scene"), draw = () => { const run = scene.offsetHeight - innerHeight, share = Math.min(1, Math.max(0, (scrollY - scene.offsetTop) / run)); depth.textContent = Math.round(share * 4000) + " m";
  document.querySelector("img").style.transform = `translateX(${share * 700}px)`; document.querySelectorAll(".held p").forEach((one, i) => { one.style.opacity = share * 3 > i ? 1 : .2; }); document.querySelector(".late").hidden = share < .5; document.querySelector(".far").style.width = `${scrollY / (document.documentElement.scrollHeight - innerHeight) * 1000}px`; }; addEventListener("scroll", draw); draw();</script>"""
SEA = "*{box-sizing:border-box;margin:0}body{font:16px/24px sans-serif}.bar{position:fixed;inset:0 0 auto;background:#fff}h1{padding:80px 24px 24px;font-size:40px;line-height:48px}.scene{height:3000px}.held{position:sticky;top:0;height:100vh;padding:200px 24px}.end{height:600px}.far{display:block;height:4px;background:#246}.late::before{content:'So ';color:#246}"


def test_what_scrolling_drives_is_no_change_when_the_page_above_it_grew(site):
    old = {"index.html": SCENE, "styles.css": SEA, "map.svg": MAP}
    assert site(old, {**old, "styles.css": SEA + "/* What comes into the page on the way is known in both. */"}) == ([], [], [])
    own, followed, _ = site(old, {**old, "styles.css": SEA.replace("line-height:48px", "line-height:85px")})
    assert own == ["h1 “Down”: line-height 48px → 85px, 152 → 189 px tall"]
    assert followed == ["What scrolling drives is at another point of its run: i.far", "What lies around it moved 37 px down", "The page is 37 px taller"]
    # A scene that runs another way is a change, whatever the scroll does.
    own, _, _ = site(old, {**old, "index.html": SCENE.replace("share * 700", "share * 300")})
    assert own and all(line.startswith("img “The harbour”: transform ") for line in own)


def test_what_differs_on_each_visit_is_not_compared_and_named(held):
    visits = []

    def answers(path):
        if path == "/":
            return "<!doctype html><title>Till</title><h1>Till</h1><p id=ticket></p><script>fetch('ticket').then(got => got.json()).then(got => ticket.textContent = `Ticket ${got}`)</script>"
        visits.append(path)
        return str(len(visits))

    with server(answers) as address:
        got = FORGE.compare_screen.compare(held, address, address, LAPTOP, {}, 1_800_000_000_000, whole=True)
    assert (got.state, got.changes, got.unsteady) == ("same", [], ["#ticket"])
    assert "Different on each visit, so not compared: #ticket." in FORGE.compare_report.rest(FORGE.compare_report.answer([FORGE.compare_report.Look("/", 1440, False, got, None, None, False)], "before", gate=False, notes=[]))


@pytest.fixture
def site(held, tmp_path):
    """Compares two versions of a page at one width: what changed, what only followed, and what is wrong."""
    def compare(old, new, size=LAPTOP, **how):
        for side, files in (("old", old), ("new", new)):
            (tmp_path / side).mkdir(exist_ok=True)
            for name, body in files.items():
                (tmp_path / side / name).write_text(body, encoding="utf-8")
        with FORGE.design._site(tmp_path / "old") as before, FORGE.design._site(tmp_path / "new") as now:
            got = FORGE.compare_screen.compare(held, f"{before}/index.html", f"{now}/index.html", size, how, 1_800_000_000_000, whole=True, files=lambda: [name for name in new if old.get(name) != new[name]] or None)
        data = FORGE.compare_report.answer([FORGE.compare_report.Look("index.html", size.width, False, got, ["styles.css"], "index.html", False)], "before", gate=False, notes=[])
        return [f"{change['element']}: {change['says']}" for change in data["changes"]], data["followed"], [row["says"] for row in data["wrong"]]
    return compare
