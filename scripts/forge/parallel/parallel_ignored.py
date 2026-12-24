"""What Git ignores in a checkout: the settings that a worktree gets, and what a cleaning or a merge would lose without a word."""

from __future__ import annotations

from collections.abc import Collection
import os
from pathlib import Path, PurePosixPath
import re

from ..changes import integrity as _integrity
from ..changes import leftover_files as _leftover_files
from ..changes import provenance as _provenance
from ..core import tool_files as _tool_files
from ..team.team_git import _REPOSITORY_ENV

# What compilers, test runners and other tools leave beside sources, or in a folder of their own.
BUILT = re.compile(r"\.(?:a|class|d|dll|dylib|exe|gcda|gcno|lib|o|obj|pdb|so|tsbuildinfo)$|(?:^|/)(?:\.[^/]+|bin|coverage|deps|DerivedData|dist|env|htmlcov|obj|Pods"
                   r"|target|vendor|(?:[^/]*[._-])?(?:build(?:[._-][^/]*)?|cache|info|logs?|modules|out|reports?|results?|static|te?mp))/$", re.IGNORECASE)
INCLUDE = ".worktreeinclude"  # The ignored files that every new worktree gets, in the words of a .gitignore. Claude Code reads it too.


def listed(root: Path, *words: str) -> list[str]:
    """The files that Git does not know and that it is told to ignore, by its own rules or by others."""
    return [name for name in (_provenance.git(root, "ls-files", "-z", "--others", "--ignored", *words) or "").split("\0") if name]


def among(folder: Path, names: Collection[str]) -> list[str]:
    """Those of these names that Git ignores. One that it takes no question about, such as one outside the checkout or behind a link, is none of
    them, and keeps nothing from the others."""
    asked, env = [*names], {key: value for key, value in os.environ.items() if key not in _REPOSITORY_ENV}
    ran = _integrity._git(folder, "check-ignore", "-z", "--stdin", env=env, stdin=b"".join(os.fsencode(name) + b"\0" for name in asked))
    if ran.returncode in {0, 1}:
        return [os.fsdecode(name) for name in ran.stdout.split(b"\0") if name]
    half = len(asked) // 2
    return [*among(folder, asked[:half]), *among(folder, asked[half:])] if half else []


def by_hand(top: Path, places: Collection[str]) -> list[str]:
    """What Git ignores in some places of a checkout, as Git takes them, and no tool is known to make: a `seed.db` among the fixtures, or a folder of notes,
    which goes by its name."""
    listed = _provenance.git(top, "status", "--porcelain=v1", "-z", "--ignored=matching", "--untracked-files=all", "--no-renames", "--", *places) if places else ""
    return [name for entry in (listed or "").split("\0") if entry.startswith("!! ")
            and not (_tool_files.is_tool_file(name := entry[3:]) or BUILT.search(name) or _leftover_files.JUNK.search(name))]


def lacks(here: Path, there: Path) -> bool:
    """Whether one place has nothing by the name of what another holds: the file, or one of those in the folder."""
    return not os.path.lexists(here) or there.is_dir() and not there.is_symlink() and any(not os.path.lexists(here / path.relative_to(there)) for path in there.rglob("*"))


def included(root: Path) -> list[str]:
    """The ignored files that the project wants in every worktree."""
    return among(root, listed(root, f"--exclude-from={root / INCLUDE}")) if (root / INCLUDE).is_file() else []


def settings_changed(root: Path, folder: Path, since: float) -> list[str]:
    """The ignored files that a worktree was given and that somebody changed there since, such as a `.env.test` that got one more line. Data, such as
    the database that the checks fill, is none of them."""
    found = []
    for name in included(root):
        place = folder / name
        if not _tool_files.in_tool_folder(name) and place.is_file() and place.stat().st_mtime > since:
            now = place.read_bytes()
            if b"\0" not in now[:8192] and not ((root / name).is_file() and now == (root / name).read_bytes()):
                found.append(name)
    return found


def _there(folder: Path, name: str) -> str:
    """What lies where a file is to come: a file or a link in place of one of its folders, or something of its name. Or nothing."""
    above = next((str(place) for place in reversed(PurePosixPath(name).parents[:-1]) if (folder / place).is_symlink() or (folder / place).is_file()), "")
    return above or (name if os.path.lexists(folder / name) else "")


def in_the_way(folder: Path, commit: str) -> list[str]:
    """The files of a checkout that a merge of a commit would write over or remove without a word, because Git ignores them there."""
    def names(*words: str) -> set[str]:
        return {name for name in (_provenance.git(folder, "diff", "--name-only", "--no-renames", "-z", *words) or "").split("\0") if name}

    new = names("--diff-filter=d", f"HEAD...{commit}") & names("--diff-filter=A", "HEAD", commit)
    places = sorted({place for name in new if (place := _there(folder, name))})
    return listed(folder, "--exclude-standard", "--", *(f":(literal,top){place}" for place in places)) if places else []
