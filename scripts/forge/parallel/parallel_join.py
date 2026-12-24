"""Settle a clash where each side of a merge only added lines of its own at one place, such as a route each at the end of a table."""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

from ..changes import diffs as _diffs
from ..changes import integrity as _integrity
from ..core import throwaway as _throwaway
from . import parallel_collisions as _collisions

SIZE = 43  # Of the marks that Git puts around a clash here. No file has such a line by itself.
CLASH = re.compile(rb"^<{%d} [^\n]*\n(.*?)^\|{%d} [^\n]*\n(.*?)^={%d}\r?\n(.*?)^>{%d} [^\n]*\n?" % (SIZE, SIZE, SIZE, SIZE), re.DOTALL | re.MULTILINE)
# What a line gives a name to: it declares that, or begins with it as a key.
NAMED = re.compile(rb"\s*(?:(?:abstract|async|declare|default|export|private|pub|public|static)\s+)*"
                   rb"(?:(?:class|const|def|enum|fn|func|function|interface|let|mod|module|resource|struct|trait|type|val|var)\s+|(?=[\"']?[\w$.-]+[\"']?\s*[:=]))"
                   rb"[\"']?([\w$.-]+)")
NUMBER = re.compile(rb"(?<![\w.])(?:0[xX][\da-fA-F]+|\d+)(?![\w.])")
# How a line begins that takes in those after it although they stand no deeper: a table of a TOML file, a line of dashes, a fence or a build stage.
HEAD = re.compile(rb"\[[^\]]*\]{1,2}\s*(?:[#;].*)?$|`{3}|([-=~^*#_+])\1{2,}\s*$|FROM\s")
HEADING = re.compile(rb"[#=]+\s|!")  # In a text, or what a .gitignore takes out again. Elsewhere it is a comment.
# Files in which no blank line ends a list or a table. Any other is read as a text.
CODE = (_integrity.CODE_SUFFIXES - {".svelte", ".vue"}) | {".cfg", ".css", ".graphql", ".ini", ".json", ".jsonc", ".less", ".prisma", ".proto", ".scss", ".sql",
                                                          ".tf", ".toml", ".yaml", ".yml"}
JSON, STYLES = {".json", ".jsonc"}, {".css", ".less", ".scss"}
STRINGS = {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".m", ".mm", ".py", ".pyi"}  # Two strings in a row are one there.
QUOTED = re.compile(rb"\w{0,2}[\"']")
ITEM = re.compile(rb"(?:[-*+]|\d+[.)])\s|\|")  # Of a list, or a row of a table.
CLOSES = re.compile(rb"</|(?:end\w*|fi|done|esac)\b")
GOES_ON = re.compile(rb"[\s\])}]*(?:catch|elif|else|elseif|elsif|ensure|except|finally|rescue)\b")  # With what stands before it.
LEAVES = re.compile(rb"(?:break|continue|exit|goto|raise|return|throw)\b")  # Nothing after it runs.
WHOLE = _collisions.LOCK_NAMES | {".gitattributes", "CODEOWNERS"}  # A tool writes it, or its later lines go before its earlier ones.


def _marks(side: bytes) -> set[bytes]:
    """What of one side's lines the other must not have too: the names that they give, those lines that are no part of another one, and numbers, any
    of which may be the next of a row."""
    lines = [line.expandtabs() for line in side.splitlines() if re.search(rb"\w", line)]
    edge = min((len(line) - len(line.lstrip()) for line in lines), default=0)
    outer = [line for line in lines if len(line) - len(line.lstrip()) == edge and not line.lstrip().startswith((b"@", b"#["))]
    return {*(match[1] for line in outer if (match := NAMED.match(line))), *(line.strip() for line in outer), *(found for line in lines for found in NUMBER.findall(line))}


def _brackets(side: bytes) -> tuple[int, int]:
    """How many brackets that stood before it one side closes, below nought, and how many it leaves open."""
    lowest = now = 0
    for mark in re.findall(rb"[][(){}]", side):
        now += 1 if mark in b"([{" else -1
        lowest = min(lowest, now)
    return lowest, now


def _ends(before: bytes, last: bytes, begin: bytes, suffix: str) -> bool:
    """Whether the last line of one side ends as a line has to that another one follows, such as with the comma of a list. The line before both shows it."""
    if suffix in JSON or before.endswith((b",", b"[")) or before.endswith(b"(") and suffix != ".go" or suffix in STRINGS and QUOTED.match(begin):
        return last.endswith(b",")
    if suffix in STYLES or before.endswith(b";"):
        return last.endswith((b";", b"}"))
    return before.endswith(b"\\") == last.endswith(b"\\")


def _follows(before: bytes, one: bytes, other: bytes, suffix: str) -> bool:
    """Whether the lines of the other side, put after those of this one, still belong to what they were added to: the same block, table or list.
    Where that is not plain, somebody has to look. In a text, both have to add to one list, table or paragraph."""
    code, (mine, theirs) = suffix in CODE, ([line.expandtabs().rstrip() for line in side.splitlines()] for side in (one, other))
    if not code and any(not line or HEAD.match(line.lstrip()) or HEADING.match(line.lstrip()) for line in (*mine, *theirs)):
        return False
    mine, theirs = ([line for line in side if line] for side in (mine, theirs))
    if not mine or not theirs:
        return True
    edge = min(len(line) - len(line.lstrip()) for line in (*mine, *theirs))
    outer, start, begin = [line[edge:] for line in mine if line[edge:edge + 1].strip()], mine[0][edge:], theirs[0][edge:]
    if not start[:1].strip() or not begin[:1].strip() or _brackets(one) != _brackets(other) or _brackets(one)[1]:
        return False  # One side starts deeper, or ends the block that it stands in and opens another.
    if not _ends(before.rstrip(), mine[-1], begin, suffix):
        return False
    if any(map(LEAVES.match, outer)) or GOES_ON.match(begin) or bool(CLOSES.match(start)) != bool(CLOSES.match(begin)):
        return False
    if ITEM.match(begin) and not all(map(ITEM.match, outer)) or not (code or ITEM.match(begin)) and any(map(ITEM.match, outer)):
        return False
    heads = [line for line in map(bytes.lstrip, mine) if HEAD.match(line)]
    return not heads or bool(HEAD.match(begin)) and (begin.startswith(b"[[") or not any(line.startswith(b"[[") for line in heads))


def _both(base: bytes, ours: bytes, theirs: bytes, env: Mapping[str, str], suffix: str) -> bytes | None:
    """A file with the lines of both sides, or None where one did more than add its own beside those of the other."""
    with _throwaway.ThrowawayFolder(prefix="nicodeen-join-") as folder:
        for name, text in (("ours", ours), ("base", base), ("theirs", theirs)):
            Path(folder, name).write_bytes(text)
        ran = subprocess.run(["git", "merge-file", "-p", "--diff3", f"--marker-size={SIZE}", "ours", "base", "theirs"], cwd=folder, env=env, capture_output=True)
    clashes = [(ran.stdout[:clash.start()], *clash.groups()) for clash in CLASH.finditer(ran.stdout)]
    if ran.returncode != min(len(clashes), 127) or any(
            old or not _marks(one).isdisjoint(_marks(other)) or not _follows(before, one, other, suffix) for before, one, old, other in clashes):
        return None
    return CLASH.sub(rb"\1\3", ran.stdout)


def join(folder: Path, env: Mapping[str, str]) -> list[str]:
    """End a merge that stopped, if in each file that clashes both sides only added lines: it gets both, this side's first. The names of these files, or
    nothing where one clashes in another way, and then all of it stays as it was. ValueError when Git makes no commit of it, such as for a hook."""
    def git(*words: str, stdin: bytes | None = None) -> bytes:
        return _diffs._git(folder, *words, env=dict(env), stdin=stdin)

    found: dict[bytes, dict[bytes, list[bytes]]] = {}
    for entry in git("ls-files", "--unmerged", "-z").split(b"\0")[:-1]:
        about, _, name = entry.partition(b"\t")
        found.setdefault(name, {})[about.split()[2]] = about.split()[:2]
    how = git("check-attr", "-z", "--stdin", "merge", stdin=b"".join(name + b"\0" for name in found)).split(b"\0")[2::3]
    if not {*how} <= {b"unspecified", b"set", b"text"}:  # `-merge`, `binary` or a merge driver: the project settles such a clash in its own way.
        return []
    whole = []
    for name, sides in found.items():
        kinds, path = {kind for kind, _ in sides.values()}, PurePosixPath(os.fsdecode(name))
        if len(sides) != 3 or kinds not in ({b"100644"}, {b"100755"}) or path.name in WHOLE:
            return []
        if (text := _both(*(git("cat-file", "blob", sides[stage][1].decode()) for stage in (b"1", b"2", b"3")), env, path.suffix)) is None:
            return []
        whole.append((kinds.pop(), git("hash-object", "-w", "--stdin", stdin=text).strip(), name))
    if whole:
        git("update-index", "-z", "--index-info", stdin=b"".join(b"%b %b\t%b\0" % entry for entry in whole))
        git("checkout-index", "--force", "--index", "-z", "--stdin", stdin=b"".join(name + b"\0" for *_, name in whole))
        git("commit", "--quiet", "--no-edit", "--cleanup=strip")
    return [os.fsdecode(name) for *_, name in whole]
