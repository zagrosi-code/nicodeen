"""pytest plugin: keep a copy of every small project that a test leaves behind."""
import hashlib, os, shutil
from pathlib import Path
SEEDS = Path(os.environ["SEEDS"]); LIMIT = 40
def keep(root):
    files = []
    try:
        for path in sorted(root.rglob("*")):
            if ".git" in path.parts or path.is_symlink() or not path.is_file(): continue
            files.append(path)
            if len(files) > LIMIT or path.stat().st_size > 20_000: return
        sums = hashlib.sha256()
        for path in files: sums.update(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
        to = SEEDS / sums.hexdigest()[:16]
        if files and not to.exists():
            for path in files: (to / path.relative_to(root)).parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(path, to / path.relative_to(root))
    except OSError: pass
def pytest_runtest_teardown(item, nextitem):
    place = getattr(item, "funcargs", {}).get("tmp_path")
    if place is None or not place.is_dir(): return
    parts = [one for one in place.iterdir()]
    if any(one.is_file() for one in parts) or len(parts) > 60 or any(one.name in ("src", "app", "shop") for one in parts): keep(place)
    for one in parts[:60]:
        if one.is_dir() and one.name != ".git": keep(one)
