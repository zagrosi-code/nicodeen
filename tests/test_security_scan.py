"""Every way into a project is listed, harmless code is not, no secret is shown, and each way in keeps one proven answer."""

import base64
import json

import pytest

from forge_test_helpers import SCRIPT, run_raw
from runtime_support import load_runtime
from test_undo import git, write

SUPABASE = {"supabase/config.toml": "project_id = 'x'\n"}
# Joined here, so that no scanner takes this file for a leak.
STRIPE = "sk" + "_live_" + "A1b2C3d4E5f6G7h8I9j0"
KEY_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKjMzEfYyjiWA4R4bM2bS1GB4t7NXp98C3SC6dVMvDu"


@pytest.fixture
def forge():
    return load_runtime(SCRIPT)


@pytest.fixture
def scan(forge, tmp_path):
    root = (tmp_path / "app").resolve()
    root.mkdir()

    def run(files):
        write(root, files)
        return forge.security_scan.scan(root)[0]

    run.root = root
    return run


def doors(report):
    return sorted((f"{row['method']} {row['path']}", bool(row["check"])) for row in report["doors"])


@pytest.mark.parametrize("files,found", [
    ({"app/(shop)/api/orders/[id]/route.ts": "export async function GET(req: Request): Promise<{ ok: boolean }> {\n  await requireUser();\n}\n"
      "export const DELETE = async () => {\n  await db.drop();\n};\n"}, [("DELETE /api/orders/[id]", False), ("GET /api/orders/[id]", True)]),
    ({"app/api/auth/route.ts": "const handler = NextAuth(options);\nexport { handler as GET, handler as POST };\n"}, [("GET /api/auth", False), ("POST /api/auth", False)]),
    ({"pages/api/users/index.ts": "export default async function handler(req, res) {\n  const session = await getServerSession(req, res);\n}\n"}, [("ALL /api/users", True)]),
    ({"src/routes/pay/+server.ts": "export const POST = async ({ request }) => {};\n", "src/routes/pay/+page.server.ts": "export const actions = {\n  default: async () => {},\n};\n"},
     [("ACTIONS /pay", False), ("POST /pay", False)]),
    ({"app/routes/orders.$id.tsx": "export async function loader() {}\nexport const action = async () => { await requireUserId(request); };\n"}, [("ACTION /orders/$id", True), ("LOADER /orders/$id", False)]),
    ({"server/api/users.ts": "export default defineEventHandler(async (event) => {});\n"}, [("ALL /users", False)]),
    ({"src/pages/feed.ts": "export async function GET() {}\n"}, [("GET /feed", False)]),
    ({"supabase/functions/notify/index.ts": "Deno.serve(async (req) => {});\n"}, [("ALL /notify", False)]),
    ({"src/app.js": 'const app = express();\napp.get("/me", requireAuth, show);\napp.post("/login", login);\n', "src/login.js": "function login(req, res) {\n  res.end();\n}\n"},
     [("GET /me", True), ("POST /login", False)]),
    ({"src/app.js": 'const app = express();\napp.put("/me", update);\n', "src/me.js": "async function update(req, res)\n{\n  if (!req.user) return res.end();\n}\n"}, [("PUT /me", True)]),
    ({"src/app.ts": 'const app = new Hono()\n  .get("/a", (c) => c.text("a"))\n  .post("/b", authMiddleware, (c) => c.text("b"));\n'}, [("GET /a", False), ("POST /b", True)]),
    ({"app/actions.ts": '"use server";\nexport async function rename(name: string) {\n  await db.rename(name);\n}\nexport const wipe = authedAction(async () => {});\n'},
     [("action rename", False), ("action wipe", True)]),
    ({"app/page.tsx": 'async function save(form: FormData) {\n  "use server";\n  await db.save(form);\n}\n'}, [("action save", False)]),
    ({"server/post.ts": "export const post = router({\n  all: publicProcedure.query(() => []),\n  add: protectedProcedure.mutation(() => 1),\n});\n"},
     [("protectedProcedure add", True), ("publicProcedure all", False)]),
    ({"convex/notes.ts": "export const list = query({ args: {}, handler: async (ctx) => {} });\n"}, [("query list", False)]),
    ({"functions/src/index.ts": "export const pay = functions.https.onCall(async (data, context) => {\n  if (!context.auth) throw new Error();\n});\n"}, [("onCall pay", True)]),
    ({"src/users.controller.ts": '@Controller("users")\nexport class UsersController {\n  @UseGuards(JwtGuard)\n  @Get(":id")\n  one() {}\n\n  @Delete(":id")\n  drop() {}\n}\n'},
     [("DELETE /users/:id", False), ("GET /users/:id", True)]),
    ({"api.py": '@app.get("/items/{id}")\nasync def one(id: int, user=Depends(get_current_user)):\n    return 1\n\n\n@app.route("/pay", methods=["POST", "PUT"])\ndef pay():\n    return 2\n'},
     [("GET /items/{id}", True), ("POST|PUT /pay", False)]),
    ({"shop/urls.py": 'urlpatterns = [\n    path("admin/", admin.site.urls),\n    path("me/", views.me),\n    path("all/", views.All.as_view()),\n    path("api/", include("api.urls")),\n]\n',
      "shop/views.py": "@login_required\ndef me(request):\n    return 1\n\n\nclass All(View):\n    def get(self, request):\n        return 2\n"}, [("ALL /all/", False), ("ALL /me/", True)]),
    ({"main.go": 'func main() {\n\tmux.HandleFunc("POST /orders", create)\n\tr.Get("/me", requireUser(me))\n}\nfunc create(w http.ResponseWriter, r *http.Request) {\n\tsave(r)\n}\n'},
     [("GET /me", True), ("POST /orders", False)]),
    ({"src/main.rs": 'fn app() -> Router {\n    Router::new()\n        .route("/me", get(me).post(rename))\n}\nasync fn me(user: AuthUser) -> String {\n    user.name\n}\n'
      'async fn rename(body: String) {\n    save(body);\n}\n\n#[delete("/all")]\nasync fn wipe() {\n    drop();\n}\n'}, [("DELETE /all", False), ("GET /me", True), ("POST /me", False)]),
], ids=lambda value: next(iter(value)) if isinstance(value, dict) else "")
def test_each_framework_shows_its_doors(scan, files, found):
    assert doors(scan(files)) == found


def test_code_that_answers_nobody_is_no_door(scan):
    assert doors(scan({
        "src/client.ts": 'const users = await axios.get("/api/users", options);\nawait api.post("/api/users", body);\n// app.get("/old", old);\n',
        "src/tasks.py": '@mock.patch("shop.pay")\ndef run():\n    pass\n\n\n@cache.get("name")\ndef other():\n    pass\n',
        "tests/app.test.ts": 'const app = express();\napp.get("/x", (req, res) => res.end());\n', "dist/app.js": 'const app = express();\napp.get("/x", (req, res) => res.end());\n'})) == []


@pytest.mark.parametrize("body,asks", [
    ("await requireUser();", True), ("const { userId } = await auth();", True), ("const user = await getUser(request);", True), ("if (!req.user) return;", True),
    ("const s = await getServerSession(options);", True), ("stripe.webhooks.constructEvent(body, sig, key);", True), ("jwt.verify(token, key);", True),
    ("await supabase.auth.getUser();", True), ('if (request.headers.get("authorization") !== key) return;', True), ("if (!locals.user) redirect();", True),
    ("const user = await getUserById(req.params.id);", False), ("const rows = await getUsers();", False), ("validateUserInput(body);", False), ("checkUserExists(email);", False),
    ("await db.user.delete({ where: { id } });", False), ("return Response.json({ author: 1 });", False)])
def test_a_check_is_told_from_its_look_alikes(scan, body, asks):
    assert doors(scan({"app/api/x/route.ts": f"export async function POST(request: Request) {{\n  {body}\n}}\n"})) == [("POST /api/x", asks)]


@pytest.mark.parametrize("path,body,owner", [
    ("[id]", "const user = await requireUser();\n  return db.order.find({ id: params.id });", False),
    ("[id]", "const user = await requireUser();\n  return db.order.find({ id: params.id, userId: user.id });", True),
    ("[userId]", "await requireUser();\n  return db.order.find({ userId: params.userId });", False)])
def test_a_check_that_forgets_the_owner_comes_first(scan, path, body, owner):
    [row] = scan({f"app/api/orders/{path}/route.ts": f"export async function GET(req, {{ params }}) {{\n  {body}\n}}\n"})["doors"]
    assert row["takes_id"] and row["owner"] is owner


def test_doors_that_ask_nobody_and_change_something_lead_the_list(scan):
    report = scan({"src/app.js": 'const app = express();\napp.get("/", (q, r) => r.end());\napp.get("/me", requireAuth, (q, r) => r.end());\napp.delete("/all", (q, r) => r.end());\n'})
    assert [row["path"] for row in report["doors"]] == ["/all", "/", "/me"]


def test_checks_in_front_of_several_doors_are_listed(scan):
    report = scan({"middleware.ts": 'import { NextResponse } from "next/server";\nexport async function middleware(req) {\n  const token = await getToken({ req });\n  if (!token) requireLogin();\n}\n',
                   "src/app.js": 'const app = express();\napp.use("/admin", requireAdmin);\napp.use(express.json());\n', "lib/i18n/middleware.ts": "export const x = 1;\n",
                   "shop/settings.py": 'REST_FRAMEWORK = {"DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"]}\n'})
    assert [(row["file"], row["line"]) for row in report["shared_checks"]] == [("middleware.ts", 4), ("shop/settings.py", 1), ("src/app.js", 2)]


ENABLED = "create table notes (id int);\nalter table notes enable row level security;\n"


@pytest.mark.parametrize("sql,problem", [
    ("create table public.notes (id int);", "no row security"),
    (ENABLED + "alter table notes disable row level security;", "no row security"),
    (ENABLED + 'create policy "all" on public.notes for select using (true);', "lets anyone read every row"),
    (ENABLED + "create policy p on notes for update to authenticated using (true) with check (true);", "lets everyone signed in change every row"),
    (ENABLED + "create policy p on notes using ((auth.jwt() -> 'user_metadata' ->> 'role') = 'admin');", "trusts user_metadata"),
    ("create view v as select * from notes;", "set security_invoker"),
    ("create or replace function all_notes() returns setof notes language sql security definer as $$ select * from notes; $$;", "anyone may call it")])
def test_open_tables_are_found(scan, sql, problem):
    [table] = [table for table in scan({**SUPABASE, "supabase/migrations/1.sql": sql})["tables"] if table["problems"]]
    assert problem in table["problems"][0]


@pytest.mark.parametrize("sql", [
    ENABLED, ENABLED + "create policy p on notes for select to authenticated using (auth.uid() = user_id);",
    ENABLED + "create policy p on notes to service_role using (true);", ENABLED + "create policy p on notes to app_server using (true);",
    ENABLED + 'create policy "all" on notes using (true);\ndrop policy if exists "all" on notes;', "create table old (id int);\ndrop table old;", "create table private.notes (id int);",
    "-- create table notes (id int);", "create view v with (security_invoker = true) as select 1;", "create view v as select 1;\nalter view v set (security_invoker = on);",
    "create function f() returns trigger language plpgsql security definer as $$ begin return new; end; $$;",
    "create function f() returns int language sql security definer as $$ select 1 where auth.uid() is not null; $$;",
    "create function f() returns int language sql security definer as $$ select 1; $$;\nrevoke execute on function f from public, anon;"])
def test_guarded_tables_are_left_alone(scan, sql):
    assert [table for table in scan({**SUPABASE, "supabase/migrations/1.sql": sql})["tables"] if table["problems"]] == []


def test_a_database_that_only_the_server_reaches_has_no_open_tables(scan):
    assert scan({"db/1.sql": "create table notes (id int);"})["tables"] == []


def test_a_project_without_its_migrations_says_so(scan):
    assert "Supabase's security advisor" in scan({"package.json": '{"dependencies": {"@supabase/supabase-js": "2"}}'})["gaps"][0]


def token(**claims):
    return ".".join(base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=") for part in ({"alg": "HS256", "typ": "JWT"}, claims)) + ".c2lnbmF0dXJl"


SERVICE = token(role="service_role", iss="supabase", ref="abcdefgh")
PRIVATE = "-----BEGIN " + "PRIVATE KEY-----"


@pytest.mark.parametrize("name,text,kind", [
    ("src/pay.ts", f'const key = "{STRIPE}";\n', "a key that starts with sk_l"), ("src/pay.ts", f'const key = "{STRIPE.replace("live", "test")}";\n', "a test key"),
    ("tests/pay.test.ts", f'const key = "{STRIPE}";\n', "in a test"), ("lib/db.ts", f'createClient(url, "{SERVICE}");\n', "skips every row rule"),
    ("config.py", 'URL = "postgres://admin:h7Gk29ds@db.shop.io/main"\n', "a password inside an address"), ("key.pem", f"{PRIVATE}\n{KEY_BODY}\n", "a private key"),
    (".env", "API_SECRET=q8Zt1vN4xRk7\n", "Git keeps this file"), ("maps.ts", f'const key = "AIza{KEY_BODY[20:55]}";\n', "a Google key")])
def test_secrets_are_named_and_never_shown(scan, name, text, kind):
    report = scan({name: text})
    [found] = [row for row in report["findings"] if row["kind"] == "secret"]
    assert found["file"] == name and kind in found["text"]
    assert not any(secret in json.dumps(report) for secret in (STRIPE, STRIPE[8:], SERVICE, "h7Gk29ds", KEY_BODY, "q8Zt1vN4xRk7", KEY_BODY[20:55]))


@pytest.mark.parametrize("name,text", [
    (".env.example", f"API_SECRET=q8Zt1vN4xRk7\nKEY=\"{PRIVATE}\\n...\\n-----END\"\n"), (".env", "NODE_ENV=production\nAPI_KEY=your-api-key-here\nDATABASE_URL=postgres://postgres:postgres@localhost:5432/app\n"),
    ("src/pay.ts", 'const key = "sk_live_xxxxxxxxxxxxxxxx";\n'), ("lib/db.ts", f'createClient(url, "{token(role="anon", iss="supabase")}");\n'),
    ("lib/local.ts", f'createClient(url, "{token(role="service_role", iss="supabase-demo")}");\n'), ("docker-compose.yml", "url: postgres://app:password1@db:5432/app\n"),
    ("src/fire.ts", f'const firebaseConfig = {{ authDomain: "a", apiKey: "AIza{KEY_BODY[20:55]}" }};\n'), ("src/saml.rs", f'let pem = "{PRIVATE}\\nMIIBVgIBADANBg==\\n";\n')])
def test_what_looks_like_a_secret_and_is_none(scan, name, text):
    assert [row for row in scan({name: text})["findings"] if row["kind"] == "secret"] == []


def test_a_deleted_settings_file_still_leaks_from_the_history(scan):
    write(scan.root, {".env": f"KEY={STRIPE}\n", "a.py": ""})
    for command in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "one"), ("rm", "-q", "--cached", ".env"), ("commit", "-qm", "two")):
        git(scan.root, *command)
    write(scan.root, {".gitignore": ".env\n"})
    [found] = scan({})["findings"]
    assert found["file"] == ".env" and found["line"] is None and "the history still holds its secrets" in found["text"]


@pytest.mark.parametrize("kind,name,text", [
    ("exposed-secret", "src/a.ts", "const k = process.env.NEXT_PUBLIC_SUPABASE_SERVICE_ROLE_KEY;"), ("exposed-secret", "src/a.ts", "const k = import.meta.env.VITE_OPENAI_API_KEY;"),
    ("exposed-secret", "src/a.ts", "new OpenAI({ apiKey, dangerouslyAllowBrowser: true });"), ("known-secret", "src/a.ts", 'const s = process.env.JWT_SECRET || "supersecretkey";'),
    ("known-secret", "a.py", 'SECRET = os.getenv("SECRET_KEY", "change-me")'), ("known-secret", "shop/settings.py", 'SECRET_KEY = "django-insecure-abc"'),
    ("known-secret", "src/a.ts", 'const t = jwt.sign({ id: 1, role: "a" }, "secret");'), ("sql-text", "src/a.ts", "await db.query(`select * from t where id = ${id}`);"),
    ("sql-text", "a.py", 'cur.execute(f"delete from t where id = {id}")'), ("sql-text", "a.py", 'cur.execute("select * from t where id = %s" % id)'),
    ("shell-text", "src/a.ts", "exec(`convert ${file} out.png`);"), ("raw-html", "src/a.tsx", "<div dangerouslySetInnerHTML={{ __html: post.body }} />"),
    ("runs-code", "a.py", "value = eval(text)"), ("open-origin", "src/a.ts", "app.use(cors({ origin: true, credentials: true }));"),
    ("no-certificate-check", "src/a.ts", "new Agent({ rejectUnauthorized: false });"), ("unverified-token", "a.py", 'jwt.decode(t, options={"verify_signature": False})'),
    ("debug-on", "shop/settings.py", "DEBUG = True"), ("weak-cookie", "src/a.ts", "res.cookie('s', s, { httpOnly: false });"),
    ("guessable", "src/a.ts", "const resetToken = Math.random().toString(36);"), ("weak-password-hash", "a.py", "stored = hashlib.md5(password.encode())"),
    ("open-fetch", "src/a.ts", "const r = await fetch(req.query.url);"), ("open-redirect", "src/a.ts", "res.redirect(req.query.next);"),
    ("trusts-caller", "app/api/x/route.ts", "export async function POST(req) { const { price } = await req.json(); }"),
    ("open-rules", "firestore.rules", "    allow read, write: if true;"), ("open-rules", "database.rules.json", '{"rules": {".write": true}}'),
    ("any-account-rules", "firestore.rules", "    allow read, write: if request.auth != null;"), ("no-gateway-check", "supabase/config.toml", "verify_jwt = false"),
    ("source-maps", "next.config.js", "module.exports = { productionBrowserSourceMaps: true };"), ("wipes-data", "package.json", '{"scripts": {"reset": "prisma migrate reset --force"}}'),
    ("wipes-data", "infra/main.tf", "  deletion_protection = false")])
def test_risky_lines_are_leads(scan, kind, name, text):
    assert [(row["kind"], row["file"], row["line"]) for row in scan({name: text + "\n"})["findings"]] == [(kind, name, 1)]


@pytest.mark.parametrize("name,text", [
    ("src/a.ts", 'const url = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "http://localhost:54321";'), ("src/a.ts", 'const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "public-anon-key";'),
    ("src/a.ts", 'const mode = process.env.NODE_ENV || "development";'), ("src/a.ts", "const s = process.env.JWT_SECRET;"), ("a.py", 'SECRET_KEY = os.environ["SECRET_KEY"]'),
    ("src/a.ts", "await db.query('select * from t where id = $1', [id]);"), ("src/a.ts", "await sql`select * from t where id = ${id}`;"), ("a.py", 'cur.execute("select * from t where id = %s", (id,))'),
    ("a.py", "jwt.decode(token, key, algorithms=['HS256'])"), ("src/a.tsx", "<script dangerouslySetInnerHTML={{ __html: JSON.stringify(ld) }} />"), ("src/a.ts", 'el.innerHTML = "";'),
    ("src/a.tsx", "<Row key={Math.random()} />"), ("shop/settings/dev.py", "DEBUG = True"), ("src/a.ts", "// eval(text)"), ("scripts/build.py", "subprocess.run(command, shell=True)"),
    ("tests/a.test.ts", 'const s = jwt.sign({}, "secret");'), ("src/form.tsx", "const total = input.price;"), ("firestore.rules", "    allow read: if request.auth.uid == userId;"),
    ("src/a.ts", "app.use(cors({ origin: 'https://shop.io', credentials: true }));"), ("rollup.config.js", "export default { output: { sourcemap: true } };")])
def test_ordinary_lines_are_not(scan, name, text):
    assert scan({name: text + "\n"})["findings"] == []


def test_what_starting_the_project_would_touch_is_named_without_its_value(scan):
    report = scan({".gitignore": ".env*\n", "package.json": "{}", ".env.local": f"DATABASE_URL=postgres://a:h7Gk29ds@db.shop.io/main\nSTRIPE_KEY={STRIPE}\nRESEND_API_KEY=re_8dh3kd93kdl2\n"
                   "REDIS_URL=redis://localhost:6379\nNEXT_PUBLIC_SUPABASE_URL=https://abcd.supabase.co\nPORT=3000\n",
                   ".env.production": "DATABASE_URL=postgres://a:h7Gk29ds@db.shop.io/main\n", ".env.example": "DATABASE_URL=postgres://a:b@db.shop.io/main\n"})
    assert [(row["file"], row["name"], row["text"]) for row in report["starting_it_touches"]] == [
        (".env.local", "DATABASE_URL", "a database that is not on this computer, the one production uses"), (".env.local", "STRIPE_KEY", "live payments"),
        (".env.local", "RESEND_API_KEY", "a service that sends real messages"), (".env.local", "NEXT_PUBLIC_SUPABASE_URL", "a hosted Supabase project"),
        (".env.production", "DATABASE_URL", "a database that is not on this computer")]
    assert "h7Gk29ds" not in json.dumps(report) and STRIPE not in json.dumps(report)


def test_missing_safeguards_are_named_until_the_project_has_them(scan):
    door = {"package.json": "{}", "src/app.js": 'const app = express();\napp.get("/", (q, r) => r.end());\n'}
    assert len(scan(door)["absent"]) == 6
    assert scan({"package.json": '{"dependencies": {"zod": "4", "@sentry/node": "10", "helmet": "8", "express-rate-limit": "8"}}', "package-lock.json": "{}",
                 "tests/access.test.js": 'expect(response.status).toBe(403);\n'})["absent"] == []


def test_routes_it_cannot_read_are_named(scan):
    gaps = " ".join(scan({"config/routes.rb": "resources :orders\n", "package.json": '{"dependencies": {"graphql": "16"}}'})["gaps"])
    assert "Rails routes are not in this list" in gaps and "GraphQL fields" in gaps


APP = {"src/app.js": 'const app = express();\napp.get("/", (q, r) => r.end());\napp.delete("/users/:id", (q, r) => { drop(q.params.id); r.end(); });\n'}


@pytest.fixture
def sheet(forge, scan):
    """Run the sheet again, after changing files or filling in rows by the start of their first cell."""
    path = scan.root / ".nicodeen" / "security" / "check.md"

    def run(files=None, **answers):
        write(scan.root, files or {})
        if answers:
            lines = path.read_text(encoding="utf-8").splitlines()
            for start, (verdict, shown) in answers.items():
                [at] = [number for number, line in enumerate(lines) if line.startswith(f"| {start}")]
                lines[at] = " | ".join([*lines[at].split(" | ")[:2], verdict, f"{shown} |"])
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return forge.security_sheet.update(scan.root, forge.security_scan.scan(scan.root)[1])

    run.path = path
    return run


GET, DELETE = "GET / in src/app.js", "DELETE /users/:id in src/app.js"
TEST = {"tests/access.test.js": "// refuses\nexpect(status).toBe(403);\n"}


def test_every_way_in_wants_an_answer_and_a_test_that_shows_it(sheet):
    first = sheet(APP)
    assert first["unanswered"] == [DELETE, GET] and not first["complete"]
    second = sheet(TEST, GET=("public", "the owner said the home page is for everyone"), DELETE=("refused", "requireAdmin in src/app.js:3"))
    assert second["unanswered"] == [] and second["unproven"] == [f"{DELETE}: name the test that shows it"]
    assert sheet(DELETE=("fixed", "tests/access.test.js:9"))["unproven"] == [f"{DELETE}: tests/access.test.js has 2 lines"]
    assert sheet(DELETE=("Fixed", "`tests/access.test.js:2`"))["complete"]


@pytest.mark.parametrize("verdict,shown,listed", [("open", "", "open"), ("unseen", "needs a live account", "unseen"), ("safe", "it looks fine", "unproven"), ("public", "", "unproven")])
def test_other_verdicts(sheet, verdict, shown, listed):
    sheet(APP)
    report = sheet(GET=("public", "home page"), DELETE=(verdict, shown))
    assert len(report[listed]) == 1 and report["complete"] is (verdict == "unseen")


def test_changed_code_is_asked_about_again_and_moved_code_is_not(sheet):
    sheet({**APP, **TEST})
    assert sheet(GET=("public", "home page"), DELETE=("refused", "tests/access.test.js:2"))["complete"]
    moved = {"src/app.js": "// a note\n" + APP["src/app.js"]}
    assert sheet(moved)["complete"] and "src/app.js:4" in sheet.path.read_text(encoding="utf-8")
    report = sheet({"src/app.js": moved["src/app.js"].replace("drop(q", "archive(); drop(q")})
    assert report["changed"] == [DELETE] and not report["complete"]


def test_an_answer_written_with_its_fix_counts(sheet):
    sheet({**APP, **TEST})
    fixed = {"src/app.js": APP["src/app.js"].replace('"/users/:id", ', '"/users/:id", requireAdmin, ')}
    assert sheet(fixed, GET=("public", "home page"), DELETE=("fixed", "tests/access.test.js:2"))["complete"]


def test_a_new_door_is_added_to_a_finished_sheet(sheet):
    sheet({**APP, **TEST})
    sheet(GET=("public", "home page"), DELETE=("refused", "tests/access.test.js:2"))
    assert sheet({"src/more.js": 'const app = express();\napp.post("/more", (q, r) => r.end());\n'})["unanswered"] == ["POST /more in src/more.js"]


def test_a_row_added_by_hand_stays_until_someone_deletes_it(sheet):
    orders = {"app/orders_controller.rb": "def create; end\n"}
    sheet({**APP, **TEST, **orders})
    added = "| POST /orders | app/orders_controller.rb:1 | refused | tests/access.test.js:2 |"
    text = sheet.path.read_text(encoding="utf-8")
    sheet.path.write_text(text.replace("\n\n<!--", f"\n{added}\n| the admin port | | unseen | it only opens in production |\n\n<!--"), encoding="utf-8")
    report = sheet(GET=("public", "home page"), DELETE=("refused", "tests/access.test.js:2"))
    assert report["complete"] and report["rows"] == 4 and report["unseen"] == ["the admin port in "]
    assert sheet()["complete"] and added in sheet.path.read_text(encoding="utf-8")
    assert sheet({"app/orders_controller.rb": "def create; Order.create!(params); end\n"})["changed"] == ["POST /orders in app/orders_controller.rb"]
    sheet.path.write_text("".join(line for line in sheet.path.read_text(encoding="utf-8").splitlines(True) if "/orders |" not in line), encoding="utf-8")
    assert sheet()["complete"] and sheet({"src/app.js": APP["src/app.js"].splitlines()[0]})["rows"] == 1


def test_the_command_prints_a_list_and_keeps_the_sheet_out_of_git(scan):
    write(scan.root, APP)
    git(scan.root, "init", "-q")
    plain = run_raw("security-scan", "--target-dir", str(scan.root), "--pretty")
    assert plain.returncode == 0 and "2 doors, 2 with no check in sight" in plain.stdout and "DELETE /users/:id  src/app.js:3" in plain.stdout
    kept = run_raw("security-scan", "--target-dir", str(scan.root), "--sheet", "--pretty")
    assert kept.returncode == 1 and ".nicodeen/security/check.md: 2 ways in, not finished." in kept.stdout
    assert git(scan.root, "status", "--short", "--untracked-files=all").split() == ["??", "src/app.js"]
    missing = run_raw("security-scan", "--target-dir", str(scan.root / "gone"))
    assert missing.returncode == 1 and json.loads(missing.stdout)["success"] is False
