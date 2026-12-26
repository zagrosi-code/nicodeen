"""Lines that valid programs hold, many of which name a thing by itself."""
JS = r"""
this.me = this;
const self = this;
app.app = app;
exports.app = exports;
module.exports = module.exports;
[a, b] = [b, a];
const { ...all } = app;
const { app: { use } } = made;
app = app;
const get = app.get;
const use = app.use.bind(app);
app.get = app.get;
export { default } from './a';
export { default as app } from './app';
export default this;
export default class {}
export default app;
export = app;
import * as app from './app';
import app, { router as api } from './app';
import './app';
import type { App } from './app';
declare module 'express' { interface Request { user: string } }
namespace A { export const app = 1 }
enum App { a = 1 }
type App = typeof app;
interface App { app: App }
abstract class A { abstract app: App }
app.use(this);
app.use(app);
app.use('/', app);
router.use(router);
app.get('/x', this.me);
app.get('/x', app);
app.get(app);
app.get();
app.use();
app.route('/x').get(a).post(b);
app.route();
app['get']('/x', a);
const key = 'get'; app[key]('/x', a);
app[Symbol.iterator]();
for (const [k, v] of Object.entries(app)) app.use(k, v);
class App extends App {}
class A extends B(C) {}
class A extends (class {}) {}
const A = class A extends A {};
new.target;
import.meta.app;
await import('./app');
const app = await import(`./${x}`);
const app = require(x);
require('./app')(app);
require('./app').use(app);
const { app } = require('./app');
export const app = (0, make)();
export const { app } = { app };
export const app = app;
var app = app || {};
app ??= make();
app ||= make();
delete app.app;
void app;
if ('app' in app) { } else app.use(x);
do app.use(x); while (0);
switch (app) { case app: app.use(x); default: }
try { app.use(x) } catch { } finally { }
function app() { return app; }
function app() { return this; }
function* app() { yield app; yield* app; }
const app = function app() { return this; };
const o = { app, get app() { return app }, set app(app) {}, async *app() {}, ['app']: app, 'app': app, 0: app, ...app };
const f = ({ app } = {}, [api] = [], ...rest) => ({ app });
const f = app => api => app.use(api);
app.use(function () { return app; }());
(function () { this.app = app; })();
(() => app)().use('/x', api);
app.use((() => api)());
app.use(new Api());
app.use(new Api);
app.use(new (class { app = 1 })().app);
app.use(api ? api : app);
app.use(api || app);
app.use([api, app]);
app.use(...[api, app]);
app.use(`/x`, api);
app.use('/x' + y, api);
app.use(/x/, api);
app.use(['/x', '/y'], api);
app.use((req, res, next) => next());
app.use('/x', this.app);
app.use('/x', this);
app.use('/x', self.app.app);
app.use('/x', makeApp());
app.use('/x', makeApp().app);
app.use('/x', app.app.app);
Object.assign(app, app);
Object.assign(app, { app });
Object.freeze(app);
export const app = Object.freeze({ app });
class A { app = this; static app = A; #app = this.app; app() { return this; } }
class A { constructor(app) { this.app = app; app.app = this; } }
class A { constructor(private readonly app: App) {} }
class A { static { this.app = this; } }
class A { get app() { return this; } set app(app) { this.app = app; } }
class A { app = () => this; }
class A { [app] = app; ['app']() {} }
@App() class A {}
@App({ app: App }) export class A { @App() app; @App('x') x() {} }
@Controller() class A { @Get() a() {} @Get(':id') b() {} @All('*') c() {} }
@Controller({ path: 'x', version: '1' }) class A { @Get(['a', 'b']) a() {} }
@Module({ imports: [forwardRef(() => A)], controllers: [A] }) class A {}
@Module({ providers: [{ provide: APP_GUARD, useClass: A }, APP_GUARD, { APP_GUARD }] }) class A {}
let app: App;
let app!: App;
const app = <App>made;
const app = made as unknown as App;
const app = made!;
const app = made satisfies App;
const app = made?.app?.();
const fn = <T,>(app: T): T => app;
function app<T extends App>(this: App, app?: T): app is T { return true }
const re = /app\/(?<app>[^/]+)/gi;
const s = 'app.get("/x", a)';
const t = `app.get('/x', ${app})`;
// app.get('/x', a);
/* app.use('/x', api); */
<App app={app}>{app}</App>;
const el = <><App {...app} /></>;
if (require.main === module) app.listen(3000);
app.listen(3000, () => { app.use(app); });
app.listen();
export default { fetch: app.fetch };
export default app.listen(3000);
module.exports = { app, router: app, ...app };
module.exports = function (app) { app.get('/x', app); return app; };
module.exports = (app) => app;
module.exports.app = app;
module.exports = app => { app.use(app) };
module.exports = new (class { app = app })();
module.exports = class A { app = app };
exports.default = app;
exports = module.exports = app;
"""
PY = r'''
self.me = self
me = self
app.app = app
app = app
app: App = App()
app = (app)
app = app,
(app) = make()
[app] = make()
(a, (b, app)) = make()
app = api = make()
app += [1]
app.routes += api.routes
app.include_router(app)
app.include_router()
app.include_router(router=api)
app.include_router(**kw)
app.include_router(*args)
app.include_router(api, prefix=prefix)
app.include_router(self)
app.include_router(self.app)
app.mount('/x', app)
app.mount('/x', app=api)
app.mount('/x', self)
app.add_url_rule('/x')
app.add_url_rule('/x', view_func=app)
app.add_url_rule('/x', view_func=self)
app.route('/x')(app)
app.route('/x')(lambda: 1)
@app.route('/x')\ndef x(): ...
@app.route('/x')\n@app.route('/y')\nasync def x(self, app=app): ...
@app\ndef x(): ...
@app.get\nclass X: ...
@(app.get('/x'))\ndef x(): ...
@apps[0].get('/x')\ndef x(): ...
@self.app.get('/x')\ndef x(): ...
@app.get('/x', dependencies=[Depends(app)])\ndef x(app=Depends(app)): ...
class App(App): ...
class App(App, metaclass=App): app = App
class X: app = app
class X:\n    class Y:\n        app = app
class X:\n    def __init__(self):\n        self.app = self
class X:\n    def __init__(self, app):\n        self.app = app\n        app.app = self
class X:\n    @property\n    def app(self): return self
class X:\n    @staticmethod\n    def app(app): return app
class X:\n    @classmethod\n    def app(cls): return cls
def app(app=app): return app
def app(): return app
def app(self): return self
app = lambda: app
app = lambda app=app: app
app = [app for app in app]
app = {**app}
app = {'app': app}
app = app if app else app
app = app or app
app = await make()
with make() as app: ...
with make() as (app, b): ...
with (make() as app, make() as b): ...
async with make() as app: ...
for app in apps: app.get('/x')(x)
for app.app in apps: ...
for path, app in {'/x': app}.items(): app.mount(path, app)
try: app\nexcept App as app: ...
try: app\nexcept* App as app: ...
import app
import app as app
import app.app
import app.app as app
from app import *
from . import app
from .app import app as api
from .. import app
from app import (app, api,)
global app, api
del app.app, app
assert app, app
raise App from app
type App = app
def app[T](x: T) -> T: ...
class App[T]: ...
match app:\n    case App(app=app) if app: ...\n    case [app, *rest]: ...\n    case _: ...
print(f'{app!r:>{width}} {{app}}')
app = """\nx = (\n"""
app = r'\\'
if __name__ == '__main__': app.run()
if TYPE_CHECKING: from app import app
app = type('App', (), {})()
app.__class__ = App
setattr(app, 'app', app)
getattr(app, 'get')('/x')(x)
vars()['app'] = app
globals()['app'] = app
app = functools.partial(make, app)
urlpatterns = [path('', app)]
urlpatterns += [path('x/', include(urlpatterns))]
urlpatterns = [*urlpatterns, path('x', app)]
urlpatterns = urlpatterns
path = path
path('x', path)
path('x/', include('app.urls'))
path('x/', include(app))
path('x/', include((app, 'app'), namespace='app'))
re_path(r'^x/(?P<id>\\d+)$', self)
router.register('x', app)
router.register(r'x', X, basename='x')
app = Flask(__name__, static_folder=None); app.register_blueprint(app)
app.register_blueprint(api, url_prefix='/x')
app.register_blueprint(api.app)
app = create_app()
def create_app(): app = Flask(__name__); return app
def create_app(app): return app
x = app.get('/x')
return app
yield app
pass
...
'''
GO = r"""
r := r
r = r
var r = r
r, _ := r, r
r.r = r
h.h = h
h.r = h
func r(r chi.Router) chi.Router { return r }
func (r R) r() R { return r }
func (r *R) Routes() chi.Router { return r }
func (h H) Routes() chi.Router { return h.r }
type R struct { R }
type R struct { r chi.Router; *H }
type r = r
type R interface { R }
r.Mount("/x", r)
r.Mount("/x", h)
r.Mount("/x", h.r)
r.Mount("/x", h.Routes())
r.Mount("/x", H{}.Routes())
r.Mount("/x", (&H{r: r}).Routes())
r.Mount("/x", NewH(r).Routes())
r.Mount("/x", r.With(x))
r.Mount(x, r)
r.Route("/x", h.r)
r.Route("/x", nil)
r.Route("/x", func(r chi.Router) { r.Mount("/y", r) })
r.Handle("/x", r)
r.Get("/x", func(w http.ResponseWriter, q *http.Request) {})
r.Get("/x", (h.list))
r.With(a, b).Get("/x", h)
r.Group(func(r chi.Router) { r.Get("/x", h) })
r.Group(nil)
if r := r; r != nil { r.Get("/x", h) }
select { case r := <-rs: r.Get("/x", h); default: }
switch { case true: r := r; _ = r }
x := []chi.Router{r, r}
x := map[string]chi.Router{"/x": r}
for p, r := range x { r.Mount(p, r) }
for range x {}
for i := range 10 { _ = i }
const r = "r"
var ( r = r; x int )
func init() { r := r; _ = r }
r := (*chi.Mux)(nil)
r := new(chi.Mux)
r := &chi.Mux{}
r := chi.NewRouter().(chi.Router)
x := func() chi.Router { return r }()
func G[T any](x T) T { return x }
x := G[chi.Router](r)
r.Use(func(next http.Handler) http.Handler { return next })
r.Method("GET", "/x", h)
r.HandleFunc("/x", h).Methods("GET", "POST")
r.PathPrefix("/x").Subrouter()
r.PathPrefix("/x").Handler(r)
s := r.PathPrefix("/x").Subrouter()
http.Handle("/x/", http.StripPrefix("/x", r))
http.ListenAndServe(":80", r)
g := e.Group("/x")
g := r.Group("/x")
g.GET("/x", h.list)
return r
defer func() { r.Get("/x", h) }()
_ = r
"""
RS = r"""
let r = r;
let mut r = r;
let r: Router = r;
let (r, _) = (r, r);
let R { r, .. } = x;
let Some(r) = x else { return };
fn r(r: Router) -> Router { r }
fn r() -> Router { r() }
impl R { fn r(self) -> Router { self.r } }
impl R { fn r(self) -> Router { Self::r() } }
struct R { r: Router }
struct R(Router);
mod r { pub use super::r; }
mod r;
use r::r;
use r::{self, r as s};
use crate::r::*;
use crate::r::r;
use self::r;
use super::*;
use r;
use ::r::r;
pub(crate) use r::r;
extern crate r;
let r = r.merge(r);
let r = r.merge(r());
let r = r.nest("/x", r);
let r = r.nest("/x", r());
let r = r.nest("/x", r::r());
let r = r.nest("/x", crate::r::r());
let r = r.nest("/x", R::r());
let r = r.nest("/x", R { r }.r());
let r = r.nest("/x", x?);
let r = r.route("/x", get(r).post(r));
let r = r.route("/x", get(|| async { "" }));
let r = r.route("/x", get(r::r));
let r = { let r = r; r };
let r = if x { r } else { r };
let r = match x { A => r, _ => r };
let r = (|| r)();
let r = async { r }.await;
let r = unsafe { r };
let r = &mut r;
let r = *r;
let r = r as Router;
let r = R { r, ..x };
let r = vec![r];
let r = [r; 1];
return r;
#[cfg(test)] mod t { use super::r; }
static R: Router = r;
const R: &str = "r";
type R = Router;
trait R { fn r(&self) -> Router; }
impl<T: R> R for T where T: R { fn r(&self) -> Router { r } }
r!(r);
r!["/x", r];
let f = move |r: Router| -> Router { r };
let f = |cfg: &mut ServiceConfig| { cfg.service(r); };
for r in rs { r; }
while let Some(r) = x.next() {}
loop { break r; }
let r = r#"r"#;
let c = 'r';
fn r<'a>(r: &'a str) -> &'a str { r }
r.push(r);
r.append(&mut r);
App::new().service(r).configure(r).configure(r::r)
#[get("/x")] async fn r() -> impl Responder { "" }
rocket::build().mount("/", routes![r, r::r])
"""
RB = r"""
scope module: 'a' do\nend
scope :a, path: 'b' do\n  get 'c', to: 'd#e'\nend
namespace :a do\n  resources :b\nend
resources :a do\n  member { get :b }\n  collection { post :c }\nend
draw :admin
mount A::Engine => '/a'
mount A::Engine, at: '/a'
get '/a' => 'b#c'
root 'a#b'
root to: 'a#b'
concern :c do\n  resources :d\nend
resources :a, concerns: :c
match 'a', to: 'b#c', via: [:get, :post]
constraints(A.new) do\n  get 'a', to: 'b#c'\nend
devise_for :users
x = %w[a b]
get 'a', to: ->(env) { [200, {}, ['']] }
# scope 'x' do
=begin\nget 'a'\n=end
get('a', { to: 'b#c' }) if x
"""
PHP = r"""
Route::resource('a', A::class);
Route::apiResource('a', A::class)->only(['index']);
Route::group(['prefix' => 'a'], function () { Route::get('b', 'C@d'); });
Route::middleware(['auth'])->group(base_path('routes/a.php'));
Route::match(['get', 'post'], '/a', fn () => 1);
Route::any('/a', A::class);
Route::view('/a', 'b');
Route::redirect('/a', '/b');
require __DIR__ . '/a.php';
Route::controller(A::class)->group(function () { Route::get('/a', 'b'); });
$this->a = $this;
$app = $app;
#[Route('/a', name: 'a')]
?><a href="/"><?php
"""
JAVA = r"""
@RequestMapping class A {}
@GetMapping({"/a", "/b"}) void a() {}
@RequestMapping(value = "/a", method = {RequestMethod.GET, RequestMethod.POST}) void a() {}
@RequestMapping(path = A.B) void a() {}
this.me = this;
record A(int a) {}
@RestController @RequestMapping("/a") class A { @GetMapping void a() {} }
String s = "@GetMapping(\"/a\")";
"""
def rows(text): return [row.replace("\\n", "\n") for row in text.split("\n") if row]
MORE = {".py": rows(PY), ".go": rows(GO), ".rs": rows(RS), ".rb": rows(RB), ".php": rows(PHP), ".java": rows(JAVA), **{one: rows(JS) for one in (".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")}}
