"""What a file in Java, Kotlin, Groovy, C# or PHP can see of another, by the packages or namespaces that both name."""

from __future__ import annotations

from collections.abc import Collection
import re

JVM = (".java", ".kt", ".groovy")
COMPILED = (*JVM, ".cs")  # Where a file has to see another one to use what it defines, unlike in PHP, whose traits and helpers need no word of it.
SPACED = (*COMPILED, ".php")
SPACE = re.compile(r"^(?:<\?php)?[ \t]*(?:package|namespace)[ \t]+([\w.\\`]+)[ \t]*(?:[;{]|//|/\*|\r?$)", re.MULTILINE)
IMPORT = re.compile(r"\s*(?:import|use|(?:global\s+)?using(?!\s*\(|\s+\w+\s+\w+\s*=))\b")  # Not what holds a value of C# until the end of a block.
USING = re.compile(r"\s*(?:global\s+)?using\s+[\w.]+\s*;")  # What brings in a namespace of C#, and no name.


def space(text: str) -> str | None:
    """The package that a file says it belongs to, "" for none, or None for a file with several."""
    found = {*SPACE.findall(text)}
    return None if len(found) > 1 else "".join(found)


def sees(text: str, path: str, package: str, names: Collection[str]) -> bool:
    """Whether a file with this text can use what one of another `package` defines under some `names`: where it is of the same, or of one inside it in
    C#, or says one of them by its full name, or brings in all."""
    here = space(text)
    if here is None or here == package or path.endswith(".cs") and (not package or here.startswith(f"{package}.")):
        return True
    found = re.findall(rf"(?<![\w.]){re.escape(package)}(?:\.(\w+|[*{{])|\s*(;))", text) if package else []
    return any(name in ("*", "{") or name in names or whole and path.endswith(".cs") for name, whole in found)


def meant(line: str, package: str, name: str) -> tuple[bool, bool | None]:
    """Whether a line of code says a `name` for itself, not as a part of a package, and whether it brings that in from this `package`, with None where
    it does not say from which."""
    word = re.escape(name)
    if SPACE.match(line) or USING.match(line):
        return False, None
    if not IMPORT.match(line):
        return True, None
    if not (found := re.search(rf"\b{word}\b(?![.\\]\w)", line)):
        return False, None
    if re.search(rf"(?<![\w.\\])\\?{re.escape(package)}[.\\](?:\{{[^{{}}]*\b|(?:[A-Z]\w*\.)+)?{word}\b(?![.\\]\w)", line):
        return True, True
    before = line[:found.start()]
    return True, False if re.search(r"[.\\]", before if "{" in before else before.rpartition(",")[2]) else None
