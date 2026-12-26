import sys, tempfile, shutil
from pathlib import Path
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]; sys.dont_write_bytecode = True
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
MAIN = "const express = require('express');\nconst app = express();\napp.get('/status', ok);\nrequire('./orders')(app);\napp.listen(3000);\n"
for name in ("app", "router", "server", "srv", "webserver", "api", "http", "web", "expressApp", "instance", "s", "ctx.app", "opts.server", "this.app", "RED.httpAdmin"):
    place = Path(tempfile.mkdtemp(dir=Path(__file__).resolve().parent)); (place / "package.json").write_text('{"dependencies": {"express": "5"}}'); (place / "app.js").write_text(MAIN)
    taken = name.split(".")[0] if name.split(".")[0] != "this" else "given"
    (place / "orders.js").write_text(f"module.exports = ({taken}) => {{\n  {name}.get('/orders/:id', (req, res) => {{\n    res.json(find(req.params.id));\n  }});\n}};\n")
    _, ways, gaps = adopt_ways.find(place); shutil.rmtree(place); print(f"{name:16}", [(w.name, "UNSURE" if w.unsure else "certain") for w in ways], [gap[:110] for gap in gaps])
