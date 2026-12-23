"""Hold what a document says about a project against the project.

Paths, line references, links, commands and names that an explanation, a README or an agent's instruction file gives are
looked up in the files as they are now. It proves that a reference exists, never that the sentence around it is right.
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
from typing import Any
from urllib.parse import unquote

from . import evidence as _evidence
from . import output as _output
from . import provenance as _provenance
from . import storage as _storage

SHOWN = 80
SOURCE_CHARS = 64 * 1024 * 1024
NEAR = 3  # Lines around a citation in which the name beside it must stand.
# What hosts read of an agent's instructions: Codex stops at 32 KiB in all, and Claude Code advises 200 lines a file.
READ_BYTES = 32 * 1024
READ_LINES = 200
INSTRUCTIONS = re.compile(r"(?:^|/)(?:CLAUDE(?:\.local)?|AGENTS(?:\.override)?|GEMINI)\.md$|^\.cursorrules$|^\.windsurfrules$"
                          r"|^\.cursor/rules/.+\.mdc?$|^\.github/(?:copilot-instructions\.md|instructions/.+\.md)$|^\.claude/rules/.+\.md$")
LOCAL = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md", ".claude/CLAUDE.md", ".claude/rules/**/*.md")
# History names files that are gone on purpose.
HISTORY = re.compile(r"(?:^|/)(?:CHANGELOG|CHANGES|HISTORY|NEWS|releases?|release[-_]notes)\b[^/]*$|(?:^|/)(?:adrs?|decisions|rfcs?|archive|"
                     r"changelogs?|postmortems?|node_modules|vendor)/", re.IGNORECASE)
GUIDES = re.compile(r"^(?:README|CONTRIBUTING|DEVELOPMENT|ARCHITECTURE)[^/]*\.(?:md|mdx)$|^docs?\d*/.+\.mdx?$|(?:^|/)README\.md$", re.IGNORECASE)

FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w+-]*)")
SHELLS = frozenset({"bash", "sh", "shell", "zsh", "console", "terminal", "shellsession"})
INLINE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
CITED = re.compile(r"(?<![\w/.@:-])(?P<path>(?:[\w@.()\[\]-]+/)*[\w@.\[\]-]*[\w\]]\.[A-Za-z]\w{0,9}|(?:[\w@.-]+/)*(?:Makefile|Dockerfile|justfile))"
                   r":(?P<first>\d+)(?:[-\u2013](?P<last>\d+))?(?![\w:.]*\d)")
BREAK = re.compile(rf"\. |; |\| |{CITED.pattern.replace('?P<path>', '').replace('?P<first>', '').replace('?P<last>', '')}")
FILE = re.compile(r"^(?:\.{1,2}/)?(?:[\w@.()\[\]-]+/)*[\w@.\[\]-]*[\w\]]\.[A-Za-z]\w{0,9}$")
FOLDER = re.compile(r"^(?:\.{1,2}/)?(?:[\w@.()\[\]-]+/)+$")
HOST = re.compile(r"^(?:[\w-]+\.)+(?:com|org|net|io|dev|ai|app|sh|co|me|so|page|site)(?:/|$)", re.IGNORECASE)
NAME = re.compile(r"^(?:[A-Za-z_$][\w$]*(?:\.|::|#))*(?P<name>[A-Za-z_$][\w$]*)(?P<call>\(\))?$")
# Names that can only be code, in lower or mixed case: a page may name any environment variable its reader sets.
TELLING = re.compile(r"[a-z\d][A-Z]|[a-z]_[a-z]")
MADE_UP = re.compile(r"[<>{}$*|\u2026]|\.\.\.|(?:^|/)(?:path|some|your|my|example|foo|bar|name|file)(?:[/_.-]|$)|XXX|NNN|YYYY|X\.Y"
                     r"|(?-i:(?:^|[\s/])[A-Z_]{3,}/)", re.IGNORECASE)
# Pages of the project's host that a relative link reaches from a rendered file.
HOSTED = re.compile(r"^(?:\.\./)+(?:issues|pulls?|discussions|releases|wiki|actions|security|compare|commits?|tree|blob|projects|labels|milestones)\b")
SCRIPT = re.compile(r"^(?:npm|pnpm|yarn|bun)\s+(?P<options>(?:(?:-\w|--[\w-]+)(?:[= ][^\s-]\S*)?\s+)*)(?P<run>run(?:-script)?\s+)?(?P<name>[\w:.-]+)")
OWN = frozenset("""access add audit bin build-info cache ci config create dedupe deploy dlx doctor exec explain fetch fund global help import info init
    install i link list login logout ls node outdated owner pack patch pm prune publish rebuild remove rm root self-update set setup store unlink
    uninstall unplug up update upgrade version versions view why workspace workspaces x env licenses server sbom -v""".split())
RUNNERS = re.compile(r"^(?:python(?:3(?:\.\d+)?)?|node|bash|sh|zsh|ruby|php|tsx|ts-node|deno run|uv run(?: python)?|bun)\s+"
                     r"(?:-(?![mce]\b)[\w-]+\s+)*(?P<path>[\w.@][\w./@-]*\.\w+)(?=\s|$)")
TESTS = re.compile(r"^(?:(?:python3?\s+-m|(?:uv|poetry) run(?:\s+python3?\s+-m)?|npx|bunx)\s+)?(?:pytest|vitest|jest|mocha)(?P<rest>\s.*)")
HOOKS = (("--check", re.compile(r"\b(?:run|pass\w*|ensure|make sure|green)\b.*\b(?:tests?|lint\w*|type-?check\w*|build)\b.*\b(?:before|after|when|until)\b"
                                r"|\bbefore (?:finishing|you finish|you stop|saying|you say|completing|declaring)\b.*\b(?:tests?|lint|type-?check|build)\b", re.I)),
         ("--guardrails", re.compile(r"\b(?:never|do not|don'?t|must not)\b.*(?:\bforce[- ]push|\bpush (?:directly )?to (?:main|master)\b|\brm -rf\b|"
                                     r"\bdelete files?\b|\.env\b|\bsecrets?\b|\bcredentials?\b)", re.I)))


class Project:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.files = {path.as_posix() for path in _evidence.evidence_files(root)}
        # Many people keep their own instructions out of Git, and agents read them all the same.
        self.files.update(path.relative_to(root).as_posix() for pattern in LOCAL for path in root.glob(pattern) if path.is_file())
        self.folders: set[str] = set()
        self.ends: dict[str, list[str]] = {}
        for name in sorted(self.files):
            self.ends.setdefault(name.rsplit("/", 1)[-1], []).append(name)
            while "/" in name and (name := name.rsplit("/", 1)[0]) not in self.folders:
                self.folders.add(name)
        self.gaps: list[str] = []
        self._source: str | None = None
        self._names: set[str] = set()
        self._scripts: set[str] | None = None

    def find(self, name: str, bases: list[str]) -> str | None:
        """The file or folder a document means: from its own folder, the top, or by the end of its path."""
        name = name.rstrip("/")
        for base in bases:
            path = posixpath.normpath(posixpath.join(base, name))
            if path in self.files or path in self.folders or path == ".":
                return path
        name = posixpath.normpath(name)
        if name.startswith("../"):
            return None
        ends = [path for path in self.ends.get(name.rsplit("/", 1)[-1], []) if path == name or path.endswith("/" + name)]
        return ends[0] if ends else next((path for path in sorted(self.folders) if path.endswith("/" + name)), None)

    def elsewhere(self, name: str) -> str | None:
        """Where the one file is that a stale path most likely means."""
        name = re.sub(r"^(?:\.{1,2}/)+", "", name).rstrip("/")
        same = self.ends.get(name.rsplit("/", 1)[-1], [])
        return name if name in same else same[0] if len(same) == 1 else None

    def text(self, path: str) -> str:
        return (self.root / path).read_bytes().decode("utf-8", "replace")

    def source(self) -> str:
        """Everything here but prose, as far as it can be read."""
        if self._source is None:
            texts, size = [], 0
            for path in sorted(self.files):
                if PurePosixPath(path).suffix.lower() in (".md", ".mdx", ".rst", ".lock"):
                    continue
                texts.append(_evidence.optional_text(self.root / path))
                if (size := size + len(texts[-1])) > SOURCE_CHARS:
                    self.gaps.append("The project is too large to look up names and generated files.")
                    texts = []
                    break
            self._source = "\n".join(texts)
            self._names = set(re.findall(r"[A-Za-z_$][\w$]*", self._source))
        return self._source

    def knows(self, name: str) -> bool:
        return not self.source() or name in self._names

    def makes(self, name: str) -> bool:
        """Whether the code names this file or folder itself, so it may only exist while the program runs."""
        last = name.rstrip("/").rsplit("/", 1)[-1]
        source = self.source()
        return not source or last in source and bool(re.search(rf"(?<![\w-]){re.escape(last)}(?![\w-])", source))

    def has_script(self, name: str) -> bool:
        if self._scripts is None:
            self._scripts = set()
            for path in self.ends.get("package.json", []):
                try:
                    found = json.loads(self.text(path)).get("scripts")
                except (OSError, ValueError, AttributeError, RecursionError):
                    continue
                self._scripts.update(found if isinstance(found, dict) else ())
        return name in self._scripts

    def has_target(self, tool: str, name: str) -> bool:
        pattern = rf"^@?(?:[\w./%-]+\s+)*{re.escape(name)}(?:\s+[\w./%$()-]+)*(?:\s+[^:\n]*)?:(?!=)"
        return any(re.search(pattern, self.text(path), re.MULTILINE) for path in self.files
                   if re.fullmatch(r"(?:GNU)?[Mm]akefile|.*\.mk" if tool == "make" else r"\.?[Jj]ustfile|.*\.just", path.rsplit("/", 1)[-1]))


@dataclass
class Report:
    page: str
    checked: Counter[str] = field(default_factory=Counter)
    findings: list[dict[str, Any]] = field(default_factory=list)

    def add(self, kind: str, line: int, text: str, hint: str | None = None, path: str | None = None) -> None:
        """One finding; `path` names a file that Git may ignore, which then explains why it is not here."""
        row = {"kind": kind, "page": self.page, "line": line, "text": text[:200], "path": path} | ({"hint": hint} if hint else {})
        if row not in self.findings:
            self.findings.append(row)


def _slug(heading: str) -> str:
    text = re.sub(r"[`*_~]|\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", text))


def _anchors(text: str) -> set[str]:
    found: Counter[str] = Counter()
    names = set(re.findall(r"""(?:id|name)=["']([^"']+)["']""", text))
    for match in re.finditer(r"^#{1,6}\s+(.+?)\s*#*\s*$", text, re.MULTILINE):
        slug = _slug(match[1])
        names.add(f"{slug}-{found[slug]}" if found[slug] else slug)
        found[slug] += 1
    return names


def _link(report: Report, project: Project, text: str, target: str, number: int, bases: list[str]) -> None:
    if re.match(r"[a-z][\w+.-]*:|//|/|\{", target, re.IGNORECASE) or MADE_UP.search(target) or HOSTED.match(target):
        return
    path, _, anchor = unquote(target).partition("#")
    if cited := re.fullmatch(r"(.+?):(\d+)(?:-(\d+))?", path):
        _cite(report, project, cited[1], int(cited[2]), int(cited[3] or cited[2]), number, "", bases)
        return
    report.checked["links"] += 1
    if path:
        # A link is followed from the page, so a match elsewhere does not help the reader.
        place = posixpath.normpath(posixpath.join(bases[0], path.split("?", 1)[0]))
        if not {place, place + ".md", place + ".mdx"} & {*project.files, *project.folders, "."}:
            report.add("broken-link", number, target, project.elsewhere(path), place)
            return
        page = project.text(place) if place in project.files and place.endswith((".md", ".mdx")) else None
    else:
        page = text
    if anchor and page is not None and not re.fullmatch(r"L\d+(?:-L?\d+)?", anchor) and anchor.lower() not in _anchors(page):
        report.add("broken-link", number, target, "no such heading")


def _cite(report: Report, project: Project, path: str, first: int, last: int, number: int, beside: str, bases: list[str]) -> None:
    report.checked["line references"] += 1
    shown = f"{path}:{first}" + (f"-{last}" if last != first else "")
    if (found := project.find(path, bases)) is None or found not in project.files:
        report.add("no-such-file", number, shown, project.elsewhere(path), path)
        return
    lines = project.text(found).splitlines()
    if not 1 <= first <= last <= len(lines):
        report.add("no-such-line", number, shown, f"{found} has {len(lines)} lines")
        return
    if not any(line.strip() for line in lines[first - 1:last]):
        report.add("empty-line", number, shown)
        return
    # A name quoted right beside the reference should stand at that place.
    names = {match["name"]: bool(TELLING.search(quoted) or match["call"]) for quoted in INLINE.findall(beside) if (match := NAME.match(quoted))}
    window = "\n".join(lines[max(0, first - 1 - NEAR):last + NEAR])
    if any(re.search(rf"\b{re.escape(name)}\b", window) for name in names):
        return
    for name in (name for name, telling in names.items() if telling):
        if places := [str(at) for at, line in enumerate(lines, 1) if re.search(rf"\b{re.escape(name)}\b", line)]:
            report.add("moved-line", number, f"{shown} beside `{name}`", f"it is at line {', '.join(places[:4])}")
            return


def _command(report: Report, project: Project, command: str, number: int, bases: list[str]) -> None:
    command = re.sub(r"^\s*(?:\$|>|#)\s+", "", command).strip()
    for part in re.split(r"\s*(?:&&|\|\||;|\|)\s*", command):
        part = re.sub(r"^(?:\w+=\S+\s+|sudo\s+|time\s+)+", "", part)
        if MADE_UP.search(part.split(" -- ", 1)[0]):
            continue
        if moved := re.match(r"cd\s+([\w./@-]+)$", part):
            if place := project.find(moved[1], bases):
                bases.insert(0, place)
        elif match := SCRIPT.match(part):
            name, tool = match["name"], part.split()[0]
            needs = bool(match["run"]) or (name in ("test", "start") if tool == "npm" else tool != "bun" and name not in OWN and name != "test")
            if needs and any(posixpath.join(base, "package.json") in project.files for base in bases):
                report.checked["commands"] += 1
                if not project.has_script(name) and not FILE.match(name) and not (tool == "yarn" and not match["run"]):
                    report.add("no-such-command", number, part, f"no package.json has a script {name}")
        elif match := re.match(r"(make|just)\s+(?:-\S+\s+)*([\w./-]+)$", part):
            report.checked["commands"] += 1
            if not project.has_target(match[1], match[2]):
                report.add("no-such-command", number, part, f"no {match[1]}file here has {match[2]}")
        elif match := RUNNERS.match(part) or re.match(r"(?P<path>\./[\w./@-]+)", part):
            report.checked["commands"] += 1
            if project.find(match["path"], bases) is None:
                report.add("no-such-command", number, part, project.elsewhere(match["path"]), match["path"])
        elif match := TESTS.match(part):
            words = match["rest"].split()
            for path in (word.split("::")[0] for before, word in zip(["", *words], words) if not re.match(r"--[\w-]+$|-[ckmopt]$", before)):
                if FILE.match(path) or FOLDER.match(path):
                    report.checked["commands"] += 1
                    if project.find(path, bases) is None:
                        report.add("no-such-command", number, part, project.elsewhere(path), path)


def _quoted(report: Report, project: Project, quoted: str, number: int, bases: list[str], own: set[str]) -> None:
    quoted = quoted.strip()
    if MADE_UP.search(quoted) or HOST.match(quoted) or quoted.startswith(("~", "/", "-", "@", "http")):
        return
    if re.match(r"(?:npm|pnpm|yarn|bunx?|make|just|python3?|node|bash|sh|(?:uv|poetry) run|npx|pytest|vitest|jest|mocha)\s|\./", quoted):
        _command(report, project, quoted, number, bases)
    elif CITED.fullmatch(quoted):
        return  # Read from the line as a whole.
    elif FOLDER.match(quoted) or (FILE.match(quoted) and ("/" in quoted or PurePosixPath(quoted).suffix.lower() in _known(project))):
        report.checked["paths"] += 1
        if project.find(quoted, bases) is None and not project.makes(quoted):
            report.add("no-such-file", number, quoted, project.elsewhere(quoted), quoted)
    elif (match := NAME.match(quoted)) and (TELLING.search(quoted) or match["call"]) and "." not in quoted.rsplit("/", 1)[-1][1:]:
        report.checked["names"] += 1
        if not project.knows(match["name"]) and quoted not in own:
            report.add("no-such-name", number, quoted)


def _known(project: Project) -> set[str]:
    return {PurePosixPath(name).suffix.lower() for name in project.ends}


def _units(text: str) -> Iterator[tuple[int, str, str]]:
    """Each line with its number and the language of the code block it is in; `` outside one."""
    fence = language = ""
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if fence:
            if match and match[1].startswith(fence) and not match[2]:
                fence = ""
            else:
                yield number, line, language or "text"
        elif match:
            fence, language = match[1], match[2].lower()
        else:
            yield number, line, ""


def check_page(project: Project, page: str, text: str) -> Report:
    report = Report(page)
    text = re.sub(r"<!--.*?-->", lambda match: "\n" * match[0].count("\n"), text, flags=re.DOTALL)
    folder = posixpath.dirname(page) if page in project.files else ""
    bases, shell = [folder, ""], [folder, ""]
    own = {quoted for quoted in INLINE.findall(text) if re.search(rf"^\s*#+.*{re.escape(quoted)}", text, re.MULTILINE)}
    previous = ""
    for number, line, language in _units(text):
        if language and not previous:
            shell = [folder, ""]
        previous = language
        if language in SHELLS:
            _command(report, project, line, number, shell)
        elif not language:
            for target in LINK.findall(line):
                _link(report, project, text, target, number, bases)
            plain = LINK.sub(lambda match: match[0].partition("](")[0], line)
            before = 0
            for match in CITED.finditer(plain):
                if not HOST.match(match["path"]) and not MADE_UP.search(match["path"]):
                    start = max(before, *(plain.rfind(mark, 0, match.start()) for mark in (". ", "; ", "| ")))
                    after = min((at.start() for at in BREAK.finditer(plain, match.end())), default=len(plain))
                    _cite(report, project, match["path"], int(match["first"]), int(match["last"] or match["first"]), number, plain[start:after], bases)
                before = match.end()
            for quoted in INLINE.findall(plain):
                _quoted(report, project, quoted, number, bases, own)
    return report


def _instructions(project: Project, page: str, text: str, report: Report) -> dict[str, Any]:
    """What an agent's instruction file costs, which rules a hook could hold, and imports that lead nowhere."""
    lines = text.splitlines()
    for number, line, language in _units(text):
        for name in re.findall(r"(?:^|\s)@((?:\.{0,2}/|~/)?[\w./-]+\.\w+)", re.sub(r"`[^`]*`", "", line)) if not language else ():
            if name.startswith("~"):
                continue
            report.checked["imports"] += 1
            if posixpath.normpath(posixpath.join(posixpath.dirname(page), name)) not in project.files:
                report.add("broken-import", number, "@" + name, project.elsewhere(name))
    hooks = [{"line": number, "text": line.strip()[:200], "option": option} for number, line, language in _units(text) if not language
             for option, pattern in HOOKS if pattern.search(line)]
    return {"page": page, "lines": len(lines), "bytes": len(text.encode()), "long": len(lines) > READ_LINES, "could_be_hooks": hooks}


def _twice(texts: dict[str, str]) -> list[dict[str, Any]]:
    """Rules that stand in more than one instruction file, where one can go stale without the other."""
    seen: dict[str, tuple[str, int]] = {}
    found = []
    for page, text in texts.items():
        for number, line, language in _units(text):
            said = " ".join(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", line).split()).lower()
            if language or len(said) < 40 or said.startswith(("#", "|")):
                continue
            if (first := seen.setdefault(said, (page, number)))[0] != page:
                found.append({"page": page, "line": number, "text": said[:200], "also": f"{first[0]}:{first[1]}"})
    return found


def _ignored(root: Path, names: list[str]) -> set[str]:
    """Paths the project ignores, which only exist after a build or on one machine."""
    if not names or _provenance.git(root, "rev-parse", "--git-dir", check=False) is None:
        return set()
    out = _provenance.git_bytes(root, "check-ignore", "-z", "--stdin", "--no-index", data="\0".join(names).encode(), check=False)
    return set((out or b"").decode("utf-8", "replace").split("\0"))


def check(root: Path, pages: list[Path]) -> dict[str, Any]:
    project = Project(root)
    if not pages:
        named = [root / name for name in sorted(project.files) if (INSTRUCTIONS.search(name) or GUIDES.search(name)) and not HISTORY.search(name)]
        # One file under two names, such as CLAUDE.md linked to AGENTS.md, is read once.
        pages = sorted({path.resolve(): path for path in sorted(named, key=lambda path: not path.is_symlink())}.values())
    texts: dict[str, str] = {}
    for path in pages:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        texts[path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)] = text
    checked: Counter[str] = Counter()
    findings: list[dict[str, Any]] = []
    instructions = []
    for page, text in texts.items():
        report = check_page(project, page, text)
        if INSTRUCTIONS.search(page):
            instructions.append(_instructions(project, page, text, report))
        checked.update(report.checked)
        findings += report.findings
    gone = _ignored(root, sorted({item["path"] for item in findings if item["path"]}))
    findings = [item for item in findings if item.pop("path") not in gone]
    always = sum(item["bytes"] for item in instructions if re.fullmatch(r"AGENTS(?:\.override)?\.md", item["page"]))
    return {"success": True, "pages": list(texts), "checked": dict(checked), "findings": findings[:SHOWN], "more": max(0, len(findings) - SHOWN),
            "instructions": instructions, "said_twice": _twice({page: texts[page] for page in texts if INSTRUCTIONS.search(page)})[:20],
            "too_much_for_codex": always > READ_BYTES, "gaps": project.gaps}


def _text(report: dict[str, Any]) -> list[str]:
    if not report["success"]:
        return [report["error"]]
    checked = ", ".join(_output.plural(count, what.removesuffix("s")) for what, count in report["checked"].items()) or "nothing"
    lines = [f"{_output.plural(len(report['pages']), 'page')}, looked up {checked}."]
    page = None
    for item in (item for item in report["findings"] if item["kind"] != "no-such-name"):
        if item["page"] != page:
            page = item["page"]
            lines += ["", page]
        lines.append(f"  {item['line']}: [{item['kind']}] {item['text']}" + (f" ({item['hint']})" if item.get("hint") else ""))
    if page is None:
        lines.append("Every path, link, line and command leads somewhere.")
    if names := [item for item in report["findings"] if item["kind"] == "no-such-name"]:
        lines += ["", "Names the code never uses, which is fine when they belong to another program",
                  *(f"  {item['page']}:{item['line']}: {item['text']}" for item in names)]
    lines += [f"{report['more']} more not shown."] if report["more"] else []
    for item in report["instructions"]:
        lines += ["", f"{item['page']}: {item['lines']} lines" + (f", over the {READ_LINES} that agents follow well" if item["long"] else ""),
                  *(f"  {rule['line']}: a hook can hold this ({rule['option']}): {rule['text']}" for rule in item["could_be_hooks"])]
    lines += [f"  {item['page']}:{item['line']} repeats {item['also']}" for item in report["said_twice"]]
    return lines


def run(args: argparse.Namespace) -> int:
    try:
        root = _storage.listed(_storage.resolve_path(args.target_dir))
        pages = [_storage.resolve_path(name) for name in args.files]
        report = check(root, pages)
    except (OSError, ValueError) as exc:
        return _output.print_json({"success": False, "error": str(exc)}, 1, text=_text)
    return _output.print_json(report, text=_text)
