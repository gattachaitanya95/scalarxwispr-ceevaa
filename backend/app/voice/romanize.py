"""Turn Gemini's Devanagari transcripts of the owner into Roman Hinglish captions.

Gemini Live transcribes Hindi speech in Devanagari while Ceevaa's own replies are Roman Hinglish.
For one consistent, judge-readable script we transliterate the owner's final sentence with a fast
text model. It runs off the voice path (never delays audio) and falls back to the original text.
"""
from __future__ import annotations

import asyncio
import logging
import re

log = logging.getLogger("ceevaa.voice")

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
INSTRUCTION = (
    "Transliterate the Hindi/Hinglish text into Roman script exactly as an Indian would type it in a "
    "WhatsApp chat (Hinglish). Keep English words in English spelling, keep numbers as digits, do not "
    "translate, do not add anything. Output only the text."
)
TIMEOUT_SECONDS = 6


def needs_romanizing(text: str) -> bool:
    return bool(DEVANAGARI.search(text))


class Romanizer:
    def __init__(self, api_key: str, model: str):
        from google import genai  # lazy: keyless mode never loads the SDK

        self.client = genai.Client(api_key=api_key)
        self.model = model

    async def __call__(self, text: str) -> str:
        if not needs_romanizing(text):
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
            return roman if roman and not needs_romanizing(roman) else text
        except Exception:  # captions are cosmetic: never break the conversation over them
            log.warning("romanize failed; keeping the original caption", exc_info=True)
            return text
