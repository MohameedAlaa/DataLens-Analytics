"""Asynchronous database engine, session factory, and FastAPI dependencies."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, AsyncGenerator, Dict, Optional

from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from db.config import DatabaseSettings, db_settings

logger = logging.getLogger(__name__)

# Global engine and session factory singletons
_async_engine: Optional[AsyncEngine] = None
_session_factory: Optional[async_sessionmaker[AsyncSession]] = None


def get_engine(settings: Optional[DatabaseSettings] = None) -> Optional[AsyncEngine]:
    """Retrieve or create the asynchronous SQLAlchemy engine."""
    global _async_engine, _session_factory
    cfg = settings or db_settings

    if not cfg.is_configured:
        return None

    if _async_engine is not None:
        current_url = _async_engine.url.render_as_string(hide_password=False)
        target_url = cfg.engine_url or cfg.async_url
        if current_url != target_url:
            logger.info("Reinitializing database engine for updated configuration: %s", cfg.safe_url)
            _async_engine = None
            _session_factory = None

    if _async_engine is None:
        engine_kwargs: Dict[str, Any] = {
            "echo": False,
            "future": True,
        }
        if cfg.connect_args:
            engine_kwargs["connect_args"] = dict(cfg.connect_args)

        # SQLite does not support connection pooling parameters
        target_url = cfg.engine_url or cfg.async_url
        is_sqlite = target_url and target_url.startswith("sqlite")
        if not is_sqlite:
            engine_kwargs.update({
                "pool_size": cfg.pool_size,
                "max_overflow": cfg.max_overflow,
                "pool_timeout": cfg.pool_timeout,
                "pool_recycle": cfg.pool_recycle,
                "pool_pre_ping": cfg.pool_pre_ping,
            })

        _async_engine = create_async_engine(target_url, **engine_kwargs)
        _session_factory = async_sessionmaker(
            bind=_async_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        logger.info("Database engine initialized: %s", cfg.safe_url)

    return _async_engine


def get_session_factory(settings: Optional[DatabaseSettings] = None) -> Optional[async_sessionmaker[AsyncSession]]:
    """Retrieve the session factory singleton, initializing engine if needed."""
    global _session_factory
    if _session_factory is None:
        get_engine(settings)
    return _session_factory


async def init_db(settings: Optional[DatabaseSettings] = None) -> None:
    """Initialize database connection pool on application startup."""
    cfg = settings or db_settings
    if cfg.is_configured:
        get_engine(cfg)
    else:
        logger.info("DATABASE_URL is not configured; running in transitional unconfigured mode.")


async def close_db() -> None:
    """Cleanly dispose of connection pool on application shutdown."""
    global _async_engine, _session_factory
    if _async_engine is not None:
        logger.info("Disposing database connection pool...")
        await _async_engine.dispose()
        _async_engine = None
        _session_factory = None
        logger.info("Database connection pool disposed.")


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an isolated AsyncSession per request.

    Commits on successful completion, rolls back on exception, and always closes.
    """
    factory = get_session_factory()
    if factory is None:
        raise RuntimeError(
            "Database session requested but DATABASE_URL is not configured."
        )

    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def check_db_health(
    timeout: float = 2.0,
    settings: Optional[DatabaseSettings] = None,
) -> Dict[str, Any]:
    """Bounded database connectivity probe for health checks.

    Distinguishes:
    - 'not_configured': DATABASE_URL was not supplied
    - 'connected': SELECT 1 succeeded within the timeout window
    - 'unreachable': Connection failed or timed out (never leaks DSN)
    """
    cfg = settings or db_settings
    if not cfg.is_configured:
        return {"status": "not_configured"}

    # If custom settings were explicitly provided, use an ephemeral engine to avoid mutating singleton
    if settings is not None:
        temp_kwargs: Dict[str, Any] = {
            "poolclass": pool.NullPool,
            "echo": False,
            "future": True,
        }
        if cfg.connect_args:
            temp_kwargs["connect_args"] = dict(cfg.connect_args)
        temp_engine = create_async_engine(
            cfg.engine_url or cfg.async_url,
            **temp_kwargs,
        )
        try:
            async def _ping_temp() -> None:
                async with temp_engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))

            await asyncio.wait_for(_ping_temp(), timeout=timeout)
            return {"status": "connected"}
        except asyncio.TimeoutError:
            logger.warning("Database health check timed out after %.1fs", timeout)
            return {"status": "unreachable"}
        except Exception as exc:
            logger.warning("Database health check failed: %s", type(exc).__name__)
            return {"status": "unreachable"}
        finally:
            await temp_engine.dispose()

    # Normal check using the application engine singleton
    engine = get_engine()
    if engine is None:
        return {"status": "not_configured"}

    try:
        async def _ping() -> None:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))

        await asyncio.wait_for(_ping(), timeout=timeout)
        return {"status": "connected"}
    except asyncio.TimeoutError:
        logger.warning("Database health check timed out after %.1fs", timeout)
        return {"status": "unreachable"}
    except Exception as exc:
        logger.warning("Database health check failed: %s", type(exc).__name__)
        return {"status": "unreachable"}
