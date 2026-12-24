"""Find the pages of a web project: files whose place is their address, and the routes that markup or a list of objects declares."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterator
from pathlib import PurePosixPath
import re

from ..security import route_files as _route_files
from ..security import scanned_code as _scanned_code
from .way import Project, Way

# Files whose place is the address of a page, what the project has to use for that to hold, and whether a dot in a name parts folders.
PAGES = tuple((re.compile(files), re.compile(needs), dots) for files, needs, dots in (
    (r"(?:^|/)app/(?:(?P<path>.*)/)?page\.(?:[jt]sx?|mdx?)$", r"\"next\"|@next/", False),
    (r"(?:^|/)pages/(?P<path>(?!api/|_\w+\.).+?)\.(?:[jt]sx?|mdx?)$", r"\"next\"|@next/", False),
    (r"(?:^|/)pages/(?P<path>.+?)\.vue$", r"\"nuxt3?\"", False),
    (r"(?:^|/)src/routes/(?:(?P<path>.*)/)?\+page\.(?:svelte|md)$", r"", False),
    (r"(?:^|/)src/pages/(?P<path>.+?)\.(?:astro|mdx?)$", r"\"astro\"", False),
    (r"(?:^|/)app/routes/(?P<path>.+)\.[jt]sx$", r"@remix-run/|@react-router/", True),
    (r"(?:^|/)src/routes/(?P<path>.+)\.[jt]sx$", r"\"(?:@solidjs/|solid-)start\"", False),
    (r"(?:^|/)app/(?P<path>(?!_layout|\+)(?:[^/]+/)*(?!_layout|\+)[^/]+?)\.[jt]sx$", r"\"expo-router\"", False)))
NEXT = re.compile(r"^(?P<app>(?:.*/)?app)/(?:.*/)?page\.[jt]sx?$")
SHOWS = re.compile(r"\bexport\s+default\b|\bas\s+default\b|\bexport\s*\{\s*default\b|\bmodule\.exports\b")  # A file beside the pages that hands nothing out is none.
FLAT = re.compile(r"@react-router/fs-routes|\"@remix-run/(?:react|dev|node|serve)\"\s*:\s*\"[~^]?2(?![\s\S]*(?:v1-route-convention|remix-flat-routes))")  # Here a folder holds one page, `route.tsx` or `index.tsx`.
FOLDERS = re.compile(r"\bfrom\s*[\"'](?:@[\w.-]+/)?[\w.-]*routes[\w.-]*[\"']")  # A list that takes its pages from their folder, as `flatRoutes` and `autoRoutes` do.
# Remix's `_auth.tsx` stands around the pages below it and has no address; `+shared` and `login.server.tsx` only help others.
FRAME = re.compile(r"(?:^|[./])_(?!index\b)[^./]*(?:/route)?$|(?:^|[./])\+|\.(?:server|client)$")
ROUTERS = re.compile(r"react-router|vue-router|@angular/router|@solidjs/router")

TAG = re.compile(r"<(?P<close>/)?\w*Route\b")
TAG_END = re.compile(r"[{>]")
GIVEN = re.compile(r"(?<![\w-])path\s*=\s*(?P<value>[\"'`{])")
SHOWN = re.compile(r"(?<![\w-])(?:element|[cC]omponent|render|lazy)\s*=")
BELOW = re.compile(r"\s*(?:\{[^{}]*\}\s*)*<\w*Route\b")
KEY = re.compile(r"(?<![\w$.])(?:path|index)[\"']?\s*:")
ANSWERS = {"element", "Component", "component", "components", "lazy", "loadComponent", "loadChildren"}
ANSWERED = re.compile(rf"\b(?:{'|'.join(sorted(ANSWERS))})\s*[:(,}}]")
FILE_ROUTE = re.compile(r"\bcreate(?:Lazy)?FileRoute(?P<open>\()")


def pages(project: Project) -> Iterator[Way]:
    yield from _placed(project)
    yield from _listed(project)
    for name, text in project.sources.code.items():
        if PurePosixPath(name).suffix.lower() not in _route_files.JS:
            continue
        found = _elements if TAG.search(text) else None, _objects if KEY.search(text) and ANSWERED.search(text) and (ROUTERS.search(text) or ROUTERS.search(project.packages)) else None
        code = project.sources.read(name) if any(found) or FILE_ROUTE.search(text) else None
        for path, at in [*(one for finder in found if finder for one in finder(project, code)), *_files(project, name, code)] if code else ():
            yield Way("page", f"page {path}", name, code.line(at), code.block(at))


def _placed(project: Project) -> Iterator[Way]:
    """Pages whose file's place is their address."""
    sources = project.sources
    nexts = {found["app"] for name in project.names if (found := NEXT.match(name))}
    for name in project.names:
        for files, needs, dots in PAGES if name not in sources.tests else ():
            if not (found := files.search(name)) or not needs.search(project.above(name)):
                continue
            text = sources.code.get(name, "")
            if re.search(r"\.[jt]sx?$", name) and text and not SHOWS.search(text) or "expo" in needs.pattern and any(name.startswith(f"{app}/") for app in nexts):
                continue
            if dots and _beside(project, name, found):
                continue
            yield Way("page", f"page {_route_files.place_address(found['path'] or '', dots)}", name, 1, text[:_scanned_code.BODY_CHARS])
            break


def _beside(project: Project, name: str, found: re.Match[str]) -> bool:
    """Whether a file in `app/routes` is no page of its own: React Router's list says which are, it stands around other pages, as `orders.tsx` does
    around `orders._index.tsx`, or it only helps the page of its folder."""
    code, path, base = project.sources.code, found["path"], name[:found.end("path")]
    routes, own = base[:-len(path) - 1], base.removesuffix("/route")
    lists = code.get(f"{routes}.ts", code.get(f"{routes}.js"))
    if lists is not None and not FOLDERS.search(lists) or FRAME.search(path) or any(f"{own}._index{end}" in code for end in (".tsx", ".jsx", "/route.tsx", "/route.jsx")):
        return True
    if "/" in path and FLAT.search(lists or project.above(name)):
        return not re.fullmatch(r"[^/]+/(?:route|index)", path)
    return own == base and any(f"{base.rpartition('/')[0]}/route{end}" in code for end in (".tsx", ".jsx"))


def _listed(project: Project) -> Iterator[Way]:
    """The pages in React Router's own list. An index page stands inside the one that has its address."""
    code, listed = project.sources.code, project.sources.listed
    indexed = {path for places in listed.values() for how, path in places if how == "index"}
    for name, places in listed.items():
        for how, path in places:
            if name in code and SHOWS.search(code[name]) and (how == "index" or how == "route" and path not in indexed):
                yield Way("page", f"page {path}", name, 1, code[name][:_scanned_code.BODY_CHARS])


def _below(above: str, path: str) -> str:
    """The address of a page that stands inside another one."""
    return "/" + (path if path.startswith("/") else f"{above}/{path}").strip("/")


def _elements(project: Project, code: _scanned_code.Code) -> Iterator[tuple[str, int]]:
    """`<Route path="orders"><Route path="new" element={<New />} /></Route>`."""
    above: list[str] = []
    for tag in TAG.finditer(code.bare):
        if tag["close"]:
            del above[-1:]
            continue
        at = tag.end()
        while (step := TAG_END.search(code.bare, at)) and step[0] == "{":
            at = code.end(step.start()) + 1
        if not step:
            return
        flat = code.flat(tag.end(), step.start())
        own = above[-1] if above else ""
        given = GIVEN.search(flat)
        alone = code.bare[step.start() - 1] == "/"
        if given:
            start = tag.end() + given.start("value")
            end = code.end(start) if given["value"] == "{" else code.bare.find(given["value"], start + 1) + 1
            own = _below(own, project.known("".join(_scanned_code.addresses(code, start + (given["value"] == "{"), end, True)[:1])))
        if (given or re.search(r"(?<![\w-])index\b", flat)) and (alone or SHOWN.search(flat) or not BELOW.match(code.bare, step.end())):
            yield own or "/", tag.start()
        if not alone:
            above.append(own)


def _objects(project: Project, code: _scanned_code.Code) -> Iterator[tuple[str, int]]:
    """`{ path: "/orders", component: Orders, children: [{ path: "new", component: New }] }`."""
    outer: dict[int, int | None] = {}  # The bracket around each bracket.
    around: list[int] = []
    openings = sorted(code.closing)
    for opening in openings:
        while around and code.closing[around[-1]] < opening:
            around.pop()
        outer[opening] = around[-1] if around else None
        around.append(opening)

    def entries(opening: int) -> dict[str, tuple[int, int]]:
        if opening not in read:
            read[opening] = code.entries(opening)
        return read[opening]

    def address(opening: int | None) -> str:
        """The address of the route that this object is, below those that hold it."""
        if opening is None or code.bare[opening] != "{":
            return ""
        path = entries(opening).get("path")
        listed = outer[opening]
        holder = outer[listed] if listed is not None and code.bare[listed] == "[" else None
        inside = holder is not None and code.bare[holder] == "{" and "children" in entries(holder) and entries(holder)["children"][0] == listed
        above = address(holder) if inside else ""
        return _below(above, project.known("".join(_scanned_code.addresses(code, *path, True)[:1])) if path else "")

    read: dict[int, dict[str, tuple[int, int]]] = {}
    seen = set()
    for key in KEY.finditer(code.bare):
        number = bisect_left(openings, key.start()) - 1
        opening = openings[number] if number >= 0 else None
        while opening is not None and code.closing[opening] < key.start():
            opening = outer[opening]
        if opening is not None and opening not in seen and code.bare[opening] == "{" and entries(opening).keys() & ANSWERS:
            seen.add(opening)
            yield address(opening), opening


def _files(project: Project, name: str, code: _scanned_code.Code) -> Iterator[tuple[str, int]]:
    """TanStack's `createFileRoute("/orders")`; a page's lazy half is no page of its own, and neither is the frame around one."""
    stem, _, suffix = name.rpartition(".")
    if ".lazy." in name and name.replace(".lazy.", ".") in project.sources.code or any(f"{re.sub(r'[./]route$', '', stem)}{sign}index.{suffix}" in project.sources.code for sign in "./"):
        return
    for match in FILE_ROUTE.finditer(code.bare):
        for path in _scanned_code.addresses(code, *code.parts(match.start("open"))[0], True) if code.parts(match.start("open")) else ():
            yield _route_files.place_address(path, False), match.start()
