"""Keep each Python that a command starts in a copy of a project on the code of the copy, and tell where it ran the project's own."""

from __future__ import annotations

from collections.abc import Callable, Iterable
import os
from pathlib import Path
import re

from . import project_copy

# Python runs this before anything else. An editable install leads it into the project, by a folder on its path or by a finder that knows each package, as
# setuptools and editables write it: here both lead into the copy. What Python takes from the project all the same is written down: the folder it starts
# in, the files it is given and those it imports. An audit hook would see more, but slow down what is measured. As a text that is run and no file, this
# stays out of what coverage tells.
START = """import os, sys
place, seen = os.path.dirname(__file__), set()
elsewhere = tuple(os.path.realpath(os.path.dirname(path)) + os.sep for path in (copy, os.__file__))

def own(path):
    real = os.path.realpath(path) + os.sep
    part = real[len(target):]
    if real.startswith(target + os.sep) and not real.startswith(elsewhere) and os.sep + "site-packages" + os.sep not in part:
        return part[:-1]

def led(path):
    if isinstance(path, list):
        return [led(part) for part in path]
    part = own(path) if isinstance(path, str) else None
    return path if part is None or os.path.exists(target + part) and not os.path.exists(copy + part) else copy + part

def note(path):
    part = None if path in seen else own(path)
    seen.add(path)
    if part is not None:
        with open(os.path.join(place, "used"), "ab") as used:
            used.write(os.fsencode(part[1:]) + b"\\0")

class Noting:
    def __init__(self, find):
        self.find = find

    def __call__(self, *args, **named):
        spec = self.find(*args, **named)
        if getattr(spec, "has_location", False):
            note(spec.origin)
        return spec

sys.path[:] = [led(entry) for entry in sys.path if entry != place]
for finder in sys.meta_path:
    module = sys.modules.get(getattr(finder, "__module__", None))
    for known in (getattr(module, "MAPPING", {}), getattr(module, "NAMESPACES", {}), getattr(finder, "_redirections", {})):
        known.update([(name, led(leads)) for name, leads in known.items()])
    if hasattr(finder, "find_spec"):
        finder.find_spec = Noting(finder.find_spec)
open(os.path.join(place, "used"), "ab").close()  # Empty, it tells that this ran.
for word in getattr(sys, "orig_argv", [])[1:] or getattr(sys, "argv", []):
    if os.path.exists(word):
        note(word)
note(os.curdir)
this = sys.modules.pop("sitecustomize")
try:
    import sitecustomize  # The environment's own.
except ImportError as error:
    sys.modules["sitecustomize"] = this
    if getattr(error, "name", "sitecustomize") != "sitecustomize":
        raise
"""
# Where a command names Python's folders itself, as in env PYTHONPATH=lib python, but not in dict(env, PYTHONPATH=lib).
OWN_PATH = re.compile(r"(?<![\w,(:])(?<!, )PYTHONPATH=")
PYTHON = (".py", ".pyi", ".pyw", ".pyx")


def _place(copy: Path) -> Path:
    return copy.with_name(f"{copy.name}-python")


def start(target: Path, copy: Path) -> Path:
    """The folder, beside a copy, that keeps each Python on the copy's code once it stands first on PYTHONPATH."""
    place = _place(copy)
    place.mkdir(exist_ok=True)
    (place / "sitecustomize.py").write_text(f"target, copy = {os.path.realpath(target)!r}, {str(copy)!r}\nexec({START!r})\n", encoding="utf-8")
    return place


def keep_first(argv: list[str], place: Path) -> list[str]:
    """The command with that folder first also where it sets PYTHONPATH itself."""
    return [OWN_PATH.sub(lambda _: f"PYTHONPATH={place}{os.pathsep}", word) for word in argv]


def refuse_own_code(target: Path, place: Path, shared: Iterable[str]) -> None:
    """Refuse a run in which Python used the target itself, other than what is installed there and the places that Git ignores and that are told."""
    used = place / "used"
    for path in (target / name for name in os.fsdecode(used.read_bytes()).split("\0")[:-1]) if used.exists() else ():
        if not project_copy._installed(target, path) and not any(path.is_relative_to(target / known) for known in shared):
            raise ValueError(f"Python used {path}, the project's own, in place of what the copy has. Either the command leads there, so name files from "
                             "the top folder, where it starts, or an editable install does, to a folder that one version lacks.")


def doubt(note: str, copies: Iterable[Path], differing: Callable[[], Iterable[str]]) -> str:
    """The note on what ran in these copies, and a doubt where files of Python differ but no Python told whose code it ran, as after `env -i`."""
    if any((_place(copy) / "used").exists() for copy in copies) or not any(name.endswith(PYTHON) for name in differing()):
        return note
    return f"{note} No Python of this command told whose code it ran, so each copy may have run the project's own.".lstrip()
