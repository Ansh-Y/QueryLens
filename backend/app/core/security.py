"""Security primitives: Fernet encryption, Argon2id hashing, JWT verification, and redaction."""

import hashlib
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.fernet import Fernet, InvalidToken
from jwt import InvalidTokenError
from pwdlib import PasswordHash

from app.core.config import Settings

_PLACEHOLDER_KEYS = {"", "replace-with-url-safe-base64-32-byte-fernet-key"}
_PLACEHOLDER_JWT_MARKERS = ("replace-with", "changeme", "secret-key-here")
_ALLOWED_JWT_ALGORITHMS = ("HS256", "HS384", "HS512")
_MIN_JWT_SECRET_BYTES = 32
_password_hasher = PasswordHash.recommended()
_DUMMY_ARGON2_HASH: str | None = None


class CredentialEncryptionError(Exception):
    """Raised when credential encryption/decryption fails or encryption key is unconfigured."""


class AuthConfigurationError(Exception):
    """Raised when JWT signing configuration is missing, weak, or unsupported."""


class TokenValidationError(Exception):
    """Raised when a bearer access token fails signature, claim, or format validation."""


class ExpiredTokenError(TokenValidationError):
    """Raised when a JWT access token has passed its expiration timestamp."""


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
    if not plain_password or not hashed_password:
        return False
    try:
        return _password_hasher.verify(plain_password, hashed_password)
    except Exception:
        return False


def verify_password_constant_time(plain_password: str, hashed_password: str | None) -> bool:
    """Verify password while performing dummy Argon2id work when user record is absent."""
    global _DUMMY_ARGON2_HASH
    if _DUMMY_ARGON2_HASH is None:
        _DUMMY_ARGON2_HASH = _password_hasher.hash("QueryLens!DummyTimingGuard99")
    if not hashed_password:
        verify_password(plain_password or "invalid", _DUMMY_ARGON2_HASH)
        return False
    return verify_password(plain_password, hashed_password)


def validate_password_strength(
    password: str,
    *,
    min_length: int = 10,
    email: str | None = None,
) -> list[str]:
    """Validate password complexity requirements and return human-readable failures."""
    errors: list[str] = []
    if len(password) < min_length:
        errors.append(f"Password must be at least {min_length} characters long.")
    if len(password) > 128:
        errors.append("Password must be at most 128 characters long.")
    if password.strip() != password or " " in password:
        errors.append("Password cannot start, end, or contain spaces.")
    if not any(ch.islower() for ch in password):
        errors.append("Password must include at least one lowercase letter.")
    if not any(ch.isupper() for ch in password):
        errors.append("Password must include at least one uppercase letter.")
    if not any(ch.isdigit() for ch in password):
        errors.append("Password must include at least one numeric digit.")
    if not any(not ch.isalnum() for ch in password):
        errors.append("Password must include at least one special character.")
    if email:
        local_part = email.split("@", 1)[0].strip().lower()
        if len(local_part) >= 3 and local_part in password.lower():
            errors.append("Password cannot contain your email address.")
    return errors


def validate_jwt_settings(settings: Settings) -> tuple[str, str]:
    """Validate environment-managed JWT secret key and signing algorithm."""
    secret = (settings.jwt_secret_key or "").strip()
    lowered = secret.lower()
    if (
        not secret
        or len(secret.encode("utf-8")) < _MIN_JWT_SECRET_BYTES
        or any(marker in lowered for marker in _PLACEHOLDER_JWT_MARKERS)
    ):
        raise AuthConfigurationError(
            "JWT_SECRET_KEY must be configured with at least 32 bytes of high-entropy secret."
        )
    algorithm = (settings.jwt_algorithm or "").strip().upper()
    if algorithm not in _ALLOWED_JWT_ALGORITHMS:
        raise AuthConfigurationError(f"Unsupported JWT signing algorithm: {algorithm}")
    return secret, algorithm


def validate_production_settings(settings: Settings) -> None:
    """Enforce mandatory security invariants when APP_ENV=production."""
    if settings.app_env.strip().lower() != "production":
        return

    validate_jwt_settings(settings)
    CredentialCipher(settings.credential_encryption_key)
    if not settings.uses_restricted_runtime_role:
        raise AuthConfigurationError(
            "Production requires APP_RUNTIME_DB_PASSWORD or APP_RUNTIME_DATABASE_URL "
            "to enforce non-superuser PostgreSQL RLS."
        )
    if not settings.cookie_secure:
        raise AuthConfigurationError(
            "Production requires COOKIE_SECURE=true for HttpOnly refresh token cookies."
        )
    if not settings.cors_origins_list or any(
        origin == "*" or origin.startswith("http://localhost")
        for origin in settings.cors_origins_list
    ):
        raise AuthConfigurationError(
            "Production requires explicit HTTPS CORS_ORIGINS without wildcards or localhost."
        )
    if not settings.allowed_target_hosts_set:
        raise AuthConfigurationError(
            "Production requires explicit ALLOWED_TARGET_HOSTS for target DB allowlisting."
        )


def _validate_jwt_settings(settings: Settings) -> tuple[str, str]:
    return validate_jwt_settings(settings)


def create_access_token(
    *,
    user_id: uuid.UUID,
    email: str,
    settings: Settings,
    session_family_id: uuid.UUID | None = None,
    jti: str | None = None,
) -> tuple[str, int]:
    """Issue a signed short-lived JWT access token with strict claims."""
    secret, algorithm = _validate_jwt_settings(settings)
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
    exp = now + expires_delta
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": jti or str(uuid.uuid4()),
    }
    if session_family_id is not None:
        payload["fid"] = str(session_family_id)

    token = jwt.encode(payload, secret, algorithm=algorithm)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Verify JWT signature, expiry, algorithm, issuer, and audience strictly."""
    if not token or not token.strip():
        raise TokenValidationError("Empty bearer token.")
    secret, algorithm = _validate_jwt_settings(settings)
    try:
        header = jwt.get_unverified_header(token)
        if str(header.get("alg", "")).upper() != algorithm:
            raise TokenValidationError("Token algorithm does not match server policy.")
        payload = jwt.decode(
            token,
            secret,
            algorithms=[algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["exp", "iat", "sub", "iss", "aud", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise ExpiredTokenError("Access token has expired.") from exc
    except InvalidTokenError as exc:
        raise TokenValidationError("Invalid access token.") from exc

    if payload.get("type") != "access":
        raise TokenValidationError("Unexpected token type.")
    try:
        uuid.UUID(str(payload["sub"]))
    except (ValueError, KeyError, TypeError) as exc:
        raise TokenValidationError("Invalid token subject claim.") from exc
    return payload


def generate_refresh_token() -> str:
    """Generate a 384-bit cryptographically random opaque refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw_token: str) -> str:
    """Compute SHA-256 digest of an opaque refresh token for database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


_SINGLE_QUOTED_RE = re.compile(r"'(?:''|[^'])*'")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_DSN_PW_RE = re.compile(r"(postgresql(?:\+\w+)?://[^:/\s]+:)[^@\s]+(@)")
_SECRET_KV_RE = re.compile(
    r"((?:password|refresh_token|access_token|secret|authorization|cookie)\s*[=:]\s*)([^\s,;'\"]+)",
    re.IGNORECASE,
)


def redact_sql_literals(sql: str) -> str:
    """Redact string literals from SQL snippets before writing diagnostic logs."""
    return _SINGLE_QUOTED_RE.sub("'***'", sql)


def redact_sensitive_text(text: str) -> str:
    """Redact bearer JWTs, credentials, and PostgreSQL passwords from log strings."""
    redacted = _BEARER_RE.sub(r"\1[REDACTED]", text)
    redacted = _DSN_PW_RE.sub(r"\1[REDACTED]\2", redacted)
    redacted = _SECRET_KV_RE.sub(r"\1[REDACTED]", redacted)
    return redacted
