"""routing-controllers and NestJS prefixes: what the program's settings can say of the address in front, and what `adopt survey` says."""
import sys, tempfile
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
RC = '{"private": true, "dependencies": {"routing-controllers": "0.11", "express": "4"}}'
RCO = "import { Get, JsonController } from 'routing-controllers';\n@JsonController('/orders')\nexport class OrdersController {\n  @Get('/:id')\n  one() {}\n}\n"
RCT = "import express from 'express';\nimport { createExpressServer, useExpressServer } from 'routing-controllers';\nimport { OrdersController } from './orders.controller';\n"
NEST = '{"private": true, "dependencies": {"@nestjs/core": "10", "express": "4"}}'
NO = "import { Controller, Get } from '@nestjs/common';\n@Controller('orders')\nexport class OrdersController {\n  @Get(':id')\n  one() {}\n}\n"
NM = "import { Module } from '@nestjs/common';\nimport { OrdersController } from './orders.controller';\n@Module({ controllers: [OrdersController] })\nexport class AppModule {}\n"
NT = "import { NestFactory } from '@nestjs/core';\nimport { AppModule } from './app.module';\n"
CASES = {  # name: (files, the right answer, or None where it can only be "may begin earlier")
    "rc, a prefix": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "createExpressServer({ routePrefix: '/api', controllers: [OrdersController] }).listen(3000);\n"}, "/api/orders/:id"),
    "rc, a prefix without slash": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "createExpressServer({ routePrefix: 'api', controllers: [OrdersController] }).listen(3000);\n"}, "/api/orders/:id"),
    "rc, a prefix behind what is spread": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "const base = { cors: true };\ncreateExpressServer({ ...base, routePrefix: '/api', controllers: [OrdersController] }).listen(3000);\n"}, "/api/orders/:id"),
    "rc, a prefix before what is spread": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "const base = { routePrefix: '/v2' };\ncreateExpressServer({ routePrefix: '/api', controllers: [OrdersController], ...base }).listen(3000);\n"}, None),
    "rc, only what is spread": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "const base = { routePrefix: '/v2' };\ncreateExpressServer({ controllers: [OrdersController], ...base }).listen(3000);\n"}, None),
    "rc, a shorthand": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "const routePrefix = '/api';\ncreateExpressServer({ routePrefix, controllers: [OrdersController] }).listen(3000);\n"}, "/api/orders/:id"),
    "rc, from the environment": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "createExpressServer({ routePrefix: process.env.PREFIX, controllers: [OrdersController] }).listen(3000);\n"}, None),
    "rc, a condition": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "createExpressServer({ routePrefix: live ? '/api' : '/dev', controllers: [OrdersController] }).listen(3000);\n"}, None),
    "rc, a template": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "createExpressServer({ routePrefix: `/${version}/api`, controllers: [OrdersController] }).listen(3000);\n"}, None),
    "rc, settings of a function": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/set.ts": "export const settings = () => ({ routePrefix: '/api', controllers: [OrdersController] });\n", "src/main.ts": RCT + "import { settings } from './set';\ncreateExpressServer(settings()).listen(3000);\n"}, None),
    "rc, two servers": ({"package.json": RC, "src/orders.controller.ts": RCO, "src/main.ts": RCT + "createExpressServer({ routePrefix: '/api', controllers: [OrdersController] }).listen(3000);\ncreateExpressServer({ controllers: [OrdersController] }).listen(3001);\n"}, None),
    "nest, a prefix": ({"package.json": NEST, "src/orders.controller.ts": NO, "src/app.module.ts": NM, "src/main.ts": NT + "const app = await NestFactory.create(AppModule);\napp.setGlobalPrefix('api');\nawait app.listen(3000);\n"}, "/api/orders/:id"),
    "nest, a prefix with excluded ones": ({"package.json": NEST, "src/orders.controller.ts": NO, "src/app.module.ts": NM, "src/main.ts": NT + "const app = await NestFactory.create(AppModule);\napp.setGlobalPrefix('api', { exclude: ['orders/(.*)'] });\nawait app.listen(3000);\n"}, None),
    "nest, a prefix by a function of another file": ({"package.json": NEST, "src/orders.controller.ts": NO, "src/app.module.ts": NM, "src/set.ts": "export const setUp = (app) => { app.setGlobalPrefix('api'); };\n", "src/main.ts": NT + "import { setUp } from './set';\nconst app = await NestFactory.create(AppModule);\nsetUp(app);\nawait app.listen(3000);\n"}, "/api/orders/:id"),
    "nest, a prefix under a condition": ({"package.json": NEST, "src/orders.controller.ts": NO, "src/app.module.ts": NM, "src/main.ts": NT + "const app = await NestFactory.create(AppModule);\nif (process.env.PREFIX) app.setGlobalPrefix(process.env.PREFIX);\nawait app.listen(3000);\n"}, None),
    "nest, versions": ({"package.json": NEST, "src/orders.controller.ts": NO, "src/app.module.ts": NM, "src/main.ts": NT + "const app = await NestFactory.create(AppModule);\napp.enableVersioning({ type: VersioningType.URI, defaultVersion: '1' });\nawait app.listen(3000);\n"}, None),
    "nest, a router module": ({"package.json": NEST, "src/orders.controller.ts": NO, "src/app.module.ts": NM + "export const routes = RouterModule.register([{ path: 'shop', module: AppModule }]);\n", "src/main.ts": NT + "const app = await NestFactory.create(AppModule);\nawait app.listen(3000);\n"}, None),
}
wrong = 0
for name, (files, right) in CASES.items():
    with tempfile.TemporaryDirectory() as place:
        base = Path(place).resolve() / "shop"
        for file, text in files.items():
            (base / file).parent.mkdir(parents=True, exist_ok=True); (base / file).write_text(text, encoding="utf-8")
        _, ways, gaps = adopt_ways.find(base)
    rows = [(way.name, bool(way.unsure)) for way in ways if way.kind == "route"]
    bad = any(not marked and (right is None or said != f"GET {right}") for said, marked in rows) or not rows
    wrong += bad
    print(f"   {'WRONG' if bad else 'needless' if right and any(marked for _, marked in rows) else 'ok   '} {name:<46} {rows}")
print("wrong:", wrong)
