"""Configuration for DataLens transactional email delivery."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional
from pydantic import BaseModel, Field, model_validator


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

_PLACEHOLDER_SMTP_HOSTS = frozenset({
    "smtp.example.com",
    "smtp.your-provider.com",
    "smtp.yourprovider.com",
    "smtp.yourdomain.com",
    "your_smtp_host",
})


class EmailSettings(BaseModel):
    """SMTP and transactional email settings loaded from environment."""

    smtp_host: Optional[str] = Field(default=None)
    smtp_port: int = Field(default=587)
    smtp_username: Optional[str] = Field(default=None)
    smtp_password: Optional[str] = Field(default=None)
    smtp_from_email: str = Field(default="noreply@datalens.app")
    smtp_from_name: str = Field(default="DataLens Analytics")
    smtp_use_tls: bool = Field(default=False)  # Implicit TLS (port 465)
    smtp_starttls: bool = Field(default=True)  # STARTTLS (port 587)
    smtp_timeout_seconds: int = Field(default=10)
    email_provider: str = Field(default="smtp")  # 'smtp' | 'apps_script' | 'fake'
    mailer_url: Optional[str] = Field(default=None)
    mailer_token: Optional[str] = Field(default=None, repr=False)

    @model_validator(mode="after")
    def validate_tls_configuration(self) -> EmailSettings:
        if self.smtp_use_tls and self.smtp_starttls:
            raise ValueError(
                "SMTP_USE_TLS (implicit TLS) and SMTP_STARTTLS (opportunistic TLS) cannot both be True."
            )
        return self

    @property
    def is_configured(self) -> bool:
        """Return True if SMTP host and port are configured with a non-placeholder host."""
        if self.email_provider.lower() == "fake":
            return (os.getenv("APP_ENV") or "").strip().lower() in ("development", "test")
        host_clean = (self.smtp_host or "").strip().lower()
        if not host_clean or host_clean in _PLACEHOLDER_SMTP_HOSTS:
            return False
        return self.smtp_port > 0


def get_email_settings() -> EmailSettings:
    """Load email settings from current process environment."""
    provider = os.getenv("EMAIL_PROVIDER", "smtp").lower()
    host = os.getenv("SMTP_HOST")
    port_raw = os.getenv("SMTP_PORT", "587")
    try:
        port = int(port_raw)
    except ValueError:
        port = 587

    use_tls = os.getenv("SMTP_USE_TLS", "false").lower() in ("true", "1", "yes")
    starttls_default = "false" if use_tls else ("true" if port == 587 else "false")
    starttls_raw = os.getenv("SMTP_STARTTLS") or os.getenv("SMTP_USE_STARTTLS") or starttls_default
    starttls = starttls_raw.lower() in ("true", "1", "yes")
    timeout_raw = os.getenv("SMTP_TIMEOUT_SECONDS", "10")
    try:
        timeout = int(timeout_raw)
    except ValueError:
        timeout = 10

    return EmailSettings(
        smtp_host=host if host else None,
        smtp_port=port,
        smtp_username=os.getenv("SMTP_USERNAME"),
        smtp_password=os.getenv("SMTP_PASSWORD"),
        smtp_from_email=os.getenv("SMTP_FROM_EMAIL", "noreply@datalens.app"),
        smtp_from_name=os.getenv("SMTP_FROM_NAME", "DataLens Analytics"),
        smtp_use_tls=use_tls,
        smtp_starttls=starttls,
        smtp_timeout_seconds=timeout,
        email_provider=provider,
        mailer_url=(os.getenv("DATALENS_MAILER_URL") or "").strip() or None,
        mailer_token=(os.getenv("DATALENS_MAILER_TOKEN") or "").strip() or None,
    )
