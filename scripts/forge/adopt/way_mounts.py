"""Find under which address a program hangs each of its routers, so that a route shows the address that a caller uses.

`app.use("/shop", shop)` in one file says where the routes of another begin. `Mounts` follows such calls from a route up to
the program's top: in JavaScript and Python by the names that a file imports, in Go and Rust by the functions that are given
a router or make one. A router that something has to hang up, and for which no such call was found, `unhung` names."""

from __future__ import annotations

from collections import defaultdict
import functools
from pathlib import PurePosixPath
import re
import sys
from typing import NamedTuple

from ..security import addresses as _addresses
from ..security import go_routes as _go_routes
from ..security import project_code as _project_code
from ..security import python_routes as _python_routes
from ..security import route_files as _route_files
from ..security import rust_routes as _rust_routes
from ..security import scanned_code as _scanned_code
from ..security import script_routes as _script_routes
from ..security.caller_checks import Door
from .way import Project

SCRIPT = re.compile(r"\.\s*(?P<how>use|route|register|group)\s*(?P<open>\()")
PYTHON = re.compile(r"\.\s*(?P<how>include_router|register_blueprint|add_router|add_subapp|mount)\s*(?P<open>\()|\b(?P<table>(?:re_)?path|url|Mount)\s*(?P<opened>\()")
RUST = re.compile(r"\.\s*(?P<how>nest|merge|configure|service|mount)\s*(?P<open>\()|\bweb::scope\s*(?P<scope>\()")
USED = {".py": re.compile(r"\binclude|\bregister_blueprint\b|\badd_router\b|\badd_subapp\b|\bmount\(|\bMount\(|\.urls\b"), ".rs": re.compile(r"\.\s*(?:nest|merge|configure|service|mount)\s*\("),
        **dict.fromkeys(_route_files.JS, SCRIPT)}
REQUIRED = re.compile(r"(?:await\s+)?(?:require|import)\(\s*[\"'`](?P<path>[^\"'`$\n]+)[\"'`]\s*\)(?:\s*\.\s*(?P<name>[\w$]+))?")
NAMED = re.compile(r"(?:await\s+)?(?:new\s+)?(?P<word>[A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*)(?![\w$])(?!\s*=>)")
PREFIXED = re.compile(r"(?:url_)?prefix\s*=(?!=)\s*")
KEYWORD = re.compile(r"(\w+)\s*=(?!=)\s*")
INCLUDE = re.compile(r"(?:\w+\.)*include\s*(\()")
URLS = re.compile(r"(?:self\.)?(?P<word>\w+(?:\.\w+)*?)\.(?:get_)?urls\b")
PY_ROUTER = re.compile(r"^[ \t]*(?:self\.)?(?P<name>\w+)\s*(?::[^=\n]{1,80})?=\s*(?:\w+\.)*(?P<maker>\w*(?:Router|Blueprint|API|Flask|Quart|Sanic|Starlette|Application|RouteTableDef))(?P<open>\()", re.MULTILINE)
GO_FUNCTION = re.compile(r"^func\s+(?:\([^)\n]*\)\s*)?(?P<name>\w+)\s*\((?P<takes>[^{}]*?)\)[^{}\n]*\{", re.MULTILINE)
GO_CALL = re.compile(r"(?<![\w.])(?P<word>[A-Za-z_]\w*(?:\.\w+)*)\s*(?P<open>\()")
GO_GROUP = re.compile(r"(?P<on>\w+(?:\.\w+)*?)(?:\.(?:Group|PathPrefix|Party)\s*(?P<open>\()|\s*$)")
GO_KEPT = re.compile(r"\b(?P<name>\w+)\s*:?=\s*func\(\s*\)\s*(?P<open>\{)")  # `addLines := func() {`
GO_HANDED = re.compile(r"[(,]\s*\w+\.Group(?P<open>\()\s*\"[^\"\n]*\"\s*\)\s*[,)]")
RUST_NAME = re.compile(r"(?:self\.)?(?:\w+::)*\w+(?![\w!:])")
EXPRESS = re.compile(r"\b(?:express|koa|koa-router|@koa/router)\b")


class Hung(NamedTuple):
    """One call that hangs routes under an address: those of a router, those in a part of a file or all of a file."""
    near: str  # The file of the call,
    at: int  # and where in it that is.
    path: str
    router: str | None = None
    start: int = 0
    end: int = sys.maxsize
    shown: bool = False  # Whether the door finder has put this address in front already,
    inline: bool = False  # and whether it does so at any depth.
    replaces: bool = False  # Flask lets go of the address that a blueprint begins with.
    stood: str = ""  # What the door finder put in front as the routes stand below it, which `path` holds as well.


class Part(NamedTuple):
    """The routes that a call hangs up."""
    file: str
    router: str | None = None
    start: int = 0
    end: int = sys.maxsize


def under(prefix: str, path: str) -> str:
    """An address below another, with the slash at its end that the project writes."""
    return f"{prefix.rstrip('/')}/{path.strip('/')}{'/' if path.endswith('/') else ''}" if path.strip("/") else prefix or "/"


class Mounts:
    """Where every router of a project hangs."""

    def __init__(self, project: Project) -> None:
        self.project, self.sources = project, project.sources
        self.hung: dict[str, list[Hung]] = defaultdict(list)
        self.lost: set[str] = set()  # Files that hang up what was not found,
        self.handed: list[tuple[str, Part | None]] = []  # and those that hand a group of routes to a function.
        self.takers: dict[str, list[tuple[Part, list[str]]]] = defaultdict(list)  # Go's functions that are given a router, with the names of what they take.
        self._routers: dict[str, set[str]] = {}
        readers = {".py": self._python, ".rs": self._rust, **dict.fromkeys(_route_files.JS, self._script)}
        for name, text in self.sources.code.items():
            suffix = PurePosixPath(name).suffix.lower()
            if suffix in readers and USED[suffix].search(text):
                readers[suffix](name, self.sources.read(name))
        groups = [name for name, text in self.sources.code.items() if name.endswith(".go") and (_route_files.GO_MADE.search(text) or GO_HANDED.search(text))]
        for name in groups:
            code = self.sources.read(name)
            for match in GO_FUNCTION.finditer(code.bare):
                routers = {one["typed"] for one in _route_files.GO_MADE.finditer(match["takes"]) if one["typed"]}
                takes = [part.split() for part in match["takes"].split(",") if part.strip()]
                for own, after in reversed(list(zip(takes, takes[1:]))):  # `public, admin chi.Router` are two.
                    routers.update(own if len(own) == 1 and after[0] in routers else ())
                if routers:
                    self.takers[match["name"]].append((Part(name, None, match.start(), code.end(match.end() - 1) + 1), [own[0] if own[0] in routers else "" for own in takes]))
        for name in groups:
            self._go(name, self.sources.read(name))
        prefixes = {match[1] for name, text in self.sources.code.items() if "setGlobalPrefix" in text for match in re.finditer(r"\bsetGlobalPrefix\(\s*[\"'`]([^\"'`\n]+)", text)}
        self.nest = f"/{prefixes.pop().strip('/')}" if len(prefixes) == 1 else ""  # What NestJS puts in front of every controller.

    def addresses(self, door: Door) -> list[str]:
        """Each address under which a route answers."""
        code, suffix = self.sources.read(door.file), PurePosixPath(door.file).suffix.lower()
        own = self.project.known(door.path if re.match(r"[/$*^(]", door.path) else f"/{door.path}", door.file, code.start(door.line) if door.opening is None else door.opening)
        if door.opening is None and suffix != ".rs":
            return [under(self.nest, own)] if self.nest and suffix in _route_files.JS and _script_routes.BASE.search(code.bare) else [own]
        at = code.start(door.line) if door.opening is None else door.opening
        on = self._on(door.file, at)
        begins, shown = self._begins(door.file, on)
        if shown and any(one.replaces for one in self._covering(door.file, at, on)):
            own = f"/{own.removeprefix(begins).lstrip('/')}"
        if stood := next((one.stood for one in self._covering(door.file, at, on) if one.stood), ""):
            own = f"/{own.removeprefix(stood).lstrip('/')}"
        return list(dict.fromkeys(under(front, own) if front else own for front in self.over(door.file, at, door.opening is not None))) or [own]

    def over(self, file: str, at: int, door: bool = False, seen: tuple[Hung, ...] = ()) -> list[str]:
        """What stands in front of an address that a file gives at this place, without what the door finder put in front of it already."""
        on = self._on(file, at)
        begins, shown = self._begins(file, on)
        begins = "" if door and shown else begins
        found = []
        for one in self._covering(file, at, on):
            if one not in seen:
                path = "" if door and one.shown else one.path
                path = under(path, begins) if begins and not one.replaces else path
                found += [under(front, path) if path else front for front in self.over(one.near, one.at, door and one.inline, (*seen, one)) or [""]]
        return list(dict.fromkeys(found)) or ([begins] if begins else [])

    def unhung(self, doors: list[Door]) -> list[str]:
        """The files whose routes stand on a router that something has to hang up, where no call was found that does."""
        return sorted(self.lost.union(door.file for door in doors if door.opening is not None and self._waits(door.file, door.opening)
                                      and not self._covering(door.file, door.opening, self._on(door.file, door.opening))))

    def elsewhere(self, doors: list[Door]) -> list[str]:
        """The files that hand a group to a function in which no route was found."""
        return sorted({near for near, part in self.handed if not part or not any(door.file == part.file and part.start <= (door.opening or 0) < part.end for door in doors)})

    def _on(self, file: str, at: int) -> str:
        """The router on which a call stands: its name, or for a script's that has none the place where it is made."""
        if file.endswith(".rs"):
            return ""
        code = self.sources.read(file)
        on, start, _ = code.before(at)
        return on if on or file.endswith((".py", ".go")) else next((scope.name or str(opening) for scope, opening, _ in _script_routes.script_scopes(code) if opening == start), "")

    def _covering(self, file: str, at: int, on: str) -> list[Hung]:
        """The calls that hang up what stands here: its router where they name it, else the smallest part of the file, else the file."""
        there = [one for one in self.hung.get(file, ()) if one.start <= at < one.end]
        origin, name = self.project.origin(file, on) if on else (file, "")
        if named := [one for one in (there if origin == file else self.hung.get(origin, ())) if name and one.router == name]:
            return named
        parts = [one for one in there if one.router is None]
        smallest = min((one.end - one.start for one in parts), default=0)
        return [one for one in parts if one.end - one.start == smallest]

    def _waits(self, file: str, at: int) -> bool:
        """Whether this route stands on a router that answers nothing until another call hangs it up."""
        name = self._on(file, at)
        if file.endswith(".go"):
            return any(part.file == file and part.start <= at < part.end and name in takes for some in self.takers.values() for part, takes in some)
        file, name = self.project.origin(file, name)
        return name in self._waiting(file)

    @functools.cache
    def _waiting(self, file: str) -> set[str]:
        """The names of the routers that this file makes for another call to hang up."""
        text = self.sources.code[file]
        if file.endswith(".py"):
            return {match["name"] for match in PY_ROUTER.finditer(text) if re.search(r"APIRouter|Blueprint", match["maker"])}
        return {match["name"] for match in _route_files.MADE.finditer(text) if "Router(" in match[0]} if EXPRESS.search(text) or EXPRESS.search(self.project.above(file)) else set()

    def _begins(self, file: str, on: str) -> tuple[str, bool]:
        """The address with which a router begins, and whether the door finder put it in front of what this file adds to the router."""
        made, name = self.project.origin(file, on)
        begins, shown = self._beginnings(made).get(name, ("", False))
        return begins, shown and made == file

    @functools.cache
    def _beginnings(self, file: str) -> dict[str, tuple[str, bool]]:
        code, found = self.sources.read(file), {}
        for match in PY_ROUTER.finditer(code.bare) if file.endswith(".py") else ():
            if given := _scanned_code.PREFIX.search(code.text, match.end(), code.end(match.start("open"))):
                found[match["name"]] = given[1], True
            elif given := next((path for start, end in code.parts(match.start("open")) if (key := PREFIXED.match(code.bare, start, end)) for path in _addresses.addresses(code, key.end(), end, True)), ""):
                found[match["name"]] = self.project.known(given, file, match.end()), False  # `APIRouter(prefix=f"{settings.API}/users")`
        if PurePosixPath(file).suffix.lower() in _route_files.JS:
            found = {scope.name or str(opening): (self.project.known(scope.prefix, file, opening), True) for scope, opening, _ in _script_routes.script_scopes(code) if scope.prefix}
        return found

    def _hang(self, part: Part | None, near: str, at: int, paths: list[str], **more: bool | str) -> None:
        if part:
            self.hung[part.file] += [Hung(near, at, self.project.known(path, near, at), *part[1:], **more) for path in paths]

    def _extent(self, file: str, at: int) -> Part:
        """The function, class or statement that begins here, with the marks above it."""
        code = self.sources.read(file)
        start = _scanned_code.first_mark(code, at)
        end = start + len(code.block(start))
        if end - start >= _scanned_code.BODY_CHARS and not code.python:  # A long list of routes in one function.
            end = max([end, *(close + 1 for opening, close in code.closing.items() if start < opening < end)])
        elif end - start >= _scanned_code.BODY_CHARS:
            after = re.compile(r"^(?=[^\s#)\]}])", re.MULTILINE).search(code.bare, end)
            end = after.start() if after else len(code.bare)
        return Part(file, None, start, end)

    def _named_routers(self, file: str) -> set[str]:
        """The names that stand for a router in a file."""
        if file not in self._routers:
            code = self.sources.read(file)
            self._routers[file] = {match["name"] for match in PY_ROUTER.finditer(code.bare)} if file.endswith(".py") else {
                *self._made(code), *(match["on"] for match in _script_routes.ON.finditer(code.bare))}
        return self._routers[file]

    @staticmethod
    def _made(code: _scanned_code.Code) -> set[str]:
        return {match["name"] for made in (_script_routes.TYPED, _route_files.MADE) for match in made.finditer(code.text) if match["name"]}

    def _meant(self, word: str, near: str, steps: int = 5) -> Part | None:
        """The routes that a name of a script or of Python code stands for; None where it is not the project's own."""
        names = [name for name in re.split(r"\s*\.\s*", word) if name not in ("this", "self")]
        if not names or not steps:
            return None
        module, own = self.sources._imported(near).get(names[0], ("", ""))
        if not module:
            return self._within(near, names, steps)
        file, inside = self.project.imported(f"{module}/{own}", near) if own not in ("", "default") else None, names[1:]
        if not file:
            file, inside = self.project.imported(module, near), [*names[1:], own]
        return (self._within(file, inside, steps) or Part(file)) if file else None

    def _within(self, file: str, names: list[str], steps: int) -> Part | None:
        """What the first of these names that a file knows stands for there: a router, a function, a list, or what it takes from another file."""
        code = self.sources.read(file)
        names = [name for name in names if name not in ("", "default", "urlpatterns")]
        if not names and (given := _project_code.DEFAULT.search(code.text)) and given["same"]:
            names = [given["same"]]
        for name in names:
            if name in self._named_routers(file):
                return Part(file, name)
            if name in self.sources._imported(file):
                return self._meant(name, file, steps - 1)
            given = re.search(rf"(?<![\w$.]){re.escape(name)}\s*(?::[^=\n,{{}}]{{1,80}})?[:=](?!=)\s*(?P<what>[^\n;,]+)", code.text)
            if given and (found := REQUIRED.match(given["what"])):
                return self._required(found, file)
            if given and (found := NAMED.match(given["what"])) and found["word"] not in _project_code.NO_NAME and (part := self._meant(found["word"], file, steps - 1)):
                return part
            if given and given["what"].startswith("[") and code.python:
                return Part(file, None, given.start("what"), code.end(given.start("what")) + 1)
            if (at := next((at for place, at in self.sources._defined.get(name, ()) if place == file), None)) is not None:
                return self._extent(file, at)
        return None

    def _required(self, found: re.Match[str], near: str) -> Part | None:
        file = self.project.imported(_project_code.script_module(found["path"], near), near)
        return (self._within(file, [found["name"] or ""], 4) or Part(file)) if file else None

    def _script(self, name: str, code: _scanned_code.Code) -> None:
        """`app.use("/shop", shop)`, `app.route("/shop", shop)`, `fastify.register(shop, { prefix: "/shop" })` and `app.group("/shop", (app) => …)`."""
        made = self._made(code)
        for match in SCRIPT.finditer(code.bare):
            opening = match.start("open")
            if not (spans := code.parts(opening)):
                continue
            hung = spans[1:]
            if match["how"] == "register":
                prefix = code.entries(hung[0][0]).get("prefix") if hung and code.bare[hung[0][0]] == "{" else None
                paths, hung = _addresses.addresses(code, *prefix, True) if prefix else [""], spans[:1]
            elif not (paths := _addresses.addresses(code, *spans[0], code.bare[spans[0][0]] in "\"'`")):
                paths, hung = [""], spans
            if not hung:
                continue
            start, end = hung[-1]
            if code.bare[start] == "[" and (listed := code.parts(start)):
                start, end = listed[-1]
            written = code.text[start:end]
            if found := REQUIRED.match(written):
                part = self._required(found, name)
            else:
                word = NAMED.match(written)
                part = self._meant(word["word"], name) if word and word["word"] not in _project_code.NO_NAME else None
                if not part and (not word or word["word"] in _project_code.NO_NAME or _route_files.MADE.match(written)):
                    part = Part(name, None, start, end)
            self._hang(part, name, opening, paths, shown=match["how"] in ("use", "route") and len(spans) > 1 and written in made and bool(_addresses.addresses(code, *spans[0], False)))

    def _python(self, name: str, code: _scanned_code.Code) -> None:
        """`app.include_router(shop.router, prefix="/shop")`, `path("shop/", include("shop.urls"))` and their like."""
        for match in PYTHON.finditer(code.bare):
            opening = match.start("open") if match["open"] else match.start("opened")
            plain, given = [], {}
            for start, end in code.parts(opening):
                key = KEYWORD.match(code.bare, start, end)
                if key:
                    given[key[1]] = (key.end(), end)
                else:
                    plain.append((start, end))
            by_name = match["how"] in ("include_router", "register_blueprint")
            prefix = given.get("prefix") or given.get("url_prefix") if by_name else plain.pop(0) if plain else None
            hung = plain[0] if plain else next((given[key] for key in ("router", "blueprint", "app", "routes", "view") if key in given), None)
            if not hung or not by_name and not prefix:
                continue
            table = match["table"] not in (None, "Mount")
            part = self._listed(name, code, *hung) if table else self._python_part(name, code, *hung)
            if prefix and (said := _python_routes.TRANSLATED.match(code.bare, *prefix)):
                prefix = (said.end(), prefix[1])
            paths = _addresses.addresses(code, *prefix, True)[:1] if prefix else [""]
            if table:  # `^shop/$` is a pattern.
                paths = [path if "${" in path else path.lstrip("^").partition("$")[0] for path in paths]
            self._hang(part, name, opening, paths, replaces=match["how"] == "register_blueprint" and bool(prefix))

    def _python_part(self, name: str, code: _scanned_code.Code, start: int, end: int) -> Part | None:
        if code.bare[start] in "[(":
            return Part(name, None, start, end)
        if (written := re.match(r"[\"']([\w.]+)\.(\w+)[\"']", code.text[start:end])) and (file := self.project.imported(written[1].replace(".", "/"), name)):
            return self._within(file, [written[2]], 4) or Part(file)  # `api.add_router("/events/", "events.api.router")`
        word = NAMED.match(code.text, start, end)
        return self._meant(word["word"], name) if word else None

    def _listed(self, name: str, code: _scanned_code.Code, start: int, end: int) -> Part | None:
        """What Django's `include(…)` or `app.urls` hangs up."""
        if include := INCLUDE.match(code.bare, start, end):
            spans = code.parts(include.start(1))
            if spans and code.bare[spans[0][0]] == "(":
                spans = code.parts(spans[0][0])
            if not spans:
                return None
            start, end = spans[0]
        if include and (module := re.match(r"[\"']([\w.]+)[\"']", code.text[start:end])):
            file = self.project.imported(module[1].replace(".", "/"), name)
            return Part(file) if file else None
        if urls := URLS.match(code.bare, start, end):
            return self._configured(urls["word"].rpartition(".")[2], name) or self._meant(urls["word"], name)
        return self._python_part(name, code, start, end) if include else None

    def _configured(self, word: str, near: str) -> Part | None:
        """The file of the Django app that a name was given: `self.basket = apps.get_app_config("basket")`."""
        label = re.search(rf"\b{word}\s*=\s*[\w.]*\bget_app_config\(\s*[\"'](\w+)[\"']", self.sources.code[near])
        said = re.compile(rf"^\s+label\s*=\s*[\"']{label[1]}[\"']", re.MULTILINE) if label else None
        file = next((name for name, text in self.sources.code.items() if name.endswith("apps.py") and said.search(text)), None) if said else None
        return Part(file) if file else None

    def _go(self, name: str, code: _scanned_code.Code) -> None:
        """`users.Register(api.Group("/users"))`, `r.Mount("/users", users.Routes())`, `r.Route("/users", users.Routes)` and `m.Group("/users", addUsers)`."""
        scopes = _go_routes.go_scopes(code)

        def within(on: str, at: int) -> str | None:
            scope = _scanned_code.scope_at(scopes, on.rpartition(".")[2], at)
            return scope.prefix if scope.end or _go_routes.GO_ROUTERS.match(scope.name) else None

        kept = {}  # The functions that one keeps for itself, each with the router to which it adds.
        for made in GO_KEPT.finditer(code.bare) if ".Group(" in code.bare else ():
            if used := _go_routes.GO_ON.search(code.bare, made.end(), end := code.end(made.start("open"))):
                kept[made["name"]] = Part(name, None, made.start(), end + 1), used["on"]
        followed = set()
        for call in GO_CALL.finditer(code.bare):
            on, _, own = call["word"].rpartition(".")
            if own not in self.takers and own not in ("Mount", "Route", "Group") and call["word"] not in kept or re.search(r"\bfunc\s+(?:\([^)\n]*\)\s*)?$", code.bare[max(0, call.start() - 200):call.start()]):
                continue
            spans = code.parts(call.start("open"))
            if own in ("Mount", "Route") and len(spans) > 1 and (front := within(on, call.start())) is not None:
                word = NAMED.match(code.bare, *spans[1])
                local = _scanned_code.scope_at(scopes, word["word"], call.start()) if word else None
                part = Part(name, local.name, local.start, local.end) if local and local.end else self._go_function(word["word"], name) if word and word["word"] != "func" else None
                paths = _addresses.addresses(code, *spans[0], True)[:1]
                self._hang(part, name, call.start(), [_addresses.join_address(front, path) for path in paths])
            elif call["word"] in kept and not spans or own == "Group" and len(spans) > 1 and (word := NAMED.match(code.bare, *spans[1])) and word["word"] in kept:
                part, router = kept[word["word"] if spans else call["word"]]
                front = _scanned_code.scope_at(scopes, on.rpartition(".")[2] if spans else router, call.start()).prefix
                self._hang(part, name, call.start(), [_addresses.join_address(front, "".join(_addresses.addresses(code, *spans[0], True)[:1])) if spans else front],
                           stood=_scanned_code.scope_at(scopes, router, part.start).prefix)
            elif own in self.takers:
                place = self.sources._place(call["word"].split("."), name)
                part, takes = next((one for one in self.takers[own] if place and one[0].file == place[0] and one[0].start <= place[1] < one[0].end), self.takers[own][0] if len(self.takers[own]) == 1 else (None, ()))
                for (start, end), taken in zip(spans, takes):
                    given = GO_GROUP.match(code.bare, start, end) if taken else None
                    front = within(given["on"], call.start()) if given else None
                    if front is None:
                        continue
                    if given["open"]:
                        path = code.parts(given.start("open"))[:1]
                        front = _addresses.join_address(front, "".join(_addresses.addresses(code, *path[0], True)[:1])) if path else front
                        self.handed.append((name, part))
                        followed.add(given.start("open"))
                    self._hang(part, name, call.start(), [front])
        self.handed += [(name, None) for given in GO_HANDED.finditer(code.text) if given.start("open") not in followed]

    def _go_function(self, word: str, near: str) -> Part | None:
        place = self.sources._place(re.split(r"\s*\.\s*", word), near)
        return self._extent(*place) if place else None

    def _rust(self, name: str, code: _scanned_code.Code) -> None:
        """`.nest("/users", users::router())` of Axum, `web::scope("/users").configure(users::routes)` of Actix and `.mount("/users", routes![users::list])` of Rocket."""
        shown = {start for start, _ in _rust_routes.rust_scopes(code)}
        for match in RUST.finditer(code.bare):
            opening = match.start("scope") if match["scope"] else match.start("open")
            spans = code.parts(opening)
            path = _addresses.addresses(code, *spans[0], True)[:1] if spans and (match["scope"] or match["how"] in ("nest", "mount")) else [""]
            if match["scope"]:
                links = [opened for _, _, opened in code.links(code.end(opening) + 1)]
                self._hang(Part(name, None, match.start(), code.end(links[-1] if links else opening) + 1), name, match.start() - 1, path, shown=True, inline=True)
                continue
            for start, end in spans[1:2] if match["how"] in ("nest", "mount") else spans[:1]:
                listed = re.match(r"(?:\w+::)*routes!\s*(?P<open>[\[(])", code.bare[start:end])
                for first, last in code.parts(start + listed.start("open")) if listed else [(start, end)]:
                    self._hang_rust(name, code, opening, path, shown if match["how"] == "nest" else None, first, last)

    def _hang_rust(self, name: str, code: _scanned_code.Code, at: int, path: list[str], shown: set[int] | None, start: int, end: int) -> None:
        """Hang what this part of a file names. `shown` says where the parts begin in front of which the door finder has put such an address already."""
        word = RUST_NAME.match(code.bare, start, end)
        if not word:
            return
        given = re.search(rf"\blet\s+(?:mut\s+)?{word[0]}\b[^=;]*=\s*(?P<what>(?:self\.)?(?:\w+::)*\w+)", code.bare) if word[0].isidentifier() else None
        words = (given["what"] if given else word[0]).replace("self.", "Self::").split("::")
        if place := self.sources._place(words, name) if words[-1] != "new" else (name, given.start()) if given else None:
            self._hang(self._extent(*place), name, at, path, shown=place[0] == name and place[1] in (shown or ()))
        elif given:  # `let users = make!();`
            self._hang(self._extent(name, given.start()), name, at, path, shown=given.start() in (shown or ()))
        elif shown is not None:  # `.nest("/users", Router::new().route(…))`
            self._hang(Part(name, None, start, end), name, at, path, shown=True, inline=True)
