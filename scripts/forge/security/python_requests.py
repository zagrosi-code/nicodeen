"""Read a function of Python as a request goes through it that brings no sign-in along.

Does it turn such a request away, or let it go on? Nothing is run: the statements are read one by one, with what is known of each value in such a request."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator, Mapping
from typing import NamedTuple, Protocol

DEPENDS = frozenset({"Depends", "Security"})
# What a value is in such a request: the sign-in that is not there, perhaps that one, a user made up in its place, nothing, false or true where one asks, the request, what it brings along, its cookies, or not known.
NOBODY, PERHAPS, GUEST, NOTHING, EMPTY, SOME, REQUEST, SENT, COOKIES, ANY = "nobody", "perhaps", "guest", "nothing", "empty", "some", "request", "sent", "cookies", "any"
FALSE, TOLD = (NOBODY, NOTHING, EMPTY), (NOBODY, PERHAPS, GUEST, REQUEST, SENT, COOKIES)
WHO = re.compile(r"(?i)auth|token|key|session|cookie|user|jwt|credential|bearer|secret|signature|\bsid")
ASKS = re.compile(r"(?i)auth|token|user|credential|permission|login|signature")
# Calls that turn nobody away, wherever they are written. A name with a capital makes something, `Order(user=user)`.
HARMLESS = re.compile(r"(?:self\.)?_*(?i:log|logg(?:er|ing)|structlog|warnings|time|datetime|metrics?)\b|(?:len|int|str|bool|set|dict|list|tuple|sorted|any|all|min|max|repr|print|isinstance|hasattr|getattr)\Z|(?:\w+\.)*[A-Z]\w*\Z")
REFUSAL = frozenset({"HTTPException"})
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


class Found(NamedTuple):
    """What becomes of such a request in a function: it `stops` with an error, a function `asks` where it may stop, `passes` where it cannot, or is `unsure`."""
    ends: str = "unsure"
    value: str = ANY  # What the function gives,
    setting: str = ""  # what makes a sign-in optional in it,
    error: frozenset[str] = REFUSAL  # and the names of the error with which it stops.


class Project(Protocol):
    """What such a function asks about the rest of its project."""

    def way(self, file: str, one: ast.arg, default: ast.expr | None) -> tuple[str, str, ast.Call | None]: ...

    def find(self, file: str, node: ast.AST) -> tuple[ast.stmt | None, str]: ...

    def kinds(self, file: str, node: ast.expr | None) -> frozenset[str]: ...

    def dependency(self, file: str, node: ast.AST | None, steps: int) -> Found: ...

    def function(self, file: str, node: ast.FunctionDef | ast.AsyncFunctionDef, given: Mapping[str, str] | None, steps: int) -> Found: ...


class Stopped(Exception):
    """The request ends here with an error, which has the names of its class and of those behind it."""

    def __init__(self, node: ast.AST, error: frozenset[str] = REFUSAL) -> None:
        super().__init__(*error)
        self.node, self.error = node, error


def last(node: ast.AST | None) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def constant(node: ast.AST | None) -> str:
    return (NOTHING if node.value is None else SOME if node.value else EMPTY) if isinstance(node, ast.Constant) else ANY


def _one_of(values: set[str]) -> str:
    """What is known of a value that is one of these."""
    return next(iter(values)) if len(values) == 1 else PERHAPS if values & {NOBODY, PERHAPS} else ANY


def _truth(value: str) -> bool | None:
    return False if value in FALSE else True if value in (SOME, GUEST, REQUEST, SENT) else None


def _catches(handler: ast.ExceptHandler, error: frozenset[str]) -> bool:
    kinds = {last(kind) for kind in (handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type])} if handler.type else {"Exception"}
    return not kinds.isdisjoint({"Exception", "BaseException", *error}) or not error.isdisjoint(REFUSAL) and any(kind.endswith("HTTPException") for kind in kinds)


def parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[tuple[ast.arg, ast.expr | None]]:
    """What a function takes, each with what it is where nothing is given."""
    plain = [*node.args.posonlyargs, *node.args.args]
    yield from zip(plain, [*[None] * (len(plain) - len(node.args.defaults)), *node.args.defaults])
    yield from zip(node.args.kwonlyargs, node.args.kw_defaults)


def keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((key.value for key in call.keywords if key.arg == name), None)


class Run:
    """One function, read from its first statement to where such a request leaves it."""

    def __init__(self, project: Project, file: str, steps: int, answers: bool = False) -> None:
        self.project, self.file, self.steps = project, file, steps
        self.answers = answers  # It answers the request: that it may fail says nothing about who asks, unless a sign-in that is not there is why.
        self.gives: set[str] = set()
        self.refuses = self.unsure = False
        self.setting = self.at = ""

    def through(self, node: ast.FunctionDef | ast.AsyncFunctionDef, given: Mapping[str, str] | None) -> Found:
        values: dict[str, str] = {}
        try:
            for one, default in parameters(node):
                values[one.arg] = self.parameter(one, default) if given is None else given.get(one.arg, constant(default))
            if self.block(node.body, values):
                self.gives.add(NOTHING)
        except (Stopped, RecursionError) as error:
            if isinstance(error, RecursionError):
                return Found()
            if not self.gives:
                self.at = self.at or ast.unparse(error.node)
                return Found("stops", setting=self.setting, error=error.error)
            self.refuses = True
        value = _one_of({NOBODY if one == NOTHING and given is None else one for one in self.gives} or {NOTHING})
        return Found("asks" if self.refuses and not self.answers else "unsure" if self.unsure else "passes", value, self.setting)

    def parameter(self, one: ast.arg, default: ast.expr | None) -> str:
        """What FastAPI gives for a parameter."""
        file, kind, call = self.project.way(self.file, one, default)
        name = last(call.func) if call else ""
        if name in DEPENDS:
            found = self.project.dependency(file, call.args[0] if call.args else keyword(call, "dependency"), self.steps)
            self.setting = self.setting or found.setting
            if found.ends == "stops":
                raise Stopped(call)
            self.note(found.ends, not self.answers)
            return GUEST if found.value == SOME else found.value
        if kind in ("Request", "HTTPConnection", "WebSocket") or one.arg == "request" and not one.annotation:
            return REQUEST
        if name in ("Header", "Cookie", "Query") and (name == "Cookie" or WHO.search(f"{one.arg} {ast.unparse(call)}")):
            fallback = default if default is not call else call.args[0] if call.args else keyword(call, "default")
            if fallback is None or isinstance(fallback, ast.Constant) and fallback.value is Ellipsis:
                raise Stopped(call)
            return NOBODY if constant(fallback) == NOTHING else constant(fallback)
        return ANY

    def note(self, ends: str, counts: bool) -> None:
        self.refuses |= ends == "asks" and not self.answers
        self.unsure |= counts and (ends == "unsure" or ends == "asks" and self.answers)

    # Statements. Each says whether the request gets to what stands behind it.
    def block(self, body: list[ast.stmt], values: dict[str, str]) -> bool:
        return all(self.step(one, values) for one in body)

    def step(self, node: ast.stmt, values: dict[str, str]) -> bool:
        if isinstance(node, ast.Return) or isinstance(node, ast.Expr) and isinstance(node.value, ast.Yield):
            self.gives.add(self.value(node.value if isinstance(node, ast.Return) else node.value.value, values))
            return False
        if isinstance(node, ast.Raise):
            raise Stopped(node, self.project.kinds(self.file, node.exc))
        if isinstance(node, (ast.If, ast.While)):
            asked = self.truth(node.test, values)
            if isinstance(node, ast.While):
                return asked is False or self.either([node.body, []], values) or True
            if asked is not None:
                return self.block(node.body if asked else node.orelse, values)
            before, self.refuses = self.refuses, False
            goes_on = self.either([node.body, node.orelse], values)
            self.unsure |= self.answers and self.refuses and any(isinstance(one, ast.Name) and values.get(one.id) in TOLD for one in ast.walk(node.test))
            self.refuses |= before
            return goes_on
        if isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
            return self.attempt(node, values)
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for one in node.items:
                self.bind(one.optional_vars, self.value(one.context_expr, values) and ANY, values)
            return self.block(node.body, values)
        if isinstance(node, (ast.For, ast.AsyncFor)):
            self.bind(node.target, self.value(node.iter, values) and ANY, values)
            self.either([node.body, []], values)
        elif isinstance(node, ast.Match):
            self.value(node.subject, values)
            return self.either([*(case.body for case in node.cases), []], values)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value:
            value = self.value(node.value, values)
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                self.bind(target, ANY if isinstance(node, ast.AugAssign) else value, values)
        elif isinstance(node, ast.Assert):
            if self.truth(node.test, values) is False:
                raise Stopped(node, frozenset({"AssertionError"}))
        elif isinstance(node, ast.Expr):
            self.value(node.value, values)
        return True

    def attempt(self, node: ast.Try, values: dict[str, str]) -> bool:
        """What is tried, and what catches its error: `except JWTError: return None` lets go on whom the code above it turned away."""
        before, self.refuses, self.unsure = (self.refuses, self.unsure), False, False
        own, stopped, goes_on = dict(values), None, False
        try:
            goes_on = self.block(node.body, own) and self.block(node.orelse, own)
        except Stopped as error:
            stopped = error
        shaky, all_caught = self.refuses or self.unsure, any(_catches(one, REFUSAL) for one in node.handlers)
        self.refuses, self.unsure = before[0] or self.refuses and not all_caught, before[1] or self.unsure and not all_caught
        handlers = [one for one in node.handlers if _catches(one, stopped.error)][:1] if stopped else node.handlers if shaky else []
        after = [own] if goes_on else []
        caught = {name: value if values.get(name) == value else ANY for name, value in own.items()}
        try:
            if stopped and not handlers:
                raise stopped
            if handlers and self.either([one.body for one in handlers], caught):
                after.append(caught)
        except Stopped:
            if stopped:
                self.block(node.finalbody, dict(values))
                raise
            self.refuses = True
        self.join(after, values)
        return self.block(node.finalbody, values) and bool(after)

    def either(self, bodies: list[list[ast.stmt]], values: dict[str, str]) -> bool:
        """One of these runs, and nobody can tell which."""
        after, stopped = [], []
        for body in bodies:
            own = dict(values)
            try:
                if self.block(body, own):
                    after.append(own)
            except Stopped as error:
                stopped.append(error)
        if stopped and len(stopped) == len(bodies):
            raise stopped[0]
        self.refuses |= bool(stopped)
        self.join(after, values)
        return bool(after)

    @staticmethod
    def join(after: list[dict[str, str]], values: dict[str, str]) -> None:
        """What is known of each value where these ways meet."""
        for name in {name for one in after for name in one}:
            values[name] = _one_of({one.get(name, ANY) for one in after})

    def bind(self, target: ast.expr | None, value: str, values: dict[str, str]) -> None:
        if isinstance(target, ast.Name):
            values[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            for one in target.elts:
                self.bind(one, ANY, values)

    # Expressions.
    def truth(self, node: ast.expr, values: dict[str, str]) -> bool | None:
        """Whether a condition holds in such a request, None where nobody can tell."""
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            asked = self.truth(node.operand, values)
            return None if asked is None else not asked
        if isinstance(node, ast.BoolOp):
            stop, seen = isinstance(node.op, ast.Or), []
            for one in node.values:
                seen.append(self.maybe(one, values) if None in seen else self.truth(one, values))
                if seen[-1] is stop:
                    return stop
            return None if None in seen else not stop
        if isinstance(node, ast.Compare):
            left, *others = (self.value(one, values) for one in (node.left, *node.comparators))
            how, right = node.ops[0], others[0]
            if len(others) > 1 or not isinstance(how, (ast.Is, ast.IsNot, ast.Eq, ast.NotEq, ast.In, ast.NotIn)):
                return None
            if isinstance(how, (ast.In, ast.NotIn)):
                named = right == COOKIES or right == SENT and isinstance(node.left, ast.Constant) and WHO.search(str(node.left.value))
                return isinstance(how, ast.NotIn) if named else None
            if {ANY, PERHAPS} & {left, right} or not {left, right} & {NOBODY, NOTHING}:
                return None
            return (left in (NOBODY, NOTHING) and right in (NOBODY, NOTHING)) is isinstance(how, (ast.Is, ast.Eq))
        return _truth(self.value(node, values))

    def maybe(self, node: ast.expr, values: dict[str, str]) -> bool | None:
        """The same of a condition that is only asked where the one before it says so."""
        try:
            return self.truth(node, values)
        except Stopped:
            self.refuses = True
            return None

    def value(self, node: ast.expr | None, values: dict[str, str]) -> str:
        if node is None:
            return NOTHING
        if isinstance(node, (ast.Constant, ast.Name)):
            return constant(node) if isinstance(node, ast.Constant) else values.get(node.id, ANY)
        if isinstance(node, ast.Await):
            return self.value(node.value, values)
        if isinstance(node, ast.NamedExpr):
            self.bind(node.target, value := self.value(node.value, values), values)
            return value
        if isinstance(node, ast.BoolOp):
            for one in node.values:
                value = self.value(one, values)
                if (asked := _truth(value)) is None:
                    for other in node.values[node.values.index(one) + 1:]:
                        self.maybe(other, dict(values))
                    return ANY
                if asked is isinstance(node.op, ast.Or):
                    return value
            return value
        if isinstance(node, ast.IfExp):
            asked = self.truth(node.test, values)
            if asked is not None:
                return self.value(node.body if asked else node.orelse, values)
            for one in (node.body, node.orelse):
                self.maybe(one, dict(values))
            return ANY
        if isinstance(node, ast.Compare) or isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            asked = self.truth(node, values)
            return ANY if asked is None else SOME if asked else EMPTY
        if isinstance(node, (ast.Attribute, ast.Subscript)):
            return self.part(node, self.value(node.value, values))
        if isinstance(node, ast.Call):
            return self.call(node, values)
        if isinstance(node, (ast.Dict, ast.List, ast.Tuple, ast.Set)):
            for one in ast.iter_child_nodes(node):
                self.value(one, values) if isinstance(one, ast.expr) else None
            return SOME if (node.keys if isinstance(node, ast.Dict) else node.elts) else EMPTY
        return SOME if isinstance(node, ast.JoinedStr) else ANY

    def part(self, node: ast.Attribute | ast.Subscript, whole: str) -> str:
        """`request.headers`, `credentials.username` or `request.headers["authorization"]`"""
        if whole in (NOBODY, NOTHING):
            raise Stopped(node, frozenset({"AttributeError" if isinstance(node, ast.Attribute) else "TypeError"}))
        if isinstance(node, ast.Attribute):
            self.unsure |= whole == REQUEST and node.attr in ("user", "auth", "state")  # A middleware put it there, and may have turned everybody else away.
            return {"cookies": COOKIES, "session": COOKIES, "headers": SENT, "query_params": SENT}.get(node.attr, ANY) if whole == REQUEST else ANY
        if whole == COOKIES or whole == SENT and isinstance(node.slice, ast.Constant) and WHO.search(str(node.slice.value)):
            raise Stopped(node, frozenset({"KeyError"}))
        return ANY

    def call(self, node: ast.Call, values: dict[str, str]) -> str:
        on = self.value(node.func.value, values) if isinstance(node.func, ast.Attribute) else None
        if on in (NOBODY, NOTHING):
            raise Stopped(node, frozenset({"AttributeError"}))
        given = [self.value(one.value if isinstance(one, ast.Starred) else one, values) for one in node.args]
        named = {key.arg or "**": self.value(key.value, values) for key in node.keywords}
        name, text = last(node.func), ast.unparse(node.func)
        if on in (REQUEST, SENT, COOKIES):
            asked = on == COOKIES or on == SENT and node.args and WHO.search(ast.unparse(node.args[0]))
            return next(iter([*given[1:], *named.values()]), NOBODY) if asked and name == "get" else ANY
        if on == EMPTY or name == "getattr" and given[:1] == [NOBODY] and len(given) > 2:
            return EMPTY if on else given[2]
        if name in ("bool", "isinstance") and given and given[0] in FALSE:
            return EMPTY
        handed = any(value in TOLD for value in (*given, *named.values()))
        what, file = self.project.find(self.file, node.func)
        if HARMLESS.match(text):
            self.unsure |= handed and isinstance(what, ast.ClassDef) and any(isinstance(one, FUNCTIONS) for one in what.body)  # `ChatService(token)` may ask later.
            return SOME if name[:1].isupper() else ANY
        told = name != "get" and (handed or bool(ASKS.search(text)))  # `USERS.get(token)` finds somebody or nobody.
        takes = [one.arg for one, _ in parameters(what)] if isinstance(what, FUNCTIONS) else []
        if takes and len(given) <= len(takes) and named.keys() <= {*takes} and not any(isinstance(one, ast.Starred) for one in node.args):
            found = self.project.function(file, what, {**dict(zip(takes, given)), **named}, self.steps)
            self.setting = self.setting or found.setting
            if found.ends == "stops":
                self.at = ast.unparse(node)
                raise Stopped(node, found.error)
            self.note(found.ends, told or not self.answers)
            return found.value
        self.unsure |= told
        return ANY
