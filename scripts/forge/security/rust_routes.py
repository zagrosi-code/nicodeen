"""Read the routes of Rust: Axum, Actix and Rocket."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import replace

from .addresses import addresses, join_address
from .caller_checks import Door
from .project_code import Sources
from .scanned_code import Code

# Axum's and Actix's calls, and the attributes of Actix and Rocket.
RUST_ROUTE = re.compile(r"(?:\.route(?:_service)?|\bweb::resource)(?P<open>\()")
RUST_VERB = re.compile(r"\b(?P<verb>get|post|put|patch|delete|any|to)(?:_service)?(?P<open>\()")
RUST_FIRST = re.compile(r"(?:\w+::)*(?:get|post|put|patch|delete|any)(?:_service)?\(")  # `.route(ORDERS, get(list))`
RUST_PREFIX = re.compile(r"\.nest(?P<nest>\()|\bweb::scope(?P<scope>\()")
RUST_ATTRIBUTE = re.compile(r"^[ \t]*#\[(?:\w+::)?(?P<verb>get|post|put|patch|delete|route)(?P<open>\()", re.MULTILINE)


RUST_HUNG = re.compile(r"(?:\w+::)*(?P<own>\w+)\b(?!\s*::)")
RUST_OWN = re.compile(r"(?:^|(?<=[({\[,;]))[ \t]*(?P<verb>GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)[ \t]+(?P<open>\")_*\"", re.MULTILINE)
RUST_ENTRY = re.compile(r"\s*\w+\s*:(?!:)")


def rust_scopes(code: Code) -> dict[tuple[int, int], list[str]]:
    """The parts of a file whose routes hang under an address there, each with those addresses, the outermost part first."""
    bare, found = code.bare, defaultdict(list)
    for match in RUST_PREFIX.finditer(bare):  # `.nest("/api", …)` holds its routes, and those of `web::scope("/api")` follow it.
        opening = match.start("nest" if match["nest"] else "scope")
        links = [(match.start(), opening), *((at, opened) for _, at, opened in (() if match["nest"] else code.links(code.end(opening) + 1)))]
        if spans := code.parts(opening):
            prefix = "".join(addresses(code, *spans[0], True)[:1])
            found[match.start(), code.end(links[-1][1])].append(prefix)
            if (held := RUST_HUNG.match(bare, *spans[-1])) and (made := re.search(rf"\b(?:let\s+(?:mut\s+)?|fn\s+){held[0]}\b", bare) if "::" not in held[0] else None):
                found[made.start(), made.start() + len(code.block(made.start()))].append(prefix)
    return dict(sorted(found.items(), key=lambda part: part[0][0] - part[0][1]))


def rust_doors(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    text, bare, scopes = code.text, code.bare, rust_scopes(code)
    for match in RUST_ROUTE.finditer(bare):
        spans = code.parts(match.start("open"))
        own = "".join(addresses(code, *spans[0], True)[:1]) if spans else ""
        if not spans or text[spans[0][0]] != '"' and not (RUST_FIRST.match(bare, *spans[1]) if len(spans) > 1 else own.startswith("/")):
            continue
        paths = [""]
        for some in (some for (start, end), some in scopes.items() if start < match.start() < end):
            paths = [join_address(path, prefix) for path in paths for prefix in dict.fromkeys(some)]
        paths = [join_address(path, own) for path in paths]
        # `web::resource("/x")` names its handlers in the calls that follow it.
        for start, end in spans[1:2] or [(at, code.end(opening) + 1) for link, at, opening in code.links(code.end(match.start("open")) + 1) if link in ("to", "route")]:
            at, verb = start, "ALL"
            while found := RUST_VERB.search(bare, at, end):
                at = close = code.end(found.start("open")) + 1
                verb = verb if found["verb"] == "to" else found["verb"].upper().replace("ANY", "ALL")
                given = code.parts(found.start("open"))
                if not given:
                    continue  # `web::delete().to(handler)`
                behind = sources.follow(name, code, given)
                yield from (Door(verb, path, name, sources.line(name, spans[0][0]), f"{code.settled(found.start(), close, idle=behind.idle)}\n{behind.text}", behind.front, behind.missing, opening=found.start("open")) for path in paths)
    own = [match for match in RUST_OWN.finditer(bare) if text.startswith("/", match.end("open"))]
    for match, after in zip(own, [*own[1:], None]):  # A macro that the project made itself, `route!(POST "/orders", serve: create)`, names last what answers.
        opening = next(code.around(match.start("verb")), len(bare))
        within, macro = code.end(opening), re.search(r"(\w+)!\s*\Z", bare[max(0, opening - 80):opening])
        said = text[match.start("verb"):min(within, after.start()) if after else within]
        flat = code.flat(match.end(), match.start("verb") + len(said)).rstrip(" \t\n,;")
        if not flat:
            continue  # `log!(GET "/orders")` names nothing that answers.
        at = match.end() + max(flat.rfind(",") + 1, flat.rfind("=>") + 2)
        told = flat[:max(flat.rfind(","), flat.rfind("=>"), 0)].strip(" \t\n,")
        behind = sources.follow(name, code, [(entry.end() if (entry := RUST_ENTRY.match(bare, at)) else at, match.end() + len(flat))])
        door = Door(match["verb"], text[match.end("open"):match.end() - 1], name, sources.line(name, match.start("verb")), f"{said}\n{behind.text}", behind.front, behind.missing)
        yield replace(door, missing=f"{macro[1]}!") if told and macro and not (door.check or door.missing) else door  # Only the macro knows what `scopes: ORDERS_WRITE` asks for.
    for match in RUST_ATTRIBUTE.finditer(bare):
        given = text[match.start("open"):code.end(match.start("open"))]
        if path := re.search(r"\"([^\"]*)\"", given):
            verbs = re.findall(r"method\s*=\s*\"(\w+)\"", given) or [match["verb"].upper().replace("ROUTE", "ALL")]
            yield Door("|".join(verbs), path[1], name, sources.line(name, match.start("open")), code.block(match.start()))
