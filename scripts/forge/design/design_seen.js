// Lists what a page shows, so that two versions of it can be compared. compare_visit.py runs it and pins this file by its digest.
// The first call in a page gives every element. Later ones give those in sight that are new or no longer as they were then.
(meant = null) => {
  const INHERITED =
      "color font-family font-size font-weight font-style font-stretch font-variant font-feature-settings font-variation-settings line-height letter-spacing word-spacing " +
      "text-transform text-align text-indent text-shadow white-space word-break overflow-wrap hyphens list-style-type",
    OWN =
      "background-color background-image border border-radius outline box-shadow opacity filter backdrop-filter mix-blend-mode clip-path mask-image rotate scale " +
      "text-decoration text-overflow object-fit object-position display position float flex-direction flex-wrap flex-grow flex-shrink order justify-content align-items align-content " +
      "justify-items align-self justify-self grid-auto-flow grid-area overflow z-index box-sizing vertical-align aspect-ratio column-count",
    // As they are written, for a share of the page or `auto` says more than the pixels it comes to.
    WRITTEN = "transform translate padding margin inset width height min-width min-height max-width max-height flex-basis row-gap column-gap grid-template-columns grid-template-rows",
    SIDES = ["top", "right", "bottom", "left"],
    SKIP = ["script", "style", "noscript", "template", "link", "meta", "title", "base", "br", "wbr", "source", "track", "param", "map", "head"],
    DRAWN = ["img", "svg", "canvas", "video", "iframe", "object", "embed", "input", "select", "textarea", "meter", "progress"];
  const names = [INHERITED, OWN, WRITTEN].map(list => list.split(" "));
  // What earlier calls found stays with the page, in the world this runs in.
  const kept = (globalThis.nicodeenSeen ??= { numbers: new WeakMap(), count: 0, looks: new Map(), first: null, known: new Set() }),
    first = !kept.first;
  if (first) kept.first = new Map();
  const root = document.documentElement,
    scroller = document.scrollingElement,
    READER = [document.body, ...document.querySelectorAll("body *")]
      .filter(el => el && el.scrollHeight > el.clientHeight + 2 && /auto|scroll/.test(getComputedStyle(el).overflowY) && el.clientHeight > innerHeight * 0.5 && el.clientWidth > innerWidth * 0.4)
      .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0],
    reader = scroller.scrollHeight > innerHeight + 2 || !READER ? scroller : READER;
  // A form hands out its fields by their names, even one called `children`.
  const children = Object.getOwnPropertyDescriptor(Element.prototype, "children").get,
    kids = e => [...(e instanceof Element ? children.call(e) : e.children)];
  const clean = text => String(text ?? "").replace(/\s+/g, " ").trim();
  const cut = text => {
    if (text.length <= 600) return text;
    let sum = 0;
    for (const one of text) sum = (sum * 31 + one.codePointAt(0)) | 0;
    return `${text.slice(0, 600)}… ${text.length} ${sum}`;
  };
  const here = address => String(address ?? "").replaceAll(location.origin, "").replace(/blob:[^"') ]*/g, "blob:"); // Two versions may lie at two addresses.
  const round = value => Math.round(value * 100) / 100;
  const shorthand = ([t, r, b, l]) => (r === l ? (t === b ? (t === r ? t : `${t} ${r}`) : `${t} ${r} ${b}`) : `${t} ${r} ${b} ${l}`);
  const drawn = el => DRAWN.includes(el.localName);
  const typed = el => {
    if (el.type === "password") return "•".repeat(el.value.length);
    if (["checkbox", "radio"].includes(el.type)) return el.checked ? "✓" : "";
    if (el.localName === "select") return [...el.selectedOptions].map(one => one.label).join(", ");
    return ["range", "color", "file", "hidden"].includes(el.type) ? "" : el.value || el.placeholder;
  };
  const words = el =>
    cut(clean(
      ["input", "select", "textarea"].includes(el.localName) ? typed(el)
        : el.localName === "svg" ? [...el.querySelectorAll("text")].map(one => one.textContent).join(" ")
          : drawn(el) ? here(el.currentSrc || el.src || el.data) : [...el.childNodes].map(node => (node.nodeType === 3 ? node.data : " ")).join("")));
  const lines = el => {
    const range = document.createRange(), tops = [];
    for (const node of el.childNodes)
      if (node.nodeType === 3 && node.data.trim()) {
        range.selectNodeContents(node);
        for (const r of range.getClientRects()) if (r.width && !tops.some(top => Math.abs(top - r.top) < r.height / 2)) tops.push(r.top);
      }
    return tops.length;
  };

  // Everything that decides how an element looks, but what is the same without effect, such as the colour of no border, is left out.
  const look = (s, map) => {
    const get = name => s.getPropertyValue(name), ink = get("color"), edge = (kind, side) => {
      const on = `${kind}${side && `-${side}`}`, style = get(`${on}-style`), width = get(`${on}-width`), colour = get(`${on}-color`);
      return style === "none" || style === "hidden" || width === "0px" ? "none" : `${width} ${style} ${colour === ink ? "currentcolor" : colour}`;
    };
    const painted = (kind, usual) => { const image = get(`${kind}-image`); return image === "none" ? image : here([image, ...Object.entries(usual).map(([part, value]) => [get(`${kind}-${part}`), value]).filter(([own, value]) => own !== value).map(([own]) => own)].join(" ")); };
    const special = {
      border: () => { const all = SIDES.map(side => edge("border", side)); return new Set(all).size === 1 ? all[0] : all.map((one, i) => `${SIDES[i]} ${one}`).join(", "); },
      outline: () => edge("outline", ""),
      "text-decoration": () => (get("text-decoration-line") === "none" ? "none" : ["line", "style", "thickness"].map(part => get(`text-decoration-${part}`)).join(" ") + (get("text-decoration-color") === ink ? "" : ` ${get("text-decoration-color")}`)),
      "aspect-ratio": () => get("aspect-ratio").replace(/^auto .*/, "auto"),  // The width and height a picture is given say it too.
      "background-image": () => painted("background", {size: "auto", position: "0% 0%", repeat: "repeat", clip: "border-box"}),
      "mask-image": () => painted("mask", {size: "auto", position: "0% 0%"}),
    };
    const written = name => { try { return map?.get(name)?.toString() ?? get(name); } catch { return get(name); } };
    const length = name =>
      name === "inset" ? (get("position") === "static" ? "" : shorthand(SIDES.map(written)))
        : name === "padding" || name === "margin" ? shorthand(SIDES.map(side => written(`${name}-${side}`))) : written(name);
    const value = [...names[0].map(name => (name === "line-height" ? written(name) : get(name))), ...names[1].map(name => special[name]?.() ?? get(name)), ...names[2].map(length)], key = value.join("\n");
    if (!kept.looks.has(key)) { kept.looks.set(key, kept.looks.size); looks.push(value); }
    return kept.looks.get(key);
  };

  const looks = [], kin = [], rows = [], box = r => [r.left, r.top, r.right, r.bottom], meet = (a, b) => (a && b ? [Math.max(a[0], b[0]), Math.max(a[1], b[1]), Math.min(a[2], b[2]), Math.min(a[3], b[3])] : a || b);
  const number = (el, part = "") => {
    let own = kept.numbers.get(el);
    if (!own) kept.numbers.set(el, (own = {}));
    return (own[part] ??= kept.count++);
  };
  const tell = (at, up, row, about) => {
    const text = JSON.stringify(row);
    if (first) kept.first.set(at, text);
    else if (kept.first.get(at) === text) return;
    if (!kept.known.has(at)) { kept.known.add(at); kin.push([at, up, ...about()]); }
    rows.push([at, ...row]);
  };
  // `held` is what an ancestor passes on: what cuts off its insides, and those of its own that are placed by hand; whether it stays put while the page scrolls; whether the reader scrolls it.
  (function read(el, up, held) {
    if (SKIP.includes(el.localName)) return;
    const s = getComputedStyle(el), r = el.getBoundingClientRect(), at = number(el), place = s.position, whole = el === root || el === document.body;
    const pin = held.pin || place === "fixed" || place === "sticky", away = place === "fixed" ? null : place === "absolute" ? held.placed : held.clip,
      insides = whole || (s.overflowX === "visible" && s.overflowY === "visible") ? away : meet(away, box(r)), left = away ? meet(away, box(r)) : box(r);
    const inSight = first || (r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth), shows = el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    if (inSight) {
      // Text kept for screen readers alone sits in a clipped box of a pixel or two.
      const see = !shows || r.width <= 2 && r.height <= 2 ? 0 : left[2] - left[0] > 0.5 && left[3] - left[1] > 0.5 && r.right + scrollX > 0 && r.bottom + scrollY > 0 ? 2 : 1,
        [x, y] = pin ? [0, 0] : held.inner ? [reader.scrollLeft + scrollX, reader.scrollTop + scrollY] : [scrollX, scrollY], said = words(el),
        where = [round(r.left + x), round(r.top + y), round(r.width), round(r.height)];
      tell(at, up, [see, pin ? 1 : 0, ...where, said && see && !drawn(el) ? lines(el) : 0, look(s, el.computedStyleMap()), said],
        () => [el.localName, el.id, el.getAttribute("data-testid") ?? el.getAttribute("data-test") ?? "", clean(el.getAttribute("class")), clean(el.getAttribute("aria-label") ?? el.getAttribute("alt") ?? el.getAttribute("title")),
          !!meant && !!el.closest(meant)]);
      if (shows && !drawn(el)) for (const part of ["::before", "::after"]) {
        const own = getComputedStyle(el, part), content = own.content;
        if (content !== "none" && content !== "normal" && own.display !== "none") tell(number(el, part), at, [see, pin ? 1 : 0, ...where, 0, look(own), cut(here(clean(content.replace(/^"([^]*)"$/, "$1"))))], () => [part, "", "", "", "", !!meant && !!el.closest(meant)]);
      }
    }
    if (drawn(el)) return;
    const own = { pin, clip: insides, placed: place !== "static" || s.transform !== "none" ? insides : held.placed, inner: held.inner || (el === reader && reader !== scroller) };
    if (el.shadowRoot) for (const kid of kids(el.shadowRoot)) read(kid, at, own);
    for (const kid of kids(el)) read(kid, at, own);
  })(root, -1, { pin: false, clip: null, placed: null, inner: false });
  return { names, looks, kin, rows, width: scroller.scrollWidth, height: Math.round(reader === scroller ? scroller.scrollHeight : reader.scrollHeight - reader.clientHeight + innerHeight), top: reader === scroller ? scrollY : reader.scrollTop,
    scale: visualViewport.scale }; // A phone shrinks a page that is wider than its screen.
}
