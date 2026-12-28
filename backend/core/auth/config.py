"""Authentication and cryptographic configuration settings."""

from __future__ import annotations

import os
from pathlib import Path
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


class AuthSettings(BaseModel):
    """Settings governing JWT tokens, refresh sessions, OTP challenges, and cookies."""

    # --- JWT Access Tokens ---
    jwt_secret_key: str = Field(default_factory=lambda: os.getenv("JWT_SECRET_KEY", "dev-insecure-jwt-secret-datalens-change-in-prod"))
    jwt_algorithm: str = Field(default="HS256")
    jwt_issuer: str = Field(default_factory=lambda: os.getenv("JWT_ISSUER", "datalens-api"))
    jwt_audience: str = Field(default_factory=lambda: os.getenv("JWT_AUDIENCE", "datalens-app"))
    access_token_ttl_seconds: int = Field(default_factory=lambda: int(os.getenv("ACCESS_TOKEN_TTL_SECONDS", "900")))  # 15 minutes
    refresh_token_ttl_seconds: int = Field(default_factory=lambda: int(os.getenv("REFRESH_TOKEN_TTL_SECONDS", "604800")))  # 7 days

    # --- OTP Challenges ---
    otp_hmac_secret: str = Field(default_factory=lambda: os.getenv("OTP_HMAC_SECRET", "dev-insecure-otp-hmac-secret-datalens-change-in-prod"))
    otp_expiry_seconds: int = Field(default_factory=lambda: int(os.getenv("OTP_EXPIRY_SECONDS", "600")))  # 10 minutes
    otp_max_attempts: int = Field(default_factory=lambda: int(os.getenv("OTP_MAX_ATTEMPTS", "3")))  # Maximum 3 failed attempts
    otp_resend_cooldown_seconds: int = Field(default_factory=lambda: int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "60")))  # 60s cooldown

    # --- Cookies & Browser Security ---
    refresh_cookie_name: str = Field(default="datalens_refresh_token")
    cookie_secure: bool = Field(
        default_factory=lambda: os.getenv(
            "COOKIE_SECURE",
            "true" if os.getenv("APP_ENV") == "production" else "false",
        ).lower() in ("true", "1", "yes")
    )
    cookie_samesite: str = Field(
        default_factory=lambda: os.getenv(
            "COOKIE_SAMESITE",
            "none" if os.getenv("APP_ENV") == "production" else "lax",
        ).lower()
    )
    frontend_origin: str = Field(default_factory=lambda: os.getenv("FRONTEND_ORIGIN", "http://localhost:5173"))

    # --- Google Sign-In ---
    google_client_id: str = Field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))

    @property
    def is_google_enabled(self) -> bool:
        return bool(self.google_client_id.strip())


auth_settings = AuthSettings()
