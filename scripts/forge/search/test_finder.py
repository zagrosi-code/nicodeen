"""The tests of a source file, by their names, their imports and the names they use."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
import functools
from itertools import islice
from pathlib import Path, PurePosixPath
import posixpath
import re

from ..changes import integrity as _integrity
from ..changes import leftover_comments as _leftover_comments
from ..changes import provenance as _provenance
from ..core import recognize_tests as _recognize_tests
from ..review import doc_check as _doc_check
from .code_search import defined
from .imports import ENDINGS, Imports, ROOTS, SCRIPTS, stands_for, text_of, without
from .own_code import ARGUMENTS, GREP
from .packages import JVM, meant, sees, space, SPACED
from .request_words import stem, stems

MARK = re.compile(r"(?:^|[._-])(?:tests?|specs?|cy|e2e)(?=[._-]|$)|^(?:Test|Spec)(?=[A-Z0-9_])|(?:Tests?|Specs?|IT)$")
HELP = re.compile(r"(?:^|[._-])tests?[._-](?:utils?|helpers?|setup|support)$")  # For the tests in scripts; in Python, `test_utils.py` tests `utils.py`.
NAME = re.compile(r"[A-Za-z_$][\w$]*")
APART = re.compile(r"(?<![\w$])[\w$]+(?:[.-]+[\w$]+)+")  # A name that only a file may have, such as `money-format`, with or without its ending.
BRINGS = re.compile(r"\s*(?:import|from|use|using|require\w*|include\w*|export\b.*\bfrom|\}\s*from|(?:const|let|var)\b.*\brequire\()\b")
REQUIRES = re.compile(r"""\s*require(_relative)?[ \t(]+["']([^"'\n]+)["']""")  # What Ruby brings in, by its path.
PACKAGE = re.compile(r"^[ \t]*(?:import[ \t]+)?(?:[\w.]+[ \t]+)?\"([\w./~-]+)\"[ \t]*(?://.*)?$", re.MULTILINE)  # What Go brings in, on a line of its own.
# Names that many modules share, so that the folder has to tell which one is meant.
SHARED = frozenset({"index", "__init__", "mod", "lib", "main"})
KINDS = frozenset({"unit", "integration", "it", "functional", "feature", "features", "e2e", "acceptance", "cases"})  # Folders by what kind of test they hold.
STRICT = (".py", *ENDINGS)  # Where a test has to bring in what it is about.
# Where imports or packages tell whose names a test uses. Elsewhere only one that is named after the file is told to be about it, or one that
# requires it in Ruby.
TOLD = (*STRICT, *SPACED, ".go")
# Languages whose code only the tests in the same ones call. Others, such as C and Rust, are often tested through another language; then only a
# test with the name of the file is told to be about it.
KIN = {ending: kin for kin in ((".py", ".pyi"), (*SCRIPTS, ".vue", ".svelte"), (*JVM, ".kts", ".scala"), (".cs", ".fs", ".vb"), (".swift", ".m", ".mm"), (".go",), (".rb",),
                               (".php",), (".ex", ".exs"), (".dart",)) for ending in kin}
C = (".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx")
# What a file with tests holds, and one that only helps them does not. In Python no test is made by a call.
IN_PYTHON = re.compile(r"\bdef test|\bclass (?:Test\w*|\w+Tests?)\(|\bunittest\b|\bdoctest\b")
HOLDS = re.compile(IN_PYTHON.pattern + r"|\bextends Specification\b|: \w+Spec\(|\bfunc(?:tion)? [`\"']?(?:[Tt]est|Benchmark|Fuzz|Example)|\bQUnit\b|@test\b|@\w*Test\b|@Property\b"
                   r"|(?<![\w.])(?:it|test|describe|context|suite|scenario|specify|feature|property|should|Deno\.test|QUnit\.\w+)(?:\.\w+)*(?:\s*[(`]|\s+[\"'])"
                   r"|(?<!function )(?<!func )(?<!def )\brun\w*Tests?(?:Suite)?\(|\b(?=(?:[A-Z]+_)*TEST[_(])[A-Z]+(?:_[A-Z]+)*\("
                   r"|\[(?:\w*Fact|\w*Theory|\w*Test\w*)\b|#\[(?:[\w:]*\btest|rstest|cfg\(test|Test)|\bproptest!")
# A type that a file defines, and one that others only take on, so that a test need not name it.
TYPE = re.compile(r"\b(abstract[ \t]+(?:\w+[ \t]+){0,5}?)?(class|struct|interface|enum|trait|module|protocol|object|record|actor|type)[ \t]+(?:class[ \t]+)?(?:\w+(?:::|\.))*([A-Z]\w*)")
TAKEN_ON = ("interface", "trait", "module", "protocol")
METHOD = re.compile(r"^func[ \t]*\(.*", re.MULTILINE)  # One of Go. Several types of a package may have the same.
MODULE = re.compile(r"^module[ \t]+\"?([\w./~-]+)", re.MULTILINE)  # What the packages of Go in a folder are called after.
HOLDER = re.compile(r"^[ \t]*module\b[^\n]*(?=\n(?:[ \t]*(?:#[^\n]*)?\n)*[ \t]*(?:module|class)\b)", re.MULTILINE)  # A module of Ruby that all the files of a library open.
MANY = 12  # Tests from which a name they use says nothing about any of them.
PARTICULAR = 20  # Names of a file that are looked for at first.


def _is_code(file: PurePosixPath) -> bool:
    """Whether a file that is called like a test is none by the rules of its language: in Go it has to end in `_test`, and in Ruby only a folder of tests
    has one that begins with `test_`, unlike `lib/testing/test_response.rb`."""
    return file.suffix == ".go" and not file.stem.endswith("_test") or file.suffix == ".rb" and not file.stem.endswith(("_test", "_spec")) and not _recognize_tests.is_test_path(f"{file.parent}/x")


def _bare(path: str) -> str:
    """The name of a file without what marks a test, or that of its folder where many files are called so."""
    file = PurePosixPath(path)
    stem = file.stem.split(".")[0] if file.suffix == ".cs" else file.stem  # One class may fill `Invoice.cs` and `Invoice.Totals.cs`.
    if not _is_code(file):  # `test_response_test.rb` is about `test_response.rb`.
        stem = stem[:-5] if file.suffix in (".rb", ".go") and stem.endswith(("_test", "_spec")) else MARK.sub("", MARK.sub("", stem))
    return re.sub(r"(?<=\w)[._-]tests?$", "", file.parent.name) if stem in SHARED or not stem else stem


def key(path: str) -> str:
    """What a file is about by its name alone, the same for `user_service.py` and `UserServiceTest.java`."""
    return re.sub(r"[\W_]", "", _bare(path)).lower()


@functools.lru_cache(maxsize=None)
def said(path: str) -> tuple[str, ...]:
    """The words of that name without their endings."""
    return tuple(stem(word.lower()) for word in re.findall(rf"\d+|{_leftover_comments.WORD.pattern}", _bare(path)))


def _folders(path: str) -> set[str]:
    """The names of the folders that a file lies in, without those that say nothing of it."""
    return {*PurePosixPath(path).parts[:-1]} - ROOTS


@functools.lru_cache(maxsize=None)
def _above(path: str) -> frozenset[str]:
    """The words in the names of all the folders that a file lies in."""
    return frozenset(word for part in PurePosixPath(path).parts[:-1] for word in stems(part))


def _near(source: str, test: str) -> tuple[int, int]:
    """How far the folders of a test are those of a source file: 2 for each of the same name, 1 for one named alike, and below 0 for another package;
    then, for files that share as much with it, how few folders they have. All but one have to be where the name says little, being that of many files."""
    if _abroad(source, test):
        return -1, 0
    own, other, words = _folders(source), PurePosixPath(test).parent.parts, _above(test) - {"test", "spec"}
    near = sum(2 if part in other else not words.isdisjoint(stems(part)) for part in own)
    return near if near >= 2 * len(own) - 2 or PurePosixPath(source).stem not in SHARED else -1, -len(own)


def _abroad(source: str, test: str) -> bool:
    """Whether a test belongs to another package than a source file, which it may use without being about it."""
    one, other = PurePosixPath(source).parent.parts, PurePosixPath(test).parent.parts
    return bool(other and one) and other[0] != one[0] and not _recognize_tests.is_test_path(f"{other[0]}/x") or bool(_package(test)) and not {*filter(None, _package(source).split("/"))} <= {*other}


def _mirrors(source: str, test: str) -> bool:
    """Whether a test lies in folders like those of a source file: in all but one of them, or in none that the file does not have."""
    own, other = _folders(source), _folders(test)
    near, words = _near(source, test)[0], {word for part in own for word in stems(part)}
    return near > 0 and (near >= 2 * len(own) - 2 or all(part in own or part.lower() in KINDS or words.issuperset(said(part)) or stem(key(part)) in words for part in other))


def _speaks(test: str, source: str) -> bool:
    """Whether the name of a test holds no word but those of a file and the folders over it, as `locking_test.rb` does for `locking/pessimistic.rb`."""
    return bool(said(test)) and {*said(test)} <= {*said(source), *_above(source)}


def _same(name: str, path: str) -> bool:
    """Whether a file is called just as something that is defined in it or used by it."""
    return re.sub(r"[\W_]", "", name).lower() == key(path)


@functools.lru_cache(maxsize=None)
def _ending(path: str) -> str:
    return posixpath.splitext(path)[1]


def _akin(source: str, test: str, named: bool = False) -> bool:
    """Whether a test is in a language that can call the source file, for one `named` after it in any where the file's own is called by others."""
    own, other = _ending(source), _ending(test)
    return other in KIN[own] if own in KIN else named or other == own or own in C and other in C


def _package(path: str) -> str:
    """The package a file belongs to in a repository of several: the folders above its `src`, `test` or the like."""
    parts = PurePosixPath(path).parts[:-1]
    return "/".join(parts[:next((at for at, part in enumerate(parts) if part in ROOTS), 0)])


def _named_in(text: str) -> set[str]:
    """The names in some code, and those of files."""
    files = APART.findall(text)
    return {*NAME.findall(text), *files, *(file.rpartition(".")[0] for file in files)}


def _defines(text: str) -> set[str]:
    return {defined(line)[0] for line in text.split("\n")} - {""}


def telling(text: str) -> set[str]:
    """The names a file defines that are particular enough to recognize elsewhere."""
    return {name for name in _defines(text) if _doc_check.TELLING.search(name) or name[0].isupper() and len(name) > 4}


class Tests:
    """The tests of a project, looked up by the source files they are about."""

    def __init__(self, root: Path, names: Collection[str]):
        self.root, self.imports = root, Imports(root, names)
        self.gaps: set[str] = set()
        self.sources: dict[str, list[str]] = defaultdict(list)
        self.spelled: dict[tuple[str, ...], list[str]] = defaultdict(list)
        self.named: dict[str, list[str]] = defaultdict(list)
        self.folders: dict[str, list[str]] = defaultdict(list)
        self.tests = _tests(names)
        self.widely: set[str] = set()  # Files that so many tests use that none of them is about it.
        self.barely: set[str] = set()  # Files of which some test says a name, which may be another's.
        self.nearest: dict[tuple[object, str, str], list[tuple[tuple[int, int], str]]] = {}
        self.packages: dict[str, tuple[str | None, set[str]]] = {}  # The package of a file that says so, and what it defines.
        for path in names:
            if path in self.tests:
                self.named[key(path)].append(path)
                self.folders[str(PurePosixPath(path).parent)].append(path)
            elif (file := PurePosixPath(path)).suffix in _integrity.CODE_SUFFIXES and (_is_code(file) or not _recognize_tests.is_test_path(path)):
                self.sources[key(path)].append(path)
                self.spelled[said(path)].append(path)

    def tries(self, path: str) -> bool:
        """Whether a file that is called like a test holds one. Code may be called so as well, such as `self_test.py`."""
        return _recognize_tests.is_test_path(path) and bool(self._holding([path], 1))

    def unsure(self, path: str, text: str) -> bool:
        """Whether a file without a test may have one all the same: its language doesn't tell, many tests use it or some a single name of it, the name
        of one holds all words of its own, or a test could use it without a name that tells."""
        if self.gaps or not path.endswith(TOLD) or path in self.widely or path in self.barely or any({*said(path)} <= {*said(test)} for test in self.tests):
            return True
        file = PurePosixPath(path)
        passed_on = any(self.imports.leads(str(file.with_name(index)), path) for index in ("__init__.py", "index.ts", "index.js"))
        return _idle(path, text) or not telling(text) and (passed_on or not path.endswith(STRICT)) or bool(types := _types(text)) and not any(types.values())

    def of(self, files: Mapping[str, str], most: int = 3) -> dict[str, list[str]]:
        """The tests that cover each of these files, given with their text, the likeliest first: those named after it that lie beside it, speak of it
        or lie in folders like its own, or else those that bring it in or that use what they can only have from it. A file that holds its own is named itself."""
        own = {path: (HOLDER if path.endswith(".rb") else METHOD).sub("", text) if path.endswith((".rb", ".go")) else text for path, text in files.items()}
        names = {path: _particular(path, text) for path, text in own.items()}
        types = {path: {*_types(text)} for path, text in own.items()}
        self.packages |= {path: (space(text), {PurePosixPath(path).stem, *_defines(text)}) for path, text in files.items() if path.endswith(SPACED)}
        found = {path: [path] if path.endswith(".rs") and "#[cfg(test)]" in text else self._by_name(path, names[path], most) or self._beside(path, most) for path, text in files.items()}
        used = {path for path, text in files.items() if path.endswith((*TOLD, ".rb")) and not _idle(path, text)}
        for start in (0, PARTICULAR):  # Most tests use one of the names that stand out, and a few only others.
            left = {path: names[path][start:start + PARTICULAR * (1 + start)] if path.endswith(TOLD) else [] for path in used if not found[path] and path not in self.widely}
            lines = self._lines({name for path in left for name in (*left[path], *(() if start else _called(path)))})
            found |= {path: self._holding(self._by_use(path, left[path], lines), most, path, types[path]) for path in left}
        return {path: tests or self._holding(self._by_convention(path), most) for path, tests in found.items()}

    def _holding(self, tests: Iterable[str], most: int, source: str = "", types: Collection[str] = ()) -> list[str]:
        """The first of these files that hold tests, and do not just help some; with a `source` and the `types` it defines, only those that could
        have brought it in."""
        texts = ((test, text_of(self.root, test, self.gaps)) for test in tests)
        return list(islice((test for test, text in texts if (IN_PYTHON if test.endswith(".py") else HOLDS).search(text) and (not source or self._brings(text, test, source, types))), most))

    def _by_name(self, path: str, names: Collection[str], most: int) -> list[str]:
        """The tests named after a file: those beside it, or else the nearest that bring it in, that use a name of its or that lie in folders like its
        own, as long as no other file of that name lies nearer to them."""
        tests, files, folder = self.named[key(path)], self.sources[key(path)], PurePosixPath(path).parent
        if beside := self._holding(sorted(test for test in tests if PurePosixPath(test).parent in (folder, folder / "__tests__") and _akin(path, test, True)), most):
            return beside
        elsewhere = any(other != path and _akin(path, other, True) for other in files)
        near = {test: _near(path, test) for test in tests if _akin(path, test, True) and (not elsewhere or self._sees(test, path))}
        others = {test: self._other(path, test, key(path), files) for test in near}
        near = {test: fit for test, fit in near.items() if fit[0] >= max(0, others[test][0])}
        nearest = [test for test, fit in near.items() if fit >= others[test]]  # Of the files called so, this one lies as near to it as any.
        claims = {test: self._claim(test, path, names, test in nearest) for test in near}
        alike = [test for test in nearest if _mirrors(path, test)]
        for tests in filter(None, [*([test for test, claim in claims.items() if claim == sure] for sure in (2, 1)), alike]):
            most_near = max(near[test][0] for test in tests)
            first = {test for test in tests if near[test][0] == most_near}
            both = first.union(test for test in alike if near[test][0] >= most_near)
            if found := self._holding(sorted(both, key=lambda test: (path.endswith(STRICT) and test not in first, -near[test][0], test not in first, test)), most):
                return found
        return []

    def _by_convention(self, path: str) -> list[str]:
        """The tests named after a file of whose name there is no other, in the folder where the project has all tests or all of a kind."""
        only = not any(other != path and _akin(path, other, True) for other in self.sources[key(path)])
        return sorted(test for test in self.named[key(path)] if only and _akin(path, test, True) and not _near(path, test)[0] and {part.lower() for part in _folders(test)} <= KINDS)

    def _other(self, path: str, test: str, name: object, files: list[str]) -> tuple[int, int]:
        """How near the nearest of the other `files` with the `name` of this one lies to a test."""
        known = name, PurePosixPath(path).suffix, test
        if known not in self.nearest:  # Hundreds may have the same name.
            self.nearest[known] = sorted(((_near(other, test), other) for other in files if _akin(path, other, True)), reverse=True)[:2]
        return next((near for near, other in self.nearest[known] if other != path), (-1, 0))

    def _claim(self, test: str, path: str, names: Collection[str], nearest: bool) -> int:
        """How surely a test is about a file: 2 where it brings in just that one, 1 where it brings in a name that the file defines by way of
        another, and 2 where it uses one in a language whose tests need not bring it in, or two where another file called so lies nearer to it."""
        text = text_of(self.root, test, self.gaps)
        if self.imports.leads(test, path) or _spells(without(test, text), path):
            return 2
        if path.endswith(STRICT):
            return int(nearest and any(one.passes(path) and not one.names.isdisjoint(names) for one in self.imports.of(test)))
        return 2 if len({*NAME.findall(text)}.intersection(names)) > (not nearest) and self._brings(text, test, path, ()) else 0

    def _lines(self, names: Collection[str]) -> dict[str, list[tuple[str, str]]]:
        """The lines of tests that hold each of these names as a word and do not define it themselves, each with its file."""
        marks = [f":(icase,glob)**/*{mark}*{rest}" for mark in ("test", "spec") for rest in ("", "/**")]
        batches: list[list[str]] = []
        room = 0
        for name in sorted(names):
            if len(name) >= room:
                batches.append([])
                room = ARGUMENTS
            batches[-1].append(name)
            room -= len(name) + 1

        def grep(*way: str) -> bytes | None:
            try:
                return _provenance.git_bytes(self.root, *GREP, "--untracked", *way, "--", *marks)
            except ValueError as exc:
                if "Perl" in str(exc):
                    return None
                if str(exc) != "git grep failed.":  # Where it finds nothing, it says nothing.
                    self.gaps.add("the tests that use a file's names: Git did not finish the search")
                return b""

        found: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for batch in batches:
            wanted = {*batch}
            # One pattern for all is many times faster than one for each, where Git was built with it.
            raw = grep("-P", "-e", rf"\b(?:{'|'.join(map(re.escape, batch))})\b")
            if raw is None:
                raw = grep("-wF", *(part for name in batch for part in ("-e", name)))
            for row in (raw or b"").decode("utf-8", "replace").split("\n"):
                path, _, line = row.partition("\0")
                held = _named_in(line) & wanted if path in self.tests else set()
                for name in held - ({defined(line)[0]} if held and not BRINGS.match(line) else set()):
                    found[name].append((path, line))
        return found

    def _beside(self, path: str, most: int) -> list[str]:
        """The tests in a folder that bring in the file which stands for it, such as `index.ts`, or what that one brings in to pass it on."""
        if not (folder := stands_for(path)):
            return []
        passed = {path, *(one.file for one in self.imports.of(path))}
        near = {test for inner in (".", "__tests__", "tests") for test in self.folders.get(posixpath.normpath(posixpath.join(folder, inner)), ()) if _akin(path, test)}
        return self._holding(sorted((test for test in near if any(one.file in passed for one in self.imports.of(test))), key=lambda test: (not self.imports.leads(test, path), test)), most)

    def _by_use(self, path: str, names: list[str], lines: Mapping[str, list[tuple[str, str]]]) -> Iterator[str]:
        """The tests of its package that bring the file in, or that use at least two of these names, or one and are called after that or the file, and do
        not have it from another: those called after it first, then those that bring it in, those in folders like its own and those that use most of it.
        One of another package has to bring the file in and to be called just so."""
        alone = len(self.sources[key(path)]) == 1
        used: dict[str, list[str]] = defaultdict(list)
        times: Counter[str] = Counter()
        given: set[str] = set()
        for own in names:
            tests, here = self._saying(own, path, lines)
            given |= here
            if len(tests) > MANY:
                self.widely.add(path)
                tests = Counter({test: count for test, count in tests.items() if self._titled(path, test) > 1})
            times += tests
            for test in tests:
                used[test].append(own)
        score = {test: len(own) for test, own in used.items() if len(own) > 1 or alone and _same(own[0], path)
                 or _near(path, test)[0] >= 0 and (_speaks(test, path) and (alone or key(test) != key(path)) or _same(own[0], test) and not self.sources.get(key(test)))}
        if path.endswith(STRICT):  # A test beside `index.ts` brings it in without a word of its folder.
            saying = {test for word in (*_called(path), *(names if stands_for(path) else ())) for test, _ in lines.get(word, ())}
            exact = {test for test in saying if _akin(path, test) and self.imports.leads(test, path)}
        elif path.endswith(TOLD):
            exact = given
        else:
            exact = {test for word in _called(path) for test, line in lines.get(word, ()) if _requires(line, test, path)}
        if used or exact:
            self.barely.add(path)
        if len(exact) > MANY:
            self.widely.add(path)
            exact = {test for test in exact if self._titled(path, test) > 1}
        for test in exact:
            score[test] = score.get(test, 0) + 1
        # Where another file has the same name, a test of its package may well use the same names.
        near = {test: _near(path, test)[0] for test in score if (alone or test in exact or _package(test) == _package(path)) and (not _abroad(path, test) or test in exact and key(test) == key(path))}
        titled = {test: self._titled(path, test) for test in near}
        order = sorted(near, key=lambda test: (titled[test] < 2, path.endswith(STRICT) and test not in exact, not titled[test], -near[test],
                                               -score[test], len(_folders(test) - _folders(path)), -times[test], test))
        yield from (test for test in order if not self._has_from_others(test, path, used[test]))

    def _titled(self, path: str, test: str) -> int:
        """How far a test is called after a file, and after nothing else but the folders over it: 2 for all of its name, as `EventsDispatcherTest` is
        for `Events/Dispatcher.php`, and 1 for a part, as `StackTests` is for `FileStack.cs`. One that says just the name, where several files have
        it, must lie in folders like those of this one, and nearer to none: `backends/mysql/test_schema.py` is not about `backends/oracle/schema.py`."""
        own, other, files = {*said(path)}, {*said(test)}, self.spelled[said(path)]
        if own.isdisjoint(other) or not _speaks(test, path):
            return 0
        if own == other and len(files) > 1 and not (_mirrors(path, test) and _near(path, test)[0] >= self._other(path, test, said(path), files)[0]):
            return 0
        return 1 + (own <= other)

    def _has_from_others(self, test: str, path: str, names: Collection[str]) -> bool:
        """Whether a test brings in so many of these names of a file from others that fewer than two are left for this one, and none from it or by way
        of its package."""
        taken: dict[bool, set[str]] = defaultdict(set)
        for one in self.imports.of(test):
            taken[one.file == path or one.passes(path)] |= one.names.intersection(names)
        return bool(taken[False]) and not taken[True] and len({*names} - taken[False]) < 2

    def _saying(self, name: str, path: str, lines: Mapping[str, list[tuple[str, str]]]) -> tuple[Counter[str], set[str]]:
        """How often each test says a name of a file, and those that bring it in by its full name. What a test brings in from another package is not
        the file's."""
        times: Counter[str] = Counter()
        found: dict[bool | None, set[str]] = defaultdict(set)
        package, _ = self.packages.get(path, (None, None))
        for test, line in lines.get(name, ()):
            itself, own = meant(line, package, name) if package else (True, None)
            if itself and _akin(path, test):
                times[test] += 1
                found[own].add(test)
        return Counter({test: count for test, count in times.items() if test not in found[False] - found[True]}), found[True]

    def _sees(self, test: str, path: str) -> bool:
        """Whether a test can use what a file defines, in a language where one has to see the other."""
        package, names = self.packages.get(path, (None, set()))
        return package is None or not test.endswith(SPACED) or package in self.everywhere or sees(text_of(self.root, test), test, package, names)

    @functools.cached_property
    def everywhere(self) -> set[str]:
        """The namespaces of C# that each file sees without a word, as the project says in one place."""
        said = _provenance.git_bytes(self.root, *GREP, "-hE", "--untracked", "-e", "global +using|<Using +Include", "--", "*.cs", "*.csproj", "*.props", check=False) or b""
        return {name for found in re.findall(r"global +using +(?:static +)?([\w.]+) *;|<Using +Include=\"([\w.]+)\"", said.decode("utf-8", "replace")) for name in found if name}

    def _brings(self, text: str, test: str, source: str, types: Collection[str]) -> bool:
        """Whether a test imports the file, or a folder of it that passes its names on, in languages where it has to say so; in the others, whether it
        sees the package and names one of the `types`, or requires the file. Names alone would also find the tests of another file that defines the same."""
        if source.endswith(STRICT):
            return self.imports.brings(test, source)
        if source.endswith(".go"):  # A package is a folder, whose files need not name each other.
            return posixpath.dirname(source) == posixpath.dirname(test) or self._package_of(source) in PACKAGE.findall(text)
        if not self._sees(test, source):
            return False
        return not types or not {*NAME.findall(text)}.isdisjoint(types) or any(_requires(line, test, source) for line in text.split("\n"))

    def _package_of(self, path: str) -> str:
        """What a file of Go brings the folder of another one in by, or "" where no `go.mod` over it says so."""
        folder = PurePosixPath(path).parent
        home = next((str(above) for above in (folder, *folder.parents) if posixpath.normpath(above / "go.mod") in self.imports.names), None)
        name = MODULE.search(text_of(self.root, posixpath.join(home, "go.mod"))) if home else None
        return posixpath.normpath(posixpath.join(name[1], posixpath.relpath(folder, home))) if name and home else ""


def _called(path: str) -> set[str]:
    """The words by which others bring a file in: its name, or for one such as `index.ts` that of its folder, and of the one that its `src` is in."""
    file = PurePosixPath(path)
    if not stands_for(path) and (file.stem not in SHARED or path.endswith(STRICT)):
        return {file.stem}
    return {file.parent.name, next((part for part in reversed(file.parent.parts) if part not in ROOTS), "")} - {""}


def _requires(line: str, test: str, path: str) -> bool:
    """Whether a line of a test in Ruby brings in this very file, by its path from there or from a folder of a library, such as `lib`."""
    if not path.endswith(".rb") or not (found := REQUIRES.match(line)):
        return False
    own, way = path.removesuffix(".rb"), posixpath.normpath(posixpath.join(posixpath.dirname(test) if found[1] else "", found[2].removesuffix(".rb")))
    return own == way or not found[1] and own.endswith(f"/{way}") and PurePosixPath(own.removesuffix(way)).name in ROOTS


def _idle(path: str, text: str) -> bool:
    """Whether a file defines nothing but interfaces, or in a script types as well. Most tests that name one are about what has that shape."""
    scripts, types = path.endswith(ENDINGS), TYPE.findall(text)
    shapes = {name for _, kind, name in types if kind == "interface" or scripts and kind == "type"}
    return bool(shapes) and (_defines(text) if scripts else {name for _, _, name in types}) <= shapes


def _spells(text: str, path: str) -> bool:
    """Whether a text names a file after its folder, as in `billing.invoice`, `billing/invoice` or `from billing import invoice`, or gives its name
    apart, as `f"billing.{name}"` and `"invoice"` do."""
    above, folder, stem = ("", "", *PurePosixPath(path).with_suffix("").parts)[-3:]
    if folder not in text or stem not in text:
        return False
    folder, stem = re.escape(folder), re.escape(stem)
    before = re.findall(rf"(?:(?<![\w-])(@?[\w-]+)[./\\]+)?\b{folder}\b(?:\W+import)?\W+{stem}\b", text)
    if any(one[:1] in ("", "@") or above in ("", *ROOTS) or one.lower() == above.lower() for one in before):  # After another folder it is another file.
        return True
    return bool(folder and re.search(rf"\b{folder}[./]\$?\{{", text) and re.search(rf"[\"'`]{stem}[\"'`]", text))


def _types(text: str) -> dict[str, bool]:
    """The types a file defines, each with whether a test has to name it to use it, unlike a trait or what a module of Ruby adds to others."""
    return {name: not abstract and kind not in TAKEN_ON for abstract, kind, name in TYPE.findall(text)}


def _particular(path: str, text: str) -> list[str]:
    """The names a file defines by which a test that uses it is best recognized: its own, then the public ones, then the longest."""
    own = {name for _, _, name in TYPE.findall(text) if _same(name, path) and _doc_check.TELLING.search(name)}
    return sorted(telling(text) | own, key=lambda name: (not _same(name, path), name[0] == "_", -len(name), name))


def _tests(names: Collection[str]) -> set[str]:
    """The files that are named like tests a runner takes, not like data or help for them. A script without such a name counts as well below
    `__tests__`, and in another folder of tests where no script has one."""
    tests, plain, marked = set(), [], set()
    # Cargo runs every file in the folder `tests`, and as one test those of a folder in it that holds a `main.rs`.
    whole = {file.parent for file in map(PurePosixPath, (name for name in names if name.endswith("/main.rs"))) if file.parent.parent.name == "tests"}
    for file in map(PurePosixPath, filter(_recognize_tests.is_test_path, names)):
        folder = next((at for at, part in enumerate(file.parts[:-1]) if _recognize_tests.is_test_path(f"{part}/x")), None)
        above = None if folder is None else file.parts[:folder + 1]
        if _is_code(file):
            continue
        rust = file.suffix == ".rs" and (file.parent.name == "tests" or not whole.isdisjoint(file.parents))
        if rust or MARK.search(file.stem) and not (file.suffix in SCRIPTS and HELP.search(file.stem)):
            if file.suffix not in (".html", ".css", ".scss", ".sql") and (file.suffix in JVM or not file.stem.startswith(("Test", "Spec")) or MARK.search(file.stem[4:])):
                tests.add(str(file))
            if file.suffix in SCRIPTS:
                marked.add(above)
        elif above and file.suffix in SCRIPTS and not file.stem.endswith(".d"):
            plain.append((above, file))
    return tests | {str(file) for above, file in plain if above not in marked or "__tests__" in file.parts}
