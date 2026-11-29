"""Turn captions in Indian scripts (Devanagari, Telugu, Tamil, ...) into Roman letters.

Gemini Live transcribes Indian-language speech in its native script. For one consistent, readable
script we transliterate each final caption (owner and Ceevaa) with a fast text model, the way people
type Telugu-English or Hinglish on WhatsApp. It runs off the voice path (never delays audio) and falls
back to the original text. Other scripts (Arabic, Chinese, ...) are left as they are.
"""
from __future__ import annotations

import asyncio
import logging
import re
import unicodedata

log = logging.getLogger("ceevaa.voice")

# Devanagari, Bengali, Gurmukhi, Gujarati, Odia, Tamil, Telugu, Kannada, Malayalam, Sinhala.
INDIC = re.compile(r"[ऀ-෿]")
INSTRUCTION = (
    "Transliterate the text into Roman script exactly as an Indian would type that language in a "
    "WhatsApp chat (Hinglish, Telugu-English, Tamil-English ...). Keep English words in English spelling, "
    "keep numbers as digits. An English word written in another script (e.g. ショート) is written as the "
    "English word (short). Do not translate, do not add anything. Output only the text."
)
TIMEOUT_SECONDS = 12  # off the voice path; owner and Ceevaa captions convert in parallel


def needs_romanizing(text: str, any_script: bool = False) -> bool:
    """Indian scripts always. With any_script (Ceevaa's own captions), every non-Latin letter: she only
    speaks Indian languages and English, so e.g. katakana in her caption is a transcription glitch."""
    if INDIC.search(text):
        return True
    return any_script and any(ch.isalpha() and "LATIN" not in unicodedata.name(ch, "") for ch in text)


class Romanizer:
    def __init__(self, api_key: str, model: str):
        from google import genai  # lazy: keyless mode never loads the SDK

        self.client = genai.Client(api_key=api_key)
        self.model = model

    async def __call__(self, text: str, any_script: bool = False) -> str:
        if not needs_romanizing(text, any_script):
            return text
        from google.genai import types

        try:
            response = await asyncio.wait_for(
                self.client.aio.models.generate_content(
                    model=self.model,
                    contents=text,
                    config=types.GenerateContentConfig(system_instruction=INSTRUCTION, temperature=0),
                ),
                timeout=TIMEOUT_SECONDS,
            )
            roman = (response.text or "").strip()
            return roman if roman and not needs_romanizing(roman, any_script) else text
        except Exception:  # captions are cosmetic: never break the conversation over them
            log.warning("romanize failed; keeping the original caption", exc_info=True)
            return text
