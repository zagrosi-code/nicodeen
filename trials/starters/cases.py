"""The usual starters with classes. Each has the addresses that a caller uses. Wrong and certain is a fault; how many stay certain is what a user sees."""
import sys, tempfile, shutil
from pathlib import Path
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]; sys.dont_write_bytecode = True
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
EX = '{"name": "shop", "dependencies": {"express": "5", "typescript": "5"}}'
CASES = {
    "express, list of route objects": ({"package.json": EX,
        "src/server.ts": "import App from './app';\nimport IndexRoute from './routes/index.route';\nimport UsersRoute from './routes/users.route';\nconst app = new App([new IndexRoute(), new UsersRoute()]);\napp.listen();\n",
        "src/app.ts": "import express from 'express';\nimport { Routes } from './interfaces/routes.interface';\nclass App {\n  public app: express.Application;\n  constructor(routes: Routes[]) {\n    this.app = express();\n    this.initializeRoutes(routes);\n  }\n  public listen() { this.app.listen(3000); }\n  private initializeRoutes(routes: Routes[]) {\n    routes.forEach(route => {\n      this.app.use('/', route.router);\n    });\n  }\n}\nexport default App;\n",
        "src/interfaces/routes.interface.ts": "import { Router } from 'express';\nexport interface Routes { path?: string; router: Router; }\n",
        "src/routes/index.route.ts": "import { Router } from 'express';\nclass IndexRoute {\n  public path = '/';\n  public router = Router();\n  constructor() { this.initializeRoutes(); }\n  private initializeRoutes() { this.router.get(`${this.path}`, index); }\n}\nexport default IndexRoute;\n",
        "src/routes/users.route.ts": "import { Router } from 'express';\nclass UsersRoute {\n  public path = '/users';\n  public router = Router();\n  constructor() { this.initializeRoutes(); }\n  private initializeRoutes() {\n    this.router.get(`${this.path}`, list);\n    this.router.get(`${this.path}/:id(\\\\d+)`, one);\n    this.router.post(`${this.path}`, create);\n  }\n}\nexport default UsersRoute;\n"}, {"/", "/users", "/users/:id(\\\\d+)", "/users/:id"}),
    "express, new Routes().router": ({"package.json": EX,
        "src/app.ts": "import express, { Application } from 'express';\nimport { UserRoutes } from './routes/user.routes';\nimport { OrderRoutes } from './routes/order.routes';\nexport class App {\n  public app: Application;\n  constructor() {\n    this.app = express();\n    this.middlewares();\n    this.routes();\n  }\n  private middlewares(): void { this.app.use(express.json()); }\n  private routes(): void {\n    this.app.use('/api/v1/users', new UserRoutes().router);\n    this.app.use('/api/v1/orders', new OrderRoutes().router);\n    this.app.get('/health', ok);\n  }\n}\n",
        "src/index.ts": "import { App } from './app';\nconst { app } = new App();\napp.listen(3000);\n",
        "src/routes/user.routes.ts": "import { Router } from 'express';\nexport class UserRoutes {\n  public router: Router;\n  constructor() {\n    this.router = Router();\n    this.routes();\n  }\n  routes() {\n    this.router.get('/', list);\n    this.router.get('/:id', one);\n  }\n}\n",
        "src/routes/order.routes.ts": "import { Router } from 'express';\nexport class OrderRoutes {\n  public router: Router;\n  constructor() {\n    this.router = Router();\n    this.routes();\n  }\n  routes() { this.router.post('/', create); }\n}\n"}, {"/api/v1/users/", "/api/v1/users", "/api/v1/users/:id", "/api/v1/orders/", "/api/v1/orders", "/health"}),
    "express, exported instances": ({"package.json": EX,
        "src/app.ts": "import express from 'express';\nimport userRoutes from './routes/user';\nimport orderRoutes from './routes/order';\nclass App {\n  app = express();\n  constructor() {\n    this.app.use('/users', userRoutes.router);\n    this.app.use('/orders', orderRoutes.router);\n  }\n}\nexport default new App().app;\n",
        "src/server.ts": "import app from './app';\napp.listen(3000);\n", "src/routes/user.ts": "import { Router } from 'express';\nclass UserRoutes {\n  router = Router();\n  constructor() { this.router.get('/:id', one); }\n}\nexport default new UserRoutes();\n",
        "src/routes/order.ts": "import { Router } from 'express';\nclass OrderRoutes {\n  router = Router();\n  constructor() { this.router.get('/:id', one); }\n}\nexport default new OrderRoutes();\n"}, {"/users/:id", "/orders/:id"}),
    "express, base class of routes": ({"package.json": EX,
        "src/app.ts": "import express from 'express';\nimport { UserRoutes } from './user.routes';\nconst app = express();\napp.use('/users', new UserRoutes().router);\napp.listen(3000);\n",
        "src/base.routes.ts": "import { Router } from 'express';\nexport abstract class BaseRoutes {\n  public router: Router;\n  constructor() {\n    this.router = Router();\n    this.init();\n  }\n  abstract init(): void;\n}\n",
        "src/user.routes.ts": "import { BaseRoutes } from './base.routes';\nexport class UserRoutes extends BaseRoutes {\n  init(): void {\n    this.router.get('/:id', one);\n  }\n}\n"}, {"/users/:id"}),
    "express, getter of the router": ({"package.json": EX,
        "src/app.ts": "import express from 'express';\nimport { UserRoutes } from './user.routes';\nimport { AppRoutes } from './routes';\nconst app = express();\napp.use(AppRoutes.routes);\napp.listen(3000);\n",
        "src/routes.ts": "import { Router } from 'express';\nimport { UserRoutes } from './user.routes';\nexport class AppRoutes {\n  static get routes(): Router {\n    const router = Router();\n    router.use('/api/users', UserRoutes.routes);\n    return router;\n  }\n}\n",
        "src/user.routes.ts": "import { Router } from 'express';\nexport class UserRoutes {\n  static get routes(): Router {\n    const router = Router();\n    router.get('/:id', one);\n    return router;\n  }\n}\n"}, {"/api/users/:id"}),
    "express, controllers in a list": ({"package.json": EX,
        "src/main.ts": "import express from 'express';\nimport { OrdersController } from './orders.controller';\nimport { UsersController } from './users.controller';\nconst app = express();\nconst controllers = [new OrdersController(), new UsersController()];\nfor (const controller of controllers) app.use('/api', controller.router);\napp.listen(3000);\n",
        "src/orders.controller.ts": "import { Router } from 'express';\nexport class OrdersController {\n  readonly router = Router();\n  constructor() { this.router.get('/orders/:id', this.one); }\n  one = (req, res) => res.json({});\n}\n",
        "src/users.controller.ts": "import { Router } from 'express';\nexport class UsersController {\n  readonly router = Router();\n  constructor() { this.router.get('/users/:id', this.one); }\n  one = (req, res) => res.json({});\n}\n"}, {"/api/orders/:id", "/api/users/:id"}),
    "fastify, class": ({"package.json": '{"dependencies": {"fastify": "5"}}',
        "src/server.ts": "import Fastify, { FastifyInstance } from 'fastify';\nimport orders from './orders';\nclass Server {\n  private server: FastifyInstance;\n  constructor() {\n    this.server = Fastify();\n    this.server.register(orders, { prefix: '/orders' });\n    this.server.get('/health', ok);\n  }\n  start() { return this.server.listen({ port: 3000 }); }\n}\nnew Server().start();\n",
        "src/orders.ts": "import { FastifyInstance } from 'fastify';\nexport default async function orders(app: FastifyInstance) {\n  app.get('/:id', one);\n}\n"}, {"/orders/:id", "/health"}),
    "hono, class": ({"package.json": '{"dependencies": {"hono": "4"}}',
        "src/index.ts": "import { Hono } from 'hono';\nimport { OrdersApi } from './orders';\nconst app = new Hono();\napp.route('/orders', new OrdersApi().app);\nexport default app;\n",
        "src/orders.ts": "import { Hono } from 'hono';\nexport class OrdersApi {\n  readonly app = new Hono();\n  constructor() {\n    this.app.get('/:id', (c) => c.json({}));\n  }\n}\n"}, {"/orders/:id"}),
    "koa, class": ({"package.json": '{"dependencies": {"koa": "3", "@koa/router": "13"}}',
        "src/app.js": "const Koa = require('koa');\nconst { OrderRoutes } = require('./orders');\nclass Server {\n  constructor() {\n    this.app = new Koa();\n    this.app.use(new OrderRoutes().router.routes());\n  }\n}\nnew Server().app.listen(3000);\n",
        "src/orders.js": "const Router = require('@koa/router');\nclass OrderRoutes {\n  constructor() {\n    this.router = new Router({ prefix: '/orders' });\n    this.router.get('/:id', one);\n  }\n}\nmodule.exports = { OrderRoutes };\n"}, {"/orders/:id"}),
    "fastapi, class": ({"pyproject.toml": '[project]\nname = "shop"\ndependencies = ["fastapi"]\n', "shop/__init__.py": "",
        "shop/main.py": "from fastapi import FastAPI\nfrom shop.orders import OrdersApi\n\n\nclass Server:\n    def __init__(self):\n        self.app = FastAPI()\n        self.app.include_router(OrdersApi().router, prefix='/api')\n        self.app.add_api_route('/health', self.health)\n\n    def health(self): ...\n\n\napp = Server().app\n",
        "shop/orders.py": "from fastapi import APIRouter\n\n\nclass OrdersApi:\n    def __init__(self):\n        self.router = APIRouter(prefix='/orders')\n        self.router.add_api_route('/{id}', self.one, methods=['GET'])\n\n    def one(self, id): ...\n"}, {"/api/orders/{id}", "/health"}),
    "flask, class": ({"pyproject.toml": '[project]\nname = "shop"\ndependencies = ["flask"]\n', "shop/__init__.py": "",
        "shop/server.py": "from flask import Flask\nfrom shop.orders import orders\n\n\nclass Server:\n    def __init__(self):\n        self.app = Flask(__name__)\n        self.app.register_blueprint(orders, url_prefix='/orders')\n        self.app.add_url_rule('/health', view_func=self.health)\n\n    def health(self): ...\n\n\nif __name__ == '__main__':\n    Server().app.run()\n",
        "shop/orders.py": "from flask import Blueprint\norders = Blueprint('orders', __name__)\n\n\n@orders.get('/<int:id>')\ndef one(id): ...\n"}, {"/orders/<int:id>", "/health"}),
}
total = wrong = sure = 0
for name, (files, right) in CASES.items():
    place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent))
    for file, text in files.items(): (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text, encoding="utf-8")
    _, ways, gaps = adopt_ways.find(place); shutil.rmtree(place)
    found = [(way.name.split(" ", 1)[1].split(" in ")[0], way.unsure) for way in ways if way.kind == "route"]
    bad = [one for one, unsure in found if not unsure and one not in right]
    total += len(found); wrong += len(bad); sure += sum(not unsure for _, unsure in found)
    print("WRONG" if bad else "     ", f"{name:34}", [f"{one}{' ?' if unsure else ''}" for one, unsure in found], [gap[:90] for gap in gaps] if "-v" in sys.argv else "")
print(total, "routes,", sure, "certain,", wrong, "wrong")
