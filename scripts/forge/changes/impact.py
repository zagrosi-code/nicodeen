"""Which files import what a change touched: an advisory index built from the given source snapshot alone."""
from __future__ import annotations

import ast
import json
import posixpath
import re
import sys
from collections import defaultdict, deque
from dataclasses import dataclass
from functools import cache
from itertools import chain

from ..core import models, recognize_tests
from ..team import team_state


@dataclass(frozen=True)
class Link:
    path: str
    line: int
    name: str
    local: str
    kind: str = "import"
    exports: tuple[str, ...] = ()
    uncertain: bool = False


_TS_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx")
_IDENTIFIER = r"[\w$]++"
# Match comments and literals before declarations so quoted examples cannot
# create dependencies. The bounded named-list grammar deliberately excludes
# computed imports and arbitrary expressions.
_JS = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`"""
    r"|\b(?P<action>import|export)\s+(?:type\s+)?"
    rf"(?P<items>(?:{_IDENTIFIER}\s*,\s*)?(?:\{{[^{{}}]{{0,16384}}\}}|\*(?:\s+as\s+{_IDENTIFIER})?|{_IDENTIFIER}))"
    r"""(?:\s*from\s*['"](?P<module>[^'"\n]+)['"])?"""
    r"""|\b(?:import|require)\s*\(\s*['"](?P<dynamic>[^'"\n]+)['"]"""
    rf"|(?<![\w$])(?P<namespace>{_IDENTIFIER})\s*\.\s*(?P<member>{_IDENTIFIER})"
)


def imported(spec):
    """The names between `import` and `from`, each with what the file calls it: `a as b, * as c` gives (a, b) and (*, c)."""
    default, opening, names = spec.partition("{")
    if opening:
        if default.strip():
            yield "default", default.strip(" ,\n\t")
        for name in names.rstrip("}").split(","):
            parts = name.strip().split()
            if parts[:1] == ["type"] and len(parts) > 1:
                parts.pop(0)
            if parts:
                yield parts[0], parts[-1]
    elif "*" in spec:
        prefix, _, alias = spec.partition("*")
        if prefix:
            yield "default", prefix.strip(" ,\n\t")
        yield "*", alias.split()[-1] if alias else "*"
    else:
        yield "default", spec


def exported_aliases(source):
    """Names exported through a local alias or a named re-export."""
    for match in _JS.finditer(source):
        if match["action"] == "export" and "{" in match["items"]:
            yield from (alias for _, alias in imported(match["items"]))


def _targets(entry):
    if isinstance(entry, str):
        yield entry
    elif isinstance(entry, (dict, list)):
        for value in entry.values() if isinstance(entry, dict) else entry:
            yield from _targets(value)


def _paths(pattern, targets, module):
    prefix, star, suffix = pattern.partition("*")
    if module == pattern or (star and module.startswith(prefix) and module.endswith(suffix)):
        match = module[len(prefix):len(module) - len(suffix)]
        for target in _targets(targets):
            yield target.replace("*", match)


@cache  # Both sides of a diff hold most files unchanged.
def _imports(source: str) -> list[tuple[ast.Import | ast.ImportFrom, bool]] | None:
    """A Python file's import statements in the order of `ast.walk`, which would look at each expression too, and whether
    each is at the top level. None where the file does not parse."""
    try:
        tree = ast.parse(source.removeprefix("\ufeff"))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    top, pending, found = set(tree.body), deque(tree.body), []
    while pending:
        node = pending.popleft()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            found.append((node, node in top))
        for block in ("body", "handlers", "orelse", "finalbody", "cases"):
            pending.extend(getattr(node, block, ()))
    return found


@cache
def _members(source: str) -> dict[str, int]:
    """The line where a Python file that parses first names each member, such as `store.load`; negative for a `getattr`."""
    members = {}
    for node in ast.walk(ast.parse(source.removeprefix("\ufeff"))):
        if isinstance(node, ast.Attribute):
            name, parent = node.attr, node.value
            while isinstance(parent, ast.Attribute):
                name, parent = parent.attr + "." + name, parent.value
            if isinstance(parent, ast.Name):
                members.setdefault(parent.id + "." + name, node.lineno)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
              and len(node.args) >= 2 and isinstance(node.args[0], ast.Name)
              and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
            members.setdefault(node.args[0].id + "." + node.args[1].value, -node.lineno)
    return members


class Index:
    """Parse imports once, then follow only the reachable aliases for each symbol."""

    def __init__(self, files: dict[str, str], sessions: list[dict]):
        self.files = files
        self.sessions = sessions
        self.incoming = defaultdict(list)
        self.unresolved = defaultdict(list)
        self.members = {}
        self.modules = defaultdict(set)
        self.packages = defaultdict(list)
        self.aliases = {}
        self.exports = {}
        self.gaps = []
        self._metadata()
        for path, text in files.items():
            if len(text) > 1_000_000:
                self.gaps.append(f"{path}: source exceeds the static analysis size limit.")
            elif path.endswith(".py"):
                self._python(path, text)
            elif path.endswith(_TS_SUFFIXES):
                self._typescript(path, text)

    def _metadata(self):
        for path, text in self.files.items():
            folder, filename = posixpath.split(path)
            if filename.endswith(".py"):
                module = folder if filename == "__init__.py" else path[:-3]
                self.modules[module].add(path)
                if "src" in module.split("/"):
                    self.modules[("/" + module).rsplit("/src/", 1)[-1]].add(path)
            elif filename in {"package.json", "tsconfig.json"} and len(text) <= 1_000_000:
                try:
                    data = json.loads(text)
                    if filename == "package.json" and isinstance(data.get("name"), str):
                        self.packages[data["name"]].append((folder, data))
                    if filename == "tsconfig.json":
                        options = data.get("compilerOptions", {})
                        root = posixpath.join(folder, options.get("baseUrl", ""))
                        self.aliases[folder] = (root, dict(options.get("paths", {})))
                except (AttributeError, TypeError, ValueError, RecursionError):
                    self.gaps.append(f"{path}: cannot resolve project aliases from this configuration.")

    def _link(self, targets, link):
        if not targets:
            if link.name != "*":
                self.unresolved[(link.path.endswith(".py"), link.name)].append(link)
            return
        for target in targets:
            self.incoming[target].append((link, len(targets) > 1))

    def _python(self, path, source):
        if (imports := _imports(source)) is None:
            self.gaps.append(f"{path}: invalid or unsupported Python. Inspect its imports manually.")
            return
        for node, top in imports:
            if isinstance(node, ast.Import):
                for name in node.names:
                    self._link(self.modules.get(name.name.replace(".", "/")),
                               Link(path, name.lineno, "*", name.asname or name.name, "namespace"))
            else:
                module = (node.module or "").replace(".", "/")
                # A standard-library import which has no local match is not
                # an unresolved use of every project export with that name.
                if not node.level and module.partition("/")[0] in sys.stdlib_module_names and module not in self.modules:
                    continue
                if node.level:
                    base = posixpath.dirname(path)
                    module = posixpath.normpath(posixpath.join(base, "../" * (node.level - 1), module))
                for name in node.names:
                    local = name.asname or name.name
                    exports = (local,) if top else ()
                    self._link(self.modules.get(module), Link(path, name.lineno, name.name, local,
                               "import", exports, uncertain=name.name == "*"))
                    submodule = posixpath.join(module, name.name)
                    self._link(self.modules.get(submodule), Link(path, name.lineno, "*", local, "namespace"))

    def _bases(self, folder, module):
        if module.startswith("."):
            yield posixpath.join(folder, module)
            return
        parent = folder
        while parent not in self.aliases and parent:
            if parent == posixpath.dirname(parent):
                return
            parent = posixpath.dirname(parent)
        root, aliases = self.aliases.get(parent, ("", {}))
        for pattern, targets in aliases.items():
            for target in _paths(pattern, targets, module):
                yield posixpath.join(root, target)
        package = "/".join(module.split("/")[:2]) if module.startswith("@") else module.split("/")[0]
        subpath = module[len(package):].lstrip("/")
        for package_root, meta in self.packages.get(package, []):
            exports = meta.get("exports")
            if isinstance(exports, dict) and any(key.startswith(".") for key in exports):
                for pattern, targets in exports.items():
                    for target in _paths(pattern, targets, "./" + subpath if subpath else "."):
                        yield posixpath.join(package_root, target)
            elif not subpath:
                for field in ("exports", "types", "module", "main"):
                    for target in _targets(meta.get(field)):
                        yield posixpath.join(package_root, target)
            yield posixpath.join(package_root, subpath)
            yield posixpath.join(package_root, "src", subpath)

    def _resolve(self, path, module):
        matches = set()
        for candidate in self._bases(posixpath.dirname(path), module):
            stem = posixpath.normpath(candidate)
            if stem in self.files and stem.endswith(_TS_SUFFIXES):
                matches.add(stem)
            if stem.endswith((".js", ".jsx", ".mjs", ".cjs")):
                stem = posixpath.splitext(stem)[0]
            for suffix in _TS_SUFFIXES:
                for name in (stem + suffix, posixpath.normpath(stem + "/index" + suffix)):
                    if name in self.files:
                        matches.add(name)
        return matches

    def _typescript(self, path, source):
        aliases = defaultdict(list)
        links, members = [], {}
        line, previous = 1, 0
        for match in _JS.finditer(source):
            line += source.count("\n", previous, match.start())
            previous = match.start()
            if match["namespace"]:
                members.setdefault(match["namespace"] + "." + match["member"], line)
            elif match["dynamic"]:
                self._link(self._resolve(path, match["dynamic"]), Link(path, line, "*", "*", "dynamic", uncertain=True))
            elif match["action"]:
                module = match["module"]
                exporting = match["action"] == "export"
                if not module and not (exporting and "{" in match["items"]):
                    continue
                for name, local in imported(match["items"]):
                    if not module:
                        aliases[name].append(local)
                    else:
                        links.append((line, module, name, local, exporting))
        self.exports[path], self.members[path] = aliases, members
        for line, module, name, local, exporting in links:
            namespace = name == "*" and local != "*" and not exporting
            kind = "reexport" if exporting else "namespace" if namespace else "import"
            exports = (local,) if exporting else tuple(aliases[local])
            self._link(self._resolve(path, module), Link(path, line, name, local, kind, exports,
                       uncertain=exporting and name == "*"))

    def _member_line(self, path, member):
        """The line where a file names a member of what it imported. Few files are asked, so Python ones are read for it here."""
        if path not in self.members:
            self.members[path] = _members(self.files[path])
        return self.members[path].get(member)

    def _peers(self, path):
        return [{"name": row["name"], "id": row["id"], "stale": row.get("stale", False)}
                for row in self.sessions if team_state.paths_cover(row["paths"], [path])]

    def analyze(self, path: str, symbol: str) -> dict:
        if path not in self.files or not symbol or not symbol.strip():
            raise ValueError("Supply an existing source path and a nonempty export name.")
        pending = deque([(path, symbol, False)])
        for exported in self.exports.get(path, {}).get(symbol, ()):
            pending.append((path, exported, False))
        if path.endswith(_TS_SUFFIXES) and re.search(
                rf"\bexport\s+default\s+(?:(?:class|function)\s+)?{re.escape(symbol)}\b", self.files[path]):
            pending.append((path, "default", False))
        seen, callers = set(), {}
        gaps = list(self.gaps)
        while pending:
            source, name, uncertain = pending.popleft()
            if (source, name, uncertain) in seen:
                continue
            seen.add((source, name, uncertain))
            unresolved = self.unresolved.get((source.endswith(".py"), name), ())
            incoming = self.incoming.get(source, ())
            for link, ambiguous in chain(incoming, ((link, True) for link in unresolved)):
                if link.path == path or link.name not in (name, "*"):
                    continue
                line = link.line
                if link.kind == "namespace":
                    line = self._member_line(link.path, link.local + "." + name)
                    if not line:
                        continue
                weak = uncertain or link.uncertain or ambiguous or line < 0
                key = link.path, abs(line), link.local
                if key not in callers or not weak:
                    callers[key] = {"path": link.path, "line": abs(line), "kind": link.kind,
                                    "symbol": link.local if link.local != "*" else name,
                                    "from": source, "confidence": "uncertain" if weak else "static"}
                for alias in link.exports:
                    pending.append((link.path, name if alias == "*" else alias, weak))
        rows = [callers[key] for key in sorted(callers)]
        for row in rows:
            try:
                row["peers"] = self._peers(row["path"])
            except models.TeamError:
                row["peers"] = []
                gaps.append(f"{row['path']}: cannot compare this path with team reservations.")
        if any(row["confidence"] == "uncertain" for row in rows):
            gaps.append("Check wildcard, dynamic and unresolved imports manually before changing this export.")
        gaps.append("Static imports cannot prove runtime use, reflection, external consumers or test coverage.")
        return {"path": path, "symbol": symbol, "callers": rows, "gaps": gaps,
                "tests": sorted({row["path"] for row in rows if recognize_tests.is_test_path(row["path"])})}


def analyze(files: dict[str, str], path: str, symbol: str, sessions: list[dict]) -> dict:
    return Index(files, sessions).analyze(path, symbol)
