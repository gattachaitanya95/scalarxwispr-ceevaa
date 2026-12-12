"""Roman Hinglish -> Devanagari text for speech synthesis.

Captions stay in Roman script (readable for everyone). Hindi voices, however, read
Roman text with English phonetics and sound robotic, so the audio is spoken from a
Devanagari rendering. The keyless templates use a closed vocabulary, so a word list is
exact and predictable; numbers stay as digits (Hindi voices read them in Hindi).
English loanwords are written the way Hindi speakers say them (स्टॉक, डिलीवरी).
"""
from __future__ import annotations

import re

WORDS: dict[str, str] = {
    # Hindi
    "aaj": "आज", "kal": "कल", "ke": "के", "ki": "की", "ka": "का", "ko": "को", "se": "से", "mein": "में",
    "liye": "लिए", "hain": "हैं", "hai": "है", "ho": "हो", "hua": "हुआ", "hui": "हुई", "abhi": "अभी",
    "tak": "तक", "aana": "आना", "aani": "आनी", "thi": "थी", "tha": "था", "nahi": "नहीं", "nahin": "नहीं",
    "koi": "कोई", "kuch": "कुछ", "karne": "करने", "zaroorat": "ज़रूरत", "sirf": "सिर्फ़", "ban": "बन",
    "paayenge": "पाएंगे", "kam": "कम", "wajah": "वजह", "dhyan": "ध्यान", "dijiye": "दीजिए", "jabki": "जबकि",
    "zaroori": "ज़रूरी", "pichhle": "पिछले", "rahi": "रही", "raha": "रहा", "har": "हर", "lagta": "लगता",
    "isliye": "इसलिए", "aap": "आप", "aapka": "आपका", "aapko": "आपको", "bana": "बना", "sakte": "सकते",
    "jayenge": "जाएंगे", "jayegi": "जाएगी", "jayega": "जाएगा", "lekin": "लेकिन", "agar": "अगर", "toh": "तो",
    "pad": "पड़", "isse": "इससे", "aur": "और", "dono": "दोनों", "jaate": "जाते", "jaata": "जाता",
    "jaati": "जाती", "khatam": "ख़त्म", "phir": "फिर", "bhi": "भी", "padenge": "पड़ेंगे", "gaya": "गया",
    "gayi": "गई", "kar": "कर", "diya": "दिया", "kiya": "किया", "bikte": "बिकते", "hi": "ही", "ab": "अब", "doon": "दूं", "karein": "करें", "haan": "हाँ",
    "pehle": "पहले", "chuka": "चुका", "dobara": "दोबारा", "badla": "बदला", "theek": "ठीक", "yeh": "यह",
    "paaya": "पाया", "sahi": "सही", "baat": "बात", "hisaab": "हिसाब", "jismein": "जिसमें", "shamil": "शामिल",
    "isi": "इसी", "aa": "आ", "shayad": "शायद", "kharidne": "ख़रीदने", "na": "न", "pade": "पड़े",
    "karti": "करती", "karta": "करता", "milega": "मिलेगा", "kya": "क्या", "intezaam": "इंतज़ाम",
    "karna": "करना", "padega": "पड़ेगा", "kami": "कमी", "baaki": "बाकी", "sab": "सब", "kaafi": "काफ़ी", "aane": "आने", "wali": "वाली", "sakenge": "सकेंगे", "jaye": "जाए", "banenge": "बनेंगे", "baje": "बजे", "is": "इस", "andaaze": "अंदाज़े", "kul": "कुल", "customer": "कस्टमर", "naya": "नया", "pre-orders": "प्री-ऑर्डर्स", "aayega": "आएगा", "andaaza": "अंदाज़ा", "date": "डेट", "lagaya": "लगाया", "quantity": "क्वांटिटी", "rahega": "रहेगा", "recipe": "रेसिपी", "sales": "सेल्स", "set": "सेट", "uska": "उसका", "wapas": "वापस", "woh": "वो", "pichhli": "पिछली", "isliye": "इसलिए", "hisaab": "हिसाब", "shamil": "शामिल", "poore": "पूरे", "honge": "होंगे", "saare": "सारे", "hogi": "होगी",
    "aayi": "आई", "chal": "चल", "par": "पर", "neeche": "नीचे", "badhegi": "बढ़ेगी", "samajhna": "समझना",
    "jo": "जो", "ye": "ये", "wala": "वाला", "aaya": "आया", "lagbhag": "लगभग", "kitna": "कितना", "jaise": "जैसे", "boliye": "बोलिए", "kilo": "किलो", "gram": "ग्राम",
    "expire": "एक्सपायर", "karenge": "करेंगे", "samajh": "समझ", "business": "बिज़नेस", "update": "अपडेट", "aise": "ऐसे", "chahiye": "चाहिए", "hone": "होने", "ya": "या",
    # English loanwords as spoken in Hindi
    "confirmed": "कन्फ़र्म्ड", "confirm": "कन्फ़र्म", "orders": "ऑर्डर्स", "order": "ऑर्डर",
    "booked": "बुक्ड", "stock": "स्टॉक", "delivery": "डिलीवरी", "ingredients": "इंग्रीडिएंट्स", "record": "रिकॉर्ड", "use": "यूज़",
    "receive": "रिसीव", "pending": "पेंडिंग", "capacity": "कैपेसिटी", "average": "एवरेज", "sale": "सेल",
    "demand": "डिमांड", "normal": "नॉर्मल", "gap": "गैप", "monitor": "मॉनिटर", "alert": "अलर्ट",
    "ingredient": "इन्ग्रीडिएंट", "shortage": "शॉर्टेज", "reorder": "रीऑर्डर", "level": "लेवल",
    "figure": "फ़िगर", "walk-in": "वॉक-इन", "pre-order": "प्री-ऑर्डर", "extra": "एक्स्ट्रा", "count": "काउंट",
    "current": "करंट", "cover": "कवर", "cancel": "कैंसल", "already": "ऑलरेडी", "total": "टोटल",
    "depend": "डिपेंड", "deadline": "डेडलाइन", "monitoring": "मॉनिटरिंग", "time": "टाइम", "active": "एक्टिव",
    "change": "चेंज", "bulk": "बल्क", "batch": "बैच", "production": "प्रोडक्शन", "purchase": "परचेज़",
    "open": "ओपन", "supplier": "सप्लायर", "demo": "डेमो", "mode": "मोड", "guided": "गाइडेड",
    "actions": "एक्शन्स", "available": "अवेलेबल", "morning": "मॉर्निंग", "briefing": "ब्रीफ़िंग",
    "track": "ट्रैक", "check": "चेक", "free": "फ़्री", "conversation": "कन्वर्सेशन",
    "key": "की", "add": "ऐड", "hindi": "हिंदी", "english": "इंग्लिश", "no-key": "नो-की", "gemini": "जेमिनी",
    "api": "ए पी आई", "risk": "रिस्क",
    # products, ingredients, names
    "complete": "कम्प्लीट", "ready": "रेडी", "pickup": "पिकअप", "milk": "दूध", "chocolate": "चॉकलेट",
    "ml": "एम एल", "litre": "लीटर", "litres": "लीटर", "eggs": "अंडे", "egg": "अंडा", "tray": "ट्रे", "trays": "ट्रे",
    "cupcakes": "कपकेक्स", "cupcake": "कपकेक", "cakes": "केक्स", "cake": "केक", "cookies": "कुकीज़",
    "cookie": "कुकी", "butter": "बटर", "flour": "मैदा", "maida": "मैदा", "sugar": "शुगर", "eggs": "अंडे",
    "cocoa": "कोको", "powder": "पाउडर", "lakshmi": "लक्ष्मी", "dairy": "डेयरी", "annapurna": "अन्नपूर्णा",
    "mills": "मिल्स",
    # weekdays (Hindi names sound natural in Hinglish speech)
    "monday": "सोमवार", "tuesday": "मंगलवार", "wednesday": "बुधवार", "thursday": "गुरुवार",
    "friday": "शुक्रवार", "saturday": "शनिवार", "sunday": "रविवार",
}

_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\s*(AM|PM)\b")
_QTY = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|litres|litre)\b")
_UNIT_SPEECH = {"kg": "किलो", "g": "ग्राम", "ml": "एम एल", "litre": "लीटर", "litres": "लीटर"}
_PO = re.compile(r"\bPO-(\d+)\b")
_SO = re.compile(r"\bSO-([A-Z]{1,4})-(\d+)\b")  # sales order ids: letters, then digits one by one
_LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "ए बी सी डी ई एफ़ जी एच आई जे के एल एम एन ओ पी क्यू आर एस टी यू वी डब्ल्यू एक्स वाई ज़ेड".split()))
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*[A-Za-z]|[A-Za-z]")


def _spoken_time(match: re.Match) -> str:
    hour, minute, meridiem = int(match.group(1)), int(match.group(2)), match.group(3)
    h24 = hour % 12 + (12 if meridiem == "PM" else 0)
    part = "सुबह" if h24 < 12 else "दोपहर" if h24 < 16 else "शाम" if h24 < 19 else "रात"
    return f"{part} {hour} बजे" if minute == 0 else f"{part} {hour} बजकर {minute} मिनट"


def _word(match: re.Match) -> str:
    word = match.group(0)
    return WORDS.get(word.lower(), word)


# Numbers are spoken as ENGLISH words (how Hinglish speakers say them: "one point two kilo",
# "sixty cupcakes"), written in Devanagari so a Hindi voice pronounces them naturally.
# Hindi voices read raw digits awkwardly, especially decimals like "1.2".
_ONES = ["ज़ीरो", "वन", "टू", "थ्री", "फ़ोर", "फ़ाइव", "सिक्स", "सेवन", "एट", "नाइन", "टेन", "इलेवन", "ट्वेल्व",
         "थर्टीन", "फ़ोर्टीन", "फ़िफ़्टीन", "सिक्सटीन", "सेवनटीन", "एटीन", "नाइनटीन"]
_TENS = ["", "", "ट्वेंटी", "थर्टी", "फ़ोर्टी", "फ़िफ़्टी", "सिक्सटी", "सेवेंटी", "एटी", "नाइंटी"]
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def english_number(n: int) -> str:
    """0..999,999 as English words in Devanagari: 120 -> 'वन हंड्रेड ट्वेंटी'."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] + (f" {_ONES[ones]}" if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return f"{_ONES[hundreds]} हंड्रेड" + (f" {english_number(rest)}" if rest else "")
    if n < 1_000_000:
        thousands, rest = divmod(n, 1000)
        return f"{english_number(thousands)} थाउज़ेंड" + (f" {english_number(rest)}" if rest else "")
    return " ".join(_ONES[int(d)] for d in str(n))


def spoken_number(text: str) -> str:
    """'1.2' -> 'वन पॉइंट टू', '1.25' -> 'वन पॉइंट टू फ़ाइव', '60' -> 'सिक्सटी'."""
    whole, _, frac = text.partition(".")
    words = english_number(int(whole))
    if frac:
        words += " पॉइंट " + " ".join(_ONES[int(d)] for d in frac)
    return words


def to_speech(text: str) -> str:
    """Devanagari rendering of a Roman Hinglish reply for Hindi text-to-speech."""
    out = _TIME.sub(_spoken_time, text)
    out = _QTY.sub(lambda m: f"{m.group(1)} {_UNIT_SPEECH[m.group(2)]}", out)
    # Order numbers are read digit by digit ("PO five zero one").
    out = _PO.sub(lambda m: "पी ओ " + " ".join(_ONES[int(d)] for d in m.group(1)), out)
    out = _SO.sub(lambda m: "एस ओ " + " ".join(_LETTERS[c] for c in m.group(1)) + " "
                  + " ".join(_ONES[int(d)] for d in m.group(2)), out)
    out = _WORD.sub(_word, out)
    out = _NUMBER.sub(lambda m: spoken_number(m.group(0)), out)
    return out.replace(". ", "। ").rstrip(".") + ("।" if out.rstrip().endswith(".") else "")


def leftover_roman(text: str) -> list[str]:
    """Roman words that the word list did not cover (used by the coverage test)."""
    return _WORD.findall(to_speech(text))
