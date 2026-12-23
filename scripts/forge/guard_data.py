"""The guard's `wipe-data` rule: commands that empty, drop or destroy what Git cannot bring back.

A database on this computer may be wiped, as development does every day. One elsewhere, one only the shell knows and
whatever a cloud tool destroys are refused. As everywhere in the guard, scripts, SQL files and requests to an API stay
unread."""

from __future__ import annotations

from collections.abc import Iterator
import fnmatch
import re
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from .guard_shell import Shell, ShellReader

SETTINGS_LIMIT = 256 * 1024
ADDRESS = re.compile(r"\b(?P<scheme>[a-z][\w+]*)://(?:[^/\s:@\"'`$<{]*(?::(?P<word>[^/\s@\"'`$<{]+))?@)?(?P<host>\[[\da-f:]+\]|[\w.-]+)", re.IGNORECASE)
LOCAL_HOST = re.compile(r"^(?:localhost|127\.|0\.0\.0\.0|\[?::1\]?$|host\.docker|/|[a-z][\w-]*$)|(?:^|\.)(?:local|test|localhost|example(?:\.\w+)?)$", re.IGNORECASE)
SETTING = re.compile(r"^\s*(?:export\s+)?(?P<name>\w+)\s*=\s*[\"']?(?P<value>[^\s\"'#]+)", re.MULTILINE)
DATABASES = re.compile(r"^(?:postgres(?:ql)?|mysql|mariadb|mongodb|libsql|sqlserver|cockroachdb)(?:\+\w+)?$", re.IGNORECASE)
HOSTS = frozenset({"DB_HOST", "DATABASE_HOST", "PGHOST", "POSTGRES_HOST", "MYSQL_HOST", "MONGO_HOST"})
LOADED = (".env.development.local", ".env.local", ".env.development", ".env")  # What a project's own tools read in development.

# Programs that run the command named after them.
RUNNERS = frozenset("""npm pnpm yarn bun docker docker-compose podman heroku railway fly flyctl doppler infisical op dotenv dotenvx mise asdf poetry uv
    pipenv bundle chamber aws-vault direnv kubectl python python3 php mix ruby node""".split())
# Options whose next word is their value, which would otherwise read as part of the command.
VALUED = frozenset("""-n --namespace --context --cluster --kubeconfig --region --profile --project --output -o --config --schema --subscription --resource-group -g
    --account --org -e --env --env-file --stack -s --app -a --endpoint-url --workdir --cwd --filter -C --dir""".split())


class Wipe(NamedTuple):
    """A command by its words, with the options it needs to destroy anything."""
    tool: str
    does: str
    options: str = ""


# What these destroy lives elsewhere, whatever this project's settings say.
CLOUD = tuple(Wipe(*row) for row in (
    ("terraform|tofu|terragrunt", "destroy"), ("terraform|tofu|terragrunt", "apply", "--?destroy"), ("terragrunt", "run-all destroy|run --all destroy"),
    ("pulumi|cdk", "destroy"), ("sst|serverless|sls", "remove"),
    ("aws", r"(?:rds|redshift|docdb|neptune|elasticache|efs|fsx|backup) delete-\S+|dynamodb delete-(?:table|backup)|s3api delete-(?:bucket|objects)|s3 rb"
            r"|ec2 (?:delete-(?:volume|snapshot)|terminate-instances)|cloudformation delete-stack|kms schedule-key-deletion"),
    ("aws", "s3 rm", "--recursive"),
    ("gcloud", r"(?:sql (?:instances|databases|backups)|projects|storage buckets|firestore databases|spanner (?:instances|databases)|bigtable (?:instances|tables)"
               r"|compute (?:disks|snapshots|instances)) delete"), ("gcloud", "storage rm", "-r|-R|--recursive"), ("gsutil", "rb"), ("gsutil", "rm", "-r|-R|-a"), ("bq", "rm"),
    ("az", r"(?:group|sql (?:db|server)|storage (?:account|container)|cosmosdb|postgres \S+|mysql \S+|disk|snapshot|vm) delete"),
    ("kubectl|oc", "delete (?:ns|namespaces?|pvc?|persistentvolume(?:claim)?s?|statefulsets?|sts)"), ("kubectl|oc", "delete", "--all"),
    ("railway", "volume delete"), ("fly|flyctl", "(?:apps?|volumes?|vol|postgres|pg|mpg) destroy"), ("heroku", "pg:reset|apps:destroy|addons:destroy"),
    ("neon|neonctl", "(?:projects?|branch(?:es)?|databases?) delete"), ("turso", "(?:db|group) destroy"), ("pscale", "(?:database|branch) delete"),
    ("supabase", "projects delete"), ("supabase", "db reset", "--linked"), ("firebase", "firestore:delete|database:remove"),
    ("wrangler", "d1 delete|r2 bucket delete|kv namespace delete"), ("doctl", "(?:databases|projects|compute volume) delete"), ("gh|glab", "repo delete")))
# These wipe the database that the project's settings name.
DATABASE = tuple(Wipe(*row) for row in (
    ("prisma", "migrate reset"), ("prisma", "db push", "--force-reset|--accept-data-loss"), ("drizzle-kit", "push", "--force"),
    (r"typeorm\S*", "schema:drop"), ("sequelize|sequelize-cli", "db:drop"), ("rails|rake", r"db:(?:drop|reset|purge|truncate_all|migrate:reset)(?::\S+)?"),
    ("artisan", "migrate:(?:fresh|refresh|reset)|db:wipe"), ("manage.py|django-admin", "flush|reset_db"), ("supabase", "db reset", "--db-url"),
    ("mix", r"ecto\.(?:drop|reset)"), ("flyway", "clean"), ("dbmate", "drop")))
CLIENTS = frozenset({"psql", "pgcli", "mysql", "mariadb", "mycli", "mongosh", "mongo", "sqlcmd", "usql", "clickhouse-client", "redis-cli", "dropdb", "mysqladmin"})
ELSEWHERE = frozenset({"kubectl", "oc", "ssh", "heroku", "railway", "fly", "flyctl", "turso", "pscale", "wrangler"})  # They hand SQL to a database elsewhere.
SQL_OPTIONS = frozenset({"-c", "-e", "-Q", "-q", "--command", "--execute", "--eval", "--query"})
CLIENT_HOSTS = {"psql": "PGHOST", "pgcli": "PGHOST", "dropdb": "PGHOST", "mysql": "MYSQL_HOST", "mariadb": "MYSQL_HOST", "mycli": "MYSQL_HOST", "mysqladmin": "MYSQL_HOST"}
# What empties a database when a client is handed it.
WIPING = re.compile(r"\bdrop\s+(?:database|schema|table|owned)\b|\btruncate\s+(?:table\s+)?[\w\"`.]|\bdelete\s+from\s+[\w.\"`]+\s*(?:;|\Z)"
                    r"|\bdropDatabase\s*\(|\bdb\.\w+\.drop\s*\(|\bdeleteMany\s*\(\s*\{\s*\}|^flush(?:all|db)$", re.IGNORECASE)
PRETENDS = re.compile(r"^(?:--help|--dry-?run(?:=.*)?)$")


def _words(shell: Shell) -> list[str | None]:
    return [shell.text(index) for index in range(len(shell.argv))]


def _match(wipes: tuple[Wipe, ...], shell: Shell, words: list[str | None]) -> str | None:
    """The words of the first of these that the command runs, such as `terraform destroy`."""
    options = [word for word in words if word and word.startswith("-")]
    if any(PRETENDS.match(option) for option in options):
        return None
    plain, value = [], False
    for word in words:
        if not value and not (word or "").startswith("-"):
            plain.append(re.sub(r"\s", "\0", word or "\0"))  # A quoted sentence stays one word.
        value = not value and word in VALUED
    for at, word in enumerate(plain[:12] if shell.program in RUNNERS else plain[:1]):
        tool = re.sub(r"\.(?:exe|cmd|js)$", "", re.split(r"[\\/]", word)[-1].lower())
        rest = " ".join(plain[at + 1:])
        for wipe in wipes:
            if re.fullmatch(wipe.tool, tool) and (found := re.match(rf"(?:\S+ ){{0,2}}?({wipe.does})(?= |\Z)", rest)) and (
                    not wipe.options or any(re.fullmatch(wipe.options, option.partition("=")[0]) for option in options)):
                return f"{tool} {found[1]}"
    return None


def _file(path: str | None) -> dict[str, str]:
    """The settings a file holds."""
    try:
        with open(path or "", "rb") as stream:
            text = stream.read(SETTINGS_LIMIT).decode("utf-8", "replace")
    except (OSError, ValueError):
        return {}
    return {match["name"]: match["value"] for match in SETTING.finditer(text)}


def _settings(context: ShellReader, shell: Shell, words: list[str | None]) -> list[tuple[str, dict[str, str]]]:
    """What may tell a tool its database, nearest first: the command itself, then a settings file it names, or else the
    environment and the files a project's tools read in development."""
    before = {match["name"]: match["value"] for match in re.finditer(r"(?<![\w-])(?P<name>[A-Z][A-Z\d_]*)=[\"']?(?P<value>[^\s\"';&|]+)", context.command_text)}
    named = [word.partition("=")[2] or word for word in words if word and re.search(r"(?:^|[/=])\.env[\w.-]*$", word)]
    if named:
        return [("the command", before), *((name, _file(context.resolve(name, shell.cwd))) for name in named)]
    folders = dict.fromkeys(folder for folder in (shell.cwd, context.target) if folder)
    return [("the command", before), ("the environment", context.env), *((name, _file(context.path.join(folder, name))) for folder in folders for name in LOADED)]


def _host(value: str, name: str = "", *, any_scheme: bool = False) -> str | None:
    """The host of the database a setting names, on this computer or not."""
    if name in HOSTS:
        return value
    address = ADDRESS.match(value)
    return address["host"] if address and (any_scheme or DATABASES.match(address["scheme"])) else None


def _configured(settings: list[tuple[str, dict[str, str]]]) -> tuple[str, str] | None:
    """The database on another computer that the nearest settings name, and where they say so."""
    for source, values in settings:
        found = [(host, f"{name} in {source}") for name, value in values.items() if (host := _host(value, name))]
        if found:
            return next(((host, where) for host, where in found if not LOCAL_HOST.search(host)), None)
    return None


def _handed(shell: Shell) -> Iterator[str]:
    """What a client reads: its own words, a here-document, or what `echo` pipes to it."""
    for source in (shell, shell.feed):
        if source is not None:
            yield from (text for text in (*_words(source)[1:], *source.heads) if text)
            yield from (value.text for value in source.stdin or [])


def _wiped(shell: Shell, words: list[str | None]) -> str | None:
    """What a client is told to wipe."""
    program = shell.program or ""
    if program == "dropdb" or program == "mysqladmin" and "drop" in words:
        return program if program == "dropdb" else "mysqladmin drop"
    found = next((match for text in _handed(shell) if (match := WIPING.search(text))), None)
    return f"{program} with {' '.join(found[0].split()).upper().rstrip('; ')}" if found else None


def _asked(context: ShellReader, words: list[str | None], settings: list[tuple[str, dict[str, str]]]) -> Iterator[str | None]:
    """The hosts a client's own words name; None for one only the shell knows."""
    for before, word in zip(words, words[1:]):
        if before in SQL_OPTIONS:
            continue
        if word is None:  # A variable may still be read where its value is kept.
            held = [host for name in re.findall(r"\$\{?(\w+)", context.command_text) for _, values in settings
                    if name in values and (host := _host(values[name], any_scheme=True))]
            yield from held or [None]
        elif before in ("-h", "--host", "-S", "--server"):
            yield word
        elif found := re.match(r"(?:-h|--host=|--server=)([^\s=]+)$", word) or re.search(r"(?:^|\s)host=(\S+)", word):
            yield found[1]
        elif host := _host(word, any_scheme=True):
            yield host


def _client(context: ShellReader, shell: Shell, words: list[str | None]) -> tuple[str, str] | None:
    """Why a database client's command is refused, and the entry that would allow it."""
    what, program = _wiped(shell, words), shell.program or ""
    if not what or program == "wrangler" and "--remote" not in words:
        return None
    if program in ELSEWHERE:
        return f"it runs {what} on a database elsewhere.", program
    settings = _settings(context, shell, words)[:2]  # The command and the environment: clients read no settings file.
    asked = list(_asked(context, words, _settings(context, shell, words)))
    if not asked:
        variable = CLIENT_HOSTS.get(program, "")
        asked = [values[variable] for _, values in settings if variable in values][:1]
    if None in asked:
        return f"it runs {what} on a database only the shell knows.", program
    host = next((host for host in asked if host and not LOCAL_HOST.search(host)), None)
    return (f"it runs {what} on the database at {host}.", host) if host else None


def wipes(context: ShellReader, commands: list[Shell]) -> Iterator[tuple[str, str]]:
    """Each command that destroys data elsewhere: why, as a sentence, and the entry that would allow it."""
    for shell in commands:
        words = _words(shell)
        if shell.program in CLIENTS | ELSEWHERE and (refused := _client(context, shell, words)):
            yield refused
        elif (what := _match(CLOUD, shell, words)) and not any(word and re.search(r"//(?:localhost|127\.0\.0\.1)\b", word) for word in words):
            yield f"it runs {what}, which destroys what Git cannot bring back.", what
        elif what := _match(DATABASE, shell, words):
            url = next((host for word in words if word and (host := _host(word))), None)
            host, where = (url, "") if url else _configured(_settings(context, shell, words)) or (None, "")
            if host and not LOCAL_HOST.search(host):
                yield f"it runs {what} on the database at {host}{f', which {where} names' if where else ''}.", host


def allowed(entry: str, allow: list[str]) -> bool:
    """An `allow` entry names the command or the host, or is a glob matching it."""
    return any(fnmatch.fnmatchcase(entry.lower(), item.strip().lower()) for item in allow)
