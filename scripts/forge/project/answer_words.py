"""Read what the user answered: an option, by its letter or its own text, the recommendation, or words of their own.

An answer goes into the brief as it stands, and its question then counts as settled. So what settles nothing is refused, and so
is what tells a reader nothing who does not see the options.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import re
from typing import Any
import unicodedata

from .question_commands import LETTERS

NOTES = ("recommended", "assumed for now")  # What stands behind the first option where the user reads it.
ENDS = " .!,;:\"'`*_()[]“”„‘’»«"
WORD = re.compile(r"\w+(?:'\w+)*")
_YES = (r"yes|yep|yeah|yup|ok|okay|sure|fine|right|correct|agreed|good|great|perfect|exactly|definitely|of course|please|thanks"
        r"|thank you|(?:that |it )?(?:sounds|looks|works|is)(?: good| fine| ok| okay| right| great| perfect| best| better)?"
        r"|(?:that|it)'s (?:good|fine|ok|okay|right|great)|go ahead|do (?:it|that|so)|keep (?:it|that)|i agree"
        r"|i (?:think|guess)(?: so)?|then|for (?:me|now)|instead")
_BEFORE = (r"no|i|i'd|i'll|we|we'll|let's|would|will|choose|pick|take|want|prefer|like|say|go|use|do|to|with|for|on|my|the|your|option"
           r"|answer|choice|letter|number|it|it's|that|that's|just|and|so")


def _says(words: str, around: str = _YES) -> re.Pattern[str]:
    """What says no more than one of these things, however politely. It is held against the bare words of an answer."""
    return re.compile(rf"(?:(?:{around}) )*(?:{words})(?: (?:{around}|{words}))*")


LETTER = re.compile(rf"(?:(?:{_YES}|{_BEFORE})[^\w']+)*[^\w]*([a-z]|\d)([^\w\s]*)(?:\s+(.*))?", re.S)
FILLER = re.compile(rf"(?:(?:{_YES}|one|option|answer)(?: |$))*")
YES = _says(_YES)
RECOMMENDED = _says(r"(?:as|what|whatever) (?:you )?recommend(?:ed)?|recommended(?: one| option| answer)?|recommendation",
                    rf"{_YES}|{_BEFORE}")
# These leave a question open: silence is no yes, and nor is a shrug.
UNSURE = _says(r"i (?:don't|do not|dont) (?:know|care|mind)|(?:i have )?no (?:idea|clue)|(?:i'm |i am )?(?:not sure|unsure)|idk|dunno"
               r"|whatever|(?:it's |it is )?(?:up to you|your (?:call|choice))|you (?:decide|choose|pick)"
               r"|(?:it )?(?:doesn't|does not) matter|(?:ask me |ask |maybe |decide )?later|not (?:now|yet)|maybe|perhaps|tbd"
               r"|skip(?: it| this)?|pass")
# And these point at options that the brief does not show.
PICKS = _says(r"(?:first|second|third|fourth|last|former|latter|other|1st|2nd|3rd|4th|both|all|none|neither|either|any)"
              r"(?: one| option| answer| of (?:them|it|these|those))?|no|nope|something else", rf"{_YES}|{_BEFORE}")
LEANS = re.compile(r"\b(?:maybe|probably|perhaps|not|like|with|option|answer|choice|than|and|or|plus) ([b-h])\b"
                   r"|\byour recommendation\b|^(?:yes|ok|okay|sure|agreed) (?:but|only|except|unless|if)\b")


def _bare(text: str) -> str:
    return " ".join(text.split()).casefold().strip(ENDS)


def _own_text(said: str, letter: str, option: Mapping[str, str]) -> bool:
    """Whether this is an option as it stands, or as the page shows it: behind its letter, and with its notes after it."""
    said, forms = _bare(said), set[str]()
    for end in ("", option["changes"], *NOTES):
        said = _bare(said.removesuffix(_bare(end)))
        forms |= {said, re.sub(rf"^{letter}\W+", "", said)}
    return _bare(option["answer"]) in forms


def chosen(question: Mapping[str, Any], words: Sequence[str]) -> str:
    """The option that the user means, or their own words."""
    said, options = " ".join(" ".join(words).split()), dict(zip(LETTERS, question["options"], strict=False))
    plain = unicodedata.normalize("NFKC", said).replace("’", "'").casefold()
    bare = " ".join(WORD.findall(plain))
    if not bare:
        raise ValueError("Answer with a letter, or in your own words.")
    if same := next((option for letter, option in options.items() if _own_text(said, letter, option)), None):
        return str(same["answer"])
    if not options:
        if UNSURE.fullmatch(bare) or RECOMMENDED.fullmatch(bare):
            raise ValueError(f"“{said}” does not say what to build: answer {question['name']} in your own words.")
        return said
    letter, marks, more = found.groups() if (found := LETTER.fullmatch(plain)) else (None, "", "")
    more = " ".join(WORD.findall(more or ""))
    if RECOMMENDED.fullmatch(bare) or YES.fullmatch(bare) and (len(options) == 1 or question["state"] == "assumed"):
        letter, more = "a", ""
    if letter in options and "?" not in plain and (
            FILLER.fullmatch(more) or " ".join(WORD.findall(options[letter]["answer"].casefold())).startswith(more)):
        return str(options[letter]["answer"])
    several = {*bare.split()} - {"and", "or"} <= {*options} or {*bare} <= {*options} and [*bare] == sorted({*bare})
    alone = len(bare) == 1 or found and (not more or letter not in options and FILLER.fullmatch(more))
    if several or alone or any(open_still.fullmatch(bare) for open_still in (YES, UNSURE, PICKS)):
        raise ValueError(f"{question['name']} has the answers {', '.join(options)}: give one, or your own words. The recommendation is a.")
    if letter in ("a", "i") and not marks:
        letter = None  # “A refund for all” and “I pay” begin with a word.
    if leans := LEANS.search(bare):
        letter = letter or leans[1] or "a"
    if letter in options:
        raise ValueError("Nobody who reads the brief sees the options, so say all of it in words: "
                         f"“{options[letter]['answer'].rstrip('.')}, …”.")
    return said
