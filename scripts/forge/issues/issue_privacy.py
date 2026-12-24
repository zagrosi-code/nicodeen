"""Find what a draft may not carry to where it goes: a secret, the home folder, and what not everyone there can read."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterator
from itertools import accumulate, chain
import os
from pathlib import Path
import re
from typing import Any

from ..core import redaction as _redaction
from ..core import wording as _wording
from ..pull_requests import pull_requests as _pull_requests
from . import issue_reader as _issue_reader
from . import issue_shelf as _issue_shelf
from . import issue_text as _issue_text

COPIED = range(8, 17)  # Half words in a row that show a copy: all of a short text, or eight words of a longer one.
SIGN = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]")  # Half a word: its script puts no space between two.
WORD = re.compile(rf"{SIGN.pattern}|(?:(?!{SIGN.pattern})\w)+")
# Names on GitHub are of plain letters, and with these flags `\w` means only such. Right before one may stand Japanese, which puts no space there, a
# Russian word cut short by a dot, two dashes or dots, or a dash of its own. What may start in so many places has an end, or a long text takes hours.
FLAGS, END = re.IGNORECASE | re.ASCII, r"(?!\w|-\w)"
FREE = r"(?:(?<![\w.-])|(?<=--)|(?<=\.\.)|(?<=(?<![\w.-])-)|(?<=[^\x00-\x7f]\.))"
NAME = re.compile(rf"{FREE}(?<!/)(\w[\w.-]{{0,99}}+/[\w.-]++)(?:#\d+|@[0-9a-f]{{7,40}}){END}", FLAGS)  # What GitHub makes a link of.
# An address on a GitHub server that leads to a repository. What can be nothing else has a way of its own before the name, or more after it.
PORT = r"(?::\d+)?/+"
PUBLIC = (rf"(?P<sure>(?:api|uploads)\.github\.com{PORT}repos|(?:codeload|(?:docker|maven)\.pkg)\.github\.com|raw\.github(?:usercontent)?\.com(?:{PORT}wiki)?"
          rf"|(?:media\.githubusercontent\.com{PORT}media|patch-diff\.githubusercontent\.com{PORT}raw))"
          r"|(?:(?:www|redirect|ssh)\.)?github\.com|github\.dev|codespaces\.new|vscode\.dev/github")
COMPANY = (rf"(?P<sure>(?:api|uploads)\.SERVER{PORT}repos|(?:codeload|docker|maven|media)\.SERVER|SERVER{PORT}(?:api/(?:uploads|v3)/repos|codeload|media|_registry/maven)"
           rf"|(?:raw\.SERVER|SERVER{PORT}raw)(?:{PORT}wiki)?)|(?:(?:www|redirect|ssh)\.)?SERVER")
REPOSITORY = (r"(?::\d+)?[/:]/*(?P<name>(?!(?:api|orgs|users)/)[\w.-]+/[\w.-]*[\w-])"
              r"(?P<inside>/(?:actions|archive|blame|blob|commits?|compare|discussions|issues|milestones?|projects|pulls?|raw|releases|security|tags|tree|wiki)\b)?")
HOST = re.compile(FREE + r"(?=(?:(?:api|codeload|docker|maven|media|raw|redirect|ssh|uploads|www)\.)?([\w-]{1,63}+(?:\.[\w-]{1,63}+){1,9})(?::\d+)?[/:]/*[\w.-]+/)", FLAGS)  # May be one.


class Gate:
    """Checks texts on their way to one repository, whose `reach` says who will read them there."""

    def __init__(self, root: Path, place: _issue_reader.Place, about: dict[str, Any]) -> None:
        self.server, self.reach = place[0], about["reach"]
        self.own = {name.lower() for name in ("/".join(place[1:]), about["nameWithOwner"])}
        self.kept = _issue_shelf.held_back(root) if self.reach else {}
        self.copies: dict[tuple[str, ...], list[tuple[str, str]]] = {}  # The issues that each run of words gives away.
        for issue, told in self.kept.items():
            for run in {run for text in told for said in _issue_text.readings(text) for run in _runs(said)}:
                self.copies.setdefault(run, []).append(issue)
        self.known: dict[tuple[str, str], str | None] = {(self.server, name): self.reach for name in self.own}

    def unfit(self, text: str) -> Iterator[str]:
        """Why a text may not go there."""
        said = _issue_text.readings(text)
        for number, line, safe in ((number, *pair) for one in said for number, pair in enumerate(zip(one.splitlines(), _redaction.redact(one, note=True).splitlines()), 1)):
            if line != safe:
                yield f"looks like a secret in line {number}: {_wording.brief(_issue_text.hide(safe), 160)}"
                break
        if any(map(_names_home, said)):
            yield "names your home folder: write the path from the project's own folder"
        if _issue_text.INVISIBLE.search(text):
            yield "has invisible characters, which nobody sees here: take them out"
        if self.reach and (how := next(chain.from_iterable(chain(self._named(one), self._given_away(one)) for one in said), None)):
            yield how

    def _named(self, text: str) -> Iterator[str]:
        """The repositories that a text names and that not everyone there can read. An address that leads into none, such as github.com/features/actions,
        may be no repository at all, and beside a company's server `gh` may not be signed in to github.com: there only what is known counts."""
        named = [(self.server, match[1], True) for match in NAME.finditer(text)]
        servers = dict.fromkeys((self.server, _issue_reader.EVERYONE, *(server for server, _ in self.kept)))
        servers |= dict.fromkeys(host for host in {host.lower() for host in HOST.findall(text)} - servers.keys() if _pull_requests.signed_in(host))
        for server in servers:
            start = PUBLIC if server == _issue_reader.EVERYONE else COMPANY.replace("SERVER", re.escape(server))
            for match in re.finditer(rf"{FREE}(?:{start}){REPOSITORY}", text, FLAGS):
                for whole in dict.fromkeys((match["name"], re.sub(r"(?<=\w)-+$", "", match["name"]))):  # A dash may follow a name or end it.
                    name = re.sub(r"(?:\.wiki)?(?:\.git)?$", "", whole)
                    sure = match["sure"] or match["inside"] or name != whole
                    named.append((server, name, sure and (server == self.server or server != _issue_reader.EVERYONE)))
        for server, name, sure in named:
            if _issue_reader.wider(self.reach, reach := self._reach(server, name)) and (sure or reach is not None):
                yield f"names {name}, which " + ("this account cannot read" if reach is None else "not everyone there can read")

    def _given_away(self, text: str) -> Iterator[str]:
        """How a text names or repeats an issue that not everyone there could read when it was read here: they may by now."""
        for server, repository in dict.fromkeys((server, name.partition("#")[0]) for server, name in self.kept):
            ways = "|".join(re.escape(name).replace("/", r"[\\/]+") for name in _issue_text.readings(repository))
            if repository.lower() not in self.own and re.search(rf"{FREE}(?:{ways}){END}(?!\.(?!(?:git|wiki)\b)\w)", text, FLAGS) and self._closed(server, repository):
                yield f"names {repository}, which not everyone there can read"
        for run in (run for room in COPIED if self.copies for run in _runs(text, room)):
            for server, name in self.copies.get(run, ()):
                if self._closed(server, name.partition("#")[0]):
                    yield f"repeats {name}, which not everyone there can read: “{' '.join(run)}”"

    def _closed(self, server: str, name: str) -> bool:
        return server != self.server or _issue_reader.wider(self.reach, self._reach(server, name))

    def _reach(self, server: str, name: str) -> str | None:
        """Whom a repository reaches, asked for once."""
        key = (server, name.lower())
        if key not in self.known:
            self.known[key] = _issue_reader.reach((server, *name.split("/", 1)))
        return self.known[key]


def _names_home(text: str) -> bool:
    """Whether a text names the user's own home folder, as any shell, system, container or option may write it: C:\\Users\\ada, /mnt/c/Users/ada,
    /host_mnt/Users/ada, /var/home/ada, -I/home/ada/include. A project may have a src/Users/ada of its own, so behind other folders it is that one only
    where they lead there from the top of the disk, as an editor, a web server or a compiler writes it: vscode://file/Users/ada, /@fs/Users/ada,
    ../../Users/ada."""
    names = Path(os.path.expanduser("~")).parts[1:]
    names = names[1:] if names[:1] == ("var",) else names
    way = r"[\\/]+" + r"[\\/]+".join(map(re.escape, names)) + rf"(?a:{END})"
    start = r"(?a:(?<![\w.\\/])|(?<![\w.\\/-])-{1,2}\w+)"
    disk = r"(?:[a-z]:|(?:/cygdrive|(?:/run/desktop)?/mnt(?:/host)?)?/[a-z]|/host_mnt|[\\/]+wsl(?:\$|\.localhost)[\\/]+[^\\/\s]+|/var|/System/Volumes/Data)?"
    found = re.search(start + disk + way, text, re.IGNORECASE) or re.search(rf"(?:://(?:file|[\w-]+\+[^\\/\s]+)|/@fs|\.\.[\\/]+\.\.){way}", text)
    return len(names) > 1 and bool(found)  # /root names nobody.


def _runs(text: str, room: int | None = None) -> Iterator[tuple[str, ...]]:
    """Every run of words that fills this much room, in half words; by default what shows a copy of the text."""
    words = WORD.findall(text.lower())
    sums = [*accumulate((1 if SIGN.fullmatch(word) else 2 for word in words), initial=0)]
    room = room or min(COPIED[-1], sums[-1])
    ends = ((at, bisect_left(sums, start + room)) for at, start in enumerate(sums)) if room in COPIED else ()
    return (tuple(words[at:end]) for at, end in ends if end < len(sums))
