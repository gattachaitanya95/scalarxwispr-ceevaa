"""Short-lived, single-use tokens for the live voice WebSocket.

The browser never sees the Gemini key: it asks the backend for a token (POST /api/voice/session),
then opens /api/voice/ws?token=... . Tokens are HMAC-signed, expire quickly and can be used once.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

TOKEN_TTL_SECONDS = 60


class TokenError(ValueError):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class VoiceTokens:
    def __init__(self, secret: str, ttl: int = TOKEN_TTL_SECONDS, clock=time.time):
        self.secret = secret.encode()
        self.ttl = ttl
        self.clock = clock
        self._used: dict[str, float] = {}
        self._lock = threading.Lock()

    def issue(self, conversation_id: str | None = None, resume: bool = False) -> str:
        payload = {"exp": int(self.clock()) + self.ttl, "nonce": secrets.token_hex(8),
                   "conversation_id": conversation_id, "resume": resume}
        body = _b64(json.dumps(payload, separators=(",", ":")).encode())
        sig = _b64(hmac.new(self.secret, body.encode(), hashlib.sha256).digest())
        return f"{body}.{sig}"

    def redeem(self, token: str) -> dict:
        """Validate signature, expiry and single use; returns the payload."""
        try:
            body, sig = token.split(".", 1)
        except ValueError as exc:
            raise TokenError("malformed token") from exc
        expected = _b64(hmac.new(self.secret, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            raise TokenError("bad signature")
        payload = json.loads(_unb64(body))
        now = self.clock()
        if payload["exp"] < now:
            raise TokenError("expired")
        with self._lock:
            self._used = {n: exp for n, exp in self._used.items() if exp >= now}  # forget expired nonces
            if payload["nonce"] in self._used:
                raise TokenError("already used")
            self._used[payload["nonce"]] = payload["exp"]
        return payload
