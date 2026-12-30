"""Alembic asynchronous migration environment."""

import asyncio
from dataclasses import dataclass
from logging.config import fileConfig
import os
import sys
from pathlib import Path
from typing import Any, Dict, Mapping, Optional
from urllib.parse import urlsplit

# Capture process-provided DATABASE_URL BEFORE importing db.config (which loads .env files).
_INITIAL_ENV_DATABASE_URL: Optional[str] = os.environ.get("DATABASE_URL")

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

# Ensure backend root is on sys.path
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from db.base import Base
import db.models  # Ensures all 9 models are loaded and registered with Base.metadata
from db.config import normalize_database_url

PROTECTED_DATABASES: frozenset[str] = frozenset({
    "datalens_dev",
    "datalens",
    "postgres",
    "template0",
    "template1",
})
AMBIGUOUS_PG_QUERY_KEYS: frozenset[str] = frozenset({
    "dbname",
    "database",
    "service",
    "target_db",
})


class AlembicTargetSafetyError(RuntimeError):
    """Raised when Alembic migration target validation fails closed."""


@dataclass(frozen=True)
class ResolvedTarget:
    """Validated Alembic target resolution without exposed secrets."""

    url: str
    source: str
    dialect: str
    database: str
    safe_url: str


def sanitize_database_url(url: Optional[str]) -> str:
    """Redact credentials, usernames, query tokens, and fragments from a database URL."""
    if not url or not str(url).strip():
        return "(none)"

    raw = str(url).strip()
    try:
        parsed = make_url(raw)
        driver = parsed.drivername or "db"
        if driver == "sqlite" or driver.startswith("sqlite+"):
            db_part = parsed.database or ":memory:"
            return f"{driver}:///{db_part}"
        host = parsed.host or "unknown-host"
        port_part = f":{parsed.port}" if parsed.port else ""
        db_part = f"/{parsed.database}" if parsed.database else ""
        return f"{driver}://***@{host}{port_part}{db_part}"
    except Exception:
        try:
            split = urlsplit(raw)
            if split.scheme and split.hostname:
                port_part = f":{split.port}" if split.port else ""
                path_part = split.path if split.path else ""
                return f"{split.scheme}://***@{split.hostname}{port_part}{path_part}"
        except Exception:
            pass
        return "<redacted-invalid-url>"


def _is_truthy(value: Optional[str]) -> bool:
    return bool(value and value.strip().lower() in ("1", "true", "yes"))


def _get_protected_databases(env_vars: Mapping[str, str]) -> set[str]:
    protected = {name.lower() for name in PROTECTED_DATABASES}
    extra = env_vars.get("ALEMBIC_PROTECTED_DATABASES", "")
    for item in extra.split(","):
        cleaned = item.strip().lower()
        if cleaned:
            protected.add(cleaned)
    return protected


def _is_hosted_supabase_postgres(db_name: str, safe_url: str) -> bool:
    """Return True only when targeting Supabase's mandatory remote 'postgres' database."""
    if db_name.lower() != "postgres":
        return False
    try:
        host = (urlsplit(safe_url).hostname or "").strip().lower()
    except Exception:
        return False
    return host.endswith((".supabase.co", ".supabase.com"))


def _assert_protected_database_allowed(
    db_name: str,
    safe_url: str,
    env_vars: Mapping[str, str],
    x_args: Mapping[str, str],
) -> None:
    protected = _get_protected_databases(env_vars)
    if db_name.lower() not in protected:
        return

    app_env = env_vars.get("APP_ENV", "").strip().lower()
    hosted_supabase_pg = _is_hosted_supabase_postgres(db_name, safe_url)
    if app_env == "production" and not hosted_supabase_pg:
        raise AlembicTargetSafetyError(
            f"Refusing Alembic migration against protected database '{db_name}' ({safe_url}) in APP_ENV=production."
        )

    allow_x = _is_truthy(x_args.get("allow_protected_db"))
    allow_env = _is_truthy(env_vars.get("ALEMBIC_ALLOW_PROTECTED_DB"))
    if not (allow_x or allow_env):
        raise AlembicTargetSafetyError(
            f"Refusing Alembic migration against protected database '{db_name}' ({safe_url}). "
            "Protected databases require both explicit allow (-x allow_protected_db=1 or "
            "ALEMBIC_ALLOW_PROTECTED_DB=true) and exact target confirmation "
            "(-x confirm_db=<name> or ALEMBIC_CONFIRM_TARGET_DB=<name>)."
        )

    confirm_db = (x_args.get("confirm_db") or env_vars.get("ALEMBIC_CONFIRM_TARGET_DB") or "").strip()
    if confirm_db != db_name:
        raise AlembicTargetSafetyError(
            f"Refusing Alembic migration against protected database '{db_name}' ({safe_url}): "
            "confirmation target does not match resolved database name."
        )

    allowed_envs = ("development", "test", "production") if hosted_supabase_pg else ("development", "test")
    if app_env not in allowed_envs:
        raise AlembicTargetSafetyError(
            f"Refusing Alembic migration against protected database '{db_name}' ({safe_url}): "
            "protected-database overrides require explicit APP_ENV='development' or 'test'."
        )


def resolve_and_validate_target(
    cfg_url: Optional[str],
    explicit_env_url: Optional[str],
    x_args: Optional[Mapping[str, str]] = None,
    env_vars: Optional[Mapping[str, str]] = None,
) -> ResolvedTarget:
    """Resolve explicit Alembic target URL without .env or hardcoded fallbacks and validate safety."""
    x_map = dict(x_args or {})
    env_map = env_vars if env_vars is not None else os.environ

    raw_url: Optional[str] = None
    source: str = ""

    x_db_url = x_map.get("db_url")
    if x_db_url and x_db_url.strip():
        raw_url = x_db_url.strip()
        source = "x_arg"
    elif cfg_url and cfg_url.strip() and not cfg_url.strip().startswith("%"):
        raw_url = cfg_url.strip()
        source = "sqlalchemy_url"
    elif explicit_env_url and explicit_env_url.strip():
        raw_url = explicit_env_url.strip()
        source = "env"

    if not raw_url:
        raise AlembicTargetSafetyError(
            "Refusing to run Alembic without an explicit migration target URL. "
            "Provide -x db_url=..., Config sqlalchemy.url, or process DATABASE_URL "
            "(silent .env and default fallbacks are disabled)."
        )

    normalized = normalize_database_url(raw_url)
    if not normalized:
        raise AlembicTargetSafetyError(
            f"Refusing to run Alembic: invalid empty target URL from {source}."
        )

    safe_url = sanitize_database_url(normalized)
    try:
        parsed = make_url(normalized)
    except Exception:
        raise AlembicTargetSafetyError(
            f"Refusing to run Alembic: could not parse target URL ({safe_url})."
        ) from None

    driver = (parsed.drivername or "").lower()
    if driver == "sqlite" or driver.startswith("sqlite+"):
        db_name = parsed.database or ":memory:"
        return ResolvedTarget(
            url=normalized,
            source=source,
            dialect="sqlite",
            database=db_name,
            safe_url=safe_url,
        )

    if driver in ("postgresql", "postgres") or driver.startswith("postgresql+"):
        raw_db = parsed.database
        if raw_db is None or not raw_db.strip():
            raise AlembicTargetSafetyError(
                f"Refusing to run Alembic: PostgreSQL target URL has missing database name ({safe_url})."
            )

        if (
            raw_db != raw_db.strip()
            or any(ch.isspace() for ch in raw_db)
            or "/" in raw_db
            or "\\" in raw_db
            or "%" in raw_db
            or "\x00" in raw_db
        ):
            raise AlembicTargetSafetyError(
                f"Refusing to run Alembic: ambiguous or invalid PostgreSQL database name ({safe_url})."
            )

        query_keys = {str(k).strip().lower() for k in parsed.query.keys()}
        ambiguous_keys = sorted(query_keys & AMBIGUOUS_PG_QUERY_KEYS)
        if ambiguous_keys:
            raise AlembicTargetSafetyError(
                f"Refusing to run Alembic: ambiguous query parameter(s) {', '.join(ambiguous_keys)} in target URL ({safe_url})."
            )

        _assert_protected_database_allowed(
            db_name=raw_db,
            safe_url=safe_url,
            env_vars=env_map,
            x_args=x_map,
        )

        return ResolvedTarget(
            url=normalized,
            source=source,
            dialect="postgresql",
            database=raw_db,
            safe_url=safe_url,
        )

    raise AlembicTargetSafetyError(
        f"Refusing to run Alembic: unsupported database dialect '{driver}' ({safe_url})."
    )


def _get_resolved_target() -> ResolvedTarget:
    x_args = context.get_x_argument(as_dictionary=True)
    try:
        cfg_url = config.get_main_option("sqlalchemy.url")
    except ValueError:
        raise AlembicTargetSafetyError(
            "Refusing to run Alembic: sqlalchemy.url contains unescaped interpolation characters."
        ) from None

    return resolve_and_validate_target(
        cfg_url=cfg_url,
        explicit_env_url=_INITIAL_ENV_DATABASE_URL,
        x_args=x_args,
        env_vars=os.environ,
    )


def get_target_url() -> str:
    """Resolve and validate the explicit Alembic migration target URL."""
    return _get_resolved_target().url


async def verify_live_database_identity(
    connection: AsyncConnection,
    expected_db: str,
    safe_url: str,
    env_vars: Optional[Mapping[str, str]] = None,
    x_args: Optional[Mapping[str, str]] = None,
) -> None:
    """Verify the connected PostgreSQL database matches the expected target before DDL."""
    if connection.dialect.name != "postgresql":
        return

    res = await connection.execute(text("SELECT current_database()"))
    live_db = res.scalar_one_or_none()
    # Close read-only autobegin transaction so Alembic starts its migration transaction cleanly.
    await connection.rollback()

    if not live_db or not isinstance(live_db, str):
        raise AlembicTargetSafetyError(
            f"Aborting online migration before DDL: could not determine live current_database() ({safe_url})."
        )

    if live_db != expected_db:
        raise AlembicTargetSafetyError(
            f"Aborting online migration before DDL: live current_database() '{live_db}' "
            f"does not match target '{expected_db}' ({safe_url})."
        )

    _assert_protected_database_allowed(
        db_name=live_db,
        safe_url=safe_url,
        env_vars=env_vars if env_vars is not None else os.environ,
        x_args=dict(x_args or {}),
    )


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode without a live database engine."""
    target = _get_resolved_target()
    context.configure(
        url=target.url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Run migrations using an existing database connection."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations in 'online' mode using an asynchronous engine."""
    target = _get_resolved_target()
    x_args = context.get_x_argument(as_dictionary=True)

    from db.config import extract_asyncpg_connect_args

    engine_url, connect_args = extract_asyncpg_connect_args(target.url)
    engine_kwargs: Dict[str, Any] = {"poolclass": pool.NullPool}
    if connect_args:
        engine_kwargs["connect_args"] = connect_args

    connectable = create_async_engine(
        engine_url or target.url,
        **engine_kwargs,
    )

    try:
        async with connectable.connect() as connection:
            await verify_live_database_identity(
                connection=connection,
                expected_db=target.database,
                safe_url=target.safe_url,
                env_vars=os.environ,
                x_args=x_args,
            )
            await connection.run_sync(do_run_migrations)
    finally:
        await connectable.dispose()


def run_migrations_online() -> None:
    """Entrypoint for online migrations with support for nested/active event loops."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(asyncio.run, run_async_migrations()).result()
    else:
        asyncio.run(run_async_migrations())


def _is_executed_by_alembic_runtime() -> bool:
    try:
        _ = context.config
        return True
    except Exception:
        return False


if _is_executed_by_alembic_runtime():
    config = context.config

    if config.config_file_name is not None:
        fileConfig(config.config_file_name, disable_existing_loggers=False)

    target_metadata = Base.metadata

    if context.is_offline_mode():
        run_migrations_offline()
    else:
        run_migrations_online()
