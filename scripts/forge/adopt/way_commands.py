"""Find the commands and jobs of a program: what its manifests install, what decorators declare and what Rust's clap reads."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import PurePosixPath
import re

from ..security import python_routes as _python_routes
from ..security import scanned_code as _scanned_code
from . import way_patterns as _patterns
from .way import Project, Way, by_constant, kebab
from .way_groups import Clicked

SCRIPT = re.compile(r"\bArgumentParser\(")
STARTED = re.compile(r"^if\s+__name__\s*==\s*[\"']__main__[\"']", re.MULTILINE)
_MARKS = r"(?:\s*#\[(?:[^\[\]]|\[[^\[\]]*\])*\])*\s*"  # Rust's attributes, over several lines.
SUBCOMMANDS = re.compile(rf"#\[derive\([^\]]*\b(?:Subcommand|Parser|StructOpt|Clap)\b[^\]]*\)\]{_MARKS}(?:pub(?:\([^)]*\))?\s+)?enum\s+(?P<name>\w+)\s*(?P<open>\{{)")
VARIANT = re.compile(rf"{_MARKS}(?P<name>[A-Z]\w*)(?:\((?:\w+::)*(?P<holds>\w+)\))?")
HOLDS = re.compile(rf"\bstruct\s+(?P<name>\w+)[^{{;]*\{{(?:(?!\n\}})[\s\S])*?\bsubcommand\b[^\n]*\]{_MARKS}(?:pub(?:\([^)]*\))?\s+)?\w+\s*:\s*(?P<may>Option<)?(?:\w+::)*(?P<holds>\w+)")
HELD = re.compile(r"^\s*[A-Z]\w*\((?:\w+::)*(\w+)\),?", re.MULTILINE)

IMPL = re.compile(r"^[ \t]*(?:unsafe[ \t]+)?impl\b(?:\s*<[^{;]*?>)?\s+(?:[\w:]+(?:<[^{;]*?>)?\s+for\s+)?(?:\w+::)*(?P<type>[A-Z]\w*)\b[^{;]*(?P<open>\{)", re.MULTILINE)
RUNS = re.compile(r"\bfn\s+(?:run|exec|execute|call|handle|process|invoke|start|main|apply)\w*\s*[<(]")
ARM = re.compile(r"\b(?P<enum>\w+)::(?P<name>[A-Z]\w*)\b\s*(?:\{[^{}]*\}|\([^()]*\))?\s*(?:if\b[^=\n]*)?=>\s*(?P<does>\{?\s*(?:(?P<calls>(?:\w+::)+[a-z_]\w*|[a-z_]\w*)\s*(?:::<[^>]*>\s*)?\()?)")
STEP = re.compile(r"[(\[{,\n}]")
ALONE = re.compile(r"(?:^|/)(?:management/commands|src/bin)/|(?:^|/)cmd/[^/]+/main\.go$|\.rake$|(?:^|/)Rakefile$")  # Programs of their own, no part of another.
NAMED = re.compile(r"\bname\s*=\s*[\"']([^\"']+)|^\s*\(\s*[\"']([\w:.-]+)")


HELD_NAME = re.compile(r"\(\s*(?:(?P<first>[A-Za-z_][\w.]*)\s*[,)]|(?:[^()]|\([^()]*\))*?\bname\s*=\s*(?P<name>[A-Za-z_][\w.]*)\s*[,)])")


def decorated(project: Project) -> Iterator[Way]:
    """Python functions that a decorator turns into a command or a job."""
    names, clicked = "|".join(_patterns.DECORATED), Clicked(project)
    for name, text in project.sources.code.items():
        if not name.endswith(".py") or not re.search(rf"^[ \t]*@(?:\w+\.)*(?:{names})\b", text, re.MULTILINE):
            continue
        code = project.sources.read(name)
        seen = set()
        for mark in _python_routes.DECORATOR.finditer(code.bare):
            kind, needs = _patterns.DECORATED.get(mark["verb"], (None, None))
            if kind is None or not (needs.search(text) or needs.search(project.packages)):
                continue
            after = code.end(mark.start("open")) + 1 if mark["open"] else mark.end()
            written = re.compile(r"(?:\s*@[^\n]*(?:\n(?![ \t]*(?:@|(?:async\s+)?def\b))[^\n]*)*)*\s*(?:async\s+)?def\s+(\w+)").match(code.bare, after)
            if not written or (kind, written.start(1)) in seen:
                continue
            seen.add((kind, written.start(1)))
            said = NAMED.search(code.text[mark.start("open"):after]) if mark["open"] else None
            held = HELD_NAME.match(code.text, mark.start("open"), after) if mark["open"] and not said else None
            own = next(filter(None, said.groups())) if said else kebab(written[1]) if kind == "command" else written[1]
            own = by_constant(code, held["name"] or held["first"]) if held and (held["name"] or kind == "command") else own
            group = mark["on"].rstrip(".").rpartition(".")[2]
            own = clicked.name(name, group, written[1], own) if kind == "command" else own
            yield Way(kind, f"{kind} {own}", name, code.line(mark.start("verb")), code.block(mark.start()))


def programs(project: Project, parts: list[str]) -> Iterator[Way]:
    """The programs a project installs or starts. One whose own commands stand in the files `parts` is no further way in unless it does something without them."""
    parts = [file for file in parts if not ALONE.search(file)]
    clap = [text for name, text in project.sources.code.items() if name.endswith(".rs") and "subcommand" in text.lower()]
    held = {own for text in clap for own in HELD.findall(text)}
    bare = any(one["may"] and one["name"] not in held for text in clap for one in HOLDS.finditer(text))
    installed: dict[str, list[Way]] = {}
    for folder, way in _installed(project):
        installed.setdefault(folder, []).append(way)
    for folder, some in installed.items():
        within = "" if folder == "." else f"{folder}/"
        if len(some) > 1 or bare or not any(file.startswith(within) for file in parts):
            yield from some
    for name, text in project.sources.code.items():
        if name.endswith(".py") and SCRIPT.search(text) and STARTED.search(text) and ".add_parser(" not in text:
            path = PurePosixPath(name)
            yield _program(project, path.parent.name if path.stem == "__main__" else path.stem, name, text.count("\n", 0, SCRIPT.search(text).start()) + 1)


def _program(project: Project, own: str, file: str, line: int = 1) -> Way:
    return Way("command", f"command {own}", file, line, project.sources.code.get(file, "")[:_scanned_code.BODY_CHARS])


def _installed(project: Project) -> Iterator[tuple[str, Way]]:
    """The programs that manifests name, each with the folder of its manifest."""
    code = project.sources.code
    for name in project.manifests:
        held, base = project.table(name) if name.endswith((".toml", ".json")) else {}, PurePosixPath(name)
        folder = str(base.parent)
        if base.name == "package.json" and (given := held.get("bin")):
            own = str(held.get("name", "")).rpartition("/")[2]
            for command in given if isinstance(given, dict) else [own]:
                yield folder, _program(project, str(command), name)
        elif base.name == "pyproject.toml":
            tools = held.get("tool") if isinstance(held.get("tool"), dict) else {}
            for part in (held.get("project"), tools.get("poetry")):
                scripts = part.get("scripts") if isinstance(part, dict) else None
                for command in scripts if isinstance(scripts, dict) else ():
                    yield folder, _program(project, str(command), name)
        elif base.name == "Cargo.toml":
            package = held.get("package") if isinstance(held.get("package"), dict) else {}
            mains = {str(base.parent / "src/main.rs"): package.get("name", base.parent.name)}
            for one in held["bin"] if isinstance(held.get("bin"), list) else ():
                if isinstance(one, dict) and one.get("name"):
                    mains[str(base.parent / str(one.get("path", "src/main.rs")))] = one["name"]
            for main, own in mains.items():
                if main in code:
                    yield folder, _program(project, str(own), main)
        elif base.name in ("setup.py", "setup.cfg"):
            for found in re.finditer(r"^\s*[\"']?(?P<name>[\w.-]+)\s*=\s*[\w.]+:\w+", project.manifests[name].partition("console_scripts")[2], re.MULTILINE):
                yield folder, _program(project, found["name"], name)
        elif base.name == "go.mod":
            module = re.search(r"^module\s+(\S+)", project.manifests[name], re.MULTILINE)
            for file, text in code.items():
                if module and file.endswith(".go") and PurePosixPath(file).parent == base.parent and (found := re.search(r"^func main\(", text, re.MULTILINE)):
                    yield folder, _program(project, re.sub(r"/v\d+$", "", module[1]).rpartition("/")[2], file, text.count("\n", 0, found.start()) + 1)


def _handlers(project: Project) -> Callable[[str, str, str | None], tuple[str, int, str] | None]:
    """Where the code stands that runs a Rust subcommand, and that code: the type it holds runs itself, or a `match` says what to do."""
    runs: dict[str, tuple[str, int]] = {}
    arms: dict[tuple[str, str], tuple[str, re.Match[str]]] = {}
    for name in project.sources.code:
        if not name.endswith(".rs"):
            continue
        code = project.sources.read(name)
        blocks = [(match["type"], match.start("open"), code.end(match.start("open"))) for match in IMPL.finditer(code.bare)]
        for own, start, end in blocks:
            if found := RUNS.search(code.bare, start, end):
                runs.setdefault(own, (name, found.start()))
        for match in ARM.finditer(code.bare):
            own = next((own for own, start, end in blocks if start < match.start() < end), "") if match["enum"] == "Self" else match["enum"]
            arms.setdefault((own, match["name"]), (name, match))

    def handler(enum: str, variant: str, holds: str | None) -> tuple[str, int, str] | None:
        if holds in runs:
            place = runs[holds]
        elif found := arms.get((enum, variant)):
            name, arm = found
            place = project.sources._place(arm["calls"].split("::"), name) if arm["calls"] else None
            if not place or place[0] == name:
                code, at = project.sources.read(name), arm.start("does")
                while (step := STEP.search(code.bare, at)) and step[0] in "([{":
                    at = code.end(step.start()) + 1
                return name, code.line(arm.start()), code.text[arm.start():step.start() if step else at]
        else:
            return None
        code = project.sources.read(place[0])
        return place[0], code.line(place[1]), code.block(place[1])

    return handler


def subcommands(project: Project) -> Iterator[Way]:
    """The commands that Rust's clap reads from an enum, each with the command it belongs to in front."""
    found: list[tuple[str, str, Way]] = []
    above: dict[str, str] = {}  # The command that a type holds the arguments of.
    handler = None
    for name in project.sources.code:
        if not name.endswith(".rs") or not SUBCOMMANDS.search((code := project.sources.read(name)).text):
            continue
        handler = handler or _handlers(project)
        for match in SUBCOMMANDS.finditer(code.text):
            for start, end in code.parts(match.start("open")):
                if variant := VARIANT.match(code.text, start, end):
                    named = re.search(r"\bname\s*=\s*\"([^\"]+)", code.text[start:variant.start("name")])
                    own = named[1] if named else kebab(variant["name"])
                    if variant["holds"]:
                        above[variant["holds"]] = own
                    file, line, text = handler(match["name"], variant["name"], variant["holds"]) or (name, 0, "")
                    found.append((match["name"], own, Way("command", "", name, code.line(variant.start("name")), f"{code.text[start:end]}\n{text}", f"{file}:{line}" if file != name else "")))
        for held in HOLDS.finditer(code.text):
            if held["name"] in above:
                above[held["holds"]] = above[held["name"]]
    for enum, own, way in found:
        yield way._replace(name=" ".join(filter(None, ("command", above.get(enum), own))))
