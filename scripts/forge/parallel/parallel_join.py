"""Settle a clash where each side of a merge only added lines of its own at one place, such as a route each at the end of a table."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

from ..changes import diffs as _diffs
from ..changes import integrity as _integrity
from ..changes import provenance as _provenance
from ..core import throwaway as _throwaway
from . import parallel_collisions as _collisions
from . import parallel_ignored as _ignored

SIZE = 43  # Of the marks that Git puts around a clash here. No file has such a line by itself.
CLASH = re.compile(rb"^<{%d} [^\n]*\n(.*?)^\|{%d} [^\n]*\n(.*?)^={%d}\r?\n(.*?)^>{%d} [^\n]*\n?" % (SIZE, SIZE, SIZE, SIZE), re.DOTALL | re.MULTILINE)
# What a line gives a name to: it is a key in quotes, or it declares that, or begins with it as a key.
NAMED = re.compile(rb"\s*(?:(?:abstract|async|declare|default|export|private|pub|public|static)\s+)*(?:[\"']([^\"'\n]+)[\"']\s*(?:=>|[:=])|"
                   rb"(?:(?:class|const|def|enum|fn|func|function|interface|let|mod|module|resource|struct|trait|type|val|var)\s+|(?=[\"']?[\w$.-]+[\"']?\s*[:=]))"
                   rb"[\"']?([\w$.-]+))")
KEY = re.compile(rb"([^\s\"'#-][^#\n]*?)\s*:(?:\s|$)")  # Of a YAML file, which can be a path or some words.
# What a call is about, such as the path of a route, and what a tag is called. Where two are about the same thing, one of them counts for nothing.
CALLED = re.compile(rb"[\w$.!?]+\s*\(?\s*[\"']([^\"'\n]+)[\"']|<[^>]*?\s(?:id|key|name|path)=[\"']([^\"'\n]+)[\"']")
NUMBER = re.compile(rb"(?<![\w.])(?:0[xX][\da-fA-F]+|\d+)(?![\w.])")
# How a line begins that takes in those after it although they stand no deeper: a table of a TOML file, a line of dashes, a fence, a build stage, or who may see them.
HEAD = re.compile(rb"\[[^\]]*\]{1,2}\s*(?:[#;].*)?$|`{3}|([-=~^*#_+])\1{2,}\s*$|(?:FROM|Host|Match|User-agent:)\s|(?:module_function|private|protected|public)\s*:?$")
HEADING = re.compile(rb"[#=]+\s|!")  # In a text, or what a .gitignore takes out again. Elsewhere it is a comment.
# Files in which no blank line ends a list or a table. Any other is read as a text.
CODE = (_integrity.CODE_SUFFIXES - {".svelte", ".vue"}) | {".cfg", ".css", ".graphql", ".ini", ".json", ".jsonc", ".less", ".prisma", ".proto", ".scss", ".sql",
                                                          ".tf", ".toml", ".yaml", ".yml"}
JSON, STYLES, YAML = {".json", ".jsonc"}, {".css", ".less", ".scss"}, {".yaml", ".yml"}
SCRIPTS = _integrity.JS_SUFFIXES - {".svelte", ".vue"}
ENTRY, QUOTED_ENTRY = re.compile(rb"[\w$\"'-]+\s*:(?!:)"), re.compile(rb"[\"'][^\"'\n]*[\"']\s*:(?!:)")  # Of an object there, and of one anywhere.
DIRECTIVES = {".c", ".cc", ".cpp", ".cs", ".cxx", ".fs", ".h", ".hpp", ".m", ".mm", ".swift"}  # `#if` begins no comment there.
STRINGS = (DIRECTIVES - {".cs", ".fs", ".swift"}) | {".py", ".pyi"}  # Two strings in a row are one there.
WORDS = {"", ".bash", ".cmake", ".ex", ".exs", ".lua", ".mk", ".rake", ".rb", ".sh", ".zsh"}  # A block ends with a word there.
QUOTED = re.compile(rb"\w{0,2}[\"']")
LONG = (b'"""', b"'''", b"`")  # Begins a string of several lines, and ends it. What stands in one can be a sentence or another language.
PROSE = re.compile(rb"(?:[A-Za-z'-]+,? ){3}.*(?<![.!?:;])(?<![.!?:;][\"'`)*_])$")  # A sentence that goes on in the next line.
ITEM = re.compile(rb"(?:[-*+]|\d+[.)])\s|\|")  # Of a list, or a row of a table.
CHAINED = re.compile(rb"\??\.\w|&&|\|\||[?:=]\s")  # With the line before it.
CLOSES = re.compile(rb"</|(?:end\w*|fi|done|esac)\b")
CLOSED = re.compile(rb"(?:#\s*)?(?:end\w*|fi|done|esac)\b\W*$|</[\w.:-]*>\W*$|[{<][{%?]\W*(?:end\w*|(?<=/)\w+)\W*$")  # And nothing else, as `}` does.
GOES_ON = re.compile(rb"[\s\])}]*(?:catch|elif|else|elseif|elsif|ensure|except|finally|rescue)\b")  # With what stands before it.
FIRST = re.compile(rb"#!|[\"']use [\w -]+[\"']|@(?:charset|forward|import|use)\b|from __future__\b")  # It works only before everything else.
# Nothing after it runs, or in another place, as another user or for nobody.
LEAVES = re.compile(rb"(?:break|continue|exit|goto|raise|return|throw)\b|if __name__\b|(?:case\s+)?_\s*(?:[=-]>|:)|else\s*->|\*\)|(?:CMD|ENTRYPOINT|SHELL|USER|WORKDIR|cd)\s")
CASE = re.compile(rb"(?:case\b.*|default\s*):")
NO_FALL = {".go", ".py", ".pyi", ".rb", ".swift"}  # One case never runs into the next one there.
OPEN_ENDED = re.compile(rb"(?:\\|&&|\|\|?|=|[=-]>|\s[-+*/?])$")  # The next line belongs to it.
REMARK = re.compile(rb"\s+(?:#|//)\s[^\"'`]*$")  # At the end of a line.
# A line that speaks of the one after it: a comment, a decorator or an attribute alone in its line, or a word such as `static`.
INSIDE = rb"(?:[^()]|\((?:[^()]|\([^()]*\))*\))*"
SPEAKS = re.compile(rb"//|/\*|\*/|<!--|-->|\{#|\{\{!|\{/\*|\"{3}$|(?:--|;+|%+)(?:\s|$)|#(?:[\s#=-]|$|\s*pragma\s+(?!once))"
                    rb"|(?:@(?!end\b)[\w.:$]+(?:\(" + INSIDE + rb"(?:\)|$))?\s*)+$|@(?:doc|impl|moduledoc|spec|typedoc)\b|#?!?\[(?:.*\]|[^\]]*[(\[{,])$"
                    rb"|(?:(?:abstract|async|const|default|export|extern|final|inline|internal|override|private|protected|public|static|unsafe|virtual)\b\s*)+(?:\"C\")?:?$"
                    rb"|template\s*<.*>$|desc\s")
HOLDS = (b"@", b"#[")  # It speaks of the next thing alone, and not of a list or a block.
# Marks that come in pairs, those that end something in the group: brackets, comments, and the blocks and tags of a template.
VOID = rb"(?:area|base|br|col|embed|hr|img|input|link|meta|param|source|track|wbr)\b"
PAIRS = [re.compile(pair, re.MULTILINE) for pair in (
    rb"([\])}])|[\[({]", rb"^(?:(?!<!--).)*?(-->)\s*$|<!--(?!.*-->)", rb"^(?:(?!/\*).)*?(?:^|[\s*])(\*/)\s*$|(?:^|\s)/\*(?!.*\*/)",
    rb"(?:\{\{|\{%|<%|<\?(?:php)?)[-+~]?\s*(?:(/(?!\*)|end)|#|(?:autoescape|block\w*|call|capture|case|comment|define|each|filter|for|foreach|if\w*|macro|range|raw"
    rb"|spaceless|switch|unless|verbatim|while|with)\b)|\bdo(?:\s*\|[^|]*\|)?\s*-?%>")]
DIRECTIVE = re.compile(rb"^\s*#\s*(?:(endif|endregion)|if\w*|region)\b", re.MULTILINE)
WHOLE_LINE = re.compile(rb"\s*#\s*(?:define|elif\w*|else|endif|endregion|error|if\w*|import|include|nullable|pragma|region|undef|warning)\b")  # It ends as it is.
TAG = re.compile(rb"(?:<(/)[\w:.-]*|(?<![\w.)\]])<(?!/|" + VOID + rb")(?:[A-Za-z][\w:.-]*)?(?=[\s>]))(?:[^<>]*[^<>/])?>", re.IGNORECASE)
BLOCK = re.compile(rb"^(?:(end\w*|fi|done|esac)\b|(?:begin|case|class|def(?:macro|module|p)?|define|for|foreach|(?:local )?function|if\w*|macro|module|unless|until|while)\b"
                   rb"(?!.*(?:\bdo:|\b(?:end|fi|done|esac)\b|\{$))|(?!do\b).*\bdo(?:\s*\|.*\|)?$)", re.MULTILINE)
WHOLE = _collisions.LOCK_NAMES | {".gitattributes", "CODEOWNERS"}  # A tool writes it, or its later lines go before its earlier ones.


def _marks(side: bytes, suffix: str) -> set[bytes]:
    """What of one side's lines the other must not have too: the names that they give, those lines that are no part of another one, and numbers, any
    of which may be the next of a row."""
    lines = [line.expandtabs() for line in side.splitlines() if re.search(rb"\w", line)]
    edge = min((_depth(line) for line in lines), default=0)
    outer = [line.strip() for line in lines if _depth(line) == edge and not line.lstrip().startswith((b"@", b"#[")) and not CLOSED.match(line.strip())]
    found = [match for line in outer for match in (NAMED.match(line), CALLED.match(line), suffix in YAML and KEY.match(line)) if match]
    return {*(next(filter(None, match.groups())) for match in found), *outer, *(found for line in lines for found in NUMBER.findall(line))}


def _depth(line: bytes) -> int:
    return len(line) - len(line.lstrip())


def _open(side: bytes, outer: list[bytes], suffix: str) -> list[tuple[int, int]]:
    """For each kind of mark that comes in pairs, how many that began before it one side ends, below nought, and how many it leaves open."""
    kinds, found = [(pair, side) for pair in PAIRS], [(0, side.count(mark) % 2) for mark in LONG]
    if suffix in DIRECTIVES:
        kinds.append((DIRECTIVE, side))
    if suffix not in CODE or suffix in SCRIPTS or suffix == ".php":
        words = re.sub(rb"=>|`[^`\n]*`", b"", side)
        kinds.append((TAG, words if suffix in SCRIPTS else words.replace(b"<", b" <")))  # `Map<K>` is a type there.
    if suffix in WORDS:
        kinds.append((BLOCK, b"\n".join(outer)))
    for pair, text in kinds:
        lowest = now = 0
        for mark in pair.finditer(text):
            now += -1 if mark[1] else 1
            lowest = min(lowest, now)
        found.append((lowest, now))
    return found


def _ends(before: bytes, mine: list[bytes], begin: bytes, suffix: str) -> bool:
    """Whether the last line of one side ends as a line has to that another one follows, such as with the comma of a list. The line before both shows it."""
    if not (lines := [line for line in mine if suffix not in DIRECTIVES or not WHOLE_LINE.match(line)]):
        return not mine[-1].endswith(b"\\")
    before, last = (REMARK.sub(b"", line) for line in (before.rstrip().rpartition(b"\n")[2], lines[-1].strip()))
    entry = before.endswith(b"{") and (ENTRY if suffix in SCRIPTS - _integrity.TS_SUFFIXES else QUOTED_ENTRY).match(last)
    if suffix in JSON or before.endswith((b",", b"[")) or before.endswith(b"(") and suffix != ".go" or suffix in STRINGS and QUOTED.match(begin) or entry:
        return last.endswith(b",")
    if suffix in STYLES or before.endswith(b";"):
        return last.endswith((b";", b"}"))
    if suffix in SCRIPTS and begin.startswith((b"(", b"[", b"`")):
        return False  # It would go on with the line before it.
    return bool(OPEN_ENDED.search(before)) == bool(OPEN_ENDED.search(last)) if suffix in CODE else before.endswith(b"\\") == last.endswith(b"\\")


def _spoken(text: bytes, edge: int) -> list[bytes]:
    """The lines at the end of a text that speak of whatever comes next, such as a decorator, from the last one up."""
    found, until = [], 0
    for line in map(bytes.expandtabs, reversed(text.splitlines())):
        if words := line.strip():
            found.append(words)
            if _depth(line) <= edge and SPEAKS.match(words):
                until = len(found)
            elif _depth(line) <= edge and words[:1] not in (b")", b"]", b"}"):
                break
    return found[:until]


def _follows(before: bytes, one: bytes, other: bytes, after: bytes, suffix: str) -> bool:
    """Whether the lines of the other side, put after those of this one, still belong to what they were added to, and what comes after them as well: the
    same block, table or list. Where that is not plain, somebody has to look. In a text, both have to add to one list, table or paragraph."""
    code, (mine, theirs) = suffix in CODE, ([line.expandtabs().rstrip() for line in side.splitlines()] for side in (one, other))
    if not code and any(not line or HEAD.match(line.lstrip()) or HEADING.match(line.lstrip()) for line in (*mine, *theirs)):
        return False
    mine, theirs = ([line for line in side if line] for side in (mine, theirs))
    if not mine or not theirs:
        return True
    edge, comes = min(map(_depth, (*mine, *theirs))), re.search(rb"[^\n]*\S", after)
    outer, beside = ([line[edge:] for line in side if _depth(line) == edge] for side in (mine, theirs))
    if _depth(mine[0]) > edge or _depth(theirs[0]) > edge or comes and _depth(comes[0].expandtabs()) > edge:
        return False  # One side starts deeper, or what comes after them belongs to one of them.
    if (levels := _open(one, outer, suffix)) != _open(other, beside, suffix) or any(left for _, left in levels):
        return False  # One side ends the block that it stands in and opens another, or leaves one open.
    if any(before.count(mark) % 2 for mark in LONG) if code else any(map(PROSE.match, (before.rstrip().rpartition(b"\n")[2].strip(), outer[-1]))):
        return False
    begin, last, block = beside[0], mine[-1].strip(), next((line for line in reversed(outer) if line[:1] not in (b")", b"]", b"}")), b"")
    if not _ends(before, mine, begin, suffix) or last.endswith(b":") and suffix not in YAML:
        return False
    if (spoken := _spoken(one, edge)) != (given := _spoken(before, edge)) and (spoken or any(line.startswith(HOLDS) for line in given)):
        return False  # It speaks of what came after it, and would speak of the other side's lines.
    if CASE.match(block) and suffix not in NO_FALL and not any(re.search(rb"\b(?:break|continue|exit|goto|return|throw)\b", line) for line in mine[-2:]):
        return False
    if any(map(LEAVES.match, outer)) or GOES_ON.match(begin) or bool(CLOSES.match(outer[0])) != bool(CLOSES.match(begin)):
        return False
    if FIRST.match(begin) and not all(map(FIRST.match, outer)) or code and suffix not in STYLES | YAML and CHAINED.match(begin) and not all(map(CHAINED.match, outer)):
        return False
    if ITEM.match(begin) and not all(map(ITEM.match, outer)) or not (code or ITEM.match(begin)) and any(map(ITEM.match, outer)):
        return False
    heads = [line for line in outer if HEAD.match(line)]
    return not heads or bool(HEAD.match(begin)) and (begin.startswith(b"[[") or not any(line.startswith(b"[[") for line in heads))


def _both(base: bytes, ours: bytes, theirs: bytes, env: Mapping[str, str], suffix: str) -> bytes | None:
    """A file with the lines of both sides, or None where one did more than add its own beside those of the other."""
    with _throwaway.ThrowawayFolder(prefix="nicodeen-join-") as folder:
        for name, text in (("ours", ours), ("base", base), ("theirs", theirs)):
            Path(folder, name).write_bytes(text)
        for how in (["--diff-algorithm=histogram"], []):  # As `git merge` compares. One before 2.44 takes no word about it.
            ran = subprocess.run(["git", "merge-file", "-p", "--diff3", f"--marker-size={SIZE}", *how, "ours", "base", "theirs"], cwd=folder, env=env, capture_output=True)
            if ran.returncode != 129:
                break
    clashes = [(CLASH.sub(rb"\1\3", ran.stdout[:clash.start()]), *clash.groups(), CLASH.sub(rb"\1\3", ran.stdout[clash.end():])) for clash in CLASH.finditer(ran.stdout)]
    if ran.returncode != min(len(clashes), 127) or any(
            old or not _marks(one, suffix).isdisjoint(_marks(other, suffix)) or not _follows(before, one, other, after, suffix)
            for before, one, old, other, after in clashes):
        return None
    return CLASH.sub(rb"\1\3", ran.stdout)


def _names(sides: bytes) -> set[str]:
    """The files of which Git lists the sides."""
    return {os.fsdecode(entry.partition(b"\t")[2]) for entry in filter(None, sides.split(b"\0"))}


def _joined(folder: Path, env: Mapping[str, str], sides: bytes) -> list[tuple[bytes, bytes, bytes]]:
    """What becomes of the files that a merge could not join, given their sides as Git lists them, where both only added lines to each: its mode, its text
    and its name. Or nothing."""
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
        if len(stages) != 3 or kinds not in ({b"100644"}, {b"100755"}) or path.name in WHOLE:
            return []
        if (text := _both(*(git("cat-file", "blob", stages[stage][1].decode()) for stage in (b"1", b"2", b"3")), env, path.suffix)) is None:
            return []
        whole.append((kinds.pop(), git("hash-object", "-w", "--stdin", stdin=text).strip(), name))
    return whole


def join(folder: Path, env: Mapping[str, str]) -> list[str]:
    """End a merge that stopped, if in each file that clashes both sides only added lines: it gets both, this side's first. The names of these files, or
    nothing where one clashes in another way, and then all of it stays as it was. ValueError when Git makes no commit of it, such as for a hook."""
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
