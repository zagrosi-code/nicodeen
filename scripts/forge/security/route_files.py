"""Which files of a project declare routes: those whose place is their address, and those that make a router."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from ..changes import changed_file as _changed_file
from ..changes import integrity as _integrity
from ..core import recognize_tests as _recognize_tests

JS = _integrity.JS_SUFFIXES

# The methods that a script's router has, by the names of its calls, and what makes such a router.
METHODS = {"get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "delete": "DELETE", "del": "DELETE", "all": "ALL", "any": "ALL", "ws": "WS"}
_MAKERS = (r"(?:new\s+)?(?:require\([\"'][\w@/.-]+[\"']\)(?:\.Router)?|(?:\w+\.)?Router|express|Hono|OpenAPIHono|[fF]astify|Elysia|Koa\w*|polka|(?:Auto|Itty)Router|createRouter|httpRouter"
           r"|restify\.createServer)\s*(?:<[^()]*>)?\(")
MAKER = re.compile(rf"{_MAKERS}|(?:new\s+)?(?:[hH]api|require\([\"'](?:@hapi/)?hapi[\"']\))\.[sS]erver\(")
MADE = re.compile(rf"(?:\b(?P<name>[\w$]+)\s*(?::[^=\n;]{{1,300}})?=\s*(?:await\s+)?)?(?<![\w$.]){_MAKERS}")

# A file whose place is its address: what it hands out that answers there, and what must stand in it. An empty name means the whole file.
VERBS = {verb: verb for verb in ("GET", "POST", "PUT", "PATCH", "DELETE")}
FILE_ROUTES = tuple((re.compile(place), prefix, answers, re.compile(needs)) for place, prefix, answers, needs in (
    (r"(?:^|/)app/(?:(?P<path>(?!_|.*/_).*)/)?route\.[jt]sx?$", "", VERBS, ""),
    (r"(?:^|/)app/(?:(?P<path>(?!_|.*/_).*)/)?page\.[jt]sx?$", "", {"default": "GET"}, r"\A(?![\s\S]*[\"']use client[\"'])[\s\S]*(?:\bdefault\s+async\b|\basync\s+function\s+[A-Z]|\b[A-Z]\w*\s*(?::[^=\n]+)?=\s*async\b)"),
    (r"(?:^|/)pages/(?P<path>api/.+?)\.[jt]sx?$", "", {"default": "ALL"}, ""), (r"(?:^|/)pages/(?P<path>(?!api/).+?)\.[jt]sx?$", "", {"getServerSideProps": "GET"}, ""),
    (r"(?:^|/)src/routes/(?:(?P<path>.*)/)?\+server\.[jt]s$", "", {**VERBS, "fallback": "ALL"}, ""),
    (r"(?:^|/)src/routes/(?:(?P<path>.*)/)?\+page\.server\.[jt]s$", "", {"actions": "ACTIONS", "load": "LOAD"}, ""),
    (r"(?:^|/)app/routes/(?P<path>.+)\.[jt]sx?$", "", {"loader": "LOADER", "action": "ACTION"}, ""),
    (r"(?:^|/)server/api/(?P<path>.+?)(?:\.(?P<verb>get|post|put|patch|delete))?\.[jt]s$", "/api", {"default": "ALL"}, r"\bexport\s+default\s+(?:async\b|function\b|(?:\([^()]*\)|\w+)\s*(?::[^={]+)?=>|[\w.]+\s*[(<])|[eE]ventHandler\s*[(<]"),
    (r"(?:^|/)server/routes/(?P<path>.+?)(?:\.(?P<verb>get|post|put|patch|delete))?\.[jt]s$", "", {"default": "ALL"}, r"[eE]ventHandler\b"),
    (r"(?:^|/)src/pages/(?P<path>.+)\.[jt]s$", "", {**VERBS, "ALL": "ALL"}, ""),
    (r"(?:^|/)src/pages/(?P<path>.+)\.astro$", "", {"": "GET"}, r"\A(?![\s\S]*\bgetStaticPaths\b)[\s\S]*\bAstro\.(?:request|cookies|locals|session|params)\b"),
    (r"(?:^|/)supabase/functions/(?P<path>[^_/][^/]*)/index\.ts$", "", {"": "ALL"}, r"\bserve\s*\(|\bexport\s+default\b"),
    (r"(?:^|/)netlify/(?:edge-)?functions/(?P<path>.+?)\.[cm]?[jt]s$", "/.netlify/functions", {"default": "ALL", "handler": "ALL"}, ""),
    (r"(?:^|/)functions/(?P<path>.+?)\.[jt]s$", "", {"onRequest": "ALL", **{f"onRequest{verb.title()}": verb for verb in VERBS}}, r"\bcontext\b"),
    (r"^(?:(?:apps|packages)/[^/]+/)?(?P<path>api/.+?)\.[cm]?[jt]s$", "", {"default": "ALL", **VERBS},
     r"\A(?![\s\S]*\bmodule\.exports\s*=\s*(?:async\s+)?(?:function\b\s*\w*\s*)?\(?\s*(?:app|router|server|fastify)\b)[\s\S]*\b(?:_?req|request|VercelRequest)\b")))
OWN_TEST = re.compile(r"[._](?:test|spec)s?\.\w+$|(?:^|/)__(?:tests|mocks)__/")
PYTHON_ROUTERS = re.compile(r"^[ \t]*(?:self\.)?(?P<name>\w+)\s*(?::[^=\n]+)?=\s*(?:\w+\.)*(?:\w*(?:Router|Blueprint)|FastAPI|Flask|Quart|Sanic|NinjaAPI|Namespace|namespace|RouteTableDef)(?P<open>\()", re.MULTILINE)
GO_GROUPS = ("Group", "Party", "PathPrefix")
_GO_GROUPED, _GO_NEW = "|".join(GO_GROUPS), "NewRouter|NewServeMux|NewMux|Default|New"
GO_MAKER = re.compile(rf"(?P<on>[\w.]+)\.(?:(?P<group>{_GO_GROUPED})|{_GO_NEW})(?P<open>\()")
GO_MADE = re.compile(rf"(?:^|[;{{])[ \t]*(?:(?:var|if)[ \t]+)?(?P<names>[\w.]++(?:[ \t]*,[ \t]*[\w.]++)++)[ \t]*:?=(?=[^\n;]*?\.(?:{_GO_GROUPED}|{_GO_NEW})\()"
                     rf"|\b(?P<name>\w+)\s*:?=\s*{GO_MAKER.pattern}"
                     r"|\b(?P<typed>\w+)\s+\*?(?:\w+\.(?:Router|RouterGroup)|chi\.Mux|gin\.\w*(?:Engine|Group|Router|Routes)|echo\.(?:Echo|Group)|http\.ServeMux|fiber\.App)\b"
                     r"|\b(?P<outer>\w+)(?:\.With\((?:[^{}()]|\([^{}()]*\))*\))*\.(?:Route|Group)(?P<inside>\()(?:[^{}()]|\([^{}()]*\))*?\bfunc\(\s*(?:(?P<inner>\w+)\s|\)\s*\{)", re.MULTILINE)
ROUTE_CALL = re.compile(r"\.\s*(?:get|post|put|patch|delete|GET|POST|PUT|PATCH|DELETE)\(\s*[\"'`]/")


def place_address(path: str, dots: bool) -> str:
    """The address that a file's place stands for, without the folders that only group files. With `dots`, as in Remix, a dot parts folders as well
    unless it stands in brackets, a folder's own page stands in `route`, and `users+` is the folder `users`."""
    parts = [re.sub(r"[\[\]]", "", part.removesuffix("+").removesuffix("_")) for part in re.split(r"[/.](?![^\[]*\])", path.removesuffix("/route"))] if dots else path.split("/")
    return "/" + "/".join(part for part in parts if part and not re.fullmatch(r"\(.*\)|@\w+|index|_\w*", part))


def is_addressed(name: str) -> bool:
    """Whether a file's place is its address, and it stands neither among tests nor in what a tool made."""
    for place, _, _, _ in FILE_ROUTES:
        if found := place.search(name):
            before = f"{name[:found.start()]}/x"
            return not (_recognize_tests.is_test_path(before) or _changed_file.GENERATED.search(before) or OWN_TEST.search(name) or "node_modules/" in name)
    return False


def makes_routes(name: str, text: str) -> bool:
    return bool({".py": PYTHON_ROUTERS, ".go": GO_MADE}.get(PurePosixPath(name).suffix, MADE).search(text) or "@Controller(" in text)
