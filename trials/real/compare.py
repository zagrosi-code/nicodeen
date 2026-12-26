"""What `adopt survey` and `security-scan` say of real projects in two trees. compare.py OLD NEW FOLDER_OF_PROJECTS"""
import json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
CODE = '''
import json, sys, time; sys.dont_write_bytecode = True
from pathlib import Path
root, project = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(); sys.path.insert(0, str(root / "scripts"))
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
begun = time.process_time()
if sys.argv[3] == "survey":
    from forge.adopt import adopt_ways
    frames, ways, gaps = adopt_ways.find(project)
    print(json.dumps({"rows": [json.dumps([w.kind, w.name, w.file, w.line, bool(w.unsure)]) for w in ways] + ["gap " + repr(one) for one in gaps], "s": round(time.process_time() - begun, 1), "marked": sum(bool(w.unsure) for w in ways)}))
else:
    from forge.security import security_scan
    report, ways = security_scan.scan(project)
    print(json.dumps({"rows": [f"{k} {v!r}" if not isinstance(v, list) else f"{k} {one!r}" for k, v in report.items() for one in (v if isinstance(v, list) else [0])], "s": round(time.process_time() - begun, 1), "marked": 0}))
'''
old, new, folder = sys.argv[1:4]
def ask(one):
    tree, project, what = one
    try: done = subprocess.run([sys.executable, "-I", "-B", "-c", CODE, tree, str(project), what], capture_output=True, text=True, timeout=1300)
    except subprocess.TimeoutExpired: return {"failed": "more than 1300 s"}
    return json.loads(done.stdout) if done.returncode == 0 else {"failed": done.stderr[-900:]}
projects = sorted(one for one in Path(folder).iterdir() if one.is_dir())
bad = 0
with ThreadPoolExecutor(4) as pool:
    asked = {(project, what): [pool.submit(ask, (tree, project, what)) for tree in (old, new)] for project in projects for what in ("survey", "scan")}
    for (project, what), (first, second) in asked.items():
        a, b = first.result(), second.result()
        if "failed" in a or "failed" in b:
            bad += "failed" in b; print(f"{project.name:<30} {what:<7} FAILED old: {a.get('failed', 'fine')} new: {b.get('failed', 'fine')}", flush=True); continue
        gone, came = sorted(set(a["rows"]) - set(b["rows"])), sorted(set(b["rows"]) - set(a["rows"])); bad += bool(gone or came or a["rows"] != b["rows"])
        print(f"{project.name:<30} {what:<7} {'SAME   ' if a['rows'] == b['rows'] else 'DIFFERS'} {len(a['rows'])} -> {len(b['rows'])} rows, marked {a['marked']} -> {b['marked']}, {a['s']} s -> {b['s']} s", flush=True)
        for word, rows in (("gone", gone), ("new", came)):
            for row in rows[:40]: print("     ", word, row[:400], flush=True)
print("all the same" if not bad else f"{bad} to look at"); sys.exit(bool(bad))
