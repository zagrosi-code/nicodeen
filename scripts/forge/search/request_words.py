"""The words a request is searched for, and the same words in the names that code uses."""

from __future__ import annotations

import functools
import re

from ..changes import leftover_comments as _leftover_comments

NAME = re.compile(r"[^\W\d_][\w$]*")
LETTERS = re.compile(r"[^\W\d_]+")
SAID = re.compile(rf"{NAME.pattern}(?:-{NAME.pattern})*")  # In a sentence, `rate-limit` is one name.
# Words that say what is done to the code or hold a sentence together: nobody would search for them.
COMMON = frozenset(stem for word in """
    a about after again all also always an and any are as at avoid back be because been before being better between both but by can cannot
    could did different do does doing done during each even every few first for from further get given had has have here how if in instead
    into is it its itself just last let like many may more most much must my need never next no nor not now of off on once one only or other
    our out over own per please properly really same should since so some still such than that the their them then there these they this
    those through thus to together too under until up upon us use used uses using very via want was we were what when where which while who
    why will with within without would yes yet you your
    add allow bring bug bump change chore ci clean cleanup correct create doc docs documentation drop enable ensure extra feat feature fix
    handle hotfix implement improve improvement introduce issue keep make merge minor misc missing move new old perf prevent pr provide ref
    refactor release remove rename replace restore revert rework rewrite set show simplify small start stop style support switch test tests
    tweak typo unnecessary unused update upgrade version wip work wrong
    """.split() for stem in _leftover_comments._words(word))
# `fix(portal):` and `[portal]` name the place, which somebody who asks for a change does not know.
FRONT = re.compile(r"\s*(?:\[[^\]]{1,40}\]\s*)*(?:[A-Za-z]+(?:\([^)]*\))?!?:\s+)?(?:\[[^\]]{1,40}\]\s*)*")
# So do links, and the names of files with what follows them.
PLACES = re.compile(r"https?://\S+|\b[\w.@-]*(?:/[\w.@-]+)*\.(?:[cm]?[jt]sx?|pyi?|go|rs|java|kts?|rb|php|cs|swift|vue|svelte|s?css|md|json|ya?ml|toml)\b")


@functools.lru_cache(maxsize=None)
def stems(name: str) -> tuple[str, ...]:
    """The words in a name without their endings, so `users` meets `getUser`, then each two neighbours as one word: a search for
    `openapi` finds `OpenApi`, and one for `oauth` finds `OAuth`."""
    if name.isascii():
        words = [word.lower() for word in _leftover_comments.WORD.findall(name)]
    else:  # The same in other scripts, whose endings nobody knows here.
        words = LETTERS.findall("".join(f" {one}" if one.isupper() and before.islower() else one for before, one in zip(f" {name}", name)).lower())
    whole = [*(word for word in words if len(word) > 1), *map("".join, zip(words, words[1:]))]
    return tuple(stem for word in whole for stem in (_leftover_comments._words(word) if word.isascii() else (word,)))


def asked(text: str) -> tuple[str, ...]:
    """What a search for these words would look for, each once: neither a place they name nor a word that says nothing about it."""
    said = PLACES.sub(" ", FRONT.sub("", text, count=1))
    return tuple(dict.fromkeys(stem for name in SAID.findall(said) for stem in stems(name) if stem not in COMMON))
