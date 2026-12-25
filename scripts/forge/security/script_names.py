"""Follow a name of a script or of Python to the function or class that it stands for, as far as the project's own files prove it.

Each step takes a form that is known for certain: an import and what the other file hands out, an entry of an object, a member of a class, what one `return`
gives, the type of a parameter. Every other form ends in `Unsure`, and whoever asked says that the code was not found. A function of the same name elsewhere,
or the first of two values, is never taken for the one that is meant: what it checks says nothing about that one."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping
import functools
import re

from . import constants as _constants
from . import meanings as _meanings
from .meanings import Unsure
from .module_files import IMPORTED, ModuleFiles
from .scanned_code import Code

Place = tuple[str, int]  # A file and where in it.
STEPS = 16  # From file to file, and from a name to what it is given.
SELF = frozenset({"this", "self", "cls"})
WHOLE = re.compile(r"\bexport\s+default\s+|\bmodule\.exports\s*=(?!=)\s*")
EXPORTS = re.compile(r"(?<![\w$.])(?:export\s+(?:(?P<function>(?:async\s+)?function\b\s*\*?\s*(?P<named>[\w$]+))|(?:const|let|var|(?:abstract\s+)?class)\s+(?P<name>[\w$]+)|(?P<default>default)\b(?:\s+(?:async\s+)?(?:function|class)\s+(?P<its>[\w$]+))?"
                     r"|(?P<taken>const\s*)?(?P<list>\{))|(?:module\.)?exports\.(?P<common>[\w$]+)\s*=(?!=)|(?:exports\s*=\s*)?module\.exports\s*(?:=\s*exports\s*)?(?P<whole>=)(?!=))")
HANDS = re.compile(r"(?<![\w$.])(?:module\s*\.\s*)?exports\b(?!\s*(?:\.\s*[\w$]+(?!\s*(?:[-+*/|&?]{1,2}=|\+\+))|=(?!=)))|[(,]\s*module\s*[,)]")  # Any other way in which a file hands something out: `Object.assign(module.exports, …)`.
FROM = re.compile(r"\s*from\b")
FUNCTION = re.compile(r"(?:async\b\s*)?(?:function\b|\([^()]*(?:\([^()]*\)[^()]*)*\)\s*(?::[^={}]*)?(?:=>|\{)|[\w$]+\s*=>)|lambda\b")
CLASS = re.compile(r"(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\b\s*(?!extends\b)(?P<name>[\w$]*)\s*(?:<[^{]*?>\s*)?(?:\((?P<bases>[^)]*)\)|extends\s+(?P<base>[\w$.]+))?")
NAMED = re.compile(r"(?:await\s+)?(?P<new>new\s+)?(?P<word>[A-Za-z_$][\w$]*(?:\s*[?!]?\.\s*[A-Za-z_$][\w$]*)*)\s*(?:<[^()]*>\s*)?(?P<open>\()?")
TYPE = re.compile(r"\s*(?:!|(?:as|satisfies)\b[^;,()]*)?\s*;?\s*\Z")  # What can follow a value of TypeScript and changes nothing: `as const`.
WORD = re.compile(r"[A-Za-z_$][\w$]*")
ALONG = re.compile(r"(?:\s*[?!]?\.\s*[A-Za-z_$][\w$]*)*")
ASSIGNS = re.compile(r"\b(?:assign|extend|merge|defineProperty|setattr)\(\s*\Z")
BLANK = re.compile(r"\s*")
BEGINS = re.compile(r"(?:\basync\s+)?\b(?:class|def|function\s*\*?|const|let|var)\s*\Z")  # What stands in front of a name that is declared.
KIND = re.compile(r"\s*[?!]?\s*:\s*(?P<kind>[A-Z][\w$]*)(?=\s*(?:[,;)=\n]|\Z))")
KEPT = re.compile(r"(?<![\w$.])(?:private|public|protected|readonly)\s+\Z")
FIELD = re.compile(r"(?:^|[;{}\n])\s*(?:@[\w$.]+(?:\([^()]*\))?\s*)*(?P<marks>(?:(?:private|public|protected|readonly|static|declare|override|async|abstract|accessor|get|set)\s+|\*\s*)*)\Z")
ANYTHING = re.compile(r"\bthis\s*\[[^\]\n]*\]\s*=(?!=)|\bassign\(\s*this\b|\bsetattr\(\s*self\b|\bself\s*\.\s*__dict__\b")  # What can give a class a member of any name.
ALL = re.compile(r"^__all__\s*(?::[^=\n]+)?=\s*[\[(](?P<names>[^\])]*)[\])][ \t]*$", re.MULTILINE)
BASED = re.compile(r"\bextends\s+(?:[\w$]+\.)*([\w$]+)|^[ \t]*class\s+\w+\s*\(([^)]*)\)", re.MULTILINE)


class ScriptNames:
    """The names of a project's scripts and Python files. `read` gives a file's code."""

    def __init__(self, modules: ModuleFiles, read: Callable[[str], Code]) -> None:
        self.modules, self.read = modules, read

    def place(self, words: list[str], near: str, member: bool = False, at: int | None = None) -> Place:
        """Where the function or class is written that a file calls so at a place of it, or at its top. A `member` is one of the class around the place, as in
        `this.list`."""
        return self._sure(self._member(near, words, at, STEPS) if member else self._name(near, words, at, STEPS), words)

    def exported(self, file: str, name: str) -> Place:
        """Where the function or class is written that a script gives others under a name."""
        return self._sure(self._out(file, name, [], STEPS), [name])

    @staticmethod
    def _sure(found: Place | None, words: list[str]) -> Place:
        if not found:
            raise Unsure(".".join(words))
        return found

    def _name(self, file: str, words: list[str], at: int | None, steps: int) -> Place | None:
        """What a name, and what follows it, stands for at a place of a file or at its top. None where the file has nothing of that name."""
        code, (name, *rest) = self.read(file), words
        if steps <= 0:
            raise Unsure(name)
        given = _meanings.meaning(code, name, at)
        starred = self._starred(file, name, rest, given.start if given else 0, steps - 1) if code.python and (not given or (given.first, given.last) == _meanings.WHOLE) else None
        if given and starred:
            raise Unsure(name)
        if not given:
            return starred
        if rest and any(words[1:1 + len(changed)] == list(changed) for changed in self._changed(file, name)):
            raise Unsure(".".join(words))
        if given.how == "imported":
            dotted = next((cut for cut in range(len(words), 1, -1) if ".".join(words[:cut]) in self.modules.imports(file)), 1)  # `import shop.admin.views`
            source = self.modules.imports(file)[".".join(words[:dotted])] if dotted > 1 else self.modules.imported(file, name, given.start)
            if not source:
                raise Unsure(name)
            whole = re.compile(r"\s*=\s*require\b").match(code.bare, given.end)  # `import orders = require("./orders")`
            return self._from(source[0], "require" if whole else source[1], words[dotted:], file, steps - 1)
        if given.how == "taken" and (value := _meanings.taken_from(code, given.start)):
            return self._value(file, value[0], code.until(value[0]), [value[1], *rest], steps - 1)
        begins = found.start() if (found := BEGINS.search(code.bare, max(0, given.start - 40), given.start)) else given.start
        if given.how == "declared":
            return self._of(file, begins, rest, steps - 1) if rest else (file, begins)
        if given.how == "assigned" and (start := _constants.value(code, given.end)) is not None:
            return self._value(file, start, code.until(start), rest, steps - 1, begins)
        if rest and (kind := KIND.match(code.bare, given.end)):
            return self._typed(file, kind["kind"], given.start, rest, steps - 1)
        raise Unsure(name)

    @functools.cache
    def _changed(self, file: str, name: str) -> set[tuple[str, ...]]:
        """What a file gives another value behind a name: `list` with `orders.list = open`, and all of it, (), with `orders[name] = …` or `Object.assign(orders, …)`."""
        code, found = self.read(file), set()
        for start in (one for one in code.words.get(name, ()) if code.bare[one - 1:one] != "."):
            along = ALONG.match(code.bare, start + len(name))
            words, index = tuple(WORD.findall(along[0])), code.closing.get(along.end()) if code.bare[along.end():along.end() + 1] == "[" else None
            if _meanings.GIVES.match(code.bare, along.end() if index is None else index + 1) and (words or index is not None):
                found.add(words)
            elif ASSIGNS.search(code.bare, max(0, start - 40), start):
                found.add(())
        return found

    def _member(self, file: str, words: list[str], at: int | None, steps: int) -> Place | None:
        """What `this.list` or `self.orders.list` stands for at a place: what the class or the object around it has under these names."""
        code = self.read(file)
        if at is None:
            return None
        if code.python:
            start, _, header = _constants.holder_around(code, at)
            return self._held(file, start + len(BLANK.match(code.bare, start)[0]), words, steps) if header else None
        for opening in (one for one in code.around(at) if code.bare[one] == "{"):
            if held := _meanings.CLASSED.search(code.bare, max(0, opening - 300), opening):
                return self._held(file, held.start(), words, steps)
            above = next((one for one in code.around(opening) if code.bare[one] == "{"), None)
            whose = above is not None and (_meanings.CLASSED.search(code.bare, max(0, above - 300), above) or _constants.VALUE.search(code.bare, max(0, above - 40), above))
            if _constants.VALUE.search(code.bare, max(0, opening - 40), opening) and words[0] in code.entries(opening):
                return self._entry(file, opening, words, steps)
            if not whose and not re.search(r"=>\s*\Z", code.bare[max(0, opening - 40):opening]) and re.search(r"\bfunction\b[^{};]*\Z", code.bare[max(0, opening - 200):opening]):
                break  # Which has a `this` of its own.
        raise Unsure(words[0])

    @functools.cached_property
    def _extended(self) -> set[str]:
        """The names of the classes that another one of the project extends, and which that can change."""
        found: set[str] = set()
        for file in self.modules.code:
            for match in BASED.finditer(self.modules.code[file]) if file.endswith((".py", *_constants.SCRIPTS)) else ():
                found.update([match[1]] if match[1] else re.findall(r"\w+(?=\s*(?:,|\[|\Z))", match[2] or ""))
        return found

    def _typed(self, file: str, kind: str, at: int, words: list[str], steps: int) -> Place | None:
        """What a value of a type has under these names, where the type is a class that no other one extends."""
        there = self._sure(self._name(file, [kind], at, steps - 1), [kind])
        return self._held(*there, words, steps - 1)

    def _held(self, file: str, at: int, words: list[str], steps: int, exact: bool = False) -> Place | None:
        """What a class has under these names, None where it certainly has nothing of the first. It is `exact` where nothing else can be meant than this class, as
        in `new Orders()`, and not one that extends it."""
        code, (name, *rest) = self.read(file), words
        own = CLASS.match(code.bare, at)
        if steps <= 0 or not own or not exact and (not own["name"] or own["name"] in self._extended):
            raise Unsure(name)
        begins = at if code.python else code.bare.find("{", own.end())
        if not code.python and begins not in code.closing:
            raise Unsure(name)
        end, odd = self._class(file, at, begins)
        given = self._members(code, begins, end, name)
        if odd or own["name"] and any(changed in ((), (name,), ("prototype",), ("prototype", name)) for changed in self._changed(file, own["name"])):
            raise Unsure(name)
        if values := [one for one in given if one[0] != "kind"]:
            how, start = values[0]
            if len(values) > 1 or how == "method" and rest or how == "":
                raise Unsure(name)
            return (file, start) if how == "method" else self._value(file, start, code.until(start), rest, steps - 1)
        if given:
            kind = KIND.match(code.bare, given[0][1])
            if len(given) > 1 or not kind or not rest:
                raise Unsure(name)
            return self._typed(file, kind["kind"], at, rest, steps - 1)
        bases = [own["base"]] if own["base"] else [base for part in (own["bases"] or "").split(",") if (base := re.sub(r"\[.*", "", part).strip()) and "=" not in base and base not in ("object", "ABC")]
        for base in bases:
            above = self._sure(self._name(file, base.split("."), at, steps - 1), [base])
            if found := self._held(*above, words, steps - 1, True):
                if len(bases) > 1 and any(self._holds(file, other, words, at, steps - 1) != found for other in bases if other != base):
                    raise Unsure(name)
                return found
        return None

    @functools.cache
    def _class(self, file: str, at: int, begins: int) -> tuple[int, bool]:
        """Where a class ends, and whether something in it can give it a member of any name."""
        code = self.read(file)
        end = _meanings.python_block(code, code.bare.rfind("\n", 0, at) + 1, at) if code.python else code.closing[begins]
        return end, bool(ANYTHING.search(code.bare, begins, min(end, len(code.bare))))

    def _holds(self, file: str, base: str, words: list[str], at: int, steps: int) -> Place | None:
        """What another of several classes that one extends has under these names."""
        above = self._sure(self._name(file, base.split("."), at, steps - 1), [base])
        return self._held(*above, words, steps - 1, True)

    @staticmethod
    def _members(code: Code, begins: int, end: int, name: str) -> list[tuple[str, int]]:
        """What a class gives a name in it: a `method`, a `value` or only a `kind`, each with where that begins, or "" for what is not read."""
        found = []
        for start in (one for one in code.words.get(name, ()) if begins < one < end):
            after, line = start + len(name), code.bare.rfind("\n", 0, start) + 1
            value = _constants.value(code, after)
            if own := re.compile(r"(?<![\w$.])(?:this|self|cls)\s*\.\s*\Z").search(code.bare, max(0, start - 20), start):
                if value is not None and not re.compile(rf"this\s*\.\s*{re.escape(name)}\s*\.\s*bind\(\s*this\s*\)").match(code.bare, value):
                    found.append(("value", value))
                elif value is None and (_meanings.GIVES.match(code.bare, after) or re.search(r"[\[,(]\s*\Z", code.bare[line:own.start()]) and re.compile(r"[^\n;(){}]*\]\s*=(?!=)").match(code.bare, after)):
                    found.append(("", start))
            elif code.python:
                if _constants.block_around(code, start)[0] == code.bare.rfind("\n", 0, begins) + 1 and next(code.around(start), -1) < begins:
                    made = re.fullmatch(r"\s*(?:async\s+)?def\s+", code.bare[line:start])
                    if made and not re.search(r"@(?:\w+\.)*(?:property|cached_property|overload|\w+\.setter)\b", code.bare[_first(code, line):line]):
                        found.append(("method", line + len(BLANK.match(code.bare, line)[0])))
                    elif made or not code.bare[line:start].strip():
                        found.append(("", start) if made or value is None and _meanings.GIVES.match(code.bare, after) else ("value", value) if value is not None else ("kind", after))
            elif next((one for one in code.around(start) if code.bare[one] == "{"), None) == begins and next(code.around(start)) == begins:
                if marks := FIELD.search(code.bare, max(begins, start - 300), start):
                    opened = re.compile(r"\s*\??\s*(?:<[^(){};]*>\s*)?\(").match(code.bare, after)
                    if opened or value is not None or KIND.match(code.bare, after):
                        odd = re.search(r"\b(?:get|set|abstract)\b", marks["marks"])
                        found.append(("", start) if odd else ("method", start) if opened else ("value", value) if value is not None else ("kind", after))
                    elif re.compile(r"\s*[?!]?\s*:").match(code.bare, after):
                        found.append(("", start))
            elif KEPT.search(code.bare, max(0, start - 30), start):
                found.append(("kind", after))
        return found

    def _of(self, file: str, at: int, words: list[str], steps: int) -> Place | None:
        """What stands under these names in a class, `Orders.list`."""
        if CLASS.match(self.read(file).bare, at):
            return self._held(file, at, words, steps, True)
        raise Unsure(words[0])

    def _given(self, file: str, at: int, words: list[str], steps: int) -> Place | None:
        """What a call of the function or class that stands here gives under these names: `makeOrders(db).list`."""
        code = self.read(file)
        if CLASS.match(code.bare, at):
            return self._held(file, at, words, steps, True)
        if len(spans := gives_back(code, at)) != 1:
            raise Unsure(words[0])
        return self._value(file, *spans[0], words, steps - 1)

    def _value(self, file: str, start: int, end: int, rest: list[str], steps: int, begins: int | None = None) -> Place | None:
        """What an expression stands for, or what it has under the names that follow it. `begins` says where the name in front of it is declared."""
        code, own = self.read(file), (file, start if begins is None else begins)
        bare, name = code.bare, rest[0] if rest else ""
        if steps <= 0:
            raise Unsure(name)
        if FUNCTION.match(bare, start, end) or CLASS.match(bare, start, end):
            if rest and CLASS.match(bare, start, end):
                return self._held(file, start, rest, steps - 1, True)
            if rest:
                raise Unsure(name)
            return own
        if bare[start:start + 1] in ("{", "["):
            if not TYPE.match(bare, code.end(start) + 1, end) or rest and (code.python or bare[start] == "[") or not rest and bare[start] == "{":
                raise Unsure(name)
            return self._entry(file, start, rest, steps - 1) if rest else own
        named = NAMED.match(bare, start, end)
        if not named:
            raise Unsure(name)
        words, opening = WORD.findall(named["word"]), named.start("open")
        member = words[0] in SELF
        if not named["open"]:
            if named["new"] or not TYPE.match(bare, named.end("word"), end):
                raise Unsure(name)
            follow = self._member if member else self._name
            return follow(file, [*words[member:], *rest], start, steps - 1)
        spans, close = code.parts(opening), code.end(opening)
        if words[-1] in ("require", "import") and len(words) == 1 and len(spans) == 1 and bare[spans[0][0]] in "\"'`":
            after = re.compile(r"\s*\.\s*([\w$]+)").match(bare, close + 1, end)
            if not TYPE.match(bare, after.end() if after else close + 1, end):
                raise Unsure(name)
            module = self.modules.script(code.text[slice(*spans[0])].strip("\"'`"), file)
            return self._from(module, "" if words[-1] == "import" else "require", [*([after[1]] if after else []), *rest], file, steps - 1)
        if not TYPE.match(bare, close + 1, end):
            raise Unsure(name)
        if words[-1] == "bind" and len(words) > 1 + member and not named["new"]:
            follow = self._member if member else self._name
            return follow(file, [*words[member:-1], *rest], start, steps - 1)
        if not rest:
            return own  # `wrap(list)`: what stands there says what comes first and what answers.
        if words == ["Object", "freeze"] and len(spans) == 1:
            return self._value(file, *spans[0], rest, steps - 1)
        if member:
            raise Unsure(name)
        there = self._sure(self._name(file, words, start, steps - 1), words)
        if named["new"] and not CLASS.match(self.read(there[0]).bare, there[1]):
            raise Unsure(name)
        return self._given(*there, rest, steps - 1)

    def _entry(self, file: str, opening: int, words: list[str], steps: int) -> Place | None:
        """What an object has under a name, None where it certainly has nothing of it."""
        code, (name, *rest), found, spread = self.read(file), words, [], []
        for number, (start, end) in enumerate(code.parts(opening)):
            key = re.compile(r"(?P<async>async\s+)?[\"']?(?P<name>[\w$]+)[\"']?\s*(?P<sign>[:(]|\Z)").match(code.text, start, end)
            if code.bare.startswith("...", start):
                spread.append((number, start + 3, end))
            elif not key:
                raise Unsure(name)  # `[name]: …`, `get list() {`
            elif key["name"] == name:
                found.append((number, start, key.end() if key["sign"] == ":" else start, end))
        if len(found) > 1 or found and any(one[0] > found[0][0] for one in spread) or not found and len(spread) > 1:
            raise Unsure(name)
        if not found:
            return self._value(file, *spread[0][1:], words, steps - 1) if spread else None
        _, start, value, end = found[0]
        value = BLANK.match(code.bare, value).end()
        if value == start and end - start > len(name):  # `list(req, res) {`
            if rest:
                raise Unsure(name)
            return file, start
        return self._value(file, value, end, rest, steps - 1) if value != start else self._name(file, words, start, steps - 1)

    def origin(self, file: str, name: str) -> tuple[str, str]:
        """The file in which a name that this one uses is given its value, and what it is called there."""
        for _ in range(STEPS):
            module, own = self.modules.imports(file).get(name, ("", ""))
            if not own or not (other := self.modules.file(module, file)):
                break
            file, name = next(((one, given) for one in self._handing(other) if (given := self._gives(one, own))), (other, own))
        return file, name

    @functools.cache
    def _handing(self, file: str) -> list[str]:
        """A file and all whose names it hands on as if they were its own."""
        found = [file]
        for one in found:
            found += dict.fromkeys(other for star in self.modules.stars(one) if (other := self.modules.file(star, one)) and other not in found)
        return found

    def _gives(self, file: str, name: str) -> str:
        """What a file itself calls what it hands out under a name, or nothing where it has none of that name."""
        code = self.read(file)
        if code.python:
            return name if any((one.first, one.last) == _meanings.WHOLE for one in _meanings.mentions(code, name)) else ""
        handed = self._handed(file)
        if spans := handed.get(name) or (handed.get("=") if name == "default" else ()):
            named = NAMED.match(code.bare, *spans[0][:2])
            return named["word"] if named and named["word"].isidentifier() and not named["open"] else name
        if (whole := handed.get("=")) and code.bare[whole[0][0]:whole[0][0] + 1] == "{" and (entry := code.entries(whole[0][0]).get(name)):
            named = NAMED.match(code.bare, *entry) if entry[0] < entry[1] else None
            return named["word"] if named and named["word"].isidentifier() and not named["open"] else name
        return name if name in self.modules.exported(file) else ""

    def _from(self, module: str, own: str, rest: list[str], near: str, steps: int) -> Place | None:
        """What another module has under a name, and under the names that follow it: "" is the module itself, "default" what a script hands out as a whole."""
        name = own or (rest[0] if rest else module)
        if steps <= 0:
            raise Unsure(name)
        file = self.modules.file(module, near)
        if near.endswith(".py"):
            inner = self.modules.file(f"{module}/{own}", near) if own else None  # `from shop import orders`
            found = self._out(file, own, rest, steps - 1) if file and own and file != near else None
            if found or not inner:
                return found if own else self._out(self._sure((file, 0) if file else None, [name])[0], name, rest[1:], steps - 1) if rest else None
            return self._out(inner, rest[0], rest[1:], steps - 1) if rest else None
        if not file:
            raise Unsure(name)
        if own == "require":
            own = "default" if self._handed(file).get("=") else ""
            if not own and not rest:
                raise Unsure(name)
        return self._out(file, own, rest, steps - 1) if own else self._out(file, rest[0], rest[1:], steps - 1) if rest else None

    def _out(self, file: str, name: str, rest: list[str], steps: int, further: bool = True) -> Place | None:
        """What a file gives others under a name, None where it certainly gives nothing of that name. `further` also what it hands on of others as a whole."""
        if steps <= 0:
            raise Unsure(name)
        code = self.read(file)
        if code.python:
            return self._name(file, [name, *rest], None, steps - 1)
        handed, handed_on = self._handed(file), self.modules.exported(file).get(name)
        given, whole = handed.get(name, []), handed.get("=", [])
        if self._hands(file) or len(given) + bool(handed_on) > 1 or len(whole) > 1 or whole and given:
            raise Unsure(name)
        if given:
            start, end, top = given[0]
            return self._name(file, [code.bare[start:end], *rest], None, steps - 1) if top else self._value(file, start, end, rest, steps - 1)
        if handed_on:
            return self._from(*handed_on, rest, file, steps - 1)
        if whole:
            return self._value(file, *whole[0][:2], rest if name == "default" else [name, *rest], steps - 1)
        if name == "default":  # `import orders from "./orders"` can also give what the file hands out with `exports.list = …`.
            return self._out(file, rest[0], rest[1:], steps - 1) if rest and rest[0] in handed and "exports." in code.bare else None
        found = {place for other in self._handing(file)[1:] if (place := self._out(other, name, rest, steps - 1, False))} if further else set()
        if len(found) > 1:
            raise Unsure(name)
        return found.pop() if found else None

    @functools.cache
    def _hands(self, file: str) -> bool:
        """Whether a script hands out something in a way that `_handed` does not read."""
        return bool(HANDS.search(self.read(file).bare))

    def _starred(self, file: str, name: str, rest: list[str], behind: int, steps: int) -> Place | None:
        """What a file of Python takes under a name with a `from shop.views import *` behind a place."""
        found = set()
        for star in self.modules.stars(file, behind):
            other = self.modules.file(star, file)
            if not other or steps <= 0:
                raise Unsure(name)
            text = self.read(other).text
            listed = ALL.search(text)
            if "__all__" in text and (not listed or text.count("__all__") > 1):
                raise Unsure(name)
            if re.search(rf"[\"']{re.escape(name)}[\"']", listed["names"]) if listed else not name.startswith("_"):
                found.add(self._name(other, [name, *rest], None, steps - 1))
        found.discard(None)
        if len(found) > 1:
            raise Unsure(name)
        return found.pop() if found else None

    @functools.cache
    def _handed(self, file: str) -> Mapping[str, list[tuple[int, int, bool]]]:
        """Where a script says what it hands out, by its name there, and whether a name of its top stands there: `export function add`, `exports.add = wrap(add)`
        and `export { addUser as add }`. "default" is what `export default` gives, "=" what `module.exports =` does."""
        code, found = self.read(file), defaultdict(list)
        for match in EXPORTS.finditer(code.bare):
            if match["list"]:
                opening = match.start("list")
                for start, end in code.parts(opening) if not FROM.match(code.bare, code.end(opening) + 1) else ():
                    if one := IMPORTED.match(code.bare, start, end):
                        found[one["alias"] or one["name"]].append((*one.span("alias" if match["taken"] and one["alias"] else "name"), True))
            elif name := match["named"] or match["name"] or match["its"]:
                found["default" if match["its"] else name] = [(*match.span("named" if match["named"] else "name" if match["name"] else "its"), True)]
            else:
                start = BLANK.match(code.bare, match.end("default") if match["default"] else match.end()).end()
                found["default" if match["default"] else "=" if match["whole"] else match["common"]].append((start, code.until(start), False))
        return found


def gives_back(code: Code, at: int) -> list[tuple[int, int]]:
    """From where to where each expression goes that the function which begins here gives back, without those of the functions in it."""
    named = None if FUNCTION.match(code.bare, at) or code.bare.startswith("async def", at) else re.compile(r"(?:(?:const|let|var)\s+)?[\w$]+").match(code.bare, at)
    start = at if not named or (given := _constants.value(code, named.end())) is None else given
    if arrow := re.compile(r"(?:async\s*)?(?:[\w$]+|\((?:[^()]|\([^()]*\))*\)\s*(?::[^={}]*)?)\s*=>\s*(?!\{)").match(code.bare, start):
        if code.bare[arrow.end():arrow.end() + 1] != "(" or FUNCTION.match(code.bare, arrow.end()):
            return [(arrow.end(), code.until(arrow.end()))]
        return [(arrow.end() + 1, code.end(arrow.end()))]
    if code.python:
        body = code.bare.rfind("\n", 0, start) + 1
        end = _meanings.python_block(code, body, start)
    elif (opening := _body(code, start)) is None:
        raise Unsure(code.bare[at:at + 40])
    else:
        body, end = opening, code.closing[opening]
    found = [BLANK.match(code.bare, match.end()).end() for match in re.compile(r"(?<![\w$.])(?:return|yield)\b").finditer(code.bare, body, min(end, len(code.bare)))
             if (_constants.block_around(code, match.start())[0] if code.python else _meanings.function_around(code, match.start())[0]) == body]
    return [(begins, code.until(begins)) for begins in found]


def _first(code: Code, line: int) -> int:
    """Where the decorators begin that stand right above a line."""
    while line and code.bare[(above := code.bare.rfind("\n", 0, line - 1) + 1):line].lstrip().startswith("@"):
        line = above
    return line


def _body(code: Code, start: int) -> int | None:
    """Where the body of the function opens that begins here."""
    if alone := re.compile(r"(?:async\s+)?[\w$]+\s*=>\s*(?=\{)").match(code.bare, start):
        return alone.end() if alone.end() in code.closing else None
    takes = re.compile(r"(?:async\s+)?(?:function\b\s*\*?\s*)?[\w$]*\s*(?:<[^(){};]*>\s*)?(?=\()").match(code.bare, start)
    at = _meanings.behind(code, code.closing[takes.end()] + 1) if takes and takes.end() in code.closing else -1
    while at >= 0 and (step := re.compile(r"[;{(\[]").search(code.bare, at)) and step[0] != ";":
        after = _meanings.behind(code, code.closing.get(step.start(), len(code.bare)) + 1)
        if step[0] == "{" and code.bare[after:after + 1] not in tuple("{>|&[="):
            return step.start()
        at = after
    return None
