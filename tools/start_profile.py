"""start_profile.py CHECKOUT [CHECKOUT ...]: where the start of a nicodeen command goes on this machine.

Whole commands and hooks by the clock, then the loader's own steps, then the profiler's view of one command."""
import builtins, cProfile, hashlib, importlib.util, io, json, os, platform, pstats, shutil, statistics, stat, subprocess, sys, tempfile, time
from pathlib import Path

ROOTS = [Path(root).resolve() for root in sys.argv[1:]]
TIMES = int(os.environ.get("TIMES", "11"))


def spend(work, times=TIMES):
    rows = []
    for _ in range(times + 1):
        begun = time.perf_counter(); work(); rows.append(1000 * (time.perf_counter() - begun))
    return rows[1:]


def show(name, *columns):
    print(f"  {name:52}" + "".join(f"{statistics.median(rows):9.1f} {min(rows):8.1f}" if rows else " " * 18 for rows in columns), flush=True)


def run(command, data=b"", **options):
    done = subprocess.run([str(part) for part in command], input=data, capture_output=True, **options)
    return done


def project():
    folder = Path(tempfile.mkdtemp(prefix="start-"))
    git = lambda *args: subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)
    git("init", "-q"); git("config", "user.name", "a"); git("config", "user.email", "a@example.test"); git("config", "commit.gpgsign", "false")
    (folder / "app.py").write_text("print('hi')\n"); (folder / "AGENTS.md").write_text("# Rules\n\n- Use tabs.\n")
    git("add", "."); git("commit", "-qm", "first")
    return folder


def hooks(folder):
    base = {"session_id": "s1", "transcript_path": str(folder / "t.jsonl"), "cwd": str(folder), "permission_mode": "default"}
    bash = {**base, "tool_name": "Bash", "tool_input": {"command": "ls -la"}, "tool_use_id": "t1"}
    edit = {**base, "tool_name": "Edit", "tool_input": {"file_path": str(folder / "app.py"), "old_string": "hi", "new_string": "ho"}, "tool_use_id": "t2"}
    read = {**base, "tool_name": "Read", "tool_input": {"file_path": str(folder / "app.py")}, "tool_response": {"file": {"filePath": str(folder / "app.py")}}}
    return {
        "guard, Bash": ("guard", {**bash, "hook_event_name": "PreToolUse"}),
        "guard, Edit": ("guard", {**edit, "hook_event_name": "PreToolUse"}),
        "brief, Read": ("brief", {**read, "hook_event_name": "PostToolUse"}),
        "undo, prompt": ("undo", {**base, "hook_event_name": "UserPromptSubmit", "prompt": "go on"}),
        "undo-command, ls -la": ("undo-command", {**bash, "hook_event_name": "PreToolUse"}),
        "undo-command, rm -rf build": ("undo-command", {**bash, "tool_input": {"command": "rm -rf build"}, "hook_event_name": "PreToolUse"}),
        "check-start, prompt": ("check-start", {**base, "hook_event_name": "UserPromptSubmit", "prompt": "go on"}),
        "check, stop, no check": ("check", {**base, "hook_event_name": "Stop", "stop_hook_active": False}),
        "check, stop, as installed": ("check", {**base, "hook_event_name": "Stop", "stop_hook_active": False}, "--check", "exit 0"),
        "scope, prompt, without a run": ("scope", {**base, "hook_event_name": "UserPromptSubmit", "prompt": "go on"}),
        "permission": ("permission", {**bash, "hook_event_name": "PermissionRequest"}),
    }


def whole(folder):
    print("whole commands, ms: median and least for each checkout in turn")
    show("python -c pass", spend(lambda: run([sys.executable, "-c", "pass"])))
    show("python -I -c pass", spend(lambda: run([sys.executable, "-I", "-c", "pass"])))
    show("the entry file's own imports", spend(lambda: run([sys.executable, "-c", "import builtins,hashlib,importlib.abc,importlib.util,os,json,keyword,re,shutil,signal,stat,sys;from pathlib import Path,PurePosixPath;from types import MappingProxyType"])))
    def commands(root):
        script = root / "scripts/zagrosi_skills.py"
        yield "--help", [sys.executable, script, "--help"], b""
        yield "status", [sys.executable, script, "status", "--path", folder], b""
        for name, (hook, event, *more) in hooks(folder).items():
            yield "hook " + name, [sys.executable, "-I", "-c", LAUNCH[root], script, "hooks", "run", hook, "--host", "claude", "--target-dir", folder, *more], json.dumps(event).encode()
    for rows in zip(*(list(commands(root)) for root in ROOTS)):
        codes = [run(command, data, cwd=folder) for _, command, data in rows]
        note = "" if all(done.returncode in (0, 1) and b"failed" not in done.stderr for done in codes) else "  !! " + str([(done.returncode, done.stderr[-200:]) for done in codes])
        show(rows[0][0], *(spend(lambda: run(command, data, cwd=folder)) for _, command, data in rows))
        if note: print(note)


def launcher(root):
    text = (root / "scripts/forge/hooks/hook_launcher.py").read_text(encoding="utf-8")
    code = ("import json,sys,importlib;sys.path.insert(0,%r);import zagrosi_skills as z;p=z.load_runtime();"
            "print(json.dumps(importlib.import_module(p.MODULE_NAMES['forge/hooks/hook_launcher.py']).LAUNCHER))") % str(root / "scripts")
    done = run([sys.executable, "-c", code]); assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def entry(root):
    spec = importlib.util.spec_from_file_location("zagrosi_skills_probe", root / "scripts/zagrosi_skills.py")
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def loader(root):
    """The steps of one load, each alone, over the files that the manifest names."""
    module = entry(root)
    files = [root / "scripts" / name for name in module.RUNTIME_MANIFEST]
    print(f"\nthe loader of {root.name}: {len(files)} files, {sum(file.stat().st_size for file in files) // 1024} KiB")
    number = iter(range(10 ** 6))
    def load():
        name = f"probe_{next(number)}"
        module.bootstrap(module.RUNTIME_MANIFEST, root / "scripts/zagrosi_skills.py", name)
        sys.meta_path[:] = [finder for finder in sys.meta_path if type(finder).__name__ != "BoundModules"]
        sys.modules.pop(name, None)
    show("bootstrap, whole", spend(load))
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    def reading(amount):
        def work():
            for file in files:
                with os.fdopen(os.open(file, flags), "rb") as source: source.read(amount(source))
        return work
    show("open and close each file", spend(lambda: [os.close(os.open(file, flags)) for file in files]))
    show("lstat of each file", spend(lambda: [os.lstat(file) for file in files]))
    show("read each, asking for 16 MiB + 1", spend(reading(lambda source: 16 * 1024 * 1024 + 1)))
    show("read each, asking for 1 MiB + 1", spend(reading(lambda source: 1024 * 1024 + 1)))
    show("read each, asking for its size + 1", spend(reading(lambda source: os.fstat(source.fileno()).st_size + 1)))
    held = [file.read_bytes() for file in files]
    show("SHA-256 of each", spend(lambda: [hashlib.sha256(data).hexdigest() for data in held]))
    show("compile of all", spend(lambda: [compile(data, "x", "exec", dont_inherit=True) for data in held], 2))


def pipes():
    print("\nreading 1 KiB of a pipe's input, ms, by how much is asked for")
    for size in (64 * 1024, 4 * 1024 * 1024 + 1, 32 * 1024 * 1024 + 1):
        code = f"import sys,time;b=time.perf_counter();sys.stdin.buffer.read({size});print(1000*(time.perf_counter()-b))"
        rows = [float(run([sys.executable, "-c", code], b"x" * 1024).stdout) for _ in range(9)]
        show(f"{size:,} bytes", rows)


PROFILE = """
import cProfile, io, pstats, sys, time, builtins
begun = time.perf_counter()
script, sys.argv = sys.argv[1], sys.argv[1:]
import importlib.util
sys.path.insert(0, __import__('os').path.dirname(script))
spent = [0.0, 0]
real = builtins.compile
def compiled(*args, **options):
    start = time.perf_counter()
    try: return real(*args, **options)
    finally: spent[0] += time.perf_counter() - start; spent[1] += 1
profile = cProfile.Profile() if PROFILED else None
builtins.compile = compiled
out, sys.stdout = sys.stdout, io.StringIO()
if profile: profile.enable()
import zagrosi_skills
imported = time.perf_counter()
zagrosi_skills.load_runtime()
loaded = time.perf_counter()
try: zagrosi_skills.main(sys.argv[1:])
except SystemExit: pass
ended = time.perf_counter()
if profile: profile.disable()
sys.stdout = out
print(f"    entry file {1000*(imported-begun):7.1f} ms, loader {1000*(loaded-imported):7.1f}, command {1000*(ended-loaded):7.1f}, of all that compile {1000*spent[0]:7.1f} for {spent[1]} sources; {len(sys.modules)} modules loaded")
if profile:
    text = io.StringIO(); pstats.Stats(profile, stream=text).sort_stats("tottime").print_stats(22)
    print("\\n".join("    " + line[:150] for line in text.getvalue().splitlines()[6:] if line.strip()))
"""


def inside(root, folder):
    script = root / "scripts/zagrosi_skills.py"
    print(f"\ninside one process, {root.name}")
    for name, args, event in (("--help", ["--help"], None), ("status", ["status", "--path", folder], None),
                              *((f"hook {name}", ["hooks", "run", hook, "--host", "claude", "--target-dir", folder], event) for name, (hook, event) in hooks(folder).items())):
        for profiled in (False, *([True] if name in ("--help", "hook guard, Bash") else [])):
            done = run([sys.executable, "-c", f"PROFILED={profiled}\n" + PROFILE, script, *args], json.dumps(event).encode() if event else b"", cwd=folder)
            print(f"  {name}{' under the profiler' if profiled else ''}"); print(done.stdout.decode("utf-8", "replace").rstrip()); 
            if done.returncode: print(done.stderr.decode("utf-8", "replace")[-600:])


print(platform.platform(), "Python", platform.python_version(), "processors", os.cpu_count(), "temp", tempfile.gettempdir())
LAUNCH = {root: launcher(root) for root in ROOTS}
FOLDER = project()
whole(FOLDER)
for root in ROOTS: loader(root)
shutil.rmtree(FOLDER, ignore_errors=True)
