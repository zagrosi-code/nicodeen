"""Where the two versions of a site come from that `design compare` holds side by side: Git, a folder, an address, or a server started in a copy of each."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path, PurePosixPath
import re
import shutil

from ..changes import change_range, provenance
from ..core import storage
from ..pull_requests import rehearsal
from . import design as _design
from . import version_servers

INSTALLED = version_servers.INSTALLED
UNBUILT = {".ts", ".tsx", ".jsx", ".vue", ".svelte", ".astro", ".scss", ".sass", ".less"}  # A browser takes none of these as they are.
POINTER = re.compile(rb"version https://git-lfs\.github\.com/spec/v1\n(?:.*\n)*?oid sha256:([0-9a-f]{64})\n")
Changed = Callable[[], "list[str] | None"]  # The changed files that a look at the new version asked for, or None where nobody can tell.


@dataclass
class Version:
    """One side: a folder to serve pages from, or the address of a server."""
    folder: Path | None = None
    address: str = ""

    @contextmanager
    def open(self, home: str) -> Iterator[_design._Server | None]:
        """A server for one folder in it, or None where there is a server already."""
        if self.folder is None:
            yield None
        else:
            with _design._served(self.folder / home) as server:
                yield server


@dataclass
class Versions:
    """Both sides, and what can be said of the files between them."""
    before: Version
    now: Version
    named: str  # What the new version is compared with.
    changed: set[str] | None = None  # Files that Git finds changed, by their path from the new version's folder.
    missing: dict[str, str] = field(default_factory=dict)  # Files whose old version is out of reach, and why.
    notes: list[str] = field(default_factory=list)
    restless: set[str] = field(default_factory=set)  # Files that changed while they were looked at.
    absent: set[str] = field(default_factory=set)  # Files that a page asked for and neither version has.

    @contextmanager
    def open(self, home: str = "") -> Iterator[tuple[str, str, Changed]]:
        """The addresses of both for one look at the site in `home`, and what to ask once the new one has loaded."""
        with self.before.open(home) as before, self.now.open(home) as now:
            yield (before.address if before else self.before.address, now.address if now else self.now.address,
                   lambda: self._differing(now.seen) if before and now else None)
            for server in filter(None, (before, now)):
                self.restless |= server.changed

    def _differing(self, asked: Iterable[Path]) -> list[str]:
        """The changed files among those a page asked for. What Git doesn't keep comes from the new version, if it is installed and not built."""
        found = []
        for path in list(asked):
            name = path.relative_to(self.now.folder).as_posix()
            if path.suffix.lower() in UNBUILT:
                raise ValueError(f"A browser cannot run {name} before it is built, so this site needs its server. {version_servers.advice(self.now.folder)}")
            if why := self.missing.get(name):
                raise ValueError(f"The old version of {name} is out of reach: {why}")
            was = self.before.folder / name
            if not path.exists() and not was.exists():
                self.absent.add(name)
            if self.changed is not None and name not in self.changed and path.is_file() and not was.exists():
                if INSTALLED.isdisjoint(PurePosixPath(name).parts):
                    raise ValueError(f"Git keeps no {name}, so there is no old one to compare with. If it is built, give the command that builds and serves the site with --serve, "
                                     "or a folder with the old build with --before.")
                was.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, was)
            elif name in self.changed if self.changed is not None else not _alike(was, path):
                found.append(name)
        return sorted(found)


def _alike(one: Path, other: Path) -> bool:
    try:
        return one.stat().st_size == other.stat().st_size and one.read_bytes() == other.read_bytes()
    except OSError:
        return one.exists() == other.exists()


def _side(value: str) -> Version:
    """A folder or an address, as a person names it."""
    if _design.ADDRESS.match(value):
        return Version(address=value.rstrip("/"))
    folder = storage.existing_path(value)
    if not folder.is_dir():
        raise ValueError(f"{value} is a file. A version is a folder, an address or a Git revision.")
    return Version(folder=folder)


@contextmanager
def versions(root: Path, before: str | None, after: str | None, serve: str | None) -> Iterator[Versions]:
    """The two versions of the site in `root`. Without other words they are its files as this branch found them and as they are now."""
    now = _side(after) if after else Version(folder=root)
    if before and (_design.ADDRESS.match(before) or Path(before).is_dir()):
        if serve:
            raise ValueError("--serve starts both versions from Git. Leave it out when --before names a folder or an address.")
        yield Versions(_side(before), now, before)
        return
    if after:
        raise ValueError("--after goes with a --before that names a folder or an address: Git's versions are compared with the files as they are here.")
    try:
        repo = provenance.repo_root(root)
    except ValueError:
        raise ValueError(f"{root} is in no Git repository, so say with --before where the old version is: a folder or an address.") from None
    start = change_range.start_of(repo, before)
    inside = root.resolve().relative_to(repo).as_posix()
    named = f"{start.commit[:9]}, {f'where this branch left {start.ref}' if start.ref else 'the last commit'}"
    changed = {PurePosixPath(name).relative_to(inside).as_posix() for name in (
        *listed(repo, "diff", "--name-only", "--no-renames", "-z", start.commit, "--", inside), *listed(repo, "ls-files", "--others", "--exclude-standard", "-z", "--", inside))}
    notes = [start.note] if start.note else []
    with rehearsal.scratch(repo, dict(os.environ), within=version_servers.beside(repo) if serve else None) as (checkout, setup):
        rehearsal._git(checkout, setup, "read-tree", start.commit)
        place = "." if serve else inside
        if rehearsal._git(checkout, setup, "ls-files", "--", place):
            rehearsal._git(checkout, setup, "checkout", "--quiet", "--", place)
        (checkout / inside).mkdir(parents=True, exist_ok=True)
        missing = _pictures(repo, checkout, place, inside, changed)
        if not serve:
            yield Versions(Version(folder=checkout / inside), now, named, changed, missing, notes)
            return
        with version_servers.both(repo, checkout, inside, serve) as (addresses, told):
            yield Versions(*(Version(address=address) for address in addresses), named, notes=[*notes, *told])


def listed(root: Path, *args: str) -> list[str]:
    """The names Git gives with -z."""
    return [name for name in (provenance.git(root, *args) or "").split("\0") if name]


def _pictures(repo: Path, checkout: Path, place: str, inside: str, changed: set[str]) -> dict[str, str]:
    """Git LFS keeps large files elsewhere, and a checkout without its filter holds notes of where. Put the files there that this computer has, and name the others."""
    lost = {}
    names = listed(checkout, "ls-files", "-z", "--", f":(top,attr:filter=lfs){'' if place == '.' else place}")
    store = Path((provenance.git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip(), "lfs/objects") if names else repo
    for name in names:
        file, own = checkout / name, PurePosixPath(name).relative_to(inside).as_posix() if PurePosixPath(name).is_relative_to(inside) else name
        if not file.is_file() or not (note := POINTER.match(file.read_bytes()[:1024])):
            continue
        oid = note[1].decode()
        held = next((path for path in (*([repo / name] if own not in changed else []), store / oid[:2] / oid[2:4] / oid) if path.is_file()), None)
        if held:
            shutil.copy2(held, file)
        else:
            lost[own] = "Git LFS has it elsewhere. Fetch it with `git lfs fetch --all`."
    return lost
