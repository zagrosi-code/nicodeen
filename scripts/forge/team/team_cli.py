"""The `team` commands and their options, the same for Codex and Claude Code."""
from __future__ import annotations

from pathlib import Path

from ..core import policy


def add_team_commands(sub, invoke_command):
    parser = sub.add_parser("team", help="Coordinate work with engineers using the same Git repository.")
    actions = parser.add_subparsers(dest="team_action", required=True)
    descriptions = {
        "request": "Ask a specific task to check a commit or section.",
        "inbox": "Show outstanding requests and sent results.",
        "ack": "Accept one addressed request.",
        "result": "Return one result for an accepted request.",
        "init": "Create a shared work board and discovery file.",
        "join": "Opt this clone into an existing board.",
        "status": "Read active tasks and visibility freshness.",
        "prepare": "Prepare a committed shared plan in a private execution workspace.",
        "start": "Announce work and atomically reserve its paths.",
        "update": "Refresh your task, scope or handoff note.",
        "check": "Check current ownership before work.",
        "finish": "Release your task and preserve its delivery note.",
        "recover": "Take an explicitly agreed handoff at an observed revision.",
        "retry": "Reconcile or retry the exact pending publication.",
        "leave": "Disconnect local participation; preserve remote history.",
        "migrate": "Move a Forge-era board to the current ref in one atomic push; teammates then need nicodeen.",
    }
    for action, help_text in descriptions.items():
        command = actions.add_parser(action, help=help_text)
        command.add_argument("--target-dir", default=".")
        command.set_defaults(handler=("team.team_cli", "run"))
        command.set_defaults(func=invoke_command)
        if action in {"init", "join"}:
            command.add_argument("--remote", default="origin")
            command.add_argument("--name", required=True)
        if action == "status":
            command.add_argument("--offline", action="store_true")
        if action == "leave":
            command.add_argument("--abandon", action="store_true", help="Forget local participation without releasing remote claims.")
        if action == "request":
            command.add_argument("--to", required=True, help="Recipient session ID.")
            command.add_argument("--to-generation", required=True, help="Recipient generation from team status.")
            command.add_argument("--key", required=True, help="Stable request key for retries.")
            link = command.add_mutually_exclusive_group(required=True)
            link.add_argument("--commit")
            link.add_argument("--section")
            command.add_argument("--enable-inbox", action="store_true")
            command.add_argument("--expect", help="Reviewed board revision for the first request.")
        if action in {"request", "result"}:
            command.add_argument("--text", required=True)
        if action in {"ack", "result"}:
            command.add_argument("--request", required=True)
        if action in {"update", "check", "finish", "recover", "inbox", "request", "ack", "result"}:
            command.add_argument("--session", required=True)
            command.add_argument("--generation", required=action != "recover")
        if action in {"start", "update", "check"}:
            command.add_argument("--path", action="append")
            command.add_argument("--planning-dir")
            selection = command.add_mutually_exclusive_group()
            selection.add_argument("--section")
            selection.add_argument("--sections", nargs="+", help="Reserve the union of these sections.")
        if action == "prepare":
            command.add_argument("--planning-dir", required=True)
        if action == "start":
            command.add_argument("--task", required=True)
        if action in {"start", "update"}:
            command.add_argument("--upgrade-protocol", action="store_true",
                                 help="Publish protocol v2; all participants need a compatible nicodeen client.")
            command.add_argument("--expect", help="Exact v1 board revision reviewed for this protocol upgrade.")
        if action in {"start", "update", "recover"}:
            command.add_argument("--host", choices=["codex", "claude", "other"], default=None)
        if action == "update":
            command.add_argument("--state", choices=["planning", "working", "blocked", "review", "handoff"])
        if action in {"update", "finish"}:
            command.add_argument("--note", required=action == "finish")
        if action == "migrate":
            command.add_argument("--expect", required=True, help="Exact Forge-era board revision reviewed for this move.")
        if action == "recover":
            command.add_argument("--expect", required=True, help="Exact board revision reviewed for this handoff.")
            command.add_argument("--reason", required=True)


def _dispatch(args):
    from ..core import storage
    from . import team, team_plans, team_workflow
    from .team_state import TeamError
    from .team_workflow import _binding_scope, _check_dependencies, _declared_dependencies, _plan_scope

    try:
        args.target_dir = storage.resolve_path(args.target_dir)
        solo = args.team_action == "status" and not team._team_hint(args.target_dir)
    except OSError as exc:
        raise TeamError("team-repository", str(exc)) from exc
    if getattr(args, "planning_dir", None):
        args.planning_dir = team_plans.locate(args.planning_dir)
    action = args.team_action
    if action == "prepare":
        return team_plans.prepare(args.planning_dir, args.target_dir)
    if solo:
        return team.roster(None)
    with team.workspace(args.target_dir) as context:
        if action in {"init", "join"}:
            return team.onboard(context, action, args.remote, args.name)
        if action == "leave":
            return team.leave(context, abandon=args.abandon)
        observed = team._observe(context, offline=getattr(args, "offline", False))
        if action == "status":
            return team.roster(observed)
        if observed is None:
            raise TeamError("team-not-configured", "Initialize or join a team board before publishing work.")
        if context.get("reconciled") and action in {"start", "update", "finish", "recover", "retry", "migrate", "request", "ack", "result"}:
            return {**team._result(context, context["reconciled"]), "recovered_operation": True,
                    "next_action": "Previous publication confirmed. Review its result before starting another operation."}
        if action == "inbox":
            team._owned(context, args.session, args.generation, check_checkout=True)
            return {"inbox": [], "outbox": [], **team.roster(context, session_id=args.session)}
        if action in {"request", "ack", "result"}:
            return team.mutate(context, action, identity=args.session, generation=args.generation, inbox=args)
        if action == "retry":
            return team.retry(context)
        if action == "migrate":
            return team.migrate(context, args.expect)
        paths, binding = getattr(args, "path", None), None
        plan_fields, contracts = {}, {}
        selected = getattr(args, "section", None)
        if getattr(args, "sections", None):
            selected = team_workflow.group_selection(args.sections)
        if selected and not args.planning_dir:
            raise TeamError("team-invalid-plan", "A section selector requires --planning-dir.")
        if getattr(args, "planning_dir", None):
            prepared = team_plans.validate(Path(args.planning_dir), Path(args.target_dir))
            binding, declared = _plan_scope(Path(args.planning_dir), Path(args.target_dir), context["repo"].root,
                                            selected, prepared=prepared, contracts=contracts)
            paths = sorted(set((paths or []) + declared))
            plan_fields["plan"] = {**prepared, "section": team_workflow.board_section(selected)} if prepared is not None else None
        if action == "check":
            result = team.check(context, args.session, generation=args.generation, paths=paths or [])
            if plan_fields.get("plan") is not None:
                current, expected = result["session"].get("plan"), plan_fields["plan"]
                if current not in (expected, {**expected, "section": None}):
                    raise TeamError("team-plan-binding", "Bind this prepared plan revision before continuing.")
            if contracts:
                planning, target = Path(args.planning_dir), Path(args.target_dir)
                actor = (args.session, args.generation)
                bindings = context["checkout"].get("bindings", {})
                bound, bound_section = _binding_scope(planning, target, selected, bindings, actor=actor)
                grouped = any("sections" in value and (value["session_id"], value["generation"]) == actor
                              for value in bindings.values())
                if bound is None and (grouped or isinstance(selected, list)):
                    raise TeamError("team-plan-binding", "The requested sections are outside the bound group.")
            if contracts and result["protocol_version"] in (2, 4):
                from ..implement import actions

                if selected is not None and selected != bound_section:
                    _plan_scope(planning, target, context["repo"].root, bound_section,
                                prepared=prepared, contracts=contracts)
                try:
                    _check_dependencies(result["session"],
                                        _declared_dependencies(contracts, target, context["repo"].root))
                except TeamError as exc:
                    selection = team_workflow.selector_args(bound_section)
                    command = actions.command("team", "update", "--target-dir", str(target),
                                              "--session", args.session, "--generation", args.generation,
                                              "--planning-dir", str(planning), *selection)
                    raise TeamError(exc.code, str(exc), **exc.details,
                                    commands={"team_update": command}) from exc
            return result
        if contracts:
            snapshot = context["snapshot"]
            upgrading = (getattr(args, "upgrade_protocol", False) and snapshot.board["version"] == 1
                         and getattr(args, "expect", None) == snapshot.revision)
            if snapshot.board["version"] in (2, 4) or upgrading:
                plan_fields["dependencies"] = _declared_dependencies(
                    contracts, Path(args.target_dir), context["repo"].root)
        fields = {key: getattr(args, key) for key in ("generation", "task", "host", "state", "note", "expect", "reason", "upgrade_protocol")
                  if hasattr(args, key)}
        if isinstance(selected, list):
            plan_fields["binding_sections"] = selected
        return team.mutate(context, action, identity=getattr(args, "session", None), paths=paths,
                           binding=binding, **plan_fields, **fields)


def run(args):
    from ..core import output, readable_run, session
    from .team_state import TeamError

    try:
        result = _dispatch(args)
    except TeamError as exc:
        result = {"success": False, "clearance": False, "status": "unavailable",
                  "error_code": exc.code, "error": str(exc), **exc.details}
    except (OSError, ValueError) as exc:
        cause = f": {exc}" if isinstance(exc, OSError) else ""  # Another error may quote shared text, which is untrusted.
        result = {"success": False, "clearance": False, "status": "unavailable", "error_code": "team-local-error",
                  "error": f"The local team operation failed{cause}; preserve its state and inspect repository access.",
                  "failure_type": type(exc).__name__}
    if args.team_action == "status":
        from ..hooks.hook_install import reinstall_notice

        if notice := reinstall_notice(args.target_dir):
            result["hooks_notice"] = notice
    if (session._CLI_CONTEXT.get() or {}).get("pretty"):
        lines = [f"{policy.PRODUCT} team: {result.get('status', 'unknown')}"]
        for key, label in (("revision", "Board revision"), ("planning_dir", "Planning directory"),
                           ("sections_dir", "Sections directory")):
            if result.get(key):
                lines.append(f"{label}: {result[key]}")
        for row in result.get("sessions", []):
            scope = ", ".join(row["paths"]) or "no paths reserved"
            lines.append(f"{row['name']} · {row['id']} · {row['host']} · {row['state']}: {row['task']} [{scope}]"
                         + (" — stale; reservation retained" if row["stale"] else ""))
            lines.append(f"  Generation: {row['generation']}")
            if plan := row.get("plan"):
                lines.append(f"  Plan: {plan['path']} · {plan['digest'][:12]} · {plan['section'] or 'whole plan'}")
        for box in ("inbox", "outbox"):
            for item in result.get(box, ()):
                link = item["commit"] or item["section"]
                lines.append(f"{box} {item['id']} · {item['state']} · {link} · {item['author']} → "
                             f"{item['accepted_by'] or item['recipient']}: {item['text']}")
                if item["result"]:
                    lines.append(f"  Result: {item['result']}")
        lines.extend(readable_run.format_dependency_awareness(result))
        lines.extend(readable_run.format_actions(result))
        lines.extend(result[key] for key in ("note", "hooks_notice") if result.get(key))
        lines.append("Editing clearance: " + ("current reservation checked" if result.get("clearance") else "not established"))
        output.print_pretty("\n".join(lines))
        return 0 if result["success"] else 1
    return output.print_json(result, 0 if result["success"] else 1)
