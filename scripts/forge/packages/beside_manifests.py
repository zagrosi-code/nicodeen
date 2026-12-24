"""What can bring packages into a project beside its manifests and that nobody reads here, so that a change of it is at least named."""

from __future__ import annotations

import posixpath
import re
from typing import Any

from . import one_project as _one
from . import package_files as _files
from . import package_locks as _locks

LARGEST = 1024 * 1024
# The parts of these files that install something: the environments of tox and nox, and the hooks of pre-commit.
PARTS = {"tox.ini": re.compile(r"(?ms)^(?:deps|requires|dependency_groups|extras)\s*=.*?(?=^\S|\Z)"), "noxfile.py": re.compile(r"(?ms)^[^\n]*\binstall\(.*?\)"),
         ".pre-commit-config.yaml": re.compile(r"(?s).+")}
SCRIPT = re.compile(r"(?ms)^# /// script\s*$.*?^# ///\s*$")  # What a single Python file asks for, which `uv run` and `pipx run` install.
EXTENSIONS = "packageExtensions"  # What pnpm and yarn add to the dependencies of other packages.
EXTENDED = {"package.json", "pnpm-workspace.yaml", ".yarnrc.yml"}


def kind(file: str) -> str:
    """The ecosystem of a file that can hold such a part; nothing for any other file."""
    name = posixpath.basename(file)
    return "npm" if name in EXTENDED else "pypi" if name in PARTS or name.endswith(".py") else ""


def part(project: _one.Project, file: str) -> list[Any]:
    """The part of a file that can bring in packages; an empty list where it has none or cannot be read."""
    name = posixpath.basename(file)
    try:
        text = _locks.decoded(project.data(file, LARGEST))
        if pattern := PARTS.get(name) or (SCRIPT if name.endswith(".py") else None):
            return pattern.findall(text)
        data = _files.parsed(file, text)
    except (OSError, ValueError, RecursionError):
        return []
    return [table[EXTENSIONS] for table in (data, data.get("pnpm")) if isinstance(table, dict) and table.get(EXTENSIONS)]
