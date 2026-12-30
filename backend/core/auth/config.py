"""Authentication and cryptographic configuration settings."""

from __future__ import annotations

from collections import Counter
import hmac
import math
import os
from pathlib import Path
import re
from typing import Optional
from pydantic import BaseModel, Field


def _load_dotenv(env_path: Path) -> None:
    """Load variables from a .env file into os.environ if not already set."""
    if not env_path.is_file():
        return
    with env_path.open("r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


_backend_dir = Path(__file__).resolve().parent.parent.parent
_load_dotenv(_backend_dir.parent / ".env")
_load_dotenv(_backend_dir / ".env")


# ---------------------------------------------------------------------------
# Environment & Secret Validation Constants
# ---------------------------------------------------------------------------

VALID_APP_ENVS = frozenset({"development", "test", "production"})
NON_PRODUCTION_APP_ENVS = frozenset({"development", "test"})

_DEV_FALLBACK_JWT_SECRET = "dev-insecure-jwt-secret-datalens-change-in-prod"
_DEV_FALLBACK_OTP_HMAC_SECRET = "dev-insecure-otp-hmac-secret-datalens-change-in-prod"

MIN_PRODUCTION_SECRET_LENGTH = 32
MIN_PRODUCTION_HEX_SECRET_LENGTH = 64
MIN_PRODUCTION_SECRET_UNIQUE_CHARS = 10
MIN_PRODUCTION_SECRET_ENTROPY_BITS = 128.0
_MAX_MONOTONIC_ASCII_RUN = 8

_KNOWN_INSECURE_SECRET_VALUES = frozenset({
    _DEV_FALLBACK_JWT_SECRET,
    _DEV_FALLBACK_OTP_HMAC_SECRET,
    "replace-with-cryptographically-random-secret",
    "replace-with-separate-cryptographically-random-secret",
    "secret",
    "changeme",
    "change-me",
    "change_me",
    "change-in-prod",
    "change_in_prod",
    "change-in-production",
    "replace-me",
    "replace_me",
    "your-secret-here",
    "your-secret-key",
    "your_secret_key",
    "default",
    "insecure",
    "password",
    "supersecret",
    "jwt-secret",
    "jwt_secret",
    "otp-secret",
    "otp_secret",
    "example",
    "placeholder",
    "test-secret",
    "dev-secret",
    "development-secret",
    "datalens-secret",
    "todo",
    "tbd",
    "none",
    "null",
})

# Multi-word / >=7-char unmistakable placeholder or non-production markers
# (negligible false-positive rate against CSPRNG base64url / hex secrets).
_PLACEHOLDER_SECRET_MARKERS = (
    "replace-with",
    "replace_with",
    "replace-me",
    "replace_me",
    "changeme",
    "change-me",
    "change_me",
    "change-in-prod",
    "change_in_prod",
    "dev-insecure",
    "dev_insecure",
    "placeholder",
    "your-secret",
    "your_secret",
    "your-jwt",
    "your_jwt",
    "your-otp",
    "your_otp",
    "example-secret",
    "example_secret",
    "default-secret",
    "default_secret",
    "insecure-secret",
    "insecure_secret",
    "dummy-secret",
    "dummy_secret",
    "sample-secret",
    "sample_secret",
    "test-secret",
    "test_secret",
    "dev-secret",
    "dev_secret",
    "supersecret",
    "super-secret",
    "super_secret",
    "secret-key",
    "secret_key",
    "my-secret",
    "my_secret",
    "password",
    "insert-secret",
    "insert_secret",
    "generate-secret",
    "generate_secret",
    "<replace",
    "<your",
)

_HEX_CHARS = frozenset("0123456789abcdefABCDEF")
_SEPARATOR_RE = re.compile(r"[\s._:/-]+")
_NORMALIZED_PLACEHOLDER_MARKERS = tuple(
    sorted({_SEPARATOR_RE.sub("-", marker.lower()) for marker in _PLACEHOLDER_SECRET_MARKERS})
)


class AuthConfigurationError(RuntimeError):
    """Raised when APP_ENV or production authentication secrets are missing or insecure.

    Error messages identify offending variable names and policy reasons, never secret values.
    """


def _is_explicit_non_production_env(raw_app_env: Optional[str]) -> bool:
    """Return True only when APP_ENV is explicitly 'development' or 'test'."""
    if raw_app_env is None:
        return False
    return raw_app_env.strip().lower() in NON_PRODUCTION_APP_ENVS


def validate_app_env(raw_app_env: Optional[str]) -> str:
    """Validate APP_ENV explicitly; fail closed on missing, empty, or unrecognized values."""
    if raw_app_env is None:
        raise AuthConfigurationError(
            "Startup aborted: APP_ENV is not set. "
            "Explicitly set APP_ENV to 'production', 'development', or 'test'."
        )
    normalized = raw_app_env.strip().lower()
    if not normalized:
        raise AuthConfigurationError(
            "Startup aborted: APP_ENV is empty. "
            "Explicitly set APP_ENV to 'production', 'development', or 'test'."
        )
    if normalized not in VALID_APP_ENVS:
        raise AuthConfigurationError(
            "Startup aborted: APP_ENV has an unsupported value. "
            "Allowed values are 'production', 'development', or 'test'."
        )
    return normalized


def _shannon_entropy_bits(value: str) -> float:
    """Estimate total Shannon entropy (bits) across characters of value."""
    length = len(value)
    if length == 0:
        return 0.0
    counts = Counter(value)
    bits_per_char = -sum((count / length) * math.log2(count / length) for count in counts.values())
    return bits_per_char * length


def _has_long_sequential_run(value: str, threshold: int = _MAX_MONOTONIC_ASCII_RUN) -> bool:
    """Detect predictable ascending or descending ASCII runs (e.g., '0123456789', 'abcdefgh')."""
    if len(value) < threshold:
        return False
    asc_run = 1
    desc_run = 1
    for prev, curr in zip(value, value[1:]):
        diff = ord(curr) - ord(prev)
        asc_run = asc_run + 1 if diff == 1 else 1
        desc_run = desc_run + 1 if diff == -1 else 1
        if asc_run >= threshold or desc_run >= threshold:
            return True
    return False


def _validate_single_production_secret(var_name: str, value: Optional[str]) -> Optional[str]:
    """Return a non-leaking error reason if value is invalid for production, else None."""
    if value is None:
        return (
            f"{var_name} is missing. Set a cryptographically random secret "
            f"(e.g. `python -c \"import secrets; print(secrets.token_urlsafe(32))\"`)."
        )
    if not value.strip():
        return (
            f"{var_name} is empty. Set a cryptographically random secret "
            f"(at least {MIN_PRODUCTION_SECRET_LENGTH} characters)."
        )
    if value != value.strip():
        return (
            f"{var_name} contains leading or trailing whitespace. "
            "Remove surrounding whitespace and provide a clean cryptographically random secret."
        )

    lowered = value.lower()
    normalized_placeholder = _SEPARATOR_RE.sub("-", lowered)
    if lowered in _KNOWN_INSECURE_SECRET_VALUES or normalized_placeholder in _KNOWN_INSECURE_SECRET_VALUES:
        return (
            f"{var_name} uses a known insecure default or template placeholder. "
            "Generate a unique cryptographically random secret."
        )
    if any(marker in lowered for marker in _PLACEHOLDER_SECRET_MARKERS) or any(
        marker in normalized_placeholder for marker in _NORMALIZED_PLACEHOLDER_MARKERS
    ):
        return (
            f"{var_name} matches a placeholder or non-production secret pattern. "
            "Generate a unique cryptographically random secret."
        )
    if len(value) < MIN_PRODUCTION_SECRET_LENGTH:
        return (
            f"{var_name} is insufficiently strong (must be at least "
            f"{MIN_PRODUCTION_SECRET_LENGTH} characters / 256 bits of entropy)."
        )
    hex_candidate = value.replace("-", "")
    if hex_candidate and all(ch in _HEX_CHARS for ch in hex_candidate) and len(hex_candidate) < MIN_PRODUCTION_HEX_SECRET_LENGTH:
        return (
            f"{var_name} is insufficiently strong (hexadecimal/UUID secrets must be at least "
            f"{MIN_PRODUCTION_HEX_SECRET_LENGTH} hex characters / 256 bits)."
        )
    if value in (value + value)[1:-1]:
        return (
            f"{var_name} is insufficiently strong (repeating pattern detected). "
            "Generate a cryptographically random secret."
        )
    if len(set(value)) < MIN_PRODUCTION_SECRET_UNIQUE_CHARS:
        return (
            f"{var_name} is insufficiently strong (insufficient character diversity). "
            "Generate a cryptographically random secret."
        )
    if _has_long_sequential_run(value):
        return (
            f"{var_name} is insufficiently strong (predictable sequential characters detected). "
            "Generate a cryptographically random secret."
        )
    if _shannon_entropy_bits(value) < MIN_PRODUCTION_SECRET_ENTROPY_BITS:
        return (
            f"{var_name} is insufficiently strong (insufficient entropy). "
            "Generate a cryptographically random secret."
        )
    return None


def validate_production_secret(var_name: str, value: Optional[str]) -> None:
    """Validate a single production secret, raising AuthConfigurationError without leaking its value."""
    error = _validate_single_production_secret(var_name, value)
    if error is not None:
        raise AuthConfigurationError(f"Startup aborted: {error}")


def validate_auth_configuration(
    *,
    app_env: Optional[str],
    jwt_secret_key: Optional[str],
    otp_hmac_secret: Optional[str],
) -> str:
    """Validate APP_ENV and (when production) enforce independent, strong JWT and OTP secrets."""
    resolved_env = validate_app_env(app_env)
    if resolved_env != "production":
        return resolved_env

    errors: list[str] = []
    jwt_err = _validate_single_production_secret("JWT_SECRET_KEY", jwt_secret_key)
    if jwt_err is not None:
        errors.append(jwt_err)

    otp_err = _validate_single_production_secret("OTP_HMAC_SECRET", otp_hmac_secret)
    if otp_err is not None:
        errors.append(otp_err)

    if (
        jwt_err is None
        and otp_err is None
        and jwt_secret_key is not None
        and otp_hmac_secret is not None
        and (
            hmac.compare_digest(jwt_secret_key.encode("utf-8"), otp_hmac_secret.encode("utf-8"))
            or hmac.compare_digest(
                jwt_secret_key.lower().encode("utf-8"),
                otp_hmac_secret.lower().encode("utf-8"),
            )
        )
    ):
        errors.append(
            "JWT_SECRET_KEY and OTP_HMAC_SECRET must be distinct, independent secrets in production."
        )

    if errors:
        bullet_list = "\n- ".join(errors)
        raise AuthConfigurationError(
            f"Startup aborted due to invalid production authentication configuration:\n- {bullet_list}"
        )

    return resolved_env


def _default_jwt_secret() -> str:
    """Resolve JWT_SECRET_KEY: allow hardcoded dev fallback ONLY in explicit development/test."""
    raw = os.getenv("JWT_SECRET_KEY")
    if raw is not None:
        return raw
    if _is_explicit_non_production_env(os.getenv("APP_ENV")):
        return _DEV_FALLBACK_JWT_SECRET
    return ""


def _default_otp_hmac_secret() -> str:
    """Resolve OTP_HMAC_SECRET: allow hardcoded dev fallback ONLY in explicit development/test."""
    raw = os.getenv("OTP_HMAC_SECRET")
    if raw is not None:
        return raw
    if _is_explicit_non_production_env(os.getenv("APP_ENV")):
        return _DEV_FALLBACK_OTP_HMAC_SECRET
    return ""


def _resolve_cookie_secure() -> bool:
    """Resolve COOKIE_SECURE fail-closed; empty string falls back to environment default."""
    raw = os.getenv("COOKIE_SECURE")
    if raw is None or not raw.strip():
        return not _is_explicit_non_production_env(os.getenv("APP_ENV"))
    return raw.strip().lower() in ("true", "1", "yes")


def _resolve_cookie_samesite() -> str:
    """Resolve COOKIE_SAMESITE fail-closed; empty string falls back to environment default."""
    raw = os.getenv("COOKIE_SAMESITE")
    if raw is None or not raw.strip():
        return "lax" if _is_explicit_non_production_env(os.getenv("APP_ENV")) else "none"
    return raw.strip().lower()


class AuthSettings(BaseModel):
    """Settings governing JWT tokens, refresh sessions, OTP challenges, and cookies."""

    # --- JWT Access Tokens ---
    jwt_secret_key: str = Field(default_factory=_default_jwt_secret, repr=False, exclude=True)
    jwt_algorithm: str = Field(default="HS256")
    jwt_issuer: str = Field(default_factory=lambda: os.getenv("JWT_ISSUER", "datalens-api"))
    jwt_audience: str = Field(default_factory=lambda: os.getenv("JWT_AUDIENCE", "datalens-app"))
    access_token_ttl_seconds: int = Field(default_factory=lambda: int(os.getenv("ACCESS_TOKEN_TTL_SECONDS", "900")))  # 15 minutes
    refresh_token_ttl_seconds: int = Field(default_factory=lambda: int(os.getenv("REFRESH_TOKEN_TTL_SECONDS", "604800")))  # 7 days

    # --- OTP Challenges ---
    otp_hmac_secret: str = Field(default_factory=_default_otp_hmac_secret, repr=False, exclude=True)
    otp_expiry_seconds: int = Field(default_factory=lambda: int(os.getenv("OTP_EXPIRY_SECONDS", "600")))  # 10 minutes
    otp_max_attempts: int = Field(default_factory=lambda: int(os.getenv("OTP_MAX_ATTEMPTS", "3")))  # Maximum 3 failed attempts
    otp_resend_cooldown_seconds: int = Field(default_factory=lambda: int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "60")))  # 60s cooldown

    # --- Cookies & Browser Security ---
    refresh_cookie_name: str = Field(default="datalens_refresh_token")
    cookie_secure: bool = Field(default_factory=_resolve_cookie_secure)
    cookie_samesite: str = Field(default_factory=_resolve_cookie_samesite)
    frontend_origin: str = Field(default_factory=lambda: os.getenv("FRONTEND_ORIGIN", "http://localhost:5173"))

    # --- Google Sign-In ---
    google_client_id: str = Field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))

    def model_post_init(self, __context: object) -> None:
        raw_app_env = os.getenv("APP_ENV")
        if raw_app_env is None:
            # Stay import-safe when APP_ENV and secrets are all unset (e.g. isolated
            # loader tests), while still failing closed if weak/placeholder/duplicate
            # secrets were explicitly supplied via env or constructor arguments.
            env_jwt = os.getenv("JWT_SECRET_KEY")
            env_otp = os.getenv("OTP_HMAC_SECRET")
            has_jwt = env_jwt is not None or bool(self.jwt_secret_key)
            has_otp = env_otp is not None or bool(self.otp_hmac_secret)
            if has_jwt or has_otp:
                errors: list[str] = []
                if has_jwt:
                    err = _validate_single_production_secret("JWT_SECRET_KEY", self.jwt_secret_key)
                    if err is not None:
                        errors.append(err)
                if has_otp:
                    err = _validate_single_production_secret("OTP_HMAC_SECRET", self.otp_hmac_secret)
                    if err is not None:
                        errors.append(err)
                if (
                    not errors
                    and has_jwt
                    and has_otp
                    and (
                        hmac.compare_digest(self.jwt_secret_key.encode("utf-8"), self.otp_hmac_secret.encode("utf-8"))
                        or hmac.compare_digest(
                            self.jwt_secret_key.lower().encode("utf-8"),
                            self.otp_hmac_secret.lower().encode("utf-8"),
                        )
                    )
                ):
                    errors.append(
                        "JWT_SECRET_KEY and OTP_HMAC_SECRET must be distinct, independent secrets in production."
                    )
                if errors:
                    bullet_list = "\n- ".join(errors)
                    raise AuthConfigurationError(
                        f"Startup aborted due to invalid authentication secret configuration:\n- {bullet_list}"
                    )
            return
        resolved_env = validate_app_env(raw_app_env)
        if resolved_env == "production":
            jwt_val: Optional[str] = self.jwt_secret_key
            if jwt_val == "" and os.getenv("JWT_SECRET_KEY") is None:
                jwt_val = None
            otp_val: Optional[str] = self.otp_hmac_secret
            if otp_val == "" and os.getenv("OTP_HMAC_SECRET") is None:
                otp_val = None
            validate_auth_configuration(
                app_env=resolved_env,
                jwt_secret_key=jwt_val,
                otp_hmac_secret=otp_val,
            )

    @property
    def is_google_enabled(self) -> bool:
        return bool(self.google_client_id.strip())


auth_settings = AuthSettings()
