"""Follow a router through a project, to tell whether all is known that the program does with it.

The routes of `app = express()` answer where they say only if nothing hangs it up elsewhere. `Uses` goes from the call that makes a router to each place that
names it: to other names, into the functions that take it, out of those that give it back and into the files that import it. Each step is one that the code
proves. Whatever else a program does with a router ends in `Unsure`, also in a way that nobody thought of, and its routes are marked."""

from __future__ import annotations

from pathlib import PurePosixPath
import re

from ..security import constants as _constants
from ..security import go_names as _go_names
from ..security import meanings as _meanings
from ..security import module_files as _module_files
from ..security import route_files as _route_files
from ..security import scanned_code as _scanned_code
from ..security import script_names as _script_names
from ..security.meanings import Unsure, before, behind
from . import way_holders as _holders
from . import way_words as _words
from .way_holders import Holder, word
from .way_hung import Hangers, Part
from .way_members import Owner, classed
from .way_routers import Made

CALL = "()"  # What a call gives,
THING = "?"  # and what a package made of the router: `handler = serverless(app)`.
Path = tuple[str | int, ...]  # How an expression leads to the router: () is the router, ("()",) what a call gives, ("app",) a member, (0,) the first of several.
MOST, LOOKED = 5_000, 200_000  # Expressions that are followed for one router, and places with the name of a member that are looked at.

CALLED = re.compile(r"[ \t]*(?:<[^(){};=]*>[ \t]*)?\(")
MEMBER = re.compile(r"\s*(?:\?\.|!?\.(?!\.))\s*(?P<word>[A-Za-z_$][\w$]*)(?:[ \t]*(?:<[^(){};=]*>[ \t]*)?(?P<open>\())?")
INDEX = re.compile(r"[ \t]*(?:\?\.)?(?P<open>\[)")
NOTHING = re.compile(r"\s*(?::[^=;\n]*)?(?:[;,\n]|\Z)")  # `let server: Server;` says nothing of what that will be.
CAST = re.compile(r"!(?!=)|\s+(?:as|satisfies)\s+(?:typeof\s+)?[\w$.]+(?:<[^;()=]*?>)?(?:\[\])?|\.\(\s*\*?[\w.]+\s*\)")
GENERIC = re.compile(r"<[^<>(){};]*(?:<[^<>]*>[^<>(){};]*)*>\Z")
COMPARED = re.compile(r"[=!]==?|&&|\?(?![.?:])|(?:instanceof|is|and)\b")
RETURNED = re.compile(r"(?<![\w$.])(?:return|yield)\b")
KEYWORD = re.compile(r"(\w+)\s*=(?!=)\s*")
TEXT = re.compile(r"[rRbBfFuU]{0,2}[\"'`]")
PLAIN = re.compile(r"([\"'`])[^\"'`$]*\1")
EMPTY = re.compile(r"\(\s*\)")
PLACED = re.compile(r"[\"'`]/|\b(?:\w*_)?(?:prefix|path|base|root|script_name|url|mount)\b|(?:Prefix|Path|Base|Root|U[rR][lL]|Mount)\b|(?:PREFIX|PATH|BASE|ROOT|URL)\b")  # What may be an address beside a router.
CHANGED = re.compile(r"\.\s*(?:url|baseUrl|originalUrl|pathname|URL|Path|RawPath|RequestURI)\s*=(?!=)|\[\s*[\"'](?:PATH_INFO|SCRIPT_NAME|(?:root_|raw_)?path)[\"']\s*\]\s*=(?!=)")
UNLESS = re.compile(r"\bif\s+(?P<setting>\w+(?:\.\w+)+)\s*!=\s*\"\"\s*\{[^{}]*\Z")  # `if setting.SubURL != "" {`: without that setting the address is as the code says.


def callee(code: _scanned_code.Code, opening: int) -> tuple[int, str]:
    """Where what is called with these arguments begins and how it is written, "" where the brackets call nothing."""
    at = before(code, opening)
    if typed := GENERIC.search(code.bare, max(0, at - 200), at):
        at = before(code, typed.start())
    begins = code.begins(at)
    text = re.sub(r"\s", "", code.bare[begins:at])
    return (begins, text) if text in _words.CONTROLS or text and text not in _meanings.OPERANDS | _meanings.OPERANDS_PY | _meanings.OPERANDS_GO else (opening, "")


class Uses:
    """The way of one router through a project. `hung` says whether a call that `Mounts` read hangs it up."""

    def __init__(self, hangers: Hangers, made: Made, hung: bool) -> None:
        self.hangers, self.made, self.hung, self.looked = hangers, made, hung, 0
        self.sources, self.modules, self.members = hangers.sources, hangers.modules, hangers.members
        self.todo: list[tuple[str, int, int, Path]] = []
        self.given: list[tuple[str, str, Path, tuple[str, ...]]] = []
        self.seen: set[tuple[object, ...]] = set()
        self.names, self.places = {None, made.name}, {-1, made.place}  # What its file calls the router, and where it gets these names.
        self.passed: set[tuple[str, int]] = set()

    def know(self) -> set[tuple[str, int]]:
        """Go wherever the router goes, and say which calls that `Mounts` read name it, and where. `Unsure` names a place where the way is not known."""
        if self.made.taken:  # It is what a function takes, and hangs wherever that function is called.
            self._hold(self.made.file, _holders.holding(self.sources.read(self.made.file), self.made.start), (), self.made.start)
            self._name(self.made.file, self.made.name, self.made.start, ())
        else:
            self._follow(self.made.file, self.made.start, self.made.end, ())
        self._walk()
        return self.passed

    def _walk(self) -> None:
        while self.todo or self.given:
            if self.given:
                self._taken(*self.given.pop())
            else:
                self._goes(*self.todo.pop())

    def _follow(self, file: str, start: int, end: int, path: Path) -> None:
        if self._new(one := (file, start, end, path), start):
            self.todo.append(one)

    def _new(self, one: tuple[str, *tuple[object, ...]], at: int) -> bool:
        if one in self.seen:
            return False
        if len(self.seen) >= MOST:
            self._stop(one[0], at)
        self.seen.add(one)
        return True

    def _stop(self, file: str, at: int) -> None:
        raise Unsure(f"{file}:{self.sources.line(file, at)}")

    def _hold(self, file: str, held: list[Holder], path: Path, at: int) -> None:
        """Go on with what has a value now."""
        if not held:
            self._stop(file, at)
        for one in held:
            own = path[1:] if one.asked and path[:1] == (CALL,) else path
            if one.how == "written":
                self._follow(file, one.start, one.end, (*one.within, *own))
            elif one.how == "out":
                self._out(file, one.name, own)
            elif one.how == "pattern":
                self._pattern(file, one.start, own)
            elif one.how == "name":
                self._name(file, one.name, one.start, own)
            elif one.name in ("ServeHTTP", "__call__"):  # Whatever has this method can be hung up in place of the router.
                self._stop(file, one.start)
            else:
                self._member(file, one.name, own, self.sources.go.named(one.kind, file) if one.kind else None, self.members.owner(file, one.start))

    def _around(self, file: str, at: int, path: Path, arrow: int | None = None) -> None:
        """Go on with the function around a place, which gives the value back or stands for it."""
        self._hold(file, _holders.givers(self.sources.read(file), at, arrow), path, at)

    def _goes(self, file: str, start: int, end: int, path: Path) -> None:
        """What is done with one expression that is the router, or that leads to it by a path."""
        code = self.sources.read(file)
        while led := self._behind(file, code, start, end, path):
            end, path = led
            at, after = before(code, start), behind(code, end)
            sign, front = code.bare[at - 1:at], word(code, at)
            if front in ("await", "new"):
                start = at - len(front)
            elif code.suffix == ".go" and sign in ("&", "*"):
                start = at - 1
            elif sign == "(" and code.bare[after:after + 1] == ")" and not callee(code, at - 1)[1]:
                start, end = at - 1, after + 1
            else:
                self._used(file, code, start, end, path)
                return

    def _behind(self, file: str, code: _scanned_code.Code, start: int, end: int, path: Path) -> tuple[int, Path] | None:
        """Where an expression ends with the members and calls behind it that lead on to the router, None where they lead to something else."""
        bare, kind, asked = code.bare, "script" if code.script else code.suffix, (file, start, end, path)
        while True:
            opened, member, index = CALLED.match(bare, end), MEMBER.match(bare, end), INDEX.match(bare, end)
            if not code.python and (cast := CAST.match(bare, end)):
                end = cast.end()
            elif opened:
                close = code.end(opened.end() - 1) + 1
                if path[:1] == (CALL,):
                    end, path = close, path[1:]
                elif not path and self._read(file, code, start, end) or path in ((), (THING,)) and self._asked(file, code, start, opened.end() - 1, path):
                    return None  # `addOrders(app)`, or `app(req, res)`.
                elif path == (THING,):
                    end = close
                else:
                    self._stop(file, end)
            elif index:
                close = code.end(index.start("open")) + 1
                if code.python and not path or path[:1] == (THING,):
                    return None  # `app["db"] = db`
                if path or not CALLED.match(bare, close):
                    self._stop(file, end)
                end = code.end(CALLED.match(bare, close).end() - 1) + 1  # `app[method]("/orders", list)`
            elif not member:
                return end, path
            elif path and path[0] != THING:
                if member["word"] in _words.LATER:
                    self._stop(file, end)
                if member["word"] != path[0]:
                    return None
                end, path = member.end("word"), path[1:]
            else:
                name, opening = member["word"], member.start("open")
                spans = code.parts(opening) if opening >= 0 else []
                close = member.end("word") if opening < 0 else code.end(opening) + 1
                if not spans and (name in _words.KEEPS or name in ("Handler", "ServeHTTP")):
                    end, path = close, (0,) if name == "BuildMux" else path
                elif path:
                    if self._beside(code, next(code.around(start), None), start):
                        self._stop(file, start)
                    return None  # What a package made of the router has more to it.
                elif name == "basePath" and start != self.made.start and not MEMBER.match(bare, close):
                    self._stop(file, end)  # `const api = app.basePath("/api")` has an address that the routes on it don't show.
                elif spans and name in _words.SAME[kind] and not (name == "get" and len(spans) == 1 and TEXT.match(bare, spans[0][0])) or name in ("basePath", "prefix") and code.script and len(spans) == 1 and PLAIN.fullmatch(code.text, *spans[0]):
                    end = close
                elif name in _words.KEEPS or name == "ServeHTTP":
                    if not self._asked(file, code, start, opening, path):
                        self._stop(file, end)
                    return None
                elif (name in _words.OTHER[kind] | _words.SAME[kind] or code.script and name in self.hangers.routers.decorated or kind == ".go" and _meanings.GIVES.match(bare, close)) and not (start == self.made.start and file == self.made.file and spans and name not in ("listen", "Run")):
                    self.hangers.idle.add(asked)
                    return None  # And `engine.RemoveExtraSlash = true` sets a field.
                else:
                    self._stop(file, end)

    def _read(self, file: str, code: _scanned_code.Code, start: int, end: int) -> bool:
        """Whether a call of the function that takes the router was read, and gives it one."""
        name = _holders.WORD.search(code.bare, start, end)
        front = before(code, before(code, name.start()) - 1) if name else end  # Where `.Register(` begins behind `users.New(db)`.
        return self.made.taken and any(one.near == file and one.at in (start, front, before(code, end), code.bare.find("(", end)) and one.start <= self.made.start < one.end
                                       and one.router in self.names for one in self.hangers.hung[self.made.file])

    def _asked(self, file: str, code: _scanned_code.Code, start: int, opening: int, path: Path) -> bool:
        """Whether a call hands the router a request as it came: `app(req, res)`. The function around it stands for the router then."""
        for span in code.parts(opening):
            head = re.compile(r"[\w$]+(?=(?:\.[\w$]+)*\s*\Z)").match(code.bare, *span)
            held = _meanings.near(code, head[0], span[0]) if head else []
            if len(held) != 1 or held[0].how != "bound":
                return False
        for changed in CHANGED.finditer(code.text):
            setting = UNLESS.search(code.text, max(0, changed.start() - 300), changed.start())
            if not setting or not self.hangers.project.known(f"${{{setting['setting']}}}", file, changed.start()).startswith("$"):
                return False
        self._around(file, start, path)
        return True

    def _beside(self, code: _scanned_code.Code, opening: int | None, at: int) -> bool:
        """Whether an address may stand beside this in the call that is given it."""
        return opening is not None and code.bare[opening] == "(" and any(PLACED.search(code.text, *one) for one in code.parts(opening) if not one[0] <= at < one[1])

    def _used(self, file: str, code: _scanned_code.Code, start: int, end: int, path: Path) -> None:
        """What is done with a whole expression."""
        bare, at, after = code.bare, before(code, start), behind(code, end)
        sign, two, front, inner = bare[at - 1:at], bare[at - 2:at], word(code, at), next(code.around(start), None)
        read = self.hangers.followed[file].get(start, [])
        held = any(self._holds(part, bare[start:end]) for part in read)
        if held and self.hung:
            self.passed.add((file, start))
            return
        if read and not held:
            if path and all(part.sure for part in read):
                return  # It hangs up something else that this leads to.
            self._stop(file, start)
        if sign == "!" or two in ("==", "!=") or front in _words.ASKS or COMPARED.match(bare, after):
            return
        returned = [one.end() for one in RETURNED.finditer(bare, bare.rfind("\n", 0, start) + 1, start)]
        if returned and not re.sub(r"[\w$.\s&*()\[\]{}]*,", "", ahead := code.flat(returned[-1], start)).strip():
            several = not code.script and ("," in ahead or bare[after:after + 1] == ",")
            self._around(file, start, (CALL, ahead.count(","), *path) if several else (CALL, *path))
        elif two == "=>":
            self._around(file, start, (CALL, *path), at - 2)
        elif front == "default":
            self._out(file, "default", path)
        elif sign == "=" and bare[at - 2:at - 1] not in tuple("+-*/|&?%^<>") and not (code.python and inner is not None):
            self._assigned(file, code, start, end, path)
        elif inner is not None and bare[inner] == "(":
            self._argument(file, code, inner, start, end, path)
        elif inner is not None and bare[inner] == "{" and not code.python and (re.search(r"[\w\]]\Z", bare[:inner]) if code.suffix == ".go" else inner in _meanings.literal(code, inner + 1)[0]):
            self._entry(file, code, inner, start, path)
        elif not _holders.alone(code, start):
            self._stop(file, start)

    def _holds(self, part: Part, said: str) -> bool:
        """Whether what a call hangs up is this router, by its name or as the part of a file in which it is made. Of a class it is the member that is said."""
        if part.file != self.made.file or not part.start <= self.made.start < part.end or part.router not in self.names or part.place not in self.places:
            return False
        code, member = self.sources.read(part.file), re.search(r"\.\s*([\w$]+)\Z", said)
        return not (part.router is None and member and classed(code, part.start)) or member[1] in self.names

    def _entry(self, file: str, code: _scanned_code.Code, opening: int, start: int, path: Path) -> None:
        """What an object or a struct has under a name: `{ app, server }`, `&http.Server{Handler: r}`, and what a script exports so."""
        bare, span = code.bare, next((one for one in code.parts(opening) if one[0] <= start < one[1]), None) or self._stop(file, start)  # `{ .x.app }`, half typed
        key = re.compile(r"[\"']?(?P<key>[\w$]+)[\"']?\s*:\s*(?P<value>)").match(code.text, *span)
        own = key["key"] if key else bare[slice(*span)]
        if start != (key.start("value") if key else span[0]) or not key and (code.suffix == ".go" or not re.fullmatch(r"[\w$]+(?:\s+as\s+[\w$]+)?", own)):
            self._stop(file, start)
        if code.suffix == ".go":
            self._member(file, own, path, self.sources.go.named(re.compile(r"[\w.\[\]*&]+\Z").search(bare, max(0, opening - 100), opening)[0].lstrip("&*[]"), file))
        elif word(code, before(code, opening)) == "export":  # `export { app as api }`
            self._out(file, own.split()[-1], path)
        else:
            self._follow(file, opening, code.closing[opening] + 1, (own, *path))

    # Into functions

    def _argument(self, file: str, code: _scanned_code.Code, opening: int, start: int, end: int, path: Path) -> None:
        """What a call does with the router that it is given."""
        begins, called = callee(code, opening)
        if called in _words.CONTROLS:
            return
        spans, last = code.parts(opening), re.split(r"\W+", called)[-1]
        if (number := next((at for at, one in enumerate(spans) if one[0] <= start < one[1]), None)) is None:
            self._stop(file, start)
        key = KEYWORD.match(code.bare, *spans[number]) if code.python else None
        if not called or start != (key.end() if key else spans[number][0]) or behind(code, end) < spans[number][1]:
            self._stop(file, start)
        if place := self._place(file, code, begins, opening, called):
            there = self.sources.read(place[0])
            self._hold(place[0], _holders.takers(there, place[1], number, key[1] if key else ""), path, place[1])
            if code.python and _script_names.CLASS.match(there.bare, place[1]):  # What it makes can answer in place of the router.
                self._follow(file, begins, code.closing[opening] + 1, (THING,))
            return
        own, placed = self._own(file, code, begins, called), self._beside(code, opening, start) or bool(path) and path != (THING,) and bool(PLACED.search(code.text, start, end))
        if own and last in self.sources.defined:
            self._stop(file, start)
        if last in _words.STARTS or last in _words.TOLD or last in _words.SERVES and not placed or code.suffix == ".go" and last in _words.HANDLES:
            return
        if placed or own and not (code.suffix == ".go" and last in _words.WRAPS):
            self._stop(file, start)
        self._follow(file, begins, code.closing[opening] + 1, (THING,))

    def _place(self, file: str, code: _scanned_code.Code, begins: int, opening: int, called: str) -> tuple[str, int] | None:
        """Where the project writes the function that is called here."""
        if code.suffix == ".go":
            places = self.sources.go.called(file, opening)
            return places[0] if len(places) == 1 else None
        if required := _module_files.REQUIRED.fullmatch(code.text, begins, before(code, opening)):
            other = self.modules.file(self.modules.script(required["path"], file), file)
            whole = _script_names.WHOLE.search(self.sources.read(other).bare) if other else None
            return (other, whole.end()) if whole else None
        return self.sources.place(called, file, begins) if re.fullmatch(r"[\w$.?!]+", called) else None

    def _own(self, file: str, code: _scanned_code.Code, begins: int, called: str) -> bool:
        """Whether a function may be the project's own. It is not where it comes from a package."""
        head = re.match(r"[\w$]*", called)[0]
        if code.suffix == ".go":
            return head not in self.sources.go.imports(file) or self.sources.go.package(head, file) is not None or bool(_meanings.near(code, head, begins))
        if required := _module_files.REQUIRED.match(code.text, begins):
            return self.modules.script(required["path"], file).startswith("/")
        return not self.modules.imports(file).get(head, ("/", ""))[0] or self.modules.imports(file).get(head, ("/", ""))[0].startswith("/")

    # Where a value goes

    def _assigned(self, file: str, code: _scanned_code.Code, start: int, end: int, path: Path) -> None:
        """`const app = …`, `this.app = …`, `module.exports = …`, `{ app } = …` and `app, err := …`."""
        bare, stop = code.bare, before(code, start) - 1
        if not code.script and (code.suffix == ".go" or "," in code.flat(bare.rfind("\n", 0, start) + 1, stop)):
            targets, number = self._several(file, code, stop, start, path)
            place, path = targets[number], path[1:] if path and isinstance(path[0], int) else path
            if place is None:
                return
        else:
            value = behind(code, stop + 1)
            place = next(((one.start(), one[0]) for one in re.compile(r"[A-Za-z_$][\w$]*").finditer(bare, max(bare.rfind(";", 0, stop), 0, stop - 400), stop) if _constants.value(code, one.end()) == value), None)
            if place is None and (close := before(code, stop) - 1) in code.opening and bare[close] == "}":
                self._pattern(file, code.opening[close], path)
                return
            if place is None and word(code, before(code, stop)) == "export":  # `export = app`
                self._out(file, "=", path)
                return
            if place is None:
                self._stop(file, start)
        at, name = place
        front, inner = before(code, at), next(code.around(at), None)
        whole = code.begins(at + len(name)) if bare[front - 1:front] == "." else at
        if whole != at:
            holder = re.sub(r"\s", "", bare[whole:front - 1])
            if holder in ("global", "globalThis"):  # Every file has that then, by its name alone.
                self._stop(file, at)
            if code.script and (holder in ("exports", "module.exports") or (holder, name) == ("module", "exports")):
                self._out(file, "=" if holder == "module" else name, path)
            else:
                self._member(file, name, path, self.members.kind(file, whole, front - 1), self.members.owner(file, at, holder))
        elif code.script and inner is not None and bare[inner] == "{" and _meanings.CLASSED.search(bare, max(0, inner - 300), inner) or code.python and _constants.block_around(code, at)[2].startswith("class"):
            self._member(file, name, path, None, self.members.owner(file, at))
        else:
            self._name(file, name, at, path)
        if bare[before(code, whole) - 1:before(code, whole)] == "=":  # `const app = module.exports = express()`
            self._follow(file, whole, end, path)

    def _several(self, file: str, code: _scanned_code.Code, stop: int, start: int, path: Path) -> tuple[list[tuple[int, str] | None], int]:
        """The names in front of `=` or `:=`, each with its place, None for `_`, and the number of the one that gets this value."""
        front = re.compile(r"(?:.*[;{])?\s*(?:\b(?:if|for|switch|case|var|const)\b\s*)?").match(code.bare, code.bare.rfind("\n", 0, stop) + 1, stop).end()
        targets: list[tuple[int, str] | None] = []
        for one in code.bare[front:stop].rstrip(":").split(","):
            named = re.compile(r"\s*\*?(?:\w+\s*\.\s*)*(?P<name>\w+)(?:\s+[\w.*\[\]]+)?\s*\Z").match(one)
            if not named:
                self._stop(file, start)
            targets.append(None if named["name"] == "_" else (front + named.start("name"), named["name"]))
            front += len(one) + 1
        number = path[0] if path and isinstance(path[0], int) else code.flat(stop + 1, start).count(",")
        if number >= len(targets):
            self._stop(file, start)
        return targets, number

    def _pattern(self, file: str, opening: int, path: Path) -> None:
        """What `{ app: api, server }` takes out of the value that has the router."""
        code = self.sources.read(file)
        if not path or path[0] == CALL or isinstance(path[0], int):
            self._stop(file, opening)
        for start, end in code.parts(opening):
            named = re.compile(r"(?P<key>[\w$]+)(?:\s*:\s*(?P<name>[\w$]+))?(?=\s*(?:=(?!=)|\Z))").match(code.bare, start, end)
            if not named:
                self._stop(file, start)
            if path[0] in (named["key"], THING):
                self._name(file, named["name"] or named["key"], named.start("name" if named["name"] else "key"), path if path[0] == THING else path[1:])

    def _name(self, file: str, name: str, at: int, path: Path, within: tuple[str, ...] = ()) -> None:
        """All that a program does with a name that is given the value at a place of a file."""
        code = self.sources.read(file)
        if file == self.made.file and not path:
            self.names.add(name)
            self.places.add(at)
        self._mentioned(file, code, name, at, path, within)
        if _holders.exported(code, at) if code.script else any(one.start == at and (one.first, one.last) == _meanings.WHOLE for one in _meanings.mentions(code, name)):
            self._packaged(file, name, path) if code.suffix == ".go" else self._out(file, name, path, within)

    def _mentioned(self, file: str, code: _scanned_code.Code, name: str, at: int | None, path: Path, within: tuple[str, ...] = ()) -> None:
        """All that a file does with a name that is given the value at a place of it, or that another file gives it."""
        bare, given, reached = code.bare, {one.start: one for one in _meanings.mentions(code, name)}, _holders.reached(code, name)
        if reached is None or at is not None and (at not in given or code.script and not any(one.own for one in given.values())):
            self._stop(file, at or 0)  # `app = express()` with no `let app` gives every file that name.
        imports = self.modules.statements(file) if code.suffix != ".go" else ()
        for start in reached.get(-1 if at is None else at, ()):
            end, front, inner = start + len(name), before(code, start), next(code.around(start), None)
            if bare[front - 1:front] == "." and bare[front - 3:front] != "..." or any(one.start <= start < one.end for one in imports):
                continue
            if start in given:
                if given[start].how == "unclear" and not (_meanings.declares(code, start) and NOTHING.match(bare, end)):
                    self._stop(file, start)
                if code.script and _holders.exported(code, start):  # `export let app: Express;`
                    self._out(file, name, path, within)
                continue
            entry = inner is not None and (bare[inner] == "{" and re.compile(r"\s*\??:(?![:=])").match(bare, end) and (bare[front - 1:front] in tuple("{,;") or "\n" in bare[front:start])
                                           or code.python and bare[inner] == "(" and re.compile(r"\s*=(?!=)").match(bare, end))
            if not entry:
                self._follow(file, start, end, path)

    def _member(self, file: str, name: str, path: Path, kind: _go_names.Kind | None = None, owner: Owner | None = Owner()) -> None:
        """Every use of a member of this name but for what is proven to be another. `owner` is the class that gives it the value, None where that can be any."""
        go = file.endswith(".go")
        if (file, name, kind, path, owner) in self.seen or kind and (kind.package, kind.name) == ("net/http", "Server"):
            return
        self.seen.add((file, name, kind, path, owner))
        if file == self.made.file and not path:
            self.names.add(name)
        suffixes = (".go",) if go else (".py",) if file.endswith(".py") else (*_route_files.JS, *_module_files.FRAMES)
        near = self.sources.go.folders[PurePosixPath(file).parent.as_posix()] if go and not name[0].isupper() else self.sources.code
        for other in (one for one in near if one.endswith(suffixes) and name in self.sources.code.get(one, "")):
            code = self.sources.read(other)
            for opening, value in _meanings.picked(code, name) if code.script else ():
                if self.members.reach(file, other, value):
                    self._pattern(other, opening, (name, *path))
            for said in re.finditer(rf"\[\s*([\"'`]){re.escape(name)}\1\s*\]", code.text) if code.script else ():
                if (begins := code.begins(said.end())) < said.start() and self.members.reach(file, other, begins):
                    self._follow(other, begins, said.end(), path)  # `made["app"]`
            for said in re.finditer(rf",\s*([\"']){re.escape(name)}\1", code.text) if code.python else ():
                if (opening := next(code.around(said.start()), None)) is not None and word(code, opening) == "getattr":
                    self._stop(other, opening)  # `getattr(made, "app")`
            self.looked += len(places := code.words.get(name, ()))
            if self.looked > LOOKED:
                self._stop(other, places[0])
            for start in places:
                front, end, begins = before(code, start), start + len(name), code.begins(start + len(name))
                if other != self.made.file and (other, begins, end, path) in self.hangers.idle:
                    continue
                if word(code, ahead := before(code, begins)) == "new":
                    begins = ahead - len("new")  # `new Shop().app`
                if code.bare[front - 1:front] != "." or code.bare[front - 3:front] == "..." or _meanings.GIVES.match(code.bare, end) or path[:1] != (CALL,) and EMPTY.match(code.bare, end):
                    continue  # It is no member, it gets a value here, or it is a method.
                if owner and self.members.another(other, begins, front - 1, name, owner):
                    continue
                on = re.sub(r"\s", "", code.bare[begins:front - 1])
                if on not in ("exports", "module.exports") and not (go and (on in self.sources.go.imports(other) or self.members.apart(kind, self.members.kind(other, begins, front - 1), name))):
                    self._follow(other, begins, end, path)

    def _packaged(self, file: str, name: str, path: Path) -> None:
        """All that the other files of a project do with a name of a package of Go."""
        folder = PurePosixPath(file).parent.as_posix()
        for other in (one for one in self.sources.code if one.endswith(".go") and one != file and name in self.sources.code[one]):
            code, near = self.sources.read(other), PurePosixPath(other).parent.as_posix() == folder
            for start in code.words.get(name, ()):
                front, end = before(code, start), start + len(name)
                if code.bare[front - 1:front] == ".":
                    begins = code.begins(end)
                    if not near and self.sources.go.package(code.bare[begins:front - 1].strip(), other) == folder:
                        self._follow(other, begins, end, path)
                elif near and not _meanings.near(code, name, start) and not re.compile(r"[ \t]*:(?!=)").match(code.bare, end):
                    self._follow(other, start, end, path)

    def _out(self, file: str, name: str, path: Path, within: tuple[str, ...] = ()) -> None:
        """Go on with what a file hands out under a name: "=" is what `module.exports =` gives. `within` are the modules that `path` leads through."""
        if self._new((file, name, path), 0):
            self.given.append((file, name, path, within))

    def _taken(self, file: str, name: str, path: Path, within: tuple[str, ...]) -> None:
        """All that other files do with what this one hands out."""
        for other in self.modules.importers.get("/" + _module_files.MODULE.sub("", file), ()):
            code = self.sources.read(other)
            for one, local in self.modules.taken(other).get(file, ()) if other != file else ():
                if (way := self._way(file, name, path, *one.names[local], other)) is None or (whole := len(way) > len(path)) and file in within:
                    continue  # Two modules that import each other: nobody writes `app.blog.app.blog`.
                through = (*within, file) if whole else within
                if one.exported:
                    self._out(other, local, way, through)
                    continue
                head, *rest = local.split(".")
                place = next((given.start for given in _meanings.mentions(code, head) if one.start <= given.start < one.end), None)
                if place is None:
                    self._stop(other, one.start)
                self._name(other, head, place, (*rest, *way), through)
            if name not in ("default", "=") and any(self.modules.file(star, other) == file for star in self.modules.stars(other)):
                if code.python:
                    self._mentioned(other, code, name, None, path, within)
                self._out(other, name, path, within)
            for found in self.modules.required(other).get(file, ()) if code.script else ():
                if found["how"] == "import" and word(code, before(code, found.start())) != "await":
                    self._stop(other, found.start())
                self._follow(other, found.start(), found.end(), path if name in ("=", "default") else (name, *path))

    def _way(self, file: str, name: str, path: Path, module: str, own: str, near: str) -> Path | None:
        """The path to the router from what a file takes from a module under a name, None where that is something else."""
        if self.modules.file(module, near) != file:
            return (name, *path) if near.endswith(".py") and own and self.modules.file(f"{module}/{own}", near) == file else None
        if own == name or name == "=" and own in ("", "default"):
            return path
        if name == "=":
            return path[1:] if path[:1] == (own,) else None
        return (name, *path) if own in ("", "default") else None
