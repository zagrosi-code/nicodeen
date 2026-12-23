// Scroll scenes, reveals and lit statements without a library. Scrolling stays the browser's own; nothing is written while the page stands still.
export const calm = globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false; // A server that renders the page has no screen to ask.
export const clamp = (value, low = 0, high = 1) => Math.min(high, Math.max(low, value));
export const mix = (a, b, t) => a + (b - a) * t;
/** How far `p` has come from `from` to `to`, from 0 to 1. Of two equal moments it is a switch. */
export const span = (p, from, to) => clamp((p - from) / (to - from || 1e-9));
export const ease = t => t * t * (3 - 2 * t);
/** How much of a step shows: it fades in after `from` and is gone by `to`. All are shares of the scene: a step from 0 is there when it begins, and one to 1 stays at its end. */
export const beat = (p, from, to, edge = 0.02) =>
  ease(Math.min(from <= 0 ? 1 : span(p, from, from + edge), to >= 1 ? 1 : 1 - span(p, to - edge, to)));
const heldByScene = new WeakSet(); // Leave controls that were already inert alone.
/** Take whatever can hold the keyboard out of its reach while nobody sees it, and give it back afterwards. Words stay for screen readers: only controls go quiet. */
const reach = (item, away) => {
  for (const control of item.querySelectorAll('a, button, input, select, textarea, iframe, audio, video')) {
    if (away && !control.inert) {
      heldByScene.add(control);
      control.inert = true;
    } else if (!away && heldByScene.delete(control)) {
      control.inert = false;
    }
  }
  for (const other of [item, ...item.querySelectorAll('[tabindex], [contenteditable], summary, area, svg a')])
    if (away && (other.tabIndex >= 0 || (other.isContentEditable && !other.hasAttribute('tabindex')))) {
      other.dataset.reach = other.getAttribute('tabindex') ?? '';
      other.tabIndex = -1;
    } else if (!away && other.dataset.reach !== undefined) {
      if (other.dataset.reach) other.setAttribute('tabindex', other.dataset.reach);
      else other.removeAttribute('tabindex');
      delete other.dataset.reach;
    }
};
/** Show each step of a scene in its turn: the first from `starts[0]` to `starts[1]`, and so on, up to 1, each fading over `edge` of the way. Screen readers have the words all the time; controls work, and the keyboard finds them, only while they show. */
export const steps = (items, starts, p, edge = 0.02) =>
  items.forEach((item, i) => {
    const shown = beat(p, starts[i], starts[i + 1] ?? 1, edge),
      away = shown < 0.5;
    item.style.opacity = shown;
    item.style.pointerEvents = away ? 'none' : '';
    reach(item, away);
  });
/** A value that goes through stops of [progress, value], such as a clock that runs backwards and then on. */
export const along = (p, stops) => {
  let i = 1;
  while (i < stops.length - 1 && stops[i][0] < p) i++;
  const [a, x] = stops[i - 1],
    [b, y] = stops[i] ?? stops[0];
  return mix(x, y, span(p, a, b));
};

const jobs = new Set();
let place = '',
  turn = 0;
function frame() {
  if (!jobs.size) {
    turn = 0;
    return;
  }
  turn = requestAnimationFrame(frame);
  const here = `${scrollY} ${innerWidth} ${innerHeight} ${document.documentElement.scrollHeight}`,
    moved = here !== place;
  place = here;
  for (const job of jobs)
    try {
      job(moved);
    } catch (error) {
      jobs.delete(job);
      console.error(error);
    } // One broken scene leaves the others running.
}
function every(job) {
  jobs.add(job);
  place = '';
  turn ||= requestAnimationFrame(frame);
  return () => jobs.delete(job);
}

/**
 * Call `draw(p)` with how far a tall section has been read, from 0 to 1, while the screen-high, sticky box inside it holds still. A wheel's jumps are smoothed out.
 * `after` keeps that many screens of the section for what slides over its end. Returns a function that stops it.
 */
export function scene(section, draw, { after = 0, smooth = 0.16 } = {}) {
  let shown = null,
    target = 0;
  return every(moved => {
    if (moved) {
      const box = section.getBoundingClientRect();
      if (box.bottom < -innerHeight || box.top > innerHeight * 2) return;
      target = clamp(-box.top / Math.max(1, box.height - innerHeight * (1 + after)));
    }
    if (target === shown) return;
    shown =
      shown === null || calm || Math.abs(target - shown) > 0.25 || Math.abs(target - shown) < 0.00005 ? target : mix(shown, target, smooth);
    draw(shown);
  });
}

/** Call `run` once, shortly before an element comes into view: for pictures, canvases and anything else that costs something. */
export function near(element, run, margin = '100% 0px') {
  const watch = new IntersectionObserver(
    entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        watch.disconnect();
        run();
      }
    },
    { rootMargin: margin },
  );
  watch.observe(element);
}

/** Give each element the class `in` as it arrives, or once the reader has jumped past it. The style sheet hides them under `.js` alone, so that they show when the script fails. */
export function arrive(elements) {
  const left = new Set(elements),
    show = element => {
      element.classList.add('in');
      left.delete(element);
      watch.unobserve(element);
    };
  const watch = new IntersectionObserver(
    entries => {
      for (const entry of entries) if (entry.isIntersecting) show(entry.target);
    },
    { rootMargin: '99999px 0px -9% 0px' },
  );
  for (const element of left) watch.observe(element);
  const stop = every(moved => {
    if (!left.size) stop();
    else if (moved && scrollY + innerHeight >= document.documentElement.scrollHeight - 4) for (const element of left) show(element);
  }); // The last lines never climb any higher.
}

/** Light the words of a statement as it is read: each word becomes a span that gets the class `on`. */
export function light(element, { from = 0.84, to = 0.46 } = {}) {
  const walk = document.createTreeWalker(element, NodeFilter.SHOW_TEXT),
    texts = [],
    words = [];
  while (walk.nextNode()) texts.push(walk.currentNode);
  for (const text of texts)
    text.replaceWith(
      ...text.data.split(/(\s+)/).map(word => {
        if (!/\S/.test(word)) return word;
        const span = document.createElement('span');
        span.textContent = word;
        words.push(span);
        return span;
      }),
    );
  return every(moved => {
    if (!moved) return;
    const box = element.getBoundingClientRect(),
      read = calm ? 1 : span(-(box.top + box.height * 0.3) / innerHeight, -from, -to),
      count = Math.ceil(read * words.length);
    words.forEach((word, i) => word.classList.toggle('on', i < count));
  });
}

/** Draw an SVG path up to `t`, from 0 to 1. */
export const trace = (path, t) => {
  path.setAttribute('pathLength', 1);
  path.style.strokeDasharray = 1;
  path.style.strokeDashoffset = 1 - t;
  path.style.visibility = t > 0.001 ? 'visible' : 'hidden';
};
