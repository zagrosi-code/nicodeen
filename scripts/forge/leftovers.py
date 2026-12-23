"""Find what a change leaves behind that nobody asked for.

Comments that talk to the chat or say what the code already says, commented-out code, debug output, stand-ins for real work,
errors hidden without a word, stray files, copied code and new dependencies. Each finding is a lead to judge, never a verdict,
so nothing here blocks.
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import re
import textwrap
import tomllib
from typing import Any

from . import change_snapshot as _change_snapshot
from . import integrity as _integrity
from . import markdown as _markdown
from . import mutable_inputs as _mutable_inputs
from . import mutation as _mutation
from . import output as _output
from . import provenance as _provenance

MAX_FILE = 1 << 20
SHOWN = 80
KINDS = {
    "placeholder": "Stand-ins for real work: finish them, or tell the user",
    "swallowed-error": "Errors hidden without a word: handle them, or say why it is safe",
    "debug": "Debug output",
    "dead-code": "Commented-out code: delete it, Git keeps it",
    "chat-note": "Comments about the change or the chat: say what the code needs, or delete them",
    "restates": "Comments that say what the next line says",
    "repeats": "Code that exists elsewhere: reuse it",
    "stray-file": "Files nobody asked for",
    "dependency": "New dependencies: check each one, and name it in the summary",
}

HASH = frozenset({".py", ".pyi", ".rb", ".sh", ".bash", ".zsh", ".ex", ".exs"})
SLASH = (_integrity.CODE_SUFFIXES - HASH - {".lua", ".clj", ".erl"}) | {".scss", ".less", ".css"}
PYTHON = frozenset({".py", ".pyi"})
GENERATED = re.compile(r"(?:^|/)(?:dist|build|vendor|third_party|generated|__generated__|migrations|out|\.next)/|\.min\.\w+$|\.snap$"
                       r"|\.(?:g|pb|gen)\.\w+$|_pb2(?:_grpc)?\.pyi?$|(?:^|/)(?:package-lock\.json|pnpm-lock\.yaml|yarn\.lock|.*\.lock)$")

# What a comment says about the edit itself, which means nothing to someone who reads the file later.
CHAT = re.compile(
    r"\bas (?:you |the user |(?:previously |we )?)?(?:requested|asked(?: for)?|instructed|suggested by|discussed)\b"
    r"|\b(?:per|based on|following|according to|from) (?:your|the user'?s?|user|the review(?:er)?'?s?|review(?:er)?|PR|code review) "
    r"(?:requests?|feedback|instructions?|comments?|suggestions?)\b"
    r"|\b(?:because|since) (?:you|the user) (?:asked|wanted|requested|said)\b"
    r"|\b(?:address(?:es|ed|ing)?|fix(?:es|ed)?) (?:the )?(?:review(?:er)?|PR|code review|feedback) (?:comment|feedback|note|finding)s?\b"
    r"|\bin this (?:change|PR|pull request|commit|refactor(?:ing)?)\b|\b(?:before|after|prior to) this (?:change|refactor(?:ing)?|fix|PR|commit)\b"
    r"|\b(?:the|this) (?:old|previous|original) (?:code|implementation|approach|version|logic|behaviou?r) (?:was|is|did|used|had|has|would)\b"
    r"|\binstead of the (?:old|previous|original) (?:code|implementation|approach|version|logic|one)\b"
    r"|^(?:added|removed|moved|renamed|refactored|replaced|fixed|updated|changed|simplified|switched|modified|improved|extracted)"
    r"(?::| (?:to|from|the|this|a|an|for|because|so|here|in favou?r of|with|out of)\b)(?!.*\b(?:in|since) (?:v|version )?\d)"
    r"|^now (?:uses?|using|handles?|supports?|returns?|includes?|calls?|works?|with)\b"
    r"|^(?:new|improved|enhanced|optimi[sz]ed|better|fixed|corrected|updated|simplified) (?:implementation|approach|version|logic|code)\b"
    r"|^(?-i:NEW|CHANGED|UPDATED|FIXED|ADDED|MODIFIED|REMOVED)(?=\s*[:!]|\s+-|$)"
    r"|^\W*[\u2705\u274c\U0001f680\U0001f389\u2728\U0001f525\U0001f527\U0001f3af]", re.IGNORECASE)
# Words that carry a reason or a condition, so the comment says more than the code.
REASON = re.compile(r"\b(?:not|no|never|only|unless|until|because|since|so|but|before|after|when|while|if|must|should|may|might|without|"
                    r"except|instead|otherwise|first|last|again|also|already|still|yet|avoid|ensure|make sure|e\.g|i\.e|note|see|via|per|"
                    r"why|warning|todo|fixme|hack|noqa|type)\b|[:=(){}\[\]<>/`'\"%$@]|\d|--", re.IGNORECASE)
FILLER = frozenset("a an and any are as at be by can do for from get given has have here in into is it its let me my new of on or our that "
                   "the their them then these this to up us we will with you your current".split())
# Verbs and nouns that name what a statement is, so they add nothing when the rest is in the code.
FORMS = frozenset("add append apply assign build call check clear close compute construct convert create declare decrement define delete "
                  "fetch filter find format function generate handle helper import increment init initial initialize insert instance "
                  "iterate join list loop load make map method object open parse print process push put read receive remove render "
                  "return run save send set setup sort split start state stop store update use value variable write all each every "
                  "over through class constant component array dict string number".split())
WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")

FAKE = re.compile(
    r"\bin (?:a |the |an )?(?:real|actual|real-world|production|proper|full) (?:app|application|implementation|system|scenario|environment|"
    r"project|code|world|version|setup|deployment)\b|\bin production,? (?:this|you|we|use|it)\b"
    r"|(?:\.\.\.|\u2026)\s*(?:rest|existing|remaining|other|more)\b|\b(?:rest of (?:the|your)|existing|remaining) (?:code|logic|implementation|"
    r"functions?|methods?) (?:here|goes here|remains?|stays?|unchanged|as before)\b|\byour (?:code|logic|implementation|api key) (?:goes )?here\b"
    r"|\bfor now\b|\b(?:temporary|quick|dirty) (?:fix|hack|workaround|solution)\b|\bsimplified (?:version|implementation|for (?:now|this|demo))\b"
    r"|\bplaceholder (?:for|until|implementation|value|data|logic|function)\b|\bjust a placeholder\b"
    r"|\b(?:mock|mocked|dummy|fake|hard-?coded|sample) (?:data|response|implementation|values?|users?|results?|api)\b"
    r"|\bsimulat(?:e|es|ed|ing) (?:an? |the )?(?:api|network|async|delay|response|request|call|processing|loading|latency)\b"
    r"|\bnot (?:yet )?implemented\b|\bimplement (?:this|me|later|actual|real)\b|\b(?:actual|real) implementation (?:would|will|goes|should)\b"
    r"|\bwould (?:normally|typically|usually|actually) (?:be|call|use|fetch|send|query|come)\b|\bshould be replaced\b|\breplace (?:this )?with "
    r"(?:your|the|an?) (?:actual|real|own)\b", re.IGNORECASE)
FAKE_SECRET = re.compile(r"""["'](?:your[-_ ]?(?:super[-_ ]?)?(?:secret|api|jwt|token|password)[\w -]*|change[-_ ]?me[\w-]*|super[-_ ]?secret[\w-]*"""
                         r"""|(?:my|dev|default|fallback)[-_]?(?:jwt[-_]?)?secret[\w-]*|password123|secret123)["']""", re.IGNORECASE)
LOREM = re.compile(r"\blorem ipsum\b", re.IGNORECASE)

BREAKPOINT = re.compile(r"^\s*debugger;?\s*$|\bbreakpoint\(\)|\b(?:i?pdb|pudb)\.set_trace\(|\bbinding\.pry\b|^\s*byebug\s*$|\bdbg!\(|\bvar_dump\(")
PRINTED = re.compile(r"\b(?:console\.(?:log|debug|dir|table)|print|println!?|Println|printf|Printf|puts|echo|NSLog)\s*\(?\s*f?[\"'`]"
                     r"\W*(?:here|debug|got here|xxx+|asdf|foo|reached|testing|test \d)\b", re.IGNORECASE)
LOGGED = {".js": re.compile(r"\bconsole\.(?:log|debug|dir|table)\("), ".py": re.compile(r"(?<![\w.])print\(")}
# Programs that print on purpose.
SPEAKS = re.compile(r"(?:^|/)(?:scripts?|bin|tools?|cli|examples?|demos?|benchmarks?|docs)/|(?:^|/)(?:cli|main|manage|setup|__main__|gulpfile|"
                    r"[\w.-]*(?:script|seed|build|config|bench|logger|logging))[\w.-]*\.\w+$", re.IGNORECASE)
PROGRAM = re.compile(r"\A#!|__name__ == [\"']__main__|\b(?:argparse|import click|import typer|process\.argv|commander|yargs)\b")

# A narrow exception passed over is a choice; a broad one hides the next bug too.
EXCEPT = re.compile(r"^\s*except(?:\s*\(?[\w., ]*\b(?:Base)?Exception\b[^#:]*)?:\s*(?:(?P<inline>pass|\.\.\.|continue)\s*)?$")
CATCH = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?P<closed>\})?\s*$|\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}")
CATCH_CALL = re.compile(r"\.catch\(\s*(?:\(\s*\w*\s*\)|\w+)\s*=>\s*(?:\{\s*\}|null|undefined|false)\s*\)|\.catch\(\s*(?:noop|_\.noop)\s*\)")

CODE_LINE = re.compile(r"[;{}]\s*$|=>\s*[\w({\[]|^\s*(?:const|let|var|return|import|export|await|if|for|while|switch|func|fn|def|class|"
                       r"public|private|static)\b.*[;({})]\s*$|^\s*[\w.$\[\]]+\s*(?:=|\+=|:=)\s*\S+.*[;)\]}\"'\w]$|^\s*[\w.$]+\([^)]*\);?\s*$")
JSX = re.compile(r"\{/\*\s*</?[A-Za-z]")

KNOWN_NOTES = frozenset("readme changelog changes contributing license licence notice security support code_of_conduct agents claude gemini "
                        "governance maintainers authors history news todo roadmap architecture design install installation upgrading "
                        "migration skill index requirements".split())
NOTE = re.compile(r"(?:^|[_\- ])(?:summary|report|notes?|implementation|changes|walkthrough|findings|analysis|progress|status|checklist|"
                  r"completed?|verification|results|refactor(?:ing)?|fix(?:es)?|plan|quick_?start|before_?after|testing)(?:$|[_\- ])", re.IGNORECASE)
JUNK = re.compile(r"\.(?:bak|orig|rej|tmp|temp|swp|log|pid)$|~$|(?:^|/)(?:\.DS_Store|Thumbs\.db|nohup\.out|Untitled[^/]*)$| copy(?: \d+)?\.\w+$",
                  re.IGNORECASE)
VERSIONED = re.compile(r"^(?P<stem>.+?)[-_. ](?:old|new|backup|bak|copy|final|fixed|improved|enhanced|refactored|updated|simple|simplified|"
                       r"optimi[sz]ed|clean|v\d+|\d)(?P<suffix>(?:\.\w+)+)$", re.IGNORECASE)
SCRATCH = re.compile(r"^(?:debug|tmp|temp|scratch|try|check|verify|repro|quick)[-_]\w[\w-]*\.(?:py|js|mjs|cjs|ts|sh|rb|php|go)$"
                     r"|^test[-_][\w-]+\.(?:py|js|mjs|cjs|ts|sh)$", re.IGNORECASE)
MEDIA = re.compile(r"\.(?:png|jpe?g|gif|webp|mp4|mov|webm)$", re.IGNORECASE)

DEFINITIONS = {
    ".py": re.compile(r"^(?:async )?def (\w+)\("),
    ".js": re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)\s*[(<]"
                      r"|^(?:export\s+)?const\s+(\w+)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)\s*(?::[^=]+)?|\w+\s*)=>"),
    ".go": re.compile(r"^func (\w+)[(\[]"),
    ".rs": re.compile(r"^(?:pub(?:\([^)]*\))?\s+)?(?:const\s+|async\s+|unsafe\s+)*fn (\w+)"),
    ".php": re.compile(r"^function (\w+)\("),
    ".kt": re.compile(r"^(?:\w+\s+)*fun (?:<[^>]+>\s*)?(\w+)\("),
    ".swift": re.compile(r"^(?:\w+\s+)*func (\w+)[(<]"),
}
# Names a framework or a convention gives to one function per file.
SHARED = frozenset("""action command config default delete destroy down downgrade error execute generate_metadata generatemetadata
    generatestaticparams getserversideprops getstaticpaths getstaticprops handle handler headers layout links loader loading main meta
    middleware options patch process register render route setup shouldrevalidate start teardown upgrade validate""".split())
WINDOW = 6  # Lines that say something, in a row, before a copy counts.
WINDOW_CHARACTERS = 160
IMPORT = re.compile(r"^(?:import|from|export \* from|use|using|require|#include|package|@import)\b|^\}? from ['\"]")


@dataclass(frozen=True)
class Finding:
    kind: str
    path: str
    line: int | None
    text: str

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "path": self.path, "line": self.line, "text": " ".join(self.text.split())[:200]}


@dataclass
class Changed:
    """One changed file: its lines now, which of them are new, and what it said before."""
    path: str
    status: str
    lines: list[str]
    added: list[int]
    removed: list[str]
    before: str

    def __post_init__(self) -> None:
        self.suffix = PurePosixPath(self.path).suffix.lower()
        self.test = _markdown.is_test_path(self.path)
        self.code = self.suffix in HASH or self.suffix in SLASH

    def line(self, number: int) -> str:
        return self.lines[number - 1] if 0 < number <= len(self.lines) else ""


def family(suffix: str) -> str:
    return ".js" if suffix in _integrity.JS_SUFFIXES else ".py" if suffix in PYTHON else suffix


def _comment(text: str, suffix: str) -> tuple[str, bool] | None:
    """The comment on a line, and whether it fills the line; documentation blocks keep their stars."""
    stripped = text.strip()
    if suffix in HASH:
        if stripped.startswith("#"):
            return (stripped.lstrip("#").strip(), True) if not stripped.startswith("#!") else None
        mark = "#"
    else:
        if stripped.startswith(("//", "/*", "{/*", "* ")):
            return stripped.lstrip("{/*").removesuffix("}").rstrip("*/").strip(), True
        mark = "//"
    index = text.find(mark)
    while index > 0:
        if text[index - 1] in " \t" and _integrity._context(text, index) == "code":
            return text[index:].lstrip("#/").strip(), False
        index = text.find(mark, index + 1)
    return None


def _words(text: str) -> set[str]:
    """Lower-case word stems, so `users` meets `getUser`."""
    found = set()
    for word in WORD.findall(text):
        word = word.lower()
        for ending in ("ing", "ies", "ed", "es", "s", "e"):
            if word.endswith(ending) and len(word) - len(ending) >= 3:
                word = word.removesuffix(ending)
                break
        found.add(word)
    return found


FORM_STEMS = frozenset().union(*(_words(word) for word in FORMS | FILLER))


def _restates(comment: str, code: str) -> bool:
    if REASON.search(comment) or not 2 <= len(comment.split()) <= 9 or comment.endswith("..."):
        return False
    words = _words(comment)
    telling = words - FORM_STEMS
    return bool(telling) and telling <= _words(code) and bool(words & _words(code))


def _comments(file: Changed) -> Iterator[Finding]:
    added = set(file.added)
    for number in file.added:
        text = file.line(number)
        if (found := _comment(text, file.suffix)) is None or not found[0]:
            continue
        said, whole = found
        if CHAT.search(said):
            yield Finding("chat-note", file.path, number, said)
            continue
        if FAKE.search(said) and not file.test:
            yield Finding("placeholder", file.path, number, said)
            continue
        alone = whole and text.strip().startswith(("#", "//")) and not text.strip().startswith(("///", "//!"))
        neighbours = (file.line(number - 1), file.line(number + 1))
        if (alone and number + 1 <= len(file.lines) and neighbours[1].strip()
                and not any((near := _comment(line, file.suffix)) and near[1] for line in neighbours)
                and _restates(said, neighbours[1]) and number in added):
            yield Finding("restates", file.path, number, said)


def _blocks(file: Changed) -> Iterator[tuple[int, list[str]]]:
    """Runs of new lines that are comments and nothing else, without documentation blocks."""
    run: list[str] = []
    start = previous = 0
    for number in [*file.added, 0]:
        text = file.line(number).strip()
        mark = "#" if file.suffix in HASH else "//"
        plain = number and text.startswith(mark) and not text.startswith(("#!", "///", "//!"))
        if run and (not plain or number != previous + 1):
            yield start, run
            run = []
        if plain:
            start = start if run else number
            run.append(re.sub(rf"^\s*{re.escape(mark)}+ ?", "", file.line(number)))
        previous = number


def _parses(block: list[str]) -> bool:
    """Whether Python would run these lines as statements that do something."""
    try:
        tree = ast.parse(textwrap.dedent("\n".join(block)))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    telling = [node for node in tree.body if not isinstance(node, ast.Expr) or isinstance(node.value, (ast.Call, ast.Await))]
    return len(telling) * 2 > len(tree.body)


def _dead(file: Changed) -> Iterator[Finding]:
    removed = Counter(" ".join(text.split()) for text in file.removed if len(text.strip()) > 8)
    for start, block in _blocks(file):
        kept = [text for text in block if text.strip()]
        lines = [" ".join(text.split()) for text in kept]
        if any(removed[text] for text in lines):
            yield Finding("dead-code", file.path, start, kept[0])
        elif len(kept) < 2:
            continue
        elif file.suffix in PYTHON:
            if any(re.search(r"[(=\[:]", text) for text in kept) and _parses(block):
                yield Finding("dead-code", file.path, start, kept[0])
        elif sum(bool(CODE_LINE.search(text)) for text in kept) * 10 >= len(kept) * 7:
            yield Finding("dead-code", file.path, start, kept[0])
    if file.suffix in _integrity.JS_SUFFIXES:
        for number in file.added:
            if JSX.search(file.line(number)):
                yield Finding("dead-code", file.path, number, file.line(number))


def _debug(file: Changed) -> Iterator[Finding]:
    logged = LOGGED.get(family(file.suffix))
    source = "\n".join(file.lines)
    # A first print in a file that never spoke is a trace someone forgot; a program or a script may print.
    silent = bool(logged) and not file.test and not logged.search(file.before) and not SPEAKS.search(file.path) and not PROGRAM.search(source)
    for number in file.added:
        text = file.line(number)
        if (found := _comment(text, file.suffix)) and found[1]:
            continue
        if BREAKPOINT.search(text) or PRINTED.search(text) or (silent and LOGGED[family(file.suffix)].search(text)):
            yield Finding("debug", file.path, number, text)


def _fakes(file: Changed) -> Iterator[Finding]:
    if file.test:
        return
    for number in file.added:
        text = file.line(number)
        if FAKE_SECRET.search(text) or LOREM.search(text) or (
                (marker := _integrity.STUB.search(text)) and "abstract" not in file.line(number - 1).lower()
                and not _abstract(file, number) and _integrity._context(text, marker.start()) == "code"):
            yield Finding("placeholder", file.path, number, text)


def _abstract(file: Changed, number: int) -> bool:
    """Whether a method that only raises is there for subclasses: decorated, in a class named as a base, or extended here."""
    above = file.lines[max(0, number - 12):number]
    owner = next((match for text in reversed(file.lines[:number]) if (match := re.match(r"\s*(?:abstract )?class (\w+)", text))), None)
    return any("abstractmethod" in text or "overload" in text for text in above) or bool(owner) and bool(
        re.search(r"Base|Abstract|Interface|Protocol|Mixin|\(ABC|^abstract", owner.string)
        or any(re.search(rf"class \w+(?:\([^)]*\b| extends ){owner[1]}\b", text) for text in file.lines))


def _swallowed(file: Changed) -> Iterator[Finding]:
    if file.test:
        return
    for number in file.added:
        text = file.line(number)
        if file.suffix in PYTHON and (match := EXCEPT.search(text)):
            if match["inline"] or file.line(number + 1).strip() in ("pass", "..."):
                yield Finding("swallowed-error", file.path, number, text)
        elif file.suffix in SLASH and (CATCH_CALL.search(text) or (match := CATCH.search(text))
                                       and (text.rstrip().endswith("}") or file.line(number + 1).strip().startswith("}"))):
            yield Finding("swallowed-error", file.path, number, text)


def _stray(files: list[Changed], names: set[str]) -> Iterator[Finding]:
    folders = {name.split("/", 1)[0].lower() for name in names if "/" in name}
    for file in files:
        if file.status != "A":
            continue
        path = PurePosixPath(file.path)
        stem, root = path.stem, len(path.parts) == 1
        versioned = VERSIONED.match(path.name)
        sibling = versioned and path.with_name(versioned["stem"] + versioned["suffix"]).as_posix()
        shouted = stem.upper() == stem and re.search(r"[A-Z]", stem) and "_" in stem
        if JUNK.search(file.path):
            yield Finding("stray-file", file.path, None, "looks temporary")
        elif sibling and sibling in names:
            yield Finding("stray-file", file.path, None, f"stands beside {sibling}")
        elif (path.suffix.lower() in (".md", ".txt") and stem.lower() not in KNOWN_NOTES
              and NOTE.search(stem) and (root or shouted)):
            yield Finding("stray-file", file.path, None, "notes about the work")
        elif root and (SCRATCH.match(path.name) and (not path.name.lower().startswith("test") or folders & {"test", "tests", "spec"})):
            yield Finding("stray-file", file.path, None, "a one-off script in the project's top folder")
        elif root and MEDIA.search(path.name):
            yield Finding("stray-file", file.path, None, "a picture or recording in the project's top folder")


def _telling(lines: list[str], suffix: str) -> list[tuple[int, str]]:
    """The lines that say something, with their numbers: no blanks, comments, imports or bare brackets."""
    kept = []
    for number, text in enumerate(lines, 1):
        text = " ".join(text.split())
        if re.search(r"\w{2}", text) and not IMPORT.match(text) and not ((found := _comment(text, suffix)) and found[1]):
            kept.append((number, text))
    return kept


def _windows(lines: list[tuple[int, str]]) -> Iterator[tuple[int, str]]:
    for index in range(len(lines) - WINDOW + 1):
        block = [text for _, text in lines[index:index + WINDOW]]
        if sum(map(len, block)) >= WINDOW_CHARACTERS and len(set(block)) > WINDOW // 2:
            yield index, "\n".join(block)


def _body(lines: list[str], number: int) -> set[str]:
    """The words a function at the left margin uses, up to the next line at the margin."""
    end = next((at for at in range(number, len(lines)) if lines[at][:1].strip()), len(lines))
    return set(re.findall(r"[^\W\d]\w+", "\n".join(lines[number - 1:end])))


def _alike(one: set[str], other: set[str]) -> bool:
    return len(one & other) >= 6 and len(one & other) * 2 >= len(one | other)


def _repeats(files: list[Changed], present: dict[str, bytes]) -> Iterator[Finding]:
    """New blocks that match code somewhere else, and new functions whose name another file already defines."""
    sources: dict[str, list[tuple[int, str]]] = {}
    named: dict[tuple[str, str], list[tuple[str, int, set[str]]]] = {}
    for name, data in present.items():
        suffix = PurePosixPath(name).suffix.lower()
        if (suffix not in _integrity.CODE_SUFFIXES or GENERATED.search(name) or _markdown.is_test_path(name) or len(data) > MAX_FILE
                or _mutable_inputs.in_tool_folder(name) or _mutation.GENERATED.search(data[:2000])):
            continue
        text = data.decode("utf-8", "replace").splitlines()
        sources[name] = _telling(text, suffix)
        for number, line in enumerate(text, 1):
            if (definition := DEFINITIONS.get(family(suffix))) and (match := definition.match(line)):
                function = next(group for group in match.groups() if group)
                if len(function) > 5 and not function.startswith("_") and function.lower() not in SHARED:
                    named.setdefault((family(suffix), function.replace("_", "").lower()), []).append(
                        (name, number, _body(text, number)))
    index: dict[str, list[tuple[str, int]]] = {}
    for name, lines in sources.items():
        for at, block in _windows(lines):
            index.setdefault(block, []).append((name, at))
    told: set[tuple[str, int]] = set()
    for file in files:
        lines, added, end = sources.get(file.path, []), set(file.added), 0
        for at, block in _windows(lines):
            if at < end or not all(number in added for number, _ in lines[at:at + WINDOW]):
                continue
            other = next((place for place in index[block] if place[0] != file.path or abs(place[1] - at) >= WINDOW), None)
            if other is None or (file.path, at) in told:
                continue
            size = WINDOW
            theirs = sources[other[0]]
            while (at + size < len(lines) and other[1] + size < len(theirs) and lines[at + size][1] == theirs[other[1] + size][1]
                   and lines[at + size][0] in added):
                size += 1
            end = at + size
            told.update((other[0], other[1] + step) for step in range(size))
            yield Finding("repeats", file.path, lines[at][0], f"lines {lines[at][0]}-{lines[end - 1][0]} match "
                          f"{other[0]}:{theirs[other[1]][0]}-{theirs[other[1] + size - 1][0]}")
    for places in named.values():
        for file in files:
            for _, number, body in (place for place in places if place[0] == file.path and place[1] in file.added):
                other = next((place for place in places if place[0] != file.path and _alike(body, place[2])), None)
                if other:
                    yield Finding("repeats", file.path, number, f"{file.line(number).strip()[:80]} is also defined in {other[0]}:{other[1]}")


def _toml_names(text: str, *tables: str) -> set[str]:
    try:
        document = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError):
        return set()
    names: set[str] = set()
    for table in tables:
        found: Any = document
        for part in table.split("."):
            found = found.get(part) if isinstance(found, dict) else None
        if isinstance(found, dict) and all(isinstance(value, list) for value in found.values()):
            found = [item for value in found.values() for item in value]
        names.update(map(str, found if isinstance(found, (dict, list)) else ()))
    return {match[0] for name in names if (match := re.match(r"[\w.@/-]+", name))} - {"python"}


def _dependencies(path: str, text: str) -> set[str]:
    """The packages a manifest names itself, without versions."""
    name = PurePosixPath(path).name
    if name in ("package.json", "composer.json"):
        try:
            document = json.loads(text)
        except (json.JSONDecodeError, RecursionError):
            return set()
        tables = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "require", "require-dev")
        return {key for table in tables if isinstance(document, dict) and isinstance(document.get(table), dict) for key in document[table]}
    if name == "pyproject.toml":
        return _toml_names(text, "project.dependencies", "project.optional-dependencies", "dependency-groups", "tool.poetry.dependencies",
                           "tool.poetry.group.dev.dependencies")
    if name == "Cargo.toml":
        return _toml_names(text, "dependencies", "dev-dependencies", "build-dependencies", "workspace.dependencies")
    pattern = {"go.mod": r"^\s*(?:require\s+)?([\w.-]+\.[\w-]+/[\w./-]+)\s+v\d", "Gemfile": r"^\s*gem\s+[\"']([\w-]+)"}.get(
        name, r"^([A-Za-z][\w.-]*)" if re.fullmatch(r"requirements[\w.-]*\.(?:txt|in)", name) else None)
    return set(re.findall(pattern, text, re.MULTILINE)) if pattern else set()


def _new_packages(files: list[Changed]) -> Iterator[Finding]:
    for file in files:
        now = "\n".join(file.lines)
        new = _dependencies(file.path, now) - _dependencies(file.path, file.before) if file.status != "D" else set()
        for name in sorted(new) if file.before or len(new) <= 5 else ():
            line = next((number for number in file.added if name in file.line(number)), None)
            yield Finding("dependency", file.path, line, name)


def judge(files: list[Changed], present: dict[str, bytes]) -> list[Finding]:
    """Every lead in the change, most telling kinds first."""
    found = [*_stray(files, set(present)), *_new_packages(files)]
    for file in files:
        if file.code and not GENERATED.search(file.path):
            found += [*_comments(file), *_dead(file), *_debug(file), *_fakes(file), *_swallowed(file)]
    found += _repeats([file for file in files if file.code and not file.test and not GENERATED.search(file.path)], present)
    order = list(KINDS)
    unique = {(item.kind, item.path, item.line): item for item in reversed(found)}
    return sorted(unique.values(), key=lambda item: (order.index(item.kind), item.path, item.line or 0))


def base_commit(root: Path, name: str | None, head: str = "HEAD") -> str:
    """Where the change starts: the merge base with `name` or the default branch, else the last commit."""
    wanted = name or _mutation._first_ref(root, _provenance.DEFAULT_REFS)
    if name and _provenance.commit_id(root, name) is None:
        raise ValueError(f"{name} names no commit here.")
    if wanted is None or _provenance.commit_id(root, head) is None:
        return _provenance.commit_id(root, head) or empty_tree(root)
    return (_provenance.git(root, "merge-base", wanted, head, check=False) or "").strip() or _provenance.commit_id(root, wanted) or head


def empty_tree(root: Path) -> str:
    """The tree that holds nothing, so that a comparison with it shows every file as new."""
    return (_provenance.git_bytes(root, "hash-object", "-t", "tree", "--stdin", data=b"") or b"").decode().strip()


def changed_files(root: Path, base: str, head: str | None) -> tuple[list[Changed], dict[str, bytes], list[str]]:
    """The change from `base` to `head`, or to the files on disk, with every file as it stands there."""
    present = _change_snapshot.read(root, head)
    if head is None:
        changes = _integrity.collect_changes(root, base, every_file=True, max_file_bytes=MAX_FILE)
    else:
        diff = _provenance.git(root, "-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--unified=1",
                               "--find-renames", "--src-prefix=a/", "--dst-prefix=b/", base, head, "--")
        changes = _integrity.parse_diff(diff or "")
    files = []
    for change in changes:
        if change.gitlink:
            continue
        before = b"" if change.status == "A" else _provenance.git_bytes(root, "show", f"{base}:{change.old_path or change.path}",
                                                                        check=False) or b""
        now = present.files.get(change.path, b"") if change.status != "D" else b""
        readable = len(now) <= MAX_FILE and b"\0" not in now[:8000]
        files.append(Changed(change.path, change.status, now.decode("utf-8", "replace").splitlines() if readable else [],
                             [number for hunk in change.hunks for number, _ in hunk.added] if readable else [],
                             [text for hunk in change.hunks for _, text in hunk.removed], before.decode("utf-8", "replace")))
    return files, present.files, present.gaps


def scan(root: Path, base: str | None = None, head: str | None = None, *, whole: bool = False) -> dict[str, Any]:
    start = empty_tree(root) if whole else base_commit(root, base, head or "HEAD")
    files, present, gaps = changed_files(root, start, head)
    findings = judge(files, present)
    return {"success": True, "base": start, "head": head and _provenance.commit_id(root, head), "files": len(files),
            "added": sum(len(file.added) for file in files), "removed": sum(len(file.removed) for file in files),
            "counts": dict(Counter(item.kind for item in findings)), "findings": [item.as_dict() for item in findings[:SHOWN]],
            "more": max(0, len(findings) - SHOWN), "gaps": gaps[:5]}


def _text(report: dict[str, Any]) -> list[str]:
    if not report["success"]:
        return [report["error"]]
    lines = [f"{report['files']} files changed since {report['base'][:12]}, +{report['added']} -{report['removed']}"]
    for kind, meaning in KINDS.items():
        if found := [item for item in report["findings"] if item["kind"] == kind]:
            lines += ["", f"{meaning} ({report['counts'][kind]})",
                      *(f"  {item['path']}{':' + str(item['line']) if item['line'] else ''}  {item['text']}" for item in found)]
    if len(lines) == 1:
        lines.append("Nothing left behind that these rules can see.")
    return lines + ([f"{report['more']} more not shown."] if report["more"] else [])


def run(args: argparse.Namespace) -> int:
    try:
        root = _provenance.repo_root(Path(args.target_dir).resolve())
        report = scan(root, args.base, args.head, whole=args.all)
    except (OSError, ValueError, _integrity.IntegrityError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=_text)
    return _output.print_json(report, text=_text)
