"""Read the routes of Go: its own server, chi, gin, echo, fiber and their groups."""

from __future__ import annotations

import re
from collections.abc import Iterator

from .addresses import addresses, join_address
from .caller_checks import Door
from .project_code import Sources
from .route_files import GO_MADE, VERBS
from .scanned_code import Code, Scope, scope_at

# A method or `Handle` on a router, or on a group of one.
_GO_VERBS = {**{form(verb): verb for verb in VERBS for form in (str, str.title)}, "Any": "ALL", "All": "ALL"}
GO_DOORS = {**_GO_VERBS, **dict.fromkeys(("HandleFunc", "Handle", "HandlerFunc", "Handler", "Method", "MethodFunc", "Add", "Match"), "ALL")}
GO_ON = re.compile(rf"(?<![\w.)\]])(?P<on>[A-Za-z_]\w*(?:\.\w+)*?)(?=\s*\.\s*(?:{'|'.join(GO_DOORS)}|With|Group|Path|PathPrefix|Combo|Methods)\s*\()")
GO_ROUTERS = re.compile(r"^(?:r|e|g|api|v\d|app|mux|http|router|\w*(?:[rR]outer|[gG]roup|[mM]ux))$")
GO_METHOD = re.compile(r"^(?:http\.Method(\w+)|\"([A-Z]+)\")$")


def go_scopes(code: Code) -> list[Scope]:
    """The routers and groups that a file makes or is given, each with the address it begins with there."""
    text, bare = code.text, code.bare
    scopes: list[Scope] = []
    for match in GO_MADE.finditer(bare):
        if match["typed"]:
            scopes.append(Scope(match.start(), len(bare), match["typed"]))
            continue
        opening = match.start("open") if match["open"] else match.start("inside")
        parent = scope_at(scopes, (match["on"] or match["outer"]).rpartition(".")[2], match.start())
        spans = code.parts(opening) if match["group"] or match["inside"] else []
        own = addresses(code, *spans[0], False) if spans else []
        end = len(bare) if match["open"] else code.end(opening)
        # A group of routes: what its making asks holds for all of them, also behind the function that adds them, as in `m.Group("/orders", func() {…}, signedIn)`.
        asks = parent.asks + (text[match.start("on"):code.end(opening) + 1] if match["group"] else " ".join(text[slice(*span)] for span in spans if span[0] > match.end()))
        scopes.append(Scope(match.start(), end, match["name"] or match["inner"] or match["outer"], join_address(parent.prefix, own[0]) if own else parent.prefix, asks))
    return scopes


def go_doors(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    text, bare, scopes = code.text, code.bare, go_scopes(code)
    for match in GO_ON.finditer(bare):
        on = match["on"].rpartition(".")[2]
        scope = scope_at(scopes, on, match.start())
        if not scope.end and not GO_ROUTERS.match(on):
            continue
        links = [(link, at, opening, code.parts(opening)) for link, at, opening in code.links(match.end())]
        named = [verb for link, _, opening, _ in links if link == "Methods" for verb in re.findall(r"\b(?:Method)?([A-Z][A-Za-z]{2,5})\b", text[opening:code.end(opening)].replace("http.", ""))]
        path = next((one for link, _, _, spans in links if link in ("Path", "PathPrefix", "Combo") and spans for one in addresses(code, *spans[0], True)), None)
        asks, under = scope.asks, scope.prefix
        for link, at, opening, spans in links:
            several = link == "Methods" and len(spans) > 1 and re.match(r"[\"`][/\"`]", text[spans[1][0]:])  # `m.Methods("GET, HEAD", "/orders", list)`
            if link not in GO_DOORS and not several or not spans:  # `g.Group("/user").Use(requireAdmin).POST("", create)` makes its group on the way.
                under = join_address(under, "".join(addresses(code, *spans[0], True)[:1])) if link == "Group" and spans else under
                asks += text[at:code.end(opening) + 1] if link in ("With", "Group", "Use", "Combo") else ""
                continue
            verbs = re.findall(r"[A-Z]+", text[slice(*spans[0])]) if several else [(found[1] or found[2]).upper() for start, end in spans[:1] if (found := GO_METHOD.match(text[start:end]))] or (
                [(word or name).upper() for word, name in re.findall(r"\"([A-Z]+)\"|\bMethod([A-Z][a-z]+)\b", text[slice(*spans[0])])] if link == "Match" else [])
            rest = spans[1:] if verbs else spans
            found = [path] if path is not None else addresses(code, *rest[0], bool(scope.end)) if len(rest) > 1 else []
            behind = sources.follow(name, code, (rest[2:] + rest[1:2] if "labstack/echo" in text else rest[1:]) or rest)  # Echo names what comes first last.
            for one in found:
                written, _, address = one.rpartition(" ")  # Go's own server: "DELETE /orders/{id}".
                call = "\n".join(filter(None, (asks, text[at:code.end(opening) + 1], behind.text)))
                for verb in [written] if written in VERBS else verbs or [verb.upper() for verb in named] or [GO_DOORS[link]]:
                    yield Door(verb, join_address(under, address), name, sources.line(name, rest[0][0]), call, behind.front, behind.missing, opening=opening)
