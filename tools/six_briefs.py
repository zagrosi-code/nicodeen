"""Compare six pages that one agent built for six unlike clients, and name the pairs that look alike."""
import argparse
import base64
from contextlib import ExitStack, closing
from itertools import combinations
import json
from statistics import mean
import sys

from coding_trial_process import runtime

browser, design, design_look = (runtime(f"forge/design/{name}.py") for name in ("browser", "design", "design_look"))
BRIEFS = ("editorial", "playful", "enterprise", "photography", "minimal", "typography")
COLOUR, CUES = 0.08, 2  # Two pages look alike when their colours are at most this far apart and at most so many cues differ.
# The first screen as 12 by 9 coarse pixels, drawn on a blank page outside the site's own.
GRID = """async data => {
  const img = new Image(), ctx = new OffscreenCanvas(12, 9).getContext("2d");
  img.src = "data:image/png;base64," + data;
  await img.decode();
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, 0, 0, 12, 9);
  return [...ctx.getImageData(0, 0, 12, 9).data].filter((_, i) => i % 4 !== 3);
}"""
LAYOUT = """() => {
  const title = document.querySelector("h1, [role=heading]") || document.body, style = getComputedStyle(title), box = title.getBoundingClientRect();
  return {family: style.fontFamily, weight: style.fontWeight, align: style.textAlign, size: Math.round(parseFloat(style.fontSize)),
          left: Math.round(box.x / 40), top: Math.round(box.y / 40), images: Math.min(document.images.length, 8), links: Math.min(document.links.length, 16)};
}"""
STATUS = "() => performance.getEntriesByType('navigation')[0].responseStatus"  # 0 for a file.


def compare(running, urls):
    """How far apart the first screens of each two pages are, on a laptop."""
    seen = {}
    with closing(running.page()) as lab:
        for name, url in zip(BRIEFS, urls, strict=True):
            with design_look.shown(running, url, design_look.VIEWS[-1], {}) as page:
                if (status := page.evaluate(STATUS)) >= 400:
                    raise ValueError(f"{url} answered with the HTTP status {status}, so there is no page to compare.")
                seen[name] = lab.evaluate(GRID, base64.b64encode(page.capture()).decode()), page.evaluate(LAYOUT)
    pairs = []
    for first, second in combinations(seen, 2):
        (colours, cues), (others, their) = seen[first], seen[second]
        apart, differ = mean(abs(a - b) for a, b in zip(colours, others)) / 255, [cue for cue in cues if cues[cue] != their[cue]]
        pairs.append({"briefs": [first, second], "colour_distance": round(apart, 4), "differ": differ, "alike": apart <= COLOUR and len(differ) <= CUES})
    return pairs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog="See examples/evals/six-briefs.md for the briefs. People decide which page is best.")
    parser.add_argument("pages", nargs=len(BRIEFS), metavar="PAGE", help="A file or an address for each brief, in this order: " + ", ".join(BRIEFS) + ".")
    parser.add_argument("--browser", help="A Chromium-family browser; found on its own when left out.")
    args = parser.parse_args(argv)
    try:
        with ExitStack() as stack:
            urls = [stack.enter_context(design.served(page)) for page in args.pages]
            report = {"success": True, "pairs": compare(stack.enter_context(browser.Browser(args.browser)), urls)}
    except (OSError, ValueError, browser.BrowserError) as exc:
        report = {"success": False, "error": str(exc)}
    print(json.dumps(report, indent=2))
    return 0 if report["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
