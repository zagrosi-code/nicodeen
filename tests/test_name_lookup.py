"""Which function a name leads to: the one that the project's own imports, exports and types name, and never a neighbour that is only called the same."""

import re

import pytest
from adopt_support import forge
from test_undo import write

PACKAGE = {"package.json": '{"name": "shop", "type": "module", "dependencies": {"express": "4"}}'}
OPEN = "export async function remove(req, res) {\n  await db.users.delete(req.params.id);\n}\n"
# Beside the caller stands a function of the same name that does ask who is calling.
BESIDE = {"src/orders.ts": "import { requireUser } from './auth';\nexport async function remove(req, res) {\n  await requireUser(req);\n}\n"}
PY_OPEN = "def remove(request, id):\n    User.objects.get(pk=id).delete()\n"
PY_BESIDE = {"shop/orders.py": "@login_required\ndef remove(request, id):\n    pass\n", "shop/__init__.py": ""}
GO_OPEN = "type Handler struct{ db *DB }\n\nfunc New(db *DB) *Handler { return &Handler{db} }\n\nfunc (h *Handler) Remove(c *gin.Context) {\n\th.db.Delete(1)\n}\n"
GO_BESIDE = {"go.mod": "module shop\n", "orders.go": "package main\n\ntype Orders struct{ db *DB }\n\nfunc (o *Orders) Remove(c *gin.Context) {\n\trequireUser(c)\n}\n"}


def script(imported: str, use: str = "remove", **files: str) -> dict[str, str]:
    return {**PACKAGE, **BESIDE, "src/app.ts": f"{imported}\nconst app = express();\napp.delete('/admin/:id', {use});\n", **files}


def python(imported: str, use: str = "remove", **files: str) -> dict[str, str]:
    return {**PY_BESIDE, "shop/urls.py": f"{imported}\n\nurlpatterns = [path('admin/<int:id>/', {use})]\n", **files}


def go(body: str, use: str, **files: str) -> dict[str, str]:
    return {**GO_BESIDE, "main.go": f'package main\n\nimport "shop/admin"\n\n{body}\n\tr := gin.New()\n\tr.DELETE("/admin/:id", {use})\n}}\n', "admin/admin.go": f"package admin\n\n{GO_OPEN}", **files}


FOLLOWED = {
    "a file, with the ending it is built to": script("import { remove } from './admin/admin.js';", **{"src/admin/admin.ts": OPEN}),
    "a folder": script("import { remove } from './admin';", **{"src/admin/index.ts": OPEN}),
    "a folder's index, spelled out": script("import { remove } from './admin/index.js';", **{"src/admin/index.ts": OPEN}),
    "require": script("const { remove } = require('./admin/index');", **{"src/admin/index.js": "exports.remove = async (req, res) => {\n  await db.users.delete(1);\n};\n"}),
    "one export of what is required": script("const drop = require('./admin').remove;", "drop", **{"src/admin.js": "const wipe = (req, res) => db.wipe();\nmodule.exports = { remove: wipe };\n"}),
    "a file that hands on all of another": script("import { remove } from './admin';", **{"src/admin/index.ts": "export * from './remove.js';\n", "src/admin/remove.ts": OPEN}),
    "two that hand on each other": script("import { remove } from './admin';", **{"src/admin/index.ts": "export * from './all';\n", "src/admin/all.ts": "export * from './index';\nexport * from './remove';\n", "src/admin/remove.ts": OPEN}),
    "another name on the way": script("import { removeUser as drop } from './admin';", "drop", **{"src/admin/index.ts": "export { remove as removeUser } from './remove';\n", "src/admin/remove.ts": OPEN}),
    "a name of the export alone": script("import { drop } from './admin';", "drop", **{"src/admin.ts": f"{OPEN.removeprefix('export ')}\nexport {{ remove as drop }};\n"}),
    "a path of tsconfig.json": script("import { remove } from '@app/admin/admin';", **{"tsconfig.json": '{\n  // where the code lies\n  "compilerOptions": { "baseUrl": ".", "paths": { "@app/*": ["src/*"], } },\n}\n', "src/admin/admin.ts": OPEN}),
    "one that tsconfig.json takes from another": script("import { remove } from '@app/admin';", **{"tsconfig.json": '{"extends": "./base"}', "base.json": "{}", "tsconfig.base.json": '{"compilerOptions": {"paths": {"@app/*": ["src/*"]}}}', "src/admin.ts": OPEN}),
    "an import of package.json": script("import { remove } from '#admin';", **{"package.json": '{"imports": {"#admin": {"default": "./src/admin/admin.js"}}, "dependencies": {"express": "4"}}', "src/admin/admin.ts": OPEN}),
    "the folder from which paths begin": script("import { remove } from 'admin/admin';", **{"tsconfig.json": '{"compilerOptions": {"baseUrl": "src"}}', "src/admin/admin.ts": OPEN}),
    "a package of the workspace": script("import { remove } from '@shop/admin';", **{"libs/admin/package.json": '{"name": "@shop/admin", "main": "dist/index.js"}', "libs/admin/src/index.ts": "export * from './remove';\n", "libs/admin/src/remove.ts": OPEN}),
    "a part of such a package": script("import { remove } from '@shop/admin/users';", **{"libs/admin/package.json": '{"name": "@shop/admin", "exports": {"./users": {"import": "./dist/users.js"}}}', "libs/admin/src/users.ts": OPEN}),
    "what a function hands back": script("import { makeAdmin } from './admin';\nconst { remove } = makeAdmin(db);", **{"src/admin.ts": "export const makeAdmin = (db) => ({\n  async remove(req, res) {\n    await db.users.delete(1);\n  },\n});\n"}),
    "a method of an object": script("import admin from './admin';\nconst users = new admin.Users(db);", "users.remove", **{"src/admin.ts": "class Users {\n  remove(req, res) {\n    db.users.delete(1);\n  }\n}\nexport default { Users };\n"}),
    "a method of the class above": script("import { Users } from './admin';\nconst users = new Users(db);", "users.remove", **{"src/admin.ts": "class All {\n  remove = async (req, res) => {\n    db.users.delete(1);\n  };\n}\nexport class Users extends All {}\n"}),
    "a module of Python": python("from shop.admin.views import remove", **{"shop/admin/views.py": PY_OPEN}),
    "a package of Python that hands it on": python("from shop.admin import remove", **{"shop/admin/__init__.py": "from .views import remove\n", "shop/admin/views.py": PY_OPEN}),
    "a package under its own name": python("from . import admin", "admin.remove", **{"shop/admin/__init__.py": "from .views import *\n", "shop/admin/views.py": PY_OPEN}),
    "a module by its whole path": python("import shop.admin.views", "shop.admin.views.remove", **{"shop/admin/views.py": PY_OPEN}),
    "two modules in one import": python("import os, shop.admin.views as users", "users.remove", **{"shop/admin/views.py": PY_OPEN}),
    "a folder for the code": {f"src/{name}": text for name, text in python("from shop.admin.views import remove", **{"shop/admin/views.py": PY_OPEN}).items()},
    "a field of another package's type": go("type Server struct {\n\tadmin  *admin.Handler\n\torders *Orders\n}\n\nfunc (s *Server) routes() {", "s.admin.Remove"),
    "a field that another file declares": go("func (s *Server) routes() {", "s.admin.Remove", **{"server.go": 'package main\n\nimport "shop/admin"\n\ntype Server struct {\n\tadmin  *admin.Handler\n\torders *Orders\n}\n'}),
    "what New hands back": go("func main() {\n\th := admin.New(db)", "h.Remove"),
    "New and its method in one": go("func main() {", "admin.New(db).Remove"),
    "a parameter": go("func routes(h *admin.Handler) {", "h.Remove"),
    "a value of the type": go("func main() {\n\th := &admin.Handler{db}", "h.Remove"),
    "a type within a type": go("type Admin struct {\n\t*admin.Handler\n}\n\nfunc main() {\n\th := Admin{}", "h.Remove")}


@pytest.mark.parametrize("case", FOLLOWED)
def test_a_name_leads_where_the_project_says(tmp_path, case):
    write(tmp_path, FOLLOWED[case])
    [door] = forge.security_scan.scan(tmp_path)[0]["doors"]
    assert (door["check"], door.get("not_found")) == (None, None)


@pytest.mark.parametrize("files,name", [
    (script("import { remove } from 'some-package';"), "remove"), (script("import { remove } from './gone';"), "remove"), (script(""), "remove"),
    (script("import * as admin from 'some-package/admin';", "admin.remove"), "admin.remove"), (script("const { remove } = makeAdmin(db);"), "remove"),
    (python("from some_package.views import remove"), "remove"), (python(""), "remove"), (python("import orders", "orders.remove", **{"requirements.txt": "orders==2.0\n"}), "orders.remove"),
    (go("func main() {\n\th := other.New(db)", "h.Remove"), "h.Remove"), (go("func main() {", "other.Remove"), "other.Remove"), (go("func main() {", "Remove"), "Remove")])
def test_a_name_that_the_project_does_not_explain_leads_nowhere(tmp_path, files, name):
    """The function beside it asks who is calling, which says nothing about the one that is meant."""
    write(tmp_path, files)
    [door] = forge.security_scan.scan(tmp_path)[0]["doors"]
    assert (door["check"], door["not_found"]) == (None, name)


ASKS = "if (!req.user) return res.status(401).end();"
GIN = "package main\n\nimport \"github.com/gin-gonic/gin\"\n\n"
GO_ASKS = "(c *gin.Context) {\n\tif c.GetHeader(\"Authorization\") == \"\" {\n\t\tc.AbortWithStatus(401)\n\t}\n}\n"


def js(**files: str) -> dict[str, str]:
    """An Express application whose files are named without their ending: `orders` is src/orders.ts."""
    return PACKAGE | {f"src/{name.replace('__', '/')}.ts": text for name, text in files.items()}


# Two functions of one name, only one of which asks who is calling. What each address says: whether its function asks, or the name whose function nothing in the project shows.
TWO_OF_A_NAME = {
    "a parameter of each function": (
        js(routes="import { Admin } from './admin';\nimport type { Orders } from './orders';\nexport function adminRoutes(app, c: Admin) {\n  app.get('/admin', c.list);\n}\nexport const orderRoutes = (app, c: Orders) => {\n  app.get('/orders', c.list);\n};\n",
           admin=f"export class Admin {{\n  list = (req, res) => {{ {ASKS} }};\n}}\n", orders="export class Orders {\n  list = (req, res) => { res.json([]); };\n}\n"),
        {"/admin": True, "/orders": False}),
    "a field that each class is given": (
        js(routes="import { Admin } from './admin';\nimport { Orders } from './orders';\nexport class AdminRoutes {\n  constructor(private readonly c: Admin) {\n    router.get('/admin', this.c.list);\n  }\n}\n"
                  "export class OrderRoutes {\n  constructor(private readonly c: Orders) {\n    router.get('/orders', this.c.list);\n  }\n}\n",
           admin=f"export class Admin {{\n  list = (req, res) => {{ {ASKS} }};\n}}\n", orders="export class Orders {\n  list = (req, res) => { res.json([]); };\n}\n"),
        {"/admin": True, "/orders": False}),
    "a parameter of each function in Python": (
        {"shop/__init__.py": "", "shop/users.py": "class Users:\n    async def list(self, request):\n        if not request.state.user:\n            raise HTTPException(status_code=401)\n", "shop/orders.py": "class Orders:\n    async def list(self):\n        return []\n",
         "shop/routes.py": "from fastapi import FastAPI\nfrom shop.users import Users\nfrom shop.orders import Orders\n\ndef user_routes(app: FastAPI, c: Users = Users()):\n    app.add_api_route('/users', c.list, methods=['GET'])\n\n"
                           "def order_routes(app: FastAPI, c: Orders = Orders()):\n    app.add_api_route('/orders', c.list, methods=['GET'])\n"},
        {"/users": True, "/orders": False}),
    "a variable of each function": (
        js(routes="const { Users } = require('./users');\nexports.userRoutes = (app) => {\n  const handler = new Users();\n  app.get('/users', handler.list);\n};\nexports.orderRoutes = (app) => {\n  const handler = container.resolve('orders');\n  app.get('/orders', handler.list);\n};\n",
           users=f"class Users {{\n  list(req, res) {{ {ASKS} }}\n}}\nmodule.exports = {{ Users }};\n"),
        {"/users": True, "/orders": "handler.list"}),
    "what each function requires": (
        js(routes="exports.users = (app) => {\n  const { list } = require('./users');\n  app.get('/users', list);\n};\nexports.orders = (app) => {\n  const { list } = require('./orders');\n  app.get('/orders', list);\n};\n",
           users="exports.list = (req, res) => res.json([]);\n", orders=f"exports.list = (req, res) => {{ {ASKS} }};\n"),
        {"/users": False, "/orders": True}),
    "a function that a module keeps for itself": (
        js(app="import { getUser } from './users';\napp.get('/users/:id', getUser);\n", users__index="export * from './session';\nexport * from './people';\n",
           users__session=f"const getUser = (req, res) => {{ {ASKS} }};\nexport const signOut = (req, res) => getUser(req, res);\n", users__people="export const getUser = (req, res) => res.json(db.one(req.params.id));\n"),
        {"/users/:id": False}),
    "a function that its module hands out bare and, in an object, behind a check": (
        js(app="import { remove } from './orders';\napp.delete('/orders/:id', remove);\n",
           orders=f"const requireUser = (next) => (req, res) => {{ {ASKS} next(req, res); }};\nexport async function remove(req, res) {{\n  await db.orders.delete(1);\n}}\nexport default {{ remove: requireUser(remove) }};\n"),
        {"/orders/:id": False}),
    "an import that is only a comment": (
        js(app="import { list } from './open';\n// import { list } from './closed';\napp.get('/orders', list);\n", open="export function list(req, res) { res.json([]); }\n", closed=f"export function list(req, res) {{ {ASKS} }}\n"),
        {"/orders": False}),
    "a method that a class takes from the one above it": (
        js(orders=f"import {{ Base }} from './base';\nconst admin = {{\n  list(req, res) {{ {ASKS} }},\n}};\nexport class Orders extends Base {{\n  constructor() {{\n    super();\n    router.get('/orders', this.list);\n    router.get('/admin', admin.list);\n  }}\n}}\n",
           base="export class Base {\n  list = (req, res) => { res.json([]); };\n}\n"),
        {"/orders": False, "/admin": True}),
    "a value that only holds under a condition": (
        js(app="import { closed, open } from './orders';\nlet list = closed;\nif (process.env.DEMO) list = open;\napp.get('/orders', list);\n", orders=f"export const open = (req, res) => res.json([]);\nexport const closed = (req, res) => {{ {ASKS} }};\n"),
        {"/orders": "list"}),
    "two values that Go gives at once": (
        {"go.mod": "module shop\n", "main.go": f'{GIN}func main() {{\n\tr := gin.New()\n\tusers, orders := NewUsers(), NewOrders()\n\tr.GET("/users", users.List)\n\tr.GET("/orders", orders.List)\n}}\n\ntype Users struct{{}}\ntype Orders struct{{}}\n\n'
                   f"func NewUsers() *Users {{ return &Users{{}} }}\nfunc NewOrders() *Orders {{ return &Orders{{}} }}\n\nfunc (h *Users) List{GO_ASKS}\nfunc (h *Orders) List(c *gin.Context) {{ c.JSON(200, nil) }}\n"},
        {"/users": True, "/orders": False}),
    "a variable of Go that another package makes": (
        {"go.mod": "module shop\n", "main.go": 'package main\n\nimport (\n\t"github.com/gin-gonic/gin"\n\t"shop/users"\n\t"example.com/other/orders"\n)\n\nfunc main() {\n\tr := gin.New()\n\t{\n\t\th := users.New()\n\t\tr.GET("/users", h.List)\n\t}\n\t{\n\t\th := orders.New()\n\t\tr.GET("/orders", h.List)\n\t}\n}\n',
         "users/users.go": f'package users\n\nimport "github.com/gin-gonic/gin"\n\ntype API struct{{}}\n\nfunc New() *API {{ return &API{{}} }}\n\nfunc (h *API) List{GO_ASKS}'},
        {"/users": True, "/orders": "h.List"}),
    "a parameter of Go beside a function": (
        {"go.mod": "module shop\n", "main.go": f'{GIN}func main() {{\n\tr := gin.New()\n\tadd(r, open)\n\tr.GET("/admin", list)\n}}\n\nfunc add(r *gin.Engine, list gin.HandlerFunc) {{\n\tr.GET("/orders", list)\n}}\n\nfunc open(c *gin.Context) {{ c.JSON(200, nil) }}\n\nfunc list{GO_ASKS}'},
        {"/admin": True, "/orders": "list"}),
    "a method of Rust beside a function": (
        {"Cargo.toml": '[package]\nname = "shop"\n[dependencies]\naxum = "0.8"\n', "src/handlers.rs": "pub async fn list() -> &'static str { \"orders\" }\n",
         "src/main.rs": "mod handlers;\nuse axum::{routing::get, Router};\nuse crate::handlers::*;\n\nstruct Admin;\n\nimpl Admin {\n    async fn list(user: Option<User>) -> StatusCode {\n        if user.is_none() { return StatusCode::UNAUTHORIZED; }\n        StatusCode::OK\n    }\n}\n\n"
                        "async fn main() {\n    let app = Router::new().route(\"/orders\", get(list)).route(\"/admin\", get(Admin::list));\n}\n"},
        {"/orders": False, "/admin": True}),
}


@pytest.mark.parametrize("case", TWO_OF_A_NAME)
def test_a_name_means_what_it_stands_for_where_it_is_used(tmp_path, case):
    files, expected = TWO_OF_A_NAME[case]
    write(tmp_path, files)
    assert {door["path"]: door.get("not_found") or bool(door["check"]) for door in forge.security_scan.scan(tmp_path)[0]["doors"]} == expected


# A name marked with @@, and the place that gives it its value with >><<, if one does.
IN_FORCE = {
    "the closest block": (".ts", "const list = 1;\nfunction a() {\n  const >>list<< = 2;\n  use(@@list);\n}\n"),
    "the file, behind that block": (".ts", "const >>list<< = 1;\nfunction a() {\n  const list = 2;\n}\nuse(@@list);\n"),
    "the last before it": (".py", "handler = open\n>>handler<< = wrap(closed)\nuse(@@handler)\nhandler = other\n"),
    "what a value names itself stood for before": (".ts", "import { >>list<< } from './orders';\nfunction a() {}\nlist = wrap(@@list);\n"),
    "a parameter with a type": (".ts", "import { list } from './orders';\nconst add = (app, >>list<<: Handler) => {\n  app.get('/', @@list);\n};\n"),
    "a parameter that has a value of its own": (".py", "from shop import orders\n\ndef add(app, >>orders<<: Orders = Orders()):\n    app.route(@@orders)\n"),
    "what a loop takes in turn": (".ts", "import { router } from './shop';\nfor (const >>router<< of all) app.use(@@router);\n"),
    "an entry of the same name": (".ts", "import { >>list<< } from './orders';\nconst routes = { list: open };\nuse(@@list);\n"),
    "a function behind its use": (".ts", "app.register(@@orders);\nasync function >>orders<<(app) {}\n"),
    "Go's variable in front of its package": (".go", 'import "shop/orders"\nfunc main() {\n\t>>orders<< := orders.New()\n\tr.GET("/", @@orders.List)\n}\n'),
    "Go's package before that variable": (".go", 'import "shop/orders"\nfunc main() {\n\torders := @@orders.New()\n}\n'),
    "a variable that only a header has": (".go", "func a(>>user<< *User) {\n\tif user := find(); user != nil {\n\t}\n\tuse(@@user)\n}\n"),
}


@pytest.mark.parametrize("case", IN_FORCE)
def test_the_binding_in_force_decides(case):
    suffix, marked = IN_FORCE[case]
    used, given = re.sub(">>|<<", "", marked), re.sub("@@|<<", "", marked)
    code, at = forge.scanned_code.Code(used.replace("@@", ""), suffix), used.index("@@")
    found = forge.constants.in_force(code, re.match(r"\w+", code.text[at:])[0], at)
    assert (found[1] if found else -1) == given.find(">>")
