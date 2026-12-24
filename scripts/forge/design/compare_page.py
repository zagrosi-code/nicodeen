"""Write the page that shows a person each changed screen before and now, with the places marked, and the same pictures for a pull request."""
from __future__ import annotations

import base64
from collections.abc import Callable
import json
from pathlib import Path
import shlex
from typing import Any

from . import browser as _browser
from . import compare_report as _report
from . import design as _design
from . import design_look as _look
from . import design_plan, page_script
from .compare_report import Look

PAGE, PAGE_SHA256 = "compare_page.html", "036f84b830a2d2d0db23596db4a5bf9ba48f2661870889513f3f96c99b14e730"
PLACES, PICTURED = 96, 8  # Places of all screens together that the page shows, and the most of one screen at one width.
PULLED = 6  # Screens that a pull request shows.
GONE, NEW = "Can no longer be opened", "New"
# Brings the page to one screen and gives the places of its pictures.
SHOW = """async index => { document.body.className = "bare"; go({screen: index, look: data.screens[index].first, shot: 0, view: "pair", whole: false, change: null});
  await Promise.all([...document.images].map(image => image.decode())); fit();
  return [...document.querySelectorAll(".frame")].map(frame => { const box = frame.getBoundingClientRect(); return [box.x, box.y + scrollY, box.width, box.height]; }); }"""


def pictured(looks: int) -> int:
    """How many places of a screen to picture, so that the page stays small enough to send."""
    return max(1, min(PICTURED, PLACES // max(looks, 1)))


def _picture(data: bytes) -> str:
    return f"data:image/webp;base64,{base64.b64encode(data).decode()}" if data else ""


def _shown(look: Look) -> dict[str, Any]:
    """One screen at one width, as the page takes it."""
    size, got, groups = _look.view(look.width), look.got, _report.grouped([look], "own")
    rows = {id(told): number for number, group in enumerate(groups) for _, told in group.found}
    return {"at": look.at, "width": size.width, "height": size.height, "dark": look.dark, "trouble": got.trouble, "then": _report.followed([look]),
            "rows": [{"element": group.element[0], "words": group.element[1], "meant": group.meant, "facts": group.what} for group in groups],
            "shots": [{"before": _picture(shot.before), "now": _picture(shot.now), "marks": [{"row": rows[id(got.changes[mark.change])], "before": mark.before, "now": mark.now}
                                                                                          for mark in shot.marks if id(got.changes[mark.change]) in rows]} for shot in got.shots]}


def _groups(data: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """The screens as a reader wants them: first those that nobody meant to change."""
    stray = {screen for change in data["changes"] if not change["meant"] for screen in change["screens"]}
    first, others = (("Not meant", [screen for screen in data["changed"] if screen in stray]), "Meant") if data["gate"] else (
        ("Outside the pages that were edited", list(data["through"])), "Edited") if data["own"] and data["through"] else (("Changed", data["changed"]), "")
    return [(title, screens) for title, screens in ((GONE, data["lost"]), first, (others, [screen for screen in data["changed"] if screen not in first[1]]), (NEW, data["new"])) if screens]


def _content(looks: list[Look], data: dict[str, Any]) -> dict[str, Any]:
    """What the page's script lays out."""
    title, more = _report.headline(data)
    screens, troubled = [], {row["screen"] for row in data["wrong"]}
    for group, names in _groups(data):
        for name in sorted(names, key=lambda name: name not in troubled):
            found = [look for look in looks if look.screen == name and look.got.state != "same"]
            shown = list(map(_shown, found))
            pictured = [number for number, one in enumerate(shown) if one["shots"]]
            # A person opens it at the width where something is wrong, or else at the widest one in the light.
            first = min(pictured or [0], key=lambda number: (not shown[number]["trouble"], found[number].dark, -found[number].width))
            screens.append({"name": name, "group": group, "why": found[0].got.why, "first": first, "looks": shown})
    return {"title": title, "lines": [f"Compared with {data['compared_with']}.", *more], "before": data["compared_with"].split(",")[0], "screens": screens, "rest": _report.rest(data),
            "wrong": [{"screen": row["screen"], "says": row["says"], "text": f"{row['screen']} {row['says']}{' ' + row['at'] if row['at'] else ''}"} for row in data["wrong"]]}


def _code(words: str) -> str:
    """Words of the page as code, so that none of them turns into a link, a picture or a call to someone."""
    longest = max((len(run) for run in "".join(letter if letter == "`" else " " for letter in words).split()), default=0)
    fence = "`" * (longest + 1)
    return f"{fence} {words} {fence}" if longest else f"`{words}`"


def _pulled(content: dict[str, Any], stems: list[str]) -> str:
    """The text for a pull request, which names the pictures beside it."""
    said = [f"**{content['title']}.** {' '.join(content['lines'])}"]
    said += [f"- Wrong now, and not before: {_code(row['text'])}" for row in content["wrong"]]
    for screen, stem in zip(content["screens"], stems):
        look = screen["looks"][screen["first"]]
        said += ["", f"{_code(screen['name'])} at {look['at']}", "", "| Before | Now |", "| --- | --- |", f"| ![{stem} before](./{stem}-before.png) | ![{stem} now](./{stem}-now.png) |", ""]
        said += [f"{number}. {_code(' '.join(filter(None, (row['element'], row['words']))))}: {', '.join(map(_code, row['facts']))}" for number, row in enumerate(look["rows"], 1)]
    left: dict[str, list[str]] = {}
    for screen in content["screens"][len(stems):]:
        left.setdefault(screen["group"] if screen["group"] in (GONE, NEW) else "Also changed", []).append(_code(screen["name"]))
    said += ["", *(f"{title}: {', '.join(names)}." for title, names in left.items())] if left else []
    return "\n".join(said) + "\n"


def write(out: Path, looks: list[Look], data: dict[str, Any], share: Callable[..., list[Any]]) -> list[str]:
    """Write the page and what a pull request needs into a folder, and say what is there."""
    content = _content(looks, data)
    page = out / "index.html"
    words = json.dumps(content, ensure_ascii=False).replace("<", "\\u003c")  # No word of a page can end the script that holds it.
    _design._save(page, page_script.read(PAGE, PAGE_SHA256).replace("{}</script>", f"{words}</script>", 1).encode())
    said = [f"For a person: {page}"]
    shown = [number for number, screen in enumerate(content["screens"]) if screen["looks"][screen["first"]]["shots"] and screen["looks"][screen["first"]]["shots"][0]["before"]][:PULLED]
    if not shown:
        return said
    content["screens"] = [content["screens"][number] for number in shown] + [screen for number, screen in enumerate(content["screens"]) if number not in shown]
    stems = _design._stems([screen["name"] for screen in content["screens"][:len(shown)]])

    def pictures(browser: _browser.Browser) -> list[Path]:
        view, files = browser.page(), []
        try:
            view.viewport(1440, 900)
            design_plan.ready(view, {"still": True})
            view.open(page.as_uri())
            for number, stem in zip(shown, stems):
                for side, box in zip(("before", "now"), view.evaluate(SHOW, number)):
                    files.append(out / f"{stem}-{side}.png")
                    _design._save(files[-1], view.capture(tuple(box), scale=2, small=True))
            return files
        finally:
            view.close()

    files = share([pictures])[0]
    text = out / "pull-request.md"
    _design._save(text, _pulled(content, stems).encode())
    return [*said, f"For a pull request: gh pr comment --body-file {shlex.quote(str(text))} {' '.join(f'--attach {shlex.quote(str(file))}' for file in files)}"]
