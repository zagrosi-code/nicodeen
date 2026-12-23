"""What merges without a clash and breaks all the same: one side took away or changed what the other side's new lines count on.

Git compares lines, not names, so nobody hears of it before a build or a test does. Each lead says where to look; it proves nothing.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
import posixpath
import re
from typing import Any

from . import integrity as _integrity
from . import leftovers as _leftovers
from . import merge_loss as _loss
from . import provenance as _provenance
from . import verification as _verification

SAID = {"gone": "{used_by} uses {name}, which {by} removed or renamed", "changed": "{used_by} calls {name}, whose parameters {by} changed",
        "moved": "{used_by} imports {name}, which {by} removed or moved", "number": "both sides added a number {name}"}
WORD = re.compile(r"[A-Za-z_$][\w$]{2,}")
STRING = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`[^`]*`")
IMPORTED = re.compile(r"['\"]([\w@./-]+)['\"]|^\s*(?:from|import)\s+([\w.]+)")
NUMBERED = re.compile(r"[Vv]?(\d{2,})[_-]")
At = tuple[str, int, str]  # A file, a line in it and its text.


def _lines(changes: dict[str, _integrity.FileChange], new: bool) -> list[At]:
    """A side's new, or removed, lines of code that people write."""
    return [(change.path if new else old, number, text) for old, change in changes.items()
            if PurePosixPath(old).suffix.lower() in _integrity.CODE_SUFFIXES and not _leftovers.GENERATED.search(old)
            for hunk in change.hunks for number, text in (hunk.added if new else hunk.removed) if len(text) < _loss.LONG]


def _definitions(lines: list[At]) -> dict[str, At]:
    """What the lines define, by name. A method's name counts when it is telling: `run` or `domain` could be anybody's."""
    found: dict[str, At] = {}
    for path, number, text in lines:
        name, value = _loss.defined(text)
        if len(name) > 2 and (not text[:1].isspace() or not value and re.search(r"[^_]_|[a-z][A-Z]", name)):
            found.setdefault(name, (path, number, text.strip()))
    return found


def _uses(lines: list[At]) -> dict[str, list[At]]:
    """The names in lines of code, outside of strings and comments."""
    found: dict[str, list[At]] = defaultdict(list)
    for path, number, text in lines:
        bare = STRING.sub("''", text).split("#" if PurePosixPath(path).suffix.lower() in _leftovers.HASH else "//", 1)[0]
        if not bare.lstrip().startswith(("*", "/*")):
            for name in set(WORD.findall(bare)) - {_loss.defined(text)[0]}:
                if re.search(rf"(?:[(.:<\[{{=!&|@,]\s*|\b(?:new|extends|implements|raise|throw|import|return)\s+){re.escape(name)}\b"
                             rf"|(?<![\w$]){re.escape(name)}\s*(?:[(<\[]|::|\.\w)", bare):
                    found[name].append((path, number, text.strip()))
    return found


def _parameters(text: str) -> list[str]:
    """The names of a definition's parameters; one that a caller may leave out ends in `?`."""
    inner = text[text.find("(") + 1:text.rfind(")")] if "(" in text else ""
    return [re.sub(r"[^\w$].*", "", part.strip().lstrip("*&. ")) + ("?" if re.search(r"[=?*&]|:$|\.\.\.", part) else "")
            for part in re.sub(r"[\[({<][^\[\](){}<>]*[\])}>]", "", inner).split(",") if part.strip()]


def _breaks(old: str, new: str) -> bool:
    """Whether a call written for the old definition may fail with the new one."""
    before, after = _parameters(old), _parameters(new)
    return before != after[:len(before)] or any(not name.endswith("?") for name in after[len(before):])


def _imports(path: str, text: str) -> set[str]:
    """The files that an import may mean, without their endings: from the top (`/src/util`) where it says so, else the end of a path."""
    found = set()
    for quoted, dotted in IMPORTED.findall(text):
        name = quoted or dotted
        if not quoted:
            dots = len(name) - len(name.lstrip("."))
            name = ("./" + "../" * (dots - 1) if dots else "") + name.lstrip(".").replace(".", "/")
        name = posixpath.normpath(posixpath.join("/", posixpath.dirname(path), name)) if name.startswith(".") else name.lstrip("@~/")
        found.add(re.sub(r"\.(?:[cm]?[jt]sx?|py|rb|css|scss)$", "", name))
    return found - {""}


def _meant(name: str, path: str) -> bool:
    """Whether an import's name leads to a file, which may be the index of a folder."""
    stem = "/" + re.sub(r"/(?:index|__init__)$", "", str(PurePosixPath(path).with_suffix("")))
    return stem == name if name.startswith("/") else stem.endswith("/" + name)


def find(root: Path, names: list[str], changes: list[dict[str, _integrity.FileChange]], tree: str | None) -> list[dict[str, Any]]:
    """The leads, given both sides' names and changes and the tree that holds the result, or None for the files on disk."""
    leads: list[dict[str, Any]] = []

    def lead(kind: str, name: str, at: At, used: list[At], side: int, **more: str) -> None:
        text = {key: _verification.redact(line) for key, line in ({"was": at[2], "used": used[0][2]} | more).items()}
        leads.append({"kind": kind, "name": name, "by": names[side], "at": f"{at[0]}:{at[1]}", **text,
                      "used_by": names[1 - side], "used_at": [f"{path}:{line}" for path, line, _ in used[:3]]})

    listed = ["ls-tree", "-r", "-z", "--name-only", tree] if tree else ["ls-files", "-z"]
    files = [name for name in (_provenance.git(root, *listed, check=False) or "").split("\0") if name]
    for side in (0, 1):
        written = _lines(changes[1 - side], True)
        old, new, uses = _definitions(_lines(changes[side], False)), _definitions(_lines(changes[side], True)), _uses(written)
        shared = sorted(old.keys() & uses.keys())
        words = [word for name in shared for word in ("-e", name)]
        text = _provenance.git(root, "grep", "-I", "-h", "-w", "-F", *words, *([tree] if tree else ["--untracked"]), "--", check=False) if words else ""
        left = Counter(_loss.defined(line)[0] for line in (text or "").split("\n"))
        for name in shared:
            if name not in new and not left[name]:
                lead("gone", name, old[name], uses[name], side)
            elif name in new and left[name] == 1 and _breaks(old[name][2], new[name][2]) and (calls := [use for use in uses[name] if f"{name}(" in use[2]]):
                lead("changed", name, old[name], calls, side, now=new[name][2])
        imports = [(at, name) for at in written if _leftovers.IMPORT.match(at[2].strip()) or "require(" in at[2] for name in _imports(at[0], at[2])]
        for path, change in changes[side].items():
            if change.status in ("D", "R") and not _leftovers.GENERATED.search(path):
                if used := [at for at, name in imports if _meant(name, path) and not any(_meant(name, file) for file in files)]:
                    lead("moved", path, (path, 1, path), used, side, **({"now": change.path} if change.status == "R" else {}))
    ours, theirs = ({path for path, change in side.items() if change.status == "A"} for side in changes)
    numbers = {(PurePosixPath(path).parent, match[1]): path for path in sorted(ours) if (match := NUMBERED.match(PurePosixPath(path).name))}
    for path in sorted(theirs - ours):
        if (match := NUMBERED.match(PurePosixPath(path).name)) and (twin := numbers.get((PurePosixPath(path).parent, match[1]))):
            lead("number", match[1], (twin, 1, twin), [(path, 1, path)], 0)
    return leads
