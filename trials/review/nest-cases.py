"""My own forms of a NestJS server inside another one: where it hangs under an address, `GET /orders/:id` may not be said as certain."""
import sys, tempfile, time
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
NEST = '{"private": true, "dependencies": {"@nestjs/core": "5"}}'
ORDERS = "import { Controller, Get } from '@nestjs/common';\n@Controller('orders')\nexport class OrdersController {\n  @Get(':id')\n  one() {}\n}\n"
MODULE = "import { OrdersController } from './orders.controller';\n@Module({ controllers: [OrdersController] })\nexport class AppModule {}\n"
C = "NestFactory.create(AppModule)"
UNDER = {
    "arrow, no braces": (f"export const made = async () => (await {C}).getHttpAdapter().getInstance();", "import { made } from './nest';\nsite.use('/nest', await made());"),
    "arrow, no braces, no semicolon": (f"export const made = async () => (await {C}).getHttpAdapter().getInstance()", "import { made } from './nest'\nsite.use('/nest', await made())"),
    "arrow with braces": (f"export const made = async () => {{\n  const app = await {C};\n  return app.getHttpAdapter().getInstance();\n}};", "import { made } from './nest';\nsite.use('/nest', await made());"),
    "then": (f"export const made = () => {C}.then((app) => app.getHttpAdapter().getInstance());", "import { made } from './nest';\nsite.use('/nest', await made());"),
    "return in two steps": (f"export async function made() {{\n  const app = await {C};\n  const inner = app.getHttpAdapter().getInstance();\n  return inner;\n}}", "import { made } from './nest';\nsite.use('/nest', await made());"),
    "adapter kept, then its instance": (f"export async function made() {{\n  const app = await {C};\n  const adapter = app.getHttpAdapter();\n  return adapter.getInstance();\n}}", "import { made } from './nest';\nsite.use('/nest', await made());"),
    "gives back the made server": ("export async function made() {\n  const inner = express();\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(inner));\n  await app.init();\n  return inner;\n}", "import { made } from './nest';\nsite.use('/nest', await made());"),
    "gives back in an object": ("export async function made() {\n  const inner = express();\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(inner));\n  return { app, inner };\n}", "import { made } from './nest';\nconst { inner } = await made();\nsite.use('/nest', inner);"),
    "gives back in an object under a name": ("export async function made() {\n  const inner = express();\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(inner));\n  return { app, server: inner };\n}", "import { made } from './nest';\nconst { server } = await made();\nsite.use('/nest', server);"),
    "gives back the application": (f"export async function made() {{\n  const app = await {C};\n  await app.init();\n  return app;\n}}", "import { made } from './nest';\nconst app = await made();\nsite.use('/nest', app.getHttpAdapter().getInstance());"),
    "its handler": (f"", f"const app = await {C};\nawait app.init();\nsite.use('/nest', app.getHttpAdapter().getHttpServer());"),
    "its HTTP server, by a function": (f"", f"const app = await {C};\nconst handler = app.getHttpServer();\nsite.use('/nest', (req, res) => handler.emit('request', req, res));"),
    "adapter kept": ("", "const adapter = new ExpressAdapter();\nconst app = await NestFactory.create(AppModule, adapter);\nsite.use('/nest', adapter.getInstance());"),
    "adapter made with a new server": ("", "const adapter = new ExpressAdapter(express());\nconst app = await NestFactory.create(AppModule, adapter);\nconst inner = adapter.getInstance();\nsite.use('/nest', inner);"),
    "Fastify registers": ("", "const adapter = new FastifyAdapter();\nconst app = await NestFactory.create(AppModule, adapter);\nsite.register(adapter.getInstance(), { prefix: '/nest' });"),
    "app.use with a list": ("", f"const app = await {C};\nconst inner = app.getHttpAdapter().getInstance();\nsite.use('/nest', [guard, inner]);"),
    "module.exports": (f"const inner = express();\nmodule.exports = {{ inner, made: () => NestFactory.create(AppModule, new ExpressAdapter(inner)) }};", "const { inner } = require('./nest');\nsite.use('/nest', inner);"),
    "export default the server": (f"const inner = express();\nNestFactory.create(AppModule, new ExpressAdapter(inner)).then((app) => app.init());\nexport default inner;", "import nest from './nest';\nsite.use('/nest', nest);"),
    "export in a list": (f"const inner = express();\nNestFactory.create(AppModule, new ExpressAdapter(inner)).then((app) => app.init());\nexport {{ inner as nest }};", "import { nest } from './nest';\nsite.use('/nest', nest);"),
    "nested functions": (f"export function maker() {{\n  return async function () {{\n    const app = await {C};\n    return app.getHttpAdapter().getInstance();\n  }};\n}}", "import { maker } from './nest';\nsite.use('/nest', await maker()());"),
}
ROOT = {
    "listens itself": ("", f"const app = await {C};\nawait app.listen(3000);"),
    "own adapter": ("", "const app = await NestFactory.create(AppModule, new FastifyAdapter({ logger: true }));\nawait app.listen(3000);"),
    "settings of its own server": ("", f"const app = await {C};\nconst inner = app.getHttpAdapter().getInstance();\ninner.set('trust proxy', 1);\napp.use('/files', express.static('files'));\nawait app.listen(3000);"),
    "a lambda": ("const inner = express();\nexport const handler = async (event, context) => {\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(inner));\n  await app.init();\n  return serverless(inner)(event, context);\n};", ""),
    "a lambda of a function": ("const inner = express();\nconst create = async (server) => {\n  const app = await NestFactory.create(AppModule, new ExpressAdapter(server));\n  return app.init();\n};\ncreate(inner);\nexports.api = https.onRequest(inner);", ""),
    "Bull board": ("", f"const app = await {C};\nconst mails = app.get(getQueueToken('mails'));\nconst board = new ExpressAdapter();\nboard.setBasePath('/queues');\ncreateBullBoard({{ queues: [new BullMQAdapter(mails)], serverAdapter: board }});\napp.use('/queues', board.getRouter());\nawait app.listen(3000);"),
    "Bull board, a loop": ("", f"const app = await {C};\nconst board = new ExpressAdapter();\nboard.setBasePath('/queues');\ncreateBullBoard({{ queues: queues.map((queue) => new BullMQAdapter(queue)), serverAdapter: board }});\napp.use('/queues', board.getRouter());\nawait app.listen(3000);"),
    "Prisma": ("", f"const pool = new Pool();\nconst prisma = new PrismaClient({{ adapter: new PrismaPgAdapter(pool) }});\nconst app = await {C};\nawait app.listen(3000);"),
    "sockets": ("", f"const app = await {C};\napp.useWebSocketAdapter(new IoAdapter(app));\nawait app.listen(3000);"),
    "a filter with the adapter": ("", f"const app = await {C};\nconst {{ httpAdapter }} = app.get(HttpAdapterHost);\napp.useGlobalFilters(new AllFilter(httpAdapter));\nawait app.listen(3000);"),
}
for label, cases, unsure in (("under an address: must be marked", UNDER, True), ("at the root: should be certain", ROOT, False)):
    print("##", label)
    for name, (nest, main) in cases.items():
        with tempfile.TemporaryDirectory(dir=root.parent) as place:
            place = Path(place)
            files = {"package.json": NEST, "src/orders.controller.ts": ORDERS, "src/app.module.ts": MODULE, "src/nest.ts": f"import express from 'express';\n{nest}\n",
                     "src/main.ts": f"import express from 'express';\nconst site = express();\n{main}\nsite.listen(3000);\n"}
            for file, text in files.items():
                (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text)
            _, ways, gaps = adopt_ways.find(place)
            got = [(way.name, bool(way.unsure)) for way in ways if way.kind == "route"] if hasattr(ways[0], "kind") else [(way.name, bool(way.unsure)) for way in ways]
            fine = [one for one in got if one[0].endswith("/orders/:id")] == [("GET /orders/:id", unsure)]
            print("  ", "ok   " if fine else "OTHER", name, "" if fine else got)
