"""Read the routes of Go: its own server, chi, gin, echo, fiber and their groups."""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator
from pathlib import PurePosixPath

from . import meanings as _meanings
from .addresses import addresses, join_address
from .caller_checks import Door
from .project_code import Sources
from .route_files import GO_MADE, VERBS
from .constants import block_around
from .scanned_code import Code, Scope, scope_at

# A method or `Handle` on a router, or on a group of one.
_GO_VERBS = {**{form(verb): verb for verb in VERBS for form in (str, str.title)}, "Any": "ALL", "All": "ALL"}
GO_DOORS = {**_GO_VERBS, **dict.fromkeys(("HandleFunc", "Handle", "HandlerFunc", "Handler", "Method", "MethodFunc", "Add", "Match"), "ALL")}
GO_ON = re.compile(rf"(?<![\w.)\]])(?P<on>[A-Za-z_]\w*(?:\.\w+)*?)(?=\s*\.\s*(?:{'|'.join(GO_DOORS)}|With|Group|Path|PathPrefix|Combo|Methods)\s*\()")
GO_ROUTERS = re.compile(r"^(?:r|e|g|api|v\d|app|mux|http|router|\w*(?:[rR]outer|[gG]roup|[mM]ux))$")
GO_METHOD = re.compile(r"^(?:\w+\.Method(\w+)|\"([A-Z]+)\")$")
GO_NAMED = re.compile(r"\"([A-Za-z]+)\"|\bMethod([A-Z][a-z]+)\b")
GO_ADDS = re.compile(r"labstack/echo|gofiber/fiber")  # Whose routers have an `Add(method, path, handler)`. A cache has one as well.
GO_WRITTEN = re.compile(r"([A-Z]+)[ \t]+(?=\S)")  # Go's own server: "DELETE /orders/{id}".


@functools.cache
def _held(sources: Sources, folder: str) -> frozenset[str]:
    """What the files of a package call their routers: `engine *gin.Engine` in a struct stands in one file, `s.engine.GET(…)` in another."""
    return frozenset(match["typed"] for file in sources.go.folders.get(folder, ()) if file in sources.code for match in GO_MADE.finditer(sources.code[file]) if match["typed"])


def _until(code: Code, at: int, end: int) -> int:
    """How far a name reaches that Go declares here: a parameter to the end of its function, `r := …` to that of its block, a field or a variable of the package everywhere."""
    opening = next(code.around(at), None)
    if opening is not None and code.bare[opening] == "(" and (body := re.compile(r"[^{}\n]*(?:interface\s*\{\}[^{}\n]*)?(?=\{)").match(code.bare, code.closing[opening])):
        return code.end(body.end())
    return block_around(code, at)[1] if re.match(r"\s*:=", code.bare[end:end + 20]) else len(code.bare)


def certain(code: Code, scope: Scope, word: str, at: int) -> bool:
    """Whether a router is for certain the one of a scope at a place. A member such as `s.admin` is where the same function has made it, and nothing else does."""
    if "." not in word:
        return scope.given == _meanings.place(code, word, at) >= 0
    begins, end = scope.given - len(word) + len(scope.name), scope.given + len(scope.name)
    given = re.findall(rf"\.\s*{scope.name}\s*(?:,[^=\n]*)?=(?!=)", code.bare)
    return code.bare[begins:end] == word and len(given) == 1 and [*code.around(at)][-1:] == [*code.around(begins)][-1:]


def go_scopes(code: Code) -> list[Scope]:
    """The routers and groups that a file makes or is given, each with the address it begins with there."""
    text, bare = code.text, code.bare
    scopes: list[Scope] = []
    for match in GO_MADE.finditer(bare):
        if match["typed"]:
            scopes.append(Scope(match.start(), _until(code, *match.span("typed")), match["typed"], on=match["typed"], made=False, given=match.start("typed")))
            continue
        opening, own = match.start("open") if match["open"] else match.start("inside"), match["name"] or match["inner"] or match["outer"]
        group, front = match["group"] or match["inside"], match["on"] or match["outer"]
        on = front.rpartition(".")[2]
        parent = scope_at(scopes, on, match.start())
        held = parent.asks if parent.asks and certain(code, parent, front, match.start()) else ""
        spans = code.parts(opening) if group else []
        path = "".join(addresses(code, *spans[0], bool(parent.end or GO_ROUTERS.match(on)))[:1]) if spans else ""
        # A group of routes: what its making asks holds for all of them, also behind the function that adds them, as in `m.Group("/orders", func() {…}, signedIn)`.
        asks = held + (text[match.start("on"):code.end(opening) + 1] if match["group"] else " ".join(text[slice(*span)] for span in spans if span[0] > match.end()))
        scopes.append(Scope(match.start(), _until(code, *match.span("name")) if match["open"] else code.end(opening), own, join_address(parent.prefix, path) if path else parent.prefix, asks,
                            (parent.on or on) if group else own, bool(parent.end and parent.made) if group else True,
                            match.start("name") if match["name"] else match.start("inner") if match["inner"] else _meanings.place(code, own, match.start())))
    return scopes


def go_doors(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    text, bare, scopes = code.text, code.bare, go_scopes(code)
    for match in GO_ON.finditer(bare):
        on = match["on"].rpartition(".")[2]
        scope = scope_at(scopes, on, match.start())
        known = bool(scope.end) or any(one.name == on for one in scopes)  # Another function of the file makes it and can hand it on under this name.
        if not known and not GO_ROUTERS.match(on) and on not in _held(sources, PurePosixPath(name).parent.as_posix()):
            continue
        links = [(link, at, opening, code.parts(opening)) for link, at, opening in code.links(match.end())]
        named = [verb or word for link, _, opening, _ in links if link == "Methods" for word, verb in GO_NAMED.findall(text, opening, code.end(opening))]
        path = next((one for link, _, _, spans in links if link in ("Path", "PathPrefix", "Combo") and spans for one in addresses(code, *spans[0], True)), None)
        asks, under = scope.asks if scope.asks and certain(code, scope, match["on"], match.start()) else "", scope.prefix
        for link, at, opening, spans in links:
            several = link == "Methods" and len(spans) > 1 and re.match(r"[\"`][/\"`]", text[spans[1][0]:])  # `m.Methods("GET, HEAD", "/orders", list)`
            if link not in GO_DOORS and not several or not spans:  # `g.Group("/user").Use(requireAdmin).POST("", create)` makes its group on the way.
                under = join_address(under, "".join(addresses(code, *spans[0], True)[:1])) if link == "Group" and spans else under
                asks += text[at:code.end(opening) + 1] if link in ("With", "Group", "Use", "Combo") else ""
                continue
            verbs = re.findall(r"[A-Z]+", text[slice(*spans[0])]) if several else [(found[1] or found[2]).upper() for start, end in spans[:1] if (found := GO_METHOD.match(text[start:end]))] or (
                [(word or verb).upper() for word, verb in GO_NAMED.findall(text, *spans[0])] if link == "Match" else [])
            if link == "Add" and not verbs and (len(spans) < 3 or not GO_ADDS.search(text) and not re.search(r"[mM]ethod", bare[slice(*spans[0])])):
                continue
            rest = spans[1:] if verbs or link in ("Handle", "Add", "Method", "MethodFunc") and len(spans) > 2 else spans  # `r.Handle(one.Method, one.Path, one.Handler)`
            found = [path] if path is not None else addresses(code, *rest[0], known) if len(rest) > 1 else []
            behind = sources.follow(name, code, rest if path is not None else (rest[2:] + rest[1:2] if "labstack/echo" in text else rest[1:]) or rest)  # Echo names what comes first last.
            for one in found:
                said = GO_WRITTEN.match(one)
                written, address = (said[1], one[said.end():]) if said else ("", one)
                call = "\n".join(filter(None, (asks, code.settled(at, code.end(opening) + 1, idle=behind.idle), behind.text)))
                for verb in [written] if written in VERBS else verbs or [verb.upper() for verb in named] or [GO_DOORS[link]]:
                    yield Door(verb, join_address(under, address), name, sources.line(name, rest[0][0]), call, behind.front, behind.missing, opening=opening)
