"""The guard's `wipe-data` rule: commands that empty, drop or destroy what Git cannot bring back.

A database on this computer may be wiped, as development does every day. One elsewhere, one only the shell knows and
whatever a cloud tool destroys are refused. As everywhere in the guard, scripts, SQL files and requests to an API stay
unread."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Collection, Iterable, Iterator
import fnmatch
from functools import lru_cache
import glob
import hashlib
from itertools import takewhile
import os
import re
from typing import NamedTuple
from urllib.parse import unquote

from .shell_parse import parse
from .shell_reader import ShellReader
from .shell_state import Shell, State, program_name
from .shell_words import GuardError

SETTINGS_LIMIT = 256 * 1024
# Whole names: anybody may own one that only begins like these, such as `localhost.shop.io`.
LOOPBACK = r"localhost|127(?:\.\d{1,3}){1,3}|\[?::1\]?"
LOCAL_HOST = re.compile(rf"{LOOPBACK}|0\.0\.0\.0|host\.docker\.internal"
                        r"|(?:.*\.)?(?:test|localhost(?:\.localstack\.cloud)?|example(?:\.(?:com|net|org))?)", re.IGNORECASE)
# A socket, a container or a name this computer gives itself, unless it speaks of production. Google's proxy keeps its sockets in
# `/cloudsql`, and `sql01.corp.local` is a company's.
LIKELY_HOST = re.compile(r"(?!.*(?:prod|production|prd|staging|(?<![a-z])live)(?![a-z]))(?:/(?!cloudsql/).*|[a-z][\w-]*(?:\.local)?)", re.IGNORECASE)
SETTING = re.compile(r"^[ \t]*(?P<export>export[ \t]+)?(?P<name>\w+)(?:[ \t]*=|:(?=[ \t]))[ \t]*(?P<quote>[\"'`])?(?P<value>(?(quote)(?:(?!(?P=quote)).)+|[^\s\"'#]+))", re.MULTILINE)
HOSTS = frozenset({"DB_HOST", "DATABASE_HOST", "PGHOST", "PGHOSTADDR", "POSTGRES_HOST", "MYSQL_HOST", "MONGO_HOST"})
AGREED = HOSTS | {"DATABASE_URL", "DB_URL"}  # The variables that name a project's own database.

# Patterns that few calls need, compiled when one does.
UNKNOWN = "$"  # Where a variable or a command fills in the rest.
SPELLED = r"(?:\"(?:\$\([^)]*\)|[^\"\\]|\\.)*+\"|'[^']*'|\$\([^)]*\)|`[^`]*`|\\.|[^\s\"'`\\;&|<>()])++"  # A word as a call spells it,
QUOTED = r"\"((?:\$\([^)]*\)|[^\"\\]|\\.)*+)\"|'([^']*)'|\\(.)"  # and the parts of one that lose their quotes.
VARIABLE = r"\$\{(\w+)(?::?[-=]([^{}]*))?[^{}]*\}|\$(?i:env:)?(\w+)"
GIVEN = r"(?<![\w-])(?P<name>[A-Z][A-Z\d_]*)=(?P<quote>[\"'])?(?P<value>(?(quote)(?:(?!(?P=quote)).)+|[^\s\"';&|]+))"
ENV_FILE = r"(?<![\w.~/\\:-])[\w.~/\\:-]*\.env[\w.-]*"
SOURCED = rf"(?<![^\s\"'`;&|(){{}}])(?:source|\.)\s+[\"']?({ENV_FILE})"  # It hands a tool only what it exports itself,
EXPORTED = r"(?s)(?:\bset\s+-\w*a|\ballexport)\b(.*?)(?=\bset\s+\+|\Z)"  # except where the shell exports all.
UNSET = r"\bunset\s+(?:-v\s+)?(\w+(?:[ \t]+\w+)*)|(?<![$\w])(?i:env):\\?(\w+)"  # The second is PowerShell's `Remove-Item Env:NAME`.
NO_ADDRESS = r"(?:NAME|USER|PORT|PASS|PASSWORD|PWD?|ROLE|SCHEMA|TABLES?|PGDATABASE|_DATABASE|(?:^|_)DB)$"  # Variables by these names hold none,
OPTIONS = r"^\$\{?\w*(?:ARG|OPT|FLAG|PARAM|CONN|HOST|URL)\w*\}?$"  # and by these perhaps several words, `-h HOST` among them.
# An address, and what follows the name and password in it. Some tools let a password hold a `?` or a `/`, unless a port stands before it.
URL = r"(?s)(?P<java>jdbc:(?:[\w+.-]+:)*)?(?P<scheme>[a-z][\w+]*)://(?P<body>(?:(?:[^:/@[]*:(?!\d+[,/])[^@]*|[^/@]*)@)?(?P<rest>.*))"
PAIR = r"(\w+)\s*=\s*(?:'((?:[^'\\]|\\.)*+)|((?:[^\s\\]|\\.)*+))"  # One of PostgreSQL's `host=… dbname=…`.
ASKED = frozenset({"host", "hostaddr", "service"})  # Those that tell it where to connect.
STORES = r"(?!sqlite|file).*"  # Whatever a client connects to.
DATABASES = r"(?:prisma|(?:prisma\+)?(?:postg\w+|pgsql|cockroach\w*|timescale\w*|redshift|mysql\w*|mariadb|trilogy|mssql\w*|sqlserver|mongodb|libsql))(?:\+\w+)?"
# What empties a database when a client is handed it, and what only speaks of it: comments and text in quotes.
WIPING = (r"\bdrop\s+(?:database|schema|table|owned)\b|\btruncate\s+(?:table\s+)?[\w\"`.$]|\bdelete\s+from\s+[\w.\"`${}]+\s*(?:;|\Z)"
          r"|\bdropDatabase\s*\(|\bdb(?:\.\w+(?:\([^)]*\))?|\[[^\]]*\])+\.drop\s*\(|\b(?:deleteMany|remove)\s*\(\s*\{\s*\}|(?m:^\s*flush(?:all|db)(?!\S))")
SAID = r"--[^\n]*|/\*(?!!)(?:[^*]|\*(?!/))*+(?:\*/|\Z)|(?<!\bdo )'(?:[^';\\]|\\.|'')*+'?"
RUNS_TEXT = r"\b(?:exec(?:ute)?|prepare)\b"  # These, and psql's `\gexec`, do run what stands in quotes,
PLANNED = r"(?m:^|(?<=;))\s*explain\b(?![^;\\]*\banaly[sz]e\b)[^;\\]*"  # and this one only shows how a statement would run.
PRETENDS = r"-h|--?help|--dry-?run(?:=(?!none\b|false\b).*)?|--generate-cli-skeleton(?:=.*)?"

# Programs that run the command named after them, here or in the place they work on.
CONTAINERS = frozenset({"docker", "docker-compose", "podman"})
ENGINE_COMMANDS = frozenset({"compose", "container", "down", "exec", "run", "system", "volume"})  # Before these stand the engine's own options.
PLACES = frozenset({"aws", "dokku", "fly", "flyctl", "gcloud", "heroku", "kamal", "railway"})  # These work on their own computers.
RUNNERS = frozenset({*"""npm pnpm yarn bun doppler infisical op dotenv dotenvx env-cmd cross-env mise asdf poetry uv pipenv bundle chamber aws-vault
    direnv symfony sail ddev lando herd su py python php ruby node ssh kubectl oc""".split(), *CONTAINERS, *PLACES,
                     *ShellReader.WRAPPERS, *ShellReader.SHELLS, ""})  # And one only the shell knows, as in `$RUN psql`.
SHELL_TEXT = r"-\w*c|-C|--command|--call"  # Options whose value is shell text.
# Options whose next word is their value, which would otherwise read as part of the command.
VALUED = frozenset("""-n --namespace --context --cluster --kubeconfig --region --profile --project --output -o --config --schema --subscription --resource-group
    -g --account --org -e --env --env-file --stack -s --app -a --endpoint-url --workdir --cwd --filter -C --dir --server -f --file --url --db-url
    --database-url -u -H --host -c --connection --log-level --tlscacert --tlscert --tlskey""".split())
SSH_VALUED = frozenset(f"-{letter}" for letter in "BbcDEeFIiJLlmOopPQRSWw")
URLS = frozenset({"--url", "-url", "--db-url", "--database-url", "-database", "-u"})  # Options of project tools whose value is an address.
FOLDERS = frozenset({"-C", "--dir", "--cwd", "--prefix", "--schema", "--config", "--project-directory"})
PACKAGES = frozenset({"--filter", "-F", "--workspace", "-w", "workspace"})
KEPT = r"ns|namespaces?|pvc?s?|persistentvolume(?:claim)?s?|statefulsets?|sts"  # The kinds of a cluster that hold data.
LOCAL_CLUSTER = r"(?:kind|k3d|colima|minikube)(?:-.*)?|docker-desktop|docker-for-desktop|orbstack|rancher-desktop|microk8s"


class Wipe(NamedTuple):
    """What a tool does to destroy something, by its words and the options it needs for it."""
    does: str
    options: str = ""


class Client(NamedTuple):
    """How a database client learns its server: from options that name it, from options that may hold a whole address and, where `words`
    is set, from its other words, or from the first of its variables that is set. What its other options with a value hold says nothing
    about it."""
    host: str
    address: str = ""
    values: str = ""
    variable: str = ""
    words: bool = False


class Call(NamedTuple):
    """A command as this rule reads it. A word only the shell knows stands as the call spells it, `$` included."""
    words: list[str]
    cwd: str | None
    reads: list[str]
    sets: frozenset[str]  # The variables the call sets for it,
    unseen: frozenset[str]  # and those of them that its own words don't see yet: `A=1 echo $A` prints none.

    @property
    def tool(self) -> str:
        return _tool(self.words[0])


def _by_tool(kind: type, *rows: tuple) -> dict[str, list]:
    found: dict[str, list] = {}
    for names, *row in rows:
        for name in names.split("|"):
            found.setdefault(name, []).append(kind(*row))
    return found


# What these destroy lives elsewhere, whatever this project's settings say.
CLOUD: dict[str, list[Wipe]] = _by_tool(
    Wipe, ("terraform|tofu|terragrunt", "destroy"), ("terraform|tofu|terragrunt", "apply", "--?destroy"), ("pulumi", "destroy|down|dn"),
    ("cdk|cdktf", "destroy"), ("sst|serverless|sls", "remove"), ("sam", "delete"), ("azd", "down"), ("eksctl", "delete cluster"),
    ("aws", r"(?:rds|redshift|docdb|neptune|elasticache|efs|fsx|backup) delete-\S+|dynamodb delete-(?:table|backup)|s3 rb"
            r"|s3api delete-(?:bucket|objects)|ec2 (?:delete-(?:volume|snapshot)|terminate-instances)|cloudformation delete-stack"
            r"|eks delete-cluster|kms schedule-key-deletion"),
    ("aws", "s3 rm", "--recursive"),
    ("gcloud", r"(?:sql (?:instances|databases|backups)|projects|storage buckets|firestore databases|spanner (?:instances|databases)"
               r"|bigtable (?:instances|tables)|compute (?:disks|snapshots|instances)|container clusters) delete"),
    ("gcloud", "storage rm", "-r|-R|--recursive"), ("gsutil", "rb"), ("gsutil", "rm", "-r|-R|-a"), ("bq", "rm"),
    ("az", r"(?:group|aks|sql (?:db|server)|storage (?:account|container)|cosmosdb|postgres \S+|mysql \S+|disk|snapshot|vm) delete"),
    ("kubectl|oc", f"delete (?:{KEPT})"), ("kubectl|oc", "delete", "--all"), ("railway", "volume delete"),
    ("fly|flyctl", "(?:apps?|volumes?|vol|postgres|pg|mpg) destroy"), ("heroku", "pg:reset|apps:destroy|addons:destroy"),
    ("neon|neonctl", "(?:projects?|branch(?:es)?|databases?) delete"), ("turso", "(?:db|group) destroy"),
    ("pscale", "(?:database|branch) delete"), ("supabase", "projects delete"), ("supabase", "db reset", "--linked"),
    ("firebase", "firestore:delete|database:remove"), ("wrangler", "d1 delete|r2 bucket delete|kv namespace delete"),
    ("doctl", "(?:databases|projects|compute volume|kubernetes cluster) delete"), ("gh|glab", "repo delete"),
    # On another computer's engine, that is.
    ("docker|docker-compose|podman", "(?:compose )?down", "-v|--volumes"), ("docker|podman", "volume (?:rm|remove|prune)"),
    ("docker|podman", "system prune", "--volumes"))
# These wipe the database that the project's settings name.
DATABASE: dict[str, list[Wipe]] = _by_tool(
    Wipe, ("prisma", "migrate reset"), ("prisma", "db push", "--force-reset|--accept-data-loss"), ("drizzle-kit", "push", "--force"),
    ("typeorm|typeorm-ts-node-commonjs|typeorm-ts-node-esm", "schema:drop"), ("knex", "migrate:rollback", "--all"),
    ("sequelize|sequelize-cli", "db:drop|db:migrate:undo:all"), ("artisan", "migrate:(?:fresh|refresh|reset)|db:wipe"),
    ("rails|rake", r"db:(?:drop|reset|purge|truncate_all|migrate:reset|schema:load)(?::\S+)?"), ("alembic", "downgrade base"),
    ("manage.py|django|django-admin", "flush|reset_db"), ("console", "doctrine:(?:database|schema):drop", "--force|-f"),
    ("supabase", "db reset", "--db-url"), ("mix", r"ecto\.(?:drop|reset)"), ("flyway", "clean"), ("dbmate", "drop"),
    ("migrate", "drop", "--?database"))
# These hand SQL to that database.
QUERIES: dict[str, list[Wipe]] = _by_tool(
    Wipe, ("prisma", "db execute"), ("typeorm|typeorm-ts-node-commonjs|typeorm-ts-node-esm", "query"), ("artisan", "db"),
    ("rails", "db|dbconsole"), ("manage.py|django|django-admin", "dbshell"), ("console", "doctrine:query:sql|dbal:run-sql"))
# These hand SQL to a database elsewhere.
SENDERS: dict[str, list[Wipe]] = _by_tool(
    Wipe, ("turso|pscale", r"\S+"), ("wrangler", "d1 execute", "--remote"), ("heroku", "pg:psql"), ("railway", "connect"),
    ("gcloud", "sql connect"), ("fly|flyctl", "(?:postgres|pg|mpg) (?:connect|import)"))
_POSTGRES = "-U --username -u --user -p --port -c --command -f --file -v --set --variable -o --output -L --log-file -P --pset -F -R -T"
_LIBPQ = "PGSERVICE PGHOST PGHOSTADDR"
_MYSQL = "-u --user -p -P --port -D --database -e --execute -S --socket --protocol --defaults-file --defaults-extra-file"
CLIENTS: dict[str, list[Client]] = _by_tool(
    Client, ("psql|pgcli", "-h --host", "-d --dbname", _POSTGRES, _LIBPQ, True),
    ("dropdb", "-h --host", "--maintenance-db", "-U --username -p --port", _LIBPQ),
    ("mysql|mariadb|mysqladmin|mariadb-admin", "-h --host", "", _MYSQL, "MYSQL_HOST"), ("mycli", "-h --host", "-d --dsn", _MYSQL, "MYSQL_HOST", True),
    ("mongosh|mongo", "--host", "", "-u --username -p --password --port --eval -f --file --authenticationDatabase", "", True),
    ("sqlcmd", "-S --server", "", "-U --user-name -P -d --database-name -Q --query -q --initial-query -i --input-file -o --output-file -v",
     "SQLCMDSERVER"),
    ("usql", "", "", "-c --command -f --file -o --out -v --set --variable", "", True),
    ("clickhouse|clickhouse-client", "-h --host", "", "-u --user --password --port -d --database -q --query", "CLICKHOUSE_HOST", True),
    ("redis-cli|valkey-cli", "-h", "-u", "-p -a --pass --user -n -s -r -i"), ("sqlite3|duckdb", ""))
NICKNAMES = frozenset({"--login-path", "--connection"})  # Options that name a server only the client's own files know.
TOOLS = frozenset({*CLOUD, *DATABASE, *SENDERS, *CLIENTS})
JUDGED = RUNNERS | TOOLS


class Source(NamedTuple):
    """Where variables get their values. What the call only writes or names, as in `cp .env.example .env`, is not `sure` to reach a tool."""
    where: str
    values: dict[str, str]
    sure: bool = True


Settings = list[list[Source]]  # Nearest first. Those as near as each other all count, and a sure value hides the ones behind it.


# Words.

def _tool(word: str) -> str:
    """The program a command word runs, without what its installer adds, `python` for `python3.12`; "" for one only the shell knows."""
    name = program_name(word).removesuffix(".js").removesuffix(".ps1")
    return "" if UNKNOWN in name else name.rstrip("0123456789.") if name.startswith(("python", "php", "ruby")) else name


def _call(shell: Shell, text: str) -> Call:
    """A command of the shell text `text`."""
    source, reads = shell, []
    while source is not None:  # A here-document, or the text that `echo` or a PowerShell string pipes to it.
        reads += [value.text for value in source.stdin or []]
        source = source.feed
        if source is not None and (source.program in ("echo", "printf", "print", "write-output") or " " in (source.text(0) or "")):
            reads += [_word(source, text, index) for index in range(len(source.argv))]
    words = [_word(shell, text, index) for index in range(len(shell.argv))]
    handed = {match[1] for word in words if (match := re.match(r"(?:-e|--env=)?(\w+)=", word))}  # As in `cross-env A=1` or `docker run -e A=1`.
    return Call(words, shell.cwd, reads, shell.environment | handed, shell.prefixed | handed)


def _word(shell: Shell, text: str, index: int) -> str:
    """An argument's values, joined by commas as hosts and kinds may be; one only the shell knows as `text` spells it, without its quotes."""
    if values := shell.argv[index]:
        return UNKNOWN if values[0].feed else ",".join(value.text for value in values[:20])
    for at in (index + step for near in range(1, 9) for step in (-near, near)):  # It stands beside the nearest word whose place is known.
        if 0 <= at < len(shell.argv) and (values := shell.argv[at]) and values[0].span:
            spelled = _spelled(text)
            place = bisect_left(spelled, values[0].span[0], key=lambda word: word[0]) + index - at
            if 0 <= place < len(spelled) and re.search(r"[$`]", spelled[place][1]):
                return re.sub(QUOTED, lambda part: re.sub(r"\\([$`\"\\])", r"\1", part[1] or "") or part[2] or part[3] or "", spelled[place][1])
    return ((shell.heads[index] if index < len(shell.heads) else None) or "") + _likely(text)  # It stands in text inside other text.


@lru_cache(maxsize=4)
def _spelled(text: str) -> list[tuple[int, str]]:
    """Each word of a text with its place."""
    return [(match.start(), match[0]) for match in re.finditer(SPELLED, text)]


@lru_cache(maxsize=4)
def _matches(pattern: str, text: str) -> list[str]:
    """What a pattern finds in the whole text of a call, which each of its commands asks."""
    return re.findall(pattern, text)


@lru_cache(maxsize=4)
def _likely(text: str) -> str:
    """The one variable in a text that may hold an address, or any where none may."""
    used = {match[0]: _harmless(match[0]) for match in re.finditer(rf"{VARIABLE}|\$\(|`", text)}
    likely = [name for name in used if not used[name]] or list(used)[:1]
    return likely[0] if len(likely) == 1 else UNKNOWN


def _harmless(word: str) -> bool:
    """Whether what only the shell knows of a word holds no address, by the names of its variables."""
    names = [match[1] or match[3] for match in re.finditer(VARIABLE, word)]
    return bool(names) and not re.search(r"\$\(|`", word) and all(re.search(NO_ADDRESS, name, re.IGNORECASE) for name in names)


def _pairs(words: list[str], valued: Collection[str] = ()) -> Iterator[tuple[str, str]]:
    """Each option with its value, "" for one that is neither `valued` nor written with `=`, and each other word after an empty option.
    Many clients take `--hos` for `--host`."""
    option = ""
    for word in words[1:]:
        name, equals, value = word.partition("=")
        if name not in valued and re.match(r"--\w", name):
            name = min((long for long in valued if long.startswith(name)), default=name)
        if option:
            yield option, word
            option = ""
        elif not word.startswith("-"):
            yield "", word
        elif name in valued and not equals:
            option = name
        elif name in valued or word.startswith("--"):
            yield name, value
        elif at := next((at for at in range(1, len(word)) if f"-{word[at]}" in valued), 0):  # `-qtc SQL` and `-hHOST` hold several.
            option, value = f"-{word[at]}", word[at + 1:].removeprefix("=")
            if value:
                yield option, value
                option = ""
        else:
            yield name, value


def _option(words: list[str], *names: str) -> str:
    """The value of the last of these options, the one that counts, "" without one."""
    return ([value for option, value in _pairs(words, names) if option in names] or [""])[-1]


def _does(rows: Iterable[Wipe], call: Call) -> str | None:
    """The words of the first of these that a tool runs, such as `terraform destroy`."""
    options = [word for word in call.words[1:] if word.startswith("-")]
    plain, value = [], False
    for word in call.words[1:]:
        if not value and not word.startswith("-"):
            plain.append(re.sub(r"\s", "\0", word))  # A quoted sentence stays one word.
        value = not value and word in VALUED
    if "help" in plain or any(re.fullmatch(PRETENDS, option) for option in options):
        return None
    if call.tool in ("kubectl", "oc") and "delete" in plain:  # It takes `pvc data`, `pvc/data`, `deploy,pvc` and `statefulset.apps/db`.
        if any(not word.startswith(("-", UNKNOWN)) and not before.startswith("-") for before, word in zip(
                call.words, call.words[1:call.words.index("delete")])):
            return None  # It belongs to another command, as in `auth can-i delete`.
        named = plain[plain.index("delete") + 1:]
        kinds = [re.split(r"[./]", item)[0] for at, word in enumerate(named) if not at or "/" in word for item in word.split(",")]
        plain = ["delete", *sorted(kinds, key=lambda kind: not re.fullmatch(KEPT, kind))]
    flags = {flag for option in options if not option.endswith("=false")
             for flag in (option.partition("=")[0], *(f"-{letter}" for letter in option[1:] if option[1] != "-"))}
    for wipe in rows:
        found = re.match(rf"(?:\S+ ){{0,2}}?({wipe.does})(?=[ ,]|\Z)", " ".join(plain))
        if found and (not wipe.options or any(re.fullmatch(wipe.options, flag) for flag in flags)):
            return f"{call.tool} {found[1]}"
    return None


# Addresses.

def _server(text: str, schemes: str = DATABASES) -> str | None:
    """The host an address of these schemes names, "" when it names none, as for a socket; None for any other text."""
    address = re.match(URL, text, re.IGNORECASE)
    if not address or not address["java"] and not re.fullmatch(schemes, address["scheme"], re.IGNORECASE):
        return None
    if "sqlserver" in address["scheme"].lower():
        host = re.split("[/?;]", address["body"])[0].rpartition("@")[2]
        return _bare(",".join([host, *re.findall(r"(?i);server(?:name)?=([^;]+)", address["body"])]))
    found = []
    for part in (address["body"].partition("#")[0], address["rest"]):  # Others end the host there, and the address at a `#`: both count.
        host = re.split("[/?#]", part)[0]
        found.append(_led(host.rpartition("@")[2], part[len(host):]))
    return min(found, key=_local)


def _led(host: str, rest: str) -> str:
    """Where an address leads, by its host and what follows. Any part of it may be encoded, as in `?%68ost=…`."""
    return _asked({unquote(name): unquote(value) for option in re.split("[?&]", rest) for name, _, value in [option.partition("=")]}, unquote(host))


def _keywords(text: str) -> dict[str, str]:
    """What PostgreSQL's `host=… dbname=…` sets."""
    return {name: re.sub(r"(?s)\\(.)", r"\1", quoted or bare) for name, quoted, bare in re.findall(PAIR, text)}


def _asked(given: dict[str, str], host: str = "") -> str:
    """The server these options name, else the host that stands before them; "" for a socket. PostgreSQL connects to `hostaddr`, but a
    host elsewhere beside one of this computer is where a tunnel leads."""
    hosts = [found for one in (given.get("host", host), given.get("hostaddr", "")) if (found := _bare(one))]
    return _farthest(hosts) if hosts else UNKNOWN if "service" in given else ""


def _bare(hosts: str) -> str:
    """The host that decides in `HOST:PORT,HOST:PORT` or SQL Server's `tcp:HOST\\INSTANCE,PORT`."""
    found = []
    for host in re.sub(r"^(?:tcp|np|lpc|admin):", "", hosts).split(","):
        host = host.lstrip("\\")  # Two stand before the host of a pipe, as in `np:\\HOST\pipe\sql\query`.
        if host.startswith((".", "(local")):  # SQL Server's names for this computer.
            host = "localhost"
        elif host.startswith("["):
            host = host.partition("]")[0] + "]"
        elif host.count(":") < 2:  # No bare IPv6 address.
            host = re.split(r"[:\\]", host)[0]
        found += [] if host.isdecimal() and len(host) < 6 else [host]  # SQL Server's port. A larger number is an address.
    return _farthest(found or [""])


def _local(host: str) -> bool:
    """Whether a host is this computer or a container on it."""
    return not host or (LOCAL_HOST.fullmatch(host) or LIKELY_HOST.fullmatch(host)) is not None


def _farthest(hosts: list[str]) -> str:
    """The one of these hosts that decides: one elsewhere, else one that is known."""
    return min(hosts, key=lambda host: 2 if UNKNOWN in host or "`" in host else int(_local(host)))


# Settings.

def _text(path: str | None) -> str:
    """The text of a small file, "" without one: a pipe may wait for ever."""
    try:
        if path and os.path.isfile(path):
            with open(path, "rb") as stream:
                return stream.read(SETTINGS_LIMIT).decode("utf-8-sig", "replace")
    except (OSError, ValueError):
        pass
    return ""


@lru_cache(maxsize=4)
def _given(text: str) -> dict[str, str]:
    """The variables a call sets, also in a file it writes, as it spells them. Of several values, one elsewhere counts, else one only the
    shell knows, else the last."""
    given: dict[str, tuple[int, str]] = {}
    for match in re.finditer(GIVEN, re.sub(r"\$(?i:env):(\w+)\s*=\s*", r"\1=", text)):
        host = _host(match["name"], match["value"]) or ""
        found = 1 if re.search(r"[$`]", host) else 2 * _local(host), match["value"]
        if match["name"] not in given or found[0] <= given[match["name"]][0]:
            given[match["name"]] = found
    return {name: value for name, (_, value) in given.items()}


def _folders(context: ShellReader, call: Call, words: list[str]) -> list[str]:
    """Where a tool may keep its settings, nearest first: a folder or a workspace package the command names, the script's folder, its own
    folder, the project."""
    join, dirname, cwd, found = context.path.join, context.path.dirname, call.cwd or context.cwd, []
    if call.cwd is None:  # An option of npx, which is not among these words, moved it.
        words = _matches(SPELLED, context.command_text)
    for before, word in zip(words, words[1:]):
        option, equals, value = word.partition("=")
        if not equals or not option.startswith("-"):
            option, value = before, word
        value = value.strip("{}!^\"'")
        if option in PACKAGES and not value.startswith(".") and (name := glob.escape(value.strip(".").rpartition("/")[2])):
            found += [path for pattern in (name, join("*", name)) for path in sorted(glob.glob(join(glob.escape(context.target), pattern)))]
        elif option in FOLDERS | PACKAGES and (path := context.resolve(value, cwd)):
            folder = path if os.path.isdir(path) else dirname(path)
            found += [folder, dirname(folder)] if context.path.basename(folder) == "prisma" else [folder]
    if "/" in call.words[0] and (path := context.resolve(call.words[0], cwd)):  # `api/manage.py` or `api/bin/rails`.
        found += [dirname(path), dirname(dirname(path))]
    return list(dict.fromkeys([*found, cwd, context.target]))


def _read(context: ShellReader, paths: Iterable[str | None], sure: bool = True, exported: bool = False) -> list[Source]:
    """What each of these files sets, or only what it exports."""
    return [Source(context.path.relpath(path, context.target) if context.inside(path, context.target) else path,
                   {match["name"]: match["value"] for match in SETTING.finditer(_text(path)) if match["export"] or not exported}, sure)
            for path in dict.fromkeys(paths) if path]


def _told(context: ShellReader, call: Call, around: tuple[Call, ...] = ()) -> Settings:
    """What a tool learns as it starts: what the call sets for it, then as near as each other the environment, the settings files the call
    loads, any of which may win, and what it only writes or names."""
    text, words = context.command_text, [word for each in (*around, call) for word in each.words]
    given, sets, sourced = _given(text), {*call.sets, *_matches(r"\$(?i:env):(\w+)\s*=", text)}, _matches(SOURCED, text)
    dropped = {*(call.sets - given.keys()), *" ".join(name for names in _matches(UNSET, text) for name in names).split()}  # `env -u` too.
    last = {*call.unseen, *(() if sourced else sets - dropped)}  # A file may set again what was exported before the shell sources it.
    loaded = [*re.findall(ENV_FILE, "\n".join(words)), *(name for part in _matches(EXPORTED, text) for name in re.findall(SOURCED, part))]
    spoken = [name for name in _matches(ENV_FILE, text) if name not in loaded]

    def found(names: list[str], sure: bool = True, exported: bool = False) -> list[Source]:
        return _read(context, (context.resolve(name, folder or context.cwd) for name in names for folder in (call.cwd, None)), sure, exported)

    def some(where: str, values: dict[str, str], names: Collection[str], sure: bool = True) -> Source:
        return Source(where, {name: value for name, value in values.items() if name in names}, sure)

    near = [some("the environment", context.env, context.env.keys() - dropped), some("the environment", context.env, dropped, sure=False),
            *found(loaded), *found(sourced, exported=True), some("the command", given, sets - last), *found(spoken, sure=False),
            some("the command", given, given.keys() - sets, sure=False), Source("the command", dict.fromkeys(dropped, ""), sure=False)]
    for at, word in enumerate(words):
        if _tool(word) == "dotenv" and (stage := _option(words[at:at + _operand(words[at:], VALUED)], "-c")):  # It loads four files,
            files = [source for source in found([f".env.{stage}.local", ".env.local", f".env.{stage}", ".env"]) if source.values]
            values = {name: value for file in reversed(files) for name, value in file.values.items()}  # of which the first wins.
            near.append(Source(" or ".join(file.where for file in files), values))
    return [[some("the command", given, last)], near]


def _settings(context: ShellReader, call: Call, around: tuple[Call, ...]) -> Settings:
    """What may tell a tool its database, nearest first: what it learns as it starts, then each file it reads in development."""
    known, words = {**context.env, **_given(context.command_text)}, [word for each in (*around, call) for word in each.words]
    stage = _option(call.words, "--env") or next(
        (known[name] for name in ("RAILS_ENV", "RACK_ENV", "NODE_ENV", "APP_ENV", "MIX_ENV") if name in known), "")
    names = {"prisma": (".env", "prisma/.env"), "artisan": (f".env.{stage}", ".env"),
             **dict.fromkeys(("manage.py", "django", "django-admin", "dbmate"), (".env",))}.get(
                 call.tool, (f".env.{stage or 'development'}.local", ".env.local", f".env.{stage or 'development'}", ".env"))
    paths = dict.fromkeys(context.path.join(folder, name) for folder in _folders(context, call, words) for name in names)
    changed = {context.resolve(name, folder or context.cwd) for name in _matches(ENV_FILE, context.command_text) for folder in (call.cwd, None)}
    return [*_told(context, call, around), *(_read(context, [path], sure=path not in changed) for path in paths)]


def _environments(settings: Settings, there: dict[str, str]) -> Iterator[dict[str, str]]:
    """The environments a tool may start with, `there` being the one it would without the call. Each source wins in one of them, since a file
    may win over what was there, as with `source .env`, or not, as with `dotenv`."""
    [command], [_, *others] = settings[:2]
    near = [Source("", there), *others]
    sure = {name: value for source in near if source.sure for name, value in source.values.items()}
    for source in near:
        yield {**sure, **source.values, **command.values}


def _seen(settings: Settings, call: Call) -> Settings:
    """The settings as a call's own words see them: `A=1 echo $A` prints what A was before, and only a guess is left when it was nothing."""
    [command], *others = settings
    return [[Source("", {name: value for name, value in command.values.items() if name not in call.unseen})], *others, [command]]


def _filled(text: str, settings: Settings) -> str:
    """A text with the variables in it that the settings hold, which may hold others in turn. Of values as near, one elsewhere counts."""
    def value(used: re.Match[str]) -> str:
        name = used[1] or used[3]
        for sources in settings:
            if held := [values[name] for _, values, _ in sources if used[0] not in values.get(name, used[0])]:
                return min(held, key=lambda one: _local(_server(one, STORES) or _bare(one)))
        return used[2] or used[0]
    for _ in range(3):
        text = re.sub(VARIABLE, value, text)
    return text


def _host(name: str, value: str) -> str | None:
    """The host a setting names, "" for a database in a file; None when it names no database."""
    host = _server(value, STORES if name in HOSTS else DATABASES)
    if host is not None or name not in AGREED:
        return host
    return _bare(value) if name in HOSTS else UNKNOWN if re.search(r"[$`]", value) else _asked(_keywords(value))


def _configured(tool: str, settings: Settings) -> tuple[str, str]:
    """The host of the project's database, and where the settings name it: by the variables tools agree on, else by the nearest address. Which
    of those variables a tool reads is unknown, so the nearest value of each counts, but its own address counts before a host behind it."""
    found: dict[str, str] = {}
    for agreed in (True, False):
        hidden: set[str] = set()
        for sources in settings:
            told = [(host, name, source) for source in sources for name, value in source.values.items() if value and (name in AGREED) is agreed
                    and name not in hidden and (host := _host(name, _filled(value, settings))) is not None]
            found = {**{host: f"{name} in {source.where}" for host, name, source in told}, **found}
            sure = {name for _, name, source in told if source.sure}
            hidden |= sure | (HOSTS if ("DB_URL" if tool == "artisan" else "DATABASE_URL") in sure else set())
            if sure and not agreed:
                break
        if hidden:
            break
    return ((host := _farthest(list(found))), found[host]) if found else ("", "")


# The rule.

def _addressed(tool: str, word: str) -> str | None:
    """The host in a word that may hold an address: `postgres://…`, `host=… dbname=…`, or mongosh's `host/database`; None without one."""
    if (host := _server(word, STORES)) is not None:
        return host
    if ASKED & (given := _keywords(word)).keys():
        return _asked(given)
    if tool.startswith("mongo") and re.fullmatch(r"[\w.-]+(?::\d+)?(?:/\S*)?", word) and re.search(r"[.:/]", word) and not word.endswith(".js"):
        return _bare(word.partition("/")[0])
    return UNKNOWN if word.startswith("-") or re.search(r"[$`]", word) and not _harmless(word) else None  # A variable may hold options too.


def _refused(what: str, host: str, entry: str, where: str = "") -> tuple[str, str] | None:
    if UNKNOWN in host or "`" in host:
        return f"it runs {what} on a database only the shell knows.", entry
    return None if _local(host) else (f"it runs {what} on the database at {host}{f', which {where} names' if where else ''}.", host)


def _wiped(call: Call, pairs: Iterable[tuple[str, str]]) -> str | None:
    """What a client is told to wipe."""
    tool, pairs = call.tool, list(pairs)
    plain = [value for option, value in pairs if not option]
    if tool == "dropdb" and plain or tool in ("mysqladmin", "mariadb-admin") and "drop" in plain:
        return tool if tool == "dropdb" else f"{tool} drop"
    given = plain[:1] if tool in ("redis-cli", "valkey-cli") else [value for _, value in pairs]  # The first word is Redis's command.
    for text in (*given, *call.reads):
        if not tool.startswith("mongo"):
            bare = re.sub(SAID, " ", text, flags=re.IGNORECASE)
            if "\\gexec" not in text and not re.search(RUNS_TEXT, bare, re.IGNORECASE):
                text = re.sub(PLANNED, " ", bare, flags=re.IGNORECASE)
        if found := re.search(WIPING, text, re.IGNORECASE):
            return f"{tool} with {' '.join(found[0].split()).upper().rstrip('; ')}"
    return None


def _client(context: ShellReader, call: Call, around: tuple[Call, ...]) -> tuple[str, str] | None:
    """Why a database client's command is refused, and the entry that would allow it. A server it names decides; what else only the
    shell knows, such as a user, a port or a password, does not."""
    [client] = CLIENTS[call.tool]
    named, addresses = client.host.split(), client.address.split()
    words = [word for word in call.words if word != "-p" or client.values is not _MYSQL]  # That one asks for a password.
    if "--cluster" in words and "call" in words[(at := words.index("--cluster")):at + 2]:  # `redis-cli --cluster call HOST:PORT flushall`
        words[at:at + 2] = ["-h"]
    pairs = list(_pairs(words, {*named, *addresses, *client.values.split(), *NICKNAMES}))
    if not (what := _wiped(call, pairs)):
        return None
    if place := _elsewhere(context, around):
        return f"it runs {what} on a database elsewhere.", place
    settings, told, guessed = _settings(context, call, around), [], []
    seen = _seen(settings, call)
    for option, value in pairs:
        host, word = None, _filled(value, seen)
        if option in NICKNAMES:
            host = UNKNOWN
        elif option in named:
            host = _bare(word.rpartition("/")[2] if call.tool.startswith("mongo") else word)
        elif option in addresses or not option and (client.words or re.search(OPTIONS, value, re.IGNORECASE)):
            host = _addressed(call.tool, word)
        if host:  # None is a word without an address, "" an address without a host, as `postgres:///main`.
            (told if word == value else guessed).append(host)  # What a variable holds may be empty in truth.
    there = context.env
    if holders := [outer for outer in around if outer.tool in CONTAINERS | {"kubectl", "oc"}]:  # It has no files of this computer's, and only
        there = {name: value for name, value in there.items() if any(name in outer.words for outer in holders)}  # what `-e PGHOST` hands it.
    elif client.values is _MYSQL and not told and not guessed:
        told = _kept(context, call, dict(pairs), settings)
    found = [*told, *guessed]
    for given in _environments(settings, there):
        known = [*told]
        for name in client.variable.split():
            if (value := given.get(name)) and (not known or name == "PGHOSTADDR"):  # That one counts beside any host.
                known.append(UNKNOWN if name == "PGSERVICE" else _bare(_filled(value, settings)))
        found += [host for host in known if not guessed or not _local(host)]
    return _refused(what, _farthest(found), call.tool) if found else None


def _kept(context: ShellReader, call: Call, given: dict[str, str], settings: Settings) -> list[str]:
    """The servers MySQL's option files name: the one at home and any the call adds, or only the one it says to read instead."""
    files = [given["--defaults-file"]] if "--defaults-file" in given else [given.get("--defaults-extra-file", ""), "~/.my.cnf"]
    group = rf"(?ms)^\[(?:client|mysql)(?:{re.escape(given.get('--defaults-group-suffix', ''))})?\](.*?)(?=^\[|\Z)"
    paths = [re.sub(r"^~(?=[/\\])", lambda _: context.home or "~", _filled(file, settings)) for file in files if file]  # MySQL knows it too.
    return [_bare(match["value"]) for path in paths for options in re.findall(group, _text(context.resolve(path, call.cwd or context.cwd)))
            for match in SETTING.finditer(options) if match["name"] == "host"]


def _operand(words: list[str], valued: Collection[str], at: int = 1) -> int:
    """The position from `at` of the first word that is neither an option nor the value of one of these."""
    while at < len(words) and words[at].startswith("-"):
        at += 2 if words[at] in valued else 1
    return at


def _engines(context: ShellReader, call: Call, given: dict[str, str]) -> list[str]:
    """Where the container engine of a command may run, as an address, "" for the usual place: its options decide, then the environment,
    then its own files. An option with a name counts before any address, and `default` is no name."""
    podman, home, names = call.tool == "podman", context.home or "", []
    options = list(takewhile(lambda word: word not in ENGINE_COMMANDS, call.words))
    name, host = _option(options, "-c", "--context", "--connection"), _option(options, "-H", "--host", "--url")
    folder = _option(options, "--config") or given.get("DOCKER_CONFIG") or context.path.join(home, ".docker")
    if podman:
        folder = context.path.join(home, ".config", "containers")

    def kept(*parts: str) -> str:
        return _text(context.resolve(context.path.join(folder, *parts), call.cwd or context.cwd))

    if name in ("", "default") and not host:  # Docker goes by DOCKER_HOST before DOCKER_CONTEXT, and its pages say the reverse: both count.
        host = given.get("CONTAINER_HOST" if podman else "DOCKER_HOST", "")
        name = name or given.get("CONTAINER_CONNECTION" if podman else "DOCKER_CONTEXT", "")
    if not name and not host:
        names = _chosen(context, r"context\s+use|system\s+connection\s+default", r"--config\b|DOCKER_CONFIG", re.findall(
            r'"(?:currentContext|Default)"\s*:\s*"([^"]+)"', kept("podman-connections.json" if podman else "config.json")))
    # Docker keeps the address of each under a hash of its name.
    found = [re.findall(rf'"{re.escape(name)}"\s*:\s*\{{[^{{}}]*?"URI"\s*:\s*"([^"]+)"', kept("podman-connections.json")) if podman else
             re.findall(r'"Host"\s*:\s*"([^"]+)"', kept("contexts", "meta", hashlib.sha256(name.encode()).hexdigest(), "meta.json"))
             for name in [name, *names] if name not in ("", "default")]
    return [host, *(addresses[0] if addresses else UNKNOWN for addresses in found)]


def _chosen(context: ShellReader, does: str, files: str, kept: list[str]) -> list[str]:
    """The names a client may go by: the last one the call chooses for it, else the one its settings keep. Where the call speaks of other
    settings files, it may have changed another than the client reads, and all count."""
    used = _matches(rf"\b(?:{does})\s+[\"']?([^\s\"';&|]+)", context.command_text)
    return used[-1:] if used and not re.search(files, context.command_text) else [*used, *kept[:1]]


def _here(context: ShellReader, call: Call) -> bool:
    """Whether a tool works on this computer, whichever environment it starts with."""
    return all(_runs_here(context, call, given) for given in _environments(_told(context, call), context.env))


def _runs_here(context: ShellReader, call: Call, given: dict[str, str]) -> bool:
    """Whether a tool works on this computer: over `ssh localhost`, on an emulator, or on a cluster or container engine that runs here."""
    words, join = call.words, context.path.join
    if call.tool == "ssh":
        at = _operand(words, SSH_VALUED)
        if re.search(r"(?:^| )-J|proxy(?:jump|command)|hostname", " ".join(words[1:at]), re.IGNORECASE):  # The host is one that another computer sees.
            return False
        return re.fullmatch(rf"(?:ssh://)?(?:[^@]*@)?(?:{LOOPBACK})(?::\d+)?/?", "".join(words[at:at + 1]), re.IGNORECASE) is not None
    if call.tool == "aws":  # LocalStack's guide keeps its address in a profile.
        service = "".join(words[_operand(words, VALUED):][:1]).removesuffix("api").upper()
        profile = _option(words, "--profile") or given.get("AWS_PROFILE") or given.get("AWS_DEFAULT_PROFILE") or "default"
        kept = _text(context.resolve(given.get("AWS_CONFIG_FILE") or join(context.home or "", ".aws", "config"), call.cwd or context.cwd))
        section = re.findall(rf"(?ms)^\[(?:profile[ \t]+)?{re.escape(profile)}\](.*?)(?=^\[|\Z)", kept)
        own = dict(re.findall(r"(?m)^(\w+)[ \t]*=[ \t]*(\S+)", "".join(section[:1])))
        ignored = given.get("AWS_IGNORE_CONFIGURED_ENDPOINT_URLS") or own.get("ignore_configured_endpoint_urls") or ""
        url = _option(words, "--endpoint-url") or ignored.lower() != "true" and (
            given.get(f"AWS_ENDPOINT_URL_{service}") or given.get("AWS_ENDPOINT_URL") or own.get("endpoint_url"))
        return bool(url) and _local(_server(url, "https?") or UNKNOWN)
    if call.tool == "firebase":
        host = given.get("FIRESTORE_EMULATOR_HOST" if "firestore:delete" in words else "FIREBASE_DATABASE_EMULATOR_HOST")
        return bool(host) and _local(_bare(host))
    if call.tool in ("kubectl", "oc"):
        words = words[:words.index("--")] if "--" in words else words
        if server := _option([word for word in words if not re.match("-[^-s]", word)], "-s", "--server"):  # No `s` of `-nshop`.
            return _local(_server(server, "https?") or UNKNOWN)
        files = _option(words, "--kubeconfig") or given.get("KUBECONFIG") or join(context.home or "", ".kube", "config")
        kept = [name for file in files.split(os.pathsep) for name in re.findall(  # The first of them to name one counts.
            r"(?m)^current-context:\s*[\"']?([^\s\"']+)", _text(context.resolve(file, call.cwd or context.cwd)))]
        name = _option(words, "--cluster") or _option(words, "--context")
        return all(re.fullmatch(LOCAL_CLUSTER, one) for one in ([name] if name else _chosen(context, "use-context|kubectx", "(?i)kubeconfig", kept) or [""]))
    if call.tool in CONTAINERS:
        return all(re.fullmatch(rf"|(?:unix|npipe|fd):.*|(?:tcp|ssh|https?)://(?:[^@/]*@)?(?:{LOOPBACK})(?::\d+)?(?:/.*)?", place)
                   for place in _engines(context, call, given))
    return call.tool not in CLOUD and call.tool not in PLACES


def _elsewhere(context: ShellReader, around: tuple[Call, ...]) -> str:
    """The first of the commands around another that runs it on another computer, "" where none does."""
    return next((outer.tool for outer in around if not _here(context, outer)), "")


def _inner(context: ShellReader, call: Call) -> Iterator[Call]:
    """The commands a program such as `pnpm exec`, `docker run` or `ssh` runs: one from each of the first two words that name a tool, since
    the first may name a project or a container, and those in its shell text."""
    words, texts, found, runs = call.words, [], 0, call.words[1:]
    if call.tool == "ssh":  # It joins the words after the host. Without any, or where a variable may hold others, a shell reads its input.
        host = _operand(words, SSH_VALUED)
        texts = [" ".join(words[_operand(words, SSH_VALUED, host + 1):])]
        runs = re.split(r"[\s;&|()]+", texts[0])
        if not runs[0] or UNKNOWN in words[host] + runs[0]:
            runs = ["sh"]
    for index in range(words.index("--") + 1 if call.tool in ("kubectl", "oc") and "--" in words else 1, 0 if texts else len(words)):
        before, word = words[index - 1], words[index]
        if word.startswith("-"):
            before, _, word = word.partition("=")
        if re.search(r"\s", word.strip()):
            if call.tool in ("dokku", "heroku", "kamal", "railway") or call.tool not in ("py", "python") and re.fullmatch(SHELL_TEXT, before):
                texts.append(word)
        elif word and found < 2 and _tool(word) in TOOLS:
            found += 1
            yield call._replace(words=[word, *words[index + 1:]])
    if any(word and _tool(word) in context.SHELLS | {"su", "sudo"} for word in runs):  # Those two may start one.
        texts += call.reads
    for text in filter(str.strip, texts):
        try:
            shells = list(context.walk(parse(text, "posix", 1, spans=True), State(call.cwd, pwd=(call.cwd,) if call.cwd else ()), 1))
        except GuardError:  # What can't be read stays unread, as in a script.
            continue
        for shell in shells:
            if shell.argv and not shell.wrapper:
                inner = _call(shell, text)
                yield inner._replace(reads=inner.reads or call.reads, sets=inner.sets | call.sets)


def _judged(context: ShellReader, call: Call, around: tuple[Call, ...] = ()) -> Iterator[tuple[str, str]]:
    """As `wipes`, for one command and those it runs. `around` holds the commands that run it, outermost first."""
    tool = call.tool
    if tool in RUNNERS and len(around) < 6:
        for inner in _inner(context, call):
            yield from _judged(context, inner, (*around, call))
    if tool in CLIENTS:
        if refused := _client(context, call, around):
            yield refused
    elif (what := _does(CLOUD.get(tool, ()), call)) and (_elsewhere(context, around) or not _here(context, call)):
        yield f"it runs {what}, which destroys what Git cannot bring back.", what
    elif _does(SENDERS.get(tool, ()), call) and (what := _wiped(call, _pairs(call.words))):
        if not any(_local(host) for word in call.words if (host := _server(word, "https?|libsql")) is not None):
            yield f"it runs {what} on a database elsewhere.", tool
    elif what := _does(DATABASE.get(tool, ()), call) or _does(QUERIES.get(tool, ()), call) and _wiped(call, _pairs(call.words)):
        if place := _elsewhere(context, around):
            yield f"it runs {what} on a database elsewhere.", place
            return
        settings, told = _settings(context, call, around), []
        for option, value in _pairs(call.words, URLS):
            address = _filled(value, _seen(settings, call))
            if (host := _server(address)) is not None or option in URLS and UNKNOWN in address:
                told.append(UNKNOWN if host is None else host)
        host, where = (_farthest(told), "") if told else _configured(tool, settings)
        if refused := _refused(what, host, what, where):
            yield refused


def wipes(context: ShellReader, commands: Iterable[Shell]) -> Iterator[tuple[str, str]]:
    """Each command that destroys data elsewhere: why, as a sentence, and the entry that would allow it."""
    for shell in commands:
        if shell.argv and _tool(_word(shell, context.command_text, 0)) in JUDGED:
            yield from _judged(context, _call(shell, context.command_text))


def allowed(entry: str, allow: list[str]) -> bool:
    """An `allow` entry names the command or the host, or is a glob matching it."""
    return any(fnmatch.fnmatchcase(entry.lower(), item.strip().lower()) for item in allow)
