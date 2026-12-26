"""Shows one program: one.py TREE js|py gives extends adds hangs site"""
import sys, tempfile, shutil
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]).resolve(); lang, row = sys.argv[2], sys.argv[3:8]
argv, sys.argv = sys.argv, ["make.py", str(root), lang, "more", "0/100000000"]
import io, contextlib
with contextlib.redirect_stdout(io.StringIO()):
    space = {"__name__": "make", "__file__": str(Path(__file__).resolve().parent / "make.py")}; exec(Path(space["__file__"]).read_text(), space)
import more
import ast
source = Path(space["__file__"]).read_text()
first = {}  # both tables of ways to hang up
tables = {}
for node in ast.parse(source).body:
    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("HANGS", "PY_HANGS"): tables[node.targets[0].id] = eval(compile(ast.Expression(node.value), "x", "eval"))
space["HANGS"].update(tables["HANGS"]); space["PY_HANGS"].update(tables["PY_HANGS"])
files, right = (space["script"] if lang == "js" else space["python"])(*row)
from forge.adopt import adopt_ways, way_hung
place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent))
for file, text in files.items(): (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text, encoding="utf-8")
seen = []
old = way_hung.Hangers._hang
def hang(self, part, near, at, paths, sure=True, given=None, **more):
    text = self.sources.read(near).bare
    seen.append((near, text[at:at + 40].split("\n")[0], paths, "sure" if sure else "unsure", part and (part.file, part.router, part.start, part.end if part.end < 10**9 else "end", part.sure, part.place), "names " + (text[given:given + 24].split("\n")[0] if given is not None else "-")))
    return old(self, part, near, at, paths, sure, given, **more)
way_hung.Hangers._hang = hang
_, ways, gaps = adopt_ways.find(place); shutil.rmtree(place)
for file, text in files.items():
    if not file.endswith((".json", ".toml")): print("---", file); print(text.rstrip())
print("=> right", right); [print("  ", way.name, "UNSURE" if way.unsure else "certain") for way in ways]; [print("   gap:", gap[:200]) for gap in gaps]; [print("   hangs", one) for one in seen]
