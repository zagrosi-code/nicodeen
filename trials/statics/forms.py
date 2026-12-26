import sys, tempfile, shutil
from pathlib import Path
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]; sys.dont_write_bytecode = True
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
E = "const express = require('express');\n"
for name, text in {
    "plain": E + "const app = express();\napp.get('/one', ok);\n", "held in an object": E + "const held = { app: express() };\nheld.app.get('/one', ok);\n", "static member": E + "class Server { static app = express(); }\nServer.app.get('/one', ok);\n",
    "member of a parameter": "module.exports = (server) => {\n  server.app.get('/one', ok);\n};\n", "member of a parameter, express named": E + "module.exports = (server) => {\n  server.app.get('/one', ok);\n};\n",
    "member of an object made here": E + "class Server { constructor() { this.app = express(); } }\nconst server = new Server();\nserver.app.get('/one', ok);\n", "with one of its own beside": E + "class Server { constructor() { this.app = express(); this.app.get('/own', ok); } }\nconst server = new Server();\nserver.app.get('/one', ok);\n",
    "this.server.app": E + "class Server { constructor() { this.app = express(); } }\nclass Main { constructor() { this.server = new Server(); this.server.app.get('/one', ok); } }\n", "router of a holder": E + "const held = { router: express.Router() };\nheld.router.get('/one', ok);\nconst app = express();\napp.use('/api', held.router);\n",
}.items():
    place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent)); (place / "package.json").write_text('{"dependencies": {"express": "5"}}'); (place / "app.js").write_text(text)
    _, ways, gaps = adopt_ways.find(place); shutil.rmtree(place); print(f"{name:40}", [(w.name, "UNSURE" if w.unsure else "certain") for w in ways], [gap[:150] for gap in gaps])
