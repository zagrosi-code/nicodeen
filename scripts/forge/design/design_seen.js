// Lists what a page shows, so that two versions of it can be compared. compare_visit.py runs it and pins this file by its digest.
// The first call in a page gives every element. Later ones give those in sight that are new or no longer as they were then. `wrote` is what `design_wrote.js` holds, and `source` and `stale`
// are what that asks for. `base` is what the site's address has after its host. A call for the `opening` of a page, before anybody scrolls it, does not count as the first.
(wrote, source = "", stale = [], meant = [], base = "", opening = false) => {
  const INHERITED =
      "color font-family font-size font-weight font-style font-stretch font-variant font-feature-settings font-variation-settings line-height letter-spacing word-spacing " +
      "text-transform text-align text-indent text-shadow text-wrap text-underline-offset white-space word-break overflow-wrap hyphens list-style-type list-style-position list-style-image " +
      "border-collapse border-spacing direction writing-mode tab-size color-scheme accent-color",
    OWN =
      "background-color background-image border border-radius outline box-shadow opacity filter backdrop-filter mix-blend-mode clip-path mask-image rotate scale " +
      "text-decoration text-overflow object-fit object-position display position float flex-direction flex-wrap flex-grow flex-shrink order justify-content align-items align-content " +
      "justify-items align-self justify-self grid-auto-flow grid-area overflow z-index box-sizing vertical-align aspect-ratio column-count column-width column-rule column-span clear zoom appearance " +
      "table-layout border-image -webkit-line-clamp shape-outside picture ink rows cols title options rest",
    // As they are written, for a share of the page or `auto` says more than the pixels it comes to.
    WRITTEN = "transform translate padding margin inset width height min-width min-height max-width max-height flex-basis row-gap column-gap grid-template-columns grid-template-rows",
    SIDES = ["top", "right", "bottom", "left"],
    SKIP = ["script", "style", "noscript", "template", "link", "meta", "title", "base", "br", "wbr", "source", "track", "param", "map", "head"],
    DRAWN = ["img", "svg", "canvas", "video", "iframe", "object", "embed", "input", "select", "textarea", "meter", "progress"],
    INK = "fill stroke stroke-width stroke-linecap stroke-linejoin fill-opacity stroke-opacity stop-color stop-opacity font-size font-family font-weight".split(" "),
    SHAPE = "stroke-dasharray stroke-dashoffset opacity fill-rule display visibility transform text-anchor filter clip-path mask offset-distance d x y width height cx cy r rx ry".split(" "),
    LENT = ["filter", "backdrop-filter", "clip-path", "mask-image"],  // What an element may take from a definition elsewhere on the page.
    MUTE = /^(class|id|style|role|focusable|tabindex|(data|aria|xmlns)\b.*)$/;
  const names = [INHERITED, OWN, WRITTEN].map(list => list.split(" "));
  // What earlier calls found stays with the page, in the world this runs in.
  const kept = (globalThis.nicodeenSeen ??= { numbers: new WeakMap(), count: 0, from: new Map(), looks: new Map(), first: null, known: new Set(), wrote: wrote(source, stale, names.flat()), told: 0 }),
    first = !kept.first, { digest } = kept.wrote;
  if (first) kept.first = new Map();
  kept.wrote.begin();
  const root = document.documentElement,
    scroller = document.scrollingElement ?? root, // A page of the old kind may name none.
    READER = [document.body, ...document.querySelectorAll("body *")]
      .filter(el => el && el.scrollHeight > el.clientHeight + 2 && /auto|scroll/.test(getComputedStyle(el).overflowY) && el.clientHeight > innerHeight * 0.5 && el.clientWidth > innerWidth * 0.4)
      .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0],
    reader = scroller.scrollHeight > innerHeight + 2 || !READER ? scroller : READER;
  // A form hands out its fields by their names, even one called `children`.
  const children = Object.getOwnPropertyDescriptor(Element.prototype, "children").get,
    kids = e => [...(e instanceof Element ? children.call(e) : e.children)];
  const clean = text => String(text ?? "").replace(/\s+/g, " ").trim(),
    fits = el => meant.reduce((bits, one, index) => el.closest(one) ? bits + 2 ** index : bits, 0);
  const cut = text => (text.length <= 600 ? text : `${text.slice(0, 600)}… ${digest(location.port ? text.replaceAll(location.host, "") : text)}`);
  const here = address => String(address ?? "").replaceAll(location.origin + base, "").replaceAll(location.origin, "").replace(/blob:[^"') ]*/g, "blob:"); // Two versions may lie at two addresses.
  const round = value => Math.round(value * 100) / 100;
  const shorthand = ([t, r, b, l]) => (r === l ? (t === b ? (t === r ? t : `${t} ${r}`) : `${t} ${r} ${b}`) : `${t} ${r} ${b} ${l}`);
  const drawn = el => DRAWN.includes(el.localName);
  const typed = el => {
    if (el.type === "password") return "•".repeat(el.value.length);
    if (["checkbox", "radio"].includes(el.type)) return el.checked ? "✓" : "";
    if (el.localName === "select") return [...el.selectedOptions].map(one => one.label).join(", ");
    return ["range", "color", "file", "hidden"].includes(el.type) ? "" : el.value || el.placeholder;
  };
  // Where somebody has words go on in the next line is part of them.
  const text = el => clean([...el.childNodes].map(node => (node.nodeType === 3 ? node.data : node.localName === "br" && getComputedStyle(node).display !== "none" ? " ↵ " : " ")).join("")).replace(/^(?:↵ ?)+|(?: ?↵)+$/g, "");
  const words = el =>
    cut(["input", "select", "textarea"].includes(el.localName) ? clean(typed(el))
      : el.localName === "svg" ? clean([...el.querySelectorAll("text")].map(one => one.textContent).join(" "))
        : drawn(el) ? clean(here(el.currentSrc || el.src || el.data)) : text(el));
  // What an element draws by its own account: the parts of a drawing with their ink, but not what they take from the text around it, or the size of a picture before anything stretches it.
  // A part that holds a piece of page is read as one.
  const address = part => part.getAttribute("href") ?? part.getAttribute("xlink:href") ?? "", whole = href => { try { return here(new URL(href, document.baseURI)); } catch { return href; } };
  const parts = (el, known = new Set([el])) => [...el.querySelectorAll("*")].filter(part => !part.closest("foreignObject")).flatMap(part => {
    const other = part.localName === "use" && document.getElementById(address(part).replace("#", ""));
    return other && !known.has(other) ? [part, ...parts(other, known.add(other))] : [part];
  });
  // A part's shape, and its ink with whatever else a rule gives it. What it takes from a definition, such as a gradient, goes to the set of what was `lent`.
  const strokes = (part, around, lent) => {
    const s = getComputedStyle(part), given = [s.color, ...INK.slice(-3).map(name => around.getPropertyValue(name))], shape = [part.localName], ink = [];
    for (const name of [...INK, ...SHAPE]) {
      const value = s.getPropertyValue(name);
      (INK.includes(name) || !(part.hasAttribute(name) || part.style?.getPropertyValue(name)) ? ink : shape).push(given.includes(value) ? "" : value.replace(/url\((?:"#(.*?)")?.*?\)/g, (_, id) => { if (id) lent.add(id); return "url"; }));
    }
    // An id is another one after the next build, and what lies behind it is among the parts.
    for (const { name, value } of part.attributes) if (!MUTE.test(name) && !INK.includes(name)) shape.push(`${name}=${name.endsWith("href") ? value.replace(/^#.*|^[^#]*(?=#)/, "") : value}`);
    if (part.localName !== "use" && address(part)[0] === "#") lent.add(address(part).slice(1));
    return [shape.join(), ink.join()];
  };
  // How the definitions look that were `lent`, with those that these take something from, but for what an element holds itself.
  const borrowed = (lent, around, el) => {
    const found = [];
    for (const id of lent) { const one = document.getElementById(id); if (one && !el?.contains(one)) for (const part of [one, ...parts(one)]) found.push(strokes(part, around, lent)); }
    return found;
  };
  // Whether a part is put away for now. What others draw with is never in sight itself.
  const away = (part, el) => {
    if (part.closest("defs, symbol, clipPath, mask, marker, pattern, linearGradient, radialGradient, filter")) return false;
    if (getComputedStyle(part).visibility !== "visible") return true;
    for (let one = part; one && one !== el; one = one.parentElement) if (getComputedStyle(one).display === "none") return true;
    return false;
  };
  const picture = (el, lent) => {
    if (el?.localName === "svg") {
      const every = parts(el), all = every.length > 4000 ? every : every.filter(part => !away(part, el)), around = getComputedStyle(el), files = all.filter(part => ["image", "feImage", "use"].includes(part.localName)).map(address).filter(href => !/^(#|data:|$)/.test(href));
      const drawn = all.length > 4000 ? [[el.innerHTML, ""]] : all.map(part => strokes(part, around, lent)).concat(borrowed(lent, around, el));
      return [[digest([el.getAttribute("viewBox"), el.getAttribute("preserveAspectRatio"), ...drawn.map(([shape]) => shape)].join("\n")), ...new Set(files.map(whole))].join(" "), digest([...new Set(drawn.map(([, ink]) => ink))].sort().join("\n"))];
    }
    const [w, h] = { img: [el?.naturalWidth, el?.naturalHeight], video: [el?.videoWidth, el?.videoHeight], canvas: [el?.width, el?.height] }[el?.localName] ?? [];
    return [[...(w === undefined ? [] : [`${w} × ${h}`]), ...(lent.size ? [digest(borrowed(lent, getComputedStyle(root)).join("\n"))] : [])].join(" "), ""];
  };
  // On how many lines an element's own words stand, where along them, and how far down in its box.
  const lines = (el, box) => {
    const range = document.createRange(), tops = [], along = [], down = [];
    for (const node of el.childNodes)
      if (node.nodeType === 3 && node.data.trim()) {
        range.selectNodeContents(node);
        for (const r of range.getClientRects()) if (r.width) {
          if (!tops.some(top => Math.abs(top - r.top) < r.height / 2)) tops.push(r.top);
          along.push(Math.round((r.left - box.left) * 10), Math.round(r.width * 10));
          down.push(Math.round((r.top - box.top) * 10));
        }
      }
    return [tops.length, digest(along.join()), digest(down.join())];
  };

  // Everything that decides how an element looks, but what is the same without effect, such as the colour of no border, is left out.
  const look = (s, rest, map, el) => {
    const get = name => s.getPropertyValue(name), ink = get("color"), edge = (kind, side) => {
      const on = `${kind}${side && `-${side}`}`, style = get(`${on}-style`), width = get(`${on}-width`), colour = get(`${on}-color`);
      return style === "none" || style === "hidden" || width === "0px" ? "none" : `${width} ${style} ${colour === ink ? "currentcolor" : colour}${kind === "outline" && get("outline-offset") !== "0px" ? ` ${get("outline-offset")} away` : ""}`;
    };
    const painted = (kind, usual) => { const image = get(`${kind}-image`); return image === "none" ? image : here([image, ...Object.entries(usual).map(([part, value]) => [get(`${kind}-${part}`), value]).filter(([own, value]) => own !== value).map(([own]) => own)].join(" ")); };
    const shown = picture(el, new Set([...LENT.map(get).join(" ").matchAll(/url\("#(.*?)"\)/g)].map(([, id]) => id))), special = {
      border: () => { const all = SIDES.map(side => edge("border", side)); return new Set(all).size === 1 ? all[0] : all.map((one, i) => `${SIDES[i]} ${one}`).join(", "); },
      outline: () => edge("outline", ""), "column-rule": () => edge("column-rule", ""),
      "text-decoration": () => (get("text-decoration-line") === "none" ? "none" : ["line", "style", "thickness"].map(part => get(`text-decoration-${part}`)).join(" ") + (get("text-decoration-color") === ink ? "" : ` ${get("text-decoration-color")}`)),
      "aspect-ratio": () => get("aspect-ratio").replace(/^auto .*/, "auto"),  // The width and height a picture is given say it too.
      "background-image": () => painted("background", {size: "auto", position: "0% 0%", repeat: "repeat", clip: "border-box", attachment: "scroll"}),
      "mask-image": () => painted("mask", {size: "auto", position: "0% 0%"}),
      "font-family": () => kept.wrote.family(s),
      picture: () => shown[0], ink: () => shown[1], rest: () => rest,
      rows: () => String(el?.localName === "textarea" ? el.rows : el?.localName === "select" ? el.size : ""),
      cols: () => String(el?.localName === "textarea" ? el.cols : el?.localName === "input" ? el.size : ""),
      title: () => (el === root ? clean(document.title) : ""),
      options: () => (el?.localName === "select" ? cut([...el.options].map(one => clean(one.label)).join(", ")) : ""),
    };
    // What comes before or after an element gives away only what its lengths come to, and how far it is moved without a unit.
    const written = name => {
      let value;
      try { value = map?.get(name)?.toString(); } catch { /* A length that cannot be written down as it is. */ }
      return value ?? get(name).replace(/^(matrix\((?:[^,]+, ){4})([^,]+), ([^)]+)\)$/, "$1$2px, $3px)");
    };
    const length = name =>
      name === "inset" ? (get("position") === "static" ? "" : shorthand(SIDES.map(written)))
        : name === "padding" || name === "margin" ? shorthand(SIDES.map(side => written(`${name}-${side}`))) : written(name);
    const value = [...names[0].map(name => (name === "line-height" ? written(name) : special[name]?.() ?? get(name))), ...names[1].map(name => special[name]?.() ?? get(name)), ...names[2].map(length)], key = value.join("\n");
    if (!kept.looks.has(key)) { kept.looks.set(key, kept.looks.size); looks.push(value); }
    return kept.looks.get(key);
  };

  const looks = [], kin = [], rows = [], box = r => [r.left, r.top, r.right, r.bottom], meet = (a, b) => (a && b ? [Math.max(a[0], b[0]), Math.max(a[1], b[1]), Math.min(a[2], b[2]), Math.min(a[3], b[3])] : a || b);
  const number = (el, part = "") => {
    let own = kept.numbers.get(el);
    if (!own) kept.numbers.set(el, (own = {}));
    if (own[part] === undefined) kept.from.set((own[part] = kept.count++), el);
    return own[part];
  };
  const tell = (at, up, row, about) => {
    const text = JSON.stringify(row);
    if (first) kept.first.set(at, { text, row });
    else if (kept.first.get(at)?.text === text) return;
    if (!kept.known.has(at)) { kept.known.add(at); kin.push([at, up, ...about()]); }
    rows.push([at, ...row]);
  };
  // Whether a reader who goes by how an element was first would look for it on this screen.
  const stood = ([see, pin, , y, , high]) => { const top = pin ? y : y - scrollY - (reader === scroller ? 0 : reader.scrollTop); return see && top < innerHeight && top + high > 0; };
  // What an animation without an end hides at its start, where it is held, such as words that take turns, is on the page all the same.
  const asleep = new Set(document.getAnimations().filter(one => one.playState === "paused" && one.effect?.getComputedTiming().endTime === Infinity).map(one => one.effect.target));
  // `held` is what an ancestor passes on: what cuts off its insides, and those of its own that are placed by hand; whether it stays put while the page scrolls; whether the reader scrolls it;
  // whether it can be seen, and whether such an animation hides it.
  (function read(el, up, held) {
    if (SKIP.includes(el.localName)) return;
    const s = getComputedStyle(el), r = el.getBoundingClientRect(), at = number(el), place = s.position, whole = el === root || el === document.body;
    const pin = held.pin || place === "fixed" || place === "sticky", away = place === "fixed" ? null : place === "absolute" ? held.placed : held.clip,
      insides = whole || (s.overflowX === "visible" && s.overflowY === "visible") ? away : meet(away, box(r)), left = away ? meet(away, box(r)) : box(r);
    // What was there at first and has no place any more was put away.
    const inSight = first || (r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth) || !r.width && !r.height && kept.first.get(at)?.row[0], shows = el.checkVisibility({ opacityProperty: true, visibilityProperty: true }),
      waits = held.waits || (held.shows && asleep.has(el)), [x, y] = pin ? [0, 0] : held.inner ? [reader.scrollLeft + scrollX, reader.scrollTop + scrollY] : [scrollX, scrollY], corner = [round(r.left + x), round(r.top + y)];
    if (inSight) {
      // Text kept for screen readers alone sits in a clipped box of a pixel or two.
      const see = !shows || r.width <= 2 && r.height <= 2 ? Number(waits && el.checkVisibility({ visibilityProperty: true }))
          : left[2] - left[0] > 0.5 && left[3] - left[1] > 0.5 && r.right + scrollX > 0 && r.bottom + scrollY > 0 ? 2 : 1,
        said = words(el), where = [...corner, round(r.width), round(r.height)], [way, rest] = kept.wrote.how(el, s);
      tell(at, up, [see, pin ? 1 : 0, ...where, ...(said && see && !drawn(el) ? lines(el, r) : [0, "", ""]), look(s, rest, el.computedStyleMap(), el), said, way],
        () => [el.localName, el.getAttribute("id") ?? "", el.getAttribute("data-testid") ?? el.getAttribute("data-test") ?? "", clean(el.getAttribute("class")), clean(el.getAttribute("aria-label") ?? el.getAttribute("alt") ?? el.getAttribute("title")),
          fits(el)]);
      if (shows && !drawn(el)) for (const part of ["::before", "::after"]) {
        const own = getComputedStyle(el, part), content = own.content;
        if (content === "none" || content === "normal" || own.display === "none") continue;
        const [way, rest] = kept.wrote.how(el, own, part);
        tell(number(el, part), at, [see, pin ? 1 : 0, ...where, 0, "", "", look(own, rest), cut(here(clean(content.replace(/^"([^]*)"$/, "$1")))), way], () => [part, "", "", "", "", fits(el)]);
      }
    } else for (const one of Object.values(kept.numbers.get(el))) {  // A scene that was pinned scrolls away in the end, and others slide out at the side.
      const { row } = kept.first.get(one) ?? {};
      if (row && stood(row)) rows.push([one, 3, pin ? 1 : 0, ...corner, ...row.slice(4)]);
    }
    const own = { pin, clip: insides, placed: place !== "static" || s.transform !== "none" ? insides : held.placed, inner: held.inner || (el === reader && reader !== scroller), shows, waits };
    if (drawn(el)) { for (const piece of el.localName === "svg" ? el.querySelectorAll("foreignObject") : []) if (piece.parentNode.closest("svg") === el) read(piece, at, own); return; }
    if (el.shadowRoot) for (const kid of kids(el.shadowRoot)) read(kid, at, own);
    for (const kid of kids(el)) read(kid, at, own);
  })(root, -1, { pin: false, clip: null, placed: null, inner: false, shows: true, waits: false });
  // What was there at first and went since is told where a reader would look for it.
  if (!first) for (const [at, { row }] of kept.first) if (!kept.from.get(at).isConnected && stood(row)) rows.push([at, 0, ...row.slice(1)]);
  if (opening) kept.first = null;
  const { ways, placed } = kept.wrote;
  return { names, looks, kin, rows, ways: ways.slice(kept.told, (kept.told = ways.length)), placed, scripts: first ? kept.wrote.scripts() : "", width: scroller.scrollWidth, height: Math.round(reader === scroller ? scroller.scrollHeight : reader.scrollHeight - reader.clientHeight + innerHeight), top: reader === scroller ? scrollY : reader.scrollTop,
    screen: innerHeight, scale: visualViewport.scale }; // A phone shrinks a page that is wider than its screen.
}
