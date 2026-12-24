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
    "a row that went": (swap("page", BEN, ""), ["li.person:nth-of-type(2) “Ben Moss”: gone"], ["Other elements moved 64 px up"]),
    "a row that came": (swap("page", BEN, BEN + BEN.replace("Ben Moss", "Dora Finch")), ["li.person:nth-of-type(3) “Dora Finch”: new"], ["Other elements moved 64 px down", "The page is 26 px taller"]),
    "another place": ({"index.html": PAGE.replace(CARDS, "").replace("<ul", CARDS + "<ul")}, ["section.cards “Starter”: moved up 224 px"], ["Other elements moved 122 px down"]),
    "another order": (add(".card:first-child{order:1}"), ["article.card:nth-of-type(1) “Starter”: order 0 → 1, moved right 619 px"], ["Other elements moved 309 px to the left"]),
    "what a script draws": (swap("page", "45, 90", "45, 70"), ["#chart: drawn differently"], []),
    "a picture of the same name": (swap("map", 'r="20"', 'r="26"'), ["img “The harbour”: drawn differently"], []),
    "a larger picture": (swap("page", "width=200 height=100", "width=260 height=130"), ["img “The harbour”: width 200px → 260px, height 100px → 130px, 200 × 100 → 260 × 130 px"], ["Other elements moved 30 px down"]),
    # The curves of the picture below lie across the squares the browser draws in, and come out a few shades off.
    "borders that push": (swap("style", ".card{padding:20px;border:1px", ".card{padding:20px;border:3px"),
                          ["3 × article.card (such as “Starter”, “Quay” and “Port”): border 1px solid #dfe3ea → 3px solid #dfe3ea, 4 px taller"], ["Other elements moved 4 px down"]),
    "a margin": (swap("style", "h1{margin:0 0 8px", "h1{margin:0 0 20px"), ["h1 “Team”: margin 0px 0px 8px → 0px 0px 20px"], ["Other elements moved 12 px down"]),
    "room that nothing shows": (swap("page", "<section class=cards>", "<div style=height:20px></div><section class=cards>"), ["section.cards “Starter”: moved down 20 px"], ["Other elements moved 20 px down"]),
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
    assert own == ["p.above “Above”: height 40px → 52.4px, 40 → 52 px tall"] and followed == ["Other elements moved 12 px down"]
    own, _, _ = site(old, {**lower, "styles.css": lower["styles.css"] + "svg:first-child *{stroke:#666}"})
    assert own[1:] == ["svg:nth-of-type(1): drawn differently"]
    assert site(old, {**old, "styles.css": old["styles.css"] + "text{fill:#555}"})[0] == ["3 × svg (such as “Ag9”): drawn differently"]


TALL = {"index.html": "<!doctype html><meta charset=utf-8><title>Tides</title><link rel=stylesheet href=styles.css><h1>Tides</h1><i class=gap></i>"
                      + "".join(f"<section><h2>Harbour {n}</h2><p>Low water at {n}.</p></section>" for n in range(6)), "map.svg": MAP,
        "styles.css": "*{box-sizing:border-box;margin:0}body{font:16px/24px sans-serif;padding:40px}h1{font-size:40px;line-height:48px}.gap{display:block;height:30px}section{height:500px;padding-top:60px}"}


@pytest.mark.parametrize("rule, own, far", [
    ("h1{line-height:62.4px}", "h1 “Tides”: line-height 48px → 62.4px, 48 → 62 px tall", "14"),  # What lies below is smoothed anew, on every screen of the page.
    ("h1{line-height:48.4px}", "", ""),  # Too little for anyone to see.
    (".gap{height:50px}", "i.gap: height 30px → 50px, 30 → 50 px tall", "20"),  # Nothing shows that it grew.
])
def test_what_only_made_way_is_never_the_change(site, rule, own, far):
    told = site(TALL, {**TALL, "styles.css": TALL["styles.css"] + rule})
    assert told == ([own] if own else [], [f"Other elements moved {far} px down", f"The page is {far} px taller"] if far else [], [])


def test_a_drawing_over_a_photograph_shows_another_part_of_it_once_it_moved(site):
    icon = "<svg viewBox='0 0 24 24' width=24 height=24 fill=none stroke=#fff stroke-width=2><path d='M12 3v18M5 14l7 7 7-7'/></svg>"
    old = {"index.html": f"<!doctype html><meta charset=utf-8><title>Quay</title><link rel=stylesheet href=styles.css><header><h1>Quay</h1><p>Down {icon}</p></header>",
           "styles.css": "body{margin:0}header{height:600px;padding:40px;color:#fff;background:repeating-linear-gradient(170deg,#123 0 9px,#357 19px,#123 30px)}h1{height:60px;margin:0}"}
    own, followed, _ = site(old, {**old, "styles.css": old["styles.css"].replace("height:60px", "height:73.5px")})
    assert own == ["h1 “Quay”: height 60px → 73.5px, 60 → 74 px tall"] and followed == ["Drawn differently with it: svg", "Other elements moved 14 px down"]
    # One that stays in sight comes to lie on an even ground, where its own ink tells.
    pinned = {"index.html": old["index.html"].replace(icon, f"<b class=pin><i></i>{icon}</b>") + "<section></section>", "styles.css": old["styles.css"] + ".pin{position:fixed;top:200px;left:300px}i{display:block;height:0}section{height:2000px;background:#123}"}
    new = {"index.html": pinned["index.html"].replace("#fff", "#fb0"), "styles.css": pinned["styles.css"].replace("height:0", "height:10px")}
    assert "svg: drawn differently, moved down 10 px" in site(pinned, new)[0] and not any("drawn" in line for line in site(pinned, {**new, "index.html": pinned["index.html"]})[0])


def plain(body, style=""):
    """A small page."""
    return {"index.html": f"<!doctype html><meta charset=utf-8><title>Till</title><link rel=stylesheet href=styles.css><h1>Till</h1>{body}", "styles.css": f"*{{box-sizing:border-box;margin:0}}body{{font:16px/24px sans-serif}}{style}", "map.svg": MAP}


PARTS = "".join(f"<section>Part {n}</section>" for n in range(5))
SPRITE = "<svg hidden><symbol id=cart viewBox='0 0 24 24'><path d='M3 4h3l3 11h9'/></symbol></svg><p>Cart <svg width=24 height=24 fill=none stroke=currentColor><use href='#cart'/></svg></p>"
ROWS = "<ul><li>Bread</li><li>Milk and honey</li><li>Salt</li></ul>"
FADE = ".turn{display:inline-block;width:60px;animation:turn 3s infinite}@keyframes turn{0%,100%{opacity:0}20%,80%{opacity:1}}"
# Pages on which something stands in the way of the answer: the old page, the new one, what changed, and what only followed.
SMALL = {
    "a form that hands out its fields by names of its own": (plain("<form><input type=hidden name=id value=4><input name=children value=2></form>"), plain("<form><input type=hidden name=id value=4><input name=children value=2></form>", "h1{color:#c00}"),
                                                             ["h1 “Till”: color #000000 → #cc0000"], []),
    "a file with a larger picture": (plain("<p><img src=map.svg alt=Map></p><p>End</p>"), {**plain("<p><img src=map.svg alt=Map></p><p>End</p>"), "map.svg": MAP.replace('width="200" height="100"', 'width="260" height="130"', 1)},
                                     ["img “Map”: drawn differently, 200 × 100 → 260 × 130 px"], ["Other elements moved 30 px down"]),
    "a field with more rows": (plain("<p><textarea rows=2>Words</textarea></p><p>End</p>", "textarea{font:16px/20px monospace;border:0;padding:0}"), plain("<p><textarea rows=6>Words</textarea></p><p>End</p>", "textarea{font:16px/20px monospace;border:0;padding:0}"),
                               ["textarea “Words”: rows 2 → 6, 40 → 120 px tall"], ["Other elements moved 80 px down"]),
    "a part of a drawing that lies elsewhere": (plain(SPRITE), plain(SPRITE.replace("h9", "h6")), ["p > svg: drawn differently"], []),
    "a margin that comes out of its box": (plain("<main><h2>Goods</h2><p>One</p></main>"), plain("<main><h2>Goods</h2><p>One</p></main>", "h2{margin-top:16px}"), ["h2 “Goods”: margin 0px → 16px 0px 0px"], ["Other elements moved 16 px down"]),
    "another order in a list that grew": (plain(ROWS, "ul{padding:10px}"), plain(ROWS.replace("<li>Bread</li><li>Milk and honey</li>", "<li>Milk and honey</li><li>Bread</li>"), "ul{padding:20px}"),
                                          ["ul “Milk and honey”: padding 10px → 20px, 92 → 112 px tall", "li:nth-of-type(1) “Milk and honey”: moved up 14 px and right 10 px"], []),
    "words that take turns": (plain("<p>Built <b class=turn>fast</b></p>", FADE), plain("<p>Built <b class=turn>slow</b></p>", FADE), ["b.turn “slow”: “fast” → “slow”, out of sight"], []),
    "a field whose words look like an address": (plain("<p><input placeholder='https://[your-domain]/hook'></p>", "input{background:none;border:0;width:300px}"), plain("<p><input placeholder='https://[your-domain]/hook'></p>", "input{background:none;border:0;width:300px}p{background:#def}"),
                                                 ["p “https://[your-domain]/hook”: background-color transparent → #ddeeff"], ["Drawn differently with it: input"]),
    "the end of a page": (plain(f"{PARTS}<footer>Harbour Street 4</footer>", "section{height:400px}footer{height:300px;background:#123;color:#fff}"), plain(PARTS, "section{height:400px}"), ["footer “Harbour Street 4”: gone"], ["The page is 300 px shorter"]),
    "what a box holds below its edge": (plain(f"<div class=box>{PARTS}</div>", "section{height:80px}.box{height:200px;overflow:auto}"), plain(f"<div class=box>{PARTS}</div>", "section{height:80px}.box{height:200px;overflow:auto}section:last-child{color:#c00}"),
                                        ["section:nth-of-type(5) “Part 4”: color #000000 → #cc0000, out of sight"], []),
    "a layout that comes to the same": (plain("<nav><p>Home</p></nav>", "nav{position:fixed;left:-300px;width:200px}"), plain("<nav><p>Home</p></nav>", "nav{position:fixed;left:-300px;width:200px;display:grid;z-index:3}"), [], []),
    "one that comes where another does by scrolling": (
        plain("<div class=tall></div><div class=late hidden>Late</div><script>addEventListener('scroll', () => document.querySelector('.late').hidden = scrollY < 300)</script>", ".tall{height:2400px}.late{position:fixed;top:0;right:0}"),
        plain("<div class=promo>Buy now</div><div class=tall></div><div class=late hidden>Late</div><script>addEventListener('scroll', () => document.querySelector('.late').hidden = scrollY < 300)</script>", ".tall{height:2400px}.late{position:fixed;top:0;right:0}"),
        ["div.promo “Buy now”: new"], ["Other elements moved 24 px down", "The page is 24 px taller"]),
}


@pytest.mark.parametrize("name", SMALL)
def test_nothing_on_a_page_stands_in_the_way_of_the_answer(site, name):
    old, new, own, followed = SMALL[name]
    assert site(old, new) == (own, followed, [])


@pytest.mark.parametrize("size", [LAPTOP, PHONE])
def test_an_icon_in_another_ink_is_told_wherever_it_went(site, size):
    own, followed, _ = site(ICONS, {**ICONS, **add(".dot{fill:#c00}h1{margin-bottom:30px}")}, size)
    assert own == ["h1 “Team”: margin 0px 0px 8px → 0px 0px 30px", "svg:nth-of-type(2): drawn differently"] and not any(line.startswith("Drawn") for line in followed)


def test_what_moves_by_the_clock_is_at_the_same_point_when_the_page_grew(site):
    old = {"index.html": "<!doctype html><meta charset=utf-8><title>Buoy</title><link rel=stylesheet href=styles.css><canvas id=sea width=300 height=100></canvas><section>Low</section><script>const pen = sea.getContext('2d');"
                         "(function draw(time) { pen.clearRect(0, 0, 300, 100); pen.fillRect(150 + 140 * Math.sin(time / 300), 40, 10, 10); requestAnimationFrame(draw); })(0)</script>", "styles.css": "body{margin:0}section{height:4000px}"}
    new = {"index.html": old["index.html"].replace("sea.getContext", "document.querySelector('canvas').getContext"), "styles.css": "body{margin:0}section{height:4700px}"}
    assert site(old, new)[:2] == (["section “Low”: height 4000px → 4700px, 4,000 → 4,700 px tall"], ["The page is 700 px taller"])


def test_what_is_wrong_now_is_told_first(site):
    own, followed, wrong = site(FILES, {**FILES, **swap("style", "canvas{max-width:100%", "canvas{")}, PHONE)
    assert own == ["#chart: max-width 100% → none, 342 × 91 → 600 × 160 px"] and followed == ["Other elements moved 69 px down"]
    assert wrong == ["runs 234 px past the edge of its screen"]
    assert site(FILES, {**FILES, **swap("page", "const pen", "queueMicrotask(() => { throw new Error('gone wrong'); }); const pen")}) == ([], [], ["logs Uncaught: Error: gone wrong"])


def test_a_file_that_is_missing_now_is_told_without_what_its_address_asks_for(site):
    asks = "<script>for (const _ of [1, 2]) fetch(`prices.json?sig=${Math.random()}`)</script>"  # Another address on each visit, and perhaps a key.
    own, followed, (wrong,) = site(plain("<p>Words</p>"), plain(f"<p>Words</p>{asks}"))
    assert (own, followed) == ([], []) and wrong.startswith("logs Failed to load resource: ") and wrong.endswith(" (/prices.json)")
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
    assert followed == ["What scrolling drives is at another point of its run: i.far", "Other elements moved 37 px down", "The page is 37 px taller"]
    # A scene that runs another way is a change, whatever the scroll does.
    own, _, _ = site(old, {**old, "index.html": SCENE.replace("share * 700", "share * 300")})
    assert own and all(line.startswith("img “The harbour”: transform ") for line in own)


def test_a_new_look_of_what_scrolling_drives_is_told_though_the_page_grew(site):
    bar = "<header>Shop</header>{}<div class=tall></div><script>addEventListener('scroll', () => document.querySelector('header').classList.toggle('scrolled', scrollY > 10))</script>"
    style = "header{position:fixed;inset:0 0 auto;padding:20px;background:#eee}header.scrolled{background:%s;color:%s}.tall{height:2400px;padding-top:80px}.news{padding-top:80px}"
    old, new = plain(bar.format(""), style % ("#fff", "#111")), plain(bar.format("<p class=news>Open again</p>"), style % ("#111", "#fff"))
    own, followed, _ = site(old, new)
    assert sorted(own) == ["header “Shop”: background-color #ffffff → #111111, color #111111 → #ffffff", "p.news “Open again”: new"], own
    assert "Other elements moved 104 px down" in followed
    assert site(old, {**new, "styles.css": old["styles.css"]})[0] == ["p.news “Open again”: new"]


@pytest.mark.parametrize("before, now, same", [
    ("matrix(0.12345, 0, 0, 1, 0, 0)", "matrix(0.12352, 0, 0, 1, 0, 0)", True), ("12.301px", "12.312px", True), ("12.3px", "12.4px", False),
    ("0.5", "0.51", False), ("12px solid", "12px dashed", False)])
def test_a_difference_of_a_hair_is_none(before, now, same):
    assert FORGE.compare_elements._by_a_hair(before, now) is same


WORDS = "<svg width=300 height=60><foreignObject width=300 height=60><p>Order is {}</p></foreignObject></svg>"
SHOWN = "<svg width=200 height=100><image href=map.svg width=200 height=100 /></svg>"
CLOSED = "<button>Open</button><dialog><img src=map.svg alt=Plan width=200 height=100></dialog>"
GROUND = "header{height:%spx}.hero{height:300px;background:url(map.svg)}"
LIST = "<select><option>One, by far the longest</option><option>Two</option>{}</select>"
OTHER = {"map.svg": MAP.replace('r="20"', 'r="26"')}
# What a picture of the page does not show, or shows only once something else moved.
FAR = {
    "a page in a drawing": (plain(WORDS.format("paid")), plain(WORDS.format("lost")), ["p “Order is lost”: “Order is paid” → “Order is lost”"]),
    "a file in a drawing": (plain(SHOWN), {**plain(SHOWN), **OTHER}, ["svg: drawn differently"]),
    "a picture in a dialog that is closed": (plain(CLOSED), {**plain(CLOSED), **OTHER}, ["img “Plan”: another file under the same name, out of sight"]),
    "a ground that moved": (plain("<header></header><div class=hero>Sea</div>", GROUND % 40), {**plain("<header></header><div class=hero>Sea</div>", GROUND % 60), **OTHER}, ["header: height 40px → 60px, 40 → 60 px tall", "div.hero “Sea”: drawn differently"]),
    "a choice in a list that is closed": (plain(LIST.format("")), plain(LIST.format("<option>Three</option>")), ["select “One, by far the longest”: options “One, by far the longest, Two” → “One, by far the longest, Two, Three”"]),
    "the title": (plain("<p>Goods</p>"), {name: body.replace("<title>Till", "<title>Shop") for name, body in plain("<p>Goods</p>").items()}, ["html: title “Till” → “Shop”"]),
    "a key in an address": (plain("", "h1{background:url('map.svg?key=one')}"), {**plain("", "h1{background:url('sea.svg?key=two')}"), "sea.svg": OTHER["map.svg"]}, ["h1 “Till”: background-image url(\"/map.svg\") → url(\"/sea.svg\")"]),
}


@pytest.mark.parametrize("name", FAR)
def test_what_a_picture_does_not_show_by_itself_is_told(site, name):
    old, new, own = FAR[name]
    assert sorted(site(old, new)[0]) == sorted(own)


def test_two_addresses_that_differ_by_a_key_alone_are_told_without_it():
    fact, told = FORGE.compare_elements.Fact, FORGE.compare_words.fact
    assert told(fact("background-image", 'url("/map?key=one")', 'url("/map?key=two")')) == "background-image another value → a new one"
    assert told(fact("words", "/map.png?key=one", "/map.png?key=two"), "img") == "shows another map.png"


def test_a_fault_that_was_there_is_none_of_this_change_wherever_its_line_is_now(site):
    faults = "<script>{}\nfunction load() {{ console.error(new Error('no orders')); }} load();{}</script>"
    old = plain(faults.format("", ""))
    assert site(old, plain(faults.format("// Orders\n\n", "")))[2] == []
    (told,) = site(old, plain(faults.format("", "\nconsole.error(new Error('no goods'));")))[2]
    assert told.startswith("logs Console: Error: no goods at ") and "index.html:" in told and "\n" not in told


def test_a_colour_that_a_server_picks_is_not_compared(held):
    visits = []

    def answers(path):
        visits.append(path)
        return f"<!doctype html><title>Team</title><h1>Team</h1><i class=face style='display:block;width:40px;height:40px;background:rgb({len(visits) * 20},0,0)'></i>" if path == "/" else ""

    with server(answers) as address:
        got = FORGE.compare_screen.compare(held, address, address, LAPTOP, {}, 1_800_000_000_000, whole=True)
    assert (got.state, got.unsteady) == ("same", ["i.face"])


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
    assert "Different on each visit, so not compared: #ticket." in FORGE.compare_report.rest(FORGE.compare_report.answer([FORGE.compare_report.Look("/", 1440, False, got, None, None, False)], "before", notes=[]))


def test_what_is_new_beside_a_notice_that_comes_and_goes_is_told(held):
    visits = []

    def page(more):
        def answers(path):
            if path != "/":
                return ""
            visits.append(path)
            return f"<!doctype html><title>Till</title><h1>Till</h1>{'<div class=notice>Notice</div>' if len(visits) % 2 else ''}{more}<p>End</p>"
        return answers

    with server(page("")) as before, server(page("<section>Goods</section>")) as now:
        got = FORGE.compare_screen.compare(held, before, now, LAPTOP, {}, 1_800_000_000_000, whole=True)
    assert [(change.name, change.facts[0].now) for change in got.changes if change.kind == "own"] == [("section", "new")] and got.unsteady == ["div.notice"]


def test_a_step_that_can_be_taken_once_gives_an_answer_that_says_so(held, tmp_path):
    said, left = ("Ada", "Ada Brook"), [set(), set()]

    def page(side):
        def answers(path):
            if path == "/gone":
                left[side].add(path)
                return "{}"
            return f"<!doctype html><title>Till</title><h1>{said[side]}</h1>{'' if left[side] else '<button onclick=fetch(`gone`)>Delete</button>'}" if path == "/" else ""
        return answers

    with server(page(0)) as before, server(page(1)) as now:
        got = FORGE.compare_screen.compare(held, before, now, LAPTOP, {"do": [{"click": "text=Delete"}]}, 1_800_000_000_000, whole=False, sharp=1)
    assert [(change.name, change.facts[0].now) for change in got.changes] == [("h1", "Ada Brook")] and len(got.shots) == 1
    told = FORGE.compare_report.rest(FORGE.compare_report.answer([FORGE.compare_report.Look("/", 1440, False, got, None, None, False)], "before", notes=[]))
    assert told[0].startswith("Looked at once only, so some of it may be different on each visit: on the second it could not be reached: ")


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
        data = FORGE.compare_report.answer([FORGE.compare_report.Look("index.html", size.width, False, got, ["styles.css"], "index.html", False)], "before", notes=[])
        compare.got = got
        return [f"{change['element']}: {change['says']}" for change in data["changes"]], data["followed"], [row["says"] for row in data["wrong"]]
    return compare


def test_a_page_that_shows_its_own_address_shows_another_one_in_each_version(site):
    old = plain("<p>Share <b id=here></b></p><input id=link><script>link.value = location.href; here.textContent = location.host</script>")
    assert site(old, {**old, "styles.css": old["styles.css"] + "h1{color:#c00}"}) == (["h1 “Till”: color #000000 → #cc0000"], [], [])
    assert sorted(site.got.unsteady) == ["#here", "#link"]
