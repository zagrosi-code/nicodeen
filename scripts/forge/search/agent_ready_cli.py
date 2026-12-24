"""The arguments of `agent-ready` and `where`, kept apart so that no other command loads their code."""

from __future__ import annotations

import argparse

CHANGES = 300
PLACES, THEN = 5, 5  # How many places `where` tells about, and how many it only names after those.


def _count(value: str) -> int:
    if not (value.isdecimal() and int(value)):
        raise argparse.ArgumentTypeError(f"{value!r} is not a whole number from 1")
    return int(value)


def add_commands(sub, invoke_command) -> None:
    ready = sub.add_parser("agent-ready", help="How easily an agent finds the right code here, by past changes replayed as searches, and what gets in the way.")
    ready.add_argument("--target-dir", default=".")
    ready.add_argument("--changes", type=_count, default=CHANGES, help=f"How many past changes to replay. Defaults to {CHANGES}.")
    only = ready.add_mutually_exclusive_group()
    only.add_argument("--issues", action="store_true", help="Ask GitHub for the issues that the changes closed, and search for the words of their titles as well.")
    only.add_argument("--split", metavar="FILE", help="How this file would split: groups of definitions that use one another.")
    only.add_argument("--keep", action="store_true", help="Write today's ceilings to .nicodeen/agent-ready.json. A later run only lowers them.")
    only.add_argument("--check", action="store_true", help="Fail when something grew past its ceiling, for CI or the finish check.")
    ready.set_defaults(func=invoke_command, handler=("search.agent_ready", "run"))
    where = sub.add_parser("where", help="The places to open first for a few words: what each is for, its tests and why it came up.")
    where.add_argument("words", nargs="+")
    where.add_argument("--target-dir", default=".")
    where.add_argument("--limit", type=_count, default=PLACES, help=f"How many places to tell about; the next {THEN} are only named. Defaults to {PLACES}.")
    where.set_defaults(func=invoke_command, handler=("search.where", "run"))
