"""Break the generated class programs at random: no exception may come out. break_members.py TREE SECONDS SEED"""
import collections, io, contextlib, itertools, random, re, shutil, sys, tempfile, time, traceback
from pathlib import Path
sys.dont_write_bytecode = True
tree, seconds, seed = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]); here = Path(__file__).resolve().parent
spaces = []
for lang in ("js", "py"):
    sys.argv = ["make.py", tree, lang, "more", "0/100000000"]; space = {"__name__": "make", "__file__": str(here / "make.py")}
    with contextlib.redirect_stdout(io.StringIO()): exec((here / "make.py").read_text(), space)
    spaces.append(space)
from forge.adopt import adopt_ways
rng, end = random.Random(seed), time.time() + seconds; faults = collections.Counter(); shown = {}; count = slow = 0
place = Path(tempfile.mkdtemp(dir=here))
def broken(text):
    for _ in range(rng.randint(1, 3)):
        kind, at = rng.randrange(7), rng.randrange(len(text) + 1)
        if kind == 0: text = text[:at]
        elif kind == 1: text = text[at:]
        elif kind in (2, 3):
            if places := [m.start() for m in re.finditer(r"[(){}\[\];.=]", text)]: one = rng.choice(places); text = text[:one] + text[one + 1:]
        elif kind == 4: text = text[:at] + rng.choice(["(", ")", "{", "}", "[", "]", "'", '"', "`", "/*", "//", "#", "class ", "extends ", "this.", "self.", ".app", "=", "=>", "?.", "!", "\0", "\r\n", "é", "@x\n", "get ", "static ", "new "]) + text[at:]
        elif kind == 5: other = rng.randrange(len(text) + 1); a, b = sorted((at, other)); text = text[:a] + text[b:b + 40] + text[a:]
        else: text = "\n".join(rng.sample(text.split("\n"), len(text.split("\n"))))
    return text
while time.time() < end:
    space = rng.choice(spaces); axes = space["axes"]; row = tuple(rng.choice(list(axis)) for axis in axes)
    try: files, _ = space["made"](*row)
    except KeyError: continue
    base = place / "shop"; shutil.rmtree(base, ignore_errors=True); hit = rng.choice([name for name in files if not name.endswith((".toml",))])
    for file, text in files.items(): (base / file).parent.mkdir(parents=True, exist_ok=True); (base / file).write_text(broken(text) if file == hit and text else text, encoding="utf-8")
    began = time.time(); count += 1
    try: adopt_ways.find(base)
    except Exception as problem:
        last = traceback.extract_tb(problem.__traceback__)[-1]; key = (type(problem).__name__, Path(last.filename).name, last.lineno); faults[key] += 1; shown.setdefault(key, (row, hit, (base / hit).read_text(encoding="utf-8", errors="replace")[:600], str(problem)[:200]))
    slow += time.time() - began > 5
shutil.rmtree(place, ignore_errors=True)
print(count, "broken programs,", sum(faults.values()), "crashes,", slow, "over 5 s"); [print(key, number, shown[key]) for key, number in faults.items()]
