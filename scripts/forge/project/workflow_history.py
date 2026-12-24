"""Small, explicit case records shared locally by a repository's worktrees."""
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import time
from uuid import uuid4

from ..changes import change_snapshot, provenance
from ..core import storage


def paths(args):
    names = sorted(set(args.workflow_files))
    for name in names:
        path = PurePosixPath(name)
        if (not path.parts or path.is_absolute() or ".." in path.parts or ".git" in path.parts
                or "\\" in name or ":" in name or str(path) != name):
            raise ValueError(f"Use a repository-relative file name: {name}.")
    return names


def directory(root):
    common = Path(provenance.git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).resolve()
    folder = common / "nicodeen-workflow"
    if folder.resolve() != folder:
        raise ValueError("Local workflow state must not be a link.")
    return folder


def _append(root, args, row):
    folder = directory(root)
    folder.mkdir(mode=0o700, exist_ok=True)
    row.update(files=paths(args), recorded=time.time())
    if len(json.dumps(row)) > 8192:
        raise ValueError("Keep the note below 8 KiB. Record decisions, not raw logs.")
    storage.write_json(folder / f"{time.time_ns()}-{uuid4().hex}.json", row)
    return row


def _identity(root):
    return sha256(os.fsencode(os.path.normcase(root))).hexdigest()


def _peer_digests(root, peers):
    """Only follow worktrees Git currently knows. Never open a path from an observation."""
    if not peers:
        return {}
    result = {}
    for line in provenance.git(root, "worktree", "list", "--porcelain", "-z").split("\0"):
        if not line.startswith("worktree "):
            continue
        path = Path(line.removeprefix("worktree "))
        identity = _identity(path)
        if identity not in peers or path.resolve() != path:
            continue
        try:
            if directory(root) == directory(path):
                snapshot = change_snapshot.read(path)
                if not snapshot.gaps:
                    result[identity] = snapshot.digest()
        except (OSError, ValueError):
            continue  # Missing, moved or incomplete means unverified.
    return result


def checkpoint(root, args):
    if not args.owner.strip() or not args.progress.strip():
        raise ValueError("Supply an owner and progress.")
    snapshot = change_snapshot.read(root)
    return _append(root, args, dict(kind="checkpoint", owner=args.owner, progress=args.progress,
                                    decision=args.decision, checks=args.check, worktree=root.name, identity=_identity(root),
                                    revision=provenance.git(root, "rev-parse", "HEAD").strip(),
                                    digest=None if snapshot.gaps else snapshot.digest()))


def record(root, args):
    rule = " ".join(args.rule.split())
    if not args.case.strip() or (not rule and args.kind in {"adopt", "correction", "clean"}):
        raise ValueError("Give the case an ID and name the proposed rule for corrections and observations.")
    return _append(root, args, dict(kind=args.kind, case=args.case, source=args.source, rule=rule))


def _proposals(by_rule):
    for events in by_rule.values():
        adopted = next((i for i, row in enumerate(events) if row["kind"] == "adopt"), None)
        before = {row["case"] for row in events[:adopted] if row["kind"] == "correction"}
        if len(before) < 2 and adopted is None:
            continue
        after = [] if adopted is None else events[adopted + 1:]
        seen = {row["case"] for row in after if row["kind"] in ("correction", "clean")} - before
        repeated = {row["case"] for row in after if row["kind"] == "correction"} & seen
        yield {"rule": events[0]["rule"], "state": "proposed" if adopted is None else "adopted",
               "sources": sorted({row["source"] for row in events}), "prior_cases": len(before),
               "recurrences": len(repeated), "opportunities": len(seen)}


def history(root, files, snapshot):
    by_owner, outcomes, by_rule = {}, {}, defaultdict(list)
    digest = snapshot.digest()
    records = storage.entries(directory(root), "*.json")
    gaps = ["Only the newest 500 local observations were read."] if len(records) > 500 else []
    for path in records[-500:]:
        try:
            if path.is_symlink() or path.stat().st_size > 8192:
                raise ValueError("Invalid record.")
            row = json.loads(storage.read_no_follow(str(path), 8192))
            if not set(files).intersection(row["files"]):
                continue
            if row["kind"] == "checkpoint":
                stale = not 0 <= time.time() - row["recorded"] <= 3600
                by_owner[row["identity"], row["owner"]] = {**row, "stale": stale}
            elif row["kind"] in ("rework", "accepted"):
                outcomes[row["case"]] = row["kind"]
            elif all(isinstance(row.get(key), str) for key in ("source", "rule", "case")):
                by_rule[row["rule"].casefold()].append(row)
        except (OSError, TypeError, ValueError, KeyError, AttributeError):
            gaps.append(f"Could not use {path.name}.")
    here = _identity(root)
    senders = {key for key, _ in by_owner if key != here}
    live = _peer_digests(root, senders) | {here: digest}
    for row in by_owner.values():
        previous = row.pop("digest", None)
        sender = row.pop("identity")
        row["source_changed"] = not previous or live.get(sender) != previous
        changed = row["stale"] or snapshot.gaps or row["source_changed"] or previous != digest
        row["invalidated"] = row.get("checks", []) if changed else []
    return {"worktrees": list(by_owner.values()), "proposals": list(_proposals(by_rule)),
            "outcomes": list(outcomes.values())[-20:], "gaps": gaps}
