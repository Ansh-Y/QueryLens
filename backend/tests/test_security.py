"""Unit tests for credential encryption, password hashing, and SQL log redaction."""

import pytest
from cryptography.fernet import Fernet

from app.core.security import (
    CredentialCipher,
    CredentialEncryptionError,
    hash_password,
    redact_sql_literals,
    verify_password,
)


def test_credential_cipher_roundtrip() -> None:
    key = Fernet.generate_key().decode("utf-8")
    cipher = CredentialCipher(key)
    secret = "s3cr3t-target-db-password"
    encrypted = cipher.encrypt(secret)

    assert encrypted != secret
    assert cipher.decrypt(encrypted) == secret


def test_credential_cipher_rejects_placeholder_or_invalid_key() -> None:
    with pytest.raises(CredentialEncryptionError):
        CredentialCipher("replace-with-url-safe-base64-32-byte-fernet-key")

    with pytest.raises(CredentialEncryptionError):
        CredentialCipher("not-a-valid-fernet-key")


def test_credential_cipher_rejects_tampered_ciphertext() -> None:
    cipher = CredentialCipher(Fernet.generate_key().decode("utf-8"))
    encrypted = cipher.encrypt("secret")
    tampered = encrypted[:-4] + "AAAA"
    with pytest.raises(CredentialEncryptionError):
        cipher.decrypt(tampered)


def test_password_hashing_and_verification() -> None:
    hashed = hash_password("correct-horse-battery-staple")
    assert hashed != "correct-horse-battery-staple"
    assert verify_password("correct-horse-battery-staple", hashed)
    assert not verify_password("wrong-password", hashed)


def test_redact_sql_literals() -> None:
    sql = "SELECT * FROM users WHERE email = 'alice@example.com' AND note = 'it''s secret'"
    redacted = redact_sql_literals(sql)
    assert "alice@example.com" not in redacted
    assert "it''s secret" not in redacted
    assert redacted == "SELECT * FROM users WHERE email = '***' AND note = '***'"
