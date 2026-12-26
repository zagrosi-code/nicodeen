"""Documented ways to hang a router up, per framework: the address that is shown as certain must be the one that answers."""
import sys, tempfile
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
def js(name): return '{"private": true, "dependencies": {"%s": "5"}}' % name
def go(module, body): return {"go.mod": f"module shop\nrequire {module} v1.0.0\n", "main.go": f'package main\n\nimport "{module}"\n\n{body}\n'}
def rs(name, body): return {"Cargo.toml": f'[package]\nname = "shop"\n[dependencies]\n{name} = "1"\n', "src/main.rs": body}
def py(name, body, **more): return {"requirements.txt": name + "\n", "main.py": body, **more}
WANT = "/nest/orders/"
CASES = {
 # Express
 "express route().get": ({"package.json": js("express"), "m.js": "const express = require('express');\nconst app = express();\nconst inner = express.Router();\ninner.route('/orders/:id').get(one).post(two);\napp.use('/nest', guard, inner);\napp.listen(1);\n"}),
 "express use inside use": ({"package.json": js("express"), "m.js": "const express = require('express');\nconst app = express();\nconst inner = express.Router({ mergeParams: true });\nconst mid = express.Router();\ninner.get('/orders/:id', one);\nmid.use('/', inner);\napp.use('/nest', mid);\napp.listen(1);\n"}),
 "express, router hung twice": ({"package.json": js("express"), "m.js": "const express = require('express');\nconst app = express();\nconst inner = express.Router();\ninner.get('/orders/:id', one);\napp.use('/nest', inner);\napp.use('/nest/orders/v2', inner);\napp.listen(1);\n"}),
 "express, chained use": ({"package.json": js("express"), "m.js": "const express = require('express');\nconst inner = express.Router().get('/orders/:id', one);\nexpress().use(cors()).use('/nest', inner).listen(1);\n"}),
 "express, router of a function call in place": ({"package.json": js("express"), "m.js": "const express = require('express');\nconst app = express();\nfunction orders() { const inner = express.Router(); inner.get('/orders/:id', one); return inner; }\napp.use('/nest', guard, orders());\napp.listen(1);\n"}),
 # Koa
 "koa prefix option": ({"package.json": js("koa"), "m.js": "const Koa = require('koa');\nconst Router = require('@koa/router');\nconst app = new Koa();\nconst inner = new Router({ prefix: '/nest' });\ninner.get('/orders/:id', one);\napp.use(inner.routes()).use(inner.allowedMethods());\napp.listen(1);\n"}),
 "koa .prefix()": ({"package.json": js("koa"), "m.js": "const Koa = require('koa');\nconst Router = require('@koa/router');\nconst app = new Koa();\nconst inner = new Router();\ninner.get('/orders/:id', one);\ninner.prefix('/nest');\napp.use(inner.routes());\napp.listen(1);\n"}),
 "koa nested": ({"package.json": js("koa"), "m.js": "const Koa = require('koa');\nconst Router = require('@koa/router');\nconst app = new Koa();\nconst inner = new Router();\nconst outer = new Router();\ninner.get('/orders/:id', one);\nouter.use('/nest', guard, inner.routes(), inner.allowedMethods());\napp.use(outer.routes());\napp.listen(1);\n"}),
 "koa-mount": ({"package.json": js("koa"), "m.js": "const Koa = require('koa');\nconst mount = require('koa-mount');\nconst Router = require('@koa/router');\nconst app = new Koa();\nconst inner = new Router();\ninner.get('/orders/:id', one);\napp.use(mount('/nest', inner.routes()));\napp.listen(1);\n"}),
 # Hono
 "hono basePath": ({"package.json": js("hono"), "m.ts": "import { Hono } from 'hono';\nconst app = new Hono().basePath('/nest');\napp.get('/orders/:id', one);\nexport default app;\n"}),
 "hono route": ({"package.json": js("hono"), "m.ts": "import { Hono } from 'hono';\nconst inner = new Hono().get('/orders/:id', one);\nconst app = new Hono().route('/nest', inner);\nexport default app;\n"}),
 "hono mount": ({"package.json": js("hono"), "m.ts": "import { Hono } from 'hono';\nconst inner = new Hono();\ninner.get('/orders/:id', one);\nconst app = new Hono();\napp.mount('/nest', inner.fetch);\nexport default app;\n"}),
 # Fastify
 "fastify register": ({"package.json": js("fastify"), "m.js": "const app = require('fastify')();\napp.register(async (inner) => { inner.get('/orders/:id', one); }, { prefix: '/nest' });\napp.listen({ port: 1 });\n"}),
 "fastify register, a prefix in a name": ({"package.json": js("fastify"), "m.js": "const app = require('fastify')();\nconst options = { prefix: '/nest' };\napp.register(async (inner) => { inner.get('/orders/:id', one); }, options);\napp.listen({ port: 1 });\n"}),
 "fastify register nested": ({"package.json": js("fastify"), "m.js": "const app = require('fastify')();\napp.register(function (mid, opts, done) {\n  mid.register(function (inner, opts, done) { inner.route({ method: 'GET', url: '/:id', handler: one }); done(); }, { prefix: '/orders' });\n  done();\n}, { prefix: '/nest' });\napp.listen({ port: 1 });\n"}),
 "fastify autoload": ({"package.json": js("fastify"), "m.js": "const app = require('fastify')();\nconst AutoLoad = require('@fastify/autoload');\napp.register(AutoLoad, { dir: path.join(__dirname, 'routes'), options: { prefix: '/nest' } });\n", "routes/orders/index.js": "module.exports = async function (app) { app.get('/:id', one); };\n"}),
 # Elysia
 "elysia prefix": ({"package.json": js("elysia"), "m.ts": "import { Elysia } from 'elysia';\nconst inner = new Elysia({ prefix: '/orders' }).get('/:id', one);\nnew Elysia({ prefix: '/nest' }).use(inner).listen(1);\n"}),
 "elysia group": ({"package.json": js("elysia"), "m.ts": "import { Elysia } from 'elysia';\nnew Elysia().group('/nest', (app) => app.group('/orders', (one) => one.get('/:id', read))).listen(1);\n"}),
 "elysia mount": ({"package.json": js("elysia"), "m.ts": "import { Elysia } from 'elysia';\nconst inner = new Elysia().get('/orders/:id', one);\nnew Elysia().mount('/nest', inner.fetch).listen(1);\n"}),
 # Go
 "gin group": go("github.com/gin-gonic/gin", 'func main() {\n\tr := gin.Default()\n\tnest := r.Group("/nest", Auth())\n\t{\n\t\torders := nest.Group("/orders")\n\t\torders.GET("/:id", one)\n\t}\n\tr.Run()\n}'),
 "gin group to a function": go("github.com/gin-gonic/gin", 'func orders(g *gin.RouterGroup) {\n\tg.GET("/orders/:id", one)\n}\nfunc main() {\n\tr := gin.New()\n\torders(r.Group("/nest"))\n\tr.Run()\n}'),
 "echo group": go("github.com/labstack/echo/v4", 'func main() {\n\te := echo.New()\n\tg := e.Group("/nest", auth)\n\tg.GET("/orders/:id", one)\n\te.Start(":1")\n}'),
 "chi route": go("github.com/go-chi/chi/v5", 'func main() {\n\tr := chi.NewRouter()\n\tr.Route("/nest", func(r chi.Router) {\n\t\tr.Use(auth)\n\t\tr.Get("/orders/{id}", one)\n\t})\n\thttp.ListenAndServe(":1", r)\n}'),
 "chi mount": go("github.com/go-chi/chi/v5", 'func inner() http.Handler {\n\tr := chi.NewRouter()\n\tr.Get("/orders/{id}", one)\n\treturn r\n}\nfunc main() {\n\tr := chi.NewRouter()\n\tr.Mount("/nest", inner())\n\thttp.ListenAndServe(":1", r)\n}'),
 "chi with": go("github.com/go-chi/chi/v5", 'func main() {\n\tr := chi.NewRouter()\n\tr.Route("/nest", func(r chi.Router) {\n\t\tr.With(auth).Get("/orders/{id}", one)\n\t\tr.Group(func(r chi.Router) { r.With(auth, two).Post("/orders/{id}", two) })\n\t})\n\thttp.ListenAndServe(":1", r)\n}'),
 "gorilla subrouter": go("github.com/gorilla/mux", 'func main() {\n\tr := mux.NewRouter()\n\ts := r.PathPrefix("/nest").Subrouter()\n\ts.HandleFunc("/orders/{id}", one).Methods("GET")\n\thttp.ListenAndServe(":1", r)\n}'),
 "servemux strip": go("net/http", 'func main() {\n\tinner := http.NewServeMux()\n\tinner.HandleFunc("GET /orders/{id}", one)\n\tmux := http.NewServeMux()\n\tmux.Handle("/nest/", http.StripPrefix("/nest", inner))\n\thttp.ListenAndServe(":1", mux)\n}'),
 "fiber group": go("github.com/gofiber/fiber/v2", 'func main() {\n\tapp := fiber.New()\n\tapi := app.Group("/nest", auth)\n\tv1 := api.Group("/orders")\n\tv1.Get("/:id", one)\n\tapp.Listen(":1")\n}'),
 "fiber mount": go("github.com/gofiber/fiber/v2", 'func main() {\n\tapp := fiber.New()\n\tinner := fiber.New()\n\tinner.Get("/orders/:id", one)\n\tapp.Mount("/nest", inner)\n\tapp.Listen(":1")\n}'),
 "fiber route": go("github.com/gofiber/fiber/v2", 'func main() {\n\tapp := fiber.New()\n\tapp.Route("/nest", func(api fiber.Router) {\n\t\tapi.Get("/orders/:id", one)\n\t})\n\tapp.Listen(":1")\n}'),
 # Rust
 "axum nest": rs("axum", 'use axum::{routing::get, Router};\nfn inner() -> Router { Router::new().route("/orders/{id}", get(one)) }\n#[tokio::main]\nasync fn main() { let app = Router::new().nest("/nest", inner()); axum::serve(l, app).await.unwrap(); }\nasync fn one() {}\n'),
 "axum merge": rs("axum", 'use axum::{routing::get, Router};\nfn inner() -> Router { Router::new().route("/orders/{id}", get(one)) }\n#[tokio::main]\nasync fn main() { let api = Router::new().merge(inner()); let app = Router::new().nest("/nest", api); axum::serve(l, app).await.unwrap(); }\nasync fn one() {}\n'),
 "actix scope": rs("actix-web", 'use actix_web::{web, App, HttpServer};\nfn config(cfg: &mut web::ServiceConfig) { cfg.service(web::resource("/orders/{id}").route(web::get().to(one))); }\n#[actix_web::main]\nasync fn main() -> std::io::Result<()> { HttpServer::new(|| App::new().service(web::scope("/nest").configure(config))).bind(a)?.run().await }\nasync fn one() {}\n'),
 "actix macro": rs("actix-web", 'use actix_web::{get, web, App, HttpServer};\n#[get("/orders/{id}")]\nasync fn one() -> String { String::new() }\n#[actix_web::main]\nasync fn main() -> std::io::Result<()> { HttpServer::new(|| App::new().service(web::scope("/nest").service(one))).bind(a)?.run().await }\n'),
 "rocket mount": rs("rocket", '#[macro_use] extern crate rocket;\n#[get("/orders/<id>")]\nfn one(id: u8) {}\n#[launch]\nfn rocket() -> _ { rocket::build().mount("/nest", routes![one]) }\n'),
 # Python
 "fastapi include": py("fastapi", "from fastapi import APIRouter, FastAPI\ninner = APIRouter(prefix='/orders')\n@inner.get('/{id}')\ndef one(id): ...\napp = FastAPI()\napp.include_router(inner, prefix='/nest', dependencies=[Depends(auth)])\n"),
 "fastapi nested include": py("fastapi", "from fastapi import APIRouter, FastAPI\ninner = APIRouter()\n@inner.get('/orders/{id}')\ndef one(id): ...\nmid = APIRouter(prefix='/nest')\nmid.include_router(inner)\napp = FastAPI()\napp.include_router(mid)\n"),
 "fastapi mount": py("fastapi", "from fastapi import FastAPI\ninner = FastAPI()\n@inner.get('/orders/{id}')\ndef one(id): ...\napp = FastAPI()\napp.mount('/nest', inner)\n"),
 "fastapi, include before its routes": py("fastapi", "from fastapi import APIRouter, FastAPI\napp = FastAPI(root_path='/x')\ninner = APIRouter(prefix='/nest')\n@inner.get('/orders/{id}')\ndef one(id): ...\napp.include_router(inner)\n"),
 "flask blueprint": py("flask", "from flask import Blueprint, Flask\ninner = Blueprint('inner', __name__, url_prefix='/nest')\n@inner.route('/orders/<id>')\ndef one(id): ...\napp = Flask(__name__)\napp.register_blueprint(inner)\n"),
 "flask blueprint, prefix at the register": py("flask", "from flask import Blueprint, Flask\ninner = Blueprint('inner', __name__, url_prefix='/old')\n@inner.route('/orders/<id>')\ndef one(id): ...\napp = Flask(__name__)\napp.register_blueprint(inner, url_prefix='/nest')\n"),
 "flask nested blueprints": py("flask", "from flask import Blueprint, Flask\nparent = Blueprint('parent', __name__, url_prefix='/nest')\nchild = Blueprint('child', __name__, url_prefix='/orders')\n@child.get('/<id>')\ndef one(id): ...\nparent.register_blueprint(child)\napp = Flask(__name__)\napp.register_blueprint(parent)\n"),
 "django include": py("django", "", **{"manage.py": "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop.settings')\n", "shop/__init__.py": "", "shop/settings.py": "ROOT_URLCONF = 'shop.urls'\n", "shop/urls.py": "from django.urls import include, path\nurlpatterns = [path('nest/', include('orders.urls'))]\n", "orders/__init__.py": "", "orders/urls.py": "from django.urls import path\nfrom . import views\nurlpatterns = [path('orders/<int:id>/', views.one)]\n", "orders/views.py": "def one(request, id): ...\n"}),
 "django include of a list": py("django", "", **{"manage.py": "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop.settings')\n", "shop/__init__.py": "", "shop/settings.py": "ROOT_URLCONF = 'shop.urls'\n", "shop/urls.py": "from django.urls import include, path\nfrom orders import views\nextra = [path('orders/<int:id>/', views.one)]\nurlpatterns = [path('nest/', include(extra))]\n", "orders/__init__.py": "", "orders/views.py": "def one(request, id): ...\n"}),
 "starlette mount": py("starlette", "from starlette.applications import Starlette\nfrom starlette.routing import Mount, Route\napp = Starlette(routes=[Mount('/nest', routes=[Route('/orders/{id}', one, methods=['GET'])])])\n"),
 "aiohttp subapp": py("aiohttp", "from aiohttp import web\ninner = web.Application()\ninner.router.add_get('/orders/{id}', one)\napp = web.Application()\napp.add_subapp('/nest/', inner)\nweb.run_app(app)\n"),
 "sanic blueprint group": py("sanic", "from sanic import Blueprint, Sanic\ninner = Blueprint('inner', url_prefix='/orders')\n@inner.get('/<id>')\nasync def one(request, id): ...\ngroup = Blueprint.group(inner, url_prefix='/nest')\napp = Sanic('shop')\napp.blueprint(group)\n"),
}
bad = 0
for name, files in CASES.items():
    with tempfile.TemporaryDirectory(dir=root.parent) as place:
        place = Path(place)
        for file, text in files.items():
            (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text)
        try: _, ways, gaps = adopt_ways.find(place)
        except Exception as error: print("   BROKEN", name, repr(error)[:200]); continue
        got = [(way.name, "may begin earlier" if way.unsure else "certain") for way in ways if "/" in way.name and "command" not in way.name]
        wrong = [one for one, sure in got if sure == "certain" and WANT not in one]
        bad += bool(wrong)
        print("  ", "WRONG" if wrong else "none " if not got else "ok   ", f"{name:<40}", got)
print(bad, "wrong")
