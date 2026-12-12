"""Quantities as people say them (and as browser speech recognition writes them).

"1.2 kg", "1.2 kilo", "1 point 2 kg", "one point two kilo", "dedh kilo", "sawa do kilo",
"do sau gram", "aadha kilo", "half kg" -> (value, "kg" | "g"); also "500 ml", "2 litre",
"100 eggs" / "100 ande" (pieces) and pack words like "3 trays" (converted later, only if the
owner has configured the pack size). Returns None without a unit: "ek cake" is not a quantity of butter.
"""
from __future__ import annotations

import re

UNITS = {
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g", "gramme": "g",
    "ml": "ml", "l": "l", "litre": "l", "litres": "l", "liter": "l", "liters": "l", "ltr": "l",
    "piece": "piece", "pieces": "piece", "pcs": "piece", "pc": "piece",
    "egg": "piece", "eggs": "piece", "anda": "piece", "ande": "piece", "andey": "piece",
    "tray": "tray", "trays": "tray", "packet": "packet", "packets": "packet", "pack": "pack", "packs": "pack",
}
NUMBER_WORDS = {
    # English
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "half": 0.5, "a": 1, "an": 1,
    # Hindi (Roman)
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "chhah": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "aadha": 0.5, "adha": 0.5, "dedh": 1.5, "derh": 1.5,
    "dhai": 2.5, "dhaai": 2.5, "dhaee": 2.5,
}
MULTIPLIERS = {"sau": 100, "hundred": 100, "hazaar": 1000, "hazar": 1000, "thousand": 1000}
POINT = {"point", "dot", "decimal", "dashamlav"}
_TOKEN = re.compile(r"\d+(?:\.\d+)?|[a-z]+")


def _numbers_to_digits(tokens: list[str]) -> list[str]:
    """Turn spoken number words into digit tokens, keeping everything else."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        # sawa X = X + 0.25, paune X = X - 0.25
        if tok in ("sawa", "paune") and nxt is not None and (nxt in NUMBER_WORDS or _is_number(nxt)):
            base = NUMBER_WORDS.get(nxt, None) if nxt in NUMBER_WORDS else float(nxt)
            out.append(str(base + (0.25 if tok == "sawa" else -0.25)))
            i += 2
            continue
        if tok in NUMBER_WORDS and tok not in ("a", "an"):
            out.append(str(NUMBER_WORDS[tok]))
        elif tok in ("a", "an") and nxt in MULTIPLIERS:
            out.append("1")
        elif tok in MULTIPLIERS and out and _is_number(out[-1]):
            out[-1] = str(float(out[-1]) * MULTIPLIERS[tok])
        else:
            out.append(tok)
        i += 1
    return out


def _is_number(tok: str) -> bool:
    try:
        float(tok)
        return True
    except ValueError:
        return False


def _join_points(tokens: list[str]) -> list[str]:
    """'1 point 2' -> '1.2'."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        if (tokens[i] in POINT and out and _is_number(out[-1]) and i + 1 < len(tokens)
                and _is_number(tokens[i + 1]) and float(tokens[i + 1]).is_integer()):
            whole = int(float(out[-1]))
            out[-1] = f"{whole}.{int(float(tokens[i + 1]))}"
            i += 2
            continue
        out.append(tokens[i])
        i += 1
    return out


def parse_quantity(text: str) -> tuple[float, str] | None:
    """First '<number> <unit>' in the text, as (value, unit); None if there isn't one."""
    tokens = _join_points(_numbers_to_digits(_TOKEN.findall(text.lower())))
    for i in range(len(tokens) - 1):
        if _is_number(tokens[i]) and tokens[i + 1] in UNITS:
            value = float(tokens[i])
            if value > 0:
                return (round(value, 3), UNITS[tokens[i + 1]])
    return None
