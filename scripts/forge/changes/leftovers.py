"""Find what a change leaves behind that nobody asked for.

Comments that talk to the chat or say what the code already says, commented-out code, debug output, stand-ins for real work,
errors hidden without a word, stray files, functions nothing calls, copied code and new dependencies. Each finding is a lead to
judge, never a verdict, so nothing here blocks.
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cached_property
import json
from operator import attrgetter
import os
from pathlib import Path, PurePosixPath
import re
import textwrap
import tomllib
from typing import Any

from ..checks import mutable_inputs as _mutable_inputs
from ..core import git_files as _git_files
from ..core import output as _output
from ..core import recognize_tests as _recognize_tests
from ..core import wording as _wording
from ..testing import changed_sources as _changed_sources
from . import change_snapshot as _change_snapshot
from . import git_listing as _git_listing
from . import integrity as _integrity
from . import provenance as _provenance

MAX_LINE = 2000  # Characters past which a line is data or built code, which no rule reads.
SHOWN = 80
KINDS = {
    "placeholder": "Stand-ins for real work: finish them, or tell the user",
    "swallowed-error": "Errors hidden without a word: handle them, or say why it is safe",
    "debug": "Debug output",
    "dead-code": "Commented-out code: delete it, Git keeps it",
    "unused": "Functions nothing here calls: delete them, or put them to use",
    "chat-note": "Comments about the change or the chat: say what the code needs, or delete them",
    "restates": "Comments that say what the next line says",
    "repeats": "Code that exists elsewhere: reuse it",
    "stray-file": "Files nobody asked for",
    "dependency": "New dependencies: look each one up in its registry, since agents make names up, and name it in the summary",
}

HASH = frozenset({".py", ".pyi", ".rb", ".sh", ".bash", ".zsh", ".ex", ".exs"})
STYLES = frozenset({".css", ".scss", ".less"})
SLASH = (_integrity.CODE_SUFFIXES - HASH - {".lua", ".clj", ".erl"}) | STYLES
PYTHON = frozenset({".py", ".pyi"})
GENERATED = re.compile(r"(?:^|/)(?:dist|build|vendor|third_party|generated|__generated__|migrations|out|\.next)/|\.min\.\w+$|\.snap$"
                       r"|\.(?:g|pb|gen)\.\w+$|_pb2(?:_grpc)?\.pyi?$|(?:^|/)(?:package-lock\.json|pnpm-lock\.yaml|yarn\.lock|.*\.lock)$")

# What a file's strings and comments hold, so that a rule about code never reads them: `note` is a comment, `long` a string whose lines
# are not code either, and any other match keeps its quotes.
_LONG = r"(?P<long>(?:\b[rbfuRBFU]{1,2})?(?P<mark>\"\"\"|''')(?:\\.|(?!(?P=mark)).)*+(?P=mark))"
_DOUBLE, _SINGLE = r'"(?:\\.|[^"\\\n])*+"', r"'(?:\\.|[^'\\\n])*+'"
_SLASHED = r"(?P<note>(?<![:\\])//[^\n]*|(?<!\\)/\*(?:[^*]|\*(?!/))*+(?:\*/|\Z))"
_TICKED = r"(?P<long>`(?:\\.|[^`\\])*+`)"
_PATTERN = r"(?:(?<=[(,=:\[!&|?{};])|(?<=return))\s*/(?![/*>])(?:\\.|\[(?:\\.|[^\]\\\n])*+\]|[^/\\\[\n])++/"  # A regular expression.
LEXERS = {name: re.compile("|".join(tokens), re.DOTALL) for name, tokens in {
    "python": (r"(?P<note>#[^\n]*)", _LONG, _DOUBLE, _SINGLE), "shell": (r"(?P<note>(?<!\S)#(?!\{)[^\n]*)", _LONG, _DOUBLE, _SINGLE),
    "script": (_SLASHED, _TICKED, _PATTERN, _DOUBLE, _SINGLE), "go": (_SLASHED, _TICKED, _DOUBLE, r"'(?:\\[^\n']{1,10}|[^'\\\n])'"),
    # One character stands between single quotes, and `'a` alone names a lifetime in Rust.
    "slash": (_SLASHED, _LONG, _DOUBLE, r"'(?:\\[^\n']{1,10}|[^'\\\n])'")}.items()}
SCRIPTS = _integrity.JS_SUFFIXES | STYLES | {".php", ".dart", ".groovy"}

LEGAL = re.compile(r"\bcopyright\b|\bSPDX-|\blicen[cs]ed? under\b|\bpublic licen[cs]e\b|\bpermission is hereby granted\b|\ball rights reserved\b", re.IGNORECASE)
# Comments that speak to a tool, not to a reader.
DIRECTIVE = re.compile(r"^(?:noqa|nosec|(?:type|fmt|isort|ruff|flake8|pylint|mypy|pyright|yapf|encoding|coding|go|shellcheck|rubocop|swiftlint|ktlint|vim?|ex)\s?[:=]"
                       r"|pragma\b|eslint|prettier-|@?ts-|tslint|js[hl]int|jscs|globals? \w|istanbul|[cv]8 |webpack|biome-|deno-|nolint|\+build|clang-format|frozen_string|-\*-"
                       r"|@(?:flow|jsx|vite|license|preserve)|(?:end)?region\b|[@#] ?source(?:MappingURL|URL))", re.IGNORECASE)

# What a comment says about the edit itself, which means nothing to someone who reads the file later.
CHAT = re.compile(
    r"\bas (?:you|the user|the review(?:er)?|we) (?:\w+ )?(?:requested|asked|instructed|suggested|discussed|agreed)\b"
    r"|\bas (?:requested|instructed|suggested|discussed|asked)(?=,| (?:by (?:you|the (?:user|reviewer))|in (?:the |our )?(?:review|chat|issue|ticket|PR))\b)"
    r"|\b(?:per|based on|following|according to|from) (?:your|the user'?s?|user|the review(?:er)?'?s?|review(?:er)?|PR|code review) "
    r"(?:requests?|feedback|instructions?|comments?|suggestions?)\b"
    r"|\b(?:because|since) (?:you|the user) (?:asked|wanted|requested|said)\b"
    r"|\b(?:address(?:es|ed|ing)?|fix(?:es|ed)?) (?:the )?(?:review(?:er)?|PR|code review|feedback) (?:comment|feedback|note|finding)s?\b"
    r"|\bin this (?:change|PR|pull request|commit|refactor(?:ing)?)\b|\b(?:before|after|prior to) this (?:change|refactor(?:ing)?|fix|PR|commit)\b"
    r"|\b(?:the|this) (?:old|previous|original) (?:(?:code|implementation|approach|logic|behaviou?r) (?:is|has)|(?:code|implementation|approach|version|logic|behaviou?r) "
    r"(?:was|did|used|had|would))\b"
    r"|\binstead of the (?:old|previous|original) (?:code|implementation|approach|version|logic|one)\b", re.IGNORECASE)
# The same as a comment's first words; further on they only continue a sentence.
CHAT_OPENS = re.compile(
    r"^as (?:requested|instructed|discussed)\b(?! (?:below|above|in (?:section|rfc|the (?:docs|documentation|spec))))"
    r"|^(?-i:Added|Removed|Moved|Renamed|Refactored|Replaced|Fixed|Updated|Changed|Simplified|Switched|Modified|Improved|Extracted):"
    r"|^(?:added|removed|moved|renamed|refactored|replaced|fixed|updated|changed|simplified|switched|modified|improved|extracted) "
    r"(?:to|the|this|a|an|for|because|so|here|in favou?r of|with|out of|(?<!simplified )(?<!modified )(?<!extracted )from)\b(?!.*\b(?:in|since) (?:v|version )?\d)"
    r"|^now (?:uses|using|handles|supports|returns|includes|calls|works|with)\b"
    r"|^(?:new|improved|enhanced|optimi[sz]ed|better|fixed|corrected|updated|simplified) (?:implementation|approach|version|logic|code)\b"
    r"|^(?-i:NEW|CHANGED|UPDATED|FIXED|ADDED|MODIFIED|REMOVED)(?=\s*(?::(?!:)|!)|\s+-|$)"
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
# Declarations whose plain comment is their documentation, which repeats the name on purpose.
DOCUMENTED = {".go": re.compile(r"\s*(?:func|type|const|var|package)\b|\s+[A-Z]\w*\s+[^=:({]*$"), ".rb": re.compile(r"\s*(?:def|class|module|attr_\w+|alias\w*)\b")}

# A row of data or a group of imports, whose comment is a heading.
LISTED = re.compile(r"\s*(?:[(\[{\"'`]|import\b|from\b|export\s*[{*]|(?:pub )?use\b|#include\b)")

_DATA = r"(?:data|implementation|users?|orders?|products?|items?|customers?|records?)"
FAKE = re.compile(
    r"\bin (?:a |the |an )?(?:real|actual|real-world|production|proper|full) (?:app|application|implementation|system|scenario|environment|"
    r"project|code|version|setup|deployment)(?=,| (?:this|you|we|it|would|should)\b)|\bin production,? (?:this|you|we|use|it)\b"
    r"|\b(?:rest of (?:the|your)|existing|remaining) (?:code|logic|implementation|functions?|methods?) (?:here|goes here|remains?|stays?|unchanged|as before)\b"
    r"|\byour (?:code|logic|implementation|api key) (?:goes )?here\b|\b(?:temporary|quick|dirty) (?:fix|hack|workaround|solution)\b"
    r"|\bsimplified (?:version|implementation|for (?:now|this|demo))\b|\bjust a placeholder\b|\bplaceholder (?:implementation|data|logic|function)\b"
    r"|\bsimulat(?:e|es|ed|ing) (?:an? |the )?(?:api|network|async|delay|response|request|call|processing|loading|latency)\b"
    r"|\bnot (?:been )?implemented yet\b|\bnot yet (?:been )?implemented\b|\b(?:actual|real) implementation (?:would|will|goes|should)\b"
    r"|\bthis should be replaced\b|\breplace (?:this )?with (?:your|the|an?) (?:actual|real|own)\b", re.IGNORECASE)
FAKE_OPENS = re.compile(
    rf"^\W*(?:\.\.\.|\u2026)\s*(?:rest|existing|remaining|other|more)\b|^(?:[\w-]+ ){{0,3}}(?:(?:mock|mocked|dummy|fake|hard-?coded) (?:{_DATA}|responses?|values?|results?|api)|sample {_DATA})\b"
    r"|^(?:\w+:? ){0,2}placeholder (?:until|values?|for (?:now|the (?:real|actual|final|eventual)))\b|^(?:\w+:? )?implement (?:this|me|later|(?:the )?(?:actual|real) \w+)\W*$"
    r"|^(?:(?:this|the) (?:\w+ )?(?:is )?)?not implemented\W*$|^(?:\w+ )?(?:(?:this|it|here|we|you) )?would (?:normally|typically|usually|actually) "
    r"(?:be|call|use|fetch|send|query|come)\b", re.IGNORECASE)
# Notes of work left open. Every project has them, so they only count where a change adds them, unless they name a stand-in too.
UNDONE = re.compile(r"\b(?-i:TODO|FIXME)\b|\bfor now\b", re.IGNORECASE)
MAKESHIFT = re.compile(r"\b(?:return\w*|mock\w*|stub\w*|fake\w*|dummy|hard-?cod\w*|placeholder|static|pretend\w*|simulat\w*|in-memory)\b[^.!?]*\bfor now\b"
                       r"|\bfor now\b[^.!?]*\b(?:return\w*|mock\w*|stub\w*|fake\w*|dummy|hard-?cod\w*|placeholder|static|pretend\w*|simulat\w*|in-memory)\b", re.IGNORECASE)
FAKE_SECRET = re.compile(
    r"""["'](?:your[-_](?:super[-_]?)?(?:secret|api|jwt|token|password)[\w-]*|(?-i:your(?:api|jwt|secret|token)\w*)|your (?:\w+ ){1,3}here|(?-i:YOUR [A-Z ]+)"""
    r"""|change[-_ ]?me(?![a-z])[\w-]*|super[-_ ]?secret[\w-]*|(?:dev|default|fallback)[-_]?(?:jwt[-_]?)?secret[\w-]*"""
    r"""|my[-_]?(?:jwt[-_]?)?secret[-_]?(?:key|token)[\w-]*|password123|secret123)["']""", re.IGNORECASE)
# What a field shows before someone types is meant to look like a stand-in.
HINT = re.compile(r"\b(?:placeholder|label|title|hint|help\w*|metavar|example\w*|description|aria-label|alt)[\"']?\s*[=:]\s*\{?\s*$", re.IGNORECASE)
LOREM = re.compile(r"\blorem ipsum\b(?!\.\w)", re.IGNORECASE)
# Made-up data, by the name it is given: a list or a record of literals, or one that opens here.
ASSIGNED = re.compile(r"^\s*(?:(?:export|const|let|var|val|final|static|private|public|internal|readonly)\s+)*(?:[\w<>\[\],.]+\s+)?\$?(?P<name>\w+)\s*(?::[^=]+)?:?=\s*"
                      r"(?:[\[{(]|(?:List|Map|Set|Arrays)\.\w+\(|(?:list|map|array|set)Of\(|new\s+\w*(?:List|Map|\[)[^{]*\{?)(?=\s*$|[^\"'`]*[\"'`\d])")
INVENTED = re.compile(rf"(?:^|_)(?:mock|fake|dummy)(?:_\w|[A-Z])|(?:^|_)(?:MOCK|FAKE|DUMMY)_|[a-z](?:Mock|Fake|Dummy)[A-Z]|(?:^|_)(?i:sample_?{_DATA})$")
PRETEND = re.compile(r"(?:^|/)(?:_*(?:mocks?|fixtures?|fakes?|stubs?)_*|examples?|demos?|samples?|docs|playground|sandbox|testing|test_?utils?|test_?data)/", re.IGNORECASE)

MEASURED = re.compile(r"(?:^|/)bench(?:marks?|es)?/")  # Code that times failures passes over them on purpose.
BREAKPOINT = re.compile(r"^\s*debugger;?\s*$|\bbreakpoint\(\)|\b(?:i?pdb|pudb)\.set_trace\(|\bbinding\.pry\b|^\s*byebug\s*$|\bvar_dump\(|(?P<macro>\bdbg!\()")
PRINTED = re.compile(r"\b(?:console\.(?:log|debug|dir|table)|print|println!?|Println|printf|Printf|puts|echo|NSLog)\s*\(?\s*f?[\"'`]"
                     r"(?!\[DEBUG\])[\s>*=#!-]*(?:(?:here|debug|got here|xxx+|asdf|reached)\b|(?P<sample>foo|test(?:ing)?)[\s\d!.]*[\"'`])", re.IGNORECASE)
LOGGED = {".js": re.compile(r"\bconsole\.(?:log|debug|dir|table)\("), ".py": re.compile(r"(?<![\w.])print\(")}
# A server that says where it answers does so on purpose.
STARTED = re.compile(r"\b(?:listening|running|serving|started|ready)\b", re.IGNORECASE)
# Programs that print on purpose.
SPEAKS = re.compile(r"(?:^|/)(?:scripts?|bin|tools?|cli|examples?|demos?|benchmarks?|docs)/|(?:^|/)(?:cli|main|manage|setup|__main__|gulpfile|"
                    r"[\w.-]*(?:script|seed|build|config|bench|logger|logging))[\w.-]*\.\w+$", re.IGNORECASE)
PROGRAM = re.compile(r"\A#!|__name__ == [\"']__main__|\b(?:argparse|import click|import typer|process\.argv|commander|yargs)\b")

# A narrow exception passed over is a choice; a broad one hides the next bug too.
EXCEPT = re.compile(r"^\s*except(?:\s*\(?[\w., ]*\b(?:Base)?Exception\b[^#:]*)?:\s*(?:(?P<inline>pass|\.\.\.|continue|return(?: None)?)\s*)?$")
QUIET = re.compile(r"^\s*(?:pass|\.\.\.|continue|return(?: (?:None|\[\]|\{\}|\"\"|''))?)\s*$")
RESCUE = re.compile(r"^\s*rescue(?:\s+(?:StandardError|Exception))?(?:\s*=>\s*\w+)?\s*$")
CATCH = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*(?:\{\s*(?P<closed>\})?\s*)?$|\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}")
CATCH_CALL = re.compile(r"\.catch\(\s*(?:\(\s*\w*\s*\)|\w+)\s*=>\s*(?:\{\s*\}|null|undefined)\s*\)|\.catch\(\s*(?:noop|_\.noop)\s*\)")

# A method that only raises is there for others to fill in when its words or the name of its class say so.
MEANT = re.compile(r"\bsub-?class(?:es|ed|ing)?\b|\b(?:child|derived|concrete) class|\boverrid\w+|\babstract\w*|\b(?:an?|this|common) interface\b|@overload\b"
                   r"|\b(?:must|should|needs? to) (?:be )?implement|\bimplementors?\b|\bimplementations? (?:must|should|may)\b", re.IGNORECASE)
BASE = re.compile(r"Base|Abstract|Interface|Protocol|Mixin|Null|Stub|Fake|Mock|\(ABC\b")
CLASS = re.compile(r"^\s*(?:(?:export|default|public|private|protected|internal|static|final|sealed|open|abstract|partial)\s+)*class\s+(\w+)")
EXTENDS = re.compile(r"^\s*(?:(?:export|default|public|private|protected|internal|static|final|sealed|open|abstract|partial)\s+)*class\s+\w+\s*"
                     r"(?:\(([^)]*)\)|(?:<[^{>]*>)?\s*(?:<|extends|implements|:)\s*([^{\n]*))", re.MULTILINE)

CODE_LINE = re.compile(r"[;{}]\s*$|=>\s*[\w({\[]|^\s*(?:const|let|var|return|import|export|await|if|for|while|switch|func|fn|def|class|"
                       r"public|private|static)\b.*[;({})]\s*$|^\s*[\w.$\[\]]+\s*(?:=|\+=|:=)\s*\S+.*[;)\]}\"'\w]$|^\s*[\w.$]+\([^)]*\);?\s*$")
JSX = re.compile(r"\{/\*\s*</?[A-Za-z]")
SAMPLE_OUTPUT = re.compile(r"(?:Unordered o|O)utput:")  # Go checks what an example prints against such a comment.

KNOWN_NOTES = frozenset("readme changelog changes contributing license licence notice security support code_of_conduct agents claude gemini "
                        "governance maintainers authors history news todo roadmap architecture design install installation upgrading "
                        "migration skill index requirements".split())
NOTE = re.compile(r"(?:^|[_\- ])(?:summary|report|notes?|implementation|changes|walkthrough|findings|analysis|progress|status|checklist|"
                  r"completed?|verification|results|refactor(?:ing)?|fix(?:es)?|plan|quick_?start|before_?after|testing)(?:$|[_\- ])", re.IGNORECASE)
JUNK = re.compile(r"\.(?:bak|(?<!Cargo\.toml\.)orig|rej|tmp|temp|swp|log|pid)$|~$|(?:^|/)(?:\.DS_Store|Thumbs\.db|nohup\.out|Untitled[^/]*)$| copy(?: \d+)?\.\w+$",
                  re.IGNORECASE)
# The words in `plain` also name real variants of a file, so there the two must share lines.
VERSIONED = re.compile(r"^(?P<stem>.+?)[-_. ](?:old|new|backup|bak|copy|final|fixed|improved|enhanced|refactored|updated|optimi[sz]ed|"
                       r"(?P<plain>simple|simplified|clean|v\d+|\d))(?P<suffix>(?:\.\w+)+)$", re.IGNORECASE)
SCRATCH = re.compile(r"^(?:debug|tmp|temp|scratch|try|check|verify|repro|quick)[-_]\w[\w-]*\.(?:py|js|mjs|cjs|ts|sh|rb|php|go)$", re.IGNORECASE)
LOOSE_TEST = re.compile(r"^test[-_][\w-]+\.(?:py|js|mjs|cjs|ts|sh)$", re.IGNORECASE)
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
# Functions that only their own file can reach by the way they are written; exported and public ones may have callers elsewhere.
PRIVATE = {
    ".py": re.compile(r"(?:async )?def (_[a-z]\w*)\("),
    ".js": re.compile(r"[ \t]*(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*[(<]"
                      r"|[ \t]*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?(?:function\b|(?:\([^)]*\)\s*(?::[^=]+)?|[\w$]+\s*)=>)"),
}
CONTINUED = re.compile(r"(?:[=(,:?&|+\[@]|=>|\b(?:return|new|default|await))$")  # A line whose statement goes on, so the next one declares nothing.
# Names a framework or a convention gives to one function per file.
SHARED = frozenset("""action command config default delete destroy down downgrade error execute generate_metadata generatemetadata
    generatestaticparams getserversideprops getstaticpaths getstaticprops handle handler headers layout links loader loading main meta
    middleware options patch process register render route setup shouldrevalidate start teardown upgrade validate""".split())
# One source built for several module systems.
BUILDS = re.compile(r"(?:^|(?<=[/._-]))(?:lib|dist|build)?[-_.]?(?:cjs|mjs|esm\d*|es\d*|esnext|umd|iife|commonjs)(?=[/._-]|$)|\.[cm]?js$", re.IGNORECASE)
WINDOW = 6  # Lines that say something, in a row, before a copy counts; a project read whole has many short ones, so there it takes more.
WHOLE_WINDOW = 10
WINDOW_CHARACTERS = 160
IMPORT = re.compile(r"^(?:import|from|export \* from|use|using|require|#include|package|@import)\b|^\}? from ['\"]")


@dataclass(frozen=True)
class Finding:
    kind: str
    path: str
    line: int | None
    text: str

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "path": self.path, "line": self.line, "text": _wording.brief(self.text, 200)}


@dataclass(frozen=True)
class Note:
    """The comment on one line: what it says, whether it fills the line, starts a sentence, and is documentation."""
    text: str
    whole: bool
    opens: bool
    documents: bool


@dataclass
class Changed:
    """One changed file: its lines now, which of them are new, what it said before, and why no rule reads it, if none does."""
    path: str
    status: str
    lines: list[str]
    added: list[int]
    removed: list[str]
    before: str
    unread: str | None = None

    def __post_init__(self) -> None:
        self.suffix = PurePosixPath(self.path).suffix.lower()
        self.test = _recognize_tests.is_test_path(self.path)
        self.code = self.suffix in HASH or self.suffix in SLASH
        self.awaits: dict[int, bool] = {}

    def line(self, number: int) -> str:
        text = self.lines[number - 1] if 0 < number <= len(self.lines) else ""
        return text if len(text) <= MAX_LINE else ""

    @cached_property
    def _lexed(self) -> tuple[list[str], dict[int, Note], set[int]]:
        return _lex([self.line(number) for number in range(1, len(self.lines) + 1)], self.suffix)

    def bare(self, number: int) -> str:
        """The line without its comments and what its strings hold, at the same columns."""
        return self._lexed[0][number - 1] if 0 < number <= len(self.lines) else ""

    def note(self, number: int) -> Note | None:
        return self._lexed[1].get(number)

    @cached_property
    def shipped(self) -> int:
        """The lines before the tests that a Rust file holds itself."""
        return _shipped(self.lines) if self.suffix == ".rs" else len(self.lines)

    def quoted(self, number: int) -> bool:
        """Whether the line is part of a string that spans lines, such as a docstring."""
        return number in self._lexed[2]

    @cached_property
    def legal(self) -> set[int]:
        """The lines of the comments that are a licence or say whose work the file is."""
        found, block = set(), []
        for number in range(1, len(self.lines) + 2):
            if (note := self.note(number)) and note.whole:
                block.append(note.text)
                continue
            if any(map(LEGAL.search, block)):
                found.update(range(number - len(block), number))
            block = []
        return found

    @cached_property
    def holders(self) -> list[int]:
        """For each line of code the nearest one above it that stands further left, or 0: the method of a statement, the class of a method.
        A closing bracket belongs to the line that opened it."""
        found, above = [0] * (len(self.lines) + 1), [(-1, 0)]
        for number, text in enumerate(self._lexed[0], 1):
            if text.strip():
                depth, closes = len(text) - len(text.lstrip()), text.lstrip()[0] in ")]}"
                while above[-1][0] >= depth + closes:
                    above.pop()
                found[number] = above[-1][1]
                if not closes:
                    above.append((depth, number))
        return found


def family(suffix: str) -> str:
    return ".js" if suffix in _integrity.JS_SUFFIXES else ".py" if suffix in PYTHON else suffix


def _shipped(lines: list[str]) -> int:
    return next((number for number, text in enumerate(lines) if text.startswith("#[cfg(test)]")
                 and any(re.match(r"(?:pub(?:\([^)]*\))? )?mod\b", below) for below in lines[number + 1:number + 4])), len(lines))


def _lex(lines: list[str], suffix: str) -> tuple[list[str], dict[int, Note], set[int]]:
    """Each line's bare code, the comment on it, and the lines inside long strings."""
    text, parts, held_notes, quoted = "\n".join(lines), [], [], set()
    at, number = 0, 1
    kind = "python" if suffix in PYTHON else "shell" if suffix in HASH else "script" if suffix in SCRIPTS else "go" if suffix == ".go" else "slash"
    for token in LEXERS[kind].finditer(text):
        number += text.count("\n", at, token.start())
        held = token[0]
        blank = re.sub(r"[^\n]", " ", held) if "\n" in held else " " * len(held)
        parts += [text[at:token.start()], blank if token.lastgroup else held[0] + blank[1:-1] + held[-1]]
        if token.lastgroup == "note":
            held_notes.append((number, held))
        elif token.lastgroup == "long":
            quoted.update(range(number, number + held.count("\n") + 1))
        at = token.end()
        number += held.count("\n")
    bare = ("".join(parts) + text[at:]).split("\n")
    notes: dict[int, Note] = {}
    for start, held in held_notes:
        if start == 1 and held.startswith("#!"):
            continue
        for number, piece in enumerate(held.split("\n"), start):
            said, before = piece.strip().lstrip("#/*!").rstrip("*/").strip(), notes.get(number - 1)
            whole = not bare[number - 1].strip(" \t{}")
            opens = not whole or before is None or not before.whole or not before.text or before.text[-1] in ".!?:"
            notes[number] = Note(said, whole, opens, held.startswith(("/**", "///", "//!")))
    return bare, notes, quoted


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


FILLER_STEMS = frozenset().union(*map(_words, FILLER))
FORM_STEMS = FILLER_STEMS.union(*map(_words, FORMS))


def _restates(comment: str, code: str, alone: bool) -> bool:
    """Whether a comment only repeats the code under it. A bare name, or a verb the code lacks, repeats a single statement but heads
    several, so then the code must stand `alone`."""
    if REASON.search(comment) or not 2 <= len(comment.split()) <= 9 or comment.endswith("..."):
        return False
    words, used = _words(comment), _words(code)
    named = not re.search(r"\b(?:is|are)\b", comment) and not _words(comment.split()[0]) <= FORM_STEMS - FILLER_STEMS
    return bool(words - FORM_STEMS) and len(words - FILLER_STEMS - used) + named <= alone and words - FORM_STEMS <= used


def _alone(file: Changed, number: int) -> bool:
    """Whether the statement on this line is all that a comment above it speaks of: no block, no empty holder, and nothing right below."""
    text = file.bare(number).rstrip()
    if text.endswith(("{", ":")) or re.search(r"(?:\{\s*\}|\[\s*\]|\w\(\))\s*;?$", text) and "=" in text:
        return False
    depth = len(text) - len(text.lstrip())
    for at in range(number + 1, min(len(file.lines), number + 30) + 1):
        below = file.bare(at)
        if not below.strip():
            return True
        if len(below) - len(below.lstrip()) <= depth and not re.match(r"\s*[)\]}]", below):
            return len(below) - len(below.lstrip()) < depth
    return True


def _comments(file: Changed, whole: bool) -> Iterator[Finding]:
    for number in file.added:
        if (note := file.note(number)) is None or not note.text:
            continue
        said, below = note.text, file.line(number + 1)
        if CHAT.search(said) or note.opens and CHAT_OPENS.search(said):
            kind = "chat-note"
        elif not file.test and number <= file.shipped and (FAKE.search(said) or note.opens and FAKE_OPENS.search(said) or (MAKESHIFT if whole else UNDONE).search(said)):
            kind = "placeholder"
        elif (note.whole and not note.documents and not file.line(number).strip().startswith("/*") and below.strip()
              and not any((near := file.note(at)) and near.whole for at in (number - 1, number + 1))
              and _restates(said, below, _alone(file, number + 1)) and not LISTED.match(below)
              and not ((declared := DOCUMENTED.get(file.suffix)) and (declared.match(below) or below.split()[0] == said.split()[0]))):
            kind = "restates"
        else:
            continue
        if number not in file.legal and not LEGAL.search(said):
            yield Finding(kind, file.path, number, said)


def _blocks(file: Changed) -> Iterator[tuple[int, list[str]]]:
    """Runs of new lines that are comments and nothing else, without documentation blocks and words for tools."""
    run: list[str] = []
    start = previous = 0
    mark = "#" if file.suffix in HASH else "//"
    for number in [*file.added, 0]:
        note = file.note(number)
        plain = (note is not None and note.whole and not note.documents and file.line(number).lstrip().startswith(mark)
                 and not DIRECTIVE.search(note.text))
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
        declared = DOCUMENTED.get(file.suffix)
        if declared and declared.match(file.line(start + len(block))) or kept and SAMPLE_OUTPUT.match(kept[0]):
            continue
        if any(removed[text] for text in lines):
            yield Finding("dead-code", file.path, start, kept[0])
        elif len(kept) < 2:
            continue
        elif file.suffix in PYTHON:
            if any(re.search(r"[(=\[:]", text) for text in kept) and _parses(block):
                yield Finding("dead-code", file.path, start, kept[0])
        elif sum(bool(CODE_LINE.search(text)) and (file.suffix == ".go" or ":=" not in text) for text in kept) * 10 >= len(kept) * 7:
            yield Finding("dead-code", file.path, start, kept[0])
    if file.suffix in _integrity.JS_SUFFIXES:
        for number in file.added:
            if JSX.search(file.line(number)):
                yield Finding("dead-code", file.path, number, file.line(number))


def _debug(file: Changed, whole: bool) -> Iterator[Finding]:
    logged = LOGGED.get(family(file.suffix))
    # A first print in a file that never spoke is a trace someone forgot; a program or a script may print, and a project read whole has no first.
    silent = bool(logged) and not (whole or file.test or logged.search(file.before) or SPEAKS.search(file.path) or PROGRAM.search("\n".join(file.lines)))
    for number in file.added:
        text, bare = file.line(number), file.bare(number)
        # Rust's guide allows `dbg!` in tests, and there `test` and `foo` are data.
        trying = file.test or number > file.shipped or PRETEND.search(file.path)
        if ((match := BREAKPOINT.search(bare)) and not (match["macro"] and trying)
                or (match := PRINTED.search(text)) and bare[match.start()].strip() and not (match["sample"] and trying)
                or silent and logged.search(bare) and not STARTED.search(text)):
            yield Finding("debug", file.path, number, text)


def _extended(texts: dict[str, bytes]) -> set[str]:
    """The names of the classes that another class here builds on."""
    return {name for path, data in texts.items() if PurePosixPath(path).suffix.lower() in _integrity.CODE_SUFFIXES
            for groups in EXTENDS.findall(data.decode("utf-8", "replace")) for name in re.findall(r"\w+", "".join(groups))}


def _meant(file: Changed, number: int, extended: set[str]) -> bool:
    """Whether a method that only raises waits for a subclass: it says so, or its class is a base by its name, its use or its other methods."""
    near = range(max(1, number - 12), min(len(file.lines), number + 3) + 1)
    above = next((at for at in range(number - 1, 0, -1) if file.bare(at).strip()), 0)
    explained = any((note := file.note(at)) and note.text and not (FAKE.search(note.text) or UNDONE.search(note.text) or FAKE_OPENS.search(note.text))
                    for at in range(above + 1, number + 1))
    if explained or MEANT.search("\n".join(file.line(at) for at in near)):
        return True
    while number := file.holders[number]:
        if CLASS.match(file.line(number)):
            return _awaits(file, number, extended)
    return False


def _awaits(file: Changed, number: int, extended: set[str]) -> bool:
    """Whether the class on this line is there to be built on."""
    if number not in file.awaits:
        end = next((below for below in range(number + 1, len(file.lines) + 1) if file.bare(below).strip() and file.holders[below] < number), len(file.lines) + 1)
        opening, body = range(number, min(number + 15, end)), [file.bare(below) for below in range(number + 1, end)]
        head = next((at for at in opening if file.bare(at).rstrip().endswith((":", "{"))), number)  # Its bases may stand on lines of their own.
        methods = sum(bool(re.match(r"\s*(?:async )?def (?!__init__)", text)) for text in body)
        file.awaits[number] = (bool(BASE.search("".join(file.line(at).strip() for at in range(number, head + 1)))) or CLASS.match(file.line(number))[1] in extended
                               or bool(MEANT.search("\n".join(map(file.line, opening)))) or 1 < methods <= sum("raise NotImplementedError" in text for text in body))
    return file.awaits[number]


def _unwritten(file: Changed, number: int, extended: set[str]) -> bool:
    """Whether the line stands in for work nobody did: its message says so, or it is all that a function does."""
    if not (match := _integrity.STUB.search(file.line(number))) or not file.bare(number)[match.start()].strip():
        return False
    rest = file.line(number)[match.end():] + "".join(file.line(at).strip() for at in range(number + 1, number + 5) if file.line(number).rstrip().endswith("("))
    if match[0] == "unimplemented!(" and re.match(r"\s*\"", rest):
        return bool(re.match(rf"\s*{_integrity.UNWRITTEN}", rest))
    if match[0].startswith("raise") and "NotImplementedError" in match[0]:
        if re.match(r"\s*[(,]?\s*[^\s)#]", rest):  # It names a case, unless its words say that nobody wrote it yet.
            return bool(re.match(rf"\s*[(,]?\s*f?{_integrity.UNWRITTEN}", rest)) and not _meant(file, number, extended)
        above = next((text for at in range(number - 1, 0, -1) if (text := file.bare(at).strip())), "")
        if "def " not in file.line(number)[:match.start()] and not re.match(r"(?:async )?def\b|\)[^()]*:$", above):
            return False
    return not _meant(file, number, extended)


def _fakes(file: Changed, extended: set[str]) -> Iterator[Finding]:
    if file.test:
        return
    for number in (at for at in file.added if at <= file.shipped):
        text, bare = file.line(number), file.bare(number)
        if secret := next((match for match in FAKE_SECRET.finditer(text) if bare[match.start()].strip() and not HINT.search(text[:match.start()])), None):
            # What follows the words may be a real one.
            yield Finding("placeholder", file.path, number, text[:secret.start() + 16] + ("..." if len(secret[0]) > 16 else "") + text[max(secret.end() - 1, secret.start() + 16):])
        elif (LOREM.search(text) and not (file.note(number) or SPEAKS.search(file.path) or file.suffix in HASH and file.quoted(number))
              or _unwritten(file, number, extended)
              or (made := ASSIGNED.match(text)) and INVENTED.search(made["name"]) and bare[made.start("name")].strip() and not PRETEND.search(file.path)):
            yield Finding("placeholder", file.path, number, text)


def _swallowed(file: Changed) -> Iterator[Finding]:
    if file.test or MEASURED.search(file.path):
        return
    added = set(file.added)
    for number in sorted(added | {number - 1 for number in added if QUIET.search(file.line(number))}):
        text, below = file.line(number), file.line(number + 1).strip()
        if not file.bare(number).strip():
            continue
        if file.suffix in PYTHON:
            hidden = (match := EXCEPT.search(text)) and (match["inline"] or QUIET.search(below))
        elif file.suffix == ".rb":
            hidden = RESCUE.search(text) and below in ("nil", "end") or re.search(r"\brescue nil\b", file.bare(number))
        elif file.suffix in SLASH:
            match = CATCH_CALL.search(text) or CATCH.search(text)
            hidden = match and file.bare(number)[match.start()].strip() and (
                match[0].rstrip().endswith(("}", ")")) and "{" in match[0] or match[0].startswith(".catch") or below.startswith("}") and "{" in match[0]
                or "{" not in match[0] and (below == "{" and file.line(number + 2).strip().startswith("}") or re.match(r"\{\s*\}", below)))
        else:
            continue
        if hidden:
            yield Finding("swallowed-error", file.path, number, text)


def _stray(files: list[Changed], project: _change_snapshot.Look) -> Iterator[Finding]:
    folders = {name.split("/", 1)[0].lower() for name in project.names if "/" in name}
    for file in files:
        if file.status != "A" or file.unread == "generated":
            continue
        path = PurePosixPath(file.path)
        stem, root = path.stem, len(path.parts) == 1
        versioned = VERSIONED.match(path.name)
        sibling = versioned and path.with_name(versioned["stem"] + versioned["suffix"]).as_posix()
        shouted = stem.upper() == stem and re.search(r"[A-Z]", stem) and "_" in stem
        if JUNK.search(file.path):
            yield Finding("stray-file", file.path, None, "looks temporary")
        elif sibling and sibling in project.names and (not versioned["plain"] or _shares(project.texts, file.path, sibling)):
            yield Finding("stray-file", file.path, None, f"stands beside {sibling}")
        elif (path.suffix.lower() in (".md", ".txt") and stem.lower() not in KNOWN_NOTES
              and NOTE.search(stem) and (root or shouted)):
            yield Finding("stray-file", file.path, None, "notes about the work")
        elif root and (SCRATCH.match(path.name) and not file.test or LOOSE_TEST.match(path.name) and folders & {"test", "tests", "spec"}):
            yield Finding("stray-file", file.path, None, "a one-off script in the project's top folder")
        elif root and MEDIA.search(path.name):
            yield Finding("stray-file", file.path, None, "a picture or recording in the project's top folder")


def _shares(texts: dict[str, bytes], one: str, other: str) -> bool:
    """Whether half the lines of the shorter file, as far as they say something, stand in the other."""
    first, second = ({text for _, text in _telling(split_lines(texts.get(name, b"")), PurePosixPath(name).suffix.lower())} for name in (one, other))
    return len(first & second) * 2 >= min(len(first), len(second)) > 0


def split_lines(data: bytes) -> list[str]:
    """A file's lines as Git numbers them: only a newline ends one."""
    return [line.removesuffix("\r") for line in _integrity._lines(data.decode("utf-8", "replace"))]


def _telling(lines: list[str], suffix: str) -> list[tuple[int, str]]:
    """The lines that say something, with their numbers: no blanks, comments, imports, bare brackets or lines of data."""
    marks = "#" if suffix in HASH else ("//", "/*", "{/*", "* ")
    kept = []
    for number, text in enumerate(lines, 1):
        text = " ".join(text.split()) if len(text) <= MAX_LINE else ""
        if re.search(r"\w{2}", text) and not text.startswith(marks) and not IMPORT.match(text):
            kept.append((number, text))
    return kept


def _windows(lines: list[tuple[int, str]], length: int, firsts: set[str] | None = None) -> Iterator[tuple[int, str]]:
    """The blocks of `length` lines that are varied enough to count, or only those that open with one of `firsts`."""
    for index in range(len(lines) - length + 1):
        if firsts is None or lines[index][1] in firsts:
            block = [text for _, text in lines[index:index + length]]
            if sum(map(len, block)) >= WINDOW_CHARACTERS and len(set(block)) > length // 2:
                yield index, "\n".join(block)


def _body(lines: list[str], number: int) -> set[str]:
    """The words a function at the left margin uses, up to the next line at the margin."""
    end = next((at for at in range(number, len(lines)) if lines[at][:1].strip()), len(lines))
    return set(re.findall(r"[^\W\d]\w+", "\n".join(lines[number - 1:end])))


def _alike(one: set[str], other: set[str]) -> bool:
    return len(one & other) >= 6 and len(one & other) * 2 >= len(one | other)


def _unused(files: list[Changed], texts: dict[str, bytes]) -> Iterator[Finding]:
    """New functions that only their own file can reach, whose name stands nowhere else in the project."""
    held: dict[str, list[tuple[Changed, int]]] = {}
    for file in files:
        if not (private := PRIVATE.get(family(file.suffix))) or file.suffix == ".pyi":
            continue
        # A name put together from pieces, as in `globals()["_read_" + kind]`, has callers no search finds.
        pieces = tuple(set(re.findall(r"[\"'`](\w+_)[\"'`{%$]", "\n".join(file.lines))))
        for number in file.added:
            if not (match := private.match(file.line(number))) or not file.bare(number).strip():
                continue
            above = next((text for at in range(number - 1, 0, -1) if (text := file.bare(at).strip())), "")
            # A decorator can take several lines, and only the first one shows it.
            opening = next((text for at in range(number - 1, 0, -1) if re.match(r"[^\s)\]}]", text := file.bare(at))), "") if file.suffix == ".py" else ""
            name = next(group for group in match.groups() if group)
            if not (CONTINUED.search(above) or opening.startswith("@") or name.startswith(pieces)):
                held.setdefault(name, []).append((file, number))
    seen = Counter(word for data in texts.values() for word in re.findall(r"[\w$]+", data.decode("utf-8", "replace")) if word in held) if held else {}
    for name, places in held.items():
        if seen[name] == 1:
            yield Finding("unused", places[0][0].path, places[0][1], places[0][0].line(places[0][1]))


def _repeats(files: list[Changed], texts: dict[str, bytes], length: int) -> Iterator[Finding]:
    """New blocks of `length` lines or more that match code somewhere else, and new functions whose name another file already defines."""
    changed = {file.path: (file, set(file.added)) for file in files}
    sources: dict[str, list[tuple[int, str]]] = {}
    named: dict[tuple[str, str], list[tuple[str, int, set[str]]]] = {}
    for name, data in texts.items():
        suffix = PurePosixPath(name).suffix.lower()
        if (suffix not in _integrity.CODE_SUFFIXES or suffix == ".pyi" or GENERATED.search(name) or _recognize_tests.is_test_path(name)
                or _mutable_inputs.in_tool_folder(name) or _changed_sources.GENERATED.search(data[:2000])):
            continue
        text = split_lines(data)
        text = text[:_shipped(text)] if suffix == ".rs" else text
        sources[name] = _telling(text, suffix)
        definition = DEFINITIONS.get(family(suffix))
        for number, line in enumerate(text, 1) if definition else ():
            if match := definition.match(line):
                function = next(group for group in match.groups() if group)
                if len(function) > 5 and not function.startswith(("_", "pytest_")) and function.lower() not in SHARED:
                    named.setdefault((family(suffix), function.replace("_", "").lower()), []).append((name, number, _body(text, number)))
    firsts = {lines[at][1] for path, (_, added) in changed.items() for lines in [sources.get(path, [])] for at, _ in _windows(lines, length) if lines[at][0] in added}
    index: dict[str, list[tuple[str, int]]] = {}
    for name, lines in sources.items():
        for at, block in _windows(lines, length, firsts):
            index.setdefault(block, []).append((name, at))
    told: set[tuple[str, int]] = set()
    for path, (file, added) in changed.items():
        lines, end = sources.get(path, []), 0
        for at, block in _windows(lines, length):
            if at < end or not all(number in added for number, _ in lines[at:at + length]):
                continue
            other = next((place for place in index[block] if (abs(place[1] - at) >= length if place[0] == path else not _twins(place[0], path))), None)
            if other is None or (path, at) in told:
                continue
            size = length
            theirs = sources[other[0]]
            while (at + size < len(lines) and other[1] + size < len(theirs) and lines[at + size][1] == theirs[other[1] + size][1]
                   and lines[at + size][0] in added):
                size += 1
            end = at + size
            told.update((other[0], other[1] + step) for step in range(size))
            yield Finding("repeats", path, lines[at][0], f"lines {lines[at][0]}-{lines[end - 1][0]} match "
                          f"{other[0]}:{theirs[other[1]][0]}-{theirs[other[1] + size - 1][0]}")
    paired: set[tuple[str, int]] = set()
    for places in named.values():
        for path, number, body in places:
            if path in changed and number in changed[path][1] and (path, number) not in paired:
                other = next((place for place in places if place[0] != path and not _twins(place[0], path) and _alike(body, place[2])), None)
                if other:
                    paired.add(other[:2])
                    yield Finding("repeats", path, number, f"{_wording.brief(changed[path][0].line(number), 80)} is also defined in {other[0]}:{other[1]}")


def _twins(one: str, other: str) -> bool:
    """Whether two paths differ only in the module system one source was built for."""
    return BUILDS.sub("", one) == BUILDS.sub("", other)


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


def _object(data: bytes) -> dict[str, Any]:
    try:
        found = json.loads(data)
    except (ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


PACKAGES = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "require", "require-dev")


def dependencies(path: str, text: str) -> set[str]:
    """The packages a manifest names itself, without versions."""
    name = PurePosixPath(path).name
    if name in ("package.json", "composer.json"):
        document = _object(text.encode())
        return {key for table in PACKAGES if isinstance(document.get(table), dict) for key in document[table]}
    if name == "pyproject.toml":
        return _toml_names(text, "project.dependencies", "project.optional-dependencies", "dependency-groups", "tool.poetry.dependencies",
                           "tool.poetry.group.dev.dependencies")
    if name == "Cargo.toml":
        return _toml_names(text, "dependencies", "dev-dependencies", "build-dependencies", "workspace.dependencies")
    pattern = {"go.mod": r"^\s*(?:require\s+)?([\w.-]+\.[\w-]+/[\w./-]+)\s+v\d", "Gemfile": r"^\s*gem\s+[\"']([\w-]+)"}.get(
        name, r"^([A-Za-z][\w.-]*)" if re.fullmatch(r"requirements[\w.-]*\.(?:txt|in)", name) else None)
    return set(re.findall(pattern, text, re.MULTILINE)) if pattern else set()


def _mentioned(name: str, texts: dict[str, bytes]) -> bool:
    """Whether anything but a list of packages names this one, such as an import, a setting or a script."""
    for path, data in texts.items():
        if name.encode() in data and not path.endswith(("package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock")):
            if PurePosixPath(path).name != "package.json" or name in json.dumps({key: value for key, value in _object(data).items() if key not in PACKAGES}):
                return True
    return False


def _new_packages(files: list[Changed], texts: dict[str, bytes]) -> Iterator[Finding]:
    for file in files:
        now = "\n".join(file.lines)
        new = dependencies(file.path, now) - dependencies(file.path, file.before) if file.status != "D" else set()
        for name in sorted(new) if file.before or len(new) <= 5 else ():
            line = next((number for number in file.added if name in file.line(number)), None)
            # In JavaScript a package is imported by its own name, and only its types come in unnamed.
            idle = file.path.endswith("package.json") and not name.startswith("@types/") and not _mentioned(name, texts)
            yield Finding("dependency", file.path, line, f"{name}, which no other file here names" if idle else name)


def judge(files: list[Changed], project: _change_snapshot.Look, *, whole: bool = False) -> list[Finding]:
    """Every lead in the change, most telling kinds first. In a `whole` project nothing is new, so the packages, the notes and the first
    prints that a change adds are left out."""
    gone = {" ".join(text.split()) for file in files for text in file.removed}  # A line that only moved was there before.
    read = [file for file in files if not file.unread]
    stubs = any(_integrity.STUB.search(file.line(number)) for file in read for number in file.added)
    extended = _extended(project.texts) if stubs else set()
    found = [*_stray(files, project), *(() if whole else _new_packages(files, project.texts))]
    for file in read:
        leads = [*_comments(file, whole), *_dead(file), *_debug(file, whole), *_fakes(file, extended), *_swallowed(file)]
        found += [lead for lead in leads if " ".join(file.line(lead.line).split()) not in gone]
    found += [*_unused(read, project.texts), *_repeats([file for file in read if not file.test], project.texts, WHOLE_WINDOW if whole else WINDOW)]
    order = list(KINDS)
    unique = {(item.kind, item.path, item.line, item.text if item.kind == "dependency" else ""): item for item in reversed(found)}  # One line may add several.
    return sorted(unique.values(), key=lambda item: (order.index(item.kind), item.path, item.line or 0))


@dataclass(frozen=True)
class Start:
    """Where a change starts: the commit, the branch it was compared with and that branch's newest commit, and what a reader should know
    about the choice."""
    commit: str
    ref: str | None = None
    note: str | None = None
    tip: str | None = None


def _named(ref: str) -> str | None:
    """A branch or tag as people write it, or None for a bare commit."""
    return re.sub(r"^refs/(?:heads|remotes|tags)/", "", ref) if ref.startswith("refs/") else None


def start_of(root: Path, name: str | None, head: str = "HEAD") -> Start:
    """The merge base with `name` or the default branch, else the last commit. Where a remote holds a newer copy of that branch, the
    comparison is with that one: work that others merged since is not this change's."""
    def ask(*args: str) -> str:
        return (_provenance.git(root, *args, check=False) or "").strip()

    if name and _provenance.commit_id(root, name) is None:
        # A clone of one branch, as CI makes it, knows the others by their remote's name alone.
        given, name = name, _git_files.first_ref(root, (f"refs/remotes/origin/{name}", f"refs/remotes/upstream/{name}"))
        if name is None:
            raise ValueError(f"{given} names no commit here.")
    here, wanted = _provenance.commit_id(root, head), name or _git_files.first_ref(root, _git_files.DEFAULT_REFS)
    if here is None:
        return Start(empty_tree(root), note="Nothing is committed here yet, so every file counts as new.")
    if wanted is None:
        return Start(here, note="No remote branch, main or master is known here, so the commits of this branch were not read: name the one it left with --base.")
    full = wanted if wanted in ("HEAD", "@") else ask("rev-parse", "--symbolic-full-name", wanted) or wanted
    branch = full.removeprefix("refs/heads/") if full.startswith("refs/heads/") else full.removeprefix("refs/remotes/origin/")
    copies = [] if branch == full else [ref for ref in dict.fromkeys((
        ask("rev-parse", "--symbolic-full-name", f"{branch}@{{upstream}}") if full.startswith("refs/heads/") else "",
        f"refs/remotes/origin/{branch}", f"refs/remotes/upstream/{branch}")) if ref and ref != full and _provenance.commit_id(root, ref)]
    if copies and _provenance.commit_id(root, full) == here and full == ask("symbolic-ref", "-q", "HEAD"):
        full = copies.pop(0)  # Compared with itself, the branch that is checked out holds no change.
    best, chosen = ask("merge-base", full, here), full
    for ref in copies:
        base = ask("merge-base", ref, here)
        if base and (not best or (base != best and _provenance.is_ancestor(root, best, base))
                     or base == best and _provenance.is_ancestor(root, chosen, ref)):
            best, chosen = base, ref
    if not best:
        tip = _provenance.commit_id(root, chosen) or here
        return Start(tip, _named(chosen), f"This checkout shares no history with {_named(chosen) or chosen[:12]}, as in "
                     "a shallow clone, so the two were compared as they stand.", tip)
    behind = ask("rev-list", "--count", f"{full}..{chosen}") if chosen != full else ""
    return Start(best, _named(chosen), f"{_named(full)} here is {_wording.plural(int(behind), 'commit')} behind {_named(chosen)}, so the change was compared with that one."
                 if behind.isdigit() and int(behind) else None, _provenance.commit_id(root, chosen))


def base_commit(root: Path, name: str | None, head: str = "HEAD") -> str:
    """The commit a change starts from, as `start_of` finds it."""
    return start_of(root, name, head).commit


def empty_tree(root: Path) -> str:
    """The tree that holds nothing, so that a comparison with it shows every file as new."""
    return (_provenance.git_bytes(root, "hash-object", "-t", "tree", "--stdin", data=b"") or b"").decode().strip()


def diff(root: Path, base: str, head: str) -> str:
    """The change between two commits as the parser reads it, whatever the reader's settings or a file's attributes make of `git diff`.
    Names stay quoted, so that one which is not UTF-8 is still the one that the listing of files gives."""
    env = {key: value for key, value in _git_listing._own(os.environ).items() if key != "GIT_DIFF_OPTS"}
    result = _integrity._git(root, "-c", "core.quotePath=true", "-c", f"core.bigFileThreshold={_change_snapshot.MAX_TEXT}", "diff", "--no-color", "--no-ext-diff",
                             "--no-textconv", "--unified=1", "--inter-hunk-context=0", "--find-renames", "--src-prefix=a/", "--dst-prefix=b/", "--submodule=short",
                             base, head, "--", env=env)
    return _integrity._checked(result, "compare the commits").stdout.decode("utf-8", "replace")


def _why_unread(change: _integrity.FileChange, project: _change_snapshot.Look) -> str | None:
    """Why no rule reads a changed file's lines, or None when they do."""
    data, suffix = project.texts.get(change.path), PurePosixPath(change.path).suffix.lower()
    if change.status == "D":
        return "deleted"
    if data is None:
        return project.unread.get(change.path, "out of reach")
    if suffix not in HASH and suffix not in SLASH:
        return f"no rules for {suffix or 'its kind of'} files"
    built = suffix in SCRIPTS and len(data) > 5000 and len(data) > 300 * (data.count(b"\n") + 1)
    if GENERATED.search(change.path) or _changed_sources.GENERATED.search(data[:2000]) or built:
        return "generated"
    return None if change.hunks or change.status != "M" else "no lines that Git shows"


def changed_files(root: Path, base: str, head: str | None) -> tuple[list[Changed], _change_snapshot.Look]:
    """The change from `base` to `head`, or to the files on disk, with every file as it stands there."""
    changes = [change for change in (_integrity.collect_changes(root, base, every_file=True, max_file_bytes=_change_snapshot.MAX_TEXT) if head is None
                                     else _integrity.parse_diff(diff(root, base, head))) if not change.gitlink]
    project = _change_snapshot.look(root, head, first={change.path for change in changes})
    olds = {change.old_path or change.path for change in changes if change.status not in "AD"}
    before = _change_snapshot.look(root, base, first=olds, others=False).texts if olds else {}
    files = []
    for change in changes:
        why = _why_unread(change, project)
        now = project.texts.get(change.path) if change.status != "D" else None
        files.append(Changed(change.path, change.status, split_lines(now or b""), [number for hunk in change.hunks for number, _ in hunk.added] if now is not None else [],
                             [text for hunk in change.hunks for _, text in hunk.removed],
                             before.get(change.old_path or change.path, b"").decode("utf-8", "replace"), why))
    return files, project


def fair(findings: list[Any], most: int, kind: Callable[[Any], str] = attrgetter("kind")) -> list[Any]:
    """The first `most`, taken from each kind in turn, so that a long kind never hides a short one."""
    turn: Counter[str] = Counter()
    ranked = []
    for item in findings:
        turn[kind(item)] += 1
        ranked.append((turn[kind(item)], item))
    kept = {id(item) for _, item in sorted(ranked, key=lambda row: row[0])[:most]}
    return [item for item in findings if id(item) in kept]


def unread(files: list[Changed]) -> list[dict[str, Any]]:
    """The changed files that no rule read, by the reason, with a few names."""
    groups: dict[str, list[str]] = {}
    for file in files:
        if file.unread:
            groups.setdefault(file.unread, []).append(file.path)
    return [{"why": why, "files": len(paths), "such_as": paths[:3]} for why, paths in sorted(groups.items(), key=lambda row: -len(row[1]))]


def scan(root: Path, base: str | None = None, head: str | None = None, *, whole: bool = False) -> dict[str, Any]:
    start = Start(empty_tree(root)) if whole else start_of(root, base, head or "HEAD")
    files, project = changed_files(root, start.commit, head)
    findings = judge(files, project, whole=whole)
    named = {file.path for file in files}
    closed = sorted(name for name in project.unread if name not in named and PurePosixPath(name).suffix.lower() in _integrity.CODE_SUFFIXES)
    gaps = project.gaps + ([f"{_wording.plural(len(closed), 'other code file')} could not be searched for callers and copies, such as {closed[0]} ({project.unread[closed[0]]})."] if closed else [])
    return {"success": True, "base": start.commit, "compared_with": start.ref, "note": start.note, "head": head and _provenance.commit_id(root, head),
            "whole": whole, "last_commit": start.commit == _provenance.commit_id(root, head or "HEAD"), "files": len(files),
            "read": sum(not file.unread for file in files), "unread": unread(files),
            "added": sum(len(file.added) for file in files), "removed": sum(len(file.removed) for file in files),
            "counts": dict(Counter(item.kind for item in findings)), "findings": [item.as_dict() for item in fair(findings, SHOWN)],
            "more": max(0, len(findings) - SHOWN), "gaps": few(gaps)}


def few(gaps: list[str], most: int = 5) -> list[str]:
    """The first of what could not be read, and how many more there are."""
    return gaps[:most] + ([f"{len(gaps) - most} more like these."] if len(gaps) > most else [])


def unread_line(groups: list[dict[str, Any]]) -> list[str]:
    """What no rule read, in one line."""
    if not groups:
        return []
    told = [f"{group['why']} ({group['files']}: {', '.join(group['such_as'] + ['...'][:group['files'] - len(group['such_as'])])})" for group in groups[:6]]
    return [f"Only the names of {_wording.plural(sum(group['files'] for group in groups), 'file')} were read: {'; '.join(told)}"
            + (f"; and {_wording.plural(len(groups) - 6, 'more reason')}" if len(groups) > 6 else "") + "."]


def _text(report: dict[str, Any]) -> list[str]:
    if not report["success"]:
        return [report["error"]]
    where = f"the last commit, {report['base'][:12]}" if report["last_commit"] else report["base"][:12] + (f" on {report['compared_with']}" if report["compared_with"] else "")
    lines = [f"{_wording.plural(report['files'], 'file')} in the whole project, {report['added']:,} lines" if report["whole"]
             else f"{_wording.plural(report['files'], 'file')} changed since {where}, +{report['added']} -{report['removed']}"]
    lines += [report["note"]] if report["note"] else []
    lines += unread_line(report["unread"])
    for kind, meaning in KINDS.items():
        if found := [item for item in report["findings"] if item["kind"] == kind]:
            count = report["counts"][kind]
            lines += ["", f"{meaning} ({count}{f', the first {len(found)} shown' if count > len(found) else ''})",
                      *(f"  {item['path']}{':' + str(item['line']) if item['line'] else ''}  {item['text']}" for item in found)]
    if report["more"]:
        lines += ["", f"{report['more']} more are not shown. Settle these, then run it again."]
    elif not report["files"]:
        lines.append("Nothing was read, because no file differs. To read commits, name where they start with --base COMMIT; to read the whole project, use --all.")
    elif not report["findings"]:
        lines.append(f"Nothing left behind that these rules can see in the {_wording.plural(report['read'], 'file')} they read." if report["read"]
                     else "These rules read none of the changed files, so this says nothing about them.")
    return lines + [f"Not covered: {gap}" for gap in report["gaps"]]


def run(args: argparse.Namespace) -> int:
    try:
        root = _provenance.repo_root(Path(args.target_dir).resolve())
        report = scan(root, args.base, args.head, whole=args.all)
    except (OSError, ValueError, _integrity.IntegrityError) as exc:
        report = {"success": False, "error": str(exc)}
    return _output.print_json(_wording.shown(report), 0 if report["success"] else 1, text=_text)
