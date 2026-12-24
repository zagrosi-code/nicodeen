"""What can bring packages into a project beside its manifests and that nobody reads here, so that a change of it is at least named."""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Collection, Iterable, Iterator

from . import one_project as _one
from . import package_files as _files
from . import package_locks as _locks
from . import package_rows as _rows

LARGEST = 1024 * 1024
Sign = tuple[str, str, str]  # The ecosystem, what to show, and what tells it apart from another one that looks the same.
# The parts of these files that install something: the environments of tox and nox, and the hooks of pre-commit.
PARTS = {"tox.ini": re.compile(r"(?ms)^(?:deps|requires|dependency_groups|extras)\s*=.*?(?=^\S|\Z)"), "noxfile.py": re.compile(r"(?ms)^[^\n]*\binstall\(.*?\)"),
         ".pre-commit-config.yaml": re.compile(r"(?m)^[ \t]*(?:-[ \t]+)?(?:repo|rev|additional_dependencies):.*$|^[ \t]*-[ \t]+[^\s-][^:\n]*$")}
SCRIPT = re.compile(r"(?ms)^# /// script\s*$.*?^# ///\s*$")  # What a single Python file asks for, which `uv run` and `pipx run` install.
EXTENSIONS = "packageExtensions"  # What pnpm and yarn add to the dependencies of other packages.
EXTENDED = {"package.json", "pnpm-workspace.yaml", ".yarnrc.yml"}
LISTS = {"requires", "dependencies"}  # What the tables of build tools and their plugins call a list of packages; tox says `deps`.
MAPS = {"requires-extra", "extra-build-dependencies"}  # Tables in which each entry is such a list: those of flit and of uv.
# Commands that fetch what they name. Of the first kind, the first word is a package, and the others are for the program in it.
_NPM = r"(?:npm|pnpm|yarn|bun)(?:[ \t]+-\S+(?:[ \t]+[^\s-]\S*)?)*?[ \t]+"
_RUNS = rf"npx|bunx|pnpx|uvx|bun[ \t]+x|(?:pnpm|yarn)[ \t]+dlx|{_NPM}(?:exec|create|init)|pipx[ \t]+run|uv[ \t]+tool[ \t]+run"
_ADDS = rf"{_NPM}(?:global[ \t]+)?(?:install|i|add)|pip[\d.]*[ \t]+install|uv[ \t]+(?:add|pip[ \t]+install|tool[ \t]+install)|pipx[ \t]+install|(?:poetry|pdm)[ \t]+add|pipenv[ \t]+install"
COMMAND = re.compile(rf"(?<![\w./@-])(?:(?P<runs>{_RUNS})|{_ADDS})[ \t]+(?P<words>[^\n;&|#)]*)")
NAMING, ALSO = {"-p", "--package", "--from"}, "--with"  # Options that name the package to run a program from, and one that adds another to it.
VALUED = {"-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-t", "--target", "-i", "--index-url", "--extra-index-url", "-f", "--find-links", "--prefix", "--registry",
          "-C", "--dir", "--cwd", "--filter", "-F", "-w", "--workspace", "--tag", "--python", "--group", "--extra", "--platform", "--python-version", "--cache-dir", "--loglevel",
          "--omit", "--only-binary", "--no-binary"}
FILE = re.compile(r"\.(?:txt|in|toml|lock|cfg|json|whl|tgz|gz|zip)$")


def may(file: str) -> bool:
    """Whether a file can hold such a part."""
    name = posixpath.basename(file)
    return (name in EXTENDED or name in PARTS or name.endswith(".py") or _files.commands(file)) and not _files.lockfile(file) and not {*_files.FIXTURES, "node_modules"} & set(file.split("/"))


def brings(project: _one.Project, file: str, known: Collection[str] = ()) -> set[Sign]:
    """What a file installs by itself; nothing where it cannot be read. `known` are the npm packages of the project, which `npx` runs from there."""
    name = posixpath.basename(file)
    try:
        text = _locks.decoded(project.data(file, LARGEST))
        found = {("pypi", line.strip(), "") for part in _parts(name, text) for line in part.splitlines() if line.strip()}
        if name in EXTENDED or name in ("pyproject.toml", "tox.toml"):
            data = _files.parsed(file, text)
            found |= {("npm", "", json.dumps(table[EXTENSIONS], sort_keys=True)) for table in (data, data.get("pnpm")) if isinstance(table, dict) and table.get(EXTENSIONS)}
            tools = {"tox": data} if name == "tox.toml" else data.get("tool") if name == "pyproject.toml" else None
            found |= {("pypi", item, "") for item in _listed(tools)}
        return found | set(_commands(_shell(name, text), known) if _files.commands(file) else ())
    except (OSError, ValueError, RecursionError, AttributeError, TypeError):
        return set()


def _parts(name: str, text: str) -> Iterable[str]:
    pattern = PARTS.get(name) or (SCRIPT if name.endswith(".py") else None)
    return pattern.findall(text) if pattern else ()


def _listed(tools: object) -> Iterator[str]:
    """The requirements in the tables of tools, without those that the reader of the manifests knows."""
    waiting = [(name, table, LISTS | {"deps"} if name == "tox" else LISTS) for name, table in tools.items()] if isinstance(tools, dict) else []
    while waiting:
        name, table, keys = waiting.pop()
        if name == "legacy_tox_ini":
            yield from (line.strip() for part in _parts("tox.ini", str(table)) for line in part.splitlines() if line.strip())
        elif isinstance(table, dict) and name != "envs":
            waiting += [(key, value, {key} if name in MAPS else keys) for key, value in table.items()]
        elif isinstance(table, list) and name in keys:
            yield from map(str, table)


def _shell(name: str, text: str) -> str:
    """The commands of a file, each on one line and without comments."""
    if name == "package.json":
        text = "\n".join(line for line in (_files.parsed(name, text).get("scripts") or {}).values() if isinstance(line, str))
    elif name.endswith(".ipynb"):
        text = "\n".join("".join(cell["source"]) for cell in json.loads(text)["cells"] if cell.get("cell_type") == "code")
    return re.sub(r"\\[ \t]*\n", " ", re.sub(r"(?m)(?:^|[ \t])#.*$", "", text))


def _commands(text: str, known: Collection[str]) -> Iterator[Sign]:
    """The packages that commands name, or the hosts of the addresses that they are given."""
    text = re.sub(r"""["'`][ \t]*[,\]]""", "\n", re.sub(r"\$\{\{.*?\}\}", "$", text))  # In a list of commands, one ends with its quotes.
    for match in COMMAND.finditer(text):
        ecosystem = "pypi" if re.match(r"pip|uv|poetry|pdm", match[0]) else "npm"
        for word in _named(re.sub(r"""["'`]""", "", re.sub(r"(?<=\s)(--[\w-]+)=", r"\1 ", f" {match['words']}")).split(), first=match["runs"] is not None):
            if "://" in word:
                yield ecosystem, _rows.supplier(word)[0] or "an address", _rows.mark(word)  # Never the address itself, which may hold a password.
            elif re.match(r"@?[A-Za-z0-9]", word) and not FILE.search(word) and (ecosystem == "npm" or "/" not in word) and not (match["runs"] and word in known):
                yield ecosystem, word, ""


def _named(words: list[str], *, first: bool) -> Iterator[str]:
    """The words of a command that are packages or addresses; with `first`, only the one that it runs."""
    named = False
    for before, word in zip(["", *words], words):
        if word.startswith("-") or before in VALUED and "://" not in word:
            continue
        if before == ALSO or before in NAMING:
            named = named or before != ALSO
        elif first:
            if not named:
                yield word
            return
        yield word
