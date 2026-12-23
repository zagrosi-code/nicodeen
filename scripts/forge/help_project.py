"""Offer a next step from local files. Never start a workflow, invoke a tool or fetch a board."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from . import (
    capabilities,
    mutation_plan,
    output,
    policy,
    sections,
    state,
    state_first,
    storage,
)

# Match the more specific questions before a broad word like "test" or "change".
TOPICS = {
    "updates": (r"auto(?:matic(?:ally)?)?[- ]?updat\w*|updat\w* nicodeen|nicodeen updates?|launchagent",
                ["auto-update status", "auto-update install", "auto-update check", "auto-update uninstall"],
                "On this Mac, set up nicodeen's daily stable updates for Codex and Claude Code and verify the job."),
    "undo": (r"undo\w*|undid|roll(?:ed|ing)?[- ]?back|revert\w*|recover\w*|restor\w*|lost (?:\w+ ){0,2}(?:files?|work|changes?|edits?)|"
             r"deleted (?:\w+ ){0,2}files?|take (?:\w+ ){0,3}back",
             ["undo show", "undo restore", "undo list", "undo find", "undo save"],
             "Undo your last turn: show me what would change first, then put the files back."),
    "guardrails": (r"guard\w*|protect\w*|safety|safe|secrets?|dangerous|destructive|hooks?|force[- ]?push\w*|rm -rf|"
                   r"(?:block|stop|prevent) (?:\w+ ){0,4}(?:from|delet\w*|push\w*|read\w*|command\w*)|before (?:you|it|the agent) (?:stops?|finish\w*)",
                   ["hooks install", "hooks self-test", "hooks uninstall"],
                   "Block risky commands in this project, and don't say you are done until its tests pass."),
    "resume": (r"resume|continue|next step|left off|progress|existing plan", ["status", "next-section"],
               "Show me where I left off and which check comes next."),
    "routing": (r"models?|delegat\w*|routing|providers?|tokens?|cost", ["route-model", "provider-status"],
                "Show which models you would choose for a quick lookup and a risky review, without sending anything."),
    "team": (r"inbox|team\w*|reserv\w*|handoffs?|acknowledg\w*", ["team status", "team inbox"],
             "Show my pending requests and current reservations. Leave messages and ownership unchanged."),
    "delivery": (r"deliver\w*|merge\w*|rehears\w*|ci|deploy\w*|approvals?", ["delivery sync", "delivery rehearse"],
                 "Explain how to check CI on the landing commit and rehearse two proposed changes together."),
    "performance": (r"query|queries|network|budget|performance|latency|benchmarks?", ["performance"],
                    "Compare query and network counts for the same 100 rows before and after this change."),
    "impact": (r"callers?|imports?|consumers?|impact|re-exports?", ["impact"],
               "Find the callers and tests that depend on this export before I change it."),
    "review": (r"reviews?|diff|pull request|pr", ["review-diff", "impact"],
               "Review this diff read-only. Trace callers and show evidence and missing checks for each finding."),
    "debug": (r"debug\w*|bug|crash\w*|fail\w*|broken|regression", ["debug-record"],
              "Reproduce the failing test and explain the cause before proposing a fix."),
    "usertest": (r"user[- ]?test\w*|dogfood\w*|qa", [],
                 "Try the main user journey in a disposable project and report failures without fixing them."),
    "design": (r"redesign\w*|design\w*(?! (?:\w+ ){0,3}(?:schemas?|databases?|tables?|apis?|endpoints?|protocols?|modules?|class(?:es)?|services?|architecture|queues?|algorithms?)\b)|ui|ux|landing pages?|websites?|web pages?|look and feel|typograph\w*|responsive|dashboards?",
               ["design pictures", "design prepare", "design type", "design look", "design film", "design check"],
               "Design and build this page: tell its story as people scroll, take its pictures and prove it at every width."),
    "verify": (r"checks?|verify|verification|tests?|testing|coverage|mutat\w*|vitest|stryker", ["mutation-plan", "mutation-gate"],
               "Check this change with the project tests and show which changed lines still lack mutation evidence."),
    "cleanup": (r"clean[ -]?up|refactor\w*|simplif\w*|dedup\w*", [],
                "Find one worthwhile simplification and the checks that would protect current callers."),
    "project": (r"decompos\w*|multiple projects|split.+brief", ["project-setup"],
                "Split this brief into independent projects and show which ones can start now."),
    "plan": (r"plans?|specs?|design\w*|brief", ["workflow-options", "plan-setup"],
             "Turn this brief into a lean plan with tests, ownership and compatibility checks. Stop after planning."),
    "build": (r"build|implement\w*|feature|start|create", ["workflow-options"],
              "Plan and implement the change described in my brief. Run the checks and stop before publication."),
    "browse": ("", ["commands", "workflow-options", "capability-inventory"],
               "Show me how to start a small change here and which checks I would need."),
}
SOURCE_TOPICS = {"browse", "verify", "plan", "build"}
PLAN_ROOTS = ("planning", ".planning", "plans", "docs/development", "docs/plans", *(f"{d}/plans" for d in policy.STATE_DIRS))
PLAN_MARKERS = ("sections/index.md", "zagrosi_plan_config.json", "deep_plan_config.json", "implementation/debug.json")
MAX_PLANS = 8


def _plan_paths(target: Path, warnings: list[str]):
    """Common private and shared locations, without recursively inspecting unrelated checkouts."""
    yield target
    for name in PLAN_ROOTS:
        folder = target / name
        try:
            if not storage.looked_up(folder).is_dir() or folder.resolve() != folder:
                continue
            yield folder
            yield from sorted(path for path in folder.iterdir()
                              if not path.is_symlink() and storage.looked_up(path).is_dir())
        except OSError as exc:
            warnings.append(str(exc))


def _hint(plan: Path) -> tuple[str, str | None]:
    """Read saved progress only. A real status check recomputes freshness and admission."""
    for directory in (plan / "sections", plan / "implementation"):
        if directory.is_symlink():
            raise ValueError("Linked plan directory.")
    mode = state_first.record_mode(plan)
    if mode == "direct":
        return "check the Direct record for the next verification or review step", None
    if mode == "state-first":
        rows = state_first.load_status(plan)["sections"]
        ordered = [row["section"] for row in state_first.parse_plan(plan)["sections"]]
        pending = next((name for name in ordered or rows if rows.get(name, {}).get("state") != "done"), None)
        if pending and not policy.SECTION_RE.fullmatch(pending):
            raise ValueError("Unrecognised section name.")
        return ("check the next state-first section" if pending else "check final verification"), pending

    if (plan / "implementation/debug.json").is_file():
        return "inspect the saved debug case and its latest evidence", None
    directory = plan / "sections"
    for path in (directory / "index.md", state.implementation_state_path(plan), *directory.glob("section-*.md")):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("Expected regular plan files.")
    progress = sections.check_section_progress(plan)
    if progress["state"] == "invalid_index":
        return "inspect the invalid sections index before continuing", None
    if progress["state"] != "complete":
        return "finish planning before implementation", progress.get("next_section")
    current = state.load_implementation_state(plan)
    pending = current.get("pending_sections", {})
    completed = set(current.get("completed_sections", {})) - set(pending)
    if section := next((name for name in progress["sections"] if name in pending), None):
        return "check pending completion evidence", section
    ready = sections.ready_sections(progress, sections.dependency_graph(plan, progress), completed)
    if ready:
        return "check admission and resume the next section", ready[0]
    return "check final verification and review", None


def has_plan(folder: Path) -> bool:
    """Whether a folder holds a plan, by its files alone: reading its status may run Git and hash the source tree. Any
    record this user can read tells; where none does, a record the system refuses raises its error."""
    if any(os.path.isfile(folder / name) for name in PLAN_MARKERS) or state_first.record_mode(folder):
        return True
    for name in PLAN_MARKERS:
        storage.looked_up(folder / name)
    return False


def _plans(target: Path, selected: str | None) -> tuple[list[dict], list[str]]:
    plans, warnings = [], []
    for plan in [storage.resolve_path(selected)] if selected else _plan_paths(target, warnings):
        try:
            if not has_plan(plan):
                continue
        except (OSError, ValueError) as exc:
            if selected:
                raise
            warnings.append(str(exc))
            continue
        if len(plans) == MAX_PLANS:
            warnings.append(f"Showing {MAX_PLANS} plans. Use --planning-dir to select another.")
            break
        try:
            action, section = _hint(plan)
        except (ValueError, OSError, RecursionError):
            action, section = "inspect unreadable plan records with status before continuing", None
        plans.append({"planning_dir": str(plan), "next_action": action, "next_section": section,
                      "readiness_verified": False, "status_argv": ["status", "--path", str(plan)]})
    if selected and not plans:
        raise ValueError("No saved nicodeen plan found at --planning-dir.")
    return plans, warnings


def _topic(selected: str | None, question: str, plans: list[dict]) -> str:
    if selected is not None:
        if selected not in TOPICS:
            raise ValueError(f"Choose a topic from {', '.join(TOPICS)}.")
        return selected
    for name, (terms, _, _) in TOPICS.items():
        if terms and re.search(rf"\b(?:{terms})\b", question, re.IGNORECASE):
            return name
    return "resume" if plans and not question.strip() else "browse"


def _guidance(topic: str, plans: list[dict], packages: list[dict], tools: dict[str, bool]) -> tuple[str, list[str]]:
    prompt = TOPICS[topic][2]
    needs = []
    if topic == "resume":
        if len(plans) > 1:
            prompt = "Show the saved plans and help me choose which one to resume."
        elif plans:
            plan = plans[0]
            step = plan["next_action"]
            if plan["next_section"]:
                step += f" ({plan['next_section']})"
            prompt = f"Use nicodeen to check status for {plan['planning_dir']!r}, then {step}."
        else:
            needs.append("Choose the saved plan directory with --planning-dir if it is outside the usual locations.")
    if topic in SOURCE_TOPICS:
        for package in packages:
            tool = {"stryker": "Stryker", "builtin": "Python"}.get(package["tool"], package["language"])
            name = "Project root" if package["package"] == "." else package["package"]
            needs.append(f"{name} ({tool}): {package['action']}")
        if topic == "verify" and any(package["runner"] == "vitest" for package in packages):
            prompt = ("Check this change with Vitest and plan Stryker mutation checks. "
                      "Show any missing tools and ask before downloading anything.")
            if any(package["language"] == "python" for package in packages):
                prompt += " Include Python tests and mutations too."
        if not packages:
            needs.append("Identify the test command and affected files. No Python or TypeScript sources detected.")
    if topic in {"review", "impact", "team", "delivery"} and not tools["git"]:
        needs.append("Git is missing from PATH. Local repository checks need Git.")
    if topic == "delivery" and not tools["gh"]:
        needs.append("GitHub CLI is missing from PATH. A remote status refresh requires an authorised connection.")
    if topic == "updates":
        needs.append("See docs/automatic-updates.md. Setup requires macOS, Git, curl and an enabled official "
                     "installation. Only install the per-user 09:00 LaunchAgent on explicit request.")
    if topic == "routing":
        needs.append("Use the host's available models. External packet review needs an approved provider and exact model.")
    if topic == "performance":
        needs.append("Choose a repeatable workload, equivalent expected results and explicit limits on operation counts.")
    return prompt, needs


def _text(result: dict) -> list[str]:
    lines = [f"nicodeen help · {result['topic']}", result["prompt"]]
    lines.extend(f"  {name} · {example}" for name, example in result.get("examples", {}).items())
    if result["commands"]:
        lines.append(f"Related helpers: {', '.join(result['commands'])}")
    lines.extend(result["prerequisites"])
    for plan in result["plans"]:
        section = f" ({plan['next_section']})" if plan["next_section"] else ""
        lines.append(f"Saved {plan['planning_dir']!r} · {plan['next_action']}{section}. Verify with status.")
    lines.extend(result["warnings"])
    lines.extend([f"Topics: {', '.join(result['topics'])}", result["follow_up"]])
    return output.printable_lines(lines)


def run(args) -> int:
    try:
        target = storage.resolve_path(args.target_dir)
        if not target.is_dir():
            raise ValueError("Choose a project directory with --target-dir.")
        plans, warnings = _plans(target, args.plan_path)
        topic = _topic(args.topic, args.question, plans)
        tools = {key: row["available"] for key, row in
                 capabilities.local_tool_status(["git", "node", "npm", "uv", *policy.LOCAL_TOOL_NAMES]).items()}
        packages = []
        if topic in SOURCE_TOPICS:
            packages = [{key: value for key, value in row.items() if key != "files"}
                        for row in mutation_plan.inspect_project(
                            target, closed=lambda error: warnings.append(str(error)))["packages"]]
        prompt, needs = _guidance(topic, plans, packages, tools)
        advice = capabilities.workflow_advice(args.question)
        result: dict[str, Any] = {
            "success": True, "topic": topic, "topics": list(TOPICS), "skills": list(policy.SKILLS.values()),
            "commands": TOPICS[topic][1], "prompt": prompt, "prerequisites": needs, "tools": tools,
            "packages": packages, "plans": plans,
            "warnings": list(dict.fromkeys(warnings)),  # Both listings may name one closed folder.
            "depth": advice["depth"]["recommended"],
            "follow_up": ("Which saved plan should we look at?" if len(plans) > 1 else
                          "Which prerequisites or example would you like to explore?"),
        }
        if topic == "browse":
            result["examples"] = {name: example for name, (_, _, example) in TOPICS.items() if name != "browse"}
        return output.print_json(result, text=_text)
    except (OSError, ValueError, RecursionError) as exc:
        return output.print_json({"success": False, "error": str(exc)}, 1)
