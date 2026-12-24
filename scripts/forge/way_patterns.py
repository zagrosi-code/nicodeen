"""How projects declare pages, commands, jobs, queues and tables: one row for each framework, read by `adopt_ways`.

A row names the kind, the files it can stand in, a package that has to be in the file or the project's manifests, and the
text that declares it. The text's group `name` is what the project calls it; without one, the group `name` of the file is."""

from __future__ import annotations

import re
from typing import NamedTuple


class Row(NamedTuple):
    kind: str
    files: re.Pattern[str]
    needs: re.Pattern[str]
    content: re.Pattern[str]


JS, PY, GO, RB, PHP, JVM, SQL = r"\.[cm]?[jt]sx?$", r"\.py$", r"\.go$", r"\.rb$", r"\.php$", r"\.(?:java|kt|kts|scala)$", r"\.sql$"
_Q = r"[\"'`]"
_NAME = r"(?P<name>[^\"'`\n]+)"
_ARGS = r"\((?:[^()]|\([^()]*\))*\)"  # The arguments of a call, with one level of brackets inside.
_BELOW = r"\s*(?:@[^\n]*\n\s*)*(?:(?:public|private|protected|static|final|suspend|async|fun|void)\s+)*(?:[\w<>\[\]?]+\s+)??(?P<name>\w+)\s*\("  # The method under an annotation.
_PLACED = r"(?P<name>[\w.-]+)"

ROWS = tuple(Row(kind, re.compile(files), re.compile(needs), re.compile(content, re.MULTILINE)) for kind, files, needs, content in (
    # Pages whose address stands in the code. Those whose place is their address are in PAGES.
    ("page", JS, r"", rf"<\w*Route\b(?:[^>=]|=(?!>)|=>)*?\bpath=(?:\{{\s*)?{_Q}{_NAME}{_Q}"),
    ("page", JS, r"react-router|vue-router|@angular/router|@solidjs/router", rf"\bpath\s*:\s*{_Q}{_NAME}{_Q}\s*,[^{{}}]*?\b(?:element|[cC]omponent|lazy|loadComponent|loadChildren)\s*[:(]"),
    ("page", JS, r"", rf"\bcreate(?:Lazy)?FileRoute\(\s*{_Q}{_NAME}{_Q}"),
    ("screen", JS, r"", rf"<\w+\.Screen\b[^>]*?\bname=(?:\{{\s*)?{_Q}{_NAME}{_Q}"),
    ("screen", r"\.dart$", r"", rf"\bGoRoute\([^()]*?\bpath:\s*{_Q}{_NAME}{_Q}"),

    # Folders of files that anyone can fetch. The name is the address they hang under.
    ("route", JS, r"", rf"\.use\(\s*(?:{_Q}(?P<name>[^\"'`\n]*){_Q}\s*,\s*)?(?:\w+\.static|serveStatic)\("),
    ("route", PY, r"", rf"\.mount\(\s*{_Q}(?P<name>[^\"'\n]*){_Q}\s*,\s*(?:app\s*=\s*)?StaticFiles\("),
    ("route", GO, r"", r"\.Static(?:FS)?\(\s*\"(?P<name>[^\"\n]*)\"\s*,"),
    ("route", r"\.rs$", r"", r"\.nest_service\(\s*\"(?P<name>[^\"\n]*)\"\s*,\s*ServeDir::|\bFiles::new\(\s*\"(?P<other>[^\"\n]*)\"\s*,"),

    ("command", JS, r"\b(?:commander|yargs|cac|sade|caporal|gluegun|vorpal)\b", rf"\.command\(\s*\[?\s*{_Q}(?P<name>[\w:-]+)"),
    ("command", JS, r"\bcitty\b", rf"\bdefineCommand\(\s*\{{\s*meta\s*:\s*\{{[^}}]*?\bname\s*:\s*{_Q}{_NAME}"),
    ("command", r"(?:^|/)src/commands/(?P<name>.+)\.[jt]s$", r"", r"\bextends\s+(?:\w*Command)\b"),
    ("command", PY, r"", rf"\.add_parser\(\s*{_Q}(?P<name>[\w:.-]+)"),
    ("command", r"(?:^|/)management/commands/(?P<name>[a-z]\w*)\.py$", r"", r"^class Command\b"),
    ("command", GO, r"\bspf13/cobra\b", r"\bcobra\.Command\{[^{}]*?\bUse:\s*[\"`](?P<name>[\w:-]+)"),
    ("command", GO, r"\burfave/cli\b", r"(?<!Flag)\{\s*Name:\s*\"(?P<name>[\w:-]+)\""),
    ("command", GO, r"\balecthomas/kong\b", r"^\s*(?P<name>[A-Z]\w*)\s[^`\n]*`[^`\n]*\bcmd:\""),
    ("command", r"(?:^|/)cmd/(?P<name>[\w.-]+)/main\.go$", r"", r"^func main\("),
    ("command", r"(?:^|/)src/bin/(?P<name>[\w-]+)(?:/main)?\.rs$", r"", r"\bfn main\b"),
    ("command", r"\.rs$", r"\bclap\b", r"\.subcommand\(\s*(?:clap::)?(?:Command|App|SubCommand)::(?:new|with_name)\(\s*\"(?P<name>[\w-]+)"),
    ("command", RB, r"\bThor\b|\bthor\b", rf"^\s*desc\s+{_Q}(?P<name>[\w:-]+)[^\"'\n]*{_Q}\s*,"),
    ("command", r"(?:\.rake|(?:^|/)Rakefile)$", r"", r"^\s*task\s*\(?\s*[:\"']?(?P<name>[\w:]+)"),
    ("command", PHP, r"", rf"\$signature\s*=\s*{_Q}(?P<name>[\w:-]+)|#\[AsCommand\(\s*(?:name\s*:\s*)?{_Q}(?P<other>[\w:-]+)"),
    ("command", JVM, r"\bpicocli\b", r"@(?:CommandLine\.)?Command\([^)]*?\bname\s*=\s*\"(?P<name>[^\"]+)\""),
    ("command", r"\.cs$", r"\bSystem\.CommandLine\b", r"\bnew\s+Command\(\s*\"(?P<name>[\w:-]+)\""),
    ("command", r"\.ex$", r"", r"\bdefmodule\s+Mix\.Tasks\.(?P<name>[\w.]+)"),

    ("schedule", r"(?:^|/)(?:crontab(?:\.txt)?|[\w.-]+\.cron|cron\.d/[\w.-]+)$", r"", r"^(?P<name>(?:@\w+|(?:[\d*/,-]+[ \t]+){4}[\w*/,-]+)[ \t]+\S[^\n]*)$"),
    ("schedule", r"\.ya?ml$", r"", r"^kind:\s*CronJob\b[\s\S]{0,400}?^\s+name:\s*[\"']?" + _PLACED),
    ("schedule", r"(?:^|/)wrangler\.(?:toml|jsonc?)$", r"", r"\bcrons\"?\s*[=:]\s*\[\s*\"(?P<name>[^\"]+)\""),
    ("schedule", PY, r"\bbeat_schedule|BEAT_SCHEDULE\b", rf"{_Q}{_NAME}{_Q}\s*:\s*\{{[^{{}}]*?{_Q}task{_Q}\s*:"),
    ("schedule", PY, r"\bapscheduler\b", r"\.add_job\(\s*(?:func\s*=\s*)?(?P<name>[\w.]+)"),
    ("schedule", PY, r"^\s*import schedule\b", r"\bschedule\.every\([^)]*\)[\w.()\"':]*\.do\(\s*(?P<name>[\w.]+)"),
    ("schedule", PY, r"\bairflow\b", rf"\bDAG\(\s*(?:dag_id\s*=\s*)?{_Q}(?P<name>[\w.-]+)"),
    ("schedule", PY, r"\barq\b", r"\bcron\(\s*(?P<name>\w+)\s*,"),
    ("schedule", JS, r"", rf"\bcron\.schedule\(\s*{_Q}{_NAME}|\bnew\s+CronJob\(\s*{_Q}(?P<other>[^\"'`\n]+)"),
    ("schedule", JS, r"@nestjs/schedule", rf"@(?:Cron|Interval){_ARGS}{_BELOW}"),
    ("schedule", JS, r"", rf"\bcrons\.(?:interval|hourly|daily|weekly|monthly|cron)\(\s*{_Q}{_NAME}"),
    ("schedule", JS, r"\bfirebase-functions\b", r"\bexport\s+const\s+(?P<name>\w+)\s*=\s*(?:[\w.]+(?:\([^()]*\))?\.)*(?:onSchedule|onRun)\b"),
    ("schedule", GO, r"\brobfig/cron\b", r"\.(?:AddFunc|AddJob)\(\s*[\"`](?P<name>[^\"`\n]+)"),
    ("schedule", GO, r"\bgocron\b", r"\.Do\(\s*(?P<name>[\w.]+)|\bgocron\.NewTask\(\s*(?P<other>[\w.]+)"),
    ("schedule", GO, r"", r"\btime\.(?:NewTicker|Tick)\(\s*(?P<name>[^()\n]+)"),
    ("schedule", r"\.rs$", r"\btokio[-_]cron[-_]scheduler\b", r"\bJob::new(?:_async)?\(\s*\"(?P<name>[^\"]+)"),
    ("schedule", r"(?:^|/)config/schedule\.rb$", r"", r"^\s*every\s+(?P<name>[^\n]+?)\s+do\b"),
    ("schedule", PHP, r"", rf"(?:\$schedule->|\bSchedule::)(?:command|job|call|exec)\(\s*(?:new\s+)?{_Q}?(?P<name>[\w:\\-]+)"),
    ("schedule", JVM, r"", rf"@Scheduled{_ARGS}{_BELOW}"),
    ("schedule", r"\.cs$", r"", r"\bRecurringJob\.AddOrUpdate(?:<[^>]*>)?\(\s*\"(?P<name>[^\"]+)\""),

    ("job", JS, r"\binngest\b", rf"\.createFunction\(\s*\{{[^{{}}]*?\bid\s*:\s*{_Q}{_NAME}"),
    ("job", JS, r"@trigger\.dev/", rf"\b(?:schemaTask|task|schedules\.task)\(\s*\{{\s*id\s*:\s*{_Q}{_NAME}"),
    ("job", JS, r"\bagenda\b", rf"\bagenda\.define\(\s*{_Q}{_NAME}"),
    ("job", JS, r"\bfirebase-functions\b", r"\bexport\s+const\s+(?P<name>\w+)\s*=\s*(?:[\w.]+(?:\([^()]*\))?\.)*(?:onDocument\w+|onMessagePublished|onObject\w+|onValue\w+|onCreate|onUpdate|onDelete|onWrite|onPublish|onFinalize)\b"),
    ("job", GO, r"\briverqueue/river\b", r"\briver\.AddWorker\(\s*\w+,\s*&?(?P<name>[\w.]+)"),
    ("job", RB, r"", r"^\s*class\s+(?P<name>[\w:]+)\s*<\s*(?:ApplicationJob|ActiveJob::Base)\b"),
    ("job", RB, r"", r"^\s*class\s+(?P<name>[\w:]+)[^\n]*\n(?:(?!\s*class\b)[^\n]*\n){0,6}?\s*include\s+Sidekiq::(?:Job|Worker)\b"),
    ("job", PHP, r"", r"\bclass\s+(?P<name>\w+)[^{]*\bimplements\b[^{]*\bShouldQueue\b"),
    ("job", r"\.cs$", r"", r"\bclass\s+(?P<name>\w+)[^{]*:\s*[^{]*\b(?:BackgroundService|IHostedService|IJob)\b"),
    ("job", r"\.ex$", r"", r"\bdefmodule\s+(?P<name>[\w.]+)\s+do(?:(?!\bdefmodule\b)[\s\S]){0,2000}?\buse\s+Oban\.Worker\b"),

    ("queue", JS, r"\bbullmq\b", rf"\bnew\s+Worker(?:<[^()]*>)?\(\s*(?:{_Q}(?P<name>[\w:.-]+){_Q}|(?P<other>[\w.]+))\s*,"),
    ("queue", JS, r"[\"'](?:bull|bee-queue)[\"']", rf"\b(?P<name>\w+)\.process\(\s*(?:{_Q}|async\b|\w|\()"),
    ("queue", JS, r"\bpg-boss\b", rf"\bboss\.work\(\s*{_Q}{_NAME}"),
    ("queue", JS, r"@nestjs/", rf"@(?:Processor|EventPattern|MessagePattern|RabbitSubscribe|SqsMessageHandler)\(\s*(?:\{{[^}}]*?\b(?:name|queue|cmd)\s*:\s*)?{_Q}{_NAME}"),
    ("queue", JS, r"\bkafkajs\b", rf"\.subscribe\(\s*\{{[^{{}}]*?\btopics?\s*:\s*\[?\s*{_Q}{_NAME}"),
    ("queue", JS, r"\bamqplib\b", rf"\.consume\(\s*{_Q}{_NAME}"),
    ("queue", r"(?:^|/)wrangler\.toml$", r"", r"^\[\[queues\.consumers\]\][\s\S]{0,200}?^\s*queue\s*=\s*\"(?P<name>[^\"]+)\""),
    ("queue", PY, r"\bkafka\b", rf"\bKafkaConsumer\(\s*{_Q}{_NAME}|\.subscribe\(\s*\[\s*{_Q}(?P<other>[^\"'\n]+)"),
    ("queue", PY, r"\bpika\b", rf"\bbasic_consume\([^)]*?\bqueue\s*=\s*{_Q}{_NAME}"),
    ("queue", GO, r"\bkafka\b", r"\bReaderConfig\{[^{}]*?\bTopic:\s*\"(?P<name>[^\"]+)"),
    ("queue", GO, r"\bnats\b", r"\.(?:Queue)?Subscribe\(\s*\"(?P<name>[\w.*>-]+)\""),
    ("queue", GO, r"\bamqp", r"\.Consume\(\s*\"(?P<name>[^\"]+)"),
    ("queue", r"(?:^|/)karafka\.rb$", r"", r"^\s*topic\s+[:\"'](?P<name>[\w.-]+)"),
    ("queue", JVM, r"", r"@(?:Kafka|Rabbit|Jms|Sqs)Listener\((?:[^()]*?\b(?:topics|queues|destination|value)\s*=\s*)?\{?\s*\"(?P<name>[^\"]+)\""),
    ("message", JS, r"\bsocket\.io\b", rf"\bsocket\.on\(\s*{_Q}(?!(?:dis)?connect|error){_NAME}"),
    ("rpc", r"\.proto$", r"", r"^\s*rpc\s+(?P<name>\w+)\s*\("),

    ("table", r"\.prisma$", r"", r"^\s*model\s+(?P<name>\w+)\s*\{"),
    ("table", JS, r"\bdrizzle-orm\b", rf"\b(?:pg|mysql|sqlite)Table\(\s*{_Q}{_NAME}"),
    ("table", JS, r"\bsequelize\b", rf"\bsequelize\.define\(\s*{_Q}{_NAME}"),
    ("table", JS, r"\bmongoose\b", rf"\bmodel(?:<[^()]*>)?\(\s*{_Q}(?P<name>\w+){_Q}\s*,"),
    ("table", JS, r"\btypeorm\b|@mikro-orm/", rf"@Entity\((?:[^()]*?{_Q}(?P<other>\w+){_Q})?[^()]*\)\s*(?:@[^\n]*\n\s*)*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(?P<name>\w+)"),
    ("table", JS, r"\bknex\b", rf"\bcreateTable\(\s*{_Q}{_NAME}"),
    ("table", PY, r"", rf"^\s+__tablename__\s*(?::[^=\n]+)?=\s*{_Q}{_NAME}"),
    ("table", PY, r"\bsqlalchemy\b", rf"\bTable\(\s*{_Q}(?P<name>\w+){_Q}\s*,\s*\w*meta"),
    ("table", PY, r"\bsqlmodel\b", r"^class\s+(?P<name>\w+)\([^)]*\btable\s*=\s*True"),
    ("table", GO, r"\bgorm\b", r"^type\s+(?P<name>[A-Z]\w*)\s+struct\s*\{(?:[^`}]|`(?![^`]*gorm:)[^`]*`)*`[^`]*gorm:\""),
    ("table", GO, r"\bentgo\.io/ent\b", r"^type\s+(?P<name>[A-Z]\w*)\s+struct\s*\{\s*ent\.Schema\b"),
    ("table", r"\.rs$", r"\bdiesel\b", r"\btable!\s*\{\s*(?:\w+::)*(?P<name>\w+)\s*\("),
    ("table", r"\.rs$", r"\bsea[-_]orm\b", r"\btable_name\s*=\s*\"(?P<name>\w+)\""),
    ("table", r"(?:^|/)db/schema\.rb$", r"", r"^\s*create_table\s+\"(?P<name>\w+)\""),
    ("table", PHP, r"", rf"\bSchema::create\(\s*{_Q}(?P<name>\w+)"),
    ("table", JVM, r"\b(?:jakarta|javax)\.persistence\b", r"@Entity\b(?:\([^()]*\))?\s*(?:@(?!Table\b)[^\n]*\n\s*)*(?:@Table\((?:[^()]*?\bname\s*=\s*\"(?P<other>\w+)\")?[^()]*\)\s*)?(?:@[^\n]*\n\s*)*(?:\w+\s+)*?class\s+(?P<name>\w+)"),
    ("table", r"\.cs$", r"", r"\bDbSet<(?P<name>\w+)>"),
    ("table", r"\.ex$", r"", r"^\s*schema\s+\"(?P<name>\w+)\"\s+do\b"),
    ("table", r"\.kt$", r"", r"\bobject\s+\w+\s*:\s*\w*Table\(\s*\"(?P<name>\w+)\""),
))

# Files whose place is the address of a page, and what the project has to use for that to hold.
PAGES = tuple((re.compile(files), re.compile(needs)) for files, needs in (
    (r"(?:^|/)app/(?:(?P<path>.*)/)?page\.(?:[jt]sx?|mdx?)$", r"\"next\"|@next/"),
    (r"(?:^|/)pages/(?P<path>(?!api/|_\w+\.).+?)\.(?:[jt]sx?|mdx?)$", r"\"next\"|@next/"),
    (r"(?:^|/)pages/(?P<path>.+?)\.vue$", r"\"nuxt3?\""),
    (r"(?:^|/)src/routes/(?:(?P<path>.*)/)?\+page\.(?:svelte|md)$", r""),
    (r"(?:^|/)src/pages/(?P<path>.+?)\.(?:astro|mdx?)$", r"\"astro\""),
    (r"(?:^|/)app/routes/(?P<path>.+?)(?:/route)?\.[jt]sx$", r"@remix-run/|@react-router/"),
    (r"(?:^|/)app/(?P<path>(?!_layout|\+)(?:[^/]+/)*(?!_layout|\+)[^/]+?)\.[jt]sx$", r"\"expo-router\"")))

# What a Python decorator above a function says it is, by the last part of its name, and a package that has to be there.
DECORATED = {
    "command": ("command", re.compile(r"\b(?:click|typer|flask|asyncclick|cloup)\b", re.IGNORECASE)),
    **dict.fromkeys(("shared_task", "task", "actor", "job", "db_task", "flow"), ("job", re.compile(r"\b(?:celery|dramatiq|huey|django[-_]rq|rq|prefect|procrastinate|taskiq)\b", re.IGNORECASE))),
    **dict.fromkeys(("periodic_task", "db_periodic_task", "scheduled_job", "dag"), ("schedule", re.compile(r""))),
    "agent": ("queue", re.compile(r"\bfaust\b")), "subscriber": ("queue", re.compile(r"\bfaststream\b"))}

# Whose code can hold what no row above names, and how to list it by hand.
GAPS = tuple((what, re.compile(files), re.compile(content), how) for what, files, content, how in (
    ("Screens of a native app", r"\.(?:swift|kt)$", r"\bimport SwiftUI\b|\bUIViewController\b|@Composable\b|\bAppCompatActivity\b", "read the views and their navigation"),
    ("Windows of a desktop program", r"\.(?:cs|vb|cpp|py|java)$", r"\bSystem\.Windows\b|\bWinForms\b|\bQMainWindow\b|\bimport tkinter\b|\bjavafx\b", "read each window and its buttons"),
    ("Commands and jobs of a shell script", r"\.(?:sh|bash|zsh|ps1)$", r"\bcase\s+[\"']?\$\{?1\b|\bgetopts\b|^param\(", "read what each argument does"),
    ("Routes that are added to a group elsewhere", GO, r"[(,]\s*\w+\.Group\(\s*\"[^\"\n]*\"\s*\)\s*[,)]", "read what is hung below it"),
    ("Handlers of a bot", r"\.(?:py|[cm]?[jt]s)$", r"\b(?:discord|telegram|telebot|aiogram|slack_bolt|@slack/bolt|grammy|telegraf)\b", "read each command and event it answers")))
