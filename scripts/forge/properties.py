"""Opt-in exploration and project model checks on disposable snapshots."""
from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path

from . import mutable_inputs, output

SUCCESS = ("passed", "model_checked")
LIMIT = 1 << 20
ADAPTERS = ('project', 'tlc', 'lean')
MAX_DEPTH, MAX_HISTORIES = 16, 1024


def _decode(raw):
    from . import team_git, team_state

    try:
        return team_git.decode_json(raw)
    except team_state.TeamError as exc:
        raise ValueError("Expected unambiguous JSON.") from exc


def _label(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,47}", value)


def _spec(files, name):
    from . import team_state

    if not isinstance(name, str) or name not in files or len(files[name]) > 32768:
        raise ValueError("Use a repository-relative property spec up to 32 KiB in this snapshot.")
    spec = _decode(files[name])
    if (not isinstance(spec, dict) or spec.keys() - {"property", "initial", "states", "formal"}
            or not _label(spec.get("property")) or not _label(spec.get("initial"))):
        raise ValueError("Declare a property, initial state, states and optional formal scope.")
    states = spec.get("states")
    if not isinstance(states, dict) or not states.get(spec["initial"]) or len(states) > 64:
        raise ValueError("Supply up to 64 states and at least one action in the initial state.")
    for state, edges in states.items():
        if not _label(state) or not isinstance(edges, dict):
            raise ValueError("Each state needs a label and an object of transitions.")
        for action, edge in edges.items():
            if (not _label(action) or not isinstance(edge, list) or len(edge) != 2
                    or not all(map(_label, edge)) or edge[0] not in states):
                raise ValueError("Map each action to [next state, expected observation] using known states and labels.")
    if "formal" in spec:
        scope = spec["formal"]
        required = {"tool", "owner", "model", "code", "mapping", "bounds", "assumptions", "exclusions"}
        if (not isinstance(scope, dict) or set(scope) != required
                or not all(team_state.is_plain_text(value, 512) for value in scope.values())
                or scope["model"] == scope["code"] or not all(scope[key] in files for key in ("model", "code"))):
            raise ValueError("Declare the formal scope with a maintainer, model and implementation in this snapshot.")
    return spec


def _diagram(spec):
    lines = ["stateDiagram-v2", f'    [*] --> {spec["initial"]}']
    for state, edges in spec["states"].items():
        for action, (target, expected) in edges.items():
            lines.append(f"    {state} --> {target}: {action} / {expected}")
    return "\n".join(lines)


def _histories(spec, depth, budget, seed):
    """Breadth first, stopping before an exponential frontier can be materialised."""
    if (type(depth) is not int or not 1 <= depth <= MAX_DEPTH
            or type(budget) is not int or not 1 <= budget <= MAX_HISTORIES
            or type(seed) is not int or not 0 <= seed < 2**32):
        raise ValueError("Use depth 1–16, a history budget of 1–1024 and an unsigned 32-bit seed.")
    edges = {state: sorted(actions, key=lambda action: mutable_inputs.digest([seed, state, action]))
             for state, actions in spec["states"].items()}
    queue = [(spec["initial"], [])]
    for state, path in queue:
        if len(path) == depth:
            break
        for action in edges[state]:
            if len(queue) > budget:
                return [history for _, history in queue[1:]], False
            queue.append((spec["states"][state][action][0], path + [action]))
    return [history for _, history in queue[1:]], True


def _discrepancy(spec, history, observed):
    if (not isinstance(history, list) or not 1 <= len(history) <= MAX_DEPTH or not all(map(_label, history))
            or not isinstance(observed, list) or len(history) != len(observed) or not all(map(_label, observed))):
        raise ValueError("Supply one observation label per action.")
    state, expected = spec["initial"], []
    for action in history:
        if action not in spec["states"][state]:
            raise ValueError("History is outside the statechart.")
        state, label = spec["states"][state][action]
        expected.append(label)
    for index, (want, got) in enumerate(zip(expected, observed), 1):
        if want != got:
            return {"history": history[:index], "expected": expected[:index], "observed": observed[:index]}
    return None


def add_commands(sub, invoke_command):
    parser = sub.add_parser("properties", help="Explore a statechart, check a model or inspect local evidence.")
    actions = parser.add_subparsers(dest="property_action", required=True)
    for name, help_text in (
        ("explore", "Exercise bounded histories through a trusted driver."),
        ("formal", "Invoke a project's model checker against an explicit scope."),
        ("replay", "Replay a saved counterexample through a trusted driver."),
        ("status", "Check a local report for source drift without running the driver."),
    ):
        action = actions.add_parser(name, help=help_text)
        action.set_defaults(func=invoke_command, handler=("properties", "run"))
        action.add_argument("--target-dir", default=".")
        if name in ("explore", "formal"):
            action.add_argument("--spec", required=True, help="Repo-relative statechart JSON.")
        else:
            action.add_argument("--report", required=True, help="JSON saved from a previous check.")
        if name == "formal":
            action.add_argument("--adapter", choices=ADAPTERS, default="project",
                                help="Use a project JSON checker, TLC output or Lean's named axiom report.")
        if name == "explore":
            action.add_argument("--depth", type=int, default=3, help="Maximum actions per history (1–16).")
            action.add_argument("--budget", type=int, default=100, help="Maximum histories (1–1024).")
            action.add_argument("--seed", type=int, default=0, help="Unsigned 32-bit ordering seed.")
        if name != "status":
            action.add_argument("--timeout", type=float, default=60, help="Seconds per invocation (up to 3600).")
            action.add_argument("argv", nargs=argparse.REMAINDER, help="Explicit trusted command after --.")


def _snapshot(target):
    from . import change_snapshot, provenance

    try:
        root = provenance.repo_root(Path(target).resolve(strict=True))
    except RuntimeError as exc:  # Path.resolve raised RuntimeError for link loops before Python 3.13.
        raise ValueError("Cannot resolve the property target.") from exc
    head = provenance.commit_id(root, "HEAD")
    snapshot = change_snapshot.read(root)
    if not head or snapshot.gaps:
        raise ValueError("Use a committed Git worktree without links, submodules or unreadable inputs.")
    # A packet summarises this report. Including that generated file would invalidate the next read.
    for name in tuple(snapshot.files):
        if Path(name).parts[-3:] == ("implementation", "code_review", "review-packet.md"):
            del snapshot.files[name]
            snapshot.executable.discard(name)
    return snapshot, {"head": head, "source": snapshot.digest()}


def _invoke(snapshot, args, request):
    from . import change_snapshot

    with tempfile.TemporaryDirectory(prefix="nicodeen-properties-") as temporary:
        folder = Path(temporary) / "copy"
        snapshot.materialize(folder)
        result = change_snapshot.probe(folder, args.argv[1:], args.timeout,
                                       prompt=None if request is None else json.dumps(request), output_limit=LIMIT)
    if result["timed_out"]:
        raise ValueError("Check timed out.")
    if result["returncode"] or result.get("termination_error"):
        raise ValueError(f"Check exited {result['returncode']}. Verify the trusted command and prerequisites.")
    if result.get("stdout_truncated"):
        raise ValueError("Check exceeded the 1 MiB output limit.")
    return result["stdout"] if request is None else _decode(result["stdout"])


def _observe(snapshot, args, spec, histories):
    rows = _invoke(snapshot, args, {"property": spec["property"], "histories": histories})
    if not isinstance(rows, list) or len(rows) != len(histories):
        raise ValueError("Driver must return one row per history.")
    shortest = None
    for history, row in zip(histories, rows):
        trace = _discrepancy(spec, history, row)
        if trace and (not shortest or len(trace["history"]) < len(shortest["history"])):
            shortest = trace
    return shortest


def _explore(snapshot, args, spec):
    limits = {"depth": args.depth, "budget": args.budget, "seed": args.seed}
    histories, complete = _histories(spec, **limits)
    trace = _observe(snapshot, args, spec, histories)
    status = "passed" if complete else "incomplete"
    if trace:
        # A discrepancy caused by earlier cases sharing state is not a replay.
        replay = _observe(snapshot, args, spec, [trace["history"]])
        status = "counterexample" if replay == trace else "inconclusive"
    return {**limits, "histories": len(histories), "actions": sum(map(len, histories)),
            "status": status, "trace": trace}


def _version(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.+-]{1,80}", value)


def _direct_version(snapshot, args, spec):
    """Accept a narrow native protocol. A zero exit alone says nothing about the requested property."""
    scope, name = spec["formal"], spec["property"]
    model = scope["model"]
    if scope["tool"] != args.adapter or args.argv[-1] != model:
        raise ValueError("The adapter and final command argument must match the declared tool and model.")
    if args.adapter == "lean":
        source = snapshot.files[model].decode()
        if (not model.endswith(".lean") or not re.search(rf"(?m)^theorem[ \t]+{name}\b", source)
                or not re.search(rf"(?m)^#print axioms {name}\s*$", source)):
            raise ValueError("Name a top-level theorem and print its axioms in the selected Lean file.")
        lines = _invoke(snapshot, args, None).splitlines()
        if len(lines) == 2 and lines[1] == f"'{name}' does not depend on any axioms":
            version = re.fullmatch(r"Lean (4\.[0-9]+\.[0-9]+(?:-[\w.-]+)?)", lines[0])
            if version:
                return version[1]
        raise ValueError("Expected the Lean version and an axiom-free result for the exact theorem.")
    if not model.endswith(".tla") or args.argv[-4:-2] != ["tlc2.TLC", "-config"]:
        raise ValueError("End the command with tlc2.TLC -config Model.cfg Model.tla.")
    config = snapshot.files.get(args.argv[-2], b"")
    # Only accept a standalone config with no block comments to hide the invariant.
    if not args.argv[-2].endswith(".cfg") or b"(*" in config:
        raise ValueError("Use a standalone .cfg without block comments for the TLC adapter.")
    if not re.search(rf"(?m)^\s*INVARIANT[ \t]+{name}\s*$", config.decode()):
        raise ValueError("Declare the named INVARIANT on its own line in the snapshot's TLC configuration.")
    text = _invoke(snapshot, args, None).replace("\r\n", "\n")
    version = re.search(r"(?m)^TLC2 Version (\d[\w.+-]*)\b", text)
    if (not version or "Model checking completed. No error has been found." not in text.splitlines()
            or not re.search(r"(?m)^[1-9][\d,]* states generated, [1-9][\d,]* distinct states found, "
                             r"0 states left on queue\.$", text)):
        raise ValueError("Expected a TLC version, completed search and nonempty state counts with an empty queue.")
    return version[1]


def _formal(snapshot, args, spec):
    if "formal" not in spec:
        raise ValueError("Name a property, maintainer and formal scope first.")
    scope = spec["formal"]
    common = {"formal": scope, "adapter": args.adapter}
    if args.adapter != "project":
        version = _direct_version(snapshot, args, spec)
        if not _version(version):
            raise ValueError("Unrecognised tool version.")
        return {**common, "status": "model_checked", "tool_version": version, "trace": None}
    reply = _invoke(snapshot, args, spec)
    if (not isinstance(reply, dict) or reply.get("tool") != scope["tool"]
            or reply.get("property") != spec["property"] or not _version(reply.get("version"))
            or reply.get("result") not in ("checked", "counterexample", "inconclusive")):
        raise ValueError("The checker must report the requested property, tool, version and outcome.")
    found = reply["result"] == "counterexample"
    if set(reply) != {"property", "tool", "version", "result"} | ({"history", "observed"} if found else set()):
        raise ValueError("Only a counterexample carries a history and observations.")
    trace = _discrepancy(spec, reply["history"], reply["observed"]) if found else None
    if found and not trace:
        raise ValueError("Checker output does not distinguish the model from the specified behaviour.")
    return {**common, "status": "model_" + reply["result"], "trace": trace, "tool_version": reply["version"]}


def _read(path, snapshot, binding):
    from . import storage

    try:
        location = Path(path)
        report = _decode(storage.read_no_follow(str(location.parent.resolve(strict=True) / location.name), LIMIT))
    except RuntimeError as exc:
        raise ValueError("Cannot read property report.") from exc
    if not isinstance(report, dict) or report.get("schema") != "nicodeen-properties-v1":
        raise ValueError("Expected a property report.")
    receipt = report.pop("receipt", None)
    if receipt != mutable_inputs.digest(report):
        raise ValueError("Invalid or changed property report.")
    if any(report.get(key) != value for key, value in binding.items()):
        return {"status": "stale"}, None
    spec = _spec(snapshot.files, report.get("spec"))
    fields = {"schema", "head", "source", "mode", "command", "spec", "property", "diagram", "status", "trace", "success"}
    variants = {"explore": {"depth", "budget", "seed", "histories", "actions"},
                "formal": {"formal", "tool_version", "adapter"}, "replay": {"origin"}}
    mode = report.get("mode")
    if not isinstance(mode, str) or mode not in variants or set(report) != fields | variants[mode]:
        raise ValueError("Unexpected fields in property report.")
    for key in ("command", "origin") if mode == "replay" else ("command",):
        if not isinstance(report[key], str) or not re.fullmatch(r"[0-9a-f]{64}", report[key]):
            raise ValueError("Invalid command or replay digest.")
    status, trace = report["status"], report["trace"]
    if trace is not None and (not isinstance(trace, dict)
                              or _discrepancy(spec, trace.get("history"), trace.get("observed")) != trace):
        raise ValueError("Invalid property trace.")
    if (report["success"] is not (status in SUCCESS)
            or bool(trace) != (status in ("counterexample", "model_counterexample", "inconclusive"))
            or report.get("property") != spec["property"] or report.get("diagram") != _diagram(spec)):
        raise ValueError("Report contradicts its property or outcome.")
    if mode == "formal":
        if (status not in ("model_checked", "model_inconclusive", "model_counterexample") or "formal" not in spec
                or spec["formal"] != report["formal"] or not _version(report["tool_version"])
                or report["adapter"] not in ADAPTERS
                or (report["adapter"] != "project" and
                    (status != "model_checked" or report["adapter"] != spec["formal"]["tool"]))):
            raise ValueError("Report lacks the declared model scope.")
    elif mode == "explore":
        histories, complete = _histories(spec, report.get("depth"), report.get("budget"), report.get("seed"))
        if (report["histories"] != len(histories) or report["actions"] != sum(map(len, histories))
                or (trace and (status not in ("counterexample", "inconclusive") or trace["history"] not in histories))
                or (not trace and status != ("passed" if complete else "incomplete"))):
            raise ValueError("The property bounds and results disagree.")
    elif status not in ("counterexample", "not_reproduced"):
        raise ValueError("Invalid property run.")
    return {**report, "receipt": receipt}, spec


def _check(args):
    snapshot, binding = _snapshot(args.target_dir)
    mode = args.property_action
    if mode in ("status", "replay"):
        previous, spec = _read(args.report, snapshot, binding)
        if mode == "status" or previous["status"] == "stale":
            return previous
        name = previous["spec"]
    else:
        name = args.spec
        spec = _spec(snapshot.files, name)
    if not 0 < args.timeout <= 3600 or args.argv[:1] != ["--"] or len(args.argv) < 2:
        raise ValueError("Supply a trusted command after -- and a positive timeout up to 3600 seconds.")
    command = mutable_inputs.digest(args.argv[1:])
    if mode == "formal":
        result = _formal(snapshot, args, spec)
    elif mode == "explore":
        result = _explore(snapshot, args, spec)
    else:
        if (previous["status"] not in ("counterexample", "model_counterexample")
                or previous["status"] == "counterexample" and previous.get("command") != command):
            raise ValueError("Replay a counterexample using the original driver, or a model trace using a real driver.")
        trace = _observe(snapshot, args, spec, [previous["trace"]["history"]])
        matched = trace == previous["trace"]
        result = {"status": "counterexample" if matched else "not_reproduced", "trace": trace if matched else None,
                  "origin": previous["receipt"]}
    report = {"schema": "nicodeen-properties-v1", **binding, "mode": mode, "command": command,
              "spec": name, "property": spec["property"], "diagram": _diagram(spec), **result,
              "success": result["status"] in SUCCESS}
    return {**report, "receipt": mutable_inputs.digest(report)}


def _summary(report):
    status = report["status"]
    if status == "stale":
        return "Property report is stale. Recheck the current sources."
    if status == "error":
        return output.printable_text(report["error"])
    if report["mode"] == "formal":
        summary = f"Model only ({status}). Implementation correspondence needs independent verification."
    elif report["mode"] == "replay":
        summary = f"Single driver replay ({status})."
    else:
        summary = f"Driver ({status}), {report['histories']} histories through depth {report['depth']}."
    if trace := report["trace"]:
        steps = " → ".join(trace["history"])
        summary += f" History `{steps}`. Expected `{trace['expected'][-1]}`, observed `{trace['observed'][-1]}`."
    return f"`{report['property']}` — {summary}"


def packet(path: Path, target: Path) -> str:
    """Render only validated labels and counts, withholding arbitrary checker output."""
    report, _ = _read(path, *_snapshot(target))
    return _summary(report)


def run(args):
    try:
        report = _check(args)
    except (ValueError, OSError, RuntimeError) as exc:
        report = {"status": "error", "error": str(exc)}
    success = report["status"] in SUCCESS
    return output.print_json({**report, "success": success}, 0 if success else 1, text=lambda data: [_summary(data)])
