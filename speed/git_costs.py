"""git_costs.py: what Git and files cost on this machine, by setting. Medians of several turns, in ms."""
import os, shutil, statistics, subprocess, sys, tempfile, time
from pathlib import Path
TIMES = 15
def run(argv, cwd, env=None): 
    done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True)
    assert done.returncode == 0, (argv, done.stderr)
def spend(work):
    rows = []
    for turn in range(TIMES + 1):
        b = time.perf_counter(); work(turn); rows.append(1000 * (time.perf_counter() - b))
    return statistics.median(rows[1:])
print(sys.platform, "git at", shutil.which("git"), subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.strip(), "| exec path", subprocess.run(["git", "--exec-path"], capture_output=True, text=True).stdout.strip(), "| temp", tempfile.gettempdir())
print("TEMP", os.environ.get("TEMP"), "RUNNER_TEMP", os.environ.get("RUNNER_TEMP"), "workspace", os.environ.get("GITHUB_WORKSPACE"), "processors", os.cpu_count())
subprocess.run(["git", "config", "--list", "--show-origin", "--system"])
places = {"temp": tempfile.gettempdir()}
if os.environ.get("RUNNER_TEMP"): places["runner temp"] = os.environ["RUNNER_TEMP"]
gits = {"git on PATH": "git"}
if os.name == "nt":
    core = Path(subprocess.run(["git", "--exec-path"], capture_output=True, text=True).stdout.strip())
    for name in ("ucrt64", "mingw64", "clangarm64"):
        direct = Path(shutil.which("git")).parents[1] / name / "bin/git.exe"
        if direct.exists(): gits[f"{name}/bin/git.exe"] = str(direct)
BASE = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.test", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.test"}
def settings(**pairs):
    env = dict(BASE, GIT_CONFIG_COUNT=str(len(pairs)))
    for n, (key, value) in enumerate(pairs.items()): env[f"GIT_CONFIG_KEY_{n}"] = key.replace("_", "."); env[f"GIT_CONFIG_VALUE_{n}"] = value
    return env
quiet = {"gc_auto": "0", "maintenance_auto": "false"}
KINDS = {"as it is": BASE, "no housekeeping": settings(**quiet), "no fsync": settings(core_fsync="none"), "neither": settings(core_fsync="none", **quiet)}
for place, folder in places.items():
    top = Path(tempfile.mkdtemp(prefix="git-costs-", dir=folder)); empty = top / "empty"; empty.mkdir()
    lean = top / "lean"; (lean / "info").mkdir(parents=True); (lean / "hooks").mkdir(); (lean / "info/exclude").write_text("# nothing\n")
    print(f"\n{place}: {top}")
    print(f"  python -c pass {spend(lambda n: run([sys.executable, '-I', '-S', '-c', 'pass'], top)):8.1f}")
    for name, git in gits.items():
        repo = top / f"r-{name.replace('/', '-').replace(' ', '-')}"; repo.mkdir(); run([git, "init", "-q"], repo, BASE); (repo / "a.txt").write_text("a\n"); run([git, "add", "."], repo, BASE); run([git, "commit", "-qm", "a"], repo, BASE)
        print(f"  {name:24} --version {spend(lambda n: run([git, '--version'], repo)):7.1f}   rev-parse HEAD {spend(lambda n: run([git, 'rev-parse', 'HEAD'], repo)):7.1f}   ls-files {spend(lambda n: run([git, 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], repo)):7.1f}")
        def new(options, env=BASE):
            def work(turn): target = Path(tempfile.mkdtemp(dir=top)); run([git, "init", "-q", *options], target, env)
            return spend(work)
        print(f"  {name:24} init {new([]):7.1f}   with an empty template {new(['--template=' + str(empty)]):7.1f}   with info/exclude and hooks {new(['--template=' + str(lean)]):7.1f}")
        for kind, env in KINDS.items():
            def work(turn):
                (repo / f"f{turn}.txt").write_text(f"{kind} {turn}\n"); run([git, "add", "."], repo, env)
            adding = spend(work)
            def work(turn):
                (repo / "a.txt").write_text(f"{kind} {turn}\n"); run([git, "commit", "-qam", "more"], repo, env)
            print(f"  {name:24} {kind:16} add {adding:7.1f}   commit -a {spend(work):7.1f}")
    def files(turn):
        there = top / f"files{turn}"; there.mkdir()
        for n in range(100): (there / f"{n}.txt").write_text("x" * 500)
        shutil.rmtree(there)
    print(f"  100 files written and removed {spend(files):7.1f}")
    template = top / "ready"; template.mkdir(); run(["git", "init", "-q"], template, BASE); (template / "a.txt").write_text("a\n"); run(["git", "add", "."], template, BASE); run(["git", "commit", "-qm", "a"], template, BASE)
    print(f"  a ready repository copied {spend(lambda n: shutil.copytree(template, top / f'copy{n}')):7.1f}; {sum(1 for _ in template.rglob('*'))} files and folders")
    shutil.rmtree(top, ignore_errors=True)
