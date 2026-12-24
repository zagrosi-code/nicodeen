"""Where the two versions of a site come from that `design compare` holds side by side: Git, a folder, an address, or a server started in a copy of each."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil

from ..changes import change_range, provenance
from ..core import left_behind, storage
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
    within: Path | None = None  # The project it is a part of, which its links may lead to.

    @contextmanager
    def open(self, home: str) -> Iterator[_design._Server | None]:
        """A server for one folder in it, or None where there is a server already."""
        if self.folder is None:
            yield None
        else:
            with _design._served(self.folder / home, self.within) as server:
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
    guessed: str = ""  # Why nobody can tell where the branch began, so that its own commits were left out.
    lacks: str = ""  # What copies of a project went without.
    site: str = ""  # The project and its branch.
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
            changed = self.changed is not None and not self.changed.isdisjoint(self._names(path, name))
            if self.changed is not None and not changed and path.is_file() and not was.exists():
                if INSTALLED.isdisjoint(PurePosixPath(name).parts):
                    raise ValueError(f"Git keeps no {name}, so there is no old one to compare with. If it is built, give the command that builds and serves the site with --serve, "
                                     "or a folder with the old build with --before.")
                was.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, was)
            elif changed if self.changed is not None else not _alike(was, path):
                found.append(name)
        return sorted(found)

    def _names(self, path: Path, name: str) -> set[str]:
        """A file's name in this folder, and the one that Git knows it by where a link leads to it."""
        with suppress(ValueError):  # The link leads to another drive.
            return {name, Path(os.path.relpath(os.path.realpath(path), os.path.realpath(self.now.folder))).as_posix()}
        return {name}


def _alike(one: Path, other: Path) -> bool:
    try:
        return one.stat().st_size == other.stat().st_size and one.read_bytes() == other.read_bytes()
    except OSError:
        return one.exists() == other.exists()


def elsewhere(version: str | None) -> bool:
    """Whether it is a folder or an address, and not one of Git's versions."""
    return bool(version and (_design.ADDRESS.match(version) or Path(version).is_dir()))


def _side(value: str) -> Version:
    """A folder or an address, as a person names it."""
    if _design.ADDRESS.match(value):
        return Version(address=value.rstrip("/"))
    folder = storage.resolve_path(value)
    if not folder.is_dir():
        raise ValueError(f"{value} is no folder and no address. To look at another branch, check it out beside this one with `git worktree add`, and name its folder.")
    return Version(folder=folder)


@contextmanager
def versions(root: Path, before: str | None, after: str | None, serve: str | None) -> Iterator[Versions]:
    """The two versions of the site in `root`. Without other words they are its files as this branch found them and as they are now."""
    now = _side(after) if after else Version(folder=root)
    if elsewhere(before):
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
    start, head = change_range.start_of(repo, before), provenance.commit_id(repo, "HEAD")
    inside = root.resolve().relative_to(repo).as_posix()
    known = f"where this branch left {start.ref}" if start.ref else "the last commit" if start.commit == head else before
    named = ", ".join(filter(None, (start.commit[:9], known if known != start.commit[:len(known or "")] else "")))
    places = ["."] if serve or inside == "." else [inside, *_linked(repo, inside)]
    changed = {posixpath.relpath(name, inside) for name in (
        *listed(repo, "diff", "--name-only", "--no-renames", "-z", start.commit, "--", *places), *listed(repo, "ls-files", "--others", "--exclude-standard", "-z", "--", *places))}
    notes, guessed = [start.note] if start.note else [], start.note if head and start.note and not start.tip else ""
    with rehearsal.scratch(repo, dict(os.environ), within=version_servers.beside(repo) if serve else None) as (checkout, setup):
        rehearsal._git(checkout, setup, "read-tree", start.commit)
        if there := [place for place in places if listed(checkout, "ls-files", "-z", "--", place)]:
            rehearsal._git(checkout, setup, "checkout", "--quiet", "--", *there)
        (checkout / inside).mkdir(parents=True, exist_ok=True)
        missing = _pictures(repo, checkout, places, inside, changed)
        if not serve:
            yield Versions(Version(folder=checkout / inside, within=checkout), Version(folder=root, within=repo), named, changed, missing, notes, guessed, site=_called(repo))
            return
        with left_behind.Watch() as watch:
            watch.over(str(checkout.parent))
            with version_servers.both(repo, checkout, inside, serve, watch) as (addresses, told, without):
                yield Versions(*(Version(address=address) for address in addresses), named, notes=[*notes, *told], guessed=guessed, lacks=version_servers.lacks(without), site=_called(repo))


def listed(root: Path, *args: str) -> list[str]:
    """The names Git gives with -z."""
    return [name for name in (provenance.git(root, *args) or "").split("\0") if name]


def _called(repo: Path) -> str:
    """The project and its branch as people know them. The folder of a worktree often has a name of its own."""
    common = Path((provenance.git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip())
    branch = (provenance.git(repo, "branch", "--show-current", check=False) or "").strip()
    return ", ".join(filter(None, (common.parent.name if common.name == ".git" else repo.name, branch)))


def _linked(repo: Path, inside: str) -> list[str]:
    """Where the links that Git keeps in a folder lead, if that is elsewhere in the project."""
    found = set()
    for line in listed(repo, "ls-files", "--stage", "-z", "--", inside):
        mode, name = line.split(" ", 1)[0], line.split("\t", 1)[1]
        leads = Path(os.path.realpath(repo / name)) if mode == "120000" else repo / inside
        if leads.is_relative_to(repo) and not leads.is_relative_to(repo / inside):
            found.add(leads.relative_to(repo).as_posix())
    return sorted(found)


def _pictures(repo: Path, checkout: Path, places: list[str], inside: str, changed: set[str]) -> dict[str, str]:
    """Git LFS keeps large files elsewhere, and a checkout without its filter holds notes of where. Put the files there that this computer has, and name the others."""
    lost = {}
    names = listed(checkout, "ls-files", "-z", "--", *(f":(top,attr:filter=lfs){'' if place == '.' else place}" for place in places))
    store = Path((provenance.git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip(), "lfs/objects") if names else repo
    for name in names:
        file, own = checkout / name, posixpath.relpath(name, inside)
        if not file.is_file() or not (note := POINTER.match(file.read_bytes()[:1024])):
            continue
        oid = note[1].decode()
        held = next((path for path in (*([repo / name] if own not in changed else []), store / oid[:2] / oid[2:4] / oid) if path.is_file()), None)
        if held:
            shutil.copy2(held, file)
        else:
            lost[own] = "Git LFS has it elsewhere. Fetch it with `git lfs fetch --all`."
    return lost
