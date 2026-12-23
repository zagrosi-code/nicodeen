"""Hold a merge, a rebase or a cherry-pick against both sides: what each wanted where they clash, and what the result lost.

Git says which lines clash. A resolution that drops a line, brings back what one side had removed, or keeps one closing brace
for two functions looks to it like any other. Which lines belong is for a person to say: nothing here changes a file or a branch.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re
from typing import Any

from . import integrity as _integrity
from . import merge_leads as _merge_leads
from . import merge_loss as _loss
from . import mutation as _mutation
from . import output as _output
from . import provenance as _provenance
from . import verification as _verification

SHOWN = 20
LINES = 12  # Lines shown of one block.
MARKER = re.compile(r"(?:<{7}|>{7}|\|{7}) |={7}$")
MERGED = re.compile(r"Merge (?:[^']*'(?P<name>[^']+)'(?: of \S+)?(?: into (?P<into>\S+))?|pull request \S+ from (?P<pull>\S+))")
PAIRS = ("()", "[]", "{}")
SUBJECT = ("log", "-1", "--no-show-signature", "--format=%s")


def add_command(actions, invoke_command) -> None:
    command = actions.add_parser("conflicts", help="Where a merge clashes and what each side wanted; once it is resolved, what either side lost.")
    command.add_argument("--target-dir", default=".")
    command.add_argument("--base", help="The branch that comes in. Defaults to the remote's default branch.")
    finished = command.add_mutually_exclusive_group()
    finished.add_argument("--commit", help="Check this finished merge commit.")
    finished.add_argument("--before", help="Check a finished rebase: the commit where the branch stood before it, such as ORIG_HEAD.")
    command.set_defaults(func=invoke_command, handler=("pr_conflicts", "run"))


@dataclass(frozen=True)
class Case:
    """Two sides, each a name and a commit, where they part, and what became of them: a commit, or None for the files on disk."""
    start: str
    sides: tuple[tuple[str, str], tuple[str, str]]
    result: str | None = None
    planned: bool = False
    picked: bool = False  # One commit is carried over, so the sides part at its parent.


def _ask(root: Path, *args: str) -> str:
    return (_provenance.git(root, *args, check=False) or "").strip()


def _commit(root: Path, name: str) -> str:
    if (commit := _provenance.commit_id(root, name)) is None:
        raise ValueError(f"{name} names no commit here.")
    return commit


def _name(root: Path, commit: str) -> str:
    """The branch that ends in a commit, or the commit's short name."""
    refs = _ask(root, "for-each-ref", f"--points-at={commit}", "--format=%(refname:lstrip=2)", "refs/heads", "refs/remotes").split()
    return next((ref for ref in refs if not ref.endswith("/HEAD")), commit[:12])


def _case(root: Path, base: str | None, commit: str | None, before: str | None) -> Case:
    head = _commit(root, "HEAD")
    here = _ask(root, "symbolic-ref", "--short", "-q", "HEAD") or head[:12]

    def between(ours: tuple[str, str], theirs: tuple[str, str], **rest: Any) -> Case:
        if not (start := _ask(root, "merge-base", ours[1], theirs[1])):
            raise ValueError(f"{ours[0]} and {theirs[0]} share no history.")
        return Case(start, (ours, theirs), **rest)

    def merged(merge: str) -> Case:
        _, *parents = _ask(root, "rev-list", "--parents", "-n", "1", merge).split()
        if len(parents) != 2:
            raise ValueError(f"{merge[:12]} is no merge of two branches.")
        said = MERGED.match(_ask(root, *SUBJECT, merge))
        into, name = (said["into"], said["name"] or said["pull"]) if said else (None, None)
        return between((here if merge == head else into or "the branch it went into", parents[0]), (name or _name(root, parents[1]), parents[1]),
                       result=None if merge == head else merge)

    if commit:
        return merged(_commit(root, commit))
    into = base or re.sub(r"^refs/(?:heads|remotes)/", "", _mutation._first_ref(root, _provenance.DEFAULT_REFS) or "")
    if not before:
        # Git leaves REBASE_HEAD behind when a rebase is done.
        rebasing = any((root / path).is_dir() for path in _ask(root, "rev-parse", "--git-path", "rebase-merge", "--git-path", "rebase-apply").splitlines())
        for ref in (("REBASE_HEAD",) if rebasing else ()) + ("CHERRY_PICK_HEAD", "REVERT_HEAD"):
            if other := _provenance.commit_id(root, ref):
                subject, parent = f"{other[:12]} {_ask(root, *SUBJECT, other)}", _commit(root, f"{other}^")
                ours = (f"what it goes onto ({head[:12]})", head) if ref == "REBASE_HEAD" else (here, head)
                return (Case(other, (ours, (f"the revert of {subject}", parent)), picked=True) if ref == "REVERT_HEAD" else
                        Case(parent, (ours, (subject, other)), picked=True))
        if other := _provenance.commit_id(root, "MERGE_HEAD"):
            return between((here, head), (_name(root, other), other))
    if not into:
        raise ValueError("Say with --base which branch comes in.")
    tip = _commit(root, into)
    if before:
        return between((f"{here} before", _commit(root, before)), (into, _ask(root, "merge-base", head, tip)))
    if not _provenance.is_ancestor(root, tip, head):
        return between((here, head), (into, tip), planned=True)
    if newest := _ask(root, "rev-list", "--merges", "--first-parent", "-n", "1", head, "--not", tip):
        return merged(newest)
    raise ValueError(f"{here} already holds all of {into}, and no merge is on this branch. After a rebase, name the commit where the branch "
                     "stood before it with --before, such as ORIG_HEAD.")


def _changes(root: Path, start: str, end: str | None) -> dict[str, _integrity.FileChange]:
    """What changed from the start to a commit, or to the files on disk, under each file's name at the start."""
    asked = ("diff", "--no-color", "--no-ext-diff", "--no-textconv", "--unified=0", "--inter-hunk-context=0", "--find-renames", "--src-prefix=a/",
             "--dst-prefix=b/", "--submodule=short", start)
    if end is None:
        with _integrity._scratch_index(root, (), "--intent-to-add", every_file=True) as env:
            result = _integrity._git(root, *asked, "--", env=env)
    else:
        result = _integrity._git(root, *asked, end, "--")
    return {change.old_path or change.path: change
            for change in _integrity.parse_diff(_integrity._checked(result, "compare the sides").stdout.decode("utf-8", "replace"))}


# Where the sides clash.

def _try(root: Path, case: Case) -> tuple[str, list[str], list[str]]:
    """The tree Git makes of both sides, the files that clash in it, and the clashes that are not about lines.

    `diff3` keeps both blocks whole. Git's usual view moves a last line that both share, such as a closing brace, below its markers, where
    it looks like one that both blocks can use.
    """
    ran = _integrity._git(root, "-c", "merge.conflictStyle=diff3", "merge-tree", "--write-tree", "--name-only", "--messages", "-z",
                          *([f"--merge-base={case.start}"] if case.picked else []), *(commit for _, commit in case.sides))
    if ran.returncode not in (0, 1) and case.planned:
        raise ValueError(f"Git could not try the merge, which needs Git 2.38: {_integrity._stderr(ran)[:300]}")
    if ran.returncode not in (0, 1):
        return "", [], []  # An older Git: the finished files can be checked all the same.
    tree, *rest = ran.stdout.decode("utf-8", "replace").split("\0")
    names = rest[:rest.index("")] if ran.returncode else []
    said = [line.strip() for line in rest[len(names):] if line.startswith("CONFLICT") and ": " in line and "(content)" not in line]
    for name, commit in case.sides:
        said = [line.replace(commit, name) for line in said]
    return tree, names, said


def _clashes(root: Path, case: Case, tree: str, path: str) -> Iterator[dict[str, Any]]:
    """Each place of a file where the sides clash: what stood there, what each side made of it and the commits behind that."""
    line, part, blocks = 0, 0, ([], [], [])
    for text in (_provenance.git(root, "show", f"{tree}:{path}", check=False) or "").split("\n"):
        mark = text[:7] if MARKER.match(text) else ""
        if mark == "<<<<<<<" and not part:
            part, blocks, start = 1, ([], [], []), line + 1
        elif mark == "|||||||" and part == 1:
            part = 2
        elif mark == "=======" and part in (1, 2):
            part = 3
        elif mark == ">>>>>>>" and part == 3:
            part = 0
            yield {"path": path, "line": start, "before": _shown(blocks[1]),
                   "sides": [{"name": case.sides[index][0], "lines": _shown(block), "commits": _commits(root, case, index, [path], block)}
                             for index, block in enumerate((blocks[0], blocks[2]))]}
        else:
            line += part < 2
            if part:
                blocks[part - 1].append(text)


def _commits(root: Path, case: Case, side: int, paths: list[str], lines: list[str]) -> list[str]:
    """The commits of one side that wrote or removed the most telling of these lines, or the last that touched the file."""
    telling = max(map(str.strip, lines), key=len, default="")
    chosen = ["-n", "2", f"-S{telling}"] if len(telling) > 3 else ["-n", "1"]
    return _ask(root, "log", "--no-show-signature", "--format=%h %s", *chosen, f"{case.start}..{case.sides[side][1]}", "--", *paths).splitlines()


# The report.

def _shown(lines: list[str]) -> list[str]:
    more = len(lines) - LINES
    shown = _verification.redact("\n".join(lines[:LINES]), part=True).split("\n") if lines else []
    return [*shown, *([f"… {_output.plural(more, 'more line')}"] if more > 0 else [])]


def _open(root: Path, case: Case, both: list[str], result: dict[str, _integrity.FileChange]) -> tuple[list[str], list[str]]:
    """The files that still hold conflict markers, and the others that Git still lists as unmerged."""
    marked = [result[name].path for name in both if name in result
              and any(text.startswith("<<<<<<< ") for hunk in result[name].hunks for _, text in hunk.added)]
    listed = "" if case.result else _provenance.git(root, "diff", "--name-only", "--diff-filter=U", "-z") or ""
    return marked, [name for name in listed.split("\0") if name and name not in marked]


def _place(root: Path, case: Case, file: _loss.File, place: dict[str, Any]) -> dict[str, Any]:
    """A place where lines are missing, back or new, with the commits behind them."""
    return {"path": file.path, "kind": place["kind"], "line": place["line"], "sides": [
                {"name": case.sides[block.side][0], "wrote": len(block.wrote), "lost": len(block.gone), "gone": _shown(block.gone),
                 "back": _shown(block.back), "commits": _commits(root, case, block.side, file.names[block.side], block.gone or block.back)}
                for block in place["blocks"]],
            "dropped": _shown(place["dropped"]), "written": _shown(place["written"])}


def _extra(root: Path, case: Case, file: _loss.File) -> Iterator[dict[str, Any]]:
    """What the count of lines doesn't tell: a definition that stands twice, and brackets that don't match."""
    for text, lines in _loss.twice(file):
        versions = (_provenance.git(root, "show", f"{commit}:{name}", check=False) or "" for (_, commit), names in zip(case.sides, file.names)
                    for name in names)
        if all(sum(line.strip() == text.strip() for line in version.split("\n")) < 2 for version in versions):
            yield {"path": file.path, "kind": "twice", "line": lines[0], "lines": lines, "text": _verification.redact(text.strip())}
    if file.stays and PurePosixPath(file.path).suffix.lower() in _integrity.CODE_SUFFIXES:
        for pair in PAIRS:
            if more := file.balance(pair):
                words = ("missing", "too many")[::1 if more > 0 else -1]
                yield {"path": file.path, "kind": "brackets", "line": None,
                       "text": ", or ".join(f"{abs(more)} {bracket} {word}" for bracket, word in zip(reversed(pair), words))}


def check(root: Path, base: str | None = None, commit: str | None = None, before: str | None = None) -> dict[str, Any]:
    case = _case(root, base, commit, before)
    changes = [_changes(root, case.start, side) for _, side in case.sides]
    result = {} if case.planned else _changes(root, case.start, case.result)
    both = sorted(changes[0].keys() & changes[1].keys())
    marked, unmerged = _open(root, case, both, result)
    report: dict[str, Any] = {
        "success": True, "state": "planned" if case.planned else "open" if marked else "settled",
        "sides": [{"name": name, "commit": side} for name, side in case.sides], "start": case.start, "unmerged": unmerged,
        "generated": [name for name in both if _loss.generated(name)],
        "one_of_two": [name for name in both if all(side[name].status == "M" and not side[name].hunks for side in changes)]}
    tree = case.result
    if case.planned or marked:
        merged, clashing, others = _try(root, case)
        clashes = [clash for path in (clashing if case.planned else marked) if not _loss.generated(path) for clash in _clashes(root, case, merged, path)]
        report |= {"clashes": clashes[:SHOWN], "more_clashes": max(0, len(clashes) - SHOWN)}
        if case.planned:
            report |= {"clashing": clashing, "other_clashes": others}
            tree = merged
    leads = _merge_leads.find(root, [name for name, _ in case.sides], changes, tree)
    report |= {"leads": leads[:SHOWN], "more_leads": max(0, len(leads) - SHOWN)}
    if not case.planned:
        wrote, files, spare = _loss.held(changes, result)
        files = [file for file in files if file.path not in marked]
        places = sorted(((file, place) for file in files for place in _loss.judge(file, spare)), key=lambda found: KINDS.index(found[1]["kind"]))
        lost = sum(len(block.gone) for _, place in places if place["kind"] == "lost" for block in place["blocks"])
        findings = [*(_place(root, case, *found) for found in places[:SHOWN]), *(extra for file in files for extra in _extra(root, case, file))]
        report |= {"wrote": wrote, "kept": wrote - lost, "findings": sorted(findings, key=lambda finding: KINDS.index(finding["kind"])),
                   "more_findings": max(0, len(places) - SHOWN)}
    return report | {"next_action": _next(case, report)}


def _next(case: Case, report: dict[str, Any]) -> str:
    theirs, tests = case.sides[1][0], "the tests that both sides came with"
    if case.planned:
        if not (report["clashing"] or report["leads"]):
            return f"It merges without a clash. Merge {theirs}, then run {tests}: two changes can still contradict each other."
        return (f"Merge {theirs}, and settle each place so that it does what both sides wanted. Where they contradict each other, ask the user. "
                "Then run this again before you commit.")
    if report["state"] == "open":
        return "Settle the places that still hold conflict markers, then run this again."
    if report["leads"] or any(finding["kind"] != "joined" for finding in report["findings"]):
        return f"Go through the list: put back what should be there, and tell the user what stays out on purpose and why. Then run {tests}."
    return f"Nothing is lost. Run {tests}: two changes can still contradict each other."


KINDS = ("lost", "twice", "brackets", "written", "joined")


def _quoted(lines: list[str]) -> list[str]:
    return [f"    | {line}" for line in lines]


def _found(finding: dict[str, Any]) -> list[str]:
    at = f"{finding['path']}:{finding['line']}" if finding["line"] else finding["path"]
    if finding["kind"] == "twice":
        return ["", f"{at} · stands {len(finding['lines'])} times, though both sides meant one: lines {', '.join(map(str, finding['lines']))}",
                *_quoted([finding["text"]])]
    if finding["kind"] == "brackets":
        return ["", f"{at} · {finding['text']}"]
    lines = ["", at]
    for side in finding["sides"]:
        commits = f" · {'; '.join(side['commits'])}" if side["commits"] else ""
        if side["gone"]:
            lines += [f"  gone: {side['lost']} of {_output.plural(side['wrote'], 'line')} from {side['name']}{commits}", *_quoted(side["gone"])]
        if side["back"]:
            lines += [f"  back, though {side['name']} had removed it{commits}", *_quoted(side["back"])]
    for key, said in (("dropped", "gone, though neither side had touched it"), ("written", "written in the merge, on neither side")):
        lines += [f"  {said}", *_quoted(finding[key])] if finding[key] else []
    return lines


def _text(report: dict[str, Any]) -> list[str]:
    if "sides" not in report:
        return [report["error"]]
    lines = [" and ".join(side["name"] for side in report["sides"])]
    if "wrote" in report:
        lines += [f"{report['kept']:,} of the {report['wrote']:,} lines they wrote are there"]
        lines += [line for finding in report["findings"] if finding["kind"] != "joined" for line in _found(finding)]
        if joined := [f"{finding['path']}:{finding['line']}" for finding in report["findings"] if finding["kind"] == "joined"]:
            lines += ["", f"Put together by hand, with every word that both sides brought in: {', '.join(joined)}"]
        lines += ["", f"And {_output.plural(report['more_findings'], 'more place')}"] if report["more_findings"] else []
    if clashes := report.get("clashes"):
        lines += ["", f"They clash in {_output.plural(len(clashes) + report['more_clashes'], 'place')}"]
        for clash in clashes:
            lines += ["", f"{clash['path']}:{clash['line']}"]
            for side in clash["sides"]:
                lines += [f"  {side['name']}" + (f" · {'; '.join(side['commits'])}" if side["commits"] else ""), *_quoted(side["lines"] or ["(nothing)"])]
            lines += ["  before", *_quoted(clash["before"])] if clash["before"] else []
    lines += report.get("other_clashes", [])
    if report["leads"]:
        lines += ["", "No clash for Git, but look at these"]
        for lead in report["leads"]:
            lines += [f"  {', '.join(lead['used_at'])} · {_merge_leads.SAID[lead['kind']].format(**lead)} ({lead['at']})"]
            if lead["kind"] != "number":
                lines += [*_quoted([lead["used"]]), f"    was: {lead['was']}", *([f"    now: {lead['now']}"] if "now" in lead else [])]
    for key, said in (("generated", "Not compared, because a tool writes them. Make them anew with it"), ("unmerged", "Not added yet"),
                      ("one_of_two", "Changed by both sides and no text, so only one version can stay. Check which")):
        lines += ["", f"{said}: {', '.join(report[key][:5])}"] if report[key] else []
    return _output.printable_lines([*lines, "", f"Next: {report['next_action']}"])


def run(args: argparse.Namespace) -> int:
    try:
        report = check(_provenance.repo_root(Path(args.target_dir).resolve()), args.base, args.commit, args.before)
    except (OSError, ValueError, _integrity.IntegrityError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=_text)
    return _output.print_json(report, 0, text=_text)
