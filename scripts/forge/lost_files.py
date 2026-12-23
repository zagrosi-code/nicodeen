"""Look for lost versions of a file wherever this computer may still hold them: undo's saved states, Git's stashes, reflogs
and unreachable objects, the records Claude Code and Codex keep of their sessions, and editors' local history. It reads
those, and copies what it finds into a new folder; the project stays as it is."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlsplit

from . import hosts as _hosts
from . import output as _output
from . import storage as _storage
from . import undo as _undo

DAYS = 30  # How far back session records and editor history are read.
VERSIONS = 20  # Kept for each file, newest first.
COMMITS, UNNAMED = 400, 40
SIZE = 20 * 1024 * 1024
EDITORS = ("Code", "Code - Insiders", "VSCodium", "Cursor", "Windsurf")
ADDED = re.compile(r"^\*\*\* Add File: (.+)\n((?:\+.*\n?)*)", re.M)


@dataclass(frozen=True)
class Version:
    name: str
    at: float
    source: str
    data: bytes


@dataclass(frozen=True)
class Search:
    root: Path
    wanted: tuple[str, ...]
    since: float

    def name(self, raw: str, base: str | os.PathLike[str] | None = None) -> str | None:
        """The path from the project folder, when it is one of those looked for."""
        path = Path(os.path.normpath(os.path.join(base or self.root, raw)))
        try:
            name = path.relative_to(self.root).as_posix()
        except ValueError:
            # A record may spell the project through a link, as macOS does for /tmp.
            real = Path(os.path.realpath(path.parent), path.name)
            if not real.is_relative_to(self.root):
                return None
            name = real.relative_to(self.root).as_posix()
        return name if self.wants(name) else None

    def wants(self, name: str) -> bool:
        return any(name == want or name.startswith(f"{want}/") or fnmatch(name, want) or fnmatch(PurePosixPath(name).name, want)
                   for want in self.wanted)

    def mentioned(self, line: bytes) -> bool:
        """Whether a record's line can name a wanted file, told without parsing it."""
        words = [PurePosixPath(want).name for want in self.wanted]
        return any(re.search(r"[*?\[]", word) or not word.isascii() or word.encode() in line for word in words)


def add_command(actions, invoke_command) -> None:
    command = actions.add_parser("find", help="Look for lost versions of a file in saved states, Git, session records and "
                                              "editor history, and copy them into a new folder.")
    command.add_argument("wanted", nargs="+", metavar="FILE", help="A path from the project folder, a folder, a bare name or a glob.")
    command.add_argument("--target-dir", default=".", help="The project folder.")
    command.add_argument("--out", help="A new or empty folder for the copies; a temporary one by default.")
    command.add_argument("--days", type=int, default=DAYS, help="How many days of session records to read.")
    command.set_defaults(func=invoke_command, handler=("lost_files", "run"))


# Where to look. Each place yields versions; one that cannot be read is reported, and the others still count.

def _states(search: Search) -> Iterator[Version]:
    if (store := _undo.find_store(search.root)) is None:
        return
    for state in reversed(_undo._states(store)["states"]):
        listed = _undo._names(store.git("ls-tree", "-r", "-z", "--name-only", state["tree"]))
        for name in filter(search.wants, listed):
            yield Version(name, _seconds(state["at"]), f"saved state {state['id']}", store.git("cat-file", "blob", f"{state['tree']}:{name}"))


def _git(search: Search) -> Iterator[Version]:
    """Versions in any commit the reflogs, stashes or lost commits still lead to."""
    if _undo._asked(search.root, "rev-parse", "--git-dir") is None:
        return
    prefix = _undo._asked(search.root, "rev-parse", "--show-prefix") or ""
    raw = _undo._git(search.root, "log", "--reflog", "--all", "--stdin", f"--max-count={COMMITS}", "--diff-merges=first-parent",
                     "--diff-filter=d", "--no-renames", "--name-only", "-z", "--format=%x01%H %ct", "--",
                     *(f":(glob){part}" for want in search.wanted for part in _globs(want)),
                     data="".join(f"{commit}\n" for commit in _lost(search.root, "commit")).encode("ascii"))
    for record in raw.split(b"\x01")[1:]:
        head, *names = (part for part in record.replace(b"\n", b"\0", 1).split(b"\0"))
        commit, at = head.decode("ascii").split()
        for name in filter(None, map(os.fsdecode, names)):
            inside = name.lstrip("\n").removeprefix(prefix)
            if search.wants(inside):
                yield Version(inside, float(at), f"Git commit {commit[:10]}", _undo._git(
                    search.root, "cat-file", "blob", f"{commit}:{prefix}{inside}"))


def _globs(want: str) -> list[str]:
    return [want, f"{want}/**", f"**/{want}"]


def _lost(root: Path, kind: str) -> list[str]:
    """The objects of one kind that nothing in the repository leads to."""
    said = _undo._asked(root, "fsck", "--no-progress", "--connectivity-only", "--no-reflogs") or ""
    return [line.split()[2] for line in said.splitlines() if line.startswith(f"dangling {kind} ")]


def _unnamed(root: Path) -> list[tuple[float, str, bytes]]:
    """Content staged once and never committed, which Git keeps without its name: the newest pieces of it."""
    objects = _undo._asked(root, "rev-parse", "--git-path", "objects")
    if objects is None:
        return []
    found = []
    for blob in _lost(root, "blob"):
        try:
            info = (root / objects / blob[:2] / blob[2:]).stat()
        except OSError:
            continue  # Packed, so old.
        found.append((info.st_mtime, blob))
    return [(at, blob, _undo._git(root, "cat-file", "blob", blob)) for at, blob in sorted(found, reverse=True)[:UNNAMED]]


def _claude(search: Search) -> Iterator[Version]:
    """What Claude Code wrote, edited or read whole, and the copies it made before its edits."""
    config = _hosts.claude_config_dir()
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(search.root))
    for folder in sorted((config / "projects").glob("*")):
        if not (folder.name.startswith(slug) or slug.startswith(folder.name)):
            continue
        for path in _recent(folder.rglob("*.jsonl"), search.since):
            for row in _rows(path, search):
                yield from _claude_row(row, search, config)


def _claude_row(row: dict[str, Any], search: Search, config: Path) -> Iterator[Version]:
    session, at = str(row.get("sessionId", ""))[:8], _seconds(row.get("timestamp"))
    result, snapshot = row.get("toolUseResult"), row.get("snapshot")
    if isinstance(result, dict):
        file = result.get("file")
        if isinstance(file, dict) and isinstance(file.get("content"), str) and isinstance(file.get("filePath"), str):
            if file.get("startLine", 1) == 1 and file.get("numLines", 0) >= file.get("totalLines", 0) and (
                    name := search.name(file["filePath"])):
                yield Version(name, at, f"read in Claude Code session {session}", file["content"].encode())
        elif isinstance(result.get("filePath"), str) and (name := search.name(result["filePath"])):
            before, old, new = (result.get(key) for key in ("originalFile", "oldString", "newString"))
            if isinstance(before, str) and before:
                yield Version(name, at - 1, f"before an edit in Claude Code session {session}", before.encode())
                if isinstance(old, str) and old and isinstance(new, str):
                    after = before.replace(old, new) if result.get("replaceAll") else before.replace(old, new, 1)
                    yield Version(name, at, f"edited in Claude Code session {session}", after.encode())
            if isinstance(result.get("content"), str):
                yield Version(name, at, f"written in Claude Code session {session}", result["content"].encode())
    if isinstance(snapshot, dict) and isinstance(snapshot.get("trackedFileBackups"), dict):
        for raw, backup in snapshot["trackedFileBackups"].items():
            copy = backup.get("backupFileName") if isinstance(backup, dict) else None
            if isinstance(copy, str) and re.fullmatch(r"[\w@.-]+", copy) and (name := search.name(raw, row.get("cwd"))):
                for path in (config / "file-history").glob(f"*/{copy}"):
                    yield Version(name, _seconds(backup.get("backupTime")), "Claude Code's checkpoint", path.read_bytes())


def _codex(search: Search) -> Iterator[Version]:
    """Files Codex added or deleted, whose whole content its session records hold."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    for folder in ("sessions", "archived_sessions"):
        for path in _recent((home / folder).rglob("rollout-*.jsonl"), search.since):
            cwd = None
            for row in _rows(path, search, b'"cwd"'):
                payload = row.get("payload")
                if not isinstance(payload, dict):
                    continue
                if row.get("type") in ("session_meta", "turn_context") and isinstance(payload.get("cwd"), str):
                    cwd = payload["cwd"]
                at, session = _seconds(row.get("timestamp")), re.sub(r"^rollout-|\.jsonl$", "", path.name)[:19]
                changes = payload.get("changes")
                for raw, change in changes.items() if isinstance(changes, dict) else ():
                    if isinstance(change, dict) and isinstance(change.get("content"), str) and (name := search.name(raw, cwd)):
                        yield Version(name, at, f"{change.get('type', 'changed')} in Codex session {session}", change["content"].encode())
                for raw, body in ADDED.findall(payload["input"]) if isinstance(payload.get("input"), str) else ():
                    if name := search.name(raw.strip(), cwd):
                        text = "".join(f"{line[1:]}\n" for line in body.splitlines())
                        yield Version(name, at, f"added in Codex session {session}", text.encode())


def _editors(search: Search) -> Iterator[Version]:
    """The copies VS Code and its relatives keep of each file they save."""
    bases = {"darwin": [Path.home() / "Library/Application Support"], "win32": [Path(os.environ.get("APPDATA") or Path.home())]}.get(
        sys.platform, [Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")])
    for base in bases:
        for editor in EDITORS:
            for path in (base / editor / "User/History").glob("*/entries.json"):
                listed = _storage.load_json(path)
                if not isinstance(listed, dict) or not isinstance(listed.get("resource"), str):
                    continue
                url = urlsplit(listed["resource"])
                file = unquote(url.path)
                file = file[1:] if re.match(r"/[A-Za-z]:", file) else file
                if url.scheme != "file" or not (name := search.name(file)):
                    continue
                for entry in listed.get("entries") or ():
                    copy = path.with_name(Path(str(entry.get("id"))).name)
                    if copy.is_file():
                        yield Version(name, float(entry.get("timestamp", 0)) / 1000, f"{editor} local history", copy.read_bytes())


PLACES = {"undo's saved states": _states, "Git": _git, "Claude Code sessions": _claude, "Codex sessions": _codex, "editor history": _editors}


def _recent(paths: Iterator[Path], since: float) -> list[Path]:
    dated = []
    for path in paths:
        try:
            if (at := path.stat().st_mtime) >= since:
                dated.append((at, path))
        except OSError:
            continue  # It went away meanwhile.
    return [path for _, path in sorted(dated, reverse=True)]


def _rows(path: Path, search: Search, always: bytes = b"\0") -> Iterator[dict[str, Any]]:
    with path.open("rb") as lines:
        for line in lines:
            if always in line or search.mentioned(line):
                try:
                    row = json.loads(line)
                except (ValueError, RecursionError):
                    continue  # A line cut off as its session ended, or nested past reading.
                if isinstance(row, dict):
                    yield row


def _seconds(value: Any) -> float:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return 0.0


# The command.

def find(search: Search, out: Path) -> dict[str, Any]:
    """Copy each distinct version into `out`, newest first, beside what the project holds now."""
    kept: dict[str, dict[str, Version]] = {}
    unread = {}
    for place, look in PLACES.items():
        try:
            for version in look(search):
                if len(version.data) > SIZE:
                    continue
                versions = kept.setdefault(version.name, {})
                digest = hashlib.sha256(version.data).hexdigest()
                if digest not in versions or versions[digest].at < version.at:
                    versions[digest] = version
        except (OSError, ValueError, TypeError, AttributeError) as exc:  # Records other programs write may have any shape.
            unread[place] = str(exc)
    files = []
    for name, versions in sorted(kept.items()):
        path = search.root / name
        present = path.read_bytes() if path.is_file() else None
        listed = []
        for number, version in enumerate(sorted(versions.values(), key=lambda version: version.at, reverse=True)[:VERSIONS], 1):
            at = datetime.fromtimestamp(version.at, timezone.utc)
            copy = out / name / f"{number:02d}-{at:%Y%m%d-%H%M%S}{PurePosixPath(name).suffix}"
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(version.data)
            listed.append({"copy": str(copy), "at": at.isoformat(timespec="seconds"), "source": version.source, "bytes": len(version.data),
                           **({"same_as_present": True} if version.data == present else {})})
        files.append({"path": name, "present": present is not None, "versions": listed})
    result: dict[str, Any] = {"files": files, "looked_in": [place for place in PLACES if place not in unread]}
    if unread:
        result["not_read"] = unread
    if not files and (pieces := _unnamed(search.root)):
        folder = out / "unnamed"
        folder.mkdir()
        for at, blob, data in pieces:
            (folder / f"{datetime.fromtimestamp(at, timezone.utc):%Y%m%d-%H%M%S}-{blob[:10]}").write_bytes(data)
        result["unnamed"] = {"folder": str(folder), "count": len(pieces), "what": "content staged once and never committed; Git keeps "
                             "it without a name, so search these for a line you remember"}
    return result


def run(args: argparse.Namespace) -> int:
    root = _storage.resolve_path(args.target_dir)
    if not root.is_dir():
        return _output.print_json({"success": False, "error_code": "undo-no-project", "error": f"No project folder at {root}."}, 1)
    if args.out:
        out = _storage.resolve_path(args.out)
        if out == root or out.exists() and (not out.is_dir() or any(out.iterdir())):
            return _output.print_json({"success": False, "error_code": "undo-out-not-empty",
                                       "error": f"{out} is not a new or empty folder; the copies need one of their own."}, 1)
        out.mkdir(parents=True, exist_ok=True)
    else:
        out = Path(tempfile.mkdtemp(prefix="nicodeen-found-"))
    if os.name == "posix":
        out.chmod(0o700)  # A copy may hold secrets, as a lost .env does.
    wanted = tuple(os.path.normpath(os.path.relpath(name, root) if os.path.isabs(name) else name).replace(os.sep, "/") for name in args.wanted)
    result = find(Search(root, wanted, time.time() - args.days * 86400), out)
    return _output.print_json({"success": True, "out": str(out), **result}, text=_text)


def _text(payload: dict[str, Any]) -> list[str]:
    lines = []
    for file in payload["files"]:
        lines.append(f"{file['path']} ({'present' if file['present'] else 'missing'})")
        for version in file["versions"]:
            at = datetime.fromisoformat(version["at"]).astimezone()
            lines.append(f"  {at:%Y-%m-%d %H:%M:%S} · {version['source']} · {_output.plural(version['bytes'], 'byte')}"
                         f"{' · same as the present file' if version.get('same_as_present') else ''}")
            lines.append(f"    {version['copy']}")
    if not payload["files"]:
        lines.append("No version was found.")
    if unnamed := payload.get("unnamed"):
        lines.append(f"{_output.plural(unnamed['count'], 'nameless piece')} in {unnamed['folder']}: {unnamed['what']}.")
    lines.append(f"Looked in {', '.join(payload['looked_in'])}.")
    lines.extend(f"Not read: {place}: {why}" for place, why in payload.get("not_read", {}).items())
    return _output.printable_lines(lines)
