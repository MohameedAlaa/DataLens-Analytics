"""Targeted unit, security, and live-test-DB tests for Alembic fail-closed target safety (Blocker C)."""

from __future__ import annotations

import asyncio
import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from db.config import DatabaseSettings, db_settings
from db.session import check_db_health

BACKEND_DIR = Path(__file__).resolve().parent.parent
ALEMBIC_INI_PATH = BACKEND_DIR / "alembic.ini"
ENV_PY_PATH = BACKEND_DIR / "alembic" / "env.py"


def _load_env_module(explicit_env_url: str | None = None):
    """Load backend/alembic/env.py in isolation without Alembic runtime context bound."""
    prev = os.environ.get("DATABASE_URL")
    if explicit_env_url is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = explicit_env_url
    try:
        spec = importlib.util.spec_from_file_location("alembic_env_under_test", ENV_PY_PATH)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if prev is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev


def _resolve_isolated_pg_test_url() -> str:
    explicit = os.getenv("DATABASE_TEST_URL")
    if explicit:
        if explicit.rstrip("/").lower().endswith("/datalens_dev"):
            raise RuntimeError("Refusing to run Alembic safety live tests against datalens_dev!")
        return explicit
    if db_settings.async_url and "/" in db_settings.async_url:
        base = db_settings.async_url.rsplit("/", 1)[0]
        return f"{base}/datalens_test"
    return "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"


def _run_alembic_cli(args: list[str], env_overrides: dict[str, str | None]) -> subprocess.CompletedProcess[str]:
    """Run Alembic CLI in a fresh Python subprocess so .env loading behaves identically to CLI usage."""
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("ALEMBIC_ALLOW_PROTECTED_DB", None)
    env.pop("ALEMBIC_CONFIRM_TARGET_DB", None)
    env.pop("ALEMBIC_PROTECTED_DATABASES", None)
    for k, v in env_overrides.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v

    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_INI_PATH), *args],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


# ---------------------------------------------------------------------------
# 1. URL Sanitization & Secret Masking
# ---------------------------------------------------------------------------


def test_sanitize_database_url_redacts_all_secret_components():
    env_mod = _load_env_module()
    raw = "postgresql+asyncpg://secret_user:SuperSecretP@ss123@db.internal:5432/datalens_dev?sslkey=/tmp/key&token=tok999#frag"
    sanitized = env_mod.sanitize_database_url(raw)

    assert "secret_user" not in sanitized
    assert "SuperSecret" not in sanitized
    assert "tok999" not in sanitized
    assert "sslkey" not in sanitized
    assert "frag" not in sanitized
    assert "db.internal:5432/datalens_dev" in sanitized

    unparseable = "not://[::bad:secret_user:secret_pass@/datalens_dev?token=xyz"
    masked_bad = env_mod.sanitize_database_url(unparseable)
    assert "secret_user" not in masked_bad
    assert "secret_pass" not in masked_bad
    assert "xyz" not in masked_bad


# ---------------------------------------------------------------------------
# 2. Target Resolution, .env Fallback Rejection & Protected DB Guard
# ---------------------------------------------------------------------------


def test_rejects_missing_explicit_target_and_does_not_fallback_to_env_file():
    env_mod = _load_env_module(explicit_env_url=None)
    assert env_mod._INITIAL_ENV_DATABASE_URL is None

    with pytest.raises(env_mod.AlembicTargetSafetyError, match="without an explicit migration target"):
        env_mod.resolve_and_validate_target(cfg_url="", explicit_env_url=None)

    with pytest.raises(env_mod.AlembicTargetSafetyError, match="without an explicit migration target"):
        env_mod.resolve_and_validate_target(cfg_url="%(DATABASE_URL)s", explicit_env_url="   ")


def test_rejects_protected_databases_without_explicit_confirmation():
    env_mod = _load_env_module()
    secret_user = "dev_secret_user"
    secret_pass = "DevSecretPass987"
    secret_tok = "QuerySecretToken555"

    for db_name in ("datalens_dev", "DataLens_Dev", "datalens", "postgres"):
        url = f"postgresql+asyncpg://{secret_user}:{secret_pass}@localhost:5432/{db_name}?token={secret_tok}"
        with pytest.raises(env_mod.AlembicTargetSafetyError) as exc_info:
            env_mod.resolve_and_validate_target(
                cfg_url=None,
                explicit_env_url=url,
                env_vars={"DATABASE_URL": url},
            )
        msg = str(exc_info.value)
        assert "protected database" in msg.lower()
        assert secret_user not in msg
        assert secret_pass not in msg
        assert secret_tok not in msg


def test_protected_override_requires_both_allow_and_exact_confirmation():
    env_mod = _load_env_module()
    url = "postgresql+asyncpg://u:SuperSecret99@localhost:5432/datalens_dev?token=abc"

    # Allow alone (without confirm_db) -> reject
    with pytest.raises(env_mod.AlembicTargetSafetyError, match="confirmation target does not match"):
        env_mod.resolve_and_validate_target(
            cfg_url=None,
            explicit_env_url=url,
            env_vars={"ALEMBIC_ALLOW_PROTECTED_DB": "true"},
        )

    # Confirm alone (without allow) -> reject
    with pytest.raises(env_mod.AlembicTargetSafetyError, match="Protected databases require both"):
        env_mod.resolve_and_validate_target(
            cfg_url=None,
            explicit_env_url=url,
            env_vars={"ALEMBIC_CONFIRM_TARGET_DB": "datalens_dev"},
        )

    # Wrong confirmation name -> reject (and never leak secrets)
    with pytest.raises(env_mod.AlembicTargetSafetyError) as wrong_exc:
        env_mod.resolve_and_validate_target(
            cfg_url=None,
            explicit_env_url=url,
            env_vars={
                "ALEMBIC_ALLOW_PROTECTED_DB": "1",
                "ALEMBIC_CONFIRM_TARGET_DB": "datalens_test",
            },
        )
    assert "SuperSecret99" not in str(wrong_exc.value)
    assert "token=abc" not in str(wrong_exc.value)

    # APP_ENV=production forbids protected DB override completely
    with pytest.raises(env_mod.AlembicTargetSafetyError, match="APP_ENV=production"):
        env_mod.resolve_and_validate_target(
            cfg_url=None,
            explicit_env_url=url,
            env_vars={
                "APP_ENV": "production",
                "ALEMBIC_ALLOW_PROTECTED_DB": "true",
                "ALEMBIC_CONFIRM_TARGET_DB": "datalens_dev",
            },
        )

    # Both matching flags outside production -> accepted
    resolved = env_mod.resolve_and_validate_target(
        cfg_url=None,
        explicit_env_url=url,
        x_args={"allow_protected_db": "1", "confirm_db": "datalens_dev"},
        env_vars={"APP_ENV": "development"},
    )
    assert resolved.database == "datalens_dev"
    assert resolved.dialect == "postgresql"


def test_accepts_explicit_datalens_test_target():
    env_mod = _load_env_module()
    resolved = env_mod.resolve_and_validate_target(
        cfg_url=None,
        explicit_env_url="postgres://ci_user:ci_pass@localhost:5432/datalens_test",
        env_vars={},
    )
    assert resolved.url == "postgresql+asyncpg://ci_user:ci_pass@localhost:5432/datalens_test"
    assert resolved.database == "datalens_test"
    assert resolved.source == "env"


# ---------------------------------------------------------------------------
# 3. URL Parsing Edge Cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "postgresql+asyncpg://u:secretpass@localhost:5432/",
        "postgresql+asyncpg://u:secretpass@localhost:5432",
        "postgresql+asyncpg://u:secretpass@localhost:5432/%64atalens_dev",
        "postgresql+asyncpg://u:secretpass@localhost:5432/%2564atalens_test",
        "postgresql+asyncpg://u:secretpass@localhost:5432/datalens_test%20",
        "postgresql+asyncpg://u:secretpass@localhost:5432/datalens_test?dbname=datalens_dev",
        "postgresql+asyncpg://u:secretpass@localhost:5432/datalens_test?service=prod",
        "mysql+aiomysql://u:secretpass@localhost:3306/datalens_test",
        "postgresql+asyncpg://[invalid-host:secretpass/datalens_test",
    ],
)
def test_url_parsing_edge_cases_fail_closed_without_leaking_secrets(bad_url: str):
    env_mod = _load_env_module()
    with pytest.raises(env_mod.AlembicTargetSafetyError) as exc_info:
        env_mod.resolve_and_validate_target(cfg_url=None, explicit_env_url=bad_url, env_vars={})
    assert "secretpass" not in str(exc_info.value)


# ---------------------------------------------------------------------------
# 4. Online Live current_database() Verification & Abort Before DDL
# ---------------------------------------------------------------------------


def test_live_current_database_mismatch_aborts_before_ddl():
    env_mod = _load_env_module(
        explicit_env_url="postgresql+asyncpg://u:SecretLivePass@localhost:5432/datalens_test"
    )

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = "datalens_wrong"

    mock_conn = MagicMock()
    mock_conn.dialect.name = "postgresql"
    mock_conn.execute = AsyncMock(return_value=mock_result)
    mock_conn.rollback = AsyncMock()
    mock_conn.run_sync = AsyncMock()

    mock_connect_cm = MagicMock()
    mock_connect_cm.__aenter__ = AsyncMock(return_value=mock_conn)
    mock_connect_cm.__aexit__ = AsyncMock(return_value=False)

    mock_engine = MagicMock()
    mock_engine.connect.return_value = mock_connect_cm
    mock_engine.dispose = AsyncMock()

    fake_ctx = SimpleNamespace(get_x_argument=lambda as_dictionary=True: {})
    fake_cfg = SimpleNamespace(get_main_option=lambda _k: "")

    with (
        patch.object(env_mod, "context", fake_ctx, create=True),
        patch.object(env_mod, "config", fake_cfg, create=True),
        patch.object(env_mod, "create_async_engine", return_value=mock_engine),
    ):
        with pytest.raises(env_mod.AlembicTargetSafetyError) as exc_info:
            asyncio.run(env_mod.run_async_migrations())

    msg = str(exc_info.value)
    assert "does not match target 'datalens_test'" in msg
    assert "SecretLivePass" not in msg
    mock_conn.rollback.assert_awaited_once()
    mock_conn.run_sync.assert_not_awaited()
    mock_engine.dispose.assert_awaited_once()


def test_live_connection_resolving_to_protected_db_aborts_before_ddl():
    env_mod = _load_env_module()

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = "datalens_dev"

    mock_conn = MagicMock()
    mock_conn.dialect.name = "postgresql"
    mock_conn.execute = AsyncMock(return_value=mock_result)
    mock_conn.rollback = AsyncMock()

    # Case A: expected DB is datalens_dev (e.g., if preflight bypassed) -> blocked as protected
    with pytest.raises(env_mod.AlembicTargetSafetyError, match="protected database 'datalens_dev'"):
        asyncio.run(
            env_mod.verify_live_database_identity(
                connection=mock_conn,
                expected_db="datalens_dev",
                safe_url="postgresql+asyncpg://***@localhost:5432/datalens_dev",
                env_vars={},
                x_args={},
            )
        )

    # Case B: URL said datalens_test, but proxy/pooler routed connection to datalens_dev -> blocked on mismatch
    with pytest.raises(env_mod.AlembicTargetSafetyError, match="does not match target 'datalens_test'"):
        asyncio.run(
            env_mod.verify_live_database_identity(
                connection=mock_conn,
                expected_db="datalens_test",
                safe_url="postgresql+asyncpg://***@pooler.internal:5432/datalens_test",
                env_vars={},
                x_args={},
            )
        )


def test_config_interpolation_error_fails_closed_without_secret_leak():
    env_mod = _load_env_module()
    fake_cfg = MagicMock()
    fake_cfg.get_main_option.side_effect = ValueError(
        "invalid interpolation syntax for 'postgresql+asyncpg://u:SuperSecret%40Pass@h/datalens_test'"
    )
    fake_ctx = SimpleNamespace(get_x_argument=lambda as_dictionary=True: {})

    with patch.object(env_mod, "config", fake_cfg, create=True), patch.object(env_mod, "context", fake_ctx, create=True):
        with pytest.raises(env_mod.AlembicTargetSafetyError) as exc_info:
            env_mod.get_target_url()
    assert "SuperSecret" not in str(exc_info.value)


# ---------------------------------------------------------------------------
# 5. CLI Online / Offline Subprocess Tests (Real .env Isolation & Secret Masking)
# ---------------------------------------------------------------------------


def test_cli_online_and_offline_reject_missing_target_even_with_dotenv_present():
    # Ensure backend/.env or root .env exists or test behaves identically in fresh subprocess
    res_online = _run_alembic_cli(["current"], env_overrides={"DATABASE_URL": None})
    assert res_online.returncode != 0
    combined_online = res_online.stdout + res_online.stderr
    assert "without an explicit migration target" in combined_online

    res_offline = _run_alembic_cli(["upgrade", "head", "--sql"], env_overrides={"DATABASE_URL": None})
    assert res_offline.returncode != 0
    combined_offline = res_offline.stdout + res_offline.stderr
    assert "without an explicit migration target" in combined_offline


def test_cli_offline_protected_target_rejected_unless_explicitly_confirmed():
    protected_url = "postgresql+asyncpg://leaked_user:VerySecretPass999@localhost:5432/datalens_dev?token=tok_secret"

    # Without override flags -> rejected and secrets never leaked
    res_blocked = _run_alembic_cli(
        ["upgrade", "head", "--sql"],
        env_overrides={"DATABASE_URL": protected_url},
    )
    assert res_blocked.returncode != 0
    combined = res_blocked.stdout + res_blocked.stderr
    assert "protected database" in combined.lower()
    assert "leaked_user" not in combined
    assert "VerySecretPass999" not in combined
    assert "tok_secret" not in combined

    # Narrowly scoped offline override + exact confirmation -> allowed
    res_allowed = _run_alembic_cli(
        ["-x", "allow_protected_db=1", "-x", "confirm_db=datalens_dev", "upgrade", "head", "--sql"],
        env_overrides={"DATABASE_URL": protected_url},
    )
    assert res_allowed.returncode == 0, res_allowed.stderr


# ---------------------------------------------------------------------------
# 6. Compatibility with CI & Programmatic Config.set_main_option() (datalens_test only)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ci_style_and_programmatic_callers_compatible_with_datalens_test():
    test_url = _resolve_isolated_pg_test_url()
    settings = DatabaseSettings(database_url=test_url)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health["status"] != "connected":
        pytest.skip(f"Live PostgreSQL datalens_test not reachable at {settings.safe_url}")

    # Verify live DB identity really is datalens_test before running any Alembic command
    engine = create_async_engine(settings.async_url, echo=False)
    try:
        async with engine.connect() as conn:
            live_db = (await conn.execute(text("SELECT current_database()"))).scalar_one()
        assert live_db == "datalens_test", f"Refusing test against unexpected database: {live_db}"
    finally:
        await engine.dispose()

    # 1. CI-style explicit DATABASE_URL CLI invocation (non-destructive 'current')
    res_ci = _run_alembic_cli(
        ["current"],
        env_overrides={"DATABASE_URL": settings.async_url},
    )
    assert res_ci.returncode == 0, res_ci.stderr
    assert any(rev in (res_ci.stdout + res_ci.stderr) for rev in ("0007_supabase_data_api_lockdown", "0005_job_queue_schema"))

    # 2. Programmatic Config.set_main_option() caller (even if os.environ has .env's datalens_dev)
    cfg = Config(str(ALEMBIC_INI_PATH))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", settings.async_url)
    await asyncio.to_thread(command.current, cfg)

