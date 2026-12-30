"""Unit and integration tests for PostgreSQL foundation and persistence architecture."""

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from alembic.config import Config
from alembic.script import ScriptDirectory
from app import app
from db.base import Base
from db.config import DatabaseSettings, mask_database_url, normalize_database_url
from db.models import (
    Account,
    AuditLog,
    Conversation,
    Dataset,
    Message,
    OTPChallenge,
    Session,
    User,
)
from db.session import check_db_health, close_db, get_db_session, get_engine


# ---------------------------------------------------------------------------
# 1. Database URL Normalization and Masking Tests
# ---------------------------------------------------------------------------

def test_normalize_database_url():
    """Verify URL normalization from legacy postgres/sqlite schemes to async drivers."""
    assert normalize_database_url("postgres://u:p@localhost:5432/db") == "postgresql+asyncpg://u:p@localhost:5432/db"
    assert normalize_database_url("postgresql://u:p@localhost:5432/db") == "postgresql+asyncpg://u:p@localhost:5432/db"
    assert normalize_database_url("postgresql+asyncpg://u:p@localhost:5432/db") == "postgresql+asyncpg://u:p@localhost:5432/db"
    assert normalize_database_url("sqlite:///test.db") == "sqlite+aiosqlite:///test.db"
    assert normalize_database_url("sqlite+aiosqlite:///test.db") == "sqlite+aiosqlite:///test.db"
    assert normalize_database_url("") is None
    assert normalize_database_url("   ") is None
    assert normalize_database_url(None) is None


def test_mask_database_url():
    """Verify passwords are never leaked in logs or error representations."""
    masked = mask_database_url("postgresql+asyncpg://admin:super_secret_password@db.example.com:5432/datalens")
    assert "super_secret_password" not in masked
    assert "admin:***@db.example.com" in masked
    assert mask_database_url(None) == "(none)"
    assert mask_database_url("") == "(none)"


def test_database_settings_configured_and_unconfigured():
    """Verify DatabaseSettings correctly detects configured vs unconfigured states."""
    unconfigured = DatabaseSettings(database_url="")
    assert not unconfigured.is_configured
    assert unconfigured.safe_url == "(none)"

    configured = DatabaseSettings(
        database_url="postgres://user:pass123@host:5432/dbname",
        pool_size=10,
        max_overflow=20,
    )
    assert configured.is_configured
    assert configured.async_url == "postgresql+asyncpg://user:pass123@host:5432/dbname"
    assert "pass123" not in configured.safe_url
    assert "user:***@host" in configured.safe_url
    assert configured.pool_size == 10
    assert configured.max_overflow == 20


# ---------------------------------------------------------------------------
# 2. Health Endpoint States Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_check_db_health_unconfigured():
    """When DATABASE_URL is not configured, health check returns not_configured."""
    settings = DatabaseSettings(database_url="")
    health = await check_db_health(settings=settings)
    assert health["status"] == "not_configured"


@pytest.mark.asyncio
async def test_check_db_health_unreachable():
    """When DATABASE_URL points to an unreachable host, check times out and returns unreachable."""
    # Using non-routable test IP to trigger quick timeout
    settings = DatabaseSettings(database_url="postgresql+asyncpg://user:pass@192.0.2.1:5432/dead_db")
    health = await check_db_health(timeout=0.5, settings=settings)
    assert health["status"] == "unreachable"


def test_health_api_endpoint_reflects_database_status(client):
    """The /health API probe must include database connectivity without breaking contract."""
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert "database" in data
    assert data["database"] in ("not_configured", "connected", "unreachable")
    assert "datasets_loaded" in data


@pytest.mark.parametrize(
    "database, code, status",
    [("connected", 200, "ready"), ("unreachable", 503, "not_ready"), ("not_configured", 503, "not_ready")],
)
def test_ready_endpoint_requires_database_while_health_stays_up(client, monkeypatch, database, code, status):
    """/ready follows PostgreSQL; /health must stay 200 so a database outage does not restart the app."""
    import app as app_module

    async def fake_db_health(timeout):
        return {"status": database}

    monkeypatch.setattr(app_module, "check_db_health", fake_db_health)
    for path in ("/ready", "/api/ready"):
        res = client.get(path)
        assert res.status_code == code
        assert res.json() == {"status": status, "database": database}
    assert client.get("/health").status_code == 200


# ---------------------------------------------------------------------------
# 3. Model Metadata and Schema Constraints
# ---------------------------------------------------------------------------

def test_model_metadata_registry():
    """Verify all 9 foundation tables are registered in Base.metadata with proper constraints."""
    tables = Base.metadata.tables
    expected_tables = {
        "users",
        "accounts",
        "sessions",
        "otp_challenges",
        "datasets",
        "conversations",
        "messages",
        "processing_jobs",
        "audit_logs",
        "reports",
        "report_items",
        "ml_models",
        "dataset_storage_tombstones",
    }
    assert expected_tables.issubset(set(tables.keys()))

    # Check constraint naming convention
    accounts_table = tables["accounts"]
    uq_names = [uq.name for uq in accounts_table.constraints if hasattr(uq, "name") and uq.name]
    assert "uq_accounts_provider_account_id" in uq_names

    # Check users email unique index
    users_table = tables["users"]
    email_col = users_table.c.email
    assert email_col.nullable is False


def test_user_email_validation_and_normalization():
    """User and OTPChallenge models must normalize emails to lowercase."""
    user = User(email="  John.Doe@Example.COM  ")
    assert user.email == "john.doe@example.com"

    challenge = OTPChallenge(
        email="Alice@Domain.ORG ",
        otp_hash="salted_hash_xyz",
        purpose="login",
        expires_at=func.now(),
    )
    assert challenge.email == "alice@domain.org"

    with pytest.raises(ValueError):
        User(email="invalid_no_at_sign")

    with pytest.raises(ValueError):
        User(email="")


# ---------------------------------------------------------------------------
# 4. In-Memory Async SQLite ORM Integration Tests
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def async_test_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated in-memory async SQLite database session for ORM testing."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with session_factory() as session:
        yield session

    await engine.dispose()


@pytest.mark.asyncio
async def test_orm_user_account_lifecycle(async_test_session: AsyncSession):
    """Verify User, OAuth Account, and Session persistence across transactions."""
    user = User(
        email="dev.user@datalens.ai",
        full_name="DataLens Developer",
        role="admin",
        is_verified=True,
    )
    async_test_session.add(user)
    await async_test_session.commit()
    await async_test_session.refresh(user)

    assert user.id is not None
    assert user.role == "admin"
    assert user.is_active is True

    # Link OAuth Account
    account = Account(
        user=user,
        provider="google",
        provider_account_id="google-sub-109283019",
    )
    async_test_session.add(account)

    # Add Session with token hash (NEVER plaintext token)
    user_session = Session(
        user=user,
        token_hash="sha256_mock_hash_for_refresh_token",
        ip_address="127.0.0.1",
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    async_test_session.add(user_session)
    await async_test_session.commit()

    # Query back via relationships
    result = await async_test_session.execute(select(User).where(User.id == user.id))
    fetched_user = result.scalar_one()
    assert len(fetched_user.accounts) == 1
    assert fetched_user.accounts[0].provider == "google"
    assert len(fetched_user.sessions) == 1
    assert fetched_user.sessions[0].token_hash == "sha256_mock_hash_for_refresh_token"


@pytest.mark.asyncio
async def test_orm_dataset_conversation_message_flow(async_test_session: AsyncSession):
    """Verify Dataset, Conversation, Message, and AuditLog relational persistence."""
    user = User(email="analyst@datalens.ai", full_name="Analyst")
    async_test_session.add(user)
    await async_test_session.commit()

    # Create Dataset
    dataset = Dataset(
        user=user,
        filename="sales_q3.csv",
        file_size_bytes=1048576,
        row_count=15000,
        column_count=8,
        columns_metadata=[{"name": "revenue", "dtype": "float64"}, {"name": "region", "dtype": "string"}],
        summary_metadata={"total_revenue": 450000.0},
    )
    async_test_session.add(dataset)
    await async_test_session.commit()
    await async_test_session.refresh(dataset)

    # Start Conversation
    conv = Conversation(
        dataset=dataset,
        user=user,
        title="Revenue Analysis",
    )
    async_test_session.add(conv)
    await async_test_session.commit()
    await async_test_session.refresh(conv)

    # Add Message with Canonical Citations and Analytics
    msg = Message(
        conversation=conv,
        role="assistant",
        content="The total revenue in North America is $450,000.",
        mode="rag",
        citations=[
            {
                "chunk_id": "chunk_123",
                "row_start": 0,
                "row_end": 10,
                "filename": "sales_q3.csv",
                "source": "dataset",
            }
        ],
        analytics={"operation": "sum", "column": "revenue", "value": 450000.0},
    )
    async_test_session.add(msg)

    # Create Audit Log
    audit = AuditLog(
        user=user,
        action="dataset.upload",
        entity_type="dataset",
        entity_id=str(dataset.id),
        details={"filename": "sales_q3.csv", "rows": 15000},
    )
    async_test_session.add(audit)
    await async_test_session.commit()

    # Query back and verify integrity
    result = await async_test_session.execute(select(Conversation).where(Conversation.id == conv.id))
    fetched_conv = result.scalar_one()
    assert len(fetched_conv.messages) == 1
    fetched_msg = fetched_conv.messages[0]
    assert fetched_msg.role == "assistant"
    assert fetched_msg.citations[0]["row_start"] == 0
    assert fetched_msg.analytics["value"] == 450000.0


@pytest.mark.asyncio
async def test_cascade_delete_integrity(async_test_session: AsyncSession):
    """Deleting a Dataset must cascade delete its Conversations and Messages."""
    dataset = Dataset(
        filename="ephemeral.csv",
        file_size_bytes=512,
    )
    async_test_session.add(dataset)
    await async_test_session.commit()
    await async_test_session.refresh(dataset)

    conv = Conversation(dataset=dataset, title="Test Chat")
    async_test_session.add(conv)
    await async_test_session.commit()
    await async_test_session.refresh(conv)

    msg = Message(conversation=conv, role="user", content="Hello DataLens")
    async_test_session.add(msg)
    await async_test_session.commit()

    # Delete dataset
    await async_test_session.delete(dataset)
    await async_test_session.commit()

    # Verify conversation and message were deleted
    conv_check = await async_test_session.execute(select(Conversation).where(Conversation.id == conv.id))
    assert conv_check.scalar_one_or_none() is None

    msg_check = await async_test_session.execute(select(Message).where(Message.id == msg.id))
    assert msg_check.scalar_one_or_none() is None


# ---------------------------------------------------------------------------
# 5. Alembic Configuration and Revision Discovery Test
# ---------------------------------------------------------------------------

def test_alembic_configuration_and_migration_discovery():
    """Verify Alembic finds alembic.ini, script directory, and 0001_initial_schema head."""
    backend_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    alembic_ini_path = os.path.join(backend_root, "alembic.ini")
    assert os.path.isfile(alembic_ini_path)

    alembic_cfg = Config(alembic_ini_path)
    # Ensure script location resolves to absolute path
    script_dir_path = os.path.join(backend_root, "alembic")
    alembic_cfg.set_main_option("script_location", script_dir_path)

    script = ScriptDirectory.from_config(alembic_cfg)
    heads = script.get_heads()

    assert len(heads) == 1
    assert heads[0] == "0007_supabase_data_api_lockdown"

    rev_0007 = script.get_revision("0007_supabase_data_api_lockdown")
    assert rev_0007 is not None
    assert rev_0007.down_revision == "0006_pgvector_rag_chunks"

    rev_0005 = script.get_revision("0005_job_queue_schema")
    assert rev_0005 is not None
    assert rev_0005.down_revision == "0004_ml_models"

    rev_0004 = script.get_revision("0004_ml_models")
    assert rev_0004 is not None
    assert rev_0004.down_revision == "0003_reports_and_items"

    rev_0003 = script.get_revision("0003_reports_and_items")
    assert rev_0003 is not None
    assert rev_0003.down_revision == "0002_user_isolation"

    rev_0002 = script.get_revision("0002_user_isolation")
    assert rev_0002 is not None
    assert rev_0002.down_revision == "0001_initial_schema"

    rev_0001 = script.get_revision("0001_initial_schema")
    assert rev_0001 is not None
    assert rev_0001.down_revision is None


# ---------------------------------------------------------------------------
# 6. Live PostgreSQL Integration Tests (Runs when PostgreSQL is reachable)
# ---------------------------------------------------------------------------

def _resolve_isolated_pg_test_url() -> str:
    explicit_test_url = os.getenv("DATABASE_TEST_URL")
    if explicit_test_url:
        return explicit_test_url
    from db.config import db_settings
    if db_settings.async_url and "/" in db_settings.async_url:
        return db_settings.async_url.rsplit("/", 1)[0] + "/datalens_test"
    return "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"


PG_TEST_URL = _resolve_isolated_pg_test_url()


@pytest_asyncio.fixture
async def live_pg_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async session connected to a live PostgreSQL test database."""
    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=1.0, settings=settings)
    if health["status"] != "connected":
        pytest.skip(f"Live PostgreSQL not reachable at {settings.safe_url}")

    engine = create_async_engine(settings.async_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_live_pg_persistence_and_native_jsonb(live_pg_session: AsyncSession):
    """Verify entity persistence and native PostgreSQL JSONB querying."""
    email = f"test_pg_{uuid.uuid4().hex[:8]}@datalens.ai"
    user = User(email=email, full_name="PG Integration Test")
    live_pg_session.add(user)
    await live_pg_session.commit()

    ds = Dataset(
        user=user,
        filename="live_pg.csv",
        file_size_bytes=2048,
        columns_metadata=[{"name": "sales", "type": "int"}],
        summary_metadata={"total": 999},
    )
    live_pg_session.add(ds)
    await live_pg_session.commit()

    conv = Conversation(dataset=ds, user=user, title="Live PG Chat")
    live_pg_session.add(conv)
    await live_pg_session.commit()

    msg = Message(
        conversation=conv,
        role="assistant",
        content="PostgreSQL JSONB test",
        citations=[{"chunk_id": "c1", "row_start": 0, "row_end": 5, "filename": "live_pg.csv"}],
        analytics={"metric": "sales", "val": 999},
    )
    live_pg_session.add(msg)
    await live_pg_session.commit()

    # Query back via native JSONB operator
    stmt = text(
        "SELECT citations->0->>'filename' as cit_file FROM messages "
        "WHERE id = :mid AND analytics @> '{\"metric\": \"sales\"}'"
    )
    res = await live_pg_session.execute(stmt, {"mid": msg.id})
    row = res.fetchone()
    assert row is not None
    assert row.cit_file == "live_pg.csv"


@pytest.mark.asyncio
async def test_live_pg_native_cascade_deletion(live_pg_session: AsyncSession):
    """Verify that PostgreSQL server-side ON DELETE CASCADE removes child rows."""
    ds = Dataset(filename="ephemeral_pg.csv", file_size_bytes=100)
    live_pg_session.add(ds)
    await live_pg_session.commit()

    conv = Conversation(dataset=ds, title="Temp Conv")
    live_pg_session.add(conv)
    await live_pg_session.commit()

    msg = Message(conversation=conv, role="user", content="Test")
    live_pg_session.add(msg)
    await live_pg_session.commit()

    # Raw SQL delete to verify server-side cascade
    await live_pg_session.execute(text("DELETE FROM datasets WHERE id = :did"), {"did": ds.id})
    await live_pg_session.commit()

    # Check that conv and msg are deleted by PostgreSQL engine
    c_check = await live_pg_session.execute(
        text("SELECT count(*) FROM conversations WHERE id = :cid"), {"cid": conv.id}
    )
    assert c_check.scalar() == 0
    m_check = await live_pg_session.execute(
        text("SELECT count(*) FROM messages WHERE id = :mid"), {"mid": msg.id}
    )
    assert m_check.scalar() == 0


@pytest.mark.asyncio
async def test_live_pg_unique_constraint_enforcement(live_pg_session: AsyncSession):
    """Verify PostgreSQL enforces unique constraint on email."""
    email = f"uniq_{uuid.uuid4().hex[:8]}@datalens.ai"
    u1 = User(email=email)
    live_pg_session.add(u1)
    await live_pg_session.commit()

    u2 = User(email=email.upper())
    live_pg_session.add(u2)
    with pytest.raises(Exception):
        await live_pg_session.commit()
    await live_pg_session.rollback()

