"""Small repositories with a plan of several sections, for the tests of building with several agents at once."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
import shlex
import sys
from typing import NamedTuple

from attestation_support import PLAN, commit, git, new_repository, run
from forge_test_helpers import declare_test_command
from test_compact_plan import SECTION

CHECK = "check.py"  # The sample project's test runner.
RUNNER = """import pathlib, sys
missing = [name for name in sys.argv[1:] if not pathlib.Path(name).is_file()]
print("missing:", *missing) if missing else print(len(sys.argv) - 1, "passed")
sys.exit(bool(missing))
"""


class Part(NamedTuple):
    """A section of the sample plan: the files it owns, the sections it needs, and words of its own."""
    owns: tuple[str, ...]
    after: tuple[str, ...] = ()
    text: str = ""


def there(*files: str) -> list[str]:
    """A check that passes once these files exist."""
    return [sys.executable, CHECK, *files]


def write_files(root: Path, files: Mapping[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def write_sections(unit: Path, parts: Mapping[str, Part], check=there) -> None:
    """Turn the compact plan of one section into a plan of these sections. `check` gives each one its command."""
    index, first = unit / "sections/index.md", unit / "sections" / f"{SECTION}.md"
    text = first.read_text(encoding="utf-8")
    first.unlink()
    marker, rest = index.read_text(encoding="utf-8").split("END_FORGE_META -->\n", 1)
    (unit / "codex-plan.md").write_text(marker + "END_FORGE_META -->\n" + text, encoding="utf-8")
    table = "".join(f"| {name} | {', '.join(part.after) or 'none'} |\n" for name, part in parts.items())
    index.write_text(rest.replace(f"{SECTION}\nEND_MANIFEST", "".join(f"{name}\n" for name in parts) + "END_MANIFEST")
                     + f"\n| Section | Depends on |\n| --- | --- |\n{table}", encoding="utf-8")
    for name, part in parts.items():
        body = text.replace(SECTION, name).replace("src/labels.py\ntests/test_labels.py\n```", "\n".join(part.owns) + "\n```")
        body = body.replace("Run `uv run pytest tests/test_labels.py`.", f"\n\nTest command: `{shlex.join(check(*part.owns))}`")
        body = body.replace("src/labels.py", part.owns[0]).replace("tests/test_labels.py", part.owns[-1])
        (unit / "sections" / f"{name}.md").write_text(body + part.text, encoding="utf-8")
    declare_test_command(unit, *check(*dict.fromkeys(path for part in parts.values() for path in part.owns)))


def plan_repo(tmp_path: Path, parts: Mapping[str, Part], *, files: Mapping[str, str] | None = None, ignore: str = "") -> Path:
    """A repository with an admitted plan of these sections, and these files committed before it."""
    repo = new_repository(tmp_path / "repo", ignore=ignore)
    write_files(repo, {CHECK: RUNNER, **(files or {})})
    write_sections(repo / PLAN, parts)
    commit(repo, "plan several sections")
    return repo


def parallel(runtime, repo: Path, action: str, *args: str, code: int = 0) -> dict:
    """What a `parallel` command says about the plan of a repository."""
    got, payload = run(runtime, "parallel", action, "--planning-dir", str(repo / PLAN), "--target-dir", str(repo), *args)
    assert got == code, str(payload)[:3000]
    return payload


def commit_files(repo: Path, files: Iterable[Mapping[str, str]]) -> None:
    """One commit for each of these sets of files: a history to learn from."""
    for number, changed in enumerate(files):
        write_files(repo, changed)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", f"change {number}")
