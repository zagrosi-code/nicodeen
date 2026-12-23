"""Find every place where a request reaches a web project's code, and whether that place asks who is calling.

It reads and never runs the code, so a missing route is possible and `unread` names the frameworks it does not know."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field
import hashlib
from pathlib import Path, PurePosixPath
import re
from typing import Any

from . import evidence as _evidence
from . import integrity as _integrity
from . import leftovers as _leftovers
from . import markdown as _markdown

BODY_CHARS = 20_000
JS = _integrity.JS_SUFFIXES
READ = _integrity.CODE_SUFFIXES | {".vue", ".svelte", ".astro", ".html", ".rules", ".toml", ".yml", ".yaml"}
VERBS = "GET|POST|PUT|PATCH|DELETE"
CHANGES = re.compile(r"POST|PUT|PATCH|DELETE|ALL|action|mutation", re.IGNORECASE)

# Words that show a handler asks who is calling. They say nothing about whether it asks the right question.
CHECK = re.compile(
    r"\b(?:require|ensure|assert|check|verify|validate|protect|with|is|has|must|only|restrict)_?\w*?(?:auth|user|session|login|logged|admin|"
    r"token|permission|role|owner|access|member|signature|webhook)(?!\w*(?:input|data|body|schema|email|name|exists|form|payload))\w*"
    r"|\bget_?\w*(?:session|auth)\(|\bget_?(?!\w*by)\w*(?:user|session|auth)(?!s)\w*\(\s*(?:\)|(?:req|request|ctx|c|event|headers|cookies|token|auth)\b(?!\.(?:param|query|body)))"
    r"|\bauth(?:enticat\w*|ori[sz]\w*|ed_?\w*|_?(?:user|guard|middleware|context|action)\w*|\s*\(|\.\w+)|\bvalidateRequest\b|\bclaims\b"
    r"|\b(?:ctx|context|request|req|event|locals|g)\??\.(?:auth|user|session)\b|\bsession(?:\.get\(|\[)\s*[\"']\w*(?:user|id|admin|auth|logged)"
    r"|\b\w*current_?user\b|\blogin_required\b|\bpermission_\w+|\bLoginRequiredMixin\b|\bUseGuards\b|\bjwt\.(?:verify|decode)\b|\bconstructEvent\w*"
    r"|\btimingSafeEqual\b|\bcompare_digest\b|\bhmac\b|\bCRON_SECRET\b|[\"'](?:x-api-key|authorization)[\"']"
    r"|\b(?:protected|admin|authed|private)_?procedure\b", re.IGNORECASE)
# Words that show it compares a record with the one who asks, once what the caller sent is taken out.
OWNER = re.compile(r"\b(?:user|owner|account|org|organi[sz]ation|tenant|team|workspace|author|creator|customer|member|company)_?id\b|\b(?:created|owned)_?by\b"
                   r"|\bauth\.uid\b|\bowner\b|\b(?:session|user|claims|auth|current_?user)\??\.\w*(?:id|sub|email)\b", re.IGNORECASE)
SENT = re.compile(r"\b(?:params|query|body|input|searchParams|form|json)\b\)?\??\.\w+")
PARAMETER = re.compile(r":(\w+)|\[\.{0,3}(\w+)\]|\{\*?(\w+)[^}]*\}|<(?:\w+:)?(\w+)>|\$(\w+)")
NAMED_ID = re.compile(r"\b(?:id|\w+Id|\w+_id)\b")
TAKES = re.compile(r"=>|\)\s*(?::[^{=]+)?\{|\.(?:query|mutation)\(")  # Where what a function takes ends and what it does begins.

CALL = re.compile(rf"(?:(?<![\w$.])(?P<on>[A-Za-z_$][\w$]*)|\))\s*\.\s*(?P<verb>get|post|put|patch|delete|all|HandleFunc|Handle|{VERBS}|Get|Post|Put|Patch|"
                  rf"Delete)\s*(?:<[^>()]*>)?\(\s*(?P<quote>[\"'`])(?:(?P<method>{VERBS}) )?(?P<path>/[^\"'`\n]*)(?P=quote)\s*,")
ROUTERS = re.compile(r"^(?:app|router|server|fastify|hono|\w*(?:Router|Routes))$")
GO_ROUTERS = re.compile(r"^(?:r|e|g|api|v\d|app|mux|http|router|\w*(?:Router|Group|Mux))$")
MADE = re.compile(r"\b([\w$]+)\s*(?::[^=\n]+)?:?=\s*(?:await\s+)?(?:new\s+)?(?:express|express\.Router|Router|Hono|OpenAPIHono|fastify|Fastify|Elysia|Koa\w*)"
                  r"\s*(?:<[^>()]*>)?\(")
AXUM = re.compile(r"\.route\(\s*\"(?P<path>/[^\"]*)\"\s*,")
AXUM_VERB = re.compile(r"\b(get|post|put|patch|delete|any)\(\s*([\w:]+)")
ATTRIBUTE = re.compile(r"^[ \t]*#\[(?P<verb>get|post|put|patch|delete)\(\s*\"(?P<path>/[^\"]*)\"[^\n]*\n", re.MULTILINE)
DECORATED = re.compile(r"^[ \t]*@[\w.]+\.(?P<verb>route|get|post|put|patch|delete|websocket|api_route)\(\s*(?:path\s*=\s*)?[rf]?(?P<quote>[\"'])"
                       r"(?P<path>(?:/[^\"'\n]*)?)(?P=quote)(?P<rest>[^\n]*)", re.MULTILINE)
DJANGO = re.compile(r"\b(?:re_)?path\(\s*r?(?P<quote>[\"'])(?P<path>[^\"'\n]*)(?P=quote)\s*,\s*(?P<view>[\w.]+)"
                    r"|\bregister\(\s*r?[\"'](?P<set>[^\"'\n]+)[\"']\s*,\s*(?P<viewset>[\w.]+)")
NEST = re.compile(r"^[ \t]*@(?P<verb>Get|Post|Put|Patch|Delete|All)\(\s*(?:[\"'`](?P<path>[^\"'`]*)[\"'`])?\s*\)", re.MULTILINE)
EXPORTED = rf"export\s+(?:async\s+)?(?:function|const)\s+({VERBS})\b|(?<=[\s,{{])\w+\s+as\s+({VERBS})\b"
# A file whose place is its address, and what in it answers a request.
FILE_ROUTES = tuple((re.compile(place), re.compile(answers)) for place, answers in (
    (r"(?:^|/)app/(?:(.*)/)?route\.[jt]sx?$", EXPORTED), (r"(?:^|/)pages/(api/.+?)(?:/index)?\.[jt]sx?$", r"export\s+default\b()"),
    (r"(?:^|/)src/routes/(?:(.*)/)?\+server\.[jt]s$", EXPORTED), (r"(?:^|/)src/routes/(?:(.*)/)?\+page\.server\.[jt]s$", r"export\s+const\s+(actions)\b"),
    (r"(?:^|/)app/routes/(.+)\.[jt]sx?$", r"export\s+(?:async\s+)?(?:function|const)\s+(loader|action)\b"),
    (r"(?:^|/)server/(?:api|routes)/(.+)\.[jt]s$", r"export\s+default\s+(?:cached)?(?:define)?(?:Cached)?[eE]ventHandler\b()"),
    (r"(?:^|/)src/pages/(.+)\.[jt]s$", EXPORTED), (r"(?:^|/)supabase/functions/([^_/][^/]*)/index\.ts$", r"\bserve\s*\(()")))
NAMED = tuple((re.compile(place), re.compile(pattern)) for place, pattern in (
    (r"\.[jt]sx?$", r"\b(?P<name>\w+)\s*:\s*(?P<method>\w*[pP]rocedure)\b"),
    (r"(?:^|/)convex/.+\.[jt]s$", r"export\s+const\s+(?P<name>\w+)\s*=\s*(?P<method>query|mutation|action|httpAction)\s*\("),
    (r"\.[jt]s$", r"export\s+const\s+(?P<name>\w+)\s*=\s*(?:\w+\.)*(?P<method>onRequest|onCall)\s*\(")))
SERVER_FILE = re.compile(r"\A(?:\s|//[^\n]*\n|/\*.*?\*/)*[\"']use server[\"']", re.DOTALL)
SERVER_ACTION = re.compile(r"export\s+(?:async\s+function\s+(\w+)|const\s+(\w+)\s*=\s*(?:[\w.]+\()*\s*async\b)")
SERVER_INSIDE = re.compile(r"(?:function\s+(\w+)\s*\([^)]*\)|(?:const\s+(\w+)\s*=\s*)?async\s*\([^)]*\)\s*(?::[^=]+)?=>)[^{]*\{\s*[\"']use server[\"']")
SHARED = re.compile(r"\b\w+\.use\(|\bbefore_request\b|\badd_middleware\(|\b(?:APIRouter|FastAPI|include_router)\([^\n]*dependencies|\.(?:route_)?layer\(", re.IGNORECASE)
SHARED_CHECK = re.compile(r"\bDEFAULT_PERMISSION_CLASSES\b|\bLoginRequiredMiddleware\b")
BEFORE_PAGES = re.compile(r"(?:^|/)(?:middleware|proxy|hooks\.server)\.[jt]s$")
NEXT = re.compile(r"next/server|next-auth|\bmatcher\b|clerkMiddleware|\bhandle\b")
DEFINED = re.compile(r"(?:\bfunction\s+|\b(?:const|let|var)\s+|\bdef\s+|\bfn\s+|\bfunc\s+(?:\([^)]*\)\s*)?|\bclass\s+|^[ \t]+(?:static\s+|public\s+)?(?:async\s+)?)"
                     r"([A-Za-z_$][\w$]*)\s*(?=[=(:<{])", re.MULTILINE)
UNREAD = (("Rails", r"(?:^|/)config/routes\.rb$", "bin/rails routes"), ("Laravel", r"(?:^|/)routes/(?:web|api)\.php$", "php artisan route:list"),
          ("Phoenix", r"(?:^|/)lib/\w+_web/router\.ex$", "mix phx.routes"), ("Java and .NET", r"Controller\.(?:java|kt|cs)$", "the framework's own route listing"))


@dataclass
class Door:
    """One place a request can reach, with the code that answers it."""
    method: str
    path: str
    file: str
    line: int
    text: str
    check: str | None = field(init=False)
    takes_id: bool = field(init=False)
    owner: bool = field(init=False)

    def __post_init__(self) -> None:
        found = CHECK.search(self.text)
        self.check = " ".join(found[0].split())[:50] if found else None
        given = [name for match in PARAMETER.finditer(self.path) for name in match.groups() if name]
        self.takes_id = bool(given) or not self.path.startswith("/") and bool(NAMED_ID.search(TAKES.split(self.text, maxsplit=1)[0]))
        rest = SENT.sub("", self.text)
        for name in given:
            rest = re.sub(rf"\b{re.escape(name)}\b", "", rest)
        self.owner = bool(OWNER.search(rest))

    @property
    def changes(self) -> bool:
        return bool(CHANGES.search(self.method)) or ".mutation(" in self.text

    @property
    def name(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(" ".join(self.text.split()).encode()).hexdigest()[:12]

    def as_dict(self) -> dict[str, Any]:
        return {"method": self.method, "path": self.path, "file": self.file, "line": self.line, "check": self.check, "takes_id": self.takes_id, "owner": self.owner}


class Sources:
    """The project's own code, apart from its tests and what tools generate."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.names = [path.as_posix() for path in _evidence.evidence_files(root)]
        self.code: dict[str, str] = {}
        self.tests: dict[str, str] = {}
        for name in self.names:
            if PurePosixPath(name).suffix.lower() in READ:
                text = self.text(name)
                if _markdown.is_test_path(name):
                    self.tests[name] = text
                elif not _leftovers.GENERATED.search(name) and "\0" not in text[:8000]:
                    self.code[name] = text
        self._starts: dict[str, list[int]] = {}
        self._defined: dict[str, list[tuple[str, int]]] = {}

    def text(self, name: str) -> str:
        return _evidence.optional_text(self.root / name)

    def line(self, name: str, at: int) -> int:
        starts = self._starts.setdefault(name, [0, *(match.end() for match in re.finditer("\n", self.code[name]))])
        return bisect_right(starts, at)

    def place(self, name: str, near: str) -> tuple[str, int] | None:
        """Where a function or class is written: in the file that uses it, or in the only other one that has it."""
        if not self._defined:
            for file, text in self.code.items():
                for match in DEFINED.finditer(text):
                    self._defined.setdefault(match[1], []).append((file, match.start()))
        places = self._defined.get(name, [])
        here = [place for place in places if place[0] == near] or places
        return here[0] if len(here) == 1 else None

    def definition(self, name: str, near: str) -> str:
        """What a handler named elsewhere does, with the decorators above it."""
        if not (place := self.place(name, near)):
            return ""
        file, start = place
        text = self.code[file]
        return _decorators(text, start) + block(text, start, file.endswith(".py"))


def _decorators(text: str, start: int) -> str:
    taken: list[str] = []
    for line in reversed(text[:text.rfind("\n", 0, start) + 1].splitlines()):
        if not line.lstrip().startswith(("@", "#[")):
            break
        taken.append(line)
    return "\n".join([*reversed(taken), ""])


def commented(text: str, at: int) -> bool:
    return text[text.rfind("\n", 0, at) + 1:at + 2].lstrip().startswith(("//", "#", "*", "/*", "--", "<!--"))


def _python_block(text: str, start: int) -> str:
    lines = text[text.rfind("\n", 0, start) + 1:start + BODY_CHARS].splitlines(keepends=True)
    depth, opened, taken = len(lines[0]) - len(lines[0].lstrip()), False, []
    for line in lines:
        if opened and line.strip() and len(line) - len(line.lstrip()) <= depth and not line.lstrip().startswith((")", "]")):
            break
        opened = opened or bool(re.match(r"\s*(?:async def|def|class)\b", line))
        taken.append(line)
    return "".join(taken)


def block(text: str, start: int, python: bool = False) -> str:
    """From `start` to the end of the function, class or statement that begins there."""
    if python:
        return _python_block(text, start)
    depth, quote, end = 0, "", min(len(text), start + BODY_CHARS)
    at = start
    while at < end:
        character = text[at]
        if quote:
            if character == "\\":
                at += 1
            elif character == quote:
                quote = ""
        elif character in "\"'`":
            quote = character
        elif text.startswith("//", at) and text[at - 1] != ":":
            at = text.find("\n", at)
            if at < 0:
                break
        elif character in "({[":
            depth += 1
        elif character in ")}]":
            depth -= 1
            # A list of parameters and a written-out return type also close at the top, but the body follows them.
            ends = r"(?!\s*(?:[>{|&]|\[\]))" if character == "}" else r"[ \t]*(?:;|\n(?!\s*[{.])|\Z)"
            if depth < 0 or not depth and character != "]" and re.match(ends, text[at + 1:at + 200]):
                return text[start:at + 1]
        at += 1
    return text[start:end]


def _call(text: str, start: int) -> str:
    """One call from its name to its closing parenthesis."""
    depth, quote, opened = 0, "", text.index("(", start)
    for at in range(opened, min(len(text), opened + BODY_CHARS)):
        character = text[at]
        if quote:
            quote = "" if character == quote and text[at - 1] != "\\" else quote
        elif character in "\"'`":
            quote = character
        elif character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1
            if not depth:
                return text[start:at + 1]
    return text[start:opened + BODY_CHARS]


def _with_handlers(sources: Sources, name: str, call: str) -> str:
    """The call, and what the functions do that it only names."""
    after = call.partition(",")[2]
    if "=>" in after or re.search(r"\bfunc(?:tion)?\b", after):
        return call
    named = (word.rsplit(".", 1)[-1] for word in re.findall(r"[A-Za-z_$][\w$.]*", re.sub(r"([\"'`]).*?\1", "", after)))
    return "\n".join([call, *(sources.definition(word, name) for word in dict.fromkeys(named))])


def _called(sources: Sources, name: str, text: str, go: bool) -> Iterator[Door]:
    """`app.get("/users", …)` and its like."""
    routers = {match[1] for match in MADE.finditer(text)}
    for match in CALL.finditer(text):
        on = match["on"]
        if commented(text, match.start()) or not (on in routers or (GO_ROUTERS if go else ROUTERS).match(on) if on else routers):
            continue
        verb = match["method"] or ("ALL" if match["verb"].startswith("Handle") else match["verb"].upper())
        yield Door(verb, match["path"], name, sources.line(name, match.start("path")), _with_handlers(sources, name, _call(text, match.start("verb"))))


def _by_place(sources: Sources, name: str, text: str) -> Iterator[Door]:
    """Files whose place is their address."""
    for place, answers in FILE_ROUTES:
        if found := place.search(name):
            parts = re.split(r"[/.]" if "$" in (found[1] or "") else "/", found[1] or "")
            path = "/" + "/".join(part for part in parts if part and not re.fullmatch(r"\(.*\)|@\w+|index|_\w*", part))
            for match in answers.finditer(text):
                verb = next(filter(None, match.groups()), "ALL").upper()
                yield Door(verb, path, name, sources.line(name, match.start()), text if " as " in match[0] else block(text, match.start()))
            return


def _by_name(sources: Sources, name: str, text: str) -> Iterator[Door]:
    """Procedures and server actions, which a browser calls by name."""
    for place, pattern in NAMED:
        for match in pattern.finditer(text) if place.search(name) else ():
            whole = text[match.start():match.start() + 4000]
            if match["method"].endswith("rocedure"):  # Up to the next procedure of the router.
                following = pattern.search(whole, match.end() - match.start())
                whole = whole[:following.start()] if following else whole
            else:
                whole = block(text, match.start())
            yield Door(match["method"], match["name"], name, sources.line(name, match.start()), whole)
    for match in (SERVER_ACTION if SERVER_FILE.match(text) else SERVER_INSIDE).finditer(text) if "use server" in text else ():
        yield Door("action", match[1] or match[2] or "inline", name, sources.line(name, match.start()), block(text, match.start()))


def _nest(sources: Sources, name: str, text: str) -> Iterator[Door]:
    head = text.partition("class ")[0]
    base = re.search(r"@Controller\(\s*[\"'`]([^\"'`]*)", text)
    for match in NEST.finditer(text):
        above = text[max(text.rfind("\n\n", 0, match.start()), 0):match.start()]
        path = "/".join(part.strip("/") for part in ("", base[1] if base else "", match["path"] or "") if part or part == "")
        yield Door(match["verb"].upper(), re.sub("/{2,}", "/", path).rstrip("/") or "/", name, sources.line(name, match.start()),
                   head + above + block(text, match.end()))


def _python(sources: Sources, name: str, text: str) -> Iterator[Door]:
    for match in DECORATED.finditer(text):
        first = match.start()
        while (above := text.rfind("\n", 0, max(first - 1, 0)) + 1) < first and text[above:first].lstrip().startswith("@"):
            first = above
        methods = re.search(r"methods\s*=\s*[\[({]([^\])}]*)", match["rest"])
        verb = "|".join(re.findall(r"[A-Z]+", methods[1])) if methods else "GET" if match["verb"] == "route" else match["verb"].upper()
        yield Door(verb, match["path"] or "/", name, sources.line(name, match.start("path")), block(text, first, True))
    for match in DJANGO.finditer(text) if name.endswith("urls.py") else ():
        view = (match["view"] or match["viewset"]).removesuffix(".as_view").rsplit(".", 1)[-1]
        if view not in ("include", "site", "urls", "RedirectView", "TemplateView"):
            yield Door("ALL", "/" + (match["path"] or match["set"] or ""), name, sources.line(name, match.start()), sources.definition(view, name))


def _rust(sources: Sources, name: str, text: str) -> Iterator[Door]:
    for match in AXUM.finditer(text):
        for verb, handler in AXUM_VERB.findall(_call(text, match.start())):
            yield Door(verb.upper().replace("ANY", "ALL"), match["path"], name, sources.line(name, match.start("path")),
                       sources.definition(handler.rsplit(":", 1)[-1], name))
    for match in ATTRIBUTE.finditer(text):
        yield Door(match["verb"].upper(), match["path"], name, sources.line(name, match.start("path")), block(text, match.end()))


def doors(sources: Sources) -> list[Door]:
    """Every place a request can reach: first those that ask nobody and change something."""
    found: dict[tuple[str, int, str], Door] = {}
    for name, text in sources.code.items():
        suffix = PurePosixPath(name).suffix.lower()
        kinds: list[Iterator[Door]] = []
        if suffix in JS:
            kinds = [_called(sources, name, text, False), _by_place(sources, name, text), _by_name(sources, name, text),
                     *([_nest(sources, name, text)] if "@Controller(" in text else [])]
        elif suffix == ".go":
            kinds = [_called(sources, name, text, True)]
        elif suffix == ".py":
            kinds = [_python(sources, name, text)]
        elif suffix == ".rs":
            kinds = [_rust(sources, name, text)]
        for kind in kinds:
            for door in kind:
                found.setdefault((name, door.line, door.name), door)
    return sorted(found.values(), key=lambda door: (door.check is not None, door.owner, not door.changes, not door.takes_id, door.file, door.line))


def shared(sources: Sources) -> list[dict[str, Any]]:
    """Checks that stand in front of several doors, so a door without its own may still be covered."""
    rows = []
    for name, text in sources.code.items():
        if BEFORE_PAGES.search(name) and NEXT.search(text) and (found := CHECK.search(text)):
            rows.append({"file": name, "line": sources.line(name, found.start()), "text": f"{' '.join(found[0].split())[:50]}, before the addresses its matcher names"})
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if found := SHARED_CHECK.search(line) or SHARED.search(line) and CHECK.search(line):
                rows.append({"file": name, "line": number, "text": " ".join(found[0].split())[:50]})
    return rows


def unread(sources: Sources) -> list[str]:
    """Which routes of this project the list leaves out."""
    gaps = [f"{framework} routes are not in this list: run {command}." for framework, place, command in UNREAD
            if any(re.search(place, name) for name in sources.names)]
    if any('graphql"' in sources.text(name) for name in sources.names if name.endswith("package.json")):
        gaps.append("GraphQL fields are not in this list: ask who may read or change each one in its resolver.")
    return gaps
