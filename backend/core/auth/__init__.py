"""Core authentication package."""

from core.auth.config import AuthSettings, auth_settings
from core.auth.security import (
    AuthSecurityError,
    ExpiredTokenError,
    InvalidTokenError,
    compute_otp_hash,
    create_access_token,
    decode_access_token,
    generate_otp_code,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    verify_otp_code,
    verify_password,
)

__all__ = [
    "AuthSecurityError",
    "AuthSettings",
    "ExpiredTokenError",
    "InvalidTokenError",
    "auth_settings",
    "compute_otp_hash",
    "create_access_token",
    "decode_access_token",
    "generate_otp_code",
    "generate_refresh_token",
    "hash_password",
    "hash_refresh_token",
    "needs_rehash",
    "verify_otp_code",
    "verify_password",
]
