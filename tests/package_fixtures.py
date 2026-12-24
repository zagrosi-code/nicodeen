"""Small projects that npm, pnpm, yarn, bun, uv and Poetry locked themselves, and answers that the registries gave."""

from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures/packages"


def files_of(tool: str) -> dict[str, str]:
    """The files of one project; it is kept as one text, so that no tool takes them for manifests of this repository."""
    files = {}
    for part in (FIXTURES / f"{tool}.project").read_text(encoding="utf-8").split("==== ")[1:]:
        name, _, text = part.partition("\n")
        files[name] = text
    return files
