"""A section's check on its source as it was before its change, which this checkout already holds: in copies of the
checkout, so that no source here is touched."""

from __future__ import annotations

from collections.abc import Callable, Iterator
import hashlib
from itertools import count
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
# The modes a checkout gives its files, which an origin from another machine keeps.
UMASKS = (None, 0o022, 0o002, 0o077)


class Copy(NamedTuple):
    """The target in a copy of its checkout: as it is here or, from a commit, with the files that sections changed as they
    were there. `reverted` holds those files as the copy has them."""
    here: Path
    root: Path
    folder: Path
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

    def unread(self, command: list[str], timeout: float) -> dict[str, Any]:
        """Whether a check passes without any source in the files that went back, so that it reads them somewhere else, such
        as in an installed package, and the seconds that took."""
        if not (names := [name for name in self.reverted if (self.target / name).is_file()]):
            return {"unread": False, "seconds": 0}
        result = mutation._altered(self.target, names, lambda name, raw: NOT_SOURCE, *self._launch(command), timeout)
        return {"unread": mutation._passed(result), "seconds": result["seconds"]}


def capture(planning: Path, target: Path, section: str, command: list[str], *, stage: str | None, commit: str | None,
            timeout: float, allowance_seconds: float | None = None) -> dict[str, Any]:
    """Run a section's check, or the baseline of its pair, on the source before its change, and save it as any run is. Its
    own check has to pass on the source as it is too, in a like copy, so that only the change tells them apart."""
    shown = sealed._git(target, "rev-parse", "--show-toplevel")
    if shown.returncode:
        raise ValueError(f"--before reads the source from Git, and this target is in no repository: {BY_HAND}.")
    root = storage.real_path(Path(os.fsdecode(shown.stdout.rstrip(b"\r\n"))))
    commits = [found for name in ([commit] if commit else _commits(planning, target, section, stage)) if (found := _resolved(target, name))]
    if not commits:
        raise ValueError(f"No commit here shows the source before {section}'s change"
                         + (f": {commit} names none." if commit else "; name it with --before <commit>, after git fetch "
                            "--unshallow in a shallow clone."))
    source = _changed(planning, section)
    with tempfile.TemporaryDirectory(prefix="nicodeen-before-", ignore_cleanup_errors=True) as temporary:
        folder, number = Path(temporary).resolve(), count()

        def copy(at: str | None = None) -> Copy:
            made = Copy(target, root, folder / str(next(number)) / "copy")  # Names of one length, as a socket's path is short.
            _copy(root, planning, made.folder)
            if at is None:
                return made
            old, notes = _old_paths(target, at, source), []
            names = differential._revert(target, planning, at, made.target, notes,
                                         lambda name: (source(name) or name in old) and not (target / name).is_dir())
            if notes:
                raise ValueError(f"No complete copy of this checkout could be made ({notes[0]}): {BY_HAND}.")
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


def _copy(root: Path, planning: Path, destination: Path) -> None:
    """A checkout copied for a check of its own code: beyond what a mutant gets, its local settings as they are and its
    ignored folders, such as installed or generated code, up to a budget."""
    notes = [note for note in mutation._copy(root, planning, destination) if note.startswith("Left out of the copy")]
    if (linked := destination / "node_modules").is_symlink():
        linked.unlink()
    prefix, budget = mutation._planning_prefix(planning, root), mutation.IGNORED_COPY_BYTES
    ignored = mutation._names(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory", "--", ".")
    try:
        for name in [*ignored, *mutation._names(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ".")]:
            source, copied, modules = root / name, destination / name, PurePosixPath(name).name == "node_modules"
            if not (modules or mutation._private(name) or name.endswith("/")) or mutation._left_out(name, prefix) and not modules:
                continue
            copied.parent.mkdir(parents=True, exist_ok=True)
            if source.is_file():
                shutil.copy2(source, copied)
            elif modules and source.is_dir() and not os.path.lexists(copied):
                _packages(source, copied, root)
            elif (not copied.exists() and not destination.is_relative_to(source)
                  and (size := _size(source, budget)) is not None):
                shutil.copytree(source, copied, symlinks=True, ignore=_apart)
                budget -= size
    except OSError as exc:
        notes.append(f"{name}: {exc}")
    if notes:
        raise ValueError(f"No complete copy of this checkout could be made ({notes[0]}): {BY_HAND}.")


def _packages(source: Path, copied: Path, root: Path) -> None:
    """A folder of links to the installed packages, so that an install in the copy removes only links. A package that is
    part of the checkout, as a workspace links it, leads to its copy, and generated code, such as in `.prisma`, is copied."""
    copied.mkdir()
    for entry in source.iterdir():
        place = copied / entry.name
        if entry.is_symlink() and "node_modules" not in (real := entry.resolve()).parts and real.is_relative_to(root):
            place.symlink_to(os.path.relpath(real, entry.parent.resolve()), target_is_directory=True)
        elif entry.name.startswith("@") and not entry.is_symlink():
            _packages(entry, place, root)
        elif entry.is_file():
            shutil.copy2(entry, place)
        elif entry.name.startswith(".") and entry.name != ".pnpm":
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
    here, record = mutable_inputs.verification_snapshot(planning, target, section), _record(planning, section)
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
            if _charged(allowance, before.unread, command, timeout)["unread"]:
                return refused(f"The check passes without any source in the files {section} changed, so in a copy it reads them "
                               f"somewhere else: {BY_HAND}.", result)
            found = found or result
            if refactor:
                break
    if found is None:
        return refused((f"The check {'does not pass' if refactor else 'gives no failure of its own'} without {section}'s "
                        f"change, on the source of {', '.join(tried)}" if tried else
                        f"No commit tried holds other source than here for {section}, tests aside")
                       + f". Name the commit right before the change with --before <commit>, or {BY_HAND}. If nothing shows it, "
                         "finish the section where it was recorded, or ask the user.", result)
    now = _charged(allowance, copy().run, command, timeout)
    if now["outcome"] != "passed":
        return refused("The check does not pass in a copy of this checkout as it is, so what it does without the change shows "
                       "nothing: install what it needs first. A copy holds no .git, cache or virtual environment, and no ignored "
                       f"folder over {mutation.IGNORED_COPY_BYTES >> 20} MiB. If the check needs one, {BY_HAND}.", now)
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
                _granted([copy.target / name for name in declared.get("source_paths", [])], umask)
            if compatibility.is_original(planning, copy.target, section):
                with verification._verification_lock(planning):
                    unread = _charged(verification_allowance.Allowance(planning, target, allowance_seconds), copy.unread, command,
                                      timeout)["unread"]
                if unread:
                    raise ValueError(f"The checks pass without any source in the files that {section} protects, so in a copy "
                                     f"they read them somewhere else: {BY_HAND}.")
                return compatibility.capture(planning, target, section, "baseline", command, timeout,
                                             allowance_seconds=allowance_seconds, copy=copy)
    raise ValueError(f"No commit tried holds the original source that the pair of {section} recorded. Name the commit right "
                     "before the section's change with --before <commit>; if none holds it, finish the section where it was "
                     "recorded, or ask the user.")


def _granted(paths: list[Path], umask: int) -> None:
    for path in [*paths, *(inner for path in paths if path.is_dir() for inner in path.rglob("*"))]:
        if path.is_file() or path.is_dir():
            path.chmod((0o777 if path.is_dir() or os.access(path, os.X_OK) else 0o666) & ~umask)


def _record(planning: Path, section: str) -> dict[str, Any]:
    record = state.load_implementation_state(planning).get("completed_sections", {}).get(section)
    return record if isinstance(record, dict) else {}


def _changed(planning: Path, section: str) -> Callable[[str], bool]:
    """Which files go back to what they were: those of the section, the source its pair protects and, as they may build on
    it, those of recorded sections that do not come before it. Tests and a pair's checks stay as they are."""
    records = {name: record for name, record in state.load_implementation_state(planning).get("completed_sections", {}).items()
               if isinstance(record, dict)}
    before = sections.transitive_section_predecessors(section, sections.dependency_graph(planning))
    names = {*ownership.extract_section_owned_paths(storage.read_text(planning / "sections" / f"{section}.md")),
             *(path for name, record in records.items() if name not in before for path in mutable_inputs.hashed_code(record))}
    kept = {path for record in records.values() for path in record.get("test_files") or []}
    declared = compatibility.declaration(planning, section)
    if declared and declared["mode"] == "required":
        names.update([*declared["source_paths"], *declared.get("source_moves", {}).values()])
        kept.update(declared["check_paths"])
    source, checks = {Path(name) for name in names}, {Path(name) for name in kept}
    return lambda name: (not markdown.is_test_path(name) and mutable_inputs.covered(Path(name), source)
                         and not mutable_inputs.covered(Path(name), checks))


def _old_paths(target: Path, commit: str, source: Callable[[str], bool]) -> set[str]:
    """Where files that moved since a commit, to where a section has them, were then."""
    fields = iter(mutation._names(target, "diff", "--name-status", "--find-renames", "--diff-filter=R", "-z", "--relative", commit,
                                  "--", "."))
    return {old for _, old, new in zip(fields, fields, fields) if source(new)}


def _resolved(target: Path, name: str) -> str | None:
    found = sealed._git(target, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}")
    return found.stdout.decode().strip() if found.returncode == 0 else None


def _commits(planning: Path, target: Path, section: str, stage: str | None) -> list[str]:
    """The commits that may hold the source before a section's change, the likeliest first: the one before its files first
    were as recorded, the one before any of them first changed, and the plan's start. Without a record, the change may not
    be committed yet. For a pair, whose origin tells the right one, every state of its source follows, the newest first."""
    def log(paths: list[str], *args: str) -> list[str]:
        return mutation._git_output(target, "log", "--topo-order", "--format=%H", *args, "--", *paths).decode().split() if paths else []

    start = state.load_implementation_config(planning).get("base_commit")
    if not isinstance(start, str) or _resolved(target, start) is None:  # As after a squash merge.
        added = sealed._git(planning, "log", "--diff-filter=A", "--format=%H", "--", "implementation")
        start = f"{added.stdout.decode().split()[-1]}^" if added.returncode == 0 and added.stdout.split() else None
        start = start if start and _resolved(target, start) else None
    code = {name: value for name, value in mutable_inputs.hashed_code(_record(planning, section)).items() if not markdown.is_test_path(name)}
    since = log(list(code), *([f"{start}..HEAD"] if start else []))[::-1]
    files = {name: value for name, value in code.items() if value and red_runs.DIGEST.fullmatch(value)}
    done = next((commit for commit in since if files and all(_held(target, commit, name) == value for name, value in files.items())), None)
    found = [f"{commit}^" for commit in (done, *(since[:1] if start else ())) if commit] + ([start] if start else [])
    if not code:
        found = ["HEAD", *found]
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
