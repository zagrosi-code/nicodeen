"""What Python projects ask for: pyproject.toml of pip, uv, Poetry and PDM, requirements files, setup.cfg and Pipfile."""

from __future__ import annotations

import configparser
import re
from collections.abc import Iterable, Iterator
from typing import Any, NamedTuple

from . import package_rows as _rows
from . import version_ranges as _ranges

# For a line whose spaces were made single ones: runs of them would let this pattern take minutes over a line that somebody made up.
REQUIREMENT = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?) ?(?:\[[^\]]*\])? ?(@ ?\S+|[^;@]*?) ?(?:; ?(.*))?")
OPTION = re.compile(r"(-r|--requirement|-c|--constraint|-i|--index-url|--extra-index-url|-f|--find-links|--no-index)(?:[\s=]+(\S+))?(?:\s.*)?|(-r|-c|-i|-f)(\S+)")
INDEXES = {"-i": "index-url", "--index-url": "index-url", "--extra-index-url": "extra-index-url", "-f": "find-links", "--find-links": "find-links",
           "--no-index": "no-index"}


class Requirements(NamedTuple):
    """One requirements file: its rows, the files it takes in, its index settings, and how many entries are addresses or paths."""

    rows: list[_rows.Wanted]
    includes: list[str]
    settings: list[tuple[str, str]]
    addresses: int


def requirement(text: str, file: str, kind: str) -> _rows.Wanted | None:
    """One line such as `requests[socks]>=2.31,<3; python_version < "3.13"`; None when it is no such line."""
    match = REQUIREMENT.fullmatch(" ".join(text.split())) if len(text) <= _ranges.LONGEST else None
    if not match:
        return None
    name, wanted, marker = _rows.python_name(match[1]), match[2].strip(), (match[3] or "").strip()
    if wanted.startswith("@"):
        host, word = _rows.supplier(wanted[1:].strip())
        return _rows.Wanted("pypi", name, "", "pypi", file, kind, marker=marker, local="url" if host else word)
    if wanted.startswith("(") and wanted.endswith(")"):
        wanted = wanted[1:-1].strip()
    if not _ranges.readable("pypi", wanted):
        return _rows.Wanted("pypi", name, "", "pypi", file, kind, marker=marker, local="unreadable") if wanted[:1] in "<>=~!" else None
    return _rows.Wanted("pypi", name, wanted, "pypi", file, kind, marker=marker)


def _listed(items: object, file: str, kind: str) -> Iterator[_rows.Wanted]:
    for item in items if isinstance(items, list) else ():
        if isinstance(item, str) and (row := requirement(item, file, kind)):
            yield row


def requirements(file: str, text: str) -> Requirements:
    """A requirements file. An option line is never taken for a name, and an address is only counted, never kept."""
    found = Requirements([], [], [], 0)
    addresses = 0
    for line in re.sub(r"\\\r?\n", " ", text).splitlines():
        line = re.sub(r"(?:^|\s)#.*", "", line).strip()
        if option := OPTION.fullmatch(line):
            name, value = option[1] or option[3], option[2] or option[4] or ""
            if name in INDEXES:
                found.settings.append((INDEXES[name], value))
            elif value:
                found.includes.append(value)
        elif line and not line.startswith("-"):
            row = requirement(re.split(r"\s--", line)[0], file, "requirements")
            if row:
                found.rows.append(row)
            else:
                addresses += 1
        elif re.match(r"(-e|--editable)\b", line):
            addresses += 1
    return found._replace(addresses=addresses)


def _table(data: object, *path: str) -> dict[str, Any]:
    """The table under these keys, or an empty one where anything else stands there."""
    for key in path:
        data = data.get(key) if isinstance(data, dict) else None
    return data if isinstance(data, dict) else {}


def _groups(data: dict[str, Any], file: str) -> Iterator[_rows.Wanted]:
    """PEP 735 groups. An included group is read under its own name, so `include-group` adds nothing here."""
    for name, items in _table(data, "dependency-groups").items():
        yield from _listed(items, file, f"dependency-groups.{name}")


def _poetry(table: dict[str, Any], file: str, kind: str) -> Iterator[_rows.Wanted]:
    """Poetry's and Pipenv's tables, where a value is a range or a map with `version`, `source`, `git`, `path` or `url`."""
    for name, value in table.items():
        for item in value if isinstance(value, list) else [value]:
            detail = item if isinstance(item, dict) else {"version": item}
            wanted, source = detail.get("version", ""), detail.get("source") or detail.get("index") or ""
            if name.lower() == "python" or not _rows.valid("pypi", name) or not isinstance(wanted, str) or not isinstance(source, str):
                continue
            local = next((word for key, word in (("git", "git"), ("path", "file"), ("file", "file"), ("url", "url")) if key in detail), "")
            wanted = "" if wanted.strip() == "*" else wanted.strip()
            if not local and not _ranges.readable("poetry", wanted):
                local, wanted = "unreadable", ""
            marker = str(detail.get("markers") or (f"python {detail['python']}" if "python" in detail else ""))
            yield _rows.Wanted("pypi", _rows.python_name(name), wanted, "poetry", file, kind, marker=marker, index=source, local=local,
                               optional=detail.get("optional") is True)


def _uv_sources(rows: Iterable[_rows.Wanted], data: dict[str, Any]) -> Iterator[_rows.Wanted]:
    """The rows with what `[tool.uv.sources]` says about them: another index, this workspace, a path or Git."""
    sources = {_rows.python_name(name): value for name, value in _table(data, "tool", "uv", "sources").items()}
    for row in rows:
        entries = sources.get(row.name, [])
        for source in entries if isinstance(entries, list) else [entries]:
            if isinstance(source, dict) and not row.local:
                word = next((word for key, word in (("workspace", "workspace"), ("path", "file"), ("git", "git"), ("url", "url")) if source.get(key)), "")
                row = row._replace(local=word, index=source["index"] if isinstance(source.get("index"), str) else row.index)
        yield row


def pyproject(file: str, data: dict[str, Any]) -> list[_rows.Wanted]:
    """What one pyproject.toml asks for."""
    project, uv = _table(data, "project"), _table(data, "tool", "uv")
    found = [*_listed(project.get("dependencies"), file, "dependencies")]
    for name, items in _table(project, "optional-dependencies").items():
        found += _listed(items, file, f"optional-dependencies.{name}")
    found += _groups(data, file)
    found += _listed(_table(data, "build-system").get("requires"), file, "build-system")
    for key in ("dev-dependencies", "constraint-dependencies", "override-dependencies"):
        found += _listed(uv.get(key), file, key)
    for name, items in _table(data, "tool", "pdm", "dev-dependencies").items():
        found += _listed(items, file, f"dev-dependencies.{name}")
    poetry = _table(data, "tool", "poetry")
    found += _poetry(_table(poetry, "dependencies"), file, "dependencies")
    found += _poetry(_table(poetry, "dev-dependencies"), file, "dev-dependencies")
    for name, group in _table(poetry, "group").items():
        found += _poetry(_table(group, "dependencies"), file, f"group.{name}")
    return list(_uv_sources(found, data))


def runtime(data: dict[str, Any]) -> tuple[str, str]:
    """The Python versions that a pyproject.toml supports, and the grammar they are written in."""
    wanted = _table(data, "project").get("requires-python")
    if isinstance(wanted, str):
        return wanted, "pypi"
    wanted = _table(data, "tool", "poetry", "dependencies").get("python")
    return (wanted, "poetry") if isinstance(wanted, str) else ("", "pypi")


def setup_cfg(file: str, text: str) -> list[_rows.Wanted]:
    """`install_requires` and the extras of a setup.cfg."""
    parser = configparser.RawConfigParser(strict=False)
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise ValueError(f"is no setup.cfg that can be read ({type(exc).__name__})") from None
    found = list(_listed(parser.get("options", "install_requires", fallback="").splitlines(), file, "install_requires"))
    for name, value in parser.items("options.extras_require") if parser.has_section("options.extras_require") else ():
        found += _listed(value.splitlines(), file, f"extras_require.{name}")
    return found


def pipfile(file: str, data: dict[str, Any]) -> list[_rows.Wanted]:
    """What one Pipfile asks for."""
    return [row for kind in ("packages", "dev-packages") for row in _poetry(_table(data, kind), file, kind)]
