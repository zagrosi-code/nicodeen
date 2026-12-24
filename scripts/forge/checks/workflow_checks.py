"""Deduplicate trusted probes in isolated copies. Integration always runs against the target."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from hashlib import file_digest, sha256
import json
import math
import os
from pathlib import Path
import platform
import shutil
import sys
from tempfile import TemporaryDirectory
import time

from ..changes import change_snapshot, provenance
from ..core import child_process, storage
from ..plan.workflow_cli import local_path
from ..project import workflow_history
from ..testing import mutation
from . import performance

MAX_AGE = 3600


def command(value):
    if not isinstance(value, list) or not value or not all(isinstance(part, str) and part and "\0" not in part for part in value):
        raise ValueError("Each command needs an explicit nonempty argv array.")
    return tuple(value)


def _workload(row):
    if not isinstance(row, dict) or not isinstance(row.get("budgets"), dict):
        raise ValueError("Every workload needs budgets.")
    patterns = command(row.get("files"))
    limits = row["budgets"]
    if not limits or set(limits) - {*performance.COUNTERS, "slowdown_pct"}:
        raise ValueError("Supply known performance budgets.")
    return patterns, command(row.get("argv")), limits


def command_identity(argv):
    """Bind the tool and explicit external scripts, including same-size replacements."""
    executable = shutil.which(argv[0])
    if not executable or not os.path.isabs(executable):
        return None
    paths = [Path(executable), *(Path(arg) for arg in argv[1:] if os.path.isabs(arg))]
    inputs = []
    for path in paths:
        if not path.is_file():
            return None
        with path.open("rb") as stream:
            inputs.append([str(path.resolve()), file_digest(stream, "sha256").hexdigest()])
    return inputs


def _key(root, digest, argv, environment, timeout):
    inputs = command_identity(argv)
    if not inputs or storage.holds(root, Path(inputs[0][0])):
        return None
    # Bind inherited probe inputs without retaining their values or including variables stripped by probe().
    inherited = sorted((name, value) for name, value in os.environ.items()
                       if not name.startswith("GIT_") and not mutation.SECRET_NAME.search(name)
                       and not mutation.URL_CREDENTIALS.search(value))
    identity = [str(root), digest, argv, environment, timeout, inputs,
                platform.system(), platform.machine(), sys.version, inherited]
    return sha256(json.dumps(identity).encode()).hexdigest()


def _probe(root, snapshot, digest, argv, environment, timeout):
    key = _key(root, digest, argv, environment, timeout) if environment else None
    cache = workflow_history.directory(root) / "checks"
    if cache.resolve() != cache:
        raise ValueError("A check cache cannot be a link.")
    receipt = cache / f"{key}.json"
    if key and receipt.exists():
        try:
            recorded = json.loads(storage.read_no_follow(str(receipt), 1024))
        except (OSError, ValueError):
            if storage.linked(receipt):
                raise ValueError("A check receipt cannot be a link.")
            recorded = None
        now = time.time()
        if (isinstance(recorded, dict) and recorded.get("key") == key
                and type(recorded.get("exit")) is int and recorded["exit"] == 0
                and type(recorded.get("at")) in (float, int) and now - MAX_AGE < recorded["at"] <= now):
            return {"reused": True, "exit": 0, "key": key}
    with TemporaryDirectory(prefix="nicodeen-check-") as directory:
        copy = Path(directory) / "project"
        snapshot.materialize(copy)
        result = change_snapshot.probe(copy, list(argv), timeout)
    code = result["returncode"]
    if key and code == 0:
        storage.write_json(receipt, {"key": key, "exit": code, "at": time.time()})
    return {"reused": False, "exit": code, "seconds": result["seconds"], "key": key}


def _changed(root, base, snapshot):
    """Ignore only Git-normalised CRLF. Raw bytes still identify the exact source for probe reuse."""
    changed = {path for path in base.files.keys() | snapshot.files.keys()
               if base.files.get(path) != snapshot.files.get(path)}
    candidates = {path for path in changed if b"\r\n" in snapshot.files.get(path, b"")
                  and snapshot.files[path].replace(b"\r\n", b"\n") == base.files.get(path)}
    if candidates:
        autocrlf = (provenance.git(root, "config", "--get", "core.autocrlf", check=False) or "").strip().lower()
        for entry in provenance.git(root, "ls-files", "--eol", "-z").split("\0"):
            info, _, path = entry.partition("\t")
            if path not in candidates:
                continue
            attributes = info.partition("attr/")[2].strip()
            text = attributes.startswith("text") or (not attributes and autocrlf in ("true", "input"))
            if text and "i/lf" in info and "w/crlf" in info:
                changed.discard(path)
    executable = snapshot.executable
    if (provenance.git(root, "config", "--bool", "--get", "core.filemode", check=False) or "").strip() == "false":
        # On filesystems without an execute bit, only the Git index can record a mode change.
        entries = provenance.git(root, "ls-files", "--stage", "-z").split("\0")
        executable = {entry.partition("\t")[2] for entry in entries if entry.startswith("100755 ")}
    return changed | (base.executable ^ executable)


def _compare(root, snapshot, specs, base_ref, timeout):
    if not specs:
        return []
    base = change_snapshot.read(root, base_ref)
    if base.gaps:
        raise ValueError("Incomplete workload baseline.")
    changed = _changed(root, base, snapshot)
    comparisons = []
    for patterns, argv, limits in specs:
        if any(fnmatchcase(path, glob) for path in changed for glob in patterns):
            budgets = {"max_" + key: limits.get(key) for key in (*performance.COUNTERS, "slowdown_pct")}
            args = Namespace(target_dir=root, base=base.revision, head=None, timeout=timeout, runs=3, argv=["--", *argv], **budgets)
            comparisons.append(performance.compare_snapshots(args, base, snapshot))
    return comparisons


def run(root, args):
    path = local_path(args.plan)
    if storage.holds(root, path.resolve()):
        raise ValueError("Read a trusted check plan outside the project.")
    plan = json.loads(storage.read_no_follow(str(path), 256 * 1024))
    if not isinstance(plan, dict) or not 1 <= args.jobs <= 8 or not math.isfinite(args.timeout) or not 0 < args.timeout <= 86400:
        raise ValueError("Supply a check plan, 1 to 8 workers and a positive timeout up to one day.")
    if not isinstance(plan.get("checks", []), list) or not isinstance(plan.get("workloads", []), list):
        raise ValueError("Provide lists of checks and workloads.")
    integration = command(plan.get("integration"))
    probes = [command(row) for row in plan.get("checks", [])]
    distinct = list(dict.fromkeys(item for item in probes if item != integration))
    specs = [_workload(item) for item in plan.get("workloads", [])]
    if not isinstance(plan.get("base", "HEAD"), str):
        raise ValueError("The workload base must name a revision.")
    environment = plan.get("environment")
    if environment is not None and (not isinstance(environment, str) or not environment.strip()):
        raise ValueError("Use a nonempty environment identity or omit it to disable reuse.")

    checks, comparisons, errors = [], [], []
    digest = None
    try:
        snapshot = change_snapshot.read(root)
        if snapshot.gaps:
            raise ValueError(f"Incomplete snapshot. {snapshot.gaps[0]}")
        digest = snapshot.digest()

        def check(argv):
            return _probe(root, snapshot, digest, argv, environment, args.timeout)

        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            checks = list(pool.map(check, distinct))
        comparisons = _compare(root, snapshot, specs, plan.get("base", "HEAD"), args.timeout)
    except (OSError, ValueError, RecursionError) as exc:
        errors.append(str(exc))

    # A valid, trusted plan runs integration once even if the optional work could not finish.
    final = child_process.execute(list(integration), root, timeout=args.timeout)
    current = False
    if digest:
        try:
            after = change_snapshot.read(root)
            current = not after.gaps and after.digest() == digest
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
    passed = (current and not errors and final["returncode"] == 0 and all(row["exit"] == 0 for row in checks)
              and all(row["status"] == "passed" for row in comparisons))
    return {"success": passed, "current": current, "checks": checks, "duplicates": len(probes) - len(distinct),
            "workloads": comparisons, "integration": {"exit": final["returncode"], "seconds": final["seconds"]},
            **({"error": " ".join(errors)} if errors else {})}
