"""What a file says it is for: the first sentence of its docstring or of the comment above its code."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import PurePosixPath
import re

from ..changes import leftovers as _leftovers
from ..core import markdown as _markdown
from ..pull_requests import merge_loss as _merge_loss
from .request_words import stems
from .test_finder import said as words

TOP = 80  # Lines in which a file has said what it is for, or never will.
SENTENCE = 160
DOCSTRING = re.compile(r'\s*[rRuU]?("""|\'\'\'|")(.*?)(?:\1|\Z)', re.DOTALL)
# What stands before the code: other files that it needs, the package that it belongs to, and settings.
BEFORE = re.compile(r"\s*(?:$|[)\]}*]|<\?php|<script|(?:import|from|package|namespace|using|use|pub use|mod|pub mod|extern|require\w*|include\w*|@?import_?\w*|#\w+|export \* from"
                    r"|declare|module|(?:const|var|let) .*\brequire\()\b|[\"']use \w+[\"']|#!?\[)")
# Marks around the words, and lines that only a documentation tool reads.
LINKED = re.compile(r"\{@\w+ (?:[^\s}]*[ \t]+)?@?([^}]*)\}")
HEADING = re.compile(r"^(?:[ \t]*=+[ \t][^\n]*|[^\n]+\n[ \t]*(?:={3,}|-{3,})[ \t]*)$", re.MULTILINE)
MARKUP = re.compile(r"</?\w[^>]*>|^[ \t]*@(?:file(?:overview)?|module|packageDocumentation|description|brief)\b[ \t]*|[*_`]{2,}|^[ \t]*[@:]\w[^\n]*$|^[ \t]*=+[ \t]|(?<!\S)\\(?=[A-Z])",
                    re.MULTILINE)
# Whose the file is, not what it is for.
LEGAL = re.compile(_leftovers.LEGAL.pattern + r"|\bdistributed under\b|\bsee (?:the )?licen[cs]e\b|^\s*(?:created|written|maintained) by\b", re.IGNORECASE)
CODE = re.compile(r"[;{]\s*$|^\s*(?:import|export|const|let|var|interface|return|using|require)\s|^\s*(?:MARK:|#region\b|See\s)")  # Code that somebody switched off, headings, and pointers elsewhere.
SETTING = re.compile(r"\s*#\s*pragma (?:warning|clang|GCC)\b")  # A comment above such a line gives the reason for it.
ENDS = re.compile(r"(?<=[\w)`'\"\]][.!?])(?:\s+(?=[A-Z`\"'(])|[ \t]*\n)|\n\s*\n|\n\s*(?=[-*@:=]|\w+:$)")


def _sentence(text: str) -> str:
    """The first sentence, or "" where it says no more than a heading would."""
    said = ENDS.split(MARKUP.sub("", LINKED.sub(r"\1", text)).strip(), 1)[0]
    return "" if CODE.search(said) or len(re.findall(r"[^\W\d_]{2,}", said)) < 3 else _markdown.brief(said, SENTENCE)


def _said(text: str) -> str:
    """The first sentence under the headings of a comment, or else a heading that says something."""
    parts = (part for body in (HEADING.sub("\n", text), text) for part in body.split("\n\n") if not LEGAL.search(part))
    return next(filter(None, map(_sentence, parts)), "")


def _about(path: str, line: str, below: Iterable[str]) -> bool:
    """Whether a comment on this line speaks for the whole file: it defines what the file is called after, all that the file holds, or nothing."""
    name = _merge_loss.defined(line)[0]
    whole = re.search(rf"{re.escape(name)}(?:(?:::|\.)\w+)*", line)[0] if name else ""  # Such as `Billing::Invoice` in Ruby.
    if not name or {*words(path)} <= {*stems(whole)} or {*words(name)} <= {*words(path)}:
        return True
    depth = len(line) - len(line.lstrip())
    return not any(len(other) - len(other.lstrip()) <= depth and _merge_loss.defined(other)[0] for other in below if other.strip())


def purpose(path: str, text: str) -> str:
    """What the file says about itself, or "" where its first words are about something else."""
    suffix = PurePosixPath(path).suffix.lower()
    lines = [*text.split("\n", TOP)[:TOP], "end"]
    if python := suffix in _leftovers.PYTHON:
        start = next((number for number, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")), 0)
        if found := DOCSTRING.match("\n".join(lines[start:])):
            return _said(found[2])
    bare, notes, _ = _leftovers._lex(lines, suffix)
    block: list[str] = []
    apart = 0  # How much of the comment stands on its own, with an empty line after it.
    for number, code in enumerate(bare, 1):
        note = notes.get(number)
        if note and note.whole:
            if not _leftovers.DIRECTIVE.match(note.text):
                block.append(note.text)
            continue
        if not code.strip():
            block += [""] if block and not lines[number - 1].strip() else []
            apart = len(block)
            continue
        before = BEFORE.match(code)
        if len(block) > apart and not (python or before or _about(path, lines[number - 1], text.split("\n")[number:])):
            block = block[:apart]
        if not SETTING.match(code) and (said := _said("\n".join(block))):
            return said
        block, apart = [], 0
        if python or not before:
            break
    return ""
