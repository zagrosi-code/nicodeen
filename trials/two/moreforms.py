"""What a package or the language makes of routers, objects in objects, objects whose functions say `this`, and heirs of one class."""
import itertools
from forms import PACKAGE, hangs
WITH = PACKAGE.replace('{"express": "5"}', '{"express": "5", "pack": "1"}')
TOP = "import express, { Router } from 'express';\nimport { same, box, Box, wrap } from 'pack';\n"
ROUTERS = "const first = MAKE;\nconst second = MAKE;\nfirst.get('/me', one);\nsecond.get('/stats', list);\n"

def things():
    """Two routers in something that a package or the language makes."""
    for (a, b), make in itertools.product((("router", "adminRouter"), ("app", "admin")), ("Router()", "express()")):
        both = f"{{ {a}: first, {b}: second }}"
        made = {"plain": both, "freeze": f"Object.freeze({both})", "seal": f"Object.seal({both})", "assign": f"Object.assign({{}}, {both})", "assign two": f"Object.assign({{ {a}: first }}, {{ {b}: second }})", "spread": f"{{ ...{both} }}",
                "spread of a name": "{ ...kept0 }", "create": f"Object.create({both})", "proxy": f"new Proxy({both}, {{}})", "same": f"same({both})", "box": f"box({both})", "Box": f"new Box({both})", "frozen class": f"Object.freeze(new Held())",
                "from entries": f"Object.fromEntries([['{a}', first], ['{b}', second]])", "entries of one": f"Object.fromEntries(Object.entries({both}))", "awaited": f"await {both}", "promise": f"await Promise.resolve({both})", "in brackets": f"({both})", "either": f"globalThis.nothing || {both}", "both of them": f"true && {both}",
                "chosen": f"true ? {both} : null", "cast": f"{both} as any", "satisfies": f"{both} satisfies object", "const": f"{both} as const", "function at once": f"(() => ({both}))()", "each wrapped": f"{{ {a}: wrap(first), {b}: wrap(second) }}", "each the same": f"{{ {a}: same(first), {b}: same(second) }}",
                "each in a Box": f"{{ {a}: new Box(first).{'app' if a == 'app' else 'router'}, {b}: new Box(second).{'app' if a == 'app' else 'router'} }}", "nested": f"{{ kept: {both} }}.kept", "list": f"[{both}][0]", "map": f"new Map([['one', {both}]]).get('one')!", "keyed": f"{{ ['{a}']: first, ['{b}']: second }}",
                "quoted": f"{{ '{a}': first, '{b}': second }}", "by a constant": f"{{ [A]: first, {b}: second }}"}
        for name, value in made.items():
            text = TOP + ROUTERS.replace("MAKE", make) + f"const A = '{a}';\nconst kept0 = {both};\nclass Held {{ {a} = first; {b} = second; }}\nexport const users: any = {value};\n"
            for hang, site in hangs(a, b, "users", "").items():
                if hang in ("variable", "pattern", "picked", "only the first", "class", "given to a class", "given to a function", "in brackets", "one deeper", "a member of that name", "a list of both"):
                    yield f"things/{a}/{make[:3]}/{name}/{hang}", {"package.json": WITH, "src/users.ts": text, "src/main.ts": f"import express from 'express';\nimport {{ users }} from './users';\n{site}"}

def wrapped():
    """One router that a package makes something of, which is hung up."""
    ways = {"wrap": ("wrap(shop)", ""), "same": ("same(shop)", ""), "Box": ("new Box(shop)", ".app"), "Box, other name": ("new Box(shop)", ".router"), "box": ("box({ shop })", ".shop"), "box, other name": ("box({ inner: shop })", ".inner"), "wrap, its app": ("wrap(shop)", ".app"),
            "frozen": ("Object.freeze({ shop })", ".shop"), "bind": ("shop.bind(null)", ""), "arrow": ("Object.assign((...given) => (shop as any)(...given), { layers: [{ path: '', on: shop }], kind: 'router' })", ""), "twice": ("wrap(wrap(shop))", ""), "wrap of the same": ("wrap(same(shop))", ""), "in a Box": ("new Box({ shop })", ".shop"), "by a key": ("box({ shop })", "['shop']")}
    uses = {"directly": lambda made, behind: f"site.use('/api', {'(' + made + ')' if made.startswith('new') else made}{behind});", "variable": lambda made, behind: f"const kept: any = {made};\nsite.use('/api', kept{behind});", "picked": lambda made, behind: f"const kept: any = {made};\nconst on = kept{behind};\nsite.use('/api', on);",
            "own file": None, "without an address": lambda made, behind: f"const kept: any = {made};\nconst api = express.Router();\napi.use(kept{behind});\nsite.use('/api', api);", "function": lambda made, behind: f"function hang(on: any) {{ site.use('/api', on); }}\nhang(({made} as any){behind});",
            "class": lambda made, behind: f"class Api {{\n  kept: any = {made};\n  hang(on) {{ on.use('/api', this.kept{behind}); }}\n}}\nnew Api().hang(site);", "pattern": lambda made, behind: f"const {{ {behind.strip('.')} }}: any = {made};\nsite.use('/api', {behind.strip('.')});" if behind.startswith(".") and behind != ".shop" else f"const kept: any = {made};\nsite.use('/api', kept{behind});"}
    for make, (way, (made, behind)), (use, body) in itertools.product(("Router()", "express()"), ways.items(), uses.items()):
        site = "const site = express();\nsite.get('/status', ok);\n"
        if body:
            yield f"wrapped/{make[:3]}/{way}/{use}", {"package.json": WITH, "src/main.ts": f"{TOP}{site}const shop: any = {make};\nshop.get('/me', one);\n{body(made, behind)}\nsite.listen(3000);\n"}
        else:
            yield f"wrapped/{make[:3]}/{way}/{use}", {"package.json": WITH, "src/shop.ts": f"{TOP}const shop: any = {make};\nshop.get('/me', one);\nexport const kept: any = {made};\n", "src/main.ts": f"{TOP}import {{ kept }} from './shop';\n{site}site.use('/api', kept{behind});\nsite.listen(3000);\n"}

def itself():
    """An object, or what becomes one, whose functions say `this.router`."""
    use = "site.use('/api', this.router);"
    objects = {"method": f"const shop = {{\n  router: ROUTER,\n  hang(site) {{ {use} }},\n}};", "function": f"const shop = {{\n  router: ROUTER,\n  hang: function (site) {{ {use} }},\n}};", "quoted": f"const shop = {{\n  router: ROUTER,\n  'hang'(site) {{ {use} }},\n}};", "async": f"const shop = {{\n  router: ROUTER,\n  async hang(site) {{ {use} }},\n}};",
               "by a name": f"const router = ROUTER;\nconst shop = {{\n  router,\n  hang(site) {{ {use} }},\n}};", "pattern": "const shop = {\n  router: ROUTER,\n  hang(site) { const { router } = this; site.use('/api', router); },\n};", "renamed pattern": "const shop = {\n  router: ROUTER,\n  hang(site) { const { router: on } = this; site.use('/api', on); },\n};",
               "in brackets": "const shop = {\n  router: ROUTER,\n  hang(site) { site.use('/api', this['router']); },\n};", "arrow in it": "const shop = {\n  router: ROUTER,\n  hang(site) { [1].forEach(() => site.use('/api', this.router)); },\n};", "kept this": "const shop = {\n  router: ROUTER,\n  hang(site) { const self = this; site.use('/api', self.router); },\n};",
               "function outside": f"function hang(this: any, site) {{ {use} }}\nconst shop = {{ router: ROUTER, hang }};", "added": f"const shop: any = {{ router: ROUTER }};\nshop.hang = function (site) {{ {use} }};", "assigned": f"const shop: any = Object.assign({{ router: ROUTER }}, {{ hang(site) {{ {use} }} }});", "of a function": f"function make() {{\n  return {{\n    router: ROUTER,\n    hang(site) {{ {use} }},\n  }};\n}}\nconst shop = make();",
               "called on it": f"function hang(this: any, site) {{ {use} }}\nconst shop = {{ router: ROUTER, hang: (site) => hang.call(shop, site) }};", "handed to a class": f"class Hangs {{\n  router: any;\n  constructor(one) {{ Object.assign(this, one); }}\n  hang(site) {{ {use} }}\n}}\nconst shop = new Hangs({{ router: ROUTER }});",
               "class takes it apart": f"class Hangs {{\n  router: any;\n  constructor({{ router }}) {{ this.router = router; }}\n  hang(site) {{ {use} }}\n}}\nconst shop = new Hangs({{ router: ROUTER }});", "prototype": f"function Hangs(this: any) {{ this.router = ROUTER; }}\nHangs.prototype.hang = function (site) {{ {use} }};\nconst shop = new (Hangs as any)();",
               "created": f"const proto = {{ hang(site) {{ {use} }} }};\nconst shop: any = Object.create(proto);\nshop.router = ROUTER;", "getter": "const shop = {\n  router: ROUTER,\n  get on() { return this.router; },\n  hang(site) { site.use('/api', this.on); },\n};", "in the file of the site": None}
    places = {"same file": lambda text, make: {"src/main.ts": f"import express, {{ Router }} from 'express';\nconst made = {make};\nmade.get('/me', one);\n{text}\nconst site = express();\nsite.get('/status', ok);\nshop.hang(site);\nsite.listen(3000);\n"},
              "own file": lambda text, make: {"src/shop.ts": f"import express, {{ Router }} from 'express';\nconst made = {make};\nmade.get('/me', one);\n{text}\nexport default shop;\n", "src/main.ts": "import express from 'express';\nimport shop from './shop';\nconst site = express();\nsite.get('/status', ok);\nshop.hang(site);\nsite.listen(3000);\n"},
              "router's own file": lambda text, make: {"src/made.ts": f"import express, {{ Router }} from 'express';\nexport const made = {make};\nmade.get('/me', one);\n", "src/main.ts": f"import express from 'express';\nimport {{ made }} from './made';\n{text}\nconst site = express();\nsite.get('/status', ok);\nshop.hang(site);\nsite.listen(3000);\n"}}
    for (name, text), (where, files), make, beside in itertools.product(objects.items(), places.items(), ("Router()", "express()"), ("", "class Else {\n  router = express();\n  hang(site) { site.use('/else', this.router); }\n}\n")):
        if text:
            yield f"itself/{make[:3]}/{name}/{where}/{bool(beside)}", {"package.json": PACKAGE, **files(beside + text.replace("ROUTER", "made"), make)}

def nested():
    """Routers in objects of objects and in lists of them."""
    top = "import express, { Router } from 'express';\nconst users = MAKE;\nconst admin = MAKE;\nusers.get('/me', one);\nadmin.get('/stats', list);\nconst site = express();\nsite.get('/status', ok);\n"
    ways = {"objects": "const all = { users: { router: users }, admin: { router: admin } };\nsite.use('/users', all.users.router);\nsite.use('/admin', all.admin.router);", "crossed objects": "const all = { users: { router: admin }, admin: { router: users } };\nsite.use('/users', all.admin.router);\nsite.use('/admin', all.users.router);",
            "list of objects": "const all = [{ path: '/users', router: users }, { path: '/admin', router: admin }];\nfor (const one of all) site.use(one.path, one.router);", "list, forEach": "const all = [{ path: '/users', router: users }, { path: '/admin', router: admin }];\nall.forEach(({ path, router }) => site.use(path, router));",
            "list, forEach of one": "const all = [{ path: '/users', router: users }, { path: '/admin', router: admin }];\nall.forEach((one) => { site.use(one.path, one.router); });", "list, named": "const all = [{ path: '/users', router: users }, { path: '/admin', router: admin }];\nall.map((route) => site.use(route.path, route.router));", "pairs": "const all: any[] = [['/users', users], ['/admin', admin]];\nfor (const [path, router] of all) site.use(path, router);",
            "pairs, forEach": "const all: any[] = [['/users', users], ['/admin', admin]];\nall.forEach(([path, router]) => site.use(path, router));", "map": "const all = new Map([['/users', users], ['/admin', admin]]);\nfor (const [path, router] of all) site.use(path, router);", "map, forEach": "const all = new Map([['/users', users], ['/admin', admin]]);\nall.forEach((router, path) => site.use(path, router));",
            "record": "const all = { '/users': users, '/admin': admin };\nfor (const [path, router] of Object.entries(all)) site.use(path, router);", "record, by key": "const all = { users, admin };\nfor (const name of Object.keys(all)) site.use(`/${name}`, all[name]);", "record, in": "const all = { users, admin };\nfor (const name in all) site.use('/' + name, all[name]);",
            "record, entries": "const all = { users, admin };\nObject.entries(all).forEach(([name, router]) => site.use(`/${name}`, router));", "default parameter": "function hang(path = '/users', router = users) { site.use(path, router); }\nhang();\nhang('/admin', admin);", "rest": "function hang(path, ...routers) { routers.forEach((router) => site.use(path, router)); }\nhang('/users', users);\nhang('/admin', admin);",
            "spread": "const rows: [string, any] = ['/users', users];\nsite.use(...rows);\nsite.use(...(['/admin', admin] as [string, any]));", "object with an address": "const on = { path: '/users', router: users };\nconst off = { path: '/admin', router: admin };\nsite.use(on.path, on.router);\nsite.use(off.path, off.router);", "address elsewhere": "const paths = { users: '/users', admin: '/admin' };\nsite.use(paths.users, users);\nsite.use(paths.admin, admin);",
            "function of a name": "const all = { users, admin };\nconst pick = (name) => all[name];\nsite.use('/users', pick('users'));\nsite.use('/admin', pick('admin'));", "switch": "function pick(name) { switch (name) { case 'users': return users; default: return admin; } }\nsite.use('/users', pick('users'));\nsite.use('/admin', pick('admin'));", "either": "const pick = (own) => own ? users : admin;\nsite.use('/users', pick(true));\nsite.use('/admin', pick(false));",
            "either by if": "function pick(own) { if (own) return users; return admin; }\nsite.use('/users', pick(true));\nsite.use('/admin', pick(false));", "let": "let router = users;\nsite.use('/users', router);\nrouter = admin;\nsite.use('/admin', router);", "swapped": "let [first, second] = [users, admin];\n[first, second] = [second, first];\nsite.use('/users', second);\nsite.use('/admin', first);",
            "list by number": "const all = [users, admin];\nsite.use('/users', all[0]);\nsite.use('/admin', all[1]);", "list taken apart": "const [first, second] = [users, admin];\nsite.use('/users', first);\nsite.use('/admin', second);", "pushed": "const all: any[] = [];\nall.push({ path: '/users', router: users });\nall.push({ path: '/admin', router: admin });\nfor (const { path, router } of all) site.use(path, router);",
            "generator": "function* all(): any { yield ['/users', users]; yield ['/admin', admin]; }\nfor (const [path, router] of all()) site.use(path, router);", "reduce": "[['/users', users], ['/admin', admin]].reduce((on: any, [path, router]: any) => on.use(path, router), site);", "member of a function": "function hang() {}\nhang.users = users;\nhang.admin = admin;\nsite.use('/users', hang.users);\nsite.use('/admin', hang.admin);",
            "module's list": None}
    for make, (name, body) in itertools.product(("Router()", "express()"), ways.items()):
        if body:
            text = top.replace("MAKE", make)
            yield f"nested/{make[:3]}/{name}/same file", {"package.json": PACKAGE, "src/main.ts": f"{text}{body}\nsite.listen(3000);\n"}
            yield f"nested/{make[:3]}/{name}/in a function", {"package.json": PACKAGE, "src/main.ts": f"{text}function start() {{\n{body}\n}}\nstart();\nsite.listen(3000);\n"}
            yield f"nested/{make[:3]}/{name}/own files", {"package.json": PACKAGE, "src/users.ts": f"import express, {{ Router }} from 'express';\nconst router = {make};\nrouter.get('/me', one);\nexport default router;\n", "src/admin.ts": f"import express, {{ Router }} from 'express';\nconst router = {make};\nrouter.get('/stats', list);\nexport default router;\n",
                "src/main.ts": f"import express from 'express';\nimport users from './users';\nimport admin from './admin';\nconst site = express();\nsite.get('/status', ok);\n{body}\nsite.listen(3000);\n"}

def heirs():
    """Classes that have their router from one that they extend."""
    bases = {"field": "class Base {\n  router = MAKE;\n}\n", "constructor": "class Base {\n  router: any;\n  constructor() { this.router = MAKE; }\n}\n", "calls the routes": "class Base {\n  router = MAKE;\n  constructor() { this.routes(); }\n  routes() {}\n}\n", "abstract": "abstract class Base {\n  protected readonly router = MAKE;\n  constructor() { this.routes(); }\n  protected abstract routes(): void;\n  on() { return this.router; }\n}\n",
             "a route of its own": "class Base {\n  router = MAKE;\n  constructor() { this.router.get('/health', ok); }\n}\n", "given": "class Base {\n  constructor(public router: any) {}\n}\n", "over a third": "class First {\n  router = MAKE;\n}\nclass Base extends First {}\n", "static": "class Base {\n  static router = MAKE;\n  router = MAKE;\n}\n"}
    for (base, text), make, where in itertools.product(bases.items(), ("Router()", "express()"), ("same file", "own files")):
        calls, takes = base in ("calls the routes", "abstract"), f"super({make});" if base == "given" else "super();"
        heir = lambda name, path: f"class {name} extends Base {{\n  routes() {{ this.router.get('{path}', one); }}\n}}\n" if calls else f"class {name} extends Base {{\n  constructor() {{\n    {takes}\n    this.router.get('{path}', one);\n  }}\n}}\n"
        own = lambda name, path: f"class {name} extends Base {{\n  constructor() {{\n    {takes}\n    this.router = {make};\n    this.router.get('{path}', one);\n  }}\n{'  routes() {}' + chr(10) if base == 'abstract' else ''}}}\n"
        get = ".on()" if base == "abstract" else ".router"
        uses = {"directly": f"site.use('/users', new Users(){get});\nsite.use('/admin', new Admin(){get});", "variables": f"const users = new Users();\nconst admin = new Admin();\nsite.use('/users', users{get});\nsite.use('/admin', admin{get});", "one alone": f"site.use('/users', new Users(){get});\nnew Admin();", "list": f"for (const [path, one] of [['/users', new Users()], ['/admin', new Admin()]] as any) site.use(path, one{get});",
                "members": f"class Site {{\n  users = new Users();\n  admin = new Admin();\n  hang() {{\n    site.use('/users', this.users{get});\n    site.use('/admin', this.admin{get});\n  }}\n}}\nnew Site().hang();", "twice": f"site.use('/users', new Users(){get});\nsite.use('/more', new Users(){get});\nsite.use('/admin', new Admin(){get});",
                "base as well": f"site.use('/users', new Users(){get});\nsite.use('/admin', new Admin(){get});\nsite.use('/base', new {'Plain' if base == 'abstract' else 'Base'}({make if base == 'given' else ''}){get});"}
        for (use, body), second in itertools.product(uses.items(), ("heir", "own")):
            two = (heir if second == "heir" else own)("Admin", "/stats")
            plain = "class Plain extends Base { routes() {} }\n" if use == "base as well" and base == "abstract" else ""
            site = f"const site = express();\nsite.get('/status', ok);\n{body}\nsite.listen(3000);\n"
            if where == "same file":
                files = {"src/main.ts": f"import express, {{ Router }} from 'express';\n{text.replace('MAKE', make)}{heir('Users', '/me')}{two}{plain}{site}"}
            else:
                extra = "import express, { Router } from 'express';\nimport { Base } from './base';\nexport "
                files = {"src/base.ts": f"import express, {{ Router }} from 'express';\n{text.replace('MAKE', make).replace('abstract class Base', 'export abstract class Base').replace(chr(10) + 'class Base', chr(10) + 'export class Base') if base in ('abstract', 'over a third') else 'export ' + text.replace('MAKE', make)}",
                         "src/users.ts": extra + heir("Users", "/me"), "src/admin.ts": extra + two, "src/main.ts": f"import express, {{ Router }} from 'express';\nimport {{ Base }} from './base';\nimport {{ Users }} from './users';\nimport {{ Admin }} from './admin';\n{plain}{site}"}
            yield f"heirs/{make[:3]}/{base}/{use}/{second}/{where}", {"package.json": PACKAGE, **files}
PARTS = (things, wrapped, itself, nested, heirs)
