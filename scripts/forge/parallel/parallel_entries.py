"""Whether the lines that two sides of a merge added at one place are whole entries of one list, such as an import, a route or a test each."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import itertools
from pathlib import PurePosixPath
import re

from ..changes import changed_file as _changed_file
from ..changes import integrity as _integrity

# The files that are read here. In any other one nothing is an entry.
SETTINGS, STYLES, YAML = {".cfg", ".ini", ".properties", ".toml"}, _changed_file.STYLES, {".yaml", ".yml"}
CODE = (_integrity.CODE_SUFFIXES - {".bash", ".clj", ".erl", ".fs", ".lua", ".sh", ".zsh"}) | STYLES | {".graphql", ".json", ".jsonc", ".prisma", ".proto", ".toml"}
TAGS = {".htm", ".html", ".js", ".jsx", ".svelte", ".tsx", ".vue", ".xml"}
TEXTS = {".markdown", ".md", ".mdx", ".rst", ".txt"}
QUOTED_ALIKE = {".graphql": ".py", ".json": ".js", ".jsonc": ".js", ".toml": ".py"}  # Strings and comments look there as in the other.
ENDED = {".ex", ".exs", ".rb"}  # `end` ends a block there.
NO_FALL = {".go", ".py", ".pyi", ".swift"}  # One case never runs into the next one there.

MARKUP = r"(?P<note><!--.*?-->)|<!\[CDATA\[.*?\]\]>"
SCRIPTED = r"|<(script|style)\b.*?</\2\s*>"  # In a page. In other XML these are elements like any other.
QUOTES = {**dict.fromkeys((".py", ".pyi", ".toml"), r"[\"']"), **dict.fromkeys(TAGS - CODE, r"<(?=!--|!\[)")}  # What is left where a string or a comment has no end
HERE = re.compile(r"<<[<~-]?([\"'`]?)([A-Za-z_]\w*)\1[^\n]*\n(?:.*?^[ \t]*\2\b|.*)", re.DOTALL | re.MULTILINE)  # A text up to a line that holds its mark
NOTE, STRAY = "\1", "\0"  # What a comment is in the bare words of a line, and a quote that neither begins nor ends a string there.
CLOSES = re.compile(r"[)\]}]|</")
ENDS = re.compile(CLOSES.pattern + r"|end\b")
LEADS = re.compile(r"@[\w.:$]+\s*(?:\(.*\))?$|@(?:doc|impl|moduledoc|spec|typedoc)\b|#!?\[.*\]$|\[+[A-Z][^\]]*\]+$|template\s*<.*>$")  # A decorator or an attribute alone.
UNFINISHED = re.compile(r"(?:[\\=+*/%&|^~?:.,({\[-]|\b(?:and|as|else|from|if|import|in|is|not|or|return))$")

IMPORT = re.compile(r"from\s+[\w.]+\s+import\b|import\b(?!\s*[(.])|export\s+(?:type\s+)?[*{]|(?:pub(?:\([\w: ]+\))?\s+)?(?:use\s+[\w:{]|mod\s+\w+;|extern\s+crate\s)"
                    r"|(?:alias|include(?:_once)?|require(?:_once|_relative)?)[\s\"]|#\s*include\b|(?:global\s+)?using\s(?!\s*(?:var\b|\())|@(?:forward|import|use)\b"
                    r"|(?:const|let|var)\s[^=]+=\s*require\(")
MADE = (r"(?:@[\w.:$]+(?:\([^()]*\))?\s+)*(?:(?:abstract|async|const|declare|default|export|extern|final|inline|internal|open|override|partial|private|protected"
        r"|pub(?:\([\w: ]+\))?|public|sealed|static|suspend|unsafe|virtual)\s+)*")
DEFINES = re.compile(MADE + r"(?:(?:extension|impl)\b|(?:class|def|defmacro|defmodule|defp|enum|fn|fun|func|function|input|interface|macro_rules!|message|mod|model|module"
                     r"|namespace|object|protocol|record|service|struct|trait|type|union)\b\s*\*?\s*(\([^()]*\)\s*)?([\w$][\w$.:]*))")
METHOD = re.compile(MADE + r"(?:[\w<>\[\],.?*&:$~]+\s+)*?([\w$#~]+)\s*(?:<[^()]*>\s*)?\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)[^;{}()=]*\{.*\};?$")
CONTROLS = re.compile(r"(?:await|case|catch|default|defer|do|else|for|foreach|go|guard|if|lock|match|new|return|select|switch|synchronized|throw|try|using|when|while|with|yield)\b")
HOLDS_METHODS = re.compile(r"\b(?:class|enum|extern|interface|namespace|record|struct)\b")
TEST = re.compile(r"(?:[fx]?(?:context|describe|it|test)|bench|feature|scenario|specify|suite)(?:\.\w+)*\s*\(?\s*\"")
CONSTANT = re.compile(MADE + r"(?:const|let|static|val|var)\s+(?:mut\s+)?([\w$]+)[^=]*=(?![=>])|([A-Z][A-Z\d_]*)\s*(?::[^=]+)?=(?!=)")
CALL = re.compile(r"((?:[\w$]+(?:\([^()]*\))?(?:\.|::|->))+|\.)([\w$]+)(?:<[^()]*>)?\(")
ADDS = re.compile(r"(?i:add|include|mount|provide|register|subscribe|use)(?![a-z])|(?i:command|handle|handlefunc|on|option)$")  # One more of its kind, by that call.
ROUTE = re.compile(r"(?:all|any|connect|delete|get|head|map\w*|nest|options|patch|path|post|put|re_path|route|url)$", re.IGNORECASE)
ROUTER = re.compile(r"(?:(?:.*[^A-Za-z])?(?:api|app|group|mux|route|router|routes|server)|.*(?:Api|App|Group|Mux|Route|Router|Routes|Server))(?:\.|::|->)$|\.$")
CASE = re.compile(r"case\s+([\w.\"\s,|]+):")
BINDS = re.compile(r"\b(?:_|let|var)\b"), re.compile(r"(?<![\w.])[a-z_]\w*\s*(?:[,|]|$)")  # A label that takes any value, everywhere and in Python
LEAVES = re.compile(r"(?:break|continue|exit|goto|return|throw)\b")
LIST, TUPLE = re.compile(r"(?:\{|(?:^|[=:,(\[{!>?&|]|\b(?:in|return|yield))\s*\[)$"), re.compile(r"(?:^|[=:,(\[{]|\b(?:import|in|return|yield))\s*\($")  # Not what is called.
ARM = re.compile(r"(?:[\w.:]*[A-Z][\w.:]*\s*(?:\([\w\s,.:]*\)|\{[\w\s,.:]*\})?|[\w.:]+(?:::|\.)\w+|\"+)$")  # What it is for shuts out every other arm.
ELEMENT = re.compile(r"<([A-Za-z][\w.:-]*)(?=[\s/>])(?:.*</\1>|.*/>|[^<>]*>)$")
VOID = re.compile(r"<(?:area|base|br|col|embed|hr|img|input|link|meta|param|source|track|wbr)\b", re.IGNORECASE)
RULE, DECLARATION = re.compile(r"[^{};]+\{.*\}$"), re.compile(r"(--[\w-]+|[$@][\w-]+|-?[a-z]+)[\w-]*\s*:[^;{}]*;$")  # Of a style sheet
YAML_KEY = re.compile(r"(?:- +)*(\"[^\"]*\"|'[^']*'|(?:[^\s\"'#&*!|>%@`,\[\]{}-]|-(?=[^\s#]))[^#\n]*?)\s*:(?:\s|$)")
YAML_HOLDER = re.compile(r".*:(?:\s+[&!]\S+)*(?:\s+#.*)?$")
YAML_TEXT = re.compile(r"(?:.*[:-]\s+)?(?:[|>][-+\d]*(?:\s+#.*)?|\"[^\"]*|'[^']*)$")  # What stands deeper after it is text.
PAIR = re.compile(r"([\w.\"'-]+(?:[ .][\w.\"'-]+)*)\s*[=:]\s*\S")
ITEM, HEADED = re.compile(r"(?:[-*+]|(\d+)[.)])\s+\S"), re.compile(r"\|[|\s:-]*-[|\s:-]*$")  # What stands between the head of a table and its rows
ROW = re.compile(r"(?!" + HEADED.pattern + r")\|\s*([^|]*?)\s*\|(?:.*\|)?$")
WORD = re.compile(r"([\w./-]+|[\w.@/*?+~{}\[\],-]+)(?:[=<>~!]=[\w.*]+)?$|([A-Z][A-Z\d_]*)=[^\"'$]*$")  # A name in a list of names, or a setting of an .env file

# What an entry is called, or what it is about. Where two are about the same thing, one of them counts for nothing.
ABOUT = re.compile(r"(?<![\w$.!?:>-])[\w$.!?:>-]+(?:\s*\(\s*|\s+)[\"'`]([^\"'`]+)[\"'`]")
INNER = re.compile(r"\b(?:command|href|id|key|name|path|route|slug|to|url)[\"']?\s*[:=]\s*[\"'`]([^\"'`]+)[\"'`]")
BOUND = re.compile(r"(?<![\w$])([\w$]+)\s*(?:[,;)}=]|$|from\b)")  # What an import calls the thing that it brings.
WITH = re.compile(r"(?:async\s+|new\s+|[&*])?([\w$.:#]+)\s*\((?:\s*\)|\s*\{|\s*[\w$]+\s*=(?!=)|[^()]*\)[^,()]*\{)")  # Something with its options, or a method
GIVEN = re.compile(r"[^(<]*(?:<([\w$.:]+)[^()]*>)?\(\s*(?:new\s+|[&*])?([\w$.:]+)?")  # What a call registers
COMPONENT = re.compile(r"<([A-Z][\w.]*)[^\"]*$")
CALLED = {"call": GIVEN, "declaration": DECLARATION, "element": COMPONENT, "entry": WITH, "item": ITEM, "key": YAML_KEY, "pair": PAIR, "row": ROW, "word": WORD}
NUMBER = re.compile(r"(?<![\w.])(?:0[xX][\da-fA-F]+|(?:[A-Z]{1,8}[-_]?)?\d+)(?![\w.])")  # It may be the next one of a row.
ANY, REST = re.compile(r"[:{<(\[]"), re.compile(r"\*|:\w+[*+]$|\{\*|\(\.\*\)|\[+\.{3}|<path:")  # A part of a route that takes any word, or all that follows.


@dataclass(frozen=True)
class Line:
    """A line, or several that a string or a comment holds together: how deep it stands, its words but for a comment behind them, and what is left of
    these without comments and what strings say."""
    depth: int
    words: str
    bare: str


@dataclass(frozen=True)
class Entry:
    """One of a list: what sort it is, what it is called, with the numbers that it takes, and the texts that say what it is about, such as a route."""
    sort: str
    names: set[str]
    about: set[str]


NONE = Line(-1, "", "")  # What stands above the first line, and below the last one


def _read(text: str, cuts: Sequence[int], suffix: str) -> tuple[list[Line], list[int]] | None:
    """The lines of a file, and before which of them it is cut. Nothing where it is cut inside a string or a comment."""
    words = bare = text
    if suffix in {".php", ".rb"} and any(here.start() < cut <= here.end() for here in HERE.finditer(text) for cut in cuts):
        return None
    if suffix in CODE | TAGS:
        lexer = (_changed_file.lexer(QUOTED_ALIKE.get(suffix, suffix)) if suffix in CODE else
                 re.compile(MARKUP + SCRIPTED * (suffix != ".xml"), re.DOTALL | re.IGNORECASE))
        stray, pieces, at = re.compile(QUOTES.get(suffix, r"[\"`]|'(?!\w)")), [], 0
        for token in lexer.finditer(text):
            pieces += [stray.sub(STRAY, text[at:token.start()]), (NOTE if token.lastgroup == "note" else '"') * len(token[0])]
            at = token.end()
        words, bare = lexer.sub(lambda token: token[0].replace("\n", " "), text), "".join(pieces) + stray.sub(STRAY, text[at:])
    lines, marks, at = [], [], 0
    for line in words.split("\n"):
        marks += [len(lines)] * cuts.count(at)
        said = bare[at:at + len(line)].rstrip(f" \t\r{NOTE}")
        shown = (line[:len(said)] or line).expandtabs().rstrip()
        said = said.lstrip(f" \t{NOTE}")
        if suffix in SETTINGS | YAML and said.startswith(("#", ";")):
            said = ""
        elif suffix in TEXTS and said.startswith(("```", "~~~")):
            said = STRAY  # What stands between two of them is no text of this file.
        lines.append(Line(len(shown) - len(shown.lstrip()), shown.strip(), said))
        at += len(line) + 1
    return (lines, marks) if len(marks) == len(cuts) else None


def _groups(lines: Sequence[Line], edge: int, closes: re.Pattern[str], most: int = 0) -> list[list[Line]] | None:
    """Lines in groups: one that stands at the edge, and those that belong to it. It ends where one stands further left. Nothing where a group is not whole."""
    found: list[list[Line]] = []
    inside = 0
    for line in lines:
        if not line.words:
            continue
        if line.depth < edge and not inside:
            break
        if inside or line.depth > edge or closes.match(line.bare) or line.bare == "{" and found and found[-1][-1].bare[-1:] not in (",", ";", "}", ""):
            if not found:
                return None
            found[-1].append(line)
        elif most and len(found) == most:
            break
        else:
            found.append([line])
        inside += sum(line.bare.count(mark) for mark in "([{") - sum(line.bare.count(mark) for mark in ")]}")
        if inside < 0:
            return None
    return None if inside else found


def _bare(group: list[Line]) -> str:
    return " ".join(line.bare for line in group if line.bare)


def _closes(bare: str, at: int) -> bool:
    """Whether the bracket at one place is closed only at the end."""
    inside = 0
    for place, mark in enumerate(bare[at:], at):
        inside += (mark in "([{") - (mark in ")]}")
        if not inside:
            return bare[place + 1:] in ("", ";")
    return False


def _key(line: Line) -> str:
    """What stands before the `:`, the `=` or the `=>` of an entry."""
    inside = 0
    for at, mark in enumerate(line.bare):
        inside += (mark in "([{") - (mark in ")]}")
        if not inside and mark in ":=" and line.bare[at + 1:at + 2] not in (":", "=") and line.bare[at - 1:at] not in (":", "=", "!", "<", ">"):
            return line.words[:at].strip()
    return ""


class Place:
    """Where both sides added lines: how far left these begin, what they stand in, and what is right above and below."""

    def __init__(self, above: list[Line], below: list[Line], edge: int, suffix: str) -> None:
        self.edge, self.suffix, self.closes = edge, suffix, ENDS if suffix in ENDED else CLOSES
        self.gap, self.touched = not above or not above[-1].words, bool(below and below[0].words)
        self.near, self.after = (next((line for line in lines if line.words), NONE) for lines in (reversed(above), below))
        at = next((at for at in range(len(above) - 1, -1, -1) if above[at].bare and above[at].depth < edge), -1) if edge else -1
        self.holder, self.held = (above[at], above[at].bare) if at >= 0 else (NONE, "")
        self.beside = above[at + 1:]
        if self.held == "{" and at:
            self.held = f"{above[at - 1].bare} {{"
        self.above, self.below = self._last(above), (_groups(below, edge, self.closes, 1) or [[]])[0]
        self.around = []  # What the holder stands in, and so on
        if suffix in YAML:
            for line in reversed(above):
                if line.words and line.depth < edge:
                    edge = line.depth
                    self.around.append(line)

    def _last(self, above: list[Line]) -> list[Line]:
        """The last whole one above, or nothing."""
        for at in range(len(above) - 1, max(-1, len(above) - 500), -1):
            if above[at].words and above[at].depth < self.edge:
                break
            if above[at].words and above[at].depth == self.edge and not self.closes.match(above[at].bare) and above[at].bare != "{" and (
                    groups := _groups(above[at:], self.edge, self.closes)):
                return groups[-1]
        return []

    def leads(self, group: list[Line]) -> bool:
        """Whether it is no entry, but says something of the next one, such as a comment or a decorator."""
        return not (bare := _bare(group)) or self.suffix in CODE - STYLES - SETTINGS and bool(LEADS.match(bare))

    def sort(self, group: list[Line]) -> str:
        """What sort of entry a group is, or nothing where it is not plainly a whole one."""
        if not group or self.leads(group):
            return ""
        first, bare, last = group[0].words, _bare(group), next((line.bare for line in reversed(group) if line.bare), "")
        if self.suffix in YAML:
            whole = all(line.words.count(mark) % 2 == 0 for line in group if line.depth == self.edge for mark in "\"'")
            return "" if not whole else "item" if first.startswith("- ") else "key" if YAML_KEY.match(first) else ""
        if self.suffix in SETTINGS and not (self.suffix == ".toml" and last.endswith(",")):
            return "" if STRAY in bare or last.endswith("\\") else "tables" if first.startswith("[[") else "table" if first.startswith("[") else "pair" if PAIR.match(first) else ""
        if self.suffix in TEXTS:
            return "row" if ROW.match(first) else "item" if ITEM.match(first) else "word" if self.suffix == ".txt" and len(group) == 1 and WORD.match(first) else ""
        if STRAY in bare:
            return ""
        if self.suffix in TAGS and (tag := ELEMENT.match(bare)):
            marks = re.findall(rf"<(/?){re.escape(tag[1])}(?=[\s/>])", bare)
            return "element" if bare.endswith("/>") or VOID.match(bare) or marks.count("") == marks.count("/") else ""
        if self.suffix in STYLES:
            return "import" if IMPORT.match(bare) and bare.endswith(";") else "definition" if RULE.match(bare) else "declaration" if DECLARATION.match(bare) else ""
        return "" if self.suffix not in CODE else self._listed(group[0], bare) if last.endswith(",") else self._statement(group, bare, last)

    def _listed(self, first: Line, bare: str) -> str:
        """One of a list whose entries each end with a comma."""
        if re.match(r"\.\.|\*", bare):
            return ""  # What goes before it and after it counts.
        if "=>" in first.bare and (key := first.bare[:len(_key(first))]) and first.bare[len(key):].lstrip().startswith("=>") and not all(
                ARM.match(part.strip()) for part in key.split("|")):
            return ""  # It may take what the other one is for.
        named = re.match(r"\w+\s*=(?!=)", bare) and not re.search(r"\b(?:class|def)\b", self.held)  # An argument, which may stand anywhere
        held = LIST.search(self.held) or self.suffix in _changed_file.PYTHON and self.held.endswith("(") and (named or TUPLE.search(self.held))
        return "entry" if held else ""

    def _statement(self, group: list[Line], bare: str, last: str) -> str:
        """One of those that a file or a block holds one after the other."""
        if found := CASE.match(bare):
            deep = min((line.depth for line in group if line.bare and line.depth > self.edge), default=0)
            ends = next((line.bare for line in reversed(group) if line.depth == deep and line.bare and not self.closes.match(line.bare)), "")
            whole = deep and (LEAVES.match(ends) or self.suffix in NO_FALL and ends != "fallthrough")
            return "case" if whole and not BINDS[self.suffix in _changed_file.PYTHON].search(found[1]) else ""
        if UNFINISHED.search(last):
            return ""
        if IMPORT.match(bare):
            return "" if self.suffix in _changed_file.PYTHON and re.search(r"__future__|\*", bare) else "import"
        if self.suffix == ".go" and re.match(r"import\s*\($", self.held) and re.match(r"(?:[\w.]+\s+)?\"+$", bare):
            return "import"
        if DEFINES.match(bare) or TEST.match(bare):
            whole = (group[-1].depth > self.edge if self.suffix in _changed_file.PYTHON else last[-1] in "};)" if self.suffix not in ENDED else
                     last == "end" and sum(line.depth == self.edge for line in group) == 2)
            return "definition" if whole else ""
        if CONSTANT.match(bare):
            return "definition" if not self.edge else ""
        if (found := CALL.match(bare)) and _closes(bare, found.end() - 1):
            if ROUTE.match(found[2]) and ROUTER.match(found[1]) and re.match(r"\"+\s*,", bare[found.end():]):
                return f"route {found[1]}"
            return f"call {found[1]}{found[2]}" if ADDS.match(found[2]) else ""
        return "definition" if METHOD.match(bare) and not CONTROLS.match(bare) and (not self.edge or HOLDS_METHODS.search(self.held)) else ""

    def entries(self, side: list[Line]) -> list[Entry]:
        """The entries of one side, or nothing where one is not plainly whole."""
        if not next((line.bare for line in reversed(side) if line.words), ""):
            return []  # It ends with a comment, which speaks of what comes next.
        found, lead = [], []
        for group in _groups(side, self.edge, self.closes) or []:
            if self.leads(group):
                lead += group
            elif found and found[-1].sort.startswith("table") and not group[0].words.startswith("["):
                lead = []  # A line of that table
            elif sort := self.sort(group):
                found.append(_entry(sort, lead, group))
                lead = []
            else:
                return []
        return [] if lead else found

    def takes(self, sort: str) -> bool:
        """Whether entries of that sort plainly belong here, one after the other."""
        near, after, above, below = self.near, self.after, self.sort(self.above), self.sort(self.below)
        first = near is self.holder  # Of what they stand in
        if near.bare.endswith("\\") or not (near.bare or self.gap) or self.leads(self.above or [near]) and _bare(self.above):
            return False  # It goes on in the next line, or speaks of it alone.
        if after.depth > self.edge or sort == "key" and after.words[:2] in ("-", "- "):
            return False  # It belongs to one of them.
        if self.suffix in YAML:
            if any(YAML_TEXT.match(line.words) for line in self.around):
                return False
            holds, dashes = self.holder is NONE or bool(YAML_HOLDER.match(self.holder.words)), re.match(r"(?:- +)+", self.holder.words)
            if sort == "key":
                return holds or bool(dashes) and len(dashes[0]) + self.holder.depth == self.edge
            return above == "item" or holds and (first or bool(YAML_HOLDER.match(near.words)))
        if sort.startswith("table"):
            return after.words[:1] in ("", "[")
        if sort == "row":
            return not self.gap and bool(above == sort or HEADED.match(near.words)) and not HEADED.match(after.words)
        if self.suffix in TEXTS:
            # Below another one, and then no line may follow that goes on with the last item, or above the first one.
            return below == sort if self.gap else above == sort and (below == sort or sort == "word" or not self.touched)
        if sort == "entry":  # An argument may stand as far left as its call, and then something else is above it.
            beside = _groups(self.beside, self.edge, self.closes)
            return beside is not None and all(self.leads(group) or re.search(r",$|=>.*\}$", _bare(group)) for group in beside)
        if sort == "case":
            return above == "case" or first
        if sort == "element":
            return (above == "element" or first) and (after is NONE or below == "element" or bool(CLOSES.match(after.bare)))
        chained = sort.startswith(("call .", "route ."))
        if self.suffix not in STYLES and after.depth == self.edge and re.match(r"[.?:&|+*%=,{]", after.bare) and not chained:
            return False
        if sort.startswith(("call", "route")):
            return sort in (above, below)
        return sort in ("declaration", "pair") or self.gap or near.depth != self.edge or near.bare[-1:] in (";", "}", ")", "]") or above in ("definition", "import")


def _entry(sort: str, lead: list[Line], group: list[Line]) -> Entry:
    words, first, bare = " ".join(line.words for line in group), group[0].words, _bare(group)
    if sort == "import":
        return Entry(sort, {first, *BOUND.findall(re.sub(r"^.*?\b(?:import|use)\b", "", bare))} - {"self"}, set())
    if sort == "definition":
        found = DEFINES.match(bare) or CONSTANT.match(bare) or METHOD.match(bare)
        called = {"".join(filter(None, found.groups())) if found else "", *re.findall(r"^export default\b", bare)} - {""}
        about = {*ABOUT.findall(" ".join(line.words for line in lead)), *(ABOUT.findall(first) if TEST.match(bare) else ())}
        return Entry(sort, {first, *called, *NUMBER.findall(first), *about}, about)
    named, about = CALLED.get(sort.split()[0]), {*ABOUT.findall(words), *INNER.findall(words)}
    found = named and named.match(first if named in (ITEM, PAIR, ROW, WORD, YAML_KEY) else bare)
    keys = [*(found.groups() if found else ()), *(re.split(r"[,|]", re.sub(r"^case\s+|:.*", "", first)) if sort == "case" else ())]
    if sort == "entry":
        keys += [re.sub(r"(?<=.)\s*[({].*|^\w+\s+(?=\w)", "", part.strip()) for part in _key(group[0]).split("|")]
    return Entry(sort, {first, *(key.strip(" \"'`?[]") for key in keys if key), *NUMBER.findall(words), *about}, about)


def _meet(one: str, other: str) -> bool:
    """Whether they are two routes of which one can take what the other is for."""
    parts, others = one.strip("/").split("/"), other.strip("/").split("/")
    for part, beside in zip(parts, others, strict=False):
        if REST.match(part) or REST.match(beside):
            return True
        if part != beside and not ANY.match(part) and not ANY.match(beside):
            return False
    return len(parts) == len(others)


def _together(lines: list[Line], start: int, middle: int, stop: int, suffix: str) -> bool:
    one, other = lines[start:middle], lines[middle:stop]
    edge = min((line.depth for line in (*one, *other) if line.words), default=0)
    place = Place(lines[:start], lines[stop:], edge, suffix)
    if not (mine := place.entries(one)) or not (theirs := place.entries(other)) or len(sorts := {entry.sort for entry in (*mine, *theirs)}) > 1:
        return False
    if suffix in TEXTS and not all(line.words for line in (*one, *other)):
        return False
    return place.takes(sorts.pop()) and not any(
        entry.names & beside.names or suffix not in TEXTS and any(_meet(a, b) for a in entry.about for b in beside.about) for entry in mine for beside in theirs)


def together(before: bytes, one: bytes, other: bytes, after: bytes, name: str) -> bool:
    """Whether both can stand there, the lines of the other side after those of the first. Where that is not plain, somebody has to look."""
    suffix = ".txt" if re.match(r"\.\w*ignore$|\.env\b", name) else PurePosixPath(name).suffix.lower()
    parts = [part.decode("latin-1") for part in (before, one, other, after)]
    if suffix not in CODE | SETTINGS | TAGS | TEXTS | YAML or any(len(line) > _changed_file.MAX_LINE for part in parts[1:3] for line in part.split("\n")):
        return False
    if not (read := _read("".join(parts), list(itertools.accumulate(map(len, parts)))[:3], suffix)):
        return False
    lines, (start, middle, stop) = read
    if sum(line.bare.count(STRAY) for line in lines[:start]) % 2:
        return False  # Inside a string of a kind that nobody knows here, such as a raw one, or inside an example
    up = down = 0  # Git may show the same change a few lines further up or down.
    while up < start and lines[start - up - 1] == lines[middle - up - 1] == lines[stop - up - 1]:
        up += 1
    while stop + down < len(lines) and lines[start + down] == lines[middle + down] == lines[stop + down]:
        down += 1
    return any(_together(lines, start + by, middle + by, stop + by, suffix) for by in range(-up, down + 1))
