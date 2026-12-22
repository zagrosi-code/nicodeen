"""Faults a page can have, each drawn in a real browser and found by the design check, beside a sound page it passes."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from forge_test_helpers import ROOT, load_zagrosi_module, run_raw

FORGE = load_zagrosi_module()
PHONE, TABLET, LAPTOP = FORGE.design_look.VIEWS
SOUND = """<!doctype html><html lang=en><head><meta charset=utf-8><title>Harbour ferry times</title>
<meta name=viewport content="width=device-width, initial-scale=1"><style>
body{margin:0;font:17px/1.55 system-ui;color:#12303a;background:#dff0ee}main{max-width:62ch;margin:0 auto;padding:32px 20px}
h1{font-size:40px;line-height:1.1;margin:0 0 16px;text-wrap:balance}p{margin:0 0 16px}a,button{color:#0b4a5c}
button{font:inherit;padding:12px 18px;border:2px solid #0b4a5c;background:#fff}:focus-visible{outline:3px solid #c2410c;outline-offset:3px}
</style></head><body><main><h1>The next ferry leaves at 14:20</h1><p>Boats cross to the island every forty minutes from April to October.
The crossing takes a quarter of an hour, and dogs ride free on the lower deck.</p><p><a href="#fares">Fares for today</a></p>
<button onclick="const fares = document.getElementById('fares'); fares.hidden = !fares.hidden">Show or hide fares</button>
<p id=fares>A return is six pounds; children under five pay nothing.</p></main></body></html>"""


@pytest.fixture(scope="module")
def browser():
    try:
        with FORGE.browser.Browser() as running:
            yield running
    except FORGE.browser.BrowserError as exc:
        # Every CI runner has Chrome, so a missing one there is a broken job, not a reason to skip.
        if os.environ.get("CI"):
            raise
        pytest.skip(str(exc))


@pytest.fixture
def probe(browser, tmp_path):
    """Run one pass of the page script on a snippet, at one size; returns its findings by rule."""
    def run(body, name="layout", size=LAPTOP, head="", how=None):
        path = tmp_path / "page.html"
        text = body if "<html" in body else (f'<!doctype html><html lang=en><head><meta charset=utf-8><title>t</title><meta name=viewport '
                                             f'content="width=device-width"><style>body{{margin:0;font:16px/1.5 Arial}}</style>{head}</head><body>{body}</body></html>')
        path.write_text(text, encoding="utf-8")
        with FORGE.design_look.shown(browser, path.as_uri(), size, how or {}) as page:
            result = page.evaluate(FORGE.design_check.probe(), name)
        found = {}
        for row in result["findings"]:
            found.setdefault(row["rule"], []).append(f"{row['at']}: {row['note']}")
        return found
    return run


@pytest.mark.parametrize("name", ["layout", "structure", "system", "press"])
@pytest.mark.parametrize("size", [PHONE, LAPTOP], ids=["phone", "laptop"])
def test_a_sound_page_has_no_findings(probe, name, size):
    assert probe(SOUND, name, size) == {}


LONG = "Boats cross to the island every forty minutes from April to October and the crossing takes a quarter of an hour. " * 3


@pytest.mark.parametrize(("rule", "body", "size", "says"), [
    ("sideways-scroll", '<div style="width:600px;background:#eee">wide</div>', PHONE, "210 px wider"),
    ("cut-off", '<div style="width:120px;overflow:hidden;white-space:nowrap">A label that is far too long</div>', LAPTOP, "loses"),
    ("cut-off", f'<div style="width:300px;height:60px;overflow:hidden">{LONG}</div>', LAPTOP, "cut through by the bottom"),
    ("text-overlap", '<h2 style="margin:0">Fares for today</h2><p style="margin:-30px 0 0">Returns cost six pounds</p>', LAPTOP, "drawn over"),
    ("escapes-box", '<div style="width:90px;background:#ddd;white-space:nowrap">Return tickets for four</div>', LAPTOP, "past its box"),
    ("broken-word", '<h1 style="width:150px;font-size:60px;overflow-wrap:anywhere">Timetables</h1>', LAPTOP, "without a hyphen"),
    ("wrapped-label", '<button style="width:70px">Show all fares</button>', LAPTOP, "second line"),
    ("tap-target", '<button style="width:18px;height:18px;padding:0">x</button>', PHONE, "18 × 18"),
    ("lonely-word", '<h1 style="width:560px;font-size:60px">Boats to the island go</h1>', LAPTOP, "last word alone"),
    ("wide-text", f'<p>{LONG}</p>', LAPTOP, "characters a line"),
    ("tight-lines", f'<p style="width:500px;line-height:1.05">{LONG}</p>', LAPTOP, "line height 1.05"),
    ("covers-page", '<p>Fares</p><div style="position:fixed;inset:auto 0 0;height:50vh;background:#fff">We use cookies</div>', LAPTOP, "50%"),
])
def test_layout_faults(probe, rule, body, size, says):
    found = probe(body, "layout", size)
    assert says in " ".join(found.get(rule, [])), found


@pytest.mark.parametrize("body", [
    '<p style="font-size:30px;line-height:1.08;width:330px">' + "<span>Every word of this </span><span>statement is lit on its own as it is read, </span>" * 3 + "</p>",
    '<div style="width:120px;overflow:auto;white-space:nowrap">A long row the reader can scroll sideways</div>',
    '<div style="width:120px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis">A label that ends in dots</div>',
    '<div style="width:120px;background:#ddd"><b style="display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis">A label that ends in dots</b></div>',
    '<span style="position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)">Words for a screen reader</span><p>Fares</p>',
    '<a style="position:absolute;left:-9999px" href="#x">Skip to the times</a><p id=x>Fares</p>',
    '<div style="position:relative"><p>Fares for today</p><div style="position:absolute;inset:0;background:#fff">A panel over it</div></div>',
    '<button style="width:200px"><span style="display:block">Next boat</span><span style="display:block">14:20</span></button>',
], ids=["tight-statement", "scroller", "ellipsis", "ellipsis-in-a-box", "hidden-label", "skip-link", "covered", "two-line-button"])
def test_layout_choices_are_not_faults(probe, body):
    assert probe(body) == {}


@pytest.mark.parametrize(("rule", "body", "says"), [
    ("dead-link", '<a href="#">Fares</a>', "leads nowhere"),
    ("dead-link", '<a href="#fares">Fares</a>', "not on the page"),
    ("no-name", '<button><svg width=20 height=20></svg></button>', "without a name"),
    ("no-name", '<input placeholder="Your name">', "a placeholder is not one"),
    ("no-name", '<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" width=40 height=40>', "text alternative"),
    ("heading-order", "<h1>Ferry</h1><h3>Fares</h3>", "from level 1 to 3"),
    ("no-keyboard", '<div role=button style="cursor:pointer" onclick="1">Fares</div>', "no keyboard focus"),
    ("broken-image", '<img src="missing.png" alt="The boat" width=200 height=100>', "did not load"),
    ("page-basics", '<p id=a>One</p><p id=a>Two</p>', "share the id"),
])
def test_structure_faults(probe, rule, body, says):
    assert says in " ".join(probe(body, "structure").get(rule, []))


def test_words_may_pass_under_a_pinned_bar_but_not_start_there(probe):
    page = """<header style="position:fixed;inset:0 0 auto;padding:8px">Harbour ferry</header><p style="margin:0;padding:10px">Returns cost six pounds</p>
      <div style="height:3000px"></div><script>scrollTo(0, %d)</script>"""
    assert "drawn over" in " ".join(probe(page % 0, "clashes").get("text-overlap", [])) and "text-overlap" not in probe(page % 6, "clashes")
    assert "text-overlap" in probe(page.replace("<p style", '<div style="display:contents;position:absolute"><p style').replace("</p>", "</p></div>") % 0, "clashes")  # A wrapper without a box is no hidden label.


def test_the_options_of_a_list_leave_the_focus_in_its_field(probe):
    ships = '<ul role=listbox id=ships><li role=option style="cursor:pointer" onclick="1">Maren Holt</li></ul>'
    assert "no-keyboard" not in probe(f'<main><h1>Find</h1><input role=combobox aria-label=Ship aria-controls=ships aria-expanded=true>{ships}</main>', "structure")
    assert "no-keyboard" in probe(f"<main><h1>Find</h1>{ships}</main>", "structure")


def test_words_a_page_measures_are_measured_again_when_they_grow(probe):
    page = """<main><h1>Plan</h1><p id=ship style="width:150px;height:24px;margin:0;overflow:hidden;white-space:nowrap" data-name="">Nordic Constellation</p></main><script>
      const fit = () => { ship.dataset.name ||= ship.textContent; while (ship.scrollWidth > ship.clientWidth) ship.textContent = ship.textContent.slice(0, -2); }; %s</script>"""
    assert "long-text" in probe(page % "fit()", "stretch") and "long-text" not in probe(page % "fit(); addEventListener('resize', fit)", "stretch")


def test_a_headline_a_scene_put_away_still_counts(probe):
    assert "heading-order" not in probe('<main><h1 style="visibility:hidden">Boats</h1><h2 style="opacity:0">Today</h2><p>Six pounds</p></main>', "structure")


def test_app_routes_and_the_top_of_the_page_are_real_destinations(probe):
    assert "dead-link" not in probe('<main><h1>Ferry</h1><a href="#/fares">Fares</a><a href="#top">Up</a></main>', "structure")


@pytest.mark.parametrize(("rule", "body", "says"), [
    ("fallback-font", '<p style="font-family:Nowhere Grotesk,Arial">Fares for today</p>', "is not loaded"),
    ("near-twins", '<p style="font-size:16px">Fares</p><p style="font-size:16.5px">Times</p>', "16 px and 16.5 px"),
    ("many-sizes", "".join(f'<p style="font-size:{size}px">Fares</p>' for size in range(12, 51, 3)), "13 text sizes"),
    ("near-miss", "".join(f'<p style="margin:0 0 9px {left}px">Boats leave every forty minutes</p>' for left in (40, 40, 40, 43, 43)), "3 px from"),
])
def test_system_faults(probe, rule, body, says):
    assert says in " ".join(probe(body, "system").get(rule, []))


LABELLED = "".join('<p style="{}">{}</p><h2 style="font-size:40px;margin:4px 0 40px">Bread for {}</h2>'.format("{}", *row) for row in (("The list", "Monday"), ("The price", "Friday"), ("The people", "Sunday")))


@pytest.mark.parametrize(("body", "says"), [
    (LABELLED.replace("{}", "margin:0;font-size:12px;text-transform:uppercase;letter-spacing:.1em"), "“The list” stands over the headings, 3 times"),
    (LABELLED.replace("{}", "margin:0;font-size:13px;width:max-content;padding:4px 12px;border-radius:99px;background:#eee"), "stands over the headings, 3 times"),
    ('<h1 style="font-size:60px">Tomorrow, <em>on paper</em></h1><h2 style="font-size:40px">What went <span style="font-family:Georgia">unsold</span></h2>', "turns italic or into another face, 2 times"),
    ('<h1 style="font-size:60px;background:linear-gradient(90deg,red,blue);-webkit-background-clip:text;color:transparent">Bread</h1>', "filled with a gradient"),
    ('<div style="display:flex;gap:20px">' + '<div><div style="width:44px;height:44px;border-radius:10px;background:#dde"><svg width=20 height=20></svg></div><h3>Fast</h3><p>Very.</p></div>' * 3 + "</div>", "tinted tiles over short texts, 3 times"),
    ('<div style="border-left:4px solid #06c;background:#f6f6f6;padding:12px;margin:9px">Rain on Friday, fewer rolls</div>' * 2, "one coloured edge, 2 times"),
    ("<p><span>🚀</span> Quick</p><p><span>🔒</span> Safe</p>", "emoji in place of icons, 2 times"),
])
def test_worn_habits_of_generated_pages_are_named(probe, body, says):
    assert says in " ".join(probe(body, "system").get("worn-habit", [])), probe(body, "system")


@pytest.mark.parametrize("body", [
    LABELLED.replace("{}", "margin:0;font-size:14px"),  # Dates and places over a line of a story, in plain words.
    '<h1 style="font-size:60px;font-style:italic">Tomorrow, <b>on paper</b></h1>', '<h2 style="font-size:40px">What went <em>unsold</em></h2>',
    '<blockquote style="border-left:3px solid #06c;padding-left:12px">One baker said so.</blockquote>', "<p>© 2026 Hearth™</p><p>©</p>",
])
def test_choices_that_only_resemble_a_worn_habit_pass(probe, body):
    assert "worn-habit" not in probe(body, "system")


def test_buttons_that_do_nothing_are_told_from_those_that_act(probe):
    found = probe("""<button id=dead>Save</button><button onclick="document.title = 'x'">Rename</button><button disabled>Off</button>
      <button aria-pressed=true>Chosen</button><button popovertarget=menu>Menu</button><div id=menu popover>Items</div>
      <button onclick="setTimeout(() => out.textContent = 'later', 700)">Slow</button><p id=out></p>
      <form><input required aria-label=Name><button>Send</button></form><button onclick="location.reload()">Again</button>""", "press")
    assert [row.split(":")[0] for row in found.get("dead-control", [])] == ["#dead"]


def test_contrast_is_measured_on_the_pixels_behind_the_words(browser, tmp_path):
    path = tmp_path / "page.html"
    path.write_text("""<!doctype html><html lang=en><title>t</title><body style="margin:0;font:18px/1.5 Arial">
      <p id=picture style="margin:0;padding:20px;color:#fff;background:linear-gradient(90deg,#000 50%,#eee 50%)">White words cross from a dark half of a picture into a light half of it, and go on for the whole line</p>
      <p id=veil style="opacity:.3">Faded words</p><p id=fine>Plain words</p>
      <div style="height:30px;overflow:hidden">Shown<p id=below style="margin:20px 0 0;color:#fff">Below the edge of its box</p></div>
      <div style="mask-image:linear-gradient(#000,transparent)"><p id=fading style="color:#aaa">Fading on purpose</p></div>
      <div style="position:fixed;inset:auto 0 0;padding:10px;background:#fff;color:#ddd" id=bar>A faint bar</div></body>""", encoding="utf-8")
    found, lab = FORGE.design_check.Findings(), browser.page()
    with FORGE.design_look.shown(browser, path.as_uri(), LAPTOP, {}) as page:
        assert FORGE.design_check._read(page, lab, FORGE.design_check.probe(), LAPTOP, found, True) == 0
    lab.close()
    assert {row["at"]: row["rule"] for row in found.rows()} == {"#picture": "low-contrast", "#veil": "low-contrast", "#bar": "low-contrast"}


def test_keyboard_focus_must_show_and_stay_in_sight(browser, tmp_path):
    path = tmp_path / "page.html"
    path.write_text("""<!doctype html><html lang=en><title>t</title><input type=date aria-label=Day><button id=after style="outline:none">After</button>""", encoding="utf-8")
    found = FORGE.design_check.Findings()
    with FORGE.design_look.shown(browser, path.as_uri(), LAPTOP, {}) as page:
        FORGE.design_check._keyboard(page, FORGE.design_check.probe(), LAPTOP.width, found)
    assert "#after" in {row["at"] for row in found.rows()}
    path.write_text("""<!doctype html><html lang=en><title>t</title><style>#plain:focus{outline:none}#ring:focus{outline:3px solid red}
      .field:focus-within{background:gold}.field input{outline:none;border:0}</style><button id=plain>One</button><button id=ring>Two</button><button id=chosen style="outline:2px solid" onfocus="this.style.outline='3px dashed'" onblur="this.style.outline='2px solid'">Three</button>
      <label class=field>Name <input id=inside></label><button id=off style="position:absolute;left:0;top:-90px">Off</button>""", encoding="utf-8")
    found = FORGE.design_check.Findings()
    with FORGE.design_look.shown(browser, path.as_uri(), LAPTOP, {}) as page:
        stops = FORGE.design_check._keyboard(page, FORGE.design_check.probe(), LAPTOP.width, found)
    assert stops == 5 and {row["at"]: row["rule"] for row in found.rows()} == {"#plain": "no-focus", "#off": "hidden-focus"}
    path.write_text(SOUND.replace("</main>", "<input id=last aria-label=Name autofocus></main>"), encoding="utf-8")  # A state may leave the focus in the last field.
    with FORGE.design_look.shown(browser, path.as_uri(), LAPTOP, {"do": [{"type": ["#last", "Ada"]}]}) as page:
        assert FORGE.design_check._keyboard(page, FORGE.design_check.probe(), LAPTOP.width, FORGE.design_check.Findings()) == 3


def test_focus_stays_in_an_open_dialog(browser, tmp_path):
    found = {}
    for name, dialog in (("own", '<div role=dialog aria-modal=true aria-label=Till style="position:fixed;inset:100px;background:#fff"><button>Connect</button></div>'),
                         ("native", "<dialog id=till><button>Connect</button></dialog><script>till.showModal()</script>")):
        (tmp_path / "page.html").write_text(SOUND.replace("</main>", f"{dialog}</main>"), encoding="utf-8")
        found[name] = FORGE.design_check.Findings()
        with FORGE.design_look.shown(browser, (tmp_path / "page.html").as_uri(), LAPTOP, {}) as page:
            FORGE.design_check._keyboard(page, FORGE.design_check.probe(), 1440, found[name])
    rules = {name: {row["rule"] for row in rows.rows()} for name, rows in found.items()}
    assert "focus-escapes" in rules["own"] and "focus-escapes" not in rules["native"], rules


def test_motion_faults(browser, tmp_path):
    path = tmp_path / "page.html"
    path.write_text("""<!doctype html><html lang=en><title>t</title><style>@keyframes spin{to{rotate:1turn}}#dot{width:20px;height:20px;background:red;animation:spin 1s infinite}
      .late{opacity:0;transition:opacity .2s}.late.in{opacity:1}</style><div id=dot></div><p>First words</p><div style="height:1200px"></div>
      <p class=late>Words that wait for the reader to arrive before they show</p>
      <script>new IntersectionObserver(all => all.forEach(e => e.isIntersecting && e.target.classList.add('in'))).observe(document.querySelector('.late'))</script>""", encoding="utf-8")
    lab = browser.page()

    def moves():
        found = FORGE.design_check.Findings()
        FORGE.design_check._motion(browser, lab, path.as_uri(), {}, found)
        return {row["rule"]: row["note"] for row in found.rows()}

    assert set(moves()) == {"endless-motion", "ignores-reduced-motion"}
    # A script moves a thing without telling the browser, whatever the reader asked for.
    path.write_text("""<!doctype html><html lang=en><title>t</title><p>Words</p><div id=box style="width:200px;height:200px;background:red"></div>
      <script>(function go(t) { box.style.transform = `translateX(${t / 4 % 600}px)`; requestAnimationFrame(go); })(0)</script>""", encoding="utf-8")
    assert "by script or film" in moves()["ignores-reduced-motion"]
    path.write_text("""<!doctype html><html lang=en><title>t</title><p>Words</p><script>setTimeout(() => document.body.insertAdjacentHTML('beforeend',
      '<div style="position:fixed;inset:auto 0 0;height:300px;background:#246">We use cookies</div>'), 1800)</script>""", encoding="utf-8")
    assert "ignores-reduced-motion" not in moves()
    lab.close()


def test_a_page_without_its_scripts_or_pictures_can_be_read(browser, tmp_path):
    path, lab = tmp_path / "page.html", browser.page()
    (tmp_path / "main.js").write_text("for (const late of document.querySelectorAll('.late')) late.classList.add('in');", encoding="utf-8")
    (tmp_path / "sky.png").write_bytes(painted(browser, '<div style="height:200px;background:#123"></div>'))

    def poor(head, script="<script src=main.js></script>", ground="#fff"):
        path.write_text(f"""<!doctype html><html lang=en><title>t</title><style>.late{{opacity:0}}.js .late{{opacity:0}}.late.in{{opacity:1}}h1{{margin:0;height:200px;color:#fff;background:{ground} url(sky.png)}}</style>{head}
          <h1>Night on the water</h1><p class=late>Words that wait for the reader to arrive before they show</p>{script}""".replace(".late{opacity:0}", "" if head else ".late{opacity:0}", 1), encoding="utf-8")
        found = FORGE.design_check.Findings()
        FORGE.design_check._poor(browser, lab, path.as_uri(), {}, found)
        return {row["rule"]: row["note"] for row in found.rows()}

    mark = "<script>document.documentElement.classList.add('js')</script>"
    bare = poor("")
    assert "Words that wait" in bare["waits-for-script"] and "lost" not in bare["waits-for-script"] and "1.0 to 1 without it" in bare["waits-for-picture"]
    assert "when a script file is lost" in poor(mark)["waits-for-script"]
    assert poor(mark, """<script src=main.js onerror="document.documentElement.classList.remove('js')"></script>""", "#123") == {}
    lab.close()


def test_a_first_screen_that_costs_too_much_is_told(browser, tmp_path):
    picture = painted(browser, '<div style="height:200px;background:#246"></div>')
    (tmp_path / "small.png").write_bytes(picture)
    (tmp_path / "large.png").write_bytes(picture + bytes(2_500_000))
    page = '<!doctype html><html lang=en><title>t</title><h1>Boats</h1><img src=%s.png alt="A boat" width=300 height=200><div style="height:3000px"></div><img src=large.png loading=lazy alt="" width=300 height=200>'
    for name in ("small", "large"):
        (tmp_path / f"{name}.html").write_text(page % name, encoding="utf-8")
    lab = browser.page()

    def costs(address):
        found = FORGE.design_check.Findings()
        with FORGE.design_look.shown(browser, address, LAPTOP, {}, settle=False) as opened:
            FORGE.design_check._read(opened, lab, FORGE.design_check.probe(), LAPTOP, found, True)
        return {row["rule"]: row["note"] for row in found.rows()}

    with FORGE.design._site(tmp_path) as root:
        assert "heavy-start" not in costs(f"{root}/small.html")
        assert "2.5 MB" in costs(f"{root}/large.html")["heavy-start"]
    lab.close()


def test_check_passes_a_sound_page_and_fails_a_faulty_one(browser, tmp_path):
    good, bad = tmp_path / "good.html", tmp_path / "bad.html"
    good.write_text(SOUND, encoding="utf-8")
    # On a phone lying on its side the tall letters climb into the line at the top.
    bad.write_text(SOUND.replace("<main>", '<main><div style="width:700px">x</div><p>Trusted by 500+ ferry lines</p>').replace("</main>", """</main><div style="height:100vh;position:relative">
      <b style="position:absolute;left:20px;top:8px">Harbour</b><b style="position:absolute;left:20px;bottom:20px;font:60px/1 Arial">A<br>B<br>C<br>D<br>E<br>F</b></div>"""), encoding="utf-8")
    facts = tmp_path / "brief.md"
    facts.write_text("Boats cross every forty minutes. A return is six pounds.", encoding="utf-8")
    done = run_raw("--pretty", "design", "check", str(good), "--facts", str(facts), timeout=120)
    assert done.returncode == 0 and "0 to fix, 0 to decide; 30 widths from 320 to 2560 px" in done.stdout, done.stdout + done.stderr
    done = run_raw("design", "check", str(bad), "--facts", str(facts), timeout=120)
    rows = {row["rule"]: row for row in json.loads(done.stdout)["pages"][0]["findings"]}
    assert done.returncode == 1 and rows["sideways-scroll"]["widths"][0] == 320 and max(rows["sideways-scroll"]["widths"]) < 760
    assert "Trusted by" in rows["unsourced"]["note"] and rows["text-overlap"]["widths"] == [844]


def test_a_plan_opens_each_state_the_way_a_visitor_reaches_it(browser, tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text(SOUND.replace("</main>", """<p id=now></p><p id=name></p><p id=net>online</p><button id=open>Open a note</button><textarea id=note aria-label=Note hidden></textarea></main>
      <script>now.textContent = new Date().toISOString().slice(0, 13); document.getElementById('name').textContent = localStorage.getItem('name') || 'nobody';
      addEventListener('offline', () => net.textContent = 'offline'); open_ = document.getElementById('open'); open_.onclick = () => { note.hidden = false; note.focus(); }</script>"""), encoding="utf-8")
    plan = tmp_path / "design.json"
    plan.write_text(json.dumps({"version": 1, "root": "site", "screens": {"home": {"open": "index.html", "states": {
        "evening visit": {"at": "2026-12-22T19:40:00+00:00", "storage": {"name": "Ada"}, "offline": True,
                          "do": [{"click": "text=Open a note"}, {"type": ["#note", "Bring a coat"]}]}}}}}), encoding="utf-8")
    first, state = FORGE.design_plan.load(str(plan)).states
    read = "() => [now.textContent, document.getElementById('name').textContent, net.textContent, note.value]"
    with FORGE.design._site(site) as address:
        for how, expected in ((state.how, ["2026-12-22T19", "Ada", "offline", "Bring a coat"]), (first.how, [None, "nobody", "online", ""])):
            with FORGE.design_look.shown(browser, f"{address}/index.html", PHONE, how) as page:
                assert page.evaluate(read)[1:] == expected[1:] and expected[0] in (None, page.evaluate(read)[0])
    assert (first.label, state.label) == ("home", "home (evening visit)")


def test_a_plan_makes_the_server_slow_broken_or_empty_and_misses_no_state(browser, tmp_path):
    (tmp_path / "orders.html").write_text(SOUND.replace("</main>", """<p id=out>Loading orders</p></main><script>
      fetch('/api/orders').then(r => { if (!r.ok) throw Error(r.status); return r.json(); }).then(all => { out.textContent = all.length ? all.join(', ') : 'No orders yet'; })
        .catch(error => { out.textContent = 'Could not load orders: ' + error.message; });</script>"""), encoding="utf-8")
    plan = tmp_path / "design.json"
    states = {"empty": {"json": []}, "loading": "never", "error": 503, "long list": {"json": ["Ada", "Grace"]}}
    plan.write_text(json.dumps({"version": 1, "screens": {"orders": {"open": "orders.html", "states": {
        name: {"network": {"*/api/orders": answer}} for name, answer in states.items()}}}}), encoding="utf-8")
    loaded = FORGE.design_plan.load(str(plan))
    with FORGE.design._site(loaded.root) as address:
        said = {}
        for state in loaded.states[1:]:
            with FORGE.design_look.shown(browser, f"{address}/orders.html", PHONE, state.how) as page:
                said[state.name] = page.evaluate("() => out.textContent")
    assert loaded.missing == [] and said == {"empty": "No orders yet", "loading": "Loading orders",
                                             "error": "Could not load orders: 503", "long list": "Ada, Grace"}


PIXELS = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAMAAAACCAIAAAASFvFNAAAADElEQVR4nGNgQAYAAA4AAamRc7EAAAAASUVORK5CYII=")  # Three wide, two high.
TALE = """<!doctype html><html lang=en><head><meta charset=utf-8><title>t</title><style>body{margin:0;font:24px/1.4 Arial}
.night{height:400vh}.stage{position:sticky;top:0;height:100vh;background:#111}.stage p{position:absolute;left:40px;top:200px;margin:0;opacity:0}</style></head>
<body><h1>One night</h1><section class=night><div class=stage><p id=one style="color:#fff">The anchor drags</p><p id=two style="color:#333">Nobody has noticed</p></div></section>
<div style="height:2200px;background:#eee"></div><p>The end of it</p>
<script>const night = document.querySelector('.night');
addEventListener('scroll', () => { const p = -night.getBoundingClientRect().top / (night.offsetHeight - innerHeight); one.style.opacity = p < .5 ? 1 : 0; two.style.opacity = p < .5 ? 0 : 1; }); one.style.opacity = 1</script></body></html>"""


def read(browser, path, how=None, size=LAPTOP):
    """What reading a page stop by stop finds, by rule and place."""
    found, lab = FORGE.design_check.Findings(), browser.page()
    with FORGE.design_look.shown(browser, path.as_uri(), size, how or {}, settle=False) as page:
        FORGE.design_check._read(page, lab, FORGE.design_check.probe(), size, found, True)
    lab.close()
    return {(row["rule"], row["at"]) for row in found.rows()}


def test_a_stage_is_read_at_each_stop_of_the_scroll(browser, tmp_path):
    path = tmp_path / "page.html"
    path.write_text(TALE, encoding="utf-8")
    assert read(browser, path) == {("low-contrast", "#two"), ("blank-screen", "page")}


def test_steps_that_share_a_moment_are_found(browser, tmp_path):
    path = tmp_path / "page.html"
    late = TALE.replace("color:#333", "color:#fff").replace("two.style.opacity = p < .5 ? 0 : 1;", "two.style.opacity = p < .3 ? 0 : 1;")
    path.write_text(late, encoding="utf-8")
    assert ("text-overlap", "#two") in read(browser, path)
    path.write_text(late.replace("p < .3", "p < .5"), encoding="utf-8")
    assert read(browser, path) == {("blank-screen", "page")}
    # A headline that rises out of a tight mask for two seconds, and does not notice that its reader has left.
    rises = "@keyframes rise{from{transform:translateY(110%)}}#one{overflow:hidden;font-size:60px;line-height:1}#one span{display:block;animation:rise .5s}"
    path.write_text(late.replace("p < .3", "p < .1").replace("</style>", rises + "</style>").replace("The anchor drags", "<span>The anchor drags</span>")
                    .replace("one.style.opacity = p < .5 ? 1 : 0;", "one.style.opacity = p < .1 || performance.now() < 2500 ? 1 : 0;"), encoding="utf-8")
    found, lab = FORGE.design_check.Findings(), browser.page()
    FORGE.design_check._motion(browser, lab, path.as_uri(), {}, found)
    lab.close()
    assert "text-overlap" in {row["rule"] for row in found.rows()}


def test_a_scene_is_read_on_a_small_laptop_too(browser, tmp_path):
    """Its list has room on a tall screen, and runs over the headline on a low one."""
    page = tmp_path / "page.html"
    page.write_text(SOUND.replace("<main>", """<section style="height:300vh"><div style="position:sticky;top:0;height:100vh;overflow:hidden"><p style="position:absolute;top:20px;left:30px;height:560px;display:flex;align-items:end">
      <span>The last line of a long list</span></p><h2 style="position:absolute;bottom:60px;left:30px;margin:0">Everything on one page</h2></div></section><main>"""), encoding="utf-8")
    with FORGE.browser.crew(str(browser.path)) as share:
        rows = [row for row in FORGE.design_check.measure(share, [(page.as_uri(), {}, True)])[0]["findings"] if row["rule"] == "text-overlap"]
    assert rows and {1280} <= set(rows[0]["widths"]) and not {390, 820, 1440} & set(rows[0]["widths"]), rows


def test_words_under_a_card_that_lets_the_pointer_through_are_not_judged(browser, tmp_path):
    card = '<div style="position:relative;width:400px;height:200px;background:#fff"><p style="margin:0;padding:80px 20px;color:#ddd">Words that were read before</p><div style="position:absolute;inset:0;pointer-events:none;{}"></div></div>'
    for look, judged in (("background:#12303a", 0), ("background:rgb(0 0 0/.1)", 1), ("background:url(data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==)", 1)):
        (tmp_path / "page.html").write_text(f"<!doctype html><html lang=en><title>t</title><body>{card.format(look)}", encoding="utf-8")
        with FORGE.design_look.shown(browser, (tmp_path / "page.html").as_uri(), LAPTOP, {}) as page:
            assert len(page.evaluate(FORGE.design_check.probe(), "texts")) == judged, look


def test_what_only_looks_like_overlap_passes(browser, tmp_path, probe):
    path = tmp_path / "page.html"
    head = "<!doctype html><html lang=en><title>t</title><style>body{margin:0;font:20px/1.5 Arial;background:#fff}p{margin:20px}"
    path.write_text(head + """#chat{position:fixed;right:12px;bottom:12px;padding:12px 18px;border-radius:99px;background:#123;color:#fff}</style>
      <p>""" + "Boats cross to the island every forty minutes from April to October. " * 30 + "</p><a id=chat href='#x'>Chat with us</a><p id=x>End</p>", encoding="utf-8")
    assert "text-overlap" not in {rule for rule, _ in read(browser, path, size=PHONE)}
    turning = '<h1 style="position:relative;height:60px">Ferries <span style="position:absolute;left:200px;opacity:.5">daily</span><span style="position:absolute;left:200px;opacity:.5">hourly</span></h1>'
    assert "text-overlap" not in probe(turning) and "text-overlap" in probe(turning.replace("opacity:.5", "opacity:1"))


def test_what_a_reveal_brings_in_later_is_laid_out_well_too(probe):
    label = '<div style="{}"><div style="width:120px;overflow:hidden;white-space:nowrap">A label that is far too long</div></div>'
    assert "loses" in " ".join(probe(label.format("opacity:0;transform:translateY(24px)")).get("cut-off", []))
    for hidden in ("opacity:0;pointer-events:none", "opacity:0;transform:translateX(-80px)", "visibility:hidden"):
        assert "cut-off" not in probe(label.format(hidden)), hidden


def test_the_first_screen_is_judged_once_it_has_arrived(browser, tmp_path):
    path = tmp_path / "page.html"
    head = "<!doctype html><html lang=en><title>t</title><style>body{margin:0;font:20px/1.5 Arial}"
    path.write_text(head + "#pale{color:#ccc;opacity:0}</style><h1>Harbour ferry</h1><p id=pale>Boats cross every forty minutes</p><script>setTimeout(() => { pale.style.opacity = 1; }, 1100)</script>", encoding="utf-8")
    assert read(browser, path) == {("low-contrast", "#pale")}
    path.write_text(head + "body{opacity:0}</style><h1>Harbour ferry</h1><script>setTimeout(() => { document.body.style.opacity = 1; }, 1000)</script>", encoding="utf-8")
    assert read(browser, path) == set()


def test_a_script_that_holds_the_page_back_ends_nothing(tmp_path):
    class Slow(BaseHTTPRequestHandler):
        def do_GET(self):
            script = self.path.endswith(".js")
            if script:
                time.sleep(1.6)
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript" if script else "text/html")
            self.end_headers()
            self.wfile.write(b"" if script else SOUND.replace("</head>", "<script src=/slow.js></script></head>").encode())

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Slow) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        done = run_raw("design", "check", f"http://127.0.0.1:{server.server_port}/", timeout=180)
        server.shutdown()
    assert done.returncode == 0, done.stdout + done.stderr


def test_words_are_judged_where_a_reader_has_them(browser, tmp_path):
    path = tmp_path / "page.html"
    head = "<!doctype html><html lang=en><title>t</title><style>body{margin:0;font:20px/1.5 Arial}"
    # Lit as they are read; hidden again once they leave; and an app that scrolls a box of its own.
    path.write_text(head + """p{margin:700px 40px}.w{color:#ddd}.w.lit{color:#111}</style><p>Start</p><p class=w>These words light up near the middle</p><p class=w>And so do these</p><p>End</p>
      <script>addEventListener('scroll', () => document.querySelectorAll('.w').forEach(p => p.classList.toggle('lit', p.getBoundingClientRect().top < innerHeight * .4)))</script>""", encoding="utf-8")
    assert read(browser, path) == set()
    # A ground that stays while the words pass over it, dark above and pale below, and a clear bar they pass under.
    path.write_text(head + """body{background:linear-gradient(#111 30%,#fafafa 30%) fixed}p{margin:700px 40px}header{position:fixed;inset:0 0 auto;padding:20px;color:#fff}</style>
      <header>Menu</header><p>These words pass</p><p>And these</p><p>The end</p>""", encoding="utf-8")
    assert read(browser, path) == set()
    path.write_text(head + """html,body{height:100%}body{overflow-x:hidden}#app{height:100vh;overflow:auto}p{margin:0;padding:500px 40px}</style><main id=app><p>Dark words</p><p id=pale style="color:#ddd">Pale words</p><p>More</p></main>""", encoding="utf-8")
    assert read(browser, path) == {("low-contrast", "#pale")}
    path.write_text(head + """header{position:fixed;inset:0 0 auto;padding:20px;color:#fff}section{height:900px;background:#111}section+section{background:#fafafa}</style>
      <header id=bar>Menu</header><section></section><section><p style="padding:300px 40px">Words</p></section><section><p style="padding:300px 40px">Words</p></section>""", encoding="utf-8")
    assert ("low-contrast", "#bar") in read(browser, path)


def test_words_that_stay_must_stay_readable(browser, tmp_path):
    path = tmp_path / "page.html"
    tale = TALE.replace("one.style.opacity = p < .5 ? 1 : 0; two.style.opacity = p < .5 ? 0 : 1;", "document.querySelector('.stage').style.background = p < .5 ? '#111' : '#eee';")
    path.write_text(tale, encoding="utf-8")
    assert ("low-contrast", "#one") in read(browser, path)


def test_a_page_that_grows_or_scrolls_its_body_is_read_to_the_end(browser, tmp_path):
    path = tmp_path / "page.html"
    head, pale = "<!doctype html><html lang=en><title>t</title><style>body{margin:0;font:20px/1.5 Arial}", '<div style="height:2600px">Words</div><p id=pale style="color:#ddd">Pale words</p>'
    path.write_text(f"{head}html,body{{height:100%;overflow-x:hidden}}</style>{pale}", encoding="utf-8")
    assert ("low-contrast", "#pale") in read(browser, path)
    path.write_text(f"""{head}</style><div style="height:1200px">Words</div><div id=late></div><script>addEventListener('scroll', () => {{ if (!late.firstChild) late.innerHTML = `{pale}`; }})</script>""", encoding="utf-8")
    assert ("low-contrast", "#pale") in read(browser, path)


def test_a_state_starts_where_its_address_points(browser, tmp_path):
    path = tmp_path / "page.html"
    path.write_text("""<!doctype html><html lang=en><title>t</title><style>body{margin:0;font:20px/1.5 Arial}</style><h1>Top</h1><div style="height:2000px"></div>
      <section id=ask><button id=no onclick="this.textContent = 'Kept'">No</button></section><div style="height:1500px"></div>
      <script>addEventListener('scroll', () => { document.querySelector('#no').hidden = scrollY < 1500; }); document.querySelector('#no').hidden = scrollY < 1500</script>""", encoding="utf-8")
    with FORGE.design_look.shown(browser, f"{path.as_uri()}#ask", LAPTOP, {"do": [{"click": "text=No"}]}) as page:
        assert page.evaluate("() => document.querySelector('#no').textContent") == "Kept"
        assert next(FORGE.design_look.walk(page, LAPTOP)) == 0 and page.evaluate("() => scrollY") == 0
    with FORGE.browser.crew(str(browser.path), most=2) as share:
        there, top = (FORGE.design_look.look(share, f"{path.as_uri()}{place}", tmp_path / "out", [LAPTOP], {}, arrives=False) for place in ("#ask", ""))
    stops = [int(done["pictures"][-1]["shows"].split()[0]) for done in (there, top)]
    assert stops[0] == stops[1] + 1 and there["first"].data != top["first"].data  # The place itself comes first, then the walk from the top.


def test_faults_inside_a_box_that_scrolls_are_seen(probe):
    app = '<main style="height:100vh;overflow:auto"><div style="width:120px;overflow:hidden;white-space:nowrap">A label that is far too long</div><div style="height:2000px"></div></main>'
    assert "loses" in " ".join(probe(app).get("cut-off", [])) and "cut-off" not in probe(app.replace("overflow:hidden", "overflow:auto"))
    tabs = '<div style="width:300px;background:#222;color:#fff"><div style="display:flex;overflow-x:auto;white-space:nowrap"><span>Postgres and MySQL</span><span>Payments</span><span>Kubernetes</span></div></div>'
    assert "escapes-box" not in probe(tabs) and "escapes-box" in probe(tabs.replace("overflow-x:auto", ""))


def test_right_choices_in_other_languages_and_on_other_systems_pass(probe):
    assert "broken-word" not in probe('<h1 style="width:300px;font-size:60px" lang=ja>海底ケーブルの音を聞いて錨より先に知らせます</h1>')
    turned = f'<img alt=x width=300 height=200 style="rotate:4deg" src="data:image/png;base64,{base64.b64encode(PIXELS).decode()}">'
    assert "stretched-image" not in probe(turned, "structure") and "stretched-image" in probe(turned.replace("height=200", "height=280"), "structure")
    assert "fallback-font" not in probe('<p style="font-family:Segoe UI,Helvetica Neue,Arial">Fares</p>', "system")


def test_a_strict_page_is_not_blamed_for_what_the_check_adds(browser, tmp_path):
    (tmp_path / "site.css").write_text("body{margin:0;font:20px/1.5 Arial}#pale{color:#ccc}", encoding="utf-8")
    (tmp_path / "index.html").write_text("""<!doctype html><html lang=en><head><meta charset=utf-8><title>t</title><meta http-equiv="Content-Security-Policy" content="default-src 'self'; style-src 'self'">
      <link rel=stylesheet href=site.css></head><body><p>Dark words</p><p id=pale>Pale words</p></body></html>""", encoding="utf-8")
    found, lab = FORGE.design_check.Findings(), browser.page()
    with FORGE.design._site(tmp_path) as address, FORGE.design_look.shown(browser, f"{address}/index.html", LAPTOP, {}) as page:
        FORGE.design_check._read(page, lab, FORGE.design_check.probe(), LAPTOP, found, True)
        assert page.problems() == []
    lab.close()
    assert {(row["rule"], row["at"]) for row in found.rows()} == {("low-contrast", "#pale")}


def test_the_local_server_hands_out_the_site_and_nothing_else(tmp_path):
    site = tmp_path / "site"
    (site / "img").mkdir(parents=True)
    for name in ("index.html", ".env", "img/a.txt"):
        (site / name).write_text("x", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    links = []
    try:
        (site / "out").symlink_to(tmp_path, target_is_directory=True)
        (site / "shown").symlink_to(site / ".env")
        (site / "sly").mkdir()
        (site / "sly/index.html").symlink_to(tmp_path / "secret.txt")
        links = ["/out/secret.txt", "/out/", "/shown", "/sly/", "/sly/index.html"]
    except OSError:  # Windows lets only some users make links.
        pass
    with FORGE.design._site(site) as address:
        assert urlopen(f"{address}/").read() == urlopen(f"{address}/img/a.txt").read() == b"x"
        for path in ("/.env", "/img/", "/../secret.txt", "/missing", *links):
            with pytest.raises(HTTPError, match="404"):
                urlopen(address + path)


def test_a_page_that_changes_under_a_look_is_told(tmp_path, capsys):
    page = tmp_path / "index.html"
    page.write_text("before", encoding="utf-8")
    with FORGE.design._site(tmp_path) as address:
        assert urlopen(f"{address}/index.html").read() == urlopen(f"{address}/index.html").read() == b"before"
    assert capsys.readouterr().err == ""
    with FORGE.design._site(tmp_path) as address:
        urlopen(f"{address}/").read()
        page.write_text("and after", encoding="utf-8")
        assert urlopen(f"{address}/index.html").read() == b"and after"
    assert "Changed while this ran" in (said := capsys.readouterr().err) and "index.html. Run it again" in said


def test_the_local_server_turns_nobody_away(tmp_path):
    (tmp_path / "a.txt").write_text("here", encoding="utf-8")
    with FORGE.design._site(tmp_path) as root:
        port, callers = int(root.rsplit(":", 1)[1]), []
        for _ in range(100):  # All of them knock before the first is served.
            caller = socket.socket()
            caller.setblocking(False)
            caller.connect_ex(("127.0.0.1", port))
            callers.append(caller)
        answers = []
        for caller in callers:
            caller.settimeout(10)
            for _ in range(100):  # The knock of a non-blocking caller may take a moment to be heard.
                try:
                    caller.sendall(b"GET /a.txt HTTP/1.0\r\n\r\n")
                    break
                except OSError:
                    time.sleep(0.02)
            answers.append(caller.recv(4096).split(b" ")[1])
            caller.close()
    assert answers == [b"200"] * 100


def test_a_state_that_answers_with_an_error_is_no_script_error(browser, tmp_path):
    (tmp_path / "orders.html").write_text(SOUND.replace("</main>", """<p id=out>Loading</p></main><script>
      fetch('/api/orders').then(r => { out.textContent = r.ok ? 'Orders' : 'Could not load orders. Try again in a minute.'; });</script>"""), encoding="utf-8")
    with FORGE.design._site(tmp_path) as address:
        began = time.monotonic()  # The page never reads the body of the answer, which leaves the request open for good.
        for how, expected in (({"network": {"*/api/orders": 503}}, []), ({}, ["404"])):
            with FORGE.design_look.shown(browser, f"{address}/orders.html", PHONE, how) as page:
                assert [text for text in page.problems() if "404" in text or "503" in text] == [] if not expected else "404" in " ".join(page.problems())
        assert time.monotonic() - began < 20


def test_a_request_that_never_ends_does_not_hold_the_check_up(browser, tmp_path):
    (tmp_path / "orders.html").write_text(SOUND.replace("</main>", "</main><script>fetch('/api/orders')</script>"), encoding="utf-8")
    with FORGE.design._site(tmp_path) as address:
        began = time.monotonic()
        with FORGE.design_look.shown(browser, f"{address}/orders.html", PHONE, {"network": {"*/api/orders": "never"}}):
            assert time.monotonic() - began < 15


def test_steps_press_keys_that_submit_and_scroll_that_stays(browser, tmp_path):
    path = tmp_path / "page.html"
    path.write_text(SOUND.replace("</main>", """<form onsubmit="event.preventDefault(); out.textContent += ' sent'"><input id=q aria-label=Search></form><button id=b onclick="out.textContent += ' pressed'">Go</button>
      <p id=out></p><div style="height:3000px"></div><p id=end>End</p></main>"""), encoding="utf-8")
    how = {"do": [{"type": ["#q", "boats"]}, {"press": "Enter"}, {"press": "Tab"}, {"press": "Space"}, {"scroll": "#end"}]}
    with FORGE.design_look.shown(browser, path.as_uri(), LAPTOP, how) as page:
        assert page.evaluate("() => [q.value, out.textContent.trim(), scrollY > 1000]") == ["boats", "sent pressed", True]


def test_steps_reach_into_dialogs_drag_and_hold_keys(browser, tmp_path):
    path = tmp_path / "page.html"
    path.write_text("""<!doctype html><html lang=en><title>t</title><button onclick="told.textContent += 'behind '">Move it</button><p id=told></p>
      <div id=card style="width:80px;height:40px;background:#ccc">Bus</div><div id=bay style="position:absolute;left:600px;top:400px;width:120px;height:120px;background:#eee">Bay</div>
      <dialog id=ask><button onclick="told.textContent += 'inside '; ask.close()">Move it</button></dialog><script>ask.showModal();
      let held = false; card.onpointerdown = () => { held = true; }; addEventListener('pointerup', e => { if (held && e.target === bay) told.textContent += 'parked '; });
      addEventListener('keydown', e => { if (e.metaKey && e.code === 'KeyK') told.textContent += 'found '; });</script>""", encoding="utf-8")
    how = {"do": [{"click": "text=Move it"}, {"drag": ["#card", "#bay"]}, {"press": "Meta+k"}]}
    with FORGE.design_look.shown(browser, path.as_uri(), LAPTOP, how) as page:
        assert page.evaluate("() => told.textContent") == "inside parked found "


def test_a_thing_is_dragged_by_a_finger_or_held_in_the_hand_and_a_dead_one_is_told(browser, tmp_path):
    path = tmp_path / "page.html"
    page = """<!doctype html><html lang=en><title>t</title><style>div{position:absolute;width:80px;height:80px;touch-action:none}</style><p id=told style="margin:300px 20px">Nothing</p>
      <div id=ship style="left:20px;top:20px;background:#345"></div><div id=berth style="left:220px;top:420px;background:#ddd"></div><script>let by;
      ship.onpointerdown = e => { by = e.pointerType; ship.setPointerCapture(e.pointerId); }; ship.onpointerup = () => { told.textContent = `berthed by ${by}`; by = null; };
      ship.onpointermove = e => { if (by) { ship.style.left = `${e.clientX - 40}px`; ship.style.top = `${e.clientY - 40}px`; told.textContent = `held by ${by}`; } };</script>"""
    path.write_text(page, encoding="utf-8")
    for size, action, says in ((PHONE, "drag", "berthed by touch"), (PHONE, "lift", "held by touch"), (LAPTOP, "lift", "held by mouse")):
        with FORGE.design_look.shown(browser, path.as_uri(), size, {"do": [{action: ["#ship", "#berth"]}]}) as shown:
            assert shown.evaluate("() => told.textContent") == says
    path.write_text(page.split("<script>")[0], encoding="utf-8")
    with pytest.raises(FORGE.design_plan.LostStep, match="moved nothing under a finger"), FORGE.design_look.shown(browser, path.as_uri(), PHONE, {"do": [{"drag": ["#ship", "#berth"]}]}):
        pass


def test_a_state_that_is_lost_does_not_hide_the_others(tmp_path):
    (tmp_path / "index.html").write_text(SOUND, encoding="utf-8")
    plan = tmp_path / "design.json"
    never = {name: "It cannot." for name in ("empty", "loading", "error", "long")}
    plan.write_text(json.dumps({"version": 1, "screens": {"home": {"open": "index.html", "never": never, "states": {
        "gone": {"do": [{"click": "text=Buy a boat"}]}, "fares hidden": {"do": [{"click": "text=Show or hide fares"}]}}}}}), encoding="utf-8")
    done = run_raw("design", "check", "--plan", str(plan), "--screen", "home (gone)", "--screen", "home (fares hidden)", timeout=180)
    pages = json.loads(done.stdout)["pages"]
    assert done.returncode == 1 and [(page["page"], [row["rule"] for row in page["findings"]]) for page in pages] == [("home (gone)", ["lost-state"]), ("home (fares hidden)", [])]
    assert "Buy a boat" in pages[0]["findings"][0]["note"] and done.stderr.count(": done") == 2


def test_a_message_cut_by_a_deadline_arrives_whole_later():
    ours, theirs = socket.socketpair()
    client = object.__new__(FORGE.browser._Socket)
    client._socket, client._buffer, client._parts = ours, bytearray(), bytearray()
    body = json.dumps({"id": 1, "text": "x" * 900}).encode()
    frame = b"\x81\x7f" + struct.pack(">Q", len(body)) + body
    try:
        theirs.sendall(frame[:400])
        with pytest.raises(TimeoutError):
            client.receive(time.monotonic() + 0.2)
        theirs.sendall(frame[400:] + b"\x81\x02{}")
        assert client.receive(time.monotonic() + 5).encode() == body and client.receive(time.monotonic() + 5) == "{}"
    finally:
        ours.close()
        theirs.close()


def test_a_crew_shares_jobs_and_leaves_no_browser_behind(browser):
    with FORGE.browser.crew(str(browser.path), most=2) as share:
        assert share([lambda own, number=number: (number, own.page().evaluate("() => 2 + 2")) for number in range(5)]) == [(number, 4) for number in range(5)]
        used = share([lambda own: own._process] * 6)
        with pytest.raises(ZeroDivisionError):
            share([lambda own: 1 / 0, lambda own: own.listen(0.1)])
    assert all(process.poll() is not None for process in used)


@pytest.mark.skipif(os.name != "posix", reason="a process is asked after by signal")
def test_no_browser_outlives_a_helper_that_is_killed(browser):
    code = ("import sys, time; sys.path.insert(0, 'tests'); from forge_test_helpers import load_zagrosi_module as load\n"
            "with load().browser.Browser() as b: print(b._process.pid, b._profile.name, flush=True); time.sleep(60)")
    helper = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, cwd=ROOT)
    pid, profile = helper.stdout.readline().split()
    helper.kill()
    helper.wait()
    for _ in range(100):
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.killpg(int(pid), signal.SIGKILL)
        pytest.fail("the browser still runs")
    assert not Path(profile).exists() or not any(Path(profile).iterdir()) or time.sleep(1) or not Path(profile).exists()


def test_a_reader_stops_more_often_where_a_scene_plays():
    stops = FORGE.design_look.stops(9000, 900, [[1000, 2700]])
    inside = [top for top in stops if 1000 <= top < 3700]
    assert stops[0] == 0 and stops[-1] == 8100 and inside[0] == 1000 and all(b - a <= 450 for a, b in zip(inside, inside[1:]))
    assert FORGE.design_look.stops(700, 900, []) == [0] and len(FORGE.design_look.stops(900_000, 900, [])) == FORGE.design_look.MOST


def test_a_look_shows_the_page_loading_and_every_stop(browser, tmp_path):
    (tmp_path / "page.html").write_text(TALE, encoding="utf-8")
    done = run_raw("design", "look", str(tmp_path / "page.html"), "--width", "390", "--out", str(tmp_path / "shots"), timeout=180)
    result = json.loads(done.stdout)
    named = [Path(name).name for item in result["pictures"] for name in item["files"]]
    assert result["success"] and [Path(item["files"][0]).name for item in result["pictures"]] == ["film-1.png", "first.png", "squint.png", "odd.png", "390-1.png"]
    assert any("scenes that hold still play for 3 screens of the scroll, too few to tell a story" in note and "never covers more than" in note for note in result["notes"]), result["notes"]
    assert {path.name for path in (tmp_path / "shots").iterdir()} == set(named)


def test_a_look_goes_to_any_place_between_the_stops(browser, tmp_path):
    (tmp_path / "page.html").write_text('<!doctype html><html lang=en><title>t</title><body style="margin:0"><div style="height:1200px;background:#c02010"></div><div style="height:1200px;background:#1020c0"></div>', encoding="utf-8")
    done = run_raw("design", "look", str(tmp_path / "page.html"), "--width", "1440", "--at", "0.1", "--at", "1500", "--out", str(tmp_path / "look"), timeout=120)
    result = json.loads(done.stdout)
    assert result["success"] and [Path(name).name for item in result["pictures"] for name in item["files"]] == ["at-1440.png"] and list(result["ask"]) == ["sheets"], done.stdout
    red, blue = dots(browser, (tmp_path / "look/at-1440.png").read_bytes(), [700, 300], [700, 1300])
    assert red[0] > 120 > 60 > red[2] and blue[2] > 120 > 60 > blue[0]
    path = tmp_path / "long.html"
    path.write_text('<!doctype html><html lang=en><title>t</title><h1>Boats</h1><div style="height:4000px"></div>', encoding="utf-8")
    notes = json.loads(run_raw("design", "look", str(path), "--width", "1440", "--out", str(tmp_path / "long"), timeout=120).stdout)["notes"]
    assert any("nothing holds still on 5 screens of page" in note for note in notes), notes
    assert "share from 0 to 1" in json.loads(run_raw("design", "look", str(tmp_path / "page.html"), "--at", "-1", "--out", "o").stdout)["error"]


def test_a_later_state_shows_the_screen_it_opens_on(browser, tmp_path):
    (tmp_path / "index.html").write_text(SOUND.replace("</main>", '<input type=file id=till aria-label=Till onchange="this.after(this.files[0].name)"><div style="height:3000px"></div></main>'), encoding="utf-8")
    (tmp_path / "june.csv").write_text("loaves,52", encoding="utf-8")
    plan = {"version": 1, "screens": {"home": {"open": "index.html", "states": {"june": {"do": [{"file": ["#till", "june.csv"]}, {"wait": "text=june.csv"}]}}}}}
    (tmp_path / "design.json").write_text(json.dumps(plan), encoding="utf-8")
    done = run_raw("design", "look", "--plan", str(tmp_path / "design.json"), "--width", "1440", "--out", str(tmp_path / "look"), timeout=120)
    assert json.loads(done.stdout)["success"], done.stdout
    names = {path.name for path in (tmp_path / "look").iterdir()}
    assert {name for name in names if name.startswith("home-june")} == {"home-june-first.png"} and "home-film.png" in names and "screens.png" in names, names
    plan["screens"]["home"]["states"]["june"]["do"] = [{"file": ["#till", "none.csv"]}]
    (tmp_path / "design.json").write_text(json.dumps(plan), encoding="utf-8")
    assert "none.csv" in json.loads(run_raw("design", "look", "--plan", str(tmp_path / "design.json"), "--out", "o").stdout)["error"]


def test_a_film_plays_the_scroll(browser, tmp_path):
    (tmp_path / "page.html").write_text(TALE, encoding="utf-8")
    done = run_raw("design", "film", str(tmp_path / "page.html"), "--width", "320", "--seconds", "4", "--fps", "6", "--out", str(tmp_path / "tale.webm"), timeout=180)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (tmp_path / "tale.webm").read_bytes().startswith(b"\x1aE\xdf\xa3") and json.loads(done.stdout)["seconds"] == 4


def shoot_list(tmp_path, **pictures):
    path = tmp_path / "pictures.json"
    path.write_text(json.dumps({"look": "One table by a window.", "pictures": pictures}), encoding="utf-8")
    return path


@pytest.mark.parametrize("target, body, pressed", [
    ("text=Continue", "<section style='opacity:0'><button>Continue</button></section><button id=seen>Continue</button>", "seen"),
    ("text=Continue", "<section inert><button>Continue</button></section><button id=seen>Continue</button>", "seen"),
    (".next", "<div style='opacity:0;pointer-events:none'><b class=next>On</b></div><b class=next id=seen>On</b>", "seen"),
    ("input", "<label id=field style='display:block;position:relative;width:200px;height:40px'>Choose<input type=button style='position:absolute;inset:0;opacity:0'></label>", "field"),  # Its own drawing lies under it.
    ("text=Continue", "<button id=behind>Continue</button><div role=dialog aria-modal=true style='position:fixed;inset:0;background:#fff'><button id=seen style='opacity:0'>Continue</button></div>", "seen"),
    ("text=Continue", "<button>Continue</button><script>const [b] = document.querySelectorAll('button'); b.style.opacity = 0; setTimeout(() => { b.style.opacity = 1; b.id = 'late'; }, 250)</script>", "late"),
])
def test_a_step_presses_what_a_visitor_sees(browser, tmp_path, target, body, pressed):
    path = tmp_path / "index.html"
    path.write_text(f"<!doctype html><title>none</title><body>{body}<script>addEventListener('click', event => {{ document.title = event.target.closest('[id]')?.id || 'another'; }})</script>", encoding="utf-8")
    page = browser.page()
    try:
        page.viewport(800, 600)
        page.open(path.as_uri())
        FORGE.design_plan.reach(page, {"do": [{"click": target}]})
        assert page.evaluate("() => document.title") == pressed
    finally:
        page.close()


def test_a_shoot_takes_first_what_others_are_made_from(tmp_path):
    look, shots = FORGE.design_pictures.load(shoot_list(tmp_path, spilt={"from": "cup", "shows": "The cup on its side."}, tall={"like": "cup", "shape": "tall", "shows": "Low in the frame."},
                                                        cup={"shows": "A white cup."}, alone={"from": "cup", "clear": True, "shows": "Only the cup is left."}))
    assert [shot.name for shot in shots] == ["cup", "spilt", "tall", "alone"]
    text = FORGE.design_pictures.order(look, [*shots[1:], shots[0]._replace(look="Gouache on paper.")])
    assert text.count("its own is: Gouache on paper.") == 1 and "Only this picture leaves the shared look" in text
    text = FORGE.design_pictures.order(look, shots)
    assert "One table by a window." in text and "2. spilt.png, landscape 1536x1024. An edit of cup.png" in text and "3. tall.png, portrait 1024x1536. The scene and look of cup.png" in text
    assert "4. alone.png, landscape 1536x1024, on a transparent background. Cut out of cup.png" in text
    for pictures, says in (({"a": {"from": "b", "shows": "x"}, "b": {"from": "a", "shows": "y"}}, "circle"), ({"a": {"from": "z", "shows": "x"}}, "not another picture"),
                           ({"a": {"shows": "x", "size": 3}}, "may hold shape"), ({"a": {"shape": "round", "shows": "x"}}, "wide, tall, square"), ({"../a": {"shows": "x"}}, "lowercase letters"), ({"sheet": {"shows": "x"}}, "writes a file of that name"), ({"hero-2x": {"shows": "x"}}, "writes a file of that name"),
                           ({"a": {"shape": ["wide"], "shows": "x"}}, "wide, tall, square"),
                           ({"a": {"around": "a", "shows": "x"}}, "not another picture"), ({"a": {"shows": "x"}, "b": {"around": {"a": [.5, .5, .7]}, "shows": "x"}}, "inside the frame"),
                           ({"a": {"shows": "x"}, "b": {"around": {"a": "left"}, "shows": "x"}}, "left, top, width"), ({"a": {"shows": "x"}, "b": {"around": 3, "shows": "x"}}, "around"),
                           ({"a": {"shows": "x"}, "b": {"around": "a", "from": "a", "shows": "x"}}, "none of `from`"),
                           ({"a": {"shows": "x"}, "b": {"within": "a", "shows": "x"}}, "within` one other picture, at its left"), ({"a": {"shows": "x"}, "b": {"within": {"a": [.9, .1, .2]}, "shows": "x"}}, "“b” lies in “a”")):
        with pytest.raises(ValueError, match=says):
            FORGE.design_pictures.load(shoot_list(tmp_path, **pictures))


def test_an_edit_that_moved_is_laid_back_over_its_original(browser, tmp_path):
    speckled = "".join(f'<i style="position:absolute;left:{x * 53 % 590}px;top:{x * 37 % 390}px;width:{9 + x % 4 * 9}px;height:{8 + x % 5 * 7}px;background:hsl({x * 47},70%,{30 + x % 5 * 9}%)"></i>' for x in range(190))
    room, small = f'<div style="position:relative;height:400px;overflow:hidden;background:#c8c0b0">{speckled}</div>', (600, 400)
    look, shots = FORGE.design_pictures.load(shoot_list(tmp_path, day={"shows": "A room."}, **{name: {"from": "day", "shows": "x"} for name in ("still", "night", "torn", "other")}, cut={"from": "day", "clear": True, "shows": "x"}))
    (tmp_path / "day.png").write_bytes(painted(browser, room, small))
    (tmp_path / "still.png").write_bytes(painted(browser, f'<div style="filter:brightness(.5)">{room}</div>', small))
    (tmp_path / "night.png").write_bytes(painted(browser, f'<div style="height:400px;background:#000;overflow:hidden"><div style="filter:brightness(.4);transform:translate(9px,-14px)">{room}</div></div>', small))
    (tmp_path / "torn.png").write_bytes(painted(browser, f'<div style="height:400px;overflow:hidden">{room}<div style="position:absolute;inset:200px 0 0;overflow:hidden"><div style="position:absolute;inset:-180px 0 0">{room}</div></div></div>', small))
    (tmp_path / "other.png").write_bytes(painted(browser, '<div style="height:400px;background:repeating-linear-gradient(35deg,#222 0 9px,#ddd 9px 21px)"></div>', small))
    said = FORGE.design_pictures.level(browser, tmp_path, shots)
    assert [text.split(" ")[0] for text in said] == ["night", "Part", "other"] and "17 px out of place" in said[0] and "20 px against day" in said[1] and "--only torn" in said[1] and "too unlike" in said[2], said
    places = [[140, 120], [333, 222], [480, 300], [75, 310]]
    day, night = (dots(browser, (tmp_path / f"{name}.png").read_bytes(), *places) for name in ("day", "night"))
    assert all(abs(a * .4 - b) <= 14 for one, two in zip(day, night) for a, b in zip(one, two)), (day, night)
    assert FORGE.design_pictures.level(browser, tmp_path, [shot for shot in shots if shot.name == "night"]) == []


def test_a_page_draws_a_picture_and_its_photograph_is_bent_back_onto_the_lines(browser, tmp_path):
    pictures, places = FORGE.design_pictures, [(60 + x * 170, 40 + y * 150, 110, 100) for y in range(3) for x in range(4)]
    boxes = lambda style: "".join(f'<i style="position:absolute;box-sizing:border-box;left:{x}px;top:{y}px;width:{w}px;height:{h}px;{style}"></i>' for x, y, w, h in places)
    look, shots = pictures.load(shoot_list(tmp_path, plan={"page": "plan.html"}, street={"from": "plan", "shows": "Twelve dark windows."}, dusk={"from": "street", "shows": "Dusk."}, sill={"within": {"dusk": [.1, .1, .3]}, "shows": "A sill."}))
    assert [(shot.name, shot.page, shot.traced) for shot in shots] == [("plan", "plan.html", False), ("street", "", True), ("dusk", "", False), ("sill", "", False)]
    text = pictures.order(look, shots[1:3])
    assert "1. street.png, landscape 1536x1024. A photograph of exactly what plan.png draws" in text and "2. dusk.png, landscape 1536x1024. An edit of street.png" in text
    assert pictures.world(shots, [{"name": "sill", "in": "dusk", "spot": [.1, .1, .3], "tone": [1, 1, 1]}]).count("over: 'street'") == 1 and "plan" not in pictures.world(shots, [])
    for wrong in ({"page": "plan.html", "from": "cup"}, {"page": ""}, {"page": "plan.html", "shape": "round"}):
        with pytest.raises(ValueError, match="drawn by its `page`"):
            pictures.load(shoot_list(tmp_path, plan=wrong, cup={"shows": "A cup."}))
    # The photograph comes back larger, shifted and leaning, on a ground full of small stones.
    stones = "".join(f'<b style="position:absolute;left:{x * 53 % 760}px;top:{x * 37 % 505}px;width:{3 + x % 4}px;height:{3 + x % 3}px;background:hsl(30,20%,{58 + x % 5 * 5}%)"></b>' for x in range(900))
    (tmp_path / "plan.png").write_bytes(painted(browser, f'<div style="position:relative;height:512px;background:#fff">{boxes("border:1.5px solid #111")}</div>', (768, 512)))
    (tmp_path / "street.png").write_bytes(painted(browser, f'<div style="position:relative;height:512px;overflow:hidden;background:#b8a890"><div style="position:absolute;inset:0;transform:translate(9px,-7px) scale(1.012) skewY(.5deg)">{stones}{boxes("background:#1c2430")}</div></div>', (768, 512)))
    sides = [(place, dot) for x, y, w, h in places for place, dot in (((x - 5, y + 50), 0), ((x + 5, y + 50), 1), ((x + w + 5, y + 50), 0), ((x + w - 5, y + 50), 1), ((x + 50, y - 5), 0), ((x + 50, y + 5), 1), ((x + 50, y + h + 5), 0), ((x + 50, y + h - 5), 1))]
    fits = lambda: sum((dot[0] < 80) == bool(dark) for (_, dark), dot in zip(sides, dots(browser, (tmp_path / "street.png").read_bytes(), *(place for place, _ in sides))))
    before = fits()
    said = pictures.level(browser, tmp_path, shots[1:2])
    assert before < len(sides) - 20 and fits() == len(sides) and said[0].startswith("street left its drawing by up to"), (before, fits(), said)
    (tmp_path / "street.png").write_bytes(painted(browser, f'<div style="position:relative;height:512px;background:#b8a890">{stones}</div>', (768, 512)))
    assert "does not follow plan" in pictures.level(browser, tmp_path, shots[1:2])[0]
    (tmp_path / "plan.png").write_bytes(painted(browser, '<div style="height:512px;background:#fff"></div>', (768, 512)))
    assert "plan shows almost no lines" in pictures.level(browser, tmp_path, shots[1:2])[0]
    # The command itself opens the page, at the size of a picture, and tells what went wrong on it.
    (tmp_path / "plan.html").write_text("<!doctype html><title>t</title><body style='margin:0;background:#20c040'><script>document.title = innerWidth; if (location.hash === '#x') throw new Error('no ink')</script>", encoding="utf-8")
    done = run_raw("--pretty", "design", "pictures", str(shoot_list(tmp_path, plan={"page": "plan.html#x"}, tall={"page": "plan.html", "shape": "tall"})), "--out", str(tmp_path / "shots"), timeout=90)
    assert done.returncode == 0 and "plan: Uncaught: Error: no ink" in done.stdout and "tall:" not in done.stdout, done.stdout + done.stderr
    again = json.loads(run_raw("design", "pictures", str(tmp_path / "pictures.json"), "--only", "plan", "--out", str(tmp_path / "shots"), timeout=90).stdout)
    assert again["success"] and again["taken"] == ["plan", "tall"] and again["notes"] == ["plan: Uncaught: Error: no ink"]
    assert [pictures.size(tmp_path / f"shots/{name}.png") for name in ("plan", "tall")] == [(1536, 1024), (1024, 1536)] and dots(browser, (tmp_path / "shots/plan.png").read_bytes(), [1500, 1000])[0] == [32, 192, 64]


def test_the_guides_own_shoots_are_valid(tmp_path):
    guide, take = ((ROOT / f"skills/design/references/{name}.md").read_text(encoding="utf-8").split("```json\n")[1].split("```")[0] for name in ("pictures", "world"))
    path = tmp_path / "pictures.json"
    path.write_text(guide, encoding="utf-8")
    assert [shot.name for shot in FORGE.design_pictures.load(path)[1]][:2] == ["hero", "impact"]
    rows = json.loads(f"{{{take}}}") | {"europe": {"shows": "x"}, "andes": {"shows": "x"}, "earth": {"around": {"europe": [0.51, 0.15, 0.22], "andes": [0.2, 0.57, 0.2]}, "shows": "x"}}
    shots = {shot.name: shot for shot in FORGE.design_pictures.load(shoot_list(tmp_path, **rows))[1]}
    assert shots["bath"].within == {"house": (0.2, 0.235, 0.22)} and set(shots["earth"].around) == {"europe", "andes"}


def test_a_picture_is_painted_around_another_and_found_in_it_again(browser, tmp_path, monkeypatch):
    pictures, asked = FORGE.design_pictures, []
    look, shots = pictures.load(shoot_list(tmp_path, street={"around": "table", "shows": "A street."}, table={"around": "cup", "shows": "A table."}, cup={"shows": "A cup."}, spilt={"from": "cup", "shows": "Spilt."},
                                           rim={"within": {"cup": [0.5, 0.5, 0.3]}, "shows": "The rim."}))
    folder = tmp_path / "shots"
    speckled = "".join(f'<i style="position:absolute;left:{x * 53 % 290}px;top:{x * 37 % 190}px;width:{9 + x % 4 * 7}px;height:{8 + x % 5 * 5}px;background:hsl({x * 47},70%,{30 + x % 5 * 9}%)"></i>' for x in range(60))

    def execute(argv, workspace, *, prompt, timeout):
        asked.append(prompt)
        if workspace.name == "parts":
            for number in range(1, 5):  # Every close take comes back in a light of its own.
                data = base64.b64encode((workspace / f"frame-table-{number}.png").read_bytes()).decode()
                (workspace / f"table-{number}.png").write_bytes(painted(browser, f'<img style="display:block;width:1536px;filter:brightness({1 + number * .04})" src="data:image/png;base64,{data}">', (1536, 1024)))
            return {"stdout": "done", "stderr": "", "timed_out": False, "seconds": 1, "returncode": 0}
        for shot in shots:
            if f" {shot.name}.png, landscape" in prompt:
                if shot.within:  # It keeps every pixel of an enlarged part.
                    (workspace / f"{shot.name}.png").write_bytes((workspace / f"frame-{shot.name}.png").read_bytes())
                    continue
                # An image tool that keeps the middle, a little lower and to the right, and darker.
                (workspace / f"{shot.name}.png").write_bytes(painted(browser, f'<div style="height:200px;background:#c8c0b0">{speckled}</div>') if not shot.around else painted(
                    browser, '<div style="height:1024px;background:#907050"><img style="position:absolute;left:630px;top:420px;width:307px;filter:brightness(.8)" '
                    f'src="data:image/png;base64,{base64.b64encode((workspace / f"{next(iter(shot.around))}.png").read_bytes()).decode()}"></div>', (1536, 1024)))
        return {"stdout": "done", "stderr": "", "timed_out": False, "seconds": 1, "returncode": 0}

    monkeypatch.setattr(pictures.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(pictures.child_process, "execute", execute)
    done = pictures.make(browser, folder, look, shots, None)
    assert done["missing"] == [] and done["seconds"] == 3 and ["frame-table.png" in text for text in asked] == [False, True, False] and "spilt.png" in asked[0]
    assert "a small part of cup.png, enlarged" in asked[1] and "Nothing moves" in asked[1]
    assert "paints all of the grey" in asked[2] and "5 times the distance" in asked[2] and "Around it: A street." in asked[2]
    empty, middle = dots(browser, (folder / "frame-table.png").read_bytes(), [20, 20], [616, 412])
    assert empty == [128, 128, 128] != middle  # The frame holds the cup and is empty around it.
    joins = {join["name"]: join for join in pictures.nest(browser, folder, shots)}
    left, top, width = joins["cup"]["spot"]
    assert abs(left - 630 / 1536) < 0.002 and abs(top - 420 / 1024) < 0.003 and abs(width - 0.2) < 0.003 and joins["cup"]["like"] > 0.95
    assert all(0.72 < part < 0.88 for part in joins["cup"]["tone"])
    left, top, width = joins["rim"]["spot"]
    assert joins["rim"]["in"] == "cup" and abs(left - 0.5) < 0.01 and abs(top - 0.5) < 0.01 and abs(width - 0.3) < 0.01
    module = pictures.world(shots, list(joins.values()))
    assert "'cup': { in: 'table', spot: [" in module and "'spilt': { over: 'cup' }" in module and "'street': {}," in module
    # A look into another state, and a state of that state, still lie where the first picture does.
    shot = pictures.Shot("cup", "wide", "x", "", "", False, {}, {}, "")
    states = [shot, shot._replace(name="spilt", source="cup"), shot._replace(name="dry", source="spilt"), shot._replace(name="rim", within={"spilt": (0.5, 0.5, 0.3)}), shot._replace(name="alone", source="cup", clear=True)]
    module = pictures.world(states, [{"name": "rim", "in": "spilt", "spot": [0.5, 0.5, 0.3], "tone": [1, 1, 1]}])
    assert "'cup': {}," in module and "'spilt': { over: 'cup' }," in module and "'dry': { over: 'cup' }," in module and "'rim': { in: 'spilt'" in module and "alone" not in module
    # Four close takes become one picture of twice the size, without a seam.
    out, done = pictures.sharpen(browser, folder, look, next(shot for shot in shots if shot.name == "table"), None)
    assert done["missing"] == [] and pictures.size(out) == (3072, 2048) and "table-4.png" in asked[-1] and "One quarter of a picture" in asked[-1]
    places = [[x, y] for x in (100, 900, 1536, 2900) for y in (90, 1024, 1900)] + [[1430, 1010], [1600, 1090]]
    before, after = dots(browser, (folder / "table.png").read_bytes(), *([x // 2, y // 2] for x, y in places)), dots(browser, out.read_bytes(), *places)
    assert all(abs(a - b) <= 4 for one, two in zip(before[:12], after[:12]) for a, b in zip(one, two)), (before, after)
    text = pictures.order(look, shots[:1], folder=folder)
    assert f"in {folder} under its name" in text and "reply with only" not in text and "reply with only" in asked[0]  # An agent that has the tool goes on afterwards.
    text = pictures.order(look, [shot for shot in shots if shot.name == "table"], mend=True)
    assert "An edit of frame-table.png" in text and "from 40% to 60% of the width" in text and "Repair the join" in text


def test_codex_takes_the_pictures_and_a_missing_one_is_told(tmp_path, monkeypatch):
    pictures, seen = FORGE.design_pictures, {}
    png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x06\x00\x00\x00\x04\x00"

    def execute(argv, workspace, *, prompt, timeout):
        seen.update(argv=argv, prompt=prompt, timeout=timeout)
        (workspace / "cup.png").write_bytes(png)
        return {"stdout": "cup.png 1536 x 1024; the other was refused", "stderr": "", "timed_out": False, "seconds": 1, "returncode": 0}

    look, shots = pictures.load(shoot_list(tmp_path, cup={"shows": "A white cup."}, plate={"shows": "A plate."}))
    monkeypatch.setattr(pictures.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(pictures.child_process, "execute", execute)
    done = pictures.make(None, tmp_path / "shots", look, shots, "a-model")
    assert done["missing"] == ["plate"] and "refused" in done["said"] and pictures.size(tmp_path / "shots/cup.png") == (1536, 1024)
    assert seen["argv"][0] == "/bin/codex" and seen["argv"][-3:] == ["--model", "a-model", "-"] and "workspace-write" in seen["argv"] and "cup.png" in seen["prompt"]
    done = pictures.make(None, tmp_path / "shots", look, shots[:1], None)
    assert done["missing"] == []
    monkeypatch.setattr(pictures.child_process, "execute", lambda *args, **more: {"stdout": "refused", "stderr": "", "timed_out": False, "seconds": 1, "returncode": 1})
    assert pictures.make(None, tmp_path / "shots", look, shots[:1], None)["missing"] == ["cup"]  # The old picture is still there, and is not the one asked for.
    monkeypatch.setattr(pictures.shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError, match="--print"):
        pictures.make(None, tmp_path / "shots", look, shots, None)


def painted(browser, body, size=(300, 200)):
    """A small picture of some markup."""
    page = browser.page()
    try:
        page.viewport(*size)
        page.evaluate("body => { document.body.style.margin = 0; document.body.innerHTML = body; }", body)
        page.frame()
        return page.capture()
    finally:
        page.close()


def dots(browser, picture, *places):
    """The colours of a picture at some places, by decoding it in the browser."""
    page = browser.page()
    try:
        return page.evaluate("""async (data, places) => { const image = await createImageBitmap(await (await fetch(`data:image;base64,${data}`)).blob()), c = new OffscreenCanvas(image.width, image.height).getContext("2d");
          c.drawImage(image, 0, 0); return places.map(([x, y]) => [...c.getImageData(x, y, 1, 1).data].slice(0, 3)); }""", base64.b64encode(picture).decode(), places)
    finally:
        page.close()


def test_a_picture_is_graded_scaled_and_set_on_the_page_s_own_colour(browser, tmp_path):
    source = tmp_path / "cup.png"
    source.write_bytes(painted(browser, '<div style="height:200px;background:linear-gradient(90deg,#d6dada,#dfe2e1)"><div style="position:absolute;left:100px;top:60px;width:100px;height:80px;background:#203038"></div></div>'))
    done = run_raw("design", "prepare", str(source), "--ground", "#E9ECEB", "--width", "150", "--kind", "png", "--out", str(tmp_path / "web"), timeout=60)
    row = json.loads(done.stdout)["pictures"][0]
    corner, side, thing = dots(browser, (tmp_path / "web/cup.png").read_bytes(), [0, 0], [149, 99], [75, 50])
    assert os.name == "nt" or (tmp_path / "web/cup.png").stat().st_mode & 0o044 == 0o044  # A web server may run as another user.
    assert (row["width"], row["height"]) == (150, 100) and set(row["edges"].values()) == {"#e9eceb"} and corner == side == [233, 236, 235] and max(thing) < 80
    # A sleeve reaches in from the side, and the light falls off towards the corners.
    source.write_bytes(painted(browser, '<div style="height:200px;background:radial-gradient(circle at 40% 45%,#dfe4e2,#cbd1cf)"><div style="position:absolute;left:190px;top:70px;width:110px;height:50px;background:#a03020"></div></div>'))
    done = run_raw("design", "prepare", str(source), "--ground", "#E9ECEB", "--kind", "png", "--out", str(tmp_path / "reach"), timeout=60)
    *corners, sleeve = dots(browser, (tmp_path / "reach/cup.png").read_bytes(), [1, 1], [298, 1], [1, 198], [298, 198], [40, 100], [270, 95])
    assert done.returncode == 0 and all(max(abs(a - b) for a, b in zip(corner, (233, 236, 235))) <= 3 for corner in corners) and sleeve[0] > 140 > 70 > sleeve[2], (corners, sleeve)
    source.write_bytes(painted(browser, '<div style="height:200px;background:linear-gradient(90deg,#000,#fff)"></div>'))
    for extra, says in ((("--ground", "#E9ECEB", "--out", "web"), "one plain backdrop"), (("--tone", "loud", "--out", "web"), "Not a CSS filter"), (("--kind", "png", "--out", "."), "written over")):
        done = run_raw("design", "prepare", str(source), *extra[:-1], str(tmp_path / extra[-1]), timeout=60)
        assert done.returncode == 2 and says in json.loads(done.stdout)["error"], done.stdout
    done = run_raw("design", "prepare", str(source), "--tone", "brightness(.5)", "--kind", "png", "--out", str(tmp_path / "dark"), timeout=60)
    assert abs(dots(browser, (tmp_path / "dark/cup.png").read_bytes(), [299, 9])[0][0] - 127) < 3


def test_a_cut_out_is_cleaned_trimmed_and_split_into_its_things(browser, tmp_path):
    page = browser.page()
    try:  # Two cards, one of them thin in the middle, a speck, and a haze over everything.
        drawn = page.evaluate("""() => { const c = Object.assign(document.createElement('canvas'), {width: 400, height: 200}), p = c.getContext('2d'); p.fillStyle = 'rgba(90,90,90,.05)'; p.fillRect(0, 0, 400, 200);
          p.clearRect(40, 50, 100, 60); p.fillStyle = 'rgba(200,30,20,.8)'; p.fillRect(40, 50, 100, 60); p.clearRect(250, 60, 80, 90); p.fillStyle = '#1428c8'; p.fillRect(250, 60, 80, 90); p.fillRect(200, 10, 4, 4); return c.toDataURL('image/png').split(',')[1]; }""")
    finally:
        page.close()
    (tmp_path / "cards.png").write_bytes(base64.b64decode(drawn))
    split = json.loads(run_raw("design", "prepare", str(tmp_path / "cards.png"), "--split", "--width", "90", "--kind", "png", "--out", str(tmp_path / "web"), timeout=60).stdout)["pictures"]
    assert [(Path(row["picture"]).name, row["width"] - row["width"] % 10, row["height"] - row["height"] % 10) for row in split] == [("cards-1.png", 90, 50), ("cards-2.png", 80, 90)], split  # The width is each thing's own, not the sheet's.
    seen = "async data => { const image = await createImageBitmap(await (await fetch(`data:image;base64,${data}`)).blob()), c = new OffscreenCanvas(image.width, image.height).getContext('2d'); c.drawImage(image, 0, 0); return [[50, 30], [0, 0]].map(([x, y]) => [...c.getImageData(x, y, 1, 1).data]); }"
    page = browser.page()
    try:
        middle, corner = page.evaluate(seen, base64.b64encode((tmp_path / "web/cards-1.png").read_bytes()).decode())
    finally:
        page.close()
    assert middle[3] == 255 and middle[0] > 180 and corner[3] == 0  # Solid through and through, and nothing around it.
    trimmed, = json.loads(run_raw("design", "prepare", str(tmp_path / "cards.png"), "--trim", "--out", str(tmp_path / "web"), timeout=60).stdout)["pictures"]
    assert Path(trimmed["picture"]).name == "cards.webp" and 288 <= trimmed["width"] <= 296 and 98 <= trimmed["height"] <= 106
    (tmp_path / "wall.png").write_bytes(painted(browser, '<div style="height:200px;background:#c02010"></div>'))
    for name, extra, says in (("wall", ("--trim",), "nothing to cut along"), ("cards", ("--trim", "--ground", "#ffffff"), "keeps its transparent ground"), ("cards", ("--split", "--kind", "jpg"), "keeps its transparent ground")):
        done = run_raw("design", "prepare", str(tmp_path / f"{name}.png"), *extra, "--out", str(tmp_path / "web"), timeout=60)
        assert done.returncode == 2 and says in json.loads(done.stdout)["error"], done.stdout


def test_the_kit_gathers_a_heap_into_a_word_and_onto_a_list(browser, tmp_path):
    for name in ("scene.js", "gather.js"):
        (tmp_path / name).write_bytes((ROOT / "skills/design/kit" / name).read_bytes())
    (tmp_path / "card.png").write_bytes(painted(browser, '<div style="height:50px;background:#c02010"></div>', (100, 50)))
    (tmp_path / "index.html").write_text("""<!doctype html><html lang=en><title>t</title><style>body{margin:0;background:#fff}#box{position:relative;width:900px;height:600px}#heap{position:absolute;left:300px;top:200px;width:300px;height:200px}#word{position:absolute;inset:50px 100px;font:700 90px Arial}
      #rows{position:absolute;left:20px;top:20px}#rows i{display:block;width:40px;height:20px;margin-bottom:9px}.gathers img{display:none}</style><div id=box><img src=card.png alt=""><div id=heap></div><div id=word></div><div id=rows><i></i><i></i><i></i></div></div>
      <script type=module>import { gather } from './gather.js'; const word = { word: 'L', in: '#word' };
      window.live = await gather(box, { things: ['card.png'], count: 40, path: [[0, { heap: '#heap' }], [.4, word], [.6, word], [1, { onto: '#rows i' }]], each: now => { window.led = now.places.length; } });
      window.none = await gather(box, { things: ['card.png'], path: [[0, { heap: '#nowhere' }]] }).catch(error => error.message); window.ready = 1;</script>""", encoding="utf-8")
    for calm in (False, True):
        page = browser.page()
        try:
            page.viewport(1000, 700)
            page.media(**({"prefers_reduced_motion": "reduce"} if calm else {}))
            with FORGE.design._site(tmp_path) as root:
                page.open(f"{root}/index.html")
                assert "nothing in the box matches #nowhere" in page.evaluate("async () => { for (let i = 0; i < 100 && !window.ready; i++) await new Promise(r => setTimeout(r, 50)); return none; }")

                def at(place):
                    page.evaluate("place => { live.at = place; }", place)
                    browser.listen(0.3)
                    return page.evaluate("() => live.places.map(({x, y, w}) => [x, y, w].map(v => Math.round(v * 100) / 100))")

                heap, word, rows = at(0), at(0.5), at(1)
                assert len(heap) == page.evaluate("() => led") == 40 and page.evaluate("() => [box.className, getComputedStyle(box.querySelector('img')).display]") == ["gathers", "none"]
                assert all(290 <= x <= 610 and 190 <= y <= 410 for x, y, _ in heap)
                left, foot = [one for one in word if one[1] < 440], [one for one in word if one[1] >= 440]  # An L: a stem on the left, and a foot that runs to the right.
                assert min(y for _, y, _ in word) < 110 and len(foot) > 5 and max(x for x, *_ in left) < min(x for x, *_ in word) + 140 and max(x for x, *_ in foot) > max(x for x, *_ in left) + 80, word
                assert [[round(value) for value in one] for one in rows[:3]] == [[40, 30, 40], [40, 59, 40], [40, 88, 40]] and all(w < 1 for _, _, w in rows[3:])
                red, white = dots(browser, page.capture(), [40, 30], [700, 400])
                assert red[0] > 150 > 60 > red[2] and min(white) > 250
                half = at(0.2)
                assert (half in (heap, word)) is calm and page.problems() == []  # Without motion they change places in one step.
                page.evaluate("() => { box.style.width = '600px'; word.style.inset = '50px'; }")
                browser.listen(0.4)
                assert max(x for x, *_ in at(0.5)) < 560 and page.evaluate("() => { live.stop(); return [box.querySelector('canvas'), box.className]; }") == [None, ""]
        finally:
            page.close()


def test_the_kit_plays_scenes_and_brings_photographs_to_life(browser, tmp_path):
    for name in ("scene.js", "still.js"):
        (tmp_path / name).write_bytes((ROOT / "skills/design/kit" / name).read_bytes())
    for name, colour in (("red", "#c02010"), ("blue", "#1020c0")):
        (tmp_path / f"{name}.png").write_bytes(painted(browser, f'<div style="height:200px;background:{colour}"></div>'))
    (tmp_path / "index.html").write_text("""<!doctype html><html lang=en><title>t</title><style>body{margin:0}.box{position:relative;height:300px}.box img{width:100%;height:100%;object-fit:cover}
      #tale{height:400vh}#tale div{position:sticky;top:0;height:100vh}</style><div class=box><img src=red.png alt=""></div><section id=tale><button>A</button><div></div></section><p id=words>One two three four<button>B</button></p><p id=late>Late</p>
      <div style="height:100vh"></div><p id=last style="margin:0">The last line</p><script type=module>import { scene, arrive, light, along, beat, steps } from './scene.js'; import { still } from './still.js';
      const tale = document.querySelector('#tale'); window.read = []; steps([tale, words], [0, .4, 1], .1); window.away = [tale, words].flatMap(step => [step.style.opacity, step.querySelector('button').inert, step.inert]); steps([tale, words], [0, .4, 1], .4 + .02); window.back = words.querySelector('button').inert; for (const step of [tale, words]) { step.style.opacity = step.style.pointerEvents = ''; step.querySelector('button').remove(); } scene(tale, p => { throw new Error('broken on purpose'); }); scene(tale, () => read.push(9))(); scene(tale, p => read.push(p)); arrive([document.querySelector('#last')]); arrive([document.querySelector('#late')]); light(document.querySelector('#words'));
      window.sums = [along(.5, [[0, 10], [.5, 20], [1, 0]]), along(.75, [[0, 10], [.5, 20], [1, 0]]), beat(.5, .2, .8), beat(.2, .2, .8), beat(0, 0, .3)];
      window.box = await still(document.querySelector('.box'), { pictures: ['red.png', 'blue.png'], grain: 0, moving: false }); window.ready = 1;</script>""", encoding="utf-8")
    page = browser.page()
    try:
        page.viewport(1000, 700)
        with FORGE.design._site(tmp_path) as address:
            page.open(f"{address}/index.html")
            assert page.evaluate("async () => { for (let i = 0; i < 100 && !window.ready; i++) await new Promise(r => setTimeout(r, 50)); return sums; }") == [20, 10, 1, 0, 1]
            # A step that is away keeps its words for screen readers; only its button is out of reach.
            assert page.evaluate("() => [...away, back]") == ["1", False, False, "0", True, False, False]
            shown = [dots(browser, page.capture(), [500, 150])[0]]
            if page.evaluate("() => { if (box) box.at = 1; return !!box; }"):  # Without WebGL 2 the photograph itself stays.
                browser.listen(0.4)
                shown.append(dots(browser, page.capture(), [500, 150])[0])
                assert shown[1][2] > 150 > 60 > shown[1][0], shown
            assert shown[0][0] > 150 > 60 > shown[0][2], shown
            page.evaluate("() => scrollTo(0, 300 + 1.5 * innerHeight)")
            browser.listen(1)
            half = page.evaluate("() => [read[0], read.at(-1), late.className, words.querySelectorAll('.on').length]")
            page.evaluate("() => scrollTo(0, 99999)")
            browser.listen(1.2)
            assert half[0] == 0 and abs(half[1] - 0.5) < 0.01 and half[2:] == ["", 0], half
            assert page.evaluate("() => [read.at(-1), late.className, last.className, words.querySelectorAll('.on').length]") == [1, "in", "in", 4]
            assert ["broken on purpose" in text for text in page.problems()] == [True]
            assert page.evaluate("async () => { box?.stop(); await new Promise(r => setTimeout(r, 100)); return document.querySelector('.box canvas'); }") is None
    finally:
        page.close()


def test_a_hidden_step_keeps_its_words_and_gives_up_the_keyboard(browser, tmp_path):
    (tmp_path / "scene.js").write_bytes((ROOT / "skills/design/kit/scene.js").read_bytes())
    held = """<a id=a{0} href=#x>A</a><button id=b{0}>B</button><select id=c{0}><option>C</select><textarea id=d{0}></textarea><details><summary id=e{0}>E</summary>More</details><div id=f{0} tabindex=0>A table to scroll</div>
      <div id=g{0} tabindex=-1>G</div><p id=h{0} contenteditable>H</p><video id=i{0} controls></video>"""
    (tmp_path / "index.html").write_text(f"""<!doctype html><html lang=en><title>t</title><section id=one tabindex=0>{held.format(1)}</section><section id=two>{held.format(2)}</section><script type=module>
      import {{ steps }} from './scene.js'; window.at = p => steps([one, two], [0, .5, 1], p, .1); window.ready = 1;</script>""", encoding="utf-8")
    page = browser.page()
    # Everything the keyboard reaches, once around the page.
    walk = "() => { const all = [...document.querySelectorAll('*')].filter(el => (el.tabIndex >= 0 || el.isContentEditable && !el.hasAttribute('tabindex')) && !el.closest('[inert]') && el.id); return all.map(el => el.id); }"
    try:
        with FORGE.design._site(tmp_path) as address:
            page.open(f"{address}/index.html")
            before = page.evaluate("async () => { for (let i = 0; i < 100 && !window.ready; i++) await new Promise(r => setTimeout(r, 50)); window.markup = document.body.innerHTML; return 0; }")
            first, second = (["one", *(f"{name}1" for name in "abcdefhi")], [f"{name}2" for name in "abcdefhi"])
            assert before == 0 and page.evaluate(walk) == first + second
            for place, reached in ((0.1, first), (0.9, second), (0.1, first)):
                page.evaluate("p => at(p)", place)
                assert page.evaluate(walk) == reached
            page.evaluate("() => document.activeElement.blur()")
            for _ in range(14):
                page.press("Tab", 9)
                assert not page.evaluate("() => document.activeElement.closest('#two')")
            # Its words are still there for a screen reader: only controls are inert.
            assert page.evaluate("() => ['e2', 'f2', 'g2', 'h2', 'two'].some(id => document.getElementById(id).closest('[inert]'))") is False
            page.evaluate("() => { for (const step of [one, two]) { at(step === one ? .1 : .9); step.removeAttribute('style'); } at(.1); at(.9); }")
            assert page.evaluate("() => [f1.getAttribute('tabindex'), g1.getAttribute('tabindex'), e1.getAttribute('tabindex'), f2.getAttribute('tabindex'), g2.getAttribute('tabindex'), e2.getAttribute('tabindex'), h2.getAttribute('tabindex')]") == ["-1", "-1", "-1", "0", "-1", None, None]
    finally:
        page.close()


def test_the_kit_flies_a_camera_through_pictures_inside_each_other(browser, tmp_path):
    (tmp_path / "take.js").write_bytes((ROOT / "skills/design/kit/take.js").read_bytes())
    for name, colour in (("red", "#c02010"), ("blue", "#1020c0"), ("green", "#10a030"), ("far", "#1020c0")):
        (tmp_path / f"{name}.png").write_bytes(painted(browser, f'<div style="height:200px;background:{colour}"></div>'))
    (tmp_path / "index.html").write_text("""<!doctype html><html lang=en><title>t</title><style>body{margin:0}#box{position:relative;width:600px;height:400px}#tag{position:absolute;width:100px}</style>
      <div id=box><img src=red.png alt="" width=600 height=400></div><b id=tag>x</b><div id=gone style="width:90px;height:60px"></div><div id=aside style="position:absolute;left:0;top:420px;width:150px;height:100px"></div><script type=module>import { take, flight } from './take.js';
      if (location.hash === '#flat') { const real = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (kind, ...more) { return kind === 'webgl2' ? null : real.call(this, kind, ...more); }; }
      const pictures = { red: { src: 'red.png', in: 'blue', spot: [.4, .4, .2], metres: 2, cut: [0, 0, 1, .75] }, blue: { src: 'blue.png', in: 'far', spot: [.4, .4, .2] }, far: { src: 'far.png' }, green: { src: 'green.png', over: 'red', grows: [0, .5] } }, path = () => [[0, { in: 'red' }], [1, { in: 'blue' }]];
      window.way = [0, .5, 1].map(flight([.2, .5, .01], [.8, .5, .02])); window.live = await take(box, { pictures, path, grain: 0, sway: 0, each: now => { now.show.red = window.first ? now.show.red : 0; now.pin(tag, 'red', [0, 0], [.5, 0]); } });
      const shot = box.querySelector('canvas'), pen = document.createElement('canvas').getContext('2d'); if (shot) pen.drawImage(shot, 300, 200, 1, 1, 0, 0, 1, 1); window.first = [...pen.getImageData(0, 0, 1, 1).data]; live.show.red = 1;
      window.row = await take(aside, { pictures: { a: { src: 'red.png' }, b: { src: 'blue.png', beside: 'a' }, c: { src: 'green.png', beside: 'b' } }, path: () => [[0, { in: 'a', at: [0, .5], width: 1 }], [1, { in: 'c', at: [1, .5], width: 1 }]], grain: 0, sway: 0 });
      window.none = await take(gone, { pictures: { a: { src: 'missing.png' } }, path: () => [[0, { in: 'a' }], [1, { in: 'a' }]] }); window.ready = 1;</script>""", encoding="utf-8")

    def at(page, place, show=0):
        page.evaluate("(at, show) => { live.at = at; live.show.green = show; }", place, show)
        browser.listen(0.7)
        return page.evaluate("""() => { const spot = tag.getBoundingClientRect(); return [live.metres(), live.width('red'), spot.left, spot.width].map(v => Math.round(v * 10) / 10); }"""), dots(browser, page.capture(), [40, 200], [300, 200], [560, 200])

    red, blue, green = (lambda dot: dot[0] > 120 > 60 > dot[2]), (lambda dot: dot[2] > 120 > 60 > dot[0]), (lambda dot: dot[1] > 120 > 60 > dot[0])
    for address in ("index.html", "index.html#flat"):
        page = browser.page()
        try:
            page.viewport(800, 600)
            with FORGE.design._site(tmp_path) as root:
                page.open(f"{root}/{address}")
                way, none = page.evaluate("async () => { for (let i = 0; i < 100 && !window.ready; i++) await new Promise(r => setTimeout(r, 50)); return [way, window.none]; }")
                assert way[0] == pytest.approx([0.2, 0.5, 0.01]) and way[2] == pytest.approx([0.8, 0.5, 0.02]) and 0.2 < way[1][0] < 0.8 and way[1][2] > 0.1  # It rises to cross.
                drawn = page.evaluate("() => !!box.querySelector('canvas')")
                assert none is None or not drawn  # Without its first picture there is nothing to draw.
                assert not drawn or blue(page.evaluate("() => window.first"))  # What `each` hides is hidden from the very first frame.
                asked = "() => performance.getEntriesByType('resource').some(one => one.name.endsWith('far.png'))"
                close, early, far = at(page, 0), page.evaluate(asked), at(page, 1)
                assert not early and page.evaluate(asked) is drawn  # What lies further along the way waits for the first step.
                assert close[0] == [2, 600, 0, 300] and all(red(dot) for dot in close[1]), close
                assert far[0] == [10, 120, 240, 60] and blue(far[1][0]) and blue(far[1][2]) and red(far[1][1]) is drawn, far
                if drawn:  # The lowest quarter was cut away, and a picture that does not show leaves the wider one.
                    assert blue(dots(browser, page.capture(), [300, 235])[0])
                    page.evaluate("() => { live.show.red = 0; }")
                    assert blue(at(page, 1)[1][1])
                    page.evaluate("() => { live.show.red = 1; }")
                    at(page, 1, 1)
                    assert all(dot[0] < 60 for dot in dots(browser, page.capture(), [242, 190], [244, 190], [246, 190]))  # Nothing of the red shines through the green's soft edge.
                at(page, 1)
                gone = page.evaluate("async () => { live.go({ in: 'red' }); const started = live.moving(); await new Promise(r => setTimeout(r, 1300)); return [started, live.moving(), Math.round(live.width('red'))]; }")
                assert gone == [True, False, 600] and at(page, 1)[0][1] == 600  # It stays where a click took it, until the path moves on.
                assert at(page, 0.999)[0][1] == pytest.approx(120, abs=1)
                wide = page.evaluate("async () => { live.go({ in: 'far', width: 3 }); await new Promise(r => setTimeout(r, 2700)); return live.width('far'); }")
                assert 600 <= wide < 610  # Never past the edge of the widest picture.
                half, all_of_it = at(page, 0, 0.5)[1], at(page, 0, 1)[1]
                assert all(green(dot) for dot in all_of_it) and (not drawn or green(half[0]) and red(half[2])), half
                row = []
                for place in (0, 0.5, 1):  # Three pictures in a row, and never past their ends.
                    page.evaluate("place => { row.at = place; }", place)
                    browser.listen(0.6)
                    row.append(dots(browser, page.capture(), [3, 470], [146, 470]))
                assert all(red(dot) for dot in row[0]) and all((blue if drawn else green)(dot) for dot in row[1]) and all(green(dot) for dot in row[2]), row  # Plain pictures cut.
                # Stopped, it leaves the box as it was, also where plain pictures stood in for the canvas.
                assert page.evaluate("() => { row.stop(); live.stop(); return [box, aside].map(one => [...one.children].map(child => child.localName)); }") == [["img"], []]
        finally:
            page.close()


def test_the_kit_draws_solids_brings_them_in_and_lays_them_over_a_photograph(browser, tmp_path):
    (tmp_path / "draw.js").write_bytes((ROOT / "skills/design/kit/draw.js").read_bytes())
    (tmp_path / "index.html").write_text("""<!doctype html><html lang=en><title>t</title><style>body{margin:0;background:#fff}#box{position:relative;width:600px;height:400px}#box i{position:absolute;inset:0;background:#c02010}#box i+i{background:#1020c0}</style>
      <div id=box><i id=first></i><i id=second></i></div><div id=aside style="width:750px;height:300px"></div><script type=module>import { block, draw, joined, pipe, plate, rect, tube, turned, wire } from './draw.js';
      // Volume by its faces: right only when every face is there once and looks outward. Then how many of its lines have a face on one side alone.
      const measure = one => { let sum = 0; const p = one.points; for (let i = 0; i < p.length; i += 9) { const [a, b, c] = [0, 3, 6].map(k => p.slice(i + k, i + k + 3)); sum += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6; } return [sum, one.edges.length, one.edges.filter(e => e[12] === 2).length]; };
      window.solids = { block: block(2, 1, 3), wall: plate(rect(-2, 0, 4, 3), .5, [rect(-1.5, 0.5, 1, 1), rect(.5, .5, 1, 2)]), tube: tube(1, 2, 60), cone: turned([[1, 0], [0, 3]], 60), pipe: pipe([[0, 0, 0], [0, 2, 0], [3, 2, 0]], .1, 24), two: joined([[block(1, 1, 1)], [block(1, 1, 1), [3, 0, 0], [0, 45, 0]]]) };
      for (const name in solids) solids[name] = measure(solids[name]);
      try { plate(rect(0, 0, 2, 2), .1, [rect(1, 1, 2, .5)]); } catch (error) { window.wrong = error.message; }
      const parts = { wall: { shape: block(2, 2, .2), shadow: false }, lid: { shape: block(1, .2, 1), at: [0, 2, 0], comes: [.2, .6, [3, 2, 0], [0, 90, 0]] }, pane: { shape: block(.4, .4, .1), at: [0, 1, .2], comes: [.6, .8, [3, 1, 2], [0, 0, 0], [0, 0, 1]] }, rope: { shape: wire([[[0, 0, 0], [0, 1, 0]]]), show: 0 } };
      window.live = draw(box, { parts, photos: [first, second], path: () => [[0, { to: [0, 1, 0], turn: 0, tilt: 0, far: 10 }], [1, { to: [0, 1, 0], turn: 0, tilt: 0, far: 10 }]], lens: 30, tint: '#f5c32c', paper: '#eeeeee', drag: 40, says: 'A wall' });
      const near = { to: [0, 1, 0], turn: 0, tilt: 0, far: 10 }; window.wide = draw(aside, { parts: { wall: { shape: block(2, 2, .2) } }, photos: [first.cloneNode(), second.cloneNode()], path: () => [[0, near], [.5, { ...near, far: 20 }], [1, near]] });       window.hub = draw(document.body.appendChild(Object.assign(document.createElement('div'), { style: 'width:300px;height:200px' })), { parts: { axle: { shape: block(.2, .2, 2) }, cap: { shape: block(1, 1, .2), at: [0, 0, 1], apart: [0, 0, 2] }, nut: { shape: block(.3, .3, .2), at: [0, .5, 1], turn: [0, 90, 0], apart: [1, 0, 0] } }, path: () => [[0, { to: [0, 0, 0], turn: 90, tilt: 0, far: 12 }]] }); window.ready = 1;</script>""", encoding="utf-8")
    page = browser.page()
    try:
        page.viewport(800, 900)
        with FORGE.design._site(tmp_path) as root:
            page.open(f"{root}/index.html")
            solids, wrong = page.evaluate("async () => { for (let i = 0; i < 100 && !window.ready; i++) await new Promise(r => setTimeout(r, 50)); return [solids, window.wrong]; }")
            assert {name: [round(volume, 1), *lines] for name, (volume, *lines) in solids.items()} == {"block": [6, 12, 0], "wall": [4.5, 36, 0], "tube": [6.3, 180, 0], "cone": [3.1, 120, 0], "pipe": [0.2, solids["pipe"][1], 0], "two": [2, 24, 0]}, solids
            assert "crosses" in wrong
            if not page.evaluate("() => !!live"):
                pytest.skip("No WebGL 2 here")

            def at(ink, fill, place=0):
                page.evaluate("(ink, fill, at) => { Object.assign(live, { ink, fill, at }); }", ink, fill, place)
                browser.listen(0.3)
                return page.capture()

            wide = 400 / (2 * 10 * math.tan(math.radians(15)))  # Pixels for a metre at the distance the camera looks at.
            left, x = round(300 - wide * 10 / 9.9), page.evaluate("() => live.place([-1, 1, .1])[0]")
            assert x == pytest.approx(left, abs=1) and page.evaluate("() => ['role', 'aria-label'].map(name => live.canvas.getAttribute(name))") == ["img", "A wall"]
            # On a wider screen only the views of the photographs are cropped as these are; any other shows its whole height.
            metre = "at => new Promise(done => { wide.at = at; setTimeout(() => done(wide.place([1, 1, 0])[0] - wide.place([0, 1, 0])[0]), 100); })"
            assert [page.evaluate(metre, place) / (high / (2 * far * math.tan(math.radians(15)))) for place, high, far in ((0, 500, 10), (0.5, 300, 20), (1, 500, 10))] == pytest.approx([1, 1, 1], abs=0.01)
            red, blue, sheet, yellow = (lambda dot: dot[0] > 150 > 60 > dot[2]), (lambda dot: dot[2] > 150 > 60 > dot[0]), (lambda dot: min(dot) > 200), (lambda dot: dot[0] > 200 and dot[1] > 150 and dot[2] < 90)
            line = lambda picture: min(dots(browser, picture, *([left + off, 200] for off in (-1, 0, 1))), key=sum)
            photo, traced, half, paper, again, gone = at(0, 0), at(1, 0), at(1, .5), at(1, 1), at(1, 1.5), at(2, 2)
            assert red(dots(browser, photo, [300, 200])[0]) and red(dots(browser, photo, [left, 200])[0])
            assert red(dots(browser, traced, [300, 200])[0]) and any(yellow(dot) for dot in dots(browser, traced, *([left + off, 200] for off in (-1, 0, 1)))), left
            assert sheet(dots(browser, half, [260, 200])[0]) and red(dots(browser, half, [340, 200])[0]) and red(dots(browser, half, [590, 20])[0])
            assert sheet(dots(browser, paper, [300, 200])[0]) and max(line(paper)) < 90 and dots(browser, paper, [590, 20])[0] == [255, 255, 255]
            assert blue(dots(browser, again, [260, 200])[0]) and sheet(dots(browser, again, [340, 200])[0])
            assert blue(dots(browser, gone, [300, 200])[0]) and blue(dots(browser, gone, [left, 200])[0])
            # What comes in swings across, then down, and wears the tint until it has settled. A pane comes from the front.
            state = """at => new Promise(done => { live.at = at; requestAnimationFrame(() => requestAnimationFrame(() => done([live.held.join(), live.parts.lid.show, ...live.parts.lid.at, live.parts.lid.tint, live.parts.pane.at[2]].map(v => typeof v === 'number' ? Math.round(v * 100) / 100 : v)))); })"""
            assert page.evaluate(state, 0) == ["", 0, 3, 4, 0, 0, 2.2] and page.evaluate(state, 1) == ["", 1, 0, 2, 0, 0, 0.2]
            middle, late = page.evaluate(state, 0.4), page.evaluate(state, 0.55)
            assert middle[0] == "lid" and 0 < middle[2] < 1 and 3 < middle[3] < 4 and middle[5] == 1 and late[2] == 0 and 2 < late[3] < 2.3, (middle, late)
            near = page.evaluate(state, 0.75)
            assert near[0] == "pane" and 0.2 < near[6] < 0.6, near
            top = page.evaluate("() => live.top('lid').map(p => p.map(v => Math.round(v * 100) / 100))")
            assert top == [[-0.42, 2.2, -0.42], [0.42, 2.2, -0.42], [0.42, 2.2, 0.42], [-0.42, 2.2, 0.42]], top
            page.evaluate("async () => { const { block } = await import('./draw.js'); Object.assign(live, { ink: 1, fill: 1, at: 0 }); live.swap('wall', block(1, 2, .2)); live.parts.rope.home.show = 1; live.rope('rope', [[[1.5, 0, 0], [1.5, 2, 0]]]); }")
            browser.listen(0.3)
            other = page.capture()
            assert dots(browser, other, [left + 10, 200])[0] == [255, 255, 255] and max(min(dots(browser, other, *([round(300 + 1.5 * wide) + off, 200] for off in (-1, 0, 1))), key=sum)) < 120
            # An exploded view: each part slides out along its own axis, and a dashed line leads back.
            slid = page.evaluate("async () => { const shown = () => new Promise(done => setTimeout(() => done(['cap', 'nut'].map(name => hub.parts[name].at)), 100)); const shut = await shown(); hub.apart = 1; const wide = await shown(); hub.apart = .5; return [shut, wide, await shown(), hub.parts['axes of what comes apart'].show, 'axes of what comes apart' in live.parts]; }")
            assert slid == [[[0, 0, 1], [0, .5, 1]], [[0, 0, 3], [1, .5, 1]], [[0, 0, 2], [.5, .5, 1]], 1, False], slid
            # A part turns to glass from its left edge on, and its own outline stays.
            page.evaluate("async () => { const { block } = await import('./draw.js'); live.swap('wall', block(2, 2, 2)); live.swap('lid', block(1, 1, 1)); Object.assign(live.parts.lid.home, { at: [0, .5, 0] }); live.at = 1; live.parts.pane.home.show = 0; }")
            solid, half, glass = (at(1, 1, 1) for share in (0, .5, 1) if page.evaluate("share => { live.parts.wall.glass = share; return true; }", share))
            inner = [page.evaluate("x => live.place([x, 1, .5])[0]", x) for x in (-.5, .5)]
            dark = [[max(min(dots(browser, picture, *([round(x) + off, 200] for off in (-1, 0, 1))), key=sum)) < 150 for x in inner] for picture in (solid, half, glass)]
            assert dark == [[False, False], [True, False], [True, True]] and min(dots(browser, glass, [round(page.evaluate("() => live.place([-1, 1, 1])[0]")), 200])[0]) < 200, dark
            page.evaluate("() => { live.at = live.parts.wall.glass = 0; }")
            # Without anything to do it draws nothing, and a hand turns it until the page is read on.
            page.drag({"x": 300, "y": 200}, {"x": 200, "y": 200})
            browser.listen(0.2)
            turned = page.evaluate("() => live.view.turn")
            page.evaluate("() => { let n = 0; const go = () => { live.at = ++n / 1000; if (n < 90) requestAnimationFrame(go); }; go(); }")
            browser.listen(2)
            assert turned == pytest.approx(25, abs=1) and abs(page.evaluate("() => live.view.turn")) < 0.1 and page.problems() == []
            page.evaluate("async () => { const lose = live.canvas.getContext('webgl2').getExtension('WEBGL_lose_context'); lose.loseContext(); await new Promise(r => setTimeout(r, 200)); lose.restoreContext(); await new Promise(r => setTimeout(r, 400)); }")
            assert sheet(dots(browser, page.capture(), [300, 200])[0])  # It comes back after the browser has taken the graphics memory away.
            assert page.evaluate("() => { live.stop(); return [box.querySelector('canvas'), ...[first, second].flatMap(photo => [photo.style.visibility, photo.style.maskImage])]; }") == [None, "", "", "", ""]
    finally:
        page.close()


def test_a_place_in_a_picture_lives_and_the_rest_of_it_does_not(browser, tmp_path):
    (tmp_path / "take.js").write_bytes((ROOT / "skills/design/kit/take.js").read_bytes())
    stripes = "repeating-linear-gradient(90deg,#c02010 0 6px,#f0c0a0 6px 12px)"
    (tmp_path / "room.png").write_bytes(painted(browser, f'<div style="height:400px;background:{stripes}"></div>', (600, 400)))
    (tmp_path / "index.html").write_text("""<!doctype html><html lang=en><title>t</title><style>body{margin:0}#box{position:relative;width:600px;height:400px}</style><div id=box></div><script type=module>import { take } from './take.js';
      const life = { curtain: { kind: 'leaves', in: 'room', at: [.25, .5], size: [.4, .8] }, tap: { kind: 'stream', in: 'room', at: [.78, .5], size: [.3, .6], way: [.4, 0], only: [0, 0, 1] } }, options = { pictures: { room: { src: 'room.png' } }, path: () => [[0, { in: 'room' }], [1, { in: 'room' }]], grain: 0, sway: 0 };
      window.wrong = await take(box, { ...options, life: { sea: { kind: 'waves', in: 'room', at: [0, 0], size: [1, 1] } } }).catch(error => error.message);
      window.live = await take(box, { ...options, life, calm: location.hash === '#calm' }); window.ready = 1;</script>""", encoding="utf-8")
    look = "async (...pngs) => { const [a, b] = await Promise.all(pngs.map(async png => { const image = await createImageBitmap(await (await fetch(`data:image;base64,${png}`)).blob()), pen = new OffscreenCanvas(600, 400).getContext('2d'); pen.drawImage(image, 0, 0); return pen; })); return [[60, 100, 180, 200], [380, 100, 180, 200], [300, 10, 60, 380]].map(box => { const x = a.getImageData(...box).data, y = b.getImageData(...box).data; let n = 0; for (let i = 0; i < x.length; i += 4) n += Math.abs(x[i + 1] - y[i + 1]) > 20; return n / (x.length / 4); }); }"
    for address, moves in (("index.html", True), ("index.html#calm", False)):
        page = browser.page()
        try:
            page.viewport(600, 400)
            with FORGE.design._site(tmp_path) as root:
                page.open(f"{root}/{address}")
                assert "life is one of fire, lamp" in page.evaluate("async () => { for (let i = 0; i < 100 && !window.ready; i++) await new Promise(r => setTimeout(r, 50)); return wrong; }")
                if not page.evaluate("() => !!box.querySelector('canvas')"):
                    pytest.skip("this browser draws no WebGL 2")
                browser.listen(0.6)
                shots = []
                for _ in range(2):
                    shots.append(base64.b64encode(page.capture()).decode())
                    browser.listen(0.9)
                curtain, tap, wall = page.evaluate(look, *shots)
                assert (curtain > 0.05) is moves and tap < 0.01 and wall < 0.01, (curtain, tap, wall)  # The tap keeps to blue, and nothing there is blue.
                assert page.evaluate("() => { live.life.curtain = 0; return box.querySelector('canvas').rests().map(one => Math.round(one.blown * 10) / 10); }") == [2]  # 600 px of picture on 1,200.
                found = page.evaluate(FORGE.design_check.probe(), "rests")
                assert found["any"] and "50% of the way in, one pixel of the picture fills up to 2.0" in found["findings"][0]["note"]
        finally:
            page.close()


def test_a_picture_that_arrives_late_shows_without_motion_too(browser, tmp_path):
    (tmp_path / "take.js").write_bytes((ROOT / "skills/design/kit/take.js").read_bytes())
    for name, colour in (("red", "#c02010"), ("blue", "#1020c0")):
        (tmp_path / f"{name}.png").write_bytes(painted(browser, f'<div style="height:200px;background:{colour}"></div>'))
    (tmp_path / "index.html").write_text("""<!doctype html><html lang=en><title>t</title><style>body{margin:0}#box{position:relative;width:600px;height:400px}</style><div id=box></div><script type=module>import { take } from './take.js';
      window.live = await take(box, { pictures: { red: { src: 'red.png' }, blue: { src: 'blue.png', over: 'red' } }, path: () => [[0, { in: 'red' }], [1, { in: 'red' }]], grain: 0, calm: true }); live.show.blue = 1;</script>""", encoding="utf-8")
    page = browser.page()
    try:
        page.viewport(800, 600)
        with FORGE.design._site(tmp_path) as root:
            page.open(f"{root}/index.html")
            browser.listen(1.5)
            assert dots(browser, page.capture(), [300, 200])[0][2] > 120
    finally:
        page.close()


def test_a_sharp_laptop_gets_the_large_picture_once_the_camera_is_close(browser, tmp_path):
    (tmp_path / "take.js").write_bytes((ROOT / "skills/design/kit/take.js").read_bytes())
    for name, colour in (("town", "#808080"), ("room", "#c02010"), ("room-2x", "#10a040")):
        (tmp_path / f"{name}.png").write_bytes(painted(browser, f'<div style="height:200px;background:{colour}"></div>'))
    (tmp_path / "index.html").write_text("""<!doctype html><html lang=en><title>t</title><style>body{margin:0}#box{position:relative;height:100vh}</style><div id=box></div><script type=module>import { take } from './take.js';
      window.live = await take(box, { pictures: { town: { src: 'town.png' }, room: { src: 'room.png', large: 'room-2x.png', in: 'town', spot: [.35, .35, .3] } }, path: () => [[0, { in: 'town' }], [.5, { in: 'room', width: .6 }], [1, { in: 'room', width: .6 }]], grain: 0, sway: 0 });</script>""", encoding="utf-8")
    asked = "() => performance.getEntriesByType('resource').map(one => one.name.split('/').at(-1)).filter(name => name.endsWith('.png'))"
    page = browser.page()
    try:
        with FORGE.design._site(tmp_path) as root:
            for width, height, scale, wants in ((390, 844, 3, ["town.png", "room.png"]), (1440, 900, 2, ["town.png", "room.png", "room-2x.png"])):
                page.viewport(width, height, scale=scale)
                page.open(f"{root}/index.html")
                browser.listen(1)
                page.evaluate("() => { live.at = 1; }")
                browser.listen(1.5)
                assert page.evaluate(asked) == wants
            assert dots(browser, page.capture(), [720, 450])[0][1] > 120  # The green one has taken the red one's place.
            assert page.evaluate("() => document.querySelector('canvas').rests()")[0]["blown"] < 1.8  # `design check` counts the large one.
    finally:
        page.close()


def test_the_headline_is_cast_in_the_faces_asked_for():
    chosen = FORGE.design_type.chosen
    assert chosen([], [])[0] == "Geist" and chosen([], ["Nunito"]) == ["Nunito"] and chosen(["mono"], ["Geist Mono"]).count("Geist Mono") == 1
    assert FORGE.design_type.link("Source Serif 4").startswith("https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@400")
    assert "family=Archivo:ital,wdth,wght@1,88,400&" in FORGE.design_type.link("Archivo:ital,wdth,wght@1,88,400")
    assert FORGE.design_type.styled("Archivo:ital,wdth,wght@1,88,400") == ("Archivo", "font-family:'Archivo';font-style:italic;font-stretch:88%;--weight:400")
    assert FORGE.design_type.styled("Fraunces:opsz,wght@9,500")[1].endswith("--weight:500;font-variation-settings:'opsz' 9") and FORGE.design_type.styled("Geist")[1] == "font-family:'Geist'"
    with pytest.raises(ValueError, match="as Google Fonts writes them"):
        FORGE.design_type.styled("Archivo:ital@1,88")


def test_a_sandbox_that_allows_no_browser_is_named(tmp_path, monkeypatch, capsys):
    page = tmp_path / "page.html"
    page.write_text(SOUND, encoding="utf-8")

    def refuse(*_, **__):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(FORGE.browser.socket, "socket", refuse)
    for call in (lambda: FORGE.browser.Browser().__enter__(), lambda: FORGE.design._site(tmp_path).__enter__()):
        with pytest.raises(FORGE.browser.BrowserError, match="outside it: in Codex, ask for escalated permissions"):
            call()


def test_a_browser_that_is_missing_is_no_verdict_on_the_page(tmp_path):
    page = tmp_path / "page.html"
    page.write_text(SOUND, encoding="utf-8")
    done = run_raw("design", "check", str(page), "--browser", str(tmp_path / "none"))
    assert done.returncode == 126 and json.loads(done.stdout)["error_code"] == "browser-unavailable"
