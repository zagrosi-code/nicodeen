"""Read bounded Git snapshots without checking out refs or applying project filters."""
from __future__ import annotations

import hashlib
import io
import ntpath
import os
import re
import stat
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path, PureWindowsPath
from typing import NamedTuple

from ..core import child_process
from ..core.git_files import blob_id
from ..testing import project_copy
from . import script_paths
from .diffs import _decoded
from .git_listing import look_up_entry, named_from
from .integrity import CODE_SUFFIXES
from .provenance import git, git_bytes

MAX_BYTES = 128 * 1024 * 1024
MAX_FILES = 50000
MAX_ANSWER = 32 * 1024 * 1024  # Bytes that Git is asked for at once.
MAX_TEXT = 1 << 20
# Files that hold no text, by their names, so that a folder of pictures costs nothing to look past.
BINARY = re.compile(r"\.(?:7z|a|avif?|bin|bmp|bz2|class|dat|db|dll|dylib|eot|exe|flac|gif|gz|heic|ico|jar|jpe?g|lib|m4[av]|mkv|mov|mp[34]|o|obj|ogg|"
                    r"onnx|otf|parquet|pdf|png|psd|pyc|safetensors|so|sqlite3?|tar|tgz|tiff?|ttf|war|wasm|wav|web[mp]|whl|woff2?|xz|zip|zst)$", re.IGNORECASE)
CHANGING = "Unmerged or changing file. Resolve it and retry."
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs"}
WORKTREE = "worktree"  # What a snapshot of the files on disk has in place of a commit.
MOST_STEPS = 1000  # Through the folders and links that one link names; more are a loop.


def _reserved_windows_path(name: str) -> bool:
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(name)
    # Python 3.11 and 3.12 only check the last component for device names.
    return any(
        part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
        or any(char in ':*?"<>|' or ord(char) < 32 for char in part)
        for part in name.split("/")
    )


def _path(name: str) -> Path:
    # A Git tree may have been authored on a different OS.
    path = Path(name)
    if (not name or "\\" in name or PureWindowsPath(name).drive or path.is_absolute()
            or any(part in ("", ".", "..") or part.lower() == ".git" for part in name.split("/"))
            or os.name == "nt" and _reserved_windows_path(name)):
        raise ValueError(f"Cannot copy an unsafe Git path: {name}")
    return path


def is_source(path):
    return path.suffix in SOURCE_SUFFIXES or path.suffix == ".json" and bool(script_paths.SETTINGS.search(path.name))


@dataclass
class Snapshot:
    revision: str
    files: dict[str, bytes] = field(default_factory=dict)
    executable: set[str] = field(default_factory=set)
    gaps: list[str] = field(default_factory=list)
    hashes: dict[str, bytes] = field(default_factory=dict)  # Of the files that `compare` found alike and did not keep.
    links: dict[str, str] = field(default_factory=dict)  # Where each leads, such as CLAUDE.md to AGENTS.md: always to something in here.
    names: set[str] = field(default_factory=set)  # Every file, also one that `only` left out.

    def content(self, name):
        """What Git holds for a name, which for a link is where it leads; None where there is nothing."""
        return self.links[name].encode() if name in self.links else self.files.get(name)

    def differing(self, other):
        """The names whose content or mode is not the same in both."""
        return {name for side in (self, other) for name in (*side.files, *side.links)
                if self.content(name) != other.content(name)} | (self.executable ^ other.executable)

    def sources(self):
        self.gaps.extend(f"Skipped link {name}." for name in self.links if is_source(Path(name)))
        result = {}
        for name, data in self.files.items():
            if not is_source(Path(name)):
                continue
            try:
                result[name] = data.decode("utf-8-sig")
            except UnicodeError:
                self.gaps.append(f"{name} is not UTF-8.")
        return result

    def digest(self):
        digest = hashlib.sha256()
        hashes = self.hashes | {name: hashlib.sha256(data).digest() for name, data in self.files.items()}
        for name, hashed in sorted(hashes.items()):
            digest.update(name.encode() + b"\0" + bytes([name in self.executable]) + hashed)
        for name, leads in sorted(self.links.items()):
            digest.update(name.encode() + b"\0link" + hashlib.sha256(leads.encode()).digest())
        return digest.hexdigest()

    def materialize(self, folder):
        if self.gaps:
            raise ValueError(f"Cannot execute an incomplete snapshot. {self.gaps[0]}")
        folder.mkdir()
        for name, data in self.files.items():
            path = folder / _path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(data)
            if name in self.executable:
                path.chmod(0o755)
        for name, leads in self.links.items():
            path = folder / _path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            end = path.parent / leads
            try:
                path.symlink_to(Path(leads), target_is_directory=end.is_dir())
            except OSError:
                if os.name != "nt" or not end.is_file():
                    raise
                path.write_bytes(end.read_bytes())  # Windows lets not every user make a link.


@dataclass
class Look:
    """What a reader can use of a project: every file's name, the text of those it can read, and why another has none."""
    names: set[str] = field(default_factory=set)
    texts: dict[str, bytes] = field(default_factory=dict)
    unread: dict[str, str] = field(default_factory=dict)
    gaps: list[str] = field(default_factory=list)


def _rows(root: Path, revision: str | None) -> tuple[str, list[bytes], list[str]]:
    """Git's listing of the files on disk, or of a commit's with mode, kind, object and size, and what it left out."""
    if revision is None:
        unread: list[OSError] = []
        rows = git_bytes(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", unread=unread)
        return WORKTREE, rows.split(b"\0")[:-1], [f"Skipped folder: {named_from(root, error)}" for error in unread]
    sha = git(root, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").strip()
    return sha, git_bytes(root, "ls-tree", "-rlz", sha).split(b"\0")[:-1], []


def _blobs(root: Path, blobs: dict[str, tuple[bytes, int]]) -> Iterator[tuple[str, bytes]]:
    """Each name with its bytes, by its object and size. Git answers in parts, so that memory holds one at a time."""
    parts: list[list[tuple[str, bytes, int]]] = []
    room = -1
    for name, (oid, size) in blobs.items():
        if size > room:
            parts.append([])
            room = MAX_ANSWER
        parts[-1].append((name, oid, size))
        room -= size
    for part in parts:
        stream = io.BytesIO(git_bytes(root, "cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid, _ in part)))
        for name, oid, size in part:
            if stream.readline().split() != [oid, b"blob", str(size).encode()]:
                raise ValueError("Git did not return the requested file.")
            data = stream.read(size)
            if stream.read(1) != b"\n":
                raise ValueError("Incomplete Git object.")
            yield name, data


def look(root: Path, revision: str | None = None, *, first: Collection[str] = (), others: bool = True) -> Look:
    """The files on disk or in a commit for a reader who needs no copy of them: `first` comes before the rest, then code, and a file
    that is too large, binary or out of reach keeps its name alone. Nothing one file holds or is called stops it. Without `others`,
    only `first` is read."""
    root = Path(os.path.realpath(root))
    _, rows, gaps = _rows(root, revision)
    result = Look(gaps=gaps)
    wanted: list[tuple[bool, bool, int, str, bytes]] = []
    linked: dict[str, bool] = {}
    for row in rows:
        meta, raw = (b"", row) if revision is None else row.split(b"\t", 1)
        name, oid = _decoded(raw), b""
        if name in result.names or not (others or name in first):
            continue
        if revision is None:
            try:
                info = os.lstat(root / os.fsdecode(raw))
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as exc:
                result.unread[name] = exc.strerror or "closed to this user"
                result.names.add(name)
                continue
            folder = str((root / os.fsdecode(raw)).parent)
            if folder not in linked:
                linked[folder] = os.path.normcase(os.path.realpath(folder)) != os.path.normcase(folder)
            regular, size = stat.S_ISREG(info.st_mode) and not linked[folder], info.st_size
        else:
            mode, _, oid, length = meta.split()
            regular, size = mode in (b"100644", b"100755"), int(length) if length.isdigit() else 0
        result.names.add(name)
        if reason := ("a link or a submodule" if not regular else "not text" if BINARY.search(name) else "over 1 MiB" if size > MAX_TEXT else None):
            result.unread[name] = reason
        else:
            wanted.append((name not in first, Path(name).suffix.lower() not in CODE_SUFFIXES, size, name, oid or raw))
    blobs, total = {}, 0
    for *_, size, name, place in sorted(wanted):
        if (total := total + size) > MAX_BYTES:
            result.unread[name] = f"beyond the first {MAX_BYTES >> 20} MiB of text"
        elif revision is None:
            try:
                with open(root / os.fsdecode(place), "rb") as stream:
                    blobs[name] = stream.read(MAX_TEXT)
            except OSError as exc:
                result.unread[name] = exc.strerror or "closed to this user"
        else:
            blobs[name] = (place, size)
    for name, data in _blobs(root, blobs) if revision is not None else blobs.items():
        if b"\0" in data[:8000]:
            result.unread[name] = "not text"
        else:
            result.texts[name] = data
    return result


def _keep_links(snapshot: Snapshot, links: dict[str, str]) -> None:
    """Keep each link that ends at a file or folder of the snapshot, through whichever others it goes; any other is a gap."""
    near = {name: leads for name, leads in links.items() if not leads.startswith("/")}
    held = {*snapshot.files, *snapshot.hashes}
    for name in (*held, *near) if near else ():
        while (name := name.rpartition("/")[0]) and name not in held:
            held.add(name)

    def stays(name: str) -> bool:
        place, ahead = name.split("/")[:-1], near[name].split("/")
        for _ in range(MOST_STEPS):
            if not ahead:
                return True
            part = ahead.pop(0)
            at = "/".join([*place, part])
            if part == ".." and place:
                place.pop()
            elif at in near:
                ahead = near[at].split("/") + ahead
            elif at in held:
                place.append(part)
            elif part not in ("", "."):
                return False
        return False

    for name, leads in links.items():
        if name in near and stays(name):
            snapshot.links[name] = leads
        else:
            snapshot.gaps.append(f"Skipped link {name}. It leads out of the project or to something that Git does not list.")


class _File(NamedTuple):
    size: int
    place: Path | bytes  # On disk, or the object that Git keeps it in.
    code: bool
    link: bool


def _listed(root: Path, revision: str | None, only: Callable[[Path], bool] | None = None) -> tuple[Snapshot, dict[str, _File]]:
    """A side with no contents yet, which says what it leaves out, and its files by name, with links unless `only` some are wanted."""
    name, rows, gaps = _rows(root, revision)
    side, files = Snapshot(name, gaps=gaps), {}
    linked = cache(lambda folder: folder.resolve() != folder)  # Asked once for all the files in it.
    for row in rows:
        if revision is not None:
            meta, row = row.split(b"\t", 1)
            mode, kind, oid, length = meta.split()
        try:
            path = _path(name := row.decode())
        except ValueError:
            if not only:
                raise
            if only(Path(name := row.decode(errors="replace"))):
                side.gaps.append(f"Skipped {name}, a name that not every system can have.")
            continue
        if only and not only(path):
            if revision is not None or os.path.lexists(f"{root}/{name}"):  # Git still lists a file that was deleted and not staged.
                side.names.add(name)
            continue
        if revision is None:
            file = root / path
            try:
                info = file.lstat()
            except (FileNotFoundError, NotADirectoryError):
                continue
            except PermissionError:
                look_up_entry(file)  # Names the closed folder.
                raise
            link = stat.S_ISLNK(info.st_mode) and not only
            if not (link or stat.S_ISREG(info.st_mode)) or linked(file.parent):
                side.gaps.append(f"Skipped link or special file {name}.")
                continue
            if name in files:
                raise ValueError(CHANGING)
            files[name] = _File(info.st_size, file, is_source(path), link)
            executable = not link and info.st_mode & stat.S_IXUSR
        else:
            link = mode == b"120000" and not only
            if not link and (mode not in (b"100644", b"100755") or kind != b"blob"):
                side.gaps.append(f"Skipped link or submodule {name}.")
                continue
            files[name] = _File(int(length), oid, is_source(path), link)
            executable = mode == b"100755"
        side.names.add(name)
        if executable:
            side.executable.add(name)
    return side, files


def _contents(root: Path, files: dict[str, _File]) -> Iterator[tuple[str, bytes]]:
    """Each file with its bytes, or where a link leads, one after the other. One that is gone from disk by then has none."""
    stored = {}
    for name, (size, place, _, link) in files.items():
        if isinstance(place, bytes):
            stored[name] = (place, size)
            continue
        try:
            if link:
                yield name, os.fsencode(os.readlink(place).replace(os.sep, "/"))
                continue
            with open(place, "rb") as stream:
                data = stream.read(size + 1)
        except (FileNotFoundError, NotADirectoryError):
            continue  # It went after it was listed.
        if len(data) != size:
            raise ValueError(CHANGING)
        yield name, data
    yield from _blobs(root, stored)


class _Room:
    """What memory holds of one side."""

    def __init__(self) -> None:
        self.size = self.files = 0

    def take(self, size: int) -> None:
        self.size, self.files = self.size + size, self.files + 1
        if self.size > MAX_BYTES or self.files > MAX_FILES:
            raise ValueError("Snapshot exceeds 128 MiB or 50,000 files. Narrow the repository before comparing.")


def _split_links(side: Snapshot, files: dict[str, _File]) -> None:
    _keep_links(side, {name: side.files.pop(name).decode(errors="replace") for name in sorted(files) if files[name].link and name in side.files})


def read(root: Path, revision: str | None = None, *, only: Callable[[Path], bool] | None = None) -> Snapshot:
    side, files = _listed(root, revision, only)
    room = _Room()
    for file in files.values():
        room.take(file.size)
    side.files.update(_contents(root, files))
    _split_links(side, files)
    return side


def compare(root: Path, base: str, head: str | None, *, whole: bool = False) -> tuple[Snapshot, Snapshot]:
    """Both sides of a diff. Unless they are wanted `whole`, they keep only code and what changed, so that a project with
    more pictures and data than memory holds can still be compared."""
    (before, old), (after, new) = _listed(root, base), _listed(root, head)
    like = next((file.place.decode() for file in old.values()), "")
    sure = {name for name, file in new.items() if whole or file.code or file.link or name not in old or old[name].link or old[name].size != file.size}
    room = _Room()
    for name in sure:
        room.take(new[name].size)
    alike = set()
    for name, data in _contents(root, new):
        if name in old and old[name].place == (blob_id(data, like).encode() if head is None else new[name].place):
            alike.add(name)
        if name in sure:
            after.files[name] = data
        elif name in alike and (name in before.executable) == (name in after.executable):
            after.hashes[name] = before.hashes[name] = hashlib.sha256(data).digest()
        else:
            room.take(len(data))
            after.files[name] = data
    wanted = {name: file for name, file in old.items() if name not in before.hashes}
    room = _Room()
    for file in wanted.values():
        room.take(file.size)
    changed = dict(_contents(root, {name: file for name, file in wanted.items() if name not in alike}))
    before.files = {name: after.files[name] if name in alike else changed[name] for name in wanted}
    _split_links(before, old)
    _split_links(after, new)
    return before, after


def changed(root: Path, base: Snapshot, head: Snapshot) -> set[str]:
    """The names that differ. For files on disk, Git's settings decide: a line may end in CRLF there and in LF in a commit, and where
    the file system keeps no execute bit, only the index knows of it."""
    if head.revision != WORKTREE:
        return base.differing(head)
    if (git(root, "config", "--bool", "--get", "core.filemode", check=False) or "").strip() == "false":
        entries = (entry.partition("\t") for entry in git(root, "ls-files", "--stage", "-z").split("\0"))
        head = replace(head, executable={name for told, _, name in entries if told.startswith("100755 ") and name in head.names})
    differ = base.differing(head)
    endings = {name for name in differ - (base.executable ^ head.executable) if b"\r\n" in head.files.get(name, b"")
               and head.files[name].replace(b"\r\n", b"\n") == base.files.get(name)}
    if endings:
        converts = (git(root, "config", "--get", "core.autocrlf", check=False) or "").strip().lower() in ("true", "input")
        for entry in git(root, "ls-files", "--eol", "-z").split("\0"):
            told, _, name = entry.partition("\t")
            attributes = told.partition("attr/")[2].strip()
            if name in endings and "i/lf" in told and "w/crlf" in told and (attributes.startswith("text") or converts and not attributes):
                differ.discard(name)
    return differ


def probe(folder, argv, timeout, *, project=None, prompt=None, output_limit=child_process.OUTPUT_LIMIT, cancel_event=None, packages=()):
    """Run a command in a copy. A path into the `project`, in the command or in a variable such as PATH, leads into the copy instead.
    Python finds the copy's own code first, also in `packages`, folders in it or elsewhere."""
    env, _, _ = project_copy.clean_environment(folder, [], project)
    env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(folder.parent)
    own = [folder, folder / "src", *(folder / name for name in sorted(packages))]
    env["PYTHONPATH"] = os.pathsep.join([*map(str, own), *([env["PYTHONPATH"]] if project else [])])
    return child_process.execute(project_copy.command_in_copy(list(argv), folder, project) if project else argv, folder, timeout=timeout,
                                 env=env, inherit_env=False, prompt=prompt, output_limit=output_limit, cancel_event=cancel_event)
