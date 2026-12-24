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
AXUM = {"Cargo.toml": '[package]\nname = "shop"\n[dependencies]\naxum = "0.8"\n'}
ROWS = "use axum::{routing::get, Router};\npub fn router() -> Router { Router::new().route(\"/{id}\", get(one)) }\nasync fn one() {}\n"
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
    "routers that functions and classes of the same file make": (
        {"package.json": EXPRESS, "app.js": APP + "app.use('/api', orders());\napp.use('/v2', new Users().router);\nfunction orders() {\n  const router = express.Router();\n  router.get('/orders', list);\n  return router;\n}\n"
                                                   "class Users {\n  constructor() {\n    this.router = express.Router();\n    this.router.get('/users', list);\n  }\n}\n",
         "main.py": STATUS + "def orders() -> APIRouter:\n    router = APIRouter()\n    @router.get('/lines')\n    def lines(): ...\n    return router\napp.include_router(orders(), prefix='/py')\n"},
        ["GET /api/orders", "GET /v2/users", "GET /py/lines"]),
    "Fastify's functions in one file": (
        {"package.json": FASTIFY, "app.js": "const fastify = require('fastify')();\nfastify.register(orders, { prefix: '/api' });\nasync function orders(app) {\n  app.get('/orders', list);\n}\nfastify.listen({ port: 3000 });\n"},
        ["GET /api/orders"]),
    "routers that a class is given": (
        {"package.json": EXPRESS, "server.ts": "import express from 'express';\nimport { Orders } from './orders';\nexport class Server {\n  private app = express();\n  constructor(private orders: Orders) {\n    this.app.use('/orders', this.orders.router);\n  }\n}\n",
         "orders.ts": "import { Router } from 'express';\nexport class Orders {\n  readonly router = Router();\n  constructor() { this.router.get('/:id', this.one); }\n}\n"},
        ["GET /orders/:id"]),
    "several routers in one call, and what answers for an error": (
        {"package.json": EXPRESS, "a.js": ROUTER, "b.js": ROUTER.replace("list", "lines"), "errors.js": "exports.failed = (err, req, res, next) => res.status(500).end();\n",
         "app.js": APP + "const a = require('./a');\nconst b = require('./b');\nconst { failed } = require('./errors');\napp.use('/v1', a, b, failed);\napp.use('/v2', [a]);\n"},
        ["GET /v1/list", "GET /v2/list", "GET /v1/lines"]),
    "Koa's routers below each other": (
        {"package.json": EXPRESS.replace("express", "@koa/router"), "app.js": "const Koa = require('koa');\nconst Router = require('@koa/router');\nconst orders = require('./orders');\nconst users = require('./users');\nconst app = new Koa();\nconst api = new Router({ prefix: '/api' });\n"
                                                                               "api.use('/v1', orders.routes(), orders.allowedMethods());\napp.use(api.routes()).use(api.allowedMethods());\napp.use(users.routes(), users.allowedMethods());\n",
         "orders.js": "const Router = require('@koa/router');\nconst router = new Router({ prefix: '/orders' });\nrouter.get('/', list);\nmodule.exports = router;\n",
         "users.js": "const router = require('koa-router')();\nrouter.prefix('/users');\nrouter.get('/:id', one);\nmodule.exports = router;\n"},
        ["GET /api/v1/orders", "GET /users/:id"]),
    "hapi's plugins": (
        {"package.json": EXPRESS.replace("express", "@hapi/hapi"), "app.js": "const server = require('@hapi/hapi').server({ port: 3000 });\nserver.register(require('./a'), { routes: { prefix: '/api' } });\nserver.register({ plugin: require('./b'), routes: { prefix: '/v2' } });\n",
         **{f"{name}.js": f"exports.plugin = {{\n  name: '{name}',\n  register: async (server) => {{\n    server.route({{ method: 'GET', path: '/{name}', handler: list }});\n  }},\n}};\n" for name in "ab"}},
        ["GET /api/a", "GET /v2/b"]),
    "Flask-RESTful on a blueprint": (
        {"shop/__init__.py": "", "shop/main.py": "from flask import Flask\nfrom shop.api import bp\napp = Flask(__name__)\napp.register_blueprint(bp, url_prefix='/v1')\n",
         "shop/api.py": "from flask import Blueprint\nfrom flask_restful import Api, Resource\nbp = Blueprint('api', __name__)\napi = Api(bp, prefix='/api')\nclass Orders(Resource):\n    def get(self): ...\napi.add_resource(Orders, '/orders')\n"},
        ["GET /v1/api/orders"]),
    "the namespaces of Flask-RESTX": (
        {"shop/__init__.py": "", "shop/main.py": "from flask import Flask\nfrom flask_restx import Api\nfrom shop.cats import api as cats\nfrom shop.dogs import api as dogs\napp = Flask(__name__)\napi = Api(app)\napi.add_namespace(cats)\napi.add_namespace(dogs, path='/v2/dogs')\n",
         **{f"shop/{name}.py": f"from flask_restx import Namespace, Resource\napi = Namespace('{name}')\n@api.route('/<id>')\nclass One(Resource):\n    def get(self, id): ...\n" for name in ("cats", "dogs")}},
        ["GET /cats/<id>", "GET /v2/dogs/<id>"]),
    "aiohttp's router of a parameter": (
        {"main.py": "from aiohttp import web\nfrom routes import setup_routes\napp = web.Application()\nsetup_routes(app)\nweb.run_app(app)\n", "routes.py": "from views import index\ndef setup_routes(app):\n    app.router.add_get('/list', index)\n", "views.py": "async def index(request): ...\n"},
        ["GET /list"]),
    "Django's languages": (
        {"manage.py": "", "shop/__init__.py": "", "shop/urls.py": "from django.conf.urls.i18n import i18n_patterns\nfrom django.urls import include, path\nfrom . import views\nurlpatterns = [path('health/', views.health)]\nurlpatterns += i18n_patterns(\n    path('orders/', views.orders),\n    path('cart/', include('shop.cart')),\n)\n",
         "shop/cart.py": "from django.urls import path\nfrom . import views\nurlpatterns = [path('add/', views.add)]\n", "shop/views.py": "def health(request): ...\ndef orders(request): ...\ndef add(request): ...\n"},
        ["ALL /health/", "ALL /${language}/orders/", "ALL /${language}/cart/add/"]),
    "the prefix of routing-controllers": (
        {"package.json": EXPRESS.replace("express", "routing-controllers"), "app.ts": "import { createExpressServer } from 'routing-controllers';\nimport { Users } from './users';\ncreateExpressServer({ routePrefix: '/api', controllers: [Users] }).listen(3000);\n",
         "users.ts": "import { JsonController, Get } from 'routing-controllers';\n@JsonController('/users')\nexport class Users {\n  @Get('/:id')\n  one() {}\n}\n"},
        ["GET /api/users/:id"]),
    "Axum's services and what a type's method gives": (
        AXUM | {"src/main.rs": "mod orders;\nmod users;\nuse axum::Router;\nasync fn main() {\n    let app = Router::new()\n        .nest_service(\"/orders\", orders::router())\n        .nest(\"/users\", users::Users::new().router());\n}\n", "src/orders.rs": ROWS,
                "src/users.rs": "use axum::{routing::get, Router};\npub struct Users;\nimpl Users {\n    pub fn new() -> Self { Users }\n    pub fn router(self) -> Router { Router::new().route(\"/me\", get(me)) }\n}\nasync fn me() {}\n"},
        ["GET /orders/{id}", "GET /users/me", "command shop"]),
    "Axum, beside a type with a merge of its own": (
        AXUM | {"src/main.rs": "mod table;\nuse axum::{routing::get, Router};\nfn app() -> Router { Router::new().route(\"/health\", get(health)) }\nasync fn health() {}\n",
                "src/table.rs": "pub struct Table;\nimpl Table {\n    fn merge(&mut self, id: u32) {}\n    pub fn all(&mut self, rows: Vec<u32>) {\n        for id in rows {\n            self.merge(id);\n        }\n    }\n}\n"},
        ["GET /health", "command shop"]),
    "Rocket's list in a function": (
        AXUM | {"src/main.rs": "#[macro_use] extern crate rocket;\nmod orders;\n#[launch]\nfn rocket() -> _ {\n    rocket::build().mount(\"/orders\", orders::routes())\n}\n",
                "src/orders.rs": "use rocket::Route;\n#[get(\"/<id>\")]\nfn one(id: u32) {}\npub fn routes() -> Vec<Route> {\n    routes![one]\n}\n"},
        ["GET /orders/<id>", "command shop"]),
    "a prefix that a settings object is given, and one that changes": (
        {"main.py": STATUS + "class Config:\n    prefix: str = '/api'\n    def __init__(self, prefix=None): ...\none = Config(prefix=load())\ntwo = Config()\ntwo.prefix = load()\nrouter = APIRouter()\n@router.get('/orders')\ndef orders(): ...\napp.include_router(router, prefix=one.prefix)\napp.include_router(router, prefix=two.prefix)\n"},
        ["GET /${one.prefix}/orders", "GET /${two.prefix}/orders"]),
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
    "a router that a container finds": (
        {"package.json": EXPRESS, "app.js": APP + "app.use('/api', container.get('orders').router);\n", "orders.js": "const { Router } = require('express');\nexports.Orders = class {\n  constructor() {\n    this.router = Router();\n    this.router.get('/orders', list);\n  }\n};\n"},
        ["GET /orders"], ["GET /orders"], "orders.js:5"),
    "routers that a class is given in a list": (
        {"package.json": EXPRESS, "app.ts": "import express from 'express';\nexport class App {\n  app = express();\n  constructor(routes: Routes[]) {\n    routes.forEach((route) => {\n      this.app.use('/api', route.router);\n    });\n  }\n}\n",
         "orders.ts": "import { Router } from 'express';\nexport class Orders {\n  router = Router();\n  constructor() { this.router.get('/orders', list); }\n}\n"},
        ["GET /orders"], ["GET /orders"], "app.ts:6"),
    **{f"an address in front that {how}": (
        {"package.json": EXPRESS, "app.js": f"{APP}const path = require('path');\nconst router = require('./a');\n{lines}\n", "a.js": ROUTER, "settings.js": "module.exports = { mount: process.env.MOUNT || other, env: () => ({ base: process.env.BASE }) };\n"}, ["GET /list"], ["GET /list"], "a.js:2")
       for how, lines in (("its settings give", "app.use(require('config').get('base'), router);"), ("a variable holds", "const base = config.get('base');\napp.use(base, router);"), ("a library joins", "app.use(path.posix.join(root, 'v1'), router);"),
                          ("another file holds", "const mount = require('./settings').mount;\napp.use(mount, router);"), ("another file's function gives", "const settings = require('./settings');\nconst { mount } = settings.env();\napp.use(mount, router);"), ("a function of its own gives", "app.use(versioned('bills'), router);\nfunction versioned(name) { return `/v1/${name}`; }"))},
    "one application of two whose prefix is set": (
        {"package.json": NEST, **{f"apps/{name}/src/main.ts": f"const app = await NestFactory.create(Module);\n{line}app.listen(3000);\n" for name, line in (("api", "app.setGlobalPrefix('api');\n"), ("hooks", ""))}, "apps/api/src/orders.controller.ts": ORDERS, "apps/hooks/src/bills.controller.ts": ORDERS.replace("orders", "bills")},
        ["GET /orders/:id", "GET /bills/:id"], 2, "apps/api/src/orders.controller.ts:4"),
    "Axum's routers in a loop": (
        AXUM | {"src/main.rs": "mod orders;\nuse axum::Router;\nasync fn main() {\n    let mut app = Router::new();\n    for (path, router) in all() {\n        app = app.nest(path, router);\n    }\n}\n", "src/orders.rs": ROWS},
        ["GET /{id}", "command shop"], ["GET /{id}"], "src/main.rs:6"),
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
