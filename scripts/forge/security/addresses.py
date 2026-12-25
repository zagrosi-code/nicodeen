"""Read the addresses that an argument names, with the texts of the names in them as far as the code proves those."""

from __future__ import annotations

import re

from .constants import text_of
from .scanned_code import INLINE, Code

PATH_NAME = re.compile(r"^(?:[A-Z][A-Z\d_]+(?:\.\w+)*|[\w$.]*(?:[pP]ath|[rR]oute|[uU]rl|[eE]ndpoint|[pP]refix)s?(?:\.\w+)*)$")
ADDRESS = re.compile(r"(?:[A-Z]+ )?[/*]")  # Go's own server names the method in front of the path.
PIECE = re.compile(r"\s*(?:(?P<text>[rRfFbB]{0,2}[\"'`])|(?P<name>[A-Za-z_$][\w$]*(?:(?:\.|::)\w+)*))")
FILLED = {"`": re.compile(r"\$\{\s*([\w$.]+)\s*\}"), "f": re.compile(r"\{\{|\}\}|\{\s*([\w.]+)\s*\}")}  # What a template puts in, and a text of Python that is marked with an `f`.


def join_address(prefix: str, path: str) -> str:
    return "/" + "/".join(part.strip("/") for part in (prefix, path) if part.strip("/")) if prefix else path


def addresses(code: Code, start: int, end: int, loose: bool) -> list[str]:
    """The addresses an argument names: a string, a list of them, a pattern, or parts put together. Unless `loose`, one has to look like a path."""
    if code.bare[start:end][:1] == "[" and code.bare[code.end(start) + 1:end].strip() in ("", ".concat()"):
        paths = [path for one in code.parts(start) for path in addresses(code, *one, loose or code.end(start) != end - 1)]
        return paths if code.end(start) == end - 1 else ["".join(paths)]  # `[base, "/orders"].concat()`
    if code.bare[start:end][:1] == "(" and code.end(start) == end - 1:
        return addresses(code, *(code.parts(start) or [(end, end)])[0], loose)
    if code.bare[start:end][:1] == "/":
        return [code.text[start:end][:60]]
    def told(name: str) -> str:
        """The text of a name, or the name itself as a part that the program puts in."""
        text = text_of(code, name, start)
        return f"${{{name}}}" if text is None else text

    at, path, named = start, "", False
    while piece := PIECE.match(code.bare, at, end):
        if piece["text"]:
            at = code.bare.find(piece["text"][-1], piece.end(), end) + 1
            filled = FILLED.get("`" if piece["text"][-1] == "`" else "f" if "f" in piece["text"].lower() else "")
            written = code.text[piece.end():at - 1]
            path += filled.sub(lambda match: told(match[1]) if match[1] else match[0][0], written) if filled else written
        else:
            at = piece.end()
            path += told(piece["name"])
            named = named or bool(PATH_NAME.match(piece["name"]))
        rest = code.bare[at:end].lstrip()
        if not rest:
            return [path] if loose or named or ADDRESS.match(path) else []
        if rest.startswith(("||", "??")):  # `BASE || "/api"`: what stands there unless someone sets another.
            return addresses(code, end - len(rest[2:].lstrip()), end, loose) if path.startswith("${") else [path]
        if beside := piece["text"] and re.match(r"[rRfFbB]{0,2}[\"']", rest):  # `r"^orders/" r"(?P<id>\d+)/$"`
            at = end - len(rest)
        elif rest.startswith("+"):
            at = end - len(rest) + 1
        if not beside and not rest.startswith("+"):
            break
    return ["${" + " ".join(code.text[start:end].split())[:60] + "}"] if loose and not INLINE.search(code.bare[start:end]) else []
