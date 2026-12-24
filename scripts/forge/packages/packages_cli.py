"""The options of the `packages` commands, apart from their code, because every command of the helper loads this file."""

from __future__ import annotations


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("packages", help="Check packages before they are added, and upgrade them step by step.")
    actions = parser.add_subparsers(dest="packages_action", required=True)
    check = actions.add_parser("check", help="Say of each package: fine, look first, stop or not checked, and why.")
    check.add_argument("names", nargs="*", metavar="NAME", help="react, react@^19, requests==2.31, npm:chalk or pypi:rich")
    check.add_argument("--changed", action="store_true", help="Check every package that the lockfiles and manifests gained since --base.")
    check.add_argument("--base", help="Commit or branch to compare with; the one this branch left by default.")
    outdated = actions.add_parser("outdated", help="List what to fix first, what can move together, and what needs a step of its own.")
    outdated.add_argument("names", nargs="*", metavar="NAME", help="Only these packages.")
    outdated.add_argument("--catalog", metavar="FILE", help="Also write the versions of these packages, dated, for `workflow dependencies --catalog`.")
    upgrade = actions.add_parser("upgrade", help="Plan the steps from the version in use to a newer one, with what each needs and what the project uses.")
    upgrade.add_argument("name", metavar="NAME", help="next, npm:next or pypi:django")
    upgrade.add_argument("--to", metavar="VERSION", help="15.5.29, 15 or a range; the newest good version by default.")
    for command in (check, outdated, upgrade):
        command.add_argument("--target-dir", default=".")
        command.add_argument("--ecosystem", choices=("npm", "pypi"), help="Registry of names without a prefix, where the project has both.")
        command.add_argument("--public", action="store_true", help="The user said that these names are public: look them up beside a private registry too.")
        command.add_argument("--fresh", action="store_true", help="Ask again instead of using answers that are less than six hours old.")
        command.set_defaults(func=invoke_command, handler=("packages.package_commands", "run"))
