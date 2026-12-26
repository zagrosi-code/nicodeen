"""Break the test suite's own small projects at random and show them to the survey and the scan: nothing may be raised. fuzz.py TREE SECONDS SEED [only-suffix]"""
import collections, random, re, shutil, sys, tempfile, time, traceback
from pathlib import Path
sys.dont_write_bytecode = True
root = Path(sys.argv[1]).resolve(); sys.path[:0] = [str(root / "scripts")]
import forge; forge.CLI_PATH = root / "scripts/zagrosi_skills.py"
from forge.adopt import adopt_ways
from forge.security import security_scan
here = Path(__file__).resolve().parent; end, rng = time.monotonic() + float(sys.argv[2]), random.Random(int(sys.argv[3])); only = sys.argv[4] if len(sys.argv) > 4 else ""; chosen = set(sys.argv[5].split(",")) if len(sys.argv) > 5 else set()
seeds = []
for seed in sorted((here / "seeds").iterdir()):
    files = {}
    for path in seed.rglob("*"):
        if path.is_file():
            try: files[path.relative_to(seed).as_posix()] = path.read_text(encoding="utf-8")
            except UnicodeDecodeError: pass
    if files and (not chosen or seed.name in chosen) and (not only or any(name.endswith(only) for name in files)): seeds.append((seed.name, files))
print(len(seeds), "seeds", flush=True)
# Whole lines and words that valid programs hold too, of each language.
LINES = {".py": ["app, routes = make()", "x, routes = [], []", "a, b = b, a", "app = Router([])", "lambda app: app", "@app.get", "with app as x: pass", "urls, = make(),", "del app", "global app", "app: int", "*rest, app = make()", "print(app, end='')", "class A(B, metaclass=C): app = 1", "match app:\n    case {'a': b}: pass", "async def f(*, app): ...", "x = [app for app in apps]", "if (app := make()): pass"],
         ".js": ["const [app, routes] = make();", "app?.use?.(api);", "let { app: x = 1, ...rest } = make();", "for (const app of apps) app.use(x);", "export { app as default };", "export * from './a';", "(app, api) => app;", "app.use(...routes);", "async (app) => { await app; };", "class A { static #app = 1; get app() {} }", "label: for (;;) {}", "`${app.use(`x${y}`)}`;", "x = /[/]\\)/g;", "app.use('/a', api).use('/b', api);", "import app = require('./a');", "new App;", "@A() class B {}", "a = b ? (c, d) : (e) => f;"],
         ".go": ["var a, r = make()", "r, err := chi.NewRouter(), error(nil)", "func (h *H[T]) R() {}", "type R = chi.Router", "go func() { r.Get(\"/a\", x) }()", "defer r.Close()", "r.Route(\"/a\", func(r chi.Router) {})", "for _, r := range rs { r.Get(\"/\", x) }", "switch r := x.(type) { case chi.Router: }", "x := `a\n\"b`"],
         ".rs": ["let f = |cfg| cfg.service(x);", "|cfg| cfg;", "let (app, r) = make();", "app.nest(\"/a\", r).merge(x)", "macro_rules! a { () => {} }", "if let Some(r) = x {}", "match r { _ => r }", "let r = r?;", "'a: loop {}"],
         ".rb": ["scope '/a' do", "end", "get 'a', to: 'b#c'", "resources :a, only: %i[b]", "x = <<~A\n a\nA"], ".php": ["Route::get('/a', [A::class, 'b']);", "});", "Route::prefix('a')->group(function () {", "$x = <<<A\n a\nA;"], ".java": ["@GetMapping", "@RequestMapping(\"/a\") class B {}", "})"]}
LINES |= {one: LINES[".js"] for one in (".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")}
TOKENS = ["(", ")", "{", "}", "[", "]", "'", '"', "`", "/*", "*/", "//", "#", ",", ".", ":", ";", "=", "=>", "?.", "!", "...", "|", "||", "&", "*", "<", ">", "->", "::", "@", "\\", "\0", "\r\n", "\t", "é", "routes=", ", routes = ", "return ", "async ", "await ", "new ", "class ", "def ", "func ", "fn ", "lambda ", "import ", "from ", "export ", "default "]
import os
VALID = bool(os.environ.get("VALID"))  # Only lines that valid programs hold, and one name for another.
if VALID:
    exec((here / "valid_lines.py").read_text(encoding="utf-8")); LINES = {one: [*LINES.get(one, []), *MORE.get(one, [])] for one in {*LINES, *MORE}}
def named(text):  # A valid line that speaks of what this file speaks of.
    words = re.findall(r"[A-Za-z_]\w*", text)
    return lambda line: re.sub(r"(?<![\w'\"/])(?:app|api|r|h|x)(?![\w'\"/])", lambda match: rng.choice(words) if words and rng.random() < .5 else match[0], line)
def broken(name, text):
    for _ in range(rng.randint(1, 4) if VALID else rng.randint(1, 3)):
        kind, at = rng.choice((8, 8, 8, 8, 9)) if VALID else rng.randrange(10), rng.randrange(len(text) + 1)
        if VALID and kind == 8 and (own := LINES.get(Path(name).suffix)):
            rows, line = text.split("\n"), named(text)(rng.choice(own)); near = rng.randrange(len(rows) + 1); margin = re.match(r"[ \t]*", rows[min(near, len(rows) - 1)])[0]
            rows[near:near] = [margin + one for one in line.split("\n")]; text = "\n".join(rows); continue
        if kind == 0: text = text[:at]
        elif kind == 1: text = text[at:]
        elif kind in (2, 3):
            if places := [m.start() for m in re.finditer(r"[^\w\s]", text)]: one = rng.choice(places); text = text[:one] + text[one + 1:]
        elif kind in (4, 5): text = text[:at] + rng.choice(TOKENS) + text[at:]
        elif kind == 6: other = rng.randrange(len(text) + 1); a, b = sorted((at, other)); text = text[:a] + text[b:b + 60] + text[a:]
        elif kind == 7: rows = text.split("\n"); rng.shuffle(rows); text = "\n".join(rows)
        elif kind == 8 and (own := LINES.get(Path(name).suffix)): rows = text.split("\n"); rows.insert(rng.randrange(len(rows) + 1), rng.choice(["", "", "  ", "    "]) + rng.choice(own)); text = "\n".join(rows)
        elif words := list(re.finditer(r"[A-Za-z_]\w*", text)): one, two = rng.choice(words), rng.choice(words); text = text[:one.start()] + two[0] + text[one.end():]
    return text
SCRIPTS = (".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs")
def joined(name, files):
    """A valid line with which a file names another module of the project, or itself: circles of modules are allowed in Python, JavaScript and Rust."""
    suffix = Path(name).suffix; group = SCRIPTS if suffix in SCRIPTS else (suffix,)
    one = rng.choice([other for other in files if Path(other).suffix in group]); stem = Path(one).stem if Path(one).stem not in ("__init__", "index", "mod") else Path(one).parent.name or "main"; last = re.sub(r"\W", "_", stem) or "app"
    words = [a or b or c or d for a, b, c, d in re.findall(r"(?m)^(?:export\s+|pub\s+|async\s+)*(?:def|class|function|const|let|fn|struct)\s+(\w+)|^(\w+)\s*(?::[^=\n]+)?=(?!=)|^exports\.(\w+)|^\s+(?:def|fn)\s+(\w+)", files[one])] or ["app"]; word, more = rng.choice(words), rng.choice(words)
    if suffix == ".py":
        module = one[:-3].replace("/", ".").removesuffix(".__init__"); front = module.rpartition(".")[0]; up = "." * rng.randint(1, 3)
        return rng.choice([f"import {module}", f"import {module}", f"import {module} as {last}", f"from {front or '.'} import {last}", f"from {module} import {word}", f"from {module} import {word} as {more}", f"from {module} import *", f"from {up} import {last}", f"from {up}{last} import {word}", f"{word} = {module}.{word}", f"{last} = {last}.{word}", f"{word} = {last}.{more}()", f"app.include_router({last}.{word})", f"app.mount('/x', {module}.{word})", f"app.include_router({last}, prefix='/x')", f"def {word}({more}={last}.{word}): return {last}.{more}"])
    if suffix in SCRIPTS:
        way = os.path.relpath(one, Path(name).parent).rpartition(".")[0]; way = way if way.startswith(".") else f"./{way}"
        return rng.choice([f"import * as {last} from '{way}';", f"import {last} from '{way}';", f"import {{ {word} }} from '{way}';", f"import {{ {word} as {more} }} from '{way}';", f"import {last}, {{ {word} }} from '{way}';", f"export * from '{way}';", f"export * as {last} from '{way}';", f"export {{ {word} }} from '{way}';", f"export {{ {word} as {more} }} from '{way}';", f"export {{ default }} from '{way}';", f"export {{ default as {word} }} from '{way}';", f"const {last} = require('{way}');", f"const {{ {word} }} = require('{way}');", f"module.exports = require('{way}');", f"module.exports.{word} = require('{way}');", f"exports.{word} = require('{way}').{more};", f"module.exports = {{ ...require('{way}'), {word}: require('{way}').{more} }};", f"app.use('/x', {last}.{word});", f"app.use('/x', require('{way}').{word}());", f"{last}.{word} = {last};", f"const {word} = {last}.{more};", f"export const {word} = {last}.{more}();"])
    if suffix == ".rs": return rng.choice([f"mod {last};", f"pub mod {last};", f"use crate::{last};", f"use crate::{last}::{word};", f"pub use crate::{last}::*;", f"pub use crate::{last}::{word} as {more};", f"use super::{last};", f"pub use super::{last}::{word};", f"pub use self::{last}::{word};", f"let r = r.nest(\"/x\", {last}::{word}());", f"let r = r.merge(crate::{last}::{word}());", f"pub fn {word}() -> Router {{ {last}::{more}() }}"])
    if suffix == ".go": return rng.choice([f"var {word} = {more}", f"func {word}() chi.Router {{ return {more}() }}", f"type {word} = {more}", f"type {word} struct {{ {more} }}", f"r.Mount(\"/x\", {word}())", f"{word}, {more} := {more}, {word}", f"{word}, {more} := {more}(), {word}()"])
    return ""
import base64, json, signal, zlib
def late(*_): raise TimeoutError("no answer within 25 s")
signal.signal(signal.SIGALRM, late)
def changed(): return "".join(f"--- {file}\n{now}\n" for file, text in files.items() if (now := (base / file).read_text(encoding="utf-8", errors="replace")) != text)
faults, shown, count, slow = collections.Counter(), {}, 0, []
place = Path(tempfile.mkdtemp(dir=here))
while time.monotonic() < end:
    name, files = rng.choice(seeds); base = place / "shop"; shutil.rmtree(base, ignore_errors=True); hit = rng.choice(sorted(files))
    if rng.random() < .15: extra = rng.choice(rng.choice(seeds)[1].copy().popitem()[1].split("\n") or [""])
    else: extra = ""
    for file, text in files.items(): (base / file).parent.mkdir(parents=True, exist_ok=True); (base / file).write_text((broken(file, text) + ("\n" + extra if extra else "")) if file == hit else text, encoding="utf-8", newline="")
    if VALID and rng.random() < .6:
        for file in rng.choices(sorted(one for one in files if Path(one).suffix in (".py", ".rs", ".go", *SCRIPTS)) or [""], k=rng.randint(1, 6)):
            if file and (line := joined(file, files)): rows = (base / file).read_text(encoding="utf-8").split("\n"); at = rng.choice((0, 0, len(rows), rng.randrange(len(rows) + 1))); rows.insert(at, line); (base / file).write_text("\n".join(rows), encoding="utf-8", newline="")
    for what, call in (("survey", adopt_ways.find), ("scan", security_scan.scan)):
        began = time.process_time(); count += 1
        signal.alarm(25)
        try: call(base)
        except Exception as problem:
            first = problem.__cause__ or problem; last = traceback.extract_tb(first.__traceback__)[-1]; key = (what, type(first).__name__, Path(last.filename).name, last.lineno, last.line[:110])
            faults[key] += 1
            if key not in shown:
                shown[key] = (name, hit); keep = here / "found" / f"{Path(last.filename).stem}-{last.lineno}-{type(first).__name__}"; shutil.rmtree(keep, ignore_errors=True); shutil.copytree(base, keep); print(key, name, hit, "\n<<<\n" + changed()[:3000] + "\n>>>\nPACKED", base64.b64encode(zlib.compress(json.dumps({one.relative_to(base).as_posix(): one.read_text(encoding="utf-8", errors="replace") for one in base.rglob("*") if one.is_file()}).encode(), 9)).decode(), flush=True)
        finally: signal.alarm(0)
        if time.process_time() - began > 4: slow.append((what, name, hit, round(time.process_time() - began, 1))); keep = here / "slow" / f"{name}-{len(slow)}"; shutil.rmtree(keep, ignore_errors=True); shutil.copytree(base, keep)
shutil.rmtree(place, ignore_errors=True)
print(count, "calls,", sum(faults.values()), "crashes in", len(faults), "places,", len(slow), "over 4 s", slow[:5]); [print(number, key) for key, number in faults.most_common()]
