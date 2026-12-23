"""The `parallel` commands: build one plan with several agents at once, and check what each of them claims."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from . import models as _models
from . import output as _output
from . import parallel_choice as _choice
from . import policy as _policy
from . import storage as _storage
from .command_args import command


def _count(value: str) -> int:
    if not value.isdigit() or not 0 < int(value) < 100:
        raise argparse.ArgumentTypeError("give a number of workers from 1 to 99")
    return int(value)


def _add(actions, name: str, run: str, text: str, invoke_command) -> argparse.ArgumentParser:
    parser = actions.add_parser(name, help=text, description=text)
    parser.set_defaults(func=invoke_command, handler=("parallel", run))
    return parser


def _add_plan(parser: argparse.ArgumentParser) -> None:
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--planning-dir", help="The admitted plan.")
    which.add_argument("--project-dir", help="A project of several plans instead: its ready units are taken together.")
    parser.add_argument("--target-dir", help="The checkout to build in. Defaults to the one the plan was set up for.")


def _add_choice(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--workers", type=_count, help="How many at once. Defaults to as many as pay.")
    parser.add_argument("--share", action="append", default=[], metavar="PATH",
                        help="Let sections that would both write this file go on at once, and settle it when they are merged; repeat for more.")
    parser.add_argument("--apart", action="append", default=[], metavar="PATH",
                        help="Never let two sections that would write this file go on at once; repeat for more.")


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("parallel", help=_policy.COMMAND_SUMMARIES.get("parallel"))
    actions = parser.add_subparsers(dest="parallel_action", required=True)
    say = "Say which sections can be built at the same time, what the others wait for, and whether it pays."
    for where, name in ((actions, "plan"), (sub, "parallel-plan")):
        plan = _add(where, name, "plan", _policy.COMMAND_SUMMARIES.get(name, say), invoke_command)
        plan.description = say
        _add_plan(plan)
        _add_choice(plan)


def _plans(args: argparse.Namespace) -> tuple[list[_choice.Plan], dict[str, str]]:
    target = Path(args.target_dir) if args.target_dir else None
    if args.project_dir:
        return _choice.units(_storage.resolve_path(args.project_dir), target)
    return [_choice.read(_storage.resolve_path(args.planning_dir), target)], {}


def plan(args: argparse.Namespace) -> int:
    where = {"project_dir": str(_storage.resolve_path(args.project_dir))} if args.project_dir else {"planning_dir": str(_storage.resolve_path(args.planning_dir))}
    try:
        plans, others = _plans(args)
        work = _choice.OpenWork(plans, share=args.share, apart=args.apart)
    except _choice.ChoiceError as exc:
        return _output.print_json(exc.payload, 1)
    except _models.PlanningDepthError:
        raise
    except (OSError, ValueError) as exc:
        return _output.print_json({"success": False, **where, "error": str(exc)}, 1)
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
        "pays": pay._asdict(), **({"other_units": others} if others else {}),
    }
    if pay.worth and report["success"]:
        flags = [("--project-dir", args.project_dir) if args.project_dir else ("--planning-dir", args.planning_dir), ("--workers", str(workers)),
                 *(("--share", path) for path in args.share), *(("--apart", path) for path in args.apart)]
        report["next_command"] = _output.shell_command(command("parallel", "run", *(part for flag in flags for part in flag)))
    return _output.print_json(report, 0 if report["success"] else 1, text=_plan_text)


def _wait_text(item: dict[str, Any]) -> str:
    if item["for"]:
        return f"after {_choice.listed(item['for'])}" + ("" if item["why"] == _choice.BUILDS_ON else f": {item['why']}")
    return item["why"]


def _plan_text(report: dict[str, Any]) -> list[str]:
    if "error" in report:
        return [report["error"]]
    lines = []
    if report["now"]:
        lines += [f"Can start now ({len(report['now'])} of {_output.plural(report['workers'], 'worker')}):", *(f"  {name}" for name in report["now"])]
    if report["waiting"]:
        lines += ["Wait:", *(f"  {item['section']}: {_wait_text(item)}" for item in report["waiting"])]
    lines += [f"  {unit}: {why}" for unit, why in report.get("other_units", {}).items()]
    meet: dict[str, list[str]] = {}
    for item in report["collisions"]:
        if not item["apart"]:
            meet[item["path"]] = list(dict.fromkeys([*meet.get(item["path"], []), *item["sections"]]))
    if meet:
        most = sorted(meet.items(), key=lambda item: -len(item[1]))
        lines += ["Will meet in files that no section names, where each adds its own lines and the merge settles them:",
                  *(f"  {path}: {_choice.listed(names) if len(names) < 4 else f'{len(names)} sections'}" for path, names in most[:5]),
                  *([f"  and {_output.plural(len(most) - 5, 'more file')}"] if len(most) > 5 else [])]
    pay = report["pays"]
    lines.append(f"Worth it: {pay['why']}." if pay["worth"] else f"Not worth it: {pay['why']}.")
    if "next_command" in report:
        lines.append(f"Start with: {report['next_command']}")
    return lines
