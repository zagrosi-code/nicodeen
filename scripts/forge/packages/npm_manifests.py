"""What package.json files ask for: the packages of npm, pnpm, yarn and bun, with workspaces, catalogs, aliases and overrides."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any
from urllib.parse import unquote

from . import package_rows as _rows
from . import version_ranges as _ranges

SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
FILES = re.compile(r"(?:file|link|portal):|\.{0,2}/|~/|[A-Za-z]:[\\/]")
HOSTED = re.compile(r"git[+:@]|(?:github|gitlab|bitbucket|gist):|[^/\s@:]+/[^/\s]+$|https?://[^#\s]+\.git(?:#|$)")
OTHER_REGISTRY = re.compile(r"[a-z][a-z0-9+.-]*:", re.I)


def catalogs(*sources: object) -> dict[str, dict[str, Any]]:
    """The named version lists of pnpm-workspace.yaml, .yarnrc.yml or package.json's `workspaces`; `default` is the unnamed one."""
    found: dict[str, dict[str, Any]] = {}
    for source in sources:
        if not isinstance(source, dict):
            continue
        named = source.get("catalogs")
        for name, entries in [("default", source.get("catalog")), *(named.items() if isinstance(named, dict) else ())]:
            if isinstance(entries, dict):
                found.setdefault(name, {}).update(entries)
    return found


def entry(name: str, spec: str, lists: dict[str, dict[str, Any]]) -> tuple[str, str, str]:
    """The registry's name, the range, and why no registry supplies it, for one line such as `"left": "npm:left-pad@^1"`."""
    text = spec.strip()
    if text.startswith("catalog:"):
        found = lists.get(text[8:].strip() or "default", {}).get(name)
        return entry(name, found, {}) if isinstance(found, str) and not found.startswith("catalog:") else (name, "", "catalog")
    if text.startswith("patch:"):  # yarn: patch:left-pad@npm%3A1.3.0#~/.yarn/patches/left-pad.patch
        text = unquote(text[6:].partition("#")[0])
        text = text[text.find("@", 1) + 1:]
    if text.startswith("workspace:"):
        return name, text, "workspace"
    if text.startswith("npm:"):
        text = text[4:]
        if not _ranges.readable("npm", text):
            split = text.find("@", 1)
            name, text = (text, "*") if split < 0 else (text[:split], text[split + 1:])
    if _ranges.readable("npm", text):
        return name, text or "*", ""
    for pattern, word in ((FILES, "file"), (HOSTED, "git"), (re.compile("https?:"), "url"), (OTHER_REGISTRY, "another registry")):
        if pattern.match(text):
            return name, "", word
    # What is left is a tag such as `latest`, unless it is no word at all.
    return (name, text, "") if re.fullmatch(r"[A-Za-z][\w.-]*", text) else (name, "", "unreadable")


def _pinned(key: str) -> str:
    """The name that an override pins: `b` in `a>b@2`, `**/b` and `b@npm:^1`."""
    last = re.split(r"(?<=[^ |@])>", key)[-1]
    if match := re.fullmatch(r"((?:@[^/@]+/)?[^/@]+)@.+", last):
        return match[1]
    parts = last.split("/")
    return re.sub(r"(?<=.)@.*", "", "/".join(parts[-2:]) if parts[-2:-1] and parts[-2].startswith("@") else parts[-1])


def _overrides(data: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Every pin of `overrides` and `resolutions`, nested ones too."""
    pnpm = data.get("pnpm")
    waiting = [data.get("overrides"), data.get("resolutions"), pnpm.get("overrides") if isinstance(pnpm, dict) else None]
    while waiting:
        level = waiting.pop(0)
        for key, value in level.items() if isinstance(level, dict) else ():
            name = _pinned(key) if len(key) < 1_000 else ""
            if isinstance(value, dict):
                waiting.append({name if inner == "." else inner: spec for inner, spec in value.items()})
            elif isinstance(value, str) and not value.startswith("$"):  # `$react` repeats what the project asks for itself.
                yield name, value


def rows(file: str, data: dict[str, Any], lists: dict[str, dict[str, Any]], listed: str = "") -> list[_rows.Wanted]:
    """What one package.json asks for; `listed` is the file that the lists stand in."""
    soft = data.get("peerDependenciesMeta")
    asked = [(kind, name, spec) for kind in SECTIONS for name, spec in (data[kind].items() if isinstance(data.get(kind), dict) else ())]
    found = []
    for kind, alias, spec in asked + [("overrides", name, spec) for name, spec in _overrides(data)]:
        if not isinstance(spec, str) or not _rows.valid("npm", alias):
            continue
        name, wanted, local = entry(alias, spec, lists)
        if not _rows.valid("npm", name):
            continue
        meta = soft.get(alias) if isinstance(soft, dict) and kind == "peerDependencies" else None
        found.append(_rows.Wanted("npm", name, wanted, "npm", file, kind, alias if alias != name else "", local=local,
                                  optional=kind == "optionalDependencies" or isinstance(meta, dict) and meta.get("optional") is True,
                                  catalog=listed if spec.strip().startswith("catalog:") else ""))
    return found
