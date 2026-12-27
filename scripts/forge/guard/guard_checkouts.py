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

from .guard_config import RULES, runtime
from .guard_context import Context, Finding, acts, quoted
from .guard_delete import deleted_targets
from .guard_find import traversed_guard_files
from .guard_git import GitCall, git_lines, git_paths
from .guard_git_options import negatable, rewriter_pairs, rewriter_parts, settled_options
from .shell_options import option_pairs
from .shell_state import Shell, single
from .shell_words import GuardError

LOOKS = 8.0  # Seconds for all the looks of one call, well under the guard's own deadline.
TRIAL = 3600.0  # Seconds: a clean repository without a remote that is younger was made to try something.
NAMED = 3  # Files, and checkouts, that a reason names.
_SPARES = re.compile(r"--?(?:cvs-)?(?:exc|inc|fil)", re.I)  # Options of rsync and Remove-Item that may leave a checkout out.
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

    def unsaved(self, path: str, files: bool) -> str:
        """What goes with a checkout and is nowhere else, in words: changed and new files, if `files` go, and commits."""
        call = GitCall(path, (), None, [])
        said = [self._files(call)] if files else []
        said.append(self._commits(call, path) if _own(self.context, path) else self._loose_commits(call))
        return " and ".join(filter(None, said))

    def _files(self, call: GitCall) -> str:
        """The files that Git could not bring back. It could those that are only gone, and tools make theirs again."""
        wording, made = runtime("core.wording"), runtime("core.tool_files").is_tool_file
        changed, new = [], []
        for entry in git_paths(self.ask(call, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")):
            code, name = entry[:2], entry[3:]
            if code == "??" and not made(name) and name.rpartition("/")[2] not in _CLUTTER:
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
        made = lost and any(line.startswith("commit") for line in git_lines(self.ask(call, "log", "-g", "--format=%gs", "HEAD")))
        return f"{runtime('core.wording').plural(lost, 'commit')} on no branch" if made else ""

    def _commits(self, call: GitCall, path: str) -> str:
        """The commits and stashes that only a repository of its own has. What it fetched, a tag or a single commit too, the
        remote has."""
        if self.ask(call, "remote").strip():
            lost = self._count(call, "--all", "--not", "--remotes", "--tags", "FETCH_HEAD")
            return f"{lost} commit{'' if lost == 1 else 's'} or stash{'' if lost == 1 else 'es'} that no remote has" if lost else ""
        with os.scandir(self.context.path.join(path, ".git")) as entries:
            if time.time() - min(entry.stat().st_mtime for entry in entries) < TRIAL:
                return ""
        lost = self._count(call, "--all")
        return f"{runtime('core.wording').plural(lost, 'commit')} in a repository without a remote" if lost else ""


def _own(context: Context, path: str) -> bool:
    """Whether a checkout is a repository of its own. A linked worktree's `.git` is a file that names its repository."""
    return os.path.isdir(context.path.join(path, ".git"))


def _is_checkout(context: Context, path: str) -> bool:
    return os.path.lexists(context.path.join(path, ".git")) and not os.path.islink(path)


def _deleted(looks: _Looks, shell: Shell) -> Iterator[str]:
    """The checkouts that a delete takes: those its folders name, and linked worktrees anywhere below."""
    context, join = looks.context, looks.context.path.join
    if any(_SPARES.match(shell.text(index) or "") for index in range(1, len(shell.argv))):
        return
    places = {context.key(target.path): target.path for target in deleted_targets(context, shell)
              if target.path and not context.remote(target.path) and not context.in_temp(target.path)}
    found = {path for folder in places.values() for path in looks.named(folder)}
    for top in {next((above for above in context.lineage(folder) if _is_checkout(context, above)), None)
                for folder in found | {context.path.dirname(path) for path in places.values()}}:
        if top and (not _own(context, top) or os.path.isdir(join(top, ".git", "worktrees"))):  # Else none is linked to it.
            with suppress(GuardError):
                found.update(path for path in looks.worktrees(GitCall(top, (), None, []))
                             if any(context.key(folder) in places for folder in context.lineage(path)))
    # A checkout goes when the file goes that makes it one.
    files = {join(path, ".git", "HEAD") if _own(context, path) else join(path, ".git"): path
             for path in found if _is_checkout(context, path)}
    for file, _ in traversed_guard_files(context, shell, list(files), sure=True) if files else ():
        yield files[file]


def _removed(looks: _Looks, call: GitCall) -> Iterator[tuple[str, bool]]:
    """The checkouts that `git worktree remove` takes, each with whether its changed files go too, which needs --force.
    Git reads a name as the end of one worktree's path, or else as a path."""
    context = looks.context
    pairs = list(option_pairs(call.args, names=negatable("--force")))
    words = [values for option, values in pairs if option is None]
    if not words or single(words[0]) != "remove":
        return
    listed = looks.worktrees(call)
    linked = {context.key(path): path for path in listed[1:]}
    for value in (value for values in words[1:] for value in values or [] if value.feed is None):
        named = [path for path in listed if context.key(path).endswith(context.key(f"/{value.text}"))]
        paths = named if len(named) == 1 else [target.path for target in context.targets([value], call.cwd, follow=True)]
        for path in filter(None, paths):
            if context.key(path) in linked:
                yield path, "--force" in settled_options(pairs, {"-f": "--force"})


def _cleaned(looks: _Looks, call: GitCall) -> Iterator[str]:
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
    removed, left = ([path for line in git_lines(looks.ask(call, "-c", "core.quotePath=false", "clean", forced, *rest))
                      if line.startswith(says) and (path := context.resolve(line.removeprefix(says), call.cwd))]
                     for forced, says in (("-nff", "Would remove "), ("-nf", "Would skip repository ")))
    gone = set(map(context.key, removed))
    yield from (path for path in (*removed, *left)
                if _is_checkout(context, path) and any(context.key(folder) in gone for folder in context.lineage(path)))


def _taken(looks: _Looks, shell: Shell) -> Iterator[tuple[str, bool]]:
    """The checkouts that one command takes away, each with whether its changed files go too."""
    call = looks.context.git_call(shell)
    if call is None:
        yield from ((path, True) for path in _deleted(looks, shell))
    elif call.command == "worktree":
        yield from _removed(looks, call)
    elif call.command == "clean":
        yield from ((path, True) for path in _cleaned(looks, call))


def checkout_rule(context: Context) -> Iterator[Finding]:
    """One finding for all the checkouts with work that a call takes away, unless they are temporary or allowed."""
    rule, looks, taken, lost = RULES[0], _Looks(context), {}, {}
    for shell in filter(acts, context.commands):
        with suppress(GuardError, OSError):
            for path, files in _taken(looks, shell):
                taken[path] = files or taken.get(path, False)
    for path, files in sorted(taken.items()):
        if not context.in_temp(path) and not context.allowed(rule, path):
            with suppress(GuardError, OSError):
                if what := looks.unsaved(path, files):
                    lost[path] = what
    if not lost:
        return
    own = sum(_own(context, path) for path in lost)
    first = ("commit and push it there" if own == len(lost) else "commit it there, on a branch" + (
        ", and push it from a repository of its own" if own else
        ", or use git worktree remove without --force, which keeps changed files"))
    named = [f"{quoted(path)} with {what}" for path, what in list(lost.items())[:NAMED]] + (
        [f"{len(lost) - NAMED} more"] if len(lost) > NAMED else [])
    (path, what), = list(lost.items())[:1]
    reason = (f"it removes {quoted(path)}, a checkout with work that is saved nowhere else: {what}." if len(lost) == 1 else
              f"it removes {len(lost)} checkouts with work that is saved nowhere else: {', '.join(named[:-1])} and {named[-1]}.")
    yield Finding(rule, reason, f"save it first in a call of its own: {first}; otherwise {context.how_allow(rule, *lost)}", tuple(lost))
