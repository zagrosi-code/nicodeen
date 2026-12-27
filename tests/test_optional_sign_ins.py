"""A sign-in that nobody has to bring is no check: the scan says so beside the route, with what makes it optional, and marks what it cannot tell."""

import random
import time

import pytest

from forge_test_helpers import SCRIPT
from runtime_support import load_runtime
from test_undo import write

API = """from typing import Annotated
from fastapi import APIRouter, Cookie, Depends, FastAPI, Header, HTTPException, Request, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer, OAuth2PasswordBearer

app = FastAPI()
bearer = HTTPBearer(auto_error=False)
strict = HTTPBearer()
by_key = APIKeyHeader(name="X-Key", auto_error=False)
oauth = OAuth2PasswordBearer(tokenUrl="token", auto_error=False)
"""
SAFE = "\n\n@app.get(\"/x\")\ndef x(user=Depends(get_current_user)):\n    return {\"ok\": True}\n"
BEARER = "HTTPBearer(auto_error=False)"
HAPI = "const server = Hapi.server({ port: 3000 });\nserver.route({ method: 'GET', path: '/x', options: { %s, handler: %s } });\n"
SHOWS = "(request) => page(request.auth.credentials)"
TRIES = HAPI % ("auth: { mode: 'try', strategy: 'session' }", SHOWS)
NEST = ("import { AuthGuard } from '@nestjs/passport';\n\n@Injectable()\nexport class JwtGuard extends AuthGuard('jwt') {\n  %s\n}\n"
        "@Controller('x')\nexport class Orders {\n  @UseGuards(JwtGuard)\n  @Get()\n  all(@Req() req) { return shown(req.user); }\n}\n")
GUEST = "if who is None:\n    return {'name': 'guest'}\nreturn decode(who.credentials)"
REFUSING = "\n\n@app.get('/x')\ndef x(user=Depends(get_current_user)):\n    if %s:\n        raise HTTPException(status_code=401)\n    return 1\n"
READS_TOKEN = "const authenticate = (req, res, next) => {\n  const token = req.cookies.token;\n  if (!token) return %s;\n  req.user = jwt.verify(token, KEY);\n  next();\n};\n"
STARLETTE = "from starlette.authentication import requires\n\n@requires(%s)\nasync def x(request):\n    return page()\n\napp = Starlette(routes=[Route('/x', x)])\n"


@pytest.fixture(scope="module")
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


def needs(body, source="who=Depends(bearer)", route=SAFE):
    """A program whose route needs a user that a function finds, with this body."""
    lines = "".join(f"\n    {line}" for line in body.split("\n"))
    return {"app.py": f"{API}\n\ndef get_current_user({source}):{lines}{route}"}


def express(middleware, handler="(req, res) => res.json(shown(req.user))"):
    return {"s.js": f"const app = express();\n{middleware}\napp.get('/x', authenticate, {handler});\n"}


def said(report):
    (row,) = report["doors"]
    return row["check"], row.get("optional")


# A stranger gets through each of these, though a word in it sounds like a check.
OPEN = [
    ("a scheme without an error", {"app.py": API + "\n\n@app.get('/x')\ndef x(who: HTTPAuthorizationCredentials | None = Depends(bearer)):\n    return {'ok': True}\n"}, f"bearer with {BEARER}"),
    ("one that is written in the route", {"app.py": API + "\n\n@app.get('/x')\ndef x(key=Security(APIKeyHeader(name='X-Key', auto_error=False))):\n    return 1\n"}, "APIKeyHeader(name='X-Key', auto_error=False)"),
    ("one that another file makes", {"deps.py": "from fastapi.security import HTTPBearer\nbearer = HTTPBearer(auto_error=False)\n", "app.py": "from deps import bearer\napp = FastAPI()\n\n@app.get('/x')\ndef x(who=Depends(bearer)):\n    return 1\n"}, f"bearer with {BEARER}"),
    ("a function that gives nobody", needs("if who is None:\n    return None\nreturn decode(who.credentials)"), f"get_current_user with {BEARER}"),
    ("one that refuses only a wrong token", needs("if not who:\n    return None\nif not known(who.credentials):\n    raise HTTPException(status_code=401)\nreturn who"), f"get_current_user with {BEARER}"),
    ("one that catches its own refusal", needs("try:\n    if not who:\n        raise HTTPException(status_code=401)\n    return decode(who)\nexcept HTTPException:\n    return None"), f"get_current_user with {BEARER}"),
    ("one that makes up a guest", needs("return {'name': 'Dr. Guest', 'role': 'admin'}", "token=Depends(oauth)"), "get_current_user with OAuth2PasswordBearer(auto_error=False)"),
    ("a guest whom the route takes for a user", needs(GUEST, route=REFUSING % "not user"), f"get_current_user with {BEARER}"),
    ("one that reads the header itself", needs("if not authorization:\n    return None\nreturn decode(authorization)", "authorization: str | None = Header(None)"), "get_current_user"),
    ("two functions behind each other", needs("return who", route="\n\n\ndef get_active_user(user=Depends(get_current_user)):\n    return user" + SAFE.replace("get_current_user", "get_active_user")), f"get_active_user with {BEARER}"),
    ("a type that stands for both", needs("return who", route="\n\nCurrentUser = Annotated[dict, Depends(get_current_user)]\n\n@app.get('/x')\ndef x(user: CurrentUser):\n    return 1\n"), f"get_current_user with {BEARER}"),
    ("a router whose dependency asks nobody", {"app.py": API + "router = APIRouter(dependencies=[Depends(get_current_user)])\n\n\ndef get_current_user(who=Depends(bearer)):\n    return who\n\n\n@router.get('/x')\ndef x():\n    return 1\n"}, f"get_current_user with {BEARER}"),
    ("hapi tries", {"s.js": TRIES}, "mode: 'try'"),
    ("hapi takes one that is there", {"s.js": HAPI % ("auth: { strategies: ['session'], mode: 'optional' }", SHOWS)}, "mode: 'optional'"),
    ("hapi does not ask", {"s.js": HAPI % ("auth: false", SHOWS)}, "auth: false"),
    ("Passport also takes nobody", {"s.js": "const app = express();\napp.get('/x', passport.authenticate(['jwt', 'anonymous'], { session: false }), (req, res) => res.json(shown(req.user)));\n"}, "'anonymous'"),
    ("Passport asks a function that goes on", express("const authenticate = (req, res, next) => {\n  passport.authenticate('jwt', (err, user) => {\n    if (err) return next(err);\n    req.user = user;\n    next();\n  })(req, res, next);\n};"), "authenticate"),
    ("express-jwt goes on without a token", {"s.js": "const app = express();\napp.get('/x', expressjwt({ secret, algorithms: ['HS256'], credentialsRequired: false }), (req, res) => res.json(shown(req.auth)));\n"}, "credentialsRequired: false"),
    ("a middleware that only loads", express("const authenticate = (req, res, next) => {\n  const token = req.cookies.token;\n  if (token) req.user = decode(token);\n  next();\n};"), "authenticate"),
    ("one that goes on without a token", express("const authenticate = (req, res, next) => {\n  const token = req.headers.authorization;\n  if (!token) return next();\n  if (!known(token)) return res.status(401).end();\n  next();\n};"), "authenticate"),
    ("one that refuses only a wrong token", express("const authenticate = (req, res, next) => {\n  const header = req.headers['authorization'];\n  const token = header && header.split(' ')[1];\n  if (token) {\n    try {\n      req.user = jwt.verify(token, KEY);\n    } catch (error) {\n      return res.status(401).end();\n    }\n  }\n  next();\n};"), "authenticate"),
    ("one whose failure nobody meets", express("const authenticate = (req, res, next) => {\n  try {\n    if (req.cookies.token !== undefined) {\n      req.user = jwt.verify(req.cookies.token, KEY);\n    }\n    next();\n  } catch (error) {\n    res.status(401).end();\n  }\n};"), "authenticate"),
    ("one that throws and catches", express("const authenticate = (req, res, next) => {\n  try {\n    const { token } = req.cookies;\n    if (!token) throw new Error('nobody');\n    req.user = jwt.verify(token, KEY);\n  } catch {\n    req.user = null;\n  }\n  next();\n};"), "authenticate"),
    ("one that refuses only who is gone", express("const authenticate = async (req, res, next) => {\n  let one;\n  try {\n    one = jwt.verify(req.cookies.token, KEY);\n  } catch (error) {\n    return next();\n  }\n  req.user = await User.findById(one.id);\n  if (!req.user) return res.status(401).end();\n  next();\n};"), "authenticate"),
    ("one that is told of a failure and goes on", express("const authenticate = (req, res, next) => {\n  jwt.verify(req.cookies.token, KEY, (error, user) => {\n    req.user = user;\n    next();\n  });\n};"), "authenticate"),
    ("one that only notes who is there", express("const authenticate = async (req, res, next) => {\n  res.locals.orders = req.user && (await orders.of({ id: req.user.id })).map(shown);\n  next();\n};"), "authenticate"),
    ("one whose failure goes on", express("function authenticate(req, res, next) {\n  try {\n    req.user = jwt.verify(req.headers.authorization, KEY);\n  } catch (error) {\n    req.user = null;\n  }\n  next();\n}"), "authenticate"),
    ("Clerk only reads who signed in", {"s.ts": "const app = express();\napp.get('/x', clerkMiddleware(), (req, res) => res.json(1));\n"}, "clerkMiddleware()"),
    ("a guard of NestJS that takes nobody", {"a.ts": NEST % "handleRequest(err, user) {\n    return user;\n  }"}, "JwtGuard"),
    ("one that only says yes", {"a.ts": NEST % "canActivate() {\n    return true;\n  }"}, "JwtGuard"),
    ("one that asks and lets a failure go on", {"a.ts": NEST % "async canActivate(context) {\n    try {\n      return (await super.canActivate(context)) as boolean;\n    } catch {\n      return true;\n    }\n  }"}, "JwtGuard"),
    ("one that asks as its base does and takes nobody", {"a.ts": NEST % "canActivate(context) {\n    return super.canActivate(context);\n  }\n  handleRequest(err, user) {\n    return user || null;\n  }"}, "JwtGuard"),
    ("one that asks whoever brings a token", {"a.ts": NEST % "canActivate(context) {\n    const request = context.switchToHttp().getRequest();\n    if (!request.headers.authorization) return true;\n    return super.canActivate(context);\n  }"}, "JwtGuard"),
    ("Flask looks for a token", {"app.py": "@app.get('/x')\ndef x():\n    verify_jwt_in_request(optional=True)\n    return page(get_jwt_identity())\n"}, "verify_jwt_in_request(optional=True)"),
]
# These turn a stranger away, though a part of them is optional.
CLOSED = [
    ("a scheme with an error", needs("return who", "who=Depends(strict)"), "Depends(get_current_user)"),
    ("a function that refuses nobody's token", needs("if who is None:\n    raise HTTPException(status_code=401)\nreturn who"), "Depends(get_current_user)"),
    ("two ways in, then a refusal", needs("if who:\n    return decode(who.credentials)\nif key:\n    return find(key)\nraise HTTPException(status_code=401)", "who=Depends(bearer), key=Security(by_key)"), "Depends(get_current_user)"),
    ("one that another function refuses", needs("return checked(who)", route="\n\n\ndef checked(who):\n    if not who:\n        raise HTTPException(status_code=401)\n    return who" + SAFE), "Depends(get_current_user)"),
    ("one that takes whom a middleware let through", needs("return request.user", "request: Request"), "Depends(get_current_user)"),
    ("one that trips over nobody", needs("return decode(who.credentials)"), "Depends(get_current_user)"),
    ("one that catches another error", needs("try:\n    if not who:\n        raise HTTPException(status_code=401)\n    return decode(who)\nexcept ValueError:\n    return None"), "Depends(get_current_user)"),
    ("a switch that opens it for development", needs("if settings.open:\n    return None\nif not who:\n    raise HTTPException(status_code=401)\nreturn who"), "Depends(get_current_user)"),
    ("the route that refuses itself", needs("return who", route=SAFE.replace("return {", "if user is None:\n        raise HTTPException(status_code=401)\n    return {")), "401"),
    ("the route that lets another function refuse", needs("return who", route="\n\n\ndef found(user):\n    if not user:\n        raise LookupError\n    return user" + SAFE.replace("{\"ok\": True}", "found(user)")), "found(user)"),
    ("hapi asks", {"s.js": HAPI % ("auth: 'session'", "(request) => 1")}, "auth: 'session'"),
    ("hapi asks for a scope", {"s.js": HAPI % ("auth: { scope: 'admin' }", "(request) => 1")}, "auth: { scope: 'admin' }"),
    ("hapi tries and its function refuses", {"s.js": HAPI % ("auth: { mode: 'try' }", "(request, h) => { if (!request.auth.isAuthenticated) return h.redirect('/login'); return 1; }")}, "if (!request.auth.isAuthenticated)"),
    ("hapi does not ask and its function does", {"s.js": HAPI % ("auth: false", "async (request) => { await authorizeSignedForm(request.payload); return 1; }")}, "authorizeSignedForm()"),
    ("a middleware that refuses", express("const authenticate = (req, res, next) => {\n  if (!req.cookies.token) return res.status(401).end();\n  next();\n};"), "authenticate"),
    ("one that hands on an error", express("const authenticate = (req, res, next) => {\n  if (!req.cookies.token) return next(new Error('no'));\n  next();\n};"), "authenticate"),
    ("one that goes on at one address", express("const authenticate = (req, res, next) => {\n  if (req.path === '/health') {\n    if (!req.cookies.token) return next();\n  }\n  if (!req.cookies.token) return res.status(401).end();\n  next();\n};"), "authenticate"),
    ("one that never goes on", express("const authenticate = (req, res, next) => {\n  if (req.cookies.token) {\n    req.user = jwt.decode(req.cookies.token);\n    next();\n  }\n};"), "authenticate"),
    ("one whose text is empty and never null", express("const authenticate = (req, res, next) => {\n  const token = (req.headers.authorization || '').slice(7);\n  if (token == null) return next();\n  res.status(401).end();\n};"), "authenticate"),
    ("one that hands on what it is told", express("const authenticate = (req, res, next) => {\n  jwt.verify(req.cookies.token, KEY, (err, user) => {\n    if (err) return next(err);\n    req.user = user;\n    next();\n  });\n};"), "authenticate"),
    ("one whose library refuses", express("const authenticate = (req, res, next) => {\n  req.user = jwt.verify(req.cookies.token, KEY);\n  next();\n};"), "authenticate"),
    ("one that asks another whether it may", express("const authenticate = async (req, res, next) => {\n  const denied = await rules.check(req.event, req.user);\n  if (!denied) return next();\n  return res.sendStatus(403);\n};"), "authenticate"),
    ("a guard of NestJS that refuses", {"a.ts": NEST % "handleRequest(err, user) {\n    if (err || !user) throw err || new UnauthorizedException();\n    return user;\n  }"}, "UseGuards(JwtGuard)"),
    ("one that takes nobody and then refuses", {"a.ts": NEST % "handleRequest(err, user) {\n    return user;\n  }\n  async canActivate(context) {\n    await super.canActivate(context);\n    if (!context.getRequest().user) return false;\n    return true;\n  }"}, "UseGuards(JwtGuard)"),
    ("one that asks and then says yes", {"a.ts": NEST % "async canActivate(context) {\n    await super.canActivate(context);\n    return true;\n  }"}, "UseGuards(JwtGuard)"),
    ("Starlette asks", {"app.py": STARLETTE % "'authenticated'"}, "@requires('authenticated')"),
    ("Starlette asks for more", {"app.py": STARLETTE % "['authenticated', 'admin'], status_code=404"}, "@requires(['authenticated', 'admin'], status_code=)"),
    ("a list of dependencies with a name", {"app.py": "app = FastAPI()\nAUTH_DEPENDENCIES = [Depends(signed_in)]\n\n@app.get('/x', dependencies=AUTH_DEPENDENCIES)\ndef x():\n    return 1\n"}, "dependencies=AUTH_DEPENDENCIES"),
    ("a guest whom the route turns away", needs(GUEST, route=REFUSING % "user['name'] == 'guest'"), "401"),
]
# What the project's own code does not say: the check stays, with a mark.
UNSURE = [
    ("nobody is handed to code out of reach", needs("return who", route=SAFE.replace("{\"ok\": True}", "vault.show(user)")), "Depends(get_current_user)", f"get_current_user with {BEARER}"),
    ("a function out of reach may refuse", needs("return vault.whoever(who)"), "Depends(get_current_user)", f"get_current_user with {BEARER}"),
    ("nobody goes through a helper", needs("return who", route="\n\n\nasync def retried(what, *args):\n    return await what(*args)" + SAFE.replace("return {\"ok\": True}", "return retried(load, user)")), "Depends(get_current_user)", f"get_current_user with {BEARER}"),
    ("a class of the project gets nobody", needs("return who", route="\n\n\nclass Chat:\n    def __init__(self, user):\n        self.user = user" + SAFE.replace("return {\"ok\": True}", "return Chat(user).start()")), "Depends(get_current_user)", f"get_current_user with {BEARER}"),
    ("a middleware calls code out of reach", express("const authenticate = async (req, res, next) => {\n  req.user = await users.current(req);\n  next();\n};"), "authenticate", "authenticate"),
    ("a guard of NestJS calls code out of reach", {"a.ts": NEST % "handleRequest(err, user) {\n    return this.users.checked(user);\n  }"}, "UseGuards(JwtGuard)", "JwtGuard"),
    ("a setting decides", {"app.py": API.replace("HTTPBearer(auto_error=False)", "HTTPBearer(auto_error=settings.strict)") + "\n\n@app.get('/x')\ndef x(who=Depends(bearer)):\n    return 1\n"}, "HTTPBearer", "bearer with HTTPBearer(auto_error=settings.strict)"),
    ("hapi goes by a setting", {"s.js": HAPI % ("auth: { mode: local ? 'try' : 'required' }", "(request) => 1")}, "auth: { mode: local ? 'try' : 'required' }", "mode: local ? 'try' : 'required'"),
    ("everyone reads, only some write", {"urls.py": "from views import Orders\nurlpatterns = [path('x/', Orders.as_view())]\n", "views.py": "class Orders(ListCreateAPIView):\n    permission_classes = [IsAuthenticatedOrReadOnly]\n"}, "permission_classes = [IsAuthenticatedOrReadOnly]", "IsAuthenticatedOrReadOnly"),
]


@pytest.mark.parametrize("files,why", [case[1:] for case in OPEN], ids=[case[0] for case in OPEN])
def test_a_sign_in_that_is_optional_is_no_check(scan, files, why):
    assert said(scan(files)) == (None, why)


@pytest.mark.parametrize("files,check", [case[1:] for case in CLOSED], ids=[case[0] for case in CLOSED])
def test_what_turns_a_stranger_away_stays_a_check(scan, files, check):
    assert said(scan(files)) == (check, None)


@pytest.mark.parametrize("files,check,why", [case[1:] for case in UNSURE], ids=[case[0] for case in UNSURE])
def test_a_check_that_nobody_can_follow_is_marked(scan, files, check, why):
    assert said(scan(files)) == (check, why)


def test_the_report_says_what_lets_everyone_through(forge, scan):
    scan({"s.js": TRIES, "a/app.py": UNSURE[0][1]["app.py"], "b/app.py": CLOSED[1][1]["app.py"]})
    text = "\n".join(forge.security_scan._text(forge.security_scan.scan(scan.root)[0]))
    assert text.startswith("3 doors, 1 with no check in sight and 1 whose check may let everyone through. 0 tables")
    assert "ask as a stranger\n  GET /x  s.js:2 (mode: 'try' lets everyone through)\n" in text
    assert f"A check that may let everyone through: ask as a stranger\n  GET /x  a/app.py:15 (Depends(get_current_user), get_current_user with {BEARER} may let everyone through)\n" in text
    assert "whether it really asks\n  GET /x  b/app.py:17 (Depends(get_current_user))" in text


@pytest.mark.parametrize("files,shared", [
    ({"s.js": "server.auth.default('session');\n"}, ["auth.default('session')"]),
    ({"s.js": "server.auth.default({ strategy: 'session', mode: 'try' });\n"}, []),
    ({"s.py": "import google.auth\n\nkey, project = google.auth.default()\n"}, []),
    ({"middleware.ts": "import { clerkMiddleware } from '@clerk/nextjs/server';\nexport default clerkMiddleware();\n"}, []),
    ({"middleware.ts": "export default clerkMiddleware(async (auth) => {\n  await auth.protect();\n});\n"}, ["clerkMiddleware(), before the addresses it is set for"]),
    ({"middleware.ts": "import { NextRequest } from 'next/server';\nexport default authkitMiddleware();\n"}, []),
    ({"middleware.ts": "import { NextRequest } from 'next/server';\nexport default authkitMiddleware({ middlewareAuth: { enabled: true, unauthenticatedPaths: [] } });\n"}, ["authkitMiddleware(), before the addresses it is set for"]),
    ({"s.js": "const app = express();\n" + READS_TOKEN % "next()" + "app.use(authenticate);\n"}, []),
    ({"s.js": "const app = express();\n" + READS_TOKEN % "res.status(401).end()" + "app.use('/api', authenticate);\n"}, ["authenticate, for /api"]),
    ({"auth.js": READS_TOKEN % "next()" + "module.exports = { authenticate };\n", "s.js": "const { authenticate } = require('./auth');\nconst router = express.Router();\nrouter.use(authenticate);\n"}, []),
    ({"s.js": "const app = express();\n" + READS_TOKEN % "next()" + "app.use(authenticate, requireLogin);\n"}, ["requireLogin"]),
    ({"main.ts": NEST % "handleRequest(err, user) { return user; }" + "app.useGlobalGuards(new JwtGuard());\n"}, []),
    ({"main.ts": NEST % "" + "app.useGlobalGuards(new JwtGuard());\n"}, ["JwtGuard"]),
    ({"main.ts": NEST % "handleRequest(err, user) { return user; }" + "@Module({ providers: [{ provide: APP_GUARD, useClass: JwtGuard }] })\nexport class App {}\n"}, []),
    (needs("return who", route="\n\nrouter = APIRouter(dependencies=[Depends(get_current_user)])\n"), []),
    (needs("return who", "who=Depends(strict)", "\n\nrouter = APIRouter(dependencies=[Depends(get_current_user)])\n"), ["Depends(get_current_user)"]),
    (needs("return who", route="\n\napp.include_router(\n    orders.router,\n    dependencies=[Depends(get_current_user), Depends(require_admin)],\n)\n"), ["Depends(require_admin)"]),
])
def test_a_check_in_front_of_several_doors_asks_as_well(scan, files, shared):
    assert [row["text"] for row in scan(files)["shared_checks"]] == shared


def test_long_and_broken_code_costs_no_time(scan):
    """Twice the code takes about twice the time, and a file that breaks off anywhere stops nothing."""
    whole = needs("if who is None:\n    return None\nreturn decode(who.credentials)")["app.py"]
    steps = "".join(f"    if user.get('a{number}'):\n        user = seen(user, 'a{number}')\n" for number in range(400))
    took = []
    for many in (1, 2, 4):
        begun = time.process_time()
        scan({"app.py": whole.replace("    if who is None", f"    user = {{}}\n{steps[:len(steps) * many // 4]}    if who is None")})
        took.append(time.process_time() - begun)
    assert took[2] < 8 * took[0] + 1
    middleware = express("const authenticate = (req, res, next) => {\n  const token = req.headers.authorization;\n  if (!token) return next();\n  next();\n};")["s.js"]
    chance = random.Random(4)
    for text, name in [(whole, "app.py"), (middleware, "s.js"), (NEST % "handleRequest(err, user) {\n    return user;\n  }", "a.ts"), (TRIES, "s.js")]:
        for _ in range(12):
            start = chance.randrange(len(text))
            scan({name: text[:start] + text[start + chance.randrange(1, 40):]})
            (scan.root / name).unlink()
