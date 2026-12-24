"""A page that `design compare` holds still is the same on every visit, whatever moves on it and however slow the computer is."""
import threading
import time

import pytest

from design_support import FORGE, LAPTOP, held, server  # noqa: F401

START = 1_800_000_000_000  # What the clock of the pages says as they open.
# Two frames, red and blue, for ever.
BLINK = bytes.fromhex("474946383961 0100 0100 80 00 00 ff0000 0000ff 21ff0b 4e45545343415045322e30 03 01 0000 00"
                      "21f904 00 0500 00 00 2c 0000 0000 0100 0100 00 02 02 4401 00 21f904 00 0500 00 00 2c 0000 0000 0100 0100 00 02 02 4c01 00 3b".replace(" ", ""))
RESTLESS = """<!doctype html><html lang=en><meta charset=utf-8><title>Restless</title><style>body{margin:20px;font:16px/24px sans-serif;scroll-behavior:smooth}section{min-height:700px}
.shimmer{width:220px;height:40px;background:linear-gradient(90deg,#eee,#aaa,#eee) 0 0/200% 100%;animation:shine 1.3s linear infinite}@keyframes shine{to{background-position:-200% 0}}
.dot{width:12px;height:12px;background:#06c;animation:up .8s ease-in-out -.3s infinite alternate}@keyframes up{to{transform:translateY(-20px);opacity:.3}}
.enter{animation:enter 1.2s .4s both}@keyframes enter{from{opacity:0;transform:scale(.4)}}.box{width:60px;height:60px;background:#c30;transition:transform .5s}.b{transform:translateX(120px)}.c{transform:translateX(120px) rotate(45deg)}
.up{opacity:0;translate:0 60px;transition:.9s}.on{opacity:1;translate:0}</style>
<section><img src=blink.gif width=80 height=80 alt=""><svg width=120 height=40><circle r=20 cy=20 fill=#609><animate attributeName=cx from=20 to=100 dur=1s repeatCount=indefinite /></circle></svg>
<div class=shimmer></div><div class=dot></div><div class=enter>Entered</div><div class=box id=box></div><progress></progress><textarea autofocus>words</textarea>
<p id=typed></p><p id=count></p><p id=clock></p><p id=worker></p><canvas id=stars width=300 height=100></canvas><iframe src=frame.html width=260 height=60></iframe><div id=spun style="width:50px;height:50px;background:#fa0"></div></section>
<section><img loading=lazy src=blink.gif?late width=40 height=40 alt=""><p class=up>First</p><p class=up>Second</p></section><section><p class=up>Third</p><ul id=rows></ul></section>
<script type=module>
const words = "Typed letter by letter, for ever."; let n = 0; setInterval(() => typed.textContent = words.slice(0, n++ % (words.length + 1)), 40);
let from; requestAnimationFrame(function up(t) { from ??= t; count.textContent = Math.round(Math.min(1, (t - from) / 1500) * 12345); if (t - from < 1500) requestAnimationFrame(up); });
setInterval(() => clock.textContent = new Date().toISOString(), 100);
new Worker("worker.js").onmessage = event => worker.textContent = `worker ${event.data > 5 ? "many" : "few"}`;
const pen = stars.getContext("2d"), all = Array.from({length: 80}, () => ({x: Math.random() * 300, y: Math.random() * 100, v: Math.random()}));
(function sky() { pen.clearRect(0, 0, 300, 100); for (const one of all) { one.x = (one.x + one.v) % 300; pen.fillRect(one.x, one.y, 2, 2); } requestAnimationFrame(sky); })();
box.addEventListener("transitionend", () => box.classList.add("c"), {once: true}); setTimeout(() => box.classList.add("b"), 200);
spun.animate([{transform: "none"}, {transform: "translateX(100px) rotate(1turn)"}], {duration: 700, iterations: Infinity, direction: "alternate"});
const watch = new IntersectionObserver(seen => { for (const one of seen) if (one.isIntersecting) setTimeout(() => one.target.classList.add("on"), 120); }, {threshold: .4}); document.querySelectorAll(".up").forEach(one => watch.observe(one));
for (const row of await (await fetch("rows.json")).json()) { await new Promise(done => setTimeout(done, 90)); rows.append(Object.assign(document.createElement("li"), {textContent: `${row} ${crypto.randomUUID()}`})); }
</script></html>"""
FRAME = "<!doctype html><style>b{display:inline-block;animation:a 1s linear infinite}@keyframes a{to{transform:translateX(200px)}}</style><b>framed</b><p id=t></p><script>setInterval(() => t.textContent = performance.now() | 0, 30)</script>"


def visit(browser, address, **more):
    return FORGE.compare_visit.visit(browser, address, LAPTOP, {}, START, **more)


def words(seen):
    return {seen.kin[at].id: row.words for at, row in seen.at(0).items() if seen.kin[at].id}


def test_a_page_where_everything_moves_is_the_same_on_a_computer_six_times_slower(held, tmp_path, monkeypatch):
    for name, body in (("index.html", RESTLESS), ("frame.html", FRAME), ("worker.js", "let n = 0; setInterval(() => postMessage(++n), 20);"), ("rows.json", '["Ada", "Ben", "Cleo"]')):
        (tmp_path / name).write_text(body, encoding="utf-8")
    (tmp_path / "blink.gif").write_bytes(BLINK)

    class Slow(FORGE.held_page.HeldPage):
        def __init__(self, *args):
            super().__init__(*args)
            self.call("Emulation.setCPUThrottlingRate", {"rate": 6})

    with FORGE.design._site(tmp_path) as home:
        first = visit(held, f"{home}/index.html")
        monkeypatch.setattr(FORGE.compare_visit, "HeldPage", Slow)
        slow = visit(held, f"{home}/index.html")
    assert (list(first.kin.values()), first.rows, first.problems) == (list(slow.kin.values()), slow.rows, [])
    assert [stop._replace(picture=b"") for stop in first.stops] == [stop._replace(picture=b"") for stop in slow.stops]
    assert [stop.picture == other.picture for stop, other in zip(first.stops, slow.stops)] == [True] * len(first.stops)
    # What comes to an end is shown at its end, and what a visitor scrolls to has come in.
    said = words(first)
    assert said["count"] == "12345" and said["worker"] == "worker many" and said["clock"].startswith("2027-01-15T08:00:")
    shown = {row.words.split()[0]: row for stop in range(len(first.stops)) for row in first.at(stop).values() if row.words}
    assert all(shown[name].see == 2 for name in ("Entered", "First", "Second", "Third", "Ada", "Ben", "Cleo"))


@pytest.fixture
def page(held):
    own = FORGE.held_page.HeldPage(held, START)
    own.viewport(800, 600)
    yield own
    own.close()


def said(page):
    return page.evaluate("() => document.querySelector('#out').textContent")


def test_time_passes_only_when_it_is_told_to(page):
    def answers(_):
        return """<p id=out></p><script>const say = one => out.textContent += one + " ", since = Date.now();
          setTimeout(() => say("late"), 300); setTimeout(() => { say(`soon at ${performance.now()}`); setTimeout(() => say("then"), 50); }, 100); clearTimeout(setTimeout(() => say("never"), 10));
          let turns = 0; const every = setInterval(() => { if (++turns === 3) { clearInterval(every); say(`thrice at ${Date.now() - since}`); } }, 40); say(new Date(since).getTime());</script>"""

    with server(answers) as address:
        page.open(address)
        assert said(page) == f"{START} "
        time.sleep(0.5)
        assert said(page) == f"{START} "
        page.advance(100)
        assert said(page) == f"{START} soon at 100 "
        page.advance(100)
        assert said(page) == f"{START} soon at 100 thrice at 120 then "
        page.advance(100)
        assert said(page).endswith("then late ")


def test_a_slow_server_changes_nothing_a_page_shows(page):
    def answers(path):
        time.sleep(0.6 if path != "/" else 0)
        return '"data"' if path != "/" else """<p id=out>loading</p><script>Promise.race([fetch("slow").then(got => got.json()), new Promise(done => setTimeout(done, 200, "too late"))]).then(got => out.textContent = got)</script>"""

    with server(answers) as address:
        page.open(address)
        page.advance(700)
        assert said(page) == "data"


def test_a_request_that_never_ends_is_waited_for_once(page, monkeypatch):
    monkeypatch.setattr(FORGE.held_page, "PATIENCE", 0.5)
    release = threading.Event()

    def answers(path):
        if path != "/":
            release.wait(120)
        return "<p id=out></p><script>fetch('forever'); setTimeout(() => out.textContent = 'went on', 50)</script>" if path == "/" else "{}"

    with server(answers) as address:
        try:
            page.open(address)
            page.advance(100)
            assert said(page) == "went on" and page._endless
            begun = time.monotonic()
            page.settle(100)
            assert time.monotonic() - begun < 50
        finally:
            release.set()


def test_a_page_that_sends_its_visitor_on_is_followed(held, tmp_path):
    (tmp_path / "index.html").write_text("<p>Wait</p><script>setTimeout(() => location.replace('home.html'), 300)</script>")
    (tmp_path / "home.html").write_text("<p id=out></p><script>setTimeout(() => out.textContent = 'Home', 200)</script>")
    with FORGE.design._site(tmp_path) as home:
        assert words(visit(held, f"{home}/index.html"))["out"] == "Home"
