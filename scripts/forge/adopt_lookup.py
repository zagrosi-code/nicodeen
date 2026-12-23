"""Let `features lookup` find an area of an adopted codebase by its name, its requirements and its ways in."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import adopted as _adopted
from . import code_places as _places
from . import features as _features
from . import observed as _observed


def _keys(behavior: _observed.Behavior) -> set[str]:
    """What finds a requirement: its ID, and each of its ways in with and without the method."""
    named = [behavior.id, *behavior.ways, *(way.partition(" ")[2] for way in behavior.ways if " /" in way)]
    return {key for name in named if (key := _features._key(name))}


def _asked(product: _adopted.Product, area: _observed.Area, query: str) -> list[dict[str, Any]]:
    """The requirements that a query names, or all of the area."""
    states = _observed.states(area, _observed.load(area.folder), _places.Files(product.target), product.said)
    named = [own for own, behavior in area.behaviors.items() if _features._key(query) in _keys(behavior)]
    return [{"id": own, "title": area.behaviors[own].title, "state": states[own][0].state, "why": states[own][0].why,
             "says": product.said.get(own), "code": area.behaviors[own].code, "proof": area.behaviors[own].proof} for own in named or area.behaviors]


def join(target: Path, rows: list[dict[str, Any]], index: dict[str, list[dict[str, Any]]]) -> Callable[[dict[str, Any], str], dict[str, Any]]:
    """Add each area to the feature map's rows, or to the row that is about it. What the map names itself stays its own."""
    known, areas = set(index), {}
    for folder in _adopted.folders(target):
        product = _adopted.read(target, str(folder))
        for split, area in product.areas.items():
            where, name = (folder / split).relative_to(target).as_posix(), split[3:].replace("-", " ")
            row = next((row for row in rows if row.get("area") == where or "area" not in row and _features._key(row["name"]) == _features._key(name)), None)
            if row is None:
                rows.append(row := {"name": name, "entry": f"{where}/spec.md"})
            row["area"], areas[where] = where, (product, area)
            for key in {_features._key(name)}.union(*map(_keys, area.behaviors.values())) - known:
                index.setdefault(key, []).append(row)
    return lambda row, query: {"requirements": _asked(*areas[row["area"]], query)} if row.get("area") in areas else {}


def run(args: Any) -> int:
    return _features.run(args, join)
