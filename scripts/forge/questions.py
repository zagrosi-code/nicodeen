"""Keep the questions only the user can answer beside the work they are about, and hold back what depends on them.

Each question is a file of its own that travels with the project in Git, so an answer reaches every checkout and two
branches that ask at once do not collide. Everything that no open question names goes on.
"""
from __future__ import annotations

import argparse
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
import re
from typing import Any, NamedTuple

from . import artifacts as _artifacts
from . import decision_policy as _decision_policy
from . import markdown as _markdown
from . import output as _output
from . import policy as _policy
from . import projects as _projects
from . import sections as _sections
from . import storage as _storage
from .command_args import command

NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
WAITING = "waiting"  # How a section held back by an open question shows among the blocked ones.
WHOLE = "."  # What a question about a plan on its own holds back when it names no section.
LETTERS = "abcdefghi"
MARK = " :: "


class Place(NamedTuple):
    """Where the questions about a plan or a project are kept: the project's folder, or that of a plan on its own."""
    root: Path
    unit: str | None = None  # The project's unit the path led to.

    @property
    def folder(self) -> Path:
        return self.root / _artifacts.QUESTIONS

    @property
    def project(self) -> bool:
        return _storage.has_record(self.root / "project-manifest.md")

    def plan(self, unit: str | None) -> Path:
        return self.root / unit if unit else self.root


def place(path: Path) -> Place:
    folder = _storage.resolve_path(path)
    if not folder.is_dir():
        folder = folder.parent
    if folder.name == "sections":
        folder = folder.parent
    if not _storage.has_record(folder / "project-manifest.md") and _storage.has_record(folder.parent / "project-manifest.md"):
        return Place(folder.parent, folder.name)
    return Place(folder)


def find(path: str | None, name: str | None = None) -> Place:
    """The place given, or the only one in this repository that has this question, or that is a project at all."""
    if path is not None:
        return place(Path(path))
    from . import provenance

    root = provenance.repo_root(Path.cwd())

    def holding(file: str) -> list[Path]:
        listed = provenance.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", f":(glob)**/{file}")
        return sorted({root / found.removesuffix(file) for found in str(listed).split("\0") if found})

    roots = (holding(f"{_artifacts.QUESTIONS}/{name}.json") if name else []) or holding("project-manifest.md")
    if len(roots) != 1:
        raise ValueError(f"Name the project's folder with --path: {_output.plural(len(roots), 'project')} in {root}"
                         + "".join(f", {folder.relative_to(root)}" for folder in roots[:5]) + ".")
    return Place(roots[0])


def load(root: Path) -> dict[str, dict[str, Any]]:
    """Every question here by name. One that cannot be read is an error: it may hold something back."""
    found = {}
    for path in _storage.entries(root / _artifacts.QUESTIONS, "*.json"):
        question = _storage.load_json(path)
        if not isinstance(question, dict) or question.get("name") != path.stem or question.get("state") not in ("open", "assumed", "answered"):
            raise ValueError(f"{path} is not a question {_policy.PRODUCT} saved: restore it from Git.")
        found[path.stem] = question
    return found


def save(root: Path, question: dict[str, Any]) -> Path:
    path = root / _artifacts.QUESTIONS / f"{question['name']}.json"
    _storage.write_json(path, question)
    return path


def unanswered(root: Path) -> list[dict[str, Any]]:
    return [question for question in load(root).values() if question["state"] == "open"]


def _names(question: Mapping[str, Any], unit: str | None, section: str) -> bool:
    return any(held in ((unit, f"{unit}/{section}") if unit else (WHOLE, section)) for held in question["blocks"])


def waiting(planning_dir: Path, sections: Iterable[str]) -> dict[str, dict[str, Any]]:
    """The sections that an open question names, as entries like those of blocked ones."""
    here, sections = place(planning_dir), list(sections)
    try:
        questions = unanswered(here.root)
    except (OSError, ValueError) as exc:  # It could name any of them.
        return {section: {"outcome": WAITING, "reason": str(exc), "evidence": None} for section in sections}
    return {section: {"outcome": WAITING, "evidence": None, "question": question["name"],
                      "reason": f"the user has yet to answer `{question['name']}`: {question['question']}"}
            for question in reversed(questions) for section in sections if _names(question, here.unit, section)}


def holding(root: Path, unit: str | None, left: Mapping[str, Collection[str]]) -> list[str]:
    """The open questions without whose answers nothing in a unit can go on. `left` holds its unfinished sections and
    what each depends on."""
    questions = unanswered(root)
    if whole := [question["name"] for question in questions if (unit or WHOLE) in question["blocks"]]:
        return whole
    named = {section: question["name"] for question in questions for section in left if _names(question, unit, section)}
    held = set(named)
    while more := {section for section, needs in left.items() if section not in held and held.intersection(needs)}:
        held |= more
    return sorted(set(named.values())) if left and held == set(left) else []


def _requirements(here: Place) -> dict[str, str | None]:
    """Each requirement and the unit that owns it."""
    if here.project:
        return dict.fromkeys((manifest := _projects.read_manifest(here.root, [])).source_ids) | {
            name: unit for unit, names in manifest.ownership.requirements.items() for name in names}
    spec = here.root / "spec.md"
    return dict.fromkeys(_markdown.requirement_ids(_storage.read_text(spec)) if spec.is_file() else [])


def _held(here: Place, given: list[str], owners: list[str]) -> list[str]:
    """What the question holds back, spelled out and checked: a name that matches nothing would hold back nothing."""
    units = _projects.read_manifest(here.root, []).splits if here.project else []
    held = []
    for name in given or ([here.unit] if here.unit else owners if here.project else [WHOLE]):
        unit, _, section = name.rpartition("/")
        if name in units or name == WHOLE and not here.project:
            held.append(name)
            continue
        unit = unit or here.unit or ""
        known = _sections.check_section_progress(here.plan(unit)).get("sections", []) if not here.project or unit in units else []
        if section not in known:
            what = f"unit or UNIT/section of {here.root}" if here.project else f"section of {here.root}"
            raise ValueError(f"--blocks {name}: there is no such {what}.")
        held.append(f"{unit}/{section}" if unit else section)
    return held


def _option(text: str) -> dict[str, str]:
    answer, _, changes = text.partition(MARK)
    return {"answer": " ".join(answer.split()), "changes": " ".join(changes.split())}


def _policy_here(args: argparse.Namespace) -> dict[str, str]:
    """The levels of the repository given, or of the one that --path or this folder is in."""
    from . import provenance

    if args.target_dir:
        return _decision_policy.in_force(_storage.resolve_path(args.target_dir))
    try:
        root = provenance.repo_root(_storage.resolve_path(args.path or "."))
    except ValueError:  # A project without Git keeps its settings in the folder it is worked on from.
        root = Path.cwd()
    return _decision_policy.in_force(root)


def ask(args: argparse.Namespace) -> dict[str, Any]:
    levels = _policy_here(args)
    if args.topic not in levels:
        raise ValueError(f"--topic {args.topic}: the topics here are {', '.join(levels)}.")
    if (level := levels[args.topic]) == "decide":
        return {"asked": False, "level": level, "next_action": f"decide it yourself, and log it as a DEC-* row: "
                                                               f"{_decision_policy.decided_by(args.topic)}"}
    if not NAME.fullmatch(args.name) or len(args.name) > 40:
        raise ValueError(f"{args.name}: name the question in a few lowercase words joined by hyphens, such as return-shipping.")
    here, text = place(Path(args.path)), " ".join(args.question.split())
    if before := load(here.root).get(args.name):
        if before["question"] != text:
            raise ValueError(f"Another question has the name {args.name}: “{before['question']}” Choose another name.")
        if before["state"] == "answered":
            return {"asked": False, "level": level, "answer": before["answer"]["text"], "next_action": "go by the answer the user gave"}
        if before["state"] == "open" and level != "wait":
            raise ValueError(f"{args.name} waits for the user's answer: asking it again under another topic does not change that.")
    options = [_option(option) for option in args.option]
    if not all(option["answer"] for option in options) or len(options) > len(LETTERS):
        raise ValueError(f"Give up to {len(LETTERS)} options, each a whole statement that could stand in the brief.")
    owners, settles = _requirements(here), list(dict.fromkeys(args.requirement))
    if unknown := [requirement for requirement in settles if requirement not in owners]:
        raise ValueError(f"--requirement {', '.join(unknown)}: {here.root} has no such requirement.")
    if level == "assume" and not (options and settles):
        raise ValueError("To go on with your recommendation, give it as the first --option, and name the --requirement it settles: "
                         "a different answer then says exactly what to build again.")
    question = {"name": args.name, "kind": "choice", "topic": args.topic, "question": text, "options": options,
                "requirements": settles,
                "blocks": _held(here, args.blocks, list(dict.fromkeys(filter(None, map(owners.get, settles))))),
                "state": "assumed" if level == "assume" else "open",
                "asked_at": before["asked_at"] if before else _storage.now_iso(), "answer": None}
    path = save(here.root, question)
    return {"asked": True, "level": level, "path": str(path), "question": question,
            "next_action": (f"go on with “{options[0]['answer']}”: the user sees it as assumed and can still change it"
                            if level == "assume" else
                            f"go on with everything else: {_listed(question)} waits for the answer")}


def _listed(question: Mapping[str, Any]) -> str:
    return ", ".join("the plan" if held == WHOLE else held for held in question["blocks"]) or "nothing"


def shown(question: Mapping[str, Any]) -> list[str]:
    """A question as the user reads it, answerable with its name and a letter."""
    about = ", ".join(filter(None, [question["topic"], *question["requirements"]]))
    held = f"; holds back {_listed(question)}" if question["blocks"] and question["state"] == "open" else ""
    lines = [f"{question['name']} ({about}{held})", f"  {question['question']}"]
    for letter, option in zip(LETTERS, question["options"]):
        note = "" if letter != "a" else " (assumed for now)" if question["state"] == "assumed" else " (recommended)"
        lines.append(f"    {letter}  {option['answer']}{note}" + (f" {option['changes']}" if option["changes"] else ""))
    return lines if question["options"] else [*lines, "    Answer in your own words."]


def how_to_answer(root: Path) -> str:
    return _output.shell_command(command("question", "answer", "--path", str(root))) + " NAME LETTER"


def _text(payload: dict[str, Any]) -> list[str]:
    if "decisions" in payload:
        return _decision_policy.listed(payload["decisions"])
    if "questions" not in payload:
        return [payload.get("answer") or "", payload["next_action"]] if payload.get("success") else [f"Error: {payload['error']}"]
    lines = []
    for state, title in (("open", "Waiting for you"), ("assumed", "Assumed until you say otherwise")):
        if rows := [question for question in payload["questions"] if question["state"] == state]:
            lines += [f"{title}: {len(rows)}", *(line for question in rows for line in ["", *shown(question)]), ""]
    return [*lines, "Answer with a letter or your own words in quotes:", f"  {payload['answer_with']}"] if lines else ["No question waits for you."]


def run(args: argparse.Namespace) -> int:
    try:
        if args.question_action == "policy":
            payload = {"decisions": (levels := _policy_here(args)), "about": _decision_policy.about(levels),
                       "levels": _decision_policy.LEVELS}
        elif args.question_action == "ask":
            payload = ask(args)
        else:
            root = find(args.path).root
            payload = {"questions": [question for question in load(root).values() if args.all or question["state"] != "answered"],
                       "answer_with": how_to_answer(root)}
    except (OSError, ValueError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=_text)
    return _output.print_json({"success": True, **payload}, 0, text=_text)


def add_commands(sub, invoke_command) -> None:
    parser = sub.add_parser("question", help="Ask the user without stopping, list what waits for them, answer, or say who decides what.")
    actions = parser.add_subparsers(dest="question_action", required=True)
    asked = actions.add_parser("ask", help="Save a question by the policy: only what it names waits for the answer.")
    asked.add_argument("name", help="A few words joined by hyphens, such as return-shipping.")
    asked.add_argument("--path", required=True, help="The project, unit or plan folder it is about.")
    asked.add_argument("--topic", required=True, help="What it is about, from `question policy`, such as money or interface.")
    asked.add_argument("--question", required=True)
    asked.add_argument("--option", action="append", default=[],
                       help=f"A whole statement that could stand in the brief, then '{MARK.strip()}' and what it changes. The first is your recommendation.")
    asked.add_argument("--requirement", action="append", default=[], help="A REQ-* it settles; repeat for each.")
    asked.add_argument("--blocks", action="append", default=[], help="A UNIT or UNIT/section that waits for it; repeat for each.")
    listed = actions.add_parser("list", help="What waits for the user, and what was assumed for now.")
    listed.add_argument("--path", help="The project or plan folder; needed only when the repository has several.")
    listed.add_argument("--all", action="store_true", help="Answered ones too.")
    told = actions.add_parser("answer", help="Answer one, or change what was decided for you: only what that changes is built again.")
    told.add_argument("name", help="The question's name, or a decision's DEC-* id.")
    told.add_argument("answer", nargs="+", help="A letter, or your own words.")
    told.add_argument("--path", help="The project, unit or plan folder; needed only when several have a question of that name.")
    told.set_defaults(func=invoke_command, handler=("answers", "run"))
    policy = actions.add_parser("policy", help="Say in plain words who decides what here.")
    policy.add_argument("--path", help="A folder of the repository; this one otherwise.")
    for action in (asked, policy):
        action.add_argument("--target-dir", help="The repository whose .nicodeen/config.json holds the policy, if not that of --path.")
    for action in (asked, listed, policy):
        action.set_defaults(func=invoke_command, handler=("questions", "run"))
