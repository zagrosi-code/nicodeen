"""The `parallel` commands: build one plan with several agents at once, and check what each of them claims."""

from __future__ import annotations

import argparse
from importlib import import_module
from pathlib import PurePosixPath
from typing import Any

from ..checks import red_runs as _red_runs
from ..core import models as _models
from ..core import output as _output
from ..core import policy as _policy
from ..core import storage as _storage
from ..core.command_args import command
from . import parallel_choice as _choice
from . import parallel_hosts as _hosts

HOLDS = "What a worker says is held against its files and its recorded runs."


def _count(value: str) -> int:
    if not value.isdigit() or not 0 < int(value) < 100:
        raise argparse.ArgumentTypeError("give a number from 1 to 99")
    return int(value)


def _minutes(value: str) -> float:
    try:
        if 0 <= (minutes := float(value)) <= 1440:
            return minutes
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("give minutes, up to 1440")


def _path(value: str) -> str:
    """A file or folder as a plan names it."""
    return PurePosixPath(value.replace("\\", "/")).as_posix()


def _add(actions, name: str, act: tuple[str, str], text: str, invoke_command) -> argparse.ArgumentParser:
    parser = actions.add_parser(name, help=text, description=text)
    parser.set_defaults(func=invoke_command, handler=("parallel.parallel", "act"), act=act)
    return parser


def _add_plan(parser: argparse.ArgumentParser) -> None:
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--planning-dir", help="The admitted plan.")
    which.add_argument("--project-dir", help="A project of several plans instead: its ready units are taken together.")
    parser.add_argument("--target-dir", help="The checkout to build in. Defaults to the one the plan was set up for.")


def _add_choice(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--workers", type=_count, help="How many at once. Defaults to as many as pay.")
    parser.add_argument("--share", action="append", type=_path, default=[], metavar="PATH",
                        help="Let sections that would both write this file or folder go on at once, and settle it when they are merged; repeat for more.")
    parser.add_argument("--apart", action="append", type=_path, default=[], metavar="PATH",
                        help="Never let two sections that would write this file or folder go on at once; repeat for more.")


def _add_host(parser: argparse.ArgumentParser, who: str = "Which agent builds; repeat to let several take turns. Defaults to this one.") -> None:
    parser.add_argument("--host", action="append", choices=_hosts.HOSTS, help=who)
    parser.add_argument("--model", action="append", metavar="[HOST=]MODEL", help="The model that builds; with several hosts, one for each, as codex=NAME.")
    parser.add_argument("--minutes", type=_minutes, help="How long one attempt at a section may take. Defaults to 90.")
    parser.add_argument("more", nargs=argparse.REMAINDER, help="Options for the host itself, after --.")


def _add_hand_out(parser: argparse.ArgumentParser) -> None:
    _add_choice(parser)
    parser.add_argument("--setup", action="append", metavar="COMMAND",
                        help="What makes a new worktree able to run the checks. Defaults to the installs that this checkout has; repeat for more.")
    parser.add_argument("--worktrees", metavar="DIR", help="Where the worktrees go. Defaults to a folder beside this checkout.")
    parser.add_argument("--timeout", type=float, help="Seconds before a check on the merged result stops (default 540).")
    _add_host(parser)


def _add_section(parser: argparse.ArgumentParser, text: str, *, required: bool = False) -> None:
    parser.add_argument("--section", required=required, help=text)


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("parallel", help=_policy.COMMAND_SUMMARIES.get("parallel"))
    actions = parser.add_subparsers(dest="parallel_action", required=True)

    def add(name: str, module: str, text: str) -> argparse.ArgumentParser:
        found = _add(actions, name, (module, name), text, invoke_command)
        _add_plan(found)
        return found

    say = "Say which sections can be built at the same time, what the others wait for, and whether it pays."
    old = sub.add_parser("parallel-plan", help=_policy.COMMAND_SUMMARIES.get("parallel-plan", say), description=say)
    old.set_defaults(func=invoke_command, handler=("parallel.parallel", "act"), act=("parallel", "plan"))
    _add_plan(old)
    for found in (add("plan", "parallel", say), old):
        _add_choice(found)

    found = add("run", "parallel_run", "Build with several agents at once until everything is in or somebody has to decide.")
    found.add_argument("--wait", type=_minutes, metavar="MINUTES", help="Answer once this time is over, after the step at hand. The agents go on, and so does the same command.")
    found.add_argument("--tries", type=_count, help="How often a worker goes on by itself before somebody has to look. Defaults to 2.")
    _add_hand_out(found)

    found = add("start", "parallel_run", "Hand out what can go on now, and print the exact line that starts each worker.")
    found.add_argument("--launch", action="store_true", help="Start the workers too, headless.")
    _add_hand_out(found)

    found = add("status", "parallel_view", "Show what runs, what waits on what, what came in and what it took.")
    found.add_argument("--ahead", action="store_true", help="Rehearse the merges to come, and name the clashes.")

    found = add("check", "parallel_claims", HOLDS)
    _add_section(found, "Check this one alone.")
    found.add_argument("--accept", action="append", metavar="ID", help="Settle this mismatch, because it is meant; repeat for more.")
    found.add_argument("--reason", help="Why it is meant.")

    found = add("merge", "parallel_run", "Bring in each section with nothing open: merge it, check the result and record it.")
    _add_section(found, "Bring in this one alone.")
    found.add_argument("--review-status", choices=("pass", "fixed"), help="How the review of its change ended, where the depth of the plan asks for one.")
    found.add_argument("--review-artifact", action="append", default=[], metavar="PATH")
    found.add_argument("--review-model", action="append", default=[], metavar="MODEL")
    found.add_argument("--red-waiver", nargs=2, metavar=("KIND", "REASON"), help=f"When no check can fail first: {_red_runs.WAIVER_HELP}.")
    found.add_argument("--timeout", type=float, help="Seconds before a check on the merged result stops (default 540).")

    found = add("resume", "parallel_run", "Go on with a section: answer its question, send it back, or give it to another agent.")
    _add_section(found, "Which one.", required=True)
    found.add_argument("--say", metavar="TEXT", help="What to tell its agent.")
    found.add_argument("--fresh", action="store_true", help="Start a new conversation. What was built stays.")
    found.add_argument("--launch", action="store_true", help="Start it headless, although somebody else started it before.")
    _add_host(found, "Which agent goes on with it. Defaults to the one that had it.")

    found = add("stop", "parallel_run", "End the agents and keep what they did.")
    _add_section(found, "End this one alone.")
    found.add_argument("--give-up", action="store_true", help="Free the sections too. What only a worktree has stays there, for you to use or to remove.")
    add("clean", "parallel_merge", "Remove the worktrees of sections that are in. Nothing that is nowhere else goes.")

    found = _add(actions, "report", ("parallel_claims", "report"), f"A worker says that it is done or cannot go on. {HOLDS}", invoke_command)
    found.add_argument("--planning-dir", required=True, help="The worker's own copy of the plan.")
    found.add_argument("--status", required=True, choices=("done", "blocked"))
    found.add_argument("--summary", help="What works now, and what was decided on the way.")
    found.add_argument("--file", action="append", default=[], dest="changed", metavar="PATH", help="A file that it changed; repeat for each.")
    found.add_argument("--test", action="append", default=[], dest="ran", metavar="COMMAND", help="A check that it ran; repeat for each.")
    found.add_argument("--message", help="The subject of the commit that takes the change in.")
    found.add_argument("--question", help="What keeps it from going on.")
    found.add_argument("--red-waiver", nargs=2, metavar=("KIND", "REASON"), help=f"When no check can fail first: {_red_runs.WAIVER_HELP}.")

    found = actions.add_parser("supervise")  # Started by the other commands alone, so it has no help.
    found.add_argument("--folder", required=True)
    found.set_defaults(func=invoke_command, handler=("parallel.parallel_worker", "supervise"))


def act(args: argparse.Namespace) -> int:
    """Run a command, and answer with the reason when it cannot do its work."""
    module, name = args.act
    try:
        return getattr(import_module(f".{module}", __package__), name)(args)
    except _choice.ChoiceError as exc:
        return _output.print_json(exc.payload, 1)
    except _models.PlanningDepthError:
        raise
    except (OSError, ValueError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=lambda answer: [answer["error"]])


def plan(args: argparse.Namespace) -> int:
    where = {"project_dir": str(_storage.resolve_path(args.project_dir))} if args.project_dir else {"planning_dir": str(_storage.resolve_path(args.planning_dir))}
    plans, others = _choice.plans(args)
    work = _choice.OpenWork(plans, share=args.share, apart=args.apart)
    pay = work.pays(args.workers)
    workers = args.workers or pay.enough
    now, waits = work.now(workers)
    layers = work.layers()
    stuck = sorted(set(work.tasks) - {name for layer in layers for name in layer})
    carried = {found.name(section): home for found in plans for section, home in found.readiness.get("carried_sections", {}).items()}
    report: dict[str, Any] = {
        "success": not stuck and not work.lost, **where,
        "completed_sections": sorted(found.name(section) for found in plans for section in found.readiness["completed_sections"]),
        **({"carried_sections": carried} if carried else {}),
        "layers": layers, "blocked_or_cyclic": stuck, "unproven_sections": work.ruled, "unknown_dependencies": work.lost,
        "workers": workers, "now": now, "waiting": [{"section": item.section, "for": item.on, "why": item.why} for item in waits],
        "collisions": [{"sections": [item.left, item.right], "path": item.path, "why": item.why, "apart": item.apart} for item in work.collisions],
        "pays": pay._asdict(), **({"other_units": others} if others else {}), **({"notes": notes} if (notes := _choice.unused(work.nobody)) else {}),
    }
    if pay.worth and report["success"]:
        flags = [("--workers", str(workers)), *(("--share", path) for path in args.share), *(("--apart", path) for path in args.apart)]
        report["next_command"] = _output.shell_command(command("parallel", "run", *_choice.named(args), *(part for flag in flags for part in flag)))
    return _output.print_json(report, 0 if report["success"] else 1, text=_plan_text)


def _plan_text(report: dict[str, Any]) -> list[str]:
    lines = []
    if report["now"]:
        lines += [f"Can start now ({len(report['now'])} of {_output.plural(report['workers'], 'worker')}):", *(f"  {name}" for name in report["now"])]
    waits = [*(f"  {item['section']}: {_choice.Wait(item['section'], item['for'], item['why']).text}" for item in report["waiting"]),
             *(f"  {unit}: {why}" for unit, why in report.get("other_units", {}).items())]
    lines += ["Wait:", *waits] if waits else []
    meet: dict[str, list[str]] = {}
    for item in report["collisions"]:
        if not item["apart"]:
            meet[item["path"]] = list(dict.fromkeys([*meet.get(item["path"], []), *item["sections"]]))
    if meet:
        most = sorted(meet.items(), key=lambda item: -len(item[1]))
        lines += ["Will meet in files that no section names, where each adds its own lines and the merge settles them:",
                  *(f"  {path}: {_choice.listed(names) if len(names) < 4 else f'{len(names)} sections'}" for path, names in most[:5]),
                  *([f"  and {_output.plural(len(most) - 5, 'more file')}"] if len(most) > 5 else [])]
    lines += report.get("notes", [])
    pay = report["pays"]
    lines.append(f"Worth it: {pay['why']}." if pay["worth"] else f"Not worth it: {pay['why']}.")
    if "next_command" in report:
        lines.append(f"Start with: {report['next_command']}")
    return lines
