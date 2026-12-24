"""Which section comes next: `next-section`, `parallel-plan` and `section-estimates`."""

from __future__ import annotations

from pathlib import Path
import argparse
import os

from ..checks import mutable_inputs as _mutable_inputs
from ..core import models as _models
from ..core import output as _output
from ..core import storage as _storage
from ..plan import ownership as _ownership
from ..plan import sections as _sections
from . import actions as _actions
from . import readiness as _readiness
from . import resume as _resume


def section_estimates(args: argparse.Namespace) -> int:
    planning_dir = _storage.resolve_path(args.planning_dir)
    progress = _sections.check_section_progress(planning_dir)
    if progress["state"] in {"invalid_index", "no_index"}:
        return _output.print_json({"success": False, "section_progress": progress}, 1)
    deps = _sections.dependency_graph(planning_dir, progress)
    estimates = [
        _sections.section_metrics(section, planning_dir / "sections" / f"{section}.md", deps)
        for section in progress["sections"]
        if (planning_dir / "sections" / f"{section}.md").exists()
    ]
    return _output.print_json(
        {
            "success": True,
            "planning_dir": str(planning_dir),
            "section_progress": progress,
            "estimates": estimates,
        }
    )


def next_section(args: argparse.Namespace) -> int:
    if getattr(args, "implementation_root", None):
        from ..detached import detached_progress as _detached_progress

        return _detached_progress.detached_next_section(args)
    planning_dir = _storage.resolve_path(args.planning_dir)
    from ..checks import compatibility
    from . import direct, state_first
    from .usage import with_usage

    try:
        # Direct and state-first plans resume from their status, usage lines included.
        if direct.active(planning_dir):
            return _output.print_json(with_usage(direct.status_payload(planning_dir), planning_dir))
        if state_first.active(planning_dir):
            return _output.print_json(with_usage(state_first.status_payload(planning_dir), planning_dir))
        compatibility.progress_events(planning_dir)  # Unreadable progress fails here: it may name disputed sections.
        target = _mutable_inputs.target_directory(planning_dir, getattr(args, "target_dir", None))
        profile = _actions.implementation_profile(planning_dir, getattr(args, "profile", None))
        readiness = _readiness.mutable_admitted_readiness(planning_dir, target_dir=target, profile=profile)
        payload = {"planning_dir": str(planning_dir), **readiness}
        payload["success"] = readiness["success"] and bool(readiness["next_section"] or not readiness["remaining_sections"])
        if payload["success"] and readiness["next_section"]:
            payload.update(_resume.section_entry(planning_dir, readiness["next_section"], target_dir=target,
                                                profile=profile, max_words=getattr(args, "max_words", 2000)))
        elif payload["success"]:
            payload.update(_actions.implementation_commands(planning_dir, target_dir=target, profile=profile))
        else:
            payload["next_action"] = ("repair planning admission findings before implementation"
                                      if not readiness["admission"]["success"] else "resolve blocked section dependencies")
    except _models.PlanningDepthError:
        raise
    except (OSError, ValueError) as exc:
        return _output.print_json({"success": False, "planning_dir": str(planning_dir), "error": str(exc)}, 1)
    return _output.print_json(payload, 0 if payload["success"] else 1)


def parallel_plan(args: argparse.Namespace) -> int:
    from ..checks import compatibility

    planning_dir = _storage.resolve_path(args.planning_dir)
    try:
        compatibility.progress_events(planning_dir)  # As in next_section.
        target = _mutable_inputs.target_directory(planning_dir)
        readiness = _readiness.mutable_admitted_readiness(planning_dir, target_dir=target)
    except _models.PlanningDepthError:
        raise
    except (OSError, ValueError) as exc:
        return _output.print_json({"success": False, "planning_dir": str(planning_dir), "error": str(exc)}, 1)
    progress = readiness["section_progress"]
    deps = _sections.dependency_graph(planning_dir, progress)
    known = set(progress.get("sections", []))
    unknown_dependencies = {
        section: [dep for dep in deps.get(section, []) if dep not in known]
        for section in known if any(dep not in known for dep in deps.get(section, []))
    }
    if not readiness["admission"]["success"]:
        return _output.print_json({"planning_dir": str(planning_dir), **readiness, "layers": [],
                                   "unknown_dependencies": unknown_dependencies,
                                   "blocked_or_cyclic": sorted(readiness["blocked_sections"])}, 1)
    carried = readiness.get("carried_sections", {})
    completed = {*readiness["completed_sections"], *carried}  # Carried ones are built: only their proof is left.
    remaining = [section for section in progress["sections"] if section not in completed]
    # Read current contracts on every invocation, including cleanup ownership added later.
    ownership = {
        section: ownership_keys(target, _storage.read_text(planning_dir / "sections" / f"{section}.md"))
        for section in remaining
    }
    if unknown := sorted(section for section, paths in ownership.items() if not paths):
        return _output.print_json({
            "success": False, "planning_dir": str(planning_dir), "layers": [],
            "completed_sections": readiness["completed_sections"], "unknown_ownership": unknown,
            "unknown_dependencies": unknown_dependencies, "error_code": "unknown-section-ownership",
            "next_action": "declare valid repo-relative owned paths for the listed sections, then rerun parallel-plan",
        }, 1)
    available = set(completed)
    layers: list[list[str]] = []
    unresolved = set(remaining)
    unproven = readiness["unproven_sections"]

    while unresolved:
        layer: list[str] = []
        claimed: set[str | tuple[int, int]] = set()
        # Unproven sections wait for the user's ruling, as in ready_sections: no layer takes them or what waits on them.
        for section in sorted(unresolved.difference(unproven)):
            paths = ownership[section]
            if all(dep in available for dep in deps.get(section, [])) and not ownership_overlaps(claimed, paths):
                layer.append(section)
                claimed.update(paths)
        if not layer:
            break
        layers.append(layer)
        available.update(layer)
        unresolved.difference_update(layer)

    success = not unresolved and not unknown_dependencies
    return _output.print_json(
        {
            "success": success,
            "planning_dir": str(planning_dir),
            "completed_sections": readiness["completed_sections"],
            **({"carried_sections": carried} if carried else {}),
            "layers": layers,
            "blocked_or_cyclic": sorted(unresolved),
            "unproven_sections": unproven,
            "unknown_dependencies": unknown_dependencies,
        },
        0 if success else 1,
    )


def ownership_keys(target: Path, text: str) -> set[str | tuple[int, int]]:
    """Treat linked names for an existing file as the same owner."""
    keys: set[str | tuple[int, int]] = set()
    for name in _ownership.extract_section_owned_paths(text):
        path = target / name
        # Plans can move to case-insensitive filesystems before these files exist.
        keys.add(os.path.normcase(os.path.realpath(path)).casefold())
        try:
            info = path.stat()
            if info.st_ino:
                keys.add((info.st_dev, info.st_ino))
        except OSError:
            pass  # Uncreated files still reserve their normalized absolute paths.
    return keys


def ownership_overlaps(left: set, right: set) -> bool:
    return bool(left.intersection(right)) or any(
        a.startswith(b + os.sep) or b.startswith(a + os.sep)
        for a in left if isinstance(a, str) for b in right if isinstance(b, str)
    )
