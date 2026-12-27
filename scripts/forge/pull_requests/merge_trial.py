"""What Git makes of two sides by itself, and all that its merge stops over: the one judgement that every command asks for.

`git merge-tree` merges as `git merge` does and writes no file. What Git cannot settle it leaves unmerged, but for one thing: where a folder moved,
it can stop over files that it leaves at their old place, and then nothing but its words tells of them.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
import functools
from pathlib import Path
import re

from ..changes import integrity as _integrity
from ..changes import provenance as _provenance
from . import merge_case as _merge_case
from .merge_case import Case, Git

LINELESS = "Both sides changed it, and it has no lines to merge, so only one version can stay."
PLAIN, EXECUTABLE, LINK, NESTED = "100644", "100755", "120000", "160000"  # The modes of a file, the last one of a nested repository.
LINES, BINARY = "CONFLICT (contents)", "CONFLICT (binary)"
# What Git stops over without an unmerged file, each time with files that it leaves at the old place of a folder that moved: the folder went two ways, a
# file stands where another one would go, or two would get one name.
SPLIT = "CONFLICT(directory rename unclear split)"
MOVED = {SPLIT, "CONFLICT (file in way of directory rename)", "CONFLICT(directory rename collision)"}
IN_THE_WAY = "CONFLICT (file/directory)"
DECIDING = r"^(diff|merge)\.(algorithm|conflictstyle|directoryrenames|renamelimit|renames|renormalize)$"


@dataclass(frozen=True)
class Stop:
    """One thing that a merge stops over: the names that Git gives it, and Git's words, if nothing else tells of them."""
    names: tuple[str, ...]
    text: str
    lines: bool = False  # Two versions of a text, which conflict markers show.
    stays: tuple[str, ...] | None = None  # Where no unmerged file shows it: the files that Git left at their old place.


@dataclass(frozen=True)
class Trial:
    """What Git makes of both sides by itself: a tree, the files that stay unmerged, as the merge calls them and as the tree does, and each thing that
    it stops over. Without a tree, this Git is too old to say."""
    git: Git
    command: tuple[str, ...] = ()
    tree: str | None = None
    unmerged: Mapping[str, str] = field(default_factory=dict)
    stops: tuple[Stop, ...] = ()

    def over(self, unmerged: Collection[str] | None = None) -> list[str]:
        """The names of all that it stops over: files, or a folder whose files went two ways. `unmerged` is what still is in an open merge."""
        left = self.unmerged if unmerged is None else unmerged
        return [*dict.fromkeys([*left, *(name for stop in self.stops if stop.stays is not None for name in stop.names)])]

    @functools.cached_property
    def _whole(self) -> str:
        """The tree with both blocks of each clash whole. Git's usual view moves a last line that both share, such as a closing brace, below its markers,
        where it looks like one that both blocks can use. It is only a view: Git may stop over more with it."""
        return self.git.run("-c", "merge.conflictStyle=diff3", *self.command, fetch=True).stdout.decode("utf-8", "replace").partition("\0")[0]

    def read(self, names: Iterable[str]) -> dict[str, list[str]]:
        """The lines of files as the merge leaves them, with both versions of each clash."""
        named = {self.unmerged.get(name, name): name for name in names} if self.tree else {}
        return {named[path]: lines for path, lines in self.git.read(self._whole, named).items()} if named else {}


def run(git: Git, case: Case, there: Collection[str] = ()) -> Trial:
    """Merge both sides without touching a file. `there` is what an open merge left unmerged, by the names that Git gave it."""
    # Asked to say more, Git would add what it met while it joined the points where the sides part.
    command = ("-c", "merge.verbosity=2", "merge-tree", "--write-tree", "--messages", "-z", *_algorithm(git),
               *([f"--merge-base={case.start}"] if case.picked else []), *(commit for _, commit in case.sides))
    ran, again = git.run(*command, fetch=True), f"Run `git merge --no-commit --no-ff {case.sides[1][0]}`, then this again."
    if ran.returncode not in (0, 1):
        if case.planned:
            said = _integrity._stderr(ran)
            raise ValueError("Git could not try the merge" + (f", which needs Git 2.38. {again}" if "usage:" in said else f": {said[:300]}"))
        return Trial(git)  # The finished files can be checked all the same.
    tree, *rest = ran.stdout.decode("utf-8", "replace").split("\0")
    if not ran.returncode:
        return Trial(git, command, tree)
    end, modes = rest.index(""), {}
    for entry in rest[:end]:
        what, _, path = entry.partition("\t")
        modes.setdefault(path, {})[what[-1]] = what[:6]  # 1 is where the sides part, 2 is ours, 3 is theirs.
    stops = _stops(git, case, tree, modes, there, rest[end + 1:])
    if not stops and case.planned:
        raise ValueError(f"Git would stop this merge, and doesn't say over what. {again}")
    return Trial(git, command, tree, {_called(case, there, path): path for path in modes}, tuple(stops))


def _algorithm(git: Git) -> list[str]:
    """How `git merge` compares files since 2.47, which a trial does only when it is told to."""
    named = git.ask("config", "--get", "diff.algorithm")
    version = re.search(r"(\d+)\.(\d+)", git.ask("version")) if named else None
    return [f"--strategy-option=diff-algorithm={named}"] if version and (int(version[1]), int(version[2])) >= (2, 47) else []


def _called(case: Case, there: Collection[str], name: str) -> str:
    """How the merge itself calls a file that it moves out of the way: `x~HEAD`, or `x~` and what comes in, where a trial has the commit."""
    (_, ours), (coming, theirs) = case.sides
    stem, _, side = name.rpartition("~")
    if side not in (ours, theirs):
        return name
    mine = f"{stem}~HEAD"
    usual = mine if side == ours else f"{stem}~{coming.replace('/', '_')}"
    return next((other for other in there if other.startswith(f"{stem}~") and other.startswith(mine) == (side == ours)), usual)


def _records(parts: list[str]) -> Iterator[tuple[list[str], str, str]]:
    """Each clash that Git tells of: the files it is about, its kind and its words."""
    rest = iter(parts)
    while count := next(rest, ""):
        paths, kind, text = [next(rest) for _ in range(int(count))], next(rest), " ".join(next(rest).split())
        if kind.startswith("CONFLICT"):
            yield paths, kind, text


def _stops(git: Git, case: Case, tree: str, modes: dict[str, dict[str, str]], there: Collection[str], parts: list[str]) -> list[Stop]:
    """Everything that Git stops over, whole files first, with each file as the merge calls it and each side by its name."""
    stops: list[Stop] = []
    versions: dict[str, Stop] = {}  # Two versions of one file, of which Git may say more in another sentence.
    for paths, kind, text in _records(parts):
        names, sides, stays = tuple(_called(case, there, path) for path in paths), modes.get(paths[0], {}), None
        if kind == IN_THE_WAY and not sides:
            continue  # The file goes for good, so the folder can have its name.
        for said, name in [*zip(paths, names), *((commit, name) for name, commit in case.sides)]:
            text = text.replace(said, name)
        names = (*names, *(old for path, name in zip(paths, names) if name != path and (old := path.rpartition("~")[0]) not in names))
        if kind == LINES:
            lines = {LINK, NESTED}.isdisjoint(sides.values())
            versions[names[0]] = Stop(names, text if lines else LINELESS, lines=lines)
            if "1" not in sides and {*sides.values()} == {PLAIN, EXECUTABLE}:  # No marker shows that.
                stops.append(Stop(names, f"Both sides added it, and only {case.sides[sides['3'] == EXECUTABLE][0]} made it executable."))
            continue
        if kind in MOVED or modes.keys().isdisjoint(paths):
            stays = tuple(git.names("ls-tree", "-r", "--full-tree", "--name-only", "-z", tree, "--", f"{paths[0]}/")) if kind == SPLIT else names[1:]
        if unsaid := [name for name in names[1:] if name not in text]:
            text += f" See also {' and '.join(unsaid)}."
        stops.append(Stop(names, LINELESS if kind == BINARY else text, stays=stays))
    # Git says nothing of the lines that clash in a file which each side gave another name.
    rest = {name: Stop((name,), "Git leaves it unmerged.", lines=True) for path in modes if (name := _called(case, there, path)) not in versions}
    told = {name for stop in stops for name in stop.names}
    return [*stops, *(replace(stop, text="") if name in told else stop for name, stop in (versions | rest).items() if stop.lines or name not in told)]


# Merging one commit into a checkout

def ahead(root: Path, commit: str, name: str) -> list[str]:
    """What Git would stop over if it merged a commit into the one checked out here: files, or a folder whose files went two ways. ValueError where this
    Git can't say."""
    with _merge_case.opened(root) as git:
        return run(git, Case("", (("HEAD", "HEAD"), (name, commit)), planned=True)).over()


def stopped(root: Path, commit: str, env: Mapping[str, str] | None = None) -> list[str]:
    """What the open merge of a commit into a checkout stopped over: what is still unmerged, and what no unmerged file shows, if this Git can say."""
    with _merge_case.opened(root, env) as git:
        unmerged = git.names("diff", "--name-only", "--diff-filter=U", "-z")
        return run(git, Case("", (("HEAD", "HEAD"), (commit, commit))), unmerged).over(unmerged)


def settings(root: Path) -> dict[str, str]:
    """What people set for a repository that decides where its merges stop, as the environment for a copy that knows none of it."""
    entries = [entry.partition("\n") for entry in (_provenance.git(root, "config", "--null", "--get-regexp", DECIDING, check=False) or "").split("\0") if entry]
    return {"GIT_CONFIG_COUNT": str(len(entries)), **{
        f"GIT_CONFIG_{what}_{at}": word for at, (name, equals, value) in enumerate(entries) for what, word in (("KEY", name), ("VALUE", value if equals else "true"))}}
