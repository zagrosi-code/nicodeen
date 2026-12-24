"""Follow a name of a script or of Python to the function or class that it stands for, as far as the project's own files say it.

Where a file imports a name, the import decides, through every file that hands it on. A function of the same name elsewhere is never taken for it: what it
checks says nothing about the one that is meant. What can't be followed has no place, and whoever asked says that its code was not found."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping
import functools
import re

from . import constants as _constants
from .module_files import IMPORTED, ModuleFiles
from .scanned_code import Code

Place = tuple[str, int]  # A file and where in it.
STEPS = 12  # From file to file, and from a name to what it is given.
SELF = frozenset({"this", "self", "cls"})
WHOLE = re.compile(r"\bexport\s+default\s+|\bmodule\.exports\s*=(?!=)\s*")
LISTED = re.compile(r"\bexport\s*(?P<open>\{)")
HANDED = re.compile(r"\bexports\.(?P<name>[\w$]+)\s*=(?!=)\s*")
FROM = re.compile(r"\s*from\b")
PULLED = re.compile(r"\b(?:const|let|var)\s*(?P<open>\{)")
FUNCTION = re.compile(r"(?:async\b\s*)?(?:function\b|\([^()]*(?:\([^()]*\)[^()]*)*\)\s*(?::[^={}]*)?(?:=>|\{)|[\w$]+\s*=>)|lambda\b")
CLASS = re.compile(r"(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\b\s*[\w$]*\s*(?:<[^{]*?>\s*)?(?:\((?P<bases>[^)]*)\)|extends\s+(?P<base>[\w$.]+))?")
NAMED = re.compile(r"(?:await\s+)?(?:new\s+)?(?P<word>[A-Za-z_$][\w$]*(?:\s*\??\.\s*[A-Za-z_$][\w$]*)*)\s*(?:<[^()]*>\s*)?(?P<open>\()?")
RETURNED = re.compile(r"(?:\breturn\s*\(?|=>\s*\()\s*(?P<open>\{)")
GIVEN = re.compile(r"[^=\n;{}()]*=(?![=>])\s*")
WORD = re.compile(r"[A-Za-z_$][\w$]*")
_WRITTEN = r"\b(?:private|public|protected|readonly)\s+$|(?:^|\n)[ \t]+$"  # What stands in front of a name whose type is told.
ALONE, MEMBER = re.compile(rf"(?:^|[^\w$.])$|{_WRITTEN}"), re.compile(rf"\b(?:this|self)\s*\.\s*$|{_WRITTEN}")


class ScriptNames:
    """The names of a project's scripts and Python files. `read` gives a file's code and `written` where in it functions and classes of a name stand."""

    def __init__(self, modules: ModuleFiles, read: Callable[[str], Code], written: Callable[[str, str], list[int]]) -> None:
        self.modules, self.read, self.written = modules, read, written

    def places(self, words: list[str], near: str, member: bool = False, steps: int = STEPS) -> list[Place]:
        """Where the function or class is written that a file calls so: several where that is not clear, none where the project does not say it. A `member` is one
        of the class around the name, as in `this.list`."""
        found = self._own(near, words, member, steps)
        if not found and near.endswith(".py") and not member:
            found = next(filter(None, (self._own(other, words, False, steps - 1) for other in self._starred(near)[1:])), [])
        return list(dict.fromkeys(found))

    def _own(self, file: str, words: list[str], member: bool, steps: int) -> list[Place]:
        """What a file imports or writes under a name, without what it takes from others as a whole."""
        if steps <= 0:
            return []
        imports = self.modules.imports(file)
        given = next(((imports[head], words[cut:]) for cut in range(len(words), 0, -1) if (head := ".".join(words[:cut])) in imports), None) if not member else None
        return self._from(*given[0], given[1], file, steps - 1) if given else self._in(file, words, member, steps - 1)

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
        for start, end in self._handed(file).get(name, ()):
            if (named := NAMED.match(code.bare, start, len(code.bare) if end is None else end)) and named["word"].isidentifier() and not named["open"]:
                return named["word"]
            return name
        return name if name in self.modules.imports(file) or self._written(file, code, name, False) else ""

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

    def _out(self, file: str, words: list[str], steps: int) -> list[Place]:
        """What a file gives others under a name."""
        name, *rest = words
        for one in self._starred(file):
            for start, end in self._handed(one).get(name, ()):
                if found := self._value(one, start, end, rest, steps):
                    return found
            if name != "default" or name in self.modules.imports(one):
                if found := self._own(one, words, False, steps):
                    return found
        return []

    @functools.cache
    def _handed(self, file: str) -> Mapping[str, list[tuple[int, int | None]]]:
        """Where a script says what it hands out, by its name there: `exports.add = add`, `module.exports = { add: addUser }`, `export { addUser as add }`. What
        it hands out as a whole is its `default`."""
        code, found = self.read(file), defaultdict(list)
        if code.python:
            return found
        for match in HANDED.finditer(code.bare):
            found[match["name"]].append((match.end(), None))
        for whole in WHOLE.finditer(code.bare):
            found["default"].append((whole.end(), None))
            if code.bare[whole.end():whole.end() + 1] == "{":
                for name, entry in code.entries(whole.end()).items():
                    found[name] += [entry] if entry[0] < entry[1] else []
        for listed in LISTED.finditer(code.bare):
            if not FROM.match(code.bare, code.end(listed.start("open")) + 1):
                for start, end in code.parts(listed.start("open")):
                    if (one := IMPORTED.match(code.bare, start, end)) and one["alias"]:
                        found[one["alias"]].append((start, start + len(one["name"])))
        return found

    def _in(self, file: str, words: list[str], member: bool, steps: int) -> list[Place]:
        """What a file itself calls so."""
        code, (name, *rest) = self.read(file), words
        found: list[Place] = []
        if name not in code.bare:
            return found
        for at in self._written(file, code, name, member):
            given = GIVEN.match(code.bare, at) if not CLASS.match(code.bare, at) else None
            plain = NAMED.match(code.bare, given.end()) if given else None
            if given and (rest or plain and not plain["open"] and not FUNCTION.match(code.bare, given.end())):
                found += self._value(file, given.end(), None, rest, steps)
            else:
                found += self._inside(file, at, rest, steps) if rest else [(file, at)]
        if found:
            return found
        for start, own in self._pulled(file).get(name, ()):
            found += self._value(file, start, None, [own, *rest], steps)
        if rest and not found:
            if made := re.search(rf"\b(?:this|self)\s*\.\s*{re.escape(name)}\s*(?::[^=\n]+)?=(?!=)\s*", code.bare) if member else None:
                return self._value(file, made.end(), None, rest, steps)
            if kind := self._typed(file, name, member):
                return [place for other, at in self.places([kind], file, steps=steps) for place in self._inside(other, at, rest, steps)]
        return found

    @functools.cache
    def _typed(self, file: str, name: str, member: bool) -> str:
        """The type that a file writes behind a name: `orders: OrderService`, and of a `member` also `private readonly orders: OrderService`."""
        bare, front = self.read(file).bare, MEMBER if member else ALONE
        found = (typed for typed in re.finditer(rf"{re.escape(name)}\s*[?!]?\s*:\s*(?P<kind>[A-Z][\w$]*)", bare) if front.search(bare, max(0, typed.start() - 100), typed.start()))
        return typed["kind"] if (typed := next(found, None)) else ""

    def _written(self, file: str, code: Code, name: str, member: bool) -> list[int]:
        """Where a file writes a function, class or value of this name, in a class where that is asked for and outside of any where not."""
        found = [at for at in self.written(name, file) if self._belongs(code, at) == member]
        if not found and code.python and not member:
            found = [match.start() for match in re.finditer(rf"^{re.escape(name)}\s*(?::[^=\n]+)?=(?!=)", code.bare, re.MULTILINE)]
        return found

    @staticmethod
    def _belongs(code: Code, at: int) -> bool:
        """Whether a function stands in a class or an object, so that its name alone does not reach it."""
        return _constants.block_around(code, at)[2].startswith("class") if code.python else code.bare[at] in " \t"

    @functools.cache
    def _pulled(self, file: str) -> Mapping[str, list[tuple[int, str]]]:
        """Out of what a script takes each name, `const { remove: name } = makeOrders(db)`, and what it is called there."""
        code, found = self.read(file), defaultdict(list)
        for match in PULLED.finditer(code.bare):
            close = code.end(match.start("open"))
            given = GIVEN.match(code.bare, close + 1)
            for one in IMPORTED.finditer(code.bare, match.end(), close) if given else ():
                found[one["alias"] or one["name"]].append((given.end(), one["name"]))
        return found

    def _value(self, file: str, start: int, end: int | None, rest: list[str], steps: int) -> list[Place]:
        """What an expression stands for, or what it has under the names that follow it."""
        if steps <= 0:
            return []
        code = self.read(file)
        bare, end = code.bare, end if end is not None else start + len(code.block(start, len(code.bare)))
        if bare[start:start + 1] == "{":
            return self._entry(file, code, start, rest, steps - 1) if rest else []
        if FUNCTION.match(bare, start, end):
            return self._inside(file, start, rest, steps - 1) if rest else [(file, start)]
        if CLASS.match(bare, start, end):
            return self._inside(file, start, rest, steps - 1) if rest else [(file, start)]
        named = NAMED.match(bare, start, end)
        if not named:
            return []
        words = WORD.findall(named["word"])
        if not named["open"]:
            return self.places([*(words[1:] if words[0] in SELF else words), *rest], file, words[0] in SELF, steps - 1) if not bare[named.end():end].strip(" \t\n;,)") else []
        spans = code.parts(named.start("open"))
        if words[-1] in ("require", "import") and spans:
            after = re.compile(r"\s*\)\s*\.\s*([\w$]+)").match(bare, spans[0][1])
            return self._from(self.modules.script(code.text[slice(*spans[0])].strip("\"'`"), file), after[1] if after else "default", rest, file, steps - 1)
        if not rest:
            return [(file, start)]  # `wrap(list)`: what stands there says what comes first and what answers.
        if words[-1] == "freeze" and spans:
            return self._value(file, spans[0][0], spans[0][1], rest, steps - 1)
        return [place for other, at in self.places(words, file, steps=steps - 1) for place in self._inside(other, at, rest, steps - 1)]

    def _entry(self, file: str, code: Code, opening: int, words: list[str], steps: int) -> list[Place]:
        """What an object has under a name."""
        if entry := code.entries(opening).get(words[0]):
            return self._value(file, *entry, words[1:], steps) if entry[0] < entry[1] else self.places(words, file, steps=steps)
        return [place for start, end in code.parts(opening) if code.bare.startswith("...", start) for place in self._value(file, start + 3, end, words, steps)]

    def _inside(self, file: str, at: int, words: list[str], steps: int) -> list[Place]:
        """The function of a class, or of what a function hands back, that these names lead to."""
        if steps <= 0:
            return []
        code = self.read(file)
        start = code.bare.rfind("\n", 0, at) + 1 if code.python else at
        end = start + len(code.block(at, len(code.bare)))
        if kind := CLASS.match(code.bare, at):
            if len(words) == 1 and (found := [(file, place) for place in self.written(words[0], file) if at < place < end]):
                return found
            bases = [base.split(".") for base in re.findall(r"[\w$.]+", kind["base"] or re.sub(r"\w+\s*=[^,]*", "", kind["bases"] or ""))]
            return next(filter(None, ([place for other, below in self.places(base, file, steps=steps - 1) for place in self._inside(other, below, words, steps - 1)] for base in bases)), [])
        return next(filter(None, (self._entry(file, code, match.start("open"), words, steps - 1) for match in RETURNED.finditer(code.bare, at, end))), [])
