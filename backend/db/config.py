"""Database configuration and URL normalization."""

import logging
import os
from pathlib import Path
import re
import ssl
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

logger = logging.getLogger(__name__)

_SUPABASE_HOST_SUFFIXES = (".supabase.co", ".supabase.com")
_VALID_SSLMODES = frozenset({"disable", "allow", "prefer", "require", "verify-ca", "verify-full"})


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
_load_dotenv(_backend_dir.parent / ".env")
_load_dotenv(_backend_dir / ".env")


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


def extract_asyncpg_connect_args(url: Optional[str]) -> Tuple[Optional[str], Dict[str, Any]]:
    """Strip libpq-only SSL query params (sslmode/sslrootcert) for asyncpg and build connect_args.

    asyncpg rejects `?sslmode=...` as an unexpected keyword argument. Translating
    it into `connect_args["ssl"]` enables standard Supabase/PostgreSQL URLs while
    enforcing encrypted TLS connections for remote Supabase endpoints.
    """
    if not url:
        return url, {}

    parsed = urlparse(url)
    if not parsed.scheme.startswith("postgresql+asyncpg"):
        return url, {}

    connect_args: Dict[str, Any] = {}
    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    kept_pairs = []
    sslmode: Optional[str] = None
    sslrootcert: Optional[str] = None
    has_explicit_ssl = False

    for k, v in query_pairs:
        kl = k.lower()
        if kl == "sslmode":
            sslmode = v.strip().lower()
        elif kl == "sslrootcert":
            sslrootcert = v.strip()
        elif kl in ("pgbouncer", "channel_binding"):
            # libpq / Prisma / Supabase dashboard query hints unsupported as asyncpg kwargs
            if kl == "pgbouncer" and v.strip().lower() in ("1", "true", "yes"):
                logger.warning(
                    "Stripped unsupported asyncpg query param 'pgbouncer=true'. "
                    "Ensure DATABASE_URL targets Supabase Shared Session Pooler (port 5432), not Transaction Pooler (port 6543)."
                )
        else:
            if kl == "ssl":
                has_explicit_ssl = True
            kept_pairs.append((k, v))

    hostname = (parsed.hostname or "").lower()
    is_supabase = hostname.endswith(_SUPABASE_HOST_SUFFIXES)

    if is_supabase and parsed.port == 6543:
        logger.warning(
            "Supabase Transaction Pooler (port 6543) detected for host '%s'. "
            "DataLens uses PostgreSQL session-level advisory locks (LockNamespace.RECONCILER_CLAIM=5001); "
            "use the Supabase Shared Session Pooler (port 5432) instead.",
            hostname,
        )

    if sslmode is not None:
        if sslmode not in _VALID_SSLMODES:
            raise ValueError(f"Unsupported PostgreSQL sslmode '{sslmode}'.")
        if sslmode == "disable":
            connect_args["ssl"] = False
        elif sslmode in ("allow", "prefer"):
            connect_args["ssl"] = "prefer"
        elif sslmode == "require":
            # Encrypted TLS without rejecting Supabase pooler CA chains when no custom CA bundle is supplied
            ctx = ssl.create_default_context(cafile=sslrootcert or None)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            connect_args["ssl"] = ctx
        elif sslmode == "verify-ca":
            ctx = ssl.create_default_context(cafile=sslrootcert or None)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_REQUIRED
            connect_args["ssl"] = ctx
        elif sslmode == "verify-full":
            ctx = ssl.create_default_context(cafile=sslrootcert or None)
            ctx.check_hostname = True
            ctx.verify_mode = ssl.CERT_REQUIRED
            connect_args["ssl"] = ctx
    elif is_supabase and not has_explicit_ssl:
        # Enforce TLS encryption by default for Supabase connections even if query string omitted ssl/sslmode
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        connect_args["ssl"] = ctx

    cleaned_query = urlencode(kept_pairs)
    cleaned_url = urlunparse(parsed._replace(query=cleaned_query))
    return cleaned_url, connect_args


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
        self.engine_url, self.connect_args = extract_asyncpg_connect_args(self.async_url)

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
