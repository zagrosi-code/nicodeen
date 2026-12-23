"""Small mistakes in languages nicodeen has no parser for, made on one line of text, outside comments and strings.

One that does not compile fails the tests and so counts as noticed. That can hide a gap in the tests, never invent one."""

from __future__ import annotations

from collections.abc import Iterator
import re

# Languages in which '…' is a string. Elsewhere it holds one letter, and in Rust 'a names a lifetime.
QUOTED = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte", ".astro", ".php", ".rb", ".dart", ".groovy"})
SUFFIXES = QUOTED | {".java", ".kt", ".kts", ".scala", ".go", ".rs", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".swift"}
BARE = frozenset({".go", ".rs", ".swift", ".rb"})  # A condition stands there without brackets.
LONGEST = 400  # Characters of a line; longer ones are generated or data.

_COMMENT = {".rb": r"#(?!\{)[^\n]*|^=begin[\s\S]*?^=end", ".php": r"/\*[\s\S]*?\*/|(?://|#(?!\[))[^\n]*"}
_STRING = r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`|'
_WORD = r"'(?:\\.|[^'\\\n])*'"
_LETTER = r"'(?:\\[^'\n]{1,8}|[^'\\\n])'"
_PATTERN = r"|(?:(?<=[=(,:\[!&|?{};\n])[ \t]*|(?<=return ))/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/"

_KEYWORDS = ("await|case|catch|class|const|constructor|def|do|else|elsif|for|fn|foreach|fun|func|function|guard|if|import|let|lock|match|new|package|private|"
             "protected|public|require|return|static|super|switch|synchronized|unless|until|use|using|val|var|when|while")
_NAME = r"[\w$]+(?:(?:\?\.|\.|::|->|&\.)[\w$]+|\[[^\]]*\]|\([^()]*\))*"
DROPPED = re.compile(rf"(?:(?:await|defer|go|yield)\s+)?(?!(?:{_KEYWORDS})\b){_NAME}[!?]?\(.*\)\??;?"  # A call whose result goes unused,
                     r"|(?:throw|raise)\b.*"  # an error that is raised,
                     r"|(?:@?[\w$]+(?:(?:\.|::|->)[\w$]+|\[[^\]]*\])+|@\w+)\s*(?:[-+*/%|&^]|\|\||&&|\?\?|<<|>>)?=(?![=>~]).*")  # or a value that is stored.
LOGS = re.compile(r"(?:await\s+)?(?:console|log|logger|logging|slog|tracing|fmt\.Print\w*|System\.(?:out|err)|e?println!?|print|puts|p|debug|dbg!|var_dump|error_log)\b", re.IGNORECASE)
NOTHING = {".rb": "nil", ".swift": "_ = 0"}  # What stands in for a line that is gone; elsewhere a semicolon.
RUNS_ON = re.compile(r"(?:[(,\[=+\-*/%&?<.:]|=>|\|\||\s\||\breturn|\bawait)$")  # The line before one that is only part of a statement.
CASE = re.compile(r"(?:case\b.*|default\s*):$")
GOES_ON = re.compile(r"[)\],.?:&|+*/%=]|->")  # How the line after such a part begins.
BRACKETED = re.compile(r"\b(?:else)?(?:if|while)\s*\(")
CONDITION = re.compile(r"(?:^|\s)(?:els)?(?:if|unless|while|until|guard)\s+")
CONDITION_ENDS = re.compile(r"\{|=>|(?:else\s*\{|then\b|do\s*$)")
NAMES_IT = re.compile(r"(?:let|var|case)\b")  # A condition that takes a value apart cannot be turned around.
RETURNED = re.compile(r"return\s+(?!(?:null|undefined|nil)\b)([^\s;].*?);?$")
OPPOSITES = {"===": "!==", "!==": "===", "==": "!=", "!=": "==", "<": "<=", "<=": "<", ">": ">=", ">=": ">", "&&": "||", "||": "&&",
             "true": "false", "false": "true", "+": "-", "-": "+", "*": "/", "/": "*"}
SWAPPED = tuple(map(re.compile, (r"(?<![=!<>])[=!]==?(?![=>])", r"(?<=\s)[<>]=?(?=\s)", r"&&|\|\|", r"\b(?:true|false)\b",
                                 r"(?<=[\w)\]\"'`] )[-+*/](?= [\w($\"'`])")))
NO_SUM = re.compile(r"class\b[^{]*$|(?:import|export)\s*\*")  # `class A < B` and `import * as x` hold no operators.
NUMBER = re.compile(r"(?<=[<>=+\-*/%] )\d{1,4}(?![\w.])|(?<=\[)\d{1,3}(?=\])")  # One that is compared, counted with or picks a place.


def code(text: str, suffix: str) -> str:
    """The text with comments blanked and the inside of strings covered, every character in its place."""
    comment = _COMMENT.get(suffix, r"/\*[\s\S]*?\*/|//[^\n]*")
    pattern = re.compile(rf"(?P<comment>{comment})|{_STRING}{_WORD if suffix in QUOTED else _LETTER}{_PATTERN if suffix in QUOTED else ''}", re.MULTILINE)

    def cover(match: re.Match[str]) -> str:
        found = match[0]
        if match["comment"] is not None:
            return re.sub(r"[^\n]", " ", found)
        return found[0] + re.sub(r"[^\n]", "_", found[1:-1]) + found[-1]

    return pattern.sub(cover, text)


def _condition(row: str, suffix: str) -> tuple[int, int] | None:
    """Where the condition of an `if` or a loop stands, when this line holds all of it."""
    bare = suffix in BARE
    if (found := (CONDITION if bare else BRACKETED).search(row)) is None:
        return None
    start, depth = found.end(), 0
    for end in range(start, len(row)):
        if not depth and (CONDITION_ENDS.match(row, end) or row[end] == "," and suffix == ".swift" if bare else row[end] == ")"):
            break
        depth += (row[end] in "([") - (row[end] in ")]")
        if bare and not depth and row[end] == ";":  # Go sets a value first: if err := f(); err != nil {
            start = end + 1
    else:
        if depth or not bare:
            return None
        end = len(row)
    start, end = start + len(row[start:end]) - len(row[start:end].lstrip()), start + len(row[start:end].rstrip())
    return (start, end) if start < end and not NAMES_IT.match(row, start) else None


def _near(rows: list[str], index: int, step: int) -> str:
    """The next line in one direction that holds code."""
    while 0 <= (index := index + step) < len(rows):
        if found := rows[index].strip():
            return found
    return ""


def _line(text: str, rows: list[str], index: int, start: int, suffix: str) -> Iterator[tuple[str, int, int, str]]:
    """(what is then the case, start, end, replacement) for one line, the grossest mistake first."""
    row = rows[index]
    body = row.strip()
    first, last = len(row) - len(row.lstrip()), len(row.rstrip())
    before = _near(rows, index, -1)
    whole = (all(body.count(left) == body.count(right) for left, right in ("()", "[]", "{}"))
             and not (RUNS_ON.search(before) and not CASE.match(before)) and not GOES_ON.match(_near(rows, index, 1)))
    if whole and DROPPED.fullmatch(body) and not LOGS.match(body):
        yield "this line is gone", first, last, NOTHING.get(suffix, ";")
    if span := _condition(row, suffix):
        yield "the condition is turned around", *span, f"!({text[start + span[0]:start + span[1]]})"
    if whole and suffix in QUOTED and (found := RETURNED.match(body)):
        nothing = "nil" if suffix == ".rb" else "null"
        yield f"it returns {nothing}", first + found.start(1), first + found.end(1), nothing
    for pattern in SWAPPED if not NO_SUM.match(body) else ():
        for found in pattern.finditer(row):
            yield f"“{found[0]}” is “{OPPOSITES[found[0]]}”", *found.span(), OPPOSITES[found[0]]
    for found in NUMBER.finditer(row):
        yield f"“{found[0]}” is “{int(found[0]) + 1}”", *found.span(), str(int(found[0]) + 1)


def mistakes(text: str, suffix: str, lines: set[int]) -> dict[int, list[tuple[str, str]]]:
    """For each of the lines, the mistakes to try in order: what is then the case, and the whole text with it."""
    rows = code(text, suffix).split("\n")
    found, start = {}, 0
    for index, row in enumerate(rows):
        if index + 1 in lines and row.strip() and len(row) <= LONGEST:
            made = [(what, text[:start + at] + new + text[start + end:]) for what, at, end, new in _line(text, rows, index, start, suffix)]
            if made:
                found[index + 1] = made
        start += len(row) + 1
    return found
