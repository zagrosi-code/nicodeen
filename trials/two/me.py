"""forms.py TREE: `this` or `self` handed on by itself, in every place that somebody may write it: neither the scan nor the survey may end."""
import json, sys, tempfile
from pathlib import Path
sys.dont_write_bytecode = True
ROOT = sys.argv[1]; sys.path.insert(0, ROOT + "/scripts")
import forge as package; package.CLI_PATH = Path(ROOT) / "scripts/zagrosi_skills.py"
from forge.security import security_scan
from forge.adopt import adopt_ways
E = '{"dependencies": {"express": "4.19.2"}}'
N = '{"dependencies": {"@nestjs/core": "10.0.0", "@nestjs/common": "10.0.0"}}'
js = lambda text: {"package.json": E, "app.js": "const express = require('express');\nconst app = express();\n" + text + "app.listen(3000);\n"}
py = lambda text: {"requirements.txt": "flask==3.0.0\n", "main.py": "from flask import Flask\napp = Flask(__name__)\n" + text}
CASES = {
    "this.app = this": js("class Shop {\n  constructor() {\n    this.app = this;\n    this.router = express.Router();\n    this.router.get('/list', this.app);\n  }\n}\napp.use('/shop', new Shop().router);\n"),
    "const self = this": js("class Shop {\n  constructor() {\n    const self = this;\n    this.router = express.Router();\n    this.router.get('/list', self);\n    this.router.get('/more', self.list);\n  }\n  list(req, res) { res.end(); }\n}\napp.use('/shop', new Shop().router);\n"),
    "this handed on": js("class Shop {\n  constructor() { app.get('/list', this); }\n}\nnew Shop();\n"),
    "this at the top": js("app.get('/list', this);\napp.use('/shop', this);\n"),
    "this in a function": js("function shop() { app.get('/list', this); }\nshop.call(app);\n"),
    "this in an arrow": js("const shop = () => { app.get('/list', this); };\nshop();\n"),
    "this in an object": js("const shop = { list() { app.get('/list', this); }, me: this };\nshop.list();\napp.get('/me', shop.me);\n"),
    "list of this": js("class Shop {\n  constructor() { app.get('/list', [this, this.list]); }\n  list(req, res) { res.end(); }\n}\nnew Shop();\n"),
    "bind(this)": js("class Shop {\n  constructor() { app.get('/list', this.list.bind(this)); }\n  list(req, res) { res.end(); }\n}\nnew Shop();\n"),
    "this()": js("class Shop {\n  constructor() { app.get('/list', this()); }\n}\nnew Shop();\n"),
    "nest this": {"package.json": N, "src/orders.controller.ts": "import { Controller, Get } from '@nestjs/common';\n@Controller('orders')\nexport class OrdersController {\n  me = this;\n  @Get('list') list() { return this; }\n}\n", "src/main.ts": "import { NestFactory } from '@nestjs/core';\nclass Main { app = this; async start() { this.app = this; const app = await NestFactory.create(this); await app.listen(3000); } }\nnew Main().start();\n"},
    "self as a view": py("class Shop:\n    def __init__(self):\n        app.add_url_rule('/list', view_func=self)\n    def __call__(self): ...\nShop()\n"),
    "self.me": py("class Shop:\n    def __init__(self):\n        self.me = self\n        app.add_url_rule('/list', view_func=self.me)\n    def __call__(self): ...\nShop()\n"),
    "self without a class": py("def shop(self):\n    app.add_url_rule('/list', view_func=self)\nshop(print)\n"),
    "self at the top": py("app.add_url_rule('/list', view_func=self)\nself.app = self\nself.app.add_url_rule('/more', view_func=self.app)\n"),
    "cls": py("class Shop:\n    @classmethod\n    def make(cls):\n        app.add_url_rule('/list', view_func=cls)\n        cls.me = cls\n        app.add_url_rule('/more', view_func=cls.me)\nShop.make()\n"),
    "a server that is self": {"requirements.txt": "flask==3.0.0\n", "main.py": "from flask import Flask\nclass Shop(Flask):\n    def __init__(self):\n        super().__init__(__name__)\n        self.app = self\n        self.app.add_url_rule('/list', view_func=self.list)\n    def list(self): ...\nShop().app.run()\n"},
    "register self": {"requirements.txt": "fastapi==0.115.0\n", "main.py": "from fastapi import APIRouter, FastAPI\nclass Shop(APIRouter):\n    def __init__(self, app):\n        super().__init__()\n        self.me = self\n        self.get('/list')(self.list)\n        app.include_router(self, prefix='/shop')\n        app.include_router(self.me, prefix='/me')\n    def list(self): ...\napp = FastAPI()\nShop(app)\n"},
    "guard only named": {"package.json": N, "src/app.module.ts": "import { APP_GUARD} from \"@nestjs/core\";\nimport { Module } from '@nestjs/common';\n@Module({ providers: [{ provide: APP_GUARD}, APP_GUARD, { APP_GUARD }, [APP_GUARD]] })\nexport class AppModule {}\n"},
    "django only named": {"requirements.txt": "django==5.0\n", "shop/settings.py": "KEPT = [DEFAULT_PERMISSION_CLASSES]\nREST_FRAMEWORK = {DEFAULT_PERMISSION_CLASSES}\nREST_FRAMEWORK = {'DEFAULT_PERMISSION_CLASSES'}\nMORE = {'DEFAULT_PERMISSION_CLASSES': }\n"},
}
for name, files in CASES.items():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        for file, text in files.items():
            (root / file).parent.mkdir(parents=True, exist_ok=True); (root / file).write_text(text)
        told = []
        try: told.append("scan " + json.dumps([(door["method"], door["path"], door.get("not_found")) for door in security_scan.scan(root)[0]["doors"]]))
        except Exception as error: told.append(f"SCAN ENDS {type(error).__name__}: {error}")
        try: told.append("survey " + json.dumps([(way.name, bool(way.unsure)) for way in adopt_ways.find(root)[1] if way.kind == "route"]))
        except Exception as error: told.append(f"SURVEY ENDS {type(error).__name__}: {error}")
        print(f"{name:22}", " | ".join(told))
