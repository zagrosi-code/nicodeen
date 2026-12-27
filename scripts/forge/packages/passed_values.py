"""What an install command gets from other files than its own: a variable that one of them sets, the words of a call, and a list that it reads.

Many files call something `VERSION`, so the same name in two of them says little. A value is followed where one file names the other: up to
those that take it in, by `source`, `include` or `env_file`, and from there down to the scripts, images, actions and workflows that they run.
What gets to a command in another way, such as from the settings of a CI service, is not known here.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import posixpath
import re
import shlex
from collections import defaultdict, deque
from collections.abc import Iterable, Iterator
from typing import NamedTuple

from ..changes import provenance as _provenance
from ..core import wording as _wording
from . import beside_manifests as _beside
from . import command_lines as _lines
from . import named_registries as _registries
from . import one_project as _one
from . import package_files as _files
from . import package_locks as _locks

JOINED = _lines.JOINED
ROUNDS = 4  # How often to look for files that take in those that were found last.
PATH = re.compile(r"(?:\$\w+(?=/))?(/?[\w.-]+(?:/[\w.-]+)*)")  # Without the variable that it may begin with.
LONGEST = 300  # How many signs a path may have.
# Files that a program finds by itself in the folder where it runs, each with words that say so. An action is only found by the name of its folder.
FOUND = [(re.compile(file), set(words.split())) for file, words in (
    (r"(?:[dD]ocker|[cC]ontainer)file", "docker podman buildah buildx build kaniko"), (r"(?:GNU)?[mM]akefile", "make gmake"), (r"[jJ]ustfile", "just"), (r"action\.ya?ml", "uses"),
    (r"(?:docker-)?compose(?:\.[\w-]+)?\.ya?ml", "compose"), (r"docker-bake(?:\.override)?\.(?:hcl|json)", "bake"), (r"package\.json", "npm pnpm yarn bun"), (r"tox\.ini", "tox"))]
IMAGE, MADE = re.compile(r"(?i)(?:docker|container)file(?:[-.][^/]*)?$"), re.compile(r"(?i)(?:makefile|justfile|\.mk)$")
ACTION = re.compile(r"(?:^|/)action\.ya?ml$|(?:^|/)\.github/workflows/")
COMPOSE = re.compile(r"(?:^|/)(?:docker-)?compose(?:\.[\w-]+)?\.ya?ml$")
ARGUMENTS = ("args", "build_args", "build_arg", "buildArgs")  # What the arguments of an image are called where somebody has it built.
# Where a script takes in another one, up to the name of that, and what a script or an action does whose values the workflow that runs it goes on with.
TAKES, GIVES = re.compile(r"""(?:^|[\s;&|({"'`-])(?:\.|source|call|import|s?include)[ \t]+[^;|&\n\x1f]*$"""), re.compile(r"GITHUB_(?:ENV|OUTPUT)|BASH_ENV|set-output|setvariable|exportVariable|setOutput|(?m:^[ \t]*outputs:)")
ALL = ("@", "*", "OPTARG", "args")  # What a script calls the words that it is called with, and any single one of them.
WORDS = {*"123456789", *ALL}
CALL = re.compile(rf"""["']?[ \t{JOINED}]+([^\n;|&)]*)""")
# A name that a file leaves to others, although it has a value for it: an argument of an image, `?=` of make, or a test whether it is set.
LEFT = re.compile(r"""\bARG[ \t]+(\w+)|(?<![\w.$-])(\w+)[ \t]*\?=|-[zn][ \t]+["']?\$\{?(\w+)|\b(?:ifn?def|defined)[ \t]+(\w+)""")
NEXT = re.compile(rf"""[ \t{JOINED},{{]+(?:--?[\w-]+[= \t]+)?["']?[A-Za-z_][\w.-]*["']?[ \t]*(?:=(?!=)|:[ \t])""")  # Where the next name is set on a line.
READS = re.compile(r"\$+\(([^()\n]*(?:\([^()\n]*\)[^()\n]*)*)|`([^`\n]*)`|<[ \t]*([^\s<>(;|&]+)")  # What a command in the words of another one reads.
KEEPS = re.compile(r"GITHUB_(?:ENV|OUTPUT)|(?i:\bget-content\b)")  # Where all of a line is about the value.
PARTS = re.compile(r";|&&|\|\|")
LOOP = r"\b(?:read|mapfile|readarray)\b[^\n;]*\b(?:{0})\b"  # Where a variable gets what stands in a file, line by line.
NEAR = 1000  # How many signs around a command may belong to it.
SPOKEN = re.compile(r"(?<![\w$.{-])[A-Za-z_]\w*")  # A name that may be a variable, but not where its value is used.
UNREAD = re.compile(r"(?i)\.(?:mdx?|rst|adoc|html?|svg|lock|po|snap)$|(?:^|/)(?:licen[cs]e|changelog)[^/]*$")  # Texts for people, and what tools wrote.
PLACES = (*_registries.FILES, "ci/*", "*/ci/*", "tools/*", "*/tools/*", "*.githooks/*", "*.hcl", "*Vagrantfile")


class _Origin(NamedTuple):
    """Something new that a command may go by: where it stands and what it is."""

    place: str
    what: str


class _File:
    """What a file sets, runs and installs."""

    def __init__(self, name: str, text: str) -> None:
        self.name, self.scripts = name, list[str]()
        if posixpath.basename(name) == "package.json":
            try:
                scripts = json.loads(text)["scripts"]
                self.scripts, text = [f" ({script})" for script in scripts], "\n".join(" ".join(str(line).split()) for line in scripts.values())
            except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
                text = ""
        self.commands = _beside.Commands(text, name.endswith((".yml", ".yaml")))
        self.text, self.uses = self.commands.text, functools.cache(self._uses)

    @property
    def variables(self) -> _beside.Variables:
        return self.commands.variables

    @functools.cached_property
    def words(self) -> set[str]:
        return set(re.findall(r"\w+", self.text))

    @functools.cached_property
    def open(self) -> set[str]:
        """The names that this file leaves to others although it may have a value for them."""
        return self.commands.given | {name for names in LEFT.findall(self.text) for name in names if name}

    @functools.cached_property
    def arguments(self) -> set[str]:
        """What somebody who has an image built can say to it."""
        return {name for line in re.findall(r"(?m)^[ \t]*ARG\b(.*)", self.text) for name in re.findall(r"(?:^|\s)(\w+)", line)} if IMAGE.search(self.name) else set()

    def place(self, line: int) -> str:
        return f"{self.name}{self.scripts[line - 1] if self.scripts else f':{line}'}"

    def line(self, at: int) -> int:
        """The number of the line in which a sign of the text stands."""
        return 1 + self.text.count("\n", 0, at) + self.text.count(JOINED, 0, at)

    def said(self, name: str) -> Iterator[str]:
        """The lines that set a variable."""
        yield from (line for at in self.variables.setting.get(name, ()) for _, line in self.variables.value(at))

    def _uses(self, name: str) -> set[str]:
        """The variables in the value that this file gives to one."""
        return {used for line in self.said(name) for used in self.variables.used(line)}

    def reads(self) -> Iterator[tuple[_beside.Install, int, str]]:
        """The commands whose words come from somewhere else, each with its line and what this file says about it."""
        for one in self.commands.installs:
            said, text = one.said, one.said.string
            names, found = {used for word, _ in one.words for used in self.variables.used(word)}, []
            if not (said["own"] or said["one"] or said["adds"]):  # Behind a program that is run stand words for that one.
                begins, ends = text.rfind("\n", 0, said.start()) + 1, text.find("\n", said.start())
                ahead = PARTS.split(text[max(begins, said.start() - NEAR):said.start()])[-1]
                found += ["".join(part) for part in READS.findall(PARTS.split(text[said.start():min(said.start() + NEAR, ends if ends >= 0 else len(text))])[0])]
                found += [ahead] if re.search(rf"\bxargs\b|\|[ \t{JOINED}]*$", ahead) or "_" in names else []
            known = _needed([self], names)
            found += ["".join(part) for name in known for line in self.said(name) for part in ([line] if KEEPS.search(line) else READS.findall(line))]
            if lost := [re.escape(name) for name in known if name not in self.variables.setting]:
                if loops := re.findall(LOOP.format("|".join(lost)) + r"[^\n]*", self.text):
                    found += [*loops, *(part[2] for part in READS.findall(self.text))]
            if found:
                yield one, one.words[0][1] if one.words else 1 + text.count("\n", 0, said.start()) + text.count(JOINED, 0, said.start()), "\n".join(found)

    def called(self, numbers: Iterable[int]) -> set[str]:
        """What this script calls some of the words that it is called with. Where it drops the first ones by `shift`, any can be any."""
        numbers = set(numbers)
        return WORDS if numbers and "shift" in self.words else {*map(str, numbers), *ALL} if numbers else set()

    def left(self, name: str) -> bool:
        """Whether a value from elsewhere counts for a variable in this file."""
        if name not in self.variables.setting:
            return not _beside.GIVEN.fullmatch(name)
        return name in self.open or name in self.uses(name)

    def spread(self, news: dict[str, _Origin], wanted: set[str]) -> dict[str, _Origin]:
        """Some variables, and those of the wanted ones that this file sets by them."""
        found, more = dict(news), dict(news)
        while more:
            more = {other: found[used] for other in wanted - found.keys() for used in self.uses(other) if used in found}
            found |= more
        return found

    def values(self, name: str) -> dict[str, tuple[str, list[tuple[int, str]]]]:
        """What this file sets a variable to: each value with the name as it is written there, and the lines that say so."""
        spelled = re.compile(r"(?<![\w.-])(" + re.escape(name).replace("_", r"[\W_]") + r""")(?![\w-])["']?[ \t]*(?:[:?+]?=|:|in[ \t])?""")
        found = dict[str, tuple[str, list[tuple[int, str]]]]()
        for at in self.variables.setting.get(name, ()):
            line = self.variables.lines[at]
            if match := spelled.search(line):
                rows = [(self.variables.numbers[at] + line.count(JOINED, 0, match.start()), NEXT.split(line[match.end():], maxsplit=1)[0]),
                        *((self.variables.numbers[below], row) for below, row in self.variables.value(at) if below > at)]
                rows = [(number, " ".join(row.split()).strip(" \"'`,;\\")) for number, row in rows]
                found.setdefault(" ".join(filter(None, (row for _, row in rows))), (match[1], rows))
        return found

    def spoken(self, before: set[str]) -> dict[str, int]:
        """The names on each line that is new and on the one above it, where this file sets none of them in a way that is known here."""
        found, above = dict[str, int](), ""
        for line, number in zip(self.variables.lines, self.variables.numbers):
            if line.strip() not in before:
                found.update((name, number) for name in SPOKEN.findall(f"{above} {line}") if name not in self.variables.setting and name not in found)
            above = line
        return found

    def builds_with(self, name: str) -> bool:
        """Whether this file gives a value to an argument of an image."""
        word = re.compile(rf"\b{re.escape(name)}\b")
        return re.search(rf"(?:--build-arg[= \t{JOINED}]+[\"']?|\bargs\.){word.pattern}", self.text) is not None or any(word.search(line) for key in ARGUMENTS for line in self.said(key))


def _needed(files: list[_File], names: Iterable[str]) -> set[str]:
    """Some variables, and those by which one of these files sets any of them."""
    found, waiting, setting = set(), list(names), defaultdict(list)
    for file in files:
        for name in file.variables.setting:
            setting[name].append(file)
    while waiting:
        if (name := waiting.pop()) not in found:
            found.add(name)
            waiting += [used for file in setting.get(name, ()) for used in file.uses(name)]
    return found


def _places(word: str, text: str) -> Iterator[tuple[int, int]]:
    """Where paths that end with a name stand in a text, without those in an address, which are none of this repository."""
    end = 0
    while (at := text.find(word, end)) >= 0:
        begin, end = at, at + len(word)
        while 0 < begin > at - LONGEST and (text[begin - 1].isalnum() or text[begin - 1] in "_./-"):
            begin -= 1
        if text[at - 1:at] in ("", "/") or begin == at:
            if not text.startswith("//", begin) and not re.match(r"[\w-]|[./]\w", text[end:end + 2]):
                yield begin, end


def _holds(name: str) -> bool:
    """Whether a file may hold commands that are read here. The code of a notebook gets nothing from other files."""
    return _files.commands(name) and _beside.may(name) and not name.endswith(".ipynb")


@functools.cache
def _runs(name: str) -> bool:
    """Whether a file is there to be run, so that whoever only names it takes nothing in from it."""
    return ACTION.search(name) is not None or not name.endswith(".mk") and (re.search(_files.RUNS, name) is not None or any(file.fullmatch(posixpath.basename(name)) for file, _ in FOUND))


class _Flow:
    """The ways on which a value gets from the files that changed to the commands of others. All files are named from the top of the repository."""

    def __init__(self, now: _one.Project, before: _one.Project, touched: Iterable[str]) -> None:
        self.now, self.before = now.rest[0], before.rest[0]
        self.touched = set(touched)
        self.file, self.old = functools.cache(self._file), functools.cache(functools.partial(self._file, old=True))
        self.named, self.takes, self.calls = functools.cache(self._named), functools.cache(self._takes), functools.cache(self._calls)

    def _text(self, name: str, old: bool = False) -> str:
        try:
            return _locks.decoded((self.before if old else self.now).data(name, _locks.LARGEST))
        except (OSError, ValueError):
            return ""  # It is not there, or it is no text.

    def _file(self, name: str, old: bool = False) -> _File:
        return _File(name, self._text(name, old))

    @functools.cached_property
    def known(self) -> dict[str, list[list[str]]]:
        """The files that may hold commands and those that changed, by their names without the folders."""
        commit, found = self.now.commit, defaultdict(list)
        listed = _provenance.git_bytes(self.now.root, *(("ls-tree", "-r", "-z", "--name-only", commit) if commit else ("ls-files", "-z")))
        names = {name for part in (listed or b"").split(b"\0") if _holds(name := os.fsdecode(part))}
        for name in sorted(names | self.touched):
            found[posixpath.basename(name)].append(name.split("/"))
        return found

    @functools.cached_property
    def homes(self) -> tuple[set[str], dict[str, list[tuple[str, set[str]]]]]:
        """By folder, the files in it that a program finds by itself, each with the words for that program, and before them how the paths of such folders end."""
        found = defaultdict(list)
        for name, places in self.known.items():
            if words := next((words for file, words in FOUND if file.fullmatch(name)), None):
                for parts in places:
                    found["/".join(parts[:-1])].append(("/".join(parts), words))
        return {".", "..", *(folder.rpartition("/")[2] for folder in found)}, found

    def _find(self, text: str, here: str) -> dict[str, list[tuple[int, int]]]:
        """The files that a text names, each with the places where it does. `here` is the folder of the file that the text is from."""
        words, found = defaultdict(set), dict[str, list[tuple[int, int]]]()
        for token in set(PATH.findall(text)):
            if (word := token.rpartition("/")[2]) in self.known:
                words[word].update(self._meant(token, here))
        for word, files in words.items():
            # Where one path leads to a file, the others of the same name count for it too: an image runs a script from where it was copied to.
            if files and (places := list(_places(word, text))):
                found |= dict.fromkeys(files, places)
        return found

    def _meant(self, token: str, here: str) -> list[str]:
        """The files that a path can mean: the one in its place, or else those whose path ends alike."""
        if not re.search("[./]", token) and not _runs(token):
            return []  # `run` is a word like others, although there may be a `bin/run`.
        word, exact = token.rpartition("/")[2], {posixpath.normpath(posixpath.join(place, token.lstrip("/"))) for place in (here, "")}
        files = ["/".join(file) for file in self.known[word]]
        if near := [file for file in files if file in exact]:
            return near
        parts = [part for part in re.sub(r"^.*\.\./", "", token).split("/") if part not in ("", ".")]
        if len(parts) == 1 and any(file.fullmatch(word) for file, _ in FOUND):
            return []
        return [file for file, own in zip(files, self.known[word]) if all(a == b for a, b in zip(reversed(own), reversed(parts)))]

    def _named(self, name: str, old: bool = False) -> dict[str, list[tuple[int, int]]]:
        """The files that one names, each with the places in its text where it does, and those that a program finds by itself where this one runs it."""
        if not (_holds(name) or _runs(name)):
            return {}  # A list of who looks after which script runs none of them.
        file, here = (self.old if old else self.file)(name), posixpath.dirname(name)
        found = self._find(file.text, here)
        ends, homes = self.homes
        folders = {posixpath.normpath(posixpath.join(place, token.lstrip("/"))) for token in set(PATH.findall(file.text)) if token.rpartition("/")[2] in ends for place in (here, "")}
        for folder in ({"" if place == "." else place for place in folders} | {here, ""}) & homes.keys():
            for other, words in homes[folder]:
                if other not in found and words & file.words and (folder not in (here, "") or not ACTION.search(other)):
                    found[other] = []
        found.pop(name, None)
        return found

    def lists(self, name: str) -> Iterator[tuple[_beside.Install, int, str]]:
        """The commands of a file that install what they read from another one that changed, each with its line and the name of that."""
        for one, line, text in self.file(name).reads():
            yield from ((one, line, other) for other in self._find(text, posixpath.dirname(name)) if other in self.touched and other != name and not (_files.manifest(other) or _files.lockfile(other)))

    def _takes(self, name: str) -> dict[str, int]:
        """The files whose values hold in another one from some line on."""
        file, found = self.file(name), {}
        for other, places in self.named(name).items():
            for start, _ in places or [(0, 0)]:
                begins = 1 + max(file.text.rfind("\n", 0, start), file.text.rfind(JOINED, 0, start))
                if not _runs(other) or TAKES.search(file.text[begins:start]) or GIVES.search(self.file(other).text):
                    found.setdefault(other, file.line(start))
        near = posixpath.join(posixpath.dirname(name), ".env")
        if near in self.touched and (COMPOSE.search(name) or "dotenv" in file.text):
            found.setdefault(near, 0)
        return found

    def naming(self, files: Iterable[str]) -> list[str]:
        """The files with commands that have the name of one of these in them; an action is called by its folder."""
        words = {posixpath.basename(posixpath.dirname(name) if posixpath.basename(name) in ("action.yml", "action.yaml") else name) for name in files} - {""}
        return sorted(filter(_holds, _registries.holding(self.now.root, self.now.commit, sorted(words), *(f":(icase){name}" for name in PLACES)) or ())) if words else []

    def readers(self) -> dict[str, list[str]]:
        """For each file that changed, and for each that takes one in, those that take it in themselves."""
        found, seen, new = defaultdict(list), set(self.touched), [name for name in sorted(self.touched) if not _registries.PROGRAM.search(name) or GIVES.search(self._text(name))]
        for _ in range(ROUNDS):
            beside = [posixpath.join(folder, "/".join(parts[-1:])) for name in new if posixpath.basename(name) == ".env" for folder in [posixpath.dirname(name)]
                      for word, places in self.known.items() if COMPOSE.search(word) for parts in places if "/".join(parts[:-1]) == folder]
            holding, last, new = [*self.naming(new), *beside], set(new), []
            for name in dict.fromkeys(holding):
                for other in self.takes(name).keys() & last:
                    found[other].append(name)
                    if name not in seen:
                        seen.add(name)
                        new.append(name)
        return found

    def _calls(self, name: str, old: bool = False) -> list[tuple[str, list[str], int]]:
        """The words that a file calls each script with, and where."""
        file, found = (self.old if old else self.file)(name), []
        for other, places in self.named(name, old).items():
            if _runs(other) and not IMAGE.search(other) and not MADE.search(other):
                for _, end in places:
                    if not re.match(r"[ \t]*(?:COPY|ADD)\b", file.text[1 + file.text.rfind("\n", 0, end):end]):
                        match = CALL.match(file.text, end)
                        with contextlib.suppress(ValueError):  # A quote that never ends.
                            found.append((other, shlex.split(match[1].replace(JOINED, " ")) if match else [], end))
        return found

    def needed(self, sources: list[str], readers: dict[str, list[str]]) -> set[str]:
        """The variables by which the install commands go to which anything can get from some files."""
        names, waiting = set(sources), list(sources)
        while waiting:
            name = waiting.pop()
            new = {*readers.get(name, ()), *filter(_runs, self.named(name))} - names
            names |= new
            waiting += new
        files = [self.file(name) for name in names]
        found = _needed(files, (used for file in files for one in file.commands.installs for word, _ in one.words for used in file.variables.used(word)))
        return _needed(files, {*found, *(used for file in files for _, words, _ in self.calls(file.name) for used in file.variables.used(" ".join(words)))}) if found & WORDS else found

    def news(self, sources: list[str], needed: set[str]) -> Iterator[tuple[str, dict[str, _Origin], dict[str, dict[str, _Origin]]]]:
        """For each file that changed, the needed variables that have another value there, and for each script that it calls with other words what that calls them."""
        had, has, called = defaultdict(dict), defaultdict(dict), defaultdict(list)
        for other, words, _ in (call for name in sources for call in self.calls(name, True)):
            called[other].append(words)
        for name in sources:
            for file, values in ((self.old(name), had), (self.file(name), has)):
                for variable in needed & file.variables.setting.keys():
                    values[variable].update(file.values(variable))
        for name in sources:
            file, old, found = self.file(name), self.old(name), dict[str, _Origin]()
            for variable in needed & file.variables.setting.keys():
                for value, (spelled, rows) in file.values(variable).items():
                    if value not in had[variable]:
                        before = {row for _, lines in had[variable].values() for _, row in lines}
                        found.setdefault(variable, _Origin(file.place(next((number for number, row in rows if row not in before), rows[0][0])), f"changes {spelled}"))
            for variable in needed & old.variables.setting.keys() - file.variables.setting.keys():
                values = old.values(variable)
                if values and not values.keys() & has[variable].keys():
                    found[variable] = _Origin(name, f"no longer sets {next(iter(values.values()))[0]}")
            for variable, line in file.spoken({line.strip() for line in old.variables.lines}).items():
                if variable in needed:
                    found.setdefault(variable, _Origin(file.place(line), f"speaks of {variable}"))
            calls, saying = defaultdict[str, dict[str, _Origin]](dict), {other for other, words, _ in self.calls(name) if words}
            for other, words, end in self.calls(name):
                if words not in (known := called[other]) and (words or other not in saying):  # Where no word follows, somebody may only speak of the script.
                    longest = range(max(map(len, (words, *known))))
                    new = [number for number in longest if not any(old[number:number + 1] == words[number:number + 1] for old in known)] or longest if words or known else ()
                    calls[other] |= dict.fromkeys(self.file(other).called(number + 1 for number in new), _Origin(file.place(file.line(end)), f"calls {other} with other words"))
            yield name, found, calls

    def _handed(self, name: str, other: str, news: dict[str, _Origin]) -> dict[str, _Origin]:
        """Of the variables that have another value in one file, those that have it in another one that it runs, too, and the words that it calls it with."""
        file, next_file, found = self.file(name), self.file(other), dict[str, _Origin]()
        for variable in news.keys() - WORDS:
            if variable in next_file.arguments:
                passes = file.builds_with(variable) or name in self.touched and self.old(name).builds_with(variable)
            else:
                passes = next_file.left(variable) or MADE.search(other) and re.search(rf"\b(?:g?make|just)\b[^\n;&|]*\b{re.escape(variable)}=", file.text)
            if passes:
                found[variable] = news[variable]
        for words in (words for called, words, _ in self.calls(name) if called == other):
            for number, word in enumerate(words, 1):
                if origin := next((news[used] for used in file.variables.used(word) if used in news), None):
                    found = dict.fromkeys(next_file.called([number]), origin) | found
        return found

    def _taken(self, name: str, other: str, news: dict[str, _Origin]) -> dict[str, _Origin]:
        """Of the variables that have another value in one file, those that have it in another one that takes it in, too: all that this does not set again below."""
        since, file = self.takes(other)[name], self.file(other)
        return {variable: origin for variable, origin in news.items()
                if file.left(variable) or not any(file.variables.numbers[at] > since for at in file.variables.setting.get(variable, ()))}

    def follow(self, source: str, news: dict[str, _Origin], calls: dict[str, dict[str, _Origin]], readers: dict[str, list[str]], needed: set[str]) -> Iterator[tuple[_Origin, str, _beside.Install, int]]:
        """The commands of other files that go by what is new in one, each with what that is."""
        given = {(source, True): news} | {(other, False): origins for other, origins in calls.items()}
        waiting, seen = deque(given), defaultdict(set)
        while waiting:
            name, up = place = waiting.popleft()
            file = self.file(name)
            held = {variable: origin for variable, origin in file.spread(given.pop(place), needed & file.variables.setting.keys()).items() if variable not in seen[place]}
            seen[place] |= held.keys()
            for one in file.commands.installs if name != source else ():
                for word, line in one.words:
                    if origin := next((held[used] for used in file.variables.used(word) if used in held), None):
                        yield origin, name, one, line
            for other, on in [*((other, True) for other in (readers.get(name, ()) if up else ())), *((other, False) for other in filter(_runs, self.named(name)))] if held else ():
                handed = self._taken(name, other, held) if on else self._handed(name, other, held)
                if new := {variable: origin for variable, origin in handed.items() if variable not in seen[other, on]}:
                    if (other, on) not in given:
                        waiting.append((other, on))
                    given.setdefault((other, on), {}).update(new)


def _shown(file: _File, one: _beside.Install) -> str:
    """A command as it stands in its file."""
    return _wording.brief(re.sub(r"\$\{(\w+)\}", lambda match: file.commands.wrote.get(match[1], match[0]), one.said[0]), 100)


def news(now: _one.Project, before: _one.Project, files: Iterable[str], only: str = "") -> Iterator[str]:
    """What a change gives to the install commands of files that it left alone; `only` keeps to one ecosystem."""
    top, root = now.rest[0].root, now.root.resolve()
    flow = _Flow(now, before, ((root / file).relative_to(top).as_posix() for file in files
                               if not UNREAD.search(file) and not _files.lockfile(file) and not {*_files.FIXTURES, "node_modules"} & set(file.split("/"))))
    readers = flow.readers()
    sources = [name for name in sorted(flow.touched) if name in readers and (not _registries.PROGRAM.search(name) or GIVES.search(flow.file(name).text)) or any(map(_runs, flow.named(name)))]
    found = defaultdict(dict)
    needed = flow.needed(sources, readers)
    for name, values, calls in flow.news(sources, needed) if needed else ():
        for origin, other, one, line in flow.follow(name, values, calls, readers, needed):
            if only in ("", one.ecosystem):
                found[origin].setdefault(flow.file(other).place(line), _shown(flow.file(other), one))
    for origin, places in found.items():
        yield f"{origin.place} {origin.what}, by which {_wording.some(list(places), 3)} {'installs' if len(places) == 1 else 'install'} (`{next(iter(places.values()))}`)"
    for name in flow.naming(flow.touched):
        for one, line, other in flow.lists(name):
            if only in ("", one.ecosystem):
                yield f"{flow.file(name).place(line)} installs what it reads from {other}, which changed (`{_shown(flow.file(name), one)}`)"
