"""The part of YAML that pnpm and yarn write, and the JSON with loose commas that bun and newer pnpm versions write.

Every YAML scalar stays text, so `version: 1.10` is never read as a number. What lies outside this part raises ValueError, and
the caller then counts the whole file as unread instead of guessing. `project.rule_sources` reads less of YAML, for rule headers.
"""

from __future__ import annotations

import json
import re
from typing import Any, NamedTuple

DEEPEST = 40
KEY = re.compile(r"""(?:'((?:[^']|'')*)'|"((?:[^"\\]|\\.)*)"|([^\s'"\[\]{},&*!|>%@`#-][^#]*?|-[^\s#][^#]*?))\s*:(?:\s+(.*))?""", re.S)
QUOTED = re.compile(r"""'((?:[^']|'')*)'|"((?:[^"\\]|\\.)*)\"""")
PLAIN = re.compile(r"[^,{}\[\]\s](?:[^,{}\[\]:]|:(?!\s|$))*")
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", '"': '"', "\\": "\\", "/": "/", " ": " "}


class Row(NamedTuple):
    indent: int
    text: str
    number: int


def _unquoted(single: str | None, double: str | None) -> str:
    if single is not None:
        return single.replace("''", "'")
    return re.sub(r"\\(?:u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|(.))",
                  lambda match: chr(int(match[1] or match[2], 16)) if match[1] or match[2] else ESCAPES.get(match[3], match[3]), double or "")


def _uncommented(text: str) -> str:
    """A line without its comment, which starts at a `#` after a space and outside quotes."""
    if "#" not in text:
        return text.rstrip()
    quote = ""
    for index, char in enumerate(text):
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"" and (not index or text[index - 1] in " \t[{,:"):
            quote = char
        elif char == "#" and (not index or text[index - 1] in " \t"):
            return text[:index].rstrip()
    return text.rstrip()


def _flow(text: str, index: int, depth: int) -> tuple[Any, int]:
    """The value of `{a: b}`, `[a, b]`, quoted or plain text that starts at `index`, and where it ends."""
    if depth > DEEPEST or index >= len(text):
        raise ValueError("nests too deep or ends too early")
    if text[index] in "{[":
        mapping, closing = text[index] == "{", "}" if text[index] == "{" else "]"
        found: dict[str, Any] = {}
        items: list[Any] = []
        index = _gap(text, index + 1)
        while text[index:index + 1] != closing:
            value, index = _flow(text, index, depth + 1)
            index = _gap(text, index)
            if mapping:
                if text[index:index + 1] != ":" or not isinstance(value, str):
                    raise ValueError("holds a map entry without a value")
                index = _gap(text, index + 1)
                found[value], index = _flow(text, index, depth + 1) if text[index:index + 1] not in (",", closing) else (None, index)
                index = _gap(text, index)
            else:
                items.append(value)
            if text[index:index + 1] == ",":
                index = _gap(text, index + 1)
            elif text[index:index + 1] != closing:
                raise ValueError("holds a list or map that does not end")
        return found if mapping else items, index + 1
    if match := QUOTED.match(text, index):
        return _unquoted(*match.groups()), match.end()
    if match := PLAIN.match(text, index):
        return match[0].rstrip(), match.end()
    raise ValueError("holds a value that is not read")


def _gap(text: str, index: int) -> int:
    while text[index:index + 1] in (" ", "\t"):
        index += 1
    return index


def _scalar(text: str) -> Any:
    if text[0] in "'\"{[":
        value, end = _flow(text, 0, 0)
        if text[end:].strip():
            raise ValueError("goes on after a value")
        return value
    if text[0] in "&*!%@`":
        raise ValueError("uses an anchor, a tag or a directive")
    return None if text in ("~", "null") else text


def _folded(lines: list[str], start: int, indent: int, mark: str) -> tuple[str, int]:
    """The text of a `|` or `>` block, and the line after it."""
    end = start
    while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip(" ")) > indent):
        end += 1
    block = [line.strip() for line in lines[start:end]]
    text = ("\n" if mark[0] == "|" else " ").join(block).strip()
    return text, end


class _Reader:
    def __init__(self, text: str) -> None:
        self.lines = text.split("\n")
        self.at = 0

    def row(self) -> Row | None:
        """The next line that says something."""
        while self.at < len(self.lines):
            raw = self.lines[self.at]
            text = _uncommented(raw.rstrip("\r"))
            body = text.lstrip(" ")
            if body and body != "---":
                if body[0] == "\t":
                    raise ValueError(f"indents line {self.at + 1} with a tab")
                return Row(len(text) - len(body), body, self.at)
            self.at += 1
        return None

    def value(self, rest: str, indent: int, depth: int) -> Any:
        """What stands after a key or a dash: on its line, in the lines below, or nothing."""
        if rest[:1] in ("|", ">"):
            text, self.at = _folded(self.lines, self.at, indent, rest)
            return text
        if rest:
            return _scalar(rest)
        below = self.row()
        if below and (below.indent > indent or below.indent == indent and below.text[:2] in ("-", "- ") and depth >= 0):
            return self.block(below.indent, abs(depth) + 1)
        return None

    def block(self, indent: int, depth: int) -> Any:
        if depth > DEEPEST:
            raise ValueError("nests too deep")
        first = self.row()
        if first is None:
            return {}
        if first.text == "-" or first.text.startswith("- "):
            return self.sequence(indent, depth)
        found: dict[str, Any] = {}
        while (row := self.row()) and row.indent == indent:
            match = KEY.fullmatch(row.text)
            if not match:
                if found or depth:
                    raise ValueError(f"has a line that is not read, line {row.number + 1}")
                self.at += 1
                return _scalar(row.text)
            self.at += 1
            key = match[3] if match[3] is not None else _unquoted(match[1], match[2])
            found[key] = self.value(match[4] or "", indent, depth)
        if row and row.indent > indent:
            raise ValueError(f"indents line {row.number + 1} without a reason")
        return found

    def sequence(self, indent: int, depth: int) -> list[Any]:
        items = []
        while (row := self.row()) and row.indent == indent and (row.text == "-" or row.text.startswith("- ")):
            rest = row.text[1:].lstrip()
            if rest and rest[0] not in "'\"{[" and KEY.fullmatch(rest):
                # `- name: x` opens a map whose other keys stand below the first.
                shift = len(row.text) - len(rest)
                self.lines[self.at] = " " * (indent + shift) + rest
                items.append(self.block(indent + shift, depth + 1))
                continue
            self.at += 1
            items.append(self.value(rest, indent, -depth))
        return items


def load_json(text: str) -> Any:
    """JSON that may hold comments and a comma after its last entry."""
    try:
        return json.loads(re.sub(r'"(?:[^"\\]|\\.)*"|//[^\n]*|/\*.*?\*/|,(?=\s*[}\]])', lambda match: match[0] if match[0][0] == '"' else "", text, flags=re.S))
    except RecursionError:
        raise ValueError("nests too deep") from None


def load(text: str) -> Any:
    """The value of a document; ValueError for what this reader does not know. Several documents are laid over each other."""
    merged: Any = {}
    for part in re.split(r"(?m)^---[ \t]*\r?$", text.lstrip("\ufeff")):
        if part.lstrip().startswith("{"):
            value = load_json(part)
        else:
            reader = _Reader(part)
            first = reader.row()
            if first is None:
                continue
            value = reader.block(first.indent, 0)
            if reader.row() is not None:
                raise ValueError(f"has a line that is not read, line {reader.at + 1}")
        if not isinstance(value, dict) or not isinstance(merged, dict):
            merged = value
            continue
        for key, item in value.items():
            both = isinstance(item, dict) and isinstance(merged.get(key), dict)
            merged[key] = {**merged[key], **item} if both else item
    return merged
