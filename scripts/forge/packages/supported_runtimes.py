"""Which Node and Python a project supports at the least, and which versions of a package run there."""

from __future__ import annotations

from . import package_facts as _facts
from . import package_projects as _projects
from . import version_ranges as _ranges

ENGINES = {"npm": "Node", "pypi": "Python"}
GRAMMARS = {"npm": "npm", "pypi": "poetry"}  # Poetry's grammar holds Python's own.


def _tried(ecosystem: str, wanted: str, oldest: str) -> list[str]:
    """The versions to try for a range. Who writes `>=20` runs the newest 20, so a package for Node 20.9 fits; Python's tools take the range at its word."""
    last = f"{oldest.partition('.')[0]}.999.999"
    return [oldest, *([last] if ecosystem == "npm" and _ranges.allows("npm", wanted, last) else [])]


class Runtimes:
    """`oldest` holds the versions of Node and Python to try, as far as the project's files state any, `said` the words that say so."""

    def __init__(self, project: _projects.Project) -> None:
        self.oldest: dict[str, list[str]] = {"npm": [], "pypi": []}
        self.said = {"npm": "", "pypi": ""}
        for ecosystem, stated in project.runtimes.items():
            grammar, top = GRAMMARS[ecosystem], min((file.count("/") for file in stated), default=0)  # The topmost files decide.
            lowest = {low: (wanted, file) for file, wanted in stated.items() if file.count("/") == top and (low := _ranges.lowest(grammar, wanted)) and _ranges.readable(grammar, wanted)}
            least = next(reversed(_ranges.newest_first(ecosystem, lowest)), "")
            if least not in ("", "0", "0.0.0"):
                wanted, file = lowest[least]
                self.oldest[ecosystem], self.said[ecosystem] = _tried(ecosystem, wanted, least), f"{wanted} ({file})"

    def runs(self, facts: _facts.Facts, number: str, has: str = "") -> bool:
        """Whether a version works with the oldest Node or Python of the project; True where either is not stated.

        Where `has`, the version in use, asks for a newer one than the project's files name, as a tool of its developers may, that one counts.
        """
        def works(version: str) -> bool:
            return any(_ranges.allows(facts.ecosystem, facts.releases[version].engine, each) is not False for each in oldest)

        oldest = self.oldest[facts.ecosystem]
        if oldest and has in facts.releases and not works(has):
            engine = facts.releases[has].engine
            oldest = _tried(facts.ecosystem, engine, least) if (least := _ranges.lowest(facts.ecosystem, engine)) else []
        return not oldest or works(number)
