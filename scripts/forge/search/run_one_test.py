"""The command that runs just one test file: the one the project's files tell, and else the usual one of its language."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path, PurePosixPath
import posixpath
import re
import shlex
from shlex import quote
import tomllib
from typing import Any

from ..testing import mutation_plan as _mutation_plan
from .test_finder import MARK, SCRIPTS, text_of

IMPORTS = re.compile(r"""["'](vitest|@jest/globals|node:test|bun:test|@playwright/test|mocha|ava)["']""")
BROWSER = re.compile(r"\.e2e\.|(?:^|/)(?:e2e|playwright)/")
# Runners whose commands need more than a file: Cypress a server, and Deno the rights that a test is given.
ELSEWHERE = re.compile(r"\.cy\.\w+$|(?:^|/)cypress/"), re.compile(r"\bDeno\.test\b|[\"'](?:jsr:|https://deno\.land/)")
LOCKS = {"pnpm-lock.yaml": "pnpm exec", "yarn.lock": "yarn", "bun.lock": "bunx", "bun.lockb": "bunx"}
# How each of those runs a script of the project with one more argument.
BY_SCRIPT = {"npx": "npm run {} --", "pnpm exec": "pnpm run {}", "yarn": "yarn run {}", "bunx": "bun run {}"}
# A `test` script that only says how else to run them, unlike the one that npm writes into every new package.
SAYS = re.compile(r"\s*(?:echo|node -e)\b(?!.*no test specified)")
# What a script may add to its runner without changing what a test needs: it watches, counts, reports or stops early.
PLAIN = re.compile(r"(?:run|watch|dev|--?(?:run|watch\w*|no-watch|coverage\S*|ci|silent|verbose|runInBand|i|bail\S*|b|maxWorkers\S*|w|passWithNoTests|forceExit|detectOpenHandles|no-?cache|colou?rs?|logHeapUsage"
                   r"|reporters?\S*|ui|open|update\w*|u|changed\w*|only\w+|o|exit|inspect\S*))$")
VALUED = frozenset({"--maxWorkers", "-w", "--reporter", "--reporters", "--bail", "--coverageDirectory"})  # Those of them that a value may follow.
LAUNCHERS = re.compile(r"(?:npx|bunx|yarn|pnpm|npm|exec|run|c8|nyc|--)$")
SHELLS = frozenset({"node", "tsx", "ts-node", "sh", "bash"})  # What starts a script of the project's own.
LOADS = re.compile(r"\s(?:-r|--(?:require|import|loader|experimental-loader))[\s=]")  # What Mocha needs before it reads TypeScript.
# How Node and Bun are told to run tests, with what stands before and after that.
BUILT_IN = re.compile(r"((?:\b[A-Z_][A-Z0-9_]*=(?:'[^']*'|\"[^\"]*\"|\S*)\s+)*)\b(node|tsx|bun)\b((?:(?![&|;])[^\n])*?)\s(--test|test)\b((?:(?![&|;])[^\n])*)")
# Options without which a test may not even load: what is imported first, how files are compiled, which settings are read.
NEEDED = re.compile(r"(?<!\S)--?(?:(?:import|require|r|loader|experimental-loader|env-file|conditions|C|preload|jsx-[\w-]+|tsconfig)(?:=|\s+)(?:'[^']*'|\"[^\"]*\"|\S+)|experimental-[\w-]+)")
# The tags that a Go file asks for, without the names of systems and versions, which nobody gives.
GO_TAGS = re.compile(r"^//(?:go:build| ?\+build)\s+(.+)$", re.MULTILINE)
GO_SYSTEM = re.compile(r"(?:aix|android|darwin|dragonfly|freebsd|hurd|illumos|ios|js|linux|nacl|netbsd|openbsd|plan9|solaris|unix|wasip1|windows|zos|386|amd64|arm|arm64|loong64|mips\w*|ppc64\w*|riscv64|s390x"
                       r"|sparc64|wasm|cgo|gc|gccgo|race|msan|asan|go1\.\d+)$")
FEATURES = re.compile(r"^#!\[cfg\((?:all\()?feature\s*=\s*\"([\w-]+)\"", re.MULTILINE)  # Of a crate in Rust.
UNITTEST = re.compile(r"\bunittest\.(?:\w*TestCase|main)\b|\bfrom unittest import .*TestCase\b")
# Where a Python project says what it is tested with.
SETTINGS = re.compile(r"(?:pyproject\.toml|setup\.(?:cfg|py)|tox\.ini|Pipfile|noxfile\.py|[\w.-]*requirements[\w.-]*\.(?:txt|in)|requirements/[\w.-]+\.(?:txt|in))$")
SUITE = re.compile(r"^[ \t]*(?:@\w+(?:\([^)\n]*\))?\s+|[a-z]+[ \t]+)*(?:class|struct|object|extension)[ \t]+([A-Za-z_]\w*)", re.MULTILINE)
ANDROID = re.compile(r"\bcom\.android\.|\bandroid\s*\{|\blibs\.plugins\.android\b")


class Runner:
    """The command for one test file after another. Nothing is run. There is none where the project lacks what the usual command needs, or gives its
    own more than can be told apart."""

    def __init__(self, root: Path, names: Collection[str]):
        self.root, self.names = root, names

    def __call__(self, test: str) -> str | None:
        file = PurePosixPath(test)
        make = {".py": self._python, ".go": self._go, ".rs": self._rust, ".rb": self._ruby, ".php": self._php, ".cs": self._dotnet, ".swift": self._swift,
                ".java": self._jvm, ".kt": self._jvm, ".groovy": self._jvm, ".ex": self._mix, ".exs": self._mix} | dict.fromkeys(SCRIPTS, self._script)
        return make[file.suffix](test, file, text_of(self.root, test)) if file.suffix in make else None

    def _above(self, test: str, *files: str) -> tuple[str, str]:
        """The nearest folder over a test that holds one of these files, "." for the root, and that file."""
        for folder in PurePosixPath(test).parents:
            for file in files:
                if str(folder / file) in self.names:
                    return str(folder), file
        return "", ""

    def _pytest(self, home: str) -> bool:
        """Whether the project in this folder, or the whole repository, is set up for pytest."""
        files = [name for front in {"", "" if home == "." else f"{home}/"} for name in self.names if name.startswith(front) and SETTINGS.fullmatch(name, len(front))]
        return any(PurePosixPath(name).name in ("conftest.py", "pytest.ini") for name in self.names) or any("pytest" in text_of(self.root, name) for name in files)

    def _python(self, test: str, file: PurePosixPath, text: str) -> str | None:
        home = self._above(test, "manage.py", "pyproject.toml", "setup.py", "setup.cfg", "tox.ini", "uv.lock")[0] or "."
        locks = {name for name in ("uv.lock", "poetry.lock") if name in self.names or f"{home}/{name}" in self.names}
        front = f"{_inside(home)}{'uv run ' if 'uv.lock' in locks else 'poetry run ' if locks else ''}python"
        pytest = self._pytest(home)
        if "django.test" in text and not pytest:
            module = posixpath.relpath(test, home).removesuffix(".py").replace("/", ".")
            return f"{front} manage.py test {quote(module)}" if str(PurePosixPath(home) / "manage.py") in self.names else None
        return f"{front} -m {'unittest' if UNITTEST.search(text) and not pytest else 'pytest'} {_below(home, test)}"

    def _go(self, test: str, file: PurePosixPath, text: str) -> str | None:
        module, _ = self._above(test, "go.mod")
        package = posixpath.relpath(file.parent, module or ".")
        asked = {tag for line in GO_TAGS.findall(text.partition("\npackage ")[0]) for tag in re.findall(r"(?<![!\w.])[\w.]+", line) if not GO_SYSTEM.match(tag)}
        tags = f"-tags {','.join(sorted(asked))} " if asked else ""
        return f"{_inside(module)}go test {tags}{quote(package if package == '.' else f'./{package}')}" if module and "ignore" not in asked else None

    def _rust(self, test: str, file: PurePosixPath, text: str) -> str | None:
        crate, _ = self._above(test, "Cargo.toml")
        if not crate:
            return None
        features = f" --features {','.join(dict.fromkeys(asked))}" if (asked := FEATURES.findall(text)) else ""
        front = "cargo test" + ("" if crate == "." else f" --manifest-path {quote(f'{crate}/Cargo.toml')}") + features
        inside = PurePosixPath(posixpath.relpath(test, crate))
        top, *rest = inside.with_suffix("").parts
        if top == "src" and rest:
            kind = {("lib",): " --lib", ("main",): " --bins"}.get(tuple(rest)) or (f" --bin {quote(rest[1])}" if rest[0] == "bin" and len(rest) > 1 else "")
            module = _module(rest[:-1] if rest[-1] == "mod" else rest)
            return front + (kind or f" {module}") if kind or module else None
        return front + target if top == "tests" and (target := self._target(crate, inside, rest)) else None

    def _target(self, crate: str, inside: PurePosixPath, rest: list[str]) -> str:
        """What Cargo calls a file of its `tests` folder: a target by its own name or by that of its folder, or one that the manifest names."""
        try:
            manifest: dict[str, Any] = tomllib.loads(text_of(self.root, posixpath.normpath(f"{crate}/Cargo.toml")))
        except tomllib.TOMLDecodeError:
            return ""
        listed = [target for target in manifest.get("test", []) if target.get("name")]
        if name := next((target["name"] for target in listed if target.get("path") == str(inside)), ""):
            return f" --test {quote(name)}"
        if manifest.get("package", {}).get("autotests") is False:  # Then a file of tests is a module of a target.
            return f" --test {quote(listed[0]['name'])} {_module(rest)}" if len(listed) == 1 and _module(rest) else ""
        return f" --test {quote(rest[0])}" if len(rest) == 1 or rest[1:] == ["main"] else ""

    def _ruby(self, test: str, file: PurePosixPath, text: str) -> str | None:
        bundle = "bundle exec " if self._above(test, "Gemfile")[0] else ""
        if file.stem.endswith("_spec"):
            home, _ = self._above(test, ".rspec", "Gemfile")
            return f"{_inside(home)}{bundle}rspec {_below(home, test)}" if home else None
        home = next((str(folder.parent) for folder in reversed(file.parents) if folder.name == "test"), ".")
        by = next((command for command in ("bin/rails test", "bin/test") if str(PurePosixPath(home) / command.split()[0]) in self.names), f"{bundle}ruby -Itest")
        return f"{_inside(home)}{by} {_below(home, test)}"

    def _php(self, test: str, file: PurePosixPath, text: str) -> str | None:
        home, _ = self._above(test, "phpunit.xml", "phpunit.xml.dist", "composer.json")
        return f"{_inside(home)}vendor/bin/{'pest' if str(PurePosixPath(home) / 'tests/Pest.php') in self.names else 'phpunit'} {_below(home, test)}" if home else None

    def _dotnet(self, test: str, file: PurePosixPath, text: str) -> str | None:
        projects = {str(PurePosixPath(name).parent) for name in self.names if name.endswith(".csproj")}
        project = next((folder for folder in map(str, file.parents) if folder in projects), None)
        return f"dotnet test {quote(project)} --filter FullyQualifiedName~{suite}" if project and (suite := _suite(text, file.stem)) else None

    def _swift(self, test: str, file: PurePosixPath, text: str) -> str | None:
        home, _ = self._above(test, "Package.swift")
        # A file often holds several classes of tests.
        suites = [name for name in dict.fromkeys(SUITE.findall(text)) if re.search(r"(?:Tests?|TestCase|Spec)$", name)] or [*filter(None, [_suite(text, file.stem)])]
        return f"{_inside(home)}swift test --filter {quote('|'.join(suites))}" if home and suites else None

    def _jvm(self, test: str, file: PurePosixPath, text: str) -> str | None:
        module, build = self._above(test, "build.gradle", "build.gradle.kts", "pom.xml")
        suite = _suite(text, file.stem)
        if not module or not suite:
            return None
        if build == "pom.xml":
            home = [str(folder) for folder in PurePosixPath(test).parents if str(folder / "pom.xml") in self.names][-1]
            front = "./mvnw" if str(PurePosixPath(home) / "mvnw") in self.names else "mvn"
            return f"{_inside(home)}{front}{'' if module == home else f' -pl {_below(home, module)}'} test -Dtest={suite}"
        home, _ = self._above(f"{module}/build.gradle", "gradlew")
        kind = re.search(r"(?:^|/)src/(\w+)/", posixpath.relpath(test, module))
        task = kind[1] if kind else "test"  # A set of tests is run by the task of its name, but for those of all platforms and of Android.
        if not home or task != "test" and (not task.endswith("Test") or task == "commonTest") or ANDROID.search(text_of(self.root, posixpath.normpath(f"{module}/{build}"))):
            return None
        path = "" if module == home else f":{posixpath.relpath(module, home).replace('/', ':')}:"
        return f"{_inside(home)}./gradlew {quote(path + task)} --tests '*{suite}'"

    def _mix(self, test: str, file: PurePosixPath, text: str) -> str | None:
        home, _ = self._above(test, "mix.exs")
        return f"{_inside(home)}mix test {_below(home, test)}" if home else None

    def _script(self, test: str, file: PurePosixPath, text: str) -> str | None:
        """By the runner that the test itself names, else by the one that the nearest package.json does."""
        if any(where.search(held) for where, held in zip(ELSEWHERE, (test, text))):
            return None
        front = LOCKS.get(self._above(test, *LOCKS)[1], "npx")
        named = IMPORTS.search(text)
        wanted = named[1] if named else "@playwright/test" if BROWSER.search(test) else ""
        if wanted == "@playwright/test":
            home, _ = self._above(test, *(f"playwright.config.{ending}" for ending in ("ts", "js", "mts", "mjs")))
            return f"{_inside(home)}{front} playwright test {_below(home, test)}" if home else None
        folder, _ = self._above(test, "package.json")
        while folder:
            manifest = _mutation_plan._manifest(self.root / folder)
            scripts = {name: line for name, line in (manifest.get("scripts") or {}).items() if isinstance(line, str)}
            runner = _mutation_plan._runner(self.root / folder)
            if SAYS.match(scripts.get("test", "")):
                return None
            if runner and wanted in ("", runner, f"@{runner}/globals"):
                command = self._by_runner(runner, folder, test, manifest, scripts, front)
                return command and _inside(folder) + command
            told = next((command for name, line in scripts.items() if name.startswith("test") and (command := _built_in(line, front, wanted))), "")
            if own := told or {"node:test": "node --test", "bun:test": "bun test"}.get(wanted):
                return f"{_inside(folder)}{own} {_below(folder, test)}"
            folder = "" if folder == "." else self._above(folder, "package.json")[0]
        return None

    def _by_runner(self, runner: str, folder: str, test: str, manifest: dict[str, Any], scripts: dict[str, str], front: str) -> str | None:
        """The command for a runner of scripts, or None where it would not take the file, or not with what the project gives it elsewhere."""
        file, below = PurePosixPath(test), posixpath.relpath(test, folder)
        special = re.search(r"[^\w./@ -]", below)
        if runner in ("jest", "vitest") and not MARK.search(file.stem) and "__tests__" not in file.parts or runner in ("mocha", "ava") and special:
            return None  # The first two take a test by its name, and the others read a path as a pattern.
        script, given = next(((name, given) for name in sorted(scripts, key=lambda name: (name != "test", not name.startswith("test"))) if (given := _given(scripts[name], runner))), ("", "plain"))
        set_up = "mocha" in manifest or any(name.startswith(str(PurePosixPath(folder) / ".mocharc.")) for name in self.names) or LOADS.search(scripts.get(script, ""))
        if runner == "mocha" and not set_up and file.suffix in (".ts", ".tsx", ".mts", ".cts"):
            return None
        mode = " --runTestsByPath" if runner == "jest" and special else ""
        if given == "plain":
            return f"{front} {runner}{' run' if runner == 'vitest' else mode} {quote(below)}"
        mode = " --run" if runner == "vitest" and not re.search(r"\brun\b", scripts[script]) else mode
        return f"{BY_SCRIPT[front].format(quote(script))}{mode} {quote(below)}" if given == "whole" else None


def _given(line: str, runner: str) -> str:
    """What a script gives its runner: "" where it does not call it, "plain" where nothing of it matters to a test, "whole" where something does and the
    script can take one more file, and else "mixed", such as where it names the files itself."""
    for part in filter(re.compile(rf"\b_?{runner}\b").search, re.split(r"&&|\|\||[;|]", line)):
        try:
            words = shlex.split(part)
        except ValueError:
            return "mixed"
        program = next((at for at, word in enumerate(words) if re.fullmatch(rf"(?:.*/)?_?{runner}(?:\.[cm]?js)?", word)), -1)
        # Else a script of the project's own may be called after it. Other words only speak of it, such as the name of a rule for its files.
        own = next((at for at, word in enumerate(words) if word not in SHELLS), 0)
        if program >= 0 or re.search(rf"\b{runner}\b", words[own]):
            return _taken(words, max(program, own), runner, program < 0, part == line)
    return ""


def _taken(words: list[str], at: int, runner: str, wrapped: bool, alone: bool) -> str:
    """What a command gives the runner that is its word `at`, or that is `wrapped` in what this word names."""
    def plain(word: str) -> bool:
        return bool(PLAIN.match(word)) and not (runner == "mocha" and word in ("--ui", "-u"))  # Where they name the way tests are written.

    needs, files = wrapped or not all(LAUNCHERS.match(word) or plain(word) for word in words[:at]), False
    for before, word in zip(words[at:], words[at + 1:]):
        if word.startswith("-") and word != "--":
            needs = needs or not plain(word)
        elif not plain(word) and word != "--" and before not in VALUED:
            files = files or not before.startswith("-") or "=" in before or plain(before)
    if not needs:
        return "plain"
    return "whole" if alone and not files else "mixed"


def _built_in(line: str, front: str, wanted: str) -> str:
    """How a script starts the tests of Node or Bun, with what they need to load, or "" where it does not, or starts others than those `wanted`."""
    found = BUILT_IN.search(line)
    if not found or (found[2] == "bun") is not (found[4] == "test") or found[3].strip() == "run" or wanted not in ("", "bun:test" if found[2] == "bun" else "node:test"):
        return ""
    needed = "".join(f" {option}" for option in NEEDED.findall(f"{found[3]} {found[5]}"))
    return f"{found[1]}{front + ' ' if found[2] == 'tsx' else ''}{found[2]}" + (f" test{needed}" if found[2] == "bun" else f"{needed} --test")


def _module(parts: list[str]) -> str:
    """What a filter calls a module of Rust, or "" for a file that only an attribute can bring in, under a name of its own."""
    return "".join(f"{part}::" for part in parts) if all(map(str.isidentifier, parts)) else ""


def _suite(text: str, stem: str) -> str:
    """The class that holds the tests: the one called after the file, else the first that is called like a test, else the first."""
    names = SUITE.findall(text)
    return next((name for name in (stem, *(name for name in names if re.search("Test|Spec", name)), *names) if name in names), "")


def _below(folder: str, path: str) -> str:
    return quote(posixpath.relpath(path, folder))


def _inside(folder: str) -> str:
    return "" if folder == "." else f"cd {quote(folder)} && "
