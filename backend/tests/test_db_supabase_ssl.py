"""Tests for Supabase PostgreSQL SSL normalization, pooler safety, and paused-DB resilience."""

from __future__ import annotations

import logging
import ssl

import pytest

from db.config import DatabaseSettings, extract_asyncpg_connect_args
from db.session import check_db_health


def test_supabase_session_pooler_auto_enforces_tls_and_strips_sslmode():
    """Supabase URLs with ?sslmode=require must strip sslmode for asyncpg and pass SSLContext."""
    raw = "postgresql://postgres.projref:secret@aws-0-eu-central-1.pooler.supabase.com:5432/postgres?sslmode=require"
    cfg = DatabaseSettings(database_url=raw, pool_size=3, max_overflow=2)

    assert cfg.async_url.startswith("postgresql+asyncpg://")
    assert "sslmode=" not in cfg.engine_url
    assert "ssl" in cfg.connect_args
    assert isinstance(cfg.connect_args["ssl"], ssl.SSLContext)
    assert cfg.pool_size == 3
    assert cfg.max_overflow == 2
    assert "secret" not in cfg.safe_url


def test_supabase_without_ssl_param_still_enforces_tls():
    """Even when ?sslmode= is omitted, Supabase hostnames enforce TLS encryption by default."""
    raw = "postgresql://postgres.projref:secret@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"
    cfg = DatabaseSettings(database_url=raw)
    assert "ssl" in cfg.connect_args
    assert isinstance(cfg.connect_args["ssl"], ssl.SSLContext)


def test_sslmode_verify_full_enables_hostname_and_cert_verification():
    raw = "postgresql+asyncpg://user:pass@aws-0-eu-central-1.pooler.supabase.com:5432/postgres?sslmode=verify-full"
    cleaned, connect_args = extract_asyncpg_connect_args(raw)
    assert "sslmode" not in cleaned
    ctx = connect_args["ssl"]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.check_hostname is True
    assert ctx.verify_mode == ssl.CERT_REQUIRED


def test_supabase_transaction_pooler_port_6543_emits_advisory_lock_warning(caplog):
    """Port 6543 (Transaction Pooler) must log a clear warning because DataLens uses session advisory locks."""
    raw = "postgresql+asyncpg://postgres.projref:secret@aws-0-eu-central-1.pooler.supabase.com:6543/postgres?sslmode=require"
    with caplog.at_level(logging.WARNING, logger="db.config"):
        extract_asyncpg_connect_args(raw)
    assert any("Transaction Pooler (port 6543)" in rec.message for rec in caplog.records)


def test_localhost_postgres_without_sslmode_keeps_connect_args_empty():
    raw = "postgresql+asyncpg://datalens:pass@localhost:5432/datalens_test"
    cleaned, connect_args = extract_asyncpg_connect_args(raw)
    assert cleaned == raw
    assert connect_args == {}


def test_invalid_sslmode_rejected():
    with pytest.raises(ValueError, match="Unsupported PostgreSQL sslmode"):
        extract_asyncpg_connect_args("postgresql+asyncpg://u:p@db.demo.supabase.co:5432/postgres?sslmode=bogus")


@pytest.mark.asyncio
async def test_check_db_health_returns_unreachable_when_database_paused_or_down():
    """Startup/health probe must degrade cleanly without crashing when Supabase is paused/unreachable."""
    cfg = DatabaseSettings(database_url="postgresql+asyncpg://u:p@127.0.0.1:1/postgres?sslmode=disable")
    res = await check_db_health(timeout=1.0, settings=cfg)
    assert res == {"status": "unreachable"}


def test_strips_pgbouncer_and_channel_binding_query_params_for_asyncpg(caplog):
    raw = (
        "postgresql+asyncpg://postgres.proj:secret@aws-0-eu-central-1.pooler.supabase.com:5432/"
        "postgres?sslmode=require&pgbouncer=true&channel_binding=require"
    )
    with caplog.at_level(logging.WARNING, logger="db.config"):
        cleaned, connect_args = extract_asyncpg_connect_args(raw)
    assert "pgbouncer" not in cleaned
    assert "channel_binding" not in cleaned
    assert "sslmode" not in cleaned
    assert isinstance(connect_args.get("ssl"), ssl.SSLContext)
    assert any("pgbouncer=true" in rec.message for rec in caplog.records)


def test_alembic_permits_confirmed_hosted_supabase_postgres_in_production_but_blocks_local():
    """Supabase Free mandates database name 'postgres'; Alembic allows it ONLY on *.supabase.* with double confirmation."""
    import importlib.util
    from pathlib import Path

    env_path = Path(__file__).resolve().parent.parent / "alembic" / "env.py"
    spec = importlib.util.spec_from_file_location("alembic_env_supabase_test", env_path)
    assert spec is not None and spec.loader is not None
    env_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(env_mod)

    supa_url = "postgresql://postgres.projref:secret@aws-0-eu-central-1.pooler.supabase.com:5432/postgres?sslmode=require"

    # Without explicit double confirmation -> still blocked
    with pytest.raises(env_mod.AlembicTargetSafetyError):
        env_mod.resolve_and_validate_target(
            cfg_url=None,
            explicit_env_url=supa_url,
            env_vars={"APP_ENV": "production"},
        )

    # With explicit double confirmation -> allowed for hosted Supabase postgres
    resolved = env_mod.resolve_and_validate_target(
        cfg_url=None,
        explicit_env_url=supa_url,
        x_args={"allow_protected_db": "1", "confirm_db": "postgres"},
        env_vars={"APP_ENV": "production"},
    )
    assert resolved.database == "postgres"
    assert resolved.dialect == "postgresql"

    # Localhost 'postgres' in APP_ENV=production MUST remain blocked even with confirmation
    with pytest.raises(env_mod.AlembicTargetSafetyError, match="APP_ENV=production"):
        env_mod.resolve_and_validate_target(
            cfg_url=None,
            explicit_env_url="postgresql://postgres:secret@localhost:5432/postgres",
            x_args={"allow_protected_db": "1", "confirm_db": "postgres"},
            env_vars={"APP_ENV": "production"},
        )
