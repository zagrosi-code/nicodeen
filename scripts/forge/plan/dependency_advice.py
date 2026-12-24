"""Compare manifest declarations with dated catalog evidence, without installing or contacting a registry."""
from datetime import date
import json
from pathlib import PurePosixPath
import re
import tomllib

from ..changes import change_snapshot
from ..core import storage
from .workflow_cli import local_path

RELEASE = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
REQUIREMENT = re.compile(r"^([\w.-]+)(?:\[[^]]+\])?\s*(.*)$")
CLAUSE = re.compile(r"(\^|~=|~|>=|<=|==|!=|>|<|=)?\s*(\d+(?:\.\d+){0,2})")


def _version(value):
    return tuple(map(int, value.split(".")))


def _allows(version, constraint, ecosystem):
    """A conservative subset. Unknown syntax must never turn into a recommendation."""
    if not constraint or constraint == "*":
        return True
    allowed = True
    for clause in re.split(r"\s*,\s*|(?<=\d)\s+(?=[<>])", constraint):
        match = CLAUSE.fullmatch(clause.strip())
        if not match:
            return None
        op, raw = match.groups()
        digits = _version(raw)
        target = digits + (0,) * (3 - len(digits))
        if op in ("^", "~", "~="):
            if op == "^":
                if ecosystem == "pypi":
                    return None
                width = next((i + 1 for i, n in enumerate(digits) if n), len(digits))
            elif op == "~=" and ecosystem == "pypi" and len(digits) >= 2:
                width = len(digits) - 1
            elif op == "~" and ecosystem != "pypi":
                width = min(2, len(digits))
            else:
                return None
            matches = version >= target and version[:width] == target[:width]
        elif ecosystem == "npm":
            # Compare the specified prefix. For example, >1 starts at 2.0.0 and <=1.2 includes 1.2.9.
            prefix = version[:len(digits)]
            matches = {None: prefix == digits, "=": prefix == digits, ">=": prefix >= digits,
                       ">": prefix > digits, "<=": prefix <= digits, "<": prefix < digits}.get(op)
            if matches is None:
                return None
        else:
            matches = {">=": version >= target, ">": version > target, "<=": version <= target, "<": version < target,
                       "!=": version != target, "==": version == target}.get(op)
            if matches is None:
                return None
        # Check the grammar of later clauses even after an earlier one ruled out this version.
        allowed = allowed and matches
    return allowed


def _python_name(name):
    return re.sub("[-_.]+", "-", name).lower()


def _declarations(path, data):
    if path.name == "package.json":
        manifest = json.loads(data)
        for table in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            for name, spec in manifest.get(table, {}).items():
                yield "npm", name, spec
    elif path.name == "pyproject.toml":
        manifest = tomllib.loads(data.decode())
        project = manifest.get("project", {})
        groups = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values(),
                  *manifest.get("dependency-groups", {}).values()]
        for group in groups:
            for spec in group:
                if isinstance(spec, str) and (match := REQUIREMENT.match(spec)):
                    yield "pypi", _python_name(match[1]), match[2]
    elif re.fullmatch(r"requirements[\w.-]*\.(?:in|txt)", path.name):
        for line in data.decode().splitlines():
            if match := REQUIREMENT.match(line.split("#")[0].strip()):
                yield "pypi", _python_name(match[1]), match[2]


def _locked(files):
    locks = {}
    for name, data in files.items():
        path = PurePosixPath(name)
        if path.name == "package-lock.json":
            entries = json.loads(data).get("packages", {})
            for key, dep in entries.items():
                if "node_modules/" in key and dep.get("version"):
                    locks[path.parent / key] = dep["version"]
        if path.name == "uv.lock":
            versions = {}
            for dep in tomllib.loads(data.decode()).get("package", []):
                if "version" in dep:
                    versions.setdefault(_python_name(dep["name"]), set()).add(dep["version"])
            for package, releases in versions.items():
                if len(releases) == 1:
                    locks[path.parent / "pypi" / package] = next(iter(releases))
    return locks


def _describe(path, ecosystem, package, spec, locks, catalog):
    name = f"{ecosystem}:{package}"
    key = "node_modules" if ecosystem == "npm" else ecosystem
    current = next((locks[parent / key / package] for parent in path.parents if parent / key / package in locks), None)
    if current is None and RELEASE.fullmatch(spec.removeprefix("==")):
        current = spec.removeprefix("==")
    item = catalog.get(name, {})
    versions = sorted((s for s in item.get("versions", []) if RELEASE.fullmatch(s)), key=_version, reverse=True)
    deprecated = item.get("deprecated", {})
    eligible = [s for s in versions if s not in deprecated]
    latest = eligible[0] if eligible else None
    choices = [(s, _allows(_version(s), spec, ecosystem)) for s in eligible]
    compatible = next((s for s, allowed in choices if allowed), None)
    status = ("unknown" if not latest or any(allowed is None for _, allowed in choices)
              else "compatible" if compatible == latest else "migration" if compatible else "blocked")
    outdated = bool(_version(current) < _version(latest)) if latest and current and RELEASE.fullmatch(current) else None
    return {"file": str(path), "name": name, "constraint": spec, "current": current, "latest": latest,
            "compatible": compatible if status != "unknown" else None, "status": status, "outdated": outdated,
            "deprecated": deprecated.get(current), "migration": item.get("migration")}


def compare(root, args):
    evidence = json.loads(storage.read_no_follow(str(local_path(args.catalog)), 4 << 20))
    try:
        age = (date.today() - date.fromisoformat(evidence["as_of"])).days
        if age < 0 or not isinstance(evidence["packages"], dict):
            raise ValueError("Use a dated packages object with no future dates.")
        snapshot = change_snapshot.read(root)
        locks = _locked(snapshot.files)
        rows = [_describe(PurePosixPath(name), *dep, locks, evidence["packages"])
                for name, data in snapshot.files.items() for dep in _declarations(PurePosixPath(name), data)]
    except (TypeError, AttributeError, KeyError) as exc:
        raise ValueError("Invalid dependency catalog, manifest or lockfile.") from exc
    return {"as_of": evidence["as_of"], "stale": age > 7, "packages": rows, "gaps": snapshot.gaps}
