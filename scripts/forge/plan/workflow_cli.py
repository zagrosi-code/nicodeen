"""Evidence for selecting, coordinating and evaluating the next change."""
from importlib import import_module
from pathlib import Path
from subprocess import SubprocessError
import sys


def local_path(raw):
    """Allow the system temporary directory on macOS without accepting user-created links."""
    from ..core import storage

    path = storage.absolute_path_no_follow(raw)
    if sys.platform == "darwin" and path.is_relative_to("/tmp") and Path("/tmp").resolve() == Path("/private/tmp"):
        return Path("/private/tmp") / path.relative_to("/tmp")
    return path


def add_commands(sub, invoke_command):
    commands = sub.add_parser("workflow", help="Forecast a change, coordinate worktrees and test outcomes.")
    actions = commands.add_subparsers(dest="action", required=True)

    def command(name, help_text, module, handler):
        item = actions.add_parser(name, help=help_text)
        item.add_argument("--target-dir", default=".")
        item.set_defaults(func=invoke_command, handler=("plan.workflow_cli", "run"), operation=(module, handler))
        return item

    brief = command("brief", "Forecast callers, conventions, risks and the cheapest suitable route.", "plan.workflow_brief", "brief")
    brief.add_argument("--base", help="Accepted branch to learn from, by default the main branch.")
    brief.add_argument("--high-risk", action="store_true", help="Escalate even when static analysis sees no risk.")
    checkpoint = command("checkpoint", "Share progress locally with other worktrees.", "project.workflow_history", "checkpoint")
    checkpoint.add_argument("--owner", required=True)
    checkpoint.add_argument("--progress", required=True)
    checkpoint.add_argument("--decision", default="")
    checkpoint.add_argument("--check", action="append", default=[], help="Reported check name, never a verification receipt.")
    record = command("record", "Record a reviewed case, correction or deliberate rule adoption.", "project.workflow_history", "record")
    record.add_argument("kind", choices=("correction", "clean", "adopt", "rework", "accepted"))
    record.add_argument("--rule", default="")
    record.add_argument("--case", required=True, help="Stable case ID. Repeating one case earns no extra evidence.")
    record.add_argument("--source", choices=("user", "reviewer"), required=True)
    for item in (brief, checkpoint, record):
        item.add_argument("--file", dest="workflow_files", action="append", required=True, help="Repository-relative path. Repeat for each affected file.")

    deps = command("dependencies", "Compare workspace dependencies to a dated stable catalog.", "plan.dependency_advice", "compare")
    deps.add_argument("--catalog", required=True)
    checks = command("checks", "Run trusted independent probes, then the full integration command.", "checks.workflow_checks", "run")
    checks.set_defaults(handler=("checks.workflow_checks", "run"))
    checks.add_argument("--plan", required=True, help="Trusted check plan, outside the repository.")
    checks.add_argument("--jobs", type=int, default=2, help="Checks that run at the same time, 1 to 8 (default 2).")
    checks.add_argument("--timeout", type=float, default=300, help="Seconds for each command, the integration command too (default 300).")
    trial = command("trial", "Freeze, measure and compare a blinded maintenance task.", "delivery.maintenance", "trial")
    trial.add_argument("stage", choices=("freeze", "reveal", "measure", "compare", "judge"))
    trial.add_argument("--trial-dir", required=True)
    trial.add_argument("--candidate")
    trial.add_argument("--agent", help="A distinct fresh follow-up editor ID.")
    trial.add_argument("--task")
    trial.add_argument("--preference", choices=("A", "B", "tie"))
    trial.add_argument("--timeout", type=float, default=300)
    trial.add_argument("--command", dest="trial_command", help="Trusted check argv as a JSON array.")


def run(args):
    from ..core import output
    from ..changes import provenance

    module, handler = args.operation
    try:
        root = provenance.repo_root(Path(args.target_dir))
        result = getattr(import_module(f"..{module}", __package__), handler)(root, args)
        return output.print_json({"success": True, **result}, 0 if result.get("success", True) else 1)
    except (ValueError, OSError, SubprocessError, RecursionError) as exc:
        return output.print_json({"success": False, "error": str(exc)}, 1)
