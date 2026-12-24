"""The command that runs just one test file: the one the project's files tell, and else the usual one of its language."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
import functools
from pathlib import Path, PurePosixPath
import posixpath
import re
from shlex import quote
import sys
import tomllib
from typing import Any

from .imports import SCRIPTS, imported, text_of
from .run_in_node import above, below, command as in_node, inside

# What a file of Go or Rust has to be built with. A group that is turned down asks for nothing.
GO_TAGS = re.compile(r"^//(?:go:build| ?\+build)\s+(.+)$", re.MULTILINE)
GO_SYSTEM = re.compile(r"(?:aix|android|darwin|dragonfly|freebsd|hurd|illumos|ios|js|linux|nacl|netbsd|openbsd|plan9|solaris|unix|wasip1|windows|zos|386|amd64|arm|arm64|loong64|mips\w*|ppc64\w*|riscv64|s390x"
                       r"|sparc64|wasm|cgo|gc|gccgo|race|msan|asan|go1\.\d+)$")  # Names of systems and versions, which nobody gives.
CONDITION = re.compile(r"^#!\[cfg\((.*?)\)\]", re.MULTILINE | re.DOTALL)
FEATURE = re.compile(r"feature\s*=\s*\"([\w-]+)\"")
RUST_SYSTEM = re.compile(r"(?:all|any|unix|windows|test|debug_assertions|panic|target_\w+)$")
REFUSED = re.compile(r"(?:!|\bnot)\s*\((?:[^()]|\([^()]*\))*\)")
# How a test in Python is written: for pytest alone, or for the class that the standard library or Django has for it.
PYTEST = re.compile(r"^[ \t]*(?:import|from)\s+pytest\b", re.MULTILINE)
FUNCTIONS = re.compile(r"^(?:(?:async\s+)?def\s+test|class\s+Test\w*\s*(?:\(\s*\))?:)", re.MULTILINE)
UNITTEST = re.compile(r"\bunittest\.(?:\w*TestCase|main)\b|\bfrom unittest import .*TestCase\b|^class\s+\w+\([^)]*TestCase\b", re.MULTILINE)
DJANGO = re.compile(r"^[ \t]*(?:import|from)\s+(?:django|rest_framework)\b", re.MULTILINE)
# Where a Python project says what it is tested with, and the folder of that project.
SETTINGS = re.compile(r"(?:(.*?)/)?(?:pyproject\.toml|setup\.(?:cfg|py)|tox\.ini|Pipfile|noxfile\.py|[\w.-]*requirements[\w.-]*\.(?:txt|in)|requirements/[\w.-]+\.(?:txt|in))$")
# Where pytest looks for its settings in a folder, how they begin, and what has it count lines. A test that passes may then fail for too few.
FOR_PYTEST = ("pytest.toml", "pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")
BY_PYTEST = re.compile(r"^\[(?:tool[.:])?pytest\b", re.MULTILINE)
COUNTS = re.compile(r"^[ \t]*addopts\s*=(?:(?!\n(?:\[|\w[\w-]*\s*=))[\s\S])*?--cov\b", re.MULTILINE)
SUITE = re.compile(r"^[ \t]*(?:@\w+(?:\([^)\n]*\))?\s+|[a-z]+[ \t]+){0,30}(?:class|struct|object|extension)[ \t]+([A-Za-z_]\w*)", re.MULTILINE)
PROFILE = re.compile(r"<profile>.*?</profile>", re.DOTALL)
ACTIVE = re.compile(r"<activeByDefault>\s*true\b")
ANDROID = re.compile(r"\bcom\.android\.|\bandroid\s*\{|\blibs\.plugins\.android\b")


class Runner:
    """The command for one test file after another. Nothing is run. There is none where the project lacks what the usual command needs, or gives its
    own more than can be told apart."""

    def __init__(self, root: Path, names: Collection[str]):
        self.root, self.names = root, names
        self.packages = {str(folder) for name in names if name.endswith(".py") for folder in PurePosixPath(name).parents}

    def __call__(self, test: str) -> str | None:
        file = PurePosixPath(test)
        make = {".py": self._python, ".go": self._go, ".rs": self._rust, ".rb": self._ruby, ".php": self._php, ".cs": self._dotnet, ".swift": self._swift,
                ".java": self._jvm, ".kt": self._jvm, ".groovy": self._jvm, ".ex": self._mix, ".exs": self._mix} | dict.fromkeys(SCRIPTS, lambda test, _file, text: in_node(self.root, self.names, test, text))
        return make[file.suffix](test, file, text_of(self.root, test)) if file.suffix in make else None

    def _above(self, test: str, *files: str) -> tuple[str, str]:
        return above(self.names, test, *files)

    def _read(self, folder: str, name: str) -> str:
        return text_of(self.root, posixpath.normpath(f"{folder}/{name}"))

    @functools.cached_property
    def _told(self) -> dict[str, list[str]]:
        """The files in which each project in Python says what it is tested with, by its folder."""
        told: dict[str, list[str]] = defaultdict(list)
        for name in self.names:
            if found := SETTINGS.fullmatch(name):
                told[found[1] or "."].append(name)
        return told

    def _settings(self, file: PurePosixPath) -> str:
        """What the projects in the folders over a Python test say that it is tested with."""
        return "\n".join(text for folder in file.parents for text in (*(text_of(self.root, name) for name in self._told.get(str(folder), ())),
                                                                      *("pytest" for name in ("conftest.py", "pytest.ini") if str(folder / name) in self.names)))

    def _counts(self, file: PurePosixPath) -> bool:
        """Whether pytest counts lines by its settings, which are the nearest over a test."""
        for folder in file.parents:
            for name in FOR_PYTEST:
                if str(folder / name) in self.names and (BY_PYTEST.search(text := self._read(str(folder), name)) or name.startswith("pytest.")):
                    return bool(COUNTS.search(text))
        return False

    def _holds(self, folder: str, module: str) -> bool:
        path = PurePosixPath(folder, *module.split("."))
        return f"{path}.py" in self.names or str(path) in self.packages

    def _imports(self, text: str, folders: Collection[str]) -> set[str]:
        """The modules that a test in Python brings in as far as one of these folders holds them. Where none holds one, that may be made by a build,
        and what it is a part of counts."""
        found: set[str] = set()
        for module, names in ((module, names) for up, module, names in imported(text) if not up and module.partition(".")[0] not in sys.stdlib_module_names):
            ways = (module, *(f"{module}.{name}" for name in names))
            found |= {name for name in ways if any(self._holds(folder, name) for folder in folders)} or {module.partition(".")[0]}
        return found

    def _start(self, home: str, file: PurePosixPath, text: str, settings: str, by_pytest: bool) -> str:
        """The folder to run a Python test from: the project's, or one further in where only that one holds what the test imports."""
        inner = [str(folder) for folder in file.parent.parents if str(folder) != home and folder.is_relative_to(home)]
        near = {str(file.parent)}
        if by_pytest and not re.search(r"import-mode\W+importlib", settings):
            # Wherever it starts, it finds what lies in the first folder without an `__init__.py` over the test, and over each `conftest.py`.
            near = {next((str(up) for up in (folder, *folder.parents) if str(up / "__init__.py") not in self.names), home)
                    for folder in file.parents if folder == file.parent or str(folder / "conftest.py") in self.names}
        given = (home, f"{home}/src", *near)
        names = self._imports(text, (*inner, *given))
        held = {name for name in names if any(self._holds(folder, name) for folder in inner) and not any(self._holds(folder, name) for folder in given)}
        needed = held | {name for name in names if self._holds(home, name)}
        found = next((folder for folder in inner if held and all(self._holds(folder, name) for name in needed)), home)
        # What stands in a `conftest.py` further up counts only from there, and what the settings ask for is a library with the name of a folder.
        far = any(str(folder / "conftest.py") in self.names for folder in PurePosixPath(found).parents)
        asked = re.sub(r"\bname\s*=.*", "", settings)
        return home if far or any(re.search(rf"(?m)(?:^[ \t]*|[\"']){name.partition('.')[0]}(?![\w.-])", asked) for name in held) else found

    def _python(self, test: str, file: PurePosixPath, text: str) -> str | None:
        project, sign = self._above(test, "manage.py", "pyproject.toml", "setup.py", "setup.cfg", "tox.ini", "uv.lock")
        home = project or "."
        locks = {name for name in ("uv.lock", "poetry.lock") if name in self.names or f"{home}/{name}" in self.names}
        settings, unittest = self._settings(file), UNITTEST.search(text)
        django = DJANGO.search(text) or re.search(r"(?i)\bdjango\b", settings)
        by_django = sign == "manage.py" and not re.search(r"(?i)\bflask", self._read(home, sign))  # Some projects with Flask have such a file as well.
        by_pytest = bool("pytest" in settings or PYTEST.search(text) or not django and not unittest and FUNCTIONS.search(text))
        if not by_django:
            home = self._start(home, file, text, settings, by_pytest)
        front = f"{inside(home)}{'uv run ' if 'uv.lock' in locks else 'poetry run ' if locks else ''}python"
        if by_pytest:
            return f"{front} -m pytest {'--no-cov ' if self._counts(file) else ''}{below(home, test)}"
        path = posixpath.relpath(test, home)
        if by_django:
            return f"{front} manage.py test {quote(path.removesuffix('.py').replace('/', '.'))}"
        if django or not unittest:
            return None
        # A module that a test imports by its bare name is found only from the folder that both are in, and Python has a package `test` of its own.
        given, own = (home, f"{home}/src"), str(file.parent)
        beside = any(self._holds(own, name) and not any(self._holds(folder, name) for folder in given) for name in self._imports(text, (own, *given)))
        apart = beside or path.startswith("test/") and str(PurePosixPath(home) / "test/__init__.py") not in self.names
        return f"{front} -m unittest {f'discover -s {below(home, str(file.parent))} -p {quote(file.name)}' if apart else quote(path)}"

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
        target, needed = _target(manifest, path, {posixpath.relpath(name, crate) for name in self.names if name.endswith("/main.rs")})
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
            home = self._reactor(module)
            wrapper, _ = self._above(f"{home}/pom.xml", "mvnw")
            front = f"{'' if posixpath.relpath(wrapper, home).startswith('..') else './'}{below(home, f'{wrapper}/mvnw')}" if wrapper else "mvn"
            # The modules beside it that it uses have to be built with it, and hold no test of that name.
            others = module != home and self._beside(module)
            return f"{inside(home)}{front}{'' if module == home else f' -pl {below(home, module)}'}{' -am' * others} test -Dtest={suite}{' -Dsurefire.failIfNoSpecifiedTests=false' * others}"
        home, _ = self._above(f"{module}/build.gradle", "gradlew")
        kind = re.search(r"(?:^|/)src/([^/]+)/", posixpath.relpath(test, module))
        task = kind[1] if kind else "test"  # A set of tests is run by the task of its name, but for those of all platforms and of Android.
        if not home or task != "test" and (not task.endswith("Test") or task == "commonTest") or ANDROID.search(text_of(self.root, posixpath.normpath(f"{module}/{build}"))):
            return None
        # With no colon in front, those of all projects run, and each fails where it holds no such test.
        path = "" if module == home else f":{posixpath.relpath(module, home).replace('/', ':')}"
        return f"{inside(home)}./gradlew {quote(f'{path}:{task}')} --tests '*{suite}'"

    def _reactor(self, module: str) -> str:
        """The highest folder from which Maven builds a module: one whose `pom.xml` lists it, or lists another that does."""
        chain = [module]
        for folder in PurePosixPath(module).parents:
            if str(folder / "pom.xml") in self.names:
                asked = PROFILE.sub(lambda found: found[0] if ACTIVE.search(found[0]) else "", re.sub(r"<!--.*?-->", "", self._read(str(folder), "pom.xml"), flags=re.DOTALL))
                listed = {posixpath.normpath(posixpath.join(folder, name.removesuffix("pom.xml"))) for name in re.findall(r"<module>\s*([^<>]*?)\s*</module>", asked)}
                chain += [str(folder)] if not listed.isdisjoint(chain) else []
        return chain[-1]

    def _beside(self, module: str) -> bool:
        """Whether a module of Maven uses another one of the project."""
        used = re.sub(r"<!--.*?-->|<parent>.*?</parent>", "", self._read(module, "pom.xml"), flags=re.DOTALL)
        folders = {file.parent.name for file in map(PurePosixPath, self.names) if file.name == "pom.xml" and str(file.parent) not in (".", module)}
        named = {name for whole in re.findall(r"<dependency>.*?<artifactId>\s*([\w.-]+)", used, re.DOTALL) for name in (whole, whole.rpartition("-")[2])}
        return not folders.isdisjoint(named) or bool(re.search(r"<dependency>(?:(?!</dependency>).)*\$\{(?:project|revision)\b", used, re.DOTALL))

    def _mix(self, test: str, file: PurePosixPath, text: str) -> str | None:
        home, _ = self._above(test, "mix.exs")
        return f"{inside(home)}mix test {below(home, test)}" if home else None


def _target(manifest: dict[str, Any], path: str, mains: Collection[str]) -> tuple[str, list[str]]:
    """What tells Cargo to run the tests in a file of a crate, or "" where that can't be told, and the features that the manifest asks for then. The
    `mains` are the crate's files of that name: one in a folder of `tests` makes a target of it, whose modules are the files beside it."""
    def listed(kind: str) -> list[dict[str, Any]]:
        return [target | {"path": posixpath.normpath(target["path"])} if "path" in target else target for target in manifest.get(kind, []) if target.get("name")]

    top, *rest = PurePosixPath(path).with_suffix("").parts
    if posixpath.normpath(manifest.get("lib", {}).get("path", "src/lib.rs")) == path:
        return "--lib", []
    if own := next((target for target in listed("bin") if target.get("path") == path), None):
        return f"--bin {quote(own['name'])}", own.get("required-features", [])
    if top == "src" and rest:
        name = rest[1] if rest[0] == "bin" and len(rest) > 1 else ""
        kind = "--bins" if rest == ["main"] else f"--bin {quote(name)}" if name else _module(rest)
        return kind, next((target.get("required-features", []) for target in listed("bin") if name and target["name"] == name), [])
    if top != "tests" or not rest:
        return "", []
    file, tests = rest[0] if len(rest) == 1 or rest[1:] == ["main"] else "", listed("test")
    own = next((target for target in tests if target.get("path", file and f"tests/{target['name']}{path.removeprefix(f'tests/{file}')}") == path), None)
    if own:
        return f"--test {quote(own['name'])}", own.get("required-features", [])
    by_itself = manifest.get("package", {}).get("autotests") is not False
    if not file:
        whole, inner = f"tests/{rest[0]}/main.rs", _module(rest[1:])
        own = next((target for target in tests if target.get("path") == whole), {"name": rest[0]} if by_itself and whole in mains else None)
        if own:
            return (f"--test {quote(own['name'])} {inner}", own.get("required-features", [])) if inner else ("", [])
    if by_itself:
        return f"--test {quote(file)}" if file else "", []
    # Then a file of tests is a module of a target.
    return (f"--test {quote(tests[0]['name'])} {_module(rest)}", tests[0].get("required-features", [])) if len(tests) == 1 and _module(rest) else ("", [])


def _module(parts: list[str]) -> str:
    """What a filter calls a module of Rust, or "" for a file that only an attribute can bring in, under a name of its own."""
    parts = parts[:-1] if parts[-1:] == ["mod"] else parts
    return "".join(f"{part}::" for part in parts) if all(map(str.isidentifier, parts)) else ""


def _suite(text: str, stem: str) -> str:
    """The class that holds the tests: the one called after the file, else the first that is called like a test, else the first."""
    names = SUITE.findall(text)
    return next((name for name in (stem, *(name for name in names if re.search("Test|Spec", name)), *names) if name in names), "")

