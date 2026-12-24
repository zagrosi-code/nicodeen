"""A route says the whole address under which it answers, or that its beginning was not read, and never a wrong one as if it were known."""

from __future__ import annotations

import pytest

from adopt_support import forge, shown
from test_undo import write

EXPRESS, HONO, FASTIFY, NEST = ('{"private": true, "dependencies": {"%s": "5"}}' % name for name in ("express", "hono", "fastify", "@nestjs/core"))
CHI = {"go.mod": "module shop\nrequire github.com/go-chi/chi/v5 v5.2.0\n"}
APP = "const express = require('express');\nconst app = express();\n"
ROUTER = "const router = require('express').Router();\nrouter.get('/list', list);\nmodule.exports = router;\n"
ORDERS = "import { Controller, Get } from '@nestjs/common';\n@Controller('orders')\nexport class OrdersController {\n  @Get(':id')\n  one() {}\n}\n"
STATUS = "from fastapi import APIRouter, FastAPI\napp = FastAPI()\n"
HANDLER = 'package health\nimport "github.com/go-chi/chi/v5"\ntype Handler struct{}\nfunc New(db string) *Handler { return &Handler{} }\nfunc (h *Handler) Routes() chi.Router {\n\tr := chi.NewRouter()\n\tr.Get("/one", h.list)\n\treturn r\n}\n'


def go(body: str, **files: str) -> dict[str, str]:
    """A Go program whose main function holds these lines, and the files of its other packages."""
    return CHI | {"main.go": f'package main\nimport (\n\t"net/http"\n\t"shop/health"\n\t"github.com/go-chi/chi/v5"\n)\nfunc main() {{\n\tr := chi.NewRouter()\n{body}}}\n'} | {f"{name}/{name}.go": text for name, text in files.items()}


# What the project's own files prove, each with the addresses at which the running program answers.
FOLLOWED = {
    "a function that is given the application": (
        {"package.json": EXPRESS, "app.js": APP + "require('./orders')(app);\nconst api = express.Router();\nlines(api);\napp.use('/api', api);\nfunction lines(router) {\n  router.get('/lines', list);\n}\n",
         "orders.js": "module.exports = (app) => {\n  app.get('/orders', list);\n};\n"},
        ["GET /orders", "GET /api/lines"]),
    "a function that is given a router and hangs its own below it": (
        {"package.json": EXPRESS, "app.js": APP + "app.use('/api', require('./api')());\n", "api/index.js": "const { Router } = require('express');\nconst signIn = require('./sign-in');\nmodule.exports = () => {\n  const api = Router();\n  signIn(api);\n  return api;\n};\n",
         "api/sign-in.js": "const { Router } = require('express');\nconst route = Router();\nmodule.exports = (api) => {\n  api.use('/auth', route);\n  route.post('/signup', add);\n};\n"},
        ["POST /api/auth/signup"]),
    "Hono's router in the hands of a function": (
        {"package.json": HONO, "index.ts": "import { Hono } from 'hono';\nimport { orders } from './orders';\nconst app = new Hono();\nconst api = new Hono();\norders(api);\napp.route('/api', api);\nexport default app;\n",
         "orders.ts": "import type { Hono } from 'hono';\nexport function orders(app: Hono) {\n  app.get('/orders', list);\n}\n"},
        ["GET /api/orders"]),
    "FastAPI's router in the hands of a function": (
        {"shop/__init__.py": "", "shop/main.py": STATUS + "from shop.orders import add_orders\nfrom shop.setup import setup\napi = APIRouter()\nadd_orders(api)\nsetup(api)\napp.include_router(api, prefix='/api')\n",
         "shop/orders.py": "def add_orders(router):\n    @router.get('/orders')\n    def listed(): ...\n", "shop/setup.py": "from shop import lines\ndef setup(router):\n    router.include_router(lines.router, prefix='/lines')\n",
         "shop/lines.py": "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/{id}')\ndef one(id): ...\n"},
        ["GET /api/orders", "GET /api/lines/{id}"]),
    "a blueprint in the hands of a function": (
        {"shop/__init__.py": "", "shop/main.py": "from flask import Flask\nfrom shop.api import api\napp = Flask(__name__)\napp.register_blueprint(api, url_prefix='/api')\n",
         "shop/api.py": "from flask import Blueprint\nfrom shop.orders import add_orders\napi = Blueprint('api', __name__)\nadd_orders(api)\n", "shop/orders.py": "def add_orders(bp):\n    @bp.route('/orders')\n    def listed(): ...\n"},
        ["GET /api/orders"]),
    "views that are classes, below a blueprint": (
        {"shop/__init__.py": "", "shop/main.py": "from flask import Flask\nfrom shop.orders import bp\napp = Flask(__name__)\napp.register_blueprint(bp)\n",
         "shop/orders.py": "from flask import Blueprint\nfrom flask.views import MethodView\nbp = Blueprint('orders', __name__, url_prefix='/shop')\nclass Orders(MethodView):\n    def get(self): ...\nbp.add_url_rule('/orders', view_func=Orders.as_view('orders'))\n"},
        ["GET /shop/orders"]),
    "a router of the project's own class": (
        {"shop/__init__.py": "", "shop/main.py": STATUS + "from shop.flows import router\napp.include_router(router, prefix='/api')\n", "shop/base.py": "from fastapi import APIRouter\nclass ShopRouter(APIRouter):\n    pass\n",
         "shop/flows.py": "from shop.base import ShopRouter\nrouter = ShopRouter(prefix='/flows')\n@router.get('/{id}')\ndef one(id): ...\n"},
        ["GET /api/flows/{id}"]),
    "chi's routers, made by functions and methods": (
        go('\tr.Mount("/a", health.New(db).Routes())\n\tr.Mount("/b", rows())\n\th := health.New(db)\n\tr.Mount("/c", h.Routes())\n}\nfunc rows() chi.Router {\n\tr := chi.NewRouter()\n\tr.Get("/two", list)\n\treturn r\n', health=HANDLER),
        ["GET /a/one", "GET /c/one", "GET /b/two", "command shop"]),
    "a mounted router that takes its own prefix off": (
        go('\tr.Handle("/health/*", http.StripPrefix("/health", health.New(db).Routes()))\n', health=HANDLER), ["ALL /health/*", "GET /health/one", "command shop"]),
    "a router two mounts deep": (
        go('\tapi := chi.NewRouter()\n\tr.Mount("/api", api)\n\tv1 := chi.NewRouter()\n\tapi.Mount("/v1", v1)\n\tv1.Mount("/health", health.New(db).Routes())\n', health=HANDLER), ["GET /api/v1/health/one", "command shop"]),
    "Nest's prefix from a constant": (
        {"package.json": NEST, "src/main.ts": "import { API } from './constants';\napp.setGlobalPrefix(API);\n", "src/constants.ts": "export const API = 'api';\n", "src/orders.controller.ts": ORDERS}, ["GET /api/orders/:id"]),
    "Nest's versions in a header": (
        {"package.json": NEST, "src/main.ts": "app.enableVersioning({ type: VersioningType.HEADER, header: 'X-Version' });\n", "src/orders.controller.ts": ORDERS}, ["GET /orders/:id"]),
}


@pytest.mark.parametrize("case", FOLLOWED)
def test_a_chain_that_the_project_proves_is_followed(tmp_path, case):
    files, expected = FOLLOWED[case]
    write(tmp_path, files)
    _, ways, gaps = forge.adopt_ways.find(tmp_path)
    assert sorted(way.name for way in ways) == sorted(expected) and not [way.name for way in ways if way.unsure] and not any("address" in gap for gap in gaps)


# Where the beginning of an address, or what stands below a call, is known only to the running program: the ways in, those that say so, and the place that the list names.
UNREAD = {
    "a router that nothing hangs up": ({"package.json": EXPRESS, "a.js": ROUTER}, ["GET /list"], ["GET /list"], "a.js:2"),
    "routers that a loop hangs up": (
        {"package.json": EXPRESS, "app.js": APP + "for (const [path, router] of all) app.use(path, router);\n", "a.js": ROUTER}, ["GET /list"], ["GET /list"], "a.js:2"),
    "routers that FastAPI takes in a loop": (
        {"shop/__init__.py": "", "shop/main.py": STATUS + "from shop import orders\nfor one in (orders,):\n    app.include_router(one.router, prefix='/api')\n", "shop/orders.py": "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/{id}')\ndef one(id): ...\n"},
        ["GET /{id}"], ["GET /{id}"], "shop/main.py:5"),
    "options that a mapping holds": (
        {"shop/__init__.py": "", "shop/main.py": STATUS + "from shop.orders import router\noptions = load()\napp.include_router(router, **options)\n", "shop/orders.py": "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/{id}')\ndef one(id): ...\n"},
        ["GET /{id}"], ["GET /{id}"], "shop/orders.py:3"),
    "Nest's prefix from its settings": (
        {"package.json": NEST, "src/main.ts": "app.setGlobalPrefix(config.get('PREFIX'));\n", "src/orders.controller.ts": ORDERS}, None, 1, "src/orders.controller.ts:4"),
    "Nest's versions in the address": (
        {"package.json": NEST, "src/main.ts": "app.enableVersioning({ type: VersioningType.URI, defaultVersion: '1' });\n", "src/orders.controller.ts": ORDERS}, ["GET /orders/:id"], ["GET /orders/:id"], "src/orders.controller.ts:4"),
    "Nest's modules under addresses of their own": (
        {"package.json": NEST, "src/main.ts": "bootstrap();\n", "src/app.module.ts": "@Module({ imports: [RouterModule.register([{ path: 'admin', module: OrdersModule }])] })\nexport class AppModule {}\n", "src/orders.controller.ts": ORDERS},
        ["GET /orders/:id"], ["GET /orders/:id"], "src/orders.controller.ts:4"),
    "Fastify's folders": (
        {"package.json": FASTIFY, "app.js": "const AutoLoad = require('@fastify/autoload');\nmodule.exports = async (fastify, opts) => {\n  fastify.register(AutoLoad, { dir: path.join(__dirname, 'routes') });\n};\n", "routes/example/index.js": "module.exports = async (fastify) => {\n  fastify.get('/', list);\n};\n"},
        ["GET /"], ["GET /"], "routes/example/index.js:2"),
    "a router that a field holds": (
        CHI | {"main.go": 'package main\nfunc main() {\n\tserve(events)\n}\nfunc serve(e *Event) {\n\te.Router.Get("/files", list)\n}\n'}, ["GET /files", "command shop"], ["GET /files"], "main.go:6"),
}


@pytest.mark.parametrize("case", UNREAD)
def test_a_chain_that_only_the_running_program_knows_is_named(tmp_path, case):
    files, expected, unsure, place = UNREAD[case]
    write(tmp_path, files)
    _, ways, gaps = forge.adopt_ways.find(tmp_path)
    marked = [way.name for way in ways if way.unsure]
    assert (expected is None or sorted(way.name for way in ways) == sorted(expected)) and (len(marked) if isinstance(unsure, int) else marked) == unsure
    assert any(place in gap and ("may lack the beginning of the address" in gap or "was not found" in gap) for gap in gaps)


def test_the_list_counts_and_marks_addresses_that_may_begin_earlier(tmp_path):
    write(tmp_path, UNREAD["a router that nothing hangs up"][0])
    lines = shown(tmp_path, "survey", "--all")
    assert "1 way in: 1 route; the address of 1 was not read to its beginning" in lines and "GET /list (its address may begin earlier)  a.js:2" in lines
    assert "Not read: 1 of 1 route may lack the beginning of the address, as what hangs up the router was not followed to where the program starts: a.js:2." in lines


def test_a_call_whose_routes_are_not_found_is_named_and_no_other(tmp_path):
    """What only looks like a router's call, such as a browser test's `page.route`, hangs nothing up."""
    write(tmp_path, {"package.json": EXPRESS, "app.js": APP + "for (const report of reports) app.use(`/reports/${report.name}`, report.router);\napp.use(helmet());\napp.get('/status', status);\n",
                     "e2e/orders.js": "await page.route('**/api/orders', answer);\nregistry.register('orders', makeOrders);\nrouter.route(this.name, this.opts, builder);\n"})
    _, ways, gaps = forge.adopt_ways.find(tmp_path)
    assert [way.name for way in ways] == ["GET /status"]
    assert [gap for gap in gaps if "hung up" in gap] == ["What is hung up at app.js:3 was not found: its routes are not in this list, or without the address in front of them."]


def test_what_a_prefix_leaves_out_is_named(tmp_path):
    write(tmp_path, {"package.json": NEST, "src/main.ts": "app.setGlobalPrefix('api', { exclude: ['health'] });\n", "src/orders.controller.ts": ORDERS})
    _, ways, gaps = forge.adopt_ways.find(tmp_path)
    assert [way.name for way in ways] == ["GET /api/orders/:id"] and "What src/main.ts:1 takes out of the prefix /api shows with it in this list." in gaps
