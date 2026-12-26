"""Tell what Go's `http.Handler` can do to the address of a request, as a router of Go is one: a function can wrap it, and a type can stand for it."""

from __future__ import annotations

import re

from ..security import go_names as _go_names
from ..security import meanings as _meanings
from ..security import scanned_code as _scanned_code

CHANGED = re.compile(r"\.\s*(?:URL|Path|RawPath|RequestURI)\s*=(?!=)")
PLACES = re.compile(r"\bStripPrefix\s*(?P<strips>\()|\.\s*(?:Mount|Handle|HandleFunc|Route|Group|PathPrefix)\s*\(")  # What hangs up a handler.
INSIDE = re.compile(r"\bfunc[ \t]*\([^{};\n]*\Z")  # What stands in front of a function that has no name.
RETURNED = re.compile(r"\breturn\b[ \t]*(?P<what>func\b|[\w.]*)")


def returned(code: _scanned_code.Code, opening: int) -> list[re.Match[str]]:
    """What a function gives back whose body opens here, without what the functions in it do."""
    return [match for match in RETURNED.finditer(code.bare, opening, code.end(opening)) if not any(INSIDE.search(code.bare, opening, one) for one in code.around(match.start()) if one > opening)]


def wraps(code: _scanned_code.Code, at: int, number: int) -> bool:
    """Whether the function written here gives the handler back that it takes at this place, with each request as it came, whatever it does before:
    `func logging(next http.Handler) http.Handler { return http.HandlerFunc(func(…) { …; next.ServeHTTP(w, r) }) }`."""
    head = _go_names.FUNCTION.match(code.bare, at)
    spans = code.parts(head.start("open")) if head else []
    if number >= len(spans) or not (own := re.compile(r"(\w+)(?:\s+http\.Handler)?\s*\Z").match(code.bare, *spans[number])):
        return False
    close = code.end(head.start("open"))
    opening = code.bare.find("{", close)
    if code.bare[close + 1:opening].strip() != "http.Handler" or CHANGED.search(code.bare, opening, code.end(opening)) or PLACES.search(code.bare, opening, code.end(opening)):
        return False
    uses = [one for one in code.words.get(own[1], ()) if opening < one < code.end(opening)]
    asked = [one for one in uses if code.bare.startswith(".ServeHTTP(", one + len(own[1]))]
    given = returned(code, opening)
    return bool(uses) and {one["what"] for one in given} <= {own[1], "http.HandlerFunc"} and len(uses) == len(asked) + sum(one["what"] == own[1] for one in given) and len(_meanings.near(code, own[1], uses[0])) == 1
