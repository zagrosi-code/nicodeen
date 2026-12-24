"""One door of a web project, and the words in its code that show whether it asks who is calling and whose record it hands out."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from ..core import redaction as _redaction
from ..testing import line_mutants as _line_mutants
from .scanned_code import hashed, short_code

CHANGES = re.compile(r"POST|PUT|PATCH|DELETE|ALL|action|mutation|command|form|message|onRequest|createServerFn", re.IGNORECASE)

# Words in code that show a handler asks who is calling. They say nothing about whether it asks the right question, so the report shows them.
_WHO = r"(?i:auth|user|session|login|logged|admin|token|jwt|permission|role|owner|access|member|signature|webhook|api_?key|identity|credential)"
_ENVIRONMENT = r"\b(?:process\.env|import\.meta\.env|env|ENV|os\.environ|os\.getenv|settings|config)(?:\.get)?[.\[(]+[\"']?\w*(?:SECRET|TOKEN|KEY|PASSWORD)\w*"
CHECK = re.compile("|".join((
    # requireUser, is_admin, withAuth. `checkoutSession` and `issueToken` only begin like one, and `checkUserInput` asks something else.
    r"\b(?!withCredentials\b|\w*(?i:captcha|csrf|xsrf|turnstile))"
    rf"(?:[rR]equire[ds]?|[eE]nsure|[aA]ssert|[cC]heck|[vV]erify|[vV]alidate|[pP]rotect|(?<!\.)[wW]ith|[iI]s|[hH]as|[mM]ust|[oO]nly|[rR]estrict|[cC]an|[aA]llow)(?:(?=_|[A-Z])\w*?)?{_WHO}"
    r"(?!\w*(?i:input|data|body|schema|email|name|exists|form|payload|agent|count|stats|ible|balance))\w*",
    # It looks up who is calling: getServerSession(, getUser(request), currentUser, auth().
    r"\bget(?:Server|Current|User|Auth|Api|Iron|My|Active|Valid|Admin|Request|Safe|Cached|Optional|Login|App|Page|Route|Edge)+(?:Session|Identity|Principal|Viewer)\(",
    r"\bget(?:Session|Identity|Principal|Viewer)\(\s*(?:\)|\{|(?:Astro\.)?(?:req|request|ctx|c|event|context|cookies|headers)\b(?!\.(?:param|query|body)))",
    r"\bget_(?:current|auth|login|server|user)_(?:session|identity)\b|\bget_jwt(?:_identity)?\b|\bgetAuth\(\s*(?:req|request|c|ctx|context|event)\b",
    r"\bget_?[A-Za-z_]*?(?i:user|account|auth)(?:_?(?i:id|info|claims|context|token|details|profile|from\w*|or\w*))?\(\s*(?:\)|(?:Astro\.)?(?:req|request|ctx|c|event|headers|cookies|token|auth|r)\b(?!\.(?:param|query|body)))",
    r"\badmin_view\(|\b\w*[cC]urrent_?[uU]ser\b|\b\w*(?:User|Auth|Claims|Session|Account|Identity|Principal)\w*From(?:Context|Request|Ctx)\b|\b(?:Claims|Identity)\b|\bclaims(?:\.(?:sub|get|role|user|email|scope)|\[)|\bvalidateRequest\(\s*\)|\b[aA]uth\s*\(|,\s*\[?\s*(?:\w+\.)*[aA]uth\s*[,\]]",
    r"\b[aA]uth(?:enticat(?!ion)\w*|ori[sz](?!ation[\"']?\s*:)\w*|ed\w*|_?(?:[uU]ser|[gG]uard|[mM]iddleware|[cC]ontext|[aA]ction|[iI]nfo)\w*)",
    r"\bauth\??\.(?!sign|create|delete|update|reset|send|exchange|set|on[A-Z]|admin\b|refresh|resend|handler|invite|link|list|generate|log[io]|register|verifyOtp|config|options|api\.sign)\w+",
    r"\b(?:ctx|context|request|req|event|locals|g|state|var)\??\.(?:auth|user|currentUser|userId|user_id|jwt|identity|principal|viewer|"
    r"session(?!\??\.(?!\w*(?i:user|id|admin|auth|logged|account|role|passport))))\b",
    # The names of decorators, middlewares and libraries that ask.
    r"\b(?i:log_?in|jwt|token|auth|roles?|permissions?|admin|staff|staff_member|superuser|api_?key|scopes?|user|session|access|member|owner|verified|mfa|otp)(?:_required|Required)\b",
    r"\b(?i:admin|auth|user|member|owner|staff|login|logged_?in|signed_?in)s?(?:_only|Only)\b|\bprotect(?:Route)?\b|\brestrictTo\b|\buser_passes_test\b|\bpermission_(?!classes\b)\w+",
    r"\b(?:Login|Permission|UserPassesTest|Access)\w*Mixin\b|\bpermission_classes\s*[=(]\s*[\[(]*\s*[\w.]+|\bUseGuards\((?!\s*(?:new\s+)?\w*(?:Throttl|RateLimit|Captcha)\w*\s*(?:\(\s*\))?\s*\))[^()\n]*|\b(?!\w*(?:Throttl|RateLimit|Captcha))[A-Z]\w*Guard\b",
    r"\bjwt\.verify\b|\bjwt\.decode\([^(){}]*,(?!\s*\{)|\bjwt_?[vV]erify\b|\b(?:express|koa)?[jJ]wt\(\s*\{|\b[bB](?:earer|asic)_?[aA]uth\b|\b(?:clerk|authkit)Middleware\b|\bgetToken\(\s*\{[^}]*\breq\b",
    r"\bconstruct_?[eE]vent\w*|\b(?:wh|svix|receiver|[wW]ebhooks?)\.(?:verify|unwrap)\b|\btimingSafeEqual\b|\bcompare_digest\b|\bConstantTimeCompare\b|\bhmac\b",
    r"\b(?i:protected|admin|authed|authenticated|private|user|member|org\w*|owner|staff|secure|signed_?in|logged_?in)_?[pP]rocedure\b|@[\w.]+\([^\n]*\bauth\s*=\s*(?!None\b)\w",
    r"\bHTTP(?:Bearer|Basic|Digest|AuthorizationCredentials)\b|\bAPIKey(?:Header|Query|Cookie)\b|\b[oO][aA]uth2_?\w*[sS]cheme\b",
    r"\b(?:Depends|Security)\(\s*(?!\w*(?i:service|repo|store|manager|dao|crud|settings|use_?case|db\b))(?:\w+\.)*\w*(?i:user|auth|admin|token|permission|role|login|principal|identity|api_?key|owner|member)\w*",
    # It refuses someone. A comparison with 401 is about another server's answer.
    r"(?<![=!<>]= )(?<![=!<>]=)\b40[13]\b|\bHTTP_40[13]_\w+|\b(?!reject)\w*(?i:unauthori[sz]ed|unauthenticated|forbidden|not_?authenticated|access_?denied|permission_?denied)\w*")))
# The same in the text of strings: a header, a session's entry or a secret setting that the request is compared with.
CHECK_TEXT = re.compile("|".join((
    r"\b(?:[gG]et|[hH]eaders?|getHeader|META)\s*(?:\(\s*(?:\w+\s*,\s*)?|\[\s*)[\"'`](?i:(?:http_)?authorization|[\w-]*(?:signature|secret|api[-_]key|auth[-_]token))[\"'`]\s*[\])](?!\s*=[^=])",
    r"\b(?:session|cookies?(?:\(\s*\))?\)?)(?:\??\.[gG]et\(|\[)\s*[\"'][\w.-]*(?i:user|id\b|admin|auth|logged|session|token|jwt|sid)\w*[\"']",
    r"\b(?:c|ctx|context)\.(?:[gG]et|MustGet)\(\s*[\"'](?i:user\w*|jwtPayload|session\w*|auth\w*|account\w*|claims)[\"']",
    rf"{_ENVIRONMENT}[\"'\])]*\s*[!=]==?|[!=]==?\s*(?:f?[\"'`]Bearer \$?\{{\s*)?{_ENVIRONMENT}|\bCRON_SECRET\b|\bwrap\s*=\s*\"[^\"]*[aA]uth",
    r"\b(?:throw|raise|reject|abort|HTTPException|Error|Response|json|send|status|text)\b[^;\n\"'`]{0,60}[\"'`][^\"'`\n]{0,30}\b(?i:unauthori[sz]ed|unauthenticated|forbidden|not (?:authenticated|authori[sz]ed|(?:logged|signed) in)|(?:access|permission) denied)")))
# What says that everyone may call: it is no check, whatever its words.
PUBLIC = re.compile(r"\b(?:permission|authentication)_classes\s*[=(]\s*[\[(]*\s*(?:(?:\w+\.)*AllowAny\s*,?\s*)?[\])]+"
                    r"|@(?:\w+\.)*(?:Public|IsPublic|AllowAnonymous|SkipAuth\w*|NoAuth\w*|public_route|allow_anonymous|auth_exempt)\b(?:\(\s*\w*\s*\))?")
# Words that show it compares a record with the one who asks, once what the caller sent is taken out.
OWNER = re.compile(r"\b(?:user|owner|account|org|organi[sz]ation|tenant|team|workspace|author|creator|customer|member|company)_?id\b|\b(?:created|owned)_?by\b"
                   r"|\bauth\.uid\b|\b\w*owner(?:ship)?\b|=\s*(?:self\.)?request\.user\b|\b(?:session|user|claims|auth|current_?user)\??\.\w*(?:id|sub|email)\b", re.IGNORECASE)
SIGNED_IN = re.compile(r"!\s*[\w$.?]+(?=\s*(?:\)|\|\||&&))|\bnot\s+[\w.]+(?=\s*(?::|or\b|and\b))")  # `if (!user.id)` only asks whether there is one.
PARAMETER = re.compile(r":(\w+)|\[\.{0,3}(\w+)\]|(?<!\$)\{\*?(\w+)[^}]*\}|<(?:\w+:)?(\w+)>|\$(\w+)|\((\\[dw]|\[)")
# What the caller sent, by the name it is read under.
SENT = re.compile(r"\b(?:params|query|body|input|parsedInput|searchParams|form|formData|json|args|values|GET|POST|headers|query_params|(?:req|request)\.data)\b(?:\(\w*\))?\)?[?!]?"
                  r"(?:\??\.[gG]et\(\s*|\[\s*|\??\.)[\"'`]?([\w-]+)"
                  r"|\b(?:[pP]aram|[qQ]uery|[hH]eader|queries|FormValue|PostForm\w*|PathValue|QueryParam|DefaultQuery|URLParam|getRouterParam|getHeader|get_argument|field)"
                  r"\(\s*(?:\w+\s*,\s*)?[\"'`]([\w-]+)[\"'`]|\bVars\(\w+\)\[\"(\w+)\"")
TAKEN_APART = re.compile(r"\{([^{}]*)\}\s*(?::[^=\n]+)?=\s*(?=[^;\n]*(?:\b(?:body|query|params|searchParams|readBody|getQuery|parsedInput|input|formData|(?:req|request)\.data)\b|\.json\(\)|\bvalid\())")
ONE_ID = re.compile(r"\.input\(\s*z\.(?:string|number|uuid|guid|cuid2?|nanoid|coerce)\b")  # The whole of what is sent names one record.
ID = re.compile(r"(?:^|[_-])(?i:id|uuid|guid|pk)s?$|[a-z\d](?:Id|ID|Uuid|UUID)s?$")
NOT_THEIRS = re.compile(r"request|correlation|trace|span|vercel|session|svix|webhook|event|msg|message", re.IGNORECASE)  # Ids of a call, not of a record.
NAMED_ID = re.compile(r"\b(?:id|\w+Id|\w+_id)\b")
TAKES = re.compile(r"=>|\)\s*(?::[^{=]+)?\{|\.(?:query|mutation)\(")  # Where what a function takes ends and what it does begins.


def _whose(text: str, given: set[str]) -> tuple[bool, bool]:
    """Whether this code takes an id from the caller, and whether it says whose the record has to be. `given` are names from the address."""
    apart = {name for match in TAKEN_APART.finditer(text) for name in re.findall(r"[\w$]+", match[1])}
    sent = apart.union(name for match in SENT.finditer(text) for name in match.groups() if name)
    rest = SIGNED_IN.sub("", SENT.sub("", text))
    for name in given | apart:
        rest = re.sub(rf"\b{re.escape(name)}\b", "", rest)
    return any(ID.search(name) and not NOT_THEIRS.search(name) for name in sent), bool(OWNER.search(rest))


@dataclass
class Door:
    """One place a request can reach, with the code that answers it."""
    method: str
    path: str
    file: str
    line: int
    text: str
    front: str = ""  # Code that runs before it.
    missing: str | None = None
    sent: tuple[str, ...] = ()  # Names of what the caller sends that its text does not show.
    above: str = ""  # The checks further up its file that stand in front of it.
    opening: int | None = None  # Where the arguments begin of the call or the decorator that gives it its address.
    check: str | None = field(init=False)
    takes_id: bool = field(init=False)
    owner: bool = field(init=False)

    def __post_init__(self) -> None:
        whole = f"{self.text}\n{self.front}"
        text = PUBLIC.sub(lambda match: " " * len(match[0]), whole)
        asks = [found for found in (CHECK.search(_line_mutants.code(text, PurePosixPath(self.file).suffix.lower())), CHECK_TEXT.search(text)) if found]
        self.check = short_code(whole[slice(*min(found.span() for found in asks))]) if asks else None
        named = {name for match in PARAMETER.finditer(self.path) for name in match.groups() if name}
        takes, self.owner = _whose(self.text.replace(self.path, ""), named)
        # A middleware that signs someone in names them too: it only compares a record's owner if it is given the id of one.
        takes_first, compares = _whose(self.front, named)
        self.owner = self.owner or takes_first and compares
        self.takes_id = bool(named or takes or takes_first or ONE_ID.search(self.text) or any(ID.search(name) and not NOT_THEIRS.search(name) for name in self.sent)
                             or not self.path.startswith("/") and NAMED_ID.search(TAKES.split(self.text, maxsplit=1)[0]))
        self.path = _redaction.redact(self.path)

    @property
    def changes(self) -> bool:
        return bool(CHANGES.search(self.method)) or ".mutation(" in self.text

    @property
    def name(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def fingerprint(self) -> str:
        return hashed(self.text, self.front, self.above)

    def as_dict(self) -> dict[str, Any]:
        return {"method": self.method, "path": self.path, "file": self.file, "line": self.line, "check": self.check, "takes_id": self.takes_id, "owner": self.owner,
                **({"not_found": self.missing} if self.missing else {})}
