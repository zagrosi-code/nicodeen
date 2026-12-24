"""What one session of a run gets: the rules it works under, the command that starts it, and what it is asked to do."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import suppress
from pathlib import Path
import re
import shlex
from typing import Any

from . import CLI_PATH
from . import evidence as _evidence
from . import headless as _headless
from . import hooks as _hooks
from . import markdown as _markdown
from . import output as _output
from . import projects as _projects
from . import sections as _sections
from . import storage as _storage
from . import unattended as _unattended
from . import verification as _verification
from .overnight_units import Step

SETTINGS = "settings.json"
GUIDE = "skills/nicodeen/references/overnight.md"
HELPER = (f'python3 "{CLI_PATH}"', f"python3 {CLI_PATH}")  # As the skills spell it, and as it may be retyped.
# What reaches others. The user's own settings may allow some of it for the hours when they are there.
PUBLISHING = ("git push", "gh pr", "gh release", "gh issue", "gh workflow", "gh api", "glab mr", "npm publish", "pnpm publish",
              "yarn publish", "yarn npm publish", "bun publish", "cargo publish", "uv publish", "poetry publish", "twine upload",
              "gem push", "docker push", "vercel", "netlify", "wrangler", "firebase deploy", "fly deploy", "kubectl", "helm",
              "terraform")
GIT = ("git add", "git commit", "git mv", "git restore", "git revert", "git rm")
_COMMAND = re.compile(r"^\W*Command:\s*`?(.+?)`?\s*$", re.M)  # In a section, under a test case.


def _under(path: Path) -> str:
    """An absolute path as Claude Code's rules for files spell it."""
    return "//" + path.as_posix().replace(":", "", 1).lstrip("/")


def refused(decisions: Mapping[str, str]) -> tuple[str, ...]:
    """The commands no session of this run gets, whatever the user's own settings allow."""
    return () if decisions["publishing"] == "decide" else PUBLISHING


def rules(asked: Mapping[str, Any], root: Path, folder: Path, held: Iterable[Path]) -> dict[str, Any]:
    """Claude Code's settings for the sessions of a run, on top of the user's own, of which a refusal here outranks any
    permission. `held` are files only the user changes. The guard refuses the other commands that those settings allow."""
    allowed = [shlex.join(words) for _, words in map(_unattended.in_folder, asked["commands"] or asked["outside"])]
    hooks: dict[str, list[dict[str, Any]]] = {}
    for hook in ("guard", *_hooks.UNDO):
        hooks.setdefault(_hooks.HOOKS[hook][0], []).append(_hooks._group("claude", hook, root))
    return {
        "permissions": {
            "allow": ["Skill", *(f"Bash({command} *)" for command in (*HELPER, *GIT, *allowed))],
            "deny": ["mcp__*", *(f"Bash({command} *)" for command in refused(asked["decisions"])),
                     *(f"Edit({_under(path)})" for path in held)]},
        "disableAllHooks": False, "hooks": hooks,
        **({"sandbox": {"enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
                        "excludedCommands": [f"{command} *" for command in allowed],
                        "filesystem": {"denyWrite": [str(folder)]}, "network": {"allowLocalBinding": True}}}
           if asked["sandbox"] else {})}


def command(asked: Mapping[str, Any], root: Path, folder: Path, dollars: float | None) -> list[str]:
    return _headless.command(asked["host"], root, settings=folder / SETTINGS, plugin=_storage.current_plugin_root(),
                             model=asked["model"], dollars=dollars, network=asked["network"])


def _goal(asked: Mapping[str, Any], project: str, step: Step) -> str:
    if step.unit is None:
        return f"Take the next step of the project in {project}, and only that one"
    if asked["each"] == "section":
        return (f"Take unit {step.unit} of the project in {project} one step further, then stop: plan it if it has no plan yet, "
                "else build its next section, else finish it")
    return f"Build unit {step.unit} of the project in {project} until its ledger counts that unit as done, and no other unit"


def prompt(asked: Mapping[str, Any], step: Step, ends: str, notes: Iterable[str] = ()) -> str:
    """What a session is asked to do. How to work without anyone watching is in the skill, so that it can be read there."""
    plugin, claude = _storage.current_plugin_root(), asked["host"] == "claude"
    lines = [
        ("/nicodeen:nicodeen " if claude else f"Read {plugin / 'skills/nicodeen/SKILL.md'} and follow it. ")
        + f"{_goal(asked, asked['project'], step)}. Nobody watches this session: read {plugin / GUIDE} first, and work by it.",
        "",
        f"- The ledger's next step: {step.action.rstrip('.')}.",
        f"- The helper: {HELPER[0]}" + (". Write it and every other command out in full, and call Git from this folder: the host refuses "
                                       "a command with a shell variable, `$(…)` or `git -C` in it." if claude else ""),
        (f"- Besides commands that only look at files or move them, you may run the helper, {', '.join(f'`{command}`' for command in GIT)} "
         f"and what was approved, with any arguments: {_unattended.listed(asked['commands'])}. Anything else is refused."
         if asked["commands"] is not None else
         "- Commands run in a sandbox: they write only in this folder" + ("." if asked["network"] else ", and reach no network.")),
        ("- Commit each section once it is proven, on this branch." if claude else
         "- Git's own folder is read-only here, so you cannot commit; the run does it after you. End your last message with a line "
         "`Commit: ` and the message for it, as this repository words them."),
        f"- The run ends at {ends}.",
        *(f"- {note}" for note in notes)]
    return "\n".join(lines) + "\n"


def shown(asked: Mapping[str, Any], root: Path, folder: Path, dollars: float | None) -> str:
    """The very command a session starts with, as the user can read and run it."""
    return (f"cd {shlex.quote(str(root))} && {_output.pretty_command(command(asked, root, folder, dollars))} "
            f"< {shlex.quote(str(folder / _headless.PROMPT))}")


def checks(root: Path, project: Path) -> list[list[str]]:
    """The checks that the project and its plans name, each as the words it always starts with."""
    named = list(_evidence.repository_commands(root, _evidence.evidence_files(root)))
    for unit in _projects.read_manifest(project, []).splits:
        progress = _sections.check_section_progress(project / unit)
        named.append(progress.get("project_config", {}).get("test_command") or "")
        for name in progress.get("sections", []):
            path = project / unit / "sections" / f"{name}.md"
            named += _COMMAND.findall(_markdown.visible_markdown(_storage.read_text(path)) if path.is_file() else "")
    found: list[list[str]] = []
    for text in named:
        with suppress(ValueError):  # A line for a shell: the user can allow what it runs.
            argv = _verification.declared_command(text)[1]
            if argv[0] in ("TODO", "TBD"):  # A plan that is being written.
                continue
            inside = argv[2].rpartition("&& ")[2] if argv[:2] == ["sh", "-c"] and len(argv) == 3 else ""
            found += [argv, _stem(_verification.declared_command(inside)[1])] if inside else [_stem(argv)]
    found += [[argv[0], argv[2]] for argv in found if argv[0] in ("npm", "pnpm", "yarn") and argv[1:] == ["run", "test"]]
    return [command for index, command in enumerate(found) if command not in found[:index]
            and not any(other != command and command[:len(other)] == other for other in found)]


def _stem(argv: list[str]) -> list[str]:
    """A check without what it was run on: `node --test` for `node --test test/cart.test.js`."""
    end = next((index for index, word in enumerate(argv) if index and (word == "--" or re.search(r"[/\\]|\w\.\w", word))), len(argv))
    while end > 2 and argv[end - 1].startswith("-"):
        end -= 1
    return argv[:end]
