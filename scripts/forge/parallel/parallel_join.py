"""Settle a clash where each side of a merge only added whole entries of its own at one place, such as an import or a function each."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

from ..changes import diffs as _diffs
from ..changes import provenance as _provenance
from ..core import throwaway as _throwaway
from . import parallel_collisions as _collisions
from . import parallel_entries as _entries
from . import parallel_ignored as _ignored

SIZE = 43  # Of the marks that Git puts around a clash here. No file has such a line by itself.
CLASH = re.compile(rb"^<{%d} [^\n]*\n(.*?)^\|{%d} [^\n]*\n(.*?)^={%d}\r?\n(.*?)^>{%d} [^\n]*\n?" % (SIZE, SIZE, SIZE, SIZE), re.DOTALL | re.MULTILINE)


def _both(base: bytes, ours: bytes, theirs: bytes, env: Mapping[str, str], called: str) -> bytes | None:
    """A file with the lines of both sides, or None where one did more than add whole entries of its own beside those of the other."""
    with _throwaway.ThrowawayFolder(prefix="nicodeen-join-") as folder:
        for name, text in (("ours", ours), ("base", base), ("theirs", theirs)):
            Path(folder, name).write_bytes(text)
        for how in (["--diff-algorithm=histogram"], []):  # As `git merge` compares. One before 2.44 takes no word about it.
            ran = subprocess.run(["git", "merge-file", "-p", "--diff3", f"--marker-size={SIZE}", *how, "ours", "base", "theirs"], cwd=folder, env=env, capture_output=True)
            if ran.returncode != 129:
                break
    clashes = [(CLASH.sub(rb"\1\3", ran.stdout[:clash.start()]), *clash.groups(), CLASH.sub(rb"\1\3", ran.stdout[clash.end():])) for clash in CLASH.finditer(ran.stdout)]
    if ran.returncode != min(len(clashes), 127) or any(
            old or not _entries.together(before, one, other, after, called) for before, one, old, other, after in clashes):
        return None
    return CLASH.sub(rb"\1\3", ran.stdout)


def _names(sides: bytes) -> set[str]:
    """The files of which Git lists the sides."""
    return {os.fsdecode(entry.partition(b"\t")[2]) for entry in filter(None, sides.split(b"\0"))}


def _joined(folder: Path, env: Mapping[str, str], sides: bytes) -> list[tuple[bytes, bytes, bytes]]:
    """What becomes of the files that a merge could not join, given their sides as Git lists them, where both only added whole entries at each place: its
    mode, its text and its name. Or nothing."""
    def git(*words: str, stdin: bytes | None = None) -> bytes:
        return _diffs._git(folder, *words, env=dict(env), stdin=stdin)

    found: dict[bytes, dict[bytes, list[bytes]]] = {}
    for entry in filter(None, sides.split(b"\0")):
        about, _, name = entry.partition(b"\t")
        found.setdefault(name, {})[about.split()[2]] = about.split()[:2]
    how = git("check-attr", "-z", "--stdin", "merge", stdin=b"".join(name + b"\0" for name in found)).split(b"\0")[2::3]
    if not {*how} <= {b"unspecified", b"set", b"text"}:  # `-merge`, `binary` or a merge driver: the project settles such a clash in its own way.
        return []
    whole = []
    for name, stages in found.items():
        kinds, path = {kind for kind, _ in stages.values()}, PurePosixPath(os.fsdecode(name))
        if len(stages) != 3 or kinds not in ({b"100644"}, {b"100755"}) or path.name in _collisions.LOCK_NAMES:
            return []  # Such as a lockfile, which a tool writes
        if (text := _both(*(git("cat-file", "blob", stages[stage][1].decode()) for stage in (b"1", b"2", b"3")), env, path.name)) is None:
            return []
        whole.append((kinds.pop(), git("hash-object", "-w", "--stdin", stdin=text).strip(), name))
    return whole


def join(folder: Path, env: Mapping[str, str]) -> list[str]:
    """End a merge that stopped, if in each file that clashes both sides only added entries to a list: it gets both, this side's first. The names of these
    files, or nothing where one clashes in another way, and then all of it stays as it was. ValueError when Git makes no commit of it, such as for a hook."""
    if whole := _joined(folder, env, _diffs._git(folder, "ls-files", "--unmerged", "-z", env=dict(env))):
        for words, stdin in ((("update-index", "-z", "--index-info"), b"".join(b"%b %b\t%b\0" % entry for entry in whole)),
                             (("checkout-index", "--force", "--index", "-z", "--stdin"), b"".join(name + b"\0" for *_, name in whole)),
                             (("commit", "--quiet", "--no-edit", "--cleanup=strip"), None)):
            _diffs._git(folder, *words, env=dict(env), stdin=stdin)
    return [os.fsdecode(name) for *_, name in whole]


# Who settled a clash

def _others(folder: Path, env: Mapping[str, str], sides: bytes, names: Iterable[str], *where: str) -> bool:
    """Whether some files hold something else in a place than `join` makes of their sides. `where` ends with how Git calls the place."""
    ours = {os.fsdecode(name): text.decode() for _, text, name in _joined(folder, env, sides)}
    return any(ours.get(name, "nothing") != (_provenance.git(folder, *where[:-1], where[-1] + name, check=False) or "").strip() for name in names)


def by_hand(folder: Path, env: Mapping[str, str], changed: Iterable[str]) -> bool:
    """Whether somebody began to settle a merge that stopped, given what differs from the last commit: a clash is settled, or a file has other words since
    then, and not as `join` leaves it that ended too early."""
    settled = _diffs._git(folder, "ls-files", "--resolve-undo", "-z", env=dict(env))
    begun = _ignored.written(folder / (_provenance.git(folder, "rev-parse", "--git-path", "MERGE_HEAD") or "").strip())
    late = [name for name in changed if _ignored.written(folder / name) > begun]
    return _others(folder, env, settled, _names(settled), "rev-parse", "--verify", "--quiet", ":0:") or _others(folder, env, settled, late, "hash-object", "--", "")


def by_itself(folder: Path, env: Mapping[str, str], merge: str) -> bool:
    """Whether Git and `join` make a merge of its two sides without anybody, as far as its clashes show."""
    ran = subprocess.run(["git", "merge-tree", "--write-tree", "-z", "--no-messages", f"{merge}^1", f"{merge}^2"], cwd=folder, env=env, capture_output=True)
    sides = ran.stdout.partition(b"\0")[2] if ran.returncode == 1 else b""  # A Git before 2.38 has no such command.
    return not _others(folder, env, sides, _names(sides), "rev-parse", "--verify", "--quiet", f"{merge}:")
