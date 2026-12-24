"""Settle a clash where each side of a merge only added lines of its own at one place, such as a route each at the end of a table."""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

from ..changes import diffs as _diffs
from ..core import throwaway as _throwaway
from . import parallel_collisions as _collisions

SIZE = 43  # Of the marks that Git puts around a clash here. No file has such a line by itself.
CLASH = re.compile(rb"^<{%d} [^\n]*\n(.*?)^\|{%d} [^\n]*\n(.*?)^={%d}\r?\n(.*?)^>{%d} [^\n]*\n?" % (SIZE, SIZE, SIZE, SIZE), re.DOTALL | re.MULTILINE)
# What a line gives a name to: it declares that, or begins with it as a key.
NAMED = re.compile(rb"\s*(?:(?:abstract|async|declare|default|export|private|pub|public|static)\s+)*"
                   rb"(?:(?:class|const|def|enum|fn|func|function|interface|let|mod|module|resource|struct|trait|type|val|var)\s+|(?=[\"']?[\w$.-]+[\"']?\s*[:=]))"
                   rb"[\"']?([\w$.-]+)")
NUMBER = re.compile(rb"(?<![\w.])\d+(?![\w.])")


def _marks(side: bytes) -> set[bytes]:
    """What of one side's lines the other must not have too: the names that they give, those lines that are no part of another one, and numbers, any
    of which may be the next of a row."""
    lines = [line.expandtabs() for line in side.splitlines() if re.search(rb"\w", line)]
    edge = min((len(line) - len(line.lstrip()) for line in lines), default=0)
    outer = [line for line in lines if len(line) - len(line.lstrip()) == edge and not line.lstrip().startswith((b"@", b"#["))]
    return {*(match[1] for line in outer if (match := NAMED.match(line))), *(line.strip() for line in outer), *(found for line in lines for found in NUMBER.findall(line))}


def _both(base: bytes, ours: bytes, theirs: bytes, env: Mapping[str, str]) -> bytes | None:
    """A file with the lines of both sides, or None where one did more than add its own at the place where the other did too."""
    with _throwaway.ThrowawayFolder(prefix="nicodeen-join-") as folder:
        for name, text in (("ours", ours), ("base", base), ("theirs", theirs)):
            Path(folder, name).write_bytes(text)
        ran = subprocess.run(["git", "merge-file", "-p", "--diff3", f"--marker-size={SIZE}", "ours", "base", "theirs"], cwd=folder, env=env, capture_output=True)
    clashes = CLASH.findall(ran.stdout)
    if ran.returncode != min(len(clashes), 127) or any(old or not _marks(one).isdisjoint(_marks(other)) for one, old, other in clashes):
        return None
    return CLASH.sub(rb"\1\3", ran.stdout)


def join(folder: Path, env: Mapping[str, str]) -> list[str]:
    """End a merge that stopped, if in each file that clashes both sides only added lines: it gets both, this side's first. The names of these files, or
    nothing where one clashes in another way, and then all of it stays as it was."""
    def git(*words: str, stdin: bytes | None = None) -> bytes:
        return _diffs._git(folder, *words, env=dict(env), stdin=stdin)

    found: dict[bytes, dict[bytes, list[bytes]]] = {}
    for entry in git("ls-files", "--unmerged", "-z").split(b"\0")[:-1]:
        about, _, name = entry.partition(b"\t")
        found.setdefault(name, {})[about.split()[2]] = about.split()[:2]
    whole = []
    for name, sides in found.items():
        kinds = {kind for kind, _ in sides.values()}
        if len(sides) != 3 or kinds not in ({b"100644"}, {b"100755"}) or PurePosixPath(os.fsdecode(name)).name in _collisions.LOCK_NAMES:
            return []
        if (text := _both(*(git("cat-file", "blob", sides[stage][1].decode()) for stage in (b"1", b"2", b"3")), env)) is None:
            return []
        whole.append((kinds.pop(), git("hash-object", "-w", "--stdin", stdin=text).strip(), name))
    if whole:
        git("update-index", "-z", "--index-info", stdin=b"".join(b"%b %b\t%b\0" % entry for entry in whole))
        git("checkout-index", "--force", "-z", "--stdin", stdin=b"".join(name + b"\0" for *_, name in whole))
        git("commit", "--quiet", "--no-edit", "--cleanup=strip")
    return [os.fsdecode(name) for *_, name in whole]
