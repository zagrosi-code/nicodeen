"""A section's check on its source as it was before its change, which this checkout already holds: in copies of the
checkout, so that no source here is touched."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from functools import partial
import hashlib
from itertools import count
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
from typing import Any, NamedTuple

from . import (compatibility, differential, markdown, mutable_inputs, mutation, ownership, red_runs, sealed, sections, state,
               storage, verification, verification_allowance)

BY_HAND = ("put the source back by hand to what it was before the change, a moved file's old path included but its tests left as "
           "they are, capture the check without --before, then restore the source")
NOT_SOURCE = b"<<< nicodeen: no source here >>>\n"
LEFT_OUT = "Left out of the copy: "
# The modes a checkout gives its files, which an origin from another machine keeps.
UMASKS = (None, 0o022, 0o002, 0o077)


class Copy(NamedTuple):
    """The target in a copy of its checkout: as it is here or, from a commit, with the files that sections changed as they
    were there. `reverted` holds those files as the copy has them, and `left_out` what it lacks."""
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
    lacks = _lacking(planning, target, section) if stage is None else lambda commit: None  # A pair's origin tells.
    if commit and _resolved(target, commit) is None:
        raise ValueError(f"{commit} names no commit here: {_otherwise(target)}")
    # One commit may have brought a recorded section's change along with earlier ones. Without a record, there may be none.
    if commit and section not in _records(planning) and (builder := lacks(commit)):
        raise ValueError(f"Nothing shows that {commit} holds what {builder} built in files that {section} changes too, so a check "
                         f"failing there would tell nothing of {section}: {_otherwise(target)}")
    commits = [found for name in ([commit] if commit else _commits(planning, target, section, stage, lacks))
               if (found := _resolved(target, name))]
    if not commits:
        raise ValueError(f"No commit here shows the source right before {section}'s change, with what earlier sections built in the "
                         f"same files: {_otherwise(target)}")
    with tempfile.TemporaryDirectory(prefix="nicodeen-before-", ignore_cleanup_errors=True) as temporary:
        folder, number = Path(temporary).resolve(), count()

        def copy(at: str | None = None) -> Copy:
            place = folder / str(next(number)) / "copy"  # Names of one length, as a socket's path is short.
            made = Copy(here, root, place, _copy(root, planning, place))
            if at is None:
                return made
            source, notes = _changed(planning, section, _gone(target, at)), []
            names = differential._revert(target, planning, at, made.target, notes,
                                         lambda name: source(name) and not (target / name).is_dir())
            if notes:
                raise ValueError(f"A copy cannot hold the earlier source ({notes[0]}): {BY_HAND}.")
            return made._replace(commit=at, reverted=mutable_inputs.code_observations(made.target, names))

        def earlier() -> Iterator[Copy]:
            for at in commits:
                made = copy(at)
                if made.reverted or stage:  # The original source of a pair may differ from this in its modes alone.
                    yield made
                shutil.rmtree(made.folder.parent, ignore_errors=True)

        if stage:
            return _baseline(planning, target, section, command, earlier(), timeout, allowance_seconds)
        with verification._verification_lock(planning):
            return _check(planning, target, section, command, earlier(), copy, timeout,
                          verification_allowance.Allowance(planning, target, allowance_seconds))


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
    left_out = [note.removeprefix(LEFT_OUT) for note in mutation._copy(root, planning, destination) if note.startswith(LEFT_OUT)]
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


def _check(planning: Path, target: Path, section: str, command: list[str], earlier: Iterator[Copy], copy: Callable[[], Copy],
           timeout: float, allowance: verification_allowance.Allowance) -> dict[str, Any]:
    here, record = mutable_inputs.verification_snapshot(planning, target, section), _records(planning).get(section, {})
    # A section that has no record yet may still turn out to be a refactor, whose check passes before its change too.
    refactor = (record.get("red_waiver") or {}).get("coverage") == "baseline" if record else None

    def refused(error: str, result: dict[str, Any]) -> dict[str, Any]:
        return {"success": False, "error": error, "outcome": result["outcome"], **allowance.report(),
                **verification._capture_summary(result)}

    result: dict[str, Any] = {"outcome": "missing"}
    tried, found = [], None
    for before in earlier:
        # The earlier source runs first: what a run leaves behind can then fail no other than the last, which has to pass.
        result = {**_charged(allowance, before.run, command, timeout), "version": 1, "completed_at": storage.now_iso(),
                  "snapshot": before.snapshot(here)}
        tried.append(str(before.commit)[:12])
        if refactor is not True and red_runs.red_problem(result) is None:
            found = result
            break
        if refactor is not False and red_runs._passes(result):
            if _charged(allowance, partial(before.unread, before.reverted), command, timeout)["unread"]:
                return refused(f"The check passes without any source in the files {section} changed, so in a copy it reads them "
                               f"somewhere else: {BY_HAND}.", result)
            found = found or result
            if refactor:
                break
    if not tried:
        begin = "" if record else "if it changed nothing yet, capture its check failing without --before, then make its change. Else "
        return refused(f"No commit tried holds other source than here for {section}, tests aside: {begin}{_otherwise(target)}", result)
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
                       f"on the source of {', '.join(tried)}: {_otherwise(target)}", result)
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


def _baseline(planning: Path, target: Path, section: str, command: list[str], earlier: Iterator[Copy], timeout: float,
              allowance_seconds: float | None) -> dict[str, Any]:
    """The baseline of a section's pair, on the first source that is the one its origin recorded."""
    declared = compatibility.declaration(planning, section) or {}
    for copy in earlier:
        for umask in UMASKS:
            if umask is not None:
                _granted(_within(copy.target, declared.get("source_paths", [])), umask)
            if compatibility.is_original(planning, copy.target, section):
                protected = [path.relative_to(copy.target).as_posix() for path in _within(copy.target, declared["source_paths"])]
                with verification._verification_lock(planning):
                    unread = _charged(verification_allowance.Allowance(planning, target, allowance_seconds),
                                      partial(copy.unread, protected), command, timeout)["unread"]
                if unread:
                    raise ValueError(f"The checks pass without any source in the files that {section} protects, so in a copy "
                                     f"they read them somewhere else: {BY_HAND}.")
                return compatibility.capture(planning, target, section, "baseline", command, timeout,
                                             allowance_seconds=allowance_seconds, copy=copy)
    raise ValueError(f"No commit tried holds the original source that the pair of {section} recorded: {_otherwise(target)}")


def _within(target: Path, names: list[str]) -> list[Path]:
    """These files and folders, and what the folders hold."""
    paths = [target / name for name in names]
    return [*paths, *(inner for path in paths if path.is_dir() for inner in path.rglob("*"))]


def _granted(paths: list[Path], umask: int) -> None:
    for path in paths:
        if path.is_file() or path.is_dir():
            path.chmod((0o777 if path.is_dir() or os.access(path, os.X_OK) else 0o666) & ~umask)


def _records(planning: Path) -> dict[str, dict[str, Any]]:
    return {name: record for name, record in state.load_implementation_state(planning).get("completed_sections", {}).items()
            if isinstance(record, dict)}


def _owned(planning: Path, section: str) -> list[str]:
    return ownership.extract_section_owned_paths(storage.read_text(planning / "sections" / f"{section}.md"))


def _changed(planning: Path, section: str, gone: Iterable[str] = ()) -> Callable[[str], bool]:
    """Which files go back to what they were: those of the section, the source its pair protects and, as they may build on
    it, those of recorded sections that do not come before it, and what is `gone` since. Tests and a pair's checks stay as
    they are."""
    records = _records(planning)
    before = sections.transitive_section_predecessors(section, sections.dependency_graph(planning))
    names = {*gone, *_owned(planning, section),
             *(path for name, record in records.items() if name not in before for path in mutable_inputs.hashed_code(record))}
    kept = {path for record in records.values() for path in record.get("test_files") or []}
    declared = compatibility.declaration(planning, section)
    if declared and declared["mode"] == "required":
        names.update([*declared["source_paths"], *declared.get("source_moves", {}).values()])
        kept.update(declared["check_paths"])
    source, checks = {Path(name) for name in names}, {Path(name) for name in kept}
    return lambda name: (not markdown.is_test_path(name) and mutable_inputs.covered(Path(name), source)
                         and not mutable_inputs.covered(Path(name), checks))


def _gone(target: Path, commit: str) -> list[str]:
    """The files of a commit that are not here any more, as where one moved, local settings aside."""
    names = mutation._names(target, "diff", "--name-only", "--no-renames", "--diff-filter=D", "-z", "--relative", commit, "--", ".")
    return [name for name in names if not mutation._private(name)]


def _lacking(planning: Path, target: Path, section: str) -> Callable[[str], str | None]:
    """Names a section built before this one whose work a commit lacks in files that go back with this one's, or that it
    removed: a check could fail there for want of that. The commit holds it if the plan's records say so there, or if these
    files are as they were recorded."""
    records, source = _records(planning), _changed(planning, section)
    path = state.implementation_state_path(planning).relative_to(planning).as_posix()

    def recorded(commit: str) -> dict[str, Any]:
        shown = sealed._git(planning, "show", f"{commit}:./{path}")
        with suppress(ValueError):  # No JSON, as of an unfinished merge.
            if shown.returncode == 0 and isinstance(saved := json.loads(shown.stdout), dict):
                return saved.get("completed_sections") or {}
        return {}

    def shared(record: Any) -> dict[str, str | None]:
        hashed = mutable_inputs.hashed_code(record) if isinstance(record, dict) else {}
        return {name: value for name, value in hashed.items() if value is None or source(name)}

    built = {}
    earlier = (sections.transitive_section_predecessors(section, sections.dependency_graph(planning)) if section in records else records)
    for name in earlier:
        if name in records and (files := shared(records[name])):
            # Once proven here, its record has the files as later sections left them. The first one tells how it left them.
            first = sealed._git(planning, "log", "--reverse", "--format=%H", f'-S"{name}"', "--", path).stdout.decode().split()
            built[name] = [files, *(found for commit in first if (found := shared(recorded(commit).get(name))))]

    def lacks(commit: str) -> str | None:
        held = recorded(commit) if built else {}
        return next((name for name, versions in built.items() if name not in held and not any(
            all(_held(target, commit, file) == value for file, value in files.items()) for files in versions)), None)

    return lacks


def _resolved(target: Path, name: str) -> str | None:
    found = sealed._git(target, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}")
    return found.stdout.decode().strip() if found.returncode == 0 else None


def _commits(planning: Path, target: Path, section: str, stage: str | None, lacks: Callable[[str], str | None]) -> list[str]:
    """The commits that may hold the source before a section's change, the likeliest first: the one before its files first
    were as recorded, the one before any of them first changed, and the plan's start, each only if it holds what earlier
    sections built. Without a record, the change may not be committed yet. For a pair, whose origin tells the right one,
    every state of its source follows, the newest first."""
    def log(paths: list[str], *args: str) -> list[str]:
        return mutation._git_output(target, "log", "--topo-order", "--format=%H", *args, "--", *paths).decode().split() if paths else []

    start = state.load_implementation_config(planning).get("base_commit")
    if not isinstance(start, str) or _resolved(target, start) is None:  # As after a squash merge.
        added = sealed._git(planning, "log", "--diff-filter=A", "--format=%H", "--", "implementation")
        start = f"{added.stdout.decode().split()[-1]}^" if added.returncode == 0 and added.stdout.split() else None
        start = start if start and _resolved(target, start) else None
    code = mutable_inputs.hashed_code(_records(planning).get(section, {}))
    files = {name: value for name, value in code.items() if value and red_runs.DIGEST.fullmatch(value) and not markdown.is_test_path(name)}
    paths = [name for name in code or _owned(planning, section) if not markdown.is_test_path(name)]
    since = log(paths, *([f"{start}..HEAD"] if start else []))[::-1]
    done = next((commit for commit in since if files and all(_held(target, commit, name) == value for name, value in files.items())), None)
    first = next((commit for commit in since if lacks(f"{commit}^") is None), None) if start else None
    found = [*(["HEAD"] if not code else []), *(f"{commit}^" for commit in (done, first) if commit), *([start] if start else [])]
    found = [commit for commit in found if lacks(commit) is None]
    if stage:
        declared = compatibility.declaration(planning, section) or {}
        sources = [*declared.get("source_paths", []), *declared.get("source_moves", {}).values()]
        states = {tuple(_held(target, commit, name) or sealed._git(target, "rev-parse", f"{commit}:./{name}").stdout
                        for name in sources): commit
                  for commit in reversed(["HEAD", *(f"{commit}^" for commit in log(sources, "--max-count=50"))])}
        found += reversed(states.values())
    return list(dict.fromkeys(resolved for name in found if (resolved := _resolved(target, name))))


def _held(target: Path, commit: str, name: str) -> str | None:
    """The hash of a file as a checkout of a commit would write it."""
    shown = sealed._git(target, "cat-file", "--filters", f"{commit}:./{name}")
    return hashlib.sha256(shown.stdout).hexdigest() if shown.returncode == 0 else None
