"""Clock times as an owner says them in Hindi, Telugu or Tamil, decided by the engine.

The voice model is unreliable at composing these ("saade chhe gantalaku" in Telugu for 6:00 PM), so the
relay detects the owner's language from the script of their speech and hands the model the exact phrase.
"""
from __future__ import annotations

import re

HINDI_HOURS = ["baarah", "ek", "do", "teen", "chaar", "paanch", "chhe", "saat", "aath", "nau", "das", "gyarah"]
TELUGU_HOURS = ["pannendu", "okati", "rendu", "moodu", "naalugu", "aidu", "aaru", "edu", "enimidi", "tommidi",
                "padi", "padakondu"]
TELUGU_HALF = ["pannendunnara", "okatinnara", "rendunnara", "moodunnara", "naalugunnara", "aidunnara", "aarunnara",
               "edunnara", "enimidinnara", "tommidinnara", "padinnara", "padakondunnara"]
TAMIL_HOURS = ["pannendu", "onnu", "rendu", "moonu", "naalu", "anju", "aaru", "ezhu", "ettu", "onbadhu", "pathu",
               "pathinonnu"]
TAMIL_HALF = ["pannendarai", "onnarai", "rendarai", "moonarai", "naalarai", "ancharai", "aararai", "ezharai",
              "ettarai", "onbadharai", "pattharai", "pathinonnarai"]

DAY = {"hi": {"today": "aaj", "tomorrow": "kal"}, "te": {"today": "ivvala", "tomorrow": "repu"},
       "ta": {"today": "indru", "tomorrow": "naalai"}}
LANGUAGE = {"hi": "Hindi", "te": "Telugu", "ta": "Tamil"}  # languages with engine-worded clock times
# Every Indian script the owner's speech transcript can arrive in (Devanagari is taken as Hindi).
SCRIPTS = {"te": ("Telugu", r"[\u0C00-\u0C7F]"), "ta": ("Tamil", r"[\u0B80-\u0BFF]"), "hi": ("Hindi", r"[\u0900-\u097F]"),
           "kn": ("Kannada", r"[\u0C80-\u0CFF]"), "ml": ("Malayalam", r"[\u0D00-\u0D7F]"),
           "bn": ("Bengali", r"[\u0980-\u09FF]"), "gu": ("Gujarati", r"[\u0A80-\u0AFF]"),
           "pa": ("Punjabi", r"[\u0A00-\u0A7F]"), "or": ("Odia", r"[\u0B00-\u0B7F]")}
NAMES = {code: name for code, (name, _) in SCRIPTS.items()}


def detect_language(text: str) -> str | None:
    """From the script of the owner's speech transcript; None for Latin text (could be any language)."""
    for code, (_, script) in SCRIPTS.items():
        if re.search(script, text):
            return code
    return None


def owner_language(text: str, previous: str | None) -> str | None:
    """The reply language after the owner says `text`: an Indian script decides it; a Latin sentence of three or
    more words (English, or Roman-letter speech) clears it, so the prompt's own rule decides; a short Latin
    word ("haan", "Yes, confirm") or nothing keeps the previous one."""
    text = text.strip()
    if not text:
        return previous
    found = detect_language(text)
    if found:
        return found
    return None if len(re.findall(r"[A-Za-z]+", text)) >= 3 else previous


def language_guide(lang: str | None) -> str:
    """' Reply in Tamil: ...' for a detected Indian-script language, else ''. Comes first, before the number and
    time guides, so their English words are never taken as the reply language."""
    if lang not in NAMES:
        return ""
    name = NAMES[lang]
    return (f" [Reply language: {name}. The owner spoke {name}; say every sentence of this reply in {name}, "
            f"not English. Say each amount exactly, in English or in {name}, never mixing the two inside one number.]")


def _part(hour24: int, lang: str) -> str:
    index = 0 if hour24 < 12 else 1 if hour24 < 16 else 2 if hour24 < 20 else 3
    return {"hi": ["subah", "dopahar", "shaam", "raat"], "te": ["udayam", "madhyaahnam", "saayantram", "raatri"],
            "ta": ["kaalai", "madhiyam", "saayangaalam", "iravu"]}[lang][index]


def native_time(hour24: int, minute: int, lang: str, day: str | None = None) -> str:
    """native_time(18, 0, "te", "today") -> "ivvala saayantram aaru gantalaki"."""
    h = hour24 % 12
    if lang == "hi":
        if minute == 0:
            clock = f"{HINDI_HOURS[h]} baje"
        elif minute == 30:
            clock = {1: "dedh baje", 2: "dhai baje"}.get(h, f"saade {HINDI_HOURS[h]} baje")
        elif minute == 15:
            clock = f"sawa {HINDI_HOURS[h]} baje"
        elif minute == 45:
            clock = f"paune {HINDI_HOURS[(h + 1) % 12]} baje"
        else:
            clock = f"{HINDI_HOURS[h]} baj kar {minute} minute"
    elif lang == "te":
        clock = (f"{TELUGU_HOURS[h]} gantalaki" if minute == 0 else f"{TELUGU_HALF[h]} gantalaki" if minute == 30
                 else f"{TELUGU_HOURS[h]} gantala {minute} nimishaalaki")
    elif lang == "ta":
        clock = (f"{TAMIL_HOURS[h]} manikku" if minute == 0 else f"{TAMIL_HALF[h]} manikku" if minute == 30
                 else f"{TAMIL_HOURS[h]} mani {minute} nimishathukku")
    else:
        raise ValueError(lang)
    words = [DAY[lang][day]] if day in ("today", "tomorrow") else []
    return " ".join(words + [_part(hour24, lang), clock])


TIME = re.compile(r"\b(\d{1,2}):(\d{2}) (AM|PM)(?: (today|tomorrow))?")


def time_guide(summary: str, lang: str | None) -> str:
    """'Say these times in Telugu exactly: 6:00 PM today = "ivvala saayantram aaru gantalaki".' or ''."""
    if lang not in LANGUAGE:
        return ""
    phrases: dict[str, str] = {}
    for match in TIME.finditer(summary):
        hour, minute, half, day = int(match[1]), int(match[2]), match[3], match[4]
        hour24 = hour % 12 + (12 if half == "PM" else 0)
        phrases.setdefault(match[0], native_time(hour24, minute, lang, day))
    if not phrases:
        return ""
    return (f" Say these times in {LANGUAGE[lang]} exactly as written here: "
            + "; ".join(f'{k} = "{v}"' for k, v in phrases.items()) + ".")


# ---- numbers ----------------------------------------------------------------------------------------
_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def english_words(value: float) -> str:
    """110 -> 'one hundred ten'; 1.28 -> 'one point two eight'; 8000 -> 'eight thousand'."""
    text = f"{value}"
    if "." in text:
        whole, frac = text.split(".")
        if frac.strip("0"):
            return english_words(int(whole)) + " point " + " ".join(_ONES[int(d)] for d in frac.rstrip("0"))
        value = int(whole)
    n = int(value)
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else f" {_ONES[n % 10]}")
    if n < 1000:
        return f"{_ONES[n // 100]} hundred" + ("" if n % 100 == 0 else f" {english_words(n % 100)}")
    if n < 100000:
        return f"{english_words(n // 1000)} thousand" + ("" if n % 1000 == 0 else f" {english_words(n % 1000)}")
    return f"{english_words(n // 100000)} lakh" + ("" if n % 100000 == 0 else f" {english_words(n % 100000)}")


# Not quantities: ids (PO-501, SO-SUN-001, ACT-...), clock times, ISO timestamps, calendar dates.
_NOT_QUANTITY = re.compile(r"\b[A-Z]+(?:-[A-Z0-9]+)+\b|\b\d{1,2}:\d{2}(?::\d{2})?(?:\s?(?:AM|PM))?|"
                           r"\d{4}-\d{2}-\d{2}T?[\d:.+]*|\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b")


def number_guide(summary: str, lang: str | None) -> str:
    """'Say these numbers in English words exactly: 110 = "one hundred ten"; ...' for an Indian-language
    reply (the voice model otherwise mixes languages: "ondla padh" for 110)."""
    if lang not in NAMES:
        return ""
    text = _NOT_QUANTITY.sub(" ", summary).replace(",", "")
    seen: dict[str, str] = {}
    for match in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.]*\d)", text):
        token = match[0]
        value = float(token) if "." in token else int(token)
        if value == 0:
            continue
        seen.setdefault(token, english_words(value))
    if not seen:
        return ""
    return (" Inside the " + NAMES[lang] + " reply, say only these numbers in English words, exactly as written "
            "here: " + "; ".join(f'{k} = "{v}"' for k, v in seen.items()) + ".")


# ---- what the voice model reads ------------------------------------------------------------------------
_UNIT_WORDS = {"kg": "kilo", "g": "grams", "ml": "ml", "L": "litres", "litres": "litres", "litre": "litre"}
_SPOKEN = re.compile(
    r"(?P<keep>" + _NOT_QUANTITY.pattern + r")"
    r"|(?P<rupee>₹\s?)?(?<![\w.])(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w.]*\d)"
    r"(?:\s?(?P<unit>kg|g|ml|L|litres|litre)\b)?")


_KG = re.compile(r"(?<![\w.])(\d+)\.(\d{1,3}) kg\b")
_LITRES = re.compile(r"(?<![\w.])(\d+)\.(\d{1,3}) litres?\b")
_HALF = re.compile(r"(?<![\w.])0\.5 ([a-z]+)")


def natural_amounts(text: str) -> str:
    """Weights and volumes the way a shop says them: "4.126 kg" -> "4 kilo 126 grams", "1.355 litres" ->
    "1 litre 355 ml", "0.5 eggs" -> "half an egg". Same exact figure; "four point one two six kilo" was hard to
    follow in every language."""
    def split(match: re.Match, big: str, small: str) -> str:
        whole, part = int(match[1]), int(match[2].ljust(3, "0"))
        head = f"{whole} {big}" + ("s" if big == "litre" and whole != 1 else "")
        return head if part == 0 else f"{head} {part} {small}"

    text = _KG.sub(lambda m: split(m, "kilo", "grams"), text)
    text = _LITRES.sub(lambda m: split(m, "litre", "ml"), text)

    def half(match: re.Match) -> str:
        noun = match[1][:-1] if match[1].endswith("s") else match[1]
        return f"half {'an' if noun[0] in 'aeiou' else 'a'} {noun}"
    return _HALF.sub(half, text)


def spoken_form(summary: str, lang: str | None) -> str:
    """The tool result as the voice model should read it for an Indian-language owner: every amount already
    in English words ("682 g" -> "six hundred eighty two grams", "₹250" -> "two hundred fifty rupees") and each
    clock time already in the owner's words where the engine has them. A guide asking it to convert digits was
    not enough: a Hindi voice still read "682" as "chhah sau bayasi". Ids, dates and other times are kept.
    Other languages (or none detected) get the text unchanged."""
    summary = natural_amounts(summary)  # every language: "4 kilo 126 grams", never "four point one two six"
    if lang not in NAMES:
        return summary
    if lang in LANGUAGE:
        def native(match: re.Match) -> str:
            hour, minute, half, day = int(match[1]), int(match[2]), match[3], match[4]
            return native_time(hour % 12 + (12 if half == "PM" else 0), minute, lang, day)
        summary = TIME.sub(native, summary)

    def word(match: re.Match) -> str:
        if match["keep"]:
            return match["keep"]
        token = match["num"].replace(",", "")
        words = english_words(float(token) if "." in token else int(token))
        if match["rupee"]:
            return f"{words} rupees" + (f" {match['unit']}" if match["unit"] else "")
        return words + (f" {_UNIT_WORDS[match['unit']]}" if match["unit"] else "")

    return _SPOKEN.sub(word, summary)
