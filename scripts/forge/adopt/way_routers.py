"""Find what makes each router of a project, so that no address passes for whole that may lack its beginning.

`app = FastAPI()` starts one. A parameter, `APIRouter()` and a list of routes answer wherever a call hangs them up: `maker` says so, `Mounts` looks for that
call, and `Uses` follows the router from here to see whether anything else is done with it."""

from __future__ import annotations

from collections.abc import Iterator
import functools
import itertools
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
from . import way_holders as _holders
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
STARTS = re.compile(r"(?:(?<![\w$])(?P<name>[\w$]+)\s*(?::[^=;(){}\n]{1,80})?=\s*)?(?:await\s+)?\bNestFactory\s*\.\s*create\s*(?:<[^(){};]{1,200}>\s*)?(?P<open>\()")
SERVER = re.compile(r"\b(?:(?:create|use)(?:Express|Koa)Server|createExecutor)\s*(?P<open>\()")  # Of routing-controllers.
NEST = re.compile(r"\.\s*setGlobalPrefix\s*(?P<open>\()|\bRouterModule\s*\.\s*(?:register|forRoutes)\s*\(|\.\s*enableVersioning\s*\((?![^)]*\bVersioningType\s*\.\s*(?:HEADER|MEDIA_TYPE|CUSTOM)\b)")
CLOSED = r"(?:[;{{}}]|(?<!\belse)(?<=[\w$)\]\"'`])[^\S\n]*\n)\s*(?P<what>(?:(?:await|void|return)\s+)?{0}\s*\.\s*close\s*\()"  # A statement that closes a server.
TRIED = re.compile(r"(?:[^/]+/)*?(?:(?:(?:[\w.-]*[-_.])?e2e(?:[-_.][\w.-]*)?|cypress|playwright)/|testing/(?!(?:src/)?main\.))")  # Where servers start for tests, beside the folders of `is_test_path`, and not an application of that name.
SET_UP = re.compile(r"\s*[?!]?\s*\.\s*(?:close|init|resolve|select|flushLogs|(?:use|set|enable)\w*|get(?!\s*[(<]\s*HttpAdapterHost\b))\s*[(<]")  # What lets no server answer.
DESCRIBED = re.compile(r"SwaggerModule\s*\.\s*\w+")
LISTS = re.compile(r"(?<![\w$.])\w*[cC]ontrollers\s*(?=[:=](?!=))")
DEEP = 100  # Brackets around a call that are looked at.


class Nest(NamedTuple):
    """What NestJS puts in front of every controller, whether the code proves that, the files and lines that leave some routes out of it, those that start a
    server without it, and the names in the lists of controllers: a class that no module lists answers nothing."""
    prefix: str
    sure: bool
    apart: list[tuple[str, int]]
    bare: list[tuple[str, int]]
    listed: set[str]


def nest(project: Project) -> Nest:
    """The one text that all of `setGlobalPrefix`, or `routePrefix` of routing-controllers, prove. A second one, versions in the address, modules with an
    address of their own and an app that begins with none next to one that does are not read."""
    (prefixes, sure), apart, begun, listed, folders = _served(project), [], [], set(), {True: set(), False: set()}
    for name, text in project.sources.code.items():
        if PurePosixPath(name).suffix.lower() not in _route_files.JS or not re.search(r"\b(?:setGlobalPrefix|RouterModule|enableVersioning|NestFactory)\b|[cC]ontrollers\b", text):
            continue
        code = project.sources.read(name)
        listed.update(word for match in LISTS.finditer(code.bare) for word in re.findall(r"\w+", code.bare[match.end():code.until(match.end())]))
        if (starts := list(_begun(project, name, code))) or "setGlobalPrefix" in text and STARTS.search(code.bare):
            folders["setGlobalPrefix" in text].add(PurePosixPath(name).parent)
            begun += starts
        for match in NEST.finditer(code.bare):
            spans = code.parts(match.start("open")) if match["open"] else []
            sure = sure and bool(spans) and not _sometimes(code, match.start("open"))
            prefixes.update(project.known(path, name, match.start()).strip("/") for path in (_addresses.addresses(code, *spans[0], True) or ["${}"] if spans else ()))
            if len(spans) > 1 and (code.bare[spans[1][0]] != "{" or "exclude" in code.entries(spans[1][0])):
                apart.append((name, code.line(match.start())))
    alone = all(any(folder.is_relative_to(other) for other in folders[True]) for folder in folders[False] if folders[True])
    proven = alone and len(prefixes) == 1 and "${" not in "".join(prefixes)
    prefix = prefixes.pop() if proven else ""
    bare = [(name, line) for name, line, gets, listens in begun if listens and not gets] if any(gets for _, _, gets, _ in begun) else []
    return Nest(f"/{prefix}" if prefix else "", sure and (proven or not prefixes), apart, bare, listed)


def _served(project: Project) -> tuple[set[str], bool]:
    """What servers of routing-controllers put in front of all that they answer, an empty text for one without `routePrefix`, and whether none can get another."""
    prefixes, sure, read = set(), True, 0
    for name, text in project.sources.code.items():
        if PurePosixPath(name).suffix.lower() not in _route_files.JS or not SERVER.search(text):
            continue
        code = project.sources.read(name)
        for match in SERVER.finditer(code.bare):
            settings = code.parts(match.start("open"))[-1:]
            prefix, certain = code.setting(settings[0][0], "routePrefix") if settings and code.bare[settings[0][0]] == "{" else (None, not settings)
            if prefix or "routing-controllers" in text:  # And not a function of the project with such a name.
                sure, read = sure and certain, read + bool(prefix)
                prefixes.update(project.known(path, name, match.start()).strip("/") for path in (_addresses.addresses(code, *prefix, True) or ["${}"] if prefix else [""]))
    return prefixes, sure or read == sum(project.sources.read(name).text.count("routePrefix") for name, text in project.sources.code.items() if "routePrefix" in text)


def _sometimes(code: _scanned_code.Code, opening: int) -> bool:
    """Whether a call runs only in some cases of its function: `if (live) app.setGlobalPrefix("api")`. One that stands too deep to tell counts as such."""
    if len(around := list(itertools.islice(code.around(opening), DEEP + 1))) > DEEP:
        return True
    within = _meanings.function_around(code, opening)[0]
    places = [code.begins(opening), *(one for one in around if one > within and code.bare[one] == "{")]
    return any(_constants.controlled(code, at) or re.search(r"(?:\belse|&&|\|\||[?:])\s*\Z", code.bare[max(0, at - 40):at]) for at in places)


def _always(code: _scanned_code.Code, at: int, function: int) -> bool:
    """Whether a statement runs in every case of its function in which nothing fails before."""
    return not _constants.controlled(code, at) and all(re.search(r"\b(?:try|finally)\s*\Z", code.bare[max(0, one - 20):one]) for one in code.around(at) if one > function)


def _unused(project: Project, file: str, name: str, at: int, steps: int = 4) -> bool:
    """Whether a server of NestJS that gets its name here answers nobody: it is only set up, described and closed, also by the functions it is given to."""
    code = project.sources.read(file)
    if not steps or not (uses := (_holders.reached(code, name) or {}).get(at)):
        return False
    for start in uses:
        end, opening = start + len(name), next(code.around(start), -1)
        if start == at or SET_UP.match(code.bare, end):
            continue
        spans = code.parts(opening) if code.bare[opening:opening + 1] == "(" else []
        if not (given := [number for number, span in enumerate(spans) if span[0] == start and _meanings.behind(code, end) >= span[1]]):
            return False
        begins = code.begins(opening)
        called = code.bare[begins:opening].strip()
        if DESCRIBED.fullmatch(called):
            continue
        place = project.sources.place(called, file, begins) if re.fullmatch(r"[\w$.]+", called) else None
        taken = _holders.takers(project.sources.read(place[0]), place[1], given[0], "") if place else []
        if len(taken) != 1 or taken[0].how != "name" or not _unused(project, place[0], taken[0].name, taken[0].start, steps - 1):
            return False
    return True


def _begun(project: Project, name: str, code: _scanned_code.Code) -> Iterator[tuple[str, int, bool, bool]]:
    """The file and line in which a script starts each server of NestJS, whether that gets a prefix there, or from what takes it in this file or in one from
    which something is imported, and whether it listens. One for tests of the others is left out, and one that is closed unused: it writes down what is there."""
    modules, code_of = project.sources.modules, project.sources.code
    if (tried := TRIED.match(name)) and not any("@Controller" in text for file, text in code_of.items() if file.startswith(tried[0])):
        return
    takers = {project.origin(name, word)[0] if own else modules.file(module, name) for word, (module, own) in modules.imports(name).items()} - {name}
    helped, times = any("setGlobalPrefix" in code_of.get(file or "", "") for file in takers), code.bare.count("setGlobalPrefix")
    for match in STARTS.finditer(code.bare):
        start, end = _meanings.function_around(code, match.start())
        body, on, behind = code.bare[start:end], re.escape(match["name"] or ""), code.end(match.start("open")) + 1
        calls = set(re.findall(rf"(?<![\w$.]){on}\s*\.\s*(\w+)\s*\(", body) if on else re.findall(r"\A\s*\)*\s*\.\s*(\w+)\s*\(", code.bare[behind:behind + 80]))
        closed = bool(on) and any(_always(code, start + one.start("what"), start) for one in re.finditer(CLOSED.format(on), body))
        if closed and not _holders.exported(code, match.start("name")) and _unused(project, name, match["name"], match.start("name")):
            continue
        handed = times > body.count("setGlobalPrefix") and bool(on) and bool(re.search(rf"[(,]\s*{on}\s*[,)]", body))
        yield name, code.line(match.start("open")), helped or handed or "setGlobalPrefix" in calls or not on and "setGlobalPrefix" in body, "listen" in calls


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
        return None if opening is None else Made(file, opening, code.end(opening) + 1, True)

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
