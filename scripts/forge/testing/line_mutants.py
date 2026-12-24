"""Small mistakes in languages nicodeen has no parser for, made on one line of text, outside comments and strings.

One that does not compile fails the tests and so counts as noticed. That can hide a gap in the tests, never invent one."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
import functools
import re

# Languages in which '…' is a string. Elsewhere it holds one letter, and in Rust 'a names a lifetime.
QUOTED = frozenset({".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte", ".astro", ".php", ".rb", ".dart", ".groovy"})
SUFFIXES = QUOTED | {".java", ".kt", ".kts", ".scala", ".go", ".rs", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".swift"}
BARE = frozenset({".go", ".rs", ".swift", ".rb"})  # A condition stands there without brackets.
LONGEST = 400  # Characters of a line; longer ones are generated or data.
Mistake = tuple[str, tuple[int, int, str]]  # What is then the case, and where in the text it starts, where it ends and what stands there instead.

_MARKUP = frozenset({".html", ".vue", ".svelte", ".astro"})
_TEMPLATES = (".html", ".htm", ".jinja", ".jinja2", ".j2", ".twig", ".njk", ".liquid", ".erb", ".ejs", ".eex", ".heex", ".hbs", ".handlebars", ".cshtml", ".razor", ".jsp", ".tmpl")
_RUBY, _SHELL = (".rb", ".rake", ".ru", ".gemspec", ".cr"), (".sh", ".bash", ".zsh")
_SLASHES = r"/\*[\s\S]*?\*/|(?<!:)//[^\n]*"
_JSX = r"(?:^[ \t]*|(?<=[^=]>)|(?<=\}))\{\s*/\*(?:(?!\*/)[\s\S])*\*/\s*\}"  # Between two tags; behind a condition or an arrow, the braces are an empty block.
_COMMENT = {**dict.fromkeys(_RUBY, r"#(?!\{)[^\n]*|^=begin[\s\S]*?^=end"), ".php": r"/\*[\s\S]*?\*/|(?://|#(?!\[))[^\n]*", ".sql": r"/\*[\s\S]*?\*/|--[^\n]*",
            ".py": r"""#[^\n]*|^[ \t]*[rRuU]?(?:\"{3}[\s\S]*?\"{3}|'{3}[\s\S]*?'{3})(?=[ \t]*(?:#|$))""",  # A string that stands alone says what the code is for.
            **dict.fromkeys((".js", ".jsx", ".tsx"), rf"{_JSX}|{_SLASHES}"), **dict.fromkeys(_MARKUP, rf"<!--[\s\S]*?-->|{_SLASHES}"),
            **dict.fromkeys(_TEMPLATES, r"<!--[\s\S]*?-->|<%(?:#|!?--)[\s\S]*?%>|\{\{!?--[\s\S]*?--\}\}|\{#[\s\S]*?#\}|@\*[\s\S]*?\*@|/\*[\s\S]*?\*/|(?:^|(?<=[;,){}]))[ \t]*//[^\n]*"),
            **dict.fromkeys((".graphql", ".graphqls", ".gql"), r'#[^\n]*|"""[\s\S]*?"""'), ".lua": r"--\[\[[\s\S]*?\]\]|--[^\n]*", **dict.fromkeys((".hs", ".elm"), r"\{-[\s\S]*?-\}|(?<!\S)--[^\n]*"),
            **dict.fromkeys((*_SHELL, ".toml", ".yml", ".yaml", ".txt", ".ps1", ".tf", ".ex", ".exs", ".r", ".jl", ".nim", ".nix", ".pl", ".pm", ".fish", ".env", ".conf", ".cmake", ".mk", ".dockerfile", ""),
                            r"(?<!\S)#[^\n]*")}  # No suffix: Makefile, Gemfile.
_STRING = r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`|'
_WORD = r"'(?:\\.|[^'\\\n])*'"
_LETTER = r"'(?:\\[^'\n]{1,8}|[^'\\\n])'"
# Behind a closing brace or on a line of its own, `/>` ends an element.
_PATTERN = r"|(?:(?<=[=(,:\[!&|?{;~])[ \t]*|(?<=[}\n])[ \t]*(?!/>(?:[\s<)};,]|$))|(?<==>)[ \t]*|(?<=\breturn )|(?<=\bif )|(?<=\bunless )|(?<=\bwhen )|(?<=\band )|(?<=\bor ))/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/"
_PERCENT = r"|(?<![\w)\]])%[rqQwWiI](?:\{[^{}\n]*\}|\[[^\[\]\n]*\]|\([^()\n]*\)|(?P<mark>[|!/])[^\n]*?(?P=mark))"  # Ruby's %r{…} and %w[…]
_TAGGED = {**dict.fromkeys(_RUBY, r"<<(?:[~-][\"'`]?|[\"'`]|(?=[A-Z]))(?P<tag>\w+)"), ".php": r"<<<[ \t]*[\"']?(?P<tag>\w+)",
           **dict.fromkeys(_SHELL, r"(?<!<)<<-?[ \t]*[\"'\\]?(?P<tag>[A-Za-z_]\w*)")}  # A text that runs from the next line to the one with its tag.
_TEMPLATE = re.compile(r"\s*(?:<[A-Za-z!]|@[a-z]|\{\{|\{!!)")  # How a page begins that holds no `<?php`, such as Laravel's.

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
PYTHON_IF = re.compile(r"[ \t]*(?:el)?if\b[ \t]*(.+?)[ \t]*:(?!.*:)")
LEAVES = re.compile(r"(?:return|throw|raise|abort\w*|panic|continue|break|exit|die|halt|redirect\w*|fail\w*|reject|next|(?:res|reply|response|ctx|c|w|http)\.\w+)\b")
NEVER = "the check never stops anything"
RETURNED = re.compile(r"return\s+(?!(?:null|undefined|nil)\b)([^\s;].*?);?$")
OPPOSITES = {"===": "!==", "!==": "===", "==": "!=", "!=": "==", "<": "<=", "<=": "<", ">": ">=", ">=": ">", "&&": "||", "||": "&&",
             "true": "false", "false": "true", "+": "-", "-": "+", "*": "/", "/": "*"}
SWAPPED = tuple(map(re.compile, (r"(?<![=!<>])[=!]==?(?![=>])", r"(?<=\s)[<>]=?(?=\s)", r"&&|\|\|", r"\b(?:true|false)\b",
                                 r"(?<=[\w)\]\"'`] )[-+*/](?= [\w($\"'`])")))
NO_SUM = re.compile(r"class\b[^{]*$|(?:import|export)\s*\*")  # `class A < B` and `import * as x` hold no operators.
NUMBER = re.compile(r"(?<=[<>=+\-*/%] )\d{1,4}(?![\w.])|(?<=\[)\d{1,3}(?=\])")  # One that is compared, counted with or picks a place.

# Where a file that mixes code with a page or a style holds its code.
_SCRIPT = r"<script\b(?![^>]*\btype\s*=\s*[\"'](?!module|text/javascript))[^>]*>([\s\S]*?)</script>"
PARTS = {**dict.fromkeys((".vue", ".svelte"), re.compile(_SCRIPT, re.IGNORECASE)), ".astro": re.compile(rf"\A\s*---[^\n]*\n([\s\S]*?)^---|{_SCRIPT}", re.IGNORECASE | re.MULTILINE),
         ".php": re.compile(r"<\?(?:php\b|=)?([\s\S]*?)(?:\?>|\Z)")}
PAGES = frozenset({".js", ".jsx", ".tsx"})
PAGE_TEXT = re.compile(r"(?<=[^=\-\s]>)[^<>{}=;()]+(?=<[/\w>]|\{)")  # Between two tags.
HANDLER = re.compile(r"(?<![\w$.-])(on[A-Z]\w*)=\{")  # What an element does on a click.
SHOWN = re.compile(rf"(?P<begins>^\s*)?(?(begins)|(?:(?<=[^=\-\s])>|\}})\s*)(?P<value>\{{)(?=\s*(?!(?:{_KEYWORDS})\b)[\w$(!`\[])")  # {total} between two tags.
TYPED = frozenset({".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte", ".astro"})
TYPE = re.compile(r"^[ \t]*(?:export\s+)?(?:declare\b|type\s+[\w$]+\s*(?=[<=])|interface\s+[\w$]+)", re.MULTILINE)
TYPE_RUNS_ON = re.compile(r"(?:[=|&,?:]|\bextends)\s*$")
TYPE_GOES_ON = re.compile(r"\s*(?:[|&?:={]|extends\b)")
SCRIPTS = TYPED | {".js", ".jsx", ".mjs", ".cjs"}
ONE_OF = re.compile(rf"(?!(?:{_KEYWORDS}|null|undefined|true|false)\b)[A-Za-z_$][\w$]*(?:\.[\w$]+)*(?:\([^()]*\))?,?")  # A name in a list, such as what a route asks first.
HOLDS = re.compile(r"\[$|(?<!\bif)(?<!\bfor)(?<!\bwhile)(?<!\bswitch)[\w$)\]>]\s*\($|(?:[=(:,\[?]|=>|&&|\|\||\breturn)\s*\{$")  # What opens a list of values: no import, no parameters.
DEFINES = re.compile(r"\b(?:function|import|export|enum|constructor)\b[^=]*$")
CHOICE = re.compile(r"(?<!\?)\?(?![?.])|(?<!:):(?![:\w])|(?<=[\w)\]]):(?!:)")  # The signs of `a ? b : c`, where `:b` may be a symbol of Ruby.
AT_ONCE = 12  # Lines of a statement that is taken out as one,
FAR = 200  # and of a part of a page.
SIGNS = re.compile(r"[(\[{)\]}]|=>|(?<![=!<>])=(?![=>])")
DECLARED = re.compile(r"\s*(?:export\s+)?(?:declare|let|const|var|private|protected|public|readonly|static|abstract)\b")  # Without a value, such a line gives a type.
NO_VALUE = re.compile(r"\{|(?:null|undefined|void|never|any|unknown|string|number|boolean|[A-Z][\w.]*(?:<.*>)?(?:\[\])?)\s*(?:[,;)=]|$)")  # A block, nothing, or the name of a type.


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


@functools.cache
def _marks(suffix: str) -> re.Pattern[str]:
    """The comments and the strings of a language."""
    quoted = _LETTER if suffix in SUFFIXES - QUOTED else rf"'{{3}}[\s\S]*?'{{3}}|{_WORD}" if suffix == ".py" else _WORD
    tagged = rf"|{_TAGGED[suffix]}[^\n]*\n[\s\S]*?^[ \t]*(?P=tag)\b" if suffix in _TAGGED else "|(?P<tag>(?!))"
    return re.compile(rf"(?P<comment>{_COMMENT.get(suffix, _SLASHES)})|{_STRING}{quoted}{_PATTERN if suffix in QUOTED or suffix in _RUBY else ''}{_PERCENT if suffix in _RUBY else ''}{tagged}", re.MULTILINE)


def _covered(text: str, suffix: str, strings: bool) -> str:
    at = depth = 0

    def cover(match: re.Match[str]) -> str:
        nonlocal at, depth
        found = match[0]
        if suffix == ".py":
            between, at = text[at:match.start()], match.end()
            depth += sum(map(between.count, "([{")) - sum(map(between.count, ")]}"))
        if match["comment"] is not None and (suffix != ".py" or found.lstrip()[:1] == "#" or depth <= 0 and not between.rstrip().endswith("\\")):
            return _blank(found)
        if strings:
            return found
        begin = found.index("\n") if match["tag"] else len(found) - len(found.lstrip()) + 1  # A text in brackets is an argument, however it stands there.
        return found[:begin] + re.sub(r"[^\n]", "_", found[begin:-1]) + ("_" if match["tag"] else found[-1])

    return _marks(suffix).sub(cover, text)


def code(text: str, suffix: str, strings: bool = False) -> str:
    """The text with comments blanked and, unless `strings` stay, the inside of strings covered, every character in its place."""
    if suffix != ".php" or "<?" not in text and not _TEMPLATE.match(text):
        return _covered(text, suffix, strings)
    pieces, at = [], 0  # A page around pieces of code
    for match in PARTS[".php"].finditer(text):
        pieces += _covered(text[at:match.start()], ".html", strings), _covered(match[0], suffix, strings)
        at = match.end()
    return "".join([*pieces, _covered(text[at:], ".html", strings)])


def long_strings(text: str, suffix: str) -> list[tuple[int, int]]:
    """Where strings begin and end that go over several lines, in a text without its comments."""
    return [match.span() for match in _marks(suffix).finditer(text) if "\n" in match[0]]


def _declared(text: str, start: int) -> int:
    """Where a declaration of types that begins there ends."""
    depth = 0
    for at in range(start, len(text)):
        depth += (text[at] in "{([<") - (text[at] in "})]" or text[at] == ">" and text[at - 1] != "=")
        if depth <= 0 and (text[at] == ";" or text[at] == "\n" and not TYPE_RUNS_ON.search(text[max(start, at - 40):at]) and not TYPE_GOES_ON.match(text[at:at + 200])):
            return at
    return len(text)


def _hide(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """The text with these parts of it blanked."""
    pieces, at = [], 0
    for start, end in spans:
        pieces += text[at:start], _blank(text[start:end])
        at = end
    return "".join([*pieces, text[at:]])


def _types(text: str) -> Iterator[tuple[int, int]]:
    at = 0
    while match := TYPE.search(text, at):
        at = _declared(text, match.end())
        yield match.start(), at


def running(text: str, suffix: str) -> str:
    """The covered text without what never runs: the markup around scripts, the words of a page and declarations of types."""
    if suffix in _MARKUP:
        text = _hide(text, (match.span() for match in re.finditer(r"<!--[\s\S]*?-->", text)))
    if (part := PARTS.get(suffix)) and (suffix in _MARKUP or part.search(text)):  # A few lines of PHP may come without their opening tag.
        spans = [match.span(match.lastindex or 0) for match in part.finditer(text)]
        text = _hide(text, zip([0, *(end for _, end in spans)], [*(start for start, _ in spans), len(text)]))
    text = code(text, suffix)
    if suffix in PAGES:
        text = _hide(text, (match.span() for match in PAGE_TEXT.finditer(text)))
    return _hide(text, _types(text)) if suffix in TYPED else text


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


def refusal(rows: list[str], index: int, suffix: str) -> tuple[int, int, str] | None:
    """The condition on which the code leaves at once, as in `if (!user) return`, and what keeps it from leaving."""
    row = rows[index]
    if suffix == ".py":
        span = found.span(1) if (found := PYTHON_IF.match(row)) else None
    else:
        span = _condition(row, suffix)
    if not span or suffix == ".go" and row[slice(*span)] == "err != nil":  # Go refuses a value that nothing reads.
        return None
    asked = row[:span[0]].split()[-1:]
    first = row[:span[0]].strip().rpartition(" ")[0] if suffix == ".rb" else ""  # raise Denied unless admin?
    if not LEAVES.match(first or re.sub(r"^[\s){:]*(?:else\b|then\b)?[\s{]*", "", row[span[1]:]) or _near(rows, index, 1)):
        return None
    stays = asked in (["unless"], ["guard"])
    return *span, str(stays) if suffix == ".py" else str(stays).lower()


def stops(rows: list[str], index: int, suffix: str) -> tuple[int, int, str] | None:
    """What `refusal` finds, unless the line below can be taken out for the same: if (!user) { and then only a throw."""
    found = refusal(rows, index, suffix)
    below = found and not rows[index][found[1]:].strip(" \t){:") and _near(rows, index, 1)
    return None if below and DROPPED.fullmatch(below) else found


def _answer(row: str, before: str) -> int | None:
    """Where the expression begins that an arrow function returns, when it begins on this line and outside brackets."""
    at = 0
    if not before.endswith("=>"):
        depth, stored, arrows = 0, -1, []
        for match in SIGNS.finditer(row):
            if match[0] in "([{":
                depth += 1
            elif match[0] in ")]}":
                depth = max(0, depth - 1)
            elif not depth and match[0] == "=>":
                arrows.append(match.end())
            elif not depth and stored < 0:
                stored = match.end()
        later = [end for end in arrows if end > stored >= 0]
        if not (found := later or ([] if DECLARED.match(row) else arrows)):
            return None
        at = found[0]
    at += len(row[at:]) - len(row[at:].lstrip())
    return at if row[at:] and not NO_VALUE.match(row, at) else None


def _expression(rows: list[str], index: int, at: int) -> int:
    """Where the expression that begins there ends, counted from the start of its line: before a bracket, comma, semicolon
    or colon of a condition that is not its own, or where nothing goes on."""
    depth, asked, above, end = 0, 0, 0, at
    for number in range(index, len(rows)):
        row = rows[number]
        for place in range(at if number == index else 0, len(row)):
            if not depth and row[place] in ")]},;":
                return end
            if not depth and (sign := CHOICE.match(row, place)):
                asked += 1 if sign[0] == "?" else -1
                if asked < 0:
                    return end
            depth += (row[place] in "([{") - (row[place] in ")]}")
            if not row[place].isspace():
                end = above + place + 1
        if row.strip() and not depth and not RUNS_ON.search(row.rstrip()) and not GOES_ON.match(_near(rows, number, 1)):
            break
        above += len(row) + 1
    return end


def _closed(rows: list[str], index: int, at: int) -> int | None:
    """Where the braces end around an expression that begins there, counted from the start of its line."""
    found = re.compile(r"\s*\}").match("\n".join(rows[index:index + FAR]), _expression(rows, index, at))
    return found.end() if found else None


def _statement(rows: list[str], index: int, first: int) -> int | None:
    """Where a call, a stored value or an error ends that begins on this line and goes on below, counted from its start."""
    end = _expression(rows, index, first)
    text = "\n".join(rows[index:index + AT_ONCE])
    if end > len(text) or text[end:end + 1] in tuple(",)]}"):
        return None
    said = re.sub(r"\s+(?=\??\.)", "", " ".join(text[first:end].split()))
    return end if DROPPED.fullmatch(said) and not LOGS.match(said) else None


def _listed(rows: list[str], index: int) -> bool:
    """Whether the bracket that is open around this line holds values, such as the arguments of a call."""
    depth = 0
    for number in range(index - 1, max(-1, index - 41), -1):
        for place in range(len(rows[number]) - 1, -1, -1):
            depth += (rows[number][place] in ")]}") - (rows[number][place] in "([{")
            if depth < 0:
                head = rows[number][:place + 1]
                return bool(HOLDS.search(head)) and not DEFINES.search(head[:-1])
    return False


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
    before, after = _near(rows, index, -1), _near(rows, index, 1)
    begins = not RUNS_ON.search(before) or CASE.match(before)
    whole = all(body.count(left) == body.count(right) for left, right in ("()", "[]", "{}")) and begins and not GOES_ON.match(after)
    if whole and DROPPED.fullmatch(body) and not LOGS.match(body):
        yield "this line is gone", first, last, NOTHING.get(suffix, ";")
    elif begins and not whole and (end := _statement(rows, index, first)):
        yield "this statement is gone", first, end, NOTHING.get(suffix, ";")
    elif suffix in SCRIPTS and before[-1:] in tuple("([{,") and ONE_OF.fullmatch(body) and (body[-1] == "," or after[:1] in tuple(")]}")) and _listed(rows, index):
        yield "this line is gone", first, last, ""
    for found in HANDLER.finditer(row) if suffix in PAGES else ():
        if end := _closed(rows, index, found.end()):
            yield f"without “{found[1]}”", found.start(), end, ""
    for found in SHOWN.finditer(row) if suffix in PAGES else ():
        if (found["begins"] is None or before[-1:] in (">", "}") and not before.endswith("=>")) and (end := _closed(rows, index, found.end())):
            yield "this value is not shown", found.start("value"), end, "{null}"
    if span := _condition(row, suffix):
        yield "the condition is turned around", *span, f"!({text[start + span[0]:start + span[1]]})"
        if stopped := stops(rows, index, suffix):
            yield NEVER, *stopped
    if whole and suffix in QUOTED and (found := RETURNED.match(body)):
        nothing = "nil" if suffix == ".rb" else "null"
        yield f"it returns {nothing}", first + found.start(1), first + found.end(1), nothing
    if suffix in SCRIPTS and not (before.endswith("=>") and HANDLER.search(before)) and (at := _answer(row, before)) is not None:
        yield "it returns null", at, _expression(rows, index, at), "null"
    for pattern in SWAPPED if not NO_SUM.match(body) else ():
        for found in pattern.finditer(row):
            yield f"“{found[0]}” is “{OPPOSITES[found[0]]}”", *found.span(), OPPOSITES[found[0]]
    for found in NUMBER.finditer(row):
        yield f"“{found[0]}” is “{int(found[0]) + 1}”", *found.span(), str(int(found[0]) + 1)


def mistakes(text: str, suffix: str, lines: set[int]) -> dict[int, list[Mistake]]:
    """For each of the lines, the mistakes to try in order."""
    rows = running(text, suffix).split("\n")
    found, start = {}, 0
    for index, row in enumerate(rows):
        if index + 1 in lines and row.strip() and len(row) <= LONGEST:
            made = [(what, (start + at, start + end, new)) for what, at, end, new in _line(text, rows, index, start, suffix)]
            if made:
                found[index + 1] = made
        start += len(row) + 1
    return found
