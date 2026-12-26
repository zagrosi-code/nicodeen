"""Second starts of NestJS beside `src/main.ts`, which has the prefix `api` and listens. `idle`: writes down what is there, so all stays certain. `serves`: must not be certain."""
NEST = '{"name": "shop", "dependencies": {"@nestjs/core": "11", "@nestjs/common": "11", "@nestjs/swagger": "11"}}'
CTRL = "import { Controller, Get } from '@nestjs/common';\n@Controller('orders')\nexport class OrdersController {\n  @Get(':id')\n  one() {}\n}\n"
MOD = "import { Module } from '@nestjs/common';\nimport { OrdersController } from './orders.controller';\n@Module({ controllers: [OrdersController] })\nexport class AppModule {}\n"
MAIN = "import { NestFactory } from '@nestjs/core';\nimport { AppModule } from './app.module';\nasync function bootstrap() {\n  const app = await NestFactory.create(AppModule);\n  app.setGlobalPrefix('api');\n  await app.listen(3000);\n}\nbootstrap();\n"
HEAD = "import { NestFactory } from '@nestjs/core';\nimport { DocumentBuilder, SwaggerModule } from '@nestjs/swagger';\nimport { writeFileSync } from 'node:fs';\nimport { AppModule } from '../src/app.module';\n"
def shop(text, file="scripts/openapi.ts", **more):
    return {"package.json": NEST, "src/orders.controller.ts": CTRL, "src/app.module.ts": MOD, "src/main.ts": MAIN, file: HEAD + text, **{name.replace("__", "/") + ".ts": body for name, body in more.items()}}
def run(body, front="", made="const app = await NestFactory.create(AppModule);\n"): return f"{front}async function run() {{\n  {made}{body}}}\nrun();\n"
DOC = "  const document = SwaggerModule.createDocument(app, new DocumentBuilder().build());\n  writeFileSync('openapi.json', JSON.stringify(document));\n"
HELP = "import { SwaggerModule } from '@nestjs/swagger';\n"
IDLE = {
    "document, closed": shop(run(DOC + "  await app.close();\n")),
    "document, closed at the top": shop("const app = await NestFactory.create(AppModule);\nconst document = SwaggerModule.createDocument(app, config);\nwriteFileSync('openapi.json', JSON.stringify(document));\nawait app.close();\n"),
    "document, typed, options": shop(run(DOC + "  await app.close();\n", made="const app = await NestFactory.create<NestExpressApplication>(AppModule, { logger: false, preview: true });\n")),
    "document, annotated": shop(run(DOC + "  await app.close();\n", made="const app: INestApplication = await NestFactory.create(AppModule);\n")),
    "document, in try": shop(run("  try {\n  " + DOC + "  } finally {\n    await app.close();\n  }\n")),
    "document, returns the close": shop(run(DOC + "  return app.close();\n")),
    "document, setup too": shop(run(DOC + "  SwaggerModule.setup('docs', app, document);\n  await app.close();\n")),
    "document, pipes and init": shop(run("  app.useGlobalPipes(new ValidationPipe());\n  app.enableCors();\n  await app.init();\n" + DOC + "  await app.close();\n")),
    "helper of this file": shop(run("  describe(app);\n  await app.close();\n", front="function describe(app: INestApplication) {\n" + DOC + "}\n")),
    "helper, an arrow": shop(run("  describe(app);\n  await app.close();\n", front="const describe = (app: INestApplication) => {\n" + DOC + "};\n")),
    "helper of another file": shop(run("  const document = describe(app, { write: true });\n  await app.close();\n", front="import { describe } from '../src/swagger';\n"), src__swagger=HELP + "export function describe(app: INestApplication, { write }: { write: boolean }) {\n" + DOC + "  SwaggerModule.setup('doc', app, document);\n  return document;\n}\n"),
    "helper given to a helper": shop(run("  configure(app);\n  await app.close();\n", front="import { configure } from '../src/configure';\n"), src__configure="import { describe } from './swagger';\nexport const configure = (app) => {\n  app.useGlobalPipes(new ValidationPipe());\n  describe(app);\n};\n", src__swagger=HELP + "export function describe(app) {\n  return SwaggerModule.createDocument(app, config);\n}\n"),
    "helper is a static method": shop(run("  Swagger.write(app);\n  await app.close();\n", front="import { Swagger } from '../src/swagger';\n"), src__swagger=HELP + "export class Swagger {\n  static write(app: INestApplication) {\n    return SwaggerModule.createDocument(app, config);\n  }\n}\n"),
    "seeds": shop(run("  const seeder = app.get(Seeder);\n  await seeder.run();\n  await app.close();\n"), file="scripts/seed.ts"),
    "seeds, resolved": shop(run("  const seeder = await app.resolve(Seeder);\n  await seeder.run();\n  await app.close();\n"), file="src/seed.ts"),
    "tests of the product": shop(run("  await app.listen(0);\n"), file="e2e/server.ts"),
    "tests beside the product": shop(run("  await app.listen(0);\n"), file="apps/api-e2e/src/server.ts"),
}
SERVES = {
    "a package serves": shop(run("  await serve(app);\n  await app.close();\n", front="import { serve } from '@acme/serve';\n"), file="apps/hub/src/main.ts"),
    "its server is taken": shop(run("  const server = app.getHttpServer();\n  server.listen(3001);\n  await stopped;\n  await app.close();\n"), file="apps/hub/src/main.ts"),
    "its adapter is taken": shop(run("  await app.init();\n  createServer(app.getHttpAdapter().getInstance()).listen(3001);\n  await stopped;\n  await app.close();\n"), file="apps/hub/src/main.ts"),
    "the host of its adapter": shop(run("  const { httpAdapter } = app.get(HttpAdapterHost);\n  createServer(httpAdapter.getInstance()).listen(3001);\n  await stopped;\n  await app.close();\n"), file="apps/hub/src/main.ts"),
    "the host, typed": shop(run("  const { httpAdapter } = app.get<HttpAdapterHost>(HttpAdapterHost);\n  createServer(httpAdapter.getInstance()).listen(3001);\n  await stopped;\n  await app.close();\n"), file="apps/hub/src/main.ts"),
    "another name": shop(run("  const site = app;\n  await site.listen(3001);\n  await stopped;\n  await app.close();\n"), file="apps/hub/src/main.ts"),
    "in an object": shop(run("  await serve({ app });\n  await app.close();\n", front="import { serve } from '@acme/serve';\n"), file="apps/hub/src/main.ts"),
    "in a list": shop(run("  await Promise.all([app, other].map((one) => one.listen(3001)));\n  await app.close();\n"), file="apps/hub/src/main.ts"),
    "by a name in quotes": shop(run("  await app['listen'](3001);\n  await stopped;\n  await app.close();\n"), file="apps/hub/src/main.ts"),
    "exported": shop("export const app = await NestFactory.create(AppModule);\nawait stopped;\nawait app.close();\n", file="apps/hub/src/main.ts"),
    "exported below": shop("const app = await NestFactory.create(AppModule);\nexport { app };\nawait stopped;\nawait app.close();\n", file="apps/hub/src/main.ts"),
    "helper listens": shop(run("  await start(app);\n  await app.close();\n", front="import { start } from './start';\n"), file="apps/hub/src/main.ts", apps__hub__src__start="export const start = async (app) => {\n  await app.listen(3001);\n  await stopped;\n};\n"),
    "helper two away": shop(run("  await start(app);\n  await app.close();\n", front="import { start } from './start';\n"), file="apps/hub/src/main.ts", apps__hub__src__start="import { serve } from './serve';\nexport async function start(app) {\n  await serve(app);\n  await stopped;\n}\n", apps__hub__src__serve="export const serve = (app) => app.listen(3001);\n"),
    "helper gives it another name": shop(run("  await start(app);\n  await app.close();\n", front="import { start } from './start';\n"), file="apps/hub/src/main.ts", apps__hub__src__start="export async function start(server) {\n  const site = server;\n  await site.listen(3001);\n  await stopped;\n}\n"),
    "helper keeps it": shop(run("  keep(app);\n  await stopped;\n  await app.close();\n", front="import { keep } from './keep';\n"), file="apps/hub/src/main.ts", apps__hub__src__keep="export let kept;\nexport function keep(app) {\n  kept = app;\n}\n"),
    "helper takes it apart": shop(run("  await start(app);\n  await app.close();\n", front="import { start } from './start';\n"), file="apps/hub/src/main.ts", apps__hub__src__start="export async function start({ getHttpServer }) {\n  getHttpServer().listen(3001);\n  await stopped;\n}\n"),
    "a class serves": shop(run("  await new Server(app).start();\n  await app.close();\n", front="import { Server } from './server';\n"), file="apps/hub/src/main.ts", apps__hub__src__server="export class Server {\n  constructor(private readonly app) {}\n  start() { return this.app.listen(3001); }\n}\n"),
    "a class keeps": shop(run("  await new Server(app).start();\n  await app.close();\n", front="import { Server } from './server';\n"), file="apps/hub/src/main.ts", apps__hub__src__server="export class Server {\n  constructor(app) { this.site = app; }\n  start() { return this.site.listen(3001); }\n}\n"),
    "helper itself in a loop": shop(run("  await start(app);\n  await app.close();\n", front="import { start } from './start';\n"), file="apps/hub/src/main.ts", apps__hub__src__start="export async function start(app) {\n  if (busy) return start(app);\n  await app.listen(3001);\n}\n"),
    "given twice": shop(run("  describe(app);\n  await serve(app);\n  await app.close();\n", front="import { serve } from '@acme/serve';\nconst describe = (app) => SwaggerModule.createDocument(app, config);\n"), file="apps/hub/src/main.ts"),
    "a method that is handed on": shop(run("  await run2(app.listen.bind(app));\n  await app.close();\n"), file="apps/hub/src/main.ts"),
    "returned": shop("export async function made() {\n  const app = await NestFactory.create(AppModule);\n  setTimeout(stop, 1000);\n  return app;\n  await app.close();\n}\n", file="apps/hub/src/main.ts"),
    "a member": shop("export class Hub {\n  async start() {\n    this.app = await NestFactory.create(AppModule);\n    await this.app.init();\n    await this.app.close();\n  }\n}\n", file="apps/hub/src/main.ts"),
    "tests with controllers of their own": {**shop(run("  await app.listen(0);\n"), file="e2e/mock/main.ts"), "e2e/mock/payments.controller.ts": CTRL.replace("orders", "payments").replace("Orders", "Payments"), "e2e/mock/app.module.ts": MOD.replace("orders", "payments").replace("Orders", "Payments")},
    "a program for keys, e2ee": {**shop(run("  await app.listen(3001);\n"), file="apps/e2ee/src/main.ts"), "apps/e2ee/src/keys.controller.ts": CTRL.replace("orders", "keys").replace("Orders", "Keys")},
    "a program for keys, e2ee, without controllers of its own": shop(run("  await app.listen(3001);\n"), file="apps/e2ee/src/main.ts"),
}
if __name__ == "__main__":
    import sys, tempfile, shutil
    from pathlib import Path
    sys.dont_write_bytecode = True
    root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]
    import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
    from forge.adopt import adopt_ways
    bad = 0
    for wanted, cases in (("idle", IDLE), ("serves", SERVES)):
        for name, files in cases.items():
            place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent))
            for file, text in files.items(): (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text, encoding="utf-8")
            _, ways, gaps = adopt_ways.find(place); shutil.rmtree(place)
            sure = [(way.name, way.unsure) for way in ways if way.kind == "route"]
            told = any(unsure for _, unsure in sure) or any("answers" in gap for gap in gaps)
            right = sure == [("GET /api/orders/:id", False)] and not told if wanted == "idle" else told
            bad += not right
            if not right or "-v" in sys.argv: print("  " if right else "WRONG", wanted, name, sure, [gap[:150] for gap in gaps])
    print(len(IDLE) + len(SERVES), "starts,", bad, "wrong")
