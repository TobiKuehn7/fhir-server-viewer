from __future__ import annotations

import pytest

from fhirviewer.crypto import CryptoError, decrypt_json, encrypt_json


def test_roundtrip() -> None:
    payload = {"mode": "bearer", "token": "secret-token"}
    blob = encrypt_json(payload, secret="test-key")
    assert blob != "secret-token"
    assert decrypt_json(blob, secret="test-key") == payload


def test_wrong_key_fails() -> None:
    blob = encrypt_json({"mode": "none"}, secret="key-one")
    with pytest.raises(CryptoError):
        decrypt_json(blob, secret="key-two")


def test_empty_key_fails() -> None:
    with pytest.raises(CryptoError):
        encrypt_json({"mode": "none"}, secret="")
