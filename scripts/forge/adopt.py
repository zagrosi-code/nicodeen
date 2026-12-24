"""Take over a codebase that nicodeen never planned: the `adopt` commands."""

from __future__ import annotations

import argparse
from typing import Any


def add_commands(sub: Any, invoke_command: Any) -> None:
    command = sub.add_parser("adopt", help="Take over an existing codebase: list what it does, bind that to code and proof, and say what changed.")
    actions = command.add_subparsers(dest="adopt_action", required=True)

    def action(name: str, module: str, help_text: str) -> Any:
        parser = actions.add_parser(name, help=help_text)
        parser.set_defaults(func=invoke_command, handler=(module, "run"))
        parser.add_argument("--target-dir", default=".", help="Folder of the codebase.")
        return parser

    survey = action("survey", "adopt_survey", "List every way into the program, in suggested areas and with what a break would cost.")
    survey.add_argument("--area", action="append", metavar="NAME", help="List a suggested area way by way. Repeatable.")
    survey.add_argument("--covers", action="append", metavar="GLOB", help="List what a glob covers: files, addresses such as '/api/cart' with all below it, or names such as 'command *'. Repeatable.")
    survey.add_argument("--all", action="store_true", help="List every way in.")

    structure = action("structure", "adopt_structure", "List what the code's structure keeps to today, and make a rule of what the user confirms.")
    structure.add_argument("--confirm", action="append", default=[], metavar="ID", help="Hold later work to this line, once the user has said that it is meant. Repeatable.")
    structure.add_argument("--all", action="store_true", help="List the weaker lines too.")

    def listed(name: str, module: str, help_text: str) -> Any:
        parser = action(name, module, help_text)
        parser.add_argument("--planning-dir", help="Folder that holds the list, docs/product unless the project has another.")
        return parser

    area = listed("area", "adopt_area", "Note areas, or begin the list of one that waits.")
    area.add_argument("name", nargs="+", help="What a product person calls it, such as sign-in; several at once as 'cart=/api/cart,src/cart/**' 'sign-in=/login'.")
    area.add_argument("--covers", action="append", metavar="GLOB", help="What belongs to it: files, addresses or names, as in survey. Repeatable.")
    area.add_argument("--later", action="store_true", help="Only note them, to take them over another time.")

    check = listed("check", "adopt_check", "Say what the list and the code no longer have in common. Changes nothing.")
    check.add_argument("--area", help="Only this one, such as 01-cart.")

    def chosen(name: str, module: str, help_text: str, req: str) -> Any:
        parser = listed(name, module, help_text)
        parser.add_argument("--area", help="The area, such as 01-cart. Not needed with --req.")
        parser.add_argument("--req", action="append", default=[], metavar="ID", help=f"{req} Repeatable.")
        return parser

    chosen("record", "adopt_check", "Bind an area's requirements to the code they cite, and protect it with a rule.",
           "A requirement whose code changed and whose sentence you checked against it.")

    prove = chosen("prove", "adopt_proof", "Break the code behind each requirement, in a copy, and record whether its tests notice.",
                   "Only this requirement; one whose code changed is proven again only when you name it, having checked its sentence.")
    prove.add_argument("--budget", type=float, default=100, help="Seconds to spend. The default ends before Claude Code stops a command.")
    prove.add_argument("--each", type=int, default=8, metavar="N", help="Mistakes to try for each requirement, 8 unless you say more. Each costs a run of its tests.")
    prove.add_argument("--keep-env", action="append", default=[], metavar="NAME", help="Pass this variable to the copy although its name looks secret. Repeatable.")
    prove.add_argument("command_argv", nargs=argparse.REMAINDER, help="The test command, after --. {tests} in it stands for the test files that a requirement names, so that each runs only its own.")
