"""What one way into a program is, and the sources of the program that every finder reads."""

from __future__ import annotations

import fnmatch
import json
from pathlib import Path, PurePosixPath
import re
import tomllib
from typing import Any, NamedTuple

from ..project import rule_globs as _rule_globs
from ..security import project_code as _project_code
from ..security import security_doors as _doors
from ..testing import line_mutants as _line_mutants

ASIDE = re.compile(r"(?:^|/)(?:docs?|examples?|samples?|demos?|sandbox|fixtures?|benchmarks?|playgrounds?|\.storybook)/", re.IGNORECASE)
MANIFESTS = re.compile(r"(?:^|/)(?:package\.json|pyproject\.toml|setup\.(?:py|cfg)|requirements[\w.-]*\.txt|Pipfile|go\.mod|Cargo\.toml|Gemfile|composer\.json|pom\.xml|build\.gradle(?:\.kts)?|[\w.-]+\.csproj|mix\.exs)$")


class Way(NamedTuple):
    """One way in: its kind, what the project calls it, where it stands, the code behind it as far as it was found, where that is when it stands elsewhere, and
    what a route names besides its address: `requireUser, addItem`."""
    kind: str
    name: str
    file: str
    line: int
    text: str = ""
    behind: str = ""
    leads: str = ""

    @property
    def label(self) -> str:
        """Its name without the file that tells it from others of that name."""
        return self.name.removesuffix(f" in {self.file}")

    @property
    def own(self) -> str:
        """What follows the kind or the method: an address, or a name of the project's own."""
        return self.label.partition(" ")[2]

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "file": self.file, "line": self.line, **({"behind": self.behind} if self.behind else {})}


def reach(token: str, way: Way) -> tuple[bool, int] | None:
    """How closely part of a boundary covers a way in, or None where it does not. A glob is for the way's name when it holds
    a space, for its address when it begins with a slash, and otherwise for its file or the one with its code, which says less."""
    token = token.strip().strip("`")
    if " " in token:  # `page /[slug]` is no glob, and `command db` covers `command db reset`.
        return (True, len(token)) if token == way.label or fnmatch.fnmatchcase(way.label, token) or way.kind == "command" and way.label.startswith(f"{token} ") else None
    if token.startswith("/"):
        wanted, own = token.strip("/"), way.own.strip("/")
        covers = own == wanted.removesuffix("**").rstrip("/") or wanted and _rule_globs.glob_match(wanted, own)
        return (True, len(token)) if way.own.startswith("/") and covers else None
    return (False, len(token)) if any(_rule_globs.glob_match(token.rstrip("/"), file) for file in (way.file, way.behind.partition(":")[0]) if file) else None


def owns(token: str, way: Way) -> bool:
    return reach(token, way) is not None


def kebab(name: str) -> str:
    return re.sub(r"(?<=[a-z\d])(?=[A-Z])", "-", name).replace("_", "-").lower()


class Project:
    """The sources with what every finder asks of them: the manifests, and any file's text without its comments."""

    def __init__(self, root: Path) -> None:
        self.sources = _project_code.Sources(root)
        self.manifests = {name: self.sources.text(name) for name in self.sources.names if MANIFESTS.search(name) and not ASIDE.search(name)}
        self.packages = "\n".join(self.manifests.values())
        self.doors = _doors.doors(self.sources)

    def text(self, name: str) -> str:
        if name in self.sources.code:
            return self.sources.read(name).text
        return _line_mutants.code(self.sources.text(name), PurePosixPath(name).suffix.lower(), strings=True)

    def table(self, name: str) -> dict[str, Any]:
        """What a manifest in TOML or JSON holds, or nothing where it can't be read."""
        try:
            held = tomllib.loads(self.manifests[name]) if name.endswith(".toml") else json.loads(self.manifests[name])
        except ValueError:
            return {}
        return held if isinstance(held, dict) else {}
