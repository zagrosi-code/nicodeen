"""Find the text that a name stands for, as far as the code proves it.

`const ORDERS = "/orders"` proves it where the file gives that name nothing else and the use stands in the same block. A parameter,
what a loop takes in turn or a second value may be anything: such a name stays a name."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterator
import re
import sys

from ..testing import line_mutants as _line_mutants
from .scanned_code import Code

OWN = frozenset({"this", "self", "cls", "static", "Self"})
SCRIPTS, INDENTED = _line_mutants.SCRIPTS, frozenset({".py", ".rb"})
METHODS = SCRIPTS | {".java", ".cs", ".dart", ".c", ".cc", ".cpp", ".h", ".hpp"}  # Where `start(name) {` makes a function without a word that says so.
HIDDEN = SCRIPTS | {".py", ".php", ".rs"}  # Where a name alone does not reach what stands in the class around it.
HANDS = frozenset({".py", ".rs", ".java", ".kt", ".kts", ".scala", ".cs", ".groovy"})  # Where `name=` in a call says what is handed over.
PAIRED = frozenset({".py", ".rb", ".go"})  # Where `a, b = c` gives both names a value.
NO_ARROWS = frozenset({".php", ".rb", ".rs"})  # Where `=>` stands between a key and its value.
_HOLDERS = "class|enum|interface|object|struct|module|namespace|trait|impl|extension|record|mod"
_ENDS = (r"(?:\.(?:freeze\b|(?:to_string|to_owned|into)\(\)))?(?:\s+as\s+(?:const|string)\b)?[ \t]*(?:[;)\]}%s]|\Z"
         r"|\n(?!\s*(?:[-+*/%%.?&|<>=]|(?:as|if|or|and|unless|else)\b)))")

ASSIGNED = re.compile(r"[?!]?\s*(?::(?![:=])[^=\n,;(){}]*(?:[<\[(][^=\n;{}]*[>\])][^=\n,;(){}]*)?|(?P<typed>[ \t]+[\w.*\[\]]+(?=[ \t]*=)))?(?P<how>:|[-+*/%.|&^?]{1,2})?=(?![=>~])\s*")
PAIR = re.compile(r"[ \t]*(?:,[ \t]*[\w$*.]+[ \t]*)+:?=(?![=>])")
WHOLE = {True: re.compile(_ENDS % ""), False: re.compile(_ENDS % ",")}  # What ends a text's statement, a comma only where that adds nothing to it.
IMPORTED = re.compile(r"\bimport\b[^;\"'()=]*$|(?:^|[\n;])\s*(?:import|from|use|using)\b[^;\"'\n]*$")
REQUIRED = re.compile(r"\s*=\s*(?:await\s+)?(?:require|import)\s*\(")  # `const { API } = require("./paths")`
NAMED = re.compile(rf"\b(?:{_HOLDERS}|def|function\s*\*?|fn|func|fun|type|as|global|nonlocal|catch|except)\s+$|\blambda\b[^:\n]*$"
                   r"|\bfor(?:each)?\b(?:(?!\b(?:in|of)\b)[^=;:\n])*$")
CLOSURE = {".rb": re.compile(r"\|[^|\n]*$"), ".rs": re.compile(r"\|[^|\n]*$")}
TRAILING = re.compile(r"\{\s*(?:\w+\s*,\s*)*$")  # `{ name in … }` of Swift, `{ name, run -> … }` of Kotlin
TAKER = re.compile(r"(?<![\w$.])(?:(?:def|function\s*\*?|fun|fn|catch|foreach)\b\s*(?:<[^()]*>\s*)?[\w$.?!]*|(?:class|record)\s+\w+)\s*(?:<[^()]*>|\[[^()\]]*\])?\s*$|\bfunc\b[^{};\n]*$")
BODY = re.compile(r"\s*(?::\s*[^={};()]{1,120})?\s*(?P<sign>=>|->|\{)")
METHOD = re.compile(r"(?<![\w$])(?!(?:if|for|while|switch|with|return|synchronized|lock|using|try)\s*$)[\w$]+\s*(?:<[^()]*>\s*)?$")
MAKES = re.compile(r"(?<![\w$.])(?:init|constructor)\s*$")  # Swift's and Kotlin's own
APART = re.compile(r"\b(?:const|let|var|val|final)\s*$")
VALUE = re.compile(r"(?:[(,\[:={?|&]|\b(?:return|default))\s*$")  # What stands in front of an object, and not of a block.
HOLDER = re.compile(rf"(?:^|\s)(?:{_HOLDERS})\b\s*(?:<[^{{}};]*>\s*)?(?:[\w$][^;{{}}]*)?$")
OBJECT = re.compile(r"\s*(?::[^=\n]+)?=\s*(?:Object\s*\.\s*freeze\s*\(\s*)?(?=\{)")
MADE = re.compile(r"\s*(?::[^=\n]+)?=\s*(?:new\s+)?(?:\w+\.)*(?P<kind>[A-Z]\w*)\s*\(")  # `settings = Settings()`
EXPORTED = re.compile(r"\b(?:module\s*\.\s*exports\s*=|export\s+default)\s*(?:Object\s*\.\s*freeze\s*\(\s*)?(?=\{)")
Block = tuple[int, int]  # From where to where it goes, without its brackets.


def _places(code: Code, name: str) -> Iterator[Block]:
    """Where a name stands by itself: `name`, but not `order.name`."""
    for match in re.finditer(rf"(?<![\w$@]){re.escape(name)}(?![\w$])", code.bare):
        before = code.bare[max(0, match.start() - 40):match.start()].rstrip()
        if before.endswith("...") or not before.endswith((".", "::", "->")):
            yield match.span()


def _literal(code: Code, start: int, end: int | None = None) -> str | None:
    """The text that stands here, where nothing is added to it before its statement ends."""
    quote = code.bare[start:start + 1]
    close = code.bare.find(quote, start + 1) if quote in ("'", '"', "`") else -1
    if close < 0 or "\n" in code.text[start:close]:
        return None
    whole = WHOLE[code.suffix in PAIRED].match(code.bare, close + 1) if end is None else not code.bare[close + 1:end].strip()
    return code.text[start + 1:close] if whole else None


def _takes(code: Code, opening: int) -> bool:
    """Whether these are the parameters of a function, so that each of its callers says what they are."""
    front = code.bare[max(0, opening - 200):opening]
    if TAKER.search(front):
        return True
    body = BODY.match(code.bare, code.closing[opening] + 1)
    return bool(body) and (bool(METHOD.search(front) if code.suffix in METHODS else MAKES.search(front)) if body["sign"] == "{" else code.suffix not in NO_ARROWS)


def _gives(code: Code, start: int, end: int) -> str:
    """What this place does to the name on it: it is `assigned` a value or `imported`, or `bound` to what may be anything. "" where it is only used."""
    inner, line = next(code.around(start), None), code.bare[max(code.bare.rfind("\n", 0, start) + 1, start - 300):start]
    behind = code.bare[end:end + 200]
    if code.suffix in SCRIPTS and REQUIRED.match(behind):
        return "imported"
    if (assigned := ASSIGNED.match(code.bare, end)) and (code.suffix == ".go" or not assigned["typed"]):
        if start in code.attributes:
            return ""
        if inner is None or code.bare[inner] != "(" or re.search(r"\b(?:const|var)\s*$", code.bare[max(0, inner - 10):inner]):
            return "assigned"
        return "bound" if assigned["how"] == ":" or code.suffix not in HANDS or _takes(code, inner) else ""
    if IMPORTED.search(line):
        return "imported"
    if (NAMED.search(line) or code.suffix not in NO_ARROWS and re.match(r"\s*(?:=>|->)", behind) or line.endswith("&") and code.suffix == ".go"
            or code.suffix in PAIRED and (inner is None or code.bare[inner] == "{") and PAIR.match(behind)
            or code.suffix in CLOSURE and CLOSURE[code.suffix].search(line) and re.match(r"[^|\n]*\|", behind)
            or TRAILING.search(line) and re.match(r"\s*(?:,\s*\w+\s*)*(?:->|in\b)", behind)):
        return "bound"
    for opening in code.around(start):
        kind, front, close = code.bare[opening], code.bare[max(0, opening - 200):opening], code.closing[opening] + 1
        if IMPORTED.search(front):
            return "imported"
        if kind == "{" and code.suffix in SCRIPTS and REQUIRED.match(code.bare, close):
            return "imported"
        if kind == "(" and _takes(code, opening) or APART.search(front) or re.match(r"\s*(?:=(?![=>])|(?:of|in)\b)", code.bare[close:close + 40]) and not re.search(r"[\w$)\]]\s*$", front):
            return "bound"  # `const { path } = hook`, `[a, name] = pair`
        if kind == "{" and (opening == inner and re.match(r"\s*\??:(?!:)", behind) or not VALUE.search(front)):
            break  # It names an entry, or stands in what a block does.
    return ""


def _below(code: Code, start: int, depth: int) -> int:
    """Where the block ends whose first line begins here, in a language that marks blocks by blanks."""
    return next((at for at, indent in code.margins[bisect_right(code.margins, (start, sys.maxsize)):] if indent <= depth), len(code.bare))


def block_around(code: Code, at: int) -> tuple[int, int, str]:
    """The block around a place, from where to where it goes and how it begins; the whole file at its top."""
    if code.suffix not in INDENTED:
        opening = next((opening for opening in code.around(at) if code.bare[opening] == "{"), None)
        return (0, len(code.bare), "") if opening is None else (opening + 1, code.closing[opening], code.bare[max(0, opening - 300):opening])
    above = code.margins[:bisect_right(code.margins, (at, sys.maxsize))]
    depth = above[-1][1] if above else 0
    for start, indent in reversed(above):
        if indent < depth:
            header, depth = code.bare[start:code.bare.find("\n", start)].lstrip(), indent
            if code.suffix != ".py" or re.match(r"(?:async\s+def|def|class)\b", header):
                return start, _below(code, start, indent), header
    return 0, len(code.bare), ""


def _holds(code: Code, header: str) -> bool:
    """Whether a block that begins so is a class, or another thing that holds what belongs to it."""
    return bool(re.match(r"(?:class|module)\b", header) if code.suffix in INDENTED else HOLDER.search(header))


def _directly(code: Code, at: int, start: int) -> bool:
    """Whether a place stands in the block that begins here, and not deeper."""
    inner = next(code.around(at), -1)
    return inner == start - 1 if code.suffix not in INDENTED else inner < start and block_around(code, at)[0] == start


def _given(code: Code, name: str) -> list[tuple[str, int, int]]:
    """Each place where a file gives a name something, and how. What it gives a name in a class is a `member` of that class."""
    if name not in code.known:
        found = code.known[name] = []
        for start, end in _places(code, name):
            if how := _gives(code, start, end):
                block, _, header = block_around(code, start)
                found.append(("member" if how == "assigned" and _holds(code, header) and _directly(code, start, block) else how, start, end))
    return code.known[name]


def _text(code: Code, end: int) -> str | None:
    """The text that a name is given which ends here."""
    return _literal(code, given.end()) if (given := ASSIGNED.match(code.bare, end)) and given["how"] in (None, ":") else None


def _reach(code: Code, how: str, start: int, end: int) -> Block:
    """From where to where a name stands for what it is given here: in the block around that, and where a function takes it, in that function."""
    opening = next(code.around(start), None)
    if how == "bound" and code.suffix not in INDENTED:
        if opening is not None and code.bare[opening] == "(" and _takes(code, opening):
            first, body = opening, BODY.match(code.bare, code.closing[opening] + 1)
        else:
            first, body = start, re.compile(r"\s*(?P<sign>=>)").match(code.bare, end)
        if body and code.bare[body.start("sign")] == "{":
            return first, code.end(body.start("sign"))
        if body:
            inside = body.end() + len(re.match(r"\s*", code.bare[body.end():body.end() + 200])[0])
            return first, code.end(inside) if code.bare[inside:inside + 1] == "{" else inside + len(code.block(inside))
    if how == "bound" and opening is not None and code.python and _takes(code, opening):
        first = code.bare.rfind("\n", 0, opening) + 1
        return first, _below(code, first, len(code.bare[first:]) - len(code.bare[first:].lstrip()))
    return block_around(code, start)[:2]


def in_force(code: Code, name: str, at: int) -> tuple[str, int, int] | None:
    """How and where a file gives a name what it stands for at a place: the closest block around the place decides, and in it what stands last before the place."""
    held = [(max(first, 0), start <= at, start, (how, start, end)) for how, start, end in _given(code, name) if how != "member" for first, last in [_reach(code, how, start, end)] if first <= at < last]
    return max(held)[3] if held else None


def _reaches(code: Code, start: int, at: int | None) -> bool:
    """Whether what a name is given at one place still stands for it at another, or at the file's top."""
    first, last, _ = block_around(code, start)
    return first <= at < last if at is not None else first == 0


def bound(code: Code, name: str) -> bool:
    """Whether a file gives a name anything by itself, apart from what it imports."""
    return any(how in ("assigned", "bound") for how, _, _ in _given(code, name))


def _constant(code: Code, name: str, at: int | None) -> str | None:
    """The one text that a file gives a name which stands by itself."""
    given = [one for one in _given(code, name) if one[0] != "member" or code.suffix not in HIDDEN]
    texts = {_text(code, end) if how in ("assigned", "member") else None for how, _, end in given}
    return texts.pop() if len(texts) == 1 and any(_reaches(code, start, at) for _, start, _ in given) else None


def _member(code: Code, block: Block, name: str) -> str | None:
    """The one text that a class, an enumeration or an object gives a name in it."""
    if code.bare[block[0] - 1:block[0]] == "{" and (entry := code.entries(block[0] - 1).get(name)) and code.bare[:entry[0]].rstrip().endswith(":"):
        return _literal(code, *entry)
    texts = {_text(code, end) for start, end in _places(code, name) if block[0] <= start < block[1] and ASSIGNED.match(code.bare, end) and _directly(code, start, block[0])}
    return texts.pop() if len(texts) == 1 else None


def _own(code: Code, name: str, at: int) -> str | None:
    """The text of `this.NAME`, where the class around this place gives it one, and nothing else in the file does another."""
    texts = {_text(code, end) for how, _, end in _given(code, name) if how == "member"}
    if len(texts) != 1 or re.search(rf"\b(?:this|self|cls)\s*\.\s*{re.escape(name)}\s*(?::[^=\n]+)?[-+*/|&?.]{{0,2}}=(?![=>])", code.bare):
        return None
    start, end, header = block_around(code, at)
    while header and not _holds(code, header):
        start, end, header = block_around(code, start - 1)
    return texts.pop() if header and any(how == "member" and _directly(code, place, start) for how, place, _ in _given(code, name)) else None


def _holder(code: Code, name: str, at: int | None) -> Block | None:
    """What a class, an enumeration or an object holds that a file calls so, or the class of what it calls so."""
    given = _given(code, name)
    if len(given) != 1 or given[0][0] == "imported" or not _reaches(code, given[0][1], at):
        return None
    _, start, end = given[0]
    if re.search(rf"\b(?:{_HOLDERS})\s+$", code.bare[max(0, start - 40):start]):
        if code.suffix in INDENTED:
            first, depth = code.margins[bisect_right(code.margins, (start, sys.maxsize)) - 1]
            return first, _below(code, first, depth)
        opened = re.compile(r"[^;{}]*\{").match(code.bare, end)
        return (opened.end(), code.end(opened.end() - 1)) if opened else None
    if opened := OBJECT.match(code.bare, end):
        return opened.end() + 1, code.end(opened.end())
    made = MADE.match(code.bare, end)
    return _holder(code, made["kind"], None) if made and made["kind"] != name else None


def _entry(code: Code, block: Block | None, names: list[str]) -> str | None:
    """The text of `orders.list` in an object that holds others."""
    for name in names[:-1]:
        entry = code.entries(block[0] - 1).get(name) if block and code.bare[block[0] - 1:block[0]] == "{" else None
        block = (entry[0] + 1, code.end(entry[0])) if entry and code.bare[entry[0]] == "{" else None
    return _member(code, block, names[-1]) if block else None


def text_of(code: Code, name: str, at: int | None = None) -> str | None:
    """The text that a name, `this.NAME` or `Holder.NAME` has at a place of a file, or at its top. None where the file does not prove it."""
    head, *rest = re.split(r"\.|::", name)
    if head in OWN:
        return _own(code, rest[0], at) if len(rest) == 1 and at is not None else None
    return _entry(code, _holder(code, head, at), rest) if rest else _constant(code, head, at)


def handed_out(code: Code, name: str) -> str | None:
    """The text that a file gives others under a name: one of its top, or an entry of the object that a script exports."""
    text = text_of(code, name)
    if text is None and code.suffix in SCRIPTS:
        if given := EXPORTED.search(code.bare):
            return _entry(code, (given.end() + 1, code.end(given.end())), name.split("."))
        texts = {_text(code, match.end()) for match in re.finditer(rf"\bexports\s*\.\s*{re.escape(name)}(?![\w$])", code.bare) if ASSIGNED.match(code.bare, match.end())}
        return texts.pop() if len(texts) == 1 else None
    return text
