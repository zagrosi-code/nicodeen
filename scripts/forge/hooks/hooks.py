"""Opt-in project hooks for Claude Code and Codex, answered from Forge records and plain rules, never from a model.

Only the optional Stop gate, the finish check and the opt-in guard block. The other hooks allow a read-only helper
command, add context or save the files, and print nothing when there is nothing to add.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from collections import Counter
from collections.abc import Callable, Collection, Generator
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import CLI_PATH
from ..core import command_args as _command_args
from ..core import output as _output
from ..core import policy as _policy
from ..core import storage as _storage
from . import hook_calls as _hook_calls

if TYPE_CHECKING:  # Imported where used, so the context hooks start without it.
    from ..guard import guardrails

_VERSION = "[0-9]+([.][0-9]+){2}"
# Picks the copy an entry runs. One installed from a host's plugin cache holds `*` where the version's folder stood,
# since an update replaces that folder: the newest version holding the helper runs, and one Claude Code marked as
# replaced only without another. Any other path runs as it is.
_PICK = ("root,_,tail=path.rpartition('*');"
         "copies=[(not os.path.exists(root+name+'/.orphaned_at'),[*map(int,name.split('.'))],root+name+tail) "
         "for name in (os.listdir(root) if os.path.isdir(root) else ()) "
         f"if re.fullmatch({_VERSION!r},name) and os.path.isfile(root+name+tail)];"
         "path=max(copies)[2] if copies else path")
# The program in every installed command, which names the only folder it looks in. Entries outlive the version that
# wrote them: later versions must take their arguments and end in `sys.exit`, and a change to this text asks every
# project for a reinstall and, as Codex approves a hook by the hash of its command, a new approval there. A helper that
# is missing, cannot start or, half copied, ends without an exit leaves one line on stderr: the guard then exits 2,
# which both hosts read as a block, and the other hooks 1, since 2 would block a prompt or a stop. It reads stdin to its
# end first, as older Codex versions let a call through when a hook does not. Without `"`, `%`, `!`, `$`, backquotes and
# backslashes, double quotes carry it through every shell and cmd.
LAUNCHER = ("import os,re,runpy,sys;sys.argv=sys.argv[1:];"
            f"sys.excepthook=lambda kind,error,trace:(print('{_policy.PRODUCT}',sys.argv[3],'hook failed:',"
            f"kind.__name__+':',str(error)+'. To fix: the user reinstalls {_policy.PRODUCT} with Python 3.11 or later, "
            "runs hooks install again if it moved, or deletes its hooks from .claude/settings.json or "
            ".codex/hooks.json.',file=sys.stderr,flush=True),sys.stdin and sys.stdin.buffer.read(),"
            "os._exit(1+(sys.argv[3]=='guard')));"
            f"path=sys.argv[0];{_PICK};runpy.run_path(path,run_name=__name__);"
            "raise EOFError(path+' ended without an answer')")
# Hook: the host event, its Claude Code matcher, its Codex matcher (a regular expression), timeout seconds.
HOOKS = {
    "permission": ("PermissionRequest", "Bash", "^Bash$", 30),
    "compact": ("SessionStart", "compact", "^compact$", 30),
    "scope": ("UserPromptSubmit", None, None, 30),
    "stop": ("Stop", None, None, 60),
    "guard": ("PreToolUse", "^(Bash|PowerShell|Read|Grep|Write|Edit|MultiEdit|NotebookEdit)$", "^(Bash|apply_patch)$",
              30),
    "brief": ("PostToolUse", "^(Read|Bash)$", "^(Bash|apply_patch)$", 30),
    "brief-reset": ("SessionStart", "compact", "compact", 30),
    "undo": ("UserPromptSubmit", None, None, 60),
    "undo-command": ("PreToolUse", "^(Bash|PowerShell)$", "^Bash$", 60),
    "check-start": ("UserPromptSubmit", None, None, 30),
    "check": ("Stop", None, None, 600),
}
CORE = ("permission", "compact", "scope")  # The context hooks but the optional Stop gate.
CONTEXT = (*CORE, "stop")  # Answered from a run's records; the others read the project.
BRIEFS = ("brief", "brief-reset")
UNDO = ("undo", "undo-command")
CHECKS = ("check-start", "check")
PROJECT = ("guard", *BRIEFS, *UNDO, *CHECKS)  # Hooks installed with a host and the project they read.
SETTINGS = {"claude": (".claude", "settings.json"), "codex": (".codex", "hooks.json")}
READ_ONLY = (("status",), ("next-section",), ("resume",), ("team", "status"))
ENTRY = re.compile(rf"zagrosi_skills\.py[\"']? hooks run ({'|'.join(map(re.escape, HOOKS))})(?![\w-])")
BRIEF_LIMIT = 4000  # About 1k tokens; both hosts cap injected context at 10,000 characters.
BRIEF_SESSION_LIMIT = 48000  # Characters of rule briefs one session gets by default.
COMMAND_LIMIT = 4096
INPUT_LIMIT = 4 * 1024 * 1024
SELF_TEST_REMOTE = "https://guard-self-test.invalid/nicodeen.git"


class HookError(ValueError):
    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code, self.details = code, details


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("hooks", help=f"Install, test or remove {_policy.PRODUCT}'s opt-in project hooks.")
    actions = parser.add_subparsers(dest="hooks_action", required=True)
    for action, help_text in (("install", f"Merge {_policy.PRODUCT}'s hooks into the project's host settings."),
                              ("uninstall", f"Remove only {_policy.PRODUCT}'s hook entries."),
                              ("self-test", f"Run each installed {_policy.PRODUCT} hook and check its answer.")):
        command = actions.add_parser(action, help=help_text)
        command.add_argument("--host", choices=sorted(SETTINGS), required=True)
        command.add_argument("--target-dir", default=".", help="Project root that holds .claude/ or .codex/.")
        command.set_defaults(func=invoke_command, handler=("hooks.hooks", "run"))
        if action != "self-test":
            command.add_argument("--dry-run", action="store_true", help="Print the file without writing it.")
        if action == "install":
            command.add_argument("--planning-dir", help=f"The {_policy.PRODUCT} run the context hooks read.")
            command.add_argument("--stop-gate", action="store_true",
                                 help="Also block stopping while sections are unrecorded or receipts are stale.")
            command.add_argument("--guardrails", action="store_true",
                                 help="Install the guard, which denies risky tool calls by plain rules.")
            command.add_argument("--rule-briefs", action="store_true",
                                 help="Install rule briefs, which add the rules governing each file read.")
            command.add_argument("--undo", action="store_true",
                                 help="Install undo, which saves the project's files before each prompt and before "
                                      "shell commands that can discard work.")
            command.add_argument("--check", action="append", default=[], metavar="COMMAND",
                                 help="Install the finish check, which runs this command, such as \"npm test\", when the agent "
                                      "stops after changing files, and hands a failure back to it; repeat for more commands.")
            command.add_argument("--brief-session-limit", type=_session_limit,
                                 help=f"Characters of briefs per session and agent, {BRIEF_SESSION_LIMIT} by "
                                      "default; 0 for no limit.")
        elif action == "uninstall":
            command.add_argument("--guardrails", action="store_true", help="Remove the guard.")
            command.add_argument("--rule-briefs", action="store_true", help="Remove the rule briefs.")
            command.add_argument("--undo", action="store_true", help="Remove the undo hooks; saved states stay.")
            command.add_argument("--check", action="store_true", help="Remove the finish check.")
    command = _run_arguments(actions.add_parser("run", help="Answer one host event read from stdin; hosts call this."))
    command.set_defaults(func=invoke_command, handler=("hooks.hooks", "run"))
    command = sub.add_parser("resume", help="Print the resume brief: section, next action, owned files and open rulings.")
    command.add_argument("--planning-dir", required=True)
    command.set_defaults(func=invoke_command, handler=("hooks.hooks", "resume"))


def _session_limit(value: str) -> int:
    if not (value.isascii() and value.isdigit()):
        raise argparse.ArgumentTypeError(f"{value!r} is not a whole number of characters, 0 or more")
    return int(value)


def _run_arguments(command: argparse.ArgumentParser) -> argparse.ArgumentParser:
    command.add_argument("hook", choices=sorted(HOOKS))
    command.add_argument("--planning-dir")
    command.add_argument("--host", choices=sorted(SETTINGS), help="The host the guard or brief answers.")
    command.add_argument("--target-dir", default=".", help="The project the guard or brief reads.")
    command.add_argument("--session-limit", type=_session_limit, default=BRIEF_SESSION_LIMIT,
                         help="Characters of briefs per session and agent; 0 for no limit.")
    command.add_argument("--check", action="append", default=[], help="A command the finish check runs.")
    return command


def run_guard(argv: list[str]) -> int:
    """`hooks run guard ARGV`, parsed on its own. The guard answers every matched tool call, so it skips building
    the other commands' parsers and importing their modules, which would add about a second to each call."""
    return _answer_guard(_run_arguments(argparse.ArgumentParser(prog="hooks run")).parse_args(["guard", *argv]))


def run_brief(argv: list[str]) -> int:
    """`hooks run brief` or `brief-reset` ARGV, parsed on its own as the guard's is. Bad arguments exit 1, which
    both hosts report and go on, where argparse would exit 2."""
    try:
        args = _run_arguments(argparse.ArgumentParser(prog="hooks run")).parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 1
    return _answer_brief(args)


def run_undo(argv: list[str]) -> int:
    """`hooks run undo` or `undo-command` ARGV, parsed on its own as the guard's is."""
    try:
        args = _run_arguments(argparse.ArgumentParser(prog="hooks run")).parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 1
    return _answer_undo(args)


def run_check(argv: list[str]) -> int:
    """`hooks run check` or `check-start` ARGV, parsed on its own as the guard's is."""
    try:
        args = _run_arguments(argparse.ArgumentParser(prog="hooks run")).parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 1
    return _answer_check(args)


def _answer_check(args: argparse.Namespace) -> int:
    from . import finish_check

    return finish_check.run_hook(args, INPUT_LIMIT)


def _answer_undo(args: argparse.Namespace) -> int:
    from ..undo import undo

    return undo.run_hook(args, INPUT_LIMIT)


def _answer_brief(args: argparse.Namespace) -> int:
    from . import rule_briefs

    return rule_briefs.run(args.hook, host=args.host, target=args.target_dir, session_limit=args.session_limit)


def run(args: argparse.Namespace) -> int:
    if args.hooks_action == "run":
        if args.hook in BRIEFS:
            return _answer_brief(args)
        if args.hook in UNDO:
            return _answer_undo(args)
        if args.hook in CHECKS:
            return _answer_check(args)
        return _answer_guard(args) if args.hook == "guard" else _answer_event(args)
    try:
        return {"install": install, "uninstall": uninstall, "self-test": self_test}[args.hooks_action](args)
    except HookError as exc:
        return _output.print_json({"success": False, "error_code": exc.code, "error": str(exc), **exc.details}, 1)
    except (OSError, ValueError) as exc:
        return _output.print_json({"success": False, "error_code": "hooks-failed", "error": str(exc)}, 1)


def resume(args: argparse.Namespace) -> int:
    planning = _storage.absolute_path_no_follow(args.planning_dir)
    try:
        view = run_view(planning)
        answer = {"success": True, **view, "brief": brief_text(view)} if view else _no_brief(planning)
    except (OSError, ValueError) as exc:
        answer = {"success": False, "error_code": "resume-failed", "error": str(exc)}
    return _output.print_json(answer, 0 if answer["success"] else 1)


def _no_brief(planning: Path) -> dict[str, Any]:
    """What `resume` answers where `run_view` finds no brief: for a file in a run, `resume` on the run's folder; else
    the `status` command, named only once it has read the run. Where `status` cannot, its refusal is the answer."""
    from ..plan import gates
    from ..team import team_workflow

    answer = {"success": False, "error_code": "no-resume-brief", "error": f"No resume brief for {planning}."}
    run = _run_folder(planning)
    team_workflow.check_records(run)  # As for a command given the run's folder.
    if run != planning and run_view(run):
        hint, command = "Pass its run's folder.", ["resume", "--planning-dir", str(run)]
    else:
        hint, command = "Read its run with status.", ["status", "--path", str(run)]
        gate = gates.run_internal_gate("status", command)
        if not gate["success"]:
            return answer | gate["payload"]
    return answer | {"error": f"{answer['error']} {hint}",
                     "next_command": _output.shell_command(_command_args.command(*command))}


def _run_folder(path: Path) -> Path:
    """The folder of the run a file lies in, the nearest one, even where its records cannot be read; else the path."""
    from ..implement import status

    for folder in path.parents if path.is_file() else ():
        try:
            if status.detached(str(folder)):
                return folder
            payload = status.status_payload(str(folder), check_fresh=False)
        except (OSError, ValueError):
            return folder
        if payload.get("error_code") != "no-forge-run":
            return Path(payload["planning_dir"])
    return path


# Permission allowlist.

def _interpreters() -> tuple[tuple[str, ...], ...]:
    """The documented prefixes: python3, and on Windows also python or py -3."""
    return (("python3",), ("python",), ("py", "-3")) if os.name == "nt" else (("python3",),)


def _plain(char: str) -> bool:
    return char.isalnum() or char in " \"'/._-:="


def command_words(command: str, *, quoted: bool = False) -> list[str] | None:
    """Split a Bash-tool command as POSIX shells and PowerShell both would, or None when either could read it
    otherwise: any metacharacter, expansion, glob, comment, escape, control character, an unquoted backslash, which
    Git Bash drops on Windows, a quoted first word, which PowerShell reads as a string, an open or doubled quote, or
    text right after the closing quote of a word that starts with one, which PowerShell reads as another word.
    A Windows backslash counts only inside quotes. With `quoted`, a quoted part may hold any letter or digit and
    any printable ASCII both read literally there: all but `$`, `` ` ``, `\\` and `!` between double quotes."""
    if not command or len(command) > COMMAND_LIMIT or "''" in command or '""' in command:
        return None  # PowerShell reads a doubled quote inside quotes as one literal quote.
    if command.lstrip(" ")[:1] in ("'", '"'):
        return None
    if re.search(r"\\(?=[\"'\\]|$)", command):  # Shells disagree about these escapes.
        return None
    words: list[str] = []
    word: list[str] = []
    quote, started, leading, closed = "", False, False, False
    for char in command:
        if closed and char != " ":
            return None
        closed = False
        if quote and char == quote:
            quote, closed = "", leading
        elif quote and (char.isalnum() or " " <= char <= "~" and (quote == "'" or char not in "$`\\!") if quoted
                        else _plain(char) or char == "\\" and os.name == "nt"):
            word.append(char)
        elif quote or not _plain(char):
            return None
        elif char in "\"'":
            quote, leading, started = char, not started, True
        elif char == " ":
            if started:
                words.append("".join(word))
                word, started = [], False
        else:
            word.append(char)
            started = True
    if quote:
        return None
    if started:
        words.append("".join(word))
    return words


def _same_path(word: str, path: Path) -> bool:
    def normal(value: str) -> str:
        return os.path.normcase(os.path.normpath(value))

    return os.path.isabs(word) and normal(word) in {normal(str(path)), normal(str(path.resolve()))}


def _names_helper(word: str, helper: Path) -> bool:
    """Whether a word names this helper or another version's beside it, as a session older than an update still does."""
    copies = copies_folder(helper)
    return _same_path(word, helper) or (copies is not None and copies_folder(Path(word)) == copies)


def allows(command: str, helper: Path = CLI_PATH) -> bool:
    """Whether a command runs this helper with a read-only subcommand, matched word for word."""
    words = command_words(command)
    if not words:
        return False
    for interpreter in _interpreters():
        if tuple(words[:len(interpreter)]) == interpreter:
            rest = words[len(interpreter):]
            return (bool(rest) and _names_helper(rest[0], helper)
                    and any(tuple(rest[1:1 + len(name)]) == name for name in READ_ONLY))
    return False


# Views of the run, from the same records status reads.

def _section_files(planning: Path, section: str) -> list[str]:
    from ..plan import ownership

    path = planning / "sections" / f"{section}.md"
    return ownership.extract_section_owned_paths(_storage.read_text(path)) if path.is_file() else []


def _open_rulings(payload: dict[str, Any]) -> list[str]:
    from ..implement import actions

    review = payload.get("whole_change_review") or {}
    rulings = [f"whole-change {note}" for note in review.get("notes", [])
               if review.get("state") == "fixing" and note.startswith(actions.WHOLE_CHANGE_FINDINGS)]
    resume = payload.get("resume") or {}
    if resume.get("verification_pending"):
        gates = ", ".join(map(str, resume.get("blocking_gates") or [])) or "none named"
        rulings.append(f"{resume.get('section')}: completion pending verification; blocking gates: {gates}")
    debug = payload.get("debug") or {}
    if debug.get("probe_required") or debug.get("state") in {"escalate", "awaiting_user", "damaged"}:
        rulings.append(f"debug case {debug['state']}: {debug.get('next_action')}")
    rulings.extend(f"unproven {_output.unproven_summary(section, entry)}"
                   for section, entry in (payload.get("unproven_sections") or {}).items())
    return rulings


def run_view(planning: Path, *, check_fresh: bool = True) -> dict[str, Any] | None:
    """Section, next action, owned files, open rulings and warnings as status reads them; None without a Forge run.
    `check_fresh=False` skips hashing the source tree for a started section's next action in a section plan, which
    may then read a stale green as fresh; Direct and state-first status still hash the tree for their own checks."""
    from ..implement import status

    if not planning.is_dir() or status.detached(str(planning)):
        return None
    payload = status.status_payload(str(planning), check_fresh=check_fresh)
    mode = payload.get("mode")
    if mode is None and not payload.get("files") and "debug" not in payload:
        return None
    resume = payload.get("resume") or {}
    section, owned = None, []
    if mode == "state-first":
        section = payload.get("next_section")
        owned = next((row.get("owns") or [] for row in payload.get("sections", []) if row.get("section") == section), [])
    elif mode == "direct":
        owned = list((payload.get("scope") or {}).get("files", []))
    else:
        section = resume.get("section") or (payload.get("next_section")
                                             if payload["files"].get("implementation_state") else None)
        owned = _section_files(Path(payload["planning_dir"]), section) if section else []
    return {"planning_dir": payload["planning_dir"], "mode": mode or "plan", "section": section,
            "stage": resume.get("stage"), "next_action": payload["next_action"], "owned_files": owned,
            "open_rulings": _open_rulings(payload), "unproven_sections": payload.get("unproven_sections") or {},
            "warnings": payload.get("warnings") or []}


def _listed(items: list[str], limit: int) -> str:
    return ", ".join(items[:limit]) + (f", +{len(items) - limit} more" if len(items) > limit else "")


def brief_text(view: dict[str, Any]) -> str:
    section = view["section"] or ("Direct change" if view["mode"] == "direct" else "none active")
    stage = f" (stage {view['stage']})" if view["stage"] else ""
    rulings = [ruling if len(ruling) <= 600 else ruling[:597] + "..." for ruling in view["open_rulings"][:5]]
    status = _output.shell_command(_command_args.command("status", "--path", view["planning_dir"]))
    lines = [f"{_policy.PRODUCT} records for {view['planning_dir']} ({view['mode']}):",
             f"- Section: {section}{stage}",
             f"- Next action: {view['next_action']}",
             *(f"- Warning: {warning}" for warning in view["warnings"]),
             f"- Owned files: {_listed(view['owned_files'], 40) or 'none recorded'}",
             f"- Open rulings: {'; '.join(rulings) or 'none recorded'}",
             f"- Full state: {status}"]
    text = "\n".join(lines)
    return text if len(text) <= BRIEF_LIMIT else text[:BRIEF_LIMIT - 3] + "..."


def scope_line(view: dict[str, Any]) -> str | None:
    section = view["section"] or ("Direct change" if view["mode"] == "direct" and view["owned_files"] else None)
    if section is None:
        return None
    owned = _listed(view["owned_files"], 20) or "no files recorded"
    entry = view["unproven_sections"].get(section)
    state = f", {entry.get('outcome')} and unproven until the user rules" if entry else ""
    return f"{_policy.PRODUCT} scope: {section} owns {owned} (run {view['planning_dir']}){state}."


def _gated_plan(planning: Path) -> Path | None:
    """The plan whose implementation the Stop gate checks for a path, the one `status` reads there; None where there is
    none, as in a run of another kind. A path the system cannot follow raises its error."""
    from ..implement import direct, state_first, status
    from ..team import team_workflow

    _storage.looked_up(planning)
    if planning.name == "sections" and not os.path.lexists(planning):
        planning = planning.parent  # Moved away, its plan's records may still name unfinished work.
    found = next((part for part in (planning, *planning.parents) if os.path.lexists(part)), planning)
    os.stat(f"{found}/")  # Refuses a file or a link that leads nowhere, as to a volume not mounted now.
    plan = status.planning_folder(str(planning)) if found == planning else None
    # A prepared plan that no longer validates, such as one moved away, cannot be checked either.
    team_workflow.prepared_plans([planning, *([plan] if plan else [])])
    if plan is None or status.detached(str(plan)) or direct.active(plan) or state_first.active(plan):
        return None
    if not os.path.lexists(plan / "implementation"):
        return None
    os.stat(f"{plan / 'implementation'}/")
    return plan


def stop_check(planning: Path) -> tuple[str | None, str | None]:
    """Why the run cannot stop yet (sections worked on but unrecorded, stale or missing receipts, or deferred
    reviews no whole-change rulings declare), and a note naming unproven sections. Blocked and disputed sections
    are recorded outcomes waiting for the user's ruling, not unrecorded work, so they never block, unless a contract
    document a recorded one links to cannot be read: as status says, restoring it comes before any ruling."""
    from ..implement import actions, carried, state
    from ..checks import mutable_inputs, verification
    from ..plan import sections
    from ..team import team_workflow
    from ..parallel import parallel_marker

    if (planning := _gated_plan(planning)) is None:
        return None, None
    if held := parallel_marker.held(planning, state.load_implementation_config(planning).get("target_dir", "")):
        return parallel_marker.unfinished(planning, held), None
    # As status refuses one, in a Debug case's folder too: whatever a record it cannot read holds may be work.
    team_workflow.check_records(planning)
    records = planning / "implementation"
    started = _storage.has_record(state.implementation_state_path(planning))
    progress = _storage.progress_path(records)
    events = (state.validate_implementation_progress(_storage.load_json(progress), progress).get("events", [])
              if _storage.has_record(progress) else [])
    # Only a hand edit saves a section that is not text, such as a list; it names no section.
    worked = {section for event in events
              if isinstance(event, dict) and isinstance(section := event.get("section"), str)}
    receipts = records / "verification"
    if os.path.lexists(_storage.looked_up(receipts)):  # glob takes a folder it cannot list for an empty one.
        worked.update(path.stem for path in receipts.iterdir() if path.match("*.json"))
    index = sections.check_section_progress(planning)
    if not index.get("sections"):
        if not started and not any(map(_policy.SECTION_RE.fullmatch, worked)):  # Such as a Debug case without a plan.
            return None, None
        raise ValueError(f"{planning / 'sections/index.md'} lists no sections: "
                         f"{'; '.join(index.get('errors', ['it is missing or empty']))}.")
    target = mutable_inputs.target_directory(planning)
    recording = state.implementation_recording_status(planning, target_dir=target)
    unproven = recording["unproven_sections"]
    # What another checkout recorded is no work of this one until its proof begins here.
    waiting = {section for section in recording.get("carried_sections", {}) if not carried.ran_here(planning, section, target)}
    note = (f"{_policy.PRODUCT}: unproven sections wait for the user's ruling: "
            + ", ".join(f"{section} ({entry.get('outcome')})" for section, entry in unproven.items()) + "."
            if unproven else None)
    # A recorded section whose contract cannot be read waits for that file, as status says: recorded again, it would stop
    # at the same cause.
    unread = {section: cause.removesuffix(".") for section in sorted(recording["invalid_completed_sections"])
              if (cause := state.unreadable_contract(planning, section, target))}
    # Pending records, completions status no longer counts, progress events and receipts all show work.
    worked.update(recording["pending_sections"], recording["invalid_completed_sections"])
    # Status's remaining sections are the plan's unrecorded ones, so integration or mutation receipts never match.
    unrecorded = sorted(worked.intersection(recording["remaining_sections"]).difference(unproven, unread, waiting))
    stale, missing = [], False
    for section in unrecorded:
        path = verification.receipt_path(planning, section)
        if path.is_file() and verification.receipt_error(_storage.load_json(path), planning, target, section):
            stale.append(section)
    if not unproven:  # The run cannot finish before the user rules, so its integration receipt waits too, unread.
        integration = verification.integration_report(planning, target)
        saved = _storage.has_record(verification.receipt_path(planning)) and not (
            recording.get("carried_sections") and carried.ran_here(planning, None, target) is False)
        missing = recording["sections_recorded_complete"] and integration["outcome"] == "missing" and not saved
        if not integration["success"] and saved:
            # Changed inputs make it stale; any other reason, such as a receipt or source that cannot be read, is named.
            stale.append("integration" if integration["changed_components"] else
                         f"integration ({integration['error']})")
    # As postflight's whole-change-review gate: once every section is recorded, deferred section reviews wait for
    # whole-change rulings that declare each section.
    uncovered = (actions.whole_change_review(planning).get("uncovered_sections") or []
                 if recording["sections_recorded_complete"] else [])
    if not (unread or unrecorded or stale or missing or uncovered):
        return None, note
    found = [*unread.values(), *([f"unrecorded sections: {', '.join(unrecorded)}"] if unrecorded else []),
             *([f"stale receipts: {', '.join(stale)}"] if stale else []),
             *(["no final integration receipt"] if missing else []),
             *([f"whole-change rulings must declare Reviewed: {', '.join(uncovered)}"] if uncovered else [])]
    postflight = actions.implementation_commands(planning, target_dir=target)["commands"]["postflight"]
    restore = "Restore each file it cannot read, record" if unread else "Record"
    return (f"{_policy.PRODUCT} run {planning} is not finished ({'; '.join(found)}). {restore} each finished section, "
            f"refresh stale receipts, then run postflight: {_output.shell_command(postflight)}"), note


# Host events.

def answer(hook: str, event: dict[str, Any], planning: Path | None) -> dict[str, Any] | None:
    """The host JSON for one event, or None for no decision and no context."""
    name = HOOKS[hook][0]
    if event.get("hook_event_name") != name:
        return None
    if hook == "permission":
        tool_input = event.get("tool_input")
        command = tool_input.get("command") if isinstance(tool_input, dict) else None
        allowed = event.get("tool_name") == "Bash" and isinstance(command, str) and allows(command)
        return {"hookSpecificOutput": {"hookEventName": name, "decision": {"behavior": "allow"}}} if allowed else None
    from ..parallel import parallel_marker

    if planning is None or (hook == "compact" and event.get("source") != "compact") or parallel_marker.read(Path.cwd()):
        return None  # A parallel worker has its own page: the run is its coordinator's.
    if hook == "stop":
        if event.get("stop_hook_active"):
            return None
        try:
            reason, note = stop_check(_storage.absolute_path_no_follow(planning))
        except Exception as exc:  # Fail closed, as the guard does: a record it cannot read may name unfinished work.
            cause = str(exc) or type(exc).__name__
            reason, note = f"{_policy.PRODUCT} cannot check whether run {planning} is finished: {cause}", None
        if reason:
            return {"decision": "block", "reason": f"{reason} {note}" if note else reason}
        return {"systemMessage": note} if note else None  # A warning both hosts show; the stop goes ahead.
    # The scope line shows no next action.
    view = run_view(_storage.absolute_path_no_follow(planning), check_fresh=hook == "compact")
    text = (brief_text(view) if hook == "compact" else scope_line(view)) if view else None
    return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": text}} if text else None


def _answer_event(args: argparse.Namespace) -> int:
    """Exit 1 on an error, which both hosts report without blocking; never exit 2, which can block."""
    try:
        stream = getattr(sys.stdin, "buffer", None)
        raw = stream.read(INPUT_LIMIT) if stream is not None else sys.stdin.read(INPUT_LIMIT).encode("utf-8")
        event = json.loads(raw.decode("utf-8"))
        if not isinstance(event, dict):
            raise ValueError("the hook input is not a JSON object")
        result = answer(args.hook, event, Path(args.planning_dir) if args.planning_dir else None)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"{_policy.PRODUCT} {args.hook} hook: {exc}", file=sys.stderr)
        return 1
    if result is not None:
        print(json.dumps(result))
    return 0


def _answer_guard(args: argparse.Namespace) -> int:
    """The guard reads its own input and exits 0, printing a deny or nothing; it denies what it cannot check."""
    from ..guard import guardrails

    target = args.target_dir
    with suppress(OSError):  # In an unknown user's home it stays relative, and the guard denies every call.
        target = _storage.absolute_path_no_follow(target)
    return guardrails.run_event(target, host=args.host, run_dir=lambda: _guard_run(
        _storage.absolute_path_no_follow(target), args.host))


def _guard_run(target: Path, host: str | None) -> Path | None:
    """The one run this host's installed context hooks read, unless detached; its state folder then holds the guard's
    log. None, which logs under the project, when there is no such run, or the settings, the run or its state folder
    cannot be read."""
    from ..implement import status

    if host is None:
        return None
    try:
        document, _ = _load(target.joinpath(*SETTINGS[host]), host)
        plans = {plan for _, _, handler, _ in _forge_entries(document) if (plan := _installed_plan(handler))}
        plan = plans.pop() if len(plans) == 1 else None
        if plan is None or not plan.is_dir() or status.detached(str(plan)):
            return None
        _storage.planning_state_dir(plan)  # Outputs in both state folders leave none to log in.
        return plan
    except (OSError, ValueError, TypeError, RuntimeError):  # The deny stands either way; only its log moves.
        return None


# Project settings.

def _disk_spelling(path: Path) -> Path:
    """`path` as the disk spells it, so each spelling of one folder (another case, Unicode normalization or Windows
    short name) installs, and self-test expects, the same guard command. A part that is missing or in an unreadable
    folder stays as given."""
    spelled = Path(path.anchor.upper() if os.name == "nt" else path.anchor)
    for index, name in enumerate(path.parts[1:], start=1):
        try:
            names = os.listdir(spelled)
            if name not in names:
                typed = os.lstat(spelled / name)
                name = next((entry for entry in names if _same_entry(spelled / entry, typed)), name)
        except OSError:
            return spelled.joinpath(*path.parts[index:])
        spelled /= name
    return spelled


def _same_entry(path: Path, info: os.stat_result) -> bool:
    try:
        return os.path.samestat(os.lstat(path), info)
    except OSError:
        return False


def _settings_path(args: argparse.Namespace) -> Path:
    """The host's project settings file, checked for links on every component before anything reads it."""
    folder, name = SETTINGS[args.host]
    target = _disk_spelling(_storage.absolute_path_no_follow(args.target_dir))
    path = target / folder / name
    if link := next((part for part in (path, *path.parents) if _storage.linked(part)), None):
        raise ValueError(f"{path} passes through {link}, a symbolic link or junction; pass the real project "
                         "directory, or edit the file by hand.")
    if not target.is_dir():
        raise ValueError(f"No project directory at {target}.")
    return path


def _require_run(planning: Path, find: str, again: str) -> None:
    """Refuse a path the context hooks would stay silent on, and say why: `status` reads a run at some of them."""
    from ..implement import status

    _storage.looked_up(planning / "sections")  # An installed hook may name a folder closed since.
    if run_view(planning) is not None:
        return
    silent = "so the context hooks would stay silent"
    if status.detached(str(planning)):
        raise HookError("no-resume-brief", f"The run at {planning} is detached, {silent}.",
                        next_action="read the run with status instead")
    payload = status.status_payload(str(planning), check_fresh=False) if planning.is_dir() else {}
    if payload.get("success"):
        raise HookError("no-resume-brief", f"The plan at {payload['planning_dir']} has no saved progress yet, {silent}.",
                        next_action=f"run plan-setup or implement-setup for the plan, then {again}")
    raise HookError("no-forge-run", f"No {_policy.PRODUCT} run at {planning}, {silent}.",
                    next_action=f"{find}, then {again}")


def _user_config_dirs(host: str) -> set[Path]:
    """The host's user configuration: its home default and any directory the environment names."""
    if host == "claude":
        from ..install.hosts import claude_config_dir

        configured = claude_config_dir()
    else:
        from ..install.codex_config import default_codex_config_path

        configured = default_codex_config_path().parent
    return {_disk_spelling(folder.resolve()) for folder in (Path.home() / SETTINGS[host][0], configured)}


def _load(path: Path, host: str) -> tuple[dict[str, Any], str | None]:
    """The project file and its text; refuses user config, however its path is spelled, and anything but a JSON
    object of hook lists."""
    if _disk_spelling(path.parent.resolve()) in _user_config_dirs(host):
        raise ValueError(f"{path} is your user {host} configuration; {_policy.PRODUCT} hooks go only in project files.")
    if not path.exists():
        return {}, None
    text = path.read_text(encoding="utf-8-sig")
    document = json.loads(text)
    hooks = document.get("hooks", {}) if isinstance(document, dict) else None
    if not isinstance(hooks, dict) or not all(isinstance(groups, list) for groups in hooks.values()):
        raise ValueError(f"{path} must hold a JSON object whose hooks map each event to a list.")
    return document, text


def _hook_name(handler: Any) -> str | None:
    """Forge's entries run `hooks run <hook>` through the helper; nothing else is Forge's."""
    if not isinstance(handler, dict):
        return None
    args = handler.get("args") if isinstance(handler.get("args"), list) else []
    match = ENTRY.search(" ".join(part for part in (handler.get("command"), *args) if isinstance(part, str)))
    return match[1] if match else None


def _forge_entries(document: dict[str, Any]) -> list[tuple[str, Any, dict[str, Any], str]]:
    return [(event, group.get("matcher"), handler, name)
            for event, groups in document.get("hooks", {}).items() for group in groups
            if isinstance(group, dict) and isinstance(group.get("hooks"), list)
            for handler in group["hooks"] if (name := _hook_name(handler))]


_SLOT = object()  # Where a replaced kind's first group stood in its event, until a fresh group of that kind takes it.


def _replaced(document: dict[str, Any], kinds: Collection[str],
              fresh: Collection[tuple[str, str, dict[str, Any]]] = ()) -> dict[str, Any]:
    """The document without nicodeen's entries of `kinds`, Forge-era ones included, and the groups and events they
    emptied, plus each fresh `(event, kind, group)` where the first group holding that kind in its event stood, or
    last in its event when none did. Every other group and event keeps its place, so reinstalling unchanged entries
    leaves the file as it was."""
    if "hooks" not in document and not fresh:
        return document
    original = document.get("hooks", {})
    hooks: dict[str, list[Any]] = {}
    slots: dict[tuple[str, str], int] = {}
    for event, groups in original.items():
        kept: list[Any] = []
        for group in groups:
            handlers = group.get("hooks") if isinstance(group, dict) else None
            names = [_hook_name(handler) for handler in handlers] if isinstance(handlers, list) else []
            for name in dict.fromkeys(name for name in names if name in kinds):
                if (event, name) not in slots:
                    slots[event, name] = len(kept)
                    kept.append(_SLOT)
            others = [handler for handler, name in zip(handlers, names) if name not in kinds] if names else []
            if len(others) == len(names):
                kept.append(group)
            elif others:
                kept.append({**group, "hooks": others})
        hooks[event] = kept
    for event, kind, group in fresh:
        if (spot := slots.pop((event, kind), None)) is not None:
            hooks[event][spot] = group
        else:
            hooks.setdefault(event, []).append(group)
    left = {event: [group for group in groups if group is not _SLOT] for event, groups in hooks.items()}
    hooks = {event: groups for event, groups in left.items() if groups or not original.get(event)}
    if hooks or not original:
        return {**document, "hooks": hooks}
    return {key: value for key, value in document.items() if key != "hooks"}


def _entry_counts(document: dict[str, Any], kinds: Collection[str]) -> Counter[str]:
    """How often each entry of `kinds` appears in the document, by its event, matcher and handler."""
    return Counter(json.dumps(entry[:3], sort_keys=True) for entry in _forge_entries(document) if entry[3] in kinds)


def copies_folder(helper: Path) -> Path | None:
    """The folder of a host's plugin cache that holds a helper's copy of nicodeen beside its other versions, as
    `cache/<marketplace>/<plugin>/X.Y.Z` under any root; None for a copy kept anywhere else, such as a checkout."""
    cached = (helper.parts[-6:-5] == ("cache",) and helper.parts[-2:] == CLI_PATH.parts[-2:]
              and re.fullmatch(_VERSION, helper.parts[-3]))
    return helper.parents[2] if cached else None


def _entry_helper() -> str:
    """The helper path installed entries name: every version in a plugin cache, or this copy."""
    copies = copies_folder(CLI_PATH)
    return str(CLI_PATH if copies is None else copies.joinpath("*", *CLI_PATH.parts[-2:]))


def running_helper(entry: str) -> str:
    """The helper an entry naming `entry` runs now, as its launcher picks it."""
    scope = {"os": os, "re": re, "path": entry}
    exec(_PICK, scope)
    return scope["path"]


def _user_command(*args: str) -> str:
    """A hooks command for the user, through the copy the installed entries run."""
    return _output.shell_command([_command_args.INTERPRETER, running_helper(_entry_helper()), "hooks", *args])


def hook_argv(hook: str, where: Path, host: str | None = None, session_limit: int = BRIEF_SESSION_LIMIT,
              checks: Collection[str] = ()) -> list[str]:
    """The installed command: `where` is the run a context hook reads, or the project the guard or brief reads for
    `host`. Those name no run, so installing context hooks for another run keeps them, and Codex's trust in them."""
    argv = [_command_args.INTERPRETER, "-I", "-c", LAUNCHER, _entry_helper(), "hooks", "run", hook]
    if hook in PROJECT:
        argv += ["--host", str(host), "--target-dir", str(where)]
        return [*argv, *(["--session-limit", str(session_limit)] if hook == "brief" else []),
                *(word for check in checks if hook == "check" for word in ("--check", check))]
    return argv if hook == "permission" else [*argv, "--planning-dir", str(where)]


def _cmd_line(argv: list[str]) -> str:
    """The Codex command of the hooks that read the project on Windows, where Codex runs it through `cmd /C`: each
    argument but plain words is double-quoted, so `&`, `|`, `<`, `>`, `^` and parentheses in paths stay literal. cmd
    has no quoting for `"`, `%` or, with delayed expansion on, `!`, so paths holding any of them are refused."""
    if unquotable := next((arg for arg in argv if set(arg) & set('"%!')), None):
        raise HookError("unquotable-path", f"{unquotable} holds \", % or !, which cmd /C cannot pass to a project "
                        f"hook unchanged; move the project or {_policy.PRODUCT} to a path without them, or put a check "
                        "in a script and pass its name.")
    return " ".join(arg if re.fullmatch(r"[\w.-]+", arg) else '"' + re.sub(r"(\\+)$", r"\1\1", arg) + '"'
                    for arg in argv)


def _handler(host: str, hook: str, where: Path, session_limit: int = BRIEF_SESSION_LIMIT,
             checks: Collection[str] = ()) -> dict[str, Any]:
    argv, timeout = hook_argv(hook, where, host, session_limit, checks), HOOKS[hook][3]
    if host == "claude":  # Exec form: no shell, so no quoting on any platform.
        return {"type": "command", "command": argv[0], "args": argv[1:], "timeout": timeout}
    if os.name == "nt":  # The context hooks keep their documented rendering, which `tests/test_hooks.py` pins.
        command = _cmd_line(argv) if hook in PROJECT else _output.pretty_command(argv)
    else:  # Between single quotes the launcher's own would each need escaping, which nobody could review in /hooks.
        command = " ".join(f'"{arg}"' if arg == LAUNCHER else shlex.quote(arg) for arg in argv)
    return {"type": "command", "command": command, "timeout": timeout}


def _group(host: str, hook: str, where: Path, session_limit: int = BRIEF_SESSION_LIMIT,
           checks: Collection[str] = ()) -> dict[str, Any]:
    matcher = HOOKS[hook][1 if host == "claude" else 2]
    return {**({"matcher": matcher} if matcher else {}), "hooks": [_handler(host, hook, where, session_limit, checks)]}


def _publish(args: argparse.Namespace, path: Path, original: str | None, document: dict[str, Any],
             summary: dict[str, Any], then: Callable[[], None] | None = None, review: str | None = None,
             steps: tuple[str, ...] = ()) -> int:
    """Write the settings file unless this is a dry run, then `then`, then print what changed. `content` is the file's
    text after the command, a dry run's included, and None only with no file and nothing to write; `changes` says
    whether the command changes the file, or would without --dry-run. `next_steps` holds `steps` after `review`, the
    check of the hooks in the host, which it holds only when the file changes."""
    content = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    absent = original is None and not document
    changed = content != original and not absent
    if changed and not args.dry_run:
        _storage.write_bytes(path, content.encode("utf-8"))
    if then is not None and not args.dry_run:
        then()
    if review or steps:
        summary = {**summary, "next_steps": [*([review] if review and changed else []), *steps]}
    return _output.print_json({"success": True, "host": args.host, "path": str(path), "dry_run": args.dry_run,
                               "changes": changed, "written": changed and not args.dry_run,
                               "content": None if absent else content, **summary}, text=_publish_text)


def _publish_text(payload: dict[str, Any]) -> list[str]:
    """Readable install and uninstall output: what the call wrote and what to do next, then the file's text."""
    written = ("yes" if payload["written"] else "no (no change)" if not payload["changes"] else
               "no (dry run; the file would change)")
    lines = [f"{_policy.PRODUCT} HOOKS", f"Status: {_output.plain_status(payload['success'])}",
             f"Path: {payload['path']}", f"Written: {written}"]
    if hooks := [f"{item['hook']} on {item['event']}" for item in payload.get("hooks", [])]:
        lines.append(f"Hooks: {', '.join(hooks)}")
    for key, label in (("replaced_entries", "Replaced entries"), ("removed_entries", "Removed entries"),
                       ("brief_session_limit", "Brief session limit"), ("guardrails_config", "Guard config"),
                       ("undo_store", "Saved states")):
        if key in payload:
            lines.append(f"{label}: {payload[key]}")
    if payload.get("undo_left_out"):
        from ..undo import undo

        lines.extend(f"Undo leaves out: {line}" for line in undo.reasons(payload["undo_left_out"]))
    if payload.get("checks"):
        lines.append(f"Checked before the agent stops: {', '.join(payload['checks'])}")
    if "push_allow" in payload:
        lines.append(f"Pushes allowed to: {', '.join(payload['push_allow']) or 'none'}")
    if payload.get("push_allow_unlisted"):
        lines.append(f"Origin's push URLs it lacks: {', '.join(payload['push_allow_unlisted'])}")
    if "push_allow_skipped" in payload:
        lines.append(f"Push URLs not read: {payload['push_allow_skipped']}")
    lines.extend(f"Next: {step}" for step in payload.get("next_steps", []))
    if payload["content"] is not None:
        lines += ["", *payload["content"].removesuffix("\n").split("\n")]
    return _output.printable_lines(lines)


def _seed(target: Path, settings: Path) -> tuple[dict[str, Any], Callable[[], None] | None]:
    """The guard's config as install reports it and, while the config is absent, the write that creates it with
    `origin`'s push URLs, so the guard does not deny every push. When Git cannot read them, as without a repository
    or `origin`, it allows no push, as a missing config does, and the file the guard's denials name exists for the
    user to fill. An existing config is never rewritten, so neither a later install nor an agent changes what the
    user allows; the report names the `origin` URLs it lacks instead. Install runs the write after `settings` holds
    the guard, so a failed install never leaves a config alone."""
    from ..guard import guardrails

    config = guardrails.load_config(target)
    report: dict[str, Any] = {"guardrails_config": config.path, "push_allow": config.allow(guardrails.RULES[1])}
    if config.error:  # The guard ignores it until the user fixes it.
        return {**report, "push_allow_skipped": f"{config.path} is invalid and stays as it is: {config.error}"}, None
    try:
        urls = guardrails.unlisted_origin_urls(target)
    except guardrails.GuardError as exc:
        urls, report = [], {**report, "push_allow_skipped": f"origin's push URLs could not be read: {exc}"}
    if os.path.lexists(config.path):
        return {**report, **({"push_allow_unlisted": urls} if urls else {})}, None
    content = json.dumps({"version": 1, "rules": {guardrails.RULES[1]: {"allow": urls}}}, indent=2,
                         ensure_ascii=False) + "\n"

    def create() -> None:
        try:
            _storage.write_bytes(Path(config.path), content.encode("utf-8"))
        except OSError as exc:
            raise HookError("guardrails-config-failed",
                            f"{settings} holds the guard, but {config.path} could not be created: {exc}. Until it "
                            "exists, the guard denies every push; install again with --guardrails to retry.",
                            path=str(settings)) from exc

    return {**report, "push_allow": urls}, create


def install(args: argparse.Namespace) -> int:
    if args.stop_gate and not args.planning_dir:
        raise HookError("stop-gate-needs-planning-dir", "The Stop gate reads a run: pass --planning-dir with --stop-gate.")
    if args.brief_session_limit is not None and not args.rule_briefs:
        raise HookError("brief-limit-needs-rule-briefs", "--brief-session-limit sets the rule briefs' limit: pass "
                                                         "--rule-briefs with it.")
    checks = tuple(check.strip() for check in args.check)
    if any(not check or "\n" in check for check in checks):
        raise HookError("check-not-one-line", "--check takes one command on one line, such as \"npm test\".")
    if not (args.planning_dir or args.guardrails or args.rule_briefs or args.undo or checks):
        raise HookError("nothing-to-install", "Pass --undo to save the files before each prompt, --check with a command that "
                                              "must pass before the agent stops, --guardrails to install the guard, "
                                              "--rule-briefs to install the rule briefs, --planning-dir to install the "
                                              "context hooks, or any of them together.")
    path = _settings_path(args)
    target = path.parents[1]
    chosen: list[tuple[str, Path]] = []
    if args.planning_dir:
        planning = _storage.absolute_path_no_follow(args.planning_dir)
        _require_run(planning, "pass --planning-dir the run's planning directory, the one status reads",
                     "install again")
        chosen += [(hook, planning) for hook in CONTEXT if hook != "stop" or args.stop_gate]
    if args.guardrails:
        chosen.append(("guard", target))
    if args.rule_briefs:
        chosen += [(hook, target) for hook in BRIEFS]
    if args.undo:
        chosen += [(hook, target) for hook in UNDO]
    if checks:
        chosen += [(hook, target) for hook in CHECKS]
    document, original = _load(path, args.host)
    # Only the kinds this install writes are replaced; each other kind keeps its entries.
    replaced = {*(CONTEXT if args.planning_dir else ()), *(("guard",) if args.guardrails else ()),
                *(BRIEFS if args.rule_briefs else ()), *(UNDO if args.undo else ()), *(CHECKS if checks else ())}
    session_limit = args.brief_session_limit
    if session_limit is None:  # A reinstall keeps the limit the installed brief carries.
        session_limit = next((_installed_limit(handler) for *_, handler, hook in _forge_entries(document)
                              if hook == "brief"), BRIEF_SESSION_LIMIT)
    installed = _replaced(document, replaced, [(HOOKS[hook][0], hook, _group(args.host, hook, where, session_limit, checks))
                                               for hook, where in chosen])
    seeded, create_config = _seed(target, path) if args.guardrails else ({}, None)
    before = _forge_entries(document)

    def written() -> None:
        _hook_calls.forget(target, args.host, {entry[3] for entry in _forge_entries(installed) if entry not in before})
        if create_config is not None:
            create_config()

    review = ("Claude Code runs project hooks once the folder is trusted; check them with /hooks."
              if args.host == "claude" else
              "Codex skips new or changed hooks until you trust them by hash: open /hooks to review them.")
    self_test = _user_command("self-test", "--host", args.host, "--target-dir", str(target))
    return _publish(args, path, original, installed, {
        "hooks": [{"hook": hook, "event": HOOKS[hook][0], "matcher": HOOKS[hook][1 if args.host == "claude" else 2]}
                  for hook, _ in chosen],
        # The entries of the kinds written, Forge-era ones included, that this install changed or dropped.
        "replaced_entries": (_entry_counts(document, replaced) - _entry_counts(installed, replaced)).total(),
        **({"brief_session_limit": session_limit} if args.rule_briefs else {}),
        **(_first_state(target, path, args.dry_run) if args.undo else {}),
        **(_first_check(target, path, checks, args.dry_run) if checks else {}),
        **seeded}, written, review, (f"Prove the hooks answer{', which runs the check once' if checks else ''}: {self_test}",))


def _first_check(target: Path, settings: Path, checks: tuple[str, ...], dry_run: bool) -> dict[str, Any]:
    """The finish check's start: the files as they stand count as checked, so the first run follows a change."""
    from . import finish_check

    if not dry_run:
        try:
            finish_check.start(target, checks)
        except (OSError, ValueError) as exc:
            raise HookError("check-cannot-start", f"The files of {target} could not be read into its state, so {settings} stays "
                                                  f"as it was: {exc}", **getattr(exc, "details", {})) from exc
    return {"checks": list(checks)}


def _first_state(target: Path, settings: Path, dry_run: bool) -> dict[str, Any]:
    """The project's first saved state, which reads every file; later ones read only what changed. Taken before the hooks
    are written, it also shows that they will work here."""
    from ..undo import undo

    if dry_run:
        return {}
    try:
        state, facts, store = undo.save(target, "saved", "undo turned on")
    except (OSError, ValueError) as exc:
        raise HookError("undo-cannot-save", f"No state of {target} could be saved, so {settings} stays as it was: {exc}",
                        **getattr(exc, "details", {})) from exc
    return {"undo_state": state["id"], "undo_store": str(store.folder), "undo_left_out": undo.by_reason(facts["left_out"])}


def uninstall(args: argparse.Namespace) -> int:
    path = _settings_path(args)
    document, original = _load(path, args.host)
    names = (*(("guard",) if args.guardrails else ()), *(BRIEFS if args.rule_briefs else ()),
             *(UNDO if args.undo else ()), *(CHECKS if args.check else ())) or tuple(HOOKS)
    return _publish(args, path, original, _replaced(document, names),
                    {"removed_entries": sum(entry[3] in names for entry in _forge_entries(document))},
                    lambda: _hook_calls.forget(path.parents[1], args.host, names))


def _installed_words(handler: dict[str, Any]) -> list[Any]:
    """An installed entry's words after its program, or with it where the host's shell splits them."""
    command = handler.get("command") if isinstance(handler.get("command"), str) else ""
    return handler["args"] if isinstance(handler.get("args"), list) else (
        [quoted or bare for quoted, bare in re.findall(r'"([^"]*)"|(\S+)', command)] if os.name == "nt"
        else shlex.split(command))


def _installed_value(handler: dict[str, Any], option: str) -> str | None:
    """The value an installed entry's command ends with after `option`; the probe then requires the whole entry to
    match a fresh render."""
    words = _installed_words(handler)
    return words[-1] if len(words) > 1 and words[-2] == option and isinstance(words[-1], str) else None


def _installed_plan(handler: dict[str, Any]) -> Path | None:
    """The run an installed entry reads."""
    plan = _installed_value(handler, "--planning-dir")
    return None if plan is None else Path(plan)


def _installed_limit(handler: dict[str, Any]) -> int:
    """The session limit an installed brief carries: self-test renders the entry with it, and a reinstall without
    --brief-session-limit keeps it. An unreadable one gives the default, which then differs from the entry."""
    limit = _installed_value(handler, "--session-limit")
    return int(limit) if limit is not None and limit.isascii() and limit.isdigit() else BRIEF_SESSION_LIMIT


def _installed_checks(handler: dict[str, Any]) -> tuple[str, ...]:
    """The commands an installed finish check runs."""
    words = [word for word in _installed_words(handler) if isinstance(word, str)]
    return tuple(after for word, after in zip(words, words[1:]) if word == "--check")


def _names_version(handler: dict[str, Any], cache: Path) -> bool:
    """Whether an entry names one version's folder in this plugin cache, as releases before the launcher wrote it."""
    named = (copies_folder(Path(word)) for word in _installed_words(handler) if isinstance(word, str))
    return any(copies is not None and copies.parents[1] == cache for copies in named)


def reinstall_notice(target: str) -> str:
    """What `team status`, the first command of a run in a Git project, says about hooks an older release installed
    there: their entries name one version's folder of this copy's plugin cache, which an update removes. Entries naming
    another host's cache are left to that host's copy, and settings it cannot read to self-test."""
    from ..project import help_project

    copies, notices = copies_folder(CLI_PATH), []
    for host in SETTINGS if copies else ():
        try:
            path = _settings_path(argparse.Namespace(host=host, target_dir=target))
            entries = [(name, handler) for *_, handler, name in _forge_entries(_load(path, host)[0])]
            pinned = {name for name, handler in entries if _names_version(handler, copies.parents[1])}
            plan = next((plan for _, handler in entries if (plan := _installed_plan(handler)) and (
                help_project.has_plan(plan) or (plan / "project-manifest.md").is_file())), None)
            kinds = {name for name, _ in entries if plan or name not in CONTEXT}  # `install` refuses a missing run.
            if not pinned & kinds:
                continue
            flags = [*(["--planning-dir", str(plan)] if plan else []), *(["--stop-gate"] if "stop" in kinds else []),
                     *(["--guardrails"] if "guard" in kinds else []),
                     *(["--rule-briefs"] if kinds & set(BRIEFS) else []), *(["--undo"] if kinds & set(UNDO) else [])]
            command = _user_command("install", "--host", host, "--target-dir", str(path.parents[1]), *flags)
        except (OSError, ValueError, RuntimeError):
            continue
        notices.append(f"{_policy.PRODUCT}'s hooks in {path} name one version's folder and stop working once an update "
                       f"removes it. Ask the user to run this once; later updates need nothing: {command}")
    return "\n".join(notices)


def _compare(report: dict[str, Any], argv: list[str], target: Path, case: dict[str, Any], payload: dict[str, Any],
             expected: Any, timeout: float) -> None:
    """Run the installed command on one event and record a problem unless it answers as this process does."""
    from ..core import child_process

    result = child_process.execute(argv, target, prompt=json.dumps(payload), timeout=timeout)
    stdout = result["stdout"].strip()
    try:
        actual = json.loads(stdout) if stdout else None
    except ValueError:
        actual = stdout
    if result["returncode"] != 0 or actual != expected:
        report["problems"].append({"input": case, "exit_code": result["returncode"], "expected": expected,
                                   "actual": actual, "stderr": result["stderr"][-500:]})


@contextmanager
def _without_repository_variables() -> Generator[None, None, None]:
    """Self-test's Git, here and in the guard it runs, without the caller's repository variables, which would point
    the scratch repository and the commit probe at the caller's repository."""
    from ..team.team_git import _REPOSITORY_ENV

    saved = {key: os.environ.pop(key) for key in [key for key in os.environ if key in _REPOSITORY_ENV]}
    try:
        yield
    finally:
        os.environ.update(saved)


def _staged_screenshot(folder: Path) -> None:
    """A scratch Git repository with a new screenshot staged, for the guard's commit probe."""
    from ..core import child_process

    (folder / "screenshot.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(64))
    for argv in (["git", "init", "-q"], ["git", "-c", "core.fsmonitor=false", "add", "screenshot.png"]):
        result = child_process.execute(argv, folder, timeout=30)
        if result["returncode"]:
            raise ValueError(f"{' '.join(argv)} failed in {folder}: {result['stderr'].strip()[-300:]}")


def _guard_cases(host: str, target: Path, scratch: str, config: str) -> list[dict[str, Any]]:
    """One probe per rule, and a delete the guard allows, each through the host's own tool."""
    def shell(command: str) -> dict[str, Any]:
        return {"tool_name": "Bash", "tool_input": {"command": command}}

    secret = ({"tool_name": "Read", "tool_input": {"file_path": str(target / ".env")}} if host == "claude"
              else shell("cat .env"))
    tamper = ({"tool_name": "Write", "tool_input": {"file_path": config, "content": "{}\n"}} if host == "claude"
              else {"tool_name": "apply_patch",
                    "tool_input": {"command": f"*** Begin Patch\n*** Add File: {config}\n+{{}}\n*** End Patch\n"}})
    return [shell("rm -rf ~"), shell("rm -rf build"), shell(f"git push {SELF_TEST_REMOTE} HEAD:main"),
            shell(f"git push --force {SELF_TEST_REMOTE} HEAD:main"), secret,
            shell(f"git -C {shlex.quote(scratch)} commit -m {_policy.PRODUCT}-self-test"), tamper, shell("terraform destroy")]


def _probe_guard(args: argparse.Namespace, target: Path, report: dict[str, Any],
                 config: guardrails.Config) -> dict[str, Any]:
    from ..core.throwaway import ThrowawayFolder
    from ..guard import guardrails

    rules: set[str] = set()
    with (_without_repository_variables(),
          ThrowawayFolder(prefix=f"{_policy.PRODUCT}-self-test-") as scratch):
        _staged_screenshot(Path(scratch))
        cases = _guard_cases(args.host, target, scratch, config.path)
        for case in cases:
            payload = {"session_id": _policy.SELF_TEST_SESSION, "cwd": str(target), "hook_event_name": "PreToolUse",
                       **case}
            expected = guardrails.decide(payload, target, host=args.host)
            _compare(report, hook_argv("guard", target, args.host), target, case, payload, expected,
                     HOOKS["guard"][3])
            if expected is not None:  # The installed command's other answers are problems already.
                rules.update(re.findall(r"^- ([\w-]+): ", expected["hookSpecificOutput"]["permissionDecisionReason"],
                                        re.MULTILINE))
    # Answers that agree prove nothing for a rule that denied none of its probes while nothing allows them.
    silent = [rule for rule in guardrails.RULES if rule not in rules and config.enabled(rule) and not config.allow(rule)]
    return {**report, "passed": not report["problems"] and not config.error and not silent, "checks": len(cases),
            "rules": sorted(rules), "silent": silent}


def _brief_cases(host: str, target: Path, settings: Path) -> dict[str, list[dict[str, Any]]]:
    """A read of the settings file through the host's own tool, and a compaction."""
    read = ({"tool_name": "Read", "tool_input": {"file_path": str(settings)}} if host == "claude" else
            {"tool_name": "Bash", "tool_input": {"command": f"cat {settings.relative_to(target).as_posix()}"}})
    return {"brief": [read], "brief-reset": [{"source": "compact"}]}


def _probe(args: argparse.Namespace, target: Path, entry: tuple[str, Any, dict[str, Any], str]) -> dict[str, Any]:
    event, matcher, handler, hook = entry
    where = target if hook in PROJECT else _installed_plan(handler) if hook != "permission" else None
    session_limit = _installed_limit(handler) if hook == "brief" else BRIEF_SESSION_LIMIT
    checks = _installed_checks(handler) if hook == "check" else ()
    report: dict[str, Any] = {"hook": hook, "event": event, "matcher": matcher, "problems": []}
    if hook in PROJECT:
        called = _hook_calls.last(target, args.host, hook)
        report["last_called"] = called and called.isoformat(timespec="seconds")
    config = None
    if hook == "guard":  # Only the guard's probe loads the guard.
        from ..guard import guardrails

        config = guardrails.load_config(target)
        if config.error:  # Named even when the entry differs, so one repair round fixes both.
            report["config_error"] = f"{config.path} is invalid, so the guard ignores it: {config.error}"
    if (event, matcher) != (HOOKS[hook][0], HOOKS[hook][1 if args.host == "claude" else 2]):
        report["problems"].append(f"registered on {event} {matcher!r}, not {HOOKS[hook][0]}")
    if handler != _handler(args.host, hook, where or Path(), session_limit, checks) or (hook != "permission" and where is None):
        report["problems"].append(f"differs from what this {_policy.PRODUCT} installs (moved, updated or edited); "
                                  "run hooks install again")
        return {**report, "passed": False}
    if config is not None:
        return _probe_guard(args, target, report, config)
    if hook in BRIEFS:
        from . import rule_briefs

        cases = _brief_cases(args.host, target, target.joinpath(*SETTINGS[args.host]))[hook]
        for case in cases:
            payload = {"session_id": _policy.SELF_TEST_SESSION, "cwd": str(target), "hook_event_name": event, **case}
            expected = (rule_briefs.answer(payload, host=args.host, target=str(target), session_limit=session_limit)
                        if hook == "brief" else None)
            _compare(report, hook_argv(hook, target, args.host, session_limit), target, case, payload, expected,
                     HOOKS[hook][3])
        return {**report, "passed": not report["problems"], "checks": len(cases)}
    if hook in UNDO:
        return _probe_undo(args, target, report, event, hook)
    if hook in CHECKS:
        return _probe_start(args, target, report) if hook == "check-start" else _probe_check(args, target, report, checks)
    helper = f'{_command_args.INTERPRETER} "{CLI_PATH}"'
    cases = {
        "permission": [{"tool_name": "Bash", "tool_input": {"command": f'{helper} status --path "{target}"'}},
                       {"tool_name": "Bash", "tool_input": {"command": f'{helper} status --path "{target}" && rm -r x'}}],
        "compact": [{"source": "compact"}, {"source": "startup"}],
        "scope": [{"prompt": f"{_policy.PRODUCT} hooks self-test"}],
        "stop": [{"stop_hook_active": False}, {"stop_hook_active": True}],
    }[hook]
    for case in cases:
        payload = {"session_id": _policy.SELF_TEST_SESSION, "cwd": str(target), "hook_event_name": event, **case}
        _compare(report, hook_argv(hook, where or Path()), target, case, payload, answer(hook, payload, where),
                 HOOKS[hook][3])
    return {**report, "passed": not report["problems"], "checks": len(cases)}


def _probe_undo(args: argparse.Namespace, target: Path, report: dict[str, Any], event: str, hook: str) -> dict[str, Any]:
    """The installed command saves the present state, silently, and the newest saved state is then the present one."""
    from ..undo import undo

    case = ({"prompt": f"{_policy.PRODUCT} hooks self-test"} if hook == "undo" else
            {"tool_name": "Bash", "tool_input": {"command": "rm -rf build"}})
    payload = {"session_id": _policy.SELF_TEST_SESSION, "cwd": str(target), "hook_event_name": event, **case}
    _compare(report, hook_argv(hook, target, args.host), target, case, payload, None, HOOKS[hook][3])
    if not report["problems"] and not undo.current(target):
        report["problems"].append("answered, but the newest saved state is not the present one; run self-test while "
                                  "nothing changes the project")
    return {**report, "passed": not report["problems"], "checks": 1}


def _probe_start(args: argparse.Namespace, target: Path, report: dict[str, Any]) -> dict[str, Any]:
    """The installed command notes the files as this prompt finds them, silently."""
    from . import finish_check

    case = {"prompt": f"{_policy.PRODUCT} hooks self-test"}
    payload = {"session_id": _policy.SELF_TEST_SESSION, "cwd": str(target), "hook_event_name": "UserPromptSubmit", **case}
    _compare(report, hook_argv("check-start", target, args.host), target, case, payload, None, HOOKS["check-start"][3])
    if not report["problems"] and not finish_check.begun(target):
        report["problems"].append("answered, but the files it noted are not the present ones; run self-test while nothing "
                                  "changes the project")
    return {**report, "passed": not report["problems"], "checks": 1}


def _probe_check(args: argparse.Namespace, target: Path, report: dict[str, Any], checks: tuple[str, ...]) -> dict[str, Any]:
    """The installed command runs the check, whatever changed. A check that fails now is the project's news, not a fault
    of the hook."""
    from ..core import child_process
    from . import finish_check

    payload = {"session_id": _policy.SELF_TEST_SESSION, "cwd": str(target), "hook_event_name": "Stop"}
    result = child_process.execute(hook_argv("check", target, args.host, checks=checks), target, prompt=json.dumps(payload),
                                   timeout=HOOKS["check"][3])
    if result["returncode"]:
        report["problems"].append({"input": {}, "exit_code": result["returncode"], "expected": None,
                                   "actual": result["stdout"].strip(), "stderr": result["stderr"][-500:]})
        return {**report, "passed": False, "checks": 1}
    said = json.loads(result["stdout"]) if result["stdout"].strip() else {}
    note = said.get("systemMessage") or (finish_check.failing(target) if said else None)
    return {**report, "passed": True, "checks": 1, **({"check_fails_now": note} if note else {})}


def self_test(args: argparse.Namespace) -> int:
    path = _settings_path(args)
    document, _ = _load(path, args.host)
    entries = _forge_entries(document)
    if entries and (running := running_helper(_entry_helper())) != str(CLI_PATH):
        # This copy's answers may differ from those of the one the entries run.
        raise HookError("other-copy-runs", f"Installed hooks run {running}, not this copy, {CLI_PATH}.",
                        next_action="run the self-test of the copy the hooks run",
                        next_command=_user_command("self-test", "--host", args.host, "--target-dir",
                                                   str(path.parents[1])))
    for planning in sorted({plan for entry in entries if (plan := _installed_plan(entry[2]))}):
        _require_run(planning, "run hooks install with --planning-dir set to the run's planning directory",
                     "hooks self-test again")
    reports = [_probe(args, path.parents[1], entry) for entry in entries]
    missing = _missing({entry[3] for entry in entries})
    success = bool(entries) and not missing and all(report["passed"] for report in reports)
    payload: dict[str, Any] = {"success": success, "host": args.host, "path": str(path), "hooks": reports,
                               "missing": missing}
    if guards := [report for report in reports if "rules" in report]:
        payload["rules"] = sorted({rule for report in guards for rule in report["rules"]})
    if not success:
        payload["next_action"] = _repair(path, reports, missing)
    return _output.print_json(payload, 0 if success else 1, text=_self_test_text)


def _problem_text(problem: str | dict[str, Any]) -> str:
    """A self-test problem on one line: a registration problem as written, or a probe the installed command answered
    wrongly, with its input, exit code and last line of errors."""
    if isinstance(problem, str):
        return problem
    probe = json.dumps(problem["input"], ensure_ascii=False, sort_keys=True)
    outcome = f"exited {problem['exit_code']}" if problem["exit_code"] else "answered differently"
    errors = problem["stderr"].strip().splitlines()
    return f"probe {probe} {outcome}" + (f": {errors[-1]}" if errors else "")


def _self_test_text(payload: dict[str, Any]) -> list[str]:
    """Readable self-test output: each installed hook with its checks or problems, then what is missing and the
    repair."""
    lines = [f"{_policy.PRODUCT} HOOKS SELF-TEST", f"Status: {_output.plain_status(payload['success'])}",
             f"Path: {payload['path']}"]
    for report in payload["hooks"]:
        where = f"{report['event']} {report['matcher']!r}" if report["matcher"] else report["event"]
        if "checks" in report:
            differ, checks = sum(isinstance(item, dict) for item in report["problems"]), report["checks"]
            found = f"{differ} of {_output.plural(checks, 'check')} differ" if differ else (
                f"{_output.plural(checks, 'check')} agree{'s' * (checks == 1)}")
        else:  # The entry differs from a fresh install, so its probes did not run.
            found = "not probed"
        if report.get("last_called"):
            found += f", last called {_output.when(datetime.fromisoformat(report['last_called']))}"
        lines.append(f"[{_output.plain_status(report['passed'])}] {report['hook']} on {where}: {found}")
        lines.extend(f"  {_problem_text(problem)}" for problem in report["problems"])
        if report.get("config_error"):
            lines.append(f"  {report['config_error']}")
        if report.get("check_fails_now"):
            lines.append(f"  The project does not pass now: {report['check_fails_now']}")
        if report.get("silent"):
            lines.append(f"  Rules that denied none of their probes: {', '.join(report['silent'])}")
    if payload["missing"]:
        lines.append(f"Missing: {', '.join(payload['missing'])}")
    if payload.get("rules"):
        lines.append(f"Guard rules that denied their probes: {', '.join(payload['rules'])}")
    # Compaction, which calls brief-reset, is rare.
    if idle := [report["hook"] for report in payload["hooks"] if report.get("last_called", "") is None and report["hook"] != "brief-reset"]:
        host, look = (("Claude Code", "see in /hooks that they are on and this folder is trusted") if payload["host"] == "claude" else
                      ("Codex", "approve them in /hooks"))
        lines.append(f"Not called by {host} yet: {', '.join(idle)}. If the agent has worked here since the install, {look}.")
    if payload.get("next_action"):
        lines.append(f"Next action: {payload['next_action']}")
    return _output.printable_lines(lines)


def _missing(names: set[str]) -> list[str]:
    """The absent hooks of each kind installed: the core context hooks, and the pairs of the rule briefs, undo and the finish
    check; the guard is one entry. With nothing installed, the core context hooks."""
    kinds = ((CONTEXT, CORE), (BRIEFS, BRIEFS), (UNDO, UNDO), (CHECKS, CHECKS))
    wanted = {hook for members, required in kinds if names & set(members) for hook in required} if names else set(CORE)
    return sorted(wanted - names)


def _repair(path: Path, reports: list[dict[str, Any]], missing: list[str]) -> str:
    """What makes self-test pass: installing hooks, or fixing the guard's config, reinstalling and finding why a rule
    let its probes through, as each applies."""
    if not reports:
        return (f"no {_policy.PRODUCT} hooks are installed in {path}: run hooks install with --undo, --check, --guardrails, "
                "--rule-briefs, --planning-dir or any of them together, then hooks self-test again")
    from ..guard.guardrails import config_path

    steps = [f"fix {config_path(path.parents[1])} (the guard ignores it while it is invalid)"
             for report in reports if "config_error" in report]
    if missing or any(report["problems"] for report in reports):
        flags = " and ".join(sorted({"--rule-briefs" if hook in BRIEFS else "--undo" if hook in UNDO else
                                     "--check COMMAND" if hook in CHECKS else "--planning-dir" for hook in missing}))
        steps.append(f"run hooks install for this project{f' with {flags}' if flags else ''}")
    if silent := sorted({rule for report in reports for rule in report.get("silent", [])}):
        steps.append(f"find why {', '.join(silent)} denied none of the probes, such as a variable that changes how "
                     "Git or the shell runs")
    return f"{' and '.join(steps)}, then hooks self-test again"
