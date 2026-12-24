"""Find every way into a program: what a person, another program or the clock can start, and what it keeps.

It reads the code and never runs it. Routes come from the door finder of the security check, everything else from the
rows of `way_patterns`. What it can't read, `find` says in its gaps, so that no way in goes missing in silence."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
import posixpath
import re

from ..changes import integrity as _integrity
from ..core import recognize_tests as _recognize_tests
from ..core import wording as _wording
from ..security import caller_checks as _caller_checks
from ..security import project_code as _project_code
from ..security import python_routes as _python_routes
from ..security import route_files as _route_files
from ..security import scanned_code as _scanned_code
from ..security import script_routes as _script_routes
from ..security import security_data as _data
from ..security import unread_routes as _unread_routes
from . import code_places as _places
from . import way_commands as _commands
from . import way_patterns as _patterns
from .way import ASIDE, Project, Way, kebab

# Every kind, in the order a person would tell them: what is seen, what is called, what runs by itself, what is kept.
KINDS = ("page", "screen", "route", "webhook", "action", "procedure", "query", "mutation", "subscription", "rpc", "message", "command", "schedule", "job", "queue", "export", "table")
WEBHOOK = re.compile(r"web_?-?hooks?\b|(?:^|/)hooks?/", re.IGNORECASE)
CLASS = re.compile(r"^[ \t]*class\s+(?P<name>\w+)\s*\((?P<bases>[^)]*)\)\s*:", re.MULTILINE)
MODEL = re.compile(r"(?:^|\.)(?:models|db)\.Model$|^(?:TimeStampedModel|MPTTModel)$")
KEEPS = re.compile(r"^\s+\w+\s*(?::[^=\n]+)?=\s*models\.(?:\w+Field|ForeignKey)\(", re.MULTILINE)  # A column, whatever the class is made from.
UNKEPT = re.compile(r"^\s+(?:abstract|proxy)\s*=\s*True\b", re.MULTILINE)
FIELDS = re.compile(r"\btype\s+(?P<kind>Query|Mutation|Subscription)\b[^{]*(?P<open>\{)|\bextend\s+type\s+(?P<more>Query|Mutation|Subscription)\b[^{]*(?P<opened>\{)")
STAR = re.compile(r"\bexport\s*\*\s*(?:as\s+(?P<name>\w+)\s+)?from\s*[\"'](?P<module>[^\"']+)[\"']")
PUBLIC = {".go": re.compile(r"^(?:func|type)\s+(?P<name>[A-Z]\w*)", re.MULTILINE),
          ".rs": re.compile(r"^pub\s+(?:(?:async|unsafe|const)\s+)*(?:fn|struct|enum|trait|type|mod|use)\s+(?P<name>[\w:]+)", re.MULTILINE)}
MOUNTED = re.compile(r"\.(?:include_router|register_blueprint)\s*(?P<router>\()|\b(?:re_)?path(?P<django>\()|\burl(?P<old>\()")
INCLUDED = re.compile(r"\binclude\(\s*[\"'](?P<module>[\w.]+)[\"']")
APP_URLS = re.compile(r"(?:include\(\s*\(?\s*)?(?:self\.)?(?P<app>\w+)\.urls\b")  # What a Django app configuration hands out.
PLAIN_VIEW = re.compile(r"(?:\w+\.)*(?:TemplateView|RedirectView)\b")  # Django's own, which need no code and are no door to guard.
ADDRESS = re.compile(r"[rRfFbB]{0,2}[\"'`]")
WRAPS = re.compile(r"(?:(?!(?:async|function|func|lambda)\b)[\w$.]+\()*")  # What a function that is written there is handed to: `wrap(async (req) => …)`.
ON_ERROR = re.compile(r"(?:async\s*)?(?:function\b\s*\w*\s*)?\(\s*\w+(?:\s*:[^,()]+)?(?:\s*,\s*\w+(?:\s*:[^,()]+)?){3}\s*\)")  # Express calls a function of four only when something failed.
COVERED = {"GraphQL fields": ("query", "mutation"), "gRPC services": ("rpc",), "Messages over a socket": ("message",)}


def key(name: str) -> str:
    """A table's or model's name as both would write it: `order_items` and `OrderItem` are one."""
    return re.sub(r"(?<=\w{2})(?:es|s)$", "", re.sub(r"[\W_]", "", name.rpartition(".")[2]).lower())


def _address(path: str) -> str:
    """The address a page's place stands for, without the folders that only group files."""
    return "/" + "/".join(part for part in path.split("/") if part and not re.fullmatch(r"\(.*\)|@\w+|index|_\w*", part))


def _under(prefix: str, path: str) -> str:
    """An address below another, with the slash at its end that the project writes."""
    return f"{prefix.rstrip('/')}/{path.strip('/')}{'/' if path.endswith('/') else ''}" if path.strip("/") else prefix or "/"


def _mounts(project: Project) -> dict[str, list[str]]:
    """Under which addresses other files hang the routes of a file: `app.use("/users", users)` and its like."""
    sources, found = project.sources, dict[str, list[tuple[str, str]]]()
    modules = {f"/{_project_code.MODULE.sub('', name)}": name for name in sources.code}

    def behind(word: str, near: str) -> str | None:
        module, own = sources._imported(near).get(word.partition(".")[0], ("", ""))
        ends = tuple(f"/{end.strip('/')}" for end in (f"{module}/{own}", module) if module)
        return next((name for end in ends for path, name in modules.items() if path.endswith(end) and name != near), None)

    def configured(word: str, near: str) -> str | None:
        """The file of the Django app that a name was given: `self.basket = apps.get_app_config("basket")`."""
        label = re.search(rf"\b{word}\s*=\s*[\w.]*\bget_app_config\(\s*[\"'](\w+)[\"']", sources.code[near])
        said = re.compile(rf"^\s+label\s*=\s*[\"']{label[1]}[\"']", re.MULTILINE) if label else None
        return next((name for name, text in sources.code.items() if name.endswith("apps.py") and said.search(text)), None) if said else None

    for name, text in sources.code.items():
        suffix = PurePosixPath(name).suffix.lower()
        if suffix in _route_files.JS and ".use(" in text:
            code = sources.read(name)
            for match in _script_routes.MOUNT.finditer(code.bare):
                spans = code.parts(match.start("open"))
                word = code.text[slice(*spans[-1])] if len(spans) > 1 else ""
                if re.fullmatch(r"[\w$.]+", word) and (file := behind(word, name)):
                    found.setdefault(file, []).extend((name, path) for path in _scanned_code.addresses(code, *spans[0], False))
        elif suffix == ".py" and re.search(r"\binclude|\bregister_blueprint\b|\.urls\b", text):
            code = sources.read(name)
            for match in MOUNTED.finditer(code.bare):
                spans = code.parts(match.start(match.lastgroup))
                if match["router"]:
                    prefix = _scanned_code.PREFIX.search(code.text, match.start(), code.end(match.start("router")))
                    file, path = behind(code.text[slice(*spans[0])], name) if spans else None, prefix[1] if prefix else ""
                elif len(spans) > 1 and (held := INCLUDED.match(code.text, spans[1][0]) or APP_URLS.match(code.text, spans[1][0])):
                    file = configured(held["app"], name) if "app" in held.groupdict() else next(
                        (one for path, one in modules.items() if path.endswith(f"/{held['module'].replace('.', '/')}")), None)
                    path = (re.search(r"[\"']\^?([^\"'$]*)", code.text[slice(*spans[0])]) or ["", ""])[1]
                else:
                    continue
                if file and path:
                    found.setdefault(file, []).append((name, path))

    def under(file: str, seen: tuple[str, ...] = ()) -> list[str]:
        """Each address a file hangs under, with those its parent hangs under in front."""
        return list(dict.fromkeys(_under(before, path) for parent, path in found.get(file, ()) if parent not in seen
                                  for before in under(parent, (*seen, file)) or [""]))

    return {file: under(file) for file in found}


def _given(code: _scanned_code.Code, door: _caller_checks.Door) -> list[tuple[int, int]]:
    """What the call that gives a route its address names besides, the function that answers last."""
    if door.opening is None:  # `export const POST = withUser(addItem)`
        line = code.start(door.line)
        after = code.bare.find("\n", line) % (len(code.bare) + 1)
        return next((code.parts(start) for start, end in sorted(code.closing.items(), reverse=True) if code.bare[start] == "(" and start < after and end > line), [])
    spans = code.parts(door.opening)
    if len(spans) == 1 and code.bare[spans[0][0]] == "{":  # `fastify.route({ method, url, preHandler, handler })`
        entries = code.entries(spans[0][0])
        return [entries[name] for name in (*_script_routes.FASTIFY_FIRST, "handler") if name in entries]
    if code.python and _python_routes.DJANGO_FILE.search(code.bare) and _python_routes.DJANGO.search(code.bare, code.start(door.line), door.opening + 1):
        return spans[1:2]  # What follows the view is its name.
    spans = [(start, end) for start, end in spans if not ADDRESS.match(code.text, start, end) and not (code.python and _python_routes.HANDLER_NAME.match(code.bare[start:end]))]
    if door.file.endswith(".go") and "labstack/echo" in code.text:
        return spans[1:] + spans[:1]  # Echo names what comes first last.
    return spans[:-1] if len(spans) > 1 and ON_ERROR.match(code.bare, *spans[-1]) else spans


def _behind(project: Project, door: _caller_checks.Door) -> tuple[str, str, str]:
    """Where the function or class stands that a route only names, when that is another file, its code, and all that the route names."""
    code = project.sources.read(door.file)
    spans = _given(code, door)
    inline = [bool(_scanned_code.INLINE.search(code.bare, *span)) for span in spans]
    leads = ", ".join(f"{WRAPS.match(code.bare, *span)[0]}…" if written else _places.plain(code, *span) for span, written in zip(spans, inline))
    decorates = door.opening is not None and code.bare[code.bare.rfind("\n", 0, door.opening) + 1:door.opening].lstrip().startswith("@")  # What answers stands right below.
    place = None if not spans or inline[-1] or decorates else _place_of(project, door.file, code.bare[slice(*spans[-1])])
    if door.opening is None:
        leads = ""
    if not place or place[0] == door.file:
        return "", "", leads
    return f"{place[0]}:{project.sources.line(*place)}", project.sources.read(place[0]).block(place[1]), leads


def _place_of(project: Project, file: str, text: str, further: bool = True) -> tuple[str, int] | None:
    """Where the function or class stands that this part of a file names, also through one name that the file gives it."""
    words = {match[0]: bool(re.match(r"\s*\(", text[match.end():])) for match in _project_code.WORD.finditer(text) if match[0] not in _project_code.NO_NAME}
    code = project.sources.read(file)
    for word in reversed([word for word, called in words.items() if not called] or list(words)):  # `wrap(handler)` is about the one it does not call.
        parts = [part for part in re.split(r"\.|::", word) if part not in _project_code.RECEIVERS]
        if place := project.sources._place(parts, file) if parts else None:
            return place
        given = re.search(rf"\b{parts[-1]}\s*=(?!=)\s*[^\n(]*(\()?", code.text) if parts and further else None
        if given:  # `view = get_class("shop.views", "CartView")`
            held = code.text[given.start():code.end(given.start(1)) + 1 if given[1] else given.end()].partition("=")[2]
            if place := _place_of(project, file, re.sub(r"[\"'](\w+)[\"']", r"\1", held), False):
                return place
    return None


def _plain(project: Project) -> Iterator[tuple[str, str, int, str]]:
    """The addresses for which Django only fills a template or sends the visitor elsewhere."""
    for name, text in project.sources.code.items():
        if name.endswith(".py") and PLAIN_VIEW.search(text) and _python_routes.DJANGO_FILE.search(text):
            code = project.sources.read(name)
            for match in _python_routes.DJANGO.finditer(code.bare):
                spans = code.parts(match.start("open"))
                if len(spans) > 1 and PLAIN_VIEW.match(code.bare, spans[1][0]) and (path := re.match(r"[rRfF]?[\"']\^?/?([^\"'$]*)", code.text[slice(*spans[0])])):
                    yield f"/{path[1]}", name, code.line(match.start()), code.text[match.start():code.end(match.start("open")) + 1]


def _routes(project: Project) -> Iterator[Way]:
    mounts, doors = _mounts(project), {(door.file, door.line) for door in project.doors}
    for path, name, line, text in _plain(project):
        for address in [_under(prefix, path) for prefix in mounts.get(name, ())] or [path] if (name, line) not in doors else ():
            yield Way("route", f"GET {address}", name, line, text)
    for door in project.doors:
        if APP_URLS.match(door.text):
            continue  # It only hangs another file's routes under an address.
        code = project.sources.read(door.file)
        text = f"{door.text}\n{door.front}\n{code.text[door.opening:code.end(door.opening)] if door.opening is not None else ''}"  # Django's tests ask by the name that stands there.
        if "rocedure" in door.method:
            yield Way("procedure", f"procedure {door.path}", door.file, door.line, text)
        elif not door.method.replace("|", "").isupper():
            yield Way("message" if door.method == "message" else "action", door.name, door.file, door.line, text)
        elif not door.path.startswith(("/", "$", "*")) and re.search(r"\basynq\b", project.sources.code[door.file]):
            yield Way("job", f"job {door.path}", door.file, door.line, text)
        else:
            kind = "webhook" if WEBHOOK.search(door.path) else "route"
            method = {"LOADER": "GET", "LOAD": "GET", "ACTION": "POST", "ACTIONS": "POST"}.get(door.method, door.method)
            own = door.path if re.match(r"[/$*^(]", door.path) else f"/{door.path}"
            behind, held, leads = _behind(project, door)
            for path in [_under(prefix, own) for prefix in mounts.get(door.file, ())] or [own]:
                yield Way(kind, f"{method} {path}", door.file, door.line, text if held in text else f"{text}\n{held}", behind, leads)


def _pages(project: Project) -> Iterator[Way]:
    for name in project.sources.names:
        for files, needs in _patterns.PAGES if name not in project.sources.tests else ():
            if (found := files.search(name)) and needs.search(project.packages):
                yield Way("page", f"page {_address(found['path'] or '')}", name, 1, project.sources.code.get(name, "")[:_scanned_code.BODY_CHARS])
                break


def _declared(project: Project) -> Iterator[Way]:
    """What the rows of `way_patterns` find."""
    for name in project.sources.names:
        if name in project.sources.tests or _recognize_tests.is_test_path(name):
            continue
        rows = [(row, placed) for row in _patterns.ROWS if (placed := row.files.search(name))]
        raw = project.sources.text(name) if rows else ""
        rows = [(row, placed) for row, placed in rows if row.content.search(raw) and (row.needs.search(raw) or row.needs.search(project.packages))]
        if not rows:
            continue
        text = project.text(name)
        code = project.sources.read(name) if name in project.sources.code else None
        for row, placed in rows:
            for match in row.content.finditer(text):
                given = {**placed.groupdict(), **{group: own for group, own in match.groupdict().items() if own}}
                own = " ".join((given.get("other") or given.get("name") or "").split()).strip("/ ")
                if code and match.groupdict().get("other"):
                    own = code.constant(own, own)
                if not own and row.kind != "route":
                    continue
                called = f"{row.kind} {own}"
                if row.kind == "page":
                    called = f"page /{own}"
                elif row.kind == "route":  # Everything in a folder.
                    called = f"GET /{own.removesuffix('*').strip('/')}/*".replace("//", "/")
                elif name.endswith(".go") and row.kind == "command" and "cmd:" in match[0]:
                    called = f"command {kebab(own)}"
                yield Way(row.kind, called, name, text.count("\n", 0, match.start()) + 1, code.block(match.start()) if code else match[0])


def _tables(project: Project) -> Iterator[Way]:
    """Tables that Django's kind of models and SQL files make, as the last file leaves them."""
    classes = []
    for name, text in project.sources.code.items():
        if name.endswith(".py"):
            for match in CLASS.finditer(text):
                bases = [base.strip() for base in match["bases"].split(",")]
                own = any(MODEL.search(base) for base in bases) or "models." in text and not match["name"].endswith("Mixin") and bool(KEEPS.search(project.sources.read(name).block(match.start())))
                classes.append((match["name"], bases, name, match.start(), own))
    kept = {name for name, _, _, _, own in classes if own}
    while more := {name for name, bases, _, _, _ in classes if name not in kept and any(base.rpartition(".")[2] in kept for base in bases)}:
        kept |= more
    for name, bases, file, at, own in classes:
        code = project.sources.read(file)
        if (own or any(base.rpartition(".")[2] in kept - {name} for base in bases)) and not UNKEPT.search(block := code.block(at)):
            yield Way("table", f"table {name}", file, code.line(at), block)
    made: dict[str, Way] = {}
    for name in project.sources.names:
        if not name.endswith(".sql") or _recognize_tests.is_test_path(name):
            continue
        text = project.text(name)
        events = sorted((match.start(), kind, match) for kind in ("table", "drop") for match in _data.EVENTS[kind].finditer(text))
        for at, kind, match in events:
            if kind == "table":
                own = match["name"].strip('"')
                made[own.lower()] = Way("table", f"table {own}", name, text.count("\n", 0, at) + 1, text[at:at + 2000].partition(";")[0])
            else:
                for word in re.findall(r"\w+", match["rest"]):
                    made.pop(word.lower(), None)
    yield from made.values()


def _fields(project: Project) -> Iterator[Way]:
    """What a GraphQL schema lets a caller ask for and change."""
    for name in project.sources.names:
        if not re.search(r"\.(?:graphqls?|gql|[jt]s)$", name) or name in project.sources.tests or not FIELDS.search(raw := project.sources.text(name)):
            continue
        code = _scanned_code.Code(re.sub(r"#[^\n]*|\"\"\"[\s\S]*?\"\"\"", lambda match: re.sub(r"[^\n]", " ", match[0]), raw).replace("`", " "), ".go")
        for match in FIELDS.finditer(code.text):
            opening = match.start("open") if match["open"] else match.start("opened")
            inside = code.flat(opening + 1, code.end(opening))
            for field in re.finditer(r"(?:^|\n|,)\s*(\w+)\s*(?:\(\s*\))?\s*:", inside):
                kind = (match["kind"] or match["more"]).lower()
                yield Way(kind, f"{kind} {field[1]}", name, code.line(opening + 1 + field.start(1)))


def _handed_out(project: Project, file: str, seen: set[str]) -> Iterator[tuple[str, str, int, str]]:
    """What a script exports, through the files it passes on."""
    seen.add(file)
    code = project.sources.read(file)
    for own, at, answer in project.sources.exports(file):
        yield own, file, code.line(at), answer.text
    for star in STAR.finditer(code.text):
        if star["name"]:
            yield star["name"], file, code.line(star.start()), ""
        elif star["module"].startswith(".") and (other := _entry(project, str(PurePosixPath(file).parent), star["module"])) and other not in seen:
            yield from _handed_out(project, other, seen)


def _entry(project: Project, folder: str, path: str) -> str | None:
    """The source behind a file that a package names, which may only be built later."""
    stem = re.sub(r"(?:\.d)?\.[cm]?[jt]sx?$", "", path)
    tail = re.sub(r"^(?:\./)?(?:dist|build|lib|out|es|esm|cjs)/(?:(?:esm|cjs|es|umd|src)/)*", "", stem)
    for base in (stem, f"{stem}/index", f"src/{tail}", f"{tail}", f"src/{tail}/index", "src/index", "index"):
        for suffix in (".ts", ".tsx", ".mts", ".js", ".jsx", ".mjs", ".cjs"):
            if (name := posixpath.normpath(f"{folder}/{base}{suffix}")) in project.sources.code:
                return name
    return None


def _exports(project: Project) -> Iterator[Way]:
    """What a library hands to the programs that use it."""
    code = project.sources.code
    for name in project.manifests:
        folder = PurePosixPath(name).parent
        held = project.table(name) if name.endswith("package.json") else {}
        given = held.get("main") or held.get("module") or held.get("types")
        exports = held.get("exports")
        while isinstance(exports, dict) and exports:
            exports = exports.get(".") or exports.get("import") or exports.get("default") or next(iter(exports.values()))
        if (given or exports) and not held.get("private") and (file := _entry(project, str(folder), str(exports or given))):
            for own, where, line, text in _handed_out(project, file, set()):
                yield Way("export", f"export {own}", where, line, text)
    for name, text in code.items():
        if re.fullmatch(r"(?:src/)?\w+/__init__\.py", name) and any(manifest.endswith(("pyproject.toml", "setup.py", "setup.cfg")) for manifest in project.manifests):
            listed = re.search(r"^__all__\s*(?::[^=\n]+)?=\s*[\[(]([^\])]*)", text, re.MULTILINE)
            found = re.findall(r"[\"'](\w+)[\"']", listed[1]) if listed else [
                one.split(" as ")[-1].strip() for match in re.finditer(r"^from\s+\.[\w.]*\s+import\s+(\([^)]*\)|[^\n(]+)", text, re.MULTILINE) for one in re.sub(r"#[^\n]*|[()]", "", match[1]).split(",")]
            for own in found:
                if re.fullmatch(r"[A-Za-z]\w*", own):
                    place = project.sources.definition(own, name)
                    at = re.search(rf"\b{own}\b", text)
                    yield Way("export", f"export {own}", place.file or name, project.sources.line(name, at.start()) if at and not place.file else _line_of(project, place.file, own), place.text)
    starts = {suffix: any(re.search(r"^(?:package main\b|(?:pub\s+)?(?:async\s+)?fn main\()", text, re.MULTILINE) for name, text in code.items() if name.endswith(suffix) and not ASIDE.search(name)) for suffix in PUBLIC}
    for name, text in code.items():
        suffix = PurePosixPath(name).suffix
        if suffix not in PUBLIC or starts[suffix] or suffix == ".rs" and not name.endswith("src/lib.rs") or "internal/" in name:
            continue
        for match in PUBLIC[suffix].finditer(project.text(name)):
            yield Way("export", f"export {match['name']}", name, project.sources.line(name, match.start()), project.sources.read(name).block(match.start()))


def _line_of(project: Project, file: str, own: str) -> int:
    found = re.search(rf"\b(?:def|class)\s+{own}\b", project.sources.code.get(file, ""))
    return project.sources.line(file, found.start()) if found else 1


def _once(ways: list[Way]) -> list[Way]:
    """Each way in once, under a name that no other has: where several files use the same, each says its file."""
    pages = {way.file for way in ways if way.kind == "page"}
    shown = {way.name.removeprefix("page ") for way in ways if way.kind == "page"}
    kept: dict[tuple[str, str], Way] = {}
    tables: set[str] = set()
    for way in ways:
        if way.name.startswith("GET ") and way.kind == "route" and (way.file in pages or re.search(r"\+page\.server\.[jt]s$", way.file) and way.name[4:] in shown):
            continue  # The code that fills a page is a part of it.
        if way.kind == "table" and way.file.endswith(".sql") and key(way.name[6:]) in tables:
            continue  # A migration of a model that is listed already.
        if way.kind == "table":
            tables.add(key(way.name[6:]))
        kept.setdefault((way.name, way.file), way)
    names = Counter(name for name, _ in kept)
    return [way._replace(name=f"{way.name} in {way.file}") if names[way.name] > 1 else way for way in kept.values()]


FINDERS = (_pages, _routes, _fields, _declared, _commands.decorated, _commands.subcommands, _exports, _tables)


def find(root: Path) -> tuple[Project, list[Way], list[str]]:
    """The project, every way in by kind and place, and what this could not read."""
    project = Project(root)
    found = [way for finder in FINDERS for way in finder(project)]
    found += _commands.programs(project, [way.file for way in found if way.kind == "command"])
    aside = [way for way in found if ASIDE.search(way.file)]
    ways = _once([way for way in found if not ASIDE.search(way.file)] or found)
    ways.sort(key=lambda way: (KINDS.index(way.kind), way.file, way.line))
    kinds = {way.kind for way in ways}
    gaps = [gap for gap in _unread_routes.unread(project.sources, project.doors)
            if not (gap.startswith("No route was found") and "listens" not in gap) and not any(gap.startswith(what) and kinds.intersection(covers) for what, covers in COVERED.items())]
    for what, files, content, how in _patterns.GAPS:
        if held := [name for name, text in project.sources.code.items() if files.search(name) and content.search(text) and not ASIDE.search(name)]:
            gaps.append(f"{what} are not in this list: {how} in {', '.join(held[:3])}{f' and {len(held) - 3} more' if len(held) > 3 else ''}.")
    if aside and len(aside) < len(found):
        folders = sorted({ASIDE.search(way.file)[0].strip("/") for way in aside})
        gaps.append(f"{_wording.plural(len(aside), 'way')} in under {', '.join(folders)} left out: they show the product, they are not it.")
    if not ways and any(PurePosixPath(name).suffix.lower() in _integrity.CODE_SUFFIXES for name in project.sources.code):
        gaps.append("No way in was found: start from what the README tells people to run or call.")
    return project, ways, gaps
