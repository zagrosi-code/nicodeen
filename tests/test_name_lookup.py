"""Which function a name leads to: the one that the project's own imports, exports and types name, and never a neighbour that is only called the same."""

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
