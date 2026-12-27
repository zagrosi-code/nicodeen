"""What an install command gets from other files than its own: a variable that one of them sets, the words of a call, and what it reads there.

Many files call something `VERSION`, so the same name in two of them says little. A value is followed where one file names the other: up to
those that take it in, by `source`, `include` or `env_file`, and from there down to the scripts, images, actions and workflows that they run.
What gets to a command in another way, such as from the settings of a CI service, is not known here.
"""

from __future__ import annotations

import functools
import os
import posixpath
import re
from collections import defaultdict, deque
from collections.abc import Collection, Iterable, Iterator
from typing import NamedTuple

from ..changes import provenance as _provenance
from ..core import wording as _wording
from . import beside_manifests as _beside
from . import command_lines as _lines
from . import named_registries as _registries
from . import one_file as _file
from . import one_project as _one
from . import package_files as _files
from . import package_locks as _locks

JOINED = _lines.JOINED
ROUNDS = 4  # How often to look for files that take in those that were found last.
PATH = re.compile(r"(?:\$\w+(?=/))?(/?[\w.-]+(?:/[\w.-]+)*)")  # Without the variable that it may begin with.
MIXED = re.compile(r"(?<![\w./${}-])[\w./-]*\$\{?\w+\}?[\w./${}-]*")  # One with a variable somewhere, such as `docker/$NAME/Dockerfile`.
LONGEST = 300  # How many signs a path may have.
# Files that a program finds by itself in the folder where it runs, each with words that say so.
FOUND = [(re.compile(file), set(words.split())) for file, words in (
    (r"(?:[dD]ocker|[cC]ontainer)file", "docker podman buildah buildx build kaniko context target"), (r"(?:GNU)?[mM]akefile", "make gmake MAKE"), (r"[jJ]ustfile", "just"), (r"tox\.ini", "tox"),
    (r"(?:docker-)?compose(?:\.[\w-]+)?\.ya?ml", "compose"), (r"docker-bake(?:\.override)?\.(?:hcl|json)", "bake"), (r"package\.json", "npm pnpm yarn bun"))]
MADE = re.compile(r"(?i)(?:makefile|justfile|\.mk)$")
ACTION, USES = re.compile(r"(?:^|/)action\.ya?ml$|(?:^|/)\.github/workflows/"), re.compile(r"""\buses:[ \t]*["']?[.$]/([^\s"'@#]+)""")  # Neither an action nor a workflow is run in another way.
STARTS, CONTAINED = re.compile(r"[ \t]*(?:ENTRYPOINT|CMD)\b"), re.compile(r"\benvironment\b|\benv_file\b|[ \t](?:-e|--env(?:-file)?)[ \t=]")  # What an image runs in the end, and words that give a container variables for that.
COMPOSE = re.compile(r"(?:^|/)(?:docker-)?compose(?:\.[\w-]+)?\.ya?ml$")
# Where a script takes in another file, up to the name of that. A dot does so only where a command begins: `jq . a.json` and `docker build . -f a` say something else.
TAKES = re.compile(r"""(?:(?:^|[;&|({"'`\x1f]|\b(?:then|do|else|if|RUN)[ \t]|[\w"]:[ \t]|-[ \t])[ \t]*\.|(?:^|[\s;&|({"'`-])(?:source|call|import|s?include))[ \t]+[^;|&\n\x1f]*$""")
INSIDE = re.compile(r"""(\b(?:export|eval|env)[ \t]+["']?)?(?:\$\(|`)[^()`]*$""")  # A file that a command reads whose output is a value. Behind these words, it is a list of variables.
DATA, SHARES = re.compile(r"(?i)\.(?:ya?ml|json5?|toml|cfg|ini|xml|csv|tf|hcl)$"), re.compile(r"""\b(?:include|local|template|extends|env[_-]?file)["']?:[ \t]*["']?/?$""")  # Files whose keys are no variables, but where one shares them.
ASKED = re.compile(r"(?i)dependenc|packagemanager|\brequires\b(?!-)")  # What a manifest asks for by these names is looked up anyway.
CALL, AGAIN = re.compile(rf"""["']?[ \t{JOINED}]+([^\n;|&)]*)"""), 4  # The words behind a script, and how often its name may follow in one command: `docker run -v ./setup.sh:/setup.sh image /setup.sh ruff`.
UNREAD = re.compile(r"(?i)\.(?:mdx?|rst|adoc|html?|svg|lock|po|snap)$|(?:^|/)(?:licen[cs]e|changelog)[^/]*$")  # Texts for people, and what tools wrote.
PLACES = (*_registries.FILES, "ci/*", "*/ci/*", "tools/*", "*/tools/*", "*.githooks/*", "*.hcl", "*Vagrantfile")


class _Origin(NamedTuple):
    """Something new that a command may go by: where it stands, what it is, and the changed file that it comes from."""

    place: str
    what: str
    file: str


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
        self.now, self.before, self.touched = now.rest[0], before.rest[0], set(touched)
        self.file, self.old = functools.cache(self._read), functools.cache(functools.partial(self._read, old=True))
        self.named, self.takes, self.calls, self.like, self.new, self.asks, self.gives, self.had = map(functools.cache, (
            self._named, self._takes, self._calls, self._like, self._new, self._asks, self._gives, self._had))

    def _read(self, name: str, old: bool = False, data: bool = False) -> _file.File:
        """A file with its commands, or as data, since those of a `package.json` are only its scripts."""
        if old and name not in self.touched:
            return self.file(name)
        try:
            return _file.File(f"{name}5" if data else name, _locks.decoded((self.before if old else self.now).data(name, _locks.LARGEST)))
        except (OSError, ValueError):
            return _file.File(name, "")  # It is not there, or it is no text.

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

    @functools.cached_property
    def near(self) -> list[str]:
        """The files that name one that changed."""
        return self.naming(self.touched)

    def _find(self, text: str, here: str, read: bool = False) -> dict[str, list[tuple[int, int]]]:
        """The files that a text names, each with the places where it does. `here` is the folder of the file that the text is from, and `read` says that it is all about files."""
        words, found = defaultdict(set), defaultdict[str, list[tuple[int, int]]](list)
        for token in set(PATH.findall(text)):
            if (word := token.rpartition("/")[2]) in self.known:
                words[word].update(self._meant(token, here, read))
        for word, files in words.items():
            # Where one path leads to a file, the others of the same name count for it too: an image runs a script from where it was copied to.
            if files and (places := list(_places(word, text))):
                found.update((file, list(places)) for file in files)
        for match in MIXED.finditer(text):
            for file in self.like(re.sub(r"\$\{\w+\}|\$\w+", "*", match[0])):
                found[file].append(match.span())
        return found

    def _meant(self, token: str, here: str, read: bool) -> list[str]:
        """The files that a path can mean: the one in its place, or else those whose path ends alike."""
        bare = not re.search("[./]", token) and not _runs(token)
        if bare and not read:
            return []  # `run` is a word like others, although there may be a `bin/run`, but in `$(cat VERSION)`, any word can be a file.
        word, exact = token.rpartition("/")[2], {posixpath.normpath(posixpath.join(place, token.lstrip("/"))) for place in (here, "")}
        files = ["/".join(file) for file in self.known[word]]
        if bare or any(file in exact for file in files):
            return [file for file in files if file in exact]
        parts = [part for part in re.sub(r"^.*\.\./", "", token).split("/") if part not in ("", ".")]
        if len(parts) == 1 and any(file.fullmatch(word) for file, _ in FOUND):
            return []
        return [file for file, own in zip(files, self.known[word]) if all(a == b for a, b in zip(reversed(own), reversed(parts)))]

    def _like(self, token: str) -> list[str]:
        """The scripts and images that a path with variables in it can mean, each of which stands as a `*` there. One that says nothing but the kind of file means none."""
        parts = [part for part in re.sub(r"^.*\.\./", "", token).split("/") if part not in ("", ".")]
        while parts and not parts[0].strip("*"):
            parts.pop(0)
        if "*" not in "".join(parts) or not _runs("/".join(parts).replace("*", "x")) or len(parts) == 1 and not re.search(r"\w\w.*\.|file$", parts[0]):
            return []
        shapes = [re.compile(".*".join(map(re.escape, part.split("*")))) for part in reversed(parts)]
        return ["/".join(own) for word, places in self.known.items() if shapes[0].fullmatch(word)
                for own in places if len(own) >= len(shapes) and all(shape.fullmatch(part) for shape, part in zip(shapes, reversed(own)))]

    def _named(self, name: str, old: bool = False) -> dict[str, list[tuple[int, int]]]:
        """The files that one names, each with the places in its text where it does, and those that a program finds by itself where this one runs it."""
        if not (_holds(name) or _runs(name)):
            return {}  # A list of who looks after which script runs none of them.
        file, here = (self.old if old else self.file)(name), posixpath.dirname(name)
        found = {other: places for other, places in self._find(file.text, here).items() if not ACTION.search(other)}
        if file.aside:
            found = {other: kept for other, places in found.items() if (kept := [place for place in places if file.line(file.begin(place[0])) not in file.aside])}
        for path in USES.findall(file.text):
            found |= dict.fromkeys(self._action(path.strip("/").split("/")), [])
        ends, homes = self.homes
        folders = {posixpath.normpath(posixpath.join(place, token.lstrip("/"))) for token in set(PATH.findall(file.text)) if token.rpartition("/")[2] in ends for place in (here, "")}
        for folder in ({"" if place == "." else place for place in folders} | {here, ""}) & homes.keys():
            for other, words in homes[folder]:
                if other not in found and words & file.words:
                    found[other] = []
        for image in [other for other in found if _file.IMAGE.search(other)] if CONTAINED.search(file.text) and not _file.IMAGE.search(name) else ():
            starts = self.file(image)
            found |= {other: [] for other, places in self.named(image).items() if other not in found and any(STARTS.match(starts.text, starts.begin(at)) for at, _ in places)}
        found.pop(name, None)
        return found

    def _action(self, parts: list[str]) -> list[str]:
        """The action or the workflow of this repository that a workflow uses, also where that has it in a folder of its own."""
        found = [own for end in ([], ["action.yml"], ["action.yaml"]) for own in self.known.get((parts + end)[-1], ()) if own == (parts + end)[-len(own):]]
        return ["/".join(max(found, key=len))] if found else []

    def _new(self, text: str, name: str) -> list[str]:
        """The files that changed and from which some words of a file read something new."""
        found, file = [], self.file(name)
        names = "\n".join((text, *(said for used in file.variables.used(text) for said in file.rows(used)), *(file.functions.get(word, "") for word in set(re.findall(r"[\w-]+", text)))))  # A variable or a function can stand for the file.
        others = self._find(names, posixpath.dirname(name), read=True)
        elsewhere = {token.rpartition("/")[2] for token in PATH.findall(names)} - set(map(posixpath.basename, others))  # Such as `/tmp/tools.txt`, where an image has a copy.
        for other in (*others, *(other for other in self.named(name) if posixpath.basename(other) in elsewhere)):
            if other in self.touched and other != name and not _files.lockfile(other) and self._differs(other, text):
                found.append(other)
        return sorted(found)

    def _differs(self, name: str, text: str) -> bool:
        """Whether a file says something new to some words that read it. Where they name keys of a data file, as in `jq .tools.ruff`, only the values of those count."""
        data, asks = posixpath.basename(name) == "package.json", _files.manifest(name)
        now, old = (self._read(name, data=True), self._read(name, True, True)) if data else (self.file(name), self.old(name))
        if not _more(now.text.split("\n"), old.text.split("\n")) or asks and ASKED.search(text):
            return False
        known = now.variables.setting.keys() | old.variables.setting.keys() if data or DATA.search(name) or not _program(name) else set()
        paths = [keys for path in re.findall(r"[\w-]+(?:\.[\w-]+)*", re.sub(r"""[]["']+""", ".", text)) if path != posixpath.basename(name) and (keys := [key for key in path.replace("-", "_").split(".") if key in known])]
        return any(_moved(keys, now, old) for keys in paths) if paths or asks else True

    def lists(self, name: str) -> Iterator[tuple[_beside.Install, int, str]]:
        """The commands of a file that install what they read from another one that changed, each with its line and the name of that."""
        for one, line, texts in self.file(name).reads():
            yield from ((one, line, other) for other in dict.fromkeys(other for text in texts for other in self.new(text, name)))

    def _asks(self, name: str, end: int) -> str:
        """The file that changed and from which some words of a call come, as in `./setup.sh $(cat VERSION)`."""
        said = self.file(name).text[end:end + _file.NEAR].partition("\n")[0]
        return next(iter(self.new("\n".join(map("".join, _file.READS.findall(said))), name)), "")

    @functools.cached_property
    def reading(self) -> dict[str, dict[str, _Origin]]:
        """For each file, the variables that it sets by what it reads from another one that changed."""
        found = defaultdict(dict)
        for name in self.near:
            file = self.file(name)
            for variable, places in file.variables.setting.items():
                for at in places:
                    if (text := file.read(at)) and (other := next(iter(self.new(text, name)), "")):
                        found[name].setdefault(variable, _Origin(file.place(file.variables.numbers[at]), f"reads {variable} from {other}, which changed", other))
        return found

    def _takes(self, name: str) -> dict[str, tuple[int, set[str] | None, bool]]:
        """The files with whose values another one goes on: from which line on, with which of them if not with all, and whether a program puts them out there, which may give them other names."""
        file, found = self.file(name), {}
        for other, places in self.named(name).items():
            for start, _ in places or [(0, 0)]:
                begins = file.begin(start)
                before = file.text[max(begins, start - _file.NEAR):start]
                line = before + file.text[start:start + _file.NEAR].partition("\n")[0] if places else ""
                inside = INSIDE.search(before)
                if (printed := bool(inside[1] if inside else _file.WRITES.search(line))) or TAKES.search(before):
                    found[other] = (file.line(start), None, printed)
                elif _program(other):
                    if handed := self.file(other).handed:
                        found.setdefault(other, (file.line(start), handed, False))
                elif not inside and (SHARES.search(before) or file.line(begins) in file.below("include", "env_file") if DATA.search(other) else not _file.COPIES.match(file.text, begins)):
                    found.setdefault(other, (file.line(start), None, False))
        near = posixpath.join(posixpath.dirname(name), ".env")
        if near in self.touched and (COMPOSE.search(name) or "dotenv" in file.text):
            found.setdefault(near, (0, None, False))
        return found

    def below(self, name: str) -> Iterator[str]:
        """The files with commands that go by the values of another one: those that it runs, and those that it takes in."""
        return (other for other in self.named(name) if _runs(other) or _holds(other) and other in self.takes(name))

    def naming(self, files: Iterable[str]) -> list[str]:
        """The files with commands that have the name of one of these in them; an action is called by its folder."""
        words = {posixpath.basename(posixpath.dirname(name) if posixpath.basename(name) in ("action.yml", "action.yaml") else name) for name in files} - {""}
        return sorted(filter(_holds, _registries.holding(self.now.root, self.now.commit, sorted(words), *(f":(icase){name}" for name in PLACES)) or ())) if words else []

    @functools.cached_property
    def readers(self) -> dict[str, list[str]]:
        """For each file that has something new, and for each that takes one in, those that take it in themselves."""
        found, new, holding = defaultdict(list), {*self.touched, *self.reading}, [*self.near, *self.naming(self.reading)]
        seen = set(new)
        if beside := {posixpath.dirname(name) for name in new if posixpath.basename(name) == ".env"}:  # Which many find without its name.
            holding += [file for places in self.known.values() for parts in places if (file := "/".join(parts)) not in self.near and posixpath.dirname(file) in beside]
        for _ in range(ROUNDS):
            last, new = new, set()
            for name in dict.fromkeys(holding):
                for other in self.takes(name).keys() & last:
                    found[other].append(name)
                    new |= {name} - seen
            seen |= new
            holding = self.naming(new)
        return found

    def _calls(self, name: str, old: bool = False) -> list[tuple[str, list[str], int]]:
        """The words that a file calls each script with, and where."""
        file, found = (self.old if old else self.file)(name), []
        for other, places in self.named(name, old).items():
            if _runs(other) and not _file.IMAGE.search(other) and not MADE.search(other):
                again = until = 0
                for _, end in sorted(places):
                    again = again + 1 if end < until else 0
                    if again < AGAIN and not _file.COPIES.match(file.text, file.begin(end)):
                        if match := CALL.match(file.text, end):
                            until = match.end()
                        found.append((other, _file.words(match[1].replace(JOINED, " ")) if match else [], end))
        return found

    def _reached(self, names: Iterable[str]) -> tuple[str, ...]:
        """Some files, and those with commands to which a value can get from them."""
        waiting = list(names)
        found = set(waiting)
        while waiting:
            name = waiting.pop()
            new = {*self.readers.get(name, ()), *self.below(name)} - found
            found |= new
            waiting += new
        return tuple(sorted(found))

    @functools.cached_property
    def needed(self) -> set[str]:
        """The variables by which the install commands go to which anything new can get."""
        files = [self.file(name) for name in self._reached(self.sources)]
        found = _file.needed(files, (used for file in files for one in file.commands.installs for word, _ in one.words for used in file.variables.used(word)))
        return _file.needed(files, {*found, *(used for file in files for _, words, _ in self.calls(file.name) for used in file.variables.used(" ".join(words)))}) if found & _file.WORDS else found

    @functools.cached_property
    def sources(self) -> list[str]:
        """The files with something new for others."""
        return sorted({*self.reading, *(name for name in self.near if any(self.asks(name, end) for _, _, end in self.calls(name))),
                       *(name for name in self.touched if name in self.readers or any(self.below(name)))})

    def news(self) -> Iterator[tuple[str, dict[str, _Origin], dict[str, dict[str, _Origin]]]]:
        """For each such file, the needed variables that have another value there, and for each script that it calls with other words what that calls them."""
        had, has, called = defaultdict(dict), defaultdict(dict), defaultdict(list)
        for other, words, _ in (call for name in self.sources for call in self.calls(name, True)):
            called[other].append(words)
        for name in self.sources:
            for file, values in ((self.old(name), had), (self.file(name), has)):
                for variable in self.needed & file.variables.setting.keys():
                    values[variable].update(file.values(variable))
        for name in self.sources:
            file, old, found = self.file(name), self.old(name), {variable: origin for variable, origin in self.reading.get(name, {}).items() if variable in self.needed}
            for variable in self.needed & file.variables.setting.keys():
                for value, (spelled, rows) in file.values(variable).items():
                    if value not in had[variable]:
                        before = {row for _, lines in had[variable].values() for _, row in lines}
                        found.setdefault(variable, _Origin(file.place(next((number for number, row in rows if row not in before), rows[0][0])), f"changes {spelled}", name))
            for variable in self.needed & old.variables.setting.keys() - file.variables.setting.keys():
                values = old.values(variable)
                if values and not values.keys() & has[variable].keys():
                    found[variable] = _Origin(name, f"no longer sets {next(iter(values.values()))[0]}", name)
            calls, saying = defaultdict[str, dict[str, _Origin]](dict), {other for other, words, _ in self.calls(name) if words}
            for other, words, end in self.calls(name):
                if words not in (known := called[other]) and (words or other not in saying):  # Where no word follows, somebody may only speak of the script.
                    longest = range(max(map(len, (words, *known))))
                    new = [number for number in longest if not any(old[number:number + 1] == words[number:number + 1] for old in known)] or longest if words or known else ()
                    calls[other] |= dict.fromkeys(self.file(other).called(number + 1 for number in new), _Origin(file.place(file.line(end)), f"calls {other} with other words", name))
                if words and (changed := self.asks(name, end)):
                    calls[other] |= dict.fromkeys(self.file(other).called(range(1, len(words) + 1)), _Origin(file.place(file.line(end)), f"calls {other} with what it reads from {changed}, which changed", changed))
            yield name, found, calls

    def _spread(self, name: str, news: dict[str, _Origin]) -> dict[str, _Origin]:
        """Some variables that have another value in a file, and those that it sets by them."""
        file, found, waiting, users = self.file(name), dict(news), list(news), defaultdict(list)
        for other in self.needed & file.variables.setting.keys():
            for used in file.uses(other):
                users[used].append(other)
        while waiting:
            used = waiting.pop()
            new = [other for other in users[used] if other not in found]
            found |= dict.fromkeys(new, found[used])
            waiting += new
        return found

    def _handed(self, name: str, other: str, news: dict[str, _Origin]) -> dict[str, _Origin]:
        """Of the variables that have another value in one file, those that have it in another one that it runs, too, and the words that it calls it with."""
        file, next_file, found = self.file(name), self.file(other), dict[str, _Origin]()
        for variable in news.keys() - _file.WORDS:
            if _file.IMAGE.search(other):
                passes = variable in next_file.arguments and (file.builds_with(variable) or name in self.touched and self.old(name).builds_with(variable))
            else:
                passes = next_file.left(variable) or MADE.search(other) and re.search(rf"\b(?:g?make|MAKE|just)\b[^\n;&|]*\b{re.escape(variable)}=", file.text)
            if passes:
                found[variable] = news[variable]
        for words in (words for called, words, _ in self.calls(name) if called == other):
            for number, word in enumerate(words, 1):
                if origin := next((news[used] for used in file.variables.used(word) if used in news), None):
                    found = dict.fromkeys(next_file.called([number]), origin) | found
        return found

    def _taken(self, name: str, other: str, news: dict[str, _Origin]) -> dict[str, _Origin]:
        """Of the variables that have another value in one file, those that have it in another one that goes on with it, too: all that this does not set again below."""
        (since, names, _), file = self.takes(other)[name], self.file(other)
        return {variable: origin for variable, origin in news.items() if (names is None or variable in names)
                and (file.left(variable) or not any(file.variables.numbers[at] > since for at in file.variables.setting.get(variable, ())))}

    def follow(self, source: str, news: dict[str, _Origin], calls: dict[str, dict[str, _Origin]]) -> Iterator[tuple[_Origin, str, _beside.Install, int]]:
        """The commands of other files that go by what is new in one, each with what that is."""
        given = {(source, True): news} | {(other, False): origins for other, origins in calls.items()}
        waiting, seen = deque(given), defaultdict(set)
        while waiting:
            name, up = place = waiting.popleft()
            held = {variable: origin for variable, origin in self._spread(name, given.pop(place)).items() if variable not in seen[place]}
            seen[place] |= held.keys()
            for one in self.file(name).commands.installs if name != source else ():
                for word, line in one.words:
                    if origin := next((held[used] for used in self.file(name).variables.used(word) if used in held), None):
                        yield origin, name, one, line
            for other, on in [*((other, True) for other in (self.readers.get(name, ()) if up else ())), *((other, False) for other in self.below(name))] if held else ():
                handed = self._taken(name, other, held) if on else self._handed(name, other, held)
                if new := {variable: origin for variable, origin in handed.items() if variable not in seen[other, on]}:
                    if (other, on) not in given:
                        waiting.append((other, on))
                    given.setdefault((other, on), {}).update(new)

    @functools.cached_property
    def beside(self) -> dict[str, list[str]]:
        """The files that name one that changed and is neither a program nor read already, each with those."""
        return {name: others for name in self.near if (others := [
            other for other in self.named(name) if other in self.touched and not (_program(other) or _files.manifest(other)) and self.file(other).text != self.old(other).text])}

    @functools.cached_property
    def around(self) -> list[_file.File]:
        return [self.file(name) for name in {*self._reached(self.beside), *self.sources}]

    def _gives(self, variable: str) -> set[str]:
        """The files that give a variable a value."""
        return {file.name for file in self.around if any(file.values(variable))}

    def _had(self, variable: str) -> set[str]:
        return {value for file in self.around for value in self.old(file.name).values(variable)}

    def unsure(self) -> Iterator[tuple[str, _beside.Install, int, str, str]]:
        """The commands by a variable that no file here sets, behind one that names a file that changed and may be where the value comes from."""
        for name, others in self.beside.items():
            names = self._reached([name])
            for file, (one, line, variable) in ((file, wanting) for file in names for wanting in self.file(file).wanting):
                if self.gives(variable).isdisjoint(names):
                    yield from ((file, one, line, variable, other) for other in others if self._may(name, other, variable))

    def _may(self, name: str, other: str, variable: str) -> bool:
        """Whether a variable may come from a changed file that another one names: a program puts out what it says, or it has a new value for a part of the name, such as for `ruff` of `RUFF_VERSION`."""
        now, old, had = self.file(other), self.old(other), self.had(variable)
        if self.takes(name).get(other, (0, None, False))[2] and variable not in now.variables.setting:
            return True
        keys = {key for part in {variable, *variable.split("_")} for key in now.spelled.get(part.lower(), ())}
        return any(_more(*(_worth(file, key, had) for file in (now, old))) for key in keys if key.lower() != "version")


def _moved(keys: list[str], now: _file.File, old: _file.File) -> bool:
    """Whether there is a new value under some keys, each of which stands in the table of the one before."""
    return _more(*(_worth(file, keys[-1]) for file in (now, old))) and all(now.rows(table) != old.rows(table) for table in keys[:-1])


def _worth(file: _file.File, key: str, but: Collection[str] = ()) -> list[str]:
    """The values of a key, place by place, without some."""
    return [value for value, _, _ in file.each(key) if value not in but]


def _more(new: list[str], old: list[str]) -> bool:
    """Whether anything is new in a list, or has another place in it. Where some only went, nothing is."""
    rest = iter(old)
    return not all(one in rest for one in new)


def _program(name: str) -> bool:
    """Whether a file is a script or other code, whose variables are its own."""
    return _runs(name) or _registries.PROGRAM.search(name) is not None


def _shown(file: _file.File, one: _beside.Install) -> str:
    """A command as it stands in its file, up to where the brackets in it close."""
    begins, ends = one.said.span()
    said, rest = file.text[begins:ends], file.text[ends:ends + _file.NEAR].partition("\n")[0]
    while said.count("(") > said.count(")") and ")" in rest:
        more, _, rest = rest.partition(")")
        said += more + ")"
    return _wording.brief(re.sub(r"\$\{(\w+)\}", lambda match: file.commands.wrote.get(match[1], match[0]), said), 100)


def news(now: _one.Project, before: _one.Project, files: Iterable[str], only: str = "") -> Iterator[str]:
    """What a change gives to the install commands of files that it left alone; `only` keeps to one ecosystem."""
    top, root = now.rest[0].root, now.root.resolve()
    flow = _Flow(now, before, ((root / file).relative_to(top).as_posix() for file in files
                               if not UNREAD.search(file) and not _files.lockfile(file) and not {*_files.FIXTURES, "node_modules"} & set(file.split("/"))))
    found = defaultdict(dict)
    for name, values, calls in flow.news() if flow.sources and flow.needed else ():
        for origin, other, one, line in flow.follow(name, values, calls):
            if only in ("", one.ecosystem):
                found[origin].setdefault(flow.file(other).place(line), _shown(flow.file(other), one))
    for origin, places in found.items():
        yield f"{origin.place} {origin.what}, by which {_wording.some(list(places), 3)} {'installs' if len(places) == 1 else 'install'} (`{next(iter(places.values()))}`)"
    told = {(origin.file, place) for origin, places in found.items() for place in places}
    for name in flow.near:
        for one, line, other in flow.lists(name):
            if only in ("", one.ecosystem) and (other, place := flow.file(name).place(line)) not in told:
                told.add((other, place))
                yield f"{place} installs what it reads from {other}, which changed (`{_shown(flow.file(name), one)}`)"
    for name, one, line, variable, other in flow.unsure():
        if only in ("", one.ecosystem) and (other, place := flow.file(name).place(line)) not in told:
            told.add((other, place))
            yield f"{place} installs by {_wording.brief(flow.file(name).commands.wrote.get(variable, variable), 40)}, maybe from {other}, which changed (`{_shown(flow.file(name), one)}`)"
