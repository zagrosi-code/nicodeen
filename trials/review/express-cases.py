"""The same compositions with an inner Express application: does the router machinery know that its address may begin earlier?"""
import sys, tempfile
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
R = "inner.get('/orders/:id', one);"
CASES = {
    "returned by a function": (f"export async function made() {{\n  const inner = express();\n  {R}\n  return inner;\n}}", "import { made } from './nest';\nsite.use('/nest', await made());"),
    "returned by an arrow": (f"export const made = async () => {{\n  const inner = express();\n  {R}\n  return inner;\n}};", "import { made } from './nest';\nsite.use('/nest', await made());"),
    "in an object": (f"export async function made() {{\n  const inner = express();\n  {R}\n  return {{ inner }};\n}}", "import { made } from './nest';\nconst { inner } = await made();\nsite.use('/nest', inner);"),
    "in an object, renamed": (f"export async function made() {{\n  const inner = express();\n  {R}\n  return {{ server: inner }};\n}}", "import { made } from './nest';\nconst { server } = await made();\nsite.use('/nest', server);"),
    "a list": ("", f"const inner = express();\n{R}\nsite.use('/nest', [guard, inner]);"),
    "module.exports": (f"const inner = express();\n{R}\nmodule.exports = {{ inner }};", "const { inner } = require('./nest');\nsite.use('/nest', inner);"),
    "export default": (f"const inner = express();\n{R}\nexport default inner;", "import nest from './nest';\nsite.use('/nest', nest);"),
    "nested": (f"export function maker() {{\n  return async function () {{\n    const inner = express();\n    {R}\n    return inner;\n  }};\n}}", "import { maker } from './nest';\nsite.use('/nest', await maker()());"),
    "a class member": (f"export class Made {{\n  server = express();\n  init() {{ this.server.get('/orders/:id', one); }}\n}}", "import { Made } from './nest';\nconst made = new Made();\nsite.use('/nest', made.server);"),
    "root, returned by a function": (f"export async function made() {{\n  const inner = express();\n  {R}\n  return inner;\n}}", "import { made } from './nest';\nsite.use(await made());"),
    "root, a static method": (f"export default class Made {{\n  static async init() {{\n    const inner = express();\n    {R}\n    return inner;\n  }}\n}}", "import Made from './nest';\nsite.use(await Made.init());"),
    "serverless": (f"const inner = express();\n{R}\nexport const handler = serverless(inner);", ""),
    "createServer": (f"const inner = express();\n{R}\nhttp.createServer(inner).listen(3000);", ""),
}
for name, (nest, main) in CASES.items():
    with tempfile.TemporaryDirectory(dir=root.parent) as place:
        place = Path(place)
        files = {"package.json": '{"private": true, "dependencies": {"express": "5"}}', "src/nest.ts": f"import express from 'express';\n{nest}\n", "src/main.ts": f"import express from 'express';\nconst site = express();\n{main}\nsite.listen(3000);\n"}
        for file, text in files.items():
            (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text)
        _, ways, gaps = adopt_ways.find(place)
        print(f"{name:<34}", [(way.name, "may begin earlier" if way.unsure else "certain") for way in ways])
