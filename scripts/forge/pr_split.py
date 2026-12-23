"""Check a large branch that was split into steps: nothing is lost, and each step works without the later ones.

The branches are merged and tested in a disposable checkout, so no branch, file or setting of the project changes. Whether it is
a good split is for a person to say.
"""

from __future__ import annotations

import argparse
from collections import Counter
from functools import cmp_to_key
import os
from pathlib import Path, PurePosixPath
import re
import shlex
from typing import Any

from . import integrity as _integrity
from . import markdown as _markdown
from . import mutation as _mutation
from . import mutation_stryker as _mutation_stryker
from . import output as _output
from . import pr_ready as _pr_ready
from . import provenance as _provenance
from . import pull_requests as _pull_requests
from . import rehearsal as _rehearsal
from . import run_counts as _run_counts
from . import sealed as _sealed

SHOWN = 20
REWRITTEN = 5  # Lines of one step that a later one may change before a reviewer has read them for nothing.
MOVED = 10  # Lines that may change in a file while it moves.
TAIL = 1500  # Characters of a failing check's output.
TEST_WORDS = re.compile(r"(?i:(?:^|[._-])(?:tests?|spec|e2e)(?=$|[._-]))|(?<=[a-z0-9])(?:Tests?|Spec)$")
COMMON = {"", "app", "index", "init", "layout", "lib", "main", "mod", "page", "route"}  # Names that many folders hold.
PACKAGES = re.compile(_pull_requests.RISKS["dependencies"] + r"|(?:^|/)(?:package-lock\.json|[\w-]+\.lock|[\w-]+-lock\.yaml|go\.sum)$")


def add_command(actions, invoke_command) -> None:
    command = actions.add_parser("split", help="Check a branch that was split into steps: nothing is lost, and each step works alone.")
    command.add_argument("--target-dir", default=".")
    command.add_argument("--whole", required=True, help="The branch that was split.")
    command.add_argument("--step", dest="steps", action="append", required=True, help="A step's branch. Repeat, in the order they land.")
    command.add_argument("--base", help="The branch they go into. Defaults to the remote's default branch.")
    command.add_argument("--timeout", type=float, default=900, help="Seconds the check may take on one step.")
    command.add_argument("command_argv", nargs=argparse.REMAINDER, help="The check to run on each step, after --.")
    command.set_defaults(func=invoke_command, handler=("pr_split", "run"))


def _start(root: Path, into: str, tips: dict[str, str]) -> str:
    """The newest commit of the base that the whole or a step holds, so that later work on the base counts for none of them."""
    starts = []
    for name, tip in tips.items():
        common = (_provenance.git(root, "merge-base", into, tip, check=False) or "").strip()
        if not common:
            raise ValueError(f"{name} shares no history with the base.")
        starts.append(common)
    return max(starts, key=cmp_to_key(lambda one, other: 0 if one == other else -1 if _provenance.is_ancestor(root, one, other) else 1))


def _read(checkout: Path, setup: dict[str, str], *args: str) -> str:
    """What Git says about the scratch checkout, however long it is."""
    return _integrity._checked(_integrity._git(checkout, *args, env=setup), f"{args[0]} the steps").stdout.decode("utf-8", "replace")


def _numbers(checkout: Path, setup: dict[str, str], before: str, after: str) -> list[dict[str, Any]]:
    """Each file that differs, with its lines added and removed and its earlier name."""
    fields = iter(_read(checkout, setup, "diff", "--numstat", "--find-renames", "-z", before, after, "--").split("\0"))
    rows = []
    for field in fields:
        if not field:
            continue
        added, removed, path = field.split("\t", 2)
        old = None
        if not path:
            old, path = next(fields), next(fields)
        rows.append({"path": path, "old": old, "added": int(added) if added != "-" else 0, "removed": int(removed) if removed != "-" else 0})
    return rows


def _subject(path: str) -> tuple[str, str]:
    """What a test file's name shares with that of the code it tests, and the folder where many folders use the name."""
    name = re.sub(r"[^a-z0-9]", "", TEST_WORDS.sub("", PurePosixPath(path).name.split(".", 1)[0]).lower())
    return name, PurePosixPath(path).parent.as_posix() if name in COMMON else ""


def _rewritten(checkout: Path, setup: dict[str, str], chain: list[str]) -> list[tuple[int, dict[str, Any]]]:
    """Lines that one step writes and a later one replaces or removes. A line that only moved is not written again."""
    found = []
    for later in range(2, len(chain)):
        diff = _read(checkout, setup, "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--unified=0", "--find-renames", "--src-prefix=a/",
                     "--dst-prefix=b/", chain[later - 1], chain[later], "--")
        for change in _integrity.parse_diff(diff):
            gone = {number for hunk in change.hunks for number, text in hunk.removed if re.search(r"\w", text)}
            name = change.old_path or change.path
            if len(gone) <= REWRITTEN or change.gitlink or _pr_ready.kind(name) == "generated":
                continue
            blamed = _read(checkout, setup, "blame", "-l", "-s", "-C", f"{chain[0]}..{chain[later - 1]}", "--", name).split("\n")
            owners = Counter(line.split(" ", 1)[0] for number, line in enumerate(blamed, 1) if number in gone)
            found += [(earlier, {"kind": "rewritten", "path": name, "lines": owners[commit],
                                 "text": f"Step {later} changes or removes {owners[commit]} lines of {name} that this step writes. "
                                         "Write them here as they end up."})
                      for earlier, commit in enumerate(chain[1:later], 1) if owners[commit] > REWRITTEN]
    return found


def _leads(changes: list[list[dict[str, Any]]]) -> list[tuple[int, dict[str, Any]]]:
    """What makes a step harder to review than it has to be."""
    found: list[tuple[int, dict[str, Any]]] = []
    code: dict[tuple[str, str], dict[int, str]] = {}
    for index, rows in enumerate(changes, 1):
        size = sum(row["added"] + row["removed"] for row in rows if _pr_ready.kind(row["path"]) == "code")
        if not rows:
            found.append((index, {"kind": "empty", "text": "It changes nothing."}))
        if size > _pr_ready.LARGE:
            found.append((index, {"kind": "large", "lines": size, "text": f"{size:,} changed lines of code: split it again, or say where to look first."}))
        for row in rows:
            count = row["added"] + row["removed"]
            if row["old"] and count > MOVED and _pr_ready.kind(row["path"]) in ("code", "tests"):
                found.append((index, {"kind": "moved-and-changed", "path": row["path"], "lines": count,
                                      "text": f"{row['old']} becomes {row['path']} and changes {count} lines: move it in a step of its own."}))
            if _pr_ready.kind(row["path"]) == "code":
                code.setdefault(_subject(row["path"]), {})[index] = row["path"]
        for row in rows:
            homes = code.get(_subject(row["path"]), {}) if _markdown.is_test_path(row["path"]) and row["added"] else {}
            if homes and index not in homes:  # A test that comes before its code holds down what was there: that is no lead.
                found.append((max(homes), {"kind": "test-apart", "path": row["path"],
                                           "text": f"The test of {homes[max(homes)]}, {row['path']}, comes only in step {index}: put them together."}))
    return found


def _check(target: Path, checkout: Path, setup: dict[str, str], commit: str, name: str, argv: list[str], timeout: float) -> dict[str, Any]:
    """Run the check on one commit, in a checkout of its own with the packages that are installed in the project."""
    copy = checkout.parent / name / "target"
    copy.parent.mkdir()
    _rehearsal._git(checkout.parent, setup, "clone", "--shared", "--no-checkout", "--template=", "--", str(checkout), str(copy))
    _rehearsal._git(copy, setup, "remote", "remove", "origin")
    _rehearsal._git(copy, setup, "checkout", "--detach", commit)
    packages = [{"package": str(path.parent.relative_to(copy))} for path in sorted(copy.rglob("package.json"))]
    _mutation_stryker.link_packages(target, copy, packages)
    env, dropped, _ = _mutation._environment(copy, [])
    ran = _mutation._run(_mutation._program(argv, copy, target), copy, env, timeout)
    tests = _run_counts.read(ran["stdout"], ran["stderr"], root=copy)
    nothing = _run_counts.problem(tests) if _mutation._passed(ran) else None
    passed = _mutation._passed(ran) and not nothing
    result = {"passed": passed, "exit_code": ran["returncode"], "timed_out": ran["timed_out"], "seconds": ran["seconds"], "tests": tests}
    if not passed:
        result |= {"output": (ran["stdout"] + ran["stderr"]).strip()[-TAIL:], **({"problem": nothing} if nothing else {}),
                   **({"dropped_env": dropped} if dropped else {})}
    return result


def check(root: Path, whole: str, steps: list[str], base: str | None, argv: list[str], timeout: float) -> dict[str, Any]:
    if len({whole, *steps}) != len(steps) + 1:
        raise ValueError("Name the whole branch once and each step once, in the order they land.")
    into = base or re.sub(r"^refs/(?:heads|remotes)/", "", _mutation._first_ref(root, _provenance.DEFAULT_REFS) or "")
    if not into:
        raise ValueError("Say with --base which branch they go into.")
    tips = {name: _provenance.commit_id(root, name) or "" for name in (into, whole, *steps)}
    if missing := [name for name, tip in tips.items() if not tip]:
        raise ValueError(f"{', '.join(missing)} names no commit here.")
    start = _start(root, tips[into], {name: tips[name] for name in (whole, *steps)})
    if _provenance.is_ancestor(root, tips[whole], start):
        raise ValueError(f"{into} already holds all of {whole}.")
    report: dict[str, Any] = {"success": False, "whole": {"name": whole, "commit": tips[whole]}, "base": {"name": into, "commit": start},
                              "steps": [], "findings": []}
    findings = report["findings"]
    dirty = [line[3:] for line in (_provenance.git(root, "status", "--porcelain") or "").splitlines()]
    if dirty and _provenance.commit_id(root, "HEAD") == tips[whole]:
        report["uncommitted"] = dirty[:SHOWN]
    with _rehearsal.scratch(root, dict(os.environ)) as (checkout, setup):
        def git(*args: str) -> str:
            return _rehearsal._git(checkout, setup, *args)

        git("checkout", "--detach", start)
        if conflicts := _rehearsal.merge(checkout, setup, tips[whole]):
            raise ValueError(f"{whole} conflicts with the {into} that the steps start from, in {', '.join(conflicts[:5])}. "
                             f"Start them from {git('merge-base', start, tips[whole])[:12]}, or merge {into} into {whole} first.")
        wanted = git("rev-parse", "HEAD^{tree}")
        git("checkout", "--detach", start)
        chain, heads, changes = [start], [], []
        for index, name in enumerate(steps, 1):
            count = int(git("rev-list", "--count", tips[name], "--not", start, *(tips[earlier] for earlier in steps[:index - 1])))
            row: dict[str, Any] = {"step": index, "name": name, "commit": tips[name], "commits": count}
            report["steps"].append(row)
            if conflicts := _rehearsal.merge(checkout, setup, tips[name]):
                row["conflicts"] = conflicts
                findings.append({"kind": "conflict", "step": index,
                                 "text": f"Step {index}, {name}, conflicts with what comes before it in {', '.join(conflicts[:5])}."})
                return report | {"next_action": f"Start {name} from {steps[index - 2] if index > 1 else into}, so that it holds what comes before it, "
                                                "then run this again."}
            heads.append(git("rev-parse", "HEAD"))
            chain.append(git("commit-tree", "HEAD^{tree}", "-p", chain[-1], "-m", name))  # One commit per step, so blame names steps.
            changes.append(_numbers(checkout, setup, chain[-2], chain[-1]))
            row |= {"files": len(changes[-1]), "lines": sum(change["added"] + change["removed"] for change in changes[-1]), "look_at": []}
        for index, lead in [*_leads(changes), *_rewritten(checkout, setup, chain)]:
            report["steps"][index - 1]["look_at"].append(lead)
        differs = _numbers(checkout, setup, git("rev-parse", "HEAD^{tree}"), wanted)
        report["same"] = not differs
        if differs:
            report["differs"] = [{"path": item["path"], "missing": item["added"], "extra": item["removed"]} for item in differs[:SHOWN]]
            findings.append({"kind": "not-the-same", "text": f"The steps don't end in what {whole} holds: {_output.plural(len(differs), 'file')} differ"
                                                              f"{'s' if len(differs) == 1 else ''}."})
            return report | {"differing": len(differs),
                             "next_action": "Put what is missing into the step it belongs to, take out what is extra, then run this again."}
        failed = _run_checks(root, checkout, setup, report, heads, start, argv, timeout) if argv else None
    if failed:
        return report | {"next_action": failed}
    return report | {"success": True, "next_action": "Show the steps to the user. Push or open pull requests only after a yes." if argv else
                     "Add -- and the test command, to see whether each step works without the later ones."}


def _run_checks(root: Path, checkout: Path, setup: dict[str, str], report: dict[str, Any], heads: list[str], start: str, argv: list[str],
                timeout: float) -> str | None:
    """Run the check on every step, and say what to do about the first that fails."""
    report["command"] = argv
    lists = [{row["path"] for row in _numbers(checkout, setup, head, heads[-1]) if PACKAGES.search(row["path"])} for head in heads]
    for row, head, other in zip(report["steps"], heads, lists, strict=True):
        row["check"] = _check(root, checkout, setup, head, f"step-{row['step']}", argv, timeout)
        if other:
            row["look_at"].append({"kind": "packages", "text": f"A later step changes {', '.join(sorted(other)[:3])}, and this check used the packages "
                                                               "that are installed now."})
    bad = [row for row in report["steps"] if not row["check"]["passed"]]
    if not bad:
        return None
    report["findings"] += [{"kind": "step-fails", "step": row["step"], "text": f"Step {row['step']}, {row['name']}, doesn't pass on its own."} for row in bad]
    report["before"] = _check(root, checkout, setup, start, "before", argv, timeout)
    if not report["before"]["passed"]:
        return "The check fails before the first step too. Choose one that passes there, or install what it needs in the same command."
    first = bad[0]["step"]
    if first == len(heads):
        return f"The last step fails, and it is the same as {report['whole']['name']}: mend that branch first, or choose another check."
    return f"Give step {first} what it needs from a later one, or join it with step {first + 1}. Then run this again."


def _text(report: dict[str, Any]) -> list[str]:
    if "steps" not in report:
        return [report["error"]]
    command = shlex.join(report.get("command", []))
    lines = [f"{report['whole']['name']} ({report['whole']['commit'][:12]}) in {_output.plural(len(report['steps']), 'step')}, "
             f"from {report['base']['name']} at {report['base']['commit'][:12]}"]
    for row in report["steps"]:
        if "conflicts" in row:
            lines.append(f"{row['step']}. {row['name']} · conflicts in {', '.join(row['conflicts'][:5])}")
            continue
        ran = row.get("check")
        said = [row["name"], _output.plural(row["commits"], "commit"), _output.plural(row["files"], "file"), _output.plural(row["lines"], "changed line")]
        if ran:
            count = f", {_output.plural(_run_counts.executed(ran['tests']), 'test')}" if ran["tests"] else ""
            why = ran.get("problem") or ("time was up" if ran["timed_out"] else f"exit {ran['exit_code']}")
            said.append(f"passes{count}, {ran['seconds']:.1f} s" if ran["passed"] else f"FAILS ({why})")
        lines.append(f"{row['step']}. {' · '.join(said)}")
        lines += [f"     {lead['text']}" for lead in row["look_at"]]
        if ran and not ran["passed"]:
            lines += [f"     | {line}" for line in ran["output"].splitlines()[-12:]]
    if report.get("same"):
        lines += ["", f"Nothing is lost: the steps end in exactly what {report['whole']['name']} holds."]
    elif "differs" in report:
        lines += ["", report["findings"][-1]["text"], *(f"  {item['path']}: {_difference(item)}" for item in report["differs"])]
        if report["differing"] > len(report["differs"]):
            lines.append(f"  and {report['differing'] - len(report['differs'])} more")
    if command:
        lines.append(f"Check on each step: {command}")
    if report.get("uncommitted"):
        lines.append(f"Not committed, so in no step: {', '.join(report['uncommitted'][:5])}")
    return [*lines, f"Next: {report['next_action']}"]


def _difference(item: dict[str, Any]) -> str:
    said = [f"{_output.plural(item['missing'], 'line')} in no step"] * bool(item["missing"])
    said += [f"{_output.plural(item['extra'], 'line')} that the branch doesn't have"] * bool(item["extra"])
    return ", ".join(said) or "its bytes or its mode differ"


def run(args: argparse.Namespace) -> int:
    try:
        argv = args.command_argv[1:] if args.command_argv[:1] == ["--"] else args.command_argv
        if not all(argv) or not 0 < args.timeout <= 86400:
            raise ValueError("Pass the check after --, such as -- npm test, and a --timeout from 1 to 86400 seconds.")
        root = _provenance.repo_root(Path(args.target_dir).resolve())
        report = check(root, args.whole, args.steps, args.base, argv, args.timeout)
    except (OSError, ValueError, _integrity.IntegrityError, _sealed.SealError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=_text)
    return _output.print_json(report, 0 if report["success"] else 1, text=_text)
