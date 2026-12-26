"""Cut every small project's files off after each word and sign, as an editor leaves them: nothing may be raised. cut.py TREE PART PARTS SECONDS [only-suffix]"""
import collections, gzip, json, re, shutil, signal, sys, tempfile, time, traceback
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
from forge.security import security_scan
here = Path(__file__).resolve().parent; part, parts, end = int(sys.argv[2]), int(sys.argv[3]), time.monotonic() + float(sys.argv[4]); only = sys.argv[5] if len(sys.argv) > 5 else ""
CODE = (".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".go", ".rs", ".vue", ".svelte", ".rb", ".php", ".java", ".kt", ".ex", ".cs", ".dart", ".sql", ".prisma", ".toml", ".json", ".yaml", ".yml")
def late(*_): raise TimeoutError("no answer within 25 s")
signal.signal(signal.SIGALRM, late)
seen, work = set(), []
projects = {}
for seed in sorted((here / "seeds").iterdir()):
    files = projects[seed.name] = {}
    for path in seed.rglob("*"):
        if path.is_file():
            try: files[path.relative_to(seed).as_posix()] = path.read_text(encoding="utf-8")
            except UnicodeDecodeError: pass
if (packed := here / "programs.json.gz").is_file(): projects |= {name: {file: text for file, text in files.items() if not file.startswith("=")} for name, files in json.loads(gzip.decompress(packed.read_bytes())).items()}
for seed, files in projects.items():
    for name, text in sorted(files.items()):
        if Path(name).suffix not in CODE or len(text) > 6000 or only and not name.endswith(only): continue
        for token in re.finditer(r"\w+|[^\w\s]", text):
            at = token.end(); near = (Path(name).suffix, re.sub(r"\w+", lambda m: m[0] if len(m[0]) > 1 else "a", re.sub(r"\s+", " ", text[max(0, at - 45):at])))
            if near not in seen: seen.add(near); work.append((seed, files, name, at))
mine = work[part::parts]; print(len(work), "places,", len(mine), "of them here", flush=True)
faults, shown, count, began = collections.Counter(), {}, 0, time.monotonic()
place = Path(tempfile.mkdtemp(dir=here))
for seed, files, name, at in mine:
    if time.monotonic() > end: break
    base = place / "shop"; shutil.rmtree(base, ignore_errors=True)
    for file, text in files.items(): (base / file).parent.mkdir(parents=True, exist_ok=True); (base / file).write_text(text[:at] if file == name else text, encoding="utf-8", newline="")
    for what, call in (("survey", adopt_ways.find), ("scan", security_scan.scan)):
        count += 1
        try: signal.alarm(25); call(base)
        except SystemExit: pass
        except BaseException as problem:
            if isinstance(problem, KeyboardInterrupt): raise
            last = traceback.extract_tb(problem.__traceback__)[-1]; key = (what, type(problem).__name__, Path(last.filename).name, last.lineno); faults[key] += 1
            shown.setdefault(key, (seed, name, at, files[name][max(0, at - 160):at]))
        finally: signal.alarm(0)
shutil.rmtree(place, ignore_errors=True)
print(count, "calls,", round(time.monotonic() - began), "s,", sum(faults.values()), "crashes")
for key, number in faults.most_common(): print(key, number, shown[key])
