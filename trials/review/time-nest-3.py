"""Time the whole look for ways into a program (`adopt survey`) on NestJS and Express projects with one hostile file, CPU seconds, each stopped at 60 s."""
import subprocess, sys, tempfile
from pathlib import Path
tree, size = Path(sys.argv[1]).resolve(), int(sys.argv[2]) if len(sys.argv) > 2 else 128_000
CODE = '''
import sys, time; sys.dont_write_bytecode = True
from pathlib import Path
root, project = Path(sys.argv[1]), Path(sys.argv[2]); sys.path.insert(0, str(root / "scripts"))
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
begun = time.process_time(); rows = adopt_ways.find(project); ways = rows.ways if hasattr(rows, "ways") else rows
print(f"{time.process_time() - begun:7.2f} s  {len(ways)} ways")
'''
NEST = {"package.json": '{"private": true, "dependencies": {"@nestjs/core": "10", "@nestjs/platform-express": "10", "express": "4"}}',
        "src/app.module.ts": "import { Module } from '@nestjs/common';\nimport { OrdersController } from './orders.controller';\n@Module({ controllers: [OrdersController] })\nexport class AppModule {}\n",
        "src/orders.controller.ts": "import { Controller, Get } from '@nestjs/common';\n@Controller('orders')\nexport class OrdersController {\n  @Get(':id')\n  one() {}\n}\n"}
HEAD = "import { ExpressAdapter } from '@nestjs/platform-express'\nimport express from 'express'\nconst inner = express()\nexport async function made() {\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(inner))\n  return app.getHttpAdapter().getInstance()\n}\n"
UNITS = {
    "ordinary lines, no semicolon": "  site.use('/orders', guard, list)\n  const shown = make({ a: 1, b: two(three), c: [four, five] })\n",
    "one endless line": "site.use('/orders', guard, list) ",
    "return without end": "return a ",
    "names and commas": "inner, ",
    "open brackets": "site.use('/a', (",
    "equals signs": "inner = inner ",
    "typed names": "inner: Express ",
    "export without end": "export inner ",
    "getInstance everywhere": "app.getHttpAdapter().getInstance() ",
    "getInstance in lists": "[app.getHttpAdapter().getInstance(), ",
    "adapters everywhere": "new ExpressAdapter(inner) ",
    "adapters nested": "new ExpressAdapter(",
    "patterns": "const { inner: a, ",
    "patterns, whole": "const { server: inner } = made\n",
    "members": "this.server.inner.",
    "generics": "getInstance<Express<",
    "awaits": "await await ",
    "brackets and spaces": "( ( (",
    "own adapters": "class Own extends ExpressAdapter {}\n",
    "emit": "emit('request', a, ",
    "commas and lines": "a,\n",
    "lets": "let a, inner, b\n",
    "casts": "inner as any as ",
    "or": "inner = inner ?? ",
    "calls of members": "inner.a().",
    "templates": "`${inner}` ",
    "comments": "/* inner */ ",
    "spaces": " ",
    "lines": "\n",
}
only = sys.argv[3:]
with tempfile.TemporaryDirectory() as place:
    for number, (name, unit) in enumerate(UNITS.items()):
        if only and not any(word in name for word in only):
            continue
        base = Path(place) / str(number)
        for file, text in (NEST | {"src/main.ts": HEAD + (unit * (size // len(unit) + 1))[:size]}).items():
            (base / file).parent.mkdir(parents=True, exist_ok=True); (base / file).write_text(text, encoding="utf-8")
        try:
            done = subprocess.run([sys.executable, "-I", "-B", "-c", CODE, str(tree), str(base)], capture_output=True, text=True, timeout=60)
            said = done.stdout.strip() or done.stderr.strip()[-300:]
        except subprocess.TimeoutExpired:
            said = "   > 60 s, stopped"
        print(f"{size:>7} {name:<30} {said}", flush=True)
