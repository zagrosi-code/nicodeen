# Living drawings

A photograph proves that a thing is real, a drawing shows how it works, and a page that turns one into the other tells both. Use it for whatever
is built, installed, taken apart, measured or repaired: a house, a robot, a heat pump. `kit/draw.js` draws solids made in code
in two weights of line.

## 1. Model it

In metres, in a module of its own, with detail where the eye rests.

```js
import { block, joined, pipe, plate, rect, tube, turned, wire } from './kit/draw.js';
const wall = plate(rect(-2.7, 0, 5.4, 2.8), .28, [rect(-2, .02, 1, 2.3)]);        // an outline, its depth, its openings
const lamp = joined([[turned([[.16, 0], [.05, .6], [.05, 4.3]])], [block(.4, .5, .4), [0, 4.3, 0]]]);   // [solid, place, turn in degrees]
const rail = pipe([[0, 0, 0], [0, 1, 0], [2, 1, 0]], .03), courses = wire([[[0, .2, 0], [5, .2, 0]]]);
```

## 2. Photograph the drawing

Never the other way round: a photograph cannot be traced, but a drawing can be photographed. One small page shows nothing but the drawing, from the
camera of your first screen: `draw(stage, { parts, lens: 32, path: () => [[0, first]] })`. Name it in `pictures.json`:

```json
"plan": {"page": "site/drawing.html"},
"street": {"from": "plan", "shows": "A terrace of soot-dark Victorian brick after rain, wet slate, drawn curtains. In the gap brambles; on the bare side wall the wallpaper of the lost house. The sky one flat pale tone, #EFEDE8."},
"dusk": {"from": "street", "shows": "The new house stands in the gap as home-plan.png draws it. Blue hour, two curtains lit."}
```

`design pictures` opens the page itself, has the photograph made from it and bends that back until every line lies on its edge. A tall drawing gives the
one for phones. Take the paper from the photograph's sky, and the tint from one thing in it: a yellow door.

## 3. Put it on the page

```js
import { draw } from './kit/draw.js';
import { scene, span } from './kit/scene.js';
const live = draw(stage, { photos: [street, dusk], frame: 1.5, anchor: .3, lens: 32, paper: '#f0ede8', tint: '#f5c32c', says: 'A crane builds a house in a gap',
  parts: { street: { shape: terrace }, wall: { shape: wall, at: [0, .2, -.2], comes: [.3, .36, [10, 7, 11]] }, pane: { shape: glass, comes: [.4, .45, [10, 7, 11], [0, 0, 0], [0, 0, 1.3]] } },
  path: shape => (shape > 1 ? wide : tall),                                       // [[0, { to, turn, tilt, far, shift }], …]
  each(now) { now.ink = span(p, .04, .1) + span(p, .8, .9); now.fill = span(p, .06, .13) + span(p, .78, .87); } });
scene(section, value => { p = value; if (live) live.at = p; });
```

`street` and `dusk` are `<img>` with `object-fit: cover` and `object-position: 50% 30%`, the `anchor`. From 0 to 1 `ink` runs the lines over the first photograph in the tint, and `fill`
follows and leaves paper; from 1 to 2 both withdraw and the second photograph comes. The camera's first and last stop are the one of the photographs.

## Choreography

- **Photograph, lines, paper, work, photograph.** The first change takes a screen and a half: the moment people tell a friend about. The last one closes the circle:
  same frame, another hour, the thing done, and from there closer, `within` it.
- **The scroll does the work.** Three or four parts to a screen, one at a time, each named while it is in hand.
- **The tint means “in hand”** and nothing else: the part that moves, the line that measures, the step that fills.
- **Something carries every part.** A crane whose hook stands above it: `live.top(name)` gives four corners for the slings, `live.rope(name, pairs)` lays them; the load sways while the page rests. A screw turns down a dashed
  axis (`ghost`). A door comes along the ground. Nothing flies by itself.
- **Nothing passes through anything.** A slab comes from above, a window from the front: the fifth value of `comes` is where its last stretch begins.
- **See into it.** `tilt` 45 to 52 looks into an open building as into a doll's house, 5 to 10 along a street. Never let a neighbour hide the work.
- **Words live in the drawing's title block,** a ruled box with the step's number, the part in hand and one sentence. The steps stand in the lower margin as a scale that fills and can be
  pressed. `shift` moves the picture out of its way; on phones the block goes on top.

## What only a drawing can do

- **It fits the visitor.** Let them drag their own width, load or reach: `live.swap(name, solid)` draws the thing anew at every step, and rooms, price and weight follow. The handle is a range input
  laid along the dimension line. `lens: 9` and a `tilt` of 3 make it an elevation.
- **It is every step at once.** Save one still for each, today's parts in the tint, and set them in a row like a manual. The same stills stand in when `draw()` returns null.
- **It comes apart.** With `apart: [0, 0, .4]` on its parts, `live.apart` from 0 to 1 makes the exploded view, each part on its own dashed axis.
- **It has no secrets.** `glass` from 0 to 1 turns a wall or a case to glass from its left edge to its right one, and the pipes behind it wear the tint.
- **It knows where things are.** `live.place([x, y, z])` pins a number to a wall, or finds the window whose lamp goes on in the photograph.

## Mind

- Detail convinces: sills, panels, courses, gutters.
- The engine decides which line is heavy; never thicken everything.
- Edges that nearly touch flicker: leave three centimetres, or let them meet. Merge what never moves with `joined`.
- Look at it on a phone, with reduced motion and without WebGL.
