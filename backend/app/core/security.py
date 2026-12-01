"""Security primitives: Fernet credential encryption, Argon2 password hashing, and redaction."""

import re

from cryptography.fernet import Fernet, InvalidToken
from pwdlib import PasswordHash

_PLACEHOLDER_KEYS = {"", "replace-with-url-safe-base64-32-byte-fernet-key"}
_password_hasher = PasswordHash.recommended()


class CredentialEncryptionError(Exception):
    """Raised when credential encryption/decryption fails or encryption key is unconfigured."""


class CredentialCipher:
    """Symmetric authenticated encryption wrapper (Fernet AES-128-CBC + HMAC-SHA256)."""

    def __init__(self, key: str) -> None:
        if not key or key in _PLACEHOLDER_KEYS:
            raise CredentialEncryptionError(
                "CREDENTIAL_ENCRYPTION_KEY is missing or still set to a placeholder."
            )
        try:
            self._fernet = Fernet(key.encode("utf-8"))
        except (ValueError, TypeError) as exc:
            raise CredentialEncryptionError("Invalid Fernet CREDENTIAL_ENCRYPTION_KEY.") from exc

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a secret string into an authenticated Fernet token."""
        if not plaintext:
            raise CredentialEncryptionError("Cannot encrypt empty credential.")
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a Fernet token back into plaintext."""
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise CredentialEncryptionError("Failed to decrypt credential token.") from exc


def hash_password(password: str) -> str:
    """Hash a user password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    return _password_hasher.verify(plain_password, hashed_password)


_SINGLE_QUOTED_RE = re.compile(r"'(?:''|[^'])*'")


def redact_sql_literals(sql: str) -> str:
    """Redact string literals from SQL snippets before writing diagnostic logs."""
    return _SINGLE_QUOTED_RE.sub("'***'", sql)
