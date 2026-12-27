"""Whether the guards and middlewares of a script turn away somebody who is not signed in, or let every request go on, as their own code and settings say."""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator

from .caller_checks import CHECK, CHECK_TEXT, OPTIONAL, Followed, blank
from .project_code import Sources
from .scanned_code import Answer, Code, short_code

# A middleware of Express that has its request, response and next step named, and where what it does begins.
TAKES = re.compile(r"\(\s*(?P<req>\w+)(?:\s*:[^,()]*)?,\s*(?P<res>\w+)(?:\s*:[^,()]*)?,\s*next(?:\s*:[^()]*)?\s*\)\s*(?::[^={]*)?(?:=>\s*\{?|\{)")
FAILED = re.compile(r"\bif\s*\(\s*(err\w*)\s*\)\s*\{?\s*(?:return\s+)?next\(\s*\1\s*\)\s*;?")  # Something broke: that says nothing about who asks.
PASSPORT = re.compile(r"\bauthenticate\([\s\S]*(?:=>|\bfunction\b)")  # `passport.authenticate("jwt", (error, user) => { … })(req, res, next)`, where only the function in it decides.
HANDED_ON = re.compile(r"\)\s*\(\s*\w+\s*,\s*\w+\s*,\s*next\s*\)")
# The same of NestJS: what a guard writes over, and the one behind it, which turns a stranger away with an error and never says no.
GUARDS = re.compile(r"@UseGuards\((?P<names>(?:[^()]|\([^()]*\))*)\)")
OVER = re.compile(r"(?<![\w.])(?P<how>handleRequest|canActivate)\s*(?:<[^()]*>\s*)?(?P<open>\()")
BEHIND = re.compile(r"(?P<gives>\breturn\s*\(?\s*(?:await\s+)?\(?\s*)?\bsuper\s*\.\s*canActivate\([^()]*\)(?(gives)\)*(?:\s*as\s+[\w<>| ]+)?)")
REFUSES = r"\bthrow\b|Exception\b|\bsuper\s*\.|\bredirect\b|\bstatus\b|\breturn\s+false\b"
TRIED, ASKED, CAUGHT = re.compile(r"\btry\s*(?P<open>\{)"), re.compile(r"\bif\s*(?P<open>\()"), re.compile(r"\}\s*catch\b")
CALLS = re.compile(r"(?<![\w$.])(?P<name>[\w$]+(?:\s*\??\.\s*[\w$]+|\[[^\][]*\])*)\s*(?P<open>\()")
TOLD = re.compile(r"\s*(?:async\s*)?(?:function\b\s*\w*\s*)?\(\s*(?:e|_\w*|err\w*)\s*[,)]")  # `(error, user) => { … }` is told that the call failed.
# Calls that turn nobody away: they write a log, read a text or, of the request and its response, only look or set something for later. And those that end with an error where no token is.
HARMLESS = re.compile(r"(?:if|for|while|switch|catch|function|return|await|async|next|String|Boolean|Number|require|Date|setTimeout)\Z|(?:this\.)?(?:\w*[lL]og\w*|console|winston|Object|Array|JSON|Math|Date|performance|process|moment)\."
                      r"|.*\.(?:includes|trim|split|replace|startsWith|endsWith|toLowerCase|slice|substring|match|test|indexOf|join|map|filter|find|some|push|switchToHttp|getRequest|getResponse|getHandler|getClass)\Z")
LOOKS = r"\??\.(?:\w+\??\.)*(?:get|header|is|accepts|param|on|once|set|setHeader|cookie|clearCookie|isAuthenticated|isUnauthenticated)\Z"
THROWS = re.compile(r"(?i:jwt|jsonwebtoken|jose)\.\w*verify\w*\Z|jwtVerify\Z|(?:\w+\.)*verifyIdToken\Z")
# What hapi is told of who may ask: whether a sign-in has to be there at all, and what asks for it.
MODE = re.compile(r"\bmode[\"']?\s*:\s*(?:(?P<open>[\"'`](?:try|optional)[\"'`])|(?P<asks>[\"'`]required[\"'`])|[^,}]+)")
STRATEGY = re.compile(r"[\"'`]|\{(?=[^{}]*\b(?:strateg(?:y|ies)|scope|access|mode)\b)")


def _idle(code: Code, body: str, begins: int, names: str) -> Iterator[tuple[int, int]]:
    """Where nobody is turned away: what is tried and caught, and what only runs for a request that brings a sign-in along, `if (token) { … }` or `token ? decode(token) : null`."""
    yield from ((match.end(), end) for match in TRIED.finditer(body, begins) if CAUGHT.match(body, end := code.end(match.start("open"))))
    for match in ASKED.finditer(body, begins):
        asked = body[match.end():(end := code.end(match.start("open")))]
        if re.search(rf"\b(?:{names})", asked) and not re.search(r"!|\|\|", asked):
            yield end + 1, code.end(brace.end() - 1) if (brace := re.compile(r"\s*\{").match(body, end + 1)) else code.until(end + 1)
    yield from ((match.end(), code.until(match.end())) for match in re.compile(rf"(?<![\w.!])(?:{names})[^;,(){{}}!|&?:\n]*(?:&&|\?(?![.?]))").finditer(body, begins))


def _lets_on(code: Code, body: str, begins: int, req: str, turns: str, goes: str, looks: str = "", told: bool = False) -> bool | None:
    """Whether everyone gets on to where this code `goes`: it never `turns` anybody away, or not before it goes there for a request `req` without a sign-in. None where only what it calls can tell."""
    brings = rf"{req}\??\.(?:headers|cookies|signedCookies|session|user|token|oidc|isAuthenticated\(|get\(|header\()"
    given = re.findall(rf"(?:\b(\w+)|\{{([^{{}}=]*)\}})\s*(?::[^=;\n]*)?=\s*\(?{brings}", body[begins:])
    names = "|".join([brings, *(rf"{name}\b" for one in given for name in re.findall(r"\w+", " ".join(one)))])
    early = re.compile(rf"\bif\s*\(\s*!\s*(?:{names})[^(){{}};&|]*\)\s*\{{?\s*{goes}").search(body, begins)
    ends = early.start() if early else len(body)
    fails = not told and FAILED.search(body, begins, ends)
    body = FAILED.sub(blank, body)
    if re.compile(turns).search(body, begins, ends):
        return False
    for start, end in [*_idle(code, body, begins, names)]:
        body = body[:start] + re.sub(r"[^\n]", " ", body[start:end]) + body[end:]
    called = [(match["name"], told or any(TOLD.match(body, start) for start, _ in code.parts(match.start("open")))) for match in CALLS.finditer(body, begins, ends)]
    if any(THROWS.match(name) and (fails or not heard) for name, heard in called):
        return False
    trips = re.compile(rf"(?<![\w.])(?:{req}\.(?:user|auth|session\.user)|{req}\.headers\.\w+|(?!{req}\b)(?:{names}))\.\w").search(body, begins, ends)  # `req.user.id` where nobody has signed in.
    return None if fails or trips or any(not heard and not HARMLESS.match(name) and not (looks and re.match(looks, name)) for name, heard in called) else True


@functools.lru_cache(4096)
def goes_on(text: str) -> bool | None:
    """Whether a middleware of Express lets everyone go on, None where only what it calls can tell."""
    code = Code(text, ".ts")
    if not (taken := TAKES.search(code.bare)) or not re.search(r"\bnext\(\s*\)", code.bare[taken.end():]):
        return False
    req, res, passport = taken["req"], taken["res"], PASSPORT.search(code.bare)
    turns = rf"\bthrow\b|\b{res}\b(?!\.(?:locals|set|setHeader|header|cookie|clearCookie|on|once)\b)|\bnext\(\s*[^)\s]|\b(?:reject|assert)\w*\("
    return _lets_on(code, HANDED_ON.sub(blank, code.bare) if passport else code.bare, taken.end(), req, turns, r"(?:return\s+)?next\(\s*\)", rf"(?:{req}|{res}){LOOKS}", bool(passport))


def passed(text: str, behind: Answer, written: list[str]) -> Followed:
    """The middlewares of a route that let everyone go on, or may do so, by the names in its call and by their code, or `written` in the call itself."""
    whole, names = f"{text}\n{behind.front}", []
    spans: dict[bool | None, list[tuple[int, int]]] = {True: [], None: []}
    for word, own in (*behind.ahead, *((own, own) for own in written if "next" in own)):
        if not (CHECK.search(f"{word}\n{own}") or CHECK_TEXT.search(own)) or (says := goes_on(own)) is False:
            continue
        names.append(word)
        spans[says] += (match.span() for match in re.finditer(rf"(?<![\w$.]){re.escape(word)}(?![\w$(])", text))
        spans[says] += [(start, start + len(own))] if (start := whole.find(own, len(text) + 1)) >= 0 else []
    return Followed(tuple(spans[True]), tuple(spans[None]), short_code(", ".join(names)))


def guarded(sources: Sources, name: str, text: str, at: int) -> Followed:
    """The guards of NestJS above a method that let everyone pass, or may do so."""
    idle: list[str] = []
    spans: dict[bool | None, list[tuple[int, int]]] = {True: [], None: []}
    for marked in GUARDS.finditer(text):
        words = [match for match in re.finditer(r"[A-Z]\w*", text) if marked.start("names") <= match.start() < marked.end("names")]
        says = [passes(sources.definition(word[0], name, at).text) for word in words]
        idle += [word[0] for word, one in zip(words, says) if one is not False]
        if words and False not in says:
            spans[None if None in says else True].append(marked.span())
        else:
            for word, one in zip(words, says):
                spans.get(one, []).append(word.span())
    return Followed(tuple(spans[True]), tuple(spans[None]), ", ".join(dict.fromkeys(idle)))


@functools.lru_cache(4096)
def passes(text: str) -> bool | None:
    """Whether a guard's class lets everyone pass, None where only what it calls can tell. What it does not write itself, its base does, and that one asks."""
    code = Code(text, ".ts")
    does = {match["how"]: code.block(match.start()) for match in OVER.finditer(code.bare)}
    handled = _guards(does["handleRequest"], REFUSES, "") if "handleRequest" in does else False
    if "canActivate" not in does:
        return handled
    behind = {True: "true", None: "asked()", False: "jwtVerify()"}[handled]
    return _guards(BEHIND.sub(lambda match: (f"{behind}; " if handled is not True else "") + "return true" if match["gives"] else behind, does["canActivate"]), r"\bthrow\b|Exception\b|\breturn\b(?!\s+true\b)", r"return\s+true\b")


def _guards(text: str, turns: str, goes: str) -> bool | None:
    code = Code(text, ".ts")
    begins = code.bare.find("{", code.end(code.bare.find("("))) + 1
    asks = re.search(r"\b(\w+)\s*(?::[^=;\n]*)?=[^;\n]*\bgetRequest\b", code.bare)
    return _lets_on(code, code.bare, begins, asks[1] if asks else "req(?:uest)?", turns, goes or r"(?!)") if begins else False


def said(code: Code, value: tuple[int, int] | None, within: str) -> Followed:
    """What hapi's `auth` says in the options of a route: a strategy that asks, `mode: "try"` with which everyone goes on, or `false`."""
    if not value or (start := within.find(own := code.text[slice(*value)])) < 0:
        return Followed()
    mode = MODE.search(own)
    if loose := "auth: false" if own == "false" else mode if mode and mode["open"] else OPTIONAL.search(own):
        return Followed(((start, start + len(own)),), optional=loose if isinstance(loose, str) else loose[0])
    return Followed(optional=mode[0].strip() if mode and not mode["asks"] else "", asks=short_code(f"auth: {own}")) if STRATEGY.match(own) else Followed()
