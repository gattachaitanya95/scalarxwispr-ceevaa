"""Spoken English number words back to digits, for captions and the saved transcript only.

Ceevaa SAYS counts and amounts in English words in every language (so a Hindi or Telugu voice pronounces them
right), but on screen "three point seven eight seven kilo" is hard to read: it shows as "3.787 kilo". A lone
"one" ("one of them", "one thing") stays a word; anything that is clearly an amount becomes digits.
"""
from __future__ import annotations

import re

SMALL = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100_000, "lakhs": 100_000, "million": 1_000_000,
          "crore": 10_000_000, "crores": 10_000_000}
WORDS = set(SMALL) | set(TENS) | set(SCALES) | {"point", "and"}

TOKEN = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)?|[^A-Za-z]+")


def _value(words: list[str]) -> str | None:
    """['three', 'point', 'seven', 'eight', 'seven'] -> '3.787'; None if it is not a well-formed number."""
    if "point" in words:
        i = words.index("point")
        whole, frac = words[:i], words[i + 1:]
        if not frac or any(w not in SMALL or SMALL[w] > 9 for w in frac):
            return None
        head = _value(whole) if whole else "0"
        return None if head is None else head + "." + "".join(str(SMALL[w]) for w in frac)
    total = current = 0
    seen = False
    for w in words:
        if w == "and":
            continue
        if w in SMALL:
            current += SMALL[w]
        elif w in TENS:
            current += TENS[w]
        elif w == "hundred":
            current = (current or 1) * 100
        elif w in SCALES:
            total += (current or 1) * SCALES[w]
            current = 0
        else:
            return None
        seen = True
    return str(total + current) if seen else None


def words_to_digits(text: str) -> str:
    """Replace each run of English number words with digits ("one hundred fifty brownies" -> "150 brownies")."""
    tokens = TOKEN.findall(text)
    out: list[str] = []
    i = 0
    while i < len(tokens):
        run, j = [], i
        # A run: number words, joined by single spaces (hyphenated "twenty-four" counts as two words).
        while j < len(tokens):
            tok = tokens[j]
            parts = tok.lower().split("-")
            if tok[0].isalpha() and all(p in WORDS for p in parts):
                run.extend(parts)
                j += 1
                if j < len(tokens) and tokens[j] == " " and j + 1 < len(tokens) and tokens[j + 1][0].isalpha() \
                        and all(p in WORDS for p in tokens[j + 1].lower().split("-")):
                    j += 1
                    continue
            break
        while run and run[-1] in ("and", "point"):  # "... and" / "... point" at the end belong to the sentence
            run.pop()
            j -= 2 if j - 2 >= i else 0
        value = _value(run) if run else None
        lone_one = run in (["one"], ["zero"])
        if value is not None and not lone_one:
            out.append(value)
            i = j
        else:
            out.append(tokens[i])
            i += 1
    return "".join(out)
