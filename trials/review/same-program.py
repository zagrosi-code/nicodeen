"""Print a digest of `loaded` and `program` for random made-up projects: two trees must print the same. Usage: same-program.py TREE COUNT"""
import hashlib, random, sys
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.security.module_files import ModuleFiles
from forge.security.scanned_code import Code
FOLDERS = ["", "src/", "src/routes/", "src/routes/v1/", "app/", "app/api/", "shop/", "shop/orders/", ".hidden/", "src/index/"]
NAMES = ["a", "b", "index", "main", "orders", "routes", "__init__", "mod", "x.y"]
LOADS = ["const m = (n) => require('./' + n);", "const m = (n) => require('./routes/' + n);", "const m = (n) => require('../' + n);", "const m = (n) => import(`./${n}`);", "const m = (n) => require(path.join(__dirname, 'routes', n));",
         "const m = (n) => require(path.join(__dirname, n));", "app.use('/x', require(name));", "const m = require(name);", "const m = (n) => require(`${__dirname}/v1/${n}`);", "const m = (n) => require(__dirname + '/v1/' + n);", "const m = (n) => require('../../../' + n);", "const m = (n) => require('../../' + n);"]
LOADS_PY = ["m = import_module('shop.orders')", "m = import_module(f'shop.{name}')", "m = import_module('shop.' + name)", "m = __import__('app')", "m = import_module(f'src.routes.v1.{name}')", "m = import_module('shop.orders.a')"]
digest, pairs, said = hashlib.sha256(), 0, 0
for seed in range(int(sys.argv[2])):
    rng = random.Random(seed); code = {}
    for _ in range(rng.randint(2, 16)):
        python = rng.random() < .35
        name = rng.choice(FOLDERS) + rng.choice(NAMES) + (".py" if python else rng.choice([".ts", ".js", ".mjs", ".vue"]))
        lines = []
        for _ in range(rng.randint(0, 3)):
            if python: lines.append(rng.choice(LOADS_PY + ["from shop import orders", "import app.api.a", "from . import b", "x = 1"]))
            else: lines.append(rng.choice(LOADS + ["import { a } from './a';", "import x from '../routes/orders';", "const o = require('./orders');", "export const a = 1;", "export default a;", "module.exports = a;", "export * from './b';"]))
        code[name] = "\n".join(lines) + "\n"
    files = ModuleFiles(code, list(code), code.get, lambda name: Code(code[name], Path(name).suffix))
    for file in sorted(code):
        loaded, program = files.loaded(file), sorted(files.program(file))
        digest.update(repr((seed, file, loaded, program)).encode()); pairs += len(program); said += loaded
print(sys.argv[2], "projects:", digest.hexdigest()[:16], pairs, "files in programs,", said, "loaded")
