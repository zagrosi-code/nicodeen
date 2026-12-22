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
SPELLED = re.compile(rf"\b(?:({'|'.join(TENS)})(?:[- ]({'|'.join(ONES[1:10])}))?|({'|'.join(reversed(ONES))}))(?: (hundred|thousand|million))?\b", re.I)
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


def _spelled(text: str) -> set[str]:
    """The figures a source writes as words: one in thirty-one holds 1 and 31."""
    found = set()
    for tens, more, one, times in SPELLED.findall(text.casefold()):
        value = (TENS.index(tens) + 2) * 10 + (ONES.index(more) if more else 0) if tens else ONES.index(one)
        found.add(str(value * {"": 1, "hundred": 100, "thousand": 1_000, "million": 1_000_000}[times]))
    return found


def claims(blocks: list[dict[str, Any]], sources: str) -> Iterator[tuple[dict[str, Any], str]]:
    """Each block that states proof the sources do not hold, and why it was picked out."""
    told, known = set().union(*_figures(sources).values(), _spelled(sources), {"0"}), _plain(sources)  # Zero is a counter that has not begun.
    unknown = lambda pattern, text: next((found[0] for found in pattern.finditer(text) if _plain(found[0]) not in known), "")
    for block in blocks:
        text, kind = block["text"], block["kind"]
        if block["sample"] or kind == "data":
            continue
        figures = {written for written, values in _figures(text).items() if not values & told}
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
