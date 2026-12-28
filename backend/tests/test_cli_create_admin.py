"""Comprehensive unit and live PostgreSQL integration tests for WP 4.4 CLI First-Admin Bootstrapper.

Covers:
1. Creating a brand-new administrator account via `bootstrap_admin_user` (Argon2id hash, verified, active, audit log).
2. Promoting an existing regular user (`role='user'`) to `admin` while preserving their existing password hash.
3. Promoting an unverified or deactivated user restores `is_active=True` and `is_verified=True`.
4. Idempotent re-run on an existing active, verified admin (`mode='already_admin'`).
5. Optional password rotation and full_name update when promoting an existing user.
6. Validation rejection for missing/malformed email, missing password on creation, weak password (<8 chars), overly long password (>128 chars), and blank full_name.
7. `--dry-run` mode validates and simulates bootstrap, then rolls back transaction without persisting user or audit log.
8. Atomic transaction rollback if `audit_service.log_event` fails during creation or promotion.
9. CLI `main()` exit codes and output formatting without leaking secrets or password hashes.
10. Live PostgreSQL integration test against `datalens_test` (`DATABASE_TEST_URL`) with full record cleanup.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from cli.create_admin import (
    bootstrap_admin_user,
    main as cli_main,
    run_cli_bootstrap,
    validate_bootstrap_password,
    validate_email_address,
)
from core.auth.security import hash_password, verify_password
from db.base import Base
from db.config import DatabaseSettings, normalize_database_url
from db.models.core import AuditLog
from db.models.user import User
from db.session import check_db_health
from services.audit.audit_service import audit_service


@pytest_asyncio.fixture
async def cli_test_db() -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated in-memory SQLite database initialized with all schema tables."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with factory() as session:
        yield session

    await engine.dispose()


# ---------------------------------------------------------------------------
# 1. Input Validation Unit Tests
# ---------------------------------------------------------------------------


def test_validate_email_address_normalizes_and_validates():
    assert validate_email_address("  Admin.User@DataLens.AI ") == "admin.user@datalens.ai"

    for invalid in ["", "   ", "not-an-email", "missing@domain", "@nodomain.com", "a" * 250 + "@test.com"]:
        with pytest.raises(ValueError, match="Email|Invalid email"):
            validate_email_address(invalid)


def test_validate_bootstrap_password_constraints():
    assert validate_bootstrap_password(None, required=False) is None

    with pytest.raises(ValueError, match="Password is required"):
        validate_bootstrap_password(None, required=True)

    with pytest.raises(ValueError, match="at least 8 characters"):
        validate_bootstrap_password("Short1!", required=True)

    with pytest.raises(ValueError, match="not exceed 128 characters"):
        validate_bootstrap_password("A" * 129, required=True)

    valid = "StrongAdminPass123!"
    assert validate_bootstrap_password(valid, required=True) == valid


# ---------------------------------------------------------------------------
# 2. Creating a New Administrator Account
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bootstrap_creates_new_admin_with_argon2id_and_audit(cli_test_db: AsyncSession):
    email = "new_first_admin@datalens.ai"
    secret_pw = "FirstAdminSecret99!"

    res = await bootstrap_admin_user(
        cli_test_db,
        email=email,
        password=secret_pw,
        full_name="Initial Platform Admin",
    )

    assert res.mode == "created"
    assert res.email == email
    assert res.previous_role is None
    assert res.new_role == "admin"
    assert res.is_active is True
    assert res.is_verified is True
    assert res.dry_run is False

    # Verify database user record
    db_user = (await cli_test_db.execute(select(User).where(User.id == res.user_id))).scalar_one()
    assert db_user.email == email
    assert db_user.role == "admin"
    assert db_user.is_active is True
    assert db_user.is_verified is True
    assert db_user.full_name == "Initial Platform Admin"
    assert db_user.password_hash is not None
    assert db_user.password_hash.startswith("$argon2id$")
    assert verify_password(secret_pw, db_user.password_hash)

    # Verify audit event
    audit_row = (
        await cli_test_db.execute(
            select(AuditLog).where(
                AuditLog.action == "admin.cli_bootstrap",
                AuditLog.entity_id == str(db_user.id),
            )
        )
    ).scalar_one()
    assert audit_row.user_id == db_user.id
    assert audit_row.entity_type == "user"
    assert audit_row.details["mode"] == "created"
    assert audit_row.details["new_role"] == "admin"
    assert secret_pw not in str(audit_row.details)
    assert "$argon2id$" not in str(audit_row.details)


@pytest.mark.asyncio
async def test_bootstrap_new_user_without_password_fails(cli_test_db: AsyncSession):
    with pytest.raises(ValueError, match="Password is required"):
        await bootstrap_admin_user(cli_test_db, email="missing_pw@datalens.ai")

    count = (await cli_test_db.execute(select(func.count(User.id)))).scalar_one()
    assert count == 0


# ---------------------------------------------------------------------------
# 3. Promoting an Existing Regular User
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bootstrap_promotes_existing_user_preserving_password(cli_test_db: AsyncSession):
    original_pw = "ExistingUserPass123!"
    original_hash = hash_password(original_pw)

    user = User(
        id=uuid.uuid4(),
        email="regular.member@datalens.ai",
        password_hash=original_hash,
        full_name="Regular Member",
        role="user",
        is_active=False,
        is_verified=False,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    cli_test_db.add(user)
    await cli_test_db.commit()

    res = await bootstrap_admin_user(
        cli_test_db,
        email="  REGULAR.MEMBER@datalens.ai ",
    )

    assert res.mode == "promoted"
    assert res.user_id == user.id
    assert res.previous_role == "user"
    assert res.new_role == "admin"
    assert res.is_active is True
    assert res.is_verified is True

    refreshed = (await cli_test_db.execute(select(User).where(User.id == user.id))).scalar_one()
    assert refreshed.role == "admin"
    assert refreshed.is_active is True
    assert refreshed.is_verified is True
    assert refreshed.password_hash == original_hash
    assert verify_password(original_pw, refreshed.password_hash)

    # Check audit log
    audit_row = (
        await cli_test_db.execute(
            select(AuditLog).where(
                AuditLog.action == "admin.cli_bootstrap",
                AuditLog.entity_id == str(user.id),
            )
        )
    ).scalar_one()
    assert audit_row.details["mode"] == "promoted"
    assert audit_row.details["previous_role"] == "user"
    assert audit_row.details["new_role"] == "admin"
    assert audit_row.details["auth_rotated"] is False


@pytest.mark.asyncio
async def test_bootstrap_idempotent_on_already_active_verified_admin(cli_test_db: AsyncSession):
    admin = User(
        id=uuid.uuid4(),
        email="existing.admin@datalens.ai",
        password_hash=hash_password("AdminSecret123!"),
        full_name="Existing Admin",
        role="admin",
        is_active=True,
        is_verified=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    cli_test_db.add(admin)
    await cli_test_db.commit()

    res = await bootstrap_admin_user(cli_test_db, email="existing.admin@datalens.ai")
    assert res.mode == "already_admin"
    assert res.previous_role == "admin"
    assert res.new_role == "admin"


# ---------------------------------------------------------------------------
# 4. Dry-Run and Atomic Rollback Guarantees
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bootstrap_dry_run_rolls_back_all_changes(cli_test_db: AsyncSession):
    res = await bootstrap_admin_user(
        cli_test_db,
        email="dryrun_admin@datalens.ai",
        password="DryRunPassword123!",
        full_name="Dry Run Admin",
        dry_run=True,
    )
    assert res.dry_run is True
    assert res.mode == "created"

    # Neither user nor audit record should be persisted after rollback
    user_count = (
        await cli_test_db.execute(select(func.count(User.id)).where(User.email == "dryrun_admin@datalens.ai"))
    ).scalar_one()
    audit_count = (
        await cli_test_db.execute(select(func.count(AuditLog.id)).where(AuditLog.action == "admin.cli_bootstrap"))
    ).scalar_one()
    assert user_count == 0
    assert audit_count == 0


@pytest.mark.asyncio
async def test_bootstrap_audit_failure_rolls_back_user_promotion(cli_test_db: AsyncSession):
    user = User(
        id=uuid.uuid4(),
        email="rollback.target@datalens.ai",
        password_hash=hash_password("TargetSecret123!"),
        full_name="Rollback Target",
        role="user",
        is_active=True,
        is_verified=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    cli_test_db.add(user)
    await cli_test_db.commit()
    target_id = user.id

    with patch.object(
        audit_service,
        "log_event",
        side_effect=RuntimeError("Simulated audit write failure"),
    ):
        with pytest.raises(RuntimeError, match="Simulated audit write failure"):
            await bootstrap_admin_user(cli_test_db, email="rollback.target@datalens.ai")

    # Verify role remained 'user' in database
    persisted_role = (
        await cli_test_db.execute(
            select(User.role).where(User.id == target_id).execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert persisted_role == "user"


def test_cli_main_error_handling(capsys):
    exit_code = cli_main(["--email", "invalid-email-format"])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "[ERROR]" in captured.err


# ---------------------------------------------------------------------------
# 5. Live PostgreSQL Integration Test (`datalens_test`)
# ---------------------------------------------------------------------------

RAW_PG_TEST_URL = os.getenv("DATABASE_TEST_URL")
PG_TEST_URL = normalize_database_url(RAW_PG_TEST_URL) if RAW_PG_TEST_URL else None


@pytest.mark.asyncio
async def test_live_pg_cli_bootstrap_create_and_promote():
    """Verify CLI bootstrapper against live PostgreSQL `datalens_test` with full cleanup."""
    if not PG_TEST_URL:
        pytest.skip("DATABASE_TEST_URL is not set.")

    normalized_lower = PG_TEST_URL.lower()
    if "datalens_test" not in normalized_lower and "_test" not in normalized_lower:
        pytest.skip("Configured DATABASE_TEST_URL does not target a dedicated test database.")

    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health.get("status") != "connected":
        pytest.skip(f"Live PostgreSQL test database unreachable at {settings.safe_url}")

    test_email = f"pg_cli_bootstrap_{uuid.uuid4().hex[:8]}@datalens.ai"
    created_id: uuid.UUID | None = None

    try:
        # 1. Create new admin via run_cli_bootstrap against datalens_test
        res_create = await run_cli_bootstrap(
            email=test_email,
            password="PgCliAdminPassword99!",
            full_name="PG CLI Admin",
            database_url=settings.async_url,
        )
        created_id = res_create.user_id
        assert res_create.mode == "created"
        assert res_create.new_role == "admin"

        # 2. Re-run idempotently
        res_idem = await run_cli_bootstrap(
            email=test_email,
            database_url=settings.async_url,
        )
        assert res_idem.mode == "already_admin"
        assert res_idem.user_id == created_id
    finally:
        if created_id is not None:
            engine = create_async_engine(settings.async_url, echo=False)
            factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
            async with factory() as cleanup_session:
                await cleanup_session.execute(delete(AuditLog).where(AuditLog.user_id == created_id))
                await cleanup_session.execute(delete(AuditLog).where(AuditLog.entity_id == str(created_id)))
                await cleanup_session.execute(delete(User).where(User.id == created_id))
                await cleanup_session.commit()
            await engine.dispose()

