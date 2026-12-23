"""Deduplicate trusted probes in isolated copies. Integration always runs against the target."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import shutil
import sys
from tempfile import TemporaryDirectory
import time

from . import change_snapshot, child_process, mutation, performance, storage, workflow_history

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


def _key(root, digest, argv, environment):
    executable = shutil.which(argv[0])
    if not executable or not Path(executable).is_absolute() or Path(executable).resolve().is_relative_to(root):
        return None
    # The user-supplied environment identity must cover external tools and packages outside the copy.
    tool = Path(executable).stat()
    # Bind inherited probe inputs without retaining their values or including variables stripped by probe().
    inherited = sorted((name, value) for name, value in os.environ.items()
                       if not name.startswith("GIT_") and not mutation.SECRET_NAME.search(name)
                       and not mutation.URL_CREDENTIALS.search(value))
    identity = [str(root), digest, argv, environment, str(Path(executable).resolve()), tool.st_mtime_ns, tool.st_size,
                platform.system(), platform.machine(), sys.version, inherited]
    return sha256(json.dumps(identity).encode()).hexdigest()


def _probe(root, snapshot, digest, argv, environment, timeout):
    key = _key(root, digest, argv, environment) if environment else None
    cache = workflow_history.directory(root) / "checks"
    if cache.resolve() != cache:
        raise ValueError("A check cache cannot be a link.")
    receipt = cache / f"{key}.json"
    if key and receipt.exists():
        recorded = json.loads(storage.read_no_follow(str(receipt), 1024))
        if (isinstance(recorded, dict) and recorded.get("key") == key and recorded.get("exit") == 0
                and type(recorded.get("at")) in (float, int) and 0 <= time.time() - recorded["at"] < MAX_AGE):
            return {"reused": True, "exit": 0, "key": key}
    with TemporaryDirectory(prefix="nicodeen-check-") as directory:
        copy = Path(directory) / "project"
        snapshot.materialize(copy)
        result = change_snapshot.probe(copy, list(argv), timeout)
    code = result["returncode"]
    if key and code == 0:
        storage.write_json(receipt, {"key": key, "exit": code, "at": time.time()})
    return {"reused": False, "exit": code, "seconds": result["seconds"], "key": key}


def _compare(root, snapshot, specs, base_ref, timeout):
    if not specs:
        return []
    base = change_snapshot.read(root, base_ref)
    if base.gaps:
        raise ValueError("Incomplete workload baseline.")
    changed = {path for path in base.files.keys() | snapshot.files.keys()
               if base.files.get(path) != snapshot.files.get(path)} | (base.executable ^ snapshot.executable)
    comparisons = []
    for patterns, argv, limits in specs:
        if any(fnmatchcase(path, glob) for path in changed for glob in patterns):
            budgets = {"max_" + key: limits.get(key) for key in (*performance.COUNTERS, "slowdown_pct")}
            args = Namespace(target_dir=root, base=base.revision, head=None, timeout=timeout, runs=3, argv=["--", *argv], **budgets)
            comparisons.append(performance.compare_snapshots(args, base, snapshot))
    return comparisons


def run(root, args):
    path = storage.absolute_path_no_follow(args.plan)
    if path.resolve().is_relative_to(root):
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
    snapshot = change_snapshot.read(root)
    if snapshot.gaps:
        raise ValueError("The checkout cannot be copied completely. Run integration directly.")
    digest = snapshot.digest()
    environment = plan.get("environment")
    if environment is not None and (not isinstance(environment, str) or not environment.strip()):
        raise ValueError("Use a nonempty environment identity or omit it to disable reuse.")

    def check(argv):
        return _probe(root, snapshot, digest, argv, environment, args.timeout)

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        checks = list(pool.map(check, distinct))
    try:
        comparisons = _compare(root, snapshot, specs, plan.get("base", "HEAD"), args.timeout)
    except (OSError, ValueError) as exc:
        comparisons = [{"status": "error", "error": str(exc)}]
    final = child_process.execute(list(integration), root, timeout=args.timeout)
    after = change_snapshot.read(root)
    current = not after.gaps and after.digest() == digest
    passed = (current and final["returncode"] == 0 and all(row["exit"] == 0 for row in checks)
              and all(row["status"] == "passed" for row in comparisons))
    return {"success": passed, "current": current, "checks": checks, "duplicates": len(probes) - len(distinct),
            "workloads": comparisons, "integration": {"exit": final["returncode"], "seconds": final["seconds"]}}
