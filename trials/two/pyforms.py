"""The same in Python with FastAPI, and `this.app` in classes that have it from elsewhere."""
import itertools
from forms import PACKAGE
PROJECT = '[project]\nname = "shop"\ndependencies = ["fastapi"]\n'
ME, STATS = "{0}.add_api_route('/me', one)", "{0}.add_api_route('/stats', one)"

def held(a, b, make):
    me, stats = ME.format, STATS.format
    top = "from fastapi import APIRouter, FastAPI\n\n"
    klass = lambda body, more="": (top + more + f"class Users:\n{body}", "from users import Users\n", "Users()")
    given = lambda text, what: (top + text, f"from users import {what.partition('(')[0]}\n", what)
    init = f"    def __init__(self):\n        self.{a} = {make}\n        self.{b} = {make}\n        {me('self.' + a)}\n        {stats('self.' + b)}\n"
    return {
        "init": klass(init),
        "locals": klass(f"    def __init__(self):\n        first = {make}\n        second = {make}\n        {me('first')}\n        {stats('second')}\n        self.{a} = first\n        self.{b} = second\n"),
        "crossed locals": klass(f"    def __init__(self):\n        {a} = {make}\n        {b} = {make}\n        {stats(a)}\n        {me(b)}\n        self.{a} = {b}\n        self.{b} = {a}\n"),
        "together": klass(f"    def __init__(self):\n        self.{a}, self.{b} = {make}, {make}\n        {me('self.' + a)}\n        {stats('self.' + b)}\n"),
        "class body": klass(f"    {a} = {make}\n    {b} = {make}\n    def __init__(self):\n        {me('self.' + a)}\n        {stats('self.' + b)}\n"),
        "class itself": (top + f"class Users:\n    {a} = {make}\n    {b} = {make}\n    {me(a)}\n    {stats(b)}\n", "from users import Users\n", "Users"),
        "decorated": klass(f"    def __init__(self):\n        self.{a} = {make}\n        self.{b} = {make}\n\n        @self.{a}.get('/me')\n        def me(): ...\n\n        @self.{b}.get('/stats')\n        def stats(): ...\n"),
        "methods": klass(f"    def __init__(self):\n        self.{a} = {make}\n        self.{b} = {make}\n        self.first()\n        self.second()\n\n    def first(self):\n        {me('self.' + a)}\n\n    def second(self):\n        {stats('self.' + b)}\n"),
        "properties": klass(f"    def __init__(self):\n        self._first = {make}\n        self._second = {make}\n        {me('self._first')}\n        {stats('self._second')}\n\n    @property\n    def {a}(self):\n        return self._first\n\n    @property\n    def {b}(self):\n        return self._second\n"),
        "crossed properties": klass(f"    def __init__(self):\n        self._{a} = {make}\n        self._{b} = {make}\n        {stats('self._' + a)}\n        {me('self._' + b)}\n\n    @property\n    def {a}(self):\n        return self._{b}\n\n    @property\n    def {b}(self):\n        return self._{a}\n"),
        "base": klass(f"    def __init__(self):\n        super().__init__()\n        self.{b} = {make}\n        {stats('self.' + b)}\n", f"class Base:\n    def __init__(self):\n        self.{a} = {make}\n        {me('self.' + a)}\n\n").__class__((top + f"class Base:\n    def __init__(self):\n        self.{a} = {make}\n        {me('self.' + a)}\n\nclass Users(Base):\n    def __init__(self):\n        super().__init__()\n        self.{b} = {make}\n        {stats('self.' + b)}\n", "from users import Users\n", "Users()")),
        "crossed below": (top + f"class Base:\n    def __init__(self):\n        self.{a} = {make}\n        self.{b} = {make}\n        {stats('self.' + a)}\n        {me('self.' + b)}\n\nclass Users(Base):\n    def __init__(self):\n        super().__init__()\n        self.{a}, self.{b} = self.{b}, self.{a}\n", "from users import Users\n", "Users()"),
        "crossed from another": (top + f"class Inner:\n    def __init__(self):\n        self.{a} = {make}\n        self.{b} = {make}\n        {stats('self.' + a)}\n        {me('self.' + b)}\n\nclass Users:\n    def __init__(self):\n        inner = Inner()\n        self.{a} = inner.{b}\n        self.{b} = inner.{a}\n", "from users import Users\n", "Users()"),
        "one instance": (top + f"class Users:\n{init}\nusers = Users()\n", "from users import users\n", "users"),
        "module": (top + f"{a} = {make}\n{b} = {make}\n{me(a)}\n{stats(b)}\n", "import users\n", "users"),
        "module, crossed": (top + f"first = {make}\nsecond = {make}\n{stats('first')}\n{me('second')}\n{a}, {b} = second, first\n", "import users\n", "users"),
        "object": given(f"from types import SimpleNamespace\n{a} = {make}\n{b} = {make}\n{me(a)}\n{stats(b)}\nusers = SimpleNamespace({a}={a}, {b}={b})\n", "users"),
        "set later": given(f"class Users: ...\nusers = Users()\nusers.{a} = {make}\nusers.{b} = {make}\n{me('users.' + a)}\n{stats('users.' + b)}\n", "users"),
        "one of two": klass(f"    def __init__(self, live=False):\n        first, second = {make}, {make}\n        {me('first')}\n        {stats('second')}\n        self.{b} = {make}\n        if live:\n            self.{a} = second\n        else:\n            self.{a} = first\n"),
        "replaced": klass(f"    def __init__(self):\n        self.{b} = {make}\n        self.{a} = {make}\n        {stats('self.' + a)}\n        self.{a} = {make}\n        {me('self.' + a)}\n"),
        "with setattr": klass(f"    def __init__(self):\n        first, second = {make}, {make}\n        {me('first')}\n        {stats('second')}\n        self.{a} = second\n        self.{b} = first\n        for name, one in (('{a}', first), ('{b}', second)):\n            setattr(self, name, one)\n"),
    }

SITE, OWN = "site = FastAPI()\nsite.add_api_route('/status', one)\n", "from fastapi import FastAPI\n"
def hangs(a, b, made):
    first, second = f"site.mount('/users', {{0}}.{a})\n", f"site.mount('/admin', {{0}}.{b})\n"
    both = first + second
    inside = lambda text, spaces: "".join(" " * spaces + line.replace("site.", "self.app.", 1) + "\n" for line in text.splitlines())
    return {
        "variable": f"{SITE}kept = {made}\n{both.format('kept')}", "directly": f"{SITE}{both.format(made)}", "picked": f"{SITE}kept = {made}\nfirst = kept.{a}\nsecond = kept.{b}\nsite.mount('/users', first)\nsite.mount('/admin', second)\n",
        "only the first": f"{SITE}kept = {made}\n{first.format('kept')}",
        "class": f"class Site:\n    def __init__(self):\n        self.app = FastAPI()\n        self.app.add_api_route('/status', one)\n        self.kept = {made}\n{inside(both.format('self.kept'), 8)}\nsite = Site().app\n",
        "given to a class": f"class Site:\n    def __init__(self, kept):\n        self.app = FastAPI()\n        self.app.add_api_route('/status', one)\n        self.kept = kept\n{inside(both.format('self.kept'), 8)}\nsite = Site({made}).app\n",
        "given to a function": f"{SITE}def hang(kept):\n    {first.format('kept')}    {second.format('kept')}\nhang({made})\n",
        "included": f"{SITE}kept = {made}\nsite.include_router(kept.{a}, prefix='/users')\nsite.include_router(kept.{b}, prefix='/admin')\n",
        "loop": f"{SITE}kept = {made}\nfor path, on in (('/users', kept.{a}), ('/admin', kept.{b})):\n    site.mount(path, on)\n",
        "getattr": f"{SITE}kept = {made}\nsite.mount('/users', getattr(kept, '{a}'))\nsite.mount('/admin', kept.{b})\n",
        "beside its name": f"{SITE}{a} = FastAPI()\n{a}.add_api_route('/other', one)\nkept = {made}\n{both.format('kept')}",
        "a member of that name": f"class Site:\n    def __init__(self):\n        self.{a} = FastAPI()\n        self.{a}.add_api_route('/status', one)\n        kept = {made}\n        self.{a}.mount('/users', kept.{a})\n        self.{a}.mount('/admin', kept.{b})\n\nsite = Site()\n",
    }

def pytwo():
    for (a, b), make in itertools.product((("router", "admin_router"), ("app", "admin")), ("APIRouter()", "FastAPI()")):
        for name, (text, taken, made) in held(a, b, make).items():
            for hang, site in hangs(a, b, made).items():
                yield f"pytwo/{a}/{make[:3]}/{name}/{hang}", {"pyproject.toml": PROJECT, "users.py": text, "main.py": OWN + taken + site}

def pybeside():
    """`self.shop` beside another `shop`."""
    shop = "from fastapi import FastAPI\n\nclass {0}:\n    def __init__(self):\n        self.app = FastAPI()\n        self.app.add_api_route('{1}', one)\n"
    members = {"init": ("    def __init__(self):\n        self.app = FastAPI()\n        self.shop = Shop()\n", ""), "class body": ("    shop = Shop()\n    def __init__(self):\n        self.app = FastAPI()\n", ""), "parameter": ("    def __init__(self, shop):\n        self.app = FastAPI()\n        self.shop = shop\n", "Shop()"),
               "typed parameter": ("    def __init__(self, shop: Shop):\n        self.app = FastAPI()\n        self.shop = shop\n", "Shop()"), "noted": ("    shop: Shop\n    def __init__(self, one):\n        self.app = FastAPI()\n        self.shop = one\n", "Shop()"),
               "property": ("    def __init__(self):\n        self.app = FastAPI()\n        self._shop = Shop()\n\n    @property\n    def shop(self):\n        return self._shop\n", ""), "private": ("    def __init__(self):\n        self.app = FastAPI()\n        self.__shop = Shop()\n", "")}
    others = {"local": ("", "        shop = Other()\n", "", ""), "top": ("shop = Other()\n", "", "", ""), "parameter": ("", "", ", shop", "Other()"), "typed": ("", "", ", shop: Other", "Other()"), "import": ("from named import shop\n", "", "", ""), "module": ("import names as shop\n", "", "", ""),
              "loop": ("", "        for shop in [Other()]: ...\n", "", ""), "with": ("", "        import contextlib\n        with contextlib.nullcontext(Other()) as shop: ...\n", "", ""), "none": ("", "", "", "")}
    for (member, (own, given)), (other, (top, inside, takes, passed)) in itertools.product(members.items(), others.items()):
        for order in ("both", "only this", "only the other"):
            name = "self.__shop" if member == "private" else "self.shop"
            rows = (f"        self.app.mount('/api', {name}.app)\n" if order != "only the other" else "") + (f"        self.app.mount('/v2', shop{'.shop' if other == 'module' else ''}.app)\n" if order != "only this" and other != "none" else "") or "        pass\n"
            yield f"pybeside/{member}/{other}/{order}", {"pyproject.toml": PROJECT, "shop.py": shop.format("Shop", "/me"), "other.py": shop.format("Other", "/stats"), "named.py": "from other import Other\nshop = Other()\n", "names.py": "from other import Other\nshop = Other()\n",
                "main.py": f"from fastapi import FastAPI\nfrom shop import Shop\nfrom other import Other\n{top}\nclass Site:\n{own}\n    def start(self{takes}):\n{inside}{rows}\nSite({given}).start({passed})\n"}

# `this.app` in a class that has it from elsewhere, while the file knows another `app`.
def which():
    own = "class Shop {\n  app = express();\n  constructor() { this.app.get('/me', ok); }\n}\n"
    other = "class Other {\n  thing = express();\n  constructor() { this.thing.get('/stats', ok); }\n}\n"
    sites = {
        "kept parameter": ("class Wrap {\n  constructor(private app: any) {}\n  BODY\n}\n", "new Wrap(new Other().thing)"), "parameter": ("class Wrap {\n  app: any;\n  constructor(one) { this.app = one; }\n  BODY\n}\n", "new Wrap(new Other().thing)"),
        "same parameter": ("class Wrap {\n  app: any;\n  constructor(app) { this.app = app; }\n  BODY\n}\n", "new Wrap(new Other().thing)"), "handed": ("class Wrap {\n  app = new Other().thing;\n  BODY\n}\n", "new Wrap()"),
        "base": ("class Base { app = new Other().thing; }\nclass Wrap extends Base {\n  BODY\n}\n", "new Wrap()"), "base takes it": ("class Base { constructor(public app: any) {} }\nclass Wrap extends Base {\n  BODY\n}\n", "new Wrap(new Other().thing)"),
        "set from outside": ("class Wrap {\n  app: any;\n  BODY\n}\n", "Object.assign(new Wrap(), { app: new Other().thing })"), "set later": ("class Wrap {\n  app: any;\n  BODY\n}\nconst made = new Wrap();\nmade.app = new Other().thing;\n", "made"),
        "heir has its own": ("class Mine extends Shop {\n  BODY\n}\nclass Wrap extends Mine {\n  app = new Other().thing;\n}\n", "new Wrap()"), "getter": ("class Wrap {\n  get app() { return new Other().thing; }\n  BODY\n}\n", "new Wrap()"), "static": ("class Wrap {\n  static app = new Other().thing;\n  static BODY\n}\n", "Wrap"),
        "object": ("const wrap = {\n  app: new Other().thing,\n  BODY,\n};\n", "wrap"), "function": ("function Wrap(this: any) { this.app = new Other().thing; }\nWrap.prototype.hang = function () { USE };\n", "new (Wrap as any)()"), "own": ("class Wrap {\n  app = express();\n  BODY\n}\n", "new Wrap()"),
        "extends Shop": ("class Wrap extends Shop {\n  BODY\n}\n", "new Wrap()"), "in Shop, heir has its own": ("", "new (class extends Shop { app = new Other().thing; })()"), "swapped": ("class Wrap extends Shop {\n  constructor() {\n    super();\n    this.app = new Other().thing;\n  }\n  BODY\n}\n", "new Wrap()"),
        "one of two": ("class Wrap {\n  app: any;\n  constructor(live) {\n    if (live) this.app = new Shop().app;\n    else this.app = new Other().thing;\n  }\n  BODY\n}\n", "new Wrap(false)"), "replaced": ("class Wrap {\n  app = new Shop().app;\n  constructor() { this.app = new Other().thing; }\n  BODY\n}\n", "new Wrap()"),
        "in a list": ("class Wrap {\n  app: any;\n  constructor() { [this.app] = [new Other().thing]; }\n  BODY\n}\n", "new Wrap()"), "by a pattern": ("class Wrap {\n  app: any;\n  constructor() { ({ thing: this.app } = new Other()); }\n  BODY\n}\n", "new Wrap()"), "by a key": ("class Wrap {\n  app: any;\n  constructor() { this['app'] = new Other().thing; }\n  BODY\n}\n", "new Wrap()"),
    }
    uses = {"used": "site.use('/api', this.app);", "route": "this.app.get('/more', ok); site.use('/api', this.app);", "asked": "const { app } = this; site.use('/api', app);", "given": "const hang = (one) => site.use('/api', one); hang(this.app);"}
    for (name, (text, made)), (use, body), where in itertools.product(sites.items(), uses.items(), ("same file", "own file")):
        shop = own.replace("\n}\n", "\n  hang() { USE }\n}\n") if name == "in Shop, heir has its own" else own
        text = (shop + other + text).replace("BODY", "hang() { USE }").replace("USE", body)
        if where == "same file":
            yield f"which/{name}/{use}/{where}", {"package.json": PACKAGE, "src/main.ts": f"import express from 'express';\nconst site = express();\nsite.get('/status', ok);\n{text}new Shop();\n{made}.hang();\nsite.listen(3000);\n"}
        else:
            yield f"which/{name}/{use}/{where}", {"package.json": PACKAGE, "src/main.ts": f"import express from 'express';\nimport {{ Shop }} from './shop';\nconst site = express();\nsite.get('/status', ok);\n{text.replace(own, '')}new Shop();\n{made}.hang();\nsite.listen(3000);\n", "src/shop.ts": f"import express from 'express';\nexport {own}"} if own in text else {"package.json": PACKAGE, "src/main.ts": "import express from 'express';\nconst site = express();\nsite.get('/status', ok);\nsite.listen(3000);\n"}
import moreforms
PARTS = (pytwo, pybeside, which, *moreforms.PARTS)
