"""List what an attacker would try first in a web project: every door, every open table and every secret in reach.

It reads files and runs nothing. Each row is a lead to try against a local copy: a door with a check in sight can still
hand one customer's data to another, and one without may be public on purpose. Secrets are named by place, never shown."""

from __future__ import annotations

import argparse
import base64
from collections.abc import Iterator
from dataclasses import dataclass, field
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any

from . import leftovers as _leftovers
from .guard_data import ADDRESS, LOCAL_HOST, SETTING
from . import markdown as _markdown
from . import output as _output
from . import provenance as _provenance
from . import security_doors as _doors
from . import security_sheet as _sheet
from . import storage as _storage
from . import verification as _verification

SHOWN = 60
SQL_NAME = r"(?:\"?(?P<schema>\w+)\"?\.)?\"?(?P<name>\w+)\"?"
TABLE = re.compile(rf"\bcreate\s+(?:unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?{SQL_NAME}\s*(?:\(|as\b)", re.IGNORECASE)
ROW_SECURITY = re.compile(rf"\balter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?{SQL_NAME}\s+(?P<state>enable|disable)\s+row\s+level\s+security", re.IGNORECASE)
DROPPED = re.compile(rf"\bdrop\s+(?:table|view|function)\s+(?:if\s+exists\s+)?{SQL_NAME}", re.IGNORECASE)
POLICY = re.compile(rf"\b(?P<verb>create|drop)\s+policy\s+(?:if\s+exists\s+)?(?P<policy>\"[^\"]+\"|\w+)\s+on\s+{SQL_NAME}(?P<rest>[^;]*)", re.IGNORECASE)
VIEW = re.compile(rf"\bcreate\s+(?:or\s+replace\s+)?view\s+{SQL_NAME}(?P<rest>[^;]*?)\bas\b", re.IGNORECASE)
FUNCTION = re.compile(rf"\bcreate\s+(?:or\s+replace\s+)?function\s+{SQL_NAME}\s*\((?P<rest>.{{0,2000}}?(?P<mark>\$\w*\$).{{0,20000}}?(?P=mark)[^;]{{0,500}})", re.IGNORECASE | re.DOTALL)
REVOKED = re.compile(r"\brevoke\s+(?:all|execute)[^;]*\bon\s+(?P<all>all\s+)?functions?\b[^;]*\bfrom\b[^;]*\b(?:public|anon)\b", re.IGNORECASE)
ANYONE = re.compile(r"\b(?:using|with\s+check)\s*\(\s*\(?\s*true\s*\)?\s*\)", re.IGNORECASE)
ACTIONS = {"select": "read", "insert": "add", "update": "change", "delete": "delete", "all": "read and change"}
PEOPLE = {"anon": "anyone", "public": "anyone", "authenticated": "everyone signed in"}

SECRET_NAME = r"\w*(?:SECRET|PASSWORD|PASSWD|TOKEN|SALT|PRIVATE_KEY|API_KEY|SIGNING_KEY|ENCRYPTION_KEY)\w*"
BROWSER = r"\b(?:NEXT_PUBLIC|VITE|REACT_APP|EXPO_PUBLIC|NUXT_PUBLIC|GATSBY|PUBLIC)_"
CALLER = r"(?:req|request|ctx|c|event)\.(?:req\.)?\w*"
IDENTITY = r"(?:role|roles|isAdmin|is_admin|userId|user_id|ownerId|owner_id|price|unit_?amount|amount|total|discount|credits)"
RISKS = tuple((kind, re.compile(pattern, re.IGNORECASE), text) for kind, pattern, text in (
    ("exposed-secret", BROWSER + r"\w*(?:SECRET|SERVICE_ROLE|PRIVATE|PASSWORD|ADMIN_KEY)\w*|" + BROWSER + r"(?:OPENAI|ANTHROPIC|GEMINI|MISTRAL|GROQ|RESEND|SENDGRID|TWILIO)\w*KEY\w*",
     "its prefix puts this secret in the page that every visitor downloads"),
    ("exposed-secret", r"\bdangerouslyAllowBrowser\s*:\s*true", "the model provider's key goes to every visitor's browser"),
    ("known-secret", rf"\benv\W{{1,3}}(?!\w*(?:ANON|PUBLIC|PUBLISHABLE|SITE_)){SECRET_NAME}\W{{0,3}}\s*(?:\|\||\?\?)\s*[\"'][^\"'\s]{{3,}}[\"']"
     rf"|(?:getenv|environ\.get|\benv(?:\.\w+)?|\bconfig)\(\s*[\"']{SECRET_NAME}[\"']\s*,\s*(?:default\s*=\s*)?[\"'][^\"'\s]{{3,}}[\"']"
     r"|^\s*(?:(?:export\s+)?const\s+|app\.)?(?:\w+_)?(?:SECRET_KEY|JWT_SECRET|SESSION_SECRET|AUTH_SECRET)\s*=\s*[\"'][^\"'\s]{6,}[\"']"
     r"|\bsecret\s*:\s*[\"'][^\"'\s]{4,}[\"']|\bjwt\.(?:sign|encode|verify|decode)\(\s*(?:\{[^}\n]*\}|[^,\"'`\n{]+),\s*[\"'][^\"'\n]{3,}[\"']",
     "everyone who can read the code knows this secret, and can sign what it signs"),
    ("sql-text", r"\b(?:query|execute|raw|\$queryRawUnsafe|\$executeRawUnsafe)\(\s*(?:f[\"']|`[^`]*\$\{|[\"'][^\"'\n]*[\"']\s*(?:\+|%|\.format\())"
     r"|(?:\bf[\"']|(?<![\w)])`)(?:select|insert into|update|delete from)\b[^\"'`\n]*\{|[\"'`](?:select|insert into|update|delete from)\b[^\"'`\n]*(?:=|like|\()\s*'?[\"'`]\s*\+",
     "a value is written into the SQL text instead of being passed beside it"),
    ("shell-text", r"(?:(?<![\w.])|\b(?:child_process|cp)\.)exec(?:Sync)?\(\s*(?:`[^`]*\$\{|[\"'][^\"']*[\"']\s*\+)|\bos\.system\(\s*f?[\"'][^\"']*(?:\{|[\"']\s*[+%])|\bshell\s*=\s*True", "a shell runs this text"),
    ("raw-html", r"\bdangerouslySetInnerHTML\b(?!.*JSON\.stringify)|\.innerHTML\s*=(?!=|\s*[\"'`][^$]*[\"'`]\s*;?\s*$)|\bv-html\s*=|\{@html\b|\|\s*safe\b\s*\}\}|\bmark_safe\(",
     "what a user typed can run as code if it reaches this HTML"),
    ("runs-code", r"(?<![\w.])eval\(\s*(?![\"')])|\bnew Function\(\s*(?!\))|\bpickle\.loads?\(|\byaml\.load\((?![^)]*Safe)", "it runs what it is given"),
    ("open-origin", r"\borigin\s*:\s*(?:true|[\"']\*[\"'])[^}\n]*credentials\s*:\s*true|credentials\s*:\s*true[^}\n]*\borigin\s*:\s*(?:true|[\"']\*[\"'])"
     r"|\ballow_origins\s*=\s*\[\s*[\"']\*[\"']\s*\]", "any site may call this in a visitor's name"),
    ("no-certificate-check", r"\brejectUnauthorized\s*:\s*false|\bverify\s*=\s*False\b|\bInsecureSkipVerify\s*:\s*true|\bNODE_TLS_REJECT_UNAUTHORIZED\b", "it accepts any certificate, or a token it did not verify"),
    ("unverified-token", r"\bverify_signature[\"']?\s*:\s*False|\balgorithms?[\"']?\s*[:=]\s*\[?\s*[\"']none[\"']", "a token counts without its signature"),
    ("debug-on", r"^\s*DEBUG\s*=\s*True\b|\bapp\.run\([^)]*debug\s*=\s*True|\bALLOWED_HOSTS\s*=\s*\[\s*[\"']\*[\"']", "error pages show code and settings to visitors"),
    ("weak-cookie", r"\bhttpOnly\s*:\s*false|\bhttponly\s*=\s*False|\bSESSION_COOKIE_(?:SECURE|HTTPONLY)\s*=\s*False", "a script on the page, or anyone on the network, can read this cookie"),
    ("guessable", r"\b(?:code|\w*(?:token|secret|otp|password|passcode|session)\w*)\s*[:=][^=\n]*\b(?:Math\.random\(|random\.(?:random|randint|choice)\()", "this value can be guessed"),
    ("weak-password-hash", r"\b(?:md5|sha1|sha256)\b[^\n]*\bpassw|\bpassw\w*[^\n]*\b(?:md5|sha1|sha256)\b", "stolen passwords hashed this way are read back quickly"),
    ("open-fetch", rf"\b(?:fetch|axios(?:\.\w+)?|requests\.\w+|urlopen|httpx\.\w+)\(\s*{CALLER}(?:query|body|params|args|json|form)\b", "a caller chooses which address the server opens"),
    ("open-redirect", rf"\bredirect\(\s*(?:\d+\s*,\s*)?{CALLER}(?:query|body|params|args)\b", "a caller chooses where a visitor is sent"),
    ("trusts-caller", rf"\b(?:body|input|payload|query)\??(?:\.|\[[\"']|\.get\([\"']){IDENTITY}\b|\{{[^}}=]*\b{IDENTITY}\b[^}}=]*\}}\s*=\s*(?:await\s+)?(?:{CALLER}(?:body|json|query)\b|body\b|input\b)",
     "the caller says who they are, what they may do or what it costs"),
    ("open-rules", r"^\s*allow\s+[\w, ]+(?::\s*if\s+true\s*)?;|\brequest\.time\s*<\s*timestamp\.date|\"\.(?:read|write)\"\s*:\s*(?:true|\"true\")", "anyone on the internet may do this"),
    ("any-account-rules", r"^\s*allow\s+[\w, ]+:\s*if\s+request\.auth(?:\.uid)?\s*!=\s*null\s*;|\"\.(?:read|write)\"\s*:\s*\"auth\s*!=+\s*null\"", "everyone who signs up may do this to everyone's records"),
    ("no-gateway-check", r"^\s*verify_jwt\s*=\s*false\b", "Supabase lets every caller through to this function"),
    ("source-maps", r"\bproductionBrowserSourceMaps\s*:\s*true|\bsourcemap\s*:\s*true", "visitors can read the source code"),
    ("wipes-data", r"\bmigrate[ :](?:reset|fresh)\b|--accept-data-loss|--force-reset|\bdb reset\b.*--linked|\bterraform (?:destroy|apply\b.*-auto-approve)|\bdb:(?:drop|reset|wipe)\b|\bdrop database\b"
     r"|\bskip_final_snapshot\s*=\s*true|\bdeletion_protection\s*=\s*false", "pointed at production, it takes the data with it")))
FIREBASE_RULES = re.compile(r"\.rules$|(?:^|/)[\w.-]*rules\.json$")
SCRIPTS = re.compile(r"(?:^|/)(?:package\.json|[Mm]akefile|\.?[Jj]ustfile)$|\.(?:sh|ps1|ya?ml|tf)$")
RISK_FILES = {"open-rules": FIREBASE_RULES, "any-account-rules": FIREBASE_RULES, "no-gateway-check": re.compile(r"\.toml$"), "wipes-data": SCRIPTS,
              "source-maps": re.compile(r"(?:^|/)(?:next|vite|svelte|nuxt|webpack)\.config\.\w+$")}
# Kinds a development-only file may hold: its settings never reach a visitor.
DEVELOPMENT = re.compile(r"(?:^|[/_.-])(?:dev|local|test|testing|development|example|demo|seed)(?:[/_.-]|$)", re.IGNORECASE)

FIREBASE_APP = re.compile(r"\b(?:authDomain|firebaseapp|firebaseConfig|messagingSenderId)\b")
KEY_HEAD = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
MADE_UP = re.compile(r"x{4}|example|placeholder|your[-_ ]|change|replace|insert|<|\$\{|\.\.\.|dummy|fake|sample|1234567", re.IGNORECASE)
ENV_FILE = re.compile(r"(?:^|/)\.env(?:\.(?!example|sample|template|dist|test|ci|defaults|schema|vault)[\w.-]+)?$", re.IGNORECASE)
DATABASES = re.compile(r"^(?:postgres(?:ql)?|mysql|mariadb|mongodb|rediss?|amqps?|libsql|sqlserver|cockroachdb)(?:\+\w+)?$", re.IGNORECASE)
MESSAGES = re.compile(r"^(?:RESEND|SENDGRID|POSTMARK|MAILGUN|TWILIO|SMTP_PASS|SLACK_WEBHOOK)", re.IGNORECASE)
LOCKS = re.compile(r"(?:^|/)(?:package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|uv\.lock|poetry\.lock|Pipfile\.lock|pdm\.lock|go\.sum|"
                   r"Cargo\.lock|Gemfile\.lock|composer\.lock|requirements[\w.-]*\.txt)$")
MANIFESTS = re.compile(r"(?:^|/)(?:package\.json|pyproject\.toml|requirements[\w.-]*\.txt|go\.mod|Cargo\.toml|Gemfile|composer\.json)$")
# What a project that real people use has somewhere, and what happens without it.
SAFEGUARDS = (
    ("limits how often someone may try", r"rate.?limit|throttl|\blimiter\b|slowapi|turnstile|captcha|too.?many.?requests", "passwords can be guessed, and a paid service behind a door can run up a bill"),
    ("checks what a request holds", r"\b(?:zod|yup|joi|valibot|ajv|superstruct|arktype|pydantic|marshmallow|class-validator|wtforms|cerberus|typebox|validator)\b", "a request can carry fields, sizes and amounts nobody expected"),
    ("reports errors to someone", r"\b(?:sentry|bugsnag|rollbar|honeybadger|datadog|newrelic|opentelemetry|airbrake|logfire|axiom|betterstack|logtail)\b", "customers find out first when something breaks"),
    ("sets security headers", r"\bhelmet\b|content-security-policy|x-frame-options|secure_headers|SecurityMiddleware|secureHeaders|talisman|strict-transport-security", "other sites can put this one in a frame, and injected scripts run freely"))
REFUSAL = re.compile(r"\b(?:401|403|404)\b|unauthori[sz]ed|forbidden|denied", re.IGNORECASE)


@dataclass
class Table:
    """A table, view or function that the browser's key can reach, as the last migration leaves it."""
    name: str
    file: str
    line: int
    row_security: bool = False
    open: dict[str, str] = field(default_factory=dict)

    @property
    def problems(self) -> list[str]:
        return ([] if self.row_security else ["no row security: the browser reads and changes every row its key was granted"]) + [*self.open.values()]

    def as_dict(self) -> dict[str, Any]:
        return {"table": self.name, "file": self.file, "line": self.line, "problems": self.problems}


def _supabase(sources: _doors.Sources) -> bool:
    return any(name.startswith("supabase/") or "/supabase/" in name for name in sources.names) or any(
        "@supabase/" in sources.text(name) for name in sources.names if name.endswith("package.json"))


def _allows(match: re.Match[str], where: str) -> str | None:
    """What a policy lets too many people do."""
    rest = match["rest"]
    roles = re.search(r"\bto\s+([\w, \"]+?)\s*(?:using\b|with\b|$)", rest, re.IGNORECASE)
    people = next((PEOPLE[role] for role in re.findall(r"\w+", roles[1].lower() if roles else "public") if role in PEOPLE), None)
    action = re.search(r"\bfor\s+(select|insert|update|delete|all)\b", rest, re.IGNORECASE)
    if people and ANYONE.search(rest):
        return f"lets {people} {ACTIONS[action[1].lower() if action else 'all']} every row ({where})"
    return f"trusts user_metadata, which people can edit themselves ({where})" if people and "user_metadata" in rest else None


def _tables(sources: _doors.Sources) -> tuple[list[Table], list[str]]:
    """What a Supabase project hands to the browser. Any other database only answers the server."""
    if not _supabase(sources):
        return [], []
    scripts = sorted(name for name in sources.names if name.endswith(".sql"))
    gaps = [] if scripts else ["The database's tables and policies are not in this project: ask Supabase's security advisor about them."]
    tables: dict[str, Table] = {}
    for name in scripts:
        text = re.sub(r"--[^\n]*", "", sources.text(name))
        events = sorted(((match.start(), kind, match) for kind, pattern in enumerate((TABLE, VIEW, FUNCTION, ROW_SECURITY, DROPPED, POLICY)) for match in pattern.finditer(text)),
                        key=lambda event: event[:2])
        for at, kind, match in events:
            key, line = match["name"].lower(), text.count("\n", 0, at) + 1
            if (match["schema"] or "public").lower() != "public":
                continue
            if kind == 0:
                tables.setdefault(key, Table(match["name"], name, line))
            elif kind == 1 and not re.search(r"security_invoker\s*(?:=\s*(?:on|true|1))?", match["rest"], re.IGNORECASE):
                tables[key] = Table(f"{match['name']} (view)", name, line, True, {"": "shows rows that its tables' policies would hide: set security_invoker"})
            elif kind == 2 and re.search(r"\bsecurity\s+definer\b", match["rest"], re.IGNORECASE) and not re.search(
                    r"\breturns\s+(?:event_)?trigger\b|\bauth\.(?:uid|jwt|role)\(", match["rest"], re.IGNORECASE):
                tables[key] = Table(f"{match['name']}() (function)", name, line, True, {"": "skips row security, and anyone may call it"})
            elif kind == 3 and key in tables:
                tables[key].row_security = match["state"].lower() == "enable"
            elif kind == 4:
                tables.pop(key, None)
            elif kind == 5 and key in tables:
                tables[key].open.pop(match["policy"], None)
                if match["verb"].lower() == "create" and (problem := _allows(match, f"{name}:{line}")):
                    tables[key].open[match["policy"]] = problem
        for match in REVOKED.finditer(text):
            for key in [key for key, table in tables.items() if table.name.endswith("(function)") and (match["all"] or re.search(rf"\b{key}\b", match[0], re.IGNORECASE))]:
                del tables[key]
        for match in re.finditer(rf"\balter\s+view\s+(?:if\s+exists\s+)?{SQL_NAME}\s+set\s*\(\s*security_invoker", text, re.IGNORECASE):
            tables.pop(match["name"].lower(), None)
        if re.search(r"execute\s+format\([^)]*row\s+level\s+security", text, re.IGNORECASE):
            gaps.append(f"{name} turns on row security in a loop, which this list can't follow.")
    return list(tables.values()), gaps


def _claims(token: str) -> dict[str, Any]:
    """What a JSON web token says about itself."""
    try:
        part = token.split(".")[1]
        found = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _token(token: str, line: str, text: str) -> str | None:
    """What kind of secret this is, or None for one that is meant to be seen or made up."""
    if token.startswith("eyJ"):
        claims = _claims(token)
        return "a Supabase service key, which skips every row rule" if claims.get("role") == "service_role" and claims.get("iss") != "supabase-demo" else None
    if len(set(token)) < 10 or MADE_UP.search(line):
        return None
    if token.startswith("AIza"):
        return None if FIREBASE_APP.search(text) else "a Google key, open to every Google service it was not restricted from"
    return f"a {'test ' if '_test_' in token else ''}key that starts with {token[:4]}"


def _secrets(sources: _doors.Sources) -> Iterator[dict[str, Any]]:
    """Secrets in the files Git keeps, named by kind and place."""
    listed = _provenance.git(sources.root, "ls-files", "-z", check=False)
    tracked = set(listed.split("\0")) if listed is not None else set(sources.names)

    def row(name: str, line: int | None, text: str) -> dict[str, Any]:
        return {"kind": "secret", "file": name, "line": line, "text": text}

    for name in sources.names:
        if name not in tracked or re.search(r"\.(?:lock|svg|snap|map|ipynb)$|(?:package-lock\.json|pnpm-lock\.yaml)$", name):
            continue
        text = sources.text(name)
        where = " in a test" if _markdown.is_test_path(name) else ""
        if ENV_FILE.search(name) and any(len(match["value"]) >= 12 and re.search(r"KEY|SECRET|TOKEN|PASS|DATABASE|_URL", match["name"], re.IGNORECASE) and not MADE_UP.search(match["value"])
                                         and not ((address := ADDRESS.search(match["value"])) and (not address["word"] or LOCAL_HOST.search(address["host"]))) for match in SETTING.finditer(text)):
            yield row(name, 1, "Git keeps this file, so everyone with the code has its secrets")
            continue
        for match in KEY_HEAD.finditer(text):
            body = re.match(r"[A-Za-z0-9+/=]*", re.sub(r"\\[nr]|[\s\"'\\]", "", text[match.end():match.end() + 400]))
            if body and len(body[0]) > 80 and len(set(body[0])) > 20:
                yield row(name, text.count("\n", 0, match.start()) + 1, "a private key" + where)
        for number, line in enumerate(text.splitlines(), 1):
            for match in _verification.TOKEN.finditer(line):
                if what := _token(match[0], line, text):
                    yield row(name, number, what + where)
            address = ADDRESS.search(line)
            if address and address["word"] and len(address["word"]) > 4 and not LOCAL_HOST.search(address["host"]) and not MADE_UP.search(line) and not re.fullmatch(
                    r"(?i)pass(?:word|wd)?|secret|\*+|user\w*", address["word"]):
                yield row(name, number, "a password inside an address" + where)
    commit = ""
    for line in (_provenance.git(sources.root, "log", "--all", "--diff-filter=D", "--name-only", "--format=%h", "--", ":(glob)**/.env", ":(glob)**/.env.*", check=False) or "").splitlines():
        if re.fullmatch(r"[0-9a-f]{7,40}", line):
            commit = line
        elif line and ENV_FILE.search(line) and line not in tracked:
            yield row(line, None, f"deleted in {commit}, but the history still holds its secrets: replace each one where it was issued")


def _risks(sources: _doors.Sources, answering: set[str]) -> Iterator[dict[str, Any]]:
    for name in sources.names:
        suffix = PurePosixPath(name).suffix.lower()
        code = name in sources.code and suffix not in (".rules", ".toml", ".yml", ".yaml")
        kinds = [(kind, pattern, why) for kind, pattern, why in RISKS
                 if (RISK_FILES[kind].search(name) if kind in RISK_FILES else name in answering if kind == "trusts-caller" else code and not _leftovers.SPEAKS.search(name))
                 and not (kind in ("debug-on", "known-secret", "weak-cookie") and DEVELOPMENT.search(name))]
        if not kinds or _markdown.is_test_path(name):
            continue
        for number, line in enumerate((sources.code.get(name) or sources.text(name)).splitlines(), 1):
            if len(line) < 2000 and not line.lstrip().startswith(("//", "#", "*", "/*", "<!--")):
                yield from ({"kind": kind, "file": name, "line": number, "text": why} for kind, pattern, why in kinds if pattern.search(line))


def _reach(sources: _doors.Sources) -> list[dict[str, Any]]:
    """What starting this project here would touch. The settings are read from disk, since Git ignores them, and only their names are told."""
    folders = sorted({".", *(PurePosixPath(name).parent.as_posix() for name in sources.names if MANIFESTS.search(name))})
    settings = [(path.relative_to(sources.root).as_posix(), match["name"], match["value"], number) for folder in folders
                for path in sorted((sources.root / folder).glob(".env*")) if path.is_file() and ENV_FILE.search(path.name)
                for number, line in enumerate(sources.text(path.relative_to(sources.root).as_posix()).splitlines(), 1) if (match := SETTING.match(line))]
    production = {value for file, _, value, _ in settings if "production" in file}
    rows = []
    for file, name, value, number in settings:
        address = ADDRESS.match(value)
        remote = address and not LOCAL_HOST.search(address["host"])
        what = ("a database that is not on this computer" + (", the one production uses" if "production" not in file and value in production else "")
                if address and remote and DATABASES.match(address["scheme"]) else "a hosted Supabase project" if remote and "SUPABASE" in name.upper() else
                "live payments" if re.match(r"[rs]k_live_", value) else "a service that sends real messages" if MESSAGES.match(name) and len(value) > 12 and not MADE_UP.search(value) else None)
        if what:
            rows.append({"file": file, "line": number, "name": name, "text": what})
    return rows


def _absent(sources: _doors.Sources) -> list[dict[str, str]]:
    manifests = [name for name in sources.names if MANIFESTS.search(name)]
    everything = "\n".join([*sources.code.values(), *map(sources.text, manifests)])
    rows = [{"what": what, "why": why} for what, pattern, why in SAFEGUARDS if not re.search(pattern, everything, re.IGNORECASE)]
    if manifests and not any(LOCKS.search(name) for name in sources.names):
        rows.append({"what": "locks the versions of its packages", "why": "the next install can bring in code nobody chose"})
    if not any(REFUSAL.search(text) for text in sources.tests.values()):
        rows.append({"what": "tests that someone without the right is refused", "why": "the next change can open a door without anyone noticing"})
    return rows


def scan(root: Path) -> tuple[dict[str, Any], list[_sheet.Row]]:
    """The report, and each way in as a row that wants an answer."""
    sources = _doors.Sources(root)
    doors = _doors.doors(sources)
    tables, gaps = _tables(sources)
    findings = [*_secrets(sources), *_risks(sources, {door.file for door in doors})]
    report = {"success": True, "doors": [door.as_dict() for door in doors], "shared_checks": _doors.shared(sources)[:SHOWN], "tables": [table.as_dict() for table in tables],
              "findings": findings[:SHOWN], "more": max(0, len(findings) - SHOWN), "starting_it_touches": _reach(sources), "absent": _absent(sources) if doors else [],
              "gaps": gaps + _doors.unread(sources)}
    return report, _sheet.rows(doors, [table.as_dict() for table in tables], findings, sources)


def _where(row: dict[str, Any]) -> str:
    return row["file"] + (f":{row['line']}" if row["line"] else "")


def _text(report: dict[str, Any]) -> list[str]:
    if "doors" not in report:
        return [report["error"]]
    rows, tables = report["doors"], [table for table in report["tables"] if table["problems"]]
    unasked = [row for row in rows if not row["check"]]
    lines = [f"{_output.plural(len(rows), 'door')}, {len(unasked)} with no check in sight. {_output.plural(len(report['tables']), 'table')}, {len(tables)} open. "
             f"{_output.plural(len(report['findings']) + report['more'], 'other lead')}."]

    def group(title: str, items: list[str]) -> None:
        if items:
            lines.extend(["", title, *(f"  {item}" for item in items[:SHOWN]), *([f"  and {len(items) - SHOWN} more"] if len(items) > SHOWN else [])])

    group("Starting this project here touches these: name a throwaway copy first", [f"{_where(row)} {row['name']}: {row['text']}" for row in report["starting_it_touches"]])
    group("No check in sight: ask as a stranger", [f"{row['method']} {row['path']}  {_where(row)}" for row in unasked])
    group("Takes an id: ask for another customer's", [f"{row['method']} {row['path']}  {_where(row)} ({row['check']}{'' if row['owner'] else ', no owner in sight'})"
                                                      for row in rows if row["check"] and row["takes_id"]])
    group("Checks in front of several doors: read which they cover", [f"{_where(row)} {row['text']}" for row in report["shared_checks"]])
    group("Tables", [f"{table['table']}  {_where(table)} {'; '.join(table['problems'])}" for table in tables])
    group("Leads", [f"[{row['kind']}] {_where(row)} {row['text']}" for row in report["findings"]])
    group("Nothing here", [f"{row['what']}: {row['why']}" for row in report["absent"]])
    group("Not looked at", report["gaps"])
    return lines + _sheet.lines(report.get("sheet"))


def run(args: argparse.Namespace) -> int:
    try:
        root = _storage.listed(_storage.resolve_path(args.target_dir))
        report, ways_in = scan(root)
        if args.sheet:
            report["sheet"] = _sheet.update(root, ways_in)
            report["success"] = report["sheet"]["complete"]
    except (OSError, ValueError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=_text)
    return _output.print_json(report, 0 if report["success"] else 1, text=_text)
