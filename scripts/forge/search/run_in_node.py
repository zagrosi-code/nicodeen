"""The command that runs one test file of JavaScript or TypeScript: told by what the test imports and by how the scripts of its package run them all."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path, PurePosixPath
import posixpath
import re
import shlex
from shlex import quote
from typing import Any, NamedTuple

from ..testing import mutation_plan as _mutation_plan
from .test_finder import MARK, NEEDED as BROUGHT, text_of

IMPORTS = re.compile(r"""["'](vitest|@jest/globals|node:test|bun:test|@playwright/test|mocha|ava)["']""")
RUNNERS = {"@jest/globals": "jest", "@playwright/test": "playwright"}  # The names of those that a test imports by another one.
BROWSER = re.compile(r"\.e2e\.|(?:^|/)(?:e2e|playwright)/")
# Runners whose commands need more than a file: Cypress a server, and Deno the rights that a test is given.
ELSEWHERE = re.compile(r"\.cy\.\w+$|(?:^|/)cypress/"), re.compile(r"\bDeno\.test\b|[\"'](?:jsr:|https://deno\.land/)")
LOCKS = {"pnpm-lock.yaml": "pnpm exec", "yarn.lock": "yarn", "bun.lock": "bunx", "bun.lockb": "bunx", "package-lock.json": "npx"}
# How each of those runs a script of the project with one more argument.
BY_SCRIPT = {"npx": "npm run {} --", "pnpm exec": "pnpm run {}", "yarn": "yarn run {}", "bunx": "bun run {}"}
# A `test` script that only says how else to run them, unlike the one that npm writes into every new package.
SAYS = re.compile(r"\s*(?:echo|node -e)\b(?!.*no test specified)")
# What a script may add to its runner without changing what a test needs: it watches, counts, reports, stops early or looks into folders.
PLAIN = re.compile(r"(?:run|watch|dev|--?(?:run|watch\w*|no-watch|coverage\S*|ci|silent|verbose|runInBand|i|bail\S*|b|maxWorkers\S*|w|passWithNoTests|forceExit|detectOpenHandles|no-?cache|colou?rs?|logHeapUsage"
                   r"|reporters?\S*|ui|open|update\w*|u|only\w+|o|changed\w*|exit|inspect\S*|recursive))$")
# Those that pass over some tests, by what they are called or by what changed, so that a file may be left out without a word.
NARROWS = re.compile(r"--?(?:only\w+|o|changed\w*|shard|testNamePattern|testPathPatterns?|f?grep|g|f|match|m|findRelatedTests)$")
# Those that a value follows, and those of Jest after which it reads on until the next option. A word after any other is taken for a file.
VALUED = re.compile(r"--?(?:c|config|env\w*|testEnvironment|maxWorkers|minWorkers|maxConcurrency|concurrency|r|root|rootDir|dir|mode|project|pool|reporter|reporter-options?|R|O|outputFile|t|\w*[tT]imeout|T|seed|bail"
                    r"|retry|retries|slow|s|jobs|j|coverage[A-Z]\w+|collectCoverageFrom|testRunner|testSequencer|testResultsProcessor|moduleNameMapper|preset|resolver|transform|global[A-Z]\w+|cacheDirectory"
                    r"|workspace|exclude|require|import|loader|experimental-loader|file|extension|ignore|package|node-option|n|node-arguments|tsconfig)$")
LISTED = re.compile(r"--(?:selectProjects|ignoreProjects|projects|roots|\w+Patterns|setupFiles\w*|reporters|coverageReporters|testMatch|testRegex|moduleDirectories|moduleFileExtensions|modulePaths|snapshotSerializers)$")
LAUNCHERS = re.compile(r"(?:npx|bunx|yarn|pnpm|npm|exec|run|--)$")
COUNTS = re.compile(r"(?:c8|nyc|--?coverage\S*)$")
SHELLS = frozenset({"node", "tsx", "ts-node", "sh", "bash"})  # What starts a script of the project's own.
# A step that comes before the tests and makes nothing that they need.
CHECKS = re.compile(r"(?i)\b(?:\w*lint\w*|prettier|biome|format\w*|types?|typecheck|check\w*|tsc\b.*--?noEmit|rimraf|rm|del|clean\w*|echo)\b")
LOADS = re.compile(r"\s(?:-r|--(?:require|import|loader|experimental-loader))[\s=]")  # What Mocha needs before it reads TypeScript.
# How Node and Bun are told to run tests, with what stands before and after that.
BUILT_IN = re.compile(r"((?:\b[A-Z_][A-Z0-9_]*=(?:'[^']*'|\"[^\"]*\"|\S*)\s+)*)\b(node|tsx|bun)\b((?:(?![&|;])[^\n])*?)\s(--test|test)\b((?:(?![&|;])[^\n])*)")
# Options without which a test may not even load: what is imported first, how files are compiled, which settings are read.
NEEDED = re.compile(r"(?<!\S)--?(?:(?:import|require|r|loader|experimental-loader|env-file|conditions|C|preload|jsx-[\w-]+|tsconfig)(?:=|\s+)(?:'[^']*'|\"[^\"]*\"|\S+)|experimental-[\w-]+)")
TOP = re.compile(r"^(?:(?:import|export|\})(?!\w)|(?:const|let|var)\b.*\brequire\().*", re.MULTILINE)  # Brings something in, unlike a line that tells of it in a string.
BY_ITSELF = re.compile(r"(?:^|\s)node(?: --experimental-[\w-]+)* --test$")  # Node then takes each path as it stands.
# What the name of a script says besides that: nothing, that it runs the same tests in another way, or which kind of tests.
SAME = frozenset("test tests run js ts all jest vitest mocha ava".split())
OTHERWISE = frozenset("watch cov coverage ci debug ui update u dev inspect once fast silent verbose changed staged open report bench".split())
KINDS = frozenset("e2e unit integration browser acceptance functional system smoke component contract performance perf".split())
STEPS = re.compile(r"&&|\|\||[;|]")  # What parts the commands of a script.
# The files that a runner reads by itself, whoever starts it.
SETTINGS = {"jest": ("jest.config.",), "vitest": ("vitest.config.", "vitest.workspace.", "vite.config."), "mocha": (".mocharc.",), "ava": ("ava.config.",)}


class Call(NamedTuple):
    """How a script calls its runner."""
    needs: tuple[str, ...] = ()  # What it sets or gives the runner that a test may need.
    alone: bool = True  # Whether it takes one more file, and runs only that one then.
    built: bool = False  # Whether something is made before the tests run.
    direct: bool = True  # Whether the runner itself reads what is added to the script.
    counts: bool = False  # Whether it measures which lines run, and may fail for too few.


class Package(NamedTuple):
    """The nearest folder with a `package.json` that says how to run a test."""
    root: Path
    names: Collection[str]
    folder: str
    manifest: dict[str, Any]
    scripts: dict[str, str]
    front: str  # What starts a program that the package brings along.

    def settings(self, runner: str) -> list[str]:
        return [name for name in self.names if name.startswith(tuple(str(PurePosixPath(self.folder) / start) for start in SETTINGS[runner]))]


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
    named = IMPORTS.search(text)
    wanted = RUNNERS.get(named[1], named[1]) if named else ""
    if wanted == "playwright":
        return _in_a_browser(names, test)
    folder, _ = above(names, test, "package.json")
    while folder:
        manifest, runner = _mutation_plan._manifest(root / folder), _mutation_plan._runner(root / folder)
        scripts = {name: line for name, line in (manifest.get("scripts") or {}).items() if isinstance(line, str)}
        package = Package(root, names, folder, manifest, scripts, _front(names, folder))
        if SAYS.match(scripts.get("test", "")):
            return None
        if not wanted and BROWSER.search(test) and re.search(r"\bplaywright\b", f"{[*scripts.values()]} {manifest.get('dependencies')} {manifest.get('devDependencies')}"):
            return _in_a_browser(names, test)
        if runner and wanted in ("", runner):
            given = _by_runner(package, runner, test)
            return given and inside(folder) + given
        told = next((told for name, line in scripts.items() if name.startswith("test") and (told := _built_in(line, package.front, wanted))), "")
        if own := told or {"node:test": "node --test", "bun:test": "bun test"}.get(wanted):
            return f"{inside(folder)}{own} {below(folder, test)}" if not BY_ITSELF.search(own) or _all_there(names, test, text) else None
        folder = "" if folder == "." else above(names, folder, "package.json")[0]
    return None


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


def _by_runner(package: Package, runner: str, test: str) -> str | None:
    """The command for a runner of scripts, or None where it would not take the file, or not with what the project gives it elsewhere."""
    file, path = PurePosixPath(test), posixpath.relpath(test, package.folder)
    special = re.search(r"[^\w./@ -]", path)
    if runner in ("jest", "vitest") and not MARK.search(file.stem) and "__tests__" not in file.parts or runner in ("mocha", "ava") and special:
        return None  # The first two take a test by its name, and the others read a path as a pattern.
    found = _script_for(path, runner, package.scripts)
    if found is None or runner == "mocha" and not _mocha_takes(package, file.suffix, package.scripts.get(found[0], "")):
        return None
    script, call = found
    if not script and (test_by := package.scripts.get("test")) and "no test specified" not in test_by and runner not in package.manifest and not package.settings(runner):
        return None  # Something else starts the runner, and nothing tells with what.
    if not call.needs:
        return f"{package.front} {runner}{' run' if runner == 'vitest' else ' --runTestsByPath' if runner == 'jest' and special else ''} {quote(path)}"
    if not call.alone or call.counts and runner not in ("jest", "vitest"):
        return None
    given = [mode for mode, wanted in (("--run", runner == "vitest" and not re.search(r"\brun\b", package.scripts[script])), ("--no-coverage", call.counts),
                                       ("--runTestsByPath", runner == "jest" and (call.direct or special))) if wanted]
    return " ".join([BY_SCRIPT[package.front].format(quote(script)), *given, quote(path)])


def _mocha_takes(package: Package, ending: str, script: str) -> bool:
    """Whether Mocha runs only the file it is given, though its settings may name others, and is set up to read it."""
    own, settings = package.manifest.get("mocha"), package.settings("mocha")
    if "--config" in script or isinstance(own, dict) and "spec" in own or any(re.search(r"\bspec\b", text_of(package.root, name)) for name in settings):
        return False
    return bool(own or settings or LOADS.search(script)) or ending not in (".ts", ".tsx", ".mts", ".cts")


def _script_for(path: str, runner: str, scripts: dict[str, str]) -> tuple[str, Call] | None:
    """The script that runs the tests this one belongs to, and how it calls the runner; no name where none calls it, and None where that can't be told."""
    calls = {name: call for name, line in scripts.items() if (call := _call(line, runner, scripts))}
    # One that watches or counts runs what another one does.
    calls = {name: call for name, call in calls.items() if _words(name).isdisjoint(OTHERWISE)} or calls
    parts = {name: {re.sub(r"^tests?-|-tests?$", "", part) for part in name.lower().split(":")} - SAME for name in scripts}
    held = _words(path) | {*re.split(r"[/.]", path.lower())}
    # Those for this kind of tests, which may start another runner, or for this part of the project.
    fitting = [name for name in scripts if (_words(name) & KINDS & held and (name in calls or _words(name) & {"test", "tests"} or _words(name) <= {"e2e", "unit", "integration", "acceptance"})
                                            or name in calls and not _words(name) & KINDS and parts[name] & {*re.split(r"[/.]", path.lower())})]
    least = min((len(parts[name] - held) for name in fitting), default=0)
    fitting = [name for name in fitting if len(parts[name] - held) == least]
    fitting = fitting or [name for name in calls if name == "test"] or [name for name in calls if parts[name] == {"unit"}] or [name for name in calls if not parts[name]] or [*calls]
    if not fitting:
        return "", Call()
    first, *others = sorted(fitting, key=len)
    call = calls.get(first)
    if call is None or call.built or any(name not in calls or calls[name].needs != call.needs for name in others) or not _checks(scripts.get(f"pre{first}", "echo"), runner):
        return None
    return first, call


def _words(name: str) -> set[str]:
    return {*re.findall(r"[a-z0-9]+", name.lower())}


def _checks(line: str, runner: str) -> bool:
    """Whether these commands make nothing that the tests need. Vitest compiles what it reads, so that a compiler before it only checks."""
    return all(CHECKS.search(step) or runner == "vitest" and re.search(r"\btsc\b", step) for step in STEPS.split(line))


def _call(line: str, runner: str, scripts: Collection[str]) -> Call | None:
    """How a script calls this runner, or None where it does not, or only by way of another script."""
    parts = STEPS.split(line)
    for number, part in enumerate(parts):
        if not re.search(rf"\b_?{runner}\b", part) or runner in scripts and re.search(rf"\b(?:run|yarn|npm|pnpm)\s+{runner}\b", part):
            continue
        try:
            words = shlex.split(part)
        except ValueError:
            return Call((part,), alone=False)
        program = next((at for at, word in enumerate(words) if re.fullmatch(rf"(?:.*/)?_?{runner}(?:\.[cm]?js)?", word)), -1)
        # Else a script of the project's own may be called after it. Other words only speak of it, such as the name of a rule for its files.
        own = next((at for at, word in enumerate(words) if word not in SHELLS), 0)
        if program >= 0 or re.search(rf"\b{runner}\b", words[own]):
            needs, alone = _given(words, max(program, own), runner)
            built = number > 0 and not _checks("&&".join(parts[:number]), runner)
            return Call(needs if program >= 0 else (words[own], *needs), alone and len(parts) == 1, built, program >= 0, any(map(COUNTS.match, words)))
    return None


def _given(words: list[str], at: int, runner: str) -> tuple[tuple[str, ...], bool]:
    """What a command sets or gives the runner that is its word `at` and that a test may need, and whether one more file would be all that it runs."""
    def plain(word: str) -> bool:
        return bool(PLAIN.match(word) or COUNTS.match(word)) and not (runner == "mocha" and word in ("--ui", "-u"))  # Where they name the way tests are written.

    def narrows(option: str) -> bool:
        """Whether it passes over some tests, or starts a watcher that does not end; Vitest does end when it is told to run."""
        return bool(NARROWS.match(option) or re.match("-t$" if runner == "vitest" else "--watch|-t$" if runner == "jest" else "--watch|-w$", option))

    needs, alone, before = [word for word in words[:at] if not LAUNCHERS.match(word) and word not in SHELLS and not plain(word)], True, ""
    for word in words[at + 1:]:
        option = word.partition("=")[0]
        if word.startswith("-"):
            needs += [word] if word != "--" and not plain(word) else []
            alone = alone and not narrows(option)
            before = option if runner == "jest" and LISTED.match(option) else word
        elif VALUED.match(before) or NARROWS.match(before) or runner == "jest" and LISTED.match(before):
            needs += [word] if not plain(before) else []
            before = before if LISTED.match(before) else ""
        elif not plain(word):
            alone = False
    return tuple(needs), alone


def _built_in(line: str, front: str, wanted: str) -> str:
    """How a script starts the tests of Node or Bun, with what they need to load, or "" where it does not, or starts others than those `wanted`."""
    found = BUILT_IN.search(line)
    if not found or (found[2] == "bun") is not (found[4] == "test") or found[3].strip() == "run" or wanted not in ("", "bun:test" if found[2] == "bun" else "node:test"):
        return ""
    needed = "".join(f" {option}" for option in NEEDED.findall(f"{found[3]} {found[5]}"))
    return f"{found[1]}{front + ' ' if found[2] == 'tsx' else ''}{found[2]}" + (f" test{needed}" if found[2] == "bun" else f"{needed} --test")
