"""Observe first-frame collisions and compare independent rendered design directions."""
import base64
from contextlib import closing
from itertools import combinations
from statistics import mean

from . import browser as _browser, design_look
from .design_cli import DIRECTIONS

# Install before the site's scripts. A settled snapshot cannot recover an early collision.
WATCH = r"""() => {
  if (window !== top) return;
  const frames = [], findings = [], seen = new Set();
  function sample(phase) {
    const nodes = [...document.querySelectorAll('h1,h2,h3,button,a[href],[role=heading]')].slice(0, 120);
    const items = [];
    for (const node of nodes) {
      if (!node.checkVisibility({opacityProperty:true,visibilityProperty:true})) continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      const rect = range.getBoundingClientRect();
      if (!rect.width || !rect.height || rect.bottom < 0 || rect.top >= innerHeight || rect.right < 0 || rect.left >= innerWidth) continue;
      items.push({node, rect, label:node.tagName+' '+node.textContent.trim().slice(0,60)});
    }
    const frame = {phase, width:innerWidth, y:scrollY, ms:Math.round(performance.now()),
                   pending_images:[...document.images].filter(img=>!img.complete).length,
                   moving:document.getAnimations().filter(a=>a.playState==='running').length};
    frames.push(frame);
    for (let i=0; i<items.length; i++) for (const other of items.slice(i+1)) {
      const item = items[i];
      if (item.node.contains(other.node) || other.node.contains(item.node)) continue;
      const a = item.rect, b = other.rect;
      const w = Math.min(a.right,b.right,innerWidth) - Math.max(a.left,b.left,0);
      const h = Math.min(a.bottom,b.bottom,innerHeight) - Math.max(a.top,b.top,0);
      if (w<4 || h<4 || w*h < Math.min(a.height*a.width,b.height*b.width)*0.18) continue;
      const at = [item.label,other.label].join(' / ');
      if (!seen.has(at)) findings.push({...frame, rule:'overlap',at});
      seen.add(at);
    }
  }
  window.__nicodeenTest = {frames,findings,sample};
  addEventListener('DOMContentLoaded', () => {
    const steps = [[.8,'early'],[.1,'reverse'],[1.5,'forward'],[0,'reverse']];
    function next() {
      const [fraction,phase] = steps.shift();
      scrollTo({top:innerHeight*fraction,behavior:'instant'});
      requestAnimationFrame(() => {
        sample(phase);
        if (steps.length) next();
      });
    }
    next();
  }, {once:true});
}"""


def _require_document(page, url):
    """Exclude HTTP failure pages and ignore subframe and asset failures."""
    if not url.startswith(("http://", "https://")):
        return
    frame = page.call("Page.getFrameTree")["frameTree"]["frame"]
    responses = page.events("Network.responseReceived")
    status = next((event["response"]["status"] for event in reversed(responses)
                   if event.get("type") == "Document" and event.get("frameId") == frame["id"]
                   and event.get("loaderId") == frame["loaderId"]), None)
    if status is None or not 200 <= status < 300:
        raise _browser.Unreachable(f"Cannot verify {url}. Main document HTTP status {status}.")


def stress(browser, url):
    with closing(browser.page()) as page:
        # Use CSS viewport sizes. Mobile layout otherwise stays at 980 px on pages without viewport metadata.
        page.viewport(390, 844)
        page.call("Emulation.setCPUThrottlingRate", {"rate": 4})
        page.call("Network.emulateNetworkConditions", {"offline": False, "latency": 240,
                                                        "downloadThroughput": 256000, "uploadThroughput": 128000})
        page.before(WATCH)
        page.open(url)
        _require_document(page, url)
        page.evaluate("""async () => {
            const end=performance.now()+4000;
            while (window.__nicodeenTest.frames.length<4 && performance.now()<end)
                await new Promise(done=>setTimeout(done,20));
            scrollTo({top:innerHeight,behavior:'smooth'});
        }""")
        page.browser.listen(.05)
        page.viewport(820, 900)
        page.frame()
        page.evaluate("() => window.__nicodeenTest.sample('resize')")
        page.evaluate("() => scrollTo({top:0,behavior:'instant'})")
        page.frame()
        report = page.evaluate("""() => {
            const {frames,findings,sample}=window.__nicodeenTest;
            sample('interrupt');
            return {frames,findings};
        }""")
        widths = [frame["width"] for frame in report["frames"]]
        if widths != [390] * 4 + [820] * 2:
            raise ValueError(f"Incomplete stress sequence. Expected four 390 px and two 820 px frames, observed {widths}.")
        return report


# Compare a coarse colour and composition grid in a blank page outside the inspected site's context.
GRID = """async data => {
  const img = new Image();
  img.src='data:image/png;base64,'+data;
  await img.decode();
  const ctx = new OffscreenCanvas(12,9).getContext('2d');
  ctx.imageSmoothingQuality='high';
  ctx.drawImage(img,0,0,12,9);
  return [...ctx.getImageData(0,0,12,9).data].filter((_,i)=>i%4!==3);
}"""
STYLE = """() => {
  const title = document.querySelector('h1,[role=heading]') || document.body;
  const style = getComputedStyle(title), rect = title.getBoundingClientRect();
  return {family:style.fontFamily, weight:style.fontWeight, align:style.textAlign,
          size:Math.round(parseFloat(style.fontSize)), left:Math.round(rect.x/40), top:Math.round(rect.y/40),
          images:Math.min(document.images.length,8), links:Math.min(document.links.length,16)};
}"""


def diversity(browser, urls, preference):
    if len(urls) != len(DIRECTIONS):
        raise ValueError("Supply all six briefs in the documented order.")
    signatures = {}
    with closing(browser.page()) as lab:
        for name, url in zip(DIRECTIONS, urls):
            with design_look.shown(browser, url, design_look.view(1440), {}) as page:
                _require_document(page, url)
                grid = lab.evaluate(GRID, base64.b64encode(page.capture()).decode())
                signatures[name] = (grid, page.evaluate(STYLE))
    pairs = []
    for first, second in combinations(signatures, 2):
        (left, a), (right, b) = signatures[first], signatures[second]
        colour = mean(abs(x - y) for x, y in zip(left, right)) / 255
        structure = mean(a[field] != b[field] for field in a)
        pairs.append({"briefs": [first, second], "colour_distance": round(colour, 4),
                      "structure_distance": structure, "similar": colour <= .08 and structure <= .25})
    return {"pairs": pairs, "preference": preference, "review": "Human judgement decides. Similarity flags are prompts to inspect."}
