"""Read the routes of Rust: Axum, Actix and Rocket."""

from __future__ import annotations

import re
from collections.abc import Iterator

from .addresses import addresses, join_address
from .caller_checks import Door
from .project_code import Sources
from .scanned_code import Code

# Axum's and Actix's calls, and the attributes of Actix and Rocket.
RUST_ROUTE = re.compile(r"(?:\.route(?:_service)?|\bweb::resource)(?P<open>\()")
RUST_VERB = re.compile(r"\b(?P<verb>get|post|put|patch|delete|any|to)(?:_service)?(?P<open>\()")
RUST_PREFIX = re.compile(r"\.nest(?P<nest>\()|\bweb::scope(?P<scope>\()")
RUST_ATTRIBUTE = re.compile(r"^[ \t]*#\[(?:\w+::)?(?P<verb>get|post|put|patch|delete|route)(?P<open>\()", re.MULTILINE)


RUST_OWN = re.compile(r"(?:^|(?<=[({\[,;]))[ \t]*(?P<verb>GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)[ \t]+(?P<open>\")_*\"", re.MULTILINE)
RUST_ENTRY = re.compile(r"\s*\w+\s*:(?!:)")


def rust_doors(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    text, bare = code.text, code.bare
    scopes = []
    for match in RUST_PREFIX.finditer(bare):  # `.nest("/api", …)` holds its routes, and those of `web::scope("/api")` follow it.
        opening = match.start("nest" if match["nest"] else "scope")
        links = [(match.start(), opening), *((at, opened) for _, at, opened in (() if match["nest"] else code.links(code.end(opening) + 1)))]
        if spans := code.parts(opening):
            prefix = "".join(addresses(code, *spans[0], True)[:1])
            scopes.append((match.start(), code.end(links[-1][1]), prefix))
            if (held := re.match(r"\w+", text[slice(*spans[-1])])) and (made := re.search(rf"\b(?:let\s+(?:mut\s+)?|fn\s+){held[0]}\b", bare)):
                scopes.append((made.start(), made.start() + len(code.block(made.start())), prefix))
    for match in RUST_ROUTE.finditer(bare):
        spans = code.parts(match.start("open"))
        if not spans or text[spans[0][0]] != '"':
            continue
        path = ""
        for prefix in (prefix for start, end, prefix in scopes if start < match.start() < end):
            path = join_address(path, prefix)
        path = join_address(path, text[slice(*spans[0])].strip('"'))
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
                yield Door(verb, path, name, sources.line(name, spans[0][0]), f"{text[found.start():close]}\n{behind.text}", behind.front, behind.missing, opening=found.start("open"))
    own = [match for match in RUST_OWN.finditer(bare) if text.startswith("/", match.end("open"))]
    for match, after in zip(own, [*own[1:], None]):  # A macro that the project made itself, `route!(POST "/orders", serve: create)`, names last what answers.
        said = code.block(match.start("verb"))[:after.start() - match.start("verb") if after else None]
        flat = code.flat(match.end(), match.start("verb") + len(said)).rstrip(" \t\n,;")
        at = match.end() + max(flat.rfind(",") + 1, flat.rfind("=>") + 2)
        behind = sources.follow(name, code, [(entry.end() if (entry := RUST_ENTRY.match(bare, at)) else at, match.end() + len(flat))])
        yield Door(match["verb"], text[match.end("open"):match.end() - 1], name, sources.line(name, match.start("verb")), f"{said}\n{behind.text}", behind.front, behind.missing)
    for match in RUST_ATTRIBUTE.finditer(bare):
        given = text[match.start("open"):code.end(match.start("open"))]
        if path := re.search(r"\"([^\"]*)\"", given):
            verbs = re.findall(r"method\s*=\s*\"(\w+)\"", given) or [match["verb"].upper().replace("ROUTE", "ALL")]
            yield Door("|".join(verbs), path[1], name, sources.line(name, match.start("open")), code.block(match.start()))
