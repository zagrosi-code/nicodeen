"""Lists of routers in the other frameworks."""
import sys, tempfile
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
def js(name): return '{"private": true, "dependencies": {"%s": "5"}}' % name
CASES = {
    "koa, compose": ({"package.json": js("koa"), "main.js": "const Koa = require('koa');\nconst Router = require('@koa/router');\nconst mount = require('koa-mount');\nconst compose = require('koa-compose');\nconst site = new Koa();\nconst inner = new Router();\ninner.get('/orders/:id', one);\nsite.use(mount('/nest', compose([guard, inner.routes()])));\nsite.listen(3000);\n"}),
    "koa router, a list": ({"package.json": js("koa"), "main.js": "const Koa = require('koa');\nconst Router = require('@koa/router');\nconst site = new Koa();\nconst outer = new Router();\nconst inner = new Router();\ninner.get('/orders/:id', one);\nouter.use('/nest', ...[guard, inner.routes()]);\nsite.use(outer.routes());\nsite.listen(3000);\n"}),
    "elysia, a list": ({"package.json": js("elysia"), "main.ts": "import { Elysia } from 'elysia';\nconst inner = new Elysia().get('/orders/:id', one);\nnew Elysia({ prefix: '/nest' }).use([inner]).listen(3000);\n"}),
    "elysia, a group": ({"package.json": js("elysia"), "main.ts": "import { Elysia } from 'elysia';\nconst inner = new Elysia().get('/orders/:id', one);\nnew Elysia().group('/nest', (app) => app.use([inner])).listen(3000);\n"}),
    "hono, a loop over a list": ({"package.json": js("hono"), "main.ts": "import { Hono } from 'hono';\nconst inner = new Hono();\ninner.get('/orders/:id', one);\nconst site = new Hono();\n[inner].map((one) => site.route('/nest', one));\nexport default site;\n"}),
    "fastify, a list": ({"package.json": js("fastify"), "main.js": "const site = require('fastify')();\nasync function inner(app) { app.get('/orders/:id', one); }\n[inner].forEach((one) => site.register(one, { prefix: '/nest' }));\nsite.listen({ port: 3000 });\n"}),
    "express, a router in another file, a list": ({"package.json": js("express"), "orders.js": "const router = require('express').Router();\nrouter.get('/orders/:id', one);\nmodule.exports = router;\n", "main.js": "const express = require('express');\nconst orders = require('./orders');\nconst site = express();\nsite.use('/nest', [guard, orders]);\nsite.listen(3000);\n"}),
    "express, required in the list": ({"package.json": js("express"), "orders.js": "const router = require('express').Router();\nrouter.get('/orders/:id', one);\nmodule.exports = router;\n", "main.js": "const express = require('express');\nconst site = express();\nsite.use('/nest', [guard, require('./orders')]);\nsite.listen(3000);\n"}),
    "express, a list of addresses and of routers": ({"package.json": js("express"), "main.js": "const express = require('express');\nconst site = express();\nconst inner = express.Router();\ninner.get('/orders/:id', one);\nsite.use(['/a', '/b'], [guard, inner]);\nsite.listen(3000);\n"}),
    "starlette, routes in a list": ({"requirements.txt": "starlette\n", "main.py": "from starlette.applications import Starlette\nfrom starlette.routing import Mount, Route\ninner = Starlette(routes=[Route('/orders/{id}', one)])\napp = Starlette(routes=[*COMMON, Mount('/nest', app=inner)])\n"}),
    "fastapi, a loop": ({"requirements.txt": "fastapi\n", "main.py": "from fastapi import FastAPI, APIRouter\ninner = APIRouter()\n@inner.get('/orders/{id}')\ndef one(): ...\napp = FastAPI()\nfor router in [inner]:\n    app.include_router(router, prefix='/nest')\n"}),
    "flask, a loop": ({"requirements.txt": "flask\n", "main.py": "from flask import Flask, Blueprint\ninner = Blueprint('inner', __name__)\n@inner.get('/orders/<id>')\ndef one(id): ...\napp = Flask(__name__)\nfor blueprint, prefix in ((inner, '/nest'),):\n    app.register_blueprint(blueprint, url_prefix=prefix)\n"}),
    "axum, nested": ({"Cargo.toml": '[package]\nname = "shop"\n[dependencies]\naxum = "0.8"\n', "src/main.rs": "use axum::{routing::get, Router};\nasync fn one() {}\n#[tokio::main]\nasync fn main() {\n    let inner = Router::new().route(\"/orders/{id}\", get(one));\n    let app = [inner].into_iter().fold(Router::new(), |app, one| app.nest(\"/nest\", one));\n    axum::serve(listener, app).await.unwrap();\n}\n"}),
}
for name, files in CASES.items():
    with tempfile.TemporaryDirectory(dir=root.parent) as place:
        place = Path(place)
        for file, text in files.items():
            (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text)
        _, ways, gaps = adopt_ways.find(place)
        got = [(way.name, "may begin earlier" if way.unsure else "certain") for way in ways]
        wrong = any(" /orders/" in name and sure == "certain" for name, sure in got)
        print("  ", "WRONG" if wrong else "ok   ", f"{name:<44}", got)
