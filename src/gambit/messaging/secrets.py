"""Sealing for messaging secrets (Twilio tokens, AWS keys, EIN, port PIN) with the existing GAMBIT_INTEGRATIONS_KEY."""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

KEY_VAR = "GAMBIT_INTEGRATIONS_KEY"


class SealError(Exception):
    """No key, a bad key, or a sealed value this key cannot open."""


class Sealer:
    def __init__(self, key: str | None) -> None:
        if not key:
            raise SealError(f"{KEY_VAR} is not set, so secrets cannot be stored.")
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, TypeError):
            raise SealError(f"{KEY_VAR} is not a valid key.") from None

    def seal(self, text: str) -> str:
        return self._fernet.encrypt(text.encode("utf-8")).decode("ascii") if text else ""

    def open(self, sealed: str) -> str:
        if not sealed:
            return ""
        try:
            return self._fernet.decrypt(sealed.encode("ascii")).decode("utf-8")
        except InvalidToken:
            raise SealError("A stored secret could not be opened with this key.") from None

    @staticmethod
    def mask(text: str, keep: int = 4) -> str:
        if not text:
            return ""
        return "*" * max(0, len(text) - keep) + text[-keep:]
