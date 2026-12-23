"""Keep one answer for each way into a project, and say which are missing, unproven or older than the code.

The sheet is the report a person reads: a Markdown table in a folder that Git ignores, since it can name open holes."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any

from . import markdown as _markdown
from . import policy as _policy
from . import storage as _storage

if TYPE_CHECKING:
    from .security_doors import Door, Sources

FOLDER = "security"
NAME = "check.md"
COLUMNS = ["Way in", "Where", "Verdict", "Shown by"]
PROVEN = ("refused", "fixed")
SAID = ("public", "harmless", "unseen")
VERDICTS = (*PROVEN, *SAID, "open")
ADDED = "added"  # A row a person or an agent wrote, for a way in the scan does not know.
STATE = re.compile(r"<!-- nicodeen-security (\{.*\}) -->")
CITED = re.compile(r"(?P<path>[\w@.()\[\]/-]*[\w\]]\.\w+)(?::(?P<line>\d+))?")
HEADER = """# Security check

One row for each way in. Write a verdict and what shows it, then run the command again. It keeps your answers, adds what is new and asks again about
code that changed. Add a row yourself for a way in it cannot see, with the file that answers there under Where.

- `refused`: a stranger and another customer were turned away. Name the test, such as `tests/access.test.ts:12`.
- `fixed`: it was open, and a test now fails without the fix. Name the test. For a secret, say who replaced it and when.
- `public`: meant for everyone. Say who decided.
- `harmless`: a lead that leads nowhere. Say why.
- `unseen`: could not be tried. Say what is missing.
- `open`: a hole that is still there.
"""


@dataclass(frozen=True)
class Row:
    """One way in: what it is called, where it stands now, and a fingerprint of the code that answers there."""
    name: str
    where: str
    fingerprint: str
    kind: str

    @property
    def key(self) -> str:
        return _key(self.name, self.where)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def rows(doors: list[Door], tables: list[dict[str, Any]], findings: list[dict[str, Any]], sources: Sources) -> list[Row]:
    found = [Row(door.name, f"{door.file}:{door.line}", door.fingerprint, "door") for door in doors]
    found += [Row(f"table {table['table']}", f"{table['file']}:{table['line']}", _hash("".join(table["problems"])), "table") for table in tables if table["problems"]]
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for finding in findings:
        grouped.setdefault((finding["kind"], finding["file"]), []).append(finding)
    for (kind, file), same in grouped.items():
        text = sources.text(file).splitlines() if any(row["line"] for row in same) else []
        lines = [text[row["line"] - 1] for row in same if row["line"] and row["line"] <= len(text)]
        where = ", ".join(str(row["line"]) for row in same if row["line"])
        found.append(Row(kind, f"{file}:{where}" if where else file, _hash("\n".join(lines)), "lead"))
    return found


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _key(name: str, where: str) -> str:
    return f"{name} in {where.partition(':')[0]}"


def _read(text: str) -> tuple[dict[str, tuple[str, str, str, str]], dict[str, list[str]]]:
    """The table's rows by way in, and what the last run saved about each."""
    answers = {}
    for table in _markdown.markdown_tables(text.replace("\\|", "\0")):
        for cells in table[1:] if table[0] == COLUMNS else ():
            name, where, verdict, shown = [cell.replace("\0", "|") for cell in (*cells, "", "", "", "")[:4]]
            answers[_key(name, where)] = name, where, verdict.strip("`* ").lower(), shown
    found = STATE.search(text)
    try:
        saved = json.loads(found[1]) if found else {}
    except ValueError:
        saved = {}
    return answers, {key: value for key, value in saved.items() if isinstance(value, list)}


def _by_hand(root: Path, answers: dict[str, tuple[str, str, str, str]], saved: dict[str, list[str]], known: set[str]) -> list[Row]:
    """The rows someone wrote for a way in the scan cannot see. A change to the file they name asks again."""
    found = []
    for key, (name, where, _, _) in answers.items():
        if name and key not in known and saved.get(key, ["", "", ADDED])[2:] == [ADDED]:
            file = root / where.partition(":")[0]
            found.append(Row(name, where, _hash(file.read_text(encoding="utf-8", errors="replace")) if where and file.is_file() else "", ADDED))
    return found


def _wrong(root: Path, row: Row, verdict: str, shown: str) -> str | None:
    """Why an answer does not count yet."""
    if verdict not in VERDICTS:
        return f"`{verdict}` is no verdict: use {', '.join(VERDICTS)}"
    if verdict in SAID or row.kind == "lead":
        return None if verdict == "open" or len(shown.split()) > 1 else "say why in a few words"
    if verdict == "open":
        return None
    for match in CITED.finditer(shown):
        path = root / match["path"]
        if _markdown.is_test_path(match["path"]) and path.is_file():
            count = len(path.read_bytes().splitlines())
            return f"{match['path']} has {count} lines" if match["line"] and int(match["line"]) > count else None
    return "name the test that shows it"


def update(root: Path, ways_in: list[Row]) -> dict[str, Any]:
    """Write the sheet for the code as it is now, and say what still wants an answer."""
    path = Path(_storage.ignored_folder(str(root / _policy.STATE_DIRS[0]), FOLDER)) / NAME
    answers, saved = _read(_storage.read_text(path)) if path.exists() else ({}, {})
    ways_in = ways_in + _by_hand(root, answers, saved, {row.key for row in ways_in})
    lines, state = [f"| {' | '.join(COLUMNS)} |", "|---|---|---|---|"], {}
    report: dict[str, Any] = {"path": path.relative_to(root).as_posix(), "rows": len(ways_in), "unanswered": [], "changed": [], "unproven": [], "open": [], "unseen": []}
    for row in ways_in:
        verdict, shown = answers.get(row.key, ("", "", "", ""))[2:]
        before = saved.get(row.key, ["", ""])
        # An answer that stood at the last run was about the code of that run; one written since is about today's.
        if verdict and before[1] == _hash(verdict + shown) and before[0] != row.fingerprint:
            report["changed"].append(row.key)
            verdict = shown = ""
        if not verdict:
            if row.key not in report["changed"]:
                report["unanswered"].append(row.key)
        elif why := _wrong(root, row, verdict, shown):
            report["unproven"].append(f"{row.key}: {why}")
        elif verdict in ("open", "unseen"):
            report[verdict].append(row.key)
        state[row.key] = [row.fingerprint, _hash(verdict + shown), *([ADDED] if row.kind == ADDED else [])]
        lines.append(f"| {_cell(row.name)} | {_cell(row.where)} | {_cell(verdict)} | {_cell(shown)} |")
    report["complete"] = not any(report[kind] for kind in ("unanswered", "changed", "unproven", "open"))
    kept = json.dumps(state, sort_keys=True).replace("--", "-\\u002d")  # Two dashes would end the comment.
    body = "\n".join([HEADER, *lines, "", f"<!-- nicodeen-security {kept} -->", ""])
    _storage.write_bytes(path, body.encode())
    return report


def lines(report: dict[str, Any] | None) -> list[str]:
    if not report:
        return []
    out = ["", f"{report['path']}: {report['rows']} ways in, " + ("each with an answer." if report["complete"] else "not finished.")]
    for kind, title in (("open", "Still open"), ("changed", "Changed since the answer: try again"), ("unanswered", "No answer yet"), ("unproven", "Not shown yet"), ("unseen", "Could not be tried")):
        if rows := report[kind]:
            out += [f"{title} ({len(rows)})", *(f"  {row}" for row in rows[:20]), *([f"  and {len(rows) - 20} more"] if len(rows) > 20 else [])]
    return out
