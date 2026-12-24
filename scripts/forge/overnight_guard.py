"""Hold a session that nobody watches to what the user approved, whatever else their own settings allow.

Claude Code joins the user's own rules to those of a run, and they gave those rules for the hours when they are there. So
the guard refuses every command that is neither approved nor one that only looks at files or moves them. Codex keeps a
run in its sandbox instead."""
from __future__ import annotations

from collections.abc import Iterator, Mapping
import itertools
from pathlib import Path
import re
import shlex
from typing import TYPE_CHECKING, Any, NamedTuple

from . import output as _output
from . import unattended as _unattended
from . import verification as _verification
from .guard_shell import GuardError, ShellReader

if TYPE_CHECKING:
    from .guard_shell import Shell, Target
    from .guardrails import _Context

EDITS = ("Edit", "MultiEdit", "Write", "NotebookEdit")
# Commands that run no other code and reach nobody. Which files they may touch, the host and the guard's other rules say.
PLAIN = frozenset("""
    : [ [[ awk basename break cal case cat cd chmod cksum cmp column comm command continue cp cut date declare df diff dirname du echo
    egrep env esac exit expand export expr false fgrep file find fmt fold for getopts grep hash head hexdump hostname id jobs join jq
    less let ln local ls lsof md5 md5sum mkdir mktemp more mv nl nproc od paste pgrep popd printenv printf ps pushd pwd read readlink
    readonly realpath return rev rg rm rmdir sed select seq set sha1sum sha256sum shasum shift shopt sleep sort stat strings tac tail
    tee test touch tr tree true type typeset uname uniq unset uptime wait wc which whoami xxd yq
    ac add-content clci clear-content compare-object copy-item cpi del dir erase foreach foreach-object format-list format-table gc
    gci get-childitem get-content get-date get-filehash get-item get-location gi gl group-object join-path md measure-object mi
    move-item new-item ni out-file out-host out-null out-string rd remove-item resolve-path ri sc select select-object select-string
    set-content set-location sl sls sort-object split-path test-path where where-object write-host write-output
""".split())
# These run what follows them, which is judged by itself. `sudo` and `npx` do more than that.
THROUGH = (ShellReader.SHELLS | set(ShellReader.WRAPPERS) | {"find", "eval"}) - {"sudo", "doas", "busybox", *ShellReader.OPEN_WRAPPERS}
# What Git may do here: look, and add to the branch. Everything else could leave the branch, rewrite it or reach others.
GIT = frozenset("""
    add annotate apply blame cat-file check-attr check-ignore commit count-objects describe diff diff-files diff-index diff-tree
    for-each-ref grep help log ls-files ls-tree merge-base mv name-rev range-diff restore rev-list rev-parse revert rm shortlog show
    show-branch show-ref status var version whatchanged
""".split())
LISTING = {"branch": ("--list", "-l", "--contains", "--merged", "--no-merged"), "tag": ("--list", "-l", "--contains", "--merged"),
           "config": ("get", "list", "--get", "--get-all", "--get-regexp"), "remote": ("get-url", "show"), "reflog": ("show",),
           "stash": ("list", "show"), "worktree": ("list",)}
DELETES = ("rm", "del", "erase", "rd", "remove-item", "ri")
GIT_CHANGES = ("add", "apply", "commit", "mv", "restore", "revert", "rm")
ELSEWHERE = ("--git-dir", "--work-tree", "--namespace")  # Options that point Git at another repository.
COPIES, MOVES = ("cp", "copy", "cpi", "copy-item"), ("mv", "move", "mi", "move-item")
WRITES = ("chmod", "ln", "mkdir", "tee", "touch", "md", "new-item", "ni", "out-file", "set-content", "add-content", "sc", "ac",
          "clear-content", "clc", "clci")
ONLY_THE_USER = "only the user can do that. Go on without it, and say so in your last message"


class Beyond(NamedTuple):
    """What a call would do that the run may not, why not, and what to do instead."""
    what: str
    why: str
    how: str


def refused(context: _Context) -> Iterator[tuple[str, str]]:
    """Why this call is beyond the run, and what to do instead: one pair for each reason."""
    approved = _unattended.approval()
    if approved is None:
        return
    if context.tool in EDITS:
        given = context.data.get("file_path") or context.data.get("notebook_path")
        path = context.resolve(given, context.cwd, follow=True) if isinstance(given, str) else None
        if path is None or not _here(context, path):
            yield _elsewhere(context, str(given))[1:]
    elif context.shell_call:
        yield from (found[1:] for found in _commands(context, approved))


def beyond(root: Path, command: str, approved: Mapping[str, Any]) -> list[str]:
    """What in a refused command the run was not approved for: nothing where only the way it was written was refused."""
    from . import guardrails

    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(root)}
    try:
        return list(dict.fromkeys(found.what for found in _commands(guardrails._Context(event, root, "claude"), approved)))
    except GuardError:  # Shell that the guard cannot follow, whatever it runs.
        return []


def _commands(context: _Context, approved: Mapping[str, Any]) -> Iterator[Beyond]:
    allowed, free = approved["commands"] or approved["outside"], approved["commands"] is None  # A sandbox holds the others.
    covered: list[Any] = []
    for shell in context.commands:
        words = [shell.text(index) for index in range(len(shell.argv))]
        if not {_unattended.MARKER, "*"}.isdisjoint(shell.environment) or words[:1] == ["unset"] and _unattended.MARKER in words:
            yield Beyond("env", "a command here keeps the mark that ties it to this run", "leave the environment as it is")
        elif any(_unattended.covers(command, words) or _covers_in_folder(context, shell, command, words) for command in allowed):
            covered += filter(None, shell.argv)  # What `npx` runs for it is approved with it.
            if shell.cwd and not _here(context, shell.cwd):
                yield Beyond(shlex.join(filter(None, words)), f"that command was approved for {context.target}, not for {shell.cwd}",
                             "run it there")
        elif shell.program == "git":
            yield from _git(context, shell)
        elif not (free or not words or shell.program in PLAIN or shell.wrapper and shell.program in THROUGH
                  or any(shell.argv[0] is word for word in covered) or _is_helper(context, shell, approved["helper"])
                  or len(words) == 2 and words[1] in ("--version", "--help") and shell.program == words[0]):
            shown = _verification.redact(_output.pretty_command([word or "…" for word in words[:3]]))
            yield Beyond(shown, f"`{shown}` is not among the commands approved for this run: {_unattended.listed(allowed)}",
                         "the user starts the next run with --allow for it. Nobody can now, so use an approved one, or go on without "
                         "it and say so in your last message")
        if shell.program in DELETES:
            yield from _unsaved(context, shell, approved["unsaved"])
        yield from (_elsewhere(context, target.shown) for target in _changed(context, shell)
                    if target.path and not _here(context, target.path))


def _here(context: _Context, path: str) -> bool:
    return context.inside(path, context.target) or context.in_temp(path) or path.startswith("/dev/")


def _elsewhere(context: _Context, shown: str) -> Beyond:
    return Beyond(f"change {shown}", f"this run changes files only in {context.target}, not {shown}", ONLY_THE_USER)


def _changed(context: _Context, shell: Shell) -> Iterator[Target]:
    """The paths that a command which only looks at files or moves them would change, as far as it names them."""
    from . import guardrails

    named = [values for operator, values in shell.redirects if guardrails._WRITES.fullmatch(operator)]
    if shell.program in MOVES:
        named += itertools.chain(*guardrails._copied(context, shell))
    elif shell.program in COPIES:
        named += guardrails._copied(context, shell)[1]
    elif shell.program in WRITES:
        named += [values for index, values in enumerate(shell.argv) if index and not (shell.text(index) or "").startswith("-")]
    elif shell.program == "sed" and any(re.match(guardrails._CHANGES_WITH["sed"], shell.text(index) or "")
                                        for index in range(1, len(shell.argv))):
        named += guardrails._reader_values(context, shell)
    return (target for values in named for target in context.targets(values, shell.cwd))


def _unsaved(context: _Context, shell: Shell, files: list[str]) -> Iterator[Beyond]:
    """What a delete would take that was here before the run and that Git ignores. A name that ends in a slash is a folder."""
    places = {name: context.path.join(context.target, *name.rstrip("/").split("/")) for name in files}
    for target in (target for values in shell.argv[1:] for target in context.targets(values, shell.cwd)):
        if lost := next((name for name, place in places.items() if target.path and (
                context.inside(place, target.path) or name.endswith("/") and context.inside(target.path, place))), None):
            yield Beyond(f"{shell.program} {lost}", f"Git has no copy of {lost}, so deleting it could not be undone",
                         "the user answers a question about it: save one with `question ask --topic data`, and go on without deleting it")


def _covers_in_folder(context: _Context, shell: Shell, command: list[str], words: list[str | None]) -> bool:
    folder, inner = _unattended.in_folder(command)
    return bool(folder) and _unattended.covers(inner, words) and shell.cwd is not None and (
        context.key(shell.cwd) == context.key(context.resolve(folder, context.target, follow=True) or ""))


def _is_helper(context: _Context, shell: Shell, helper: str) -> bool:
    given = shell.text(1)
    path = context.resolve(given, shell.cwd) if shell.program in ("python3", "python", "py") and given else None
    return path is not None and context.key(path) == context.key(context.resolve(helper, None) or helper)


def _git(context: _Context, shell: Shell) -> Iterator[Beyond]:
    call = context.git_call(shell)
    if call is None or call.command is None:
        return
    words = call.texts()
    if call.command in GIT_CHANGES and (call.lost or not {*call.options}.isdisjoint(ELSEWHERE)
                                        or call.cwd and not context.inside(call.cwd, context.target)):
        yield _elsewhere(context, call.cwd or "another repository")
    elif call.command == "commit":
        if any("hookspath" in option.lower() for option in call.options) or any(map(_rewrites, words)):
            yield Beyond("git commit", "a commit here neither replaces another one nor steps around the project's own checks",
                         "commit without that option")
    elif call.command not in GIT:
        listing = LISTING.get(call.command, ())
        looks = bool(listing) and (words[:1] and words[0] in listing or call.command == "config" and len(words) == 1
                                   or call.command not in ("stash", "worktree") and all(word and word.startswith("-") for word in words))
        if not looks:
            yield Beyond(f"git {call.command}",
                         f"`git {call.command}` could leave this run's branch, change what stands there or reach others",
                         f"{ONLY_THE_USER}. Your own edits you take back with `git restore`")


def _rewrites(word: str | None) -> bool:
    """Whether an option of `git commit` is --amend or --no-verify, in any spelling Git takes."""
    if word is None or not word.startswith("-"):
        return False
    if word.startswith("--"):
        return len(word) > 3 and ("--amend".startswith(word) or "--no-verify".startswith(word) and len(word) > 5)
    flags = word[1:]
    end = next((index for index, letter in enumerate(flags) if letter in "mFCctuS"), len(flags))
    return "n" in flags[:end]
