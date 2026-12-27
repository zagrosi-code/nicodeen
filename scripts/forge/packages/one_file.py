"""What one file sets, reads and installs, where another one may give it a value or take one from it."""

from __future__ import annotations

import bisect
import contextlib
import functools
import itertools
import json
import posixpath
import re
import shlex
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator

from . import beside_manifests as _beside
from . import command_lines as _lines
from . import named_registries as _registries

JOINED = _lines.JOINED
IMAGE = re.compile(r"(?i)(?:docker|container)file(?:[-.][^/]*)?$")
MADE = re.compile(r"(?i)(?:makefile|justfile|\.mk)$")
ARGUMENTS = ("args", "build_args", "build_arg", "buildArgs")  # What the arguments of an image are called where somebody has it built.
TABLE = re.compile(r"(?m)^[ \t]*\[(?:[\w-]+\.)*args\]([^\[]*)")  # The same as a table in TOML.
ALL = ("@", "*", "OPTARG", "args")  # What a script calls the words that it is called with, and any single one of them.
WORDS = {*"123456789", *ALL}
# A name that a file leaves to others, although it has a value for it: an argument of an image, `?=` of make, or a test whether it is set.
LEFT = re.compile(r"""\bARG[ \t]+(\w+)|(?<![\w.$-])(\w+)[ \t]*\?=|-[zn][ \t]+["']?\$\{?(\w+)|\b(?:ifn?def|defined)[ \t]+(\w+)""")
NEXT = re.compile(rf"""(?<![ \t{JOINED},{{])[ \t{JOINED},{{]+(?:--?[\w-]+[= \t]+)?["']?[A-Za-z_][\w.-]*["']?[ \t]*(?:=(?!=)|:[ \t])""")  # Where the next name is set on a line.
_FLAT = r"[^()\n]*"
_DEEP = rf"{_FLAT}(?:\({_FLAT}(?:\({_FLAT}(?:\({_FLAT}\){_FLAT})*\){_FLAT})*\){_FLAT})*"  # With up to three pairs of brackets inside each other, as in `print(json.load(open("a.json")))`.
READS = re.compile(rf"(?:(?<!\$)\$+|<)\(({_DEEP})|`([^`\n]*)`|<[ \t]*([^\s<>(;|&]+)")  # What a command in the words of another one reads.
KEEPS = re.compile(r"(?i)\bget-content\b|\bfor[ \t]+/f\b")  # Where all of a line is about the value.
WRITES = re.compile(r"GITHUB_(?:ENV|OUTPUT)|BASH_ENV|set-(?:env|output)|setvariable|exportVariable|setOutput")  # By this, a workflow goes on with a value.
ASIDE = ("cache_dependency_path", "changes", "exclude", "exists", "files", "filters", "key", "paths", "paths_ignore", "restore_keys", "sparse_checkout")  # Below these, a workflow only lists paths.
COPIES = re.compile(r"[ \t]*(?:COPY|ADD)\b")  # A line of an image that only names a file.
PARTS = re.compile(r";|&&|\|\|")
# A line that sets a variable for all that follows, unlike `[ "$CI" ] && TOOLS=ruff` and `TOOLS=ruff ./setup.sh`.
SURE = rf"""[ \t]*(?:- +)?(?:(?:ARG|declare|ENV|env|export|for|local|readonly|set|setenv|typeset)\b[^=\n]*?)?["']?\$?(?:env:)?%s\b(?!=(?:[^\s"']|"[^"\n]*"|'[^'\n]*')*[ \t{JOINED}]+[^\s#;&|])"""
KEY = r"""[ \t]*(?:- +)?["']?%s["']?[ \t]*:(?!=)"""  # One that does so in YAML, for the step or the job that it stands in.
# A line that begins a branch, a loop, a function or a list, and one that ends it, since not everybody moves in what stands between them.
OPENS = re.compile(r"(?!.*(?:\b(?:fi|done|esac)\b|\}[ \t]*$))[ \t]*(?:if|ifn?eq|ifn?def|for|while|until|case|else|elif)\b|.*[({][ \t]*$|[ \t]*[^()\s][^()]*\)[ \t]*$")
CLOSES = re.compile(r"[ \t]*(?:(?:fi|done|esac|endif|else|elif)\b|[)}]|;;)")
FUNCTION, SEVERAL = re.compile(r"(?m)^([ \t]*)(?:function[ \t]+)?([\w-]+)[ \t]*\(\)[^\n]*"), re.compile(r"""\w<<["']?(\w+)""")  # Where a function of a script begins, and a value for GitHub that goes on up to this word.
ALIAS, ANCHOR = re.compile(r"(?<=\s)\*([\w-]+)"), re.compile(r"(?<=\s)&([\w-]+)")  # Where YAML takes a part from another place, and that place.
LOOP = re.compile(r"\b(?:read|mapfile|readarray)\b[^\n;]{0,300}")  # Where variables get what stands in a file, line by line.
BARE = re.compile(r"(?m)(=[ \t]*)([A-Za-z_]\w*)(?=[ \t]*$)")  # The name of a variable as a bake file writes it.
NEAR, BODY = 1000, 4000  # How many signs around a command may belong to it, and how many lie between the two ends of a loop.
END = sys.maxsize  # A line behind all others.


class File:
    """What a file sets, runs and installs."""

    def __init__(self, name: str, text: str) -> None:
        self.name, self.scripts = name, list[str]()
        if posixpath.basename(name) == "package.json":
            try:
                scripts = json.loads(text)["scripts"]
                self.scripts, text = [f" ({script})" for script in scripts], "\n".join(" ".join(str(line).split()) for line in scripts.values())
            except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
                text = ""
        elif name.endswith(".hcl"):
            text = BARE.sub(r"\1${\2}", text)
        self.commands = _beside.Commands(text, name.endswith((".yml", ".yaml")))
        self.text = self.commands.text
        self.uses, self.said, self.rows, self.looped, self.sources, self.values, self.sure = map(functools.cache, (
            self._uses, self._said, self._rows, self._looped, self._sources, self._values, self._sure))

    @property
    def variables(self) -> _beside.Variables:
        return self.commands.variables

    @functools.cached_property
    def words(self) -> set[str]:
        return set(re.findall(r"\w+", self.text))

    @functools.cached_property
    def spelled(self) -> dict[str, list[str]]:
        """The names that this file sets, by how they are written in small letters."""
        found = defaultdict(list)
        for name in self.variables.setting:
            found[name.lower()].append(name)
        return found

    @functools.cached_property
    def open(self) -> set[str]:
        """The names that this file leaves to others although it may have a value for them. In compose, a key without a value is one."""
        lines, found = [*self.variables.lines, ""], self.commands.given | {name for names in LEFT.findall(self.text) for name in names if name}
        return found | {name for name, places in self.variables.setting.items() if self.commands.yaml and any(
            lines[at].rstrip().endswith(":") and _deep(lines[at + 1]) <= _deep(lines[at]) and not lines[at + 1].lstrip().startswith("- ") for at in places)}

    @functools.cached_property
    def arguments(self) -> set[str]:
        """What somebody who has an image built can say to it."""
        return {name for line in re.findall(r"(?m)^[ \t]*ARG\b(.*)", self.text) for name in re.findall(r"(?:^|\s)(\w+)", line)} if IMAGE.search(self.name) else set()

    @functools.cached_property
    def handed(self) -> set[str]:
        """The names with whose values a workflow goes on that runs this file: the outputs of an action, and what it writes for the steps behind it."""
        lines, found, by_line = self.variables.lines, set[str](), defaultdict(set)
        for name, places in self.variables.setting.items():
            for at in places:
                by_line[at].add(name)
        for at in self.variables.setting.get("outputs", ()):
            below = [index for index, _ in self.variables.value(at) if index > at]
            found.update(name for index in below if _deep(lines[index]) == _deep(lines[below[0]]) for name in by_line[index])
        for at, line in enumerate(lines):
            if WRITES.search(line):  # Code opens that file first and writes later, and a script can write several lines at once.
                found |= not _registries.PROGRAM.search(self.name) and by_line[at] or self.variables.setting.keys()
        return found

    @functools.cached_property
    def aside(self) -> set[int]:
        """The numbers of the lines that only list paths."""
        return self.below(*ASIDE) if self.commands.yaml else set()

    def below(self, *keys: str) -> set[int]:
        """The numbers of the lines that belong to some keys."""
        return {self.variables.numbers[index] for key in keys for at in self.variables.setting.get(key, ()) for index, _ in self.variables.value(at)}

    def place(self, line: int) -> str:
        return f"{self.name}{self.scripts[line - 1] if self.scripts else f':{line}'}"

    def line(self, at: int) -> int:
        """The number of the line in which a sign of the text stands."""
        return 1 + bisect.bisect_left(self.ends, at)

    @functools.cached_property
    def ends(self) -> list[int]:
        """Where the lines of the file end."""
        return [match.start() for match in re.finditer(rf"[\n{JOINED}]", self.text)]

    def begin(self, at: int) -> int:
        """Where the line begins in which a sign of the text stands."""
        return 1 + self.text.rfind("\n", 0, at)

    def _said(self, at: int) -> str:
        """What a line that sets a variable says, up to its end."""
        return " ".join(line for _, line in self.variables.value(at))

    def _rows(self, name: str) -> str:
        """What the lines say that set a variable, each up to its end."""
        return "\n".join(sorted({self.said(at) for at in self.variables.setting.get(name, ())}))

    def _uses(self, name: str) -> set[str]:
        """The variables in the value that this file gives to one, and itself where `+=` only adds to it."""
        rows, word = self.rows(name), rf"(?:env:)?{re.escape(name)}[ \t]*"
        return {*self.variables.used(re.sub(rf"\$({word}=)", r"\1", rows)), *([name] if re.search(rf"\b{word}\+=", rows) else ())}  # PowerShell sets `$TOOLS = "ruff"`.

    @functools.cached_property
    def functions(self) -> dict[str, str]:
        """The functions of a script, each up to the bracket that closes it."""
        found = {}
        for match in FUNCTION.finditer(self.text):
            ends = -1 if match[0].rstrip().endswith("}") else self.text.find(f"\n{match[1]}}}", match.end(), match.end() + BODY)
            found[match[2]] = self.text[match.start():max(ends, match.end())]
        return found

    def read(self, at: int) -> str:
        """The words of the commands by whose output a line sets a variable."""
        line = self.variables.lines[at]
        if KEEPS.search(line):
            return line
        if several := SEVERAL.search(line):
            return "\n".join(itertools.takewhile(lambda below: several[1] not in below, self.variables.lines[at + 1:at + _beside.LONGEST]))
        return "\n".join(map("".join, READS.findall(self.said(at)))) if re.search(r"\$\(|[`<]", line) else ""

    def _sources(self, name: str) -> list[str]:
        """The same for all lines that set it."""
        return list(dict.fromkeys(filter(None, map(self.read, self.variables.setting.get(name, ())))))

    def reads(self) -> Iterator[tuple[_beside.Install, int, list[str]]]:
        """The commands whose words come from somewhere else, each with its line and what this file says about it."""
        for one in self.commands.installs:
            said, text = one.said, one.said.string
            names, found = {used for word, _ in one.words for used in self.variables.used(word)}, []
            if not (said["own"] or said["one"] or said["adds"]):  # Behind a program that is run stand words for that one.
                begins, ends = text.rfind("\n", 0, said.start()) + 1, text.find("\n", said.start())
                ahead = PARTS.split(text[max(begins, said.start() - NEAR):said.start()])[-1]
                behind = self.text[said.start():min(said.start() + NEAR, ends if ends >= 0 else len(text))]
                stop = PARTS.search(READS.sub(lambda match: " " * len(match[0]), behind))  # What is read can have a `;` in it.
                found += ("".join(match.groups("")) for match in READS.finditer(behind) if not stop or match.start() < stop.start())
                found += [ahead] if re.search(rf"\bxargs\b|\|[ \t{JOINED}]*$", ahead) or "_" in names else []
            known = sorted(needed([self], names))
            found += filter(None, (self.functions.get(name, "") for name in known))  # `$(tools)` can be a call without words.
            found += (text for name in known for text in self.sources(name))
            if lost := frozenset(known).difference(self.variables.setting):
                found.append(self.looped(lost))
            if found:
                yield one, one.words[0][1] if one.words else 1 + text.count("\n", 0, said.start()) + text.count(JOINED, 0, said.start()), found

    @functools.cached_property
    def installs_by(self) -> set[str]:
        """The variables by which its commands install."""
        return {used for one in self.commands.installs for word, _ in one.words for used in self.variables.used(word)}

    @functools.cached_property
    def wanting(self) -> list[tuple[_beside.Install, int, str]]:
        """The commands with a variable to which this file gives no value, each with its line and that. `ARG TOOLS` gives none."""
        return [(one, line, name) for one in self.commands.installs for word, line in one.words for name in sorted(needed([self], self.variables.used(word)) - {*WORDS, "_"})
                if not any(self.values(name)) and not self.looped(frozenset({name}))]

    @functools.cached_property
    def loops(self) -> dict[str, dict[int, None]]:
        """By variable, where the lines begin on which a loop reads it."""
        found = defaultdict(dict)
        for match in LOOP.finditer(self.text):
            for name in re.findall(r"\w+", match[0]):
                found[name][self.begin(match.start())] = None
        return found

    def _looped(self, names: frozenset[str]) -> str:
        """The lines with a loop that reads some variables, and what is read by `<` from there on, since that stands at the end of a loop."""
        loops = {at: None for name in names for at in self.loops.get(name, ())}
        return "\n".join(said for at in loops for said in (self.text[at:at + NEAR].partition("\n")[0], *(part[2] for part in READS.findall(self.text[at:at + BODY]))))

    def called(self, numbers: Iterable[int]) -> set[str]:
        """What this script calls some of the words that it is called with. Where it drops the first ones by `shift`, any can be any."""
        numbers = set(numbers)
        return WORDS if numbers and "shift" in self.words else {*map(str, numbers), *ALL} if numbers else set()

    @functools.cached_property
    def deep(self) -> list[int]:
        """How far in each line stands, an item of a list further than its key."""
        return [_deep(line) + line.lstrip().startswith("- ") for line in self.variables.lines]

    @functools.cached_property
    def closing(self) -> list[int]:
        """For each line, the first one below where the branch, the loop or the function ends that it stands in."""
        deep, found, waiting = self.deep, [END + 1] * len(self.deep), []
        for at, line in enumerate(self.variables.lines):
            closes = CLOSES.match(line) is not None
            while waiting and deep[waiting[-1]] + closes > deep[at]:
                last = waiting.pop()
                found[last] = self.variables.numbers[at]
                closes = closes and not (deep[last] == deep[at] and OPENS.match(self.variables.lines[last]))
            waiting.append(at)
        return found

    @functools.cached_property
    def owners(self) -> list[tuple[int, int]]:
        """For each line of YAML, the one above that it belongs to, if any, and the first one below that does not belong to it."""
        above, ends, waiting = [], [END + 1] * len(self.deep), [-1]
        for at, deep in enumerate(self.deep):
            while waiting[-1] >= 0 and self.deep[waiting[-1]] >= deep:
                ends[waiting.pop()] = self.variables.numbers[at]
            above.append(waiting[-1])
            waiting.append(at)
        return [*zip(above, ends)]

    def _sure(self, name: str) -> list[tuple[int, int, int]]:
        """The lines that set a variable for sure, each with the first one for which that counts, and the first one behind those."""
        lines, numbers, found = self.variables.lines, self.variables.numbers, []
        sets, key = re.compile(SURE % re.escape(name)), re.compile(KEY % re.escape(name).replace("_", r"[\W_]"))
        for at in self.variables.setting.get(name, ()):
            if self.commands.yaml and key.match(lines[at]):  # Below `env` or `variables`, which belong to a step, a job or the whole file.
                above = self.owners[at][0]
                above = above if above < 0 or lines[above].lstrip().startswith("- ") else self.owners[above][0]
                found.append((numbers[at], *((numbers[above], self.owners[above][1]) if above >= 0 else (0, END + 1))))
            elif sets.match(lines[at]):
                found.append((numbers[at], numbers[at] + 1, self.closing[at]))
        return found

    def keeps(self, name: str, since: int, line: int = END) -> bool:
        """Whether a value that a variable got from elsewhere on one line still counts on another one. Below zero, nothing here can change it."""
        if since < 0 or name not in self.variables.setting or name in self.open or name in self.uses(name):
            return True
        line = END if MADE.search(self.name) else line  # Make reads all of a file first.
        return not any(number > since and first <= line < ends for number, first, ends in reversed(self.sure(name)))

    def sets(self, name: str, used: str, since: int) -> bool:
        """Whether this file sets a variable by another one, whose value got there on some line, where that still counts."""
        return since < 0 or any(self.keeps(used, since, self.variables.numbers[at]) for at in self.variables.setting[name] if used in self.variables.used(self.said(at)))

    def _values(self, name: str) -> dict[str, tuple[str, list[tuple[int, str]]]]:
        """What this file sets a variable to: each value with the name as it is written there, and the lines that say so."""
        found = {}
        for value, written, rows in self.each(name):
            found.setdefault(value, (written, rows))
        return found

    def each(self, name: str) -> Iterator[tuple[str, str, list[tuple[int, str]]]]:
        """The same for each place, also where a value comes twice."""
        if name not in self.variables.setting:
            return
        spelled = re.compile(r"(?<![\w.-])(" + re.escape(name).replace("_", r"[\W_]") + r""")(?![\w-])["']?[ \t]*(?:[:?+]?=|:|in[ \t])?""")
        for at in self.variables.setting[name]:
            line = self.variables.lines[at]
            begin, end, written = (match.start(), match.end(), match[1]) if (match := spelled.search(line)) else (0, line.index(":") + 1, name)  # Or its name is in the line above.
            rows = [(self.variables.numbers[at] + line.count(JOINED, 0, begin), NEXT.split(line[end:], maxsplit=1)[0]),
                    *((self.variables.numbers[below], row) for below, row in self.variables.value(at) if below > at)]
            rows = [(number, " ".join(row.split()).strip(" \"'`,;\\")) for number, row in rows]
            yield " ".join(filter(None, (row for _, row in rows))), written, rows

    @functools.cached_property
    def building(self) -> str:
        """What this file says to the images that it has built, with what the aliases in that stand for."""
        said = " ".join((*TABLE.findall(self.text), *(self.said(at) for key in ARGUMENTS for at in self.variables.setting.get(key, ()))))
        marks = set(ALIAS.findall(said))
        return " ".join((said, *(self.said(at) for at, line in enumerate(self.variables.lines) if marks.intersection(ANCHOR.findall(line)))))

    def builds_with(self, name: str) -> bool:
        """Whether this file gives a value to an argument of an image."""
        word = rf"\b{re.escape(name)}\b"
        return re.search(rf"(?:--build-arg[= \t{JOINED}]+[\"']?|\bargs\.){word}", self.text) is not None or re.search(word, self.building) is not None


def _deep(line: str) -> int:
    return len(line) - len(line.lstrip())


def words(text: str) -> list[str]:
    """The words of a call. A quote that ends behind them and began before is none of theirs, as in `sh -c './setup.sh ruff'`."""
    last = max(map(text.rfind, "\"'`"))
    for said in (text, text[:last] + text[last + 1:]):
        with contextlib.suppress(ValueError):
            return shlex.split(said)
    return text.split()


def needed(files: list[File], names: Iterable[str]) -> set[str]:
    """Some variables, and those by which one of these files sets any of them."""
    found, waiting = set(), list(names)
    while waiting:
        if (name := waiting.pop()) not in found and not _beside.GIVEN.fullmatch(name):
            found.add(name)
            waiting += [used for file in files if name in file.variables.setting for used in file.uses(name)]
    return found
