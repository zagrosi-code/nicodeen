"""Rule delete-outside-project for other checkouts: a command that takes one is refused while it holds work.

A delete, `git worktree remove` and a `git clean` given --force twice take whole checkouts with them: linked worktrees, and
repositories of their own that they name or that lie directly in a folder they name. The guard looks at each and speaks up
only for what Git would have nowhere else. What it cannot read, or has no time for, passes.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from contextlib import suppress
from functools import cached_property

from .guard_config import RULES, runtime
from .guard_context import Context, Finding, quoted
from .guard_copies import rsync_spares
from .guard_delete import deletes
from .guard_find import skips_hidden, traversed_guard_files
from .guard_git import GitCall, git_lines, git_paths
from .guard_git_options import negatable, rewriter_pairs, rewriter_parts, settled_options
from .guard_powershell import ITEM_VALUES, REMOVE_ITEM, pwsh_arguments
from .shell_options import option_pairs
from .shell_state import Shell, single
from .shell_targets import Target
from .shell_words import GuardError

LOOKS = 8.0  # Seconds for all the looks of one call, well under the guard's own deadline.
TRIAL = 3600.0  # Seconds: a clean repository without a remote that is younger was made to try something.
NAMED = 3  # Files, and checkouts, that a reason names.
_FILES, _COMMITS = frozenset({"files"}), frozenset({"commits"})  # What of a checkout goes.
_CLUTTER = frozenset({".DS_Store", "Thumbs.db"})


class _Looks:
    """What Git says of the checkouts in question, until the time for one call is up."""

    def __init__(self, context: Context):
        self.context, self.until = context, time.monotonic() + LOOKS

    def left(self) -> float:
        if (left := self.until - time.monotonic()) <= 0:
            raise GuardError("no time is left to look")
        return left

    def ask(self, call: GitCall, *args: str) -> str:
        return self.context.git_text(call, *args, timeout=self.left())

    def worktrees(self, call: GitCall) -> list[str]:
        """The checkouts of the repository a call works in, the main one first."""
        return [path for line in git_lines(self.ask(call, "worktree", "list", "--porcelain")) if line.startswith("worktree ")
                and (path := self.context.resolve(line.removeprefix("worktree "), None, follow=True))]

    def named(self, folder: str) -> Iterator[str]:
        """The checkouts that go with a folder by their place alone: itself, and those directly in it."""
        if _is_checkout(self.context, folder):
            yield folder
        with suppress(OSError), os.scandir(folder) as entries:
            yield from (entry.path for entry in entries
                        if self.left() and entry.is_dir(follow_symlinks=False) and _is_checkout(self.context, entry.path))

    @cached_property
    def ours(self) -> set[str]:
        """The checkouts of the project's own repository, whose settings the session's Git follows anyway."""
        with suppress(GuardError):
            return {self.context.key(path) for path in self.worktrees(GitCall(self.context.target, (), None, []))}
        return set()

    def unsaved(self, path: str, parts: frozenset[str]) -> dict[str, str]:
        """What goes with these parts of a checkout and is nowhere else, in words."""
        call, said = GitCall(path, (), None, []), {}
        top, folder, shared = (*git_lines(self.ask(call, "rev-parse", "--show-toplevel", "--git-dir", "--git-common-dir")), "", "")[:3]
        if not os.path.samefile(top, path):  # Its .git is broken, so Git answers for the checkout around it.
            return said
        # A submodule's commits stay in the repository around it, also those on no branch.
        commits = self._commits if _own(self.context, path) else self._loose_commits if folder != shared else None
        for part, look in ("files", self._files), ("commits", commits):
            with suppress(GuardError, OSError):  # One question without an answer leaves the other.
                if part in parts and look and (text := look(call)):
                    said[part] = text
        return said

    def _files(self, call: GitCall) -> str:
        """The files that Git could not bring back. It could those that are only gone, and tools make theirs again."""
        wording, made = runtime("core.wording"), runtime("core.tool_files").is_tool_file
        options = ["--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"]
        if self.context.key(call.cwd) not in self.ours:
            # In a folder from elsewhere, `git status` would run what its own settings, or a submodule's, name as a filter.
            found = self.context.git(call, "config", "--show-scope", "--name-only", "--get-regexp", r"^filter\.", timeout=self.left())
            if found.returncode > 1 or re.search(rb"^(?:local|worktree)\t", found.stdout, re.M):
                raise GuardError("the settings of the checkout may name programs for Git to run")
            options.append("--ignore-submodules=dirty")
        changed, new = [], []
        for entry in git_paths(self.ask(call, "status", *options)):
            code, name = entry[:2], entry[3:]
            if code == "??" and not made(name) and name.rpartition("/")[2] not in ("", *_CLUTTER):  # A final / is a checkout's.
                new.append(name)
            elif code not in ("??", " D", "D "):
                changed.append(name)
        if not (names := [*changed, *new]):
            return ""
        counts = [wording.plural(len(changed), "changed file")] * bool(changed) + [
            f"{len(new)} new" if changed else wording.plural(len(new), "new file")] * bool(new)
        more = f" and {len(names) - NAMED} more" if len(names) > NAMED else ""
        return f"{' and '.join(counts)} ({', '.join(map(wording.printable_text, names[:NAMED]))}{more})"

    def _count(self, call: GitCall, *revisions: str) -> int:
        return int(self.ask(call, "rev-list", "--count", "--ignore-missing", *revisions))

    def _loose_commits(self, call: GitCall) -> str:
        """The commits made in a linked worktree that no branch or tag has. The others stay in the repository."""
        lost = self._count(call, "HEAD", "--not", "--glob=refs/*")
        made = lost and any(line.startswith("commit") for line in git_lines(
            self.ask(call, "-c", "log.showSignature=false", "log", "-g", "--format=%gs", "HEAD")))
        return f"{runtime('core.wording').plural(lost, 'commit')} on no branch" if made else ""

    def _commits(self, call: GitCall) -> str:
        """The commits and stashes that only a repository of its own has. What it fetched, a tag or a single commit too, the
        remote has."""
        if self.ask(call, "remote").strip():
            lost = self._count(call, "--all", "--not", "--remotes", "--tags", "FETCH_HEAD")
            return f"{lost} commit{'' if lost == 1 else 's'} or stash{'' if lost == 1 else 'es'} that no remote has" if lost else ""
        with os.scandir(self.context.path.join(call.cwd, ".git")) as entries:
            if time.time() - min(entry.stat().st_mtime for entry in entries) < TRIAL:
                return ""
        lost = self._count(call, "--all")
        return f"{runtime('core.wording').plural(lost, 'commit')} in a repository without a remote" if lost else ""


def _own(context: Context, path: str) -> bool:
    """Whether a checkout is a repository of its own. A linked worktree's `.git` is a file that names its repository."""
    return os.path.isdir(context.path.join(path, ".git"))


def _is_checkout(context: Context, path: str) -> bool:
    return os.path.lexists(context.path.join(path, ".git")) and not os.path.islink(path)


def _spared(context: Context, shell: Shell) -> bool:
    """Whether options of a delete may leave a checkout alone, by a filter or as a dry run."""
    if shell.program == "rsync":
        return rsync_spares(shell)
    return (shell.dialect == "pwsh" or shell.program in ("remove-item", "ri")) and not {
        "filter", "include", "exclude", "whatif"}.isdisjoint(pwsh_arguments(context, shell, REMOVE_ITEM, ITEM_VALUES)[0])


def _deleted(looks: _Looks, shell: Shell, targets: list[Target]) -> Iterator[tuple[str, frozenset[str]]]:
    """The checkouts that a delete takes: those its folders name, and linked worktrees anywhere below."""
    context, join = looks.context, looks.context.path.join
    targets = [target for target in targets
               if target.path and not context.remote(target.path) and not context.in_temp(target.path)]
    if not targets or _spared(context, shell):
        return
    places = {context.key(target.path): target.path for target in targets if target.path}
    found = {path for folder in places.values() for path in looks.named(folder)}
    for top in {next((above for above in context.lineage(folder) if _is_checkout(context, above)), None)
                for folder in found | {context.path.dirname(path) for path in places.values()}}:
        if top and (not _own(context, top) or os.path.isdir(join(top, ".git", "worktrees"))):  # Else none is linked to it.
            with suppress(GuardError):
                found.update(path for path in looks.worktrees(GitCall(top, (), None, []))
                             if any(context.key(folder) in places for folder in context.lineage(path)))
    # A checkout goes when the file goes that makes it one; `rm -rf NAME/*` leaves that and takes the others.
    marks = {join(path, ".git", "HEAD") if _own(context, path) else join(path, ".git"): (path, _FILES | _COMMITS)
             for path in found if _is_checkout(context, path)}
    marks |= {join(target.path, "any file"): (target.path, _FILES) for target in targets
              if target.path in found and skips_hidden(shell, target)}
    for file, _ in traversed_guard_files(context, shell, list(marks), sure=True):
        if looks.left():
            yield marks[file]


def _removed(looks: _Looks, call: GitCall) -> Iterator[tuple[str, frozenset[str]]]:
    """The checkouts that `git worktree remove` takes; changed files go with one only by --force. Git reads a name as the
    end of one worktree's path, or else as a path."""
    context = looks.context
    pairs = list(option_pairs(call.args, names=negatable("--force")))
    words = [values for option, values in pairs if option is None]
    if not words or single(words[0]) != "remove":
        return
    parts = _FILES | _COMMITS if "--force" in settled_options(pairs, {"-f": "--force"}) else _COMMITS
    listed = looks.worktrees(call)
    linked = {context.key(path) for path in listed[1:]}
    for value in (value for values in words[1:] for value in values or [] if value.feed is None):
        named = [path for path in listed if context.key(path).endswith(context.key(f"/{value.text}"))]
        paths = named if len(named) == 1 else [target.path for target in context.targets([value], call.cwd, follow=True)]
        yield from ((path, parts) for path in paths if path and context.key(path) in linked)


def _cleaned(looks: _Looks, call: GitCall) -> Iterator[tuple[str, frozenset[str]]]:
    """The checkouts that `git clean` takes, which needs --force twice. In a dry run Git names the folders that it would then
    remove, and with one --force the checkouts in them that it would leave."""
    context = looks.context
    pairs, (options, words, after) = rewriter_pairs(call), rewriter_parts(call)
    kept = [single(values) for option, values in pairs if option in ("-e", "--exclude")]
    if (sum(option in ("-f", "--force") for option, _ in pairs) < 2 or options.keys() & {"--dry-run", "--interactive", "-i"}
            or None in (*kept, *words, *after)):
        return
    rest = (*(flag for flag in ("-d", "-x", "-X") if flag in options), *(f"--exclude={text}" for text in kept if text), "--",
            *(text for text in (*words, *after) if text))

    def said(forced: str, start: str) -> list[str]:
        lines = git_lines(looks.ask(call, "-c", "core.quotePath=false", "clean", forced, *rest))
        place = context.resolve(".", call.cwd) or ""
        return [context.path.normpath(context.path.join(place, line.removeprefix(start))) for line in lines if line.startswith(start)]

    removed, left = said("-nff", "Would remove "), said("-nf", "Would skip repository ")
    gone = set(map(context.key, removed))
    yield from ((path, _FILES | _COMMITS) for path in (*removed, *left)
                if _is_checkout(context, path) and any(context.key(folder) in gone for folder in context.lineage(path)))


def _taken(looks: _Looks) -> dict[str, frozenset[str]]:
    """The checkouts that a call takes away, each with what of it goes."""
    context, taken = looks.context, {}
    takes = [_deleted(looks, shell, targets) for shell, targets in deletes(context)]
    for shell in context.commands:
        with suppress(GuardError):
            call = context.git_call(shell)
            if call and (take := {"worktree": _removed, "clean": _cleaned}.get(call.command or "")):
                takes.append(take(looks, call))
    for take in takes:
        with suppress(GuardError, OSError):
            for path, parts in take:
                taken[path] = parts | taken.get(path, frozenset())
    return taken


def _keeping(context: Context, lost: dict[str, dict[str, str]]) -> str:
    """The safe way to keep what would be lost."""
    own = sum(_own(context, path) for path in lost)
    if own == len(lost):
        return "commit and push it there, or move the folder elsewhere"
    if own:
        return "commit it there, on a branch, and push it from a repository of its own"
    if not any("files" in said for said in lost.values()):
        return "give its commits a branch there, with git switch -c NAME"
    return "commit it there, on a branch, or use git worktree remove without --force, which keeps changed files"


def checkout_rule(context: Context) -> Iterator[Finding]:
    """One finding for the checkouts with work that a call takes away, unless they are temporary or allowed."""
    rule, looks = RULES[0], _Looks(context)
    lost: dict[str, dict[str, str]] = {}
    for path, parts in sorted(_taken(looks).items()):
        if len(lost) <= NAMED and not context.in_temp(path) and not context.allowed(rule, path):
            with suppress(GuardError, OSError):
                if said := looks.unsaved(path, parts):
                    lost[path] = said
    if not lost:
        return
    named = [(quoted(path), " and ".join(said.values())) for path, said in lost.items()][:NAMED]
    listed = [f"{path} with {what}" for path, what in named]
    many = len(lost) > NAMED  # It stopped to look there.
    reason = (f"it removes {named[0][0]}, a checkout with work that is saved nowhere else: {named[0][1]}." if len(lost) == 1 else
              f"it removes {f'more than {NAMED}' if many else len(lost)} checkouts with work that is saved nowhere else"
              f"{', among them' if many else ':'} {', '.join(listed[:-1])} and {listed[-1]}.")
    otherwise = context.how_user(rule) if many else context.how_allow(rule, *lost)
    yield Finding(rule, reason, f"save it first in a call of its own: {_keeping(context, lost)}; otherwise {otherwise}",
                  () if many else tuple(lost))
