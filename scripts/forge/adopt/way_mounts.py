"""Find under which address a program hangs each of its routers, so that a route shows the address that a caller uses.

`app.use("/shop", shop)` in one file says where the routes of another begin. `Mounts` reads such calls: in JavaScript and Python by the names that a file
imports, in Go and Rust by the functions that are given a router or make one. `Hangers` follows them from a route up to the program's top. Where that way
is not certain, `whole` says so of the route, and `lost` names the calls that hang up what was not found."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from pathlib import PurePosixPath
import re

from ..security import addresses as _addresses
from ..security import constants as _constants
from ..security import go_routes as _go_routes
from ..security import held_members as _held_members
from ..security import meanings as _meanings
from ..security import project_code as _project_code
from ..security import python_routes as _python_routes
from ..security import route_files as _route_files
from ..security import rust_routes as _rust_routes
from ..security import scanned_code as _scanned_code
from ..security import script_names as _script_names
from ..security import script_routes as _script_routes
from .way import Project
from .way_hung import Part
from .way_routers import PY_ROUTER
from .way_routers import given as _given
from .way_whole import Whole

SCRIPT = re.compile(r"\.\s*(?P<how>use|route|register|group)\s*(?P<open>\()")
PYTHON = re.compile(r"\.\s*(?P<how>include_router|register_blueprint|add_namespace|add_router|add_routes|add_subapp|mount)\s*(?P<open>\()|\b(?P<table>(?:re_)?path|url|Mount)\s*(?P<opened>\()")
RUST = re.compile(r"\.\s*(?P<how>nest(?:_service)?|merge|configure|service|mount)\s*(?P<open>\()|\bweb::scope\s*(?P<scope>\()")
USED = {".py": re.compile(r"\binclude|\bregister_blueprint\b|\badd_route(?:r|s)\b|\badd_subapp\b|\bmount\(|\bMount\(|\broutes\s*=|\bRouter\(\s*\[|\.urls\b|=\s*(?:\w+\.)*\w*(?:Router|Blueprint|API|Flask|Quart|Sanic|Application|Api)\(|\badd_namespace\b|\.namespace\(|\.init_app\("), ".rs": re.compile(r"\bweb::scope\b|\.\s*(?:nest(?:_service)?|merge|configure|service|mount)\s*\(")}
SCRIPT_USED = (".use(", ".route(", ".register", ".group(", "xpress(", "Router(", "astify(", "Hono(", "Koa(", "(app)", "(app,", "(router)", "(router,", "(server)", "(server,")  # Far faster than a pattern, for the many files that have none.
REQUIRED = re.compile(r"(?:await\s+)?(?:require|import)\(\s*[\"'`](?P<path>[^\"'`$\n]+)[\"'`]\s*\)(?:\s*\.\s*(?P<name>[\w$]+))?")
NAMED = re.compile(r"(?:await\s+)?(?:new\s+)?(?P<word>[A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*)(?![\w$])(?!\s*=>)")
GIVEN = re.compile(r"(?P<what>[^\n;,]+)")
ADDRESSED = re.compile(r"(?:[pP]refix|[pP]ath|[eE]ndpoint|[rR]oute|[uU]rl)\Z")
TYPED = re.compile(r"\s*[?!]?:\s*(?P<what>\w[\w.]*)(?=\s*(?:[,)=;}\n]|\Z))")  # `orders: OrdersRoutes`
KEYWORD = re.compile(r"(\w+)\s*=(?!=)\s*")
WRITTEN = re.compile(r"(?:async\s+)?function\b|class\b")
INCLUDE = re.compile(r"(?:\w+\.)*include\s*(\()")
ROUTES = re.compile(r"(?:[(,]\s*routes\s*=(?!=)\s*|\bRouter\(\s*(?=\[))(?P<what>\[|\w+)")  # `Starlette(routes=[…])` and `Router([…])`
REST = re.compile(r"\b(?P<name>\w+)\s*=\s*(?:(?P<on>\w+)\.namespace|(?:\w+\.)*Api)\s*(?P<open>\()")  # `api = Api(blueprint)` of Flask-RESTful, and `carts = api.namespace("carts")`
JOINED = re.compile(r"(?P<name>\w+)\.init_app\s*(?P<open>\()\s*(?:app\s*=\s*)?(?P<on>\w+)")  # `api.init_app(app)`
LANGUAGES = re.compile(r"(?<![\w.])i18n_patterns\s*(?P<open>\()")
URLS = re.compile(r"(?:self\.)?(?P<word>\w+(?:\.\w+)*?)\.(?:get_)?urls\b")
CONFIGURED = r"[\w.]*\bget_app_config\(\s*[\"'](?P<label>\w+)[\"']\s*\)"
GO_FUNCTION = re.compile(r"^func\s+(?:\([^)\n]*\)\s*)?(?P<name>\w+)\s*\((?P<takes>[^{}]*?)\)[^{}\n]*\{", re.MULTILINE)
GO_CALL = re.compile(r"(?:(?<![\w.])(?P<word>[A-Za-z_]\w*(?:\.\w+)*)|(?<=[)}])\s*\.\s*(?P<last>\w+))\s*(?P<open>\()")  # `users.Register(`, and the last of `users.New(db).Register(`
GO_STRIPPED = re.compile(r"http\.StripPrefix\s*(?P<open>\()")
GO_GROUP = re.compile(r"(?P<on>\w+(?:\.\w+)*?)(?:\.(?:Group|PathPrefix|Party)\s*(?P<open>\()|\s*$)")
GO_KEPT = re.compile(r"\b(?P<name>\w+)\s*:?=\s*func\(\s*\)\s*(?P<open>\{)")  # `addLines := func() {`
GO_HANDED = re.compile(r"[(,]\s*\w+\.Group(?P<open>\()\s*\"[^\"\n]*\"\s*\)\s*[,)]")
ALLOWED = re.compile(r"[\w$.]+\.allowedMethods\s*\(")  # Of Koa, which answers for the methods that no route has.
KOA = re.compile(r"(?P<on>[\w$.]+)\.(?:routes|middleware)")  # What a router of Koa gives for the app to use.
CALLED = re.compile(r"(?:(?<![\w$.])(?P<word>[A-Za-z_$][\w$]*(?:\.[\w$]+)*)|\brequire\(\s*[\"'`](?P<path>[^\"'`\n]+)[\"'`]\s*\)(?:\.default)?)\s*$")
TEXT = re.compile(r"get(?:OrThrow|String)?|join|resolve|concat|String|toString|format|replace\w*|trim|str|string|env|\w*(?:[pP]refix|[pP]ath|[uU]rl|URL|[bB]ase|[rR]oot)|[A-Z][A-Z\d]*_[A-Z\d_]+")  # Names of what gives a text, and no function.
RUST_WEB = re.compile(r"\b(?:axum|actix_web|rocket)\b")
RUST_NAME = re.compile(r"(?:self\.)?(?:\w+::)*\w+(?![\w!:])")
LET = re.compile(r"\blet\s+(?:mut\s+)?$")
RUST_MADE = re.compile(r"(?P<type>(?:\w+::)*[A-Z]\w*)::\w+\s*(?P<open>\()")  # `orders::Api::new().router()`
RUST_LISTED = re.compile(r"(?:\w+::)*routes!\s*(?P<open>[\[(])")


class Mounts(Whole):
    """Where every router of a project hangs, as the code of each language says it."""

    def __init__(self, project: Project) -> None:
        super().__init__(project)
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
                routers = {name[0] for one in _route_files.GO_MADE.finditer(match["takes"]) for name in _go_routes.typed(match["takes"], one)}
                takes = [part.split() for part in match["takes"].split(",") if part.strip()]
                if routers:
                    self.takers[match["name"]].append((Part(name, None, match.start(), code.end(match.end() - 1) + 1), [own[0] if own[0] in routers else "" for own in takes]))
        for name in groups:
            self._go(name, self.sources.read(name))

    def _bound(self, code: _scanned_code.Code, start: int, end: int) -> bool:
        """Whether what a call hangs up is a parameter, what a loop takes in turn, a part of what a call gives or one of several, which may be any router."""
        word = NAMED.match(code.bare, start, end)
        return bool(word) and _given(code, re.split(r"\W", word["word"])[0], start)[0] in ("bound", "taken", "unclear")

    def _foreign(self, name: str, word: str) -> bool:
        """Whether a file takes a name from a package, whose code is not the project's."""
        module, own = self.modules.imports(name).get(re.split(r"\W", word)[0], ("", ""))
        return bool(module) and not self.modules.file(module, name) and not (own and self.modules.file(f"{module}/{own}", name))

    def _front(self, name: str, code: _scanned_code.Code, start: int, end: int) -> tuple[list[str], bool]:
        """The address with which a script's hanging call begins, none where a function stands there that runs in front of the routes, and whether that is certain."""
        if paths := _addresses.addresses(code, start, end, code.bare[start] in "\"'`"):
            return paths, True
        told = [path for path in (self.project.known(path, name, start) for path in _addresses.addresses(code, start, end, True)) if path.startswith("/")]
        return told, bool(told) or self._runs(name, start, end)

    def _runs(self, file: str, start: int, end: int, steps: int = 4) -> bool:
        """Whether what stands here is for certain what runs in front of the routes, and no text."""
        code = self.sources.read(file)
        word = None if _held_members.FUNCTION.match(code.bare, start, end) else NAMED.match(code.bare, start, end)
        if not word or not steps:
            return bool(steps)
        flat = code.flat(start, end)
        called, dotted = flat[word.end() - start:].strip(), "." in word["word"]
        if place := self.sources.place(word["word"], file, start):
            there = self.sources.read(place[0])
            named = re.compile(r"[\w$]+").match(there.bare, place[1])
            value = _constants.value(there, named.end()) if named else None
            if value is not None or _script_names.NAMED.match(there.bare, place[1]) and not WRITTEN.match(there.bare, place[1]):  # `const base = config.get("base")`
                value = place[1] if value is None else value
                if not _held_members.FUNCTION.match(there.bare, value):
                    return self._runs(place[0], value, there.until(value), steps - 1)
            if not called or _script_names.CLASS.match(there.bare, place[1]):
                return True
            try:
                return not any(self._text(there.text[slice(*span)]) for span in _held_members.gives_back(there, place[1]))
            except _meanings.Unsure:
                return False
        how, _, given = _given(code, word["word"], start)
        if how == "assigned" and (value := _constants.value(code, given)) is not None:
            return self._runs(file, value, code.until(value), steps - 1)
        alone = how != "imported" and (not dotted or bool(called))  # What a file of the project gives, and was not found there, may be a text.
        return how not in ("bound", "taken", "unclear") and (alone or self._foreign(file, word["word"])) and not self._text(flat)

    @staticmethod
    def _text(what: str) -> bool:
        """Whether an expression looks like one for a text: `"/v1" + path`, `config.get("base")`, `process.env.BASE`."""
        return not _held_members.FUNCTION.match(what) and (bool(re.search(r"[\"'`?]", what)) or any(TEXT.fullmatch(one) for one in re.findall(r"[\w$]+", what)))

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
            if place := (file, whole.end()) if file and whole else self.sources.place(call["word"], name, call.start("word")) if call["word"] else None:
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

    def _meant(self, word: str, near: str, steps: int = 5, at: int | None = None) -> Part | None:
        """The routes that a name of a script or of Python code stands for at a place, or at a file's top; None where it is not the project's own."""
        names = [name for name in re.split(r"\s*\.\s*", word) if name not in ("this", "self")]
        if not names or not steps:
            return None
        if re.match(r"(?:this|self)\b", word):
            return self._within(near, names, steps, at, True)
        how, start, _ = _given(self.sources.read(near), names[0], at)
        module, own = (self.modules.imported(near, names[0], start) if how == "imported" else None if how else self.modules.imports(near).get(names[0])) or ("", "")
        if not module:
            return self._within(near, names, steps, at)
        file, inside = self.modules.file(f"{module}/{own}", near) if own not in ("", "default") else None, names[1:]
        if not file:
            file, inside = self.modules.file(module, near), [*names[1:], own]
        return (self._within(file, inside, steps) or Part(file, sure=not any(name not in ("", "default") for name in inside))) if file else None

    def _within(self, file: str, names: list[str], steps: int, at: int | None = None, own: bool = False) -> Part | None:
        """What the first of these names that a file knows stands for at a place, or at its top: a router, a function, a list, or what it takes from another file.
        The first can be the `own` of a class, `this.app`, beside a variable `app`."""
        code = self.sources.read(file)
        names = [name for name in names if name not in ("", "default", "urlpatterns")]
        if not names and (given := _project_code.DEFAULT.search(code.text)) and given["same"]:
            names = [given["same"]]
        for name in names:
            if name in self.routers.named(file):  # A variable, or else a member of a class.
                place = _meanings.place(code, name if not own and _meanings.near(code, name, at) else f"this.{name}", at)
                return Part(file, name, sure=place >= 0, place=place)
            how, _, end = self.members.told(file, name, at) if own else _given(code, name, at)
            if name in self.modules.imports(file) and how in ("", "imported") and not own:
                return self._meant(name, file, steps - 1, at)
            value = end if how == "value" else _constants.value(code, end) if how == "assigned" else None
            held = [] if how or own else list(re.finditer(rf"(?<![\w$.]){re.escape(name)}\s*(?::[^=\n,{{}}]{{1,80}})?[:=](?!=)\s*(?P<what>[^\n;,]+)", code.text))
            given = GIVEN.match(code.text, value) if value is not None else TYPED.match(code.text, end) if how == "bound" else held[0] if len({one["what"] for one in held}) == 1 else None
            if given and (found := REQUIRED.match(given["what"])):
                return self._required(found, file)
            if given and (found := NAMED.match(given["what"])) and found["word"] not in _project_code.NO_NAME and (part := self._meant(found["word"], file, steps - 1, given.start("what"))):
                return part
            if given and given["what"].startswith("[") and code.python:
                return Part(file, None, given.start("what"), code.end(given.start("what")) + 1)
            if own:
                return None
            if place := self.sources.place(name, file, at):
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
            if match["how"] == "register":
                if REQUIRED.match(code.text, begins := code.begins(opening)) and not self.routers.made_at(name, begins):
                    continue  # `require("./orders").register(app)` calls a function of the project.
                for start, end, paths, sure, alone in self._registered(code, spans):
                    self._hang_script(name, code, match, paths, sure, start, end, alone=alone)
                continue
            hung, sure = spans[1:], True
            if match["how"] == "route" and not hung and code.bare[spans[0][0]] in "[{":  # `server.route({ method, path, handler })`
                self._hang(Part(name, None, *spans[0]), name, opening, [""], given=spans[0][0])
                continue
            if match["how"] == "use" and not hung:
                paths, hung = [""], spans
            else:
                paths, sure = self._front(name, code, *spans[0])
                paths, hung = (paths, hung) if paths else ([""], spans)
            if base := _script_routes.based(code, opening):
                paths = [_addresses.join_address(base, path) for path in paths]
            hung = [one for start, end in hung for one in (code.parts(start) if code.bare[start] == "[" else [(start, end)]) if not ALLOWED.match(code.bare, *one)]
            for start, end in hung[:-1]:  # `app.use("/shop", carts, orders)`, where what is no router runs in front of the last.
                word = NAMED.fullmatch(code.bare, start, end)
                if word and not self._bound(code, start, end) and (part := self._meant(word["word"], name, at=start)) and part.router:
                    self._hang(part, name, opening, paths, sure, start, shown=self._shown(code, spans, start, end, made))
            for start, end in hung[-1:]:
                self._hang_script(name, code, match, paths, sure, start, end, shown=match["how"] in ("use", "route") and self._shown(code, spans, start, end, made))

    @staticmethod
    def _shown(code: _scanned_code.Code, spans: list[tuple[int, int]], start: int, end: int, made: set[str]) -> bool:
        """Whether the door finder puts the address of this call in front of the routes on such a router of the same file: it reads no list, and only the last one."""
        return len(spans) > 1 and (start, end) == spans[-1] and code.text[start:end] in made and bool(_addresses.addresses(code, *spans[0], False))

    @staticmethod
    def _registered(code: _scanned_code.Code, spans: list[tuple[int, int]]) -> Iterator[tuple[int, int, list[str], bool, bool]]:
        """What `register(shop, { prefix: "/shop" })` of Fastify and `register({ plugin: shop, routes: { prefix: "/shop" } })` of hapi hang up, and where."""
        beside = Mounts._prefix(code, spans[1][0]) if len(spans) > 1 else (None, True)
        for start, end in code.parts(spans[0][0]) if code.bare[spans[0][0]] == "[" else spans[:1]:
            plugin = code.setting(start, "plugin")[0] if code.bare[start] == "{" else None
            own, sure = prefix, _ = Mounts._prefix(code, start) if plugin else (None, True)  # What stands beside the plugin comes first.
            if sure and not own:
                prefix, sure = beside
            yield *(plugin or (start, end)), _addresses.addresses(code, *prefix, True) if prefix else [""], sure, bool(own)

    @staticmethod
    def _prefix(code: _scanned_code.Code, start: int) -> tuple[tuple[int, int] | None, bool]:
        """Where the settings of a plugin say its address, `{ prefix: "/shop" }` or `{ routes: { prefix: "/shop" } }`, and whether they can say no other."""
        if code.bare[start] != "{":
            return None, False
        (prefix, sure), (routes, whole) = code.setting(start, "prefix"), code.setting(start, "routes")
        if prefix or not routes:
            return prefix, sure
        inner, certain = code.setting(routes[0], "prefix") if code.bare[routes[0]] == "{" else (None, False)
        return inner, whole and certain

    @staticmethod
    def _addressed(code: _scanned_code.Code, settings: list[tuple[int, int]]) -> bool:
        """Whether a plugin of a package is told at which address to answer: `{ prefix: "/files/" }`, `{ routePrefix: "/docs" }`."""
        told = code.entries(settings[0][0]) if settings and code.bare[settings[0][0]] == "{" else {}
        return any(ADDRESSED.search(key) and code.text.startswith(('"/', "'/", "`/"), start) for key, (start, _) in told.items())

    def _hang_script(self, name: str, code: _scanned_code.Code, match: re.Match[str], paths: list[str], sure: bool, start: int, end: int, **more: bool) -> None:
        """Hang what this part of a script names: a router, the function or class that makes one, or what is written there."""
        written, opening, on = code.text[start:end], match.start("open"), code.before(match.start("open"))[0]
        routes = not on or on in self.routers.made(code) or bool(_script_routes.ROUTERS.match(on))  # And not a page's `route` or a registry's `register`.
        if found := REQUIRED.match(written):
            part = self._required(found, name)
        elif self._bound(code, start, end):
            part = None
            if routes and (paths != [""] or match["how"] != "use"):
                self._lose(name, opening)
        else:
            word = NAMED.match(written)
            part = self._meant(word["word"], name, at=start) if word and word["word"] not in _project_code.NO_NAME else None
            if word and (not part or not part.sure) and (router := KOA.fullmatch(word["word"])):  # `app.use(orders.routes())`
                part = self._meant(router["on"], name, at=start) or part
            if not part and (not word or word["word"] in _project_code.NO_NAME or _route_files.MADE.match(written)):
                part = Part(name, None, start, end, sure=code.bare[start] not in "(<" or "=>" in code.bare[start:end])  # And not `(made as any).app`.
            if not part and routes and match["how"] == "route" and len(code.parts(opening)) == 2:
                self._lose(name, opening)
        if not part and routes and match["how"] == "register" and self._addressed(code, code.parts(opening)[1:]):
            self._lose(name, opening)
        if part and not part.router and match["how"] == "register" and routes:  # `fastify.register(orders)`
            whole = _script_names.WHOLE.search(self.sources.read(part.file).bare) if not part.start else None
            self._expect(part, self._taken(part.file, whole.end() if whole else part.start, 0) or "fastify")
        self._hang(part, name, opening, paths, sure, start, **more)

    def _python(self, name: str, code: _scanned_code.Code) -> None:
        """`app.include_router(shop.router, prefix="/shop")`, `path("shop/", include("shop.urls"))` and their like."""
        self._give(name, code)
        for match in REST.finditer(code.bare):
            first = next(iter(code.parts(match.start("open"))), (0, 0))
            if on := match["on"] or (re.compile(r"\w+$").match(code.bare, *first) or [""])[0]:
                self._hang(Part(name, match["name"], place=match.start("name")), name, match.start("open"), [""], on=on)
        for match in JOINED.finditer(code.bare):
            if part := self._meant(match["name"], name, at=match.start("name")):
                self._hang(part, name, match.start("open"), [""], on=match["on"])
        for match in ROUTES.finditer(code.bare):
            opening = next(code.around(match.start("what")), None)
            if opening is not None and code.bare[opening] == "(" and self.routers.made_at(name, code.begins(opening)):  # And not `app, routes = make()`
                on = next((one["name"] for one in PY_ROUTER.finditer(code.bare) if one.start("open") == opening), "")
                part = Part(name, None, match.start("what"), code.end(match.start("what")) + 1) if match["what"] == "[" else self._meant(match["what"], name, at=match.start("what"))
                self._hang(part, name, opening, [""], given=match.start("what"), on=on)
        for match in LANGUAGES.finditer(code.bare):
            if "prefix_default_language" not in code.bare[match.start("open"):code.end(match.start("open"))]:
                self._hang(Part(name, None, match.end("open"), code.end(match.start("open"))), name, match.start("open"), ["/${language}/"])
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
            by_name = match["how"] in ("include_router", "register_blueprint", "add_routes", "add_namespace")
            named = ("path",) if match["how"] == "add_namespace" else ("prefix", "url_prefix") if by_name else ("route", "regex", "path", "prefix")
            prefix = next((given[key] for key in named if key in given), None) or (plain.pop(0) if plain and not by_name else None)
            if prefix and code.bare[slice(*prefix)] == "None":
                prefix = None  # Flask takes the blueprint's own then.
            hung = plain[0] if plain else next((given[key] for key in ("router", "blueprint", "app", "routes", "view", "ns") if key in given), None)
            if not hung or not by_name and not prefix or prefix and "://" in code.text[slice(*prefix)]:  # `session.mount("https://", adapter)`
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
            self._hang(part, name, opening, paths, sure, hung[0], replaces=match["how"] in ("register_blueprint", "add_namespace") and bool(prefix))

    def _python_part(self, name: str, code: _scanned_code.Code, start: int, end: int) -> Part | None:
        if code.bare[start] in "[(":
            return Part(name, None, start, end)
        if (written := re.match(r"[\"']([\w.]+)\.(\w+)[\"']", code.text[start:end])) and (file := self.modules.file(self.modules.python(written[1], name), name)):
            return self._within(file, [written[2]], 4) or Part(file)  # `api.add_router("/events/", "events.api.router")`
        word = NAMED.match(code.text, start, end)
        return self._meant(word["word"], name, at=start) if word else None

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
        if config := re.compile(rf"{CONFIGURED}\.(?:get_)?urls\b").match(code.text, start, end):
            return self._configured(config["label"])
        if urls := URLS.match(code.bare, start, end):
            config = re.search(rf"\b{urls['word'].rpartition('.')[2]}\s*=\s*{CONFIGURED}", code.text)
            return config and self._configured(config["label"]) or self._meant(urls["word"], name, at=start)
        return self._python_part(name, code, start, end) if include else None

    def _configured(self, label: str) -> Part | None:
        """The file of the Django app with this label: `apps.get_app_config("basket")`. An app that says none has the last word of its name."""
        said, last = (re.compile(rf"^\s+{key}\s*=\s*[\"']{front}{label}[\"']", re.MULTILINE) for key, front in (("label", ""), ("name", r"(?:\w+\.)*")))
        files = [name for name, text in self.sources.code.items() if name.endswith(".py") and "Config" in text and (said.search(text) or last.search(text) and not re.search(r"^\s+label\s*=", text, re.MULTILINE))]
        return Part(files[0]) if len(files) == 1 else None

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
                self._hang(part, name, call.start(), [_addresses.join_address(front.prefix, one) for one in _addresses.addresses(code, *path, True)[:1]], given=hung[0], on=on)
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
            path = _addresses.addresses(code, *spans[0], True)[:1] if spans and (match["scope"] or match["how"] in ("nest", "nest_service", "mount")) else [""]
            if match["scope"]:
                links = [opened for _, _, opened in code.links(code.end(opening) + 1)]
                self._hang(Part(name, None, match.start(), code.end(links[-1] if links else opening) + 1), name, match.start() - 1, path, given=match.start(), shown=True, inline=True)
                continue
            for start, end in spans[1:2] if match["how"] in ("nest", "nest_service", "mount") else spans[:1]:
                self._hang_rust((name, opening, start), path, shown if match["how"] == "nest" else None, name, start, end)

    def _hang_rust(self, call: tuple[str, int, int], path: list[str], shown: set[int] | None, name: str, start: int, end: int, steps: int = 3) -> None:
        """Hang what this part of a file names. `call` says where the call stands and where it is given that, `shown` where the parts begin in front of which the
        door finder has put such an address already."""
        code = self.sources.read(name)
        if listed := RUST_LISTED.match(code.bare, start, end):
            for first, last in code.parts(listed.start("open")) if steps else ():
                self._hang_rust(call, path, shown, name, first, last, steps - 1)
            return
        if not (word := RUST_NAME.match(code.bare, start, end)):
            return

        def hang(file: str, at: int) -> None:
            self._hang(part := self._extent(file, at), *call[:2], path, given=call[2], shown=file == call[0] and at in (shown or ()))
            there = self.sources.read(file)
            for listed in RUST_LISTED.finditer(there.bare, part.start, part.end) if ".mount" not in there.bare[part.start:part.end] else ():  # Rocket's `fn routes() -> Vec<Route>`
                self._hang_rust(call, path, None, file, listed.start(), code.end(listed.start("open")) + 1, steps - 1) if steps else None

        held = [one for one in _meanings.near(code, word[0], start) if one.how != "declared"]  # A variable hides the module of its name.
        how = "" if not held else "assigned" if all(one.how == "assigned" for one in held) else held[0].how if len(held) == 1 else "unclear"
        value = _constants.value(code, held[0].end) if how == "assigned" else None
        given = RUST_NAME.match(code.bare, value) if value is not None else word
        made = RUST_MADE.match(code.bare, value if value is not None else start)
        own = next((place for link, _, _ in code.links(code.end(made.start("open")) + 1) if (place := self.sources.place(f"{made['type']}::{link}", name, start))), None) if made else None
        place = own or (self.sources.place(given[0], name, given.start()) if given and not given[0].endswith("::new") else None)
        if place:
            hang(*place)
        elif value is not None:  # `let mut users = Router::new(); users = users.route(…);`
            for one in held:
                hang(name, let.start() if (let := LET.search(code.bare, max(0, one.start - 20), one.start)) else one.start)
        elif how in ("bound", "unclear") or path != [""] and "::" in word[0] and self.sources.rust.own(word[0].split("::"), name):
            self._lose(*call[:2]) if RUST_WEB.search(code.bare) else None  # Many a type has a `merge` or a `service` of its own.
        elif path != [""] and shown is None and "Router::new" in word[0] or shown is not None:  # `.nest("/users", Router::new().route(…))`
            self._hang(Part(name, None, start, end), *call[:2], path, given=call[2], shown=shown is not None, inline=shown is not None)
