import sys, tempfile, shutil
from pathlib import Path
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]; sys.dont_write_bytecode = True
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
MAIN = "const express = require('express');\nclass Server { constructor() { this.app = express(); this.app.get('/status', ok); } }\nconst server = new Server();\nrequire('./orders')(server);\nserver.app.listen(3000);\n"
for name, text in {
    "member of what is given": "module.exports = (server) => {\n  server.app.get('/orders/:id', one);\n};\n",
    "taken out": "module.exports = ({ app }) => {\n  app.get('/orders/:id', one);\n};\n",
    "named first": "module.exports = (server) => {\n  const app = server.app;\n  app.get('/orders/:id', one);\n};\n",
    "options": "module.exports = (options) => {\n  options.app.post('/orders', create);\n};\n",
    "class given it": "class Orders {\n  constructor(server) { this.server = server; }\n  start() { this.server.app.get('/orders/:id', one); }\n}\nmodule.exports = (server) => new Orders(server).start();\n",
}.items():
    place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent)); (place / "package.json").write_text('{"dependencies": {"express": "5"}}'); (place / "app.js").write_text(MAIN); (place / "orders.js").write_text(text)
    _, ways, gaps = adopt_ways.find(place); shutil.rmtree(place); print(f"{name:28}", [(w.name, "UNSURE" if w.unsure else "certain") for w in ways], [gap[:150] for gap in gaps])
