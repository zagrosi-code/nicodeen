"""A section's check on its source as it was before its change, which this checkout already holds: in copies of the
checkout, so that no source here is touched."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from functools import partial
import hashlib
from itertools import chain, count
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
from typing import Any, NamedTuple

from . import (compatibility, differential, diffs, markdown, mutable_inputs, mutation, ownership, red_runs, sealed, state, storage,
               verification, verification_allowance)

BY_HAND = ("put the source back by hand to what it was before the change, a moved file's old path included but its tests left as "
           "they are, capture the check without --before, then restore the source")
NOT_SOURCE = b"<<< nicodeen: no source here >>>\n"
LEFT_OUT = ("Left out of the copy: ", "Ignored file left out over the ")
# The modes a checkout gives its files, which an origin from another machine keeps.
UMASKS = (None, 0o022, 0o002, 0o077)


class Copy(NamedTuple):
    """The target in a copy of its checkout: as it is here or, without a section's change, with files as a commit had them.
    `reverted` holds those files as the copy has them, and `left_out` names what it lacks."""
    here: Path
    root: Path
    folder: Path
    left_out: list[str]
    commit: str | None = None
    reverted: dict[str, str | None] = {}

    @property
    def target(self) -> Path:
        return self.folder / self.here.relative_to(self.root)

    def snapshot(self, here: dict[str, Any]) -> dict[str, Any]:
        """The snapshot of this checkout with the source digest of the copy."""
        return {**here, "source_digest": mutable_inputs.digest([here["source_digest"], self.reverted])}

    def _led(self, word: str) -> str:
        """A word of a command or a variable with each full path into this checkout led into the copy, unless only this
        checkout holds it, such as a `.venv`."""
        from . import ledger

        there, = ledger._led([word], mutable_inputs.Moved(self.root, self.root, self.folder, None))
        copied = os.path.lexists(there) or any((self.target / name).is_relative_to(there) for name in self.reverted)
        return word if Path(word).is_absolute() and os.path.lexists(word) and not copied else there

    def _launch(self, command: list[str]) -> tuple[list[str], dict[str, str]]:
        environment, *_ = mutation._environment(self.target, [name for name in os.environ if name not in mutation.GIT_LOCATION])
        return (mutation._program([self._led(word) for word in command], self.target, self.here),
                {name: os.pathsep.join(map(self._led, value.split(os.pathsep))) if str(self.root) in value else value
                 for name, value in environment.items()})

    def run(self, command: list[str], timeout: float) -> dict[str, Any]:
        """A check in the copy, saved as the command it is here."""
        argv, environment = self._launch(command)
        return {**verification._capture(argv, self.target, timeout, environment, inherit=False), "command": command,
                "before": {"commit": self.commit, "changed": sorted(self.reverted)}}

    def unread(self, names: Iterable[str], command: list[str], timeout: float) -> dict[str, Any]:
        """Whether a check passes without any source in these files, so that it reads them somewhere else, such as in an
        installed package, and the seconds that took."""
        if not (found := [name for name in names if (self.target / name).is_file()]):
            return {"unread": False, "seconds": 0}
        result = mutation._altered(self.target, found, lambda name, raw: NOT_SOURCE, *self._launch(command), timeout)
        return {"unread": mutation._passed(result), "seconds": result["seconds"]}


def capture(planning: Path, target: Path, section: str, command: list[str], *, stage: str | None, commit: str | None,
            timeout: float, allowance_seconds: float | None = None) -> dict[str, Any]:
    """Run a section's check, or the baseline of its pair, on the source before its change, and save it as any run is. Its
    own check has to pass on the source as it is too, in a like copy, so that only the change tells them apart."""
    root, here = _placed(target)
    change, named = Change(planning, target, section), _resolved(target, commit) if commit else None
    if commit and named is None:
        raise ValueError(f"{commit} names no commit here: {_otherwise(target)}")
    if named and not stage and (builder := change.explained_after(named)):
        raise ValueError(f"What changed first after {commit} in the files of {section} is the work of {builder}, so a check failing "
                         f"there would tell nothing of {section}: {_otherwise(target)}")
    commits = [named] if named else change.commits(stage)
    if not commits:
        raise ValueError(f"No commit here shows the source right before {section}'s change: {_otherwise(target)}" if change.record else
                         f"{section} changed nothing yet that a commit here shows: capture its check failing without --before, then "
                         f"make its change. If the change is here already, {_otherwise(target)}")
    with tempfile.TemporaryDirectory(prefix="nicodeen-before-", ignore_cleanup_errors=True) as temporary:
        folder, number = Path(temporary).resolve(), count()

        def copy() -> Copy:
            place = folder / str(next(number)) / "copy"  # Names of one length, as a socket's path is short.
            return Copy(here, root, place, _copy(root, planning, place))

        def earlier(whole: bool) -> Iterator[Copy]:
            """Copies with only the section's own change undone, or with the `whole` source as each commit had it."""
            for at in commits:
                made, goes_back, notes = copy(), change.goes_back(at, whole), []
                names = differential._revert(target, planning, at, made.target, notes,
                                             lambda name: goes_back(name) and not (target / name).is_dir())
                if notes and not whole:
                    raise ValueError(f"A copy cannot hold the earlier source ({notes[0]}): {BY_HAND}.")
                if not notes and (names or stage):  # The original source of a pair may differ from this in its modes alone.
                    yield made._replace(commit=at, reverted=mutable_inputs.code_observations(made.target, names))
                shutil.rmtree(made.folder.parent, ignore_errors=True)

        if stage:
            return _baseline(change, command, earlier, timeout, allowance_seconds)
        with verification._verification_lock(planning):
            return _check(change, command, earlier, copy, timeout, verification_allowance.Allowance(planning, target, allowance_seconds))


def _placed(folder: Path) -> tuple[Path, Path]:
    """The checkout that holds a folder, and the folder, as Git spells both: some disks know them in any letter case."""
    shown = sealed._git(folder, "rev-parse", "--show-toplevel", "--show-prefix")
    if shown.returncode:
        raise ValueError(f"--before reads the source from Git, which refuses ({shown.stderr.decode(errors='replace').strip()}): "
                         f"{BY_HAND}.")
    top, prefix = os.fsdecode(shown.stdout).splitlines()[:2]
    root = storage.real_path(Path(top))
    return root, root / prefix


def _otherwise(target: Path) -> str:
    """What is left where no commit tried shows the source before a change."""
    shallow = sealed._git(target, "rev-parse", "--is-shallow-repository").stdout.strip() == b"true"
    return (f"{'run git fetch --unshallow, as this clone is shallow, or ' if shallow else ''}name the commit right before the change "
            f"with --before <commit>, or {BY_HAND}. If nothing shows it, finish the section where it was recorded, or ask the user.")


def _copy(root: Path, planning: Path, destination: Path) -> list[str]:
    """Copy a checkout for a check of its own code: beyond what a mutant gets, its local settings as they are and its
    ignored folders, such as installed or generated code, up to a budget. Return what was too large or closed to this user."""
    left_out = [note.partition(": ")[2] for note in mutation._copy(root, planning, destination) if note.startswith(LEFT_OUT)]
    if (linked := destination / "node_modules").is_symlink():
        linked.unlink()
    prefix, budget = mutation._planning_prefix(planning, root), mutation.IGNORED_COPY_BYTES
    ignored = mutation._names(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory", "--", ".")
    for name in [*ignored, *mutation._names(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ".")]:
        source, copied, modules = root / name, destination / name, PurePosixPath(name).name == "node_modules"
        if (not (modules or mutation._private(name) or name.endswith("/")) or mutation._left_out(name, prefix) and not modules
                or not os.path.lexists(source)):
            continue
        try:
            copied.parent.mkdir(parents=True, exist_ok=True)
            if source.is_file():
                shutil.copy2(source, copied)
            elif modules and source.is_dir() and not os.path.lexists(copied):
                _packages(source, copied, root)
            elif not copied.exists():
                size = None if destination.is_relative_to(source) else _size(source, budget)
                if size is None:
                    left_out.append(name)
                else:
                    shutil.copytree(source, copied, symlinks=True, ignore=_apart)
                    budget -= size
        except OSError:  # Such as a folder that only a database's own user may open.
            left_out.append(name)
    return left_out


def _packages(source: Path, copied: Path, root: Path) -> None:
    """A folder of links to the installed packages, so that an install in the copy removes only links. A package that is
    part of the checkout, as a workspace links it, leads to its copy, and generated code, such as in `.prisma`, is copied."""
    copied.mkdir()
    for entry in source.iterdir():
        place = copied / entry.name
        if entry.is_symlink() and "node_modules" not in (real := entry.resolve()).parts and real.is_relative_to(root):
            place.symlink_to(os.path.relpath(real, entry.parent.resolve()), target_is_directory=True)
        elif (entry.name.startswith("@") or entry.name in (".pnpm", "node_modules")) and not entry.is_symlink():
            _packages(entry, place, root)  # Each holds packages, not one.
        elif entry.is_file():
            shutil.copy2(entry, place)
        elif entry.name.startswith("."):
            if entry.name != ".cache":
                shutil.copytree(entry, place, symlinks=True)
        else:
            place.symlink_to(entry, target_is_directory=True)


def _apart(folder: str, names: list[str]) -> list[str]:
    """What stays out of an ignored folder's copy: another worktree, and the history of a repository."""
    return names if os.path.isfile(os.path.join(folder, ".git")) else [".git"]


def _size(folder: Path, limit: int) -> int | None:
    """The bytes an ignored folder's copy takes, or None over a limit."""
    total = 0
    for parent, folders, files in os.walk(folder):
        out = _apart(parent, [*folders, *files])
        folders[:] = [name for name in folders if name not in out]
        total += sum(os.lstat(os.path.join(parent, name)).st_size for name in files if name not in out)
        if total > limit:
            return None
    return total


def _check(change: Change, command: list[str], earlier: Callable[[bool], Iterator[Copy]], copy: Callable[[], Copy], timeout: float,
           allowance: verification_allowance.Allowance) -> dict[str, Any]:
    planning, target, section = change.planning, change.target, change.section
    here = mutable_inputs.verification_snapshot(planning, target, section)
    # A section that has no record yet may still turn out to be a refactor, whose check passes before its change too.
    refactor = (change.record.get("red_waiver") or {}).get("coverage") == "baseline" if change.record else None
    # A failure tells of the change alone where nothing else goes back. What was built on it since may still pass or break a
    # check then, so a recorded section, which failed before its change once, is tried on the whole earlier source too.
    ways = (False,) if refactor is None else (True, False) if refactor else (False, True)

    def refused(error: str, result: dict[str, Any]) -> dict[str, Any]:
        return {"success": False, "error": error, "outcome": result["outcome"], **allowance.report(),
                **verification._capture_summary(result)}

    result: dict[str, Any] = {"outcome": "missing"}
    tried, found = [], None
    for before in chain.from_iterable(map(earlier, ways)):
        # The earlier source runs first: what a run leaves behind can then fail no other than the last, which has to pass.
        result = {**_charged(allowance, before.run, command, timeout), "version": 1, "completed_at": storage.now_iso(),
                  "snapshot": before.snapshot(here)}
        tried.append(str(before.commit)[:12])
        if refactor is not True and red_runs.red_problem(result) is None:
            found = result
            break
        if refactor is not False and red_runs._passes(result):
            undone = filter(change.goes_back(str(before.commit), whole=False), before.reverted)
            if _charged(allowance, partial(before.unread, undone), command, timeout)["unread"]:
                return refused(f"The check passes without any source in the files {section} changed, so in a copy it reads them "
                               f"somewhere else: {BY_HAND}.", result)
            found = found or result
            if refactor:
                break
    if not tried:
        return refused(f"No commit tried holds other source than here for {section}, tests aside: {_otherwise(target)}", result)
    whole = copy()
    now = _charged(allowance, whole.run, command, timeout)
    if now["outcome"] != "passed":
        left_out = (f", nor what is over {mutation.IGNORED_COPY_BYTES >> 20} MiB or cannot be read: "
                    + ", ".join(whole.left_out[:5]) if whole.left_out else "")
        return refused("The check does not pass in a copy of this checkout as it is, so what it does without the change shows "
                       "nothing: install what it needs first. A copy holds no .git, cache or virtual environment"
                       f"{left_out}. If the check needs one, {BY_HAND}.", now)
    if found is None:
        return refused(f"The check {'does not pass' if refactor else 'gives no failure of its own'} without {section}'s change, "
                       f"on the source of {', '.join(dict.fromkeys(tried))}: {_otherwise(target)}", result)
    if mutable_inputs.verification_snapshot(planning, target, section) != here:
        return refused("This checkout changed while the check ran: run it again.", found)
    path = verification.receipt_path(planning, section)
    verification._archive_receipts(planning, [path])
    storage.write_json(path, found)
    return {"success": True, "receipt_path": str(path), "outcome": found["outcome"], "before": found["before"],
            **allowance.report(), **verification._capture_summary(found)}


def _charged(allowance: verification_allowance.Allowance, run: Callable[[list[str], float], dict[str, Any]],
             command: list[str], timeout: float) -> dict[str, Any]:
    result = run(command, allowance.reserve(timeout))
    allowance.settle(result)
    return result


def _baseline(change: Change, command: list[str], earlier: Callable[[bool], Iterator[Copy]], timeout: float,
              allowance_seconds: float | None) -> dict[str, Any]:
    """The baseline of a section's pair, on the first source that is the one its origin recorded."""
    planning, target, section = change.planning, change.target, change.section
    sources = (compatibility.declaration(planning, section) or {}).get("source_paths", [])

    def original(copy: Copy) -> bool:
        for umask in UMASKS:
            if umask is not None:
                _granted(_within(copy.target, sources), umask)
            if compatibility.is_original(planning, copy.target, section):
                return True
        return False

    result = None
    for whole in (True, False):  # The change alone where what else the commit had makes the checks fail, or cannot be had.
        for copy in filter(original, earlier(whole)):
            names = [path.relative_to(copy.target).as_posix() for path in _within(copy.target, sources)]
            with verification._verification_lock(planning):
                unread = _charged(verification_allowance.Allowance(planning, target, allowance_seconds), partial(copy.unread, names),
                                  command, timeout)["unread"]
            if unread:
                raise ValueError(f"The checks pass without any source in the files that {section} protects, so in a copy they read "
                                 f"them somewhere else: {BY_HAND}.")
            result = compatibility.capture(planning, target, section, "baseline", command, timeout,
                                           allowance_seconds=allowance_seconds, copy=copy)
            break
        if result and result["success"]:
            break
    if result is None:
        raise ValueError(f"No commit tried holds the original source that the pair of {section} recorded: {_otherwise(target)}")
    return result


def _within(target: Path, names: list[str]) -> list[Path]:
    """These files and folders and what the folders hold, as a pair observes them: no links and no installed packages, which
    lead out of a copy."""
    found = []
    for path in [target / name for name in names if not (target / name).is_symlink()]:
        found.append(path)
        for folder, folders, files in os.walk(path):
            folders[:] = [name for name in folders if name not in mutable_inputs._IGNORED_SOURCE_DIRECTORIES]
            inner = [Path(folder, name) for name in [*folders, *files]]
            found += [entry for entry in inner if not entry.is_symlink()]
    return found


def _granted(paths: list[Path], umask: int) -> None:
    for path in paths:
        if path.is_file() or path.is_dir():
            path.chmod((0o777 if path.is_dir() or os.access(path, os.X_OK) else 0o666) & ~umask)


class Change:
    """What a section changed: its files, the commits that brought them, and what goes back to undo it."""

    def __init__(self, planning: Path, target: Path, section: str):
        self.planning, self.target, self.section = planning, target, section
        self.records = {name: record for name, record in state.load_implementation_state(planning).get("completed_sections", {}).items()
                        if isinstance(record, dict)}
        self.record = self.records.get(section, {})
        declared = compatibility.declaration(planning, section) or {}
        paired = declared.get("mode") == "required"
        self.sources = [*declared["source_paths"], *declared.get("source_moves", {}).values()] if paired else []
        owned = ownership.extract_section_owned_paths(storage.read_text(planning / "sections" / f"{section}.md"))
        self._files = {Path(name) for name in (*owned, *mutable_inputs.hashed_code(self.record), *self.sources)
                       if not markdown.is_test_path(name)}
        self.files = sorted(path.as_posix() for path in self._files)
        # Tests and a pair's checks stay as they are.
        self._kept = {Path(path) for record in self.records.values() for path in record.get("test_files") or []}
        self._kept.update(map(Path, declared["check_paths"] if paired else []))
        self._state = state.implementation_state_path(planning).relative_to(planning).as_posix()
        # Other sections' versions of these files: by their present record and, as proving one here records the files as later
        # sections left them, by the first one the plan's history has.
        self._others = {}
        for name, record in self.records.items():
            if name == section or not any(map(self.owns, mutable_inputs.hashed_code(record))):
                continue
            first = sealed._git(planning, "log", "--reverse", "--format=%H", f'-S"{name}"', "--", self._state).stdout.decode().split()
            versions = [record, *(self._recorded(commit).get(name) for commit in first)]
            self._others[name] = [mutable_inputs.hashed_code(version) for version in versions if isinstance(version, dict)]

    def owns(self, name: str) -> bool:
        return self._source(name) and mutable_inputs.covered(Path(name), self._files)

    def _source(self, name: str) -> bool:
        return not markdown.is_test_path(name) and not mutable_inputs.covered(Path(name), self._kept)

    def goes_back(self, commit: str, whole: bool) -> Callable[[str], bool]:
        """Which files go back to what they were in a commit: all but tests and local settings or, for its change alone, the
        section's own, with the other place of each that moved."""
        if whole:
            return lambda name: self._source(name) and not mutation._private(name)
        moved = {name for places in _moves(self.target, commit) if any(map(self.owns, places)) for name in places}
        return lambda name: self.owns(name) or name in moved and self._source(name)

    def _recorded(self, commit: str) -> dict[str, Any]:
        """The sections that the plan's records in a commit list."""
        shown = sealed._git(self.planning, "show", f"{commit}:./{self._state}")
        with suppress(ValueError):  # No JSON, as of an unfinished merge.
            if shown.returncode == 0 and isinstance(saved := json.loads(shown.stdout), dict):
                return saved.get("completed_sections") or {}
        return {}

    def _explained(self, commit: str | None) -> str | None:
        """Another section whose work is all that a commit, or what is not committed yet, brought to these files: its record
        came along, or they are as it left them. None where this section's own change may be in it, and "" where none of them
        changed."""
        parent = _resolved(self.target, f"{commit}^" if commit else "HEAD")
        if not self._others or parent is None:
            return None
        came = self._recorded(commit).keys() - self._recorded(parent).keys() if commit else set()
        if self.section in came:
            return None
        builder: str | None = ""
        for file in self._touched(parent, commit):
            now = _held(self.target, commit, file) if commit else mutable_inputs.code_observations(self.target, [file])[file]
            builder = next((name for name, versions in self._others.items() if any(
                file in files and (name in came or files[file] == now) for files in versions)), None)
            if builder is None:
                break
        return builder

    def _touched(self, parent: str, commit: str | None) -> list[str]:
        """The section's files that a commit, or what is not committed yet, changed."""
        names = mutation._names(self.target, "diff", "--name-only", "--no-renames", "-z", "--relative", parent,
                                *([commit] if commit else []), "--", *self.files)
        if commit is None:
            names += mutation._names(self.target, "ls-files", "-z", "--others", "--exclude-standard", "--", *self.files)
        return [name for name in names if self.owns(name)]

    def _pending(self) -> bool:
        return bool((head := _resolved(self.target, "HEAD")) and self._touched(head, None)) and self._explained(None) is None

    def explained_after(self, commit: str) -> str | None:
        """Another section whose work changed these files first after a commit, where no record tells that this one changed
        them too."""
        if self.record:
            return None
        following = self._log(self.files, f"{commit}..HEAD")
        return self._explained(following[0]) if following else self._explained(None) if self._touched(commit, None) else None

    def _log(self, paths: list[str], *args: str) -> list[str]:
        """The commits that changed these files, the oldest first."""
        return mutation._git_output(self.target, "log", "--topo-order", "--reverse", "--format=%H", *args, "--",
                                    *paths).decode().split() if paths else []

    def commits(self, stage: str | None) -> list[str]:
        """The commits that may hold the source right before the change, the likeliest first: the one before its files first
        were as recorded and the one before the first change that no other section explains or, where it is not committed yet,
        the last one. For a pair, whose origin tells the right one, every state of its source follows, the newest first."""
        start = state.load_implementation_config(self.planning).get("base_commit")
        if not isinstance(start, str) or _resolved(self.target, start) is None:  # As after a squash merge.
            added = sealed._git(self.planning, "log", "--diff-filter=A", "--format=%H", "--", "implementation")
            start = f"{added.stdout.decode().split()[-1]}^" if added.returncode == 0 and added.stdout.split() else None
            start = start if start and _resolved(self.target, start) else None
        since = self._log(self.files, *([f"{start}..HEAD"] if start else []))
        files = {name: value for name, value in mutable_inputs.hashed_code(self.record).items()
                 if value and red_runs.DIGEST.fullmatch(value) and not markdown.is_test_path(name)}
        done = next((commit for commit in since if files and all(_held(self.target, commit, name) == value for name, value in files.items())), None)
        first = next((commit for commit in since if self._explained(commit) is None), None) if start else None
        found = [f"{commit}^" for commit in (done, first) if commit]
        if self._pending():
            found = [*found, "HEAD"] if self.record else ["HEAD", *found]
        if stage:
            states = {tuple(_held(self.target, commit, name) or sealed._git(self.target, "rev-parse", f"{commit}:./{name}").stdout
                            for name in self.sources): commit
                      for commit in [*(f"{commit}^" for commit in self._log(self.sources, "--max-count=50")), "HEAD"]}
            found += reversed(states.values())
        return list(dict.fromkeys(resolved for name in found if (resolved := _resolved(self.target, name))))


def _moves(target: Path, commit: str) -> list[tuple[str, str]]:
    """The files that moved since a commit, each by its old and its new place, also where Git was not told or another file was
    there. What Git writes to find them stays out of the repository."""
    objects = os.path.join(target, os.fsdecode(diffs._git(target, "rev-parse", "--git-path", "objects").strip()))
    with diffs.revealed_index(target) as env, tempfile.TemporaryDirectory() as scratch:
        env = {**env, "GIT_OBJECT_DIRECTORY": scratch, "GIT_ALTERNATE_OBJECT_DIRECTORIES": objects}
        diffs._git(target, "add", "--intent-to-add", "--", ".", env=env)
        fields = iter(diffs._git(target, "diff", "--name-status", "--find-renames", "--break-rewrites", "--no-rename-empty",
                                 "--diff-filter=R", "-z", "--relative", commit, "--", ".", env=env).split(b"\0"))
    return [(os.fsdecode(old), os.fsdecode(new)) for _, old, new in zip(fields, fields, fields)]


def _resolved(target: Path, name: str) -> str | None:
    found = sealed._git(target, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}")
    return found.stdout.decode().strip() if found.returncode == 0 else None


def _held(target: Path, commit: str, name: str) -> str | None:
    """The hash of a file as a checkout of a commit would write it."""
    shown = sealed._git(target, "cat-file", "--filters", f"{commit}:./{name}")
    return hashlib.sha256(shown.stdout).hexdigest() if shown.returncode == 0 else None
