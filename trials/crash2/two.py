"""The two places not reproduced yet. two.py TREE"""
import itertools, shutil, sys, tempfile, traceback
from pathlib import Path
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]; sys.dont_write_bytecode = True
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
GO = "module shop\nrequire github.com/go-chi/chi/v5 v5.2.0\n"
HEALTH = 'package health\nimport "github.com/go-chi/chi/v5"\ntype Handler struct{ router chi.Router }\nfunc New() *Handler {\n\tr := chi.NewRouter()\n\th := &Handler{router: r}\n\tr.Get("/one", h.one)\n\treturn h\n}\nfunc (h *Handler) Router() chi.Router { return h.router }\n'
MAIN = 'package main\nimport "shop/health"\nimport "github.com/go-chi/chi/v5"\nfunc main() {\n\tr := chi.NewRouter()\n\tr.Mount("/health", health.New().Router())\n\thttp.ListenAndServe(":80", r)\n}\n'
def ask(name, files):
    place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent))
    for file, text in files.items(): (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text, encoding="utf-8")
    try: _, ways, _ = adopt_ways.find(place); said = str([(w.name, w.unsure) for w in ways if w.kind == "route"])
    except Exception as problem:
        first = problem.__cause__ or problem; last = traceback.extract_tb(first.__traceback__)[-1]; said = f"CRASH {type(first).__name__} {Path(last.filename).name} {last.lineno}"
    shutil.rmtree(place); return said
seen = {}
for number, sign in [(n, c) for n, c in enumerate(HEALTH) if c in "(){}[]"]:
    said = ask("", {"go.mod": GO, "main.go": MAIN, "health/health.go": HEALTH[:number] + HEALTH[number + 1:]})
    if said.startswith("CRASH"): seen.setdefault(said, []).append(repr(HEALTH[max(0, number - 25):number] + "~" + HEALTH[number + 1:number + 12]))
SERVER = 'const list = (request) => 1;\nserver.route([\n  { method: "GET", path: "/a", handler: list },\n]);\n'
for number in range(len(SERVER)):
    for end in (number + 1, number + 2, number + 4):
        said = ask("", {"package.json": '{"dependencies":{"@hapi/hapi":"21"}}', "server.js": SERVER[:number] + SERVER[end:]})
        if said.startswith("CRASH"): seen.setdefault(said, []).append(repr(SERVER[max(0, number - 25):number] + "~" + SERVER[end:end + 12]))
for said, where in seen.items(): print(said, len(where), where[:4])
print("crash kinds:", len(seen))
