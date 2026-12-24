"""What lockfiles hold: every package that npm, pnpm, yarn, bun, uv, Poetry, PDM or Pipenv chose, with its version and supplier."""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import unquote

from . import npm_manifests as _manifests
from . import package_rows as _rows
from . import package_yaml as _yaml
from . import version_ranges as _ranges

LARGEST = 64 * 1024 * 1024
# In the order in which a folder with several of them is read; a package.json that names its manager overrules it.
LOCKFILES = {
    "pnpm-lock.yaml": ("pnpm", "npm"), "yarn.lock": ("yarn", "npm"), "bun.lock": ("bun", "npm"), "bun.lockb": ("bun", "npm"),
    "package-lock.json": ("npm", "npm"), "npm-shrinkwrap.json": ("npm", "npm"),
    "uv.lock": ("uv", "pypi"), "poetry.lock": ("poetry", "pypi"), "pdm.lock": ("pdm", "pypi"), "pylock.toml": ("pip", "pypi"),
    "Pipfile.lock": ("pipenv", "pypi")}
Found = tuple[list[_rows.Held], dict[tuple[str, str], str]]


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
    if origin and "/-/" not in str(address) and not name.startswith("@"):
        local = local or "url"  # An archive from a plain address: registries put `/-/` before the file.
    return _rows.Held("npm", name, version if not local else "", file, "" if local or word else origin, local or word)


def _package_lock(file: str, text: str) -> Found:
    data, held, picks = json.loads(text), [], {}
    if isinstance(data.get("packages"), dict):
        for place, entry in _maps(data["packages"]):
            folder, inside, alias = place.rpartition("node_modules/")
            if not inside:
                continue
            name = entry["name"] if isinstance(entry.get("name"), str) else alias
            local = "workspace" if entry.get("link") else "bundled" if entry.get("inBundle") else ""
            if row := _npm(file, name, entry.get("version", "" if local else None), entry.get("resolved") if not local else None, local):
                held.append(row)
                if "node_modules/" not in folder and not local:
                    picks[folder.rstrip("/"), alias] = row.version
        return held, picks
    waiting = [("", data.get("dependencies"))]
    while waiting:
        parent, level = waiting.pop()
        for alias, entry in _maps(level):
            if row := _npm(file, alias, entry.get("version"), entry.get("resolved"), "bundled" if entry.get("bundled") else ""):
                held.append(row)
                if not parent and not row.local:
                    picks["", alias] = row.version
            waiting.append((alias, entry.get("dependencies")))
    return held, picks


def _pnpm_version(text: str) -> tuple[str, str]:
    """The name, where it is an alias, and the version in `1.0.0(react@19.0.0)`, `/left-pad@1.1.3` or `/left-pad/1.1.3_react@19`."""
    text = text.partition("(")[0].lstrip("/")
    if match := re.fullmatch(r"((?:@[^/]+/)?[^/@]+)/([0-9][^/]*)", text):  # Formats before 6 put a slash before the version.
        return match[1], match[2].partition("_")[0]
    name, version = _split(text)
    return (name, version) if version and not re.match(r"[0-9]", name) else ("", text.partition("_")[0])


def _pnpm(file: str, text: str) -> Found:
    data, held, picks = _yaml.load(text), [], {}
    for key, entry in _maps(data.get("packages")):
        name, version = _pnpm_version(key)
        resolution = entry.get("resolution")
        address = resolution.get("tarball") if isinstance(resolution, dict) else entry.get("tarball")
        if row := _npm(file, name or str(entry.get("name", "")), version, address):
            held.append(row)
    lists = _yaml_catalogs(data)
    projects = [*_maps(data.get("importers")), *_maps(data.get("projects"))]  # A file may hold a part in each format.
    for folder, project in projects or [(".", data)]:
        for section in ("dependencies", "devDependencies", "optionalDependencies"):
            entries = project.get(section)
            for alias, chosen in entries.items() if isinstance(entries, dict) else ():
                if isinstance(chosen, str) and chosen.startswith("catalog:"):
                    chosen = lists.get((chosen[8:] or "default", alias))
                version = chosen.get("version") if isinstance(chosen, dict) else chosen
                if isinstance(version, str) and not re.match(r"(?:link|file|workspace):", version):
                    picks["" if folder == "." else folder, alias] = _pnpm_version(version.removeprefix("npm:"))[1]
    return held, picks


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
    return held, picks


def _yarn(file: str, text: str) -> Found:
    if not re.search(r"(?m)^__metadata:", text):
        return _yarn_classic(file, text)
    held, picks = [], {}
    for key, entry in _maps(_yaml.load(text)):
        name, reference = _split(str(entry.get("resolution", "")))
        kind, _, _ = reference.partition(":")
        address = re.search(r"__archiveUrl=([^&]+)", reference)
        local = {"npm": "", "patch": ""}.get(kind, _rows.supplier(reference)[1] or "url")
        if row := _npm(file, name, entry.get("version"), unquote(address[1]) if address else None, local):
            held.append(row)
            for spec in key.split(", ") if not local else ():
                alias, wanted = _split(spec)
                picks[alias, wanted.removeprefix("npm:")] = row.version
    return held, picks


def _bun(file: str, text: str) -> Found:
    data, held, picks = _yaml.load_json(text), [], {}
    folders = {entry.get("name"): folder for folder, entry in _maps(data.get("workspaces"))}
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
                picks[folders.get(parent, ""), alias] = row.version
    return held, picks


def _python(file: str, text: str) -> Found:
    """uv.lock, poetry.lock, pdm.lock and pylock.toml, which all list their packages in tables."""
    data, held = tomllib.loads(text), []
    listed = data.get("package") or data.get("packages")
    for entry in listed if isinstance(listed, list) else ():
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or not _rows.valid("pypi", entry["name"]):
            continue
        source, version = entry.get("source"), entry.get("version")
        source = source if isinstance(source, dict) else {}
        address = source.get("registry") or entry.get("index") or (source.get("url") if source.get("type") == "legacy" else None)
        local = next((word for key, word in (("virtual", "workspace"), ("editable", "workspace"), ("directory", "file"), ("path", "file"), ("git", "git"),
                                             ("vcs", "git"), ("url", "url"), ("archive", "url")) if key in (source if not address else {}) or key in entry), "")
        if source.get("type") in ("git", "directory", "file", "url"):
            local = {"git": "git", "url": "url"}.get(source["type"], "file")
        origin, word = _rows.supplier(address)
        if isinstance(version, str) or local:
            local = local or word
            held.append(_rows.Held("pypi", _rows.python_name(entry["name"]), "" if local else version, file, "" if local else origin, local))
    return held, {}


def _pipenv(file: str, text: str) -> Found:
    data, held = json.loads(text), []
    meta = data.get("_meta")
    listed = meta.get("sources") if isinstance(meta, dict) else None
    hosts = {source.get("name"): _rows.supplier(source.get("url"))[0] for source in (listed if isinstance(listed, list) else ()) if isinstance(source, dict)}
    for section in ("default", "develop"):
        for name, entry in _maps(data.get(section)):
            version = entry.get("version")
            if _rows.valid("pypi", name) and isinstance(version, str):
                held.append(_rows.Held("pypi", _rows.python_name(name), version.removeprefix("=="), file, hosts.get(entry.get("index"), "")))
    return held, {}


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
        held, picks = READERS[name](file, data.decode("utf-8"))
    except (AttributeError, RecursionError, UnicodeDecodeError) as exc:
        raise ValueError(f"is no lockfile that can be read ({type(exc).__name__})") from None
    except (json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot be read: {exc}") from None
    if not held and not picks and name == "yarn.lock" and "lockfile" not in data[:400].decode("utf-8", "replace"):
        raise ValueError("is no lockfile that can be read")
    old = name == "yarn.lock" and b"\n__metadata:" not in data or name == "poetry.lock" and re.match(rb"[^\n]*by Poetry 1\.", data) is not None
    return _rows.Lock(file, *LOCKFILES[name], list(dict.fromkeys(held)), picks, old)
