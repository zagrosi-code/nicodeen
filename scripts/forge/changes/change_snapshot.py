"""Read bounded Git snapshots without checking out refs or applying project filters."""
from __future__ import annotations

import hashlib
import io
import ntpath
import os
import re
import stat
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path, PureWindowsPath
from typing import NamedTuple

from ..core import child_process
from ..core.git_files import blob_id
from ..testing import project_copy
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
SOURCE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".mts", ".cts"}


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
        raise ValueError("Cannot copy an unsafe Git path.")
    return path


def _relevant(path):
    return path.suffix in SOURCE_SUFFIXES or path.name in {"package.json", "tsconfig.json"}


@dataclass
class Snapshot:
    revision: str
    files: dict[str, bytes] = field(default_factory=dict)
    executable: set[str] = field(default_factory=set)
    gaps: list[str] = field(default_factory=list)
    hashes: dict[str, bytes] = field(default_factory=dict)  # Of the files that `compare` found alike and did not keep.

    def sources(self):
        result = {}
        for name, data in self.files.items():
            if not _relevant(Path(name)):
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
        return "worktree", rows.split(b"\0")[:-1], [f"Skipped folder: {named_from(root, error)}" for error in unread]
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


class _File(NamedTuple):
    size: int
    place: Path | bytes  # On disk, or the object that Git keeps it in.
    code: bool


def _listed(root: Path, revision: str | None, *, sources_only: bool = False) -> tuple[Snapshot, dict[str, _File]]:
    """A side with no contents yet, which says what it leaves out, and its regular files by name."""
    name, rows, gaps = _rows(root, revision)
    side, files = Snapshot(name, gaps=gaps), {}
    linked = cache(lambda folder: folder.resolve() != folder)  # Asked once for all the files in it.
    for row in rows:
        if revision is not None:
            meta, row = row.split(b"\t", 1)
            mode, kind, oid, length = meta.split()
        name = row.decode()
        path = _path(name)
        code = _relevant(path)
        if sources_only and not code:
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
            if not stat.S_ISREG(info.st_mode) or linked(file.parent):
                side.gaps.append(f"Skipped link or special file {name}.")
                continue
            if name in files:
                raise ValueError(CHANGING)
            files[name] = _File(info.st_size, file, code)
            executable = info.st_mode & stat.S_IXUSR
        else:
            if mode not in (b"100644", b"100755") or kind != b"blob":
                side.gaps.append(f"Skipped link or submodule {name}.")
                continue
            files[name] = _File(int(length), oid, code)
            executable = mode == b"100755"
        if executable:
            side.executable.add(name)
    return side, files


def _contents(root: Path, files: dict[str, _File]) -> Iterator[tuple[str, bytes]]:
    """Each file with its bytes, one after the other. One that is gone from disk by then has none."""
    stored = {}
    for name, (size, place, _) in files.items():
        if isinstance(place, bytes):
            stored[name] = (place, size)
            continue
        try:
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


def read(root: Path, revision: str | None = None, *, sources_only=False) -> Snapshot:
    side, files = _listed(root, revision, sources_only=sources_only)
    room = _Room()
    for file in files.values():
        room.take(file.size)
    side.files.update(_contents(root, files))
    return side


def compare(root: Path, base: str, head: str | None, *, whole: bool = False) -> tuple[Snapshot, Snapshot]:
    """Both sides of a diff. Unless they are wanted `whole`, they keep only code and what changed, so that a project with
    more pictures and data than memory holds can still be compared."""
    (before, old), (after, new) = _listed(root, base), _listed(root, head)
    like = next((file.place.decode() for file in old.values()), "")
    sure = {name for name, file in new.items() if whole or file.code or name not in old or old[name].size != file.size}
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
    return before, after


def probe(folder, argv, timeout, *, prompt=None, output_limit=child_process.OUTPUT_LIMIT):
    env, _, _ = project_copy.clean_environment(folder, [])
    env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(folder.parent)
    env["PYTHONPATH"] = os.pathsep.join(str(path) for path in (folder, folder / "src"))
    return child_process.execute(argv, folder, timeout=timeout, env=env, inherit_env=False,
                                 prompt=prompt, output_limit=output_limit)
