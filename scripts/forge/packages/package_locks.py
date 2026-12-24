"""What lockfiles hold: every package that npm, pnpm, yarn, bun, uv, Poetry, PDM or Pipenv chose, with its version and supplier."""

from __future__ import annotations

import codecs
import json
import posixpath
import re
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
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
# pnpm can keep a lockfile for each branch, and Python's standard one may have a name in its middle.
NAMED = {re.compile(r"pnpm-lock\..+\.yaml"): "pnpm-lock.yaml", re.compile(r"pylock\.[^.]+\.toml"): "pylock.toml"}
FOREIGN = "another package"  # The address of an entry leads to an archive of something else.
# Rush copies its lockfiles into its `temp` folder, and the folders that they name are seen from there.
RUSH = re.compile(r"((?:.*/)?common)/config/(?:rush|subspaces(/[^/]+))")
BOMS = {codecs.BOM_UTF32_LE: "utf-32", codecs.BOM_UTF32_BE: "utf-32", codecs.BOM_UTF16_LE: "utf-16", codecs.BOM_UTF16_BE: "utf-16"}
FOLDER = re.compile(r"(?:file|link|portal):|\.{0,2}/")
PACKED = re.compile(r"\.(?:whl|zip|tgz|tbz2?|tar\.\w+)$")


def usual(file: str) -> str:
    """The name that a lockfile usually has, `pnpm-lock.yaml` for the `pnpm-lock.fix.yaml` of a branch; nothing for any other file."""
    name = posixpath.basename(file)
    return name if name in LOCKFILES else next((known for pattern, known in NAMED.items() if pattern.fullmatch(name)), "")


def decoded(data: bytes) -> str:
    """The text of a file, whose first bytes may say that PowerShell wrote it as UTF-16."""
    return data.decode(next((name for mark, name in BOMS.items() if data.startswith(mark)), "utf-8-sig")).replace("\r\n", "\n")


def _split(text: str) -> tuple[str, str]:
    """`@types/ms@0.7.34` as its name and what stands behind the second `@`."""
    at = text.find("@", 1)
    return (text, "") if at < 0 else (text[:at], text[at + 1:])


def _maps(value: object) -> Iterator[tuple[str, dict[str, Any]]]:
    """The entries of a map that are maps themselves."""
    return ((key, item) for key, item in value.items() if isinstance(item, dict)) if isinstance(value, dict) else iter(())


@dataclass
class _Found:
    """What one lockfile says, entry by entry."""

    file: str
    held: list[_rows.Held] = field(default_factory=list)
    picks: dict[tuple[str, str], str] = field(default_factory=dict)  # From a folder and a name, or a name and a range, to the version.
    members: set[str] = field(default_factory=set)  # The folders of the projects in it.
    odd: list[str] = field(default_factory=list)  # Entries that nobody can take apart.

    def at(self, folder: str) -> str:
        """A folder that the lockfile names, seen from the project's own folder."""
        place = posixpath.normpath(posixpath.join(RUSH.sub(r"\1/temp\2", posixpath.dirname(self.file)), folder))
        return "" if place == "." else place

    def npm(self, name: str, version: object, address: object = None, local: str = "", seal: object = "") -> _rows.Held | None:
        """Keep one npm package. An entry without a version may still have an address; one that says neither is odd."""
        origin, word = _rows.supplier(address)
        text = version if isinstance(version, str) else ""
        if text.startswith("npm:"):  # The first lockfile format writes an alias into the version.
            name, text = _split(text[4:])
        if not _rows.valid("npm", name) or not (text or origin or word or local):
            self.odd.append(name)
            return None
        if _ranges.parse("npm", text) is None:
            said = _rows.supplier(text)[1]  # Of old pnpm, `code.example/acme/tool/0123abc` is an address, and no folder.
            local = local or word or (said if not origin and (said != "file" or FOLDER.match(text)) else "") or "url"
        if origin and not local:
            local = _apart(name, text, origin, unquote(urlsplit(str(address)).path))
        local = local or word
        held = _rows.Held("npm", name, text if not local else "", self.file, "" if local else origin, local, _sign(address if origin or word else text, seal, local))
        self.held.append(held)
        return held

    def python(self, name: str, version: object, origin: str, local: str, *address: object, seal: object = "") -> None:
        text = version if isinstance(version, str) and not local else ""
        self.held.append(_rows.Held("pypi", _rows.python_name(name), text, self.file, "" if local else origin, local, _sign(" ".join(map(str, address)), seal, local)))


def _sign(address: object, seal: object, local: str) -> str:
    """The mark of a package that no registry supplies. An archive may be exchanged behind its address, so its checksum counts too; a commit may not."""
    return _rows.mark(f"{address} {seal if local in ('url', 'archive') and seal else ''}") if local else ""


def _apart(name: str, version: str, origin: str, path: str) -> str:
    """Why an address of an archive is none that a registry gives for this package and version; nothing where it is one."""
    before, inside, archive = path.rpartition("/-/")
    if not inside:
        return "" if name.startswith("@") else "url"  # Registries put `/-/` before the file, except GitHub's, which has scoped packages alone.
    scope, _, short = name.rpartition("/")
    if origin in _rows.PUBLIC["npm"]:
        return "" if before.endswith(f"/{name}") and archive.startswith(f"{short}-{version}.") else FOREIGN
    # Other registries have addresses of their own: `@acme/ui/-/@acme/ui-1.0.0.tgz`, `@acme/ui/-/1.0.0/ui-1.0.0.tgz`, `@acme/ui/-/0123abc.tgz`.
    said = re.match(r"(.+?)-(\d+\.\d+\.\d+.*?)\.(?:tgz|tar\.gz)$", archive.rpartition("/")[2])
    if said:
        return "" if said[1] in (short, f"{scope[1:]}-{short}") and said[2].partition("+")[0] == version.partition("+")[0] else FOREIGN
    return "" if before.endswith(f"/{name}") else FOREIGN


def _package_lock(found: _Found, text: str) -> None:
    data = json.loads(text)
    for place, entry in _maps(data.get("packages")):
        folder, inside, alias = place.rpartition("node_modules/")
        if not inside:
            found.members.add(found.at(place))
            continue
        name = entry["name"] if isinstance(entry.get("name"), str) else alias
        row = found.npm(name, "", local="workspace") if entry.get("link") else found.npm(name, entry.get("version"), entry.get("resolved"), seal=entry.get("integrity"))
        if row and not row.local and "node_modules/" not in folder:
            found.picks[found.at(folder), alias] = row.version
    old = _Found(found.file) if found.held else found  # npm 6 goes by this part, and npm 7 and 8 write both.
    waiting = [("", data.get("dependencies"))]
    while waiting:
        parent, level = waiting.pop()
        for alias, entry in _maps(level):
            row = old.npm(alias, entry.get("version"), entry.get("resolved"), seal=entry.get("integrity"))
            if row and not row.local and not parent:
                old.picks[old.at(""), alias] = row.version
            waiting.append((alias, entry.get("dependencies")))
    if old is not found:
        known = {(row.name, row.version, row.origin) for row in found.held}
        placed = {row.name for row in found.held if row.local}
        found.held += [row for row in old.held if (row.name not in placed if row.local else (row.name, row.version, row.origin) not in known)]


def _pnpm_version(text: str) -> tuple[str, str]:
    """The name, where it is an alias, and the version in `1.0.0(react@19.0.0)`, `/left-pad@1.1.3` or `/left-pad/1.1.3_react@19`."""
    text = text.partition("(")[0].lstrip("/")
    if match := re.fullmatch(r"((?:@[^/]+/)?[^/@]+)/([0-9][^/]*)", text):  # Formats before 6 put a slash before the version.
        return match[1], match[2].partition("_")[0]
    name, version = _split(text)
    named = version and _ranges.parse("npm", name.partition("_")[0]) is None  # `7zip-bin@5.2.0` has a name, `1.0.0_react@17.0.0` has none.
    return (name, version) if named else ("", text.partition("_")[0])


def _pnpm(found: _Found, text: str) -> None:
    data = _yaml.load(text)
    for key, entry in _maps(data.get("packages")):
        name, version = _pnpm_version(key)
        resolution = entry["resolution"] if isinstance(entry.get("resolution"), dict) else {}
        git = f"{resolution.get('repo')}#{resolution.get('commit')}" if resolution.get("type") == "git" else ""
        found.npm(name or str(entry.get("name", "")), version, resolution.get("tarball") or entry.get("tarball") or git, "git" if git else "", resolution.get("integrity"))
    lists = _yaml_catalogs(data)
    projects = [*_maps(data.get("importers")), *_maps(data.get("projects"))]  # A file may hold a part in each format.
    for folder, project in projects or [(".", data)]:
        found.members.add(found.at(folder))
        for section in ("dependencies", "devDependencies", "optionalDependencies"):
            entries = project.get(section)
            for alias, chosen in entries.items() if isinstance(entries, dict) else ():
                if isinstance(chosen, str) and chosen.startswith("catalog:"):
                    chosen = lists.get((chosen[8:] or "default", alias))
                version = chosen.get("version") if isinstance(chosen, dict) else chosen
                if isinstance(version, str) and version.startswith("link:") and _rows.valid("npm", alias):
                    found.npm(alias, "", local="workspace")
                elif isinstance(version, str) and not re.match(r"(?:file|workspace):", version):
                    found.picks[found.at(folder), alias] = _pnpm_version(version.removeprefix("npm:"))[1]


def _yaml_catalogs(data: dict[str, Any]) -> dict[tuple[str, str], Any]:
    """The versions that pnpm's newest format keeps once for every folder that asks for `catalog:`."""
    settings = data.get("settings")
    return {(name, alias): chosen for name, entries in _maps(settings.get("catalogs") if isinstance(settings, dict) else None)
            for alias, chosen in entries.items()}


def _yarn_classic(found: _Found, text: str) -> None:
    for block in re.split(r"\n(?=[^\s#])", "\n" + text):
        head, _, body = block.strip("\n").partition("\n")
        if not head or head.startswith("#"):
            continue
        said = {key: value for key, value in re.findall(r'^  "?(version|resolved|integrity)"? +"?([^"\s]+)', body, re.M)}
        specs = [quoted or plain for quoted, plain in re.findall(r'"([^"]*)"|([^",\s][^",]*)', re.sub(r":\s*(?:#.*)?$", "", head))]
        for alias, wanted in map(_split, specs):
            name, _, local = _manifests.entry(alias, wanted, {})
            local = local if local in ("file", "archive") else ""
            row = found.npm(name, said.get("version"), said.get("resolved") or (wanted if local else None), local, said.get("integrity"))
            if row and not row.local:
                found.picks[alias, wanted.removeprefix("npm:") or "*"] = row.version


def _yarn(found: _Found, text: str) -> None:
    if not re.search(r"(?m)^__metadata:", text):
        _yarn_classic(found, text)
        return
    for key, entry in _maps(_yaml.load(text)):
        if key == "__metadata":
            continue
        name, reference = _split(str(entry.get("resolution", "")))
        kind, _, place = reference.partition(":")
        if kind == "workspace":
            found.members.add(found.at(place))
        address = re.search(r"__archiveUrl=([^&]+)", reference)
        local = {"npm": "", "patch": ""}.get(kind, _rows.supplier(reference)[1] or "url") if reference else ""
        row = found.npm(name or key, entry.get("version") if reference else None, unquote(address[1]) if address else reference if local else None, local, entry.get("checksum"))
        if row is None or row.local:
            continue
        for spec in key.split(", "):
            alias, wanted = _split(spec)
            found.picks[alias, wanted.removeprefix("npm:") or "*"] = row.version


def _bun(found: _Found, text: str) -> None:
    data = _yaml.load_json(text)
    folders = {entry.get("name"): found.at(folder) for folder, entry in _maps(data.get("workspaces"))}
    found.members |= set(folders.values())
    packages = data.get("packages")
    for key, entry in packages.items() if isinstance(packages, dict) else ():
        if not isinstance(entry, list) or not entry or not isinstance(entry[0], str):
            found.odd.append(key)
            continue
        name, version = _split(entry[0])
        address = entry[1] if len(entry) > 1 and isinstance(entry[1], str) and _ranges.parse("npm", version) else None  # Of a package from Git, the second part is a map.
        row = found.npm(name, version, address, seal=entry[-1] if isinstance(entry[-1], str) else "")
        if not row or row.local:
            continue
        parent, _, alias = key.rpartition("/")
        if parent.startswith("@") and "/" not in parent and parent not in folders:
            parent, alias = "", key  # `@types/ms` is one name.
        elif "/@" in parent:
            parent, scope = parent.rsplit("/", 1)
            alias = f"{scope}/{alias}"
        if not parent or parent in folders:
            found.picks[folders.get(parent, found.at("")), alias] = row.version


def _artifacts(entry: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The files that a Python package is downloaded as, with their addresses and checksums, as far as its lockfile keeps them."""
    for key in ("sdist", "wheels", "archive", "files"):
        for item in entry[key] if isinstance(entry.get(key), list) else [entry.get(key)]:
            if isinstance(item, dict):
                yield item


def _is(name: str, version: str, file: str) -> bool:
    """Whether a file is one of this Python package and version: `requests-2.31.0-py3-none-any.whl` or `requests-2.31.0.tar.gz`."""
    def same(text: str) -> bool:
        one, other = (_ranges.parse("pypi", _ranges.public(each)) for each in (text, version))
        return text == version or not version or one is not None and other is not None and one.key == other.key

    parts = PACKED.sub("", file).split("-")
    if not PACKED.search(file):  # Of an installer or an egg nobody here takes anything.
        return True
    if file.endswith(".whl"):
        return len(parts) > 1 and _rows.python_name(parts[0]) == name and same(parts[1])
    return any(_rows.python_name("-".join(parts[:at])) == name and same("-".join(parts[at:])) for at in range(1, len(parts)))


# What the entry of a Python package says about where it comes from, where that is no registry. PDM calls a repository `editable` too, so that comes last.
KINDS = {"virtual": "workspace", "git": "git", "vcs": "git", "url": "url", "directory": "file", "path": "file", "archive": "url", "editable": "workspace"}
TYPES = {"git": "git", "url": "url", "file": "archive", "directory": "file"}  # Poetry's words for the same.


def _python(found: _Found, text: str) -> None:
    """uv.lock, poetry.lock, pdm.lock and pylock.toml, which all list their packages in tables."""
    data = tomllib.loads(text)
    found.members.add(found.at(""))
    listed = data.get("package") or data.get("packages")
    for entry in listed if isinstance(listed, list) else ():
        named = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(named, str) or not _rows.valid("pypi", named):
            found.odd.append(str(named))
            continue
        source, version = entry["source"] if isinstance(entry.get("source"), dict) else {}, entry.get("version")
        address = source.get("registry") or entry.get("index") or (source.get("url") if source.get("type") == "legacy" else None)
        where = {**entry, **source}
        key = next((key for key in KINDS if key in (source if not address else {}) or key in entry), "")
        local = TYPES.get(str(source.get("type")), "") or KINDS.get(key, "")
        if source.get("type") in TYPES:
            key = "url"
        place = where.get(key)
        place = place.get("path") or place.get("url") if isinstance(place, dict) else place
        if local == "file" and _rows.ARCHIVE.search(str(place)) or key == "archive" and isinstance(where[key], dict) and where[key].get("path"):
            local = "archive"
        if local in ("workspace", "file") and isinstance(place, str):
            found.members.add(found.at(place))
        files = list(_artifacts(entry))
        links = [item["url"] for item in files if isinstance(item.get("url"), str)] if not local else []
        origin, word = _rows.supplier(address)
        if origin in _rows.PUBLIC["pypi"] or not address:  # PyPI has one place for its files; another one stands for whoever is behind it.
            hosts = [host for link in links if (host := _rows.supplier(link)[0])]
            origin = next((host for host in hosts if host not in _rows.PUBLIC["pypi"]), origin or next(iter(hosts), ""))
        if not isinstance(version, str) and not local:
            found.odd.append(named)
            continue
        if not local:  # An index may be a folder with archives too.
            foreign = any(not _is(_rows.python_name(named), str(version), unquote(urlsplit(link).path).rpartition("/")[2]) for link in links)
            local = "archive" if word in ("file", "archive") else word or (FOREIGN if foreign else "")
        sums = " ".join(sorted(str(item.get("hash") or item.get("hashes") or "") for item in files))
        parts = [str(part.get(kind, "")) for part in (source, entry) for kind in (key, "resolved_reference", "ref", "revision")]
        found.python(named, version, origin, local, address or "", version if address else "", *parts, seal=sums)


def _pipenv(found: _Found, text: str) -> None:
    data = json.loads(text)
    found.members.add(found.at(""))
    meta = data.get("_meta")
    listed = meta.get("sources") if isinstance(meta, dict) else None
    hosts = {source.get("name"): _rows.supplier(source.get("url"))[0] for source in (listed if isinstance(listed, list) else ()) if isinstance(source, dict)}
    for section, entries in _maps(data):  # `default`, `develop` and whatever other lists the Pipfile has.
        for name, entry in _maps(entries) if section != "_meta" else ():
            local = next((word for key, word in (("git", "git"), ("path", "file"), ("file", "url")) if key in entry), "")
            if not _rows.valid("pypi", name) or not isinstance(entry.get("version"), str) and not local:
                found.odd.append(name)
                continue
            if local == "file" and _rows.ARCHIVE.search(str(entry["path"])):
                local = "archive"
            found.python(name, str(entry.get("version", "")).removeprefix("=="), hosts.get(entry.get("index"), ""), local, *(entry.get(key, "") for key in ("git", "ref", "path", "file")),
                         seal=entry.get("hashes"))


READERS: dict[str, Callable[[_Found, str], None]] = {
    "pnpm-lock.yaml": _pnpm, "yarn.lock": _yarn, "bun.lock": _bun, "package-lock.json": _package_lock, "npm-shrinkwrap.json": _package_lock,
    "uv.lock": _python, "poetry.lock": _python, "pdm.lock": _python, "pylock.toml": _python, "Pipfile.lock": _pipenv}


def read_lock(file: str, data: bytes) -> _rows.Lock:
    """One lockfile, from the disk or from a commit; ValueError with the reason when it cannot be read."""
    name, found = usual(file), _Found(file)
    if name not in READERS:
        raise ValueError("is binary: `bun install --save-text-lockfile` writes one that can be read")
    if data.startswith(b"<<<<<<< ") or b"\n<<<<<<< " in data:
        raise ValueError("holds the markers of a merge that is not finished")
    try:
        READERS[name](found, decoded(data))
    except (AttributeError, TypeError, RecursionError, UnicodeDecodeError) as exc:
        raise ValueError(f"is no lockfile that can be read ({type(exc).__name__})") from None
    except (json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot be read: {exc}") from None
    if not found.held and not found.picks and name == "yarn.lock" and "lockfile" not in data[:400].decode("utf-8", "replace"):
        raise ValueError("is no lockfile that can be read")
    old = name == "yarn.lock" and not re.search(rb"(?m)^__metadata:", data) or name == "poetry.lock" and re.match(rb"[^\n]*by Poetry 1\.", data) is not None
    tool, ecosystem = LOCKFILES[name]
    return _rows.Lock(file, "rush" if RUSH.fullmatch(posixpath.dirname(file)) else tool, ecosystem, list(dict.fromkeys(found.held)), found.picks, old, frozenset(found.members),
                      odd=tuple(dict.fromkeys(found.odd)))
