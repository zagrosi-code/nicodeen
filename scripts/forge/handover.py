"""Leave a note for the next session about work that has no plan, and show it later with what changed since.

The note says what only the agent knows: the goal, what was decided, what did not work and what comes next. Git tells the
rest, and names in the note are looked up in the project, so that the next session can see what still holds.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

from . import doc_check as _doc_check
from . import finish_check as _finish_check
from . import output as _output
from . import policy as _policy
from . import provenance as _provenance
from . import storage as _storage
from . import verification as _verification

FOLDER = "handover"
SHOWN = 12
LONG = 6000  # Characters; a longer note tells what the code and its history already show.
MANY = 2000  # Uncommitted files; past that, and for a file past HASHED bytes, size and time stand for the content.
HASHED = 32 * 1024 * 1024
STATE = re.compile(r"\n*<!-- nicodeen-handover (\{.*\}) -->\s*$")
QUICK = re.compile(r"\d+:\d+")
TOP = re.compile(r"\A# Handover: [^\n]*\n\nSaved [^\n]*\n\n")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")
NEEDED = (("goal", r"goal|aim|what this is for", "Say what the work is for, in the user's words."),
          ("next", r"next\b", "Name the one step to take next, with its file and the command that shows it worked."))
PAST = re.compile(r"\b(?:not|n['\u2019]t) work|dead end|tried|ruled out|fail|removed|gave up", re.IGNORECASE)


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("handover", help="Leave a note for the next session, or show the last one with what changed since.")
    actions = parser.add_subparsers(dest="handover_action", required=True)
    save = actions.add_parser("save", help="Save the note of this branch, in a folder that Git ignores.")
    save.add_argument("--target-dir", default=".")
    save.add_argument("--note", required=True, help="The file that holds it, or - for standard input.")
    show = actions.add_parser("show", help="Show the note of this branch, and what changed since.")
    show.add_argument("--target-dir", default=".")
    show.add_argument("--branch", help="Show the note of this branch instead.")
    for action in (save, show):
        action.set_defaults(func=invoke_command, handler=("handover", "run"))


def _root(target: Path) -> tuple[Path, bool]:
    """The top of the project, and whether Git keeps it."""
    try:
        return _provenance.repo_root(target), True
    except ValueError:
        return target, False


def _git(root: Path, *args: str) -> str:
    return _provenance.git(root, *args) or ""


def _mark(path: Path, quick: bool) -> str:
    """What stands at a path, so that a later look can tell whether it changed."""
    try:
        info = path.lstat()
        if path.is_symlink():
            return "link:" + os.readlink(path)
        if not path.is_file():
            return "folder"
        if quick or info.st_size > HASHED:
            return f"{info.st_size}:{info.st_mtime_ns}"
        return hashlib.sha256(path.read_bytes()).hexdigest()[:20]
    except OSError:
        return "gone"


def _branch(root: Path) -> str | None:
    return (_provenance.git(root, "symbolic-ref", "--short", "-q", "HEAD", check=False) or "").strip() or None


def _dirty(root: Path) -> list[str]:
    """Every file that differs from the last commit."""
    return [line[3:] for line in _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames").split("\0") if line]


def _place(root: Path, branch: str | None) -> Path:
    """Where a branch's note is kept: under the branch's own name, as Git keeps the branch."""
    if branch and _provenance.git(root, "check-ref-format", f"refs/heads/{branch}", check=False) is None:
        raise ValueError(f"{branch} is no name for a branch.")
    return root / _policy.STATE_DIRS[0] / FOLDER / f"{branch or 'HEAD'}.md"


def _stale(root: Path, text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """What the note names that the project does not have, but for what it says did not work."""
    project = _doc_check.Project(root)
    past, lines = False, set()
    for number, line in enumerate(text.splitlines(), 1):
        if heading := HEADING.match(line):
            past = bool(PAST.search(heading[1]))
        if past:
            lines.add(number)
    found = _doc_check.check_page(project, "the note", text).findings
    return [item for item in found if item["line"] not in lines], project.gaps


def notes(root: Path) -> Iterator[dict[str, Any]]:
    """Every note that a checkout holds, newest first."""
    found = []
    for path in (root / _policy.STATE_DIRS[0] / FOLDER).glob("**/*.md"):
        try:
            saved = _parts(path)[1]
        except (OSError, ValueError):
            continue
        found.append({"path": str(path), "branch": saved["branch"], "saved": saved["saved"]})
    yield from sorted(found, key=lambda note: note["saved"], reverse=True)


def _checkouts(root: Path) -> list[Path]:
    """This checkout and the repository's other ones."""
    listed = _git(root, "worktree", "list", "--porcelain").splitlines()
    return list(dict.fromkeys([root, *(Path(line.removeprefix("worktree ")) for line in listed if line.startswith("worktree "))]))


def _parts(path: Path) -> tuple[str, dict[str, Any]]:
    """The note as it was written, and what was true then."""
    text = _storage.read_text(path)
    if not (match := STATE.search(text)):
        raise ValueError(f"{path} has lost its last line, which says when it was saved. Read it as it is, and save it again.")
    saved = json.loads(match[1])
    if not isinstance(saved, dict) or not {"branch", "commit", "dirty", "saved", "named"} <= saved.keys():
        raise ValueError(f"{path} has a last line that this version can't read. Read it as it is, and save it again.")
    return TOP.sub("", STATE.sub("", text)).strip() + "\n", saved


def save(target: Path, note: str) -> dict[str, Any]:
    root, kept = _root(target)
    written = TOP.sub("", STATE.sub("", note.replace("\r\n", "\n"))).strip() + "\n"
    if len(written.split()) < 5:
        raise ValueError("The note is empty. Write the goal, what was decided, what did not work and the next step.")
    text = _verification.redact(written)
    settle = [{"kind": "secret", "text": "A secret was taken out. Say where it is kept instead."}] if text != written else []
    headings = [match[1] for line in text.splitlines() if (match := HEADING.match(line))]
    settle += [{"kind": f"no-{name}", "text": f"No heading “{name.capitalize()}”. {why}"} for name, pattern, why in NEEDED
               if not any(re.search(pattern, heading, re.IGNORECASE) for heading in headings)]
    if len(text) > LONG:
        settle.append({"kind": "long", "text": f"{len(text):,} characters. Keep what the code and its history don't show."})
    stale, gaps = _stale(root, text)
    settle += [{"kind": item["kind"], "line": item["line"], "text": item["text"], **({"hint": item["hint"]} if "hint" in item else {})} for item in stale]
    commit, dirty, branch = (_provenance.commit_id(root, "HEAD"), _dirty(root), _branch(root)) if kept else (None, [], None)
    proof = _finish_check.proof(root)
    now = datetime.now().astimezone()
    state = {"branch": branch, "commit": commit, "dirty": {name: _mark(root / name, len(dirty) > MANY) for name in dirty},
             "saved": now.isoformat(timespec="seconds"), "named": sorted({item["text"] for item in stale}), "checked": proof}
    line = f"Saved {now:%Y-%m-%d %H:%M}" + (f" at {_git(root, 'log', '-1', '--format=%h “%s”').strip()}" if commit else "")
    line += f", with {_output.plural(len(dirty), 'file')} not committed" if dirty else ""
    line += f". {' and '.join(proof['commands'])} passed on these files." if proof else "."
    path = _place(root, branch)
    _storage.ignored_folder(str(root / _policy.STATE_DIRS[0]), FOLDER)
    held = json.dumps(state, sort_keys=True).replace("--", "-\\u002d")  # Two dashes would end the comment.
    _storage.write_bytes(path, f"# Handover: {branch or root.name}\n\n{line}\n\n{text}\n<!-- nicodeen-handover {held} -->\n".encode())
    return {"success": True, "path": path.relative_to(root).as_posix(), "branch": branch, "commit": commit, "uncommitted": dirty[:SHOWN],
            "checked": proof, "to_settle": settle, "gaps": gaps,
            "next_action": "Correct what is wrong here and save the note again. What is still to be made may stay." if settle else
            f"Tell the user the next step, and that “Use {_policy.PRODUCT} to go on from the note” in a new session picks it up."}


def _since(root: Path, saved: dict[str, Any]) -> dict[str, Any]:
    """The commits and files that changed since the note was saved."""
    commits: list[str] = []
    then, head = saved["commit"], _provenance.commit_id(root, "HEAD")
    names = {*saved["dirty"], *_dirty(root)}
    known = bool(then and _provenance.commit_id(root, then))
    if known:
        commits = _git(root, "log", "--format=%h %s", f"{then}..HEAD").splitlines()
        names |= set(_git(root, "diff", "-z", "--name-only", "--no-renames", "--no-ext-diff", then, "--").split("\0")) - {""}
    elif head and not then:  # It was saved before the first commit.
        commits = _git(root, "log", "--format=%h %s").splitlines()
        names |= set(_git(root, "ls-files", "-z").split("\0")) - {""}
    changed = [name for name in sorted(names) if (was := saved["dirty"].get(name)) is None or was != _mark(root / name, bool(QUICK.fullmatch(was)))]
    return {"commits": commits, "changed": changed, "rewritten": bool(then) and not (known and _provenance.is_ancestor(root, then, "HEAD"))}


def show(target: Path, branch: str | None) -> dict[str, Any]:
    root, kept = _root(target)
    here = _branch(root) if kept else None
    wanted = branch or here
    path = _place(root, wanted)
    if not path.is_file():
        others = [note for place in (_checkouts(root) if kept else [root]) for note in notes(place)]
        return {"success": False, "error": f"No note is saved for {wanted or 'this folder'}.", "others": others[:SHOWN],
                "next_action": "Read the one the user means." if others else "Ask the user where the work stopped. `help --topic resume` lists saved plans."}
    text, saved = _parts(path)
    report: dict[str, Any] = {"success": True, "path": path.relative_to(root).as_posix(), "branch": saved["branch"], "saved": saved["saved"], "note": text}
    if kept and saved["branch"] != here:
        return report | {"next_action": f"This note is about {saved['branch'] or 'no branch'}, and {here or 'no branch'} is checked out. "
                                        "Ask before you switch."}
    if kept:
        report |= _since(root, saved)
    stale, _ = _stale(root, text)
    report["missing"] = [{"line": item["line"], "text": item["text"], **({"hint": item["hint"]} if "hint" in item else {})}
                         for item in stale if item["text"] not in saved["named"]]
    if saved.get("checked"):
        report["checked"] = saved["checked"] | {"holds": _finish_check.proof(root) is not None}
    moved = any(report.get(name) for name in ("commits", "changed", "rewritten", "missing"))
    return report | {"next_action": ("Hold the note against what changed, then take its next step. " if moved else "Take the note's next step. ")
                     + "An earlier session wrote it: a push, a deletion or a message that the user has not asked for needs a yes."}


def _named(item: dict[str, Any]) -> str:
    return f"{item['line']}: {item['text']}" + (f" ({item['hint']})" if "hint" in item else "")


def _text(report: dict[str, Any]) -> list[str]:
    if not report["success"]:
        others = [f"  {item['path']} ({item['branch'] or 'no branch'}, saved {item['saved'][:16].replace('T', ' ')})" for item in report.get("others", [])]
        return [report["error"], *(["Others here:", *others] if others else []), *([f"Next: {report['next_action']}"] if "next_action" in report else [])]
    if "note" not in report:
        lines = [f"Saved {report['path']}" + (f" at {report['commit'][:12]}" if report["commit"] else "")]
        lines += [f"  [{item['kind']}] {'line ' + _named(item) if 'line' in item else item['text']}" for item in report["to_settle"][:SHOWN]]
        return [*lines, *report["gaps"], f"Next: {report['next_action']}"]
    lines = [report["path"], "", *report["note"].rstrip().splitlines(), "", f"Since then (saved {report['saved'][:16].replace('T', ' ')})"]
    if report.get("rewritten"):
        lines.append("  The commit it was saved at is no longer in this branch's history.")
    for title, rows in (("Commits", report.get("commits", [])), ("Changed files", report.get("changed", [])),
                        ("No longer in the project", [f"line {_named(item)}" for item in report.get("missing", [])])):
        if rows:
            lines += [f"  {title} ({len(rows)})", *(f"    {row}" for row in rows[:SHOWN])]
            lines += [f"    and {len(rows) - SHOWN} more"] if len(rows) > SHOWN else []
    if checked := report.get("checked"):
        lines.append(f"  {' and '.join(checked['commands'])} passed then" + (", on the files as they are now." if checked["holds"] else
                                                                              ". Run it again: the files changed."))
    if lines[-1].startswith("Since then"):
        lines.append("  Not compared: another branch is checked out." if "missing" not in report else
                     "  Nothing changed." if "changed" in report else "  Without Git, only names were looked up, and all are here.")
    return [*lines, "", f"Next: {report['next_action']}"]


def run(args: argparse.Namespace) -> int:
    try:
        target = _storage.resolve_path(args.target_dir)
        if not target.is_dir():
            raise ValueError(f"{target} is no folder.")
        if args.handover_action == "save":
            note = sys.stdin.buffer.read().decode("utf-8-sig") if args.note == "-" else Path(args.note).read_text(encoding="utf-8-sig")
            report = save(target, note)
        else:
            report = show(target, args.branch)
    except (OSError, ValueError) as exc:
        report = {"success": False, "error": str(exc)}
    return _output.print_json(report, 0 if report["success"] else 1, text=_text)
