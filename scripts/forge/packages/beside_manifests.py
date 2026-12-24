"""What can bring packages into a project beside its manifests. None of it is looked up, so the places that a change touches are named.

Only what surely names no package is passed over, such as `npm ci`, `pip install -r requirements.txt` and `npx` with a program that
the project has. A file that cannot be taken apart counts as a whole: a report may name one place too many, but never leaves one out.
What a variable stands for is followed inside its own file only.
"""

from __future__ import annotations

import bisect
import configparser
import contextlib
import json
import posixpath
import re
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from ..core import storage as _storage
from . import one_project as _one
from . import package_files as _files
from . import package_locks as _locks
from . import package_rows as _rows
from . import setup_scripts as _scripts

Sign = tuple[str, str]  # The ecosystem, empty where it can be any, and what is installed.
Part = tuple[str, str, str]  # A sign, and the place in the file that says so.
SCRIPT = re.compile(r"(?ms)^# /// script\s*$.*?^# ///\s*$")  # What a single Python file asks for, which `uv run` and `pipx run` install.
EXTENSIONS = "packageExtensions"  # What pnpm and yarn add to the dependencies of other packages.
TABLES = {"package.json": "", "pnpm-workspace.yaml": "", ".yarnrc.yml": "", "pyproject.toml": "", "tox.toml": "tox", "hatch.toml": "hatch"}  # With the tool that such a file is all about.
LISTS = {"requires", "dependencies", "test-requires"}  # What the tables of build tools and their plugins call a list of packages; tox says `deps`.
MAPS = {"requires-extra", "extra-build-dependencies"}  # Tables in which each entry is such a list: those of flit and of uv.

JOINED = "\x1f"  # Stands where a command goes on in the next line, so that lines can still be counted.
# The commands that fetch what they name. A space stands for all that may lie between two words, and between a manager and what it is to do lie its options.
_REST = r"(?: -\S+(?: [^\s-]\S*)?)*?"
_NPM = rf"(?:npm|pnpm|yarn|bun){_REST}(?: workspace \S+)?"
_OWN = rf"npx|bunx|bun x|npm{_REST} (?:exec|x)"  # Runs a program that the project has, or fetches it.
_ONE = rf"pnpx|uvx|(?:pnpm|yarn){_REST} dlx|{_NPM} (?:create|init)|pipx run|uv{_REST} tool run"  # Fetches the program that it runs.
_ADDS = rf"uv{_REST} run"  # Fetches what its options add to the project's own packages.
_ALL = "|".join((rf"{_NPM} (?:global )?(?:install|i|add)", rf"pip[\d.]*{_REST} (?:install|download|wheel)", rf"uv{_REST} (?:add|pip install|tool install)", "pipx (?:install|inject)",
                 rf"(?:poetry|pdm){_REST} (?:self )?add", rf"pipenv{_REST} install"))
COMMAND = re.compile(rf"(?<![\w.@-])(?:(?P<own>{_OWN})|(?P<one>{_ONE})|(?P<adds>{_ADDS})|{_ALL})(?P<words> [^\n;&|#)]*)".replace(" ", rf"[ \t{JOINED}]+"))
OF_NPM = {"npm", "npx", "pnpm", "pnpx", "yarn", "bun", "bunx"}
NAMING = {"-p": OF_NPM, "--package": OF_NPM, "--from": {"uv", "uvx"}, "--spec": {"pipx"}}  # Options that name the package to run a program from, with the tools that know them.
ALSO = {"-w": {"uv", "uvx"}, "--with": {"uv", "uvx"}, "--with-executables-from": {"uv"}, "--preinstall": {"pipx"}}  # Options that add a package.
REGISTRIES = {"-i", "--index", "--index-url", "--extra-index-url", "--default-index", "--registry", "--pypi-mirror", "--proxy"}  # `named_registries` tells of these.
# Options that others follow with a value which is no package, as their own help lists them. Behind one of these, only an address is something to install.
VALUED = {
    "npm": {*"""-C -F -c --backend --before --cache --cache-dir --cache-folder --call --child-concurrency --config --cpu --cwd --dir --filter --filter-prod --globalconfig --include
        --install-strategy --libc --linker --location --lockfile-dir --loglevel --modules-dir --modules-folder --mutex --network-concurrency --network-timeout --omit --os --otp --prefix
        --python --reporter --save-prefix --scope --script-shell --store-dir --tag --userconfig --virtual-store-dir --workspace""".split()},
    "pypi": {*"""-C -E -G -L -P -b -c -e -f -k -m -p -r -t --abi --all-releases --allow-insecure-host --bounds --branch --build-constraint --build-constraints --cache-dir --categories --cert
        --client-cert --color --config-file --config-setting --config-settings --config-settings-package --constraint --constraints --directory --editable --env-file --exclude-newer
        --exclude-newer-package --excludes --exists-action --extra --extra-pip-args --extras --find-links --fork-strategy --group --implementation --index-strategy --keyring-provider
        --link-mode --lockfile --log --marker --markers --no-binary --no-binary-package --no-build-isolation-package --no-build-package --no-editable-package --no-extra --no-group
        --no-install-package --no-sources-package --only-binary --only-final --only-group --overrides --package --pip-args --platform --prefix --prerelease --progress-bar --project
        --python --python-platform --python-version --refresh-package --reinstall-package --report --requirement --requirements --requirements-from-script --resolution --resume-retries
        --retries --rev --root --root-user-action --script --skip --source --src --suffix --tag --target --timeout --torch-backend --trusted-host --upgrade-group --upgrade-package
        --upgrade-strategy --uploaded-prior-to --use-deprecated --use-feature --with-editable --with-requirements""".split()}}
OWN_VALUED = {"npm": {"-w"}, "npx": {"-w"}, "pip": {"-d", "-w"}}  # Others mean something else by these.
WORD = re.compile(r"(?=.*[A-Za-z])(?:@?[A-Za-z0-9]|\$+[\w{(]).*")  # What can be a package, or a variable that stands for one.
FILE = re.compile(r"\.(?:txt|in|toml|lock|cfg|json|whl|tgz|gz|zip)$")
VARIABLE = re.compile(r"\$+[{(]*(\w+)")
SETS = re.compile(r"""(?<![\w.${(-])\$?([A-Za-z_][\w.-]*)["']?(?:[ \t]*(?:[:?+]?=|:)|[ \t]+in[ \t])|\bENV[ \t]+(\w+)[ \t]""")  # `TOOLS=ruff`, `TOOLS: ruff`, `for TOOL in ruff`.
SAID = re.compile(r"(?m)(?:^|[ \t])#.*$|\b(?:echo|printf)[ \t][^\n;&|]*")  # Comments, and what a script only prints.
FOLDED = re.compile(r" *(?:- +)*(?=\S.*[:-] +>[+-]?\d?$)")  # What stands before the key of a YAML block whose lines are read as one.
BINS = re.compile(r'(?m)"bin": \{([^{}]*)\}|^  bin:\n((?:    .*\n?)+)')
PROGRAM = re.compile(r"""(?m)(?:^|,)\s*"?([\w.@/-]+)"?:""")


def may(file: str) -> bool:
    """Whether a file can hold such a part."""
    return (file.endswith(".py") or _files.commands(file)) and not _files.lockfile(file) and not {*_files.FIXTURES, "node_modules"} & set(file.split("/"))


def programs(project: _one.Project) -> set[str]:
    """The programs that the npm packages of a project bring: those on the disk, and those that its lockfiles list, which the ones of pnpm and yarn 1 do not."""
    found: set[str] = set()
    for folder in project.folders:
        with contextlib.suppress(OSError):
            found.update(path.name for path in _storage.entries(project.root / folder / "node_modules" / ".bin"))
    for lock in project.locks:
        with contextlib.suppress(OSError, ValueError):
            text = _locks.decoded(project.data(lock.file, _locks.LARGEST)) if lock.ecosystem == "npm" else ""
            found.update(name for tables in BINS.findall(text) for name in PROGRAM.findall("".join(tables)))
    return found


def brings(project: _one.Project, file: str, ours: Callable[[str], bool]) -> dict[Sign, str]:
    """What a file installs by itself, each with the place in it that says so. `ours` knows the programs that the project has, which `npx` takes from there."""
    try:
        text = _locks.decoded(project.data(file, _locks.LARGEST))
    except (OSError, ValueError):
        return {}  # It is not there, or it is no text.
    found: dict[Sign, str] = {}
    try:
        for ecosystem, what, place in _parts(file, text, ours) if text.strip() else ():
            found.setdefault((ecosystem, what), place)
    except (ValueError, LookupError, RecursionError, AttributeError, TypeError, configparser.Error):
        found["", _rows.mark(text)] = ""
    return found


def _parts(file: str, text: str, ours: Callable[[str], bool]) -> Iterator[Part]:
    name = posixpath.basename(file)
    data = _files.parsed(name, text) if name in TABLES or name == ".pre-commit-config.yaml" else {}
    if name in TABLES:
        yield from (("npm", json.dumps(table[EXTENSIONS], sort_keys=True), f" ({EXTENSIONS})") for table in (data, data.get("pnpm")) if isinstance(table, dict) and table.get(EXTENSIONS))
        yield from _listed({TABLES[name]: data} if TABLES[name] else data.get("tool") or {}, "" if TABLES[name] else " [tool.%s]")
    elif name == "tox.ini":
        yield from _tox(text)
    elif name == ".pre-commit-config.yaml":
        yield from _hooks(data["repos"])
    elif name == "noxfile.py" and "install" in text:
        yield "pypi", _scripts.sign(text), ""
    if name.endswith(".py"):
        yield from (("pypi", line.strip(), "") for part in SCRIPT.findall(text) for line in part.splitlines())
    elif name == "package.json":
        for script, line in (data.get("scripts") or {}).items():
            yield from ((ecosystem, word, f" ({script})") for ecosystem, word, _ in _commands(str(line), ours))
    elif name.endswith(".ipynb"):
        yield from ((ecosystem, word, "") for ecosystem, word, _ in _commands(_code(json.loads(text)), ours))
    else:
        text = _folded(re.sub(r"(?m)^[ \t]*(?:- +)?(?:name|description):.*$", "", text)) if name.endswith((".yml", ".yaml")) else text
        yield from ((ecosystem, word, f":{line}") for ecosystem, word, line in _commands(text, ours))


def _asked(item: object) -> Iterator[Sign]:
    """The packages in an entry of a list that is written like the words behind `pip install`."""
    yield from (sign[:2] for sign in _commands(f"pip install {item}", lambda _: False))


def _listed(tools: dict[str, object], place: str) -> Iterator[Part]:
    """What the tables of tools ask for, without what the reader of the manifests knows."""
    waiting = [(tool, tool, table, LISTS | {"deps"} if tool == "tox" else LISTS) for tool, table in tools.items()]
    while waiting:
        tool, name, table, keys = waiting.pop()
        here = place % tool if place else ""
        if name == "legacy_tox_ini":
            yield from ((*part[:2], here) for part in _tox(str(table)))
        elif isinstance(table, dict) and name != "envs":
            waiting += [(tool, key, value, {key} if name in MAPS else keys) for key, value in table.items()]
        elif isinstance(table, (list, str)) and name in keys:
            yield from ((*sign, here) for item in ([table] if isinstance(table, str) else table) for sign in _asked(item))


def _tox(text: str) -> Iterator[Part]:
    """What the environments of a tox.ini ask for, which may begin with the name of the environment that it is for: `django42: Django>=4.2`."""
    settings = configparser.RawConfigParser(strict=False, allow_no_value=True)
    settings.read_string(text)
    for section in settings.sections():
        for line in "\n".join(settings.get(section, key, fallback="") or "" for key in ("deps", "requires")).splitlines():
            yield from ((*sign, f" [{section}]") for sign in _asked(line))


def _hooks(repos: list[dict[str, Any]]) -> Iterator[Part]:
    """Where the hooks of pre-commit come from, and what is installed beside them."""
    for repo in repos:
        if repo["repo"] not in ("local", "meta"):
            yield "", f"{repo['repo']} {repo.get('rev')}", ""
        yield from (("", str(item), "") for hook in repo.get("hooks") or () for item in hook.get("additional_dependencies") or ())


def _code(notebook: dict[str, Any]) -> str:
    """The code of a notebook. Before format 4, its cells lie in sheets."""
    cells = [cell for sheet in notebook.get("worksheets") or [notebook] for cell in sheet.get("cells") or () if cell.get("cell_type") == "code"]
    return "\n".join("".join(cell.get("source") or cell.get("input") or "") for cell in cells)


def _folded(text: str) -> str:
    """YAML whose `>` blocks stand on one line each, as they are read."""
    found: list[str] = []
    deep = -1  # How far the key of the block is indented that the next line may belong to.
    for line in text.split("\n"):
        if deep >= 0 and line.strip() and len(line) - len(line.lstrip(" ")) > deep:
            found[-1] += JOINED + line
            continue
        if line.strip():
            deep = len(key[0]) if (key := FOLDED.match(line)) else -1
        found.append(line)
    return "\n".join(found)


def _commands(text: str, ours: Callable[[str], bool]) -> Iterator[tuple[str, str, int]]:
    """What commands fetch: packages, addresses, and variables that may stand for one, each with its ecosystem and its line."""
    text = re.sub(r"\\[ \t]*\n(?:[ \t]*\n)*", lambda match: JOINED * match[0].count("\n"), SAID.sub("", text))  # In a Dockerfile, a command goes on behind a comment and an empty line.
    text = re.sub(r"(?m)^([ \t]*)[@+-]+(?=\w)", r"\1", text)  # How make, just and a batch file are to run a line.
    text = re.sub(r"\$?\{\{(.*?)\}\}", lambda match: "$" + re.sub(r"\W+", "_", match[1].strip().split(".", 1)[-1]), text)  # `${{ matrix.tool }}` stands for what `tool` is there.
    text = re.sub(r"""(["'])([^\s"',]+)\1[ \t]*,[ \t]*(?=["'])""", r"\2 ", text)  # `["pip", "install", "one"]` is a single command.
    lines, signs = _values(text) if "$" in text and COMMAND.search(text) else {}, {}
    text = re.sub(r"""["'`][ \t]*[,\]]""", ";", text)  # In a list of commands, one ends with its quotes.
    ends = [match.start() for match in re.finditer(rf"[\n{JOINED}]", text)]
    for match in COMMAND.finditer(text):
        tool = re.split("[^a-z]", match[0], maxsplit=1)[0]
        ecosystem = "npm" if tool in OF_NPM else "pypi"
        for word, place in _named(match, tool, VALUED[ecosystem] | OWN_VALUED.get(tool, set())):
            if "://" in word or WORD.fullmatch(word) and not FILE.search(word) and (ecosystem == "npm" or "/" not in word) and not (match["own"] and ours(word)):
                yield ecosystem, " ".join((word, *(_stands(name, lines, signs) for name in VARIABLE.findall(word)))), 1 + bisect.bisect_left(ends, place)


def _values(text: str) -> dict[str, list[str]]:
    """By variable, the lines of a file that set it, each with those indented below it."""
    found: dict[str, list[str]] = defaultdict(list)
    around: list[tuple[int, set[str]]] = []  # The variables whose lines still go on, with the column of the first one.
    for line in filter(str.strip, text.split("\n")):
        rest = line.strip()
        deep = line.index(rest)
        while around and deep < around[-1][0] + (not rest.startswith("- ")):  # YAML may write the items of a list right below its key.
            around.pop()
        if names := {re.sub(r"\W", "_", "".join(pair)) for pair in SETS.findall(line)}:
            around.append((deep + len(rest) - len(rest.lstrip("- ")), names))
        for name in {name for _, names in around for name in names}:
            found[name].append(rest)
    return found


def _stands(name: str, lines: Mapping[str, list[str]], signs: dict[str, str]) -> str:
    """A sign of what a variable stands for: the lines that set it, and the same for the variables in those."""
    if name not in signs:
        signs[name] = ""  # For one that leads back to itself.
        said = lines.get(name, [])
        signs[name] = _rows.mark("\n".join((*said, *(_stands(other, lines, signs) for line in said for other in VARIABLE.findall(line)))))
    return signs[name]


def _named(match: re.Match[str], tool: str, valued: set[str]) -> Iterator[tuple[str, int]]:
    """The words of a command that can be a package or an address, each with where it stands: all, or only the one that it runs and those that options add."""
    words = re.split(r"\s\d?>", match["words"], maxsplit=1)[0]
    if match["own"] and re.search(r"\s--no(?:-install)?(?:\s|$)", words):
        return  # `npx --no` fetches nothing.
    before, named = "", False
    for part in re.finditer(r"\S+", words):
        word, option = re.sub(r"""["'`\\]""", "", part[0]), before
        before = ""
        if word.startswith("-"):
            before, given, word = word.partition("=")
            if not given or tool not in NAMING.get(before, ALSO.get(before, ())):
                before = "" if given else before
                continue
            option, before = before, ""
        if tool in NAMING.get(option, ()):
            named = True
        elif tool not in ALSO.get(option, ()):
            if option in REGISTRIES or option in valued and "://" not in word:
                continue
            if match["own"] or match["one"] or match["adds"]:  # The program that it runs, behind which stand the arguments of that one.
                if not named and not match["adds"]:
                    yield word, match.start("words") + part.start()
                return
        yield word, match.start("words") + part.start()
