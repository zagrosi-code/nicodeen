"""The command that runs one test file of JavaScript or TypeScript: told by what the test imports and by how the scripts of its package run them all."""

from __future__ import annotations

from collections.abc import Collection
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
from shlex import quote
from typing import Any, NamedTuple

from ..testing import mutation_plan as _mutation_plan
from . import node_scripts as _node_scripts
from .node_scripts import Call
from .test_finder import ENDING, MARK, NEEDED as BROUGHT, SCRIPTS, text_of

IMPORTS = re.compile(r"""["'](vitest|@jest/globals|node:test|bun:test|@playwright/test|mocha|ava)["']""")
RUNNERS = {"@jest/globals": "jest", "@playwright/test": "playwright", "node:test": "node", "bun:test": "bun"}  # The names of those that a test imports by another one.
# Where a test gets `test` from: the names it brings in and the path, for an import and for what Node had before.
GETS = re.compile(r"""^(?:(?:im|ex)port\s+(?:[\w$]+\s*,\s*)?\{([^{}]*)\}\s*from\s*|(?:const|let|var)\s*\{([^{}]*)\}\s*=\s*require\(\s*)["'](\.[^"'\n]*)["']""", re.MULTILINE)
BROWSER = re.compile(r"\.e2e\.|(?:^|/)(?:e2e|playwright)/")
# Runners whose commands need more than a file: Cypress a server, and Deno the rights that a test is given.
ELSEWHERE = re.compile(r"\.cy\.\w+$|(?:^|/)cypress/"), re.compile(r"\bDeno\.test\b|[\"'](?:jsr:|https://deno\.land/)")
LOCKS = {"pnpm-lock.yaml": "pnpm exec", "yarn.lock": "yarn", "bun.lock": "bunx", "bun.lockb": "bunx", "package-lock.json": "npx"}
# How each of those runs a script of the project with one more argument.
BY_SCRIPT = {"npx": "npm run {} --", "pnpm exec": "pnpm run {}", "yarn": "yarn run {}", "bunx": "bun run {}"}
# A `test` script that only says how else to run them, unlike the one that npm writes into every new package.
SAYS = re.compile(r"\s*(?:echo|node -e)\b(?!.*no test specified)")
LOADS = re.compile(r"\s(?:-r|--(?:require|import|loader|experimental-loader))[\s=]")  # What Mocha needs before it reads TypeScript.
TOP = re.compile(r"^(?:(?:import|export|\})(?!\w)|(?:const|let|var)\b.*\brequire\().*", re.MULTILINE)  # Brings something in, unlike a line that tells of it in a string.
BY_ITSELF = re.compile(r"(?:^|\s)node(?: --experimental-[\w-]+)* --test$")  # Node then takes each path as it stands.
ALONE = {"node": "node --test", "bun": "bun test"}  # What runs a test where no script tells how.
# What the name of a script says besides that: nothing, that it runs the same tests in another way, or which kind of tests.
SAME = frozenset("test tests run js ts all jest vitest mocha ava node bun".split())
OTHERWISE = frozenset("watch cov coverage ci debug ui update u dev inspect once fast silent verbose changed staged open report bench".split())
KINDS = frozenset("e2e unit integration browser acceptance functional system smoke component contract performance perf".split())
SETTINGS = {"vitest": re.compile(r"vitest\.(?:config|workspace)\.\w+$|vite\.config\.\w+$"), "jest": re.compile(r"jest\.config\.\w+$"), "mocha": re.compile(r"\.mocharc\.\w+$"),
            "ava": re.compile(r"ava\.config\.\w+$")}
# Where they say which files are tests and which are not, and what counts as one where they don't. Other lists have such a key too.
LISTS = re.compile(r"""(?<![\w.])["']?(include|exclude|testMatch|testRegex|testPathIgnorePatterns|files)["']?\s*:\s*(\[(?:[^\]"'`]|"[^"\n]*"|'[^'\n]*'|`[^`\n]*`)*+\]|"[^"\n]*"|'[^'\n]*')""")
LEFT_OUT = frozenset({"exclude", "testPathIgnorePatterns"})
KEYS = {"vitest": ("include", "exclude"), "jest": ("testMatch", "testRegex", "testPathIgnorePatterns"), "ava": ("files",)}
ITEM = re.compile(r"""["'`]([^"'`\n]+)["'`]""")
COMMENT, BRACE = re.compile(r"(?m)^[ \t]*//.*"), re.compile(r"[{}]")
FOR_TESTS = re.compile(r"(?i)test|spec")
PROJECTS = re.compile(r"\b(?:projects|\w*[wW]orkspace)\b")  # Each may have settings of its own.
USUAL = {"vitest": ("**/*.{test,spec}.?(c|m)[jt]s?(x)",), "jest": ("**/__tests__/**/*.?([mc])[jt]s?(x)", "**/?(*.)+(spec|test).?([mc])[jt]s?(x)")}


class Package(NamedTuple):
    """The nearest folder with a `package.json` that says how to run a test."""
    root: Path
    names: Collection[str]
    folder: str
    manifest: dict[str, Any]
    scripts: dict[str, str]
    front: str  # What starts a program that the package brings along.

    def settings(self, runner: str) -> list[str]:
        """The files with settings that a runner reads by itself, whoever starts it."""
        front = "" if self.folder == "." else f"{self.folder}/"
        found = [name for name in self.names if name.startswith(front) and SETTINGS[runner].match(name, len(front))] if runner in SETTINGS else []
        return [name for name in found if "/vite.config." not in f"/{name}"] or found

    def made_for(self, runner: str) -> bool:
        """Whether the package holds settings for a runner. Those of Vite may be for a site alone."""
        return runner in SETTINGS and (runner in self.manifest or any("/vite.config." not in f"/{name}" or re.search(r"\bvitest\b|\btest\s*:", text_of(self.root, name)) for name in self.settings(runner)))

    def asks(self, runner: str) -> bool:
        return any(isinstance(group := self.manifest.get(kind), dict) and runner in group for kind in ("dependencies", "devDependencies"))

    def calls(self, runner: str) -> dict[str, Call]:
        found = {name: _node_scripts.calls(line, runner, self.scripts, self.front) for name, line in self.scripts.items()}
        return {name: call for name, call in found.items() if call}


class Choice(NamedTuple):
    """The script that runs the tests one belongs to, among those that start a runner."""
    script: str | None  # None where that can't be told, and no name where no script starts the runner.
    call: Call = Call()
    rank: int = 0  # 3 where it names the file or its folder, 2 where it is called after them, 1 where it is the usual one, and -1 where it runs others.


def above(names: Collection[str], path: str, *files: str) -> tuple[str, str]:
    """The nearest folder over a path that holds one of these files, "." for the root, and that file."""
    for folder in PurePosixPath(path).parents:
        for file in files:
            if str(folder / file) in names:
                return str(folder), file
    return "", ""


def inside(folder: str) -> str:
    return "" if folder == "." else f"cd {quote(folder)} && "


def below(folder: str, path: str) -> str:
    return quote(posixpath.relpath(path, folder))


def command(root: Path, names: Collection[str], test: str, text: str) -> str | None:
    """The command for a test, or None where the project's files leave it open."""
    if any(where.search(held) for where, held in zip(ELSEWHERE, (test, text))):
        return None
    wanted = _named(root, names, test, text)
    if wanted == "playwright":
        return _in_a_browser(names, test)
    folder = nearest = above(names, test, "package.json")[0]
    while folder:
        manifest = _mutation_plan._manifest(root / folder)
        scripts = {name: line for name, line in held.items() if isinstance(line, str)} if isinstance(held := manifest.get("scripts"), dict) else {}
        package = Package(root, names, folder, manifest, scripts, _front(names, folder))
        if SAYS.match(scripts.get("test", "")):
            if folder == nearest:
                return None
            break
        if not wanted and BROWSER.search(test) and (package.asks("playwright") or package.asks("@playwright/test") or re.search(r"\bplaywright\b", " ".join(scripts.values()))):
            return _in_a_browser(names, test)
        if runners := _at_work(package, wanted):
            apart = folder != nearest and wanted in ALONE  # Then what tells how to run the tests of other packages says nothing of this one.
            given = _by_runner(package, runners, test, text, apart)
            if given or not apart:
                return given and inside(folder) + given
        folder = "" if folder == "." else above(names, folder, "package.json")[0]
    return f"{inside(nearest)}{ALONE[wanted]} {below(nearest, test)}" if nearest and wanted in ALONE and (wanted == "bun" or _all_there(names, test, text)) else None


def _named(root: Path, names: Collection[str], test: str, text: str) -> str:
    """The runner that a test imports, by itself or by way of a file of the project that it gets `test` from, or "" where neither names one."""
    for _ in range(4):
        if found := IMPORTS.search(text):
            return RUNNERS.get(found[1], found[1])
        path = next((path for brought, took, path in GETS.findall(text) if re.search(r"\b(?:test|it)\b", brought or took)), None)
        whole = path and posixpath.normpath(posixpath.join(posixpath.dirname(test), path))
        test = next((name for name in (whole, *(f"{ENDING.sub('', whole)}{end}{ending}" for end in ("", "/index") for ending in SCRIPTS)) if name in names), "") if whole else ""
        if not test:
            return ""
        text = text_of(root, test)
    return ""


def _front(names: Collection[str], folder: str) -> str:
    return LOCKS.get(above(names, f"{folder}/package.json", *LOCKS)[1], "npx")


def _in_a_browser(names: Collection[str], test: str) -> str | None:
    home, _ = above(names, test, *(f"playwright.config.{ending}" for ending in ("ts", "js", "mts", "mjs")))
    return f"{inside(home)}{_front(names, home)} playwright test {below(home, test)}" if home else None


def _all_there(names: Collection[str], test: str, text: str) -> bool:
    """Whether the files that a test brings in stand in the project under the very names it gives, and are not written by a build. Only `require` tries endings."""
    paths = [posixpath.normpath(posixpath.join(posixpath.dirname(test), path)) for line in TOP.findall(text) for path in BROUGHT.findall(line) if path.startswith(".")]
    rests = ("", ".js", ".json", "/index.js") if "require(" in text else ("",)
    return all(any(f"{path}{rest}" in names for rest in rests) for path in paths)


def _at_work(package: Package, wanted: str) -> list[str]:
    """The runners that the scripts of a package start or that it has settings for, or else those it asks for; just the `wanted` one of them for a
    test that names it."""
    found = [runner for runner in (*SETTINGS, *ALONE) if wanted in ("", runner) and (package.calls(runner) or package.made_for(runner))]
    return found or [runner for runner in SETTINGS if wanted in ("", runner) and package.asks(runner)]


def _by_runner(package: Package, runners: list[str], test: str, text: str, apart: bool) -> str | None:
    """The command for the runner that takes a test, or None where none would, more than one might, or not with what the project gives it elsewhere."""
    path = posixpath.relpath(test, package.folder)
    choices = {runner: _script_for(path, runner, package) for runner in runners}
    # One whose scripts run other files is a guess, and good enough only where there is no choice.
    choices = {runner: choice for runner, choice in choices.items() if _meant(package, runner, choice.call, path)
               and (choice.rank >= 0 or len(runners) == 1 and not apart and MARK.search(PurePosixPath(path).stem))}
    best = max((choice.rank for choice in choices.values()), default=0)
    likely = [runner for runner, choice in choices.items() if choice.rank == best]
    if len(likely) != 1 or choices[runner := likely[0]].script is None:
        return None
    script, call, _ = choices[runner]
    special = re.search(r"[^\w./@ -]", path)
    if runner in ("mocha", "ava", "node") and special:
        return None  # They read a path as a pattern.
    if call.line:
        return f"{call.line} {quote(path)}" if not BY_ITSELF.search(call.line) or _all_there(package.names, test, text) else None
    if runner == "mocha" and not _mocha_takes(package, call, path, package.scripts.get(script, "")):
        return None
    if not script and (test_by := package.scripts.get("test")) and "no test specified" not in test_by and not package.settings(runner) and not (runner in package.manifest and package.asks(runner)):
        return None  # Something else starts the runner, and nothing tells with what.
    counts = _counts(_settings(package, runner, call))
    if not call.needs:
        given = [mode for mode, wanted in (("run", runner == "vitest"), ("--no-coverage", counts), ("--runTestsByPath", runner == "jest" and special)) if wanted]
        return " ".join([package.front, runner, *given, quote(path)])
    if not call.alone or call.counts and runner not in ("jest", "vitest"):
        return None
    given = [mode for mode, wanted in (("--run", runner == "vitest" and not re.search(r"\brun\b", package.scripts[script])), ("--no-coverage", counts or call.counts),
                                       ("--runTestsByPath", runner == "jest" and (call.direct or special))) if wanted]
    return " ".join([BY_SCRIPT[package.front].format(quote(script)), *given, quote(path)])


def _settings(package: Package, runner: str, call: Call) -> list[str]:
    """What each of the settings that a runner reads says, without its comments."""
    named = next((need.partition("=")[2] or (*call.needs, "")[at + 1] for at, need in enumerate(call.needs) if re.match(r"(?:-c|--config)(?:=|$)", need)), None)
    files = package.settings(runner) if named is None else [posixpath.normpath(posixpath.join(package.folder, named))]
    own = [json.dumps(package.manifest[runner])] if named is None and runner in package.manifest else []
    return [COMMENT.sub("", text) for text in (*own, *(text_of(package.root, name) for name in files))]


def _parted(text: str, key: str) -> tuple[str, str]:
    """What the settings by this name hold between their braces, and all the rest."""
    inner, rest, at = [], [], 0
    for found in re.finditer(rf"\b{key}[\"']?\s*:\s*\{{", text):
        if found.start() >= at:
            end, depth = len(text), 1
            for brace in BRACE.finditer(text, found.end()):
                depth += 1 if brace[0] == "{" else -1
                if not depth:
                    end = brace.start()
                    break
            inner.append(text[found.end():end])
            rest.append(text[at:found.start()])
            at = end + 1
    return "\n".join(inner), "".join([*rest, text[at:]])


def _counts(settings: list[str]) -> bool:
    """Whether they have every run count lines. A test that passes may then fail for too few."""
    return any(re.search(r"\bcollectCoverage[\"']?\s*:\s*true\b", text) or re.search(r"\benabled[\"']?\s*:\s*true\b", _parted(text, "coverage")[0]) for text in settings)


def _meant(package: Package, runner: str, call: Call, path: str) -> bool:
    """Whether a runner takes a file for a test, by the patterns in the settings it reads, or else by its usual ones."""
    if any(re.match(r"--test(?:Match|Regex)", need) for need in call.needs):
        return True
    settings = _settings(package, runner, call)
    texts = [_parted(text, "coverage")[1] for text in settings]  # That one names the files whose lines are counted.
    if runner == "vitest":  # What stands beside `test` is for Vite and its plugins.
        texts = [_parted(text, "test")[0] or text for text in texts]
    lists = [(key, held) for text in texts for key, held in LISTS.findall(text) if key in KEYS.get(runner, ())]
    items = [(key, re.sub(r"\\(.)", r"\1", item).removeprefix("<rootDir>/")) for key, held in lists for item in ITEM.findall(held)]
    taken = [(key, item) for key, item in items if key not in LEFT_OUT and (key != "include" or FOR_TESTS.search(item) and "-d." not in item)]
    file, one = PurePosixPath(path), not any(map(PROJECTS.search, settings))
    if one and any(_fits(key, item, str(place)) for key, item in items if key in LEFT_OUT for place in (file, *file.parents)):
        return False
    if any(_fits(key, item, path) for key, item in taken) or runner not in USUAL and not taken:
        return True
    if taken and one and not any(re.search(r"\w", ITEM.sub("", held)) for key, held in lists if key not in LEFT_OUT):  # A name there stands for others.
        return False
    # Settings may name more where nobody here reads it.
    return bool(MARK.search(file.stem)) or "__tests__" in file.parts if settings else any(_node_scripts.fits(item, path) for item in USUAL[runner])


def _fits(key: str, item: str, path: str) -> bool:
    """Whether one of those patterns fits a path. An expression that is wrong, or that might take long to try, says nothing against a test."""
    if key not in ("testRegex", "testPathIgnorePatterns"):
        return _node_scripts.fits(item, path)
    try:
        return bool(re.search(item, path)) if len(re.findall(r"[*+{]", item)) < 4 and not re.search(r"\)[*+{]", item) else key == "testRegex"
    except re.error:
        return key == "testRegex"


def _mocha_takes(package: Package, call: Call, path: str, script: str) -> bool:
    """Whether Mocha runs only the file it is given, though its settings may name others, with all that it reads first, and is set up to read it."""
    own, settings, file = package.manifest.get("mocha"), package.settings("mocha"), PurePosixPath(path)
    if "--config" in script or isinstance(own, dict) and "spec" in own or any(re.search(r"\bspec\b", text_of(package.root, name)) for name in settings):
        return False
    if any(word.suffix and word != file and not MARK.search(word.stem) and not _node_scripts.WILD.search(str(word)) for word in map(PurePosixPath, call.files)):
        return False  # A file that is no test sets something up for them.
    return bool(own or settings or LOADS.search(script)) or file.suffix not in (".ts", ".tsx", ".mts", ".cts")


def _script_for(path: str, runner: str, package: Package) -> Choice:
    """The script that runs the tests this one belongs to, and how it calls the runner."""
    scripts, calls = package.scripts, package.calls(runner)
    named = {name: _node_scripts.takes(call, runner, path) for name, call in calls.items()}
    others = calls and all(took is False for took in named.values())
    calls = {name: call for name, call in calls.items() if others or named[name] is not False}
    # One that watches or counts runs what another one does.
    calls = {name: call for name, call in calls.items() if _words(name).isdisjoint(OTHERWISE)} or calls
    parts = {name: {re.sub(r"^tests?-|-tests?$", "", part) for part in name.lower().split(":")} - SAME for name in scripts}
    held = _words(path) | {*re.split(r"[/.]", path.lower())}
    # Those for this kind of tests, which may start another runner, or for this part of the project.
    fitting = [name for name in scripts if (_words(name) & KINDS & held and (name in calls or _words(name) & {"test", "tests"} or _words(name) <= {"e2e", "unit", "integration", "acceptance"})
                                            or name in calls and not _words(name) & KINDS and parts[name] & {*re.split(r"[/.]", path.lower())})]
    least = min((len(parts[name] - held) for name in fitting), default=0)
    fitting = [name for name in fitting if len(parts[name] - held) == least]
    usual = [name for name in calls if name == "test"] or [name for name in calls if parts[name] == {"unit"}] or [name for name in calls if not parts[name]]
    if not (chosen := fitting or usual or [*calls]):
        return Choice("")
    first, *rest = sorted(chosen, key=len)
    call = calls.get(first)
    if call is None:
        return Choice(None, rank=-1)
    sure = not call.built and all(name in calls and calls[name].needs == call.needs for name in rest) and _node_scripts.checks(scripts.get(f"pre{first}", "echo"), runner)
    return Choice(first if sure else None, call, -1 if others else 3 if named[first] else 2 if fitting else 1 if usual else 0)


def _words(name: str) -> set[str]:
    return {*re.findall(r"[a-z0-9]+", name.lower())}
