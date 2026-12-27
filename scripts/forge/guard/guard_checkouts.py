"""Rule delete-outside-project for other checkouts: a command that takes one is refused while it holds work.

A delete, `git worktree remove` and a `git clean` given --force twice take whole checkouts with them: linked worktrees, and
repositories of their own that they name or that lie directly in a folder they name. `git rm --force` empties submodules. The
guard looks at each and speaks up only for what Git would have nowhere else. What it cannot read, or has no time for, passes.
"""

from __future__ import annotations

import filecmp
import os
import re
import time
from collections.abc import Iterable, Iterator
from contextlib import suppress
from functools import cached_property

from .guard_config import RULES, runtime
from .guard_context import Context, Finding, names_same_file, quoted
from .guard_copies import rsync_spares
from .guard_delete import deletes
from .guard_find import traversed_guard_files
from .guard_git import GitCall, git_lines, git_paths
from .guard_git_options import GIT_RM_ALIASES, GIT_RM_NAMES, negatable, rewriter_pairs, rewriter_parts, settled_options
from .guard_powershell import ITEM_VALUES, REMOVE_ITEM, pwsh_arguments
from .shell_options import option_pairs
from .shell_state import Shell, single
from .shell_targets import Target
from .shell_words import GuardError

LOOKS = 8.0  # Seconds for all the looks of one call, well under the guard's own deadline.
TRIAL = 3600.0  # Seconds: a clean repository without a remote that is younger was made to try something.
NAMED, NAME = 3, 80  # Files, and checkouts, that a reason names, and the characters of a file's name.
COMPARED = 1 << 26  # Bytes: a larger file isn't read to see whether the project has it too.
_FILES, _COMMITS = frozenset({"files"}), frozenset({"commits"})  # What of a checkout goes.
_WHOLE = _FILES | _COMMITS
_ANY = "\x7f" * 9  # Stands for a file or folder of any name. Only a pattern that means every name matches it.
_CLUTTER = frozenset({".DS_Store", "Thumbs.db"})
# How a reflog tells of a commit that was there before, and of a clean merge. One that came in any other way was made there.
_MOVED = re.compile(r"(?:clone|checkout|reset|[Bb]ranch|fetch)\b|(?:merge|pull)\b.*: Fast-forward")
_TRIED = re.compile(rf"{_MOVED.pattern}|(?:merge|pull)\b.*: (?:Merge made by|In-index merge)|$")  # A new worktree's first entry is empty.
_IN_WORKTREE = re.compile(r"[/\\]worktrees[/\\][^/\\]+[/\\]modules[/\\]")  # Where the submodules of a linked worktree have their repositories.


class _Looks:
    """What Git says of the checkouts in question, until the time for one call is up."""

    def __init__(self, context: Context):
        self.context, self.until = context, time.monotonic() + LOOKS
        self.gone: dict[str, list[Shell | None]] = {}  # The folders that the call names, each with the deletes that do, or None for Git's.

    def left(self) -> float:
        if (left := self.until - time.monotonic()) <= 0:
            raise GuardError("no time is left to look")
        return left

    def ask(self, place: str | GitCall, *args: str, data: bytes | None = None) -> str:
        """What Git says in a folder, or where a command calls it."""
        call = place if isinstance(place, GitCall) else GitCall(place, (), None, [])
        return self.context.git_text(call, *args, data=data, timeout=self.left())

    def name(self, folders: Iterable[str], shell: Shell | None = None) -> None:
        for folder in folders:
            self.gone.setdefault(self.context.key(folder), []).append(shell)

    def reached(self, shell: Shell, paths: list[str]) -> set[str]:
        """Which of these paths a delete surely takes."""
        return {path for path, _ in traversed_guard_files(self.context, shell, paths, sure=True)}

    def takes(self, path: str) -> bool:
        """Whether the call takes a path, by itself or with a folder above it."""
        return any(shell is None or self.reached(shell, [path]) for folder in self.context.lineage(path)
                   for shell in self.gone.get(self.context.key(folder), ()))

    def worktrees(self, place: str | GitCall) -> list[str]:
        """The checkouts of the repository that a folder or a call belongs to, the main one first."""
        return [path for line in git_lines(self.ask(place, "worktree", "list", "--porcelain")) if line.startswith("worktree ")
                and (path := self.context.resolve(line.removeprefix("worktree "), None, follow=True))]

    def within(self, folders: Iterable[str], shell: Shell | None = None) -> set[str]:
        """The checkouts that go with folders: linked worktrees at any depth, and others that lie directly in one of the
        folders or in a checkout that goes."""
        context, found, tops = self.context, set[str](), set[str | None]()
        places = {context.key(folder): folder for folder in folders}
        self.name(places.values(), shell)
        places = {key: folder for key, folder in places.items() if os.path.isdir(folder) and not os.path.islink(folder)}

        def add(paths: Iterable[str]) -> None:
            for path in paths:
                if self.left() and path not in found and _is_checkout(context, path):
                    found.add(path)
                    add(_folders_in(path))

        for folder in places.values():
            add((folder, *_folders_in(folder)))
        for folder in {*found, *map(context.path.dirname, places.values())}:
            tops.add(next((above for above in context.lineage(folder) if _is_checkout(context, above)), None))
        for top in tops - {None}:
            if top and (not _own(context, top) or os.path.isdir(context.path.join(top, ".git", "worktrees"))):  # Else none is linked to it.
                with suppress(GuardError):
                    add(path for path in self.worktrees(top) if any(context.key(above) in places for above in context.lineage(path)))
        return found

    @cached_property
    def ours(self) -> set[str]:
        """The checkouts of the project's own repository, whose settings the session's Git follows anyway."""
        with suppress(GuardError):
            return {self.context.key(path) for path in self.worktrees(self.context.target)}
        return set()

    @cached_property
    def home(self) -> str | None:
        """The checkout that the project is in."""
        return self.context.toplevel(self.context.target)

    def status(self, path: str, *options: str) -> str:
        """`git status` of a checkout. In one from elsewhere it would run what its own settings, or a submodule's, name as a
        filter."""
        if self.context.key(path) in self.ours:
            return self.ask(path, "status", *options)
        found = self.context.git(GitCall(path, (), None, []), "config", "--show-scope", "--name-only", "--get-regexp", r"^filter\.",
                                 timeout=self.left())
        if found.returncode > 1 or re.search(rb"^(?:local|worktree)\t", found.stdout, re.M):
            raise GuardError("the settings of the checkout may name programs for Git to run")
        return self.ask(path, "status", *options, "--ignore-submodules=dirty")

    def unsaved(self, path: str, parts: frozenset[str]) -> tuple[dict[str, str], list[str]]:
        """What goes with these parts of a checkout and isn't saved, in words, and the safe ways to go on."""
        said: dict[str, str] = {}
        above, folder, shared = (*git_lines(self.ask(path, "rev-parse", "--show-cdup", "--git-dir", "--git-common-dir")), "", "")[:3]
        if above:  # Its .git is broken, so Git answers for the checkout around it.
            return said, []
        join, linked = self.context.path.join, folder != shared
        # The repository around a submodule keeps its commits, also those on no branch, unless it goes too, or the linked worktree.
        goes = not linked and (self.takes(join(path, folder, "HEAD")) or _IN_WORKTREE.search(folder) is not None and any(
            _is_checkout(self.context, tree) and self.takes(join(tree, ".git"))
            for tree in self.context.lineage(self.context.path.dirname(path))))
        whole = _FILES <= parts
        files = self._files if whole else self._staged if goes else None
        commits = None if _COMMITS.isdisjoint(parts) else self._loose_commits if linked else self._commits if goes else None
        for part, look in ("files" if whole else "staged", files), ("commits", commits):
            with suppress(GuardError, OSError):  # One question without an answer leaves the other.
                if look and (text := look(path)):
                    said[part] = text
        if linked and "files" not in said:
            return said, ["give its commits a branch there, with git switch -c NAME"]
        if goes:
            return said, ["move the folder elsewhere"] * (_own(self.context, path) and whole) + ["commit and push it there"]
        return said, ["commit it there, on a branch"] + ["use git worktree remove without --force, which keeps changed files"] * linked

    def _staged(self, path: str) -> str:
        """The files staged in another version than the one beside it, which only .git has."""
        return self._files(path, beside=False)

    def _files(self, path: str, beside: bool = True) -> str:
        """The files that neither Git nor the project has as they are. Tools make theirs again."""
        wording, made = runtime("core.wording"), runtime("core.tool_files").is_tool_file
        changed, new = [], []
        for entry in git_paths(self.status(path, "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")):
            code, name = entry[:2], entry[3:]
            if code in (" D", "D ") or code == "??" and (made(name) or name.rpartition("/")[2] in ("", *_CLUTTER)
                                                         or os.path.islink(self.context.path.join(path, name))):
                continue  # Git has the first, a final / is a checkout's, and a link holds nothing itself.
            staged = code != "??" and " " not in code  # Staged in another version than the file beside it.
            if staged or beside and not self._copied(path, name):
                (new if code == "??" else changed).append(name)
        if not (names := [*changed, *new]):
            return ""
        counts = [wording.plural(len(changed), "changed file" if beside else "staged file")] * bool(changed) + [
            f"{len(new)} new" if changed else wording.plural(len(new), "new file")] * bool(new)
        more = f" and {len(names) - NAMED} more" if len(names) > NAMED else ""
        shown = ", ".join(quoted(name if len(name) <= NAME else f"{name[:NAME]}…") for name in names[:NAMED])
        return f"{' and '.join(counts)} ({shown}{more})"

    def _copied(self, path: str, name: str) -> bool:
        """Whether the project has the same file and keeps it, as when a session tries its new test on an older state."""
        here, there = (self.context.path.join(folder, name) for folder in (path, self.home or path))
        with suppress(OSError):
            return (time.monotonic() < self.until and os.path.getsize(here) <= COMPARED and not os.path.samefile(here, there)
                    and filecmp.cmp(here, there, shallow=False) and not self.takes(there))
        return False

    def _count(self, path: str, *revisions: str, data: bytes | None = None) -> int:
        return int(self.ask(path, "rev-list", "--count", "--ignore-missing", *revisions, data=data))

    def _log(self, path: str, *what: str) -> list[list[str]]:
        """The entries of reflogs, the newest first: the ref, the commit and how it came there. None where Git can't tell."""
        with suppress(GuardError):
            return [line.split("\t", 2) for line in git_lines(self.ask(
                path, "-c", "log.showSignature=false", "-c", "log.date=default", "log", "-g", "--format=%gD%x09%H%x09%gs", *what))]
        return []

    def _made(self, path: str, log: list[list[str]], known: re.Pattern[str], *kept: str) -> bool:
        """Whether a commit was made here, as the log doesn't tell of it in a `known` way, and nothing of `kept` has it."""
        made = "".join(f"{commit}\n" for ref, commit, how in log if not ref.startswith("refs/stash@") and not known.match(how))
        return bool(made) and self._count(path, "--stdin", "--not", *kept, data=made.encode()) > 0

    def _loose_commits(self, path: str) -> str:
        """The commits made in a linked worktree that no branch or tag has. The others stay in the repository. A clean merge is
        made to see whether two fit."""
        lost = self._count(path, "HEAD", "--not", "--glob=refs/*")
        made = lost and self._made(path, self._log(path, "HEAD"), _TRIED, "--glob=refs/*")
        return f"{runtime('core.wording').plural(lost, 'commit')} on no branch" if made else ""

    def _commits(self, path: str) -> str:
        """The commits and stashes that only a repository of its own has. What it fetched, a tag or a single commit too, the
        remote has."""
        if not (remote := bool(self.ask(path, "remote").strip())):
            with os.scandir(self.context.path.join(path, ".git")) as entries:
                if time.time() - min(entry.stat().st_mtime for entry in entries) < TRIAL:
                    return ""
        kept = ("--remotes", "--tags", "FETCH_HEAD") if remote else ()
        lost, log = self._count(path, "--exclude=refs/stash", "--all", "--not", *kept), self._log(path, "--exclude=refs/remotes/*", "--all")
        if any(ref.startswith("HEAD@") and how.startswith("clone: ") for ref, _, how in log) and not self._made(path, log, _MOVED, *kept):
            lost = 0  # The log goes back to the clone, so they came from elsewhere, such as a pull request's.
        stashes = sum(ref.startswith("refs/stash@") for ref, _, _ in log)
        what = [runtime("core.wording").plural(lost, "commit")] * bool(lost) + [f"{stashes} stash{'' if stashes == 1 else 'es'}"] * bool(stashes)
        return f"{' and '.join(what)} {'that no remote has' if remote else 'in a repository without a remote'}" if what else ""


def _own(context: Context, path: str) -> bool:
    """Whether a checkout is a repository of its own. A linked worktree's `.git` is a file that names its repository."""
    return os.path.isdir(context.path.join(path, ".git"))


def _is_checkout(context: Context, path: str) -> bool:
    return os.path.lexists(context.path.join(path, ".git")) and not os.path.islink(path)


def _folders_in(folder: str) -> list[str]:
    with suppress(OSError), os.scandir(folder) as entries:
        return [entry.path for entry in entries if entry.is_dir(follow_symlinks=False)]
    return []


def _spared(context: Context, shell: Shell) -> bool:
    """Whether options of a delete may leave a checkout alone, by a filter or as a dry run."""
    if shell.program == "rsync":
        return rsync_spares(shell)
    return (shell.dialect == "pwsh" or shell.program in ("remove-item", "ri")) and not {
        "filter", "include", "exclude", "whatif"}.isdisjoint(pwsh_arguments(context, shell, REMOVE_ITEM, ITEM_VALUES)[0])


def _deleted(looks: _Looks, shell: Shell, targets: list[Target]) -> Iterator[tuple[str, frozenset[str]]]:
    """What a delete takes of checkouts, where the guard can tell what it reaches."""
    context, join = looks.context, looks.context.path.join
    paths = [target.path for target in targets
             if target.path and not context.remote(target.path) and not context.in_temp(target.path)]
    if not paths or _spared(context, shell):
        return
    found = looks.within(paths, shell)
    bare = {folder for folder, name in map(context.path.split, paths) if name == ".git" and _is_checkout(context, folder)}
    heads = {path: join(path, ".git", "HEAD") if _own(context, path) else join(path, ".git") for path in found | bare}
    files = {path: {join(path, _ANY), join(path, _ANY, _ANY)} for path in found}  # At the top alone it takes a part.
    reached = looks.reached(shell, [*heads.values(), *(mark for marks in files.values() for mark in marks)])
    for path, head in heads.items():
        parts = [_FILES] * (path in files and files[path] <= reached) + [_COMMITS] * (head in reached)  # `rm -rf NAME/*` leaves .git.
        if parts and looks.left():
            yield path, frozenset().union(*parts)


def _removed(looks: _Looks, shell: Shell, call: GitCall) -> Iterator[tuple[str, frozenset[str]]]:
    """The checkouts that `git worktree remove` takes, with those in them. Without --force it leaves one that isn't clean.
    Git reads a name as the end of one worktree's path, or else as a path."""
    context = looks.context
    pairs = list(option_pairs(call.args, names=negatable("--force")))
    words = [values for option, values in pairs if option is None]
    if not words or single(words[0]) != "remove":
        return
    forced = "--force" in settled_options(pairs, {"-f": "--force"})
    listed = looks.worktrees(call)
    gone = {path for path, _ in traversed_guard_files(context, shell, listed[1:], sure=True)}  # Handed over by a find.
    for value in (value for values in words[1:] for value in values or [] if value.feed is None):
        end, keys = context.key(f"/{value.text}"), {path: context.key(path) for path in listed}
        named = [path for path in listed if keys[path].endswith(end)] or [  # As on a disk that ignores case.
            path for path in listed if keys[path].casefold().endswith(end.casefold())]
        paths = named if len(named) == 1 else [target.path for target in context.targets([value], call.cwd, follow=True)]
        gone.update(tree for tree in listed[1:] if any(path and names_same_file(context, path, tree) for path in paths))
    yield from ((path, _WHOLE) for path in looks.within(
        path for path in gone if forced or not looks.status(path, "--porcelain", "--ignore-submodules=none")))


def _emptied(looks: _Looks, shell: Shell, call: GitCall) -> Iterator[tuple[str, frozenset[str]]]:
    """The submodules that `git rm` and `git submodule deinit` empty, which take --force for one that isn't clean. Git tells
    which ones the words mean."""
    context = looks.context
    pairs = list(option_pairs(call.args, names=GIT_RM_NAMES))
    options, words = settled_options(pairs, GIT_RM_ALIASES), [values for option, values in pairs if option is None]
    if "--force" not in options or options.keys() & {"--cached", "--dry-run"} or call.command == "submodule" and (
            not words or single(words.pop(0)) != "deinit"):
        return
    named = [value.text for values in words for value in values or [] if value.feed is None] or [":/"] * ("--all" in options)
    listed = git_paths(looks.ask(call, "ls-files", "--stage", "-z", "--", *named)) if named else []
    place = context.resolve(".", call.cwd) or ""
    paths = [context.path.normpath(context.path.join(place, entry.partition("\t")[2])) for entry in listed if entry.startswith("160000 ")]
    yield from ((path, _FILES) for path in looks.within(paths) if not _own(context, path))


def _cleaned(looks: _Looks, shell: Shell, call: GitCall) -> Iterator[tuple[str, frozenset[str]]]:
    """The checkouts that `git clean` takes, which needs --force twice. In a dry run Git names the folders that it would then
    remove, and with one --force the checkouts in them that it would leave."""
    context, texts = looks.context, call.texts()
    pairs, options = rewriter_pairs(call), rewriter_parts(call)[0]
    kept = [single(values) for option, values in pairs if option in ("-e", "--exclude")]
    words = [values for option, values in pairs if option is None] + (call.args[texts.index("--") + 1:] if "--" in texts else [])
    if (sum(option in ("-f", "--force") for option, _ in pairs) < 2 or options.keys() & {"--dry-run", "--interactive", "-i"}
            or None in kept or any(values is None or any(value.feed is not None for value in values) for values in words)):
        return
    rest = (*(flag for flag in ("-d", "-x", "-X") if flag in options), *(f"--exclude={text}" for text in kept if text), "--",
            *(value.text for values in words for value in values or []))

    def said(forced: str, start: str) -> list[str]:
        lines = git_lines(looks.ask(call, "-c", "core.quotePath=false", "clean", forced, *rest))
        place = context.resolve(".", call.cwd) or ""
        return [context.path.normpath(context.path.join(place, line.removeprefix(start))) for line in lines if line.startswith(start)]

    removed, left = said("-nff", "Would remove "), said("-nf", "Would skip repository ")
    looks.name(removed)
    yield from ((path, _WHOLE) for path in looks.within(
        path for path in (*removed, *left) if _is_checkout(context, path) and looks.takes(path)))


def _taken(looks: _Looks) -> dict[str, frozenset[str]]:
    """The checkouts that a call takes away, each with what of it goes."""
    context, taken = looks.context, {}
    takes = [_deleted(looks, shell, targets) for shell, targets in deletes(context)]
    for shell in context.commands:
        with suppress(GuardError):
            call = context.git_call(shell)
            if call and (take := {"worktree": _removed, "clean": _cleaned, "rm": _emptied, "submodule": _emptied}.get(call.command or "")):
                takes.append(take(looks, shell, call))
    for take in takes:
        with suppress(GuardError, OSError):
            for path, parts in take:
                taken[path] = parts | taken.get(path, frozenset())
    return taken


def checkout_rule(context: Context) -> Iterator[Finding]:
    """One finding for the checkouts with work that a call takes away, unless they are temporary or allowed."""
    rule, looks = RULES[0], _Looks(context)
    lost: dict[str, tuple[dict[str, str], list[str]]] = {}
    taken = _taken(looks)
    for path, parts in sorted(taken.items()):
        if len(lost) <= NAMED and not context.in_temp(path) and not context.allowed(rule, path):
            with suppress(GuardError, OSError):
                if (found := looks.unsaved(path, parts))[0]:
                    lost[path] = found
    if not lost:
        return
    named = [("the .git of " * (taken[path] == _COMMITS) + quoted(path), " and ".join(said.values())) for path, (said, _) in lost.items()][:NAMED]
    listed = [f"{path} with {what}" for path, what in named]
    many = len(lost) > NAMED  # It stopped to look there.
    reason = (f"it removes {named[0][0]}, a checkout with unsaved work: {named[0][1]}." if len(lost) == 1 else
              f"it removes {f'more than {NAMED}' if many else len(lost)} checkouts with unsaved work"
              f"{', among them' if many else ':'} {', '.join(listed[:-1])} and {listed[-1]}.")
    ways = next(iter(lost.values()))[1] if len({tuple(ways) for _, ways in lost.values()}) == 1 else [
        "commit it there, on a branch, and push it from a repository of its own"]
    if any("files" in said for said, _ in lost.values()):
        ways = [*ways, "delete there, by name, what nobody needs"]
    barred = many or any(map(context.protected, lost))  # No `allow` for the project itself, which holds the others.
    otherwise = context.how_user(rule) if barred else context.how_allow(rule, *lost)
    yield Finding(rule, reason, f"save it first in a call of its own: {', or '.join(ways)}; otherwise {otherwise}",
                  () if barred else tuple(lost))
