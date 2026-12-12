"""Runtime configuration read from environment variables.

Nothing here talks to external services: the app must start with no .env file
and no API keys. Provider clients are created lazily, only when configured.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name, "")
    return value.strip() or default


@dataclass(frozen=True)
class Settings:
    database_path: str = field(default_factory=lambda: _env("DATABASE_PATH", "./data/ceevaa.db"))
    business_data_provider: str = field(default_factory=lambda: _env("BUSINESS_DATA_PROVIDER", "local"))
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    gemini_live_model: str = field(default_factory=lambda: _env("GEMINI_LIVE_MODEL", "gemini-3.8-live"))
    gemini_voice: str = field(default_factory=lambda: _env("GEMINI_VOICE", "Kore"))
    # Debug: save each spoken reply's audio under <data>/voice-debug (to check the voice itself).
    voice_debug_audio: bool = field(default_factory=lambda: _env("VOICE_DEBUG_AUDIO", "").lower() in ("1", "true", "yes"))
    # Fast text model used only to romanize the owner's Devanagari captions.
    gemini_text_model: str = field(default_factory=lambda: _env("GEMINI_TEXT_MODEL", "gemini-3.5-flash-lite"))
    # Document AI for scanned orders. Without a key (or if Sarvam fails) a labelled sample extraction is used.
    sarvam_api_key: str = field(default_factory=lambda: _env("SARVAM_API_KEY"))
    sarvam_base_url: str = field(default_factory=lambda: _env("SARVAM_BASE_URL", "https://api.sarvam.ai"))
    document_retention_days: int = field(default_factory=lambda: int(_env("DOCUMENT_RETENTION_DAYS", "7") or 7))
    google_sheet_id: str = field(default_factory=lambda: _env("GOOGLE_SHEET_ID"))
    google_credentials_file: str = field(default_factory=lambda: _env("GOOGLE_CREDENTIALS_FILE"))
    # simulated (default): business time starts at DEMO_START_AT and ticks from there; real: today's real date.
    demo_clock_mode: str = field(default_factory=lambda: _env("DEMO_CLOCK_MODE", "simulated").lower())
    demo_start_at: str = field(default_factory=lambda: _env("DEMO_START_AT", "2026-12-08T08:00:00+05:30"))
    session_secret: str = field(default_factory=lambda: _env("SESSION_SECRET") or secrets.token_hex(32))

    @property
    def simulated_clock(self) -> bool:
        return self.demo_clock_mode != "real"

    @property
    def voice_configured(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def sarvam_configured(self) -> bool:
        return bool(self.sarvam_api_key)

    @property
    def sheets_configured(self) -> bool:
        return bool(self.google_sheet_id and self.google_credentials_file)


settings = Settings()
