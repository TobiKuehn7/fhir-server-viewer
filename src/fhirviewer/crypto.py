from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .settings import get_settings


class CryptoError(RuntimeError):
    pass


def _fernet(secret: str | None = None) -> Fernet:
    raw = get_settings().secret_key if secret is None else secret
    if not raw:
        raise CryptoError("FHIRVIEWER_SECRET_KEY is not set")
    key = base64.urlsafe_b64encode(hashlib.sha256(raw.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_json(payload: dict[str, Any], secret: str | None = None) -> str:
    return _fernet(secret).encrypt(json.dumps(payload, sort_keys=True).encode("utf-8")).decode()


def decrypt_json(blob: str, secret: str | None = None) -> dict[str, Any]:
    try:
        raw = _fernet(secret).decrypt(blob.encode("utf-8"))
    except InvalidToken as exc:
        raise CryptoError("could not decrypt stored credentials") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CryptoError("stored credentials are not valid JSON") from exc
    if not isinstance(data, dict):
        raise CryptoError("stored credentials have an unexpected shape")
    return data
