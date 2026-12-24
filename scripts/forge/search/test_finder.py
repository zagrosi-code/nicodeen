"""The tests of a source file, by their names, imports and the names they use, and the command that runs just them."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
import functools
from itertools import islice
from pathlib import Path, PurePosixPath
import posixpath
import re

from ..changes import integrity as _integrity
from ..changes import leftovers as _leftovers
from ..changes import provenance as _provenance
from ..core import markdown as _markdown
from ..pull_requests import merge_loss as _merge_loss
from ..review import doc_check as _doc_check
from ..testing import mutation_plan as _mutation_plan
from .request_words import stems

MARK = re.compile(r"(?:^|[._-])(?:tests?|specs?|cy|e2e)(?=[._-]|$)|^(?:Test|Spec)(?=[A-Z0-9_])|(?:Tests?|Specs?|IT)$")
NAME = re.compile(r"[A-Za-z_$][\w$]*")
BRINGS = re.compile(r"\s*(?:import|from|use|using|require\w*|include\w*|export\b.*\bfrom|\}\s*from|(?:const|let|var)\b.*\brequire\(|(?:jest|vi)\.mock)\b")
# A path that a script brings something in by, and what a path leaves out.
NEEDED = re.compile(r"""\b(?:from|import|require|mock|(?:import|require)Actual)\s*\(?\s*["'`]([^"'`\n]+)["'`]""")
ENDING = re.compile(r"(?:/index)?(?:\.[cm]?[jt]sx?)?$")
# Names that many modules share, so that the folder has to tell which one is meant.
SHARED = frozenset({"index", "__init__", "mod", "lib", "main"})
ROOTS = frozenset({"src", "lib", "app", "source", "Sources", "test", "tests", "Tests", "spec", "__tests__"})
SCRIPTS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
JVM = (".java", ".kt", ".groovy")  # Where a test may be called TestInvoice; elsewhere that names a help for tests, such as PHP's TestCase.
# What a file with tests holds, and one that only helps them does not.
HOLDS = re.compile(r"\bdef test|\bclass (?:Test\w*|\w+Tests?)\(|\bextends Specification\b|: \w+Spec\(|\bfunc(?:tion)? [`\"']?(?:[Tt]est|Benchmark|Fuzz|Example)|\bunittest\b|\bdoctest\b|\bQUnit\b|@test\b|@\w*Test\b|@Property\b"
                   r"|\b(?:it|test|describe|context|suite|scenario|specify|feature|property|should|Deno\.test|QUnit\.\w+)(?:\.\w+)*\s*(?:\(|[\"'`])"
                   r"|\[(?:\w*Fact|\w*Theory|\w*Test\w*)\b|#\[(?:[\w:]*\btest|rstest|cfg\(test|Test)|\bproptest!")
IMPORTS = re.compile(r"""["'](vitest|@jest/globals|node:test|bun:test|@playwright/test|mocha|ava)["']""")
BROWSER = re.compile(r"\.e2e\.|(?:^|/)(?:e2e|playwright)/")
MANY = 12  # Tests from which a name they use says nothing about any of them.
PARTICULAR = 20  # Names of a file that are looked for at first.


def _bare(path: str) -> str:
    """The name of a file without what marks a test, or that of its folder where many files are called so."""
    file = PurePosixPath(path)
    stem = file.stem.split(".")[0] if file.suffix == ".cs" else file.stem  # One class may fill `Invoice.cs` and `Invoice.Totals.cs`.
    stem = MARK.sub("", MARK.sub("", stem))
    return file.parent.name if stem in SHARED or not stem else stem


def key(path: str) -> str:
    """What a file is about by its name alone, the same for `user_service.py` and `UserServiceTest.java`."""
    return re.sub(r"[\W_]", "", _bare(path)).lower()


@functools.lru_cache(maxsize=None)
def said(path: str) -> tuple[str, ...]:
    """The words of that name without their endings."""
    return tuple(stem for word in re.findall(rf"\d+|{_leftovers.WORD.pattern}", _bare(path)) for stem in _leftovers._words(word) or (word,))


def _near(source: str, test: str, form: bool = False) -> int:
    """How far the folders of a test are those of a source file: 2 for each of the same name, 1 for one named alike, and below 0 for another package.
    All but one have to be where the name says little, being that of many files or, by its `form`, only alike."""
    one, other = PurePosixPath(source).parent.parts, PurePosixPath(test).parent.parts
    if other and one and other[0] != one[0] and not _markdown.is_test_path(f"{other[0]}/x"):
        return -1
    said, own = {stem for part in other for stem in stems(part)}, {part for part in one if part not in ROOTS}
    near = sum(2 if part in other else not said.isdisjoint(stems(part)) for part in own)
    return near if near >= 2 * len(own) - 2 or not (form or PurePosixPath(source).stem in SHARED) else -1


def _package(path: str) -> str:
    """The package a file belongs to in a repository of several: the folders above its `src`, `test` or the like."""
    parts = PurePosixPath(path).parts[:-1]
    return "/".join(parts[:next((at for at, part in enumerate(parts) if part in ROOTS), 0)])


def _read(root: Path, name: str, closed: set[str] | None = None) -> str:
    """The text of a file, or none for one that is gone or that this user can't open, which `closed` then names."""
    try:
        return (root / name).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        if closed is not None and not isinstance(exc, (FileNotFoundError, NotADirectoryError)):
            closed.add(f"{name}: {exc.strerror}")
        return ""


def telling(text: str) -> set[str]:
    """The names a file defines that are particular enough to recognize elsewhere."""
    return {name for line in text.split("\n") if (name := _merge_loss.defined(line)[0]) and (_doc_check.TELLING.search(name) or name[0].isupper() and len(name) > 4)}


class Tests:
    """The tests of a project, looked up by the source files they are about."""

    def __init__(self, root: Path, names: Iterable[str]):
        self.root = root
        self.gaps: set[str] = set()
        self.sources: dict[str, list[str]] = defaultdict(list)
        self.spelled: dict[tuple[str, ...], list[str]] = defaultdict(list)
        self.named: dict[str, list[str]] = defaultdict(list)
        self.folders: dict[str, list[str]] = defaultdict(list)
        self.tests = set()
        self.widely: set[str] = set()  # Files that so many tests use that none of them is about it.
        for path in names:
            if is_test(path):
                self.tests.add(path)
                self.named[key(path)].append(path)
                self.folders[str(PurePosixPath(path).parent)].append(path)
            elif PurePosixPath(path).suffix in _integrity.CODE_SUFFIXES and not _markdown.is_test_path(path):
                self.sources[key(path)].append(path)
                self.spelled[said(path)].append(path)

    @functools.cached_property
    def longer(self) -> dict[tuple[str, ...], list[str]]:
        """The tests whose names go on from the words of a file's name, such as `InvoiceServiceRetryTest`, by those words: the most that a file has.
        A single word has to be all of the name, as in `test_invoices.py`."""
        found: dict[tuple[str, ...], list[str]] = defaultdict(list)
        for test in self.tests:
            words = said(test)
            fits = next((words[:count] for count in range(len(words), 0, -1) if words[:count] in self.spelled and (count > 1 or len(words) == 1)), None)
            if fits:
                found[fits].append(test)
        return found

    def unsure(self, path: str, text: str) -> bool:
        """Whether a file without a test may have one all the same: many tests use it, the name of one holds all words of its own, or none of the
        names it defines would tell. An import does, unless the package passes them on."""
        if self.gaps or path in self.widely or any({*said(path)} <= {*said(test)} for test in self.tests):
            return True
        file = PurePosixPath(path)
        passed_on = any(file.stem in NAME.findall(_read(self.root, str(file.with_name(index)))) for index in ("__init__.py", "index.ts", "index.js"))
        return not telling(text) and (passed_on or file.suffix not in (".py", *SCRIPTS))

    def of(self, files: Mapping[str, str], most: int = 3) -> dict[str, list[str]]:
        """The tests that cover each of these files, given with their text, the likeliest first: those named after it, or else those that use
        what it defines. A file that holds its own is named itself."""
        names = {path: _particular(path, text) for path, text in files.items()}
        found = {path: [path] if path.endswith(".rs") and "#[cfg(test)]" in text else self._by_name(path, names[path], most) for path, text in files.items()}
        for start in (0, PARTICULAR):  # Most tests use one of the names that stand out, and a few only others.
            left = {path: names[path][start:start + PARTICULAR * (1 + start)] for path in files if not found[path] and path not in self.widely}
            wanted = {name for path in left for name in left[path]} | ({PurePosixPath(path).stem for path in left} - SHARED if not start else set())
            lines = self._lines(wanted) if wanted else {}
            found |= {path: self._holding(self._by_use(path, left[path], lines), most, path) for path in left}
        for path in files:
            if not found[path] and path not in self.widely:
                beside = path.endswith(".go") or PurePosixPath(path).stem in SHARED
                found[path] = beside and self._holding(sorted(self.folders[str(PurePosixPath(path).parent)]), most) or self._by_name(path, names[path], most, form=True)
        return found

    def _holding(self, tests: Iterable[str], most: int, source: str = "") -> list[str]:
        """The first of these files that hold tests, and do not just help some; with a `source`, only those that could have brought it in."""
        texts = ((test, _read(self.root, test, self.gaps)) for test in tests)
        return list(islice((test for test, text in texts if HOLDS.search(text) and (not source or _brings(text, test, source))), most))

    def _by_name(self, path: str, names: Collection[str], most: int, form: bool = False) -> list[str]:
        """The tests named after a file, and by its `form` also those that say its one word in another, such as `test_invoices.py` for `invoice.py`."""
        tests, files, words = self.named[key(path)], self.sources[key(path)], said(path)
        if form or not tests and len(words) > 1:
            tests, files = self.longer.get(words, []), self.spelled[words]
        near = {test: _near(path, test, form) for test in tests}
        nearest = max(near.values(), default=-1)
        elsewhere = [other for other in files if other != path]
        tests = sorted(test for test, shared in near.items() if shared == nearest >= max((_near(other, test, form) for other in elsewhere), default=0))
        if not nearest and (elsewhere or len({*map(posixpath.dirname, tests)}) > 1):  # Then the name alone does not tell whose test it is.
            tests = [test for test in tests if self._speaks_of(test, path, names)]
        return self._holding(tests, most) if nearest >= 0 else []

    def _speaks_of(self, test: str, path: str, names: Collection[str]) -> bool:
        """Whether a test brings a file in by its path, or uses a name that it defines."""
        text, file = _read(self.root, test, self.gaps), PurePosixPath(path)
        return bool(re.search(rf"\b{re.escape(file.parent.name)}\b(?:\W+import)?\W+{re.escape(file.stem)}\b", text)) or not {*NAME.findall(text)}.isdisjoint(names)

    def _lines(self, names: Collection[str]) -> dict[str, list[tuple[str, str]]]:
        """The lines of tests that hold each of these names as a word, each with its file."""
        marks = [f":(icase,glob)**/*{mark}*{rest}" for mark in ("test", "spec") for rest in ("", "/**")]

        def grep(*way: str) -> bytes | None:
            try:
                return _provenance.git_bytes(self.root, "grep", "-zI", "--full-name", *way, "--", *marks)
            except ValueError as exc:
                if "Perl" in str(exc):
                    return None
                if str(exc) != "git grep failed.":  # Where it finds nothing, it says nothing.
                    self.gaps.add("the tests that use a file's names: Git did not finish the search")
                return b""

        # One pattern for all is many times faster than one for each, where Git was built with it.
        raw = grep("-P", "-e", r"\b(?:" + "|".join(map(re.escape, sorted(names))) + r")\b")
        if raw is None:
            raw = grep("-wF", *(part for name in sorted(names) for part in ("-e", name)))
        found: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for row in (raw or b"").decode("utf-8", "replace").split("\n"):
            path, _, line = row.partition("\0")
            for name in {*NAME.findall(line)} & names if path in self.tests else ():
                found[name].append((path, line))
        return found

    def _by_use(self, path: str, names: list[str], lines: Mapping[str, list[tuple[str, str]]]) -> list[str]:
        name, stem, folder = key(path), PurePosixPath(path).stem, PurePosixPath(path).parent.name
        alone = len(self.sources[name]) == 1
        used: dict[str, list[str]] = defaultdict(list)
        said: Counter[str] = Counter()
        for own in names:
            tests = Counter(test for test, _ in lines.get(own, ()))
            if len(tests) > MANY:
                self.widely.add(path)
                continue
            said += tests
            for test in tests:
                used[test].append(own)
        score = {test: len(own) for test, own in used.items() if len(own) > 1 or alone and key(own[0]) == name}
        for test, line in lines.get(stem, ()):
            if BRINGS.match(line) and (alone and _doc_check.TELLING.search(stem) or folder in re.findall(r"\w+", line)):
                score[test] = score.get(test, 0) + 1
        # Where another file has the same name, a test of its package may well use the same names.
        return sorted((test for test in score if alone or _package(test) == _package(path)), key=lambda test: (-score[test], -said[test], test))


def _brings(text: str, test: str, source: str) -> bool:
    """Whether a test imports the file, or a folder of it that may pass its names on, in languages where it has to say so. Names alone would also
    find the tests of another file that defines the same."""
    file = PurePosixPath(source)
    if file.suffix not in (".py", *SCRIPTS):
        return True
    own, whole = {file.stem, *file.parent.parts} - ROOTS, {str(file.with_suffix("")), *map(str, file.parents)}
    if file.suffix == ".py":
        return any(name.rpartition(".")[2] in own for line in text.split("\n") if BRINGS.match(line) for name in re.findall(r"[\w.]+", line))
    paths = {ENDING.sub("", path) for path in NEEDED.findall(text)}
    return any(posixpath.normpath(posixpath.join(posixpath.dirname(test), path)) in whole if path.startswith(".") else path.rpartition("/")[2] in own for path in paths)


def _particular(path: str, text: str) -> list[str]:
    """The names a file defines by which a test that uses it is best recognized: its own, then the public ones, then the longest."""
    return sorted(telling(text), key=lambda name: (key(name) != key(path), name[0] == "_", -len(name), name))


class Runner:
    """The command that runs one test file, as far as the project's files tell it. Nothing is run or guessed."""

    def __init__(self, root: Path, names: Collection[str]):
        self.root, self.names = root, names

    @functools.cached_property
    def pytest(self) -> bool:
        settings = [name for name in ("pyproject.toml", "setup.cfg", "tox.ini", "requirements-dev.txt", "requirements.txt") if name in self.names]
        return any(PurePosixPath(name).name in ("conftest.py", "pytest.ini") for name in self.names) or any("pytest" in _read(self.root, name) for name in settings)

    def _above(self, test: str, *files: str) -> tuple[str, str]:
        """The nearest folder over a test that holds one of these files, "." for the root, and that file."""
        for folder in PurePosixPath(test).parents:
            for file in files:
                if str(folder / file) in self.names:
                    return str(folder), file
        return "", ""

    def __call__(self, test: str) -> str | None:
        file = PurePosixPath(test)
        make = {".py": self._python, ".go": self._go, ".rs": self._rust, ".rb": self._ruby, ".php": self._php, ".cs": self._dotnet, ".swift": self._swift,
                ".java": self._java, ".kt": self._java, ".groovy": self._java, ".ex": self._mix, ".exs": self._mix}.get(file.suffix)
        if make is None and file.suffix in SCRIPTS:
            make = self._script
        return make(test, file) if make else None

    def _python(self, test: str, file: PurePosixPath) -> str | None:
        home = self._above(test, "manage.py", "pyproject.toml", "setup.py", "setup.cfg", "tox.ini", "uv.lock")[0] or "."
        locks = {name for name in ("uv.lock", "poetry.lock") if name in self.names or f"{home}/{name}" in self.names}
        front = f"{_inside(home)}{'uv run ' if 'uv.lock' in locks else 'poetry run ' if locks else ''}python"
        text, below = _read(self.root, test), _below(home, test)
        if "django.test" in text and not self.pytest:
            return f"{front} manage.py test {below.removesuffix('.py').replace('/', '.')}" if str(PurePosixPath(home) / "manage.py") in self.names else None
        return f"{front} -m {'unittest' if 'unittest' in text and not self.pytest else 'pytest'} {below}"

    def _go(self, test: str, file: PurePosixPath) -> str | None:
        module, _ = self._above(test, "go.mod")
        package = _below(module, str(file.parent))
        return f"{_inside(module)}go test {package if package == '.' else f'./{package}'}" if module else None

    def _rust(self, test: str, file: PurePosixPath) -> str | None:
        crate, _ = self._above(test, "Cargo.toml")
        where = "" if crate in ("", ".") else f" --manifest-path {crate}/Cargo.toml"
        return f"cargo test{where} {f'--test {file.stem}' if file.parent.name == 'tests' else file.parent.name if file.stem in SHARED else file.stem}" if crate else None

    def _ruby(self, test: str, file: PurePosixPath) -> str:
        if file.stem.endswith("_spec"):
            home = self._above(test, ".rspec", "Gemfile")[0] or "."
            return f"{_inside(home)}bundle exec rspec {_below(home, test)}"
        home = next((str(folder.parent) for folder in reversed(file.parents) if folder.name == "test"), ".")
        by = next((command for command in ("bin/rails test", "bin/test") if str(PurePosixPath(home) / command.split()[0]) in self.names), "bundle exec ruby -Itest")
        return f"{_inside(home)}{by} {_below(home, test)}"

    def _php(self, test: str, file: PurePosixPath) -> str:
        home = self._above(test, "phpunit.xml", "phpunit.xml.dist", "composer.json")[0] or "."
        return f"{_inside(home)}vendor/bin/{'pest' if str(PurePosixPath(home) / 'tests/Pest.php') in self.names else 'phpunit'} {_below(home, test)}"

    def _dotnet(self, test: str, file: PurePosixPath) -> str | None:
        project = next((folder for folder in map(str, file.parents) if folder in self.projects), None)
        return f"dotnet test {project} --filter FullyQualifiedName~{file.stem}" if project else None

    @functools.cached_property
    def projects(self) -> set[str]:
        return {str(PurePosixPath(name).parent) for name in self.names if name.endswith(".csproj")}

    def _swift(self, test: str, file: PurePosixPath) -> str | None:
        home, _ = self._above(test, "Package.swift")
        return f"{_inside(home)}swift test --filter {file.stem}" if home else None

    def _java(self, test: str, file: PurePosixPath) -> str | None:
        module, build = self._above(test, "build.gradle", "build.gradle.kts", "pom.xml")
        if build == "pom.xml":
            return f"{'./mvnw' if 'mvnw' in self.names else 'mvn'}{'' if module == '.' else f' -pl {module}'} test -Dtest={file.stem}"
        return f"./gradlew {'' if module == '.' else ':' + module.replace('/', ':') + ':'}test --tests '*{file.stem}'" if module and "gradlew" in self.names else None

    def _mix(self, test: str, file: PurePosixPath) -> str:
        home = self._above(test, "mix.exs")[0] or "."
        return f"{_inside(home)}mix test {_below(home, test)}"

    def _script(self, test: str, file: PurePosixPath) -> str | None:
        """By the runner that the test itself names, else by the one that the nearest package.json does."""
        by = {"pnpm-lock.yaml": "pnpm exec", "yarn.lock": "yarn", "bun.lock": "bunx", "bun.lockb": "bunx"}
        front = next((command for lock, command in by.items() if lock in self.names), "npx")
        named = IMPORTS.search(_read(self.root, test))
        wanted = named[1] if named else "@playwright/test" if BROWSER.search(test) else ""
        if wanted == "@playwright/test":
            home, _ = self._above(test, *(f"playwright.config.{ending}" for ending in ("ts", "js", "mts", "mjs")))
            return f"{_inside(home)}{front} playwright test {_below(home, test)}" if home else None
        for folder in map(str, file.parents):
            if (manifest := str(PurePosixPath(folder) / "package.json")) not in self.names:
                continue
            below, inside = _below(folder, test), _inside(folder)
            runner = _mutation_plan._runner(self.root / folder)
            if runner and wanted in ("", runner, f"@{runner}/globals"):
                return f"{inside}{front} {runner}{' run' if runner == 'vitest' else ''} {below}"
            plain = re.search(r'"test[^"]*"\s*:\s*"[^"]*\b(node --test|bun test)\b', _read(self.root, manifest))
            if own := {"node:test": "node --test", "bun:test": "bun test"}.get(wanted) or (plain[1] if plain and not wanted else ""):
                return f"{inside}{own} {below}"
        return None


def _below(folder: str, path: str) -> str:
    return posixpath.relpath(path, folder)


def _inside(folder: str) -> str:
    return "" if folder == "." else f"cd {folder} && "


def is_test(path: str) -> bool:
    """Whether this is named like a test that a runner takes, not like data or help for one."""
    file = PurePosixPath(path)
    named = MARK.search(file.stem) or file.suffix == ".rs" and file.parent.name == "tests"  # Cargo runs every file there.
    helps = file.stem.startswith(("Test", "Spec")) and file.suffix not in JVM and not MARK.search(file.stem[4:])
    return bool(named) and not helps and _markdown.is_test_path(path) and file.suffix not in (".html", ".css", ".scss", ".sql")
