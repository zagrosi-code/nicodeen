"""Programs in which a class that keeps an application is hung up below /api, in every mixture of how it gets that, what extends it, what adds routes and how it is hung up.
The right address of every route is known: /api and its own path. Usage: make.py TREE [js|py] [PART/PARTS] [-v]"""
import collections, itertools, shutil, sys, tempfile, time, zlib
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
JS = "py" not in sys.argv
HEALTH = "this.app.get('/health', ok);"
GIVES = {"field": f"  app = express();\n  constructor() {{ {HEALTH} }}\n", "constructor": f"  constructor() {{\n    this.app = express();\n    {HEALTH}\n  }}\n",
         "typed": f"  public app: Express;\n  constructor() {{\n    this.app = express();\n    {HEALTH}\n  }}\n", "local": "  constructor() {\n    const app = express();\n    app.get('/health', ok);\n    this.app = app;\n  }\n"}
# name -> (import line, what stands behind `extends`, how the base file hands its class out)
BASES = {"none": None, "own name": ("import { Shop } from './shop';\n", "Shop"), "renamed": ("import { Shop as Base } from './shop';\n", "Base"), "namespace": ("import * as lib from './shop';\n", "lib.Shop"),
         "required": ("const Base = require('./shop').Shop;\n", "Base"), "default": ("import Base from './shop-default';\n", "Base"), "mixin": ("import { Shop } from './shop';\nconst logged = (Of) => class extends Of { log() {} };\n", "logged(Shop)"),
         "passed on": ("import { Core } from './index';\n", "Core"), "over one": ("import { Middle } from './middle';\n", "Middle"), "assigned": ("import { Shop } from './shop';\nconst Base = Shop;\n", "Base")}
ADDS = {"nothing": "", "this": "  constructor() { super(); this.app.get('/items/:id', one); }\n", "const app": "  constructor() {\n    super();\n    const app = this.app;\n    app.get('/items/:id', one);\n  }\n",
        "taken out": "  constructor() {\n    super();\n    const { app } = this;\n    app.get('/items/:id', one);\n  }\n", "parameter": "  add(app = this.app) { app.get('/items/:id', one); }\n",
        "function": "  constructor() { super(); this.add(this.app); }\n  add(app) { app.get('/items/:id', one); }\n", "local of its own": "  constructor() {\n    super();\n    const app = express();\n    app.use(this.app);\n    app.get('/items/:id', one);\n    this.app = app;\n  }\n"}
HANGS = {"new": "SITE.use('/api', new X().app);\n", "name": "const x = new X();\nSITE.use('/api', x.app);\n", "function": "const make = () => new X();\nSITE.use('/api', make().app);\n", "function, named": "function make() {\n  const made = new X();\n  return made;\n}\nconst x = make();\nSITE.use('/api', x.app);\n",
         "object": "const shops = { x: new X() };\nSITE.use('/api', shops.x.app);\n", "each": "[new X()].forEach((one) => SITE.use('/api', one.app));\n", "loop": "for (const one of [new X()]) SITE.use('/api', one.app);\n",
         "parameter": "function hang(one) { SITE.use('/api', one.app); }\nhang(new X());\n", "taken out": "const { app } = new X();\nSITE.use('/api', app);\n", "static": "class Shops { static make() { return new X(); } }\nSITE.use('/api', Shops.make().app);\n"}
SITES = {"top": "import express from 'express';\nIMPORTconst site = express();\nsite.get('/status', ok);\nHANGsite.listen(3000);\n",
         "class": "import express from 'express';\nIMPORTclass Site {\n  constructor() {\n    this.app = express();\n    this.app.get('/status', ok);\n    HANG  }\n  listen() { this.app.listen(3000); }\n}\nnew Site().listen();\n",
         "class with const app": "import express from 'express';\nIMPORTclass Site {\n  app = express();\n  start() {\n    const app = this.app;\n    app.get('/status', ok);\n    HANG    app.listen(3000);\n  }\n}\nnew Site().start();\n"}
PACKAGE = '{"name": "shop", "type": "module", "dependencies": {"express": "5"}}'
def script(gives, base, adds, hangs, site):
    held = {"package.json": PACKAGE, "src/shop.ts": f"import express from 'express';\nexport class Shop {{\n{GIVES[gives]}}}\n"}
    name, taken, right = "Shop", "import { Shop } from './shop';\n", {"/api/health", "/status"}
    if BASES[base]:
        line, above = BASES[base]
        held["src/orders.ts"] = f"import express from 'express';\n{line}export class Orders extends {above} {{\n{ADDS[adds]}}}\n"
        held |= {"src/shop-default.ts": held["src/shop.ts"].replace("export class", "export default class")} if base == "default" else {"src/index.ts": "export { Shop as Core } from './shop';\n"} if base == "passed on" else {"src/middle.ts": "import { Shop } from './shop';\nexport class Middle extends Shop {\n  log() {}\n}\n"} if base == "over one" else {}
        if base == "default": del held["src/shop.ts"]
        name, taken = "Orders", "import { Orders } from './orders';\n"
        right |= {"/api/items/:id"} if adds != "nothing" else set()
    on = {"top": "site", "class": "this.app", "class with const app": "app"}[site]
    held["src/main.ts"] = SITES[site].replace("IMPORT", taken).replace("HANG", HANGS[hangs].replace("SITE", on).replace("X()", name + "()"))
    return held, right
PY_GIVES = {"app": "        self.app = FastAPI()\n        self.app.add_api_route('/health', self.ok)\n", "local": "        app = FastAPI()\n        app.add_api_route('/health', self.ok)\n        self.app = app\n", "decorated": "        self.app = FastAPI()\n\n        @self.app.get('/health')\n        def ok(): ...\n"}
PY_BASES = {"none": None, "own name": ("from core.shop import Shop\n", "Shop"), "renamed": ("from core.shop import Shop as Base\n", "Base"), "module": ("from core import shop\n", "shop.Shop"), "module renamed": ("import core.shop as lib\n", "lib.Shop"),
            "passed on": ("from core import Shop\n", "Shop"), "over one": ("from core.middle import Middle\n", "Middle"), "mixin": ("from core.shop import Shop\nclass Logged: ...\n", "Logged, Shop"), "generic": ("from core.shop import Shop\n", "Shop, Generic[T]"), "assigned": ("from core.shop import Shop\nBase = Shop\n", "Base")}
PY_ADDS = {"nothing": "    pass\n", "self": "    def __init__(self):\n        super().__init__()\n        self.app.add_api_route('/items/{id}', self.one)\n", "app": "    def __init__(self):\n        super().__init__()\n        app = self.app\n        app.add_api_route('/items/{id}', self.one)\n",
           "decorated": "    def __init__(self):\n        super().__init__()\n        app = self.app\n\n        @app.get('/items/{id}')\n        def one(id): ...\n", "parameter": "    def __init__(self):\n        super().__init__()\n        self.add(self.app)\n\n    def add(self, app):\n        app.add_api_route('/items/{id}', self.one)\n"}
PY_HANGS = {"new": "SITE.mount('/api', X().app)\n", "name": "x = X()\nSITE.mount('/api', x.app)\n", "function": "def make():\n    return X()\n\nSITE.mount('/api', make().app)\n", "object": "shops = {'x': X()}\nSITE.mount('/api', shops['x'].app)\n",
            "loop": "for one in [X()]:\n    SITE.mount('/api', one.app)\n", "parameter": "def hang(one):\n    SITE.mount('/api', one.app)\n\nhang(X())\n", "keyword": "SITE.mount(path='/api', app=X().app)\n"}
PY_SITES = {"top": "from fastapi import FastAPI\nIMPORTsite = FastAPI()\nsite.add_api_route('/status', ok)\nHANG", "class": "from fastapi import FastAPI\nIMPORT\nclass Site:\n    def __init__(self):\n        self.app = FastAPI()\n        self.app.add_api_route('/status', ok)\nHANG\nsite = Site().app\n"}
def python(gives, base, adds, hangs, site):
    held = {"pyproject.toml": '[project]\nname = "shop"\ndependencies = ["fastapi"]\n', "core/shop.py": f"from fastapi import FastAPI\n\nclass Shop:\n    def __init__(self):\n{PY_GIVES[gives]}", "core/__init__.py": "from .shop import Shop\n" if base == "passed on" else ""}
    name, taken, right = "Shop", "from core.shop import Shop\n", {"/api/health", "/status"}
    if PY_BASES[base]:
        line, above = PY_BASES[base]
        held |= {"core/orders.py": f"{line}\nclass Orders({above}):\n{PY_ADDS[adds]}"} | ({"core/middle.py": "from .shop import Shop\n\nclass Middle(Shop):\n    def log(self): ...\n"} if base == "over one" else {})
        name, taken = "Orders", "from core.orders import Orders\n"
        right |= {"/api/items/{id}"} if adds != "nothing" else set()
    hang = PY_HANGS[hangs].replace("SITE", "site" if site == "top" else "self.app").replace("X()", name + "()")
    held["main.py"] = PY_SITES[site].replace("IMPORT", taken).replace("HANG", hang if site == "top" else "".join(f"        {row}\n" if row else "\n" for row in hang.splitlines()))
    return held, right
made, axes = (script, (GIVES, BASES, ADDS, HANGS, SITES)) if JS else (python, (PY_GIVES, PY_BASES, PY_ADDS, PY_HANGS, PY_SITES))
if "more" in sys.argv:
    sys.path.insert(0, str(Path(__file__).resolve().parent)); import more
    axes = (*axes[:3], more.JS if JS else more.PY, axes[4]); HANGS, PY_HANGS = more.JS, more.PY
part, parts = next((map(int, one.split("/")) for one in sys.argv if one.count("/") == 1 and one.replace("/", "").isdigit()), (0, 1))
place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent)); count = collections.Counter(); wrong = collections.Counter(); shown = {}; began = time.time(); ways_by = collections.Counter()
rows = [row for row in itertools.product(*axes) if axes[1][row[1]] or row[2] == "nothing"]
for number, row in enumerate(rows):
    if zlib.crc32(repr(row).encode()) % parts != part: continue
    files, right = made(*row); base = place / "shop"; shutil.rmtree(base, ignore_errors=True)
    for file, text in files.items(): (base / file).parent.mkdir(parents=True, exist_ok=True); (base / file).write_text(text, encoding="utf-8")
    _, ways, gaps = adopt_ways.find(base)
    routes = [(way.name.split(" ", 1)[1].split(" in ")[0], way.unsure) for way in ways if way.kind == "route"]
    bad = [one for one, unsure in routes if not unsure and one not in right]
    if "own" in sys.argv: bad = [one for one in bad if one.endswith("/status")]
    state = "WRONG" if bad else "not listed" if len({one for one, _ in routes}) < len(right) else "marked" if any(unsure for _, unsure in routes) else "right"
    count[state] += 1; ways_by[row[1], row[3], state] += 1
    if bad:
        for axis, value in zip(("gives", "extends", "adds", "hangs", "site"), row): wrong[axis, value] += 1
        shown.setdefault((row[1], row[2], row[3]), (row, bad, gaps))
shutil.rmtree(place, ignore_errors=True)
print(sum(count.values()), "programs", dict(count), round(time.time() - began, 1), "s")
for key, number in sorted(wrong.items()): print("   wrong with", *key, number)
if "-v" in sys.argv:
    for key, (row, bad, gaps) in list(shown.items())[:25]: print(row, bad, [gap[:110] for gap in gaps])
