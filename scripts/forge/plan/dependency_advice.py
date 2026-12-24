"""Hold what the manifests ask for against a dated list of versions, without installing or asking a registry."""
from datetime import date
import json
from pathlib import Path, PurePosixPath
import re
import tomllib

from ..changes import change_snapshot, provenance
from ..core import output, storage, wording

RELEASE = re.compile(r"\d+(?:\.\d+)*")
REQUIREMENT = re.compile(r"^([\w.-]+)(?:\[[^]]+\])?\s*(.*)$")
CLAUSE = re.compile(r"(\^|~=|~|>=|<=|==|!=|>|<|=)?\s*(\d+(?:\.\d+)*)")
REQUIREMENTS = re.compile(r"(?:^|/)(?:[\w.-]*requirements[\w.-]*|requirements/[^/]+)\.(?:in|txt)$")
# Files that name packages too, and that nothing here reads.
OTHERS = re.compile(r"(?:^|/)(?:Cargo\.(?:toml|lock)|go\.(?:mod|sum)|Gemfile(?:\.lock)?|Pipfile(?:\.lock)?|composer\.(?:json|lock)|pom\.xml|setup\.(?:py|cfg)"
                    r"|(?:build|settings)\.gradle(?:\.kts)?|environment\.ya?ml|npm-shrinkwrap\.json|pnpm-(?:lock|workspace)\.yaml|(?:yarn|poetry|pdm|mix|pubspec)\.lock"
                    r"|bun\.lockb?|deno\.(?:jsonc?|lock)|pubspec\.yaml|mix\.exs|build\.sbt|Package\.(?:swift|resolved)|Podfile(?:\.lock)?|conanfile\.(?:py|txt)|vcpkg\.json"
                    r"|packages\.(?:config|lock\.json)|Directory\.Packages\.props|[^/]+\.(?:csproj|fsproj|vbproj|gemspec|versions\.toml|cabal))$")
ADDRESS = re.compile(r"://|^[^/\s]+@[^/\s:]+:")  # As https://github.com/acme/lib and git@github.com:acme/lib do.
ELSEWHERE = re.compile(r"-[cer]\b|--(?:constraint|editable|requirement)\b|\.|[^-].*://")  # A requirement that is a file, a folder or an address.
UNREADABLE = (ValueError, TypeError, AttributeError, KeyError, RecursionError)
STALE = 7  # Days.


def _version(value):
    """The numbers of a version, long enough to compare 5.2 with 5.2.0."""
    parts = [int(part) for part in value.split(".")]
    return tuple(parts + [0] * (6 - len(parts)))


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
        digits, target = [int(part) for part in raw.split(".")], _version(raw)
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
            prefix = list(version[:len(digits)])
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


def _is_read(path):
    return path.name in ("package.json", "package-lock.json", "pyproject.toml", "uv.lock") or bool(REQUIREMENTS.search(path.as_posix()))


def _declarations(path, data, gaps):
    """What a manifest asks for: the registry, the package and the versions. The gaps gain what it asks for elsewhere."""
    if path.name == "package.json":
        manifest = json.loads(data)
        for table in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            for name, spec in manifest.get(table, {}).items():
                yield "npm", name, spec.strip()
    elif path.name == "pyproject.toml":
        manifest = tomllib.loads(data.decode())
        project, tools = manifest.get("project", {}), manifest.get("tool", {})
        groups = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values(), *manifest.get("dependency-groups", {}).values(),
                  tools.get("uv", {}).get("dev-dependencies", []), manifest.get("build-system", {}).get("requires", [])]
        for group in groups:
            for spec in group:
                if isinstance(spec, str) and (match := REQUIREMENT.match(spec)):
                    yield "pypi", _python_name(match[1]), match[2]
        if {"dependencies", "dev-dependencies", "group"} & tools.get("poetry", {}).keys():
            gaps.append(f"{path} lists packages for Poetry, which are not read.")
    elif REQUIREMENTS.search(path.as_posix()):
        lines = [re.split(r"(?:^|\s)#|\s--|\\$", line)[0].strip() for line in data.decode("utf-8-sig").splitlines()]
        if skipped := sum(bool(ELSEWHERE.match(line)) for line in lines):
            gaps.append(f"{path} holds {wording.plural(skipped, 'requirement')} given as a file, a folder or an address, not read.")
        for line in lines:
            if not line.startswith(("-", ".")) and "://" not in line and (match := REQUIREMENT.match(line)):
                yield "pypi", _python_name(match[1]), match[2]


def declared(root, names):
    """The Python packages that a project asks for or locks, as far as its files can be read, without those that it holds itself."""
    found, own = set(), set()
    for path in map(PurePosixPath, names):
        lock = path.name in ("uv.lock", "poetry.lock", "pdm.lock")
        if not lock and path.name != "pyproject.toml" and not REQUIREMENTS.search(path.as_posix()):
            continue
        try:
            data = storage.read_no_follow(str(root / path), 4 << 20)
            if lock:
                found.update(re.findall(r'^name = "([^"]+)"', data.decode(), re.MULTILINE))
                continue
            found.update(package for _, package, _ in _declarations(path, data, []))
            if path.name == "pyproject.toml":
                manifest = tomllib.loads(data.decode())
                poetry = manifest.get("tool", {}).get("poetry", {})
                own |= {table["name"] for table in (manifest.get("project", {}), poetry) if "name" in table}
                found.update(*(table.get(key, {}) for table in (poetry, *poetry.get("group", {}).values()) for key in ("dependencies", "dev-dependencies")))
        except (OSError, *UNREADABLE):
            continue  # Its packages then count as possible users, which says too much and hides nothing.
    return {*map(_python_name, found)} - {"python", *map(_python_name, own)}


def _locked(path, data):
    """The versions that a lockfile holds, by the folder they apply to and the package."""
    if path.name == "package-lock.json":
        return {path.parent / key: dep["version"] for key, dep in json.loads(data).get("packages", {}).items() if "node_modules/" in key and dep.get("version")}
    versions = {}
    for dep in tomllib.loads(data.decode()).get("package", []) if path.name == "uv.lock" else []:
        if "version" in dep:
            versions.setdefault(_python_name(dep["name"]), set()).add(dep["version"])
    return {path.parent / "pypi" / package: next(iter(releases)) for package, releases in versions.items() if len(releases) == 1}


def _current(path, ecosystem, package, spec, locks):
    """The version in use: an exact pin, or else what the nearest lockfile holds. No lockfile speaks for a requirements file."""
    pin = re.fullmatch(r"==\s*(\d+(?:\.\d+)*)" if ecosystem == "pypi" else r"=?\s*(\d+\.\d+\.\d+)", spec)
    if pin or REQUIREMENTS.search(path.as_posix()):
        return pin[1] if pin else None
    places = (parent / ("node_modules" if ecosystem == "npm" else ecosystem) / package for parent in path.parents)
    return next((locks[place] for place in places if place in locks), None)


def _describe(path, ecosystem, package, spec, locks, catalog):
    name = f"{ecosystem}:{package}"
    current = _current(path, ecosystem, package, spec, locks)
    item = catalog.get(name, {})
    versions = sorted((s for s in item.get("versions", []) if RELEASE.fullmatch(s)), key=_version, reverse=True)
    deprecated = {_version(s): why for s, why in item.get("deprecated", {}).items() if RELEASE.fullmatch(s)}  # 5.2 is 5.2.0.
    eligible = [s for s in versions if _version(s) not in deprecated]
    latest = eligible[0] if eligible else None
    choices = [(s, _allows(_version(s), spec, ecosystem)) for s in eligible]
    compatible = next((s for s, allowed in choices if allowed), None)
    status = ("unknown" if not latest or any(allowed is None for _, allowed in choices)
              else "compatible" if compatible == latest else "migration" if compatible else "blocked")
    known = _version(current) if current and RELEASE.fullmatch(current) else None
    outdated = known < _version(latest) if latest and known else None
    return {"file": str(path), "name": name, "constraint": "a URL" if ADDRESS.search(spec) else spec, "current": current, "latest": latest,
            "compatible": compatible if status != "unknown" else None, "status": status, "outdated": outdated,
            "deprecated": deprecated.get(known), "migration": item.get("migration")}


def _compare(root, raw):
    held = storage.read_no_follow(str(storage.resolve_path(raw)), 4 << 20)
    snapshot = change_snapshot.read(root, only=_is_read)
    gaps, found, locks = list(snapshot.gaps), [], {}
    for name, data in snapshot.files.items():
        path = PurePosixPath(name)
        try:
            locks |= _locked(path, data)
            found += [(path, *row) for row in _declarations(path, data, gaps)]
        except UNREADABLE:
            gaps.append(f"{name} cannot be read as the file that its name says.")
    if unread := sorted(filter(OTHERS.search, snapshot.listed)):
        gaps.append(f"Not read: {wording.some(unread)}.")
    if found:
        gaps.append("Which Python or Node a version needs is not compared.")
    try:
        evidence = json.loads(held)
        age = (date.today() - date.fromisoformat(evidence["as_of"])).days
        if age < 0:
            raise ValueError("a date to come")
        catalog = {f"pypi:{_python_name(name[5:])}" if name.startswith("pypi:") else name: item for name, item in evidence["packages"].items()}
        if not all(isinstance(item.get("versions", []), list) for item in catalog.values()):
            raise ValueError("versions that are no list")
        packages = [_describe(*row, locks, catalog) for row in found]
    except UNREADABLE as exc:
        raise ValueError(f"{raw} must be JSON with as_of, a date that has passed, and packages, each with a list of its versions.") from exc
    return {"success": True, "as_of": evidence["as_of"], "stale": age > STALE, "packages": packages, "gaps": gaps}


def _text(report):
    if not report["success"]:
        return [report["error"]]
    lines = [f"Versions as of {report['as_of']}" + (f", more than {STALE} days old: look them up again." if report["stale"] else "")]
    for row in report["packages"]:
        lines.append(f"  {row['file']}: {row['name']} {row['constraint'] or 'any version'}, {row['current'] or 'unknown'} in use, newest {row['latest'] or 'unknown'}"
                     + {"migration": f", newest that fits {row['compatible']}", "blocked": ", none fits", "unknown": ", not compared"}.get(row["status"], "")
                     + (f". {row['current']} is deprecated: {row['deprecated']}" if row["deprecated"] else "")
                     + (f". To move: {row['migration']}" if row["migration"] else ""))
    return [*lines, *(["Not covered", *(f"  {gap}" for gap in report["gaps"])] if report["gaps"] else [])]


def run(args):
    try:
        report = _compare(provenance.repo_root(Path(args.target_dir)), args.catalog)
    except (OSError, ValueError, RecursionError) as exc:
        report = {"success": False, "error": str(exc)}
    return output.print_json(wording.shown(report), 0 if report["success"] else 1, text=_text)
