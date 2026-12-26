"""A stand-in for FastAPI: at the end it prints under which address each route answers. An application that nothing hangs up starts by itself, a router never does."""
import atexit, json
ALL = []
class _On:
    kind = "app"
    def __init__(self, *given, prefix="", root_path="", **more): self.rows, self.hung, self.prefix = [], False, prefix; ALL.append(self)
    def add_api_route(self, path, view=None, methods=("GET",), **more): self.rows += [(verb, path) for verb in methods]
    def mount(self, path, app=None, name=None): app.hung = True; self.rows.append((path, app))
    def include_router(self, router, prefix="", **more): router.hung = True; self.rows.append((prefix, router))
    def __call__(self, *given): ...
def _verb(verb): return lambda self, path, **more: lambda view: (self.rows.append((verb.upper(), path)), view)[1]
for verb in ("get", "post", "put", "patch", "delete"): setattr(_On, verb, _verb(verb))
class FastAPI(_On): ...
class APIRouter(_On): kind = "router"
@atexit.register
def told():
    found = []
    def walk(on, front, seen):
        for first, second in on.rows:
            if isinstance(second, _On): walk(second, front + first + second.prefix, (*seen, second)) if second not in seen else None
            else: found.append(f"{first} {front}{second}")
    for one in ALL:
        if one.kind == "app" and not one.hung: walk(one, "", (one,))
    print(json.dumps({"right": sorted(set(found)), "held": sorted({second for one in ALL for first, second in one.rows if isinstance(second, str)})}))
