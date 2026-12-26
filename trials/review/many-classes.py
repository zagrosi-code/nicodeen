"""Time the survey where many files each keep a router in a class: `class OrdersRoute { router = Router(); }`, as the usual TypeScript starters do. Usage: many-classes.py TREE COUNT [loads]"""
import sys, tempfile, time
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
count = int(sys.argv[2])
with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as place:
    base = Path(place).resolve() / "shop"; (base / "src/routes").mkdir(parents=True)
    (base / "package.json").write_text('{"name":"shop","dependencies":{"express":"4"}}')
    for n in range(count):
        (base / f"src/routes/r{n}.ts").write_text(f"import {{ Router }} from 'express';\nexport class R{n}Route {{\n  public path = '/r{n}';\n  public router = Router();\n  constructor() {{\n    this.router.get(`/:id`, (req, res) => res.send('x'));\n  }}\n}}\n")
    (base / "src/app.ts").write_text("import express from 'express';\n" + "".join(f"import {{ R{n}Route }} from './routes/r{n}';\n" for n in range(count)) + "const app = express();\n" + "".join(f"app.use('/r{n}', new R{n}Route().router);\n" for n in range(count)) + "app.listen(3000);\n")
    if len(sys.argv) > 3: (base / "src/load.ts").write_text("export const more = (name) => require('./routes/' + name);\n")
    began = time.process_time(); _, ways, gaps = adopt_ways.find(base)
    routes = [w for w in ways if w.kind == "route"]
    print(sys.argv[1][-10:], count, f"classes {time.process_time() - began:.1f} s,", len(routes), "routes,", sum(w.unsure for w in routes), "unsure,", routes[0].name, len(gaps), "notes", flush=True)
