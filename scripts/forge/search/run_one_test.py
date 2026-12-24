"""The command that runs just one test file: the one the project's files tell, and else the usual one of its language."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path, PurePosixPath
import posixpath
import re
from shlex import quote
import tomllib
from typing import Any

from .run_in_node import above, below, command as in_node, inside
from .test_finder import SCRIPTS, text_of

# What a file of Go or Rust has to be built with. A group that is turned down asks for nothing.
GO_TAGS = re.compile(r"^//(?:go:build| ?\+build)\s+(.+)$", re.MULTILINE)
GO_SYSTEM = re.compile(r"(?:aix|android|darwin|dragonfly|freebsd|hurd|illumos|ios|js|linux|nacl|netbsd|openbsd|plan9|solaris|unix|wasip1|windows|zos|386|amd64|arm|arm64|loong64|mips\w*|ppc64\w*|riscv64|s390x"
                       r"|sparc64|wasm|cgo|gc|gccgo|race|msan|asan|go1\.\d+)$")  # Names of systems and versions, which nobody gives.
CONDITION = re.compile(r"^#!\[cfg\((.*?)\)\]", re.MULTILINE | re.DOTALL)
FEATURE = re.compile(r"feature\s*=\s*\"([\w-]+)\"")
RUST_SYSTEM = re.compile(r"(?:all|any|unix|windows|test|debug_assertions|panic|target_\w+)$")
REFUSED = re.compile(r"(?:!|\bnot)\s*\((?:[^()]|\([^()]*\))*\)")
# How a test in Python is written: for pytest alone, or for the class that the standard library or Django has for it.
PYTEST = re.compile(r"^\s*(?:import|from)\s+pytest\b", re.MULTILINE)
FUNCTIONS = re.compile(r"^(?:(?:async\s+)?def\s+test|class\s+Test\w*\s*(?:\(\s*\))?:)", re.MULTILINE)
UNITTEST = re.compile(r"\bunittest\.(?:\w*TestCase|main)\b|\bfrom unittest import .*TestCase\b|^class\s+\w+\([^)]*TestCase\b", re.MULTILINE)
IMPORTED = re.compile(r"^\s*(?:import|from)\s+(\w+)\b", re.MULTILINE)
DJANGO = re.compile(r"^\s*(?:import|from)\s+(?:django|rest_framework)\b", re.MULTILINE)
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
                ".java": self._jvm, ".kt": self._jvm, ".groovy": self._jvm, ".ex": self._mix, ".exs": self._mix} | dict.fromkeys(SCRIPTS, lambda test, _file, text: in_node(self.root, self.names, test, text))
        return make[file.suffix](test, file, text_of(self.root, test)) if file.suffix in make else None

    def _above(self, test: str, *files: str) -> tuple[str, str]:
        return above(self.names, test, *files)

    def _read(self, folder: str, name: str) -> str:
        return text_of(self.root, posixpath.normpath(f"{folder}/{name}"))

    def _settings(self, home: str) -> str:
        """What the project in this folder, or the whole repository, says that it is tested with."""
        files = [name for front in {"", "" if home == "." else f"{home}/"} for name in self.names if name.startswith(front) and SETTINGS.fullmatch(name, len(front))]
        return "\n".join([*(text_of(self.root, name) for name in files), *("pytest" for name in self.names if PurePosixPath(name).name in ("conftest.py", "pytest.ini"))])

    def _python(self, test: str, file: PurePosixPath, text: str) -> str | None:
        home = self._above(test, "manage.py", "pyproject.toml", "setup.py", "setup.cfg", "tox.ini", "uv.lock")[0] or "."
        locks = {name for name in ("uv.lock", "poetry.lock") if name in self.names or f"{home}/{name}" in self.names}
        front = f"{inside(home)}{'uv run ' if 'uv.lock' in locks else 'poetry run ' if locks else ''}python"
        settings, unittest = self._settings(home), UNITTEST.search(text)
        django = DJANGO.search(text) or re.search(r"(?i)\bdjango\b", settings)
        if "pytest" in settings or PYTEST.search(text) or not django and not unittest and FUNCTIONS.search(text):
            return f"{front} -m pytest {below(home, test)}"
        if str(PurePosixPath(home) / "manage.py") in self.names:
            return f"{front} manage.py test {quote(posixpath.relpath(test, home).removesuffix('.py').replace('/', '.'))}"
        if django or not unittest:
            return None
        # A module that a test imports by its bare name is found only from the folder that both are in.
        beside = any(str(file.parent / f"{name}.py") in self.names and str(PurePosixPath(home) / f"{name}.py") not in self.names for name in IMPORTED.findall(text))
        return f"{front} -m unittest {f'discover -s {below(home, str(file.parent))} -p {quote(file.name)}' if beside else below(home, test)}"

    def _go(self, test: str, file: PurePosixPath, text: str) -> str | None:
        module, _ = self._above(test, "go.mod")
        package = posixpath.relpath(file.parent, module or ".")
        asked = {tag for line in GO_TAGS.findall(text.partition("\npackage ")[0]) for tag in re.findall(r"(?<![!\w.])[\w.]+", REFUSED.sub("", line)) if not GO_SYSTEM.match(tag)}
        tags = f"-tags {','.join(sorted(asked))} " if asked else ""
        return f"{inside(module)}go test {tags}{quote(package if package == '.' else f'./{package}')}" if module and "ignore" not in asked else None

    def _rust(self, test: str, file: PurePosixPath, text: str) -> str | None:
        crate, _ = self._above(test, "Cargo.toml")
        asked = REFUSED.sub("", " ".join(CONDITION.findall(text)))
        if not crate or not all(map(RUST_SYSTEM.match, re.findall(r"\w+", re.sub(r"\w+\s*=\s*\"[^\"]*\"", "", asked)))):
            return None  # No option gives a condition of the project's own.
        try:
            manifest: dict[str, Any] = tomllib.loads(self._read(crate, "Cargo.toml"))
        except tomllib.TOMLDecodeError:
            return None
        path = posixpath.relpath(test, crate)
        target, needed = _target(manifest, path)
        features = ",".join(dict.fromkeys([*FEATURE.findall(asked), *needed]))
        front = "cargo test" + ("" if crate == "." else f" --manifest-path {quote(f'{crate}/Cargo.toml')}") + (f" --features {quote(features)}" if features else "")
        return f"{front} {target}" if target else None

    def _ruby(self, test: str, file: PurePosixPath, text: str) -> str | None:
        home, sign = self._above(test, ".rspec", "Gemfile")
        bundle = "bundle exec " if self._above(test, "Gemfile")[0] else ""
        if file.stem.endswith("_spec"):
            specs = [PurePosixPath(name).name for name in self.names if name.endswith(".gemspec") and str(PurePosixPath(name).parent) == home]
            gems = " ".join(self._read(home, name) for name in ("Gemfile", "Gemfile.lock", *specs)) if home else ""
            if sign == ".rspec" or re.search(r"\brspec\b", gems):
                return f"{inside(home)}{bundle}rspec {below(home, test)}"
            return f"{inside(home)}{bundle}ruby -Ilib -Ispec {below(home, test)}" if re.search(r"\bminitest\b", gems) else None
        home = next((str(folder.parent) for folder in reversed(file.parents) if folder.name == "test"), ".")
        by = next((command for command in ("bin/rails test", "bin/test") if str(PurePosixPath(home) / command.split()[0]) in self.names), f"{bundle}ruby -Ilib -Itest")
        return f"{inside(home)}{by} {below(home, test)}"

    def _php(self, test: str, file: PurePosixPath, text: str) -> str | None:
        """By the program that Composer puts beside the nearest `composer.json` that asks for one, with the settings nearest to the test."""
        for home in map(str, file.parents):
            asks = re.search(r"\"(?:phpunit/(phpunit)|pestphp/(pest))\"", self._read(home, "composer.json")) if str(PurePosixPath(home) / "composer.json") in self.names else None
            if asks:
                settings, name = self._above(test, "phpunit.xml", "phpunit.xml.dist")
                given = f" -c {below(home, f'{settings}/{name}')}" if settings not in ("", home) and PurePosixPath(settings).is_relative_to(home) else ""
                return f"{inside(home)}vendor/bin/{'pest' if str(PurePosixPath(home) / 'tests/Pest.php') in self.names else asks[1] or asks[2]}{given} {below(home, test)}"
        return None

    def _dotnet(self, test: str, file: PurePosixPath, text: str) -> str | None:
        projects = {str(PurePosixPath(name).parent) for name in self.names if name.endswith(".csproj")}
        project = next((folder for folder in map(str, file.parents) if folder in projects), None)
        return f"dotnet test {quote(project)} --filter FullyQualifiedName~{suite}" if project and (suite := _suite(text, file.stem)) else None

    def _swift(self, test: str, file: PurePosixPath, text: str) -> str | None:
        home, _ = self._above(test, "Package.swift")
        # A file often holds several classes of tests.
        suites = [name for name in dict.fromkeys(SUITE.findall(text)) if re.search(r"(?:Tests?|TestCase|Spec)$", name)] or [*filter(None, [_suite(text, file.stem)])]
        return f"{inside(home)}swift test --filter {quote('|'.join(suites))}" if home and suites else None

    def _jvm(self, test: str, file: PurePosixPath, text: str) -> str | None:
        module, build = self._above(test, "build.gradle", "build.gradle.kts", "pom.xml")
        suite = _suite(text, file.stem)
        if not module or not suite:
            return None
        if build == "pom.xml":
            home = [str(folder) for folder in PurePosixPath(test).parents if str(folder / "pom.xml") in self.names][-1]
            front = "./mvnw" if str(PurePosixPath(home) / "mvnw") in self.names else "mvn"
            return f"{inside(home)}{front}{'' if module == home else f' -pl {below(home, module)}'} test -Dtest={suite}"
        home, _ = self._above(f"{module}/build.gradle", "gradlew")
        kind = re.search(r"(?:^|/)src/(\w+)/", posixpath.relpath(test, module))
        task = kind[1] if kind else "test"  # A set of tests is run by the task of its name, but for those of all platforms and of Android.
        if not home or task != "test" and (not task.endswith("Test") or task == "commonTest") or ANDROID.search(text_of(self.root, posixpath.normpath(f"{module}/{build}"))):
            return None
        path = "" if module == home else f":{posixpath.relpath(module, home).replace('/', ':')}:"
        return f"{inside(home)}./gradlew {quote(path + task)} --tests '*{suite}'"

    def _mix(self, test: str, file: PurePosixPath, text: str) -> str | None:
        home, _ = self._above(test, "mix.exs")
        return f"{inside(home)}mix test {below(home, test)}" if home else None


def _target(manifest: dict[str, Any], path: str) -> tuple[str, list[str]]:
    """What tells Cargo to run the tests in a file of a crate, or "" where that can't be told, and the features that the manifest asks for then."""
    top, *rest = PurePosixPath(path).with_suffix("").parts
    if top == "src" and rest:
        name = rest[1] if rest[0] == "bin" and len(rest) > 1 else ""
        module = _module(rest[:-1] if rest[-1] == "mod" else rest)
        kind = {("lib",): "--lib", ("main",): "--bins"}.get(tuple(rest)) or (f"--bin {quote(name)}" if name else module)
        return kind, next((target.get("required-features", []) for target in manifest.get("bin", []) if name and target.get("name") == name), [])
    if top != "tests" or not rest:
        return "", []
    listed = [target for target in manifest.get("test", []) if target.get("name")]
    file = rest[0] if len(rest) == 1 or rest[1:] == ["main"] else ""
    own = next((target for target in listed if target.get("path", file and f"tests/{target['name']}{path.removeprefix(f'tests/{file}')}") == path), None)
    if own:
        return f"--test {quote(own['name'])}", own.get("required-features", [])
    if manifest.get("package", {}).get("autotests") is False:  # Then a file of tests is a module of a target.
        return (f"--test {quote(listed[0]['name'])} {_module(rest)}", listed[0].get("required-features", [])) if len(listed) == 1 and _module(rest) else ("", [])
    return f"--test {quote(file)}" if file else "", []


def _module(parts: list[str]) -> str:
    """What a filter calls a module of Rust, or "" for a file that only an attribute can bring in, under a name of its own."""
    return "".join(f"{part}::" for part in parts) if all(map(str.isidentifier, parts)) else ""


def _suite(text: str, stem: str) -> str:
    """The class that holds the tests: the one called after the file, else the first that is called like a test, else the first."""
    names = SUITE.findall(text)
    return next((name for name in (stem, *(name for name in names if re.search("Test|Spec", name)), *names) if name in names), "")

