"""A page on a clock that only we move, so that two visits to it see the same thing, however busy the computer is.

The page's scripts get their time, their frames and their dates from a clock that stands still until `advance` moves it on, which it does only while
nothing is being loaded. Random numbers come in the same order on each visit. What moves by itself is brought to its end, and what never ends to its start.
The browser itself keeps its own time and draws as ever: its built-in virtual clock makes some pages stop drawing for good.
"""
from __future__ import annotations

from collections.abc import Callable
import time
from typing import Any

from . import browser as _browser

SLICE, SLICES = 50, 20  # Milliseconds the page lives before the browser draws and we look whether it has asked for something, or more, so that a long wait takes this many.
PATIENCE = 8.0  # Seconds for a request or a picture that is on its way. One that takes longer never ends, and isn't waited for again.
TILE = 2048  # Pixels of the squares a page is drawn in. A curve on the border of two comes out a few shades off, so there should be few borders.
# Animated pictures show their first frame, scrolling jumps, and a frame is drawn as soon as one is asked for, with every picture in it. The processor paints:
# a graphics card sets the same letters a shade apart from one visit to the next.
FLAGS = ("--blink-settings=imageAnimationPolicy=2", "--disable-smooth-scrolling", "--disable-frame-rate-limit", "--disable-gpu-vsync",
         "--disable-checker-imaging", "--disable-gpu-rasterization", "--disable-partial-raster",
         *(f"--{side}={TILE}" for side in ("default-tile-width", "default-tile-height", "max-untiled-layer-width", "max-untiled-layer-height")))
ENDINGS = 8  # What an animation starts when it ends may start another. A page that goes on for ever is left at the same place each time.
CLOCK = """start => {
  const key = Symbol.for("nicodeen.clock");
  if (globalThis[key]) return;
  const BEAT = 1000 / 60, MOST = 20000, draw = requestAnimationFrame.bind(globalThis), wait = setTimeout.bind(globalThis), complain = reportError.bind(globalThis);
  const {port1, port2} = new MessageChannel(), timers = new Map(), told = new WeakMap(), still = new CSSStyleSheet();
  still.replaceSync("*{scroll-behavior:auto!important;caret-color:transparent!important}progress:indeterminate{appearance:none!important}");
  let now = 0, count = 0, level = 0, busy = 0, seed = 1, frames = new Map(), drawn, heard;
  // Whatever waits in the browser's queue goes first.
  port1.onmessage = () => heard();
  const turn = () => new Promise(done => { heard = done; port2.postMessage(0); });
  const run = (work, given) => { try { typeof work === "function" ? work.apply(globalThis, given) : (0, eval)(String(work)); } catch (error) { complain(error); } };
  const put = (work, ms, again, given) => { const id = ++count, late = Math.max(Number(ms) || 0, again || level > 4 ? 4 : 0); timers.set(id, {id, at: now + late, every: again && late, level: level + 1, work, given}); return id; };
  const drop = id => { timers.delete(Number(id)); };
  const give = (home, name, value) => Object.defineProperty(home, name, {value, writable: true, configurable: true, enumerable: true});
  give(globalThis, "setTimeout", (work, ms, ...given) => put(work, ms, false, given)); give(globalThis, "setInterval", (work, ms, ...given) => put(work, ms, true, given));
  give(globalThis, "clearTimeout", drop); give(globalThis, "clearInterval", drop);
  give(globalThis, "requestAnimationFrame", work => { frames.set(++count, work); return count; }); give(globalThis, "cancelAnimationFrame", id => { frames.delete(id); drawn?.delete(id); });
  give(globalThis, "requestIdleCallback", work => put(() => work({didTimeout: false, timeRemaining: () => 50}), 1, false, [])); give(globalThis, "cancelIdleCallback", drop);
  give(Performance.prototype, "now", () => now); Object.defineProperty(Performance.prototype, "timeOrigin", {get: () => start, configurable: true});
  Object.defineProperty(Event.prototype, "timeStamp", {get() { if (!told.has(this)) told.set(this, now); return told.get(this); }, configurable: true});
  const Real = Date, date = () => Math.floor(start + now);
  globalThis.Date = new Proxy(Real, {construct: (_, given, made) => Reflect.construct(Real, given.length ? given : [date()], made), apply: () => new Real(date()).toString(), get: (_, name) => name === "now" ? date : Reflect.get(Real, name)});
  give(Real.prototype, "constructor", globalThis.Date);
  const next = () => seed = seed * 48271 % 2147483647;
  give(Math, "random", () => next() / 2147483647);
  give(Crypto.prototype, "getRandomValues", into => { const bytes = new Uint8Array(into.buffer, into.byteOffset, into.byteLength); for (let i = 0; i < bytes.length; i++) bytes[i] = next() >> 8; return into; });
  give(Crypto.prototype, "randomUUID", () => "10000000-1000-4000-8000-100000000000".replace(/[018]/g, one => (one ^ next() >> 8 & 15 >> one / 4).toString(16)));
  // What the browser does on the side, such as decoding a picture or asking a worker, takes as long as it takes: the clock waits for it.
  const until = done => { let open = true; const end = () => { if (open) busy--; open = false; }; busy++; done(end); };
  const heed = (home, names, how) => { for (const name of names) { const real = home?.[name]; if (typeof real === "function") give(home, name, function (...given) { const got = real.apply(this, given); until(end => how(got, end, this)); return got; }); } };
  const promised = (got, end) => { got?.then ? got.then(end, end) : end(); }, asked = (got, end) => { for (const name of ["success", "error", "blocked"]) got.addEventListener(name, end); };
  heed(HTMLImageElement.prototype, ["decode"], promised); heed(globalThis, ["createImageBitmap"], promised); heed(FontFaceSet.prototype, ["load"], promised); heed(FontFace.prototype, ["load"], promised);
  heed(Response.prototype, ["arrayBuffer", "blob", "formData", "json", "text"], promised); heed(Blob.prototype, ["arrayBuffer", "text"], promised);
  heed(WebAssembly, ["compile", "compileStreaming", "instantiate", "instantiateStreaming"], promised);
  heed(globalThis.SubtleCrypto?.prototype, ["decrypt", "deriveBits", "deriveKey", "digest", "encrypt", "importKey", "sign", "verify"], promised);
  heed(IDBFactory.prototype, ["open", "deleteDatabase"], asked); for (const kind of [IDBObjectStore, IDBIndex]) heed(kind.prototype, ["add", "clear", "count", "delete", "get", "getAll", "getAllKeys", "getKey", "openCursor", "put"], asked);
  heed(Worker.prototype, ["postMessage"], (_, end, worker) => { worker.addEventListener("message", end, {once: true}); wait(end, 1000); });  // One that never answers is not waited for.
  const step = async ms => {
    const end = now + ms;
    await turn(); await turn();
    for (let left = MOST; left; left--) {
      let first; for (const one of timers.values()) if (!first || one.at < first.at) first = one;
      const beat = frames.size ? (Math.floor(now / BEAT + 1e-6) + 1) * BEAT : Infinity, at = Math.min(beat, first?.at ?? Infinity);
      if (at > end) break;
      now = Math.max(now, at);
      if (beat === at) { [drawn, frames] = [frames, new Map()]; for (const work of drawn.values()) { run(work, [now]); await null; } drawn = undefined; }
      else { if (first.every) first.at = now + first.every; else timers.delete(first.id); level = first.level; run(first.work, first.given); }
      await turn(); level = 0;
    }
    now = end;
    for (let i = 0; i < globalThis.length; i++) try { await globalThis[i][key]?.step(ms); } catch { /* A frame of another site. */ }
  };
  const shown = () => Promise.race([new Promise(done => draw(() => turn().then(turn).then(done))), new Promise(done => wait(done, 2000))]);
  const rest = () => {
    let ended = 0;
    if (!document.adoptedStyleSheets.includes(still)) document.adoptedStyleSheets = [...document.adoptedStyleSheets, still];
    for (const one of document.getAnimations()) { if (one.playState !== "running" || one.timeline !== document.timeline) continue;
      try { if (one.effect.getComputedTiming().endTime === Infinity) { one.pause(); one.currentTime = 0; } else { one.finish(); ended++; } } catch { /* One that runs backwards for ever. */ } }
    for (const drawing of document.querySelectorAll("svg")) if (!drawing.ownerSVGElement && !drawing.animationsPaused()) { drawing.pauseAnimations(); drawing.setCurrentTime(3); }
    for (const film of document.querySelectorAll("video")) if (!film.paused || film.currentTime) { film.pause(); film.currentTime = 0; }
    for (let i = 0; i < globalThis.length; i++) try { ended += globalThis[i][key]?.rest() ?? 0; } catch { /* A frame of another site. */ }
    return ended;
  };
  // Whether nothing of the page's own is due for so long.
  const idle = ms => { if (frames.size) return false; for (const one of timers.values()) if (one.at <= now + ms) return false;
    for (let i = 0; i < globalThis.length; i++) try { if (globalThis[i][key]?.idle(ms) === false) return false; } catch { /* A frame of another site. */ } return true; };
  globalThis[key] = {step, rest, idle, busy: () => busy + [...document.querySelectorAll("video")].filter(film => film.seeking).length,
    advance: async (ms, left) => { await step(ms); await shown(); return [rest(), idle(left)]; }};
}"""
GONE = ("Cannot find context", "context was destroyed", "navigated or closed", "Promise was collected")  # The page has gone to another address.
# Every picture in sight, ready to be drawn. Lazy ones are asked for when they come near, and decoded when they are drawn.
READY = """() => Promise.all([...document.images].filter(one => { const box = one.getBoundingClientRect(); return one.complete && one.naturalWidth && box.bottom > 0 && box.top < innerHeight; })
  .map(one => one.decode().catch(() => {}))).then(() => 0)"""


class HeldPage(_browser.Page):
    """A page that lives only while `advance` lets it. What we ask it runs beside its scripts, where timers and frames are the browser's own."""

    def __init__(self, browser: _browser.Browser, start: float):
        super().__init__(browser)
        self._beside: int | None = None  # The world our own functions run in.
        self._endless: set[str] = set()
        self.before(CLOCK, start)

    def open(self, url: str, seconds: float = 30) -> None:
        self._endless.clear()
        super().open(url, seconds)

    def evaluate(self, function: str, *args: Any, seconds: float = _browser.CALL_SECONDS, tools: bool = False) -> Any:
        def ask() -> Any:
            if self._beside is None:
                self._beside = self.call("Page.createIsolatedWorld", {"frameId": self.target, "worldName": "nicodeen"})["executionContextId"]
            return self._evaluate(function, args, seconds, contextId=self._beside, includeCommandLineAPI=tools)

        return self._again(ask)

    def _clock(self, name: str, *args: Any) -> Any:
        return self._again(lambda: self._evaluate(f"(...given) => globalThis[Symbol.for('nicodeen.clock')].{name}(...given)", args))

    def _again(self, ask: Callable[[], Any]) -> Any:
        """Ask once more when the page went to another address in the meantime."""
        for left in (2, 1, 0):
            try:
                return ask()
            except _browser.BrowserError as exc:
                self._beside = None
                if not left or not any(words in str(exc) for words in GONE):
                    raise
                self.browser.listen(0.05)

    def settle(self, seconds: float = PATIENCE) -> None:
        """Wait until nothing is on its way. The page's clock stands still meanwhile, so it makes no difference how long that takes."""
        deadline = time.monotonic() + seconds
        while True:
            waiting = self.waiting() - self._endless
            if not waiting and not self._clock("busy"):
                return
            if time.monotonic() > deadline:
                self._endless |= waiting
                return
            self.browser.listen(0.01)
            self._clock("step", 0)  # What came in may ask for more.

    def quiet(self, deadline: float) -> None:
        self.settle(max(0, deadline - time.monotonic()))

    def advance(self, ms: float) -> None:
        """Let the page live for this long by its own clock. What it animates ends within the same moment."""
        beat, idle, more = max(SLICE, ms / SLICES), False, ENDINGS
        while ms > 0 or more:
            part = ms if idle and ms > 0 else beat
            ended, idle = self._clock("advance", part, max(0, ms - part))
            ms -= part
            more = more - 1 if ended and ms <= 0 else 0
            self.settle()

    def wait(self, seconds: float) -> None:
        self.advance(seconds * 1000)

    def ready(self) -> None:
        """Have the browser draw all that is in sight."""
        self.evaluate(READY)
        self.frame()
