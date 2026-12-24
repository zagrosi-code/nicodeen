"""What of a change can be seen: two pictures of each stop side by side, and what they show that no element's own change explains."""
from __future__ import annotations

import base64
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterator

from . import browser as _browser
from . import design_look as _look
from .compare_elements import DRAWN, Change, Fact, Moment
from .compare_visit import Row, Stop, Visit
from .element_match import Pairs

SHADES = 3  # Of 255. A canvas drawn twice may be a shade off here and there.
LEAST = 4  # Pixels that make a spot.
ROOM = 2  # Pixels around an element that belong to it: smoothed edges, and an outline.
CAST = 60  # The same for one with a shadow or a blur.
# Properties by which an element pushes others about while it stays as it is itself.
PUSHES = {"margin", "display", "position", "inset", "float", "order", "flex-grow", "flex-shrink", "flex-basis", "align-self", "justify-self", "grid-area", "vertical-align"}
# Two pictures, places to compare with each other, and boxes where a difference is expected. Gives how many pixels differ in all and in each place, and the spots outside the boxes.
# A place is x and y in both, width, height, how many shades still count as the same, whether it lies between two pixels in one of them, so that each pixel may be found beside its place,
# and the boxes in which something else that changed covers it.
APART = """async (a, b, places, expected, shades, least) => {
  const [one, two] = await Promise.all([a, b].map(async png => { const image = await createImageBitmap(new Blob([Uint8Array.from(atob(png), c => c.charCodeAt(0))])), pen = new OffscreenCanvas(image.width, image.height).getContext("2d", {willReadFrequently: true});
    pen.drawImage(image, 0, 0); return pen.getImageData(0, 0, image.width, image.height); }));
  const W = Math.min(one.width, two.width), H = Math.min(one.height, two.height), p = one.data, q = two.data;
  const far = (i, j) => Math.max(Math.abs(p[i] - q[j]), Math.abs(p[i + 1] - q[j + 1]), Math.abs(p[i + 2] - q[j + 2]));
  const at = (x, y, of) => (y * of.width + x) * 4, inside = (x, y, of) => x >= 0 && y >= 0 && x < of.width && y < of.height;
  const counts = places.map(([ax, ay, bx, by, w, h, same, between, covered = []]) => {
    [ax, ay, bx, by, w, h] = [ax, ay, bx, by, w, h].map(Math.round); let count = 0;
    const under = new Uint8Array(covered.length ? Math.max(0, w * h) : 0);
    for (const [cx, cy, cw, ch] of covered) for (const [x0, y0] of [[ax, ay], [bx, by]]) {
      const from = Math.max(0, Math.floor(cx - x0)), to = Math.min(w, Math.ceil(cx + cw - x0));
      if (to > from) for (let y = Math.max(0, Math.floor(cy - y0)); y < Math.min(h, Math.ceil(cy + ch - y0)); y++) under.fill(1, y * w + from, y * w + to);
    }
    const near = between ? [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]] : [[0, 0]];
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (!under[y * w + x] && inside(ax + x, ay + y, one) && inside(bx + x, by + y, two)) {
      const i = at(ax + x, ay + y, one), j = at(bx + x, by + y, two);
      if (far(i, j) > same && !near.some(([dx, dy]) => inside(bx + x + dx, by + y + dy, two) && far(i, at(bx + x + dx, by + y + dy, two)) <= same)
        && !(between && near.some(([dx, dy]) => inside(ax + x + dx, ay + y + dy, one) && far(at(ax + x + dx, ay + y + dy, one), j) <= same))) count++;
    }
    return count;
  });
  const known = new Uint8Array(W * H);
  for (const [x, y, w, h] of expected) { const from = Math.max(0, Math.floor(x)), to = Math.min(W, Math.ceil(x + w)); if (to > from) for (let row = Math.max(0, Math.floor(y)); row < Math.min(H, Math.ceil(y + h)); row++) known.fill(1, row * W + from, row * W + to); }
  const CELL = 8, across = Math.ceil(W / CELL), cells = new Map(); let all = 0;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (far(at(x, y, one), at(x, y, two)) > shades) {
    all++; if (known[y * W + x]) continue;
    const key = Math.floor(y / CELL) * across + Math.floor(x / CELL), cell = cells.get(key);
    if (cell) { cell[0] = Math.min(cell[0], x); cell[1] = Math.min(cell[1], y); cell[2] = Math.max(cell[2], x + 1); cell[3] = Math.max(cell[3], y + 1); cell[4]++; } else cells.set(key, [x, y, x + 1, y + 1, 1]);
  }
  const spots = [];
  for (const [key, first] of cells) { cells.delete(key); const spot = [...first], waiting = [key];
    while (waiting.length) { const one = waiting.pop(); for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) { const next = one + dy * across + dx, cell = Math.abs(next % across - one % across) <= 2 && cells.get(next);
      if (cell) { cells.delete(next); waiting.push(next); for (const i of [0, 1]) spot[i] = Math.min(spot[i], cell[i]); for (const i of [2, 3]) spot[i] = Math.max(spot[i], cell[i]); spot[4] += cell[4]; } } }
    if (spot[4] >= least) spots.push(spot); }
  return {all, counts, spots: spots.sort((a, b) => b[4] - a[4]).slice(0, 20)};
}"""

Box = tuple[float, float, float, float]


def beside(old: Visit, new: Visit, pairs: Pairs) -> list[int]:
    """Where the old page shows what the new one does at each of its stops: as far down as what begins just above has moved."""
    rows = sorted((row.y, row.y - was.y) for at, row in new.rows.items() if row.see and not row.pin and (was := old.rows.get(pairs.get(at, -1))) and was.see and not was.pin)
    tops = [y for y, _ in rows]
    found = []
    for stop in new.stops:
        last = bisect_right(tops, stop.top + 1)
        moved = Counter(round(shift) for _, shift in rows[max(0, last - 9):last]).most_common(1)
        found.append(max(0, stop.top - (moved[0][0] if moved and stop.top else 0)))
    return found


def _room(row: Row, names: list[str]) -> int:
    look = dict(zip(names, row.look))
    return ROOM if look["box-shadow"] == look["filter"] == look["text-shadow"] == "none" else CAST


def _wider(box: Box, room: float) -> Box:
    return box[0] - room, box[1] - room, box[2] + 2 * room, box[3] + 2 * room


def _meets(box: Box, size: _look.View) -> bool:
    return box[0] < size.width and box[1] < size.height and box[0] + box[2] > 0 and box[1] + box[3] > 0


def holders(seen: Visit, at: int) -> Iterator[int]:
    """All that hold an element, the nearest first."""
    while (at := seen.kin[at].up) in seen.kin:
        yield at


def _between(old: Box, new: Box) -> int:
    """Whether one of the two lies between pixels where the other does not."""
    return int(any((a - b) % 1 for a, b in zip(old[:2], new[:2])))


def _edges(old: Box, new: Box, room: float) -> Iterator[Box]:
    """What a box that only grew uncovers or covers: strips along the sides that moved."""
    (x, y, w, h), (a, b, c, d) = old, new
    left, top, right, bottom = min(x, a), min(y, b), max(x + w, a + c), max(y + h, b + d)
    for one, other, upright in ((x, a, True), (x + w, a + c, True), (y, b, False), (y + h, b + d, False)):
        if abs(one - other) > 0.01:
            start, thick = min(one, other) - room - 24, abs(one - other) + 2 * room + 48
            yield (start, top - room, thick, bottom - top + 2 * room) if upright else (left - room, start, right - left + 2 * room, thick)


class Pictures:
    """Compares the pictures of two visits on a page of their own, opened when the first two differ."""

    def __init__(self, browser: _browser.Browser, size: _look.View):
        self.browser, self.size = browser, size
        self._lab: _browser.Page | None = None

    def close(self) -> None:
        if self._lab:
            self._lab.close()

    def _apart(self, old: bytes, new: bytes, places: list, expected: list[Box]) -> dict:
        self._lab = self._lab or self.browser.page()
        return self._lab.evaluate(APART, *(base64.b64encode(data).decode() for data in (old, new)), places, expected, SHADES, LEAST)

    def visible(self, old: Visit, new: Visit, moments: list[Moment], changes: list[Change]) -> dict[int, set[int]]:
        """The stops at which each change can be seen, by its place in the list. What no change explains is added to the list."""
        seen: dict[int, set[int]] = {}
        dark: list[int] = []  # Stops that differ though no change is seen in them.
        for stop, (was, now) in enumerate(zip(old.stops, new.stops)):
            if was.picture == now.picture:
                continue
            moment = moments[stop]
            places, asked, expected = [], [], []
            others: list[tuple[int | None, Box]] = []  # The boxes of what changed or moved, each with its element.
            for index, change in enumerate(changes):
                rows = [moment.olds.get(-1 if change.was is None else change.was), moment.news.get(-1 if change.now is None else change.now)]
                boxes = [view.box(row) if row and row.see == 2 else None for view, row in zip((was, now), rows)]
                if not any(box and _meets(box, self.size) for box in boxes):
                    continue
                room = max(_room(row, moment.names) for row in rows if row)
                around = [*_edges(*boxes, room)] if change.kind == "held" and all(boxes) else [_wider(box, room) for box in boxes if box]
                expected += around
                others += [(change.now, box) for box in around]
                if change.kind not in ("own", "then"):
                    continue
                if all(boxes) and moment.shift(change.now) != moment.shift(new.kin[change.now].up):
                    seen.setdefault(index, set()).add(stop)  # It lies elsewhere among its neighbours, whatever it looks like.
                    continue
                if all(boxes) and not change.size and was.scale == now.scale:
                    places.append([*boxes[0][:2], *boxes[1], 0, _between(*boxes)])
                else:
                    x, y = min(box[0] for box in boxes if box), min(box[1] for box in boxes if box)
                    places.append([x, y, x, y, max(box[0] + box[2] for box in boxes if box) - x, max(box[1] + box[3] for box in boxes if box) - y, 0, 0])
                asked.append(index)
            strayed = self._strayed(moment, was, now)
            expected += [box for _, box in strayed]
            others += strayed
            drawn = []
            for at in moment.news if was.scale == now.scale else ():
                if moment.new.kin[at].tag in DRAWN and (rows := moment.drawn(at)) and rows[0].see == rows[1].see == 2 and not moment.size(at):
                    before, after = was.box(rows[0]), now.box(rows[1])
                    if _meets(before, self.size) and _meets(after, self.size):
                        around = {at, *holders(moment.new, at)}
                        places.append([*before[:2], *after, SHADES, _between(before, after), [box for owner, box in others if owner not in around]])
                        drawn.append(at)
            got = self._apart(was.picture, now.picture, places, expected)
            for index, count in zip(asked, got["counts"]):
                if count:
                    seen.setdefault(index, set()).add(stop)
            told = {change.now: index for index, change in enumerate(changes) if change.kind == "own"}
            spotted = [at for at, count in zip(drawn, got["counts"][len(asked):]) if count >= LEAST] + [self._at(moment, now, spot) for spot in got["spots"]]
            for at in dict.fromkeys(spotted):
                if at not in told:
                    told[at] = len(changes)
                    changes.append(Change("own", at, moment.pairs.get(at), [Fact("picture", "", "")]))
                seen.setdefault(told[at], set()).add(stop)
            if got["all"] >= LEAST and not any(stop in stops for stops in seen.values()):
                dark.append(stop)
        self._pushed(moments, changes, seen, dark)
        return seen

    def _pushed(self, moments: list[Moment], changes: list[Change], seen: dict[int, set[int]], dark: list[int]) -> None:
        """Find who moved the others: an element whose margin grew looks as it did. Where nobody did, those that moved are the change."""
        causes = [index for index, change in enumerate(changes) if change.kind == "own" and index not in seen and not PUSHES.isdisjoint(fact.name for fact in change.facts)]
        for index in causes:
            up = moments[0].new.kin[changes[index].now].up if changes[index].now is not None else -1
            near = {changes[index].now, *moments[0].below[up]}
            if stops := {stop for stop, moment in enumerate(moments) if any(self._sight(moment, stop, at) for at in near) and any(moment.shift(at) != moment.shift(up) or moment.size(at) for at in near)}:
                seen[index] = stops
        for stop in dark:
            if not any(stop in stops for stops in seen.values()):
                for index, change in enumerate(changes):
                    if change.kind == "moved" and self._sight(moments[stop], stop, change.now):
                        change.kind, change.facts = "own", [Fact("place", "", "")]
                        seen.setdefault(index, set()).add(stop)

    def _sight(self, moment: Moment, stop: int, at: int | None) -> bool:
        row = moment.news.get(-1 if at is None else at)
        return bool(row and row.see == 2 and _meets(moment.new.stops[stop].box(row), self.size))

    def _strayed(self, moment: Moment, was: Stop, now: Stop) -> list[tuple[int, Box]]:
        """The outermost elements that lie elsewhere on the screen than before, with their boxes in both pictures."""
        found, away = [], {}  # Of those that are listed, or lie in one that is, how far.
        for at, kin in moment.new.kin.items():
            if not (rows := moment.drawn(at)) or moment.size(at):
                continue
            before, after = was.box(rows[0]), now.box(rows[1])
            far = round(after[0] - before[0], 2), round(after[1] - before[1], 2)
            if any(far):
                away[at] = far
                if away.get(kin.up) != far:
                    room = max(_room(row, moment.names) for row in rows)
                    found += [(at, _wider(box, room)) for box in (before, after) if _meets(box, self.size)]
        return found

    def _at(self, moment: Moment, stop: Stop, spot: list[int]) -> int:
        """The smallest element around a spot."""
        x, y = (spot[0] + spot[2]) / 2, (spot[1] + spot[3]) / 2
        around = [(box[2] * box[3], -at, at) for at, row in moment.news.items() if row.see == 2 and (box := stop.box(row)) and box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3]]
        return min(around)[2] if around else moment.root
