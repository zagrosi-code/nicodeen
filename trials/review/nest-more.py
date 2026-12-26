"""More forms in which a NestJS server hangs under an address of another one, by ways a real monorepo uses; each must be marked, none may be `certain` without the address."""
import sys, tempfile
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
PACKAGE = '{"private": true, "dependencies": {"@nestjs/core": "10", "@nestjs/platform-express": "10", "express": "4"}}'
ORDERS = "import { Controller, Get } from '@nestjs/common';\n@Controller('orders')\nexport class OrdersController {\n  @Get(':id')\n  one() {}\n}\n"
MODULE = "import { Module } from '@nestjs/common';\nimport { OrdersController } from './orders.controller';\n@Module({ controllers: [OrdersController] })\nexport class AppModule {}\n"
TOP = "import { NestFactory } from '@nestjs/core';\nimport { ExpressAdapter } from '@nestjs/platform-express';\nimport express from 'express';\nimport { AppModule } from './app.module';\n"
SITE = "import express from 'express';\nconst site = express();\n"
C = "NestFactory.create(AppModule)"
UNDER = {
    "a third class hands the method on": {"src/nest.ts": TOP + f"export class Made {{\n  async init() {{\n    const app = await {C};\n    return app.getHttpAdapter().getInstance();\n  }}\n}}\n", "src/hold.ts": "import { Made } from './nest';\nexport class Hold {\n  private made = new Made();\n  server() { return this.made.init(); }\n}\n", "src/site.ts": SITE + "import { Hold } from './hold';\nsite.use('/nest', await new Hold().server());\nsite.listen(3000);\n"},
    "told through the constructor": {"src/nest.ts": TOP + f"export class Made {{\n  constructor(private readonly server: express.Express) {{}}\n  async init() {{\n    const app = await NestFactory.create(AppModule, new ExpressAdapter(this.server));\n    await app.init();\n  }}\n}}\n", "src/site.ts": SITE + "import { Made } from './nest';\nconst inner = express();\nawait new Made(inner).init();\nsite.use('/nest', inner);\nsite.listen(3000);\n"},
    "told as an argument": {"src/nest.ts": TOP + "export const start = async (server: express.Express) => {\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(server));\n  await app.init();\n};\n", "src/site.ts": SITE + "import { start } from './nest';\nconst inner = express();\nawait start(inner);\nsite.use('/nest', inner);\nsite.listen(3000);\n"},
    "told in an object": {"src/nest.ts": TOP + "export const start = async ({ server }: { server: express.Express }) => {\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(server));\n  await app.init();\n};\n", "src/site.ts": SITE + "import { start } from './nest';\nconst inner = express();\nawait start({ server: inner });\nsite.use('/nest', inner);\nsite.listen(3000);\n"},
    "told what a function makes": {"src/make.ts": "import express from 'express';\nexport const inner = express();\nexport const make = () => inner;\n", "src/nest.ts": TOP + "import { make } from './make';\nexport const start = async () => {\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(make()));\n  await app.init();\n};\n", "src/site.ts": SITE + "import { inner } from './make';\nimport { start } from './nest';\nawait start();\nsite.use('/nest', inner);\nsite.listen(3000);\n"},
    "a member of a global": {"src/nest.ts": TOP + f"export async function start() {{\n  const app = await {C};\n  globalThis.nest = app.getHttpAdapter().getInstance();\n}}\n", "src/site.ts": SITE + "import { start } from './nest';\nawait start();\nsite.use('/nest', globalThis.nest);\nsite.listen(3000);\n"},
    "kept in a map": {"src/nest.ts": TOP + f"export const kept = new Map();\nexport async function start() {{\n  const app = await {C};\n  kept.set('nest', app.getHttpAdapter().getInstance());\n}}\n", "src/site.ts": SITE + "import { kept, start } from './nest';\nawait start();\nsite.use('/nest', kept.get('nest'));\nsite.listen(3000);\n"},
    "given to a callback": {"src/nest.ts": TOP + f"export async function start(done) {{\n  const app = await {C};\n  done(app.getHttpAdapter().getInstance());\n}}\n", "src/site.ts": SITE + "import { start } from './nest';\nstart((inner) => { site.use('/nest', inner); });\nsite.listen(3000);\n"},
    "an event gives it": {"src/nest.ts": TOP + f"export const ready = new EventEmitter();\nexport async function start() {{\n  const app = await {C};\n  ready.emit('up', app.getHttpAdapter().getInstance());\n}}\n", "src/site.ts": SITE + "import { ready } from './nest';\nready.on('up', (inner) => site.use('/nest', inner));\nsite.listen(3000);\n"},
    "hung up in its own function": {"src/main.ts": TOP + f"async function boot() {{\n  const site = express();\n  const app = await {C};\n  await app.init();\n  site.use('/nest', app.getHttpAdapter().getInstance());\n  site.listen(3000);\n}}\nboot();\n"},
    "told and hung up in one function": {"src/main.ts": TOP + "async function boot() {\n  const site = express();\n  const inner = express();\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(inner));\n  await app.init();\n  site.use('/nest', inner);\n  site.listen(3000);\n}\nboot();\n"},
    "a name for the address": {"src/main.ts": TOP + f"const PLACE = '/nest';\nasync function boot() {{\n  const site = express();\n  const app = await {C};\n  site.use(PLACE, app.getHttpAdapter().getInstance());\n  site.listen(3000);\n}}\nboot();\n"},
    "a template for the address": {"src/main.ts": TOP + f"async function boot() {{\n  const site = express();\n  const app = await {C};\n  site.use(`/${{process.env.PLACE}}`, app.getHttpAdapter().getInstance());\n  site.listen(3000);\n}}\nboot();\n"},
    "a wildcard of express": {"src/main.ts": TOP + "async function boot() {\n  const site = express();\n  const inner = express();\n  await NestFactory.create(AppModule, new ExpressAdapter(inner));\n  site.all('/nest/*', (req, res) => { req.url = req.url.slice(5); inner(req, res); });\n  site.listen(3000);\n}\nboot();\n"},
    "a virtual host": {"src/main.ts": TOP + "async function boot() {\n  const site = express();\n  const inner = express();\n  await NestFactory.create(AppModule, new ExpressAdapter(inner));\n  site.use('/nest', vhost('api.example.com', inner));\n  site.listen(3000);\n}\nboot();\n"},
    "Next.js answers with it": {"src/main.ts": TOP + f"let handler;\nexport async function made() {{\n  if (!handler) {{\n    const app = await {C};\n    await app.init();\n    handler = app.getHttpServer().listeners('request')[0];\n  }}\n  return handler;\n}}\n", "src/site.ts": SITE + "import { made } from './main';\nsite.use('/nest', await made());\nsite.listen(3000);\n"},
    "koa mounts its callback": {"src/main.ts": TOP + f"async function boot() {{\n  const site = new Koa();\n  const app = await {C};\n  const inner = app.getHttpAdapter().getInstance();\n  site.use(mount('/nest', c2k(inner)));\n  site.listen(3000);\n}}\nboot();\n"},
    "a method of the application": {"src/nest.ts": TOP + f"export class Nest {{\n  app;\n  async start() {{ this.app = await {C}; await this.app.init(); }}\n  get server() {{ return this.app.getHttpAdapter().getInstance(); }}\n}}\n", "src/site.ts": SITE + "import { Nest } from './nest';\nconst nest = new Nest();\nawait nest.start();\nsite.use('/nest', nest.server);\nsite.listen(3000);\n"},
    "exported again by an index": {"src/nest.ts": TOP + f"export async function made() {{\n  const app = await {C};\n  return app.getHttpAdapter().getInstance();\n}}\n", "src/index.ts": "export * from './nest';\n", "src/site.ts": SITE + "import { made } from './index';\nsite.use('/nest', await made());\nsite.listen(3000);\n"},
    "exported again under a name": {"src/nest.ts": TOP + f"export async function made() {{\n  const app = await {C};\n  return app.getHttpAdapter().getInstance();\n}}\n", "src/index.ts": "export { made as nest } from './nest';\n", "src/site.ts": SITE + "import { nest } from './index';\nsite.use('/nest', await nest());\nsite.listen(3000);\n"},
    "imported while it runs": {"src/nest.ts": TOP + f"export async function made() {{\n  const app = await {C};\n  return app.getHttpAdapter().getInstance();\n}}\n", "src/site.ts": SITE + "const { made } = await import('./nest');\nsite.use('/nest', await made());\nsite.listen(3000);\n"},
    "imported while it runs, in one line": {"src/nest.ts": TOP + f"export async function made() {{\n  const app = await {C};\n  return app.getHttpAdapter().getInstance();\n}}\n", "src/site.ts": SITE + "site.use('/nest', await (await import('./nest')).made());\nsite.listen(3000);\n"},
    "a promise of all": {"src/nest.ts": TOP + f"export async function made() {{\n  const app = await {C};\n  return app.getHttpAdapter().getInstance();\n}}\n", "src/site.ts": SITE + "import { made } from './nest';\nconst [inner, other] = await Promise.all([made(), later()]);\nsite.use('/nest', inner);\nsite.listen(3000);\n"},
    "a promise, later": {"src/nest.ts": TOP + f"export async function made() {{\n  const app = await {C};\n  return app.getHttpAdapter().getInstance();\n}}\n", "src/site.ts": SITE + "import { made } from './nest';\nmade().then((inner) => { site.use('/nest', inner); site.listen(3000); });\n"},
    "another package of the repository": {"package.json": '{"private": true, "workspaces": ["packages/*"], "dependencies": {"@nestjs/core": "10", "express": "4"}}', "packages/nest/package.json": '{"name": "@shop/nest", "main": "src/nest.ts"}', "packages/nest/src/nest.ts": TOP.replace("./app.module", "../../../src/app.module") + f"export async function made() {{\n  const app = await {C};\n  return app.getHttpAdapter().getInstance();\n}}\n", "packages/site/package.json": '{"name": "@shop/site"}', "packages/site/src/site.ts": SITE + "import { made } from '@shop/nest';\nsite.use('/nest', await made());\nsite.listen(3000);\n"},
}
ROOT = {
    "starts itself": {"src/main.ts": TOP + f"async function boot() {{\n  const app = await {C};\n  await app.listen(3000);\n}}\nboot();\n"},
    "an adapter of its own": {"src/main.ts": TOP + "async function boot() {\n  const app = await NestFactory.create(AppModule, new ExpressAdapter());\n  await app.listen(3000);\n}\nboot();\n"},
    "static files on its server": {"src/main.ts": TOP + f"async function boot() {{\n  const app = await {C};\n  const server = app.getHttpAdapter().getInstance();\n  server.use('/files', express.static('files'));\n  server.get('/health', (req, res) => res.send('ok'));\n  await app.listen(3000);\n}}\nboot();\n"},
    "another router on its server": {"src/main.ts": TOP + f"const extra = express.Router();\nextra.get('/more', more);\nasync function boot() {{\n  const app = await {C};\n  app.getHttpAdapter().getInstance().use('/extra', extra);\n  await app.listen(3000);\n}}\nboot();\n"},
    "tests ask its server": {"src/main.ts": TOP + f"async function boot() {{\n  const app = await {C};\n  await app.listen(3000);\n}}\nboot();\n", "test/orders.e2e-spec.ts": "import * as request from 'supertest';\nlet app;\nbeforeAll(async () => { app = (await Test.createTestingModule({ imports: [AppModule] }).compile()).createNestApplication(); await app.init(); });\nit('one', () => request(app.getHttpServer()).get('/orders/1').expect(200));\n"},
}
wrong = other = 0
for kind, cases in (("under an address", UNDER), ("at the root", ROOT)):
    print("##", kind)
    for name, files in cases.items():
        with tempfile.TemporaryDirectory() as place:
            base = Path(place).resolve() / "shop"
            for file, text in ({"package.json": PACKAGE, "src/app.module.ts": MODULE, "src/orders.controller.ts": ORDERS} | files).items():
                (base / file).parent.mkdir(parents=True, exist_ok=True); (base / file).write_text(text, encoding="utf-8")
            _, ways, gaps = adopt_ways.find(base)
            rows = [(way.name, bool(way.unsure)) for way in ways if way.kind == "route"]
        told = [row for row in rows if "/orders" in row[0]]
        if kind.startswith("under"):
            bad = any("/nest" not in name_ and not marked for name_, marked in told); wrong += bad
            print(f"   {'WRONG' if bad else 'ok   '} {name:<42} {told}")
        else:
            off = any(marked for _, marked in told); other += off
            print(f"   {'marked' if off else 'ok    '} {name:<42} {told}")
print("wrongly certain:", wrong, " marked without need:", other)
