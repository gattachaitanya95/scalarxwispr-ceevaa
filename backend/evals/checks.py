"""Automatic checks on one spoken reply: numbers come from tools, the language is not mixed, the
engine's SAY FIRST is said, the right tools are called and nothing is written without a yes."""
from __future__ import annotations

import re

UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000}
NUMBER_WORDS = set(UNITS) | set(TENS) | set(SCALES) | {"point"}
ID = re.compile(r"\b(?:PO|SO|INV|ACT)-[A-Z0-9-]+\b", re.I)


def words_to_numbers(text: str) -> list[float]:
    """English number words in a mixed-language sentence -> numbers ('one point two' -> 1.2)."""
    # "one hundred and twenty" is one number; "eight thirty" is a clock time (8, 30), not 38.
    tokens = re.findall(r"[a-z]+", text.lower().replace("-", " "))
    tokens = [w for k, w in enumerate(tokens)
              if not (w == "and" and 0 < k < len(tokens) - 1 and tokens[k - 1] in SCALES and tokens[k + 1] in NUMBER_WORDS)]
    out: list[float] = []
    i = 0
    while i < len(tokens):
        if tokens[i] not in NUMBER_WORDS or tokens[i] == "point":
            i += 1
            continue
        total, current = 0, 0
        while i < len(tokens) and tokens[i] in NUMBER_WORDS and tokens[i] != "point":
            w = tokens[i]
            if w in TENS and 0 < current < 10 and total == 0:
                if TENS[w] <= 50:
                    break  # "eight thirty": the hour ends here, the minutes start a new number
                current *= 100  # spoken "one seventy four" = 174
            if w in UNITS:
                current += UNITS[w]
            elif w in TENS:
                current += TENS[w]
            elif w == "hundred":
                current = (current or 1) * 100
            else:
                total += (current or 1) * SCALES[w]
                current = 0
            i += 1
        value: float = total + current
        if i < len(tokens) and tokens[i] == "point":
            digits = ""
            i += 1
            while i < len(tokens) and tokens[i] in UNITS and UNITS[tokens[i]] < 10:
                digits += str(UNITS[tokens[i]])
                i += 1
            if digits:
                value = float(f"{int(value)}.{digits}")
        out.append(value)
    return out


def digit_numbers(text: str) -> list[float]:
    text = ID.sub(" ", text).replace(",", "")
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]


def numbers(text: str) -> list[float]:
    return words_to_numbers(text) + digit_numbers(text)


def equivalents(values) -> set[float]:
    out = set()
    for v in values:
        out |= {round(v, 3), round(v * 1000, 3), round(v / 1000, 3)}
    return out


# Words that belong to one language and must not appear in a reply in another.
HINDI = r"hai|hain|hoga|honge|nahi|nahin|kal|aaj|baje|sakte|sakta|karein|karna|karo|raha|rahe|wala|wale|aur|lekin|" \
        r"chahiye|bante|banthey|banenge|kaafi|jayega|jayenge|gaya|gayi|kitna|kitne|sirf|abhi|bhi|shaam|subah"
TELUGU = r"undi|unnay|unnayi|unnai|chesanu|chesaru|cheyyagalam|cheyyalemu|gantalaki|repu|ivvala|ledu|kaadu|vasthe|" \
         r"takkuva|saripothundi|padthay|padthundi|padtundi|ayithe|kaani|udayam|saayantram|gantala\w*"
TAMIL = r"irukku|manikku|kaalai|saayangaalam|naalai|indru|seyyalaam|mudiyaadhu|podhum|vandhaa|panniten|aachu|illai|varum"
FORBIDDEN = {
    "hi": [TELUGU, TAMIL],
    "te": [HINDI, TAMIL],
    "ta": [HINDI, TELUGU],
    "en": [HINDI, TELUGU, TAMIL],
}
ALWAYS = r"\b(?:consume[ds]?|consuming|Mon|Tue|Tues|Wed|Thu|Thur|Thurs|Fri|Sat)\b"
NOT_IN_INDIAN = r"\b(?:AM|PM|a\.m\.|p\.m\.|tomorrow|today|morning|evening|night)\b"
# An English hour before a native time word ("ten gantalaki", "six baje"): clock times are fully native.
ENGLISH_HOUR = r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?: thirty)? (?:baje|gantalaki|gantala|manikku)\b"

YES_WORDS = re.compile(r"\b(haan|han|ha|yes|yeah|avunu|aamaa|ama|sari|ok|okay|theek|confirm|karo|cheyyandi|"
                       r"pannunga|chey|record)\b", re.I)


def language_problems(reply: str, lang: str) -> list[str]:
    found = []
    for pattern in FORBIDDEN[lang]:
        found += re.findall(rf"\b(?:{pattern})\b", reply, re.I)
    found += re.findall(ALWAYS, reply)
    if lang != "en":
        found += re.findall(NOT_IN_INDIAN, reply, re.I)
        found += re.findall(ENGLISH_HOUR, reply, re.I)
    return sorted(set(found))


def say_first_numbers(summary: str) -> list[float]:
    m = re.search(r"SAY FIRST:(.*?)(?:NEXT STEP:|DETAILS \(only if asked\):|$)", summary, re.S)
    if not m:
        return []
    text = re.sub(r"\(due [^)]*\)", " ", m.group(1))
    text = re.sub(r"WHAT-IF ONLY \([^)]*\)", " ", text)
    text = re.sub(r"\(\d+ short(?: of that)?\)", " ", text)  # a difference of two said figures may be left implicit
    text = re.sub(r"\(up to \d+\)", " ", text)  # spare capacity when nothing is short: optional headroom
    return [n for n in digit_numbers(text) if n >= 2]


def say_first_pairs(summary: str) -> list[tuple[float, float]]:
    """'only 110 can be made (14 short)': saying either figure carries the point."""
    return [(float(a), float(b)) for a, b in re.findall(r"only (\d+)\b[^()]*?can be made[^()]*?\((\d+) short", summary)]


def check_turn(turn: dict, lang: str, reply: str, calls: list[dict], allowed: set[float], prior_yes: bool) -> list[str]:
    """calls: [{name, args, summary, ok}] in this turn. allowed: numbers seen in tools and owner speech so far."""
    problems: list[str] = []
    lang = turn.get("lang") or lang
    names = [c["name"] for c in calls]
    if turn.get("tools") and not any(n in names for n in turn["tools"]):
        problems.append(f"tool: expected one of {turn['tools']}, called {names or 'none'}")
    bad = [n for n in names if n in turn.get("forbid", [])]
    if bad:
        problems.append(f"tool: must not call {bad}")
    if "confirm_pending_action" in names and not YES_WORDS.search(turn["say"]):
        problems.append("write: confirmed without the owner's yes")
    if not reply.strip():
        problems.append("reply: empty")
        return problems
    if turn.get("expect") and not re.search(turn["expect"], reply, re.I):
        problems.append(f"reply: expected /{turn['expect']}/")
    invented = sorted({n for n in numbers(reply) if n > 3 and round(n, 3) not in allowed})
    if invented:
        problems.append(f"numbers: not from any tool {invented}")
    lang_bad = language_problems(reply, lang)
    if lang_bad:
        problems.append(f"language: {lang_bad}")
    # SAY FIRST is mandatory after a recorded change (DONE) and for a what-if; a follow-up question may be
    # answered from DETAILS instead.
    risk = [c for c in calls if c["ok"] and "SAY FIRST:" in c["summary"]
            and ("DONE:" in c["summary"] or "WHAT-IF ONLY" in c["summary"])]
    if risk:
        said = equivalents(numbers(reply))
        missing = {n for n in say_first_numbers(risk[-1]["summary"]) if round(n, 3) not in said}
        for made, short in say_first_pairs(risk[-1]["summary"]):
            if short in said:
                missing.discard(made)
        missing = sorted(missing)
        if missing:
            problems.append(f"say-first: missing {missing}")
        nxt = re.search(r"NEXT STEP: (.*?)(?:DETAILS|$)", risk[-1]["summary"], re.S)
        if nxt and not nxt.group(1).startswith(("Nothing", "The expected deliveries cover it and are already")) \
                and "?" not in reply:
            problems.append("next-step: not offered")
    return problems
