"""`where`: the few places to open first for a few words, with what each is for, the tests that cover it and why it came up."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Any

from ..changes import leftovers as _leftovers
from ..changes import provenance as _provenance
from ..core import markdown as _markdown
from ..core import output as _output
from ..core import storage as _storage
from ..pull_requests import merge_loss as _merge_loss
from . import code_search as _code_search
from . import past_changes as _past_changes
from . import purpose as _purpose
from . import test_finder as _test_finder
from .request_words import COMMON, SAID, stems

NAMED = 3  # Definitions, tests and other files named with a place.
STRETCH = 120  # Lines without a definition after which another stretch of code begins.
CLOSELY = 100  # Files whose definitions are read to rank them; the others are too far down to reach the top.
ALIKE = .3  # How much of the words an older change has to share to be a reason.
SUBJECT = 100  # Characters of its subject that are shown.


def looked_for(words: str) -> dict[str, str]:
    """The words as the names in code hold them, each with how it was typed. Common ones count only where there are no others."""
    found = {stem: name for name in SAID.findall(words) for stem in stems(name)}
    return {stem: name for stem, name in found.items() if stem not in COMMON} or found


def _stretches(text: str) -> Iterator[tuple[int, str, list[str]]]:
    """A file from one definition to the next: the line where each begins, counted from 1, its name and its lines."""
    first, name, lines = 1, "", []
    for number, line in enumerate(text.split("\n"), 1):
        defines, value = _merge_loss.defined(line)
        if defines and not value or len(lines) == STRETCH:
            yield first, name, lines
            first, name, lines = number, "" if value else defines, []
        lines.append(line)
    yield first, name, lines


def _start(text: str, weights: Mapping[str, float]) -> tuple[int, list[str]]:
    """The line to start reading from, and the definitions whose names hold the words."""
    best, line, named = 0., 1, []
    for first, name, lines in _stretches(text):
        said, own = _code_search.count("\n".join(lines), weights), {*stems(name)} & weights.keys()
        score = sum(weights[word] * (times + _code_search.IN_NAME * (word in own)) / (times + _code_search.IN_NAME * (word in own) + _code_search.REPEATS)
                    for word, times in said.items())
        if own:
            named.append((-sum(weights[word] for word in own), first, name))
        if score > best:
            best, line = score, first if name else next(at for at, text in enumerate(lines, first) if _code_search.count(text, weights))
    return line, list(dict.fromkeys(name for *_, name in sorted(named)))


def _defines(text: str, named: Iterable[str]) -> list[str]:
    """What a file defines, those `named` first, then what others can use, from the outside in."""
    names: dict[str, tuple[bool, int, bool]] = {}
    for line in text.split("\n"):
        name, value = _merge_loss.defined(line)
        if name and not value:
            names.setdefault(name, (name[0] == "_", len(line) - len(line.lstrip()), not name[0].isupper()))
    return list(dict.fromkeys([*named, *sorted(names, key=names.__getitem__)]))


def _also(root: Path, sources: _code_search.Sources, words: Mapping[str, str]) -> list[str]:
    """Other files that are named so, such as documents and settings."""
    found = []
    for path in sources.names - sources.hidden:
        if not (_code_search.is_code(path) or _markdown.is_test_path(path) or _code_search.TRIES.search(path)):
            named = _code_search.named(PurePosixPath(path).name)
            if held := sum(word in named for word in words):
                found.append((-held, path.count("/"), path))
    return list(islice((path for *_, path in sorted(found) if (root / path).is_file()), NAMED))


def _search(sources: _code_search.Sources, rough: _code_search.Search, words: Mapping[str, str], before: Mapping[str, float]) -> _code_search.Search:
    """The same search with the most promising files looked at closely."""
    close = {place.path for _, place in islice(rough.guided(words, before), CLOSELY)}
    exact = [_code_search.place(place.path, sources.code[place.path], words) if place.path in close else place for place in rough.places]
    return _code_search.Search(exact, rough.count - len(exact), round(rough.length * rough.count) - sum(place.size for place in rough.places))


def answer(root: Path, text: str, most: int) -> dict[str, Any]:
    words = looked_for(text)
    if not words:
        raise ValueError("Give the words to look for, such as: where invoice reminder")
    with ThreadPoolExecutor() as pool:
        reading = pool.submit(lambda: _past_changes.Past(_past_changes.read(root)))
        sources, rough = _code_search.holding(root, words, lambda: [path for path, _ in Counter(reading.result().like(words)).most_common(CLOSELY)])
    past = reading.result()
    before = past.like(words)
    search = _search(sources, rough, words, before)
    ranked = search.guided(words, before)
    first = [place for _, place in islice(ranked, most)]
    weights = {word: search.rarity(len(search.by_word.get(word, ()))) for word in words}
    asked: dict[str, tuple[float, int]] = {}
    for age, share in past.alike(words).items():
        for *_, path in past.commits[age].files:
            asked[path] = max(asked.get(path, (0., 0)), (share, -age))
    shown = {place.path: sources.code[place.path] for place in first}
    finder, runner, places = _test_finder.Tests(root, sources.names), _test_finder.Runner(root, sources.names), []
    covered = finder.of(shown, NAMED)
    for place in first:
        text = shown[place.path]
        line, named = _start(text, weights)
        role = _purpose.purpose(place.path, text)
        why = [f"defines {_markdown.some(named, NAMED)}"] if named and role else []
        share, age = asked.get(place.path, (0., 0))
        why += [f"changed for: {_markdown.brief(past.commits[-age].subject, SUBJECT)}"] if share >= ALIKE else []
        why += [f"says {', '.join(dict.fromkeys(words[word] for word in words if word in place.said))}"] if place.said and len(why) < 2 else []
        if not role and (defines := _defines(text, named)):
            role = f"It defines {_markdown.some(defines, NAMED + 1)}."
        tests = covered[place.path]
        places.append({"path": place.path, "line": line, "bytes": place.size, "role": role, "why": why, "tests": tests, "run": runner(tests[0]) if tests else None})
    return {"success": True, "words": list(dict.fromkeys(words.values())), "places": places, "more": max(0, len(ranked) - most), "also": _also(root, sources, words),
            "gaps": _leftovers.few(sorted(finder.gaps) + sources.not_read, NAMED)}


def _text(report: dict[str, Any]) -> list[str]:
    if not report["success"]:
        return [report["error"]]
    lines = []
    for place in report["places"]:
        lines += [f"{place['path']}:{place['line']}  {place['role']}".rstrip(), f"    {'; '.join(place['why'])}"]
        lines += [f"    tests: {', '.join(place['tests'])}" + (f" ({place['run']})" if place["run"] else "")] if place["tests"] else []
    if not lines:
        lines = [f"No code here says {', '.join(report['words'])}. Try the words its names would use."]
    lines += [f"{_output.plural(report['more'], 'more file')} with some of these words"] if report["more"] else []
    lines += [f"Also named so: {', '.join(report['also'])}"] if report["also"] else []
    return lines + [f"Not looked at: {gap}" for gap in report["gaps"]]


def run(args: argparse.Namespace) -> int:
    try:
        report = answer(_provenance.repo_root(_storage.resolve_path(args.target_dir)), " ".join(args.words), args.limit)
    except (OSError, ValueError) as exc:
        report = {"success": False, "error": str(exc)}
    return _output.print_json(_markdown.shown(report), 0 if report["success"] else 1, text=_text)
