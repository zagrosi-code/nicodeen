"""A design's screens and states, as `design.json` lists them, and how to put a page into each."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any, NamedTuple

from . import browser as _browser
from . import storage

STEPS = ("click", "hover", "type", "press", "drag", "lift", "file", "wait", "scroll")
KEYS = {"Enter": 13, "Escape": 27, "Tab": 9, "Space": 32, "ArrowUp": 38, "ArrowDown": 40, "ArrowLeft": 37, "ArrowRight": 39}
HELD = {"Alt": 1, "Control": 2, "Meta": 4, "Shift": 8}  # Keys held while another is pressed, as in Meta+K.
SITUATION = {"open", "do", "at", "storage", "network", "offline", "dark", "still"}
# What data does to a screen sooner or later. A plan shows each, or says why it cannot happen there.
CERTAIN = ("empty", "loading", "error", "long")
# Runs before the page's own scripts: the clock the state needs, and what an earlier visit left behind.
BEFORE = """(now, storage) => {
  if (now) { const Real = Date, shift = now - Real.now();
    globalThis.Date = class Date extends Real { constructor(...given) { if (given.length) super(...given); else super(Real.now() + shift); } static now() { return Real.now() + shift; } }; }
  try { for (const [key, value] of Object.entries(storage)) if (localStorage.getItem(key) === null) localStorage.setItem(key, typeof value === "string" ? value : JSON.stringify(value)); } catch { /* A page without storage has no earlier visit. */ }
}"""
# The middle of the first visible match for a CSS selector, or for `text=` and words a control or any element shows. Of two with the same words a visitor
# means the one in sight: one that is see-through or inert, as in a step of a scene that is over, is taken only when nothing better turns up.
FIND = """async (target, stay) => {
  const words = target.startsWith("text=") ? target.slice(5).trim().toLowerCase() : null, there = el => el.checkVisibility({visibilityProperty: true}) && el.getBoundingClientRect().width;
  const clear = el => there(el) && el.checkVisibility({opacityProperty: true}) && !el.closest("[inert]");
  const said = el => (el.innerText || el.getAttribute("aria-label") || el.value || "").replace(/\\s+/g, " ").trim().toLowerCase();
  const inside = (scope, seen) => { if (words === null) return [...scope.querySelectorAll(target)].find(seen);
    const all = [...scope.querySelectorAll("a, button, summary, label, [role], input, select, textarea"), ...scope.querySelectorAll("*")].filter(el => seen(el) && said(el).includes(words));
    return all.find(el => said(el) === words) || all.sort((a, b) => said(a).length - said(b).length)[0]; };
  // What lies behind an open dialog is out of reach, so look in there first.
  const pick = late => { const open = [...document.querySelectorAll("dialog[open], [aria-modal=true]")].filter(there).at(-1);
    for (const scope of open ? [open, document.body] : [document.body]) { const best = inside(scope, clear), any = best || inside(scope, there); if (any) return best || late && any; } };
  for (let i = 0; i < 60; i++) { const el = pick(i > 9); if (el) { if (!stay) el.scrollIntoView({block: "center", behavior: "instant"}); await new Promise(done => setTimeout(done, 60)); const r = el.getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; } await new Promise(done => setTimeout(done, 50)); }
  return null;
}"""


class LostStep(ValueError):
    """A step whose target is not on the page: the page has changed since the plan was written, or is broken."""


class State(NamedTuple):
    screen: str
    name: str  # Empty for the screen as it opens.
    how: dict[str, Any]

    @property
    def label(self) -> str:
        return f"{self.screen} ({self.name})" if self.name else self.screen


class Plan(NamedTuple):
    missing: list[tuple[str, str]]  # A screen and a certain state it neither has nor explains.
    path: Path
    root: Path
    facts: list[Path]
    states: list[State]
    accept: list[dict[str, str]]


def _bad(path: Path, message: str) -> ValueError:
    return ValueError(f"{path}: {message}")


def _keys(text: str) -> tuple[str, int] | None:
    """A key and the sum of what is held with it, from `k`, `Enter` or `Meta+K`."""
    *held, key = [text] if len(text) == 1 else text.split("+")
    return (key, sum(HELD[name] for name in held)) if {*held} <= HELD.keys() and (key in KEYS or len(key) == 1) else None


def _situation(path: Path, label: str, how: Any, base: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(how, dict) or (extra := how.keys() - SITUATION - {"states"}):
        raise _bad(path, f"{label} may hold {', '.join(sorted(SITUATION))}" + (f", not {', '.join(sorted(extra))}" if isinstance(how, dict) else ""))
    how = {**base, **{key: value for key, value in how.items() if key != "states"}}
    if not isinstance(how.get("open"), str) or not how["open"]:
        raise _bad(path, f"{label} needs `open`: a page of the site, or an address")
    if "at" in how:
        try:
            datetime.fromisoformat(how["at"])
        except (TypeError, ValueError):
            raise _bad(path, f"{label} has an `at` that is not an ISO 8601 time") from None
    steps = how.get("do", [])
    if not isinstance(steps, list) or any(not isinstance(step, dict) or len(step) != 1 or next(iter(step)) not in STEPS for step in steps):
        raise _bad(path, f"each step of {label} is one of {', '.join(STEPS)}, such as {{\"click\": \"text=Save\"}}")
    if any("press" in step and not (isinstance(step["press"], str) and _keys(step["press"])) for step in steps):
        raise _bad(path, f"{label} presses one character or one of {', '.join(KEYS)}, after {', '.join(HELD)} and a + if they are held")
    for action in ("drag", "lift"):  # A lift is a drag that has not been let go.
        if any(action in step and not (isinstance(step[action], list) and len(step[action]) == 2) for step in steps):
            raise _bad(path, f"{label} drags from one place to another: {{\"{action}\": [\"#card\", \"#done\"]}}")
    for step in steps:
        if "file" in step:
            if not (isinstance(step["file"], list) and len(step["file"]) == 2 and all(isinstance(part, str) for part in step["file"])):
                raise _bad(path, f"{label} gives a field a file: {{\"file\": [\"#csv\", \"examples/till.csv\"]}}")
            step["file"] = [step["file"][0], str(storage.existing_path(path.parent / step["file"][1]))]
    if not isinstance(how.get("storage", {}), dict):
        raise _bad(path, f"{label} has a `storage` that is not an object")
    network = how.get("network", {})
    if not isinstance(network, dict) or not all(answer == "never" or type(answer) is int and 400 <= answer < 600
                                                or isinstance(answer, dict) and answer.keys() == {"json"} for answer in network.values()):
        raise _bad(path, f"{label} answers each `network` address with \"never\", an error status such as 500, or {{\"json\": …}}")
    return how


def load(raw: str) -> Plan:
    path = storage.existing_path(raw)
    data = storage.load_json(path)
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("screens"), dict) or not data["screens"]:
        raise _bad(path, "a design plan has `version` 1 and its `screens` by name")
    states, missing = [], []
    for screen, how in data["screens"].items():
        never = how.pop("never", {}) if isinstance(how, dict) else {}
        if not isinstance(never, dict) or not all(isinstance(why, str) and why.strip() for why in never.values()):
            raise _bad(path, f"`never` of “{screen}” gives a reason for each state that cannot happen")
        base = _situation(path, f"screen “{screen}”", how, {})
        states.append(State(screen, "", base))
        named = how.get("states", {})
        if not isinstance(named, dict):
            raise _bad(path, f"the states of “{screen}” go by name")
        missing += [(screen, name) for name in CERTAIN if name not in never and not any(name in given.lower() for given in named)]
        states += [State(screen, name, _situation(path, f"“{screen}” in state “{name}”", state, base)) for name, state in named.items()]
    accept = data.get("accept", [])
    if not isinstance(accept, list) or any(not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key].strip()
                                                                                for key in ("rule", "at", "why")) for item in accept):
        raise _bad(path, "each entry of `accept` names a `rule`, `at` which place, and `why`")
    if lost := {item["screen"] for item in accept if "screen" in item} - {name for state in states for name in (state.screen, state.label)}:
        raise _bad(path, f"`accept` names a screen it does not have: {', '.join(sorted(map(str, lost)))}")
    folder, root, facts = path.parent, data.get("root", "."), data.get("facts", [])
    if not isinstance(root, str) or not isinstance(facts, list) or not all(isinstance(name, str) for name in facts):
        raise _bad(path, "`root` is one folder and `facts` a list of files")
    served = storage.resolve_path(folder / root)
    if not any(served.is_relative_to(storage.resolve_path(home)) for home in (folder, ".")):
        raise _bad(path, f"`root` leads to {served}, outside this plan's folder and the one you work in")  # Pages could read all of it.
    return Plan(missing, path, served, [storage.existing_path(folder / name) for name in facts], states, accept)


def ready(page: _browser.Page, how: dict[str, Any]) -> None:
    """What a state needs before its page opens."""
    page.media(prefers_color_scheme="dark" if how.get("dark") else "light",
               prefers_reduced_motion="reduce" if how.get("still") else "no-preference")
    if "at" in how or how.get("storage"):
        now = datetime.fromisoformat(how["at"]).timestamp() * 1000 if "at" in how else None
        page.before(BEFORE, now, how.get("storage", {}))
    if how.get("network"):
        page.answer(how["network"])


def reach(page: _browser.Page, how: dict[str, Any]) -> None:
    """What a visitor does, or what goes wrong around them, once the page is open."""
    if how.get("offline"):
        page.call("Network.emulateNetworkConditions", {"offline": True, "latency": 0, "downloadThroughput": 0, "uploadThroughput": 0})
        page.frame()
    for step in how.get("do", []):
        (action, value), = step.items()
        if action == "wait" and isinstance(value, (int, float)):
            page.browser.listen(min(value, 60_000) / 1000)
            continue
        if action == "press":
            key, held = _keys(value)
            page.press(key, KEYS.get(key, ord(key[0].upper())), held)
        elif action == "file":
            page.call("DOM.enable")
            root = page.call("DOM.getDocument")["root"]["nodeId"]
            if not (field := page.call("DOM.querySelector", {"nodeId": root, "selector": value[0]})["nodeId"]):
                raise LostStep(f"Step {json.dumps(step, ensure_ascii=False)} found nothing on the page to act on.")
            page.call("DOM.setFileInputFiles", {"nodeId": field, "files": [value[1]]})
        elif action in ("drag", "lift"):
            places = [page.evaluate(FIND, value[0], False), page.evaluate(FIND, value[1], True)]
            if not all(places):
                raise LostStep(f"Step {json.dumps(step, ensure_ascii=False)} found nothing on the page to act on.")
            before, finger = page.capture(), page.evaluate("() => navigator.maxTouchPoints > 1")
            page.drag(*places, finger=finger, keep=action == "lift")
            page.browser.listen(0.35)
            if page.capture() == before:
                raise LostStep(f"Step {json.dumps(step, ensure_ascii=False)} moved nothing{' under a finger' if finger else ''}.")
        else:
            target, words = value if action == "type" and isinstance(value, list) and len(value) == 2 else (value, None)
            if not isinstance(target, str) or not (spot := page.evaluate(FIND, target, False)):
                raise LostStep(f"Step {json.dumps(step, ensure_ascii=False)} found nothing on the page to act on.")
            if action in ("click", "hover", "type"):
                page.point(spot["x"], spot["y"], click=action != "hover")
            if words is not None:  # In place of what the field held.
                page.evaluate("() => { document.activeElement?.select?.(); }")
                page.call("Input.insertText", {"text": str(words)})
        page.quiet(0)
        page.browser.listen(0.35)
