"""What an install command gets from other files than its own: a variable that one of them sets, the words of a call, and a list that it reads.

Many files call something `VERSION`, so the same name in two of them says little. A value is followed where one file names the other: up to
those that take it in, by `source`, `include` or `env_file`, and from there down to the scripts, images, actions and workflows that they run.
What gets to a command in another way, such as from the settings of a CI service, is not known here.
"""

from __future__ import annotations

import functools
import json
import os
import posixpath
import re
from collections import defaultdict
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
# Files that a program finds by itself in the folder where it runs, each with a word that says so. An action is only found by the name of its folder.
FOUND = [(re.compile(file), re.compile(rf"\b(?:{word})\b")) for file, word in (
    (r"(?:[dD]ocker|[cC]ontainer)file", "docker|podman|buildah|buildx|build|kaniko"), (r"(?:GNU)?[mM]akefile", "g?make"), (r"[jJ]ustfile", "just"), (r"action\.ya?ml", "uses"),
    (r"(?:docker-)?compose(?:\.[\w-]+)?\.ya?ml", "compose"), (r"docker-bake(?:\.override)?\.(?:hcl|json)", "bake"), (r"package\.json", "npm|pnpm|yarn|bun"), (r"tox\.ini", "tox"))]
IMAGE, MADE = re.compile(r"(?i)(?:docker|container)file(?:[-.][^/]*)?$"), re.compile(r"(?i)(?:makefile|justfile|\.mk)$")
ACTION = re.compile(r"(?:^|/)action\.ya?ml$|(?:^|/)\.github/workflows/")
COMPOSE = re.compile(r"(?:^|/)(?:docker-)?compose(?:\.[\w-]+)?\.ya?ml$")
ARGUMENTS = ("args", "build_args", "build_arg", "buildArgs")  # What the arguments of an image are called where somebody has it built.
# Where a script takes in another one, up to the name of that, and what a script or an action does whose values the workflow that runs it goes on with.
TAKES, GIVES = re.compile(r"""(?:^|[\s;&|({"'`-])(?:\.|source|call|import|s?include)[ \t]+[^;|&\n\x1f]*$"""), re.compile(r"GITHUB_(?:ENV|OUTPUT)|(?m:^[ \t]*outputs:)")
WORDS = (*"123456789@*", "OPTARG", "args")  # What a script calls the words that it is called with.
CALL = re.compile(rf"""["']?[ \t{JOINED}]+([^\n;|&)]*)""")
# A name that a file leaves to others, although it has a value for it: an argument of an image, `?=` of make, or a test whether it is set.
LEFT = r"\bARG\b[^\n]*\b{0}\b|(?<![\w.$-]){0}[ \t]*\?=|-[zn][ \t]+[\"']?\$\{{?{0}\b|\b(?:ifn?def|defined)[ \t]+{0}\b"
NEXT = re.compile(rf"""[ \t{JOINED},{{]+(?:--?[\w-]+[= \t]+)?["']?[A-Za-z_][\w.-]*["']?[ \t]*(?:=(?!=)|:[ \t])""")  # Where the next name is set on a line.
READS = re.compile(r"\$+\(([^()\n]*(?:\([^()\n]*\)[^()\n]*)*)|`([^`\n]*)`|<[ \t]*([^\s<>(;|&]+)")  # What a command in the words of another one reads.
PARTS = re.compile(r";|&&|\|\|")
LOOP = r"\b(?:read|mapfile|readarray)\b[^\n;]*\b(?:{0})\b"  # Where a variable gets what stands in a file, line by line.
NEAR = 1000  # How many signs around a command may belong to it.
SPOKEN = re.compile(r"(?<![\w$.{-])[A-Za-z_]\w*")  # A name that may be a variable, but not where its value is used.
UNREAD = re.compile(r"(?i)\.(?:mdx?|rst|adoc|html?|svg|lock|po|snap)$|(?:^|/)(?:licen[cs]e|changelog)[^/]*$")  # Texts for people, and what tools wrote.
PLACES = (*_registries.FILES, "ci/*", "*/ci/*", "tools/*", "*/tools/*", "*.githooks/*", "*.hcl", "*.ipynb", "*Vagrantfile")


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
        self.text = self.commands.text

    @property
    def variables(self) -> _beside.Variables:
        return self.commands.variables

    def place(self, line: int) -> str:
        return f"{self.name}{self.scripts[line - 1] if self.scripts else f':{line}'}"

    def line(self, at: int) -> int:
        """The number of the line in which a sign of the text stands."""
        return 1 + self.text.count("\n", 0, at) + self.text.count(JOINED, 0, at)

    def said(self, name: str) -> Iterator[str]:
        """The lines that set a variable."""
        yield from (line for at in self.variables.setting.get(name, ()) for _, line in self.variables.value(at))

    @functools.cached_property
    def uses(self) -> dict[str, set[str]]:
        """For each variable that this file sets, those in its value."""
        return {name: {used for line in self.said(name) for used in self.variables.used(line)} for name in self.variables.setting}

    @functools.cached_property
    def leads(self) -> dict[str, list[str]]:
        """For each variable, those that this file sets by it."""
        found = defaultdict(list)
        for name, used in self.uses.items():
            for other in used:
                found[other].append(name)
        return found

    def reach(self, names: Iterable[str]) -> set[str]:
        """Some variables, and all those in their values."""
        found, waiting = set(), list(names)
        while waiting:
            if (name := waiting.pop()) not in found:
                found.add(name)
                waiting += self.uses.get(name, ())
        return found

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
            known = self.reach(names)
            found += [line for name in known for line in self.said(name)]
            if lost := [re.escape(name) for name in known if name not in self.variables.setting]:
                if loops := re.findall(LOOP.format("|".join(lost)) + r"[^\n]*", self.text):
                    found += [*loops, *(part[2] for part in READS.findall(self.text))]
            if found:
                yield one, one.words[0][1] if one.words else 1 + text.count("\n", 0, said.start()) + text.count(JOINED, 0, said.start()), "\n".join(found)

    def left(self, name: str) -> bool:
        """Whether a value from elsewhere counts for a variable in this file."""
        if name not in self.variables.setting:
            return not _beside.GIVEN.fullmatch(name)
        return name in self.commands.given or name in self.uses[name] or re.search(LEFT.format(re.escape(name)), self.text) is not None

    def spread(self, news: dict[str, _Origin]) -> dict[str, _Origin]:
        """Some variables, and all that this file sets by them."""
        found, waiting = dict(news), list(news)
        while waiting:
            name = waiting.pop()
            for other in self.leads.get(name, ()):
                if other not in found:
                    found[other] = found[name]
                    waiting.append(other)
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


def _runs(name: str) -> bool:
    """Whether a file is there to be run, so that whoever only names it takes nothing in from it."""
    return ACTION.search(name) is not None or not name.endswith(".mk") and (re.search(_files.RUNS, name) is not None or any(file.fullmatch(posixpath.basename(name)) for file, _ in FOUND))


class _Flow:
    """The ways on which a value gets from the files that changed to the commands of others. All files are named from the top of the repository."""

    def __init__(self, now: _one.Project, before: _one.Project, touched: Iterable[str]) -> None:
        self.now, self.before = now.rest[0], before.rest[0]
        self.touched = set(touched)
        self.file, self.old = functools.cache(self._file), functools.cache(functools.partial(self._file, old=True))
        self.named, self.takes = functools.cache(self._named), functools.cache(self._takes)

    def _file(self, name: str, old: bool = False) -> _File:
        try:
            return _File(name, _locks.decoded((self.before if old else self.now).data(name, _locks.LARGEST)))
        except (OSError, ValueError):
            return _File(name, "")  # It is not there, or it is no text.

    @functools.cached_property
    def known(self) -> dict[str, list[list[str]]]:
        """The files that may hold commands and those that changed, by their names without the folders."""
        commit, found = self.now.commit, defaultdict(list)
        listed = _provenance.git_bytes(self.now.root, *(("ls-tree", "-r", "-z", "--name-only", commit) if commit else ("ls-files", "-z")))
        names = {name for part in (listed or b"").split(b"\0") if _files.commands(name := os.fsdecode(part)) and _beside.may(name)}
        for name in sorted(names | self.touched):
            found[posixpath.basename(name)].append(name.split("/"))
        return found

    @functools.cached_property
    def homes(self) -> dict[str, list[tuple[str, re.Pattern[str]]]]:
        """By folder, the files in it that a program finds by itself, each with the word for that program."""
        found = defaultdict(list)
        for name, places in self.known.items():
            if word := next((word for file, word in FOUND if file.fullmatch(name)), None):
                for parts in places:
                    found["/".join(parts[:-1])].append(("/".join(parts), word))
        return found

    def _find(self, text: str, here: str) -> dict[str, list[tuple[int, int]]]:
        """The files that a text names, each with the places where it does. `here` is the folder of the file that the text is from."""
        words, found = defaultdict(list), dict[str, list[tuple[int, int]]]()
        for match in PATH.finditer(text):
            words[match[1].rpartition("/")[2]].append(match)
        for word in words.keys() & self.known.keys():
            for token in {match[1] for match in words[word]}:
                exact = {posixpath.normpath(posixpath.join(place, token.lstrip("/"))) for place in (here, "")}
                parts = [part for part in re.sub(r"^.*\.\./", "", token).split("/") if part not in ("", ".")]
                near = ["/".join(file) for file in self.known[word] if "/".join(file) in exact]
                alike = [] if len(parts) == 1 and any(file.fullmatch(word) for file, _ in FOUND) else ["/".join(file) for file in self.known[word] if all(a == b for a, b in zip(reversed(file), reversed(parts)))]
                found.update((other, [match.span() for match in words[word]]) for other in near or alike)
        return found

    def _named(self, name: str, old: bool = False) -> dict[str, list[tuple[int, int]]]:
        """The files that one names, each with the places in its text where it does, and those that a program finds by itself where this one runs it."""
        text, here = (self.old if old else self.file)(name).text, posixpath.dirname(name)
        found = self._find(text, here)
        folders = {posixpath.normpath(posixpath.join(place, match[1].lstrip("/"))) for match in PATH.finditer(text) for place in (here, "")}
        for folder in ({"" if place == "." else place for place in folders} | {here, ""}) & self.homes.keys():
            for other, word in self.homes[folder]:
                if other not in found and word.search(text) and (folder not in (here, "") or not ACTION.search(other)):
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

    def readers(self) -> tuple[dict[str, list[str]], set[str]]:
        """For each file that changed, and for each that takes one in, those that take it in themselves, and all files that name one that changed."""
        found, seen, new, naming = defaultdict(list), set(self.touched), sorted(self.touched), set[str]()
        for _ in range(ROUNDS):
            words = {posixpath.dirname(name) if ACTION.search(name) and name.endswith(("action.yml", "action.yaml")) else posixpath.basename(name) for name in new} - {""}
            holding = _registries.holding(self.now.root, self.now.commit, sorted(words), *(f":(icase){name}" for name in PLACES)) or set() if words else set()
            holding |= {"/".join(parts) for name in new if posixpath.basename(name) == ".env" for word, places in self.known.items() if COMPOSE.search(word) for parts in places if parts[:-1] == name.split("/")[:-1]}
            naming, last, new = naming or holding, set(new), []
            for name in sorted(filter(_beside.may, holding)):
                for other in self.takes(name).keys() & last:
                    found[other].append(name)
                    if name not in seen:
                        seen.add(name)
                        new.append(name)
            if not new:
                break
        return found, naming

    def _calls(self, name: str, old: bool = False) -> Iterator[tuple[str, str, int]]:
        """The words that a file calls each script with, and where."""
        file = (self.old if old else self.file)(name)
        for other, places in (self._named(name, old) if old else self.named(name)).items():
            if _runs(other) and not IMAGE.search(other) and not MADE.search(other):
                for _, end in places:
                    begins = 1 + file.text.rfind("\n", 0, end)
                    if (match := CALL.match(file.text, end)) and match[1].strip() and not re.match(r"[ \t]*(?:COPY|ADD)\b", file.text[begins:end]):
                        yield other, " ".join(match[1].split()), end

    def news(self, sources: list[str]) -> Iterator[tuple[str, dict[str, _Origin], dict[str, _Origin]]]:
        """For each file that changed, the variables that have another value there, and the scripts that it calls with other words."""
        had, has = defaultdict(dict), defaultdict(dict)
        called = {(other, words) for name in sources for other, words, _ in self._calls(name, old=True)}
        for name in sources:
            for file, values in ((self.old(name), had), (self.file(name), has)):
                for variable in file.variables.setting:
                    values[variable].update(file.values(variable))
        for name in sources:
            file, old, found = self.file(name), self.old(name), dict[str, _Origin]()
            for variable in file.variables.setting:
                for value, (spelled, rows) in file.values(variable).items():
                    if value not in had[variable]:
                        before = {row for _, lines in had[variable].values() for _, row in lines}
                        found.setdefault(variable, _Origin(file.place(next((number for number, row in rows if row not in before), rows[0][0])), f"changes {spelled}"))
            for variable in old.variables.setting:
                values = old.values(variable)
                if variable not in file.variables.setting and values and not values.keys() & has[variable].keys():
                    found[variable] = _Origin(name, f"no longer sets {next(iter(values.values()))[0]}")
            for variable, line in file.spoken({line.strip() for line in old.variables.lines}).items():
                found.setdefault(variable, _Origin(file.place(line), f"speaks of {variable}"))
            yield name, found, {other: _Origin(file.place(file.line(end)), f"calls {other} with other words") for other, words, end in self._calls(name) if (other, words) not in called}

    def _handed(self, name: str, other: str, news: dict[str, _Origin]) -> dict[str, _Origin]:
        """Of the variables that have another value in one file, those that have it in another one that it runs, too, and the words that it calls it with."""
        file, next_file = self.file(name), self.file(other)
        found = {}
        for variable, origin in news.items():
            if IMAGE.search(other) and re.search(rf"\bARG\b[^\n]*\b{re.escape(variable)}\b", next_file.text):
                passes = file.builds_with(variable) or name in self.touched and self.old(name).builds_with(variable)
            else:
                passes = next_file.left(variable) or MADE.search(other) and re.search(rf"\b(?:g?make|just)\b[^\n;&|]*\b{re.escape(variable)}=", file.text)
            if passes:
                found[variable] = origin
        for called, words, _ in self._calls(name):
            if called == other and (origin := next((news[used] for used in file.variables.used(words) if used in news), None)):
                found |= dict.fromkeys(WORDS, origin)
        return found

    def follow(self, source: str, news: dict[str, _Origin], calls: dict[str, _Origin], readers: dict[str, list[str]]) -> Iterator[tuple[_Origin, str, _beside.Install, int]]:
        """The commands of other files that go by what is new in one, each with what that is."""
        waiting = [(source, news, True)] + [(other, dict.fromkeys(WORDS, origin), False) for other, origin in calls.items()]
        seen = defaultdict(set)
        while waiting:
            name, given, up = waiting.pop()
            file = self.file(name)
            held = {variable: origin for variable, origin in file.spread(given).items() if variable not in seen[name, up]}
            if not held:
                continue
            seen[name, up] |= held.keys()
            for one in file.commands.installs if name != source else ():
                for word, line in one.words:
                    if origin := next((held[used] for used in file.variables.used(word) if used in held), None):
                        yield origin, name, one, line
            for reader in readers.get(name, ()) if up else ():
                since, other = self.takes(reader)[name], self.file(reader)
                fixed = {variable for variable in held if not other.left(variable) and any(other.variables.numbers[at] > since for at in other.variables.setting[variable])}
                waiting.append((reader, {variable: origin for variable, origin in held.items() if variable not in fixed}, True))
            waiting += [(other, self._handed(name, other, held), False) for other in self.named(name) if _runs(other)]


def _shown(file: _File, one: _beside.Install) -> str:
    """A command as it stands in its file."""
    return _wording.brief(re.sub(r"\$\{(\w+)\}", lambda match: file.commands.wrote.get(match[1], match[0]), one.said[0]), 100)


def news(now: _one.Project, before: _one.Project, files: Iterable[str], only: str = "") -> Iterator[str]:
    """What a change gives to the install commands of files that it left alone; `only` keeps to one ecosystem."""
    top, root = now.rest[0].root, now.root.resolve()
    flow = _Flow(now, before, ((root / file).relative_to(top).as_posix() for file in files if not UNREAD.search(file) and not {*_files.FIXTURES, "node_modules"} & set(file.split("/"))))
    readers, naming = flow.readers()
    sources = [name for name in sorted(flow.touched) if name in readers and (not _registries.PROGRAM.search(name) or GIVES.search(flow.file(name).text)) or (_beside.may(name) or _runs(name)) and any(map(_runs, flow.named(name)))]
    found = defaultdict(dict)
    for name, values, calls in flow.news(sources):
        for origin, other, one, line in flow.follow(name, values, calls, readers):
            if only in ("", one.ecosystem):
                found[origin].setdefault(flow.file(other).place(line), _shown(flow.file(other), one))
    for origin, places in found.items():
        yield f"{origin.place} {origin.what}, by which {_wording.some(list(places), 3)} {'installs' if len(places) == 1 else 'install'} (`{next(iter(places.values()))}`)"
    for name in sorted(filter(_beside.may, naming)):
        for one, line, other in flow.lists(name):
            if only in ("", one.ecosystem):
                yield f"{flow.file(name).place(line)} installs what it reads from {other}, which changed (`{_shown(flow.file(name), one)}`)"
