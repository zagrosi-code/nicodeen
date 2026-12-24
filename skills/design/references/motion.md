# Motion

Scrolling is the visitor's hand on the film. It moves the story, never the page against their will: no locked wheel, snapping or waiting, and `scene()` keeps their place when a phone turns or a window changes.

## A scene

```html
<section class="night" id="night"><div class="stage">
  <div class="still"><img src="img/impact.webp" alt="…" width="1536" height="1024"></div>
  <svg aria-hidden="true"><path id="wire" d="…"/></svg>
  <ol class="beats"><li><h2>Today, this is how you find out.</h2><p>…</p></li> …</ol>
</div></section>
```

```css
.night { height: 900vh }                              /* about one screen for each beat */
.stage { position: sticky; top: 0; height: 100svh; overflow: hidden }
.js .beats li { position: absolute; opacity: 0 }      /* hidden only when the script runs */
```

```html
<script>document.documentElement.classList.add('js')</script>
<script type="module" src="main.js" onerror="document.documentElement.classList.remove('js')"></script>  <!-- lost on the way: the words come back -->
```

```js
import { scene, near, steps, span, ease, along, trace } from './kit/scene.js';
import { still } from './kit/still.js';
const night = document.querySelector('#night'), beats = [...night.querySelectorAll('.beats li')], STARTS = [0, .12, .25, .4, .55, .7, .85, 1]; let sea, read = 0;
const state = () => { if (sea) sea.at = 3 * span(read, .12, .22); };   // four states of one frame
near(night, async () => { sea = await still(night.querySelector('.still'), { pictures: ['impact', 'near', 'far', 'calm'].map(n => `img/${n}.webp`), dust: .4 }); state(); });
scene(night, p => {
  read = p; state();                                  // also when the pictures come late
  trace(wire, ease(span(p, .25, .35)));               // a line draws itself
  clock.textContent = time(along(p, [[0, 1930], [.12, 1930], [.22, 840], [1, 1930]])); // back, then on
  steps(beats, STARTS, p);                            // words and buttons, each in its turn
});
```

Keep the timeline in one table of numbers and tune it on the film sheets.

- **One thing changes at a time.** The picture, then the words, then the next picture. Let each beat rest for half its length.
- **Words stay in one place** while the picture changes, or the picture stays while the words do. Never both at once.
- **The hinge** is worth the most work: compute both shapes in screen pixels and mix them, so the cable lifts off the sand and lies down as the axis.
- **Leave the scene** by letting the next section, in another colour, slide over it with rounded top corners, or by turning the light on. `scene(section, draw, { after: 1 })`
  keeps the last screen for that.
- **On a phone** the words go above and the picture below; recompose the picture, drop what does not fit, and keep every beat.

## One take

When the story travels, from a thing to its origin or from outside to inside, let the camera fly there without a cut: [one take](take.md).

## A heap that finds its order

Thirty-four letters lift out of a drawer, stand as the number 34, and land on the lines of one page:

```js
import { gather } from './kit/gather.js';
const figure = { word: '34', in: '.figure' }, letters = await gather(stage, { things: ['img/letters-1.webp', …], count: 34,
  path: [[0, { heap: '.drawer' }], [.3, figure], [.5, figure], [.8, { onto: '.rows i' }]] });
scene(section, p => { if (letters) letters.at = p; });
```

Every place is an element, so the style sheet lays them out on each screen. The cut-outs come from
[one sheet](pictures.md#the-shoot).

## A photograph that lives

`still.js` draws over the `<img>` and falls back to it. Use what would really move, and just enough:

| Option | For |
|---|---|
| `water: {horizon, line}` | Sea, lakes, a wet street; `line` when the lens is half under water |
| `haze`, `mist` | Fog, breath, dust in light |
| `stir`, `zone` | Smoke, steam, silt, leaves, in one part of the frame |
| `dust` | Snow, sparks, plankton, motes |
| `lamps` | City lights, screens, fire |
| `depth` | A camera that drifts: set `eye` from the pointer or the scroll, up to .03 |

```js
const hero = await still(box, { depth: 'img/hero-depth.webp', water: { horizon: .53, line: .6 }, haze: .2 });
addEventListener('pointermove', e => { aim = [(.5 - e.clientX / innerWidth) * .03, (.5 - e.clientY / innerHeight) * .012]; });
```

Cut-outs from the shoot are layers: all of one size, stacked with `position: absolute; inset: 0`, over the frame without them. Transforms make them fall
(distance grows with `t * t`, and a small bounce sells the weight), slide past each other or come apart.

Follow the pointer slowly, a sixteenth of the way each frame. Real footage, when the user has it, beats all of this: `muted loop playsinline`, a poster,
under 4 MB.

A component may leave the page while pictures load: keep the promise, `ready.then(one => one?.stop())`, and call the function `scene()` returned.

## Arrivals

- **The first screen** comes up from black in about a second and a half: picture first, headline lines rising out of a mask, then the sentence and the
  button. Everything is readable after one second, and scrolling sooner ends it at once.
- **Below it**, `arrive()` lifts a block 24 px as it fades in, once. Neighbours follow 80 ms apart.
- **`light()`** turns a statement's words from grey to full as they are read. Once on a page, from a grey that already reads at 3 to 1.
- **Product pictures act by themselves:** a row arrives, a cursor chooses, a number changes, then a rest of two seconds. Pause them out of view.

## In the interface

150 to 250 ms for what a press causes, less for leaving than for arriving, never more than 600. `cubic-bezier(.22, 1, .36, 1)` to arrive. Move
`transform` and `opacity`. View transitions carry one element from screen to screen. A press answers with `scale(.97)`.

## Under reduced motion

Scenes still answer the scroll, without smoothing, camera or loops; `take.js` cuts from stop to stop. Everything else is simply there. `design check` looks at the page this way, and
without scripts: the words must be readable.
