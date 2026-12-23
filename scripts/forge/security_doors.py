"""Find every place where a request reaches a web project's code, and whether that place asks who is calling.

It reads the code and never runs it. What it can't read, `unread` names, so that no way in goes missing in silence."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field
import functools
import hashlib
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
from typing import Any, NamedTuple

from . import evidence as _evidence
from . import integrity as _integrity
from . import leftovers as _leftovers
from . import line_mutants as _line_mutants
from . import markdown as _markdown
from . import output as _output
from . import provenance as _provenance
from . import verification as _verification

BODY_CHARS = 20_000
UNCLOSED_CHARS = 400  # Of a call or a list whose end is missing.
SHOWN = 5  # Files that a gap names.
JS = _integrity.JS_SUFFIXES
READ = _integrity.CODE_SUFFIXES | {".vue", ".svelte", ".astro", ".html", ".rules", ".toml", ".yml", ".yaml"}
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
    r"\b\w*[cC]urrent_?[uU]ser\b|\b\w*(?:User|Auth|Claims|Session|Account|Identity|Principal)\w*From(?:Context|Request|Ctx)\b|\b(?:Claims|Identity)\b|\bclaims(?:\.(?:sub|get|role|user|email|scope)|\[)|\bvalidateRequest\(\s*\)|\b[aA]uth\s*\(|,\s*\[?\s*(?:\w+\.)*[aA]uth\s*[,\]]",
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

# How scripts declare routes: `app.get("/users", …)` and its like, on a router that is made here, typed as one or named like one.
METHODS = {"get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "delete": "DELETE", "del": "DELETE", "all": "ALL", "any": "ALL", "ws": "WS"}
_MAKERS = (r"(?:new\s+)?(?:require\([\"'][\w@/.-]+[\"']\)(?:\.Router)?|(?:\w+\.)?Router|express|Hono|OpenAPIHono|[fF]astify|Elysia|Koa\w*|polka|(?:Auto|Itty)Router|createRouter|httpRouter"
           r"|restify\.createServer)\s*(?:<[^()]*>)?\(")
MADE = re.compile(rf"(?:\b(?P<name>[\w$]+)\s*(?::[^=\n;]+)?=\s*(?:await\s+)?)?(?<![\w$.]){_MAKERS}")
TYPED = re.compile(r"\b(?P<name>[\w$]+)\??\s*:\s*(?:\w+\.)?(?:Express|Application|I?Router|FastifyInstance|Hono|OpenAPIHono|Elysia)\b")
ROUTERS = re.compile(r"^(?:app|router|server|fastify|hono|\w*(?:Router|Routes|App))$")
CLIENTS = re.compile(r"^(?:\$|jQuery|http|rest|msw|axios|superagent|request|mock\w*|\w*[cC]lient)$")  # These ask a server.
ON = re.compile(rf"(?<![\w$.\])])(?:(?:this|self)\s*\.\s*)?(?P<on>[A-Za-z_$][\w$]*)(?=\s*\??\.\s*(?:{'|'.join(METHODS)}|route|on|use|openapi|guard|basePath|withTypeProvider)\s*[(<])")
MOUNT = re.compile(r"\.\s*(?:use|route)\s*(?P<open>\()")
ASKED = re.compile(r"(?:async\s*)?(?:function\b\s*\w*\s*)?\(?\s*(?:_?req|_?request|ctx|c|context)\b[^()]*\)?\s*(?::[^=]+)?(?:=>|\{)")
ANSWERS = re.compile(r"(?:async\s*)?(?:function\b\s*\w*\s*)?\(\s*\w+\s*,\s*(?!next\b)(\w+)\s*\)[\s\S]*\b\1\s*\.\s*(?:json|send\w*|end|render|redirect|download|status)\b")
INLINE = re.compile(r"=>|\bfunc(?:tion)?\b|\blambda\b|(?:^|\bmove\s*|\basync\s*)\|")
PREFIX = re.compile(r"\b(?:url_)?(?:prefix|path)\s*[:=]\s*[rf]?[\"'`](/[^\"'`]*)")
FASTIFY_FIRST = ("onRequest", "preValidation", "preHandler")
CONSTANT = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?:?=\s*[\"'`]([^\"'`\n]*)[\"'`]")
PATH_NAME = re.compile(r"^(?:[A-Z][A-Z\d_]+(?:\.\w+)*|[\w$.]*(?:[pP]ath|[rR]oute|[uU]rl|[eE]ndpoint|[pP]refix)s?(?:\.\w+)*)$")
ADDRESS = re.compile(r"(?:[A-Z]+ )?[/*]")  # Go's own server names the method in front of the path.
PIECE = re.compile(r"\s*(?:(?P<text>[rRfFbB]{0,2}[\"'`])|(?P<name>[A-Za-z_$][\w$]*(?:\.\w+)*))")

# A file whose place is its address: what it hands out that answers there, and what must stand in it. An empty name means the whole file.
_VERBS = {verb: verb for verb in ("GET", "POST", "PUT", "PATCH", "DELETE")}
FILE_ROUTES = tuple((re.compile(place), prefix, answers, re.compile(needs)) for place, prefix, answers, needs in (
    (r"(?:^|/)app/(?:(?P<path>.*)/)?route\.[jt]sx?$", "", _VERBS, ""),
    (r"(?:^|/)app/(?:(?P<path>.*)/)?page\.[jt]sx?$", "", {"default": "GET"}, r"\A(?![\s\S]*[\"']use client[\"'])[\s\S]*(?:\bdefault\s+async\b|\basync\s+function\s+[A-Z]|\b[A-Z]\w*\s*(?::[^=\n]+)?=\s*async\b)"),
    (r"(?:^|/)pages/(?P<path>api/.+?)\.[jt]sx?$", "", {"default": "ALL"}, ""), (r"(?:^|/)pages/(?P<path>(?!api/).+?)\.[jt]sx?$", "", {"getServerSideProps": "GET"}, ""),
    (r"(?:^|/)src/routes/(?:(?P<path>.*)/)?\+server\.[jt]s$", "", {**_VERBS, "fallback": "ALL"}, ""),
    (r"(?:^|/)src/routes/(?:(?P<path>.*)/)?\+page\.server\.[jt]s$", "", {"actions": "ACTIONS", "load": "LOAD"}, ""),
    (r"(?:^|/)app/routes/(?P<path>.+)\.[jt]sx?$", "", {"loader": "LOADER", "action": "ACTION"}, ""),
    (r"(?:^|/)server/api/(?P<path>.+?)(?:\.(?P<verb>get|post|put|patch|delete))?\.[jt]s$", "/api", {"default": "ALL"}, ""),
    (r"(?:^|/)server/routes/(?P<path>.+?)(?:\.(?P<verb>get|post|put|patch|delete))?\.[jt]s$", "", {"default": "ALL"}, r"[eE]ventHandler\b"),
    (r"(?:^|/)src/pages/(?P<path>.+)\.[jt]s$", "", {**_VERBS, "ALL": "ALL"}, ""),
    (r"(?:^|/)src/pages/(?P<path>.+)\.astro$", "", {"": "GET"}, r"\A(?![\s\S]*\bgetStaticPaths\b)[\s\S]*\bAstro\.(?:request|cookies|locals|session|params)\b"),
    (r"(?:^|/)supabase/functions/(?P<path>[^_/][^/]*)/index\.ts$", "", {"": "ALL"}, r"\bserve\s*\(|\bexport\s+default\b"),
    (r"(?:^|/)netlify/(?:edge-)?functions/(?P<path>.+?)\.[cm]?[jt]s$", "/.netlify/functions", {"default": "ALL", "handler": "ALL"}, ""),
    (r"(?:^|/)functions/(?P<path>.+?)\.[jt]s$", "", {"onRequest": "ALL", **{f"onRequest{verb.title()}": verb for verb in _VERBS}}, r"\bcontext\b"),
    (r"^(?:(?:apps|packages)/[^/]+/)?(?P<path>api/.+?)\.[cm]?[jt]s$", "", {"default": "ALL", **_VERBS}, r"\b(?:_?req|request|VercelRequest)\b")))
OWN_TEST = re.compile(r"[._](?:test|spec)s?\.\w+$|(?:^|/)__(?:tests|mocks)__/")
TESTS = re.compile(r"\b(?:describe|it|test|expect|suite|beforeEach|supertest|pytest|unittest)\b\s*[.(]|\bassert\b|\btesting\.T\b|\bdef test_")

# What a browser calls by name.
NAMED = tuple((re.compile(place), re.compile(pattern)) for place, pattern in (
    (r"\.[cm]?[jt]sx?$", r"(?:\bexport\s+const\s+(?P<constant>\w+)\s*(?::[^=\n]+)?=|\b(?P<name>\w+)\s*:)\s*(?P<method>(?:\w+\.)*\w*[pP]rocedure)\b"),
    (r"(?:^|/)convex/.+\.[jt]s$", r"\bexport\s+(?:const\s+(?P<constant>\w+)\s*=|(?P<name>default))\s*(?P<method>(?!internal)\w*(?:[qQ]uery|[mM]utation|[aA]ction))\s*\("),
    (r"\.[cm]?[jt]s$", r"(?:\bexport\s+const\s+|\bexports\.)(?P<constant>\w+)\s*=\s*(?:[\w.]+(?:\([^()]*\))?\.)*(?P<method>onRequest|onCall)\s*(?:<[^()]*>)?\((?P<name>)"),
    (r"\.remote\.[jt]s$", r"\bexport\s+const\s+(?P<constant>\w+)\s*=\s*(?P<method>query|command|form)\b(?P<name>)"),
    (r"(?:^|/)actions(?:/.+)?\.[jt]s$", r"(?:\bexport\s+const\s+(?P<constant>\w+)\s*=|\b(?P<name>\w+)\s*:)\s*(?P<method>defineAction)\s*\("),
    (r"\.[jt]sx?$", r"\bconst\s+(?P<constant>\w+)\s*=\s*(?P<method>createServerFn)\s*\((?P<name>)")))
PROCEDURE = re.compile(r"\.\s*(?:query|mutation|subscription)\s*\(")
NESTED = re.compile(r"\b(?P<name>\w+)\s*:\s*(?:\w+\.)*(?:router|create\w*Router)\s*\(")
SERVER_FILE = re.compile(r"\A\s*[\"']use server[\"']")
SERVER_INSIDE = re.compile(r"(?:function\s+(\w+)\s*\([^)]*\)|(?:const\s+(\w+)\s*=\s*)?async\s*\([^)]*\)\s*(?::[^=]+)?=>)[^{]*\{\s*[\"']use server[\"']")
LITERAL = re.compile(r"[^=]*=\s*(?:[\"'`\d\[{]|true\b|false\b)")
EXPORTS = re.compile(r"(?<![\w$.])(?:export\s+(?:(?P<function>(?:async\s+)?function\b\s*\*?\s*(?P<named>[\w$]+))|(?:const|let|var|class)\s+(?P<name>[\w$]+)|(?P<default>default)\b(?:\s+(?:async\s+)?(?:function|class)\s+(?P<its>[\w$]+))?"
                     r"|(?:const\s*)?(?P<list>\{))|(?:module\.)?exports\.(?P<common>[\w$]+)\s*=(?!=)|module\.exports\s*(?P<whole>=)(?!=))")
FROM = re.compile(r"\s*(?:from\s*[\"']([^\"']+)[\"']|=\s*([\w$.]+))")

# Classes whose decorators name the address, as in NestJS.
CLASS = re.compile(r"(?P<marks>(?:@[\w.]+\s*(?:\(\s*\))?\s*)*)(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+\w+[^{;]*(?P<body>\{)")
MEMBER = re.compile(r"(?P<marks>(?:@[\w.]+\s*(?:\(\s*\))?\s*)+)(?:(?:public|private|protected|async|static|override)\s+)*(?P<name>[\w$]+)\s*[(=]")
BASE = re.compile(r"@(?P<kind>\w*Controller|Route|Resolver|WebSocketGateway)\s*(?P<open>\()?")
MARK = re.compile(r"@(?P<verb>Get|Post|Put|Patch|Delete|All|Sse|Query|Mutation|Subscription|SubscribeMessage)\s*(?P<open>\()?")

# Python: decorators, calls that name a handler, and Django's tables.
DECORATOR = re.compile(r"^[ \t]*@(?P<on>(?:\w+\.)*)(?P<verb>\w+)[ \t]*(?P<open>\()?", re.MULTILINE)
DEFINES = re.compile(r"\s*(?:async\s+)?(?P<kind>def|class)\s+(?P<name>\w+)\s*(?P<open>\()?")
ROUTED = {**{verb: METHODS[verb] for verb in ("get", "post", "put", "patch", "delete")}, "route": "GET", "api_route": "GET", "websocket": "WEBSOCKET", "on_request": "onRequest", "on_call": "onCall"}
ADDED = re.compile(r"\b(?:add_url_rule|add_api_route|add_api_websocket_route|add_websocket_route|add_resource|add_route|add_view|(?:WebSocket|API)?Route|(?:add_|web\.)(?P<verb>get|post|put|patch|delete))(?P<open>\()")
NEEDED = re.compile(r"(?:^[ \t]*@|\b(?:Depends|Security|method_decorator)\(\s*)(\w+(?:\.\w+)*)", re.MULTILINE)
HTTP_METHODS = re.compile(r"\bmethods?\s*=\s*(?:[\[({][^\])}]*|[\"']\w+)")
HANDLER_NAME = re.compile(r"^\s*(?:endpoint|name|methods?|response_model|strict_slashes)\s*=")
CLASS_VERB = re.compile(r"^[ \t]+(?:async\s+)?def\s+(get|post|put|patch|delete)\b", re.MULTILINE)
PYTHON_ROUTERS = re.compile(r"^[ \t]*(?P<name>\w+)\s*(?::[^=\n]+)?=\s*(?:\w+\.)*(?:APIRouter|FastAPI|Flask|Quart|Sanic|Blueprint|APIBlueprint|NinjaAPI|Router|Namespace|namespace|RouteTableDef)(?P<open>\()", re.MULTILINE)
DJANGO = re.compile(r"\b(?:(?:re_)?path|url|(?P<set>\w*[rR]outer\.register))(?P<open>\()")
DJANGO_FILE = re.compile(r"\burlpatterns\b|\brouter\.register\(|\bdef get_urls\(")
PLAIN_VIEW = re.compile(r"^(?:include|admin|RedirectView|TemplateView|static|serve)$")

# Go: a method or `Handle` on a router, or on a group of one.
_GO_VERBS = {**{form(verb): verb for verb in _VERBS for form in (str, str.title)}, "Any": "ALL", "All": "ALL"}
GO_DOORS = {**_GO_VERBS, **dict.fromkeys(("HandleFunc", "Handle", "HandlerFunc", "Handler", "Method", "MethodFunc", "Add", "Match"), "ALL")}
GO_ON = re.compile(rf"(?<![\w.)\]])(?P<on>[A-Za-z_]\w*(?:\.\w+)*?)(?=\s*\.\s*(?:{'|'.join(GO_DOORS)}|With|Group|Path|PathPrefix|Methods)\s*\()")
GO_ROUTERS = re.compile(r"^(?:r|e|g|api|v\d|app|mux|http|router|\w*(?:[rR]outer|[gG]roup|[mM]ux))$")
GO_MADE = re.compile(r"\b(?P<name>\w+)\s*:?=\s*(?P<on>[\w.]+)\.(?:(?P<group>Group|Party|PathPrefix)|NewRouter|NewServeMux|NewMux|Default|New)(?P<open>\()"
                     r"|\b(?P<typed>\w+)\s+\*?(?:chi\.(?:Router|Mux)|gin\.\w*(?:Engine|Group|Router|Routes)|echo\.(?:Echo|Group)|http\.ServeMux|mux\.Router|fiber\.(?:App|Router)|httprouter\.Router)\b"
                     r"|\b(?P<outer>\w+)\.(?:Route|Group)(?P<inside>\()[^{]*?\bfunc\(\s*(?P<inner>\w+)\s")
GO_METHOD = re.compile(r"^(?:http\.Method(\w+)|\"([A-Z]+)\")$")

# Rust: Axum's and Actix's calls, and the attributes of Actix and Rocket.
RUST_ROUTE = re.compile(r"(?:\.route(?:_service)?|\bweb::resource)(?P<open>\()")
RUST_VERB = re.compile(r"\b(?P<verb>get|post|put|patch|delete|any|to)(?:_service)?(?P<open>\()")
RUST_PREFIX = re.compile(r"\.nest(?P<nest>\()|\bweb::scope(?P<scope>\()")
RUST_ATTRIBUTE = re.compile(r"^[ \t]*#\[(?:\w+::)?(?P<verb>get|post|put|patch|delete|route)(?P<open>\()", re.MULTILINE)

# What stands in front of several doors: a call, an entry or a file.
IN_FRONT = re.compile(r"\.(?:use|Use|addHook|useGlobalGuards|layer|route_layer|wrap|add_middleware|onBeforeHandle|(?P<given>include_router))\s*(?P<open>\()|\b(?P<made>APIRouter|FastAPI|NinjaAPI|Router)(?P<call>\()"
                      r"|\bAPP_GUARD\b(?P<set>[^}]*)|\bDEFAULT_PERMISSION_CLASSES\b(?P<classes>[^\])]*)|\b(?P<django>LoginRequiredMiddleware)\b|@[\w.]+\.(?P<before>before_request|before_app_request|before_serving)\b")
BEFORE_PAGES = re.compile(r"(?:^|/)(?:middleware|proxy|hooks\.server|\+layout\.server)\.[jt]s$|(?:^|/)server/middleware/.+\.[jt]s$|(?:^|/)app/(?:.*/)?layout\.[jt]sx?$")
NEXT = re.compile(r"next/server|next-auth|astro:middleware|\bmatcher\b|clerkMiddleware|\bhandle\b|EventHandler\b|\bload\b|\blayout\b|/layout\.")
HANDED_ON = re.compile(r"\bauth\s+as\s+(?:middleware|proxy|default)\b|\bdefault\s+auth\b|next-auth/middleware")  # A middleware in one line.

DEFINED = re.compile(r"(?:\bfunction\s*\*?\s+|\b(?:const|let|var)\s+|\bdef\s+|\bfn\s+|\bfunc\s+(?:\([^)]*\)\s*)?|\bclass\s+|\bexports\.)(?P<name>[A-Za-z_$][\w$]*)\s*(?=[=(:<{])"
                     r"|^[ \t]+(?:(?:static|public|private|protected|override|readonly|async)\s+)*(?!(?:if|for|while|switch|catch|return|function|with|await)\b)(?P<member>[A-Za-z_$][\w$]*)"
                     r"(?=\s*(?:\([^;{}]*\)\s*(?::[^;{}=]*)?\{|[=:]\s*(?:async\s*)?(?:function\b|\([^;{}]*\)\s*(?::[^;{}=]*)?=>|\w+\s*=>)))", re.MULTILINE)
DEFAULT = re.compile(r"(?:\bexport\s+default\s+|\bmodule\.exports\s*=\s*)(?:(?P<same>[A-Za-z_$][\w$]*)\s*(?:;|$)|(?=async\b|function\b|\(|[\w$.]+\s*(?:=>|\()))", re.MULTILINE)
MODULE = re.compile(r"(?:/(?:index|mod|__init__))?\.[^./]+$")  # What an import leaves out of a file's path.
IMPORTS = re.compile(r"\b(?:import|export|const|let|var)\b(?P<names>[^;\"'`=()]{1,2000}?)(?:\bfrom\s*|=\s*(?:await\s+)?(?:require|import)\(\s*)[\"'](?P<script>[^\"'\n]+)[\"']"
                     r"|^[ \t]*from\s+(?P<module>[\w.]+)\s+import\s+(?P<taken>\([^)]*|[^\n(]+)|^[ \t]*import\s+(?P<whole>[\w.]+)(?:[ \t]+as[ \t]+(?P<alias>\w+))?", re.MULTILINE)
IMPORTED = re.compile(r"\b(?!(?:type|as)\b)(?P<name>[A-Za-z_$][\w$]*)(?:\s*(?::|\bas\b)\s*(?P<alias>[\w$]+))?")
WORD = re.compile(r"(?<![\w$.\"'`:])[A-Za-z_$][\w$]*(?:(?:\.|::)[A-Za-z_$][\w$]*)*(?!\s*(?::(?!:)|=(?![=>]))|[\w$])")
NO_NAME = frozenset("async await function func fn new null nil None undefined true false True False const let var return lambda self this".split())
RECEIVERS = frozenset({"this", "self", "bind", "call", "as_view", "default"})  # Parts of a name that name no code of the project.

# Servers whose routes this list leaves out: what they are, the files that show one, what stands in them, and how to list the routes.
_SCRIPT = r".*\.[cm]?[jt]sx?$"
_MANIFEST = (r"(?:^|/)(?:package|composer)\.json$|(?:^|/)(?:Gemfile|go\.mod|Cargo\.toml|pyproject\.toml|requirements[\w.-]*\.txt|project\.clj|deps\.edn|pubspec\.yaml)$")
UNREAD = tuple((what, re.compile(files), re.compile(content, re.MULTILINE), how) for what, files, content, how in (
    ("Rails routes", r"(?:^|/)config/routes(?:/.+)?\.rb$", "", "run bin/rails routes"), ("Laravel routes", r"\.php$", r"\bRoute::(?:get|post|put|patch|delete|any|match|resource|apiResource|view|prefix|middleware|group|controller)\(", "run php artisan route:list"),
    ("Phoenix routes", r"\.ex$", r":router\b|\bPhoenix\.Router\b|\bPlug\.Router\b|\bdefmodule\s+\w*Web\.Router\b", "run mix phx.routes"), ("Symfony routes", r"\.php$", r"#\[Route\(|@Route\(", "run php bin/console debug:router"),
    ("WordPress routes", r"\.php$", r"\bregister_rest_route\s*\(|[\"'](?:wp_ajax|admin_post)_", "read each register_rest_route, wp_ajax_ and admin_post_"),
    ("Routes in plain PHP", r"\.php$", r"\$_(?:GET|POST|REQUEST|FILES)\b|php://input|\$(?:app|router|group)->(?:get|post|put|patch|delete|any|map)\(", "read each file that the web server hands out"),
    ("Sinatra routes", r"\.rb$", r"\brequire\s*\(?[\"']sinatra|\bSinatra::", "read each get, post, put, patch and delete block"), ("Grape routes", r"\.rb$", r"\bGrape::API\b", "read each resource block"),
    ("Spring routes", r"\.(?:java|kt|groovy)$", r"@(?:Rest)?Controller\b|@(?:Get|Post|Put|Patch|Delete|Request)Mapping\b", "open /actuator/mappings or read each mapping"),
    ("JAX-RS, Micronaut and servlet routes", r"\.(?:java|kt)$", r"\b(?:jakarta|javax)\.(?:ws\.rs|servlet)\b|\bio\.micronaut\.http\b", "read each annotated class"),
    ("Ktor routes", r"\.kts?$", r"\brouting\s*\{|\bio\.ktor\.server\b", "read each routing block"),
    ("ASP.NET routes", r"\.(?:cs|fs)$", r"\bMap(?:Get|Post|Put|Patch|Delete|Methods|Controllers|Group|Hub|RazorPages)\(|\[(?:Http(?:Get|Post|Put|Patch|Delete|Trigger)|ApiController|Route)\b|:\s*Controller(?:Base)?\b", "read each controller and Map call"),
    ("Addresses that a server of Node, Bun or Deno tells apart itself", r"^(?!.*supabase/functions/)" + _SCRIPT, r"\bcreate(?:Secure)?Server\(\s*(?:\{[^}]*\}\s*,\s*)?(?:async\b|\(|function\b)|\b(?:Bun|Deno)\.serve\(",
     "read what its function does with each"),
    ("Addresses that a Worker tells apart", _SCRIPT, r"^[ \t]*(?:async\s+)?fetch\s*\(\s*\w+\s*(?::\s*Request\b|,\s*env\b)|(?<!self\.)\baddEventListener\(\s*[\"']fetch[\"']", "read what its fetch function does with each"),
    ("Lambda handlers", r"^(?!.*netlify/).*\.(?:[cm]?[jt]s|py)$", r"\bexports\.handler\s*=|\bexport\s+const\s+handler\b[^=\n]*=\s*(?:\w+\()?\s*(?:async\s*)?\(?\s*_?event\b|\bdef\s+\w*handler\(\s*_?event\b",
     "read serverless.yml, template.yaml or the code that deploys them for what calls each"),
    ("Azure's and Google's functions", _SCRIPT, r"\b(?:app|functions)\.http\(\s*[\"']", "read each http call"),
    ("React Router's routes", r"(?:^|/)app/routes\.[jt]s$", r"\b(?:route|index|layout)\(", "run npx react-router routes"), ("Qwik's loaders and actions", _SCRIPT, r"\b(?:routeLoader|routeAction|globalAction|server)\$\(", "read each one"),
    ("Tornado routes", r"\.py$", r"\btornado\.web\b", "read the list its Application is given"), ("Streamlit, Gradio and Dash pages", r"\.py$", r"^[ \t]*(?:import|from)\s+(?:streamlit|gradio|dash)\b", "whoever reaches the page can use all of it"),
    ("GraphQL fields", r"(?:" + _MANIFEST + r")|\.py$", r"\"graphql\"\s*:|\"[\w@/-]*(?:apollo-server|apollo/server|graphql-yoga|type-graphql|lighthouse)[\w-]*\"|\bgraphql-ruby\b|\bgqlgen\b|\b(?:async-graphql|juniper)\b|^[ \t]*(?:import|from)\s+(?:strawberry|graphene|ariadne)\b|(?:^|[\"'])(?i:strawberry-graphql|graphene|ariadne)\b",
     "ask who may read or change each one in its resolver"),
    ("gRPC services", r"\.proto$", r"^[ \t]*service\s+\w+", "read each rpc and what its code asks"),
    ("Messages over a socket", _SCRIPT, r"\bio\.on\(\s*[\"']connection[\"']|\bnew\s+(?:WebSocketServer|WebSocket\.Server)\(", "read what each message may do"),
    ("Meteor methods", _SCRIPT, r"\bMeteor\.(?:methods|publish)\(", "read each method and publication"), ("Vapor routes", r"\.swift$", r"\bimport\s+Vapor\b", "run swift run App routes"),
    ("Play routes", r"(?:^|/)conf/routes$", "", "read conf/routes"), ("Routes in a C++ server", r"\.(?:cc|cpp|cxx|h|hpp)$", r"\bCROW_ROUTE\(|\bhttplib::(?:SSL)?Server\b|\bdrogon::app\(", "read each route"),
    ("Routes in {}", _MANIFEST, r"[\"'](@strapi/strapi|payload|@keystone-6/core|@feathersjs/feathers|@loopback/rest|sails|@adonisjs/core|@redwoodjs/api|blitz|@midwayjs/core|egg|cakephp/cakephp|codeigniter4/framework|yiisoft/yii2|laminas/laminas-mvc|drupal/core)[\"']\s*:"
     r"|\bgem\s+[\"'](hanami|roda|padrino|cuba)[\"']|\b(gobuffalo/buffalo|beego/beego|revel/revel|zeromicro/go-zero|gogf/gf|danielgtaylor/huma|connectrpc\.com/connect|kataras/iris)\b"
     r"|^(warp|poem|salvo|tide|gotham|ntex|loco-rs)\s*=|(?:^|[\"'])(?i:(cherrypy|web2py|masonite|robyn|litestar|falcon|pyramid))(?=[\"'\[<>=~!;\s]|$)|\b(compojure|metosin/reitit|pedestal)\b|^[ \t]+(shelf_router|dart_frog|serverpod)\s*:", "read its route files or run its own listing")))
LISTENS = re.compile(r"\.listen\(\s*(?:\d|\{|\w*(?:port|PORT)\b|process\.env|Number\()|\bListenAndServe(?:TLS)?\(|\buvicorn\.run\(|\bserve_forever\(|\bapp\.run\(|\bmake_server\(")
ROUTE_FILE = re.compile(r"(?:^|/)routes?/(?!\+)[^/]+\.[cm]?[jt]s$|(?:^|/)routes?/[^/]+\.(?:py|go)$|\.(?:routes?|router)\.[cm]?[jt]s$")
ANY_ROUTE = re.compile(r"\b(?:app|router|server|fastify)\s*\[\s*[\w.]+(?:\(\))?\s*\]\s*\(")  # `router[method](path, handler)`
ROUTE_CALL = re.compile(r"\.\s*(?:get|post|put|patch|delete|GET|POST|PUT|PATCH|DELETE)\(\s*[\"'`]/")

_BRACKET = re.compile(r"[()\[\]{}]")
_PAIRS = {"(": ")", "[": "]", "{": "}"}
_STEP = re.compile(r"[,(\[{]")
_END = re.compile(r"[;()\[\]{}]")
_LINK = re.compile(r"\s*\??\.\s*(\w+)\s*(?:<[^()]*>)?\s*\(")
_KEY = re.compile(r"(?:async\s+)?[\"']?([\w$]+)[\"']?\s*(?::\s*)?")
# A list of parameters and a written-out return type also close at the top, but the body follows them.
_GOES_ON = {"}": re.compile(r"\s*(?:[>{|&]|\[\])"), ")": re.compile(r"(?![ \t]*(?:;|\n(?!\s*[{.])|\Z))"), "]": re.compile("")}


class Code:
    """A file without its comments. `bare` covers the inside of strings as well; both keep every character in its place."""

    def __init__(self, raw: str, suffix: str) -> None:
        self.text = _line_mutants.code(raw, suffix, strings=True)
        self.bare = _line_mutants.code(raw, suffix)
        self.python = suffix == ".py"
        self.closing: dict[int, int] = {}
        opened: list[re.Match[str]] = []
        for bracket in _BRACKET.finditer(self.bare):
            if bracket[0] in _PAIRS:
                opened.append(bracket)
            elif any(_PAIRS[one[0]] == bracket[0] for one in opened[-4:]):  # One without its partner costs only itself.
                while _PAIRS[(last := opened.pop())[0]] != bracket[0]:
                    pass
                self.closing[last.start()] = bracket.start()
        self._starts = [0, *(match.end() for match in re.finditer("\n", raw))]
        self._constants: dict[str, str] | None = None

    def line(self, at: int) -> int:
        return bisect_right(self._starts, at)

    def start(self, line: int) -> int:
        """Where a line, counted from 1, begins."""
        return self._starts[line - 1]

    def end(self, opening: int) -> int:
        return self.closing.get(opening, min(len(self.bare), opening + UNCLOSED_CHARS))

    def constant(self, name: str, other: str) -> str:
        """The text that this file gives a name, or `other`."""
        if self._constants is None:
            self._constants = {}
            for match in CONSTANT.finditer(self.text):
                self._constants.setdefault(match[1], match[2])
        return self._constants.get(name, other)

    def parts(self, opening: int) -> list[tuple[int, int]]:
        """Where each argument of a call, or entry of a list or an object, begins and ends."""
        found, start, at, end = [], opening + 1, opening + 1, self.end(opening)
        while step := _STEP.search(self.bare, at, end):
            if step[0] == ",":
                found.append((start, step.start()))
                start = at = step.end()
            else:
                at = self.end(step.start()) + 1
        spans = [(first + len(part) - len(part.lstrip()), first + len(part.rstrip())) for first, last in [*found, (start, end)] if (part := self.bare[first:last]).strip()]
        return spans

    def entries(self, opening: int) -> dict[str, tuple[int, int]]:
        """The values of an object by their names."""
        return {key[1]: (key.end(), end) for start, end in self.parts(opening) if (key := _KEY.match(self.text, start, end))}

    def links(self, at: int) -> Iterator[tuple[str, int, int]]:
        """Each call of a chain such as `.route("/a").get(b)`: its name, where that stands and where its arguments open."""
        while link := _LINK.match(self.bare, at):
            yield link[1], link.start(1), link.end() - 1
            at = self.end(link.end() - 1) + 1

    def flat(self, start: int, end: int) -> str:
        """This part with the inside of its brackets blanked."""
        pieces, at = [], start
        while bracket := re.compile(r"[(\[{]").search(self.bare, at, end):
            inside = bracket.end()
            close = max(inside, min(self.end(bracket.start()), end))
            pieces += self.bare[at:inside], " " * (close - inside)
            at = close
        return "".join([*pieces, self.bare[at:end]])

    def block(self, start: int) -> str:
        """From `start` to the end of the function, class or statement that begins there."""
        if self.python:
            return self._indented(start)
        at, limit = start, min(len(self.bare), start + BODY_CHARS)
        while step := _END.search(self.bare, at, limit):
            if step[0] in ")]}":
                return self.text[start:step.start()]
            if step[0] == ";":
                return self.text[start:step.end()]
            at = self.end(step.start()) + 1
            if at < limit and not _GOES_ON[self.bare[at - 1]].match(self.bare, at):
                break
        return self.text[start:min(at, limit) if step else limit]

    def _indented(self, start: int) -> str:
        first = self.text.rfind("\n", 0, start) + 1
        at, depth, opened = first, None, False
        for line in self.bare[first:first + BODY_CHARS].splitlines(keepends=True):
            indent = len(line) - len(line.lstrip())
            depth = indent if depth is None else depth
            # A line inside a string that spans several is covered up to its end, and may stand anywhere.
            if opened and line.strip() and indent <= depth and not line.lstrip().startswith((")", "]")) and not re.match(r"_+(?:\s*$|[\"'])", line):
                break
            opened = opened or bool(re.match(r"\s*(?:async\s+def|def|class)\b", line))
            at += len(line)
        return self.text[first:at]


def _shown(text: str) -> str:
    """A piece of code for a person to read, on one line and with the brackets closed that it leaves open."""
    text, opened = " ".join(text.split())[:50].strip(" ,"), []
    for letter in text:
        if letter in _PAIRS:
            opened.append(_PAIRS[letter])
        elif opened and letter == opened[-1]:
            opened.pop()
    return text + "".join(reversed(opened))


class Scope(NamedTuple):
    """A router and what holds for every route on it: the address it begins with and what its making asks."""
    start: int
    end: int
    name: str
    prefix: str = ""
    asks: str = ""


class Answer(NamedTuple):
    """The code behind a route: the function that answers, and what runs in front of it, such as a middleware or a decorator."""
    text: str = ""
    front: str = ""
    missing: str | None = None  # The name of the function that answers, when its code was not found.
    file: str = ""


def _whose(text: str, given: set[str]) -> tuple[bool, bool]:
    """Whether this code takes an id from the caller, and whether it says whose the record has to be. `given` are names from the address."""
    apart = {name for match in TAKEN_APART.finditer(text) for name in re.findall(r"[\w$]+", match[1])}
    sent = apart.union(name for match in SENT.finditer(text) for name in match.groups() if name)
    rest = SIGNED_IN.sub("", SENT.sub("", text))
    for name in given | apart:
        rest = re.sub(rf"\b{re.escape(name)}\b", "", rest)
    return any(ID.search(name) and not NOT_THEIRS.search(name) for name in sent), bool(OWNER.search(rest))


def hashed(*texts: str) -> str:
    """What tells this code from any other, however it is laid out."""
    return hashlib.sha256(" ".join("\n".join(texts).split()).encode()).hexdigest()[:12]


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
    check: str | None = field(init=False)
    takes_id: bool = field(init=False)
    owner: bool = field(init=False)

    def __post_init__(self) -> None:
        whole = f"{self.text}\n{self.front}"
        text = PUBLIC.sub(lambda match: " " * len(match[0]), whole)
        asks = [found for found in (CHECK.search(_line_mutants.code(text, PurePosixPath(self.file).suffix.lower())), CHECK_TEXT.search(text)) if found]
        self.check = _shown(whole[slice(*min(found.span() for found in asks))]) if asks else None
        named = {name for match in PARAMETER.finditer(self.path) for name in match.groups() if name}
        takes, self.owner = _whose(self.text.replace(self.path, ""), named)
        # A middleware that signs someone in names them too: it only compares a record's owner if it is given the id of one.
        takes_first, compares = _whose(self.front, named)
        self.owner = self.owner or takes_first and compares
        self.takes_id = bool(named or takes or takes_first or ONE_ID.search(self.text) or any(ID.search(name) and not NOT_THEIRS.search(name) for name in self.sent)
                             or not self.path.startswith("/") and NAMED_ID.search(TAKES.split(self.text, maxsplit=1)[0]))
        self.path = _verification.redact(self.path)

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


def written(path: Path) -> str:
    """The text of a file, "" when it is larger than 1 MiB or no text."""
    if text := _evidence.optional_text(path):
        return text.removeprefix("\ufeff") if "\0" not in text[:8000] else ""
    try:
        raw = path.read_bytes() if path.stat().st_size <= 1024 * 1024 else b""
    except OSError:
        return ""
    wide = raw.startswith((b"\xff\xfe", b"\xfe\xff"))  # What PowerShell writes.
    return raw.decode("utf-16" if wide else "latin-1", "replace") if wide or b"\0" not in raw[:8000] else ""


class Sources:
    """The project's own code, apart from its tests and what tools generate."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.names = [path.as_posix() for path in _evidence.evidence_files(root)]
        try:
            listed = _provenance.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ".", check=False) or ""
        except ValueError:  # Git is missing.
            listed = ""
        # An address can hold a word such as `build`, which elsewhere names what a tool made.
        self.names += sorted({name for name in listed.split("\0") if name and _addressed(name) and os.path.isfile(root / name)}.difference(self.names))
        self.code: dict[str, str] = {}
        self.tests: dict[str, str] = {}
        self.large: list[str] = []
        for name in self.names:
            if PurePosixPath(name).suffix.lower() in READ:
                text = self.text(name)
                if not text and (root / name).stat().st_size > 1024 * 1024:
                    self.large.append(name)
                if _addressed(name):
                    self.code[name] = text
                elif _markdown.is_test_path(name) and (_markdown.is_test_path(f"{PurePosixPath(name).parent}/x") or OWN_TEST.search(name) or TESTS.search(text) or not _makes_routes(name, text)):
                    self.tests[name] = text
                elif not _leftovers.GENERATED.search(name):
                    self.code[name] = text
        self._read: dict[str, Code] = {}
        self._imports: dict[str, dict[str, tuple[str, str]]] = {}

    def text(self, name: str) -> str:
        return written(self.root / name)

    def read(self, name: str) -> Code:
        if name not in self._read:
            self._read[name] = Code(self.code[name], PurePosixPath(name).suffix.lower())
        return self._read[name]

    def line(self, name: str, at: int) -> int:
        return self.read(name).line(at)

    def _imported(self, near: str) -> dict[str, tuple[str, str]]:
        """The names that a file imports, each with where it comes from and what it is called there. A path from the project's top begins with a slash."""
        if near not in self._imports:
            names = self._imports[near] = {}
            folder = f"/{PurePosixPath(near).parent.as_posix()}".removesuffix("/.")
            for match in IMPORTS.finditer(self.code[near]):
                if match["script"]:
                    module = re.sub(r"\.[cm]?[jt]sx?$", "", match["script"])
                    module = posixpath.normpath(f"{folder}/{module}") if module.startswith(".") else re.sub(r"^(?:@/|~/|#/?|/)+(?:src/)?", "", module)
                    head, _, listed = match["names"].partition("{")
                    names |= {one["name"]: (module, "default") for one in IMPORTED.finditer(re.sub(r":.*", "", head.replace("*", "")))}
                else:
                    dotted, listed = match["module"] or match["whole"], match["taken"] or ""
                    up = len(dotted) - len(dotted.lstrip("."))
                    path = dotted.lstrip(".").replace(".", "/")
                    module = posixpath.normpath("/".join([folder, *[".."] * (up - 1), path])) if up else path
                    if match["whole"]:
                        names[match["alias"] or dotted.partition(".")[0]] = (module, "")
                names |= {one["alias"] or one["name"]: (module, one["name"]) for one in IMPORTED.finditer(re.sub(r"[#/].*", "", listed))}
        return self._imports[near]

    def _place(self, words: list[str], near: str) -> tuple[str, int] | None:
        """Where the function or class is written: where this file imports it from, in this file, beside it, in the file or folder its name
        begins with, or in the only file that has it. None where that leaves several."""
        module, own = self._imported(near).get(words[0], ("", ""))
        folder, places = PurePosixPath(near).parent, self._defined.get(words[-1], [])
        part = len(words) > 1  # `orders.list`: the import may name a file, or a folder that holds it.
        ends = (f"/{module.lstrip('/')}", *([posixpath.normpath(f"/{module}/{own}")] if part else []))
        there = [[place for place in self._defined.get(name, []) if f"/{MODULE.sub('', place[0])}".endswith(ends)] for name in (words[-1:] if part else [own, "default"])] if module else []
        named = [place for place in places if part and words[-2] in (PurePosixPath(place[0]).stem, PurePosixPath(place[0]).parent.name)]
        # `orders := api.OrderAPI{DB: db}` says in which package the methods of `orders` stand.
        made = re.search(rf"\b{re.escape(words[0])}\s*:?=\s*&?(\w+)\.\w+\s*[{{(]", self.code[near]) if part and near.endswith(".go") else None
        packed = [place for place in places if made and PurePosixPath(place[0]).parent.name == made[1]]
        for some in (*there, packed, [place for place in places if place[0] == near], [place for place in places if PurePosixPath(place[0]).parent == folder], named, places):
            if some:
                return some[0] if len(some) == 1 else None
        return None

    @functools.cached_property
    def _defined(self) -> dict[str, list[tuple[str, int]]]:
        """Where every function and class is written, and what each script hands out by default."""
        found: dict[str, list[tuple[str, int]]] = {}
        for file, text in self.code.items():
            own: dict[str, int] = {}
            for match in DEFINED.finditer(text):
                if not text[text.rfind("\n", 0, match.start()) + 1:match.end()].lstrip().startswith(("//", "#", "*", "/*")):
                    own.setdefault(match["name"] or match["member"], match.start())
                    found.setdefault(match["name"] or match["member"], []).append((file, match.start()))
            if (given := DEFAULT.search(text)) and (at := own.get(given["same"]) if given["same"] else given.start()) is not None:
                found.setdefault("default", []).append((file, at))
        return found

    def definition(self, word: str, near: str) -> Answer:
        """What a function or class named here does, with the decorators above it, or nothing where it is not clear which one is meant."""
        words = [part for part in re.split(r"\.|::", word) if part not in RECEIVERS]
        if not words or not (place := self._place(words, near)):
            return Answer()
        file, start = place
        code = self.read(file)
        return Answer(code.block(_first_mark(code, start)), file=file)

    def in_front(self, text: str, near: str) -> str:
        """What the decorators and dependencies of a Python function do, which its own code only names."""
        words = dict.fromkeys(match[1] for match in NEEDED.finditer(text)) if near.endswith(".py") else ()
        return "\n".join(filter(None, (self.definition(word, near).text for word in words)))

    def follow(self, name: str, code: Code, spans: list[tuple[int, int]]) -> Answer:
        """What the functions do that these arguments only name. The last argument answers; the others, and what wraps it, come first."""
        own, front, file, missing = [], [], "", None
        for start, end in spans:
            inline = INLINE.search(code.bare[start:end])
            words: dict[str, bool] = {}  # Whether each is called here, as `wrap` is in `wrap(handler)`.
            for match in WORD.finditer(code.bare, start, start + inline.start() if inline else end):
                if match[0] not in NO_NAME and len(words) < 8:
                    words.setdefault(match[0], bool(re.match(r"\s*\(", code.bare[match.end():end])))
            answers = [] if inline or (start, end) != spans[-1] else [word for word, called in words.items() if not called] or list(words)
            for word, called in words.items():
                found = self.definition(word, name) if called or not inline else Answer()
                if word in answers:
                    own.append(found.text)
                    file, missing = found.file or file, word
                    front.append(self.in_front(found.text, found.file))
                else:
                    front.append(found.text)
        return Answer("\n".join(filter(None, own)), "\n".join(filter(None, front)), None if any(own) else missing, file)

    def exports(self, name: str) -> Iterator[tuple[str, int, Answer]]:
        """What a script hands out: each name, where it stands and the code behind it."""
        code = self.read(name)
        for match in EXPORTS.finditer(code.bare):
            if match["list"]:
                close = code.end(match.start("list"))
                source = FROM.match(code.text, close + 1)
                for start, end in code.parts(match.start("list")):
                    own, _, given = code.text[start:end].partition(" as ")
                    text = self.definition(source[2] if source and source[2] else own.strip(), name).text
                    yield given.strip() or own.strip(), start, Answer(code.text[match.start():source.end() if source else close + 1] + "\n" + text, missing=None if text else own.strip())
                continue
            answer = Answer(code.block(match.start()))
            if not match["function"] and not match["its"]:  # A value, which may only name the function.
                behind = self.follow(name, code, [(match.end(), match.start() + len(answer.text))])
                answer = behind._replace(text=f"{answer.text}\n{behind.text}")
            yield match["named"] or match["name"] or match["common"] or "default", match.start(), answer


def _addressed(name: str) -> bool:
    """Whether a file's place is its address, and it stands neither among tests nor in what a tool made."""
    for place, _, _, _ in FILE_ROUTES:
        if found := place.search(name):
            before = f"{name[:found.start()]}/x"
            return not (_markdown.is_test_path(before) or _leftovers.GENERATED.search(before) or OWN_TEST.search(name) or "node_modules/" in name)
    return False


def _makes_routes(name: str, text: str) -> bool:
    return bool({".py": PYTHON_ROUTERS, ".go": GO_MADE}.get(PurePosixPath(name).suffix, MADE).search(text) or "@Controller(" in text)


def _first_mark(code: Code, start: int) -> int:
    """Where the decorators or attributes above a definition begin."""
    first = code.text.rfind("\n", 0, start) + 1
    while first:
        above = code.bare.rfind("\n", 0, first - 1) + 1
        line = code.bare[above:first].strip()
        opening = next((opening for opening, close in code.closing.items() if above <= close < first and opening < above), None) if line[:1] in (")", "]") else None
        above = code.bare.rfind("\n", 0, opening) + 1 if opening is not None else above
        if not code.bare[above:first].lstrip().startswith(("@", "#[")):
            break
        first = above
    return min(first, start) if code.bare[first:start].strip() else start


def _joined(prefix: str, path: str) -> str:
    return "/" + "/".join(part.strip("/") for part in (prefix, path) if part.strip("/")) if prefix else path


def _paths(code: Code, start: int, end: int, loose: bool) -> list[str]:
    """The addresses an argument names: a string, a list of them, a pattern, or parts put together. Unless `loose`, one has to look like a path."""
    if code.bare[start] == "[":
        return [path for one in code.parts(start) for path in _paths(code, *one, loose)]
    if code.bare[start] == "/":
        return [code.text[start:end][:60]]
    at, path, named = start, "", False
    while piece := PIECE.match(code.bare, at, end):
        if piece["text"]:
            at = code.bare.find(piece["text"][-1], piece.end(), end) + 1
            path += re.sub(r"(?<!\{)\$?\{([\w$]+)\}(?!\})", lambda match: code.constant(match[1], match[0]) if "`" in piece["text"] or "f" in piece["text"].lower() else match[0], code.text[piece.end():at - 1])
        else:
            at = piece.end()
            path += code.constant(piece["name"], f"${{{piece['name']}}}")
            named = named or bool(PATH_NAME.match(piece["name"]))
        rest = code.bare[at:end].lstrip()
        if not rest:
            return [path] if loose or named or ADDRESS.match(path) else []
        if not rest.startswith("+"):
            break
        at = end - len(rest) + 1
    return ["${" + " ".join(code.text[start:end].split())[:60] + "}"] if loose and not INLINE.search(code.bare[start:end]) else []


def _scope(scopes: list[Scope], name: str, at: int) -> Scope:
    """What holds for a router at this place: the innermost, or latest, of its name."""
    return next((scope for scope in reversed(scopes) if scope.name == name and scope.start <= at <= scope.end), Scope(0, 0, name))


def _called(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    """`app.get("/users", …)`, `router.route("/users").get(…)`, `fastify.route({ method, url, handler })` and their like."""
    made = {match["name"]: Scope(0, 0, match["name"]) for match in TYPED.finditer(code.text)}
    chains: list[tuple[int, Scope, int]] = []  # How sure it is that this is a router: 2 made here, 1 named like one, 0 neither.
    for match in MADE.finditer(code.text):
        end = code.closing.get(match.end() - 1)
        if end is None:
            continue
        given, asks = PREFIX.search(code.text, match.end(), end), ""
        prefix = given[1] if given else ""
        for link, at, opening in code.links(end + 1):
            spans = code.parts(opening)
            if link == "basePath" and spans:
                prefix = "".join(_paths(code, *spans[0], True)[:1])
            elif link in ("use", "guard") and spans and code.bare[spans[0][0]] not in "\"'`":
                asks += code.text[at:code.end(opening) + 1]
        scope = Scope(0, 0, match["name"] or "", prefix, asks)
        chains.append((2, scope._replace(asks=""), end + 1))
        if match["name"]:
            made[match["name"]] = scope
    mounted: dict[str, list[Scope]] = {}
    for match in MOUNT.finditer(code.bare):  # `app.use("/admin", requireAdmin, admin)` holds for every route of `admin`, and there can be several.
        spans = code.parts(match.start("open"))
        if len(spans) > 1 and (held := made.get(code.text[slice(*spans[-1])])):
            asks = code.text[match.start():match.end()] + code.text[spans[0][1]:spans[-1][0]] + held.asks
            mounted.setdefault(held.name, []).extend(held._replace(prefix=_joined(path, held.prefix), asks=asks) for path in _paths(code, *spans[0], False))
    for match in ON.finditer(code.bare):
        on = match["on"]
        if not CLIENTS.match(on) or on in made:
            sure = 2 if on in made else 1 if ROUTERS.match(on) else 0
            chains.extend((sure, scope, match.end()) for scope in mounted.get(on) or [made.get(on, Scope(0, 0, on))])
    for sure, scope, start in chains:
        path: list[str] | None = None
        asks = scope.asks
        links = list(code.links(start))
        for link, at, opening in links:
            spans = code.parts(opening)
            if not spans:
                continue
            first, rest, call = spans[0], spans[1:], code.text[at:code.end(opening) + 1]
            shape = code.bare[first[0]]
            places: list[tuple[str, str]] = []
            where = first[0]
            if link in METHODS and path is not None:
                if link == "all" and opening != links[-1][2]:  # `.all(requireUser)` stands in front of the methods after it.
                    asks += call
                    continue
                places, rest, where = [(METHODS[link], one) for one in path], spans, at
            elif link in METHODS and rest:
                places = [(METHODS[link], one) for one in _paths(code, *first, sure == 2 or bool(ASKED.match(code.bare, rest[-1][0])))]
            elif link == "on" and len(spans) > 2:
                verbs = re.findall(r"[\"'`](\w+)[\"'`]", code.text[slice(*first)])
                places, rest = [(verb, one) for verb in verbs if verb.isupper() for one in _paths(code, *spans[1], True)], spans[2:]
            elif link == "route" and shape == "{":
                entries = code.entries(first[0])
                verbs = re.findall(r"[\"'`](\w+)[\"'`]", code.text[slice(*entries.get("method", (0, 0)))])
                address = entries.get("url") or entries.get("path")
                places = [(verb.upper().replace("*", "ALL"), one) for verb in verbs or ["ALL"] for one in _paths(code, *address, True)] if address else []
                rest = [*(entries[key] for key in FASTIFY_FIRST if key in entries), entries.get("handler", first)]
            elif link == "openapi" and rest:
                about = code.text[slice(*first)] + sources.definition(code.bare[slice(*first)], name).text
                found = re.search(r"\bmethod\s*:\s*[\"'`](\w+)", about), re.search(r"\bpath\s*:\s*[\"'`]([^\"'`]+)", about)
                places = [(found[0][1].upper(), found[1][1])] if found[0] and found[1] else []
            elif link == "route" and not rest:
                path = _paths(code, *first, True)
                continue
            elif link == "use" and rest and ANSWERS.match(code.bare, *rest[-1]):
                places = [("ALL", one) for one in _paths(code, *first, True)]
            if not sure and not (places and ASKED.match(code.bare, rest[-1][0])):
                break
            if not places:
                if link in ("use", "guard", "onBeforeHandle", "derive") and shape not in "\"'`":
                    asks += call  # It stands in front of the rest of the chain.
                continue
            behind = sources.follow(name, code, rest)
            text = "\n".join(filter(None, (asks, call, behind.text)))
            yield from (Door(verb, _joined(scope.prefix, one), name, sources.line(name, where), text, behind.front, behind.missing) for verb, one in places)


def _by_place(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    """Files whose place is their address."""
    for place, prefix, answers, needs in FILE_ROUTES:
        if not (found := place.search(name)) or not (shown := needs.search(code.text)):
            continue
        given = found.groupdict()
        parts = (given["path"] or "").split("/")
        if "loader" in answers:  # Remix parts folders with dots as well, and keeps a folder's own page in `route`.
            parts = [part.removesuffix("_") for part in re.split(r"[/.](?![^\[]*\])", (given["path"] or "").removesuffix("/route"))]
        path = _joined(prefix, "/" + "/".join(part for part in parts if part and not re.fullmatch(r"\(.*\)|@\w+|index|_\w*", part)))
        doors = [Door(answers[""], path, name, sources.line(name, shown.end()), code.text[:BODY_CHARS])] if "" in answers else [
            Door((given.get("verb") or answers[exported]).upper(), path, name, sources.line(name, at), *answer[:3])
            for exported, at, answer in sources.exports(name) if exported in answers]
        if doors:
            yield from doors
            return


def _by_name(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    """Procedures and server actions, which a browser calls by name."""
    text = code.text
    nested = [(match["name"], match.end(), code.end(match.end() - 1)) for match in NESTED.finditer(code.bare)] if "ocedure" in text else []
    for place, pattern in NAMED:
        for match in pattern.finditer(text) if place.search(name) else ():
            own = match["constant"] or match["name"]
            start = match.start("constant") if match["constant"] else match.start()
            step = start
            if match["name"] and match["name"] != "default":  # An entry of an object, up to the next one.
                while (found := re.compile(r"[,()\[\]{}]").search(code.bare, step)) and found[0] in "([{":
                    step = code.end(found.start()) + 1
                whole = text[start:found.start() if found else len(text)]
            else:
                whole = code.block(match.start())
            if match["method"].endswith("rocedure") and not PROCEDURE.search(whole):
                continue
            path = ".".join([*(router for router, first, last in nested if first <= start <= last), own])
            yield Door(match["method"].rpartition(".")[2], path, name, sources.line(name, match.start()), whole)
    if SERVER_FILE.match(text):
        for exported, at, answer in sources.exports(name):
            if not LITERAL.match(code.bare, at, at + 200) or "=>" in answer.text:
                written = re.match(r"export\s+default\s+(?:async\s+)?function\s+(\w+)", answer.text)
                yield Door("action", written[1] if written else exported, name, sources.line(name, at), *answer[:3])
    elif "use server" in text:
        for match in SERVER_INSIDE.finditer(text):
            yield Door("action", match[1] or match[2] or "inline", name, sources.line(name, match.start()), code.block(match.start()))


def _classes(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    """Classes whose decorators name the address of each method."""
    for held in CLASS.finditer(code.flat(0, len(code.bare))):
        if not (base := BASE.search(code.bare, *held.span("marks"))):
            continue
        given = code.parts(base.start("open")) if base["open"] else []
        if given and code.bare[given[0][0]] == "{":
            given = [span for key, span in code.entries(given[0][0]).items() if key == "path"]
        prefixes = [path for span in given[:1] for path in _paths(code, *span, True)] if base["kind"].endswith(("Controller", "Route")) else []
        opening = held.start("body")
        for member in MEMBER.finditer(code.flat(opening + 1, code.end(opening))):
            start = opening + 1 + member.start()
            marks = code.text[start:opening + 1 + member.end("marks")]
            for mark in MARK.finditer(code.bare, start, opening + 1 + member.end("marks")):
                spans = code.parts(mark.start("open")) if mark["open"] else []
                verb = METHODS.get(mark["verb"].lower()) or {"Sse": "GET", "SubscribeMessage": "message"}.get(mark["verb"], mark["verb"])
                own = [path for span in spans[:1] for path in _paths(code, *span, True)]
                paths = [_joined(prefix or "/", one).rstrip("/") or "/" for prefix in prefixes or [""] for one in own or [""]] if verb.isupper() else own[:1] or [member["name"]]
                # What a method says about who may call it goes before what its class says.
                text = ("" if PUBLIC.search(marks) else code.text[slice(*held.span("marks"))] + "\n") + marks + code.block(opening + 1 + member.end("marks"))
                yield from (Door(verb, path if verb.isupper() else path or member["name"], name, sources.line(name, mark.start()), text) for path in paths)


def _scripts(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    yield from _called(sources, name, code)
    yield from _by_place(sources, name, code)
    yield from _by_name(sources, name, code)
    if BASE.search(code.bare):
        yield from _classes(sources, name, code)


def _verbs(given: str, other: str) -> str:
    """The methods that `methods=[…]` names."""
    found = HTTP_METHODS.search(given)
    return "|".join(re.findall(r"[A-Z]{3,}", found[0].upper().partition("=")[2])) or "ALL" if found else other


def _per_method(sources: Sources, name: str, at: int, path: str, answer: Answer, asks: str) -> Iterator[Door]:
    """A class that answers each method with a function of its own name."""
    text = answer.text
    verbs = list(CLASS_VERB.finditer(text))
    head = text[:re.search(r"^[ \t]+(?:@|(?:async\s+)?def\b)", text, re.MULTILINE).start()] if verbs else text
    code = Code(text, ".py")
    for verb, own in [(verb[1].upper(), f"{head}\n{code.block(_first_mark(code, verb.start(1)))}") for verb in verbs] or [("ALL", text)]:
        yield Door(verb, path, name, sources.line(name, at), own, f"{asks}\n{sources.in_front(own, answer.file)}")


def _python(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    text, bare = code.text, code.bare
    scopes = [Scope(match.end(), len(text), match["name"], given[1] if (given := PREFIX.search(text, match.end(), code.end(match.start("open")))) else "",
                    text[match.start():code.end(match.start("open")) + 1]) for match in PYTHON_ROUTERS.finditer(bare)]
    group: list[re.Match[str]] = []
    for mark in DECORATOR.finditer(bare):
        group.append(mark)
        after = code.end(mark.start("open")) + 1 if mark["open"] else mark.end()
        if not (written := DEFINES.match(bare, after)):
            if not re.match(r"\s*@", bare[after:after + 200]):
                group = []
            continue
        whole = code.block(group[0].start())
        front = sources.in_front(whole, name)
        # What a function takes that is no part of the address comes from the caller too, unless something else fills it in.
        takes = [bare[start:end] for start, end in code.parts(written.start("open"))] if written["open"] and written["kind"] == "def" else []
        sent = tuple(re.match(r"\**(\w*)", one)[1] for one in takes if not re.search(r"\b(?:Depends|Security|Annotated)\b", one))
        for one in group:
            spans = code.parts(one.start("open")) if one["open"] else []
            if one["verb"] in ("on_request", "on_call"):
                yield Door(ROUTED[one["verb"]], written["name"], name, sources.line(name, one.start()), whole, front)
            if one["verb"] not in ROUTED or not spans:
                continue
            scope = _scope(scopes, one["on"].rstrip("."), one.start())
            named = next((start + key.end() for start, end in spans if (key := re.match(r"(?:path|rule|route)\s*=\s*", bare[start:end]))), None)
            first = spans[0] if named is None else (named, next(end for start, end in spans if start < named <= end))
            paths = [path for path in _paths(code, *first, bool(scope.end)) if path.startswith(("/", "$", "{")) or not path and one["on"]]
            for path in paths if "=" not in bare[slice(*first)] else ():
                address = _joined(scope.prefix, path or "/")
                if written["kind"] == "class":
                    yield from _per_method(sources, name, first[0], address, Answer(whole, file=name), scope.asks)
                else:
                    yield Door(_verbs(text[one.start("open"):code.end(one.start("open"))], ROUTED[one["verb"]]), address, name, sources.line(name, first[0]), whole, f"{scope.asks}\n{front}", None, sent)
        group = []
    for match in ADDED.finditer(bare):
        opening = match.start("open")
        spans = code.parts(opening)
        paths = [span for span in spans if re.match(r"[rRfF]?[\"']/", text[slice(*span)])]
        asks = _scope(scopes, bare[bare.rfind("\n", 0, match.start()) + 1:match.start()].strip().rstrip("."), match.start())
        rest = [span for span in spans if span not in paths and not HANDLER_NAME.match(bare[slice(*span)])]
        behind = sources.follow(name, code, sorted(rest, key=lambda span: not bare.startswith(("dependencies", "decorators"), span[0])))
        listed = "|".join(re.findall(r"[\"']([A-Z]{3,7})[\"']", text[opening:code.end(opening)]))
        for path in (path for span in paths for path in _paths(code, *span, False)):
            if re.search(r"^class\s", behind.text, re.MULTILINE) and not listed:
                yield from _per_method(sources, name, paths[0][0], _joined(asks.prefix, path), behind, asks.asks)
            else:
                yield Door((match["verb"] or listed or ("ALL" if behind.missing else "GET")).upper(), _joined(asks.prefix, path), name, sources.line(name, paths[0][0]),
                           f"{text[match.start():code.end(opening) + 1]}\n{behind.text}", f"{asks.asks}\n{behind.front}", behind.missing)
    for match in DJANGO.finditer(bare) if DJANGO_FILE.search(bare) else ():
        spans = code.parts(match.start("open"))
        if len(spans) < 2 or not re.match(r"[rRfF]?[\"']", text[slice(*spans[0])]):
            continue
        view = [word for word in WORD.findall(bare[slice(*spans[1])]) if word not in NO_NAME]
        behind = sources.follow(name, code, spans[1:2])
        if view and (not any(PLAIN_VIEW.match(word.partition(".")[0]) for word in view) or CHECK.search(bare, *spans[1])):
            path = text[slice(*spans[0])].lstrip("rRfF").strip("\"'")
            yield Door("ALL", "/" + path.lstrip("^/"), name, sources.line(name, match.start()), f"{text[slice(*spans[1])]}\n{behind.text}", behind.front,
                       behind.missing if not CHECK.search(bare, *spans[1]) else None, ("id",) if match["set"] else ())  # A set answers for one record as well.


def _go(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    text, bare = code.text, code.bare
    scopes: list[Scope] = []
    for match in GO_MADE.finditer(bare):
        if match["typed"]:
            scopes.append(Scope(match.start(), len(bare), match["typed"]))
            continue
        opening = match.start("open") if match["open"] else match.start("inside")
        parent = _scope(scopes, (match["on"] or match["outer"]).rpartition(".")[2], match.start())
        spans = code.parts(opening) if match["group"] or match["inside"] else []
        own = _paths(code, *spans[0], False) if spans else []
        end = len(bare) if match["open"] else code.end(opening)
        # A group of routes: what its making asks holds for all of them.
        asks = parent.asks + (text[match.start("on"):code.end(opening) + 1] if match["group"] else "")
        scopes.append(Scope(match.start(), end, match["name"] or match["inner"], _joined(parent.prefix, own[0]) if own else parent.prefix, asks))
    for match in GO_ON.finditer(bare):
        on = match["on"].rpartition(".")[2]
        scope = _scope(scopes, on, match.start())
        if not scope.end and not GO_ROUTERS.match(on):
            continue
        links = [(link, at, opening, code.parts(opening)) for link, at, opening in code.links(match.end())]
        named = [verb for link, _, opening, _ in links if link == "Methods" for verb in re.findall(r"\b(?:Method)?([A-Z][A-Za-z]{2,5})\b", text[opening:code.end(opening)].replace("http.", ""))]
        path = next((one for link, _, _, spans in links if link in ("Path", "PathPrefix") and spans for one in _paths(code, *spans[0], True)), None)
        asks, under = scope.asks, scope.prefix
        for link, at, opening, spans in links:
            if link not in GO_DOORS or not spans:  # `g.Group("/user").Use(requireAdmin).POST("", create)` makes its group on the way.
                under = _joined(under, "".join(_paths(code, *spans[0], True)[:1])) if link == "Group" and spans else under
                asks += text[at:code.end(opening) + 1] if link in ("With", "Group", "Use") else ""
                continue
            verbs = [(found[1] or found[2]).upper() for start, end in spans[:1] if (found := GO_METHOD.match(text[start:end]))] or (
                [(word or name).upper() for word, name in re.findall(r"\"([A-Z]+)\"|\bMethod([A-Z][a-z]+)\b", text[slice(*spans[0])])] if link == "Match" else [])
            rest = spans[1:] if verbs else spans
            found = [path] if path is not None else _paths(code, *rest[0], bool(scope.end)) if len(rest) > 1 else []
            behind = sources.follow(name, code, (rest[2:] + rest[1:2] if "labstack/echo" in text else rest[1:]) or rest)  # Echo names what comes first last.
            for one in found:
                written, _, address = one.rpartition(" ")  # Go's own server: "DELETE /orders/{id}".
                call = "\n".join(filter(None, (asks, text[at:code.end(opening) + 1], behind.text)))
                for verb in [written] if written in _VERBS else verbs or [verb.upper() for verb in named] or [GO_DOORS[link]]:
                    yield Door(verb, _joined(under, address), name, sources.line(name, rest[0][0]), call, behind.front, behind.missing)


def _rust(sources: Sources, name: str, code: Code) -> Iterator[Door]:
    text, bare = code.text, code.bare
    scopes = []
    for match in RUST_PREFIX.finditer(bare):  # `.nest("/api", …)` holds its routes, and those of `web::scope("/api")` follow it.
        opening = match.start("nest" if match["nest"] else "scope")
        links = [(match.start(), opening), *((at, opened) for _, at, opened in (() if match["nest"] else code.links(code.end(opening) + 1)))]
        if spans := code.parts(opening):
            prefix = "".join(_paths(code, *spans[0], True)[:1])
            scopes.append((match.start(), code.end(links[-1][1]), prefix))
            if (held := re.match(r"\w+", text[slice(*spans[-1])])) and (made := re.search(rf"\b(?:let\s+(?:mut\s+)?|fn\s+){held[0]}\b", bare)):
                scopes.append((made.start(), made.start() + len(code.block(made.start())), prefix))
    for match in RUST_ROUTE.finditer(bare):
        spans = code.parts(match.start("open"))
        if not spans or text[spans[0][0]] != '"':
            continue
        path = ""
        for prefix in (prefix for start, end, prefix in scopes if start < match.start() < end):
            path = _joined(path, prefix)
        path = _joined(path, text[slice(*spans[0])].strip('"'))
        # `web::resource("/x")` names its handlers in the calls that follow it.
        for start, end in spans[1:2] or [(at, code.end(opening) + 1) for link, at, opening in code.links(code.end(match.start("open")) + 1) if link in ("to", "route")]:
            at, verb = start, "ALL"
            while found := RUST_VERB.search(bare, at, end):
                at = close = code.end(found.start("open")) + 1
                verb = verb if found["verb"] == "to" else found["verb"].upper().replace("ANY", "ALL")
                given = code.parts(found.start("open"))
                if not given:
                    continue  # `web::delete().to(handler)`
                behind = sources.follow(name, code, given)
                yield Door(verb, path, name, sources.line(name, spans[0][0]), f"{text[found.start():close]}\n{behind.text}", behind.front, behind.missing)
    for match in RUST_ATTRIBUTE.finditer(bare):
        given = text[match.start("open"):code.end(match.start("open"))]
        if path := re.search(r"\"([^\"]*)\"", given):
            verbs = re.findall(r"method\s*=\s*\"(\w+)\"", given) or [match["verb"].upper().replace("ROUTE", "ALL")]
            yield Door("|".join(verbs), path[1], name, sources.line(name, match.start("open")), code.block(match.start()))


READERS = {".py": _python, ".go": _go, ".rs": _rust, **dict.fromkeys(JS, _scripts)}
HINTS = {".py": re.compile(r"@[\w.]*(?:route|get|post|put|patch|delete|websocket|on_request|on_call)\s*\(|\badd_\w+\(|\bRoute\(|\bweb\.|urlpatterns|\bget_urls\(|\.register\("), ".go": re.compile(r"\.\s*(?:GET|POST|PUT|PATCH|DELETE|Any|Get|Post|Put|Patch|Delete|Handle\w*|Method\w*)\("),
         ".rs": re.compile(r"\broute\b|\bresource\(|#\[(?:\w+::)?(?:get|post|put|patch|delete)\("),
         **dict.fromkeys(JS, re.compile(rf"\.\s*(?:{'|'.join(METHODS)}|route|on|openapi|use)\s*[(<]|use server|rocedure\b|\bon(?:Request|Call)\b|\bdefineAction\b|\bcreateServerFn\b|@(?:\w*Controller|Route|Resolver|WebSocketGateway)\b"))}


def doors(sources: Sources) -> list[Door]:
    """Every place a request can reach: first those that ask nobody and change something."""
    found: dict[tuple[str, int, str, str], Door] = {}
    for name, text in sources.code.items():
        suffix = PurePosixPath(name).suffix.lower()
        by_place = _addressed(name) or re.search(r"(?:^|/)convex/|\.remote\.", name)
        if (reader := READERS.get(suffix) or by_place and _scripts) and (by_place or HINTS[suffix].search(text)):
            for door in reader(sources, name, sources.read(name)):
                found.setdefault((name, door.line, door.name, door.fingerprint), door)
    return sorted(found.values(), key=lambda door: (door.check is not None, door.owner, not door.changes, not door.takes_id, door.file, door.line))


def shared(sources: Sources) -> list[dict[str, Any]]:
    """Checks that stand in front of several doors, so a door without its own may still be covered."""
    rows = []

    def row(name: str, at: int, text: str, note: str = "", under: str | None = None, whole: str | None = None) -> bool:
        plain = PUBLIC.sub("", text)
        found = CHECK.search(_line_mutants.code(plain, PurePosixPath(name).suffix.lower())) or CHECK_TEXT.search(plain)
        if found:
            shown = _shown(plain[slice(*found.span())]) + note
            rows.append({"file": name, "line": sources.line(name, at), "text": shown, **({} if under is None else {"under": under}), "fingerprint": hashed(shown, text if whole is None else whole)})
        return bool(found)

    for name, text in sources.code.items():
        front = BEFORE_PAGES.search(name) and (NEXT.search(f"{text}\n/{name}") or HANDED_ON.search(text))
        if not front and not IN_FRONT.search(text):
            continue
        code = sources.read(name)
        if front:
            note = ", before the addresses it is set for"
            whole = "" if re.search(r"layout[\w.]*$", name) else code.text  # A middleware says anywhere in it whom it lets through and where, and a layout mostly draws.
            if found := CHECK.search(code.bare) or CHECK_TEXT.search(code.text):
                row(name, found.start(), code.text[found.start():found.start() + 200], note, whole=whole)
            elif found := HANDED_ON.search(code.text):
                rows.append({"file": name, "line": sources.line(name, found.start()), "text": f"{found[0]}{note}", "fingerprint": hashed(found[0], whole)})
            else:
                row(name, 0, "\n".join(sources.definition(word, name).text for word in dict.fromkeys(WORD.findall(code.bare)) if word not in NO_NAME), note, whole=whole)
            continue
        for match in IN_FRONT.finditer(code.text):
            opening = match.start("open") if match["open"] else match.start("call") if match["call"] else None
            if opening is not None and code.bare[opening] != "(":  # It stands in a string.
                continue
            if match["before"]:
                row(name, match.start(), code.block(match.start()), under="")
            elif opening is None:
                row(name, match.start(), match["set"] or match["classes"] or match["django"])
            elif match["given"] or match["made"]:
                if asks := re.search(r"\b(?:dependencies|auth)\s*=[\s\S]*", code.text[opening:code.end(opening)]):
                    row(name, match.start(), asks[0], whole=f"{asks[0]}\n{sources.in_front(asks[0], name)}")
            else:
                spans = code.parts(opening)
                under = (_paths(code, *spans[0], False) or [""])[0].rstrip("/*") if spans else ""
                # A bare `auth` in a list of arguments is a check, unless it is the router for /auth.
                call = f",{code.text[opening + 1:code.end(opening)]}" + ("" if under.endswith("auth") else ",")
                note = f", for {under}" if under else ""
                own, first = sources.follow(name, code, spans)[:2]
                whole = "\n".join([call, first, "" if ROUTE_CALL.search(own) else own])  # The routes it stands in front of are no part of a check.
                row(name, match.start() + 1, call, note, under, whole) or row(name, match.start() + 1, f"{own}\n{first}", note, under, whole)
    return rows


def _some(names: list[str]) -> str:
    return ", ".join(names[:SHOWN]) + (f" and {len(names) - SHOWN} more" if len(names) > SHOWN else "")


def _holds(sources: Sources, name: str, pattern: re.Pattern[str]) -> re.Match[str] | None:
    """Where a file says this, and not in a comment if the file is of a kind whose routes are read."""
    text = sources.code.get(name)
    found = pattern.search(sources.text(name) if text is None else text)
    return pattern.search(sources.read(name).text) if found and text and PurePosixPath(name).suffix.lower() in READERS else found


def unread(sources: Sources, found: list[Door]) -> list[str]:
    """What this list leaves out, and how to list it."""
    gaps: dict[str, str] = {}
    for name in sources.names:
        for what, files, content, how in UNREAD if name not in sources.tests else ():
            if what not in gaps and files.search(name) and (shown := _holds(sources, name, content)):
                kind = next(filter(None, shown.groups()), "") if shown.re.groups else ""
                gaps[what.format(kind)] = f"{what.format(kind)} are not in this list: {how}."
    rows = list(gaps.values())
    files = {door.file for door in found}
    listens = [name for name in sources.code if _holds(sources, name, LISTENS)] if not found and not gaps else []
    if silent := [name for name in sources.code if name not in files and ROUTE_FILE.search(name) and _holds(sources, name, ROUTE_CALL)
                  or PurePosixPath(name).suffix.lower() in JS and _holds(sources, name, ANY_ROUTE)]:
        rows.append(f"Not every route could be read in {_some(silent)}: list them by hand.")
    if sources.large:
        rows.append(f"Not read, being larger than 1 MiB: {_some(sources.large)}.")
    code = [name for name in sources.code if PurePosixPath(name).suffix.lower() in _integrity.CODE_SUFFIXES]
    if code and not found:
        rows.append(f"No route was found in {_output.plural(len(code), 'code file')}" + (f", though {_some(listens)} listens for requests: list them by hand." if listens else "."))
    return rows
