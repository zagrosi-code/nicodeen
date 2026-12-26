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
 "next basePath, app": {"package.json": js("next", "react"), "next.config.js": "module.exports = { basePath: '/nest' };\n", "app/orders/[id]/route.ts": "export async function GET() {}\n"},
 "next basePath, pages": {"package.json": js("next", "react"), "next.config.mjs": "export default { basePath: '/nest' };\n", "pages/orders/[id].tsx": "export default function Page() { return null; }\n"},
 "next basePath from a name": {"package.json": js("next", "react"), "next.config.js": "const base = process.env.BASE;\nmodule.exports = { basePath: base };\n", "app/orders/[id]/route.ts": "export async function GET() {}\n"},
 "nuxt baseURL": {"package.json": js("nuxt"), "nuxt.config.ts": "export default defineNuxtConfig({ app: { baseURL: '/nest/' } });\n", "server/routes/orders/[id].get.ts": "export default defineEventHandler(() => ({}));\n"},
 "sveltekit base": {"package.json": js("@sveltejs/kit"), "svelte.config.js": "export default { kit: { paths: { base: '/nest' } } };\n", "src/routes/orders/[id]/+server.ts": "export async function GET() {}\n"},
 "astro base": {"package.json": js("astro"), "astro.config.mjs": "import { defineConfig } from 'astro/config';\nexport default defineConfig({ base: '/nest' });\n", "src/pages/orders/[id].ts": "export async function GET() {}\n"},
 "remix basename": {"package.json": js("@remix-run/node", "@remix-run/react"), "vite.config.ts": "import { vitePlugin as remix } from '@remix-run/dev';\nexport default { plugins: [remix({ basename: '/nest' })] };\n", "app/routes/orders.$id.tsx": "export async function loader() {}\nexport default function Page() {}\n"},
 "express, a base in an env name": {"package.json": js("express"), "m.js": EXP + "const base = process.env.BASE || '';\napp.use(base + '/shop', inner);\napp.listen(1);\n"},
 "express, a base from a config file": {"package.json": js("express"), "config.js": "module.exports = { base: '/nest' };\n", "m.js": EXP + "const { base } = require('./config');\napp.use(base, inner);\napp.listen(1);\n"},
 "express, a base of config.get": {"package.json": js("express"), "m.js": EXP + "app.use(config.get('base'), inner);\napp.listen(1);\n"},
 "express, a loop over versions": {"package.json": js("express"), "m.js": EXP + "for (const version of ['v1', 'v2']) app.use(`/${version}`, inner);\napp.listen(1);\n"},
 "express, a hung app hung again": {"package.json": js("express"), "m.js": EXP + "const outer = express();\napp.use('/shop', inner);\nouter.use('/nest', app);\nouter.listen(1);\n"},
 "express, a proxy in front strips": {"package.json": js("express"), "m.js": EXP + "app.use((req, res, next) => { req.url = req.url.replace(/^\\/nest/, ''); next(); });\napp.use('/', inner);\napp.listen(1);\n"},
 "fastify prefix by a const": {"package.json": js("fastify"), "m.js": "const app = require('fastify')();\nconst prefix = '/nest';\napp.register(async (inner) => { inner.get('/orders/:id', one); }, { prefix });\napp.listen({ port: 1 });\n"},
 "fastify plugin with fp": {"package.json": js("fastify", "fastify-plugin"), "orders.js": "const fp = require('fastify-plugin');\nmodule.exports = fp(async (inner) => { inner.get('/orders/:id', one); });\n", "m.js": "const app = require('fastify')();\napp.register(require('./orders'), { prefix: '/nest' });\napp.listen({ port: 1 });\n"},
 "fastify autoPrefix": {"package.json": js("fastify", "@fastify/autoload"), "routes/shop.js": "module.exports = async (inner) => { inner.get('/orders/:id', one); };\nmodule.exports.autoPrefix = '/nest';\n", "m.js": "const app = require('fastify')();\napp.register(require('@fastify/autoload'), { dir: __dirname + '/routes' });\napp.listen({ port: 1 });\n"},
 "hapi prefix": {"package.json": js("@hapi/hapi"), "orders.js": "exports.plugin = { name: 'orders', register: async (server) => { server.route({ method: 'GET', path: '/orders/{id}', handler: one }); } };\n", "m.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server({ port: 1 });\nserver.register({ plugin: require('./orders') }, { routes: { prefix: '/nest' } });\nserver.start();\n"},
 "hapi realm prefix of the server": {"package.json": js("@hapi/hapi"), "m.js": "const Hapi = require('@hapi/hapi');\nconst server = Hapi.server({ port: 1 });\nserver.realm.modifiers.route.prefix = '/nest';\nserver.route({ method: 'GET', path: '/orders/{id}', handler: one });\nserver.start();\n"},
 "koa router opts": {"package.json": js("koa", "@koa/router"), "m.js": "const Koa = require('koa');\nconst Router = require('@koa/router');\nconst inner = new Router(options);\ninner.get('/orders/:id', one);\nnew Koa().use(inner.routes()).listen(1);\n"},
 "hono, basePath of a name": {"package.json": js("hono"), "m.ts": "import { Hono } from 'hono';\nconst app = new Hono().basePath(process.env.BASE);\napp.get('/orders/:id', one);\nexport default app;\n"},
 "elysia, prefix of a name": {"package.json": js("elysia"), "m.ts": "import { Elysia } from 'elysia';\nnew Elysia({ prefix: process.env.BASE }).get('/orders/:id', one).listen(1);\n"},
 "elysia, prefix of a spread": {"package.json": js("elysia"), "m.ts": "import { Elysia } from 'elysia';\nconst settings = { prefix: '/nest' };\nnew Elysia({ ...settings }).get('/orders/:id', one).listen(1);\n"},
 "elysia, settings by name": {"package.json": js("elysia"), "m.ts": "import { Elysia } from 'elysia';\nconst settings = { prefix: '/nest' } as const;\nnew Elysia(settings).get('/orders/:id', one).listen(1);\n"},
 "koa router, settings by name": {"package.json": js("koa", "@koa/router"), "m.js": "const Koa = require('koa');\nconst Router = require('@koa/router');\nconst settings = { prefix: '/nest' };\nconst inner = new Router(settings);\ninner.get('/orders/:id', one);\nnew Koa().use(inner.routes()).listen(1);\n"},
 "koa router, settings spread": {"package.json": js("koa", "@koa/router"), "m.js": "const Koa = require('koa');\nconst Router = require('@koa/router');\nconst settings = { prefix: '/nest' };\nconst inner = new Router({ ...settings });\ninner.get('/orders/:id', one);\nnew Koa().use(inner.routes()).listen(1);\n"},
 "flask dispatcher": py("flask", FLASK + "from werkzeug.middleware.dispatcher import DispatcherMiddleware\napp = Flask(__name__)\napp.register_blueprint(inner)\napplication = DispatcherMiddleware(other, {'/nest': app})\n"),
 "flask, prefix of config": py("flask", FLASK + "app = Flask(__name__)\napp.register_blueprint(inner, url_prefix=app.config['PREFIX'])\n"),
 "flask, options spread": py("flask", FLASK + "app = Flask(__name__)\nsettings = {'url_prefix': '/nest'}\napp.register_blueprint(inner, **settings)\n"),
 "flask-restx namespace": py("flask-restx", "from flask import Flask\nfrom flask_restx import Api, Resource\napp = Flask(__name__)\napi = Api(app, prefix='/nest')\n@api.route('/orders/<id>')\nclass One(Resource):\n    def get(self, id): ...\n"),
 "fastapi, prefix of settings": py("fastapi", FAST + "from settings import settings\napp = FastAPI()\napp.include_router(inner, prefix=settings.API)\n"),
 "fastapi, options spread": py("fastapi", FAST + "settings = {'prefix': '/nest'}\napp = FastAPI()\napp.include_router(inner, **settings)\n"),
 "fastapi, router options spread": py("fastapi", "from fastapi import APIRouter, FastAPI\nsettings = {'prefix': '/nest'}\ninner = APIRouter(**settings)\n@inner.get('/orders/{id}')\ndef one(id): ...\napp = FastAPI()\napp.include_router(inner)\n"),
 "fastapi mounted in django": py("fastapi", FAST + "app = FastAPI()\napp.include_router(inner)\nfrom starlette.routing import Mount, Router\napplication = Router([Mount('/nest', app)])\n"),
 "fastapi, versioned": py("fastapi", FAST + "from fastapi_versioning import VersionedFastAPI\napp = FastAPI()\napp.include_router(inner)\napp = VersionedFastAPI(app, prefix_format='/v{major}')\n"),
 "django i18n": DJ | {"shop/urls.py": "from django.conf.urls.i18n import i18n_patterns\nfrom django.urls import include, path\nurlpatterns = i18n_patterns(path('', include('shop.orders')))\n"},
 "django, a prefix of settings": DJ | {"shop/urls.py": "from django.conf import settings\nfrom django.urls import include, path\nurlpatterns = [path(settings.BASE, include('shop.orders'))]\n"},
 "django, wrapped once more": DJ | {"shop/urls.py": "from django.conf import settings\nfrom django.urls import include, path\nurlpatterns = [path('', include('shop.orders'))]\nif settings.BASE:\n    urlpatterns = [path(settings.BASE, include(urlpatterns))]\n"},
 "django, script name": DJ | {"shop/settings.py": "ROOT_URLCONF = 'shop.urls'\nFORCE_SCRIPT_NAME = '/nest'\n", "shop/urls.py": "from django.urls import include, path\nurlpatterns = [path('', include('shop.orders'))]\n"},
 "rails scope": RAILS | {"config/routes.rb": "Rails.application.routes.draw do\n  scope '/nest' do\n    resources :orders, only: [:show]\n  end\nend\n"},
 "rails scope path": RAILS | {"config/routes.rb": "Rails.application.routes.draw do\n  scope path: '/nest', module: 'shop' do\n    resources :orders, only: [:show]\n  end\nend\n"},
 "rails scope of a name": RAILS | {"config/routes.rb": "Rails.application.routes.draw do\n  scope ENV['BASE'] do\n    resources :orders, only: [:show]\n  end\nend\n"},
 "rails namespace": RAILS | {"config/routes.rb": "Rails.application.routes.draw do\n  namespace :nest do\n    resources :orders, only: [:show]\n  end\nend\n"},
 "rails draw": RAILS | {"config/routes.rb": "Rails.application.routes.draw do\n  scope '/nest' do\n    draw(:shop)\n  end\nend\n", "config/routes/shop.rb": "resources :orders, only: [:show]\n"},
 "rails engine": RAILS | {"config/routes.rb": "Rails.application.routes.draw do\n  mount Shop::Engine, at: '/nest'\nend\n", "engines/shop/config/routes.rb": "Shop::Engine.routes.draw do\n  resources :orders, only: [:show]\nend\n"},
 "rails relative root": RAILS | {"config/application.rb": "module Shop\n  class Application < Rails::Application\n    config.relative_url_root = '/nest'\n  end\nend\n", "config/routes.rb": "Rails.application.routes.draw do\n  resources :orders, only: [:show]\nend\n"},
 "laravel prefix": {"composer.json": '{"require": {"laravel/framework": "11"}}', "routes/web.php": "<?php\nRoute::prefix('nest')->group(function () {\n    Route::get('/orders/{id}', [OrderController::class, 'show']);\n});\n"},
 "laravel group array": {"composer.json": '{"require": {"laravel/framework": "11"}}', "routes/web.php": "<?php\nRoute::group(['prefix' => 'nest'], function () {\n    Route::get('/orders/{id}', [OrderController::class, 'show']);\n});\n"},
 "laravel api file": {"composer.json": '{"require": {"laravel/framework": "11"}}', "bootstrap/app.php": "<?php\nreturn Application::configure()->withRouting(api: __DIR__.'/../routes/api.php', apiPrefix: 'nest')->create();\n", "routes/api.php": "<?php\nRoute::get('/orders/{id}', [OrderController::class, 'show']);\n"},
 "spring class mapping": {"pom.xml": "<project><dependencies><dependency><artifactId>spring-boot-starter-web</artifactId></dependency></dependencies></project>\n", "src/main/java/shop/Orders.java": "package shop;\n@RestController\n@RequestMapping(\"/nest\")\npublic class Orders {\n  @GetMapping(\"/orders/{id}\")\n  public String one(@PathVariable String id) { return id; }\n}\n"},
 "spring context path": {"pom.xml": "<project><dependencies><dependency><artifactId>spring-boot-starter-web</artifactId></dependency></dependencies></project>\n", "src/main/resources/application.properties": "server.servlet.context-path=/nest\n", "src/main/java/shop/Orders.java": "package shop;\n@RestController\npublic class Orders {\n  @GetMapping(\"/orders/{id}\")\n  public String one(@PathVariable String id) { return id; }\n}\n"},
 "aspnet group": {"shop.csproj": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"></Project>\n", "Program.cs": "var app = builder.Build();\nvar inner = app.MapGroup(\"/nest\");\ninner.MapGet(\"/orders/{id}\", (int id) => id);\napp.Run();\n"},
 "aspnet path base": {"shop.csproj": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"></Project>\n", "Program.cs": "var app = builder.Build();\napp.UsePathBase(\"/nest\");\napp.MapGet(\"/orders/{id}\", (int id) => id);\napp.Run();\n"},
 "gin, a base of a flag": {"go.mod": "module shop\nrequire github.com/gin-gonic/gin v1.0.0\n", "main.go": "package main\n\nimport \"github.com/gin-gonic/gin\"\n\nfunc main() {\n\tr := gin.Default()\n\tg := r.Group(*base)\n\tg.GET(\"/orders/:id\", one)\n\tr.Run()\n}\n"},
 "gin, strip prefix around": {"go.mod": "module shop\nrequire github.com/gin-gonic/gin v1.0.0\n", "main.go": "package main\n\nimport (\n\t\"net/http\"\n\n\t\"github.com/gin-gonic/gin\"\n)\n\nfunc main() {\n\tr := gin.Default()\n\tr.GET(\"/orders/:id\", one)\n\thttp.ListenAndServe(\":1\", http.StripPrefix(\"/nest\", r))\n}\n"},
 "axum nest_service": {"Cargo.toml": "[package]\nname = \"shop\"\n[dependencies]\naxum = \"0.8\"\n", "src/main.rs": "use axum::{routing::get, Router};\n#[tokio::main]\nasync fn main() {\n    let inner = Router::new().route(\"/orders/{id}\", get(one));\n    let app = Router::new().nest_service(\"/nest\", inner);\n    axum::serve(listener, app).await.unwrap();\n}\n"},
 "axum nest of a name": {"Cargo.toml": "[package]\nname = \"shop\"\n[dependencies]\naxum = \"0.8\"\n", "src/main.rs": "use axum::{routing::get, Router};\n#[tokio::main]\nasync fn main() {\n    let inner = Router::new().route(\"/orders/{id}\", get(one));\n    let app = Router::new().nest(&config.base, inner);\n    axum::serve(listener, app).await.unwrap();\n}\n"},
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
