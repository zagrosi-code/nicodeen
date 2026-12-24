"""What lockfiles hold: every package that npm, pnpm, yarn, bun, uv, Poetry, PDM or Pipenv chose, with its version and supplier."""

from __future__ import annotations

import codecs
import json
import posixpath
import re
import tomllib
from collections.abc import Callable, Iterable, Iterator
from typing import Any
from urllib.parse import unquote, urlsplit

from . import npm_manifests as _manifests
from . import package_rows as _rows
from . import package_yaml as _yaml
from . import version_ranges as _ranges

LARGEST = 64 * 1024 * 1024
# In the order in which a folder with several of them is read; a package.json that names its manager overrules it.
LOCKFILES = {
    "pnpm-lock.yaml": ("pnpm", "npm"), "yarn.lock": ("yarn", "npm"), "bun.lock": ("bun", "npm"), "bun.lockb": ("bun", "npm"),
    "npm-shrinkwrap.json": ("npm", "npm"), "package-lock.json": ("npm", "npm"),
    "uv.lock": ("uv", "pypi"), "poetry.lock": ("poetry", "pypi"), "pdm.lock": ("pdm", "pypi"), "pylock.toml": ("pip", "pypi"),
    "Pipfile.lock": ("pipenv", "pypi")}
Found = tuple[list[_rows.Held], dict[tuple[str, str], str], set[str]]  # What it holds, what was picked for whom, and the folders of the projects in it.
FOREIGN = "another package"  # The address of an entry leads to an archive of something else.
# Rush copies its lockfiles into its `temp` folder, and the folders that they name are seen from there.
RUSH = re.compile(r"((?:.*/)?common)/config/(?:rush|subspaces(/[^/]+))")
BOMS = {codecs.BOM_UTF32_LE: "utf-32", codecs.BOM_UTF32_BE: "utf-32", codecs.BOM_UTF16_LE: "utf-16", codecs.BOM_UTF16_BE: "utf-16"}


def decoded(data: bytes) -> str:
    """The text of a file, whose first bytes may say that PowerShell wrote it as UTF-16."""
    return data.decode(next((name for mark, name in BOMS.items() if data.startswith(mark)), "utf-8-sig")).replace("\r\n", "\n")


def _at(file: str, folder: str) -> str:
    """A folder that a lockfile names, seen from the project's own folder."""
    place = posixpath.normpath(posixpath.join(RUSH.sub(r"\1/temp\2", posixpath.dirname(file)), folder))
    return "" if place == "." else place


def _split(text: str) -> tuple[str, str]:
    """`@types/ms@0.7.34` as its name and what stands behind the second `@`."""
    at = text.find("@", 1)
    return (text, "") if at < 0 else (text[:at], text[at + 1:])


def _maps(value: object) -> Iterator[tuple[str, dict[str, Any]]]:
    """The entries of a map that are maps themselves."""
    return ((key, item) for key, item in value.items() if isinstance(item, dict)) if isinstance(value, dict) else iter(())


def _npm(file: str, name: str, version: object, address: object = None, local: str = "") -> _rows.Held | None:
    """A row for one npm package; None where the entry is no package that has a version."""
    origin, word = _rows.supplier(address)
    if not isinstance(version, str) or not _rows.valid("npm", name):
        return None
    if version.startswith("npm:"):  # The first lockfile format writes an alias into the version.
        name, version = _split(version[4:])
    if _ranges.parse("npm", version) is None:
        local = local or _rows.supplier(version)[1] or "url"
    if origin and not local:
        before, inside, archive = unquote(urlsplit(str(address)).path).rpartition("/-/")
        if not inside:
            local = "" if name.startswith("@") else "url"  # An archive from a plain address: registries put `/-/` before the file, except GitHub's.
        elif not before.endswith(f"/{name}") or not archive.startswith(f"{name.rpartition('/')[2]}-{version}."):
            local = FOREIGN
    local = local or word
    return _rows.Held("npm", name, version if not local else "", file, "" if local else origin, local, _rows.mark(address or version) if local else "")


def _package_lock(file: str, text: str) -> Found:
    data, held, picks, members = json.loads(text), [], {}, set()
    if isinstance(data.get("packages"), dict):
        for place, entry in _maps(data["packages"]):
            folder, inside, alias = place.rpartition("node_modules/")
            if not inside:
                members.add(_at(file, place))
                continue
            name = entry["name"] if isinstance(entry.get("name"), str) else alias
            local = "workspace" if entry.get("link") else ""
            if row := _npm(file, name, entry.get("version", "" if local else None), entry.get("resolved") if not local else None, local):
                held.append(row)
                if "node_modules/" not in folder and not local:
                    picks[_at(file, folder), alias] = row.version
        return held, picks, members
    waiting = [("", data.get("dependencies"))]
    while waiting:
        parent, level = waiting.pop()
        for alias, entry in _maps(level):
            if row := _npm(file, alias, entry.get("version"), entry.get("resolved")):
                held.append(row)
                if not parent and not row.local:
                    picks[_at(file, ""), alias] = row.version
            waiting.append((alias, entry.get("dependencies")))
    return held, picks, members


def _pnpm_version(text: str) -> tuple[str, str]:
    """The name, where it is an alias, and the version in `1.0.0(react@19.0.0)`, `/left-pad@1.1.3` or `/left-pad/1.1.3_react@19`."""
    text = text.partition("(")[0].lstrip("/")
    if match := re.fullmatch(r"((?:@[^/]+/)?[^/@]+)/([0-9][^/]*)", text):  # Formats before 6 put a slash before the version.
        return match[1], match[2].partition("_")[0]
    name, version = _split(text)
    named = version and _ranges.parse("npm", name.partition("_")[0]) is None  # `7zip-bin@5.2.0` has a name, `1.0.0_react@17.0.0` has none.
    return (name, version) if named else ("", text.partition("_")[0])


def _pnpm(file: str, text: str) -> Found:
    data, held, picks, members = _yaml.load(text), [], {}, set()
    for key, entry in _maps(data.get("packages")):
        name, version = _pnpm_version(key)
        resolution = entry.get("resolution")
        address = resolution.get("tarball") if isinstance(resolution, dict) else entry.get("tarball")
        if row := _npm(file, name or str(entry.get("name", "")), version, address):
            held.append(row)
    lists = _yaml_catalogs(data)
    projects = [*_maps(data.get("importers")), *_maps(data.get("projects"))]  # A file may hold a part in each format.
    for folder, project in projects or [(".", data)]:
        members.add(_at(file, folder))
        for section in ("dependencies", "devDependencies", "optionalDependencies"):
            entries = project.get(section)
            for alias, chosen in entries.items() if isinstance(entries, dict) else ():
                if isinstance(chosen, str) and chosen.startswith("catalog:"):
                    chosen = lists.get((chosen[8:] or "default", alias))
                version = chosen.get("version") if isinstance(chosen, dict) else chosen
                if isinstance(version, str) and not re.match(r"(?:link|file|workspace):", version):
                    picks[_at(file, folder), alias] = _pnpm_version(version.removeprefix("npm:"))[1]
    return held, picks, members


def _yaml_catalogs(data: dict[str, Any]) -> dict[tuple[str, str], Any]:
    """The versions that pnpm's newest format keeps once for every folder that asks for `catalog:`."""
    settings = data.get("settings")
    return {(name, alias): chosen for name, entries in _maps(settings.get("catalogs") if isinstance(settings, dict) else None)
            for alias, chosen in entries.items()}


def _yarn_classic(file: str, text: str) -> Found:
    held, picks = [], {}
    for block in re.split(r"\n(?=[^\s#])", "\n" + text):
        head, _, body = block.strip("\n").partition("\n")
        version = re.search(r'^  version "([^"\n]*)"', body, re.M)
        if not version or not head.endswith(":"):
            continue
        resolved = re.search(r'^  resolved "([^"\n]*)"', body, re.M)
        for spec in (quoted or plain for quoted, plain in re.findall(r'"([^"]*)"|([^",\s][^",]*)', head[:-1])):
            alias, wanted = _split(spec)
            if row := _npm(file, _manifests.entry(alias, wanted, {})[0], version[1], resolved[1] if resolved else None):
                held.append(row)
                picks[alias, wanted.removeprefix("npm:")] = row.version
    return held, picks, set()


def _yarn(file: str, text: str) -> Found:
    if not re.search(r"(?m)^__metadata:", text):
        return _yarn_classic(file, text)
    held, picks, members = [], {}, set()
    for key, entry in _maps(_yaml.load(text)):
        name, reference = _split(str(entry.get("resolution", "")))
        kind, _, place = reference.partition(":")
        if kind == "workspace":
            members.add(_at(file, place))
        address = re.search(r"__archiveUrl=([^&]+)", reference)
        local = {"npm": "", "patch": ""}.get(kind, _rows.supplier(reference)[1] or "url")
        if row := _npm(file, name, entry.get("version"), unquote(address[1]) if address else reference if local else None, local):
            held.append(row)
            for spec in key.split(", ") if not local else ():
                alias, wanted = _split(spec)
                picks[alias, wanted.removeprefix("npm:")] = row.version
    return held, picks, members


def _bun(file: str, text: str) -> Found:
    data, held, picks = _yaml.load_json(text), [], {}
    folders = {entry.get("name"): _at(file, folder) for folder, entry in _maps(data.get("workspaces"))}
    packages = data.get("packages")
    for key, entry in packages.items() if isinstance(packages, dict) else ():
        if not isinstance(entry, list) or not entry or not isinstance(entry[0], str):
            continue
        name, version = _split(entry[0])
        if row := _npm(file, name, version, entry[1] if len(entry) > 1 else None):
            held.append(row)
            parent, _, alias = key.rpartition("/")
            if parent.startswith("@") and "/" not in parent and parent not in folders:
                parent, alias = "", key  # `@types/ms` is one name.
            elif "/@" in parent:
                parent, scope = parent.rsplit("/", 1)
                alias = f"{scope}/{alias}"
            if not row.local and (not parent or parent in folders):
                picks[folders.get(parent, _at(file, "")), alias] = row.version
    return held, picks, set(folders.values())


def _artifacts(entry: dict[str, Any]) -> Iterator[str]:
    """The addresses of the files that a Python package is downloaded from, as far as its lockfile keeps them."""
    for key in ("sdist", "wheels", "archive", "files"):
        for item in entry[key] if isinstance(entry.get(key), list) else [entry.get(key)]:
            if isinstance(item, dict) and isinstance(item.get("url"), str):
                yield item["url"]


def _foreign(name: str, addresses: Iterable[str]) -> bool:
    """Whether one of these files is of another package: every wheel and archive starts with the name of its own."""
    files = (unquote(urlsplit(address).path).rpartition("/")[2] for address in addresses)
    return any(not _rows.python_name(file).startswith(f"{name}-") for file in files)


def _python(file: str, text: str) -> Found:
    """uv.lock, poetry.lock, pdm.lock and pylock.toml, which all list their packages in tables."""
    data, held, members = tomllib.loads(text), [], {_at(file, "")}
    listed = data.get("package") or data.get("packages")
    for entry in listed if isinstance(listed, list) else ():
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or not _rows.valid("pypi", entry["name"]):
            continue
        name, source, version = _rows.python_name(entry["name"]), entry.get("source"), entry.get("version")
        source = source if isinstance(source, dict) else {}
        address = source.get("registry") or entry.get("index") or (source.get("url") if source.get("type") == "legacy" else None)
        kinds = (("virtual", "workspace"), ("editable", "workspace"), ("directory", "file"), ("path", "file"), ("git", "git"), ("vcs", "git"), ("url", "url"), ("archive", "url"))
        key, local = next(((key, word) for key, word in kinds if key in (source if not address else {}) or key in entry), ("", ""))
        if source.get("type") in ("git", "directory", "file", "url"):
            key, local = "url", {"git": "git", "url": "url", "file": "archive"}.get(source["type"], "file")
        if local == "workspace" and isinstance(source.get(key), str):
            members.add(_at(file, source[key]))
        origin, word = _rows.supplier(address)
        files = list(_artifacts(entry)) if not local else []
        if origin in _rows.PUBLIC["pypi"]:  # PyPI has one place for its files; another one stands for whoever is behind it.
            origin = next((host for item in files if (host := _rows.supplier(item)[0]) not in _rows.PUBLIC["pypi"]), origin)
        if isinstance(version, str) or local:
            local = local or word or (FOREIGN if _foreign(name, files) else "")
            mark = _rows.mark(" ".join(str(part.get(kind, "")) for part in (source, entry) for kind in (key, "resolved_reference", "ref"))) if local else ""
            held.append(_rows.Held("pypi", name, "" if local else version, file, "" if local else origin, local, mark))
    return held, {}, members


def _pipenv(file: str, text: str) -> Found:
    data, held = json.loads(text), []
    meta = data.get("_meta")
    listed = meta.get("sources") if isinstance(meta, dict) else None
    hosts = {source.get("name"): _rows.supplier(source.get("url"))[0] for source in (listed if isinstance(listed, list) else ()) if isinstance(source, dict)}
    for section, entries in _maps(data):  # `default`, `develop` and whatever other lists the Pipfile has.
        for name, entry in _maps(entries) if section != "_meta" else ():
            version = entry.get("version")
            local = next((word for key, word in (("git", "git"), ("path", "file"), ("file", "url")) if key in entry), "")
            if _rows.valid("pypi", name) and (isinstance(version, str) or local):
                version = "" if local else str(version).removeprefix("==")
                held.append(_rows.Held("pypi", _rows.python_name(name), version, file, "" if local else hosts.get(entry.get("index"), ""), local,
                                       _rows.mark(" ".join(str(entry.get(key, "")) for key in ("git", "ref", "path", "file"))) if local else ""))
    return held, {}, {_at(file, "")}


READERS: dict[str, Callable[[str, str], Found]] = {
    "pnpm-lock.yaml": _pnpm, "yarn.lock": _yarn, "bun.lock": _bun, "package-lock.json": _package_lock, "npm-shrinkwrap.json": _package_lock,
    "uv.lock": _python, "poetry.lock": _python, "pdm.lock": _python, "pylock.toml": _python, "Pipfile.lock": _pipenv}


def read_lock(file: str, data: bytes) -> _rows.Lock:
    """One lockfile, from the disk or from a commit; ValueError with the reason when it cannot be read."""
    name = file.rpartition("/")[2]
    if name not in READERS:
        raise ValueError("is binary: `bun install --save-text-lockfile` writes one that can be read")
    if data.startswith(b"<<<<<<< ") or b"\n<<<<<<< " in data:
        raise ValueError("holds the markers of a merge that is not finished")
    try:
        held, picks, members = READERS[name](file, decoded(data))
    except (AttributeError, RecursionError, UnicodeDecodeError) as exc:
        raise ValueError(f"is no lockfile that can be read ({type(exc).__name__})") from None
    except (json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot be read: {exc}") from None
    if not held and not picks and name == "yarn.lock" and "lockfile" not in data[:400].decode("utf-8", "replace"):
        raise ValueError("is no lockfile that can be read")
    old = name == "yarn.lock" and b"\n__metadata:" not in data or name == "poetry.lock" and re.match(rb"[^\n]*by Poetry 1\.", data) is not None
    tool, ecosystem = LOCKFILES[name]
    return _rows.Lock(file, "rush" if RUSH.fullmatch(posixpath.dirname(file)) else tool, ecosystem, list(dict.fromkeys(held)), picks, old, frozenset(members))
