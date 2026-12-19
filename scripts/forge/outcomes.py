"""Local observations and drafts. These commands confer no publication or execution rights."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median

from . import output, provenance, storage


def add_commands(sub, invoke_command):
    group = sub.add_parser("outcomes", help="Evaluate skill trials, measure changes and prepare local handoffs.")
    actions = group.add_subparsers(dest="action", required=True)
    for action, help_text in (
        ("design", "Schedule paired trials with an unrelated control."),
        ("compare", "Compare trial observations against their original design."),
        ("score", "Summarise reported change outcomes with denominators."),
        ("preview", "Draft a feature handoff without posting it."),
        ("intake", "Deduplicate local issue, alert and release events into bounded drafts."),
    ):
        parser = actions.add_parser(action, help=help_text)
        if action in {"design", "compare"}:
            parser.add_argument("--spec", required=True, help="Trial design JSON file.")
            if action == "compare":
                parser.add_argument("--runs", required=True, help="Observed assignments as a JSON array.")
        elif action == "score":
            parser.add_argument("--changes", required=True, help="Change observations as a JSON array.")
        else:
            parser.add_argument("--target-dir", default=".")
            if action == "intake":
                parser.add_argument("--events", required=True, help="Local JSON array with kind, key and revision.")
                parser.add_argument("--handled", help="JSON array of previously handled fingerprints.")
                parser.add_argument("--limit", type=int, default=3, help="Maximum number of drafts (1–25).")
            else:
                parser.add_argument("--feature", required=True)
                parser.add_argument("--request", required=True, help="Public issue or local request reference.")
                parser.add_argument("--decision", required=True, help="Open question for reviewers.")
        parser.set_defaults(func=invoke_command, handler=("outcomes", "run"))


def _read(path: Path | str):
    from . import team_git, team_state

    raw = storage.read_no_follow(str(Path(path).absolute()), 4 * 1024 * 1024)
    try:
        return team_git.decode_json(raw)
    except team_state.TeamError as exc:
        raise ValueError("Supply unambiguous JSON with unique keys.") from exc


def _short(value) -> bool:
    return isinstance(value, str) and value.isprintable() and len(value) <= 200 and bool(value.strip())


def score(changes: list) -> dict:
    """Each change contributes at most once per measure. Unknowns stay unknown."""
    if not isinstance(changes, list) or not changes:
        raise ValueError("Supply a nonempty array of changes.")
    ids = set()
    defects = Counter()
    by_change = []
    observed = affected = reverted = decisions = 0
    metrics = {"latency_ms": [], "reproduce_ms": [], "interventions": []}
    for row in changes:
        if not isinstance(row, dict) or not _short(row.get("id")) or row["id"].strip() in ids:
            raise ValueError("Each change needs a unique identifier.")
        ids.add(row["id"].strip())
        if row.get("reverted") is not None:
            if type(row["reverted"]) is not bool:
                raise ValueError("reverted must be true, false or null.")
            reverted += row["reverted"]
            decisions += 1
        if (causes := row.get("defects")) is not None:
            if not isinstance(causes, list) or not all(_short(cause) for cause in causes):
                raise ValueError("defects must list cause identifiers.")
            observed += 1
            affected += bool(causes)
            by_change.append({cause.strip() for cause in causes})
            defects.update(by_change[-1])
        for name, values in metrics.items():
            value = row.get(name)
            if value is None:
                continue
            types = (int,) if name == "interventions" else (int, float)
            if type(value) not in types or not 0 <= value <= 10**15:
                raise ValueError(f"Invalid {name} observation.")
            values.append(value)
    recurring = {cause for cause, count in defects.items() if count > 1}
    repeat_changes = sum(not causes.isdisjoint(recurring) for causes in by_change)
    return {
        "changes": len(ids),
        "reverts": {"observed": decisions, "count": reverted, "rate": reverted / decisions if decisions else None},
        "defects": {"observed": observed, "affected": affected,
                    "recurring": len(recurring), "repeat_changes": repeat_changes,
                    "repeat_rate": repeat_changes / observed if observed else None},
        **{name: {"observed": len(values), "median": median(values) if values else None}
           for name, values in metrics.items()},
    }


def packet(path: Path, target: Path) -> str:
    """Render only aggregates. Imported history cannot establish current build quality."""
    data = score(_read(path))
    reverts, defects = data["reverts"], data["defects"]
    lines = [f"Local history of {data['changes']} changes."]
    lines.append(f"Reverted {reverts['count']} of {reverts['observed']} observed."
                 if reverts["observed"] else "Revert rate unknown.")
    if defects["observed"]:
        lines.append(f"{defects['recurring']} recurring causes affected {defects['repeat_changes']} "
                     f"of {defects['observed']} observed changes.")
    else:
        lines.append("Recurring causes unknown.")
    for key, label in (("latency_ms", "Latency (ms)"), ("reproduce_ms", "Time to reproduce (ms)"),
                       ("interventions", "Interventions")):
        row = data[key]
        value = row["median"] if row["observed"] else "unknown"
        lines.append(f"{label} median {value} over {row['observed']} observations.")
    return "\n".join(lines)


def _intake(args) -> dict:
    if not 1 <= args.limit <= 25:
        raise ValueError("Choose a draft limit between 1 and 25.")
    root = provenance.repo_root(Path(args.target_dir).resolve(strict=True))
    head = provenance.git(root, "rev-parse", "--verify", "HEAD").strip()
    if provenance.git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Use a clean checkout of the affected build to draft a reproduction.")
    events = _read(args.events)
    handled = _read(args.handled) if args.handled else []
    if not isinstance(handled, list) or not all(
            isinstance(item, str) and re.fullmatch("[a-f0-9]{64}", item) for item in handled):
        raise ValueError("Supply a JSON array of handled fingerprints.")
    if not isinstance(events, list):
        raise ValueError("Supply an event array.")
    seen = set(handled)
    drafts = []
    duplicates = stale = deferred = 0
    for index, row in enumerate(events, start=1):
        if not isinstance(row, dict) or row.get("kind") not in ("issue", "alert", "release"):
            raise ValueError("Expected an issue, alert or release.")
        kind, key, revision = row["kind"], row.get("key"), row.get("revision")
        if not _short(key) or not isinstance(revision, str) or not re.fullmatch("[a-f0-9]{40}([a-f0-9]{24})?", revision):
            raise ValueError("Provide a stable event key and full Git revision.")
        # The body, arbitrary commands and delivery permissions never leave the input.
        identity = json.dumps([kind, key.strip(), revision]).encode()
        fingerprint = sha256(identity).hexdigest()
        if fingerprint in seen:
            duplicates += 1
            continue
        seen.add(fingerprint)
        if revision != head:
            stale += 1
        elif len(drafts) >= args.limit:
            deferred += 1
        else:
            drafts.append({"row": index, "kind": kind, "fingerprint": fingerprint, "revision": revision,
                           "workflow": "usertest" if kind == "release" else "debug"})
    return {"drafts": drafts, "duplicates": duplicates, "stale": stale, "deferred": deferred,
            "next": "Review each source and its scope. Reproduce only in isolation. No work started."}


def _preview(args) -> dict:
    from . import features

    if not _short(args.request) or not _short(args.decision):
        raise ValueError("Give a short single-line request reference and open decision.")
    result = features.lookup(Path(args.target_dir).resolve(strict=True), args.feature)
    if not result["success"]:
        raise ValueError("Resolve the feature with features lookup before drafting a preview.")
    feature = result["feature"]
    journey = result.get("journey") or {}
    status = journey.get("status", "unverified")
    path = feature.get("driver", feature["entry"])
    if not all(map(_short, (feature["name"], path))):
        raise ValueError("Use a short single-line feature name and path for handoff.")
    return {"note": f"{args.request} · {feature['name']} · {path} · {status} · {args.decision}",
            "journey": journey.get("id"), "receipt_digest": journey.get("receipt_digest"),
            "status": status, "check": journey.get("check"), "argv": journey.get("argv"), "shared": False}


def run(args) -> int:
    try:
        if args.action == "score":
            data = score(_read(args.changes))
        elif args.action == "intake":
            data = _intake(args)
        elif args.action == "preview":
            data = _preview(args)
        else:
            from . import experiments

            spec = _read(args.spec)
            data = experiments.design(spec) if args.action == "design" else experiments.compare(spec, _read(args.runs))
    except (OSError, ValueError, RecursionError, RuntimeError) as exc:
        return output.print_json({"success": False, "error": str(exc)}, 1)
    success = args.action != "compare" or data["status"] == "improved"
    return output.print_json({"success": success, **data}, 0 if success else 1,
                             text=lambda report: json.dumps(report, indent=2).splitlines())
