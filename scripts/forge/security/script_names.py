"""Follow a name of a script or of Python to the function or class that it stands for, as far as the project's own files say it.

What gives the name its value at the place of its use decides: an import, through every file that hands it on, a function, a value or the type of a
parameter. A function of the same name elsewhere is never taken for it: what it checks says nothing about the one that is meant. What can't be followed has
no place, and whoever asked says that its code was not found."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping
import functools
import re

from . import constants as _constants
from .module_files import IMPORTED, ModuleFiles
from .scanned_code import Code

Place = tuple[str, int]  # A file and where in it.
Span = tuple[int, int | None]  # From where to where an expression goes, or to the end of its statement.
STEPS = 12  # From file to file, and from a name to what it is given.
SELF = frozenset({"this", "self", "cls"})
WHOLE = re.compile(r"\bexport\s+default\s+|\bmodule\.exports\s*=(?!=)\s*")
EXPORTS = re.compile(r"(?<![\w$.])(?:export\s+(?:(?P<function>(?:async\s+)?function\b\s*\*?\s*(?P<named>[\w$]+))|(?:const|let|var|(?:abstract\s+)?class)\s+(?P<name>[\w$]+)|(?P<default>default)\b(?:\s+(?:async\s+)?(?:function|class)\s+(?P<its>[\w$]+))?"
                     r"|(?P<taken>const\s*)?(?P<list>\{))|(?:module\.)?exports\.(?P<common>[\w$]+)\s*=(?!=)|module\.exports\s*(?P<whole>=)(?!=))")
FROM = re.compile(r"\s*from\b")
PULLED = re.compile(r"\b(?:const|let|var)\s*(?P<open>\{)")
FUNCTION = re.compile(r"(?:async\b\s*)?(?:function\b|\([^()]*(?:\([^()]*\)[^()]*)*\)\s*(?::[^={}]*)?(?:=>|\{)|[\w$]+\s*=>)|lambda\b")
CLASS = re.compile(r"(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\b\s*[\w$]*\s*(?:<[^{]*?>\s*)?(?:\((?P<bases>[^)]*)\)|extends\s+(?P<base>[\w$.]+))?")
AROUND = re.compile(r"\bclass\b[^{};]*$")
NAMED = re.compile(r"(?:await\s+)?(?:new\s+)?(?P<word>[A-Za-z_$][\w$]*(?:\s*\??\.\s*[A-Za-z_$][\w$]*)*)\s*(?:<[^()]*>\s*)?(?P<open>\()?")
RETURNED = re.compile(r"(?:\breturn\s*\(?|=>\s*\()\s*(?P<open>\{)")
GIVEN = re.compile(r"[^=\n;{}()]*=(?![=>])\s*")
WORD = re.compile(r"[A-Za-z_$][\w$]*")
BLANK = re.compile(r"\s*")
BEGINS = re.compile(r"\b(?:class|def|function\s*\*?|const|let|var)\s*$")  # What stands in front of a name that is declared.
KIND = re.compile(r"\s*[?!]?\s*:\s*(?P<kind>[A-Z][\w$]*)")
_WRITTEN = r"^[ \t]+(?:(?:private|public|protected|readonly|static|declare|override)\s+)*"  # What stands in front of the name of a field.


class ScriptNames:
    """The names of a project's scripts and Python files. `read` gives a file's code and `written` where in it functions and classes of a name stand."""

    def __init__(self, modules: ModuleFiles, read: Callable[[str], Code], written: Callable[[str, str], list[int]]) -> None:
        self.modules, self.read, self.written = modules, read, written

    def places(self, words: list[str], near: str, member: bool = False, steps: int = STEPS, at: int | None = None) -> list[Place]:
        """Where the function or class is written that a file calls so at a place of it, or at its top: several where that is not clear, none where the project
        does not say it. A `member` is one of the class around the place, as in `this.list`."""
        if steps <= 0 or not words:
            return []
        found = self._member(near, words, at, steps - 1) if member else self._own(near, words, at, steps - 1)
        if not found and near.endswith(".py") and not member and not _constants.in_force(self.read(near), words[0], at):
            found = next(filter(None, (self._own(other, words, None, steps - 1) for other in self._starred(near)[1:])), [])
        return list(dict.fromkeys(found))

    def exported(self, file: str, name: str) -> list[Place]:
        """Where the function or class is written that a script gives others under a name."""
        return self._out(file, [name])

    def _own(self, file: str, words: list[str], at: int | None, steps: int) -> list[Place]:
        """What a name stands for at a place of a file, without what the file takes from others as a whole."""
        code, (name, *rest) = self.read(file), words
        how, start, end = _constants.in_force(code, name, at) or ("", 0, 0)
        if steps <= 0 or not how or not _constants.settled(code, name, (how, start, end), at):
            return []
        if how == "imported":
            dotted = next((cut for cut in range(len(words), 1, -1) if ".".join(words[:cut]) in self.modules.imports(file)), 1)  # `import shop.admin.views`
            if given := self.modules.imports(file)[".".join(words[:dotted])] if dotted > 1 else self.modules.imported(file, name, start):
                return self._from(*given, words[dotted:], file, steps - 1)
        if how == "taken":
            return self._value(file, given[0], None, [given[1], *rest], steps - 1) if (given := self._pulled(file).get(start)) else []
        begins = found.start() if (found := BEGINS.search(code.bare, max(0, start - 40), start)) else start
        if how == "declared":
            return self._inside(file, begins, rest, steps - 1) if rest else [(file, begins)]
        if how != "bound" and (value := _constants.value(code, end)) is not None:
            plain = NAMED.match(code.bare, value)
            if not rest and (not plain or plain["open"] or FUNCTION.match(code.bare, value)):
                return [(file, begins)]
            if places := self._value(file, value, None, rest, steps - 1):
                return places
        kind = KIND.match(code.bare, end) if rest else None
        return [place for other, there in self.places([kind["kind"]], file, steps=steps - 1, at=start) for place in self._inside(other, there, rest, steps - 1)] if kind else []

    def _member(self, file: str, words: list[str], at: int | None, steps: int) -> list[Place]:
        """What `this.list` or `self.orders.list` stands for at a place: what the class or the object around it has under these names."""
        code = self.read(file)
        if at is None:
            return []
        if code.python:
            start, _, header = _constants.holder_around(code, at)
            return self._inside(file, start + len(BLANK.match(code.bare, start)[0]), words, steps) if header else []
        for opening in code.around(at):
            front = code.bare[max(0, opening - 300):opening] if code.bare[opening] == "{" else ""
            if held := AROUND.search(front):
                return self._inside(file, opening - len(front) + held.start(), words, steps)
            if _constants.VALUE.search(front) and words[0] in code.entries(opening):
                return self._entry(file, code, opening, words, steps)
        return []

    @functools.cache
    def _starred(self, file: str) -> list[str]:
        """A file and all whose names it hands on as if they were its own."""
        found = [file]
        for one in found:
            found += dict.fromkeys(other for star in self.modules.stars(one) if (other := self.modules.file(star, one)) and other not in found)
        return found

    def origin(self, file: str, name: str) -> tuple[str, str]:
        """The file in which a name that this one uses is given its value, and what it is called there."""
        for _ in range(STEPS):
            module, own = self.modules.imports(file).get(name, ("", ""))
            if not own or not (other := self.modules.file(module, file)):
                break
            file, name = next(((one, given) for one in self._starred(other) if (given := self._gives(one, own))), (other, own))
        return file, name

    def _gives(self, file: str, name: str) -> str:
        """What a file itself calls what it hands out under a name, or nothing where it has none of that name."""
        code = self.read(file)
        if code.python:
            return name if _constants.in_force(code, name, None) else ""
        for start, end in self._handed(file).get(name, ()):
            named = NAMED.match(code.bare, start, len(code.bare) if end is None else end)
            return named["word"] if named and named["word"].isidentifier() and not named["open"] else name
        return name if name in self.modules.exported(file) else ""

    def _from(self, module: str, own: str, rest: list[str], near: str, steps: int) -> list[Place]:
        """What another module has under a name, and under the names that follow it."""
        if near.endswith(".py") and own and (inner := self.modules.file(f"{module}/{own}", near)):  # `from shop import orders`
            return self._out(inner, rest, steps) if rest else []
        file = self.modules.file(module, near)
        if not file or not own and not rest:
            return []
        if own == "default":
            return self._out(file, [own, *rest], steps) or (self._out(file, rest, steps) if rest else [])
        return self._out(file, [own, *rest] if own else rest, steps)

    def _out(self, file: str, words: list[str], steps: int = STEPS) -> list[Place]:
        """What a file gives others under a name. The first that has the name decides, also where the code behind it can't be followed."""
        name, *rest = words
        for one in self._starred(file) if steps > 0 else ():
            if one.endswith(".py"):
                if _constants.in_force(self.read(one), name, None):
                    return self._own(one, words, None, steps - 1)
            elif given := self._handed(one).get(name):
                return [place for start, end in given for place in self._value(one, start, end, rest, steps - 1)]
            elif given := self.modules.exported(one).get(name):
                return self._from(*given, rest, one, steps - 1)
            elif name != "default" and (given := self._handed(one).get("")):
                return [place for start, end in given for place in self._value(one, start, end, words, steps - 1)]
        return []

    @functools.cache
    def _handed(self, file: str) -> Mapping[str, list[Span]]:
        """Where a script says what it hands out, by its name there: `export function add`, `exports.add = add`, `module.exports = { add: addUser }` and
        `export { addUser as add }`. What it hands out as a whole is its `default`, and has no name where each part of it can be taken by its own."""
        code, found = self.read(file), defaultdict(list)
        for match in EXPORTS.finditer(code.bare):
            if match["list"]:
                opening = match.start("list")
                for start, end in code.parts(opening) if not FROM.match(code.bare, code.end(opening) + 1) else ():
                    if one := IMPORTED.match(code.bare, start, end):
                        found[one["alias"] or one["name"]].append(one.span("alias" if match["taken"] and one["alias"] else "name"))
            elif name := match["named"] or match["name"]:
                found[name] = [match.span("named" if match["named"] else "name")]  # The last of several has the code, the others only say what it takes.
            else:
                start = BLANK.match(code.bare, match.end("default") if match["default"] else match.end()).end()
                for name in ("default",) if match["default"] else ("default", "") if match["whole"] else (match["common"],):
                    found[name].append((start, None))
                if match["whole"] and code.bare[start:start + 1] == "{":
                    for name, (first, last) in code.entries(start).items():
                        found[name].append((first if first < last else last - len(name), last))
        return found

    @functools.cache
    def _pulled(self, file: str) -> Mapping[int, tuple[int, str]]:
        """Out of what a script takes the name at each place, `const { remove: name } = makeOrders(db)`, and what it is called there."""
        code, found = self.read(file), {}
        for match in PULLED.finditer(code.bare):
            close = code.end(match.start("open"))
            given = GIVEN.match(code.bare, close + 1)
            for one in IMPORTED.finditer(code.bare, match.end(), close) if given else ():
                found[one.start("alias" if one["alias"] else "name")] = given.end(), one["name"]
        return found

    def _value(self, file: str, start: int, end: int | None, rest: list[str], steps: int) -> list[Place]:
        """What an expression stands for, or what it has under the names that follow it."""
        if steps <= 0:
            return []
        code = self.read(file)
        bare, end = code.bare, end if end is not None else code.until(start)
        if bare[start:start + 1] == "{":
            return self._entry(file, code, start, rest, steps - 1) if rest else []
        if FUNCTION.match(bare, start, end) or CLASS.match(bare, start, end):
            return self._inside(file, start, rest, steps - 1) if rest else [(file, start)]
        named = NAMED.match(bare, start, end)
        if not named:
            return []
        words = WORD.findall(named["word"])
        member = words[0] in SELF
        if not named["open"]:
            return self.places([*words[member:], *rest], file, member, steps - 1, start) if not bare[named.end():end].strip(" \t\n;,)") else []
        spans = code.parts(named.start("open"))
        if words[-1] in ("require", "import") and spans:
            after = re.compile(r"\s*\)\s*\.\s*([\w$]+)").match(bare, spans[0][1])
            return self._from(self.modules.script(code.text[slice(*spans[0])].strip("\"'`"), file), after[1] if after else "default", rest, file, steps - 1)
        if not rest:
            return [(file, start)]  # `wrap(list)`: what stands there says what comes first and what answers.
        if words[-1] == "freeze" and spans:
            return self._value(file, spans[0][0], spans[0][1], rest, steps - 1)
        return [place for other, there in self.places(words[member:], file, member, steps - 1, start) for place in self._inside(other, there, rest, steps - 1)]

    def _entry(self, file: str, code: Code, opening: int, words: list[str], steps: int) -> list[Place]:
        """What an object has under a name."""
        if entry := code.entries(opening).get(words[0]):
            return self._value(file, *entry, words[1:], steps) if entry[0] < entry[1] else self.places(words, file, steps=steps, at=opening)
        return [place for start, end in code.parts(opening) if code.bare.startswith("...", start) for place in self._value(file, start + 3, end, words, steps)]

    def _inside(self, file: str, at: int, words: list[str], steps: int) -> list[Place]:
        """The function of a class, or of what a function hands back, that these names lead to."""
        if steps <= 0:
            return []
        code = self.read(file)
        start = code.bare.rfind("\n", 0, at) + 1 if code.python else at
        end = start + len(code.block(at, len(code.bare)))
        if kind := CLASS.match(code.bare, at):
            bases = [base.split(".") for base in re.findall(r"[\w$.]+", kind["base"] or re.sub(r"\w+\s*=[^,]*", "", kind["bases"] or ""))]
            return self._held(file, start if code.python else code.bare.find("{", kind.end()), end, words, steps) or next(filter(None, (
                [place for other, below in self.places(base, file, steps=steps - 1, at=at) for place in self._inside(other, below, words, steps - 1)] for base in bases)), [])
        return next(filter(None, (self._entry(file, code, match.start("open"), words, steps - 1) for match in RETURNED.finditer(code.bare, at, end))), [])

    def _held(self, file: str, begins: int, end: int, words: list[str], steps: int) -> list[Place]:
        """What a class itself has under these names: a method, what a field is given or, further on, what the field's type has."""
        code, (name, *rest) = self.read(file), words

        def directly(at: int) -> bool:
            return _constants.block_around(code, at)[0] == begins if code.python else next((one for one in code.around(at) if code.bare[one] == "{"), None) == begins

        if not rest and (found := [(file, at) for at in self.written(name, file) if begins < at < end and directly(at)]):
            return found
        fields = re.compile(rf"(?:(?P<own>\b(?:this|self)\s*\.\s*)|{_WRITTEN}){re.escape(name)}\s*[?!]?\s*(?::[^=\n;]+)?=(?![=>])\s*", re.MULTILINE).finditer(code.bare, begins, end)
        found = [place for field in fields if field["own"] or directly(field.end()) for place in self._value(file, field.end(), None, rest, steps - 1)]
        kinds = re.compile(rf"(?:\b(?:private|public|protected|readonly)\s+|{_WRITTEN}){re.escape(name)}{KIND.pattern}", re.MULTILINE).finditer(code.bare, begins, end) if rest and not found else ()
        return found or [place for one in kinds if directly(one.start("kind")) for other, at in self.places([one["kind"]], file, steps=steps - 1, at=begins)
                         for place in self._inside(other, at, rest, steps - 1)]
