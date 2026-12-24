// Tells how each property of an element is written: by which rules, or by a script, and what both go by. Where that is as it was, a property that differs only follows something else.
// `design_seen.js` is given it and asks it about each element; compare_visit.py pins this file by its digest. `source` is the page as its server sent it, or nothing where nobody knows,
// `stale` the typeface files that are others now, and `looks` the properties that are asked for.
(source, stale, looks) => {
  const NAMED = [
      [/^(?:top|right|bottom|left|inset-.+)$/, "inset"], [/^(padding|margin)-.+$/, "$1"], [/^(min-|max-)?inline-size$/, "$1width"], [/^(min-|max-)?block-size$/, "$1height"], [/^border-.*radius$/, "border-radius"],
      [/^border-image-.+$/, "border-image"], [/^border-(?!collapse|spacing|radius|image).+$/, "border"], [/^outline-.+$/, "outline"], [/^background-(?!color|image).+$/, "background-image"], [/^(?:-webkit-)?mask-.+$/, "mask-image"],
      [/^(text-decoration|text-wrap|white-space|font-variant|column-rule)-.+$/, "$1"], [/^overflow-(?:x|y|inline|block)$/, "overflow"], [/^grid-(?:row|column)-(?:start|end)$/, "grid-area"],
    ],
    USED = /var\(\s*(--[^\s,)]+)/g,
    // What fits an element by its place among others, or by what it holds.
    PLACED = /:(?:nth-|only-|(?:first|last)-(?:child|of-type)|empty\b|has\()|[+~]/,
    // Rules that reach into a component or out of it, of which nobody can ask whether they fit.
    THROUGH = /:host|::slotted|::part/,
    // Properties without a name of their own here that no picture shows. Any other is told under `rest`.
    UNSEEN = /^(?:transition|animation|cursor|pointer-events|touch-action|will-change|scroll|overscroll|user-select|caret|view-t|timeline|page|break-|orphans|widows|print|isolation|contain|content-v|resize|overflow-(?:anchor|clip)|interpolate|interactivity|speak|text-size|-webkit-(?:tap|user|touch|app|text-size|print))/,
    // Which elements have a part that a rule may name, besides what comes before and after them.
    BEARS = [[/^marker$/, (el, s) => s.display.includes("list-item")], [/^first-(?:letter|line)$/, (el, s) => s.display !== "inline" && s.display !== "none"],
      [/^(?!selection|backdrop|target|highlight|spelling|grammar|cue|view|scroll|-webkit-scrollbar|-webkit-resizer)/, el => /^(?:input|textarea|select|option|button|progress|meter|details|video|audio)$/.test(el.localName)]],
    // Attributes by which a page gives its scripts what they go by.
    GIVEN = /^(?:data-|x-|v-|ng-|hx-|[:@[(])/,
    KEPT = new Set([...looks, "content", "visibility"]);
  const digest = text => { let sum = 0; for (let i = 0; i < text.length; i++) sum = (Math.imul(sum, 31) + text.charCodeAt(i)) | 0; return `${text.length} ${(sum >>> 0).toString(36)}`; },
    short = text => digest(text).split(" ")[1];
  const seen = new Map(), named = name => {
    if (!seen.has(name)) {
      const [from, to] = NAMED.find(([from]) => from.test(name)) ?? [], one = from ? name.replace(from, to) : name;
      seen.set(name, name.startsWith("--") || KEPT.has(one) ? one : UNSEEN.test(name) ? "" : "rest");
    }
    return seen.get(name);
  };
  const vars = text => [...text.matchAll(USED)].map(([, name]) => name);

  // ---- The page as it was sent, and what scripts put on its elements since.
  const every = home => [...home.querySelectorAll("*")].flatMap(el => (el.localName === "template" ? [el, ...every(el.content)] : [el]));
  let sent = [];
  try { sent = source ? every(new DOMParser().parseFromString(source, "text/html")) : []; } catch { /* A page may forbid that. */ }
  const values = style => [...style].map(name => [name, style.getPropertyValue(name) || open(style), style.getPropertyPriority(name)]);
  // A shorthand that goes by a custom property keeps its words to itself.
  const open = style => split(style.cssText, ";").filter(one => !one.startsWith("--") && one.includes("var(")).join(";");
  const inline = el => [...(el.hasAttribute("style") && el.style ? values(el.style) : []),
    ...(/^(?:svg|canvas|img|video|iframe)$/.test(el.localName) ? ["width", "height"].filter(name => el.hasAttribute(name)).map(name => [name, el.getAttribute(name), "attribute"]) : [])];
  const known = new Set(sent.flatMap(el => [...inline(el).map(one => one.join(":")), ...(el.localName === "svg" ? [el.innerHTML] : []), ...[...el.attributes].filter(({ name }) => GIVEN.test(name)).map(({ name, value }) => `${name}=${value}`)]));
  const worked = one => sent.length > 0 && !known.has(one.join(":"));

  // ---- The style sheets.
  function split(text, at = ",") { // Where no bracket holds it, and no quotes.
    const found = [""];
    let deep = 0, quote = "";
    for (let i = 0; i < text.length; i++) {
      const one = text[i];
      if (one === "\\") { found[found.length - 1] += one + (text[++i] ?? ""); continue; }
      if (quote) quote = one === quote ? "" : quote;
      else if (one === '"' || one === "'") quote = one;
      else deep += "([{".includes(one) ? 1 : ")]}".includes(one) ? -1 : 0;
      if (one === at && !deep && !quote) found.push("");
      else found[found.length - 1] += one;
    }
    return found.map(one => one.trim()).filter(Boolean);
  }
  const counts = media => !media?.mediaText || matchMedia(media.mediaText).matches;
  const sheets = home => [...home.styleSheets, ...home.adoptedStyleSheets].filter(one => !one.disabled && counts(one.media));
  const many = home => sheets(home).map(one => { try { return one.cssRules.length; } catch { return "-"; } }).join();
  const bare = name => name.trim().replace(/^["']|["']$/g, "");
  const face = style => {
    const get = name => style.getPropertyValue(name), [low, high = low] = (get("font-weight") || "400").replace("normal", "400").replace("bold", "700").split(" ").map(Number);
    const from = ["src", "size-adjust", "ascent-override", "descent-override", "line-gap-override", "unicode-range"].map(get).filter(Boolean).join(" ").replaceAll(location.origin, "").replace(/\?[^"')]*/g, "");
    return { name: bare(get("font-family")), low, high, slanted: /italic|oblique/.test(get("font-style")), from: stale.some(file => from.includes(`/${file.split("/").pop()}"`)) ? `${from} as it was` : from };
  };
  // Every rule that counts on this screen, in their order, with what it stands in: a layer, or a box whose size it asks for.
  const flat = home => {
    const found = { rules: [], closed: [], layers: [], frames: new Map(), faces: [] };
    const walk = (one, own, held) => {
      let rules;
      try { rules = [...one.cssRules]; } catch { found.closed.push(one.href); return; } // A sheet of another site is closed to us.
      for (const rule of rules) {
        const kind = rule.constructor.name;
        if (kind === "CSSStyleRule" || kind === "CSSNestedDeclarations") {
          const whom = !rule.selectorText || !own ? rule.selectorText || own : split(rule.selectorText).map(one => (one.includes("&") ? one : `& ${one}`).replaceAll("&", `:is(${own})`)).join();
          if (rule.style.length) found.rules.push({ whom, style: rule.style, held });
          if (rule.cssRules?.length) walk(rule, whom, held);
        } else if (kind === "CSSImportRule") { if (rule.styleSheet && counts(rule.media)) walk(rule.styleSheet, own, `${held} ${rule.layerName ?? ""}`); }
        else if (kind === "CSSMediaRule") { if (counts(rule.media)) walk(rule, own, held); }
        else if (kind === "CSSSupportsRule") { if (CSS.supports(rule.conditionText)) walk(rule, own, held); }
        else if (kind === "CSSKeyframesRule") found.frames.set(rule.name, { id: short(rule.cssText), looks: new Set([...rule.cssRules].flatMap(({ style }) => [...style].map(named))) });
        else if (kind === "CSSFontFaceRule") found.faces.push(face(rule.style));
        else if (kind === "CSSLayerStatementRule") found.layers.push(...rule.nameList);
        else if (rule.cssRules && kind !== "CSSPageRule" && kind !== "CSSStartingStyleRule") {
          if (kind === "CSSLayerBlockRule") found.layers.push(rule.name);
          walk(rule, own, `${held} ${[kind, rule.name, rule.containerName, rule.conditionText, rule.start, rule.end].filter(Boolean).join(" ")}`);
        }
      }
    };
    for (const one of sheets(home)) walk(one, "", "");
    return found;
  };
  // What the last part of a selector asks for, by which a rule is found that may fit: a class, an id or a tag.
  const key = whom => {
    let from = 0, deep = 0;
    for (let i = 0; i < whom.length; i++) {
      if (whom[i] === "\\") i++;
      else if ("([".includes(whom[i])) deep++;
      else if (")]".includes(whom[i])) deep--;
      else if (!deep && " >+~|".includes(whom[i])) from = i + 1;
    }
    const last = whom.slice(from).replace(/\([^]*\)|\[[^]*\]/g, ""), [, sort, name] = /([.#])((?:\\[^]|[^.#:\\])+)/.exec(last) ?? [];
    return sort ? sort + name.replace(/\\([0-9a-f]{1,6}) ?|\\([^])/gi, (_, code, one) => (code ? String.fromCodePoint(parseInt(code, 16)) : one)) : /^[a-z][\w-]*/i.exec(last)?.[0].toLowerCase() ?? "*";
  };
  const top = getComputedStyle(document.documentElement), atTop = new Map(), token = name => {
    if (!atTop.has(name)) atTop.set(name, top.getPropertyValue(name).trim());
    return atTop.get(name);
  };
  const homes = new Map(), sheet = home => {
    if (homes.has(home)) return homes.get(home);
    const { rules, closed, layers, frames, faces } = flat(home), found = { many: many(home), closed: closed.length ? short(closed.join()) : "", frames, faces, custom: [], through: [], parts: [], "": new Map(), "::before": new Map(), "::after": new Map(), placed: new Set() };
    rules.forEach(({ whom, style, held }, order) => {
      const said = new Map(), rest = [], all = values(style), text = style.cssText;
      for (const [name, value, weight] of all) {
        const one = named(name);
        if (one === "rest") rest.push(name);
        if (one) said.set(one, `${said.get(one) ?? ""}${name}:${value}${weight};`);
        if (name.startsWith("--")) found.custom.push([name, value]);
      }
      if (!said.size) return;
      const about = `${held}${held.includes("Layer") ? layers.join() : ""}`, gives = [...said].map(([look, words]) => { const used = [...new Set(vars(words))]; return { look, words, used }; });
      for (const one of split(whom)) {
        const [, who, own, old] = /^([^]*?)(?:::([a-z-]+)|:(before|after|first-letter|first-line))?$/.exec(one), part = own ?? old ?? "", plain = who.replace(/\\[^]/g, "x"), placed = PLACED.test(plain.replace(/\[[^\]]*\]/g, ""));
        const rule = { whom: !who || /[\s>+~]$/.test(who) ? `${who}*` : who, order, placed, rest, gives: gives.filter(({ look }) => placed || !look.startsWith("--"))
          .map(({ look, words, used }) => ({ look, used, id: `${placed ? ":" : ""}${short([about, plain.replace(/([.#])[\w-]+/g, "$1"), words, ...used.map(token)].join("|"))}` })) };
        if (placed) for (const { id } of rule.gives) found.placed.add(id);
        if (THROUGH.test(who)) { found.through.push(rule); continue; }
        if (part && !/^(?:before|after)$/.test(part)) {
          const [, bears] = BEARS.find(([name]) => name.test(part)) ?? [], shown = all.map(([name]) => name).filter(name => !name.startsWith("--") && !UNSEEN.test(name));
          if (bears && shown.length) found.parts.push({ ...rule, part: `::${part}`, bears, rest: shown, id: `${placed ? ":" : ""}${short([about, plain, text].join("|"))}` });
          continue;
        }
        const index = found[part && `::${part}`], last = key(rule.whom);
        index.has(last) ? index.get(last).push(rule) : index.set(last, [rule]);
      }
    });
    homes.set(home, found);
    return found;
  };
  const fits = (el, rule) => { try { return el.matches(rule.whom); } catch { return false; } };
  const fitting = (el, part) => {
    const home = sheet(el.getRootNode()), index = home[part], found = [];
    for (const last of new Set(["*", el.localName, `#${el.id}`, ...[...el.classList].map(name => `.${name}`)])) for (const rule of index.get(last) ?? []) if (fits(el, rule)) found.push(rule);
    found.sort((a, b) => a.order - b.order);
    for (const other of new Set([home, el.shadowRoot && sheet(el.shadowRoot), el.assignedSlot && sheet(el.assignedSlot.getRootNode()), el.part?.length && el.getRootNode().host && sheet(el.getRootNode().host.getRootNode())])) if (other) found.push(...other.through);
    return found;
  };

  // Custom properties whose value a script gives, or that go by one that does, with what is written of them.
  let made = new Map(), given = new Map(), run = new Map();
  const goes = el => { // What the page gives a script that works on this element.
    if (!el || el === document.body || el === document.documentElement) return "";
    if (!given.has(el)) given.set(el, short([...[...el.attributes].map(({ name, value }) => `${name}=${value}`).filter(one => known.has(one)), goes(el.parentElement ?? el.getRootNode().host)].join()));
    return given.get(el);
  };
  const ways = [], count = new Map();
  return {
    digest, ways,
    // The rules that fit by the place of an element among others.
    get placed() { return [...homes.values()].flatMap(home => [...home.placed]); },
    // The same for two pages that name the same scripts and hold the same, and what only these can read: a custom property that no rule uses. Two versions may lie at two addresses,
    // and a server adds a number to the address of a file that is another one after each build.
    scripts() {
      const { custom } = sheet(document), used = new Set(custom.flatMap(([, value]) => vars(value)));
      for (const part of ["", "::before", "::after"]) for (const rules of sheet(document)[part].values()) for (const { gives } of rules) for (const one of gives) one.used.forEach(name => used.add(name));
      return digest([...sent.filter(el => el.localName === "script" && !/ld\+json|map|rules|template|text\/(?!javascript)/.test(el.type)).map(el => (el.hasAttribute("src") ? `"${el.getAttribute("src")}"` : el.text)), ...custom.filter(([name]) => !used.has(name)).map(String)].join("\n")
        .replaceAll(location.host, "").replace(/(["'][^"'\s?]*)\?[tv]=[\w.-]+(?=\\?["'&])/g, "$1"));
    },
    // Before each reading, for scripts may have put more on the page.
    begin() {
      for (const [home, { many: before }] of homes) if (many(home) !== before) homes.delete(home);
      const { custom } = sheet(document), says = name => short(custom.filter(([one]) => one === name).join());
      made = new Map([...document.querySelectorAll("[style*='--']")].flatMap(el => inline(el).filter(one => one[0].startsWith("--") && worked(one)).map(([name]) => [name, says(name)]))), given = new Map(), run = new Map();
      for (let more = made.size > 0; more;) {
        more = false;
        for (const [name, value] of custom) if (!made.has(name) && vars(value).some(one => made.has(one))) { made.set(name, says(name)); more = true; }
      }
      for (const { effect, constructor } of document.getAnimations()) if (effect?.target && !/^CSS/.test(constructor.name)) run.set(effect.target, [...(run.get(effect.target) ?? []), ...effect.getKeyframes().flatMap(Object.keys)]);
    },
    // The number of the way in which an element, or what comes before or after it, is written: for each property the rules in one, those that fit it by its place, the custom properties
    // that have another value here than at the top of the page, and a star where a script put it. What a script has a hand in stands with what the page gives it.
    // Beside it stands what rules say of the element that has no name here, a line each.
    how(el, s, part = "") {
      const home = sheet(el.getRootNode()), found = new Map(), said = new Map(), rest = new Map(), put = (look, kind, id) => {
        if (!found.has(look)) found.set(look, { plain: [], other: new Set() });
        kind ? found.get(look).other.add(id) : found.get(look).plain.push(id);
      };
      const goesBy = name => {
        if (!said.has(name)) said.set(name, made.has(name) ? `${name}~!${goes(el)}.${made.get(name)}` : (value => (value === token(name) ? "" : `${name}~${short(value)}`))(s.getPropertyValue(name).trim()));
        return said.get(name);
      };
      for (const { gives, placed, rest: others } of fitting(el, part)) {
        for (const { look, used, id } of gives) {
          put(look, placed, id);
          for (const name of used) if (goesBy(name)) put(look, true, goesBy(name));
        }
        for (const name of others) rest.set(name, s.getPropertyValue(name));
      }
      if (!part) for (const one of home.parts) if (one.bears(el, s) && fits(el, one)) {
        const own = getComputedStyle(el, one.part);
        put("rest", one.placed, one.id);
        for (const name of one.rest) rest.set(`${one.part} ${name}`, own.getPropertyValue(name));
      }
      if (!part) for (const one of inline(el)) {
        const look = named(one[0]);
        if (!look || look.startsWith("--")) continue;
        if (look === "rest") rest.set(one[0], s.getPropertyValue(one[0]));
        worked(one) ? put(look, true, `*${goes(el)}`) : put(look, false, short(one.join(":")));
        for (const name of vars(one[1])) if (goesBy(name)) put(look, true, goesBy(name));
      }
      if (!part && sent.length && (el.localName === "canvas" || (el.localName === "svg" && !known.has(el.innerHTML)))) put("picture", true, `*${goes(el)}`);
      for (const name of (one => (one === "none" ? [] : one.split(", ")))(s.getPropertyValue("animation-name"))) {
        const { id, looks: moved } = home.frames.get(name) ?? sheet(document).frames.get(name) ?? { id: name, looks: [] };
        for (const look of moved) if (look) put(look, false, short([id, ...["timeline", "range-start", "range-end", "direction", "iteration-count", "timing-function"].map(one => s.getPropertyValue(`animation-${one}`))].join()));
      }
      if (!part) for (const name of run.get(el) ?? []) { const look = named(name.replace(/[A-Z]/g, one => `-${one.toLowerCase()}`)); if (look) put(look, true, `*${goes(el)}`); }
      const way = [...found].map(([look, { plain, other }]) => [look, [plain.length ? short([home.closed, ...plain].join()) : "", ...other].join(" ")]), text = JSON.stringify(way);
      if (!count.has(text)) { count.set(text, count.size); ways.push(way); }
      return [count.get(text), [...rest].map(([name, value]) => `${name}: ${value}`).sort().join("\n")];
    },
    // The typefaces of an element with the files they come from.
    family(s) {
      const value = s.getPropertyValue("font-family"), weight = Number(s.getPropertyValue("font-weight")), slanted = s.getPropertyValue("font-style") !== "normal", { faces } = sheet(document);
      return split(value).map(one => {
        const all = faces.filter(face => face.name === bare(one)), near = all.filter(face => face.low <= weight && weight <= face.high && face.slanted === slanted);
        const from = [...new Set((near.length ? near : all).map(face => face.from))].join(" ");
        return `${one}${from && ` ${from.length > 160 ? `${from.slice(0, 120)}… ${digest(from)}` : from}`}`;
      }).join(", ");
    },
  };
}
