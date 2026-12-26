"""Brackets without a partner, files that begin with one, and modules of one name. open.py TREE"""
import shutil, sys, tempfile, time, traceback
from pathlib import Path
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]; sys.dont_write_bytecode = True
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
from forge.security import security_scan
PYP = '[project]\nname = "shop"\ndependencies = ["starlette", "fastapi", "flask", "sqladmin"]\n'
GO = "module shop\nrequire github.com/go-chi/chi/v5 v5.2.0\n"
CARGO = '[package]\nname = "shop"\nversion = "0.1.0"\n[dependencies]\naxum = "0.8"\n'
HAPI = '{"dependencies":{"@hapi/hapi":"21","fastify":"5","express":"5"}}'
CASES = {
    "route object without its end": {"package.json": HAPI, "server.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server();\nserver.route({ method: 'GET', path: '/orders', handler: list );\nserver.route([{ method: 'GET', path: '/a', handler: list }, { method: 'GET', path: '/b', handler: list ]);\n"},
    "fastify route without its end": {"package.json": HAPI, "server.js": "const app = require('fastify')();\napp.route({ method: 'GET', url: '/orders', handler: list );\napp.listen(3000);\n"},
    "list of routes without its end": {"pyproject.toml": PYP, "main.py": "from starlette.applications import Starlette\nfrom starlette.routing import Route\napp = Starlette(routes=[Route('/a', one))\n"},
    "go parameters without their end": {"go.mod": GO, "main.go": 'package main\nimport "github.com/go-chi/chi/v5"\nfunc routes(r chi.Router {\n\tr.Get("/a", one)\n}\nfunc main() {\n\tr := chi.NewRouter()\n\troutes(r)\n}\n'},
    "go method without the end of what it takes": {"go.mod": GO, "main.go": 'package main\nimport "github.com/go-chi/chi/v5"\ntype H struct{}\nfunc (h *H) Routes(a string {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\treturn r\n}\nfunc main() {\n\tr := chi.NewRouter()\n\tr.Mount("/x", H{}.Routes("a"))\n}\n'},
    "go, a bracket that nothing opens": {"go.mod": GO, "main.go": 'package main\nimport "github.com/go-chi/chi/v5"\nfunc routes\n) chi.Router {\n\tr := chi.NewRouter()\n\tr.Get("/a", one)\n\treturn r\n}\nfunc main() {\n\tr := chi.NewRouter()\n\tr.Mount("/x", routes())\n}\n'},
    "python that begins with a closing bracket": {"pyproject.toml": PYP, "main.py": ") ; from fastapi import FastAPI ; app = FastAPI()", "b.py": ")app = FastAPI()\n)@app.get('/a')\n)def one(): ...\n"},
    "python, one line in brackets": {"pyproject.toml": PYP, "main.py": "from fastapi import FastAPI\nfrom shop import app\n@app.get('/a')\ndef one(): ...\n", "shop.py": "]app = FastAPI()"},
    "rust, a module and its function of one name": {"Cargo.toml": CARGO, "src/main.rs": "mod routes;\nuse routes::routes;\nuse axum::Router;\n#[tokio::main]\nasync fn main() { let app = Router::new().nest(\"/api\", routes()); axum::serve(l, app).await; }\n", "src/routes.rs": "use axum::{routing::get, Router};\npub fn routes() -> Router { Router::new().route(\"/a\", get(one)) }\n"},
    "rust, use of itself": {"Cargo.toml": CARGO, "src/main.rs": "use routes::routes;\nuse axum::Router;\nasync fn main() { let app = Router::new().nest(\"/api\", routes()).merge(routes::routes()); axum::serve(l, app).await; }\n"},
    "rust, self of itself": {"Cargo.toml": CARGO, "src/main.rs": "use self::orders::orders as orders;\nuse axum::{routing::get, Router};\nmod orders { pub use super::orders::orders; }\nasync fn main() { let app = Router::new().nest(\"/api\", orders()).merge(orders::orders()); axum::serve(l, app).await; }\n"},
    "rust, star of itself": {"Cargo.toml": CARGO, "src/main.rs": "use orders::*;\nuse axum::Router;\nmod orders { pub use super::*; }\nasync fn main() { let app = Router::new().merge(orders()).merge(orders::list::orders()); axum::serve(l, app).await; }\n"},
    "rust, two that lead to each other": {"Cargo.toml": CARGO, "src/main.rs": "use a::b as b;\nuse b::a as a;\nuse axum::Router;\nasync fn main() { let app = Router::new().merge(a()).merge(b::c()).merge(a::b::c()); axum::serve(l, app).await; }\n"},
    "one route object alone, without its end": {"package.json": HAPI, "server.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server();\nserver.route(require('./orders'));\nserver.start();\n", "orders.js": "module.exports = { method: 'GET', path: '/orders', handler: list ;\n"},
    "a list of route objects, without the end of one": {"package.json": HAPI, "server.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server();\nserver.route(require('./orders'));\nserver.start();\n", "orders.js": "module.exports = [{ method: 'GET', path: '/orders', handler: list ];\nexport const one = { method: 'GET', path: '/b', handler: list \n"},
    "go, handler with what it takes left open": {"go.mod": GO, "main.go": 'package main\nimport "github.com/go-chi/chi/v5"\nfunc (h *H) Routes(r chi.Router, db string\n\tr.Get("/a", one)\n}\nfunc main() {\n\tr := chi.NewRouter()\n\th := func(r chi.Router {\n\t\tr.Get("/b", one)\n\t}\n\tr.Route("/x", h)\n\tr.Route("/y", func(r chi.Router {\n\t\tr.Get("/c", one)\n\t})\n}\n'},
    "go, results left open": {"go.mod": GO, "main.go": 'package main\nimport "github.com/go-chi/chi/v5"\nfunc Routes(db string) (r chi.Router, err error {\n\tr = chi.NewRouter()\n\tr.Get("/a", one)\n\treturn r, nil\n}\nfunc main() {\n\tr := chi.NewRouter()\n\tx, _ := Routes("a")\n\tr.Mount("/x", x)\n}\n'},
    "rust, a crate and its function of one name": {"Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n', "crates/routes/Cargo.toml": CARGO.replace("shop", "routes"), "crates/routes/src/lib.rs": "use axum::{routing::get, Router};\npub fn routes() -> Router { Router::new().route(\"/a\", get(one)) }\n", "crates/server/Cargo.toml": CARGO.replace("shop", "server") + 'routes = { path = "../routes" }\n', "crates/server/src/main.rs": "use routes::routes;\nuse axum::Router;\n#[tokio::main]\nasync fn main() { let app = Router::new().nest(\"/api\", routes()); axum::serve(l, app).await; }\n"},
    "rust, an outside crate and its function of one name": {"Cargo.toml": CARGO, "src/main.rs": "use health::health;\nuse axum::{routing::get, Router};\n#[tokio::main]\nasync fn main() { let app = Router::new().route(\"/a\", get(one)).merge(health()); axum::serve(l, app).await; }\n"},
    "rust, a macro and its crate": {"Cargo.toml": CARGO, "src/main.rs": "use tower::ServiceExt;\nuse router::router;\nuse axum::{routing::get, Router};\nasync fn main() { let app = router!().route(\"/a\", get(one)).nest(\"/b\", router::build()); axum::serve(l, app).await; }\n"},
}
for name, files in CASES.items():
    if len(sys.argv) > 2 and sys.argv[2] not in name: continue
    place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent))
    for file, text in files.items(): (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text, encoding="utf-8")
    for what, call in (("survey", adopt_ways.find), ("scan", security_scan.scan)):
        began = time.process_time()
        try: found = call(place); print("ok     ", f"{what:6} {name:44}", [(w.name, w.unsure) for w in found[1] if w.kind == "route"] if what == "survey" else "", round(time.process_time() - began, 1), flush=True)
        except Exception as problem:
            first = problem.__cause__ or problem; last = traceback.extract_tb(first.__traceback__)[-1]
            print("CRASH  ", f"{what:6} {name:44}", type(first).__name__, Path(last.filename).name, last.lineno, last.line[:110], flush=True)
    shutil.rmtree(place)
