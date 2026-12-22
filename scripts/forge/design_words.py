"""What a page says, held against what its author was told: no invented proof, no filler, no stock phrases."""
from __future__ import annotations

import re
from typing import Any, Iterator

PLACEHOLDER = re.compile(
    r"\blorem ipsum\b|\b(?:john|jane) (?:doe|smith)\b|\bacme\b|\byour (?:text|headline|company|logo|tagline) here\b|\bplaceholder\b"
    r"|(?-i:\bTODO\b|\bTBD\b|\bNaN\b)|\bundefined\b|\[object Object\]|\{\{.*?\}\}|\bcoming soon\b", re.I)
NUMBER = re.compile(r"(?<![\w.])[£$€¥]?\s?(\d[\d,]*(?:\.\d+)?)\s?(%|x\b|×|\+|k\b|m\b|bn\b)?", re.I)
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
SPELLED = re.compile(rf"\b(half an? )?({_WORD}(?:(?:[ -]+|,? and ){_WORD})*)\b", re.I)
SPOKEN = re.compile(r"^[“\"].{24,}[”\"]", re.S)


def _plain(text: str) -> str:
    return re.sub(r"[^\w%£$€]+", " ", text.casefold().replace(",", "").replace("’", "'")).strip()


def _figures(text: str) -> dict[str, set[str]]:
    """Each figure as it is written, with what it may stand for: 12k is 12,000, and 5m five metres or five million."""
    read = {}
    for found in NUMBER.finditer(text):
        value, unit = float(found[1].replace(",", "")), (found[2] or "").casefold()
        attached = unit and not found[0][:-len(unit)].endswith(" ")
        times = {"k": (1_000,), "m": (1, 1_000_000), "bn": (1_000_000_000,)}.get(unit, (1,)) if attached else (1,)
        read[found[0].strip(" ,")] = {f"{value * by:.10g}" for by in times}
    return read


def _spelled(text: str) -> dict[str, set[str]]:
    """Figures written as words, with their values: one in thirty-one holds 1 and 31, and two hundred and fifty is 250."""
    read: dict[str, set[str]] = {}
    normalized = SEPARATE.sub(r"\1, ", " ".join(text.casefold().split()))
    for half, phrase in SPELLED.findall(normalized):
        numbers: list[float] = []
        whole, part, last = 0.0, 0.5 if half else 0.0, 0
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
                part = (part or 1) * 100
            else:
                whole, part = whole + (part or 1) * value, 0.0
            last = value
        numbers.append(whole + part)
        if len(numbers) == 2 and all(10 <= number < 100 for number in numbers):  # Nineteen ninety-eight.
            numbers.append(numbers[0] * 100 + numbers[1])
        read[half + phrase] = {f"{number:.10g}" for number in numbers}
    return read


def claims(blocks: list[dict[str, Any]], sources: str) -> Iterator[tuple[dict[str, Any], str]]:
    """Each block that states proof the sources do not hold, and why it was picked out."""
    told, known = set().union(*_figures(sources).values(), *_spelled(sources).values(), {"0"}), _plain(sources)  # Zero is a counter that has not begun.
    unknown = lambda pattern, text: next((found[0] for found in pattern.finditer(text) if _plain(found[0]) not in known), "")
    for block in blocks:
        text, kind = block["text"], block["kind"]
        if block["sample"] or kind == "data":
            continue
        # Small numbers in words are mostly no figures at all: one of our teams, two at a time.
        said = {**_figures(text), **{phrase: values for phrase, values in _spelled(text).items() if max(map(float, values)) >= 20}}
        figures = {written for written, values in said.items() if not values & told}
        shown = f"“{text[:90]}{'…' if len(text) > 90 else ''}”"
        # A phrase the sources hold says nothing about the number beside it, so each of these is asked in its turn.
        if (kind == "quote" or SPOKEN.match(text)) and _plain(text)[:60] not in known:
            yield block, f"{shown} quotes someone the sources do not"
        elif unknown(PRAISE, text):
            yield block, f"{shown} claims a standing the sources do not give"
        elif unknown(SEAL, text):
            yield block, f"{shown} names an approval the sources do not"
        elif figures and kind != "control" and (PROOF.search(text) or PRAISE.search(text) or SEAL.search(text) or block["size"] >= 28 and len(text) <= 14):
            yield block, f"{shown} states {', '.join(sorted(figures))}, which the sources do not"
