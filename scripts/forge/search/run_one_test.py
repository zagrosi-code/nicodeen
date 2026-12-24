"""The command that runs just one test file, as far as the files of the project tell it."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path, PurePosixPath
import posixpath
import re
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
# A `test` script that only says how else to run them, unlike the one that npm writes into every new package.
SAYS = re.compile(r"\s*(?:echo|node -e)\b(?!.*no test specified)")
UNITTEST = re.compile(r"\bunittest\.(?:\w*TestCase|main)\b|\bfrom unittest import .*TestCase\b")
# Where a Python project says what it is tested with.
SETTINGS = re.compile(r"(?:pyproject\.toml|setup\.(?:cfg|py)|tox\.ini|Pipfile|noxfile\.py|[\w.-]*requirements[\w.-]*\.(?:txt|in)|requirements/[\w.-]+\.(?:txt|in))$")
SUITE = re.compile(r"^[ \t]*(?:@\w+(?:\([^)\n]*\))?\s+|[a-z]+[ \t]+)*(?:class|struct|object|extension)[ \t]+([A-Za-z_]\w*)", re.MULTILINE)
ANDROID = re.compile(r"\bcom\.android\.|\bandroid\s*\{|\blibs\.plugins\.android\b")


class Runner:
    """The command for one test file after another. Nothing is run or guessed: where the project does not tell, there is none."""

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
        return f"{_inside(module)}go test {quote(package if package == '.' else f'./{package}')}" if module else None

    def _rust(self, test: str, file: PurePosixPath, text: str) -> str | None:
        crate, _ = self._above(test, "Cargo.toml")
        if not crate:
            return None
        front = "cargo test" + ("" if crate == "." else f" --manifest-path {quote(f'{crate}/Cargo.toml')}")
        inside = PurePosixPath(posixpath.relpath(test, crate))
        top, *rest = inside.with_suffix("").parts
        if top == "src" and rest:
            kind = {("lib",): " --lib", ("main",): " --bins"}.get(tuple(rest)) or (f" --bin {quote(rest[1])}" if rest[0] == "bin" and len(rest) > 1 else "")
            return front + (kind or f" {quote('::'.join(rest[:-1] if rest[-1] == 'mod' else rest))}::")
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
            return f" --test {quote(listed[0]['name'])} {'::'.join(rest)}::" if len(listed) == 1 else ""
        return f" --test {quote(rest[0])}" if len(rest) == 1 or rest[1:] == ["main"] else ""

    def _ruby(self, test: str, file: PurePosixPath, text: str) -> str:
        if file.stem.endswith("_spec"):
            home = self._above(test, ".rspec", "Gemfile")[0] or "."
            return f"{_inside(home)}bundle exec rspec {_below(home, test)}"
        home = next((str(folder.parent) for folder in reversed(file.parents) if folder.name == "test"), ".")
        by = next((command for command in ("bin/rails test", "bin/test") if str(PurePosixPath(home) / command.split()[0]) in self.names), "bundle exec ruby -Itest")
        return f"{_inside(home)}{by} {_below(home, test)}"

    def _php(self, test: str, file: PurePosixPath, text: str) -> str:
        home = self._above(test, "phpunit.xml", "phpunit.xml.dist", "composer.json")[0] or "."
        return f"{_inside(home)}vendor/bin/{'pest' if str(PurePosixPath(home) / 'tests/Pest.php') in self.names else 'phpunit'} {_below(home, test)}"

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

    def _mix(self, test: str, file: PurePosixPath, text: str) -> str:
        home = self._above(test, "mix.exs")[0] or "."
        return f"{_inside(home)}mix test {_below(home, test)}"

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
                return self._by_runner(runner, folder, test, manifest, scripts, f"{_inside(folder)}{front} {runner}")
            plain = next((found[1] for name, line in scripts.items() if name.startswith("test") and (found := re.search(r"\b(node --test|bun test)\b", line))), "")
            if own := {"node:test": "node --test", "bun:test": "bun test"}.get(wanted) or ("" if wanted else plain):
                return f"{_inside(folder)}{own} {_below(folder, test)}"
            folder = "" if folder == "." else self._above(folder, "package.json")[0]
        return None

    def _by_runner(self, runner: str, folder: str, test: str, manifest: dict[str, Any], scripts: dict[str, str], front: str) -> str | None:
        """The command for a runner of scripts, or None where it would not take the file, or not with what the project gives it elsewhere."""
        file, below = PurePosixPath(test), posixpath.relpath(test, folder)
        special = re.search(r"[^\w./@ -]", below)
        if runner in ("jest", "vitest"):
            if not MARK.search(file.stem) and "__tests__" not in file.parts:
                return None
            return f"{front}{' run' if runner == 'vitest' else ' --runTestsByPath' if special else ''} {quote(below)}"
        set_up = "mocha" in manifest or any(name.startswith(str(PurePosixPath(folder) / ".mocharc.")) for name in self.names)
        if runner == "mocha" and not set_up and (file.suffix in (".ts", ".tsx", ".mts", ".cts") or any(re.search(r"\bmocha\b[^&|;]*\s--?\w", line) for line in scripts.values())):
            return None
        return None if special else f"{front} {quote(below)}"  # Mocha and AVA read a path as a pattern.


def _suite(text: str, stem: str) -> str:
    """The class that holds the tests: the one called after the file, else the first that is called like a test, else the first."""
    names = SUITE.findall(text)
    return next((name for name in (stem, *(name for name in names if re.search("Test|Spec", name)), *names) if name in names), "")


def _below(folder: str, path: str) -> str:
    return quote(posixpath.relpath(path, folder))


def _inside(folder: str) -> str:
    return "" if folder == "." else f"cd {quote(folder)} && "
