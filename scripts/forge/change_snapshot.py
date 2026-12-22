"""Read bounded Git snapshots without checking out refs or applying project filters."""
from __future__ import annotations

import hashlib
import io
import ntpath
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from . import child_process, mutation
from .git_listing import look_up_entry, named_from
from .provenance import git, git_bytes

MAX_BYTES = 128 * 1024 * 1024
MAX_FILES = 50000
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
        for name, data in sorted(self.files.items()):
            digest.update(name.encode() + b"\0" + bytes([name in self.executable]) + hashlib.sha256(data).digest())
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


def read(root: Path, revision: str | None = None, *, sources_only=False) -> Snapshot:
    if revision is None:
        result = Snapshot("worktree")
        unread: list[OSError] = []
        rows = git_bytes(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                         unread=unread).split(b"\0")
        result.gaps += [f"Skipped folder: {named_from(root, error)}" for error in unread]
    else:
        sha = git(root, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").strip()
        result = Snapshot(sha)
        rows = git_bytes(root, "ls-tree", "-rlz", sha).split(b"\0")
    blobs = {}
    total = 0
    for row in rows:
        if not row:
            continue
        if revision is not None:
            meta, row = row.split(b"\t", 1)
            mode, kind, oid, length = meta.split()
        name = row.decode()
        path = _path(name)
        if sources_only and not _relevant(path):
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
            if not stat.S_ISREG(info.st_mode) or file.resolve() != file:
                result.gaps.append(f"Skipped link or special file {name}.")
                continue
            size = info.st_size
            executable = bool(info.st_mode & stat.S_IXUSR)
        else:
            if mode not in (b"100644", b"100755") or kind != b"blob":
                result.gaps.append(f"Skipped link or submodule {name}.")
                continue
            size = int(length)
            executable = mode == b"100755"
        total += size
        if total > MAX_BYTES or len(blobs) + len(result.files) >= MAX_FILES:
            raise ValueError("Snapshot exceeds 128 MiB or 50,000 files. Narrow the repository before comparing.")
        if executable:
            result.executable.add(name)
        if revision is None:
            with file.open("rb") as stream:
                data = stream.read(size + 1)
            if len(data) != size or name in result.files:
                raise ValueError("Unmerged or changing file. Resolve it and retry.")
            result.files[name] = data
        else:
            blobs[name] = (oid, size)
    if blobs:
        ids = b"".join(oid + b"\n" for oid, _ in blobs.values())
        stream = io.BytesIO(git_bytes(root, "cat-file", "--batch", data=ids))
        for name, (oid, size) in blobs.items():
            if stream.readline().split() != [oid, b"blob", str(size).encode()]:
                raise ValueError("Git did not return the requested file.")
            result.files[name] = stream.read(size)
            if stream.read(1) != b"\n":
                raise ValueError("Incomplete Git object.")
    return result


def probe(folder, argv, timeout, *, prompt=None, output_limit=child_process.OUTPUT_LIMIT):
    env, _, _ = mutation._environment(folder, [])
    env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(folder.parent)
    env["PYTHONPATH"] = os.pathsep.join(str(path) for path in (folder, folder / "src"))
    return child_process.execute(argv, folder, timeout=timeout, env=env, inherit_env=False,
                                 prompt=prompt, output_limit=output_limit)
