"""Find every way into a program: what a person, another program or the clock can start, and what it keeps.

It reads the code and never runs it. Routes come from the door finder of the security check, everything else from the
rows of `way_patterns`. What it can't read, `find` says in its gaps, so that no way in goes missing in silence."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
import fnmatch
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import tomllib
from typing import Any, NamedTuple

from . import integrity as _integrity
from . import line_mutants as _line_mutants
from . import markdown as _markdown
from . import output as _output
from . import rule_sources as _rule_sources
from . import security_data as _data
from . import security_doors as _doors
from . import way_patterns as _patterns

# Every kind, in the order a person would tell them: what is seen, what is called, what runs by itself, what is kept.
KINDS = ("page", "screen", "route", "webhook", "action", "procedure", "query", "mutation", "subscription", "rpc", "message", "command", "schedule", "job", "queue", "export", "table")
WEBHOOK = re.compile(r"web_?-?hooks?\b|(?:^|/)hooks?/", re.IGNORECASE)
ASIDE = re.compile(r"(?:^|/)(?:docs?|examples?|samples?|demos?|sandbox|fixtures?|benchmarks?|playgrounds?|\.storybook)/", re.IGNORECASE)
MANIFESTS = re.compile(r"(?:^|/)(?:package\.json|pyproject\.toml|setup\.(?:py|cfg)|requirements[\w.-]*\.txt|Pipfile|go\.mod|Cargo\.toml|Gemfile|composer\.json|pom\.xml|build\.gradle(?:\.kts)?|[\w.-]+\.csproj|mix\.exs)$")
CLASS = re.compile(r"^[ \t]*class\s+(?P<name>\w+)\s*\((?P<bases>[^)]*)\)\s*:", re.MULTILINE)
MODEL = re.compile(r"(?:^|\.)(?:models|db)\.Model$|^(?:TimeStampedModel|MPTTModel)$")
UNKEPT = re.compile(r"^\s+(?:abstract|proxy)\s*=\s*True\b", re.MULTILINE)
SCRIPT = re.compile(r"\bArgumentParser\(")
STARTED = re.compile(r"^if\s+__name__\s*==\s*[\"']__main__[\"']", re.MULTILINE)
_MARKS = r"(?:\s*#\[(?:[^\[\]]|\[[^\[\]]*\])*\])*\s*"  # Rust's attributes, over several lines.
SUBCOMMANDS = re.compile(rf"#\[derive\([^\]]*\b(?:Subcommand|Parser|StructOpt|Clap)\b[^\]]*\)\]{_MARKS}(?:pub(?:\([^)]*\))?\s+)?enum\s+(?P<name>\w+)\s*(?P<open>\{{)")
VARIANT = re.compile(rf"{_MARKS}(?P<name>[A-Z]\w*)(?:\((?:\w+::)*(?P<holds>\w+)\))?")
HOLDS = re.compile(rf"\bstruct\s+(?P<name>\w+)[^{{;]*\{{(?:(?!\n\}})[\s\S])*?\bsubcommand\b[^\n]*\]{_MARKS}(?:pub(?:\([^)]*\))?\s+)?\w+\s*:\s*(?:Option<)?(?:\w+::)*(?P<holds>\w+)")
FIELDS = re.compile(r"\btype\s+(?P<kind>Query|Mutation|Subscription)\b[^{]*(?P<open>\{)|\bextend\s+type\s+(?P<more>Query|Mutation|Subscription)\b[^{]*(?P<opened>\{)")
STAR = re.compile(r"\bexport\s*\*\s*(?:as\s+(?P<name>\w+)\s+)?from\s*[\"'](?P<module>[^\"']+)[\"']")
PUBLIC = {".go": re.compile(r"^(?:func|type)\s+(?P<name>[A-Z]\w*)", re.MULTILINE),
          ".rs": re.compile(r"^pub\s+(?:(?:async|unsafe|const)\s+)*(?:fn|struct|enum|trait|type|mod|use)\s+(?P<name>[\w:]+)", re.MULTILINE)}
MOUNTED = re.compile(r"\.(?:include_router|register_blueprint)\s*(?P<router>\()|\b(?:re_)?path(?P<django>\()|\burl(?P<old>\()")
INCLUDED = re.compile(r"\binclude\(\s*[\"'](?P<module>[\w.]+)[\"']")
APP_URLS = re.compile(r"(?:include\(\s*\(?\s*)?(?:self\.)?(?P<app>\w+)\.urls\b")  # What a Django app configuration hands out.
NAMED = re.compile(r"\bname\s*=\s*[\"']([^\"']+)|^\s*\(\s*[\"']([\w:.-]+)")
COVERED = {"GraphQL fields": ("query", "mutation"), "gRPC services": ("rpc",), "Messages over a socket": ("message",)}


class Way(NamedTuple):
    """One way in: its kind, what the project calls it, where it stands, the code behind it as far as it was found, and where that is when it stands elsewhere."""
    kind: str
    name: str
    file: str
    line: int
    text: str = ""
    behind: str = ""

    @property
    def label(self) -> str:
        """Its name without the file that tells it from others of that name."""
        return self.name.removesuffix(f" in {self.file}")

    @property
    def own(self) -> str:
        """What follows the kind or the method: an address, or a name of the project's own."""
        return self.label.partition(" ")[2]

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "file": self.file, "line": self.line, **({"behind": self.behind} if self.behind else {})}


def owns(token: str, way: Way) -> bool:
    """Whether part of a boundary covers a way in: a glob for its file, for its address when it begins with a slash, or for its name when it holds a space."""
    token = token.strip().strip("`")
    if " " in token:
        return fnmatch.fnmatchcase(way.label, token)
    if token.startswith("/"):
        return way.own.startswith("/") and (token == "/" or _rule_sources.glob_match(token.strip("/"), way.own.strip("/")))
    return _rule_sources.glob_match(token.rstrip("/"), way.file)


def kebab(name: str) -> str:
    return re.sub(r"(?<=[a-z\d])(?=[A-Z])", "-", name).replace("_", "-").lower()


def key(name: str) -> str:
    """A table's or model's name as both would write it: `order_items` and `OrderItem` are one."""
    return re.sub(r"(?<=\w{2})(?:es|s)$", "", re.sub(r"[\W_]", "", name.rpartition(".")[2]).lower())


class Project:
    """The sources with what every finder asks of them: the manifests, and any file's text without its comments."""

    def __init__(self, root: Path) -> None:
        self.sources = _doors.Sources(root)
        self.manifests = {name: self.sources.text(name) for name in self.sources.names if MANIFESTS.search(name) and not ASIDE.search(name)}
        self.packages = "\n".join(self.manifests.values())
        self.doors = _doors.doors(self.sources)

    def text(self, name: str) -> str:
        if name in self.sources.code:
            return self.sources.read(name).text
        return _line_mutants.code(self.sources.text(name), PurePosixPath(name).suffix.lower(), strings=True)

    def table(self, name: str) -> dict[str, Any]:
        """What a manifest in TOML or JSON holds, or nothing where it can't be read."""
        try:
            held = tomllib.loads(self.manifests[name]) if name.endswith(".toml") else json.loads(self.manifests[name])
        except ValueError:
            return {}
        return held if isinstance(held, dict) else {}


def _address(path: str) -> str:
    """The address a page's place stands for, without the folders that only group files."""
    return "/" + "/".join(part for part in path.split("/") if part and not re.fullmatch(r"\(.*\)|@\w+|index|_\w*", part))


def _under(prefix: str, path: str) -> str:
    """An address below another, with the slash at its end that the project writes."""
    return f"{prefix.rstrip('/')}/{path.strip('/')}{'/' if path.endswith('/') else ''}" if path.strip("/") else prefix or "/"


def _mounts(project: Project) -> dict[str, list[str]]:
    """Under which addresses other files hang the routes of a file: `app.use("/users", users)` and its like."""
    sources, found = project.sources, dict[str, list[tuple[str, str]]]()
    modules = {f"/{_doors.MODULE.sub('', name)}": name for name in sources.code}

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
        if suffix in _doors.JS and ".use(" in text:
            code = sources.read(name)
            for match in _doors.MOUNT.finditer(code.bare):
                spans = code.parts(match.start("open"))
                word = code.text[slice(*spans[-1])] if len(spans) > 1 else ""
                if re.fullmatch(r"[\w$.]+", word) and (file := behind(word, name)):
                    found.setdefault(file, []).extend((name, path) for path in _doors._paths(code, *spans[0], False))
        elif suffix == ".py" and re.search(r"\binclude|\bregister_blueprint\b|\.urls\b", text):
            code = sources.read(name)
            for match in MOUNTED.finditer(code.bare):
                spans = code.parts(match.start(match.lastgroup))
                if match["router"]:
                    prefix = _doors.PREFIX.search(code.text, match.start(), code.end(match.start("router")))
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


def _call(project: Project, door: _doors.Door) -> str:
    """The entry of Django's table that names a route, by which tests ask for it."""
    code = project.sources.read(door.file)
    entry = _doors.DJANGO.search(code.bare, code.start(door.line)) if door.file.endswith(".py") and door.method == "ALL" else None
    return code.text[entry.start():code.end(entry.start("open")) + 1] if entry and code.line(entry.start()) == door.line else ""


def _behind(project: Project, door: _doors.Door) -> str:
    """Where the function stands that a route only names, when that is another file."""
    code = project.sources.read(door.file)
    line = code.start(door.line)
    after = code.bare.find("\n", line) % (len(code.bare) + 1)
    calls = sorted(start for start, end in code.closing.items() if code.bare[start] == "(" and start < after and end > line)
    here = [start for start in calls if start >= line and len(code.parts(start)) > 1]
    spans = code.parts(here[0] if here else calls[-1]) if calls else []
    if not spans or _doors.INLINE.search(code.bare, *spans[-1]):
        return ""
    names = [word for word in _doors.WORD.findall(code.bare[slice(*spans[-1])]) if word not in _doors.NO_NAME]
    words = [part for part in re.split(r"\.|::", names[-1]) if part not in _doors.RECEIVERS] if names else []
    place = project.sources._place(words, door.file) if words else None
    return f"{place[0]}:{project.sources.line(*place)}" if place and place[0] != door.file else ""


def _routes(project: Project) -> Iterator[Way]:
    mounts = _mounts(project)
    for door in project.doors:
        if APP_URLS.match(door.text):
            continue  # It only hangs another file's routes under an address.
        text = f"{door.text}\n{door.front}\n{_call(project, door)}"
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
            for path in [_under(prefix, own) for prefix in mounts.get(door.file, ())] or [own]:
                yield Way(kind, f"{method} {path}", door.file, door.line, text, _behind(project, door))


def _pages(project: Project) -> Iterator[Way]:
    for name in project.sources.names:
        for files, needs in _patterns.PAGES if name not in project.sources.tests else ():
            if (found := files.search(name)) and needs.search(project.packages):
                yield Way("page", f"page {_address(found['path'] or '')}", name, 1, project.sources.code.get(name, "")[:_doors.BODY_CHARS])
                break


def _declared(project: Project) -> Iterator[Way]:
    """What the rows of `way_patterns` find."""
    for name in project.sources.names:
        if name in project.sources.tests or _markdown.is_test_path(name):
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
                if not own:
                    continue
                if row.kind == "page":
                    own = f"/{own}"
                elif name.endswith(".go") and row.kind == "command" and "cmd:" in match[0]:
                    own = kebab(own)
                yield Way(row.kind, f"{row.kind} {own}", name, text.count("\n", 0, match.start()) + 1, code.block(match.start()) if code else match[0])


def _decorated(project: Project) -> Iterator[Way]:
    """Python functions that a decorator turns into a command or a job."""
    names = "|".join(_patterns.DECORATED)
    for name, text in project.sources.code.items():
        if not name.endswith(".py") or not re.search(rf"^[ \t]*@(?:\w+\.)*(?:{names})\b", text, re.MULTILINE):
            continue
        code = project.sources.read(name)
        groups = {found[2]: found[1] != "click." for found in re.finditer(r"^[ \t]*@(\w+\.)group\b[^\n]*\n(?:[ \t]*@[^\n]*\n)*\s*def\s+(\w+)", code.bare, re.MULTILINE)}
        for mark in _doors.DECORATOR.finditer(code.bare):
            kind, needs = _patterns.DECORATED.get(mark["verb"], (None, None))
            if kind is None or not (needs.search(text) or needs.search(project.packages)):
                continue
            after = code.end(mark.start("open")) + 1 if mark["open"] else mark.end()
            written = re.compile(r"(?:\s*@[^\n]*(?:\n(?![ \t]*(?:@|(?:async\s+)?def\b))[^\n]*)*)*\s*(?:async\s+)?def\s+(\w+)").match(code.bare, after)
            if not written:
                continue
            said = NAMED.search(code.text[mark.start("open"):after]) if mark["open"] else None
            own = next(filter(None, said.groups())) if said else kebab(written[1]) if kind == "command" else written[1]
            group = mark["on"].rstrip(".").rpartition(".")[2]
            own = f"{kebab(group)} {own}" if kind == "command" and groups.get(group) else own
            yield Way(kind, f"{kind} {own}", name, code.line(mark.start("verb")), code.block(mark.start()))


def _programs(project: Project) -> Iterator[Way]:
    """The programs a project installs or starts: what its manifests name, and files that begin one."""
    sources = project.sources

    def way(own: str, file: str, line: int = 1) -> Way:
        return Way("command", f"command {own}", file, line, sources.code.get(file, "")[:_doors.BODY_CHARS])

    for name in project.manifests:
        held, base = project.table(name) if name.endswith((".toml", ".json")) else {}, PurePosixPath(name)
        if base.name == "package.json" and (given := held.get("bin")):
            own = str(held.get("name", "")).rpartition("/")[2]
            for command in given if isinstance(given, dict) else [own]:
                yield way(str(command), name)
        elif base.name == "pyproject.toml":
            tools = held.get("tool") if isinstance(held.get("tool"), dict) else {}
            for part in (held.get("project"), tools.get("poetry")):
                scripts = part.get("scripts") if isinstance(part, dict) else None
                for command in scripts if isinstance(scripts, dict) else ():
                    yield way(str(command), name)
        elif base.name == "Cargo.toml":
            package = held.get("package") if isinstance(held.get("package"), dict) else {}
            if (main := str(base.parent / "src/main.rs")) in sources.code:
                yield way(str(package.get("name", base.parent.name)), main)
        elif base.name in ("setup.py", "setup.cfg"):
            for found in re.finditer(r"^\s*[\"']?(?P<name>[\w.-]+)\s*=\s*[\w.]+:\w+", project.manifests[name].partition("console_scripts")[2], re.MULTILINE):
                yield way(found["name"], name)
        elif base.name == "go.mod":
            module = re.search(r"^module\s+(\S+)", project.manifests[name], re.MULTILINE)
            for file, text in sources.code.items():
                if module and file.endswith(".go") and PurePosixPath(file).parent == base.parent and (found := re.search(r"^func main\(", text, re.MULTILINE)):
                    yield way(re.sub(r"/v\d+$", "", module[1]).rpartition("/")[2], file, text.count("\n", 0, found.start()) + 1)
    for name, text in sources.code.items():
        if name.endswith(".py") and SCRIPT.search(text) and STARTED.search(text) and ".add_parser(" not in text:
            path = PurePosixPath(name)
            yield way(path.parent.name if path.stem == "__main__" else path.stem, name, text.count("\n", 0, SCRIPT.search(text).start()) + 1)
    yield from _subcommands(project)


def _subcommands(project: Project) -> Iterator[Way]:
    """The commands that Rust's clap reads from an enum, each with the command it belongs to in front."""
    found: list[tuple[str, str, Way]] = []
    above: dict[str, str] = {}  # The command that a type holds the arguments of.
    for name in project.sources.code:
        if not name.endswith(".rs") or not SUBCOMMANDS.search((code := project.sources.read(name)).text):
            continue
        for match in SUBCOMMANDS.finditer(code.text):
            for start, end in code.parts(match.start("open")):
                if variant := VARIANT.match(code.text, start, end):
                    named = re.search(r"\bname\s*=\s*\"([^\"]+)", code.text[start:variant.start("name")])
                    own = named[1] if named else kebab(variant["name"])
                    if variant["holds"]:
                        above[variant["holds"]] = own
                    found.append((match["name"], own, Way("command", "", name, code.line(variant.start("name")), code.text[start:end])))
        for held in HOLDS.finditer(code.text):
            if held["name"] in above:
                above[held["holds"]] = above[held["name"]]
    for enum, own, way in found:
        yield way._replace(name=" ".join(filter(None, ("command", above.get(enum), own))))


def _tables(project: Project) -> Iterator[Way]:
    """Tables that Django's kind of models and SQL files make, as the last file leaves them."""
    classes = [(match["name"], [base.strip() for base in match["bases"].split(",")], name, match.start()) for name, text in project.sources.code.items()
               if name.endswith(".py") for match in CLASS.finditer(text)]
    kept = {name for name, bases, _, _ in classes if any(MODEL.search(base) for base in bases)}
    while more := {name for name, bases, _, _ in classes if name not in kept and any(base.rpartition(".")[2] in kept for base in bases)}:
        kept |= more
    for own, bases, name, at in classes:
        code = project.sources.read(name)
        if own in kept and (any(MODEL.search(base) or base.rpartition(".")[2] in kept - {own} for base in bases)) and not UNKEPT.search(block := code.block(at)):
            yield Way("table", f"table {own}", name, code.line(at), block)
    made: dict[str, Way] = {}
    for name in project.sources.names:
        if not name.endswith(".sql") or _markdown.is_test_path(name):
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
        code = _doors.Code(re.sub(r"#[^\n]*|\"\"\"[\s\S]*?\"\"\"", lambda match: re.sub(r"[^\n]", " ", match[0]), raw).replace("`", " "), ".go")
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


FINDERS = (_pages, _routes, _fields, _declared, _decorated, _programs, _exports, _tables)


def find(root: Path) -> tuple[Project, list[Way], list[str]]:
    """The project, every way in by kind and place, and what this could not read."""
    project = Project(root)
    found = [way for finder in FINDERS for way in finder(project)]
    aside = [way for way in found if ASIDE.search(way.file)]
    ways = _once([way for way in found if not ASIDE.search(way.file)] or found)
    ways.sort(key=lambda way: (KINDS.index(way.kind), way.file, way.line))
    kinds = {way.kind for way in ways}
    gaps = [gap for gap in _doors.unread(project.sources, project.doors)
            if not (gap.startswith("No route was found") and "listens" not in gap) and not any(gap.startswith(what) and kinds.intersection(covers) for what, covers in COVERED.items())]
    for what, files, content, how in _patterns.GAPS:
        if any(files.search(name) and content.search(text) for name, text in project.sources.code.items()):
            gaps.append(f"{what} are not in this list: {how}.")
    if aside and len(aside) < len(found):
        folders = sorted({ASIDE.search(way.file)[0].strip("/") for way in aside})
        gaps.append(f"{_output.plural(len(aside), 'way')} in under {', '.join(folders)} left out: they show the product, they are not it.")
    if not ways and any(PurePosixPath(name).suffix.lower() in _integrity.CODE_SUFFIXES for name in project.sources.code):
        gaps.append("No way in was found: start from what the README tells people to run or call.")
    return project, ways, gaps
