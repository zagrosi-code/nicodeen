"""What a file says it is for: the first sentence of its docstring or of the comment above its code."""

from __future__ import annotations

from pathlib import PurePosixPath
import re

from . import leftovers as _leftovers
from . import markdown as _markdown

TOP = 80  # Lines in which a file has said what it is for, or never will.
SENTENCE = 160
DOCSTRING = re.compile(r'\s*[rRuU]?("""|\'\'\'|")(.*?)(?:\1|\Z)', re.DOTALL)
# What stands before the code: other files that it needs, the package that it belongs to, and settings.
BEFORE = re.compile(r"\s*(?:$|[)\]}*]|<\?php|<script|(?:import|from|package|namespace|using|use|pub use|mod|pub mod|extern|require\w*|include\w*|@?import_?\w*|#\w+|export \* from"
                    r"|declare|(?:const|var|let) .*\brequire\()\b|[\"']use \w+[\"']|#!?\[)")
# Marks around the words, and lines that only a documentation tool reads.
LINKED = re.compile(r"\{@\w+ (?:[^\s}]*[ \t]+)?@?([^}]*)\}")
MARKUP = re.compile(r"</?\w[^>]*>|^[ \t]*@(?:file(?:overview)?|module|packageDocumentation|description|brief)\b[ \t]*|[*_`]{2,}|^[ \t]*[@:]\w[^\n]*$", re.MULTILINE)
# Whose the file is, not what it is for.
LEGAL = re.compile(_leftovers.LEGAL.pattern + r"|\bdistributed under\b|\bsee (?:the )?licen[cs]e\b|^\s*(?:created|written|maintained) by\b", re.IGNORECASE)
CODE = re.compile(r"[;{]\s*$|^\s*(?:import|export|const|let|var|interface|return|using|require)\s|^\s*MARK:")  # Code that somebody switched off, and headings.
SETTING = re.compile(r"\s*#\s*pragma (?:warning|clang|GCC)\b")  # A comment above such a line gives the reason for it.
ENDS = re.compile(r"(?<=[\w)`'\"\]][.!?])(?:\s+(?=[A-Z`\"'(])|[ \t]*\n)|\n\s*\n|\n\s*(?=[-*@:=]|\w+:$)")


def _sentence(text: str) -> str:
    """The first sentence, or "" where it says no more than a heading would."""
    said = ENDS.split(MARKUP.sub("", LINKED.sub(r"\1", text)).strip(), 1)[0]
    return "" if CODE.search(said) or len(re.findall(r"[^\W\d_]{2,}", said)) < 3 else _markdown.brief(said, SENTENCE)


def purpose(path: str, text: str) -> str:
    """What the file says about itself, or "" where its first words are about something else."""
    suffix = PurePosixPath(path).suffix.lower()
    lines = [*text.split("\n", TOP)[:TOP], "end"]
    if python := suffix in _leftovers.PYTHON:
        start = next((number for number, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")), 0)
        if found := DOCSTRING.match("\n".join(lines[start:])):
            return _sentence(found[2])
    bare, notes, _ = _leftovers._lex(lines, suffix)
    block: list[str] = []
    for number, code in enumerate(bare, 1):
        note = notes.get(number)
        if note and note.whole:
            if not _leftovers.DIRECTIVE.match(note.text):
                block.append(note.text)
            continue
        if not code.strip():
            block += [""] if block and not lines[number - 1].strip() else []
            continue
        for part in "\n".join(block).split("\n\n") if not SETTING.match(code) else ():
            if not LEGAL.search(part) and (said := _sentence(part)):
                return said
        block = []
        if python or not BEFORE.match(code):  # Elsewhere the comment above the first definition speaks for the file.
            break
    return ""
