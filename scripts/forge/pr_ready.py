"""Check a branch and its pull request text before a reviewer sees them.

Everything here reads the local repository: the project's own rules at the base, what the change holds, and whether the text
says what the change does. The person decides, writes what only they can say, and sends it.
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
import re
from typing import Any

from . import finish_check as _finish_check
from . import integrity as _integrity
from . import leftovers as _leftovers
from . import markdown as _markdown
from . import mutation as _mutation
from . import output as _output
from . import provenance as _provenance

LONG_TEXT = 3000
LARGE = 400  # Changed lines of code beyond which reviewers miss more and wait longer.
MAX_RULES = 40
RULE_FILE = re.compile(r"^(?:(?:\.github|docs|\.gitlab)/)?(?:contributing|ai[-_ ]?(?:policy|usage|guidelines)|review|agents|claude|"
                       r"code[-_]?review|pull[-_]?requests?|developing|development)(?:\.(?:md|rst|txt|adoc|markdown))?$", re.IGNORECASE)
TEMPLATE = re.compile(r"^(?:(?:\.github|docs)/)?pull_request_template(?:\.(?:md|txt)|/[^/]+\.md)$", re.IGNORECASE)
DUTY = re.compile(r"\b(?:must|should|shall|requires?|required|never|do not|don'?t|please|always|need(?:s)? to|only|expect(?:ed)?|we ask|"
                  r"not (?:allowed|accepted|permitted)|forbidden|prohibited|will be closed|starts? with|ends? with|at (?:most|least)|before opening)\b",
                  re.IGNORECASE)
TOPICS = {
    "ai": re.compile(r"\b(?:AI|LLMs?|(?i:artificial intelligence|(?:coding|autonomous|AI) agents?|copilot|chatgpt|claude|codex|generative|"
                     r"(?:machine|auto|AI)[- ]generated|disclos\w+))\b"),
    "changelog": re.compile(r"\b(?:change ?logs?|changesets?|news ?fragments?|release notes?|towncrier|CHANGES)\b", re.IGNORECASE),
    "issue": re.compile(r"\b(?:issues?|tickets?|discuss(?:ion|ed)?|proposal|RFC)\b", re.IGNORECASE),
    "sign-off": re.compile(r"\b(?:sign(?:ed)?[- ]?off|DCO|CLA|contributor license)\b", re.IGNORECASE),
    "commits": re.compile(r"\b(?:commits?|squash|rebase|conventional|title|branch(?:es)?)\b", re.IGNORECASE),
    "tests": re.compile(r"\b(?:tests?|coverage|lint(?:er|ing)?|format(?:ter|ting)?|type[- ]?check|CI)\b", re.IGNORECASE),
    "scope": re.compile(r"\b(?:pull requests?|PRs?|patch(?:es)?|changes?|descriptions?|screenshots?|docs?|documentation|small|focused|"
                        r"one thing|unrelated)\b", re.IGNORECASE),
}
CLAIM = re.compile(r"\b(?:(?:all )?(?:the )?(?:unit |existing |new |integration )?(?:tests?|checks|CI|suite) (?:all )?(?:are |is )?(?:now )?"
                   r"(?:pass(?:es|ed|ing)?|green)|tested (?:locally|manually|on|with|against|in)|(?:manually |locally )?verified|"
                   r"no (?:breaking|behaviou?r(?:al)?|functional) changes?|backwards?[- ]compatible|fully (?:tested|covered)|"
                   r"production[- ]ready|100% (?:test )?coverage|no regressions?)\b", re.IGNORECASE)
TESTS_PASS = re.compile(r"\b(?:tests?|checks|CI|suite)\b.*\b(?:pass|green)", re.IGNORECASE)
VAGUE = re.compile(r"\b(?:comprehensive(?:ly)?|robust(?:ness)?|seamless(?:ly)?|enhanc(?:e|es|ed|ing) (?:the )?(?:overall |user )?(?:experience|"
                   r"quality|maintainability|performance|readability)|improv(?:e|es|ed|ing) (?:the )?(?:overall |code )?(?:quality|"
                   r"maintainability|readability|robustness)|various (?:improvements|fixes)|best practices|leverag(?:e|es|ing)|"
                   r"streamlin(?:e|es|ed|ing)|cutting[- ]edge|state[- ]of[- ]the[- ]art|and more)\b", re.IGNORECASE)
SIGNATURE = re.compile(r"^\s*(?:signed-off-by|co-authored-by):.*|generated (?:with|by) .*(?:claude|codex|copilot|cursor|chatgpt|gemini)",
                       re.IGNORECASE)
QUOTED = re.compile(r"`([^`\n]{2,200})`")
PATH = re.compile(r"^(?:[\w@.-]+/)*[\w@.-]+\.[A-Za-z]\w{0,9}$")
IDENTIFIER = re.compile(r"^[A-Za-z_$][\w$]*(?:(?:\.|::)[A-Za-z_$][\w$]*)*(?:\(\))?$")
ISSUE = re.compile(r"(?<![\w/])#\d+\b|\b[A-Z][A-Z0-9]+-\d+\b|/issues/\d+")
# What a reviewer should hear about even when the text is short.
NOTABLE = (("database migration", re.compile(r"(?:^|/)migrations?/|(?:^|/)schema\.(?:sql|prisma|rb)$"), r"migrat|schema|database|table|column"),
           ("CI workflow", re.compile(r"^\.github/workflows/|^\.gitlab-ci|^\.circleci/|(?:^|/)Jenkinsfile$"), r"\bCI\b|workflow|pipeline|action"),
           ("container or deployment file", re.compile(r"(?:^|/)(?:Dockerfile|docker-compose[^/]*|[^/]+\.tf|vercel\.json|fly\.toml|netlify\.toml)$"),
            r"docker|deploy|container|terraform|infra"),
           ("licence", re.compile(r"(?:^|/)LICEN[CS]E[^/]*$"), r"licen[cs]e"))


def kind(path: str) -> str:
    """What a changed file is to the person who reads the change."""
    suffix = PurePosixPath(path).suffix.lower()
    return ("generated" if _leftovers.GENERATED.search(path) else "tests" if _markdown.is_test_path(path)
            else "code" if suffix in _leftovers.HASH or suffix in _leftovers.SLASH else "docs" if suffix in _finish_check.DOCS else "other")


def add_command(actions, invoke_command) -> None:
    command = actions.add_parser("ready", help="Check this branch and its pull request text before a reviewer sees them.")
    command.add_argument("--target-dir", default=".")
    command.add_argument("--base", help="The branch it goes into. Defaults to the remote's default branch.")
    command.add_argument("--body-file", help="The pull request text, in Markdown.")
    command.add_argument("--title", default="")
    command.add_argument("--since", help="The commit reviewers saw: also check what changed after it.")
    command.set_defaults(func=invoke_command, handler=("pr_ready", "run"))


def _git(root: Path, *args: str) -> str:
    return _provenance.git(root, *args, check=False) or ""


def _names(root: Path, revision: str) -> list[str]:
    return [name for name in _git(root, "ls-tree", "-rz", "--name-only", revision).split("\0") if name]


def _sentences(text: str) -> Iterator[tuple[int, str]]:
    """A Markdown page's sentences with the line each starts on; wrapped lines are joined and code blocks left out."""
    unit: list[tuple[int, str]] = []
    fenced = False
    for number, line in enumerate([*text.splitlines(), ""], 1):
        fence = line.lstrip().startswith(("```", "~~~"))
        fenced ^= fence
        if unit and (fence or fenced or not line.strip() or re.match(r"\s*(?:[-*+]|\d+[.)]|#+|\|)\s", line)):
            joined = " ".join(part for _, part in unit)
            starts = [0, *(match.end() for match in re.finditer(r"[.!?:](?:\*\*|\)|`)?\s+(?=[A-Z`*\[(])", joined))]
            for at, end in zip(starts, [*starts[1:], len(joined)], strict=True):
                behind = 0
                for place, part in unit:
                    behind += len(part) + 1
                    if at < behind:
                        yield place, joined[at:end].strip()
                        break
            unit = []
        if line.strip() and not fence and not fenced:
            unit.append((number, re.sub(r"^\s*(?:[-*+>]|\d+[.)]|#+)\s+", "", line).strip()))


def rules(root: Path, base: str) -> dict[str, Any]:
    """What the project asks of a pull request, quoted with its place, and its template."""
    names = _names(root, base)
    found: list[dict[str, Any]] = []
    for name in (name for name in names if RULE_FILE.match(name)):
        for number, text in _sentences(_git(root, "show", f"{base}:{name}")):
            topic = next((topic for topic, words in TOPICS.items() if words.search(text)), None)
            # A rule about AI often says what happens without a word like "must".
            if topic and len(text) > 12 and (DUTY.search(text) or topic == "ai" and re.search(r"\b(?:policy|disclos|welcome)", text, re.IGNORECASE)):
                found.append({"path": name, "line": number, "about": topic, "text": text[:300]})
    order = list(TOPICS)
    found.sort(key=lambda rule: order.index(rule["about"]))
    templates = [name for name in names if TEMPLATE.match(name)]
    return {"files": [name for name in names if RULE_FILE.match(name)], "rules": found[:MAX_RULES], "more": max(0, len(found) - MAX_RULES),
            "templates": templates, "code_owners": next((name for name in names if name.rsplit("/", 1)[-1] == "CODEOWNERS"), None)}


def _headings(text: str) -> list[str]:
    return [match[1].strip().lower() for match in re.finditer(r"^#{1,6}\s+(.+?)\s*#*$", re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL), re.MULTILINE)]


def _problem(kind: str, text: str, fix: str, where: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "text": " ".join(text.split())[:300], "fix": fix} | ({"where": where} if where else {})


def _text_problems(root: Path, body: str, title: str, files: list[_leftovers.Changed], present: dict[str, bytes], base: str,
                   about: dict[str, Any], packages: list[str], proof: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Where the text and the change disagree."""
    found = []
    said = f"{title}\n{body}"
    changed = {file.path for file in files}
    old = set(_names(root, base))
    source = "\n".join(line for file in files for line in (file.path, *file.removed, *(file.line(number) for number in file.added)))
    everything: str | None = None
    for quoted in dict.fromkeys(QUOTED.findall(body)):
        name = quoted.strip().removeprefix("./").split(":", 1)[0]
        if PATH.match(name) and ("/" in name or name in present or name in old):
            ends = [path for path in {*present, *old} if path == name or path.endswith("/" + name)]
            if not ends:
                found.append(_problem("no-such-file", f"The text names `{name}`, which is not in the project.", "Correct or drop it."))
            elif not changed & set(ends):
                found.append(_problem("untouched-file", f"The text names `{name}`, which this change does not touch.",
                                      "Drop it, unless it explains something."))
        elif IDENTIFIER.match(quoted) and re.search(r"[a-z][A-Z]|_|\(\)|\.", quoted):
            word = re.split(r"\.|::", quoted.removesuffix("()"))[-1]
            if not re.search(rf"\b{re.escape(word)}\b", source):
                if everything is None:
                    everything = "\n".join(data.decode("utf-8", "replace") for data in present.values() if b"\0" not in data[:8000])
                if word not in everything:
                    found.append(_problem("no-such-name", f"The text names `{quoted}`, which is nowhere in the project.", "Correct or drop it."))
    for package in packages:
        if not re.search(rf"(?<![\w-]){re.escape(package)}(?![\w-])", said):
            found.append(_problem("unsaid", f"The change adds the dependency {package}, and the text doesn't say so.", "Say what it is for."))
    for what, pattern, words in NOTABLE:
        touched = sorted(path for path in changed if pattern.search(path))
        if touched and not re.search(words, said, re.IGNORECASE):
            found.append(_problem("unsaid", f"The change touches a {what}, and the text doesn't say so.", "Say what changes there.", touched[0]))
    gone = sorted(file.path for file in files if file.status == "D" and file.code)
    if gone and not re.search(r"\b(?:remov|delet|drop|replac|mov|merg|clean)", said, re.IGNORECASE):
        found.append(_problem("unsaid", f"The change deletes {len(gone)} file{'s' * (len(gone) > 1)}, and the text doesn't say so.", "Say why.", gone[0]))
    for number, line in enumerate(body.splitlines(), 1):
        where = f"text line {number}"
        if (claim := CLAIM.search(line)) and not (proof and TESTS_PASS.search(line)):
            found.append(_problem("claim", f"\u201c{line.strip()[:200]}\u201d", "Name the command and its result, or drop the claim.", where))
        if VAGUE.search(line):
            found.append(_problem("vague", f"\u201c{line.strip()[:200]}\u201d", "Say what changes for whom, or drop it.", where))
        if SIGNATURE.search(line):
            found.append(_problem("signature", line, "Only the person may sign; keep it if the project's rules and the person want it.", where))
        if re.match(r"\s*[-*]\s+\[[xX]\]", line):
            found.append(_problem("ticked-box", line, "Tick it only once the person confirms it is true.", where))
    if len(body) > LONG_TEXT:
        found.append(_problem("long", f"The text has {len(body):,} characters.", "Lead with why and what to check; cut what the diff shows."))
    if about["templates"]:
        wanted = [heading for heading in _headings(_git(root, "show", f"{base}:{about['templates'][0]}")) if heading]
        missing = [heading for heading in wanted if heading not in _headings(body)]
        if missing and len(about["templates"]) == 1:
            found.append(_problem("template", f"Missing from the project's template: {', '.join(missing)}.", "Add these headings.", about["templates"][0]))
    elif not body.strip():
        found.append(_problem("no-text", "The text is empty.", "Say why the change exists and how it was checked."))
    if any(rule["about"] == "issue" for rule in about["rules"]) and not ISSUE.search(said):
        rule = next(rule for rule in about["rules"] if rule["about"] == "issue")
        found.append(_problem("no-issue", f"No issue is linked, and the project says: {rule['text']}", "Link it, or ask whether one is needed.",
                              f"{rule['path']}:{rule['line']}"))
    return found


def _branch_problems(root: Path, base: str, tip: str, files: list[_leftovers.Changed], about: dict[str, Any]) -> list[dict[str, Any]]:
    found = []
    merged = _integrity._git(root, "merge-tree", "--write-tree", "--name-only", "--no-messages", tip, "HEAD")
    if merged.returncode == 1 and (names := merged.stdout.decode("utf-8", "replace").splitlines()[1:]):
        found.append(_problem("conflict", f"It conflicts with the base in {', '.join(names[:5])}.", "Merge the base in and settle it."))
    if dirty := [line[3:] for line in _git(root, "status", "--porcelain").splitlines()]:
        found.append(_problem("uncommitted", f"{len(dirty)} uncommitted file{'s' * (len(dirty) > 1)}: {', '.join(dirty[:5])}.", "Commit them, or leave them out on purpose."))
    diff = _git(root, "-c", "core.quotePath=false", "diff", "--unified=1", "--find-renames", "--src-prefix=a/", "--dst-prefix=b/", base, "HEAD", "--")
    found += [_problem("weaker-tests", f"{flag['kind']}: {flag['text']}", "Undo it, or tell reviewers why.", f"{flag['path']}:{flag['line']}")
              for flag in _integrity.weakened(diff)]
    paths = [file.path for file in files]
    if any(file.code and not file.test and file.added for file in files) and not any(map(_markdown.is_test_path, paths)):
        found.append(_problem("no-tests", "Code changes without a test.", "Add one that fails without the change, or say why none is needed."))
    if (rule := next((rule for rule in about["rules"] if rule["about"] == "changelog"), None)) and not any(
            TOPICS["changelog"].search(re.sub(r"[-_./]", " ", path)) or ".changeset/" in path for path in paths):
        found.append(_problem("no-changelog", f"No changelog entry, and the project says: {rule['text']}", "Add one if this change needs it.",
                              f"{rule['path']}:{rule['line']}"))
    if rule := next((rule for rule in about["rules"] if rule["about"] == "sign-off" and re.search(r"sign(?:ed)?[- ]?off|DCO", rule["text"], re.I)), None):
        unsigned = [line for line in _git(root, "log", "--format=%h %(trailers:key=Signed-off-by,valueonly,separator=%x2C)", f"{base}..HEAD").splitlines()
                    if " " not in line.strip()]
        if unsigned:
            found.append(_problem("no-sign-off", f"{len(unsigned)} commit{'s' * (len(unsigned) > 1)} without a sign-off: {', '.join(unsigned[:5])}",
                                  "The person signs off, never an agent.", f"{rule['path']}:{rule['line']}"))
    return found


def _since(root: Path, seen: str, base: str) -> list[dict[str, Any]]:
    """What a round of fixes must not do: rewrite what reviewers saw, or drop what the change had added."""
    if (commit := _provenance.commit_id(root, seen)) is None:
        raise ValueError(f"{seen} names no commit here.")
    if not _provenance.is_ancestor(root, commit, "HEAD"):
        return [_problem("rewritten", f"The history no longer holds {seen[:12]}, which reviewers saw.", "Add commits instead of rewriting them.")]
    added = {name for name in _git(root, "diff", "-z", "--name-only", "--diff-filter=A", base, commit).split("\0") if name}
    now = set(_names(root, "HEAD"))
    lost = sorted(added - now) + sorted(name for name in added & now if not _git(root, "show", f"HEAD:{name}").strip()
                                        and _git(root, "show", f"{commit}:{name}").strip())
    return [_problem("lost", f"{name} was part of the change when reviewers saw it, and is gone or empty now.",
                     "Restore it, unless a reviewer asked for that.", name) for name in lost]


def check(root: Path, base: str | None, body: str | None, title: str, since: str | None) -> dict[str, Any]:
    start = _leftovers.base_commit(root, base)
    into = base or _mutation._first_ref(root, _provenance.DEFAULT_REFS)
    tip = into and _provenance.commit_id(root, into) or start
    files, present, gaps = _leftovers.changed_files(root, start, "HEAD")
    if not files:
        raise ValueError("Nothing is committed here that the base does not have.")
    leads = _leftovers.judge(files, present)
    packages = [lead.text for lead in leads if lead.kind == "dependency"]
    about = rules(root, tip)
    proof = _finish_check.proof(root)
    problems = _branch_problems(root, start, tip, files, about) + (_since(root, since, start) if since else [])
    if body is not None:
        problems += _text_problems(root, body, title, files, present, start, about, packages, proof)
    sizes: Counter[str] = Counter()
    for file in files:
        sizes[kind(file.path)] += len(file.added) + len(file.removed)
    if sizes["code"] > LARGE:
        problems.append(_problem("large", f"{sizes['code']:,} changed lines of code.", "Split it into steps that each work, or say where to look first."))
    return {"success": True, "base": start, "head": _provenance.commit_id(root, "HEAD"), "files": len(files), "lines": dict(sizes),
            "problems": problems, "leftovers": [lead.as_dict() for lead in leads if lead.kind != "dependency"][:40], "dependencies": packages,
            "rules": about, "checked": proof, "gaps": gaps[:5]}


def _text(report: dict[str, Any]) -> list[str]:
    if not report["success"]:
        return [report["error"]]
    lines = [f"{report['files']} files, " + ", ".join(f"{count:,} lines of {kind}" for kind, count in report["lines"].items()),
             f"Finish check: {' and '.join(report['checked']['commands'])} passed at {report['checked']['passed']} on these files."
             if report["checked"] else "No check is on record for these files."]
    if report["problems"]:
        lines += ["", "To settle", *(f"  [{item['kind']}] {item.get('where', '')}{': ' if item.get('where') else ''}{item['text']} {item['fix']}"
                                     for item in report["problems"])]
    if report["leftovers"]:
        lines += ["", "Left behind", *(f"  [{item['kind']}] {item['path']}{':' + str(item['line']) if item['line'] else ''} {item['text']}"
                                       for item in report["leftovers"])]
    if report["rules"]["rules"]:
        lines += ["", "What the project asks", *(f"  {rule['path']}:{rule['line']} ({rule['about']}) {rule['text']}" for rule in report["rules"]["rules"])]
    return lines


def run(args: argparse.Namespace) -> int:
    try:
        root = _provenance.repo_root(Path(args.target_dir).resolve())
        body = Path(args.body_file).read_text(encoding="utf-8-sig") if args.body_file else None
        report = check(root, args.base, body, args.title, args.since)
    except (OSError, ValueError, _integrity.IntegrityError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=_text)
    return _output.print_json(report, text=_text)
