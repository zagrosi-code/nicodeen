"""Whether the guards and middlewares of a script turn away somebody who is not signed in, or let every request go on, as their own code and settings say."""

from __future__ import annotations

import functools
import itertools
import re

from .caller_checks import CHECK, CHECK_TEXT, OPTIONAL, Followed, blank
from .project_code import Sources
from .scanned_code import Answer, Code, blanked, short_code

# A middleware of Express that has its request, response and next step named, and where what it does begins.
TAKES = re.compile(r"\(\s*(?P<req>\w+)(?:\s*:[^,()]*)?,\s*(?P<res>\w+)(?:\s*:[^,()]*)?,\s*next(?:\s*:[^()]*)?\s*\)\s*(?::[^={]*)?(?:=>\s*\{?|\{)")
GOES, FAILED = re.compile(r"\bnext\(\s*\)"), re.compile(r"\bif\s*\(\s*(err\w*)\s*\)\s*\{?\s*(?:return\s+)?next\(\s*\1\s*\)\s*;?")  # Something broke: that says nothing about who asks.
PASSPORT = re.compile(r"\bauthenticate\([\s\S]*(?:=>|\bfunction\b)")  # `passport.authenticate("jwt", (error, user) => { … })(req, res, next)`, where only the function in it decides.
HANDED_ON = re.compile(r"\)\s*\(\s*\w+\s*,\s*\w+\s*,\s*next\s*\)")
# The same of NestJS: what a guard writes over, and the one behind it, which turns a stranger away with an error and never says no.
GUARDS = re.compile(r"@UseGuards\((?P<names>(?:[^()]|\([^()]*\))*)\)")
OVER = re.compile(r"(?<![\w.])(?P<how>handleRequest|canActivate)\s*(?:<[^()]*>\s*)?(?P<open>\()")
BEHIND = re.compile(r"(?P<gives>\breturn\s*\(?\s*(?:await\s+)?\(?\s*)?\bsuper\s*\.\s*canActivate\([^()]*\)(?(gives)\)*(?:\s*as\s+[\w<>| ]+)?)")
REFUSES, SAYS_NO = re.compile(r"\bthrow\b|Exception\b|\bsuper\s*\.|\bredirect\b|\bstatus\b"), re.compile(r"\bthrow\b|Exception\b|\breturn\b(?!\s+true\b)")
TRIED, CAUGHT, BLANKS = re.compile(r"\btry\s*(?P<open>\{)"), re.compile(r"\}\s*catch\b\s*(?:\([^()]*\))?"), re.compile(r"\s*")
ASKED, ELSE, LEAVES = re.compile(r"\bif\s*(?P<open>\()"), re.compile(r"\s*else\b"), re.compile(r"\b(?:return|throw)\b")
MOST = 100  # More conditions than any has that is written by hand.
CALLS = re.compile(r"(?<![\w$.])(?P<name>[\w$]+(?:\s*\??\.\s*[\w$]+|\[[^\][]*\])*)\s*(?P<open>\()")
TOLD = re.compile(r"\s*(?:async\s*)?(?:function\b\s*\w*\s*)?\(\s*(?P<error>e|_\w*|err\w*)\b[^,()]*(?:,\s*(?P<who>\w+)[^()]*)?\)")  # `(error, user) => { … }` is told that the call failed.
WHO = r"[\w-]*(?i:auth|token|key|session|cookie|user|jwt|credential|bearer|secret|signature)"
# Calls that turn nobody away: they write a log, read a text or, of the request and its response, only look or set something for later. And those that end with an error where no token is.
HARMLESS = re.compile(r"(?:if|for|while|switch|catch|function|return|await|async|next|String|Boolean|Number|require|Date|setTimeout)\Z|(?:this\.)?(?:\w*[lL]ogger|\w+Log|logs?|logging|console|winston|Object|Array|JSON|Math|Date|performance|process|moment)\."
                      r"|.*\.(?:includes|trim|split|replace|startsWith|endsWith|toLowerCase|slice|substring|match|test|indexOf|join|map|filter|find|some|push|switchToHttp|getRequest|getResponse|getHandler|getClass)\Z"
                      r"|(?:[A-Z]\w*|(?:this\.)?(?:prisma|db|models?)\.\w+)\.find\w*(?<!OrThrow)(?<!OrFail)\Z")  # `User.findOne({ token })` gives nobody.
LOOKS = r"\??\.(?:\w+\??\.)*(?:get|header|is|accepts|param|on|once|set|setHeader|cookie|clearCookie|isAuthenticated|isUnauthenticated)\Z"
THROWS = re.compile(r"(?i:jwt|jsonwebtoken|jose)\.\w*verify\w*\Z|jwtVerify\Z|(?:\w+\.)*verifyIdToken\Z")
# What hapi is told of who may ask: whether a sign-in has to be there at all, and what asks for it.
MODE = re.compile(r"\bmode[\"']?\s*:\s*(?:(?P<open>[\"'`](?:try|optional)[\"'`])|(?P<asks>[\"'`]required[\"'`])|[^,}]+)")
STRATEGY = re.compile(r"[\"'`]|\{(?=[^{}]*\b(?:strateg(?:y|ies)|scope|access|mode)\b)")


def _holds(asked: str, nobody: str, empty: str, there: str) -> bool | None:
    """Whether a condition holds for a request that brings no sign-in along, `!token || !token.startsWith("Bearer ")`, None where nobody can tell."""
    either: list[bool | None] = []
    for one in asked.split("||"):
        every: list[bool | None] = []
        for part in one.split("&&"):
            read = re.fullmatch(rf"\s*(?P<no>!(?![!=])\s*)?(?:!!\s*)?(?P<type>typeof\s+)?(?:(?P<empty>(?:{empty})\b)|(?:{nobody})|(?P<there>(?:{there})\b))(?P<rest>[^=!<>]*?)\s*(?:(?P<how>[=!]==?|[<>]=?)\s*(?P<other>[^=!<>]*?))?\s*", part) \
                if len(part) < 200 and part.count("(") == part.count(")") else None
            says: bool | None = None
            if read and not read["how"]:
                says = bool(read["there"]) if not (read["type"] or read["there"] and read["rest"]) else None
            elif read and not read["there"]:
                missing = re.fullmatch(r"undefined|[\"'`]undefined[\"'`]" if read["type"] or len(read["how"]) > 2 else r"undefined|null", read["other"])
                known = (missing or re.fullmatch(r"[\"'`][^\"'`]+[\"'`]|\d+", read["other"])) and not (read["empty"] and (missing or read["type"]))
                says = bool(missing) is (read["how"][0] == "=") if known and read["how"][0] in "=!" else False if known else None
            every.append(says if says is None or not read["no"] else not says)
        either.append(False if False in every else None if None in every else True)
    return True if True in either else None if None in either else False


def _statement(code: Code, at: int) -> tuple[int, int]:
    """Where the statement begins and ends that stands here, with the `else` of an `if`."""
    start = at = BLANKS.match(code.bare, at).end()
    asks = False
    while True:
        if asked := ASKED.match(code.bare, at):
            at, asks = BLANKS.match(code.bare, code.end(asked.start("open")) + 1).end(), True
            continue
        end = code.end(at) + 1 if code.bare.startswith("{", at) else code.until(at)
        end += code.bare.startswith(";", end)
        if not asks or not (other := ELSE.match(code.bare, end)):
            return start, end
        at = BLANKS.match(code.bare, other.end()).end()


class Body:
    """What a request without a sign-in gets to in a middleware or a guard, with blanks in place of the rest of its code."""

    def __init__(self, code: Code, text: str, begins: int, req: str, looks: str = r"(?!)", who: tuple[str, ...] = ()) -> None:
        self.code, self.text, self.begins, self.looks = code, text, begins, looks
        self.failed: dict[int, int] = {}  # Where such a request fails in a `try`,
        self.caught: list[tuple[int, int]] = []  # and what is caught if it fails.
        self.calls = [(match, [heard for start, _ in code.parts(match.start("open")) if (heard := TOLD.match(text, start))]) for match in CALLS.finditer(text, begins)]
        own = rf"{req}\??\.(?:(?:headers(?:\??\.)?\[?|(?:get|header)\(\s*)[\"'`]?{WHO}|(?:cookies|signedCookies|session)\??[.\[]|(?:user|token|auth|oidc)\b|isAuthenticated\()"
        tried = [heard for match, every in self.calls if THROWS.match(match["name"]) for heard in every]  # `jwt.verify(token, KEY, (error, user) => { … })` tells of an error and of nobody.
        empty, missing = self._given(req, own)
        self.empty = "|".join([*sorted(empty), *(name for name in who if name)]) or "(?!)"
        self.nobody = "|".join([own, *(rf"{name}\b" for name in sorted({*missing, *(heard["who"] for heard in tried if heard["who"])}))])
        self.there = "|".join(heard["error"] for heard in tried) or "(?!)"
        self.trips = re.compile(rf"(?<![\w.])(?:{req}\.(?:user|auth|session\.user)|{req}\.headers\.\w+|{self.empty}|(?!{req}\b)(?:{self.nobody}))\.\w")  # `req.user.id` where nobody has signed in.
        self._conditions()
        for match in itertools.islice(re.finditer(rf"(?<![\w.!])(?:{self.empty}|{self.nobody})[^;,(){{}}!|&?:\n]*(?:&&|(?P<either>\?)(?![.?]))", code.text[begins:]), MOST):  # `token ? decode(token) : null`
            start, end = begins + match.end(), code.until(begins + match.end())
            self._blank(start, colon if match["either"] and (colon := start + code.flat(start, end).find(":")) >= start else end)
        self._attempts()

    def _given(self, req: str, own: str) -> tuple[set[str], set[str]]:
        """The names that are given what such a request does not bring along, `token` in `const token = header && header.split(" ")[1]`: with a text that is empty, or with nothing."""
        text = self.code.text[self.begins:]
        empty: set[str] = set()
        names = {name for one in re.finditer(rf"\{{([^{{}}=]*)\}}\s*=\s*{req}\b(?:\??\.\w+)?\s*(?:[;\n]|\|\|)", text) for name in re.findall(rf"\b{WHO}\w*(?=\s*(?:,|\Z))", one[1])}
        for _ in range(3):  # `const header = req.headers.authorization`, and what is made of it.
            known = rf"{own}|(?:{'|'.join(sorted(names)) or '(?!)'})\b(?=\s*(?:&&|\|\||\??\.|[;)\n]))"
            for match in re.finditer(rf"\b(\w+)\s*(?::[^=;\n]{{0,80}})?=\s*\(?\s*(?:{known})[^;\n]*", text):
                names.add(match[1])
                empty |= {match[1]} if re.search(r"(?:\|\||\?\?)\s*[\"'`]|\bString\(", match[0]) or empty & {*re.findall(r"\w+", match[0])} else set()
        return empty, names - empty

    def _blank(self, start: int, end: int) -> None:
        self.text = blanked(self.text, start, end)

    def _gone(self, at: int) -> bool:
        return self.text[at:at + 1].isspace()

    def _left(self, start: int, end: int) -> list[tuple[re.Match[str], bool]]:
        """The calls between two places that may turn somebody away, each with whether it fails without a token."""
        return [(match, bool(THROWS.match(match["name"]))) for match, heard in self.calls if start <= match.start() < end and not heard and not self._gone(match.start())
                and not HARMLESS.match(match["name"]) and not re.match(self.looks, match["name"])]

    def _conditions(self) -> None:
        """`if (token) { … }` is not for such a request, and `if (!token) return next();` ends it."""
        for match in itertools.islice(ASKED.finditer(self.code.bare, self.begins), MOST):
            closes = self.code.end(match.start("open"))
            if self._gone(match.start()) or (holds := _holds(self.code.text[match.end():closes], self.nobody, self.empty, self.there)) is None:
                continue
            then = _statement(self.code, closes + 1)
            other = _statement(self.code, said.end()) if (said := ELSE.match(self.code.bare, then[1])) else (then[1], then[1])
            runs, idle = (then, other) if holds else (other, then)
            self._blank(*idle)
            self._leave(*runs, other[1])

    def _leave(self, first: int, last: int, behind: int) -> None:
        """Blanks for what stands behind a statement that always ends the function, or the `try` around it."""
        code, block = self.code, self.code.bare.startswith("{", first)
        ends = next((found for found in LEAVES.finditer(code.bare, first, last) if (next(code.around(found.start()), -1) == first if block else found.start() == first)), None)
        if not ends:
            return
        over = len(self.text)
        for opening in itertools.takewhile(lambda opening: opening >= self.begins, code.around(first)):
            tries = TRIED.match(code.bare, max(0, code.bare.rfind("try", 0, opening)), opening + 1)
            if not tries or ends[0] == "throw" and CAUGHT.match(code.bare, code.end(opening)):
                over = code.end(opening)
                self.failed |= {opening: behind} if tries else {}
                break
        self._blank(behind, over)

    def _attempts(self) -> None:
        """What fails in a `try` is caught. Then only what the `catch` does says whether such a request goes on, and it does nothing where nothing can fail."""
        code = self.code
        for match in reversed([*itertools.islice(TRIED.finditer(code.bare, self.begins), MOST)]):
            opens, closes = match.start("open"), code.end(match.start("open"))
            if self._gone(match.start()) or not (caught := CAUGHT.match(code.bare, closes)):
                continue
            handler, left = _statement(code, caught.end()), self._left(opens, closes)
            fails = [call.start() for call, throws in left if throws and next((one for one in code.around(call.start()) if code.bare[one] == "{"), -1) == opens]
            fails += [self.failed[opens]] if opens in self.failed else []
            if fails:
                self._blank(min(fails), closes)
                self._leave(*handler, handler[1])
            elif not (left or self.trips.search(self.text, opens, closes) or re.compile(r"\bthrow\b").search(self.text, opens, closes)):
                self._blank(*handler)
            self.text = self.text[:opens] + re.sub(r"\bthrow\b", "     ", self.text[opens:closes]) + self.text[closes:]
            self.caught.append((opens + 1, closes))

    def lets_on(self, turns: re.Pattern[str], goes: re.Pattern[str]) -> bool | None:
        """Whether everyone gets on to where this code `goes`, as it `turns` nobody away who brings no sign-in along. None where only what it calls can tell."""
        fails = FAILED.search(self.text, self.begins)
        self.text = FAILED.sub(blank, self.text)
        if turns.search(self.text, self.begins) or not goes.search(self.text, self.begins):
            return False
        for start, end in self.caught:
            self._blank(start, end)
        left = self._left(self.begins, len(self.text))
        return False if any(throws for _, throws in left) else None if fails or left or self.trips.search(self.text, self.begins) else True


@functools.lru_cache(4096)
def goes_on(text: str) -> bool | None:
    """Whether a middleware of Express lets everyone go on, None where only what it calls can tell."""
    code = Code(text, ".ts")
    if not (taken := TAKES.search(code.bare)) or not GOES.search(code.bare, taken.end()):
        return False
    req, res, passport = taken["req"], taken["res"], PASSPORT.search(code.bare)
    turns = re.compile(rf"\bthrow\b|\b{res}\b(?!\.(?:locals|set|setHeader|header|cookie|clearCookie|on|once)\b)|\bnext\(\s*[^)\s]|\b(?:reject|assert)\w*\(")
    heard = next((heard for start, _ in code.parts(code.bare.find("(", passport.start())) if (heard := TOLD.match(code.bare, start))), None) if passport else None
    return Body(code, HANDED_ON.sub(blank, code.bare) if passport else code.bare, taken.end(), req, rf"(?:{req}|{res}){LOOKS}", heard.groups(default="") if heard else ()).lets_on(turns, GOES)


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


def asking_guards(sources: Sources, name: str, text: str, at: int) -> str:
    """The text without the guards of NestJS that let everyone pass."""
    return re.sub(r"\b[A-Z]\w*Guard\b", lambda word: "" if passes(sources.definition(word[0], name, at).text) else word[0], text)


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
    does = {how: code.block(at) for how, at in {match["how"]: match.start() for match in OVER.finditer(code.bare)}.items()}
    handled = _guards(does["handleRequest"], REFUSES) if "handleRequest" in does else False
    if "canActivate" not in does:
        return handled
    behind = {True: "true", None: "asked()", False: "jwtVerify()"}[handled]
    return _guards(BEHIND.sub(lambda match: (f"{behind}; " if handled is not True else "") + "return true" if match["gives"] else behind, does["canActivate"]), SAYS_NO)


def _guards(text: str, turns: re.Pattern[str]) -> bool | None:
    code = Code(text, ".ts")
    begins = code.bare.find("{", code.end(code.bare.find("("))) + 1
    asks = re.search(r"\b(\w+)\s*(?::[^=;\n]*)?=[^;\n]*\bgetRequest\b", code.bare)
    who = [match[0] for start, _ in code.parts(code.bare.find("("))[:2] if (match := re.compile(r"\w+").match(code.bare, start))] if turns is REFUSES else []  # `handleRequest(error, user)`
    return Body(code, code.bare, begins, asks[1] if asks else "req(?:uest)?", who=tuple(who)).lets_on(turns, LEAVES) if begins else False


def said(code: Code, value: tuple[int, int] | None, within: str) -> Followed:
    """What hapi's `auth` says in the options of a route: a strategy that asks, `mode: "try"` with which everyone goes on, or `false`."""
    if not value or (start := within.find(own := code.text[slice(*value)])) < 0:
        return Followed()
    mode = MODE.search(own)
    if loose := "auth: false" if own == "false" else mode if mode and mode["open"] else OPTIONAL.search(own):
        return Followed(((start, start + len(own)),), optional=loose if isinstance(loose, str) else loose[0])
    return Followed(optional=mode[0].strip() if mode and not mode["asks"] else "", asks=short_code(f"auth: {own}")) if STRATEGY.match(own) else Followed()
