"""Find under which address a program hangs each of its routers, so that a route shows the address that a caller uses.

`app.use("/shop", shop)` in one file says where the routes of another begin. `Mounts` follows such calls from a route up to
the program's top: in JavaScript and Python by the names that a file imports, in Go and Rust by the functions that are given
a router or make one. Where that way is not certain, `whole` says so of the route, and `lost` names the calls that hang up what was not found."""

from __future__ import annotations

from collections import defaultdict
import functools
from pathlib import PurePosixPath
import re
import sys
from typing import NamedTuple

from ..security import addresses as _addresses
from ..security import constants as _constants
from ..security import go_routes as _go_routes
from ..security import project_code as _project_code
from ..security import python_routes as _python_routes
from ..security import route_files as _route_files
from ..security import rust_routes as _rust_routes
from ..security import scanned_code as _scanned_code
from ..security import script_names as _script_names
from ..security import script_routes as _script_routes
from ..security.caller_checks import Door
from .way import Project
from .way_routers import PY_ROUTER, Routers, nest

SCRIPT = re.compile(r"\.\s*(?P<how>use|route|register|group)\s*(?P<open>\()")
PYTHON = re.compile(r"\.\s*(?P<how>include_router|register_blueprint|add_router|add_routes|add_subapp|mount)\s*(?P<open>\()|\b(?P<table>(?:re_)?path|url|Mount)\s*(?P<opened>\()")
RUST = re.compile(r"\.\s*(?P<how>nest|merge|configure|service|mount)\s*(?P<open>\()|\bweb::scope\s*(?P<scope>\()")
USED = {".py": re.compile(r"\binclude|\bregister_blueprint\b|\badd_route(?:r|s)\b|\badd_subapp\b|\bmount\(|\bMount\(|\.urls\b|=\s*(?:\w+\.)*\w*(?:Router|Blueprint|API|Flask|Quart|Sanic|Application)\("), ".rs": re.compile(r"\.\s*(?:nest|merge|configure|service|mount)\s*\(")}
SCRIPT_USED = (".use(", ".route(", ".register", ".group(", "xpress(", "Router(", "astify(", "Hono(", "Koa(", "(app)", "(app,", "(router)", "(router,", "(server)", "(server,")  # Far faster than a pattern, for the many files that have none.
REQUIRED = re.compile(r"(?:await\s+)?(?:require|import)\(\s*[\"'`](?P<path>[^\"'`$\n]+)[\"'`]\s*\)(?:\s*\.\s*(?P<name>[\w$]+))?")
NAMED = re.compile(r"(?:await\s+)?(?:new\s+)?(?P<word>[A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*)(?![\w$])(?!\s*=>)")
PREFIXED = re.compile(r"(?:url_)?prefix\s*=(?!=)\s*")
KEYWORD = re.compile(r"(\w+)\s*=(?!=)\s*")
INCLUDE = re.compile(r"(?:\w+\.)*include\s*(\()")
URLS = re.compile(r"(?:self\.)?(?P<word>\w+(?:\.\w+)*?)\.(?:get_)?urls\b")
GO_FUNCTION = re.compile(r"^func\s+(?:\([^)\n]*\)\s*)?(?P<name>\w+)\s*\((?P<takes>[^{}]*?)\)[^{}\n]*\{", re.MULTILINE)
GO_CALL = re.compile(r"(?:(?<![\w.])(?P<word>[A-Za-z_]\w*(?:\.\w+)*)|(?<=[)}])\s*\.\s*(?P<last>\w+))\s*(?P<open>\()")  # `users.Register(`, and the last of `users.New(db).Register(`
GO_STRIPPED = re.compile(r"http\.StripPrefix\s*(?P<open>\()")
GO_GROUP = re.compile(r"(?P<on>\w+(?:\.\w+)*?)(?:\.(?:Group|PathPrefix|Party)\s*(?P<open>\()|\s*$)")
GO_KEPT = re.compile(r"\b(?P<name>\w+)\s*:?=\s*func\(\s*\)\s*(?P<open>\{)")  # `addLines := func() {`
GO_HANDED = re.compile(r"[(,]\s*\w+\.Group(?P<open>\()\s*\"[^\"\n]*\"\s*\)\s*[,)]")
CALLED = re.compile(r"(?:(?<![\w$.])(?P<word>[A-Za-z_$][\w$]*(?:\.[\w$]+)*)|\brequire\(\s*[\"'`](?P<path>[^\"'`\n]+)[\"'`]\s*\)(?:\.default)?)\s*$")
GIVES_TEXT = re.compile(r"(?:\breturn\b|=>)\s*[(\s]*[\"'`]")
RUST_NAME = re.compile(r"(?:self\.)?(?:\w+::)*\w+(?![\w!:])")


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
    on: str | None = None  # The router on which the call hangs them, where it does not stand on that itself: `addOrders(app)`.
    sure: bool = True  # Whether the code proves the address, and that these are the routes.


class Part(NamedTuple):
    """The routes that a call hangs up."""
    file: str
    router: str | None = None
    start: int = 0
    end: int = sys.maxsize
    sure: bool = True


def under(prefix: str, path: str) -> str:
    """An address below another, with the slash at its end that the project writes."""
    return f"{prefix.rstrip('/')}/{path.strip('/')}{'/' if path.endswith('/') else ''}" if path.strip("/") else prefix or "/"


class Mounts:
    """Where every router of a project hangs."""

    def __init__(self, project: Project) -> None:
        self.project, self.sources, self.modules = project, project.sources, project.sources.modules
        self.hung: dict[str, list[Hung]] = defaultdict(list)
        self.routers = Routers(project)
        self.lost: list[tuple[str, int]] = []  # The files and lines of calls that hang up what was not found,
        self.handed: list[tuple[str, Part | None]] = []  # and the files that hand a group of routes to a function.
        self.takers: dict[str, list[tuple[Part, list[str]]]] = defaultdict(list)  # Go's functions that are given a router, with the names of what they take.
        readers = {".py": self._python, ".rs": self._rust, **dict.fromkeys(_route_files.JS, self._script)}
        for name, text in self.sources.code.items():
            suffix = PurePosixPath(name).suffix.lower()
            if suffix in readers and (USED[suffix].search(text) if suffix in USED else any(word in text for word in SCRIPT_USED)):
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
        self.nest = nest(project)

    def addresses(self, door: Door) -> list[str]:
        """Each address under which a route answers."""
        code, suffix = self.sources.read(door.file), PurePosixPath(door.file).suffix.lower()
        own = self.project.known(door.path if re.match(r"[/$*^(]", door.path) else f"/{door.path}", door.file, code.start(door.line) if door.opening is None else door.opening)
        if door.opening is None and suffix != ".rs":
            return [under(self.nest.prefix, own)] if self.nest.prefix and suffix in _route_files.JS and _script_routes.BASE.search(code.bare) else [own]
        at = code.start(door.line) if door.opening is None else door.opening
        on = self._on(door.file, at)
        begins, shown = self._begins(door.file, on)
        if shown and any(one.replaces for one in self._covering(door.file, at, on)):
            own = f"/{own.removeprefix(begins).lstrip('/')}"
        if stood := next((one.stood for one in self._covering(door.file, at, on) if one.stood), ""):
            own = f"/{own.removeprefix(stood).lstrip('/')}"
        return list(dict.fromkeys(under(front, own) if front else own for front in self.over(door.file, at, door.opening is not None))) or [own]

    def whole(self, door: Door) -> bool:
        """Whether nothing stands in front of a route but what `addresses` says: its router was followed to one that the program starts."""
        if door.opening is None or door.file.endswith(".rs"):
            return self.nest.sure or not PurePosixPath(door.file).suffix.lower() in _route_files.JS or not _script_routes.BASE.search(self.sources.read(door.file).bare)
        return self._certain(door.file, door.opening)

    def _certain(self, file: str, at: int, on: str | None = None, seen: tuple[Hung, ...] = ()) -> bool:
        held = [one for one in self._covering(file, at, self._on(file, at, on)) if one not in seen]
        return all(one.sure and self._certain(one.near, one.at, one.on, (*seen, one)) for one in held) if held else not self.routers.handed(file, self.routers.written(file, at) if on is None else on, at)

    def over(self, file: str, at: int, door: bool = False, seen: tuple[Hung, ...] = (), on: str | None = None) -> list[str]:
        """What stands in front of an address that a file gives at this place, without what the door finder put in front of it already."""
        on = self._on(file, at, on)
        begins, shown = self._begins(file, on)
        begins = "" if door and shown else begins
        found = []
        for one in self._covering(file, at, on):
            if one not in seen:
                path = "" if door and one.shown else one.path
                path = under(path, begins) if begins and not one.replaces else path
                found += [under(front, path) if path else front for front in self.over(one.near, one.at, door and one.inline, (*seen, one), one.on) or [""]]
        return list(dict.fromkeys(found)) or ([begins] if begins else [])

    def elsewhere(self, doors: list[Door]) -> list[str]:
        """The files that hand a group to a function in which no route was found."""
        return sorted({near for near, part in self.handed if not part or not any(door.file == part.file and part.start <= (door.opening or 0) < part.end for door in doors)})

    def _on(self, file: str, at: int, on: str | None = None) -> str:
        """The router on which a call stands, or the one that it names: its name, or for a script's that has none the place where it is made."""
        if file.endswith(".rs"):
            return ""
        code = self.sources.read(file)
        on, start = (on.rpartition(".")[2], 0) if on is not None else code.before(at)[:2]
        if file.endswith(".go"):  # A group is a part of the router on which it stands.
            return _scanned_code.scope_at(self.routers.go_scopes(file), on, at).on or on
        return on if on or file.endswith(".py") else next((scope.name or str(opening) for scope, opening, _ in _script_routes.script_scopes(code) if opening == start), "")

    def _covering(self, file: str, at: int, on: str) -> list[Hung]:
        """The calls that hang up what stands here: its router where they name that wherever it is used, else the smallest part around this place, else the file."""
        there = [one for one in self.hung.get(file, ()) if one.start <= at < one.end]
        origin, name = self.project.origin(file, on) if on else (file, "")
        if named := [one for one in (there if origin == file else self.hung.get(origin, ())) if name and one.router == name and one.end == sys.maxsize]:
            return named
        parts = [one for one in there if one.router is None or one.router == name]
        smallest = min((one.end - one.start for one in parts), default=0)
        return [one for one in parts if one.end - one.start == smallest]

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

    def _hang(self, part: Part | None, near: str, at: int, paths: list[str], sure: bool = True, **more: bool | str) -> None:
        if part:
            self.hung[part.file] += [Hung(near, at, self.project.known(path, near, at), *part[1:4], sure=sure and part.sure, **more) for path in paths]

    def _lose(self, near: str, at: int) -> None:
        self.lost.append((near, self.sources.line(near, at)))

    def _bound(self, code: _scanned_code.Code, start: int, end: int) -> bool:
        """Whether what a call hangs up is a parameter or what a loop takes in turn, which may be any router."""
        word = NAMED.match(code.bare, start, end)
        return bool(word) and (_constants.in_force(code, re.split(r"\W", word["word"])[0], start) or ("",))[0] == "bound"

    def _foreign(self, name: str, word: str) -> bool:
        """Whether a file takes a name from a package, whose code is not the project's."""
        module, own = self.modules.imports(name).get(re.split(r"\W", word)[0], ("", ""))
        return bool(module) and not self.modules.file(module, name) and not (own and self.modules.file(f"{module}/{own}", name))

    def _front(self, name: str, code: _scanned_code.Code, start: int, end: int) -> tuple[list[str], bool]:
        """The address with which a script's hanging call begins, none where a function stands there that runs in front of the routes, and whether that is certain."""
        if paths := _addresses.addresses(code, start, end, code.bare[start] in "\"'`"):
            return paths, True
        told = [path for path in (self.project.known(path, name, start) for path in _addresses.addresses(code, start, end, True)) if path.startswith("/")]
        word = NAMED.match(code.bare, start, end)
        if told or not word:
            return told, True
        place, called = self.sources.place(word["word"], name), code.bare[word.end():end].strip()
        if place:
            return [], not called or not GIVES_TEXT.search(self.sources.read(place[0]).block(place[1]))
        return [], bool(called) or self._foreign(name, word["word"]) or "." not in word["word"] and not self.modules.imports(name).get(word["word"]) and not self._bound(code, start, end)

    def _give(self, name: str, code: _scanned_code.Code) -> None:
        """`addOrders(app)` and `require("./orders")(app)`: a function that is given a router adds its routes to that one."""
        made = PurePosixPath(name).suffix.lower() in _route_files.JS and self.routers.made(code)
        routers = "|".join(re.escape(one) for one in sorted(self.routers.named(name)) if made is False or one in made or _script_routes.ROUTERS.match(one))
        for given in re.finditer(rf"(?<![\w$.])(?:(?:this|self)\s*\.\s*)?(?:{routers})(?=\s*[,)])", code.bare) if routers else ():
            opening = next(code.around(given.start()), None)
            if opening is None or code.bare[opening] != "(" or not (call := CALLED.search(code.text, max(0, opening - 200), opening)):
                continue
            number = next(at for at, (start, end) in enumerate(code.parts(opening)) if start <= given.start() < end)
            file = self.modules.file(self.modules.script(call["path"], name), name) if call["path"] else None
            whole = _script_names.WHOLE.search(self.sources.read(file).bare) if file else None
            if place := (file, whole.end()) if file and whole else self.sources.place(call["word"], name) if call["word"] else None:
                if taken := self._taken(*place, number):
                    self._hang(part := self._extent(*place)._replace(router=taken), name, opening, [""], on=given[0])
                    self._expect(part, taken)

    def _expect(self, part: Part, taken: str) -> None:
        """Note a part of a file that adds routes to the router it is given, `(api) => { api.get("/orders", list) }`, in case none of them is read."""
        if re.compile(rf"(?<![\w$.]){re.escape(taken)}\s*\.\s*(?:get|post|put|patch|delete|all|route)\s*\(\s*[\"'`]/").search(self.sources.read(part.file).text, part.start, part.end):
            self.handed.append((part.file, part))

    def _taken(self, file: str, start: int, number: int) -> str:
        """What a function calls the argument of this number."""
        code = self.sources.read(file)
        if alone := re.compile(r"[^\n(){}]*?(?<![\w$.])([\w$]+)\s*=>").match(code.bare, start):
            return alone[1] if not number else ""
        opening = code.bare.find("(", start)
        takes = [code.bare[first:last].strip() for first, last in code.parts(opening)] if opening >= 0 else []
        takes = takes[1:] if takes[:1] in (["self"], ["cls"]) else takes
        return word[0] if number < len(takes) and (word := re.match(r"[\w$]+", takes[number])) else ""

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

    def _meant(self, word: str, near: str, steps: int = 5) -> Part | None:
        """The routes that a name of a script or of Python code stands for; None where it is not the project's own."""
        names = [name for name in re.split(r"\s*\.\s*", word) if name not in ("this", "self")]
        if not names or not steps:
            return None
        module, own = self.modules.imports(near).get(names[0], ("", ""))
        if not module:
            return self._within(near, names, steps)
        file, inside = self.modules.file(f"{module}/{own}", near) if own not in ("", "default") else None, names[1:]
        if not file:
            file, inside = self.modules.file(module, near), [*names[1:], own]
        return (self._within(file, inside, steps) or Part(file, sure=not any(name not in ("", "default") for name in inside))) if file else None

    def _within(self, file: str, names: list[str], steps: int) -> Part | None:
        """What the first of these names that a file knows stands for there: a router, a function, a list, or what it takes from another file."""
        code = self.sources.read(file)
        names = [name for name in names if name not in ("", "default", "urlpatterns")]
        if not names and (given := _project_code.DEFAULT.search(code.text)) and given["same"]:
            names = [given["same"]]
        for name in names:
            if name in self.routers.named(file):
                return Part(file, name)
            if name in self.modules.imports(file):
                return self._meant(name, file, steps - 1)
            given = re.search(rf"(?<![\w$.]){re.escape(name)}\s*(?::[^=\n,{{}}]{{1,80}})?[:=](?!=)\s*(?P<what>[^\n;,]+)", code.text)
            if given and (found := REQUIRED.match(given["what"])):
                return self._required(found, file)
            if given and (found := NAMED.match(given["what"])) and found["word"] not in _project_code.NO_NAME and (part := self._meant(found["word"], file, steps - 1)):
                return part
            if given and given["what"].startswith("[") and code.python:
                return Part(file, None, given.start("what"), code.end(given.start("what")) + 1)
            if place := self.sources.place(name, file):
                return self._extent(*place)
        return None

    def _required(self, found: re.Match[str], near: str) -> Part | None:
        file = self.modules.file(self.modules.script(found["path"], near), near)
        return (self._within(file, [found["name"] or ""], 4) or Part(file)) if file else None

    def _script(self, name: str, code: _scanned_code.Code) -> None:
        """`app.use("/shop", shop)`, `app.route("/shop", shop)`, `fastify.register(shop, { prefix: "/shop" })` and `app.group("/shop", (app) => …)`."""
        self._give(name, code)
        made = self.routers.made(code)
        for match in SCRIPT.finditer(code.bare):
            opening = match.start("open")
            if not (spans := code.parts(opening)):
                continue
            hung, sure = spans[1:], True
            if match["how"] == "register":
                prefix = code.entries(hung[0][0]).get("prefix") if hung and code.bare[hung[0][0]] == "{" else None
                sure = bool(prefix) or not hung or code.bare[hung[0][0]] == "{"
                paths, hung = _addresses.addresses(code, *prefix, True) if prefix else [""], spans[:1]
            elif match["how"] == "use" and not hung:
                paths, hung = [""], spans
            else:
                paths, sure = self._front(name, code, *spans[0])
                paths, hung = (paths, hung) if paths else ([""], spans)
            if not hung:
                continue
            start, end = hung[-1]
            if code.bare[start] == "[" and (listed := code.parts(start)):
                start, end = listed[-1]
            written, on = code.text[start:end], code.before(opening)[0]
            routes = not on or on in made or bool(_script_routes.ROUTERS.match(on))  # And not a page's `route` or a registry's `register`.
            if found := REQUIRED.match(written):
                part = self._required(found, name)
            elif self._bound(code, start, end):
                part = None
                if routes and (paths != [""] or match["how"] != "use"):
                    self._lose(name, opening)
            else:
                word = NAMED.match(written)
                part = self._meant(word["word"], name) if word and word["word"] not in _project_code.NO_NAME else None
                if not part and (not word or word["word"] in _project_code.NO_NAME or _route_files.MADE.match(written)):
                    part = Part(name, None, start, end)
                if not part and routes and match["how"] == "route" and len(spans) == 2:
                    self._lose(name, opening)
            if part and not part.router and match["how"] == "register" and routes:  # `fastify.register(orders)`
                whole = _script_names.WHOLE.search(self.sources.read(part.file).bare) if not part.start else None
                self._expect(part, self._taken(part.file, whole.end() if whole else part.start, 0) or "fastify")
            self._hang(part, name, opening, paths, sure, shown=match["how"] in ("use", "route") and len(spans) > 1 and written in made and bool(_addresses.addresses(code, *spans[0], False)))

    def _python(self, name: str, code: _scanned_code.Code) -> None:
        """`app.include_router(shop.router, prefix="/shop")`, `path("shop/", include("shop.urls"))` and their like."""
        self._give(name, code)
        for match in PYTHON.finditer(code.bare):
            opening = match.start("open") if match["open"] else match.start("opened")
            plain, given = [], {}
            sure = not any(code.bare.startswith("**", start) for start, _ in code.parts(opening))
            for start, end in code.parts(opening):
                key = KEYWORD.match(code.bare, start, end)
                if key:
                    given[key[1]] = (key.end(), end)
                else:
                    plain.append((start, end))
            by_name = match["how"] in ("include_router", "register_blueprint", "add_routes")
            prefix = given.get("prefix") or given.get("url_prefix") if by_name else plain.pop(0) if plain else None
            hung = plain[0] if plain else next((given[key] for key in ("router", "blueprint", "app", "routes", "view") if key in given), None)
            if not hung or not by_name and not prefix:
                continue
            table = match["table"] not in (None, "Mount")
            part = self._listed(name, code, *hung) if table else None if self._bound(code, *hung) else self._python_part(name, code, *hung)
            if not part and (INCLUDE.match(code.bare, *hung) if table else match["how"] != "mount" and not match["table"] or not self._foreign(name, code.bare[slice(*hung)].strip())):
                self._lose(name, opening)
            if prefix and (said := _python_routes.TRANSLATED.match(code.bare, *prefix)):
                prefix = (said.end(), prefix[1])
            paths = _addresses.addresses(code, *prefix, True)[:1] if prefix else [""]
            if table:  # `^shop/$` is a pattern.
                paths = [path if "${" in path else path.lstrip("^").partition("$")[0] for path in paths]
            self._hang(part, name, opening, paths, sure, replaces=match["how"] == "register_blueprint" and bool(prefix))

    def _python_part(self, name: str, code: _scanned_code.Code, start: int, end: int) -> Part | None:
        if code.bare[start] in "[(":
            return Part(name, None, start, end)
        if (written := re.match(r"[\"']([\w.]+)\.(\w+)[\"']", code.text[start:end])) and (file := self.modules.file(self.modules.python(written[1], name), name)):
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
            file = self.modules.file(self.modules.python(module[1], name), name)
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
        scopes = self.routers.go_scopes(name)

        def within(on: str, at: int) -> _scanned_code.Scope:
            return _scanned_code.scope_at(scopes, on.rpartition(".")[2], at)

        kept = {}  # The functions that one keeps for itself, each with the router to which it adds.
        for made in GO_KEPT.finditer(code.bare) if ".Group(" in code.bare else ():
            if used := _go_routes.GO_ON.search(code.bare, made.end(), end := code.end(made.start("open"))):
                kept[made["name"]] = Part(name, None, made.start(), end + 1), used["on"]
        followed = set()
        for call in GO_CALL.finditer(code.bare):
            on, _, own = (call["word"] or call["last"]).rpartition(".")
            if own not in self.takers and own not in ("Mount", "Route", "Group", "Handle") and call["word"] not in kept or re.search(r"\bfunc\s+(?:\([^)\n]*\)\s*)?$", code.bare[max(0, call.start() - 200):call.start()]):
                continue
            spans, front = code.parts(call.start("open")), within(on, call.start())
            if own in ("Mount", "Route", "Handle") and len(spans) == 2 and (front.end or _go_routes.GO_ROUTERS.match(front.name)):
                stripped = GO_STRIPPED.match(code.bare, *spans[1])  # `mux.Handle("/api/", http.StripPrefix("/api", api))`
                path, hung = (code.parts(stripped.start("open")) + spans)[:2] if stripped else spans[:2]
                if own == "Handle" and not stripped or _scanned_code.INLINE.match(code.bare, *hung):
                    continue
                part = self._go_routes(name, code, scopes, *hung)
                if not part and own != "Handle":
                    self._lose(name, call.start())
                self._hang(part, name, call.start(), [_addresses.join_address(front.prefix, one) for one in _addresses.addresses(code, *path, True)[:1]], on=on)
            elif call["word"] in kept and not spans or own == "Group" and len(spans) > 1 and (word := NAMED.match(code.bare, *spans[1])) and word["word"] in kept:
                part, router = kept[word["word"] if spans else call["word"]]
                prefix = front.prefix if spans else within(router, call.start()).prefix
                self._hang(part, name, call.start(), [_addresses.join_address(prefix, "".join(_addresses.addresses(code, *spans[0], True)[:1])) if spans else prefix],
                           stood=within(router, part.start).prefix, on=on if spans else router)
            elif own in self.takers:
                places = self.sources.go.called(name, call.start("open"))
                meant = [one for one in self.takers[own] if any(one[0].file == file and one[0].start <= at < one[0].end for file, at in places)]
                part, takes = (meant or self.takers[own])[0]
                if len(meant or self.takers[own]) > 1:
                    if any(GO_GROUP.match(code.bare, *span) and within(GO_GROUP.match(code.bare, *span)["on"], call.start()).end for span in spans):
                        self._lose(name, call.start())
                    continue
                for (start, end), taken in zip(spans, takes):
                    given = GO_GROUP.match(code.bare, start, end) if taken else None
                    if not given:
                        self._lose(name, call.start()) if taken else None
                        continue
                    prefix = within(given["on"], call.start()).prefix
                    if given["open"]:
                        path = code.parts(given.start("open"))[:1]
                        prefix = _addresses.join_address(prefix, "".join(_addresses.addresses(code, *path[0], True)[:1])) if path else prefix
                        self.handed.append((name, part))
                        followed.add(given.start("open"))
                    self._hang(part._replace(router=taken), name, call.start(), [prefix], bool(meant), on=given["on"])
        self.handed += [(name, None) for given in GO_HANDED.finditer(code.text) if given.start("open") not in followed]

    def _go_routes(self, name: str, code: _scanned_code.Code, scopes: list[_scanned_code.Scope], start: int, end: int) -> Part | None:
        """The routes that `Mount` is given: `api`, `users.Routes()`, `users.New(db).Routes()` or, by its name alone, `users.Routes`."""
        end = start + len(code.bare[start:end].rstrip())
        local = _scanned_code.scope_at(scopes, code.bare[start:end], start)
        if local.end:
            root = _scanned_code.scope_at(scopes, local.on, start)
            return Part(name, root.name, root.start, root.end)
        opened = code.opening.get(end - 1)
        places = self.sources.go.function(name, start, end) if opened is None else self.sources.go.called(name, opened)
        return self._extent(*places[0]) if len(places) == 1 else None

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
        meant = (given["what"] if given else word[0]).replace("self.", "Self::")
        if place := self.sources.place(meant, name) if not meant.endswith("::new") else (name, given.start()) if given else None:
            self._hang(self._extent(*place), name, at, path, shown=place[0] == name and place[1] in (shown or ()))
        elif given:  # `let users = make!();`
            self._hang(self._extent(name, given.start()), name, at, path, shown=given.start() in (shown or ()))
        elif shown is not None:  # `.nest("/users", Router::new().route(…))`
            self._hang(Part(name, None, start, end), name, at, path, shown=True, inline=True)
