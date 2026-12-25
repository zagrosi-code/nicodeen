"""Tell which functions run for certain where a route names them: `list`, what wraps it in `signedIn(list)`, and each of `[signedIn, list]`.

A name that is only a part of something says nothing about what runs. Of `orders["list"]`, `(orders as any).list` and `demo ? open : closed` none is taken:
the route then says that the code behind it was not found."""

from __future__ import annotations

import re
from typing import NamedTuple

from .scanned_code import Code, short_code
from .script_names import CLASS, FUNCTION

FRONT = re.compile(r"\s*(?:(?:await|new|return)\s+|&|\.\.\.|[A-Za-z_]\w*\s*=(?!=)\s*)*")
NAME = re.compile(r"(?P<word>[A-Za-z_$][\w$]*(?:\s*(?:[?!]?\.|::)\s*[A-Za-z_$][\w$]*)*)(?:\s*(?:::\s*)?<[^()]*>)?\s*(?P<open>\()?")
FURTHER = re.compile(r"\s*(?:\.\s*[A-Za-z_$][\w$]*\s*)?(?P<open>\()")  # `cache(60)(list)`, `alice.New(logged).Then(list)`
BEHIND = re.compile(r"\s*(?:(?:!|\b(?:as|satisfies)\b[^,;()]*)\s*)?;?\s*\Z")  # What can stand behind a value of TypeScript and changes nothing.
GIVEN = re.compile(r"\w+\s*=(?!=)")  # `login_required(view, login_url="/in")`
INLINE = re.compile(r"func\b|(?:async\s+)?(?:move\s+)?\||async\b")
PLAIN = re.compile(r"(?:[rRbBfFuU]{0,2}(?P<quote>\"\"\"|'''|[\"'`])[^\"'`]*(?P=quote)|/[^/\n]+/\w*|-?\d[\w.]*|(?:true|false|null|undefined|nil|None|True|False)\b)\s*\Z")
MADE = re.compile(r"[)}]\s*\.\s*\w+\s*\Z")  # Go's `orders.New(db).List`, whose type says which method that is.
SAME = frozenset({"bind", "call", "apply", "as_view"})  # What gives the function on which it is called, `orders.list.bind(orders)`.
RUNS = ("onRequest", "preParsing", "preValidation", "preHandler", "beforeHandle", "handler")  # The entries of an object whose functions a framework calls for every request, in their order.
Name = tuple[str, int]  # And where it stands.


class Running(NamedTuple):
    """The names of the functions that run where an argument stands."""
    answer: Name | None = None
    front: tuple[Name, ...] = ()  # Those that run before, or around it.
    unread: str = ""  # What may name the one that answers, and is not read.
    written: bool = False  # Whether the one that answers is written there.

    @property
    def names(self) -> tuple[Name, ...]:
        return (*self.front, self.answer) if self.answer else self.front


def running(code: Code, start: int, end: int) -> Running:
    """What runs for certain where this argument stands, nothing where it is a text, a number or the like."""
    bare = code.bare
    start = FRONT.match(bare, start, end).end()
    if start >= end or PLAIN.match(bare, start, end):
        return Running()
    if FUNCTION.match(bare, start, end) or INLINE.match(bare, start, end) or CLASS.match(bare, start, end):
        return Running(written=True)
    unread = Running(unread=short_code(re.sub(r"_{2,}(?=[\"'`])", "…", bare[start:end])))
    if code.suffix == ".go" and MADE.search(bare, start, end):
        return Running((bare[start:end].rstrip(), start))
    if bare[start] in "([{":
        return unread if not BEHIND.match(bare, code.end(start) + 1, end) else _listed(code, start, unread) if bare[start] != "{" else _entered(code, start)
    if not (named := NAME.match(bare, start, end)):
        return unread
    word, last, opening = named["word"], re.split(r"\W+", named["word"])[-1], named.start("open")
    if opening < 0:
        return Running((word, start)) if BEHIND.match(bare, named.end(), end) else unread
    if last in SAME and last != word and BEHIND.match(bare, code.end(opening) + 1, end):
        return Running((re.sub(r"\s*[?!]?\.\s*\w+\Z", "", word), start))
    while more := FURTHER.match(bare, code.end(opening) + 1, end):
        opening = more.start("open")
    if not BEHIND.match(bare, code.end(opening) + 1, end):
        return unread
    given = [running(code, *span) for span in code.parts(opening) if not (code.python and GIVEN.match(bare, *span))]
    behind = next((one for one in reversed(given) if one != Running()), Running())  # `validate(schema, list)`: the last one is the handler by custom.
    return unread if behind == Running() and opening != named.start("open") else behind._replace(front=((word, start), *behind.front))


def _listed(code: Code, opening: int, unread: Running) -> Running:
    """What runs where `[signedIn, list]` stands, or `(list)`."""
    held = [running(code, *span) for span in code.parts(opening)]
    if held and held[-1] == Running() and any(one != Running() for one in held):
        return unread  # `[OrdersController, "list"]`
    return held[-1]._replace(front=(*(name for one in held[:-1] for name in one.names), *held[-1].front)) if held else Running()


def _entered(code: Code, opening: int) -> Running:
    """What runs of an object such as `{ preHandler: signedIn, handler: list }`. Of one with none of these entries nothing is known to."""
    entries = code.entries(opening)
    held = [running(code, *(span if span[0] < span[1] else (span[1] - len(key), span[1]))) for key in RUNS if (span := entries.get(key))]
    return held[-1]._replace(front=(*(name for one in held[:-1] for name in one.names), *held[-1].front)) if held else Running()
