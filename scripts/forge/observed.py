"""Read an adopted area: where its spec says each behavior lives and what proves it, and whether that still holds.

An area is a unit of a project whose spec has an `Observed:` line. The brief holds each requirement's sentence, which
callers hand in, the spec its ways in, code and tests, and `observed.json` beside it their hashes and what the tests noticed."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, NamedTuple

from . import code_places as _places
from . import decisions as _decisions
from . import markdown as _markdown
from . import policy as _policy
from . import storage as _storage

RECORD = "observed.json"
VERSION = 1  # Of the hashes and fields in `observed.json`.
WITHOUT_GIT = "without Git"
# A brief may also say what was observed, so the line of an area holds the commit it was read at and nothing else.
MARK = re.compile(rf"^[ \t]*(?:[-*+][ \t]+)?[*_]*Observed[*_]*:[*_]*[ \t]*`?([0-9a-f]{{7,64}}|{WITHOUT_GIT})`?[ \t]*$", re.MULTILINE)
BOUNDARY = re.compile(r"^[ \t]*(?:[-*+][ \t]+)?[*_]*Boundary[*_]*:[*_]*[ \t]*(\S.*)$", re.MULTILINE | re.IGNORECASE)
LABEL = re.compile(r"\s*(?:[-*+]\s+)?[*_]*(ways? in|code|proof|breaks?)[*_]*\s*:[*_]*\s*(.*)", re.IGNORECASE)
SPAN = re.compile(r"(`+)(.+?)\1(?!`)")
WAY = re.compile(rf"{SPAN.pattern}(?:\s*\(\s*`([^`]+)`\s*\))?")
ODD = re.compile(r"\bODD-[A-Z0-9][A-Z0-9-]*\b")
BREAK = re.compile(r"(?:->|→|=>)\s*(?:nothing\b)?")
RULING = re.compile(r"(open|keep|fix|drop)\b\W*(.*)", re.IGNORECASE)
ODD_COLUMNS = {"id": {"id"}, "what": {"what happens", "what", "behavior"}, "code": {"code"}, "ruling": {"ruling"}, "words": {"in the user s words", "the user s words", "user s words", "words"}}
GUESS = re.compile(r"\b(?:probably|presumably|seems?|appears? to|might|maybe|perhaps|supposedly|apparently|unclear|not sure|I think|TODO|TBD)\b", re.IGNORECASE)
WISH = re.compile(r"\b(?:should|ought to|shall|we want|would like)\b", re.IGNORECASE)
VAGUE = re.compile(r"\b(?:correctly|properly|appropriately|as expected|as needed|etc)\b", re.IGNORECASE)
QUOTED = re.compile(r"`[^`]*`|\"[^\"]*\"|“[^”]*”")


class Behavior(NamedTuple):
    """One requirement of an area, as its spec describes it."""
    id: str
    title: str
    ways: dict[str, str]  # Each with the file it stands in, if the survey does not list it.
    code: list[str]
    proof: list[str]
    reason: str  # Why nothing proves it.
    breaks: list[tuple[str, str]]


class Odd(NamedTuple):
    """Behavior that looks wrong, and what the user made of it."""
    id: str
    what: str
    code: list[str]
    ruling: str
    requirement: str
    words: str


class Area(NamedTuple):
    folder: Path
    commit: str
    boundary: list[str]
    behaviors: dict[str, Behavior]
    left_out: dict[str, str]  # Ways in that no requirement names, and why.
    odd: list[Odd]
    findings: list[str]


class State(NamedTuple):
    """How a requirement stands, and why it is not `verified`."""
    state: str  # `verified`, `partly-proven`, `unproven`, `failing`, `stale` or `pending`.
    why: list[str]
    changed: Sequence[str] = ()  # The files that hold what changed.
    rerun: bool = False  # Its code is as it was: running its tests again is enough.


def spans(text: str) -> list[str]:
    """What stands between backticks or, without any, between commas."""
    found = [match[2].strip() for match in SPAN.finditer(text)]
    return found or [part for one in text.split(",") if (part := one.strip().rstrip("."))]


def _ways(text: str) -> dict[str, str]:
    """The ways in that a line names, as in `POST /cart`, `z` (`templates/bash.txt`)."""
    return {match[2].strip(): match[3] or "" for match in WAY.finditer(text)} or dict.fromkeys(spans(text), "")


def is_observed(text: str) -> bool:
    """Whether a unit's spec describes what the product does already."""
    return bool(MARK.search(_markdown.visible_markdown(text)))


def _behavior(heading: str, lines: list[str], findings: list[str]) -> Behavior:
    own = _markdown.requirement_ids(heading)[0]
    title = re.sub(r"^\W+|\W+$", "", heading.replace(own, "", 1)).strip()
    said: dict[str, list[str]] = {}
    label = None
    for line in lines:
        if match := LABEL.fullmatch(line):
            label = "ways" if match[1].lower().startswith("way") else match[1].lower().rstrip("s")
            said.setdefault(label, []).append(match[2])
        elif label and line.strip() and line[:1] in " \t":
            said[label][-1] += f" {line.strip()}"
        else:
            label = None
    proof = " ".join(said.get("proof", []))
    nothing = re.fullmatch(r"none\b\W*(.*)", proof, re.IGNORECASE)
    breaks = []
    for line in said.get("break", []):
        parts = [match[2] for match in SPAN.finditer(line)]
        if BREAK.search(line) and len(parts) in (1, 2):
            breaks.append((parts[0], parts[1] if len(parts) == 2 else ""))
        else:
            findings.append(f"{own}: write a break as `old text` -> `new text`, both in backticks.")
    ways = {way: file for line in said.get("ways", []) if not re.match(r"none\b", line, re.IGNORECASE) for way, file in _ways(line).items()}
    behavior = Behavior(own, title, ways,
                        [cited for line in said.get("code", []) for cited in spans(line)], [] if nothing else spans(proof), nothing[1].strip() if nothing else "", breaks)
    if not title:
        findings.append(f"{own}: give it a title of a few words.")
    if not behavior.code:
        findings.append(f"{own}: say where it lives, as in Code: `src/cart.ts#addItem`.")
    if not behavior.proof and not behavior.reason:
        findings.append(f"{own}: name the test that proves it, or write Proof: none, and why.")
    return behavior


def _odd(lines: list[str], findings: list[str]) -> Iterator[Odd]:
    for header, rows, _ in _decisions.tables(lines):
        columns = _decisions.columns(_decisions.header_names(header), ODD_COLUMNS)
        if min(columns["id"], columns["ruling"]) < 0:
            continue
        for row in rows:
            cells = {name: row[index].strip() if 0 <= index < len(row) else "" for name, index in columns.items()}
            own, ruled = ODD.search(cells["id"]), RULING.match(cells["ruling"].strip("`*_ ") or "open")
            if not own or not ruled:
                findings.append(f"{cells['id'] or 'A row'} under Odd behavior needs an ID such as ODD-CART-01 and a ruling: open, keep, fix or drop.")
                continue
            ruling, ids = ruled[1].lower(), _markdown.requirement_ids(ruled[2])
            yield Odd(own[0], cells["what"], spans(cells["code"]), ruling, ids[0] if ids else "", _decisions.clean(cells["words"]))
            if ruling != "open" and not ids:
                findings.append(f"{own[0]}: name the requirement that its ruling became, as in {ruling}: REQ-CART-07.")
            if ruling != "open" and not _markdown.substantive(cells["words"]):
                findings.append(f"{own[0]}: only the user rules on odd behavior; quote their words.")
            if not cells["what"] or not cells["code"]:
                findings.append(f"{own[0]}: say what happens and in which code.")


def read(folder: Path) -> Area:
    """An area as its spec describes it, with what the spec leaves out or says twice."""
    text = _storage.read_text(folder / "spec.md")
    lines, _ = _markdown.markdown_visible_lines(text)
    findings: list[str] = []
    marked, boundary = (line.search("\n".join(lines)) for line in (MARK, BOUNDARY))
    behaviors: dict[str, Behavior] = {}
    left_out: dict[str, str] = {}
    parts: list[tuple[int, str, list[str]]] = []
    for line in lines:
        if heading := _markdown.atx_heading(line):
            parts.append((*heading, []))
        elif parts:
            parts[-1][2].append(line)
    for level, title, held in parts:
        if level > 1 and re.match(r"\W*REQ-", title) and (ids := _markdown.requirement_ids(title)):
            if ids[0] in behaviors:
                findings.append(f"{ids[0]} has two entries.")
            behaviors[ids[0]] = _behavior(title, held, findings)
        elif re.match(r"left out\b", title, re.IGNORECASE):
            for line in filter(None, map(str.strip, held)):
                last = max((match.end() for match in SPAN.finditer(line)), default=0)
                named, _, reason = line[last:].partition(":") if last else ("", "", "")
                if not reason.strip() or named.strip():
                    findings.append(f"Under Left out, write each way in with its reason, as in - `GET /debug`: only answers in development. This does not: {line[:80]}")
                    continue
                left_out.update({match[2].strip(): reason.strip() for match in SPAN.finditer(line[:last])})
    odd = list(_odd(lines, findings))
    if not behaviors:
        findings.append("No requirement has an entry yet, such as ### REQ-CART-01 Put a product in the cart.")
    return Area(folder, marked[1] if marked else "", spans(boundary[1]) if boundary else [], behaviors, left_out, odd, findings)


def wording(own: str, sentence: str | None, brief: str) -> str | None:
    """What is wrong with how the file `brief` words a behavior, or None."""
    if not sentence:
        return f"{own} has no sentence in {brief}: say there what the product does."
    said = QUOTED.sub(" it ", re.sub(rf"^\W*{own}[^\w`\"“]*", "", sentence))
    if word := GUESS.search(said):
        return f"{own} guesses ({word[0]}): read the code or run it, then say what happens, or list it as odd."
    if word := WISH.search(said):
        return f"{own} says what is wanted ({word[0]}), not what happens today."
    if word := VAGUE.search(said):
        return f"{own} says {word[0]!r}: say what happens instead."
    return None if len(said.split()) > 3 else f"{own} says too little: who does what, and what happens then?"


def hashed(sentence: str) -> str:
    return hashlib.sha256(" ".join(sentence.split()).encode()).hexdigest()[:16]


def load(folder: Path) -> dict[str, Any]:
    """What was saved of an area; a record that a later release wrote, or that is none, is refused."""
    if not (path := folder / RECORD).exists():
        return {"version": VERSION, "target": "", "ways": [], "requirements": {}}
    saved = _storage.load_json(path)
    if not isinstance(saved, dict) or saved.get("version") != VERSION or not all(isinstance(saved.get(field), kind) for field, kind in (("target", str), ("ways", list), ("requirements", dict))):
        raise ValueError(f"{path} is no record this release of {_policy.PRODUCT} can read: restore it from Git, or delete it and record the area again.")
    return saved


def save(folder: Path, target: Path, saved: dict[str, Any]) -> None:
    saved["target"] = Path(os.path.relpath(target, folder)).as_posix()
    _storage.write_bytes(folder / RECORD, (json.dumps(saved, indent=2, sort_keys=True) + "\n").encode(), new_mode=0o644)  # It belongs in Git.


def target_of(folder: Path, saved: dict[str, Any]) -> Path:
    """Where an area's code is: its record says or, before there is one, the repository around it."""
    if saved["target"]:
        return _storage.real_path(folder / saved["target"])
    return next((parent for parent in folder.resolve().parents if (parent / ".git").exists()), folder.parent)


def bound(files: _places.Files, behavior: Behavior, sentence: str, commit: str | None, saved: dict[str, Any] | None) -> dict[str, Any]:
    """What to save of a requirement: its sentence and code as they are now, and its proof while neither has changed."""
    code = {cited: _places.find(files, cited).saved() for cited in behavior.code}
    kept = saved or {"sentence": "", "code": {}}
    same = kept["sentence"] == hashed(sentence) and {one["sha"] for one in kept["code"].values()} == {one["sha"] for one in code.values()}
    return {"sentence": hashed(sentence), "code": code, "commit": kept["commit"] if same else commit, **{field: kept[field] for field in ("proof", "failed") if same and field in kept}}


def met(files: _places.Files, behavior: Behavior) -> dict[str, str]:
    """The code and the tests that a requirement cites, as they are now: what a run of its tests holds for."""
    found = {}
    for cited in [*behavior.code, *behavior.proof]:
        with contextlib.suppress(ValueError):
            found[cited] = _places.find(files, cited).sha
    return found


def _changes(files: _places.Files, cited: list[str], saved: dict[str, Any], since: str) -> tuple[list[str], list[str], list[str]]:
    """What changed in the code of these citations and in which files, and which of them only stand on other lines."""
    now: dict[str, _places.Seen] = {}
    known = {one["sha"] for one in saved.values()}
    changed, moved, held_in = [], [], []
    for one in cited:
        if one in saved:
            seen = now[one] = _places.compare(files, one, saved[one])
            if seen.state == "moved":
                moved.append(f"{one} is {seen.why}")
            elif seen.state != "same":
                changed.append(f"{seen.why.rstrip('.')}, but was recorded" if seen.why else f"{one} changed{since}")
                held_in.append(_places.split(one)[0])
        else:
            try:
                place = _places.find(files, one)
            except ValueError as error:
                changed.append(str(error).rstrip("."))
                held_in.append(re.split("[#:]", one)[0])
                continue
            now[one] = _places.Seen("same", place=place)
            if place.sha not in known:
                changed.append(f"{one} was not recorded")
    kept = {seen.place.sha for seen in now.values() if seen.place}
    changed += [f"{one} is no longer cited" for one, held in saved.items() if one not in cited and held["sha"] not in kept]
    return changed, sorted(set(held_in)), moved


def _missed(files: _places.Files, behavior: Behavior, saved: dict[str, Any], unnoticed: list[dict[str, Any]]) -> list[str]:
    """What the tests that a requirement cites did not notice, each on the line where it stands now."""
    first = {cited: _places.find(files, cited).first for cited in behavior.code} | {cited: held["lines"][0] for cited, held in saved.items() if cited not in behavior.code}
    lines = []
    for one in unnoticed:
        by = one.get("by", [])  # The tests that did, though it does not cite them.
        who = "no test fails" if "by" not in one else "a test fails that the output doesn't name" if not by else \
            f"only {', '.join(f'“{name}”' for name in by[:3])}{' and others' if by[3:] else ''} {'fail' if by[1:] else 'fails'}"
        lines.append(f"{_places.split(one['cited'])[0]}:{first[one['cited']] + one['at']} `{one['code']}`: {who} when {one['what']}{', and the proof does not cite ' + ('them' if by[1:] else 'it') if by else ''}")
    return lines


def _since(saved: dict[str, Any]) -> str:
    return f" since {saved['commit'][:9]}" if saved.get("commit") else " since it was recorded"


def state(files: _places.Files, behavior: Behavior, sentence: str | None, saved: dict[str, Any] | None) -> tuple[State, list[str]]:
    """How one requirement stands, and its citations that only stand on other lines now."""
    if not saved:
        return State("pending", ["not recorded yet"]), []
    if (failed := saved.get("failed")) and failed["met"] == met(files, behavior):
        return State("failing", [failed["why"]], rerun=True), []
    since = _since(saved)
    changed, held_in, moved = _changes(files, behavior.code, saved["code"], since)
    if hashed(sentence or "") != saved["sentence"]:
        changed.insert(0, f"its sentence changed{since}")
    if changed:
        return State("stale", changed, held_in), moved
    proof = saved.get("proof")
    if not behavior.proof:
        return State("unproven", [behavior.reason]), moved
    if not proof:
        return State("unproven", ["its tests have not met broken code yet"], rerun=True), moved
    changed, held_in, shifted = _changes(files, behavior.proof, proof["tests"], _since(proof))
    if changed and not held_in:
        return State("unproven", ["it names other tests now, which have not met broken code yet"], rerun=True), moved + shifted
    if changed:
        return State("stale", changed, held_in, True), moved + shifted
    return State(proof["state"], [*proof["why"], *_missed(files, behavior, saved["code"], proof["unnoticed"])]), moved + shifted


def states(area: Area, saved: dict[str, Any], files: _places.Files, said: dict[str, str]) -> dict[str, tuple[State, list[str]]]:
    return {own: state(files, behavior, said.get(own), saved["requirements"].get(own)) for own, behavior in area.behaviors.items()}
