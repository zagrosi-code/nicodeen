"""run.py TREE [PART …] [-v N] [-w WORKERS] [-o NAME]: what the survey of one tree says about each program of `forms.py` and `pyforms.py`, against what answers when the program runs."""
import collections, concurrent.futures as futures, hashlib, json, os, subprocess, sys, time, traceback
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
args = sys.argv[1:]
def option(name, default):
    if name not in args: return default
    at = args.index(name); value = args[at + 1]; del args[at:at + 2]; return value
SHOWN, WORKERS, OUT = int(option("-v", 0)), int(option("-w", 6)), option("-o", "")
root, only = Path(args[0]).resolve(), args[1:]
WORK = HERE / "work"

def folder_of(files):
    sha = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:20]
    folder = WORK / sha[:2] / sha
    if not (folder / ".done").exists():
        for name, text in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True); (folder / name).write_text(text)
        (folder / ".done").write_text("")
    return folder

def truth(folder):
    kept = folder / ".truth.json"
    if kept.exists(): return json.loads(kept.read_text())
    python = (folder / "main.py").exists()
    command = [sys.executable, "-B", "main.py"] if python else ["node", "--no-warnings", "--experimental-transform-types", "--import", str(HERE / "mock/hooks.mjs"), "src/main.ts"]
    env = {**os.environ, **({"PYTHONPATH": f"{HERE / 'py'}:{folder}", "PYTHONDONTWRITEBYTECODE": "1"} if python else {})}
    done = subprocess.run(command, cwd=folder, capture_output=True, text=True, env=env, timeout=60)
    lines = [line for line in done.stdout.splitlines() if line.startswith('{"right"')]
    told = json.loads(lines[-1]) if lines and not done.returncode else {"failed": (done.stderr.strip() or "no answer")[-400:]}
    kept.write_text(json.dumps(told))
    return told

def begin():
    global adopt_ways
    sys.path[:0] = [str(root / "scripts")]
    import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
    from forge.adopt import adopt_ways as found
    adopt_ways = found

def survey(folder):
    try:
        _, ways, gaps = adopt_ways.find(Path(folder))
        return [(way.name.split(" in ")[0], way.unsure) for way in ways if way.kind == "route"], gaps
    except BaseException:
        return None, [traceback.format_exc()[-600:]]

def state(told, routes):
    if routes is None: return "CRASH", []
    right = {one.split(" ", 1)[1] for one in told["right"]}
    said = [(name.split(" ", 1)[-1], unsure) for name, unsure in routes]
    bad = sorted({one for one, unsure in said if not unsure and one not in right and "${" not in one})
    if bad: return ("WRONG" if any(one != "/" + one.strip("/").split("/")[-1] or any(two.endswith(one) for two in right) for one in bad) else "certain, but never started"), bad
    lost = sorted(one for one in right if one not in {name for name, _ in said})
    if lost: return "marked, address not right" if all(any(unsure and name.endswith("/" + one.split("/")[-1]) for name, unsure in said) for one in lost) else "NOT LISTED", lost
    return ("marked" if any(unsure and one in right for one, unsure in said) else "right"), []

if __name__ == "__main__":
    import forms
    parts = {one.__name__: one for one in (forms.two, forms.handed, forms.beside, forms.whose)}
    try:
        import pyforms; parts |= {one.__name__: one for one in pyforms.PARTS}
    except ImportError: pass
    begun = time.time()
    programs = [(name, folder_of(files), files) for part, make in parts.items() if not only or any(one.split("/")[0] == part for one in only) for name, files in make() if not only or any(name.startswith(one) for one in only)]
    with futures.ThreadPoolExecutor(8) as pool: told = list(pool.map(truth, [one[1] for one in programs]))
    print(f"{len(programs)} programs, truth after {time.time() - begun:.0f} s")
    with futures.ProcessPoolExecutor(WORKERS, initializer=begin) as pool: found = list(pool.map(survey, [str(one[1]) for one in programs], chunksize=20))
    counts, examples, saved = collections.defaultdict(collections.Counter), collections.defaultdict(list), {}
    for (name, folder, files), true, (routes, gaps) in zip(programs, told, found):
        said, why = ("program fails", [true["failed"][-160:]]) if "failed" in true else state(true, routes)
        part = name.split("/")[0]
        counts[part][said] += 1; examples[part, said].append((name, why, true, routes, gaps, folder)); saved[name] = [said, why]
    for part, count in counts.items(): print(part, dict(count.most_common()))
    if OUT: (HERE / f"{OUT}.json").write_text(json.dumps(saved, indent=0))
    for (part, said), rows in examples.items():
        if said in ("WRONG", "CRASH", "certain, but never started", "program fails", "NOT LISTED") and SHOWN:
            print(f"\n== {part}: {said}, {len(rows)}")
            for name, why, true, routes, gaps, folder in rows[:: max(1, len(rows) // SHOWN)][:SHOWN]:
                print("  ", name, "|", why, "| true:", true.get("right"), "| said:", [f"{one}{' ?' if unsure else ''}" for one, unsure in routes or []], gaps[-1][-200:] if routes is None else "", folder)
    print(f"{time.time() - begun:.0f} s")
