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
from .own_code import ARGUMENTS, GREP
from .request_words import stem, stems

MARK = re.compile(r"(?:^|[._-])(?:tests?|specs?|cy|e2e)(?=[._-]|$)|^(?:Test|Spec)(?=[A-Z0-9_])|(?:Tests?|Specs?|IT)$")
HELP = re.compile(r"(?:^|[._-])tests?[._-](?:utils?|helpers?|setup|support)$")  # For the tests in scripts; in Python, `test_utils.py` tests `utils.py`.
NAME = re.compile(r"[A-Za-z_$][\w$]*")
APART = re.compile(r"(?<![\w$])[\w$]+(?:[.-]+[\w$]+)+")  # A name that only a file may have, such as `money-format`, with or without its ending.
BRINGS = re.compile(r"\s*(?:import|from|use|using|require\w*|include\w*|export\b.*\bfrom|\}\s*from|(?:const|let|var)\b.*\brequire\(|(?:jest|vi)\.mock)\b")
PACKAGE = re.compile(r"^[ \t]*(?:import[ \t]+)?(?:[\w.]+[ \t]+)?\"([\w./~-]+)\"[ \t]*(?://.*)?$", re.MULTILINE)  # What Go brings in, on a line of its own.
# What a line of Python brings in: how many folders up, the module, and the names from it, or the modules themselves.
MODULES = re.compile(r"\s*(?:from\s+(?P<up>\.*)(?P<module>[\w.]*)\s+import\b(?P<names>.*)|import\s+(?P<whole>.+))")
# A path that a script brings something in by, and what a path leaves out.
NEEDED = re.compile(r"""\b(?:from|import|require|mock|(?:import|require)Actual)\s*(?:\(\s*)?["'`]([^"'`\n]+)["'`]""")
ENDING = re.compile(r"(?:/index)?(?:\.[cm]?[jt]sx?)?$")
# What brings in names, with all of those on its lines: in Python, and in a script.
FROM = re.compile(r"^[ \t]*from[ \t]+[\w.]+[ \t]+import[ \t]*(?:\([^()]*\)|.*)", re.MULTILINE)
TAKES = re.compile(r"""^[ \t]*import\b[^;"'`\n]*(?:\n(?![ \t]*import\b)[^;"'`\n]*)*["'`][^"'`\n]+["'`]""", re.MULTILINE)
OWN = re.compile(r"^[ \t]*\"name\"[ \t]*:[ \t]*\"([^\"]+)\"", re.MULTILINE)  # The name that a `package.json` gives its folder.
# Names that many modules share, so that the folder has to tell which one is meant.
SHARED = frozenset({"index", "__init__", "mod", "lib", "main"})
ROOTS = frozenset({"src", "lib", "app", "source", "Sources", "test", "tests", "Tests", "spec", "__tests__"})
ALIAS = re.compile(rf"^(?:[@~#$]/|(?:{'|'.join(sorted(ROOTS))})/)+")  # What a path within a package may begin with, as in `@/billing`. Others name a library.
KINDS = frozenset({"unit", "integration", "functional", "feature", "features", "e2e", "acceptance", "cases"})  # Folders by what kind of test they hold.
SCRIPTS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
STRICT = (".py", *SCRIPTS)  # Where a test has to bring in what it is about.
JVM = (".java", ".kt", ".groovy")  # Where a test may be called TestInvoice; elsewhere that names a help for tests, such as PHP's TestCase.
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
MANY = 12  # Tests from which a name they use says nothing about any of them.
PARTICULAR = 20  # Names of a file that are looked for at first.


def _bare(path: str) -> str:
    """The name of a file without what marks a test, or that of its folder where many files are called so."""
    file = PurePosixPath(path)
    stem = file.stem.split(".")[0] if file.suffix == ".cs" else file.stem  # One class may fill `Invoice.cs` and `Invoice.Totals.cs`.
    stem = MARK.sub("", MARK.sub("", stem))
    return re.sub(r"(?<=\w)[._-]tests?$", "", file.parent.name) if stem in SHARED or not stem else stem


def key(path: str) -> str:
    """What a file is about by its name alone, the same for `user_service.py` and `UserServiceTest.java`."""
    return re.sub(r"[\W_]", "", _bare(path)).lower()


@functools.lru_cache(maxsize=None)
def said(path: str) -> tuple[str, ...]:
    """The words of that name without their endings."""
    return tuple(stem(word.lower()) for word in re.findall(rf"\d+|{_leftover_comments.WORD.pattern}", _bare(path)))


def _near(source: str, test: str, form: bool = False) -> tuple[int, int]:
    """How far the folders of a test are those of a source file: 2 for each of the same name, 1 for one named alike, and below 0 for another package;
    then, for files that share as much with it, how few folders they have. All but one have to be where the name says little, being that of many
    files or, by its `form`, only alike."""
    one, other = PurePosixPath(source).parent.parts, PurePosixPath(test).parent.parts
    own = {part for part in one if part not in ROOTS}
    if other and one and other[0] != one[0] and not _recognize_tests.is_test_path(f"{other[0]}/x") or _package(test) and not {*filter(None, _package(source).split("/"))} <= {*other}:
        return -1, 0
    words = {word for part in other for word in stems(part)} - {"test", "spec"}
    near = sum(2 if part in other else not words.isdisjoint(stems(part)) for part in own)
    return near if near >= 2 * len(own) - 2 or not (form or PurePosixPath(source).stem in SHARED) else -1, -len(own)


def _mirrors(source: str, test: str) -> bool:
    """Whether a test lies in folders like those of a source file: in all but one of them, or in none that the file does not have."""
    own, other = ({part for part in PurePosixPath(path).parent.parts if part not in ROOTS} for path in (source, test))
    near, words = _near(source, test)[0], {word for part in own for word in stems(part)}
    return near > 0 and (near >= 2 * len(own) - 2 or all(part in own or part.lower() in KINDS or words.issuperset(said(part)) or stem(key(part)) in words for part in other))


def _akin(source: str, test: str, named: bool = False) -> bool:
    """Whether a test is in a language that can call the source file, for one `named` after it in any where the file's own is called by others."""
    own, other = posixpath.splitext(source)[1], posixpath.splitext(test)[1]
    return other in KIN[own] if own in KIN else named or other == own or own in C and other in C


def _package(path: str) -> str:
    """The package a file belongs to in a repository of several: the folders above its `src`, `test` or the like."""
    parts = PurePosixPath(path).parts[:-1]
    return "/".join(parts[:next((at for at, part in enumerate(parts) if part in ROOTS), 0)])


def text_of(root: Path, name: str, closed: set[str] | None = None) -> str:
    """The text of a file, or none for one that is gone or that this user can't open, which `closed` then names."""
    try:
        return (root / name).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        if closed is not None and not isinstance(exc, (FileNotFoundError, NotADirectoryError)):
            closed.add(f"{name}: {exc.strerror}")
        return ""


def _named_in(text: str) -> set[str]:
    """The names in some code, and those of files."""
    files = APART.findall(text)
    return {*NAME.findall(text), *files, *(file.rpartition(".")[0] for file in files)}


def telling(text: str) -> set[str]:
    """The names a file defines that are particular enough to recognize elsewhere."""
    return {name for line in text.split("\n") if (name := defined(line)[0]) and (_doc_check.TELLING.search(name) or name[0].isupper() and len(name) > 4)}


class Tests:
    """The tests of a project, looked up by the source files they are about."""

    def __init__(self, root: Path, names: Collection[str]):
        self.root = root
        self.gaps: set[str] = set()
        self.sources: dict[str, list[str]] = defaultdict(list)
        self.spelled: dict[tuple[str, ...], list[str]] = defaultdict(list)
        self.named: dict[str, list[str]] = defaultdict(list)
        self.folders: dict[str, list[str]] = defaultdict(list)
        self.tests = _tests(names)
        self.widely: set[str] = set()  # Files that so many tests use that none of them is about it.
        self.nearest: dict[tuple[object, str, str, bool], list[tuple[tuple[int, int], str]]] = {}
        self.closest: dict[tuple[str, str], str] = {}
        for path in names:
            if path in self.tests:
                self.named[key(path)].append(path)
                self.folders[str(PurePosixPath(path).parent)].append(path)
            elif PurePosixPath(path).suffix in _integrity.CODE_SUFFIXES and not _recognize_tests.is_test_path(path):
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

    def tries(self, path: str) -> bool:
        """Whether a file that is called like a test holds one. Code may be called so as well, such as `self_test.py`."""
        return _recognize_tests.is_test_path(path) and bool(self._holding([path], 1))

    def unsure(self, path: str, text: str) -> bool:
        """Whether a file without a test may have one all the same: many tests use it, the name of one holds all words of its own, or none of the
        names it defines would tell. An import does, unless the package passes them on."""
        if self.gaps or path in self.widely or any({*said(path)} <= {*said(test)} for test in self.tests):
            return True
        file = PurePosixPath(path)
        passed_on = any(file.stem in _named_in(text_of(self.root, str(file.with_name(index)))) for index in ("__init__.py", "index.ts", "index.js"))
        return not telling(text) and (passed_on or file.suffix not in STRICT)

    def of(self, files: Mapping[str, str], most: int = 3) -> dict[str, list[str]]:
        """The tests that cover each of these files, given with their text, the likeliest first: those named after it that lie beside it, speak of it
        or lie in folders like its own, or else those that use what it defines, or else those that just have its name. A file that holds its own is named itself."""
        names = {path: _particular(path, text) for path, text in files.items()}
        types = {path: _types(text) for path, text in files.items()}
        found = {path: [path] if path.endswith(".rs") and "#[cfg(test)]" in text else self._by_name(path, names[path], most) for path, text in files.items()}
        for start in (0, PARTICULAR):  # Most tests use one of the names that stand out, and a few only others.
            left = {path: names[path][start:start + PARTICULAR * (1 + start)] for path in files if not found[path] and path not in self.widely}
            lines = self._lines({name for path in left for name in left[path]} | ({*map(_called, left)} if not start else set()))
            found |= {path: self._holding(self._by_use(path, left[path], lines), most, path, types[path]) for path in left}
        for path in (path for path in files if not found[path]):
            beside = path not in self.widely and (path.endswith(".go") or PurePosixPath(path).stem in SHARED)
            near = sorted(test for test in self.folders[str(PurePosixPath(path).parent)] if _akin(path, test)) if beside else []
            found[path] = self._holding(near, most, path, types[path]) or self._by_name(path, names[path], most, last=True)
            if not found[path] and path not in self.widely:
                found[path] = self._by_name(path, names[path], most, last=True, form=True)
        return found

    def _holding(self, tests: Iterable[str], most: int, source: str = "", types: Collection[str] = ()) -> list[str]:
        """The first of these files that hold tests, and do not just help some; with a `source` and the `types` it defines, only those that could
        have brought it in."""
        texts = ((test, text_of(self.root, test, self.gaps)) for test in tests)
        return list(islice((test for test, text in texts if (IN_PYTHON if test.endswith(".py") else HOLDS).search(text) and (not source or _brings(text, test, source, types))), most))

    def _by_name(self, path: str, names: Collection[str], most: int, last: bool = False, form: bool = False) -> list[str]:
        """The tests named after a file: those beside it, or else the nearest that bring it in, that use a name of its or that lie in folders like
        its own. As a `last` way any will do that no other file has a better claim to, and by its `form` one that says its one word in another, such
        as `test_invoices.py` for `invoice.py`."""
        name, words, folder = key(path), said(path), PurePosixPath(path).parent
        tests, files = self.named[name], self.sources[name]
        if beside := self._holding(sorted(test for test in tests if PurePosixPath(test).parent in (folder, folder / "__tests__") and _akin(path, test, True)), most):
            return beside
        if form or not tests and len(words) > 1:
            name, tests, files = words, self.longer.get(words, []), self.spelled[words]
        elsewhere = any(other != path and _akin(path, other, True) for other in files)
        near = {test: _near(path, test, form) for test in tests if _akin(path, test, True)}
        most_near = max((fit[0] for fit in near.values()), default=0)
        others = {test: self._other(path, test, form, name, files) for test in near}
        near = {test: fit for test, fit in near.items() if fit[0] >= max(0, others[test][0])}
        own = [test for test, fit in near.items() if fit >= others[test] or not path.endswith(STRICT)]
        claims = {test: self._claim(test, path, names if test in own else ()) for test in near}
        alike = [test for test in own if _mirrors(path, test) and (name != words or said(test) == words)]
        ways = [*([test for test, claim in claims.items() if claim == sure] for sure in (2, 1)), alike]
        if last:
            ways.append([test for test, fit in near.items() if fit[0] == most_near and (fit[0] or not elsewhere and len({*map(posixpath.dirname, near)}) == 1)])
        for tests in filter(None, ways):
            nearest = max(near[test][0] for test in tests)
            first = sorted(test for test in tests if near[test][0] == nearest)
            if found := self._holding([*first, *sorted(test for test in alike if near[test][0] >= nearest and test not in first)], most):
                return found
        return []

    def _other(self, path: str, test: str, form: bool, name: object, files: list[str]) -> tuple[int, int]:
        """How near the nearest of the other `files` with the `name` of this one lies to a test."""
        known = name, PurePosixPath(path).suffix, test, form
        if known not in self.nearest:  # Hundreds may have the same name.
            self.nearest[known] = sorted(((_near(other, test, form), other) for other in files if _akin(path, other, True)), reverse=True)[:2]
        return next((near for near, other in self.nearest[known] if other != path), (-1, 0))

    def _claim(self, test: str, path: str, names: Collection[str]) -> int:
        """How surely a test is about a file: 2 where it brings in just that one, 1 where it brings in a name that the file defines by way of
        another, and 2 where it uses one in a language whose tests need not bring it in."""
        text = text_of(self.root, test, self.gaps)
        if _leads(text, test, path) or _spells(text, path):
            return 2
        if path.endswith(STRICT):
            return int(any(not {*NAME.findall(one)}.isdisjoint(names) and _brings(one, test, path, ()) for one in (FROM if test.endswith(".py") else TAKES).findall(text)))
        return 2 if not {*NAME.findall(text)}.isdisjoint(names) and _brings(text, test, path, ()) else 0

    def _lines(self, names: Collection[str]) -> dict[str, list[tuple[str, str]]]:
        """The lines of tests that hold each of these names as a word, each with its file."""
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
                for name in _named_in(line) & wanted if path in self.tests else ():
                    found[name].append((path, line))
        return found

    def _by_use(self, path: str, names: list[str], lines: Mapping[str, list[tuple[str, str]]]) -> list[str]:
        name, stem, shared = key(path), _called(path), PurePosixPath(path).stem in SHARED
        alone = len(self.sources[name]) == 1
        used: dict[str, list[str]] = defaultdict(list)
        said: Counter[str] = Counter()
        for own in names:
            tests = Counter(test for test, _ in lines.get(own, ()) if _akin(path, test))
            if len(tests) > MANY:
                self.widely.add(path)
                continue
            said += tests
            for test in tests:
                used[test].append(own)
        score = {test: len(own) for test, own in used.items() if len(own) > 1 or alone and key(own[0]) == name}
        # A test beside `index.ts` brings it in without a word of its folder.
        near = [each for word in (stem, *(names if shared else ())) for each in lines.get(word, ()) if _akin(path, each[0])]
        package = OWN.search(text_of(self.root, posixpath.join(posixpath.dirname(path), "package.json"))) if shared and path.endswith(SCRIPTS) else None
        exact = {test for test, line in near if _leads(line, test, path) or package and re.search(rf"[\"'`]{re.escape(package[1])}[\"'`]", line)}
        if len(exact) > MANY:
            self.widely.add(path)
        for test, line in near if len(exact) <= MANY else ():
            if test in exact or BRINGS.match(line) and (alone and _doc_check.TELLING.search(stem) or (self._meant(line, test, path) if shared else _spells(line, path))):
                score[test] = score.get(test, 0) + 1
        # Where another file has the same name, a test of its package may well use the same names.
        return sorted((test for test in score if alone or test in exact or _package(test) == _package(path)), key=lambda test: (-score[test], -said[test], test))


    def _meant(self, line: str, test: str, path: str) -> bool:
        """Whether a line that brings in a folder means that of this file, such as `index.ts`: the one that it names after the folder above, or where
        it names none, as in `@/billing`, the one with the most folders in common with the test. In Python it would lead there."""
        if _spells(line, posixpath.dirname(path)):
            return True
        name = key(path)
        if path.endswith(".py") or path.endswith(SCRIPTS) and _called(path) not in {ALIAS.sub("", way).partition("/")[0] for way in NEEDED.findall(line) if ALIAS.match(way)}:
            return False
        if (name, test) not in self.closest:
            common = sorted(((len(posixpath.commonprefix([PurePosixPath(other).parts, PurePosixPath(test).parts])), other) for other in self.sources[name]), reverse=True)
            self.closest[name, test] = common[0][1] if len(common) == 1 or common[0][0] > common[1][0] else ""
        return self.closest[name, test] == path


def _called(path: str) -> str:
    """The name by which others bring a file in: that of its folder for one such as `index.ts`."""
    file = PurePosixPath(path)
    return file.parent.name if file.stem in SHARED else file.stem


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


@functools.lru_cache(maxsize=None)
def _spelled(source: str) -> frozenset[str]:
    """How an import may lead to a file: by its path from here, which starts with "./", or as a module, which may lie below any folder. One without
    a folder has to lie at the root or in one such as `src`."""
    file = PurePosixPath(source)
    whole = [file.with_suffix(""), *([file.parent] if file.stem in SHARED else [])]
    modules = ("/".join(one.parts[at:]) for one in whole for at in range(len(one.parts)) if at < len(one.parts) - 1 or not at or one.parts[:at] in {(root,) for root in ROOTS})
    return frozenset((*(f"./{one}" for one in whole), *(modules if file.suffix == ".py" else ())))


def modules_of(text: str) -> Iterator[tuple[int, list[str]]]:
    """What each import in some Python brings in: how many dots it begins with, and the modules. A name from a module may be one of its own."""
    for found in filter(None, map(MODULES.match, text.split("\n"))):
        if found["whole"] is not None:
            yield from ((0, [name.split()[0]]) for name in found["whole"].split(",") if name.strip())
        else:
            yield len(found["up"]), [found["module"], *(f"{found['module']}.{name}".lstrip(".") for name in NAME.findall(found["names"]))]


def _leads(text: str, test: str, source: str) -> bool:
    """Whether an import in a test leads to exactly this file."""
    here, ways = posixpath.dirname(test), _spelled(source)
    if not source.endswith(".py"):
        return any(f"./{posixpath.normpath(posixpath.join(here, ENDING.sub('', path)))}" in ways for path in NEEDED.findall(text) if path.startswith("."))
    for up, modules in modules_of(text):
        paths = [name.replace(".", "/") for name in modules]
        if up:
            above = posixpath.join(here, *[".."] * (up - 1))
            paths = [f"./{posixpath.normpath(posixpath.join(above, path))}" for path in paths]
        else:  # The tests may be run from any folder over them.
            paths += [f"./{folder}/{path}" for folder in map(str, PurePosixPath(test).parents) if folder != "." for path in paths]
        if not ways.isdisjoint(paths):
            return True
    return False


def _types(text: str) -> set[str]:
    """The types a file defines, or none where a test could use all of them without naming one, such as a trait."""
    found = TYPE.findall(text)
    return {name for _, _, name in found} if any(not abstract and kind not in TAKEN_ON for abstract, kind, _ in found) else set()


def _brings(text: str, test: str, source: str, types: Collection[str]) -> bool:
    """Whether a test imports the file, or a folder of it that may pass its names on, in languages where it has to say so; in the others, whether
    it names one of its `types`. Names alone would also find the tests of another file that defines the same."""
    file = PurePosixPath(source)
    beside = PurePosixPath(test).parent == file.parent
    if file.suffix == ".go" and (beside or file.parent.name):  # A package is a folder, whose files need not name each other. Others bring it in by its name.
        return beside or file.parent.name in map(posixpath.basename, PACKAGE.findall(text))
    if file.suffix not in STRICT:
        return not types or not {*NAME.findall(text)}.isdisjoint(types) or any(BRINGS.match(line) and file.stem in re.findall(r"\w+", line) for line in text.split("\n"))
    if _leads(text, test, source):
        return True
    own, whole = {file.stem, *file.parent.parts} - ROOTS, {str(file.with_suffix("")), *map(str, file.parents)}
    if file.suffix == ".py":
        return any(name.rpartition(".")[2] in own for line in text.split("\n") if BRINGS.match(line) for name in re.findall(r"[\w.]+", line))
    paths = {ENDING.sub("", path) for path in NEEDED.findall(text)}
    return any(posixpath.normpath(posixpath.join(posixpath.dirname(test), path)) in whole if path.startswith(".") else path.rpartition("/")[2] in own for path in paths)


def _particular(path: str, text: str) -> list[str]:
    """The names a file defines by which a test that uses it is best recognized: its own, then the public ones, then the longest."""
    own = {name for _, _, name in TYPE.findall(text) if key(name) == key(path) and _doc_check.TELLING.search(name)}
    return sorted(telling(text) | own, key=lambda name: (key(name) != key(path), name[0] == "_", -len(name), name))


def _tests(names: Collection[str]) -> set[str]:
    """The files that are named like tests a runner takes, not like data or help for them. A script without such a name counts as well below
    `__tests__`, and in another folder of tests where no script has one."""
    tests, plain, marked = set(), [], set()
    # Cargo runs every file in the folder `tests`, and as one test those of a folder in it that holds a `main.rs`.
    whole = {file.parent for file in map(PurePosixPath, (name for name in names if name.endswith("/main.rs"))) if file.parent.parent.name == "tests"}
    for file in map(PurePosixPath, filter(_recognize_tests.is_test_path, names)):
        folder = next((at for at, part in enumerate(file.parts[:-1]) if _recognize_tests.is_test_path(f"{part}/x")), None)
        above = None if folder is None else file.parts[:folder + 1]
        if (file.suffix == ".go" or file.suffix == ".rb" and not above) and not file.stem.endswith(("_test", "_spec")):
            continue  # Go takes no other name, and Ruby one that begins with `test_` only in a folder of tests.
        rust = file.suffix == ".rs" and (file.parent.name == "tests" or not whole.isdisjoint(file.parents))
        if rust or MARK.search(file.stem) and not (file.suffix in SCRIPTS and HELP.search(file.stem)):
            if file.suffix not in (".html", ".css", ".scss", ".sql") and (file.suffix in JVM or not file.stem.startswith(("Test", "Spec")) or MARK.search(file.stem[4:])):
                tests.add(str(file))
            if file.suffix in SCRIPTS:
                marked.add(above)
        elif above and file.suffix in SCRIPTS and not file.stem.endswith(".d"):
            plain.append((above, file))
    return tests | {str(file) for above, file in plain if above not in marked or "__tests__" in file.parts}
