"""Go literals without a type of their own. go.py TREE"""
import shutil, sys, tempfile, traceback
from pathlib import Path
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]; sys.dont_write_bytecode = True
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
MOD = "module shop\nrequire github.com/go-chi/chi/v5 v5.2.0\n"
HEAD = 'package main\nimport (\n\t"net/http"\n\t"github.com/go-chi/chi/v5"\n)\n'
BODY = {
    "list of servers": 'func main() {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\tall := []http.Server{{Handler: r, Addr: ":80"}}\n\tall[0].ListenAndServe()\n}\n',
    "map of servers": 'func main() {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\tall := map[string]http.Server{"a": {Handler: r}}\n\t_ = all\n}\n',
    "map of handlers": 'func main() {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\tall := map[string]http.Handler{"/a": r}\n\t_ = all\n}\n',
    "nested struct": 'type App struct { S struct { Handler http.Handler } }\nfunc main() {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\tx := App{S: struct{ Handler http.Handler }{Handler: r}}\n\t_ = x\n}\n',
    "lines of a list": 'func main() {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\tall := []struct{ H http.Handler }{\n\t\t{\n\t\t\tH: r,\n\t\t},\n\t}\n\t_ = all\n}\n',
    "block with a label": 'func main() {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\t{\n\t\tloop: r.Get("/b", one)\n\t}\n}\n',
    "generic type": 'func main() {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\tx := Box[http.Handler]{Value: r}\n\t_ = x\n}\n',
    "func literal in a struct": 'func main() {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\tx := Box{Make: func() http.Handler { return r }}\n\t_ = x\n}\n',
}
for name, body in BODY.items():
    place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent)); (place / "go.mod").write_text(MOD); (place / "main.go").write_text(HEAD + body + "func one(w http.ResponseWriter, r *http.Request) {}\n")
    try: _, ways, gaps = adopt_ways.find(place); print("ok     ", f"{name:26}", [(w.name, w.unsure) for w in ways if w.kind == "route"])
    except Exception as problem:
        first = problem.__cause__ or problem; last = traceback.extract_tb(first.__traceback__)[-1]
        print("CRASH  ", f"{name:26}", type(first).__name__, Path(last.filename).name, last.lineno, last.line[:120])
    shutil.rmtree(place)
