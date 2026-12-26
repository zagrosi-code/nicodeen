"""A class that keeps an application gives it to others by a getter, a method or a private field, and is held by a name that changes. The right addresses are known. reach.py TREE [-v]"""
import collections, itertools, shutil, sys, tempfile, time
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
# (the class's body, how others reach the application, and how they take it out of the object)
GIVES = {
    "field": ("  app = express();\n  constructor() { this.app.get('/health', ok); }\n", ".app", "app"),
    "getter": ("  app = express();\n  constructor() { this.app.get('/health', ok); }\n  get server() { return this.app; }\n", ".server", "server: app"),
    "method": ("  app = express();\n  constructor() { this.app.get('/health', ok); }\n  getApp() { return this.app; }\n", ".getApp()", None),
    "arrow": ("  app = express();\n  constructor() { this.app.get('/health', ok); }\n  getApp = () => this.app;\n", ".getApp()", None),
    "private, getter": ("  #app = express();\n  constructor() { this.#app.get('/health', ok); }\n  get app() { return this.#app; }\n", ".app", "app"),
    "private, method": ("  #app = express();\n  constructor() { this.#app.get('/health', ok); }\n  build() { return this.#app; }\n", ".build()", None),
    "underscore, getter": ("  _app;\n  constructor() {\n    this._app = express();\n    this._app.get('/health', ok);\n  }\n  get app() { return this._app; }\n", ".app", "app"),
    "typescript private": ("  private readonly app: Express = express();\n  constructor() { this.app.get('/health', ok); }\n  public getServer(): Express { return this.app; }\n", ".getServer()", None),
    "async init": ("  app: Express;\n  async init() {\n    this.app = express();\n    this.app.get('/health', ok);\n    return this.app;\n  }\n", ".app", "app"),
    "chained": ("  app = express().get('/health', ok);\n", ".app", "app"),
    "static": ("  static app = express();\n  static { Shop.app.get('/health', ok); }\n", ".constructor.app", None),
    "two names": ("  constructor() {\n    this.app = this.server = express();\n    this.server.get('/health', ok);\n  }\n", ".app", "app"),
    "assigned at once": ("  constructor() {\n    Object.assign(this, { app: express() });\n    this.app.get('/health', ok);\n  }\n", ".app", "app"),
    "routes in a method": ("  app = express();\n  routes() {\n    const { app } = this;\n    app.get('/health', ok);\n  }\n", ".app", "app"),
    "local, kept": ("  constructor() {\n    const app = express();\n    app.get('/health', ok);\n    this.app = app;\n  }\n", ".app", "app"),
    "function in the constructor": ("  constructor() {\n    const self = this;\n    self.app = express();\n    self.app.get('/health', ok);\n  }\n", ".app", "app"),
}
OTHER = "class Other { constructor() { this.app = express(); } }\n"
HELD = {
    "new": "SITE.use('/api', new X()R);\n", "const": "const x = new X();\nSITE.use('/api', xR);\n", "let, given later": "let x;\nx = new X();\nSITE.use('/api', xR);\n",
    "let, given twice": OTHER + "let x = new Other();\nx = new X();\nSITE.use('/api', xR);\n", "in a branch": OTHER + "let x = new Other();\nif (live) x = new X();\nSITE.use('/api', xR);\n",
    "var in a block": OTHER + "var x = new Other();\n{ var x = new X(); }\nSITE.use('/api', xR);\n", "shadowed": OTHER + "const x = new Other();\nfunction hang(x) { SITE.use('/api', xR); }\nhang(new X());\n",
    "default of a parameter": OTHER + "function hang(x = new Other()) { SITE.use('/api', xR); }\nhang(new X());\n", "typed by an interface": "interface Part { app: Express }\nfunction hang(x: Part) { SITE.use('/api', xR); }\nhang(new X());\n",
    "typed const": "const x: X = new X();\nSITE.use('/api', xR);\n", "as": "const x = new X() as X;\nSITE.use('/api', xR);\n", "of two in a list": OTHER + "for (const x of [new Other(), new X()]) SITE.use('/api', xR);\n",
    "destructured": "const { D } = new X();\nSITE.use('/api', app);\n", "in a list of two": OTHER + "const [x, y] = [new X(), new Other()];\nSITE.use('/api', xR);\n", "of a map": "const all = { a: new X() };\nfor (const x of Object.values(all)) SITE.use('/api', xR);\n",
    "awaited": "const x = await Promise.resolve(new X());\nSITE.use('/api', xR);\n", "in then": "Promise.resolve(new X()).then((x) => SITE.use('/api', xR));\n", "catch": OTHER + "let x = new Other();\ntry { x = new X(); } catch {}\nSITE.use('/api', xR);\n",
    "member of the outer": "const all = {};\nall.x = new X();\nSITE.use('/api', all.xR);\n", "member given twice": OTHER + "const all = { x: new Other() };\nall.x = new X();\nSITE.use('/api', all.xR);\n", "??=": OTHER + "let x = given && new Other();\nx ??= new X();\nSITE.use('/api', xR);\n",
    "by a function above": "function part(x) { return xR; }\nSITE.use('/api', part(new X()));\n", "comma": "const x = (log(), new X());\nSITE.use('/api', xR);\n", "new without brackets": "const x = new X;\nSITE.use('/api', xR);\n", "reflect": "const x = Reflect.construct(X, []);\nSITE.use('/api', xR);\n",
}
EXTENDS = {"no": None, "derived": "import { Shop } from './shop';\nexport class Orders extends Shop {\n  list() {}\n}\n", "derived with a local app": "import express from 'express';\nimport { Shop } from './shop';\nexport class Orders extends Shop {\n  constructor() {\n    super();\n    const app = express();\n    app.use(log);\n  }\n}\n"}
SITES = {"top": "import express from 'express';\nIMPORTconst site = express();\nsite.get('/status', ok);\nHANGsite.listen(3000);\n",
         "class": "import express from 'express';\nIMPORTclass Site {\n  constructor() {\n    this.app = express();\n    this.app.get('/status', ok);\n    this.hang();\n  }\n  hang() {\n    HANG  }\n  listen() { this.app.listen(3000); }\n}\nnew Site().listen();\n"}
place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent)); count = collections.Counter(); wrong = collections.Counter(); shown = {}; rights = collections.Counter(); began = time.time()
for gives, held, extends, site in itertools.product(GIVES, HELD, EXTENDS, SITES):
    body, reach, out = GIVES[gives]
    if held == "destructured" and not out: continue
    name = "Orders" if EXTENDS[extends] else "Shop"
    files = {"package.json": '{"name": "shop", "type": "module", "dependencies": {"express": "5"}}', "src/shop.ts": f"import express from 'express';\nexport class Shop {{\n{body}}}\n",
             "src/main.ts": SITES[site].replace("IMPORT", f"import {{ {name} }} from './{'orders' if EXTENDS[extends] else 'shop'}';\n").replace("HANG", HELD[held].replace("SITE", "site" if site == "top" else "this.app").replace("X()", f"{name}()").replace("new X;", f"new {name};").replace("(X,", f"({name},").replace(": X ", f": {name} ").replace("as X;", f"as {name};").replace(")R", f"){reach}").replace("xR", f"x{reach}").replace("D }", f"{out} }}"))}
    if EXTENDS[extends]: files["src/orders.ts"] = EXTENDS[extends]
    base = place / "shop"; shutil.rmtree(base, ignore_errors=True)
    for file, text in files.items(): (base / file).parent.mkdir(parents=True, exist_ok=True); (base / file).write_text(text, encoding="utf-8")
    _, ways, gaps = adopt_ways.find(base)
    routes = [(way.name.split(" ", 1)[1].split(" in ")[0], way.unsure) for way in ways if way.kind == "route"]
    bad = [one for one, unsure in routes if not unsure and one not in {"/api/health", "/status"}]
    state = "WRONG" if bad else "not listed" if len({one for one, _ in routes}) < 2 else "marked" if any(unsure for _, unsure in routes) else "right"
    count[state] += 1; rights[held, gives] += state == "right"
    if state == "not listed" and "-m" in sys.argv: print(gives, "|", held, "|", extends, "|", site, routes, [gap[:140] for gap in gaps])
    if bad:
        for axis, value in zip(("gives", "held", "extends", "site"), (gives, held, extends, site)): wrong[axis, value] += 1
        shown.setdefault((gives, held), (extends, site, bad, [gap[:120] for gap in gaps], files["src/main.ts"]))
shutil.rmtree(place, ignore_errors=True)
print(sum(count.values()), "programs", dict(count), round(time.time() - began, 1), "s")
for key, number in sorted(wrong.items()): print("   wrong with", *key, number)
if "-v" in sys.argv:
    for key, (extends, site, bad, gaps, text) in list(shown.items())[:30]: print(key, extends, site, bad, gaps)
