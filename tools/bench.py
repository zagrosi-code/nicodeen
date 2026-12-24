"""What single steps cost on this machine: starting Python and Git, saving a file, making a repository."""
import os, shutil, statistics, subprocess, sys, tempfile, time
from pathlib import Path
root = Path(__file__).resolve().parents[1]
def cost(name, work, times=15):
    spent = []
    for number in range(times + 1):
        begun = time.perf_counter(); work(number); spent.append(time.perf_counter() - begun)
    print(f"{name:58} median {1000 * statistics.median(spent[1:]):8.1f} ms   least {1000 * min(spent[1:]):8.1f}", flush=True)
run = lambda *command, **options: subprocess.run(command, capture_output=True, check=options.pop("check", True), **options)
print("temp", tempfile.gettempdir(), "cpus", os.cpu_count(), "git", shutil.which("git"), run("git", "--version").stdout.decode().strip())
cost("python -c pass", lambda n: run(sys.executable, "-c", "pass"))
cost("python -I -S -c pass", lambda n: run(sys.executable, "-I", "-S", "-c", "pass"))
cost("zagrosi_skills.py status", lambda n: run(sys.executable, root / "scripts/zagrosi_skills.py", "status", "--path", tempfile.gettempdir(), check=False))
cost("zagrosi_skills.py --help", lambda n: run(sys.executable, root / "scripts/zagrosi_skills.py", "--help"))
gits = {"git on PATH": shutil.which("git")}
if os.name == "nt":
    for name in ("cmd", "bin", "mingw64/bin", "ucrt64/bin", "clangarm64/bin"):
        found = Path("C:/Program Files/Git", name, "git.exe")
        if found.exists(): gits[name] = str(found)
for name, git in gits.items():
    cost(f"git rev-parse HEAD ({name})", lambda n: run(git, "rev-parse", "HEAD", cwd=root))
places = {"temp": Path(tempfile.gettempdir())}
if os.name == "nt":
    for drive in "DEFG":
        if Path(f"{drive}:/").exists(): places[f"{drive}:"] = Path(f"{drive}:/")
for name, place in places.items():
    folder = Path(tempfile.mkdtemp(dir=place))
    def save(n, sync):
        for part in range(20):
            with open(folder / f"{n}-{part}-{sync}", "wb") as handle:
                handle.write(b"x" * 2000)
                if sync: handle.flush(); os.fsync(handle.fileno())
    cost(f"20 files written in {name}", lambda n: save(n, False))
    cost(f"20 files written and synced in {name}", lambda n: save(n, True))
    git = list(gits.values())[-1]
    quiet = ["-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "core.fsync=none"]
    empty = folder / "empty"; empty.mkdir()
    cost(f"git init in {name}", lambda n: run(git, "init", "-q", str(folder / f"i{n}")))
    cost(f"git init without templates in {name}", lambda n: run(git, "init", "-q", f"--template={empty}", str(folder / f"j{n}")))
    def commit(n, prefix, extra):
        repo = folder / f"{prefix}{n}"; (repo / "a").write_text(f"{n}")
        run(git, *extra, "add", "a", cwd=repo)
        run(git, *extra, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "a", cwd=repo)
    cost(f"git add and commit in {name}", lambda n: commit(n, "i", []))
    cost(f"the same without maintenance and sync in {name}", lambda n: commit(n, "j", quiet))
    cost(f"copy a small repository in {name}", lambda n: shutil.copytree(folder / "j1", folder / f"k{n}"))
    shutil.rmtree(folder, ignore_errors=True)
