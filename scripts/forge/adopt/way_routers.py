"""Find what makes each router of a project, so that no address passes for whole that may lack its beginning.

`app = FastAPI()` starts one. A parameter, `APIRouter()` and a list of routes answer wherever a call hangs them up: `maker` says so, `Mounts` looks for that
call, and `Uses` follows the router from here to see whether anything else is done with it."""

from __future__ import annotations

from collections.abc import Iterable
import functools
from pathlib import PurePosixPath
import re
from typing import NamedTuple

from ..security import addresses as _addresses
from ..security import constants as _constants
from ..security import go_routes as _go_routes
from ..security import meanings as _meanings
from ..security import python_routes as _python_routes
from ..security import route_files as _route_files
from ..security import scanned_code as _scanned_code
from ..security import script_routes as _script_routes
from .way import Project

PY_MAKER = re.compile(r"(?:\w+\.)*(?P<maker>\w*(?:Router|Blueprint|API|Flask|Quart|Sanic|Starlette|Application|RouteTableDef)|Api|[nN]amespace(?=\(\s*[\"']))(?P<open>\()")
PY_ROUTER = re.compile(rf"^[ \t]*(?:self\.)?(?P<name>\w+)\s*(?::[^=\n]{{1,80}})?=\s*{PY_MAKER.pattern}", re.MULTILINE)
PY_WAITS = re.compile(r"Router|Blueprint|amespace|RouteTableDef|^Api$|Ninja")
MAKES = re.compile(r"Router\b|\b(?:[eE]xpress|Application|Hono|OpenAPIHono|[fF]astify\w*|Elysia|Koa\w*|polka|restify)\b|\brequire\([^()\n]*\)\s*\(")  # Without one of these no script makes a router.
EXPRESS = re.compile(r"\b(?:express|koa|koa-router|@koa/router)\b")
GO_MAKES = re.compile(r"[\w.]+\.(?:NewRouter|NewServeMux|NewMux|Default|New)\(")
IN_FRONT = re.compile(r"(?:[\w$]+\s*\??\.\s*)*$")
ROOT = re.compile(r"^\s*ROOT_URLCONF\s*=\s*[\"']([\w.]+)[\"']", re.MULTILINE)
SCRIPT_NAME = re.compile(r"^\s*FORCE_SCRIPT_NAME\s*=(?!\s*None\b)", re.MULTILINE)
TABLED = re.compile(r"\b(?:(?:re_)?path|url|i18n_patterns)\s*\Z")  # How an entry of Django's tables begins.
SERVES = re.compile(r"\bNestFactory\s*\.\s*create\s*[(<]")
# A server inside another one: `NestFactory.create(AppModule, new ExpressAdapter(inner))` or `const inner = app.getHttpAdapter().getInstance()`, and then `site.use("/nest", inner)`.
TOLD = re.compile(r"\bnew\s+(?!\w*(?:Io|Ws|Socket)\w*\()\w*Adapter\s*\(\s*(?:\w+\s*\.\s*)*(\w+)\s*[,)]")
TAKEN = re.compile(r"\b(\w+)\s*(?::[^=;(){}]{0,200})?=(?!=)[^;=]*\bgetInstance\s*\(")
GIVES_BACK = re.compile(r"\breturn\b[^;\n]{0,400}\bgetInstance\s*\(")
NAMED = re.compile(r"(\w+)\s*(?:=\s*(?:async\b\s*)?(?:function\b\s*)?)?\((?:[^()]|\([^()]*\))*\)[^(){}]*\Z")  # What a function is called, in front of its brace.
MOUNTS = re.compile(r"\.\s*(?P<how>use|route|register|mount)\s*(?P<open>\()")
NEST = re.compile(r"\b(?:create|use)(?:Express|Koa)Server\s*(?P<server>\()|\.\s*setGlobalPrefix\s*(?P<open>\()|\bRouterModule\s*\.\s*(?:register|forRoutes)\s*\(|\.\s*enableVersioning\s*\((?![^)]*\bVersioningType\s*\.\s*(?:HEADER|MEDIA_TYPE|CUSTOM)\b)")

LISTS = re.compile(r"(?<![\w$.])\w*[cC]ontrollers\s*(?=[:=](?!=))")


class Nest(NamedTuple):
    """What NestJS puts in front of every controller, whether the code proves that, the files and lines that leave some routes out of it, and the names in
    the lists of controllers: a class that no module lists answers nothing."""
    prefix: str
    sure: bool
    apart: list[tuple[str, int]]
    listed: set[str]


def _hangs(code: _scanned_code.Code, names: Iterable[str]) -> bool:
    """Whether a file hangs one of these up in a server with an address in front: `site.use(inner)` puts nothing there."""
    word = re.compile(rf"\b(?:{'|'.join(sorted(names))})\s*(?:[,()]|\Z)")
    calls = ((match["how"], code.parts(match.start("open"))) for match in MOUNTS.finditer(code.bare))
    return any(word.search(code.bare[start:end]) for how, spans in calls if how != "use" or len(spans) > 1 for start, end in spans)


def _lent(code: _scanned_code.Code) -> tuple[bool, set[str]]:
    """Whether the server on which NestJS answers hangs in another one of its file or can hang in one of another file, as far as this file tells, and the
    names by which other files can have it: what holds it, and the functions that give it back."""
    if "Adapter" not in code.bare:
        return False, set()
    told, names = ({match[1] for match in form.finditer(code.bare)} for form in (TOLD, TAKEN))
    own = {name for name in told if re.search(rf"\b{name}\s*(?::[^=;]{{1,200}})?=(?!=)", code.bare)}
    names |= own
    # Another file can import what a file exports, and what a function without a name gives back, under any name. A function can be told any server.
    free, called = own != told or bool(names and re.search(rf"\bexports?\b[^;\n]{{0,400}}\b(?:{'|'.join(names)})\b", code.bare)), set()
    for match in GIVES_BACK.finditer(code.bare):
        opening = max(0, _meanings.function_around(code, match.start())[0])
        head = code.bare[max(0, opening - 400):opening]
        named = NAMED.search(head)
        free = free or not named or bool(re.search(r"\bdefault\b[^;{}]*\Z", head))
        called.update(named.groups() if named else ())
    return free or _hangs(code, {"getInstance", *names, *called}), names | called


def nest(project: Project) -> Nest:
    """The one text that all of `setGlobalPrefix`, or `routePrefix` of routing-controllers, prove. A second one, versions in the address, modules with an
    address of their own and an app that begins with none next to one that does are not read."""
    prefixes, sure, apart, listed, folders, names = set(), True, [], set(), {True: set(), False: set()}, set()
    for name, text in project.sources.code.items():
        if PurePosixPath(name).suffix.lower() not in _route_files.JS or not re.search(r"\b(?:setGlobalPrefix|RouterModule|enableVersioning|NestFactory|routePrefix)\b|[cC]ontrollers\b", text):
            continue
        code = project.sources.read(name)
        listed.update(word for match in LISTS.finditer(code.bare) for word in re.findall(r"\w+", code.bare[match.end():code.until(match.end())]))
        lent, held = _lent(code)
        sure, names = sure and not lent, names | held
        if SERVES.search(code.bare):
            folders["setGlobalPrefix" in text].add(PurePosixPath(name).parent)
        for match in NEST.finditer(code.bare):
            if match["server"]:
                spans = [entry for span in code.parts(match.start("server")) if code.bare[span[0]] == "{" and (entry := code.entries(span[0]).get("routePrefix"))]
                if not spans:
                    continue
            else:
                spans = code.parts(match.start("open")) if match["open"] else []
            sure = sure and bool(spans)
            prefixes.update(project.known(path, name, match.start()).strip("/") for path in (_addresses.addresses(code, *spans[0], True) or ["${}"] if spans else ()))
            if len(spans) > 1 and (code.bare[spans[1][0]] != "{" or "exclude" in code.entries(spans[1][0])):
                apart.append((name, code.line(match.start())))
    if sure and names:
        used, renamed = (re.compile(rf"\b(?:{'|'.join(names)})\b{more}") for more in ("", r"\s+as\s+\w"))
        sure = not any(renamed.search(text) or _hangs(project.sources.read(name), names) for name, text in project.sources.code.items()
                       if PurePosixPath(name).suffix.lower() in _route_files.JS and used.search(text))
    alone = all(any(folder.is_relative_to(other) for other in folders[True]) for folder in folders[False] if folders[True])
    proven = alone and len(prefixes) == 1 and "${" not in "".join(prefixes)
    return Nest(f"/{prefixes.pop()}" if proven else "", sure and (proven or not prefixes), apart, listed)


def given(code: _scanned_code.Code, word: str, at: int | None = None) -> tuple[str, int, int]:
    """How and where a file gives a name, or a member such as `this.router`, what it stands for at a place, or at its top, as `meanings` says it: "imported" also
    with `require`, "unclear" where that is not certain, and "" where the file gives it nothing."""
    if not (found := _meanings.giver(code, word, at)):
        return "unclear" if _meanings.near(code, word, at) else "", 0, 0
    end = found.end if found.how != "taken" else code.closing[next(code.around(found.start))] + 1
    return "imported" if found.how in ("assigned", "taken") and _constants.REQUIRED.match(code.bare, end) else found.how, found.start, found.end


class Made(NamedTuple):
    """What gives a file a router: the call that makes it, or the name of what a function takes."""
    file: str
    start: int
    end: int
    waits: bool  # Whether its routes answer only where another call hangs it up.
    name: str = ""
    taken: bool = False
    place: int = -1  # Where it gets its name.


class On(NamedTuple):
    """The router on which something stands: the file that gives it its name, that name, and the place there, -1 where this is not certain."""
    file: str
    name: str
    place: int = -1


class Routers:
    """The names of a project's routers, and where each comes from."""

    def __init__(self, project: Project) -> None:
        self.project, self.sources = project, project.sources

    @functools.cache
    def named(self, file: str) -> set[str]:
        """The names that stand for a router in a file."""
        code = self.sources.read(file)
        if file.endswith(".py"):
            return {match["name"] for match in PY_ROUTER.finditer(code.bare)}
        return {*self.made(code), *(match["on"] for match in _script_routes.ON.finditer(code.bare))}

    @staticmethod
    @functools.cache
    def made(code: _scanned_code.Code) -> set[str]:
        return {match["name"] for made in (_script_routes.TYPED, _route_files.MADE) for match in made.finditer(code.text) if match["name"]} if MAKES.search(code.text) else set()

    @functools.cached_property
    def roots(self) -> set[str]:
        """The tables with which Django begins, as the settings name them."""
        code = self.sources.code
        named = [(name, match[1]) for name, text in code.items() if name.endswith(".py") and "ROOT_URLCONF" in text for match in ROOT.finditer(text)]
        found = {self.sources.modules.file(self.sources.modules.python(module, name), name) for name, module in named}
        return set() if any("FORCE_SCRIPT_NAME" in text and SCRIPT_NAME.search(text) for name, text in code.items() if name.endswith(".py")) else {name for name in found if name}

    @functools.cached_property
    def decorated(self) -> set[str]:
        """The names that `app.decorate("authenticate", …)` of Fastify gives an application."""
        return {match[1] for text in self.sources.code.values() if "decorate(" in text for match in re.finditer(r"\bdecorate\(\s*[\"'](\w+)[\"']", text)}

    def written(self, file: str, at: int) -> str:
        """The router on which the call stands whose arguments open here, as the file writes it: `this.app`."""
        code = self.sources.read(file)
        on, start, _ = code.before(at)
        return IN_FRONT.search(code.bare, max(0, start - 100), start)[0] + on if on else ""

    def origin(self, file: str, word: str, at: int | None = None) -> On:
        """Where a router gets the name by which a file calls it at a place, or at its top."""
        (how, start, _), name = given(self.sources.read(file), word, at), re.split(r"\W+", word)[-1]
        if how not in ("", "unclear", "imported"):
            return On(file, name, start)
        made, own = self.project.origin(file, name)
        place = -1 if how != "imported" else start if made == file else _meanings.place(self.sources.read(made), own)
        return On(made, own, place)

    def tabled(self, file: str, at: int) -> bool:
        """Whether what opens here is an entry of Django's tables, which hang by the file in which they stand."""
        code = self.sources.read(file)
        return _python_routes.django(code) and bool(TABLED.search(code.bare, max(0, at - 20), at))

    def maker(self, file: str, word: str, at: int) -> Made | None:
        """What certainly gives a file the router which it calls so at a place, or on which the call without a name stands whose arguments open here."""
        code, (head, *rest) = self.sources.read(file), re.split(r"\s*\??\.\s*", word)
        if file.endswith(".rs"):
            return Made(file, at, at, False)  # `RustUses` finds it from here.
        if file.endswith(".go"):
            return self._maker_go(file, word, at)
        if not head:
            return self.made_at(file, code.begins(at)) or self.made_at(file, code.begins(code.before(at)[1])) or self._listed(file, at)
        if head not in _meanings.SELF:
            word, rest = head, [] if code.python and rest == ["router"] else rest  # aiohttp's `app.router` has the application's own routes.
        on = self.origin(file, word, at)
        one = _meanings.giver(self.sources.read(on.file), word if on.file == file else on.name, at if on.file == file else None) if on.place >= 0 else None
        if one and one.how == "imported":  # `web.get("/orders", list)`
            return self._listed(file, at)
        if not one or head not in _meanings.SELF and rest or one.how not in ("assigned", "bound"):
            return None
        value = _constants.value(self.sources.read(on.file), one.end) if one.how == "assigned" else None
        return Made(on.file, one.start, one.end, True, on.name, True, one.start) if one.how == "bound" else self.made_at(on.file, value, on.name, one.start) if value is not None else None

    def _listed(self, file: str, at: int) -> Made | None:
        """The list around a route, or the route itself, `{ method, path, handler }`, which a call hangs up."""
        code = self.sources.read(file)
        opening = next((one for one in code.around(at) if code.bare[one] == "["), at if code.bare[at] == "{" else None)
        return None if opening is None else Made(file, opening, code.closing[opening] + 1, True)

    def default(self, file: str, word: str) -> bool:
        """Whether a router is the one that Go's `net/http` has itself, and that the project hands to nothing."""
        return file.endswith(".go") and self.sources.go.imports(file).get(word) == "net/http" and not any(".DefaultServeMux" in text for text in self.sources.code.values())

    def made_at(self, file: str, start: int, name: str = "", place: int = -1) -> Made | None:
        """The router that a call makes which begins here."""
        code = self.sources.read(file)
        start = re.compile(r"(?:await\s+)?").match(code.bare, start).end()
        if file.endswith(".py"):
            made = PY_MAKER.match(code.bare, start)
            return Made(file, start, code.end(made.start("open")) + 1, bool(PY_WAITS.search(made["maker"])), name, place=place) if made else None
        made = _route_files.MAKER.match(code.text, start)
        waits = bool(made) and "Router(" in made[0] and bool(EXPRESS.search(code.text) or EXPRESS.search(self.project.above(file)))
        return Made(file, start, code.end(made.end() - 1) + 1, waits, name, place=place) if made else None

    def _maker_go(self, file: str, word: str, at: int) -> Made | None:
        code, name = self.sources.read(file), word.rpartition(".")[2].strip()
        scope = _scanned_code.scope_at(self.go_scopes(file), name, at)
        made = _route_files.GO_MADE.match(code.bare, scope.start) if scope.end else None
        if made and (outer := made["on"] if made["group"] else made["outer"]):  # A group is a part of the router on which it stands: `r.Route("/orders", func(r chi.Router) {`
            return self._maker_go(file, outer, scope.start - 1) if _go_routes.certain(code, scope, word, at) else None
        if "." not in word and _meanings.near(code, name, at):
            if not (one := _meanings.giver(code, name, at)):
                return None
            if one.how == "bound":
                return Made(file, one.start, one.end, True, name, True, one.start)
            places = [(file, value)] if one.how == "assigned" and (value := _constants.value(code, one.end)) is not None else []
        else:  # A member of a type, or a name that the whole package has.
            near = {other: self.sources.read(other).bare for other in self.sources.go.folders.get(PurePosixPath(file).parent.as_posix(), ())}
            places = [(other, match.end()) for other, bare in near.items() for match in re.finditer(rf"(?<!\w){re.escape(name)}\s*(?::?=(?!=)|:(?!=))\s*", bare)]
        made = GO_MAKES.match(self.sources.read(places[0][0]).bare, places[0][1]) if len(places) == 1 else None
        return Made(*places[0], self.sources.read(places[0][0]).end(made.end() - 1) + 1, False, name) if made else None

    @functools.cache
    def go_scopes(self, file: str) -> list[_scanned_code.Scope]:
        return _go_routes.go_scopes(self.sources.read(file))
