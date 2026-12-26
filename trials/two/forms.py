"""Programs in which one thing holds two routers, hands on another's, or stands beside something of its name. What answers where is found out by running them."""
import itertools
PACKAGE = '{"name": "shop", "type": "module", "dependencies": {"express": "5"}}'
ME, STATS = "{0}.get('/me', one);", "{0}.get('/stats', list);"

# Where two routers are held: the file, how it is brought in, what gives the object, and the class where it is one.
def held(a, b, make):
    me, stats = ME.format, STATS.format
    top = "import express, { Router } from 'express';\n"
    klass = lambda body: (top + f"export class Users {{\n{body}}}\n", "import { Users } from './users';\n", "new Users()", "Users")
    plain = lambda text, given="users": (top + text, f"import {{ {given.partition('(')[0]} }} from './users';\n", given, "")
    return {
        "fields": klass(f"  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    {me('this.' + a)}\n    {stats('this.' + b)}\n  }}\n"),
        "constructor": klass(f"  constructor() {{\n    this.{a} = {make};\n    this.{b} = {make};\n    {me('this.' + a)}\n    {stats('this.' + b)}\n  }}\n"),
        "typed": klass(f"  public {a}: Router;\n  public {b}: Router;\n  constructor() {{\n    this.{a} = {make};\n    this.{b} = {make};\n    {me('this.' + a)}\n    {stats('this.' + b)}\n  }}\n"),
        "locals": klass(f"  constructor() {{\n    const first = {make};\n    {me('first')}\n    const second = {make};\n    {stats('second')}\n    this.{a} = first;\n    this.{b} = second;\n  }}\n"),
        "same locals": klass(f"  constructor() {{\n    const {a} = {make};\n    const {b} = {make};\n    {me(a)}\n    {stats(b)}\n    this.{a} = {a};\n    this.{b} = {b};\n  }}\n"),
        "crossed locals": klass(f"  constructor() {{\n    const {a} = {make};\n    const {b} = {make};\n    {stats(a)}\n    {me(b)}\n    this.{a} = {b};\n    this.{b} = {a};\n  }}\n"),
        "static fields": (top + f"export class Users {{\n  static {a} = {make};\n  static {b} = {make};\n  static {{\n    {me('Users.' + a)}\n    {stats('Users.' + b)}\n  }}\n}}\n", "import { Users } from './users';\n", "Users", ""),
        "static this": (top + f"export class Users {{\n  static {a} = {make};\n  static {b} = {make};\n  static {{\n    {me('this.' + a)}\n    {stats('this.' + b)}\n  }}\n}}\n", "import { Users } from './users';\n", "Users", ""),
        "static and own": (top + f"export class Users {{\n  static {a} = {make};\n  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    {me('this.' + a)}\n    {stats('Users.' + a)}\n    this.{b} = Users.{a};\n  }}\n}}\n", "import { Users } from './users';\n", "new Users()", "Users"),
        "private with getters": klass(f"  #first = {make};\n  #second = {make};\n  constructor() {{\n    {me('this.#first')}\n    {stats('this.#second')}\n  }}\n  get {a}() {{ return this.#first; }}\n  get {b}() {{ return this.#second; }}\n"),
        "underscored with getters": klass(f"  private _{a} = {make};\n  private _{b} = {make};\n  constructor() {{\n    {me('this._' + a)}\n    {stats('this._' + b)}\n  }}\n  get {a}() {{ return this._{a}; }}\n  get {b}() {{ return this._{b}; }}\n"),
        "getters that make": klass(f"  get {a}() {{\n    const router = {make};\n    {me('router')}\n    return router;\n  }}\n  get {b}() {{\n    const router = {make};\n    {stats('router')}\n    return router;\n  }}\n"),
        "static getters": (top + f"export class Users {{\n  static get {a}() {{\n    const router = {make};\n    {me('router')}\n    return router;\n  }}\n  static get {b}() {{\n    const router = {make};\n    {stats('router')}\n    return router;\n  }}\n}}\n", "import { Users } from './users';\n", "Users", ""),
        "methods": klass(f"  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    this.first();\n    this.second();\n  }}\n  first() {{ {me('this.' + a)} }}\n  second() {{ {stats('this.' + b)} }}\n"),
        "given to functions": (top + f"function addFirst(on) {{ {me('on')} }}\nfunction addSecond(on) {{ {stats('on')} }}\nexport class Users {{\n  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    addFirst(this.{a});\n    addSecond(this.{b});\n  }}\n}}\n", "import { Users } from './users';\n", "new Users()", "Users"),
        "other names": klass(f"  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    const first = this.{a};\n    {me('first')}\n    const {{ {b}: second }} = this;\n    {stats('second')}\n  }}\n"),
        "chained": klass(f"  {a} = {make}.get('/me', one);\n  {b} = {make}.get('/stats', list);\n"),
        "arrow": klass(f"  {a} = {make};\n  {b} = {make};\n  start = () => {{\n    {me('this.' + a)}\n    {stats('this.' + b)}\n  }};\n  constructor() {{ this.start(); }}\n"),
        "one on the other": klass(f"  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    {me('this.' + a)}\n    {stats('this.' + b)}\n    this.{a}.use('/inner', this.{b});\n  }}\n"),
        "base class": (top + f"class Base {{\n  {a} = {make};\n  constructor() {{ {me('this.' + a)} }}\n}}\nexport class Users extends Base {{\n  {b} = {make};\n  constructor() {{\n    super();\n    {stats('this.' + b)}\n  }}\n}}\n", "import { Users } from './users';\n", "new Users()", "Users"),
        "swapped below": (top + f"class Base {{\n  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    {me('this.' + a)}\n    {stats('this.' + b)}\n  }}\n}}\nexport class Users extends Base {{\n  constructor() {{\n    super();\n    const kept = this.{a};\n    this.{a} = this.{b};\n    this.{b} = kept;\n  }}\n}}\n", "import { Users } from './users';\n", "new Users()", "Users"),
        "crossed from another": (top + f"class Inner {{\n  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    {stats('this.' + a)}\n    {me('this.' + b)}\n  }}\n}}\nexport class Users {{\n  constructor() {{\n    const inner = new Inner();\n    this.{a} = inner.{b};\n    this.{b} = inner.{a};\n  }}\n}}\n", "import { Users } from './users';\n", "new Users()", "Users"),
        "class expression": (top + f"export const Users = class {{\n  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    {me('this.' + a)}\n    {stats('this.' + b)}\n  }}\n}};\n", "import { Users } from './users';\n", "new Users()", ""),
        "assigned": klass(f"  constructor() {{\n    Object.assign(this, {{ {a}: {make}, {b}: {make} }});\n    {me('this.' + a)}\n    {stats('this.' + b)}\n  }}\n"),
        "one instance": (top + f"class Users {{\n  {a} = {make};\n  {b} = {make};\n  constructor() {{\n    {me('this.' + a)}\n    {stats('this.' + b)}\n  }}\n}}\nexport const users = new Users();\n", "import { users } from './users';\n", "users", ""),
        "routes from outside": (top + f"class Users {{\n  {a} = {make};\n  {b} = {make};\n}}\nexport const users = new Users();\n{me('users.' + a)}\n{stats('users.' + b)}\n", "import { users } from './users';\n", "users", ""),
        "function": plain(f"export function makeUsers() {{\n  const {a} = {make};\n  const {b} = {make};\n  {me(a)}\n  {stats(b)}\n  return {{ {a}, {b} }};\n}}\n", "makeUsers()"),
        "function, other names": plain(f"export function makeUsers() {{\n  const first = {make};\n  const second = {make};\n  {me('first')}\n  {stats('second')}\n  return {{ {a}: first, {b}: second }};\n}}\n", "makeUsers()"),
        "function, crossed": plain(f"export function makeUsers() {{\n  const {a} = {make};\n  const {b} = {make};\n  {stats(a)}\n  {me(b)}\n  return {{ {a}: {b}, {b}: {a} }};\n}}\n", "makeUsers()"),
        "arrow function": plain(f"export const makeUsers = () => {{\n  const {a} = {make};\n  const {b} = {make};\n  {me(a)}\n  {stats(b)}\n  return {{ {a}, {b} }};\n}};\n", "makeUsers()"),
        "function, named object": plain(f"export function makeUsers() {{\n  const users = {{ {a}: {make}, {b}: {make} }};\n  {me('users.' + a)}\n  {stats('users.' + b)}\n  return users;\n}}\n", "makeUsers()"),
        "object": plain(f"export const users = {{ {a}: {make}, {b}: {make} }};\n{me('users.' + a)}\n{stats('users.' + b)}\n"),
        "object of locals": plain(f"const {a} = {make};\nconst {b} = {make};\n{me(a)}\n{stats(b)}\nexport const users = {{ {a}, {b} }};\n"),
        "object, crossed": plain(f"const {a} = {make};\nconst {b} = {make};\n{stats(a)}\n{me(b)}\nexport const users = {{ {a}: {b}, {b}: {a} }};\n"),
        "object filled later": plain(f"export const users: any = {{}};\nusers.{a} = {make};\nusers.{b} = {make};\n{me('users.' + a)}\n{stats('users.' + b)}\n"),
        "object with getters": plain(f"const first = {make};\nconst second = {make};\n{me('first')}\n{stats('second')}\nexport const users = {{ get {a}() {{ return first; }}, get {b}() {{ return second; }} }};\n"),
        "module": (top + f"export const {a} = {make};\nexport const {b} = {make};\n{me(a)}\n{stats(b)}\n", "import * as users from './users';\n", "users", ""),
        "module, renamed": (top + f"const first = {make};\nconst second = {make};\n{me('first')}\n{stats('second')}\nexport {{ first as {a}, second as {b} }};\n", "import * as users from './users';\n", "users", ""),
        "module, crossed": (top + f"const {a} = {make};\nconst {b} = {make};\n{stats(a)}\n{me(b)}\nexport {{ {b} as {a}, {a} as {b} }};\n", "import * as users from './users';\n", "users", ""),
        "default object": (top + f"const {a} = {make};\nconst {b} = {make};\n{me(a)}\n{stats(b)}\nexport default {{ {a}, {b} }};\n", "import users from './users';\n", "users", ""),
        "list with getters": klass(f"  private all = [{make}, {make}];\n  constructor() {{\n    {me('this.all[0]')}\n    {stats('this.all[1]')}\n  }}\n  get {a}() {{ return this.all[0]; }}\n  get {b}() {{ return this.all[1]; }}\n"),
    }

APP, END = "const app = express();\napp.get('/status', ok);\n", "app.listen(3000);\n"
def hangs(a, b, made, kind):
    on = "app" if "app" not in (a, b) else "site"
    first, second = f"{on}.use('/users', {{0}}.{a});\n", f"{on}.use('/admin', {{0}}.{b});\n"
    both, own = first + second, lambda one: one.replace(f"{on}.use", "app.use", 1)
    typed = f": {kind}" if kind else ""
    on = "app" if "app" not in (a, b) else "site"
    APP, END = (one.replace("app.", f"{on}.").replace("const app", f"const {on}") for one in (globals()["APP"], globals()["END"]))
    return {
        "variable": f"{APP}const kept = {made};\n{both.format('kept')}{END}",
        "directly": f"{APP}{both.format(made)}{END}",
        "pattern": f"{APP}const {{ {a}, {b} }} = {made};\n{on}.use('/users', {a});\n{on}.use('/admin', {b});\n{END}",
        "renamed pattern": f"{APP}const {{ {a}: first, {b}: second }} = {made};\n{on}.use('/users', first);\n{on}.use('/admin', second);\n{END}",
        "crossed pattern": f"{APP}const {{ {a}: {b}, {b}: {a} }} = {made};\n{on}.use('/users', {b});\n{on}.use('/admin', {a});\n{END}",
        "picked": f"{APP}const kept = {made};\nconst first = kept.{a};\nconst second = kept.{b};\n{on}.use('/users', first);\n{on}.use('/admin', second);\n{END}",
        "only the first": f"{APP}const kept = {made};\n{first.format('kept')}{END}",
        "the second listens": f"{APP}const kept = {made};\n{first.format('kept')}{END}kept.{b}.listen?.(3001);\n",
        "class": f"class Site {{\n  app = express();\n  kept = {made};\n  constructor() {{\n    this.app.get('/status', ok);\n    this.{own(first).format('this.kept')}    this.{own(second).format('this.kept')}  }}\n}}\nnew Site().app.listen(3000);\n",
        "class, constructor": f"class Site {{\n  constructor() {{\n    this.app = express();\n    this.app.get('/status', ok);\n    this.kept = {made};\n    this.{own(first).format('this.kept')}    this.{own(second).format('this.kept')}  }}\n}}\nnew Site().app.listen(3000);\n",
        "given to a class": f"class Site {{\n  app = express();\n  constructor(private kept{typed}) {{\n    this.app.get('/status', ok);\n    this.{own(first).format('this.kept')}    this.{own(second).format('this.kept')}  }}\n}}\nnew Site({made}).app.listen(3000);\n",
        "given to a function": f"{APP}function hang(kept{typed}) {{\n  {first.format('kept')}  {second.format('kept')}}}\nhang({made});\n{END}",
        "one call": f"{APP}const kept = {made};\n{on}.use('/both', kept.{a}, kept.{b});\n{END}",
        "twice": f"{APP}const kept = {made};\n{both.format('kept')}{on}.use('/v2', kept.{a});\n{END}",
        "one deeper": f"{APP}const api = express.Router();\nconst kept = {made};\napi.use('/users', kept.{a});\n{on}.use('/api', api);\n{second.format('kept')}{END}",
        "cast": f"{APP}const kept = {made};\n{on}.use('/users', (kept as any).{a});\n{on}.use('/admin', kept!.{b});\n{END}",
        "in brackets": f"{APP}const kept = {made};\n{on}.use('/users', kept['{a}']);\n{on}.use('/admin', kept.{b});\n{END}",
        "a member of that name": f"class Site {{\n  {a} = express();\n  constructor() {{\n    this.{a}.get('/status', ok);\n    const kept = {made};\n    this.{a}.use('/users', kept.{a});\n    this.{a}.use('/admin', kept.{b});\n  }}\n}}\nnew Site().{a}.listen(3000);\n",
        "a list of both": f"{APP}const kept = {made};\nfor (const one of [kept.{a}, kept.{b}]) {on}.use('/all', one);\n{END}",
    }

def two():
    """One thing that holds two routers, and how these are hung up."""
    for (a, b), make in itertools.product((("router", "adminRouter"), ("app", "admin"), ("api", "app")), ("Router()", "express()")):
        for name, (text, taken, made, kind) in held(a, b, make).items():
            for hang, site in hangs(a, b, made, kind).items():
                yield f"two/{a}/{make[:3]}/{name}/{hang}", {"package.json": PACKAGE, "src/users.ts": text, "src/main.ts": f"import express from 'express';\n{taken}{site}"}

# One class that hands on what another one holds.
INNER = {
    "constructor": "class Inner {\n  constructor() {\n    this.app = express();\n    this.admin = express();\n    this.admin.get('/orders', list);\n  }\n}\n",
    "fields": "class Inner {\n  app = express();\n  admin = express();\n  constructor() { this.admin.get('/orders', list); }\n}\n",
    "locals": "class Inner {\n  constructor() {\n    const admin = express();\n    admin.get('/orders', list);\n    this.admin = admin;\n    this.app = express();\n  }\n}\n",
    "both have routes": "class Inner {\n  app = express();\n  admin = express();\n  constructor() {\n    this.admin.get('/orders', list);\n    this.app.get('/inner', ok);\n  }\n}\n",
    "getter": "class Inner {\n  app = express();\n  #kept = express();\n  constructor() { this.#kept.get('/orders', list); }\n  get admin() { return this.#kept; }\n}\n",
    "alone": "class Inner {\n  admin = express();\n  constructor() { this.admin.get('/orders', list); }\n}\n",
    "static": "class Inner {\n  static app = express();\n  app = express();\n  admin = Inner.app;\n  constructor() { this.admin.get('/orders', list); }\n}\n",
}
SHOP = {
    "local": ("class Shop {\n  constructor() {\n    const inner = new Inner();\n    this.app = inner.admin;\n  }\n}\n", "new Shop()"),
    "field": ("class Shop {\n  app = new Inner().admin;\n}\n", "new Shop()"),
    "fields": ("class Shop {\n  inner = new Inner();\n  app = this.inner.admin;\n}\n", "new Shop()"),
    "members": ("class Shop {\n  constructor() {\n    this.inner = new Inner();\n    this.app = this.inner.admin;\n  }\n}\n", "new Shop()"),
    "parameter": ("class Shop {\n  app;\n  constructor(inner) { this.app = inner.admin; }\n}\n", "new Shop(new Inner())"),
    "typed parameter": ("class Shop {\n  app: any;\n  constructor(inner: Inner) { this.app = inner.admin; }\n}\n", "new Shop(new Inner())"),
    "kept parameter": ("class Shop {\n  app: any;\n  constructor(private inner: Inner) { this.app = this.inner.admin; }\n}\n", "new Shop(new Inner())"),
    "getter": ("class Shop {\n  inner = new Inner();\n  get app() { return this.inner.admin; }\n}\n", "new Shop()"),
    "static": ("class Shop {\n  static app = new Inner().admin;\n}\n", "Shop"),
    "pattern": ("class Shop {\n  constructor() {\n    const { admin } = new Inner();\n    this.app = admin;\n  }\n}\n", "new Shop()"),
    "pattern into a member": ("class Shop {\n  constructor() { ({ admin: this.app } = new Inner()); }\n}\n", "new Shop()"),
    "over a third": ("class Middle {\n  app = new Inner().admin;\n}\nclass Shop {\n  app = new Middle().app;\n}\n", "new Shop()"),
    "over a third, crossed": ("class Middle {\n  app = express();\n  admin = new Inner().admin;\n}\nclass Shop {\n  app = new Middle().admin;\n}\n", "new Shop()"),
    "over a third, same name": ("class Middle {\n  admin = new Inner().admin;\n  app = this.admin;\n}\nclass Shop {\n  app = new Middle().app;\n}\n", "new Shop()"),
    "top": ("const inner = new Inner();\nclass Shop {\n  app = inner.admin;\n}\n", "new Shop()"),
    "function": ("function make() { return new Inner(); }\nclass Shop {\n  app = make().admin;\n}\n", "new Shop()"),
    "function that gives it": ("function make() { return new Inner().admin; }\nclass Shop {\n  app = make();\n}\n", "new Shop()"),
    "heir": ("class Shop extends Inner {\n  constructor() {\n    super();\n    this.app = this.admin;\n  }\n}\n", "new Shop()"),
    "assigned": ("class Shop {\n  constructor() { Object.assign(this, { app: new Inner().admin }); }\n}\n", "new Shop()"),
    "object": ("const shop = { app: new Inner().admin };\n", "shop"),
    "object of a function": ("function makeShop() {\n  const inner = new Inner();\n  return { app: inner.admin };\n}\n", "makeShop()"),
    "both": ("class Shop {\n  constructor() {\n    const inner = new Inner();\n    this.app = inner.admin;\n    this.admin = inner.app;\n  }\n}\n", "new Shop()"),
    "wrapped": ("const same = (one) => one;\nclass Shop {\n  app = same(new Inner().admin);\n}\n", "new Shop()"),
}
def handed():
    """A member that comes from another class, hung up in every way."""
    for (inner, first), (shop, (second, made)) in itertools.product(INNER.items(), SHOP.items()):
        for hang, site in hangs("app", "admin", made, "").items():
            if hang in ("variable", "directly", "pattern", "renamed pattern", "picked", "only the first", "class", "class, constructor", "given to a class", "given to a function", "cast", "in brackets", "a member of that name", "one deeper"):
                site = "\n".join(line for line in site.split("\n") if "'/admin'" not in line).replace(", admin }", " }").replace(", admin: second }", " }").replace("const second = kept.admin;\n", "")
                yield f"handed/{inner}/{shop}/{hang}", {"package.json": PACKAGE, "src/main.ts": f"import express from 'express';\n{first}{second}{site}"}

# A variable beside a member of its name.
THINGS = {"object": ("new Shop()", "new Other()", ".app"), "router": ("shopRouter", "otherRouter", "")}
def beside():
    """`this.shop` beside another `shop`."""
    tops = "import express from 'express';\nimport { Shop, shopRouter } from './shop';\nimport { Other, otherRouter } from './other';\n"
    parts = {"object": ("export class {0} {{\n  app = express();\n  constructor() {{ this.app.get('{1}', ok); }}\n}}\nexport type {2} = {0};\nexport const {2} = null;\n"), "router": "export const {2} = express.Router();\n{2}.get('{1}', ok);\nexport type {0} = any;\nexport const {0} = null;\n"}
    for thing, (mine, other, behind) in THINGS.items():
        files = {"package.json": PACKAGE, "src/shop.ts": "import express from 'express';\n" + parts[thing].format("Shop", "/me", "shopRouter"), "src/other.ts": "import express from 'express';\n" + parts[thing].format("Other", "/stats", "otherRouter"),
                 "src/named.ts": "import { Other, otherRouter } from './other';\nexport const shop = OTHER;\nexport default shop;\n"}
        members = {"field": (f"  shop = {mine};\n", "", ""), "typed field": (f"  private readonly shop: any = {mine};\n", "", ""), "constructor": (f"  constructor() {{ this.shop = {mine}; }}\n", "", ""),
                   "kept parameter": ("  constructor(private shop: Shop) {}\n", mine, ""), "typed parameter": ("  shop: Shop;\n  constructor(shop: Shop) { this.shop = shop; }\n", mine, ""), "parameter": ("  constructor(shop) { this.shop = shop; }\n", mine, ""),
                   "parameter of another name": ("  constructor(one: Shop) { this.shop = one; }\n", mine, ""), "getter": (f"  get shop() {{ return {mine}; }}\n", "", ""), "method that sets it": (f"  constructor() {{ this.set(); }}\n  set() {{ this.shop = {mine}; }}\n", "", ""),
                   "private": (f"  #shop = {mine};\n", "", "#")}
        locals_ = {"const": ("", f"    const shop = {other};\n", "", ""), "let": ("", f"    let shop;\n    shop = {other};\n", "", ""), "var behind": ("", f"    var shop;\n    if (true) {{ shop = {other}; }}\n", "", ""),
                   "parameter": ("", "", "shop", other), "typed parameter": ("", "", "shop: Other", other), "default": ("", "", f"shop = {other}", ""), "pattern": ("", f"    const {{ shop }} = {{ shop: {other} }};\n", "", ""), "loop": ("", f"    for (const shop of [{other}]) {{\n", "", ""),
                   "top": (f"const shop = {other};\n", "", "", ""), "import": ("import { shop } from './named';\n", "", "", ""), "default import": ("import shop from './named';\n", "", "", ""), "module": ("import * as shop from './names';\n", "", "", ""), "none": ("", "", "", ""),
                   "required": ("import { createRequire } from 'node:module';\nconst require = createRequire(import.meta.url);\nconst { shop } = require('./named');\n", "", "", "")}
        for (member, (own, given, sign)), (local, (top, inside, takes, passed)) in itertools.product(members.items(), locals_.items()):
            for order in ("this first", "this last", "only this", "only the other"):
                name = "shop" + (".shop" if local == "module" else "")
                rows = [f"    this.app.use('/api', this.{sign}shop{behind});\n", f"    this.app.use('/v2', {name}{behind});\n" if local != "none" else ""]
                rows = {"this first": rows, "this last": rows[::-1], "only this": rows[:1], "only the other": rows[1:]}[order]
                body = f"class Site {{\n  app = express();\n{own}  start({takes}) {{\n{inside}{''.join(rows)}{'    }' + chr(10) if local == 'loop' else ''}    this.app.listen(3000);\n  }}\n}}\nnew Site({given}).start({passed});\n"
                yield f"beside/{thing}/{member}/{local}/{order}", {**{key: text.replace("OTHER", other) for key, text in files.items()}, "src/names.ts": f"import {{ Other, otherRouter }} from './other';\nexport const shop = {other};\n", "src/main.ts": tops + top + body}

# What `this` is.
USE = "site.use('/api', this.app);"
def whose():
    """`this.app` in a class that has an `app`, where `this` is something else, or is that."""
    top = "import express from 'express';\nimport { Shop } from './shop';\nconst site = express();\n"
    files = {"package.json": PACKAGE, "src/shop.ts": "import express from 'express';\nexport class Shop {\n  app = express();\n  constructor() { this.app.get('/me', ok); }\n}\n"}
    heads = ["hang() {", "'hang'() {", "\"hang\"() {", "async hang() {", "async 'hang'() {", "['hang']() {", "hang(): void {", "hang(): void | Error {", "hang(): { ok: boolean } {", "hang(): Promise<void> {", "hang(): Promise<{ ok: boolean }> {", "hang(): [number, string] {",
             "hang(): (() => void) {", "hang(): string[] {", "hang(one = {}) {", "hang({ a } = {} as any) {", "hang<T>(one?: T) {", "hang(one = () => {}) {", "hang(one: (x: number) => void = () => {}) {", "hang: function () {", "hang: function named() {", "hang: async function () {", "hang: function (): void | Error {",
             "hang\n() {", "hang(\n  one?: number,\n) {", "hang() /* it */ {", "hang(): any /* it */ {", "hang(): typeof site | null {", "hang(): Map<string, () => void> {", "hang(): 'yes' | 'no' {", "hang(): asserts this is Shop {", "hang(this: any) {", "hang()\n  {"]
    inner = {"plain": USE, "if": f"if (true) {{ {USE} }}", "try": f"try {{ {USE} }} finally {{ }}", "else": f"if (false) {{ }} else {{ {USE} }}", "arrow": f"[1].forEach(() => {{ {USE} }});", "arrow with a type": f"[1].forEach((one): void => {{ {USE} }});", "block": f"{{ {USE} }}", "for": f"for (const one of [1]) {{ {USE} }}",
             "object": f"const kept = {{ one: site.use('/api', this.app) }};", "switch": f"switch (1) {{ case 1: {{ {USE} }} }}", "do": f"do {{ {USE} }} while (false);", "catch": f"try {{ throw 1; }} catch {{ {USE} }}", "catch one": f"try {{ throw 1; }} catch (one) {{ {USE} }}", "label": f"all: for (;;) {{ {USE} break all; }}"}
    for route in ("", " constructor() { this.app.get('/stats', list); }"):
        wrap = lambda body, start: top + f"class Wrap {{\n  app = express();\n {route}\n  {body}\n}}\n{start}\nsite.listen(3000);\n"
        for head, (within, use) in itertools.product(heads, inner.items()):
            if within not in ("plain", "if", "arrow") and head not in heads[:9]:
                continue
            yield f"whose/method/{bool(route)}/{within}/{head!r}", {**files, "src/main.ts": wrap(f"start() {{\n    return {{\n      app: new Shop().app,\n      {head} {use} }},\n    }};\n  }}", "(new Wrap().start() as any).hang();")}
        for name in ("if", "for", "while", "switch", "catch", "with", "await", "get", "set", "static", "async", "function", "class", "else", "try", "do", "constructor", "1", "$", "return"):
            yield f"whose/named/{bool(route)}/{name}", {**files, "src/main.ts": wrap(f"start() {{\n    return {{\n      app: new Shop().app,\n      {name}() {{ {USE} }},\n    }};\n  }}", f"(new Wrap().start() as any)['{name}']();")}
        for within, use in inner.items():  # And where it is the class's.
            alone = lambda body: {"package.json": PACKAGE, "src/main.ts": wrap(body, "new Wrap().start();").replace("import { Shop } from './shop';\n", "")}
            yield f"whose/own/{bool(route)}/{within}", alone(f"start() {{\n    {use}\n  }}")
            yield f"whose/own arrow/{bool(route)}/{within}", alone(f"start = () => {{\n    {use}\n  }};")
            yield f"whose/arrow in an object/{bool(route)}/{within}", {**files, "src/main.ts": wrap(f"start() {{\n    return {{ app: new Shop().app, hang: () => {{ {use} }} }};\n  }}", "new Wrap().start().hang();")}
        more = {"called": f"start() {{\n    function hang(this: any) {{ {USE} }}\n    hang.call({{ app: new Shop().app }});\n  }}", "function with this": f"start() {{\n    [1].forEach(function (this: any) {{ {USE} }}, {{ app: new Shop().app }});\n  }}",
                "self is another": "start() {\n    const self = new Shop();\n    site.use('/api', self.app);\n  }", "self is this": "start() {\n    const self = this;\n    site.use('/api', self.app);\n  }", "that is another": "start() {\n    const that = new Shop();\n    site.use('/api', that.app);\n  }",
                "that is this": "start() {\n    const that = this;\n    site.use('/api', that.app);\n  }", "self is taken": "start() {\n    this.hang(new Shop());\n  }\n  hang(self) { site.use('/api', self.app); }", "self is typed": "start() {\n    this.hang(new Shop());\n  }\n  hang(self: Shop) { site.use('/api', self.app); }",
                "a field's object": f"kept = {{ app: new Shop().app, hang() {{ {USE} }} }};\n  start() {{ this.kept.hang(); }}", "class in it": f"start() {{\n    const Inner = class {{ app = new Shop().app; hang() {{ {USE} }} }};\n    new Inner().hang();\n  }}",
                "class in it, extended": f"start() {{\n    class Inner extends Shop {{ hang() {{ {USE} }} }}\n    new Inner().hang();\n  }}", "static": f"static app = new Shop().app;\n  static hang() {{ {USE} }}\n  start() {{ Wrap.hang(); }}", "borrowed": f"start() {{ this.hang.call(new Shop()); }}\n  hang() {{ {USE} }}",
                "getter of an object": f"start() {{\n    const kept = {{ app: new Shop().app, get hang() {{ {USE} return 1; }} }};\n    return kept.hang;\n  }}", "object in an object": f"start() {{\n    return {{ in: {{ app: new Shop().app, hang() {{ {USE} }} }} }}.in.hang();\n  }}",
                "list of objects": f"start() {{\n    [{{ app: new Shop().app, hang() {{ {USE} }} }}].forEach((one) => one.hang());\n  }}", "given to a function": f"start() {{\n    run({{ app: new Shop().app, hang() {{ {USE} }} }});\n  }}"}
        for name, body in more.items():
            yield f"whose/{name}/{bool(route)}", {**files, "src/main.ts": wrap(body, "function run(one) { one.hang(); }\nnew Wrap().start();")}
