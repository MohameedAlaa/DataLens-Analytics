"""Cryptographic operations: Argon2id password hashing, HMAC OTP verification, and JWTs."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Union

import argon2
from argon2 import PasswordHasher
import jwt

from core.auth.config import (
    AuthConfigurationError,
    auth_settings,
    validate_app_env,
    validate_auth_configuration,
)

# ---------------------------------------------------------------------------
# Argon2id Password Hasher (OWASP recommended parameters)
# ---------------------------------------------------------------------------
_hasher = PasswordHasher(
    time_cost=2,
    memory_cost=65536,  # 64 MiB
    parallelism=1,
    hash_len=32,
    type=argon2.Type.ID,
)


class AuthSecurityError(Exception):
    """Base exception for authentication security failures."""
    pass


class InvalidTokenError(AuthSecurityError):
    """Raised when an access or refresh token is invalid, expired, or malformed."""
    pass


class ExpiredTokenError(InvalidTokenError):
    """Raised specifically when a JWT access token has expired."""
    pass


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    if not plain_password or not isinstance(plain_password, str):
        raise ValueError("Password must be a non-empty string.")
    return _hasher.hash(plain_password)


def verify_password(plain_password: str, hashed_password: Optional[str]) -> bool:
    """Verify a plaintext password against an Argon2id hash in constant time."""
    if not hashed_password or not plain_password:
        return False
    try:
        return _hasher.verify(hashed_password, plain_password)
    except (argon2.exceptions.VerifyMismatchError, argon2.exceptions.VerificationError, argon2.exceptions.InvalidHashError):
        return False


def needs_rehash(hashed_password: str) -> bool:
    """Check if the password hash should be upgraded to newer Argon2 parameters."""
    try:
        return _hasher.check_needs_rehash(hashed_password)
    except Exception:
        return True


# ---------------------------------------------------------------------------
# One-Time Passcode (OTP) Generation and HMAC-SHA-256 Digest
# ---------------------------------------------------------------------------

def generate_otp_code() -> str:
    """Generate a cryptographically secure 6-digit numeric OTP."""
    code_int = secrets.randbelow(1_000_000)
    return f"{code_int:06d}"


def _ensure_runtime_secret_configured(var_name: str, secret_value: str) -> str:
    """Fail closed if called outside explicit dev/test with missing/weak secrets or invalid APP_ENV."""
    if not secret_value or not secret_value.strip():
        raise AuthConfigurationError(
            f"{var_name} is not configured. Refusing cryptographic operation without a secret."
        )
    resolved_env = validate_app_env(os.getenv("APP_ENV"))
    if resolved_env == "production":
        validate_auth_configuration(
            app_env=resolved_env,
            jwt_secret_key=auth_settings.jwt_secret_key,
            otp_hmac_secret=auth_settings.otp_hmac_secret,
        )
    return secret_value


def compute_otp_hash(
    challenge_id: Union[str, uuid.UUID],
    purpose: str,
    email: str,
    code: str,
    secret_key: Optional[str] = None,
) -> str:
    """Compute HMAC-SHA-256 digest bound to challenge ID, purpose, email, and code.

    Prevents offline rainbow table / brute-force attacks against the 6-digit space
    if database records are exposed.
    """
    if secret_key is not None:
        if not secret_key or not secret_key.strip():
            raise AuthConfigurationError(
                "OTP_HMAC_SECRET is not configured. Refusing to compute OTP digest without a secret."
            )
        resolved_secret = secret_key
    else:
        resolved_secret = _ensure_runtime_secret_configured(
            "OTP_HMAC_SECRET", auth_settings.otp_hmac_secret
        )
    secret = resolved_secret.encode("utf-8")
    normalized_message = (
        f"{str(challenge_id)}:"
        f"{purpose.strip().lower()}:"
        f"{email.strip().lower()}:"
        f"{code.strip()}"
    ).encode("utf-8")
    return hmac.new(secret, normalized_message, hashlib.sha256).hexdigest()


def verify_otp_code(
    challenge_id: Union[str, uuid.UUID],
    purpose: str,
    email: str,
    code: str,
    stored_hash: str,
    secret_key: Optional[str] = None,
) -> bool:
    """Constant-time verification of an entered OTP against stored HMAC-SHA-256 digest."""
    if not stored_hash or not code:
        return False
    computed = compute_otp_hash(challenge_id, purpose, email, code, secret_key=secret_key)
    return hmac.compare_digest(computed, stored_hash)


# ---------------------------------------------------------------------------
# Refresh Token Generation and Hashing
# ---------------------------------------------------------------------------

def generate_refresh_token() -> str:
    """Generate a high-entropy opaque random refresh token (256-bit entropy)."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(raw_token: str) -> str:
    """Compute SHA-256 digest of an opaque refresh token for server-side session tracking."""
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# JWT Access Tokens
# ---------------------------------------------------------------------------

def create_access_token(
    user_id: Union[str, uuid.UUID],
    email: str,
    role: str = "user",
    expires_delta: Optional[timedelta] = None,
) -> str:
    """Issue a signed JWT access token with restricted algorithm and standard claims."""
    signing_key = _ensure_runtime_secret_configured(
        "JWT_SECRET_KEY", auth_settings.jwt_secret_key
    )

    now = datetime.now(timezone.utc)
    delta = expires_delta or timedelta(seconds=auth_settings.access_token_ttl_seconds)
    exp = now + delta

    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "email": email.strip().lower(),
        "role": role,
        "iss": auth_settings.jwt_issuer,
        "aud": auth_settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }

    return jwt.encode(
        payload,
        signing_key,
        algorithm=auth_settings.jwt_algorithm,
    )


def decode_access_token(token: str) -> Dict[str, Any]:
    """Verify and decode a JWT access token.

    Validates signature, allowed algorithm, expiry, issuer, and audience.
    """
    signing_key = _ensure_runtime_secret_configured(
        "JWT_SECRET_KEY", auth_settings.jwt_secret_key
    )

    try:
        payload = jwt.decode(
            token,
            signing_key,
            algorithms=[auth_settings.jwt_algorithm],
            issuer=auth_settings.jwt_issuer,
            audience=auth_settings.jwt_audience,
            options={"require": ["sub", "email", "exp", "iss", "aud"]},
        )
        return payload
    except jwt.ExpiredSignatureError as exc:
        raise ExpiredTokenError("Access token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise InvalidTokenError(f"Invalid access token: {str(exc)}") from exc
