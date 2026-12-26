"""An inner application or router that goes through a list, a condition or a wrapper to where it is hung up under an address."""
import sys, tempfile
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
FORMS = {
    "a list": "site.use('/nest', [guard, inner]);",
    "a list alone": "site.use('/nest', [inner]);",
    "behind another": "site.use('/nest', guard, [inner]);",
    "a named list": "const all = [guard, inner];\nsite.use('/nest', all);",
    "a spread list": "const all = [guard, inner];\nsite.use('/nest', ...all);",
    "a loop": "for (const one of [inner]) site.use('/nest', one);",
    "forEach": "[inner].forEach((one) => site.use('/nest', one));",
    "a table": "const all = { '/nest': inner };\nfor (const [path, one] of Object.entries(all)) site.use(path, one);",
    "a condition": "site.use('/nest', DEMO ? guard : inner);",
    "and": "site.use('/nest', DEMO && inner);",
    "a wrapper": "site.use('/nest', wrapped(inner));",
    "a typed one": "site.use('/nest', inner as Express);",
    "not null": "site.use('/nest', inner!);",
    "handle": "site.use('/nest', (req, res, next) => inner.handle(req, res, next));",
    "bound": "site.use('/nest', inner.handle.bind(inner));",
    "another name": "const other = inner;\nsite.use('/nest', other);",
    "two addresses": "site.use(['/nest', '/other'], inner);",
    "a pattern": "site.use(/^\\/nest/, inner);",
    "a name for the address": "site.use(PLACE, inner);",
    "a member": "const parts = { inner };\nsite.use('/nest', parts.inner);",
    "a class field": "class Parts { constructor() { this.inner = inner; } }\nsite.use('/nest', new Parts().inner);",
    "Object.assign": "const parts = Object.assign({}, { inner });\nsite.use('/nest', parts.inner);",
    "push": "const all = [];\nall.push(inner);\nsite.use('/nest', all);",
    "a map": "const all = new Map();\nall.set('/nest', inner);\nall.forEach((one, path) => site.use(path, one));",
    "a promise": "Promise.resolve(inner).then((one) => site.use('/nest', one));",
    "a global": "globalThis.inner = inner;\nsite.use('/nest', globalThis.inner);",
    "bind": "const hang = site.use.bind(site, '/nest');\nhang(inner);",
    "call": "site.use.call(site, '/nest', inner);",
    "apply": "site.use.apply(site, ['/nest', inner]);",
    "square brackets": "site['use']('/nest', inner);",
    "http proxy style": "site.use('/nest', function (req, res) { inner(req, res); });",
}
for made, waits in (("express()", False), ("express.Router()", True)):
    print("##", made)
    for name, form in FORMS.items():
        with tempfile.TemporaryDirectory(dir=root.parent) as place:
            place = Path(place)
            files = {"package.json": '{"private": true, "dependencies": {"express": "5"}}', "src/main.ts": f"import express from 'express';\nconst site = express();\nconst inner = {made};\ninner.get('/orders/:id', one);\n{form}\nsite.listen(3000);\n"}
            for file, text in files.items():
                (place / file).parent.mkdir(parents=True, exist_ok=True); (place / file).write_text(text)
            _, ways, gaps = adopt_ways.find(place)
            got = [(way.name, "may begin earlier" if way.unsure else "certain") for way in ways]
            wrong = any(name.endswith(" /orders/:id") and sure == "certain" for name, sure in got)
            print("  ", "WRONG" if wrong else "ok   ", f"{name:<24}", got)
