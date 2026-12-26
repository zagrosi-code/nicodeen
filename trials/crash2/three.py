"""this alone, a guard without a class, and a broken line of Rust. three.py TREE"""
import shutil, sys, tempfile, traceback
from pathlib import Path
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]; sys.dont_write_bytecode = True
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
calls = {}
try:
    from forge.adopt import adopt_ways; calls["survey"] = adopt_ways.find
except ImportError: pass
from forge.security import security_scan; calls["scan"] = security_scan.scan
EX = '{"dependencies":{"express":"5"}}'; NEST = '{"dependencies":{"@nestjs/core":"11"}}'
CLASS = "import express from 'express';\nimport { Shop as Base } from './shop';\nexport class Orders extends Base {\n%s  constructor() {\n    super();\n    const app = express();\n    app.use('/v1', this.app);\n    this.app = this;\n  }\n}\n"
SHOP = "import express from 'express';\nexport class Shop {\n  constructor() {\n    this.app = express();\n    this.app.get('/orders', list);\n  }\n}\n"
CASES = {
    "this.app = this": {"package.json": EX, "src/orders.ts": CLASS % "", "src/shop.ts": SHOP}, "this.app = this, a line between": {"package.json": EX, "src/orders.ts": CLASS % "(app, api) => app;\n", "src/shop.ts": SHOP},
    "handlers of this": {"package.json": EX, "src/orders.ts": "import express from 'express';\nexport class Orders {\n  constructor() {\n    const self = this;\n    this.router = express.Router();\n    this.me = this;\n    this.router.get('/a', this.me.list);\n    this.router.get('/b', self.list);\n    this.router.get('/c', this);\n    this.router.use('/d', this);\n    this.router.get('/e', this.me);\n  }\n  list(req, res) { res.json([]); }\n}\n"},
    "python, self alone": {"requirements.txt": "flask\n", "main.py": "from flask import Flask\nclass Shop:\n    def __init__(self):\n        self.app = Flask(__name__)\n        self.me = self\n        self.app.add_url_rule('/a', view_func=self)\n        self.app.add_url_rule('/b', view_func=self.me)\n        self.app.add_url_rule('/c', view_func=self.me.list)\n    def list(self): ...\n    def __call__(self): ...\n"},
    "object with this": {"package.json": EX, "main.js": "const express = require('express');\nconst router = express.Router();\nconst shop = { list() {}, start() { this.me = this; router.get('/a', this); router.get('/b', this.me); router.get('/c', this.list); } };\nmodule.exports = router;\n"},
    "APP_GUARD alone": {"package.json": NEST, "src/app.module.ts": "@Module({ providers: [{ APP_GUARD}] })\nexport class AppModule {}\n"}, "APP_GUARD imported": {"package.json": NEST, "src/app.module.ts": "import { APP_GUARD} from '@nestjs/core';\nimport {APP_GUARD}from '@nestjs/core';\nexport { APP_GUARD};\nexport class AppModule {}\n"},
    "DEFAULT_PERMISSION_CLASSES alone": {"requirements.txt": "djangorestframework\n", "settings.py": "X = (DEFAULT_PERMISSION_CLASSES)\nY = [DEFAULT_PERMISSION_CLASSES]\n"},
    "rust, a cut line": {"Cargo.toml": '[package]\nname = "shop"\n[dependencies]\naxum = "0.8"\n', "src/main.rs": 'use axum::{routing::get, Router};\n#[tokio::main]\nasync fn main() {\n    let aers::list)).route("/admin/orders", get(list))pp = Router::new().route("/orders", get(list));\n    axum::serve(listener, app).await.unwrap();\n}\n'},
}
for name, files in CASES.items():
    place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent)); said = []
    for file, text in files.items(): (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text, encoding="utf-8")
    for what, call in calls.items():
        try: call(place); said.append(f"{what} ok")
        except Exception as problem: first = problem.__cause__ or problem; last = traceback.extract_tb(first.__traceback__)[-1]; said.append(f"{what} CRASH {type(first).__name__} {Path(last.filename).name}:{last.lineno}")
    shutil.rmtree(place); print(f"{name:36}", *said)
