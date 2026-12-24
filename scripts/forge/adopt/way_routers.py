"""Tell a router that the program starts from one that is handed over, so that no address passes for whole that may lack its beginning.

`app = FastAPI()` starts one. A parameter, what a loop takes in turn, `APIRouter()` and what a function of the project hands
back answer wherever a call hangs them up. `Mounts` looks for that call; where it finds none, `handed` says that it is missing."""

from __future__ import annotations

import functools
from pathlib import PurePosixPath
import re
from typing import NamedTuple

from ..security import addresses as _addresses
from ..security import constants as _constants
from ..security import go_routes as _go_routes
from ..security import project_code as _project_code
from ..security import route_files as _route_files
from ..security import scanned_code as _scanned_code
from ..security import script_names as _script_names
from ..security import script_routes as _script_routes
from .way import Project

PY_ROUTER = re.compile(r"^[ \t]*(?:self\.)?(?P<name>\w+)\s*(?::[^=\n]{1,80})?=\s*(?:\w+\.)*(?P<maker>\w*(?:Router|Blueprint|API|Flask|Quart|Sanic|Starlette|Application|RouteTableDef)|Api|Namespace(?=\(\s*[\"']))(?P<open>\()", re.MULTILINE)
MAKES = re.compile(r"Router\b|\b(?:[eE]xpress|Application|Hono|OpenAPIHono|[fF]astify\w*|Elysia|Koa\w*|polka|restify)\b|\brequire\([^()\n]*\)\s*\(")  # Without one of these no script makes a router.
EXPRESS = re.compile(r"\b(?:express|koa|koa-router|@koa/router)\b")
GO_MAKES = re.compile(r"[\w.]+\.(?:NewRouter|NewServeMux|NewMux|Default|New)\(")
IN_FRONT = re.compile(r"(?:[\w$]+\s*\??\.\s*)*$")
STEPS = 5  # From one name for a router to the next.
SERVES = re.compile(r"\bNestFactory\s*\.\s*create\s*[(<]")
NEST = re.compile(r"\b(?:create|use)(?:Express|Koa)Server\s*(?P<server>\()|\.\s*setGlobalPrefix\s*(?P<open>\()|\bRouterModule\s*\.\s*(?:register|forRoutes)\s*\(|\.\s*enableVersioning\s*\((?![^)]*\bVersioningType\s*\.\s*(?:HEADER|MEDIA_TYPE|CUSTOM)\b)")


class Nest(NamedTuple):
    """What NestJS puts in front of every controller, whether the code proves that, and the files and lines that leave some routes out of it."""
    prefix: str
    sure: bool
    apart: list[tuple[str, int]]


def nest(project: Project) -> Nest:
    """The one text that all of `setGlobalPrefix`, or `routePrefix` of routing-controllers, prove. A second one, versions in the address, modules with an
    address of their own and an app that begins with none next to one that does are not read."""
    prefixes, sure, apart, folders = set(), True, [], {True: set(), False: set()}
    for name, text in project.sources.code.items():
        if PurePosixPath(name).suffix.lower() not in _route_files.JS or not re.search(r"\b(?:setGlobalPrefix|RouterModule|enableVersioning|NestFactory|routePrefix)\b", text):
            continue
        code = project.sources.read(name)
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
    alone = all(any(folder.is_relative_to(other) for other in folders[True]) for folder in folders[False] if folders[True])
    proven = alone and len(prefixes) == 1 and "${" not in "".join(prefixes)
    return Nest(f"/{prefixes.pop()}" if proven else "", sure and (proven or not prefixes), apart)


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

    @functools.cache
    def waiting(self, file: str) -> set[str]:
        """The names of the routers that this file makes for another call to hang up."""
        text = self.sources.code[file]
        if file.endswith(".py"):
            return {match["name"] for match in PY_ROUTER.finditer(text) if re.search(r"APIRouter|Blueprint|Namespace", match["maker"])}
        return {match["name"] for match in _route_files.MADE.finditer(text) if "Router(" in match[0]} if EXPRESS.search(text) or EXPRESS.search(self.project.above(file)) else set()

    def written(self, file: str, at: int) -> str:
        """The router on which the call stands whose arguments open here, as the file writes it: `this.app`."""
        code = self.sources.read(file)
        on, start, _ = code.before(at)
        return IN_FRONT.search(code.bare, max(0, start - 100), start)[0] + on if on else ""

    def handed(self, file: str, word: str, at: int, steps: int = STEPS) -> bool:
        """Whether a router comes from elsewhere, so that its routes answer where that hangs it up. What nothing in the project says anything about does not."""
        head, *rest = re.split(r"\s*\??\.\s*", word)
        if not head or not steps:
            return bool(head)
        if file.endswith(".go"):
            return self._handed_go(file, word, at, steps)
        code = self.sources.read(file)
        if head in _script_names.SELF and rest:
            given = [match.end() for match in re.finditer(rf"\b(?:this|self)\s*\.\s*{re.escape(rest[0])}\s*(?::[^=\n]+)?=(?!=)\s*|^[ \t]+(?:(?:public|private|protected|readonly|static)\s+)*{re.escape(rest[0])}\s*(?::[^=\n]+)?=(?!=)\s*",
                                                           code.bare, re.MULTILINE)]
            return not given or rest[0] in self.waiting(file) or any(self._comes(file, start, steps - 1) for start in given)
        made, own = self.project.origin(file, head)
        if own in self.waiting(made):
            return True
        code = self.sources.read(made)
        how, _, end = _constants.in_force(code, own, at if made == file else None) or ("", 0, 0)
        value = _constants.value(code, end) if how == "assigned" else None
        return how in ("bound", "taken") or value is not None and self._comes(made, value, steps - 1)

    def _comes(self, file: str, start: int, steps: int) -> bool:
        """Whether what stands here is a router from elsewhere: another name of one, or what a function or class of the project gives."""
        code = self.sources.read(file)
        named = _script_names.NAMED.match(code.bare, start)
        if not named or named["word"] in _project_code.NO_NAME:
            return False
        if not named["open"]:
            return self.handed(file, named["word"], start, steps)
        front = named["word"].rpartition(".")[0].strip(" ?\t")  # `const api = app.basePath("/api")`
        return self.sources.place(named["word"], file, start) is not None or bool(front) and re.split(r"\W+", front)[-1] in self.named(file) and self.handed(file, front, start, steps)

    def _handed_go(self, file: str, word: str, at: int, steps: int) -> bool:
        code, name = self.sources.read(file), word.rpartition(".")[2].strip()
        scope = _scanned_code.scope_at(self.go_scopes(file), name, at)
        if scope.end and scope.made:
            return False
        name = scope.on or name
        how, start, _ = _constants.in_force(code, name, at) or ("", 0, 0)
        if how in ("assigned", "taken", "bound") and (scope.end or "." not in word):
            value = self.sources.go.value(file, start) if how != "bound" else None
            return not value or self._made_elsewhere(file, value[0], steps)
        given = [(other, match.end()) for other in self.sources.go.folders.get(PurePosixPath(file).parent.as_posix(), ())
                 for match in re.finditer(rf"(?<!\w){re.escape(name)}\s*(?::?=(?!=)|:(?!=))\s*", self.sources.read(other).bare)]
        return any(self._made_elsewhere(*one, steps) for one in given) if given else "." in word or bool(scope.end)

    def _made_elsewhere(self, file: str, start: int, steps: int) -> bool:
        """Whether Go gives a name or a field a router here that something else made."""
        code = self.sources.read(file)
        if GO_MAKES.match(code.bare, start):
            return False
        named = re.compile(r"\w+(?:\.\w+)*(?=\s*[\n,;}])").match(code.bare, start)
        return not named or self.handed(file, named[0], start, steps - 1)

    @functools.cache
    def go_scopes(self, file: str) -> list[_scanned_code.Scope]:
        return _go_routes.go_scopes(self.sources.read(file))
