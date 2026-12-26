"""What a program's settings put in front of its addresses, per framework: shown as certain only with it, else marked, or named in the notes."""
import json, sys, tempfile
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
def js(*names): return json.dumps({"private": True, "dependencies": {name: "5" for name in names}})
def py(name, body, **more): return {"requirements.txt": name + "\n", "main.py": body, **more}
EXP = "const express = require('express');\nconst app = express();\nconst inner = express.Router();\ninner.get('/orders/:id', one);\n"
FLASK = "from flask import Blueprint, Flask\ninner = Blueprint('inner', __name__)\n@inner.route('/orders/<id>')\ndef one(id): ...\n"
FAST = "from fastapi import APIRouter, FastAPI\ninner = APIRouter()\n@inner.get('/orders/{id}')\ndef one(id): ...\n"
DJ = {"manage.py": "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop.settings')\n", "shop/__init__.py": "", "shop/settings.py": "ROOT_URLCONF = 'shop.urls'\n", "shop/orders.py": "from django.urls import path\nfrom . import views\nurlpatterns = [path('orders/<int:id>', views.one)]\n", "shop/views.py": "def one(request, id): ...\n", "requirements.txt": "django\n"}
RAILS = {"Gemfile": "gem 'rails'\n", "app/controllers/orders_controller.rb": "class OrdersController < ApplicationController\n  def show\n  end\nend\n"}
CASES = {
 "next basePath, a shorthand": {"package.json": js("next", "react"), "next.config.js": "const basePath = process.env.BASE;\nmodule.exports = { basePath, reactStrictMode: true };\n", "app/orders/[id]/route.ts": "export async function GET() {}\n"},
 "react-router basename in the tag": {"package.json": js("react-router-dom", "react"), "src/App.tsx": "import { BrowserRouter, Route, Routes } from 'react-router-dom';\nexport default () => <BrowserRouter basename=\"/nest\"><Routes><Route path=\"/orders/:id\" element={<One />} /></Routes></BrowserRouter>;\n"},
 "react-router basename of the router": {"package.json": js("react-router-dom", "react"), "src/App.tsx": "import { createBrowserRouter } from 'react-router-dom';\nexport const router = createBrowserRouter([{ path: '/orders/:id', element: <One /> }], { basename: '/nest' });\n"},
 "vue-router base": {"package.json": js("vue-router", "vue"), "src/router.ts": "import { createRouter, createWebHistory } from 'vue-router';\nexport default createRouter({ history: createWebHistory('/nest/'), routes: [{ path: '/orders/:id', component: One }] });\n"},
 "react-router config": {"package.json": js("@react-router/dev", "react-router"), "react-router.config.ts": "export default { basename: '/nest' };\n", "app/routes.ts": "import { route } from '@react-router/dev/routes';\nexport default [route('orders/:id', './one.tsx')];\n", "app/one.tsx": "export default function One() {}\n"},
 "solid start": {"package.json": js("@solidjs/start"), "app.config.ts": "import { defineConfig } from '@solidjs/start/config';\nexport default defineConfig({ server: { baseURL: '/nest' } });\n", "src/routes/orders/[id].tsx": "export default function Page() {}\n"},
 "hapi, a plugin with options and a prefix": {"package.json": js("@hapi/hapi"), "orders.js": "exports.plugin = { name: 'orders', register: async (server) => { server.route({ method: 'GET', path: '/orders/{id}', handler: one }); } };\n", "m.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server({ port: 1 });\nserver.register({ plugin: require('./orders'), options: { a: 1 } }, { routes: { prefix: '/nest' } });\nserver.start();\n"},
 "hapi, the plugin alone and a prefix": {"package.json": js("@hapi/hapi"), "orders.js": "exports.plugin = { name: 'orders', register: async (server) => { server.route({ method: 'GET', path: '/orders/{id}', handler: one }); } };\n", "m.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server({ port: 1 });\nserver.register(require('./orders'), { routes: { prefix: '/nest' } });\nserver.start();\n"},
 "hapi, a list and a prefix": {"package.json": js("@hapi/hapi"), "orders.js": "exports.plugin = { name: 'orders', register: async (server) => { server.route({ method: 'GET', path: '/orders/{id}', handler: one }); } };\n", "m.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server({ port: 1 });\nserver.register([require('./orders'), { plugin: require('./other') }], { routes: { prefix: '/nest' } });\nserver.start();\n"},
 "hapi, in the plugin's object": {"package.json": js("@hapi/hapi"), "orders.js": "exports.plugin = { name: 'orders', register: async (server) => { server.route({ method: 'GET', path: '/orders/{id}', handler: one }); } };\n", "m.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server({ port: 1 });\nserver.register({ plugin: require('./orders'), routes: { prefix: '/nest' } });\nserver.start();\n"},
 "hapi, both, the object's counts": {"package.json": js("@hapi/hapi"), "orders.js": "exports.plugin = { name: 'orders', register: async (server) => { server.route({ method: 'GET', path: '/orders/{id}', handler: one }); } };\n", "m.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server({ port: 1 });\nserver.register({ plugin: require('./orders'), routes: { prefix: '/nest' } }, { routes: { prefix: '/other' } });\nserver.start();\n"},
 "hapi, options by name": {"package.json": js("@hapi/hapi"), "orders.js": "exports.plugin = { name: 'orders', register: async (server) => { server.route({ method: 'GET', path: '/orders/{id}', handler: one }); } };\n", "m.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server({ port: 1 });\nconst where = { routes: { prefix: '/nest' } };\nserver.register({ plugin: require('./orders') }, where);\nserver.start();\n"},
 "hapi, glue": {"package.json": js("@hapi/hapi", "@hapi/glue"), "orders.js": "exports.plugin = { name: 'orders', register: async (server) => { server.route({ method: 'GET', path: '/orders/{id}', handler: one }); } };\n", "m.js": "const Glue = require('@hapi/glue');\nconst manifest = { server: { port: 1 }, register: { plugins: [{ plugin: require('./orders'), routes: { prefix: '/nest' } }] } };\nGlue.compose(manifest).then((server) => server.start());\n"},
}
bad = 0
for name, files in CASES.items():
    with tempfile.TemporaryDirectory() as place:
        base = Path(place).resolve() / "shop"
        for file, text in files.items():
            (base / file).parent.mkdir(parents=True, exist_ok=True); (base / file).write_text(text, encoding="utf-8")
        try: _, ways, gaps = adopt_ways.find(base)
        except Exception as error: print("   BROKEN", name, repr(error)[:200]); bad += 1; continue
    got = [(way.name, "earlier" if way.unsure else "certain") for way in ways if "orders" in way.name.lower() and way.kind in ("route", "page")]
    wrong = [one for one, sure in got if sure == "certain" and "/nest/" not in one and "${" not in one]
    bad += bool(wrong)
    print("  ", "WRONG" if wrong else "none " if not got else "ok   ", f"{name:<40}", got, "| notes:", " / ".join(str(gap) for gap in gaps)[:230] if wrong or not got else len(gaps))
print(bad, "wrong")
