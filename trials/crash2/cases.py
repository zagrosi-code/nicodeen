"""Lines that may leave one of the bare next() searches with nothing. cases.py TREE"""
import shutil, sys, tempfile, traceback
from pathlib import Path
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]; sys.dont_write_bytecode = True
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
from forge.security import security_scan
PYP = '[project]\nname = "shop"\ndependencies = ["starlette", "fastapi", "flask"]\n'
CARGO = '[package]\nname = "shop"\nversion = "0.1.0"\n[dependencies]\nactix-web = "4"\naxum = "0.8"\n'
CASES = {
    "py, two names at the top": {"pyproject.toml": PYP, "main.py": "from starlette.applications import Starlette\nfrom starlette.routing import Route\n\ndef make(): ...\n\napp, routes = make()\nx, routes = [], [Route('/a', one)]\nsite = Starlette(routes=routes)\n"},
    "py, a comma and routes": {"pyproject.toml": PYP, "main.py": "from starlette.applications import Starlette\nfrom starlette.routing import Route\napp, routes = Starlette(), [Route('/a', one)]\n"},
    "py, unclosed": {"pyproject.toml": PYP, "main.py": "from starlette.applications import Starlette\n), routes = [Route('/a', one)]\n"},
    "py, Router([": {"pyproject.toml": PYP, "main.py": "from starlette.routing import Router, Route\napp = Router([Route('/a', one)])\n"},
    "rust, closure at the top": {"Cargo.toml": CARGO, "src/main.rs": "use actix_web::{web, App, HttpServer};\nlet f = |cfg: &mut web::ServiceConfig| cfg.route(\"/a\", web::get().to(one));\n|cfg| cfg.service(web::scope(\"/x\").configure(orders));\nfn orders(cfg: &mut web::ServiceConfig) { cfg.route(\"/o\", web::get().to(one)); }\n"},
    "rust, closure in a call": {"Cargo.toml": CARGO, "src/main.rs": "use actix_web::{web, App, HttpServer};\nfn main() { HttpServer::new(|| App::new().configure(|cfg| { cfg.service(web::scope(\"/x\").configure(orders)); })); }\nfn orders(cfg: &mut web::ServiceConfig) { cfg.route(\"/o\", web::get().to(one)); }\n"},
    "js, half typed": {"package.json": '{"dependencies":{"express":"5"}}', "main.js": "const express = require('express');\nconst app = express();\nconst api = express.Router();\napi.get('/a', one);\napp.use('/api', .x.get(X).api);\napp.use('/v', . api);\napp.use(..api);\n"},
}
for name, files in CASES.items():
    place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent))
    for file, text in files.items(): (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text, encoding="utf-8")
    try: _, ways, gaps = adopt_ways.find(place); print("ok     ", f"{name:28}", [(w.name, w.unsure) for w in ways if w.kind == "route"])
    except Exception as problem:
        first = problem.__cause__ or problem; last = traceback.extract_tb(first.__traceback__)[-1]
        print("CRASH  ", f"{name:28}", type(first).__name__, Path(last.filename).name, last.lineno, last.line[:120])
    shutil.rmtree(place)
