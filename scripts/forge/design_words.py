"""What a page says, held against what its author was told: no invented proof, no filler, no stock phrases."""
from __future__ import annotations

import re
from typing import Any, Iterator

PLACEHOLDER = re.compile(
    r"\blorem ipsum\b|\b(?:john|jane) (?:doe|smith)\b|\bacme\b|\byour (?:text|headline|company|logo|tagline) here\b|\bplaceholder\b"
    r"|(?-i:\bTODO\b|\bTBD\b|\bNaN\b)|\bundefined\b|\[object Object\]|\{\{.*?\}\}|\bcoming soon\b", re.I)
_DIGITS = r"(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)"
NUMBER = re.compile(rf"(?<![\w.])[£$€¥]?\s?({_DIGITS})\s?(%|x\b|×|\+|k\b|m\b|bn\b)?", re.I)
# Words that turn a figure into proof of something about the business behind the page.
PROOF = re.compile(
    r"\b(?:customers?|clients?|users?|members?|teams?|companies|businesses|brands|restaurants?|shops?|stores?|hospitals?|schools?|patients?"
    r"|downloads?|installs?|countries|cities|projects|orders|reviews?|ratings?|stars?|awards?|uptime|faster|slower|cheaper|quicker"
    r"|more (?:revenue|sales|time|leads)|less (?:time|waste|cost)|sav(?:e|es|ed|ing)|increas\w+|reduc\w+|growth|satisfaction|founded|since|established)\b", re.I)
PRAISE = re.compile(r"\b(?:trusted|loved|used|chosen|backed) by\b|\bas (?:seen|featured) (?:in|on)\b|\bjoin(?:ed)? (?:over |more than |the )?[\d,]+|\baward[- ]winning\b"
                    r"|\b(?:world|industry)[- ]leading\b|\bnumber one\b|\b#1\b", re.I)
SEAL = re.compile(r"\bSOC ?2\b|\bISO ?\d{4,5}\b|\bHIPAA\b|\bPCI(?:[- ]DSS)?\b|\bGDPR\b|\bB Corp\b|\bcertified\b|\bFDA\b", re.I)
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen").split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
VALUES = {**{word: value for value, word in enumerate(ONES)}, **{word: (at + 2) * 10 for at, word in enumerate(TENS)}}
_WORD = f"(?:{'|'.join([*VALUES, *SCALES])})"
# “And” belongs to a single quantity after a scale (one hundred and fifty), but separates twenty and thirty.
SEPARATE = re.compile(rf"\b({'|'.join(VALUES)}),? and ")
# Let the word parser consume a numeric prefix before a scale, including any continuation such as “3 hundred and fifty”.
_SCALE = f"(?:{'|'.join(SCALES)})"
_PREFIX = rf"{_DIGITS}[ -]*(?={_SCALE}\b)"
SPELLED = re.compile(rf"(?<![\w.])(half an? |{_PREFIX})?({_WORD}(?:(?:[ -]+|,? and ){_WORD})*)\b", re.I)
# Somebody's words, also after a name, stars or “says”, but not what a visitor may ask or type.
SPOKEN = re.compile(r"(?:[★☆⭐\s]+|(?!(?:ask|try|say|type|search|write)\b)[^“”\"]{2,60}(?:[:—–]|\b(?:says|said|writes),?)\s*)?[“\"](.{24,})[”\"]", re.S | re.I)


def _plain(text: str) -> str:
    return re.sub(r"[^\w%£$€]+", " ", text.casefold().replace(",", "").replace("’", "'")).strip()


def _figures(text: str, *, copy: bool = False) -> dict[str, set[str]]:
    """Read every quantity once. A digit used by a word phrase is not a separate figure."""
    normalized = SEPARATE.sub(r"\1, ", " ".join(text.casefold().split()))
    read: dict[str, set[str]] = {}

    def phrase(match: re.Match[str]) -> str:
        values = _word_values(*match.groups(default=""))
        # Small numbers in words are mostly no figures at all: one of our teams, two at a time.
        if not copy or match[0][0].isdigit() or max(values) >= 20:
            read[match[0]] = {f"{value:.10g}" for value in values}
        return ";"  # Keep the neighbouring numbers separate.

    remaining = SPELLED.sub(phrase, normalized)
    for found in NUMBER.finditer(remaining):
        value, unit = float(found[1].replace(",", "")), found[2] or ""
        attached = unit and not found[0][:-len(unit)].endswith(" ")
        times = {"k": (1_000,), "m": (1, 1_000_000), "bn": (1_000_000_000,)}.get(unit, (1,)) if attached else (1,)
        read[found[0].strip(" ,")] = {f"{value * by:.10g}" for by in times}
    return read


def _word_values(prefix: str, phrase: str) -> list[float]:
    """One hundred and fifty is 150. The same scale may follow digits, as in 1.5 million."""
    numbers: list[float] = []
    whole, last = 0.0, 0
    part = 0.5 if prefix.startswith("half") else float(prefix.rstrip(" -").replace(",", "") or 0)
    for word in re.findall(r"[a-z]+", phrase):
        if word == "and":
            continue
        value = SCALES.get(word) or VALUES[word]
        # A smaller number belongs to the hundred or thousand before it, and one to nine to the ten: twenty-one, but not one and two.
        if last and word in VALUES and not (last >= 100 and value < 100 or 20 <= last < 100 and 0 < value < 10):
            numbers.append(whole + part)
            whole = part = 0.0
        if word in VALUES:
            part += value
        elif value == 100:
            part = (part if prefix or part else 1) * 100
        else:
            whole, part = whole + (part if prefix or part else 1) * value, 0.0
        last = value
    numbers.append(whole + part)
    if len(numbers) == 2 and all(10 <= number < 100 for number in numbers):  # Nineteen ninety-eight.
        numbers.append(numbers[0] * 100 + numbers[1])
    return numbers


def claims(blocks: list[dict[str, Any]], sources: str) -> Iterator[tuple[dict[str, Any], str]]:
    """Each block that states proof the sources do not hold, and why it was picked out."""
    told, known = set().union(*_figures(sources).values(), {"0"}), _plain(sources)  # Zero is a counter that has not begun.
    unknown = lambda pattern, text: next((found[0] for found in pattern.finditer(text) if _plain(found[0]) not in known), "")
    for block in blocks:
        text, kind = block["text"], block["kind"]
        if block["sample"] or kind == "data":
            continue
        said = _figures(text, copy=True)
        figures = {written for written, values in said.items() if not values & told}
        shown = f"“{text[:90]}{'…' if len(text) > 90 else ''}”"
        # A phrase the sources hold says nothing about the number beside it, so each of these is asked in its turn.
        spoken = SPOKEN.match(text)
        if (kind == "quote" or spoken) and _plain(spoken[1] if spoken else text)[:60] not in known:
            yield block, f"{shown} quotes someone the sources do not"
        elif unknown(PRAISE, text):
            yield block, f"{shown} claims a standing the sources do not give"
        elif unknown(SEAL, text):
            yield block, f"{shown} names an approval the sources do not"
        elif figures and kind != "control" and (PROOF.search(text) or PRAISE.search(text) or SEAL.search(text) or block["size"] >= 28 and len(text) <= 14):
            yield block, f"{shown} states {', '.join(sorted(figures))}, which the sources do not"
