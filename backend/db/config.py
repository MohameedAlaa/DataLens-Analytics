"""Database configuration and URL normalization."""

import os
from pathlib import Path
import re
from typing import Optional
from urllib.parse import urlparse, urlunparse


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


_backend_dir = Path(__file__).resolve().parent.parent
_load_dotenv(_backend_dir / ".env")
_load_dotenv(_backend_dir.parent / ".env")


def normalize_database_url(url: Optional[str]) -> Optional[str]:
    """Normalize raw database URLs to asynchronous SQLAlchemy driver format.

    - postgresql:// -> postgresql+asyncpg://
    - postgres:// -> postgresql+asyncpg://
    - sqlite:/// -> sqlite+aiosqlite:///
    """
    if not url:
        return None

    trimmed = url.strip()
    if not trimmed:
        return None

    if trimmed.startswith("postgres://"):
        return "postgresql+asyncpg://" + trimmed[len("postgres://"):]

    if trimmed.startswith("postgresql://"):
        return "postgresql+asyncpg://" + trimmed[len("postgresql://"):]

    if trimmed.startswith("sqlite:///") and not trimmed.startswith("sqlite+aiosqlite:///"):
        return "sqlite+aiosqlite:///" + trimmed[len("sqlite:///"):]

    return trimmed


def mask_database_url(url: Optional[str]) -> str:
    """Mask credentials in a database URL for safe logging and error reporting."""
    if not url:
        return "(none)"

    # Regex matching :password@ in connection URLs
    return re.sub(r":([^:@/]+)@", ":***@", url)


class DatabaseSettings:
    """Settings bag for asynchronous database access."""

    def __init__(
        self,
        database_url: Optional[str] = None,
        pool_size: Optional[int] = None,
        max_overflow: Optional[int] = None,
        pool_timeout: Optional[int] = None,
        pool_recycle: Optional[int] = None,
        pool_pre_ping: Optional[bool] = None,
    ):
        raw_url = database_url if database_url is not None else os.getenv("DATABASE_URL")
        self.raw_url: Optional[str] = raw_url.strip() if raw_url and raw_url.strip() else None
        self.async_url: Optional[str] = normalize_database_url(self.raw_url)

        self.pool_size: int = pool_size if pool_size is not None else int(os.getenv("DB_POOL_SIZE", "5"))
        self.max_overflow: int = max_overflow if max_overflow is not None else int(os.getenv("DB_MAX_OVERFLOW", "10"))
        self.pool_timeout: int = pool_timeout if pool_timeout is not None else int(os.getenv("DB_POOL_TIMEOUT", "30"))
        self.pool_recycle: int = pool_recycle if pool_recycle is not None else int(os.getenv("DB_POOL_RECYCLE", "1800"))
        self.pool_pre_ping: bool = pool_pre_ping if pool_pre_ping is not None else (
            os.getenv("DB_POOL_PRE_PING", "true").lower() in ("true", "1", "yes")
        )

    @property
    def is_configured(self) -> bool:
        """Indicates whether an explicit DATABASE_URL is configured."""
        return bool(self.async_url)

    @property
    def safe_url(self) -> str:
        """Returns the connection URL with sensitive credentials masked."""
        return mask_database_url(self.async_url)

    def __repr__(self) -> str:
        return (
            f"<DatabaseSettings configured={self.is_configured} "
            f"url='{self.safe_url}' pool_size={self.pool_size}>"
        )


db_settings = DatabaseSettings()
