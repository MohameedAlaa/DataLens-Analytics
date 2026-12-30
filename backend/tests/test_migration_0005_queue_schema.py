"""Comprehensive Step 2A tests for Migration 0005 and ORM Queue/Activation Schema.

Covers Phase 08 Mission 03 Step 2A (Decisions D-01 through D-05 & D-08 schema
prerequisites):
- Unit: ORM columns, types, nullability, defaults, CHECK constraints (exact
  rendered names without double prefixing), composite FK, partial indexes,
  relationship disambiguation (zero SAWarning on configure_mappers()), and
  canonical full-UUID vector version format sizing.
- SQLite Integration: Dataset activation defaults & CHECKs, ProcessingJob
  composite FK & cascades, status/job_type/counter/lease/pending CHECKs, and
  both D-01 partial unique indexes.
- Live PostgreSQL Integration (STRICTLY datalens_test, verified via
  current_database() == 'datalens_test'):
  - Alembic upgrade (0004 -> 0005), downgrade (0005 -> 0004), re-upgrade
    round-trip preserving pre-existing datasets.
  - Seeded non-empty legacy processing_jobs fixtures surviving round-trip.
  - Fail-closed D-03 / D-01 pre-flight validation abort tests (NULL user_id,
    unowned parent dataset, cross-tenant mismatch, duplicate active vector
    jobs, duplicate active non-vector jobs, invalid status, blank job_type,
    legacy unleased processing row) verifying zero data mutation on abort.
  - Live PostgreSQL catalog parity (columns, FKs, CHECKs, partial indexes) vs.
    SQLAlchemy ORM metadata.
  - Live PostgreSQL enforcement of composite FK, cascades (+ 0004 tombstone
    trigger preservation), CHECKs, both partial unique indexes (exact index
    names), and EXPLAIN index scan usability for D-05 ordering.
"""

from __future__ import annotations

import asyncio
import os
import uuid
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import AsyncGenerator

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import CheckConstraint, event, inspect, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, SAWarning
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateTable

from db.base import Base
from db.config import DatabaseSettings, db_settings
from db.models import Dataset, DatasetStorageTombstone, ProcessingJob, User
from db.session import check_db_health


# ---------------------------------------------------------------------------
# Isolated Test Database Resolution (Strictly datalens_test, NEVER datalens_dev)
# ---------------------------------------------------------------------------


def _resolve_isolated_pg_test_url() -> str:
    """Resolve isolated PostgreSQL test database URL (strictly datalens_test)."""
    explicit = os.getenv("DATABASE_TEST_URL")
    if explicit:
        if explicit.rstrip("/").lower().endswith("/datalens_dev"):
            raise RuntimeError("Refusing to run Step 2A schema tests against datalens_dev!")
        return explicit

    if db_settings.async_url and "/" in db_settings.async_url:
        base_url = db_settings.async_url.rsplit("/", 1)[0]
        return f"{base_url}/datalens_test"
    return "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"


PG_TEST_URL = _resolve_isolated_pg_test_url()


def _run_alembic_command(db_url: str, action: str, revision: str) -> None:
    """Run Alembic upgrade or downgrade programmatically against isolated db_url."""
    if db_url.rstrip("/").lower().endswith("/datalens_dev"):
        raise RuntimeError("Refusing to run Alembic against datalens_dev!")

    backend_root = Path(__file__).resolve().parent.parent
    alembic_ini = backend_root / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))

    prev_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db_url
    try:
        cfg.set_main_option("sqlalchemy.url", db_url)
        if action == "upgrade":
            command.upgrade(cfg, revision)
        elif action == "downgrade":
            command.downgrade(cfg, revision)
        else:
            raise ValueError(f"Unsupported Alembic action: {action}")
    finally:
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url


async def _alembic_async(db_url: str, action: str, revision: str) -> None:
    await asyncio.to_thread(_run_alembic_command, db_url, action, revision)


async def _assert_live_datalens_test(engine) -> None:
    """Independently verify live database identity is strictly datalens_test."""
    async with engine.connect() as conn:
        live_db = (await conn.execute(text("SELECT current_database()"))).scalar_one()
        ro_mode = (
            await conn.execute(text("SELECT current_setting('transaction_read_only')"))
        ).scalar_one()
    assert live_db == "datalens_test", f"Refusing test against unexpected DB: {live_db}"
    assert ro_mode == "off", f"Expected writable session on datalens_test, got {ro_mode}"


@pytest_asyncio.fixture
async def sqlite_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an in-memory SQLite AsyncSession with foreign keys enabled."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def pg_test_session() -> AsyncGenerator[AsyncSession, None]:
    """Ensure datalens_test is at 0005_job_queue_schema and yield an isolated session."""
    assert not PG_TEST_URL.rstrip("/").lower().endswith("/datalens_dev")
    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health["status"] != "connected":
        pytest.skip(f"Live PostgreSQL datalens_test not reachable at {settings.safe_url}")

    engine = create_async_engine(settings.async_url, echo=False)
    try:
        await _assert_live_datalens_test(engine)
        await _alembic_async(settings.async_url, "upgrade", "head")
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# 1. Unit Tests: ORM Metadata, Constraints, Partial Indexes & Disambiguation
# ---------------------------------------------------------------------------


def test_orm_mapper_configuration_emits_no_sawarning():
    """Verify composite FK relationships on User/Dataset/ProcessingJob produce zero SAWarning."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", SAWarning)
        configure_mappers()
    sa_warnings = [w for w in caught if issubclass(w.category, SAWarning)]
    assert sa_warnings == [], f"Unexpected SAWarning(s): {[str(w.message) for w in sa_warnings]}"


def test_dataset_and_processing_job_orm_columns_and_defaults():
    """Verify Dataset D-02 columns and ProcessingJob D-01/D-03/D-04 columns, types, and nullability."""
    ds_table = Base.metadata.tables["datasets"]
    pj_table = Base.metadata.tables["processing_jobs"]

    # Dataset D-02 columns (user_id stays nullable per D-03)
    assert ds_table.c.user_id.nullable is True
    assert ds_table.c.indexing_status.nullable is False
    assert ds_table.c.indexing_status.type.length == 32
    assert ds_table.c.indexing_status.server_default is not None
    assert ds_table.c.active_vector_version.nullable is True
    assert ds_table.c.active_vector_version.type.length == 64
    assert ds_table.c.storage_state.nullable is False
    assert ds_table.c.storage_state.type.length == 32
    assert ds_table.c.storage_state.server_default is not None
    # Redundant staged_vector_version must NOT exist on datasets or processing_jobs
    assert "staged_vector_version" not in ds_table.c
    assert "staged_vector_version" not in pj_table.c

    # ProcessingJob D-03 ownership tightening
    assert pj_table.c.user_id.nullable is False
    assert pj_table.c.dataset_id.nullable is False

    # ProcessingJob D-04 queue columns
    expected_non_null = {
        "claim_epoch": True,
        "attempt_count": True,
        "max_attempts": True,
        "shutdown_yield_count": True,
        "available_at": True,
    }
    for col_name in expected_non_null:
        assert col_name in pj_table.c
        assert pj_table.c[col_name].nullable is False
        assert pj_table.c[col_name].server_default is not None

    expected_nullable = (
        "locked_by",
        "locked_at",
        "lease_expires_at",
        "worker_heartbeat_at",
        "completed_at",
    )
    for col_name in expected_nullable:
        assert col_name in pj_table.c
        assert pj_table.c[col_name].nullable is True

    assert pj_table.c.locked_by.type.length == 128

    # Full-UUID version format (D-02 / C-03) fits VARCHAR(64) even at max PG BIGINT
    max_bigint_epoch = (1 << 63) - 1
    sample_version = f"v_{uuid.uuid4().hex}_e{max_bigint_epoch}"
    assert len(sample_version) == 55
    assert len(sample_version) <= ds_table.c.active_vector_version.type.length


def test_orm_constraints_fks_and_partial_indexes_match_migration_0005():
    """Verify exact rendered constraint names (no double prefix), composite FK, and partial indexes."""
    ds_table = Base.metadata.tables["datasets"]
    pj_table = Base.metadata.tables["processing_jobs"]

    # Check PostgreSQL DDL rendering produces exact single-prefixed CHECK names
    pg_dialect = postgresql.dialect()
    ds_ddl = str(CreateTable(ds_table).compile(dialect=pg_dialect))
    pj_ddl = str(CreateTable(pj_table).compile(dialect=pg_dialect))

    expected_ds_checks = {
        "ck_datasets_indexing_status_valid",
        "ck_datasets_storage_state_valid",
        "ck_datasets_active_vector_version_non_empty",
    }
    ds_check_names = {
        str(c.name) for c in ds_table.constraints if isinstance(c, CheckConstraint)
    }
    assert expected_ds_checks.issubset(ds_check_names)
    for name in expected_ds_checks:
        assert f"CONSTRAINT {name} CHECK" in ds_ddl
        assert f"ck_datasets_{name}" not in ds_ddl

    expected_pj_checks = {
        "ck_processing_jobs_status_valid",
        "ck_processing_jobs_job_type_non_empty",
        "ck_processing_jobs_counters_valid",
        "ck_processing_jobs_lease_coherence",
        "ck_processing_jobs_pending_completed_at_null",
    }
    pj_check_names = {
        str(c.name) for c in pj_table.constraints if isinstance(c, CheckConstraint)
    }
    assert expected_pj_checks.issubset(pj_check_names)
    for name in expected_pj_checks:
        assert f"CONSTRAINT {name} CHECK" in pj_ddl
        assert f"ck_processing_jobs_{name}" not in pj_ddl

    # Composite FK replaces single-column dataset_id FK while preserving user_id FK
    pj_fks = {fk.name: fk for fk in pj_table.foreign_key_constraints}
    assert "fk_processing_jobs_user_dataset_datasets" in pj_fks
    assert "fk_processing_jobs_dataset_id_datasets" not in pj_fks
    comp_fk = pj_fks["fk_processing_jobs_user_dataset_datasets"]
    assert [c.name for c in comp_fk.columns] == ["user_id", "dataset_id"]
    assert [e.target_fullname for e in comp_fk.elements] == ["datasets.user_id", "datasets.id"]
    assert comp_fk.ondelete == "CASCADE"

    # Single-column user_id FK to users.id remains intact
    user_fks = [
        fk
        for fk in pj_table.foreign_key_constraints
        if [c.name for c in fk.columns] == ["user_id"]
        and [e.target_fullname for e in fk.elements] == ["users.id"]
    ]
    assert len(user_fks) == 1
    assert user_fks[0].ondelete == "CASCADE"

    # Partial unique & hot queue indexes
    pj_indexes = {idx.name: idx for idx in pj_table.indexes}
    assert "uq_processing_jobs_active_vector_per_dataset" in pj_indexes
    assert "uq_processing_jobs_active_non_vector_per_dataset_type" in pj_indexes
    assert "ix_processing_jobs_pending_claim" in pj_indexes
    assert "ix_processing_jobs_processing_lease" in pj_indexes
    assert "ix_processing_jobs_user_id_dataset_id" in pj_indexes

    vec_idx = pj_indexes["uq_processing_jobs_active_vector_per_dataset"]
    assert vec_idx.unique is True
    assert [c.name for c in vec_idx.columns] == ["dataset_id"]
    assert vec_idx.dialect_options["postgresql"]["where"] is not None
    assert vec_idx.dialect_options["sqlite"]["where"] is not None

    nonvec_idx = pj_indexes["uq_processing_jobs_active_non_vector_per_dataset_type"]
    assert nonvec_idx.unique is True
    assert [c.name for c in nonvec_idx.columns] == ["dataset_id", "job_type"]
    assert nonvec_idx.dialect_options["postgresql"]["where"] is not None

    claim_idx = pj_indexes["ix_processing_jobs_pending_claim"]
    assert claim_idx.unique is False
    assert [c.name for c in claim_idx.columns] == ["job_type", "available_at", "created_at", "id"]
    assert claim_idx.dialect_options["postgresql"]["where"] is not None

    lease_idx = pj_indexes["ix_processing_jobs_processing_lease"]
    assert lease_idx.unique is False
    assert [c.name for c in lease_idx.columns] == ["lease_expires_at", "id"]
    assert lease_idx.dialect_options["postgresql"]["where"] is not None


def test_orm_relationship_disambiguation_metadata():
    """Verify explicit primaryjoin and overlaps between User, Dataset, and ProcessingJob."""
    ds_rel = inspect(Dataset).relationships["processing_jobs"]
    pj_ds_rel = inspect(ProcessingJob).relationships["dataset"]
    pj_user_rel = inspect(ProcessingJob).relationships["user"]
    user_pj_rel = inspect(User).relationships["processing_jobs"]

    assert {c.name for c in ds_rel.local_columns} == {"user_id", "id"}
    assert {c.name for c in ds_rel.remote_side} == {"user_id", "dataset_id"}
    assert {c.name for c in pj_ds_rel.local_columns} == {"user_id", "dataset_id"}
    assert {c.name for c in pj_user_rel.local_columns} == {"user_id"}
    assert {c.name for c in user_pj_rel.remote_side} == {"user_id"}


# ---------------------------------------------------------------------------
# 2. SQLite Integration Tests: Defaults, Composite FK, CHECKs & Partial Indexes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sqlite_dataset_activation_defaults_and_checks(sqlite_session: AsyncSession):
    """Verify Dataset D-02 defaults and CHECK constraints on SQLite."""
    user = User(email="ds_defaults@datalens.ai")
    sqlite_session.add(user)
    await sqlite_session.flush()
    user_id = user.id

    ds = Dataset(user_id=user_id, filename="sales.csv", file_size_bytes=256)
    sqlite_session.add(ds)
    await sqlite_session.commit()
    await sqlite_session.refresh(ds)

    assert ds.indexing_status == "PENDING"
    assert ds.active_vector_version is None
    assert ds.storage_state == "AVAILABLE"

    # Valid full-UUID version and READY state accepted
    version = f"v_{uuid.uuid4().hex}_e1"
    ds.indexing_status = "READY"
    ds.active_vector_version = version
    ds.storage_state = "EPHEMERAL_EXPIRED"
    await sqlite_session.commit()

    # Invalid indexing_status rejected
    ds_bad_idx = Dataset(
        user_id=user_id, filename="bad_idx.csv", indexing_status="UNKNOWN"
    )
    sqlite_session.add(ds_bad_idx)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Invalid storage_state rejected
    ds_bad_state = Dataset(
        user_id=user_id, filename="bad_state.csv", storage_state="ARCHIVED"
    )
    sqlite_session.add(ds_bad_state)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Blank active_vector_version rejected
    ds_blank_ver = Dataset(
        user_id=user_id, filename="blank_ver.csv", active_vector_version="   "
    )
    sqlite_session.add(ds_blank_ver)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()


@pytest.mark.asyncio
async def test_sqlite_processing_job_composite_fk_checks_and_partial_uniques(
    sqlite_session: AsyncSession,
):
    """Verify composite FK, CHECKs, cascades, and both D-01 partial unique indexes on SQLite."""
    user_a = User(email="pj_a@datalens.ai")
    user_b = User(email="pj_b@datalens.ai")
    sqlite_session.add_all([user_a, user_b])
    await sqlite_session.flush()

    ds_a = Dataset(user_id=user_a.id, filename="a.csv", file_size_bytes=128)
    ds_legacy = Dataset(user_id=None, filename="legacy.csv", file_size_bytes=128)
    sqlite_session.add_all([ds_a, ds_legacy])
    await sqlite_session.commit()

    user_a_id, user_b_id = user_a.id, user_b.id
    ds_a_id, ds_legacy_id = ds_a.id, ds_legacy.id

    # 1. Matching owner accepted with approved D-04 defaults
    j1 = ProcessingJob(user_id=user_a_id, dataset_id=ds_a_id, job_type="ingestion")
    sqlite_session.add(j1)
    await sqlite_session.commit()
    await sqlite_session.refresh(j1)
    j1_id = j1.id

    assert j1.status == "pending"
    assert j1.claim_epoch == 0
    assert j1.attempt_count == 0
    assert j1.max_attempts == 4
    assert j1.shutdown_yield_count == 0
    assert j1.available_at is not None
    assert j1.locked_by is None
    assert j1.locked_at is None
    assert j1.lease_expires_at is None
    assert j1.worker_heartbeat_at is None
    assert j1.completed_at is None

    # 2. Mismatched owner rejected by composite FK
    sqlite_session.add(
        ProcessingJob(user_id=user_b_id, dataset_id=ds_a_id, job_type="ml_training")
    )
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # 3. Unowned legacy dataset rejected by composite FK
    sqlite_session.add(
        ProcessingJob(user_id=user_a_id, dataset_id=ds_legacy_id, job_type="ingestion")
    )
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # 4. NULL job owner rejected by NOT NULL
    sqlite_session.add(
        ProcessingJob(user_id=None, dataset_id=ds_a_id, job_type="ml_training")  # type: ignore[arg-type]
    )
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # 5. D-01 mutual exclusion: active vector_rebuild rejected while ingestion is pending
    sqlite_session.add(
        ProcessingJob(user_id=user_a_id, dataset_id=ds_a_id, job_type="vector_rebuild")
    )
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # 6. Non-vector ml_training allowed concurrently with active ingestion
    j_ml = ProcessingJob(user_id=user_a_id, dataset_id=ds_a_id, job_type="ml_training")
    sqlite_session.add(j_ml)
    await sqlite_session.commit()

    # Second active ml_training on same dataset rejected by non-vector partial unique index
    sqlite_session.add(
        ProcessingJob(user_id=user_a_id, dataset_id=ds_a_id, job_type="ml_training")
    )
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Another distinct non-vector job_type allowed concurrently
    j_other = ProcessingJob(user_id=user_a_id, dataset_id=ds_a_id, job_type="dataset_sync")
    sqlite_session.add(j_other)
    await sqlite_session.commit()

    # 7. Terminal jobs do NOT block new active jobs
    now = datetime.now(timezone.utc)
    j1_db = await sqlite_session.get(ProcessingJob, j1_id)
    assert j1_db is not None
    j1_db.status = "completed"
    j1_db.completed_at = now
    await sqlite_session.commit()

    # Now vector_rebuild can be enqueued cleanly!
    j_rebuild = ProcessingJob(
        user_id=user_a_id,
        dataset_id=ds_a_id,
        job_type="vector_rebuild",
        status="processing",
        claim_epoch=1,
        attempt_count=1,
        locked_by="worker-1",
        locked_at=now,
        lease_expires_at=now + timedelta(seconds=120),
        worker_heartbeat_at=now,
    )
    sqlite_session.add(j_rebuild)
    await sqlite_session.commit()

    # Invalid status, blank job_type, invalid lease coherence, pending with completed_at
    bad_rows = [
        ProcessingJob(user_id=user_a_id, dataset_id=ds_a_id, job_type="t1", status="queued"),
        ProcessingJob(user_id=user_a_id, dataset_id=ds_a_id, job_type="   ", status="pending"),
        ProcessingJob(
            user_id=user_a_id,
            dataset_id=ds_a_id,
            job_type="t2",
            status="processing",
            claim_epoch=0,  # invalid for processing
            locked_by="w1",
            locked_at=now,
            lease_expires_at=now + timedelta(seconds=60),
        ),
        ProcessingJob(
            user_id=user_a_id,
            dataset_id=ds_a_id,
            job_type="t3",
            status="pending",
            locked_by="w1",  # invalid for pending
        ),
        ProcessingJob(
            user_id=user_a_id,
            dataset_id=ds_a_id,
            job_type="t4",
            status="pending",
            completed_at=now,  # invalid for pending
        ),
        ProcessingJob(
            user_id=user_a_id,
            dataset_id=ds_a_id,
            job_type="t5",
            status="pending",
            max_attempts=0,  # invalid counter
        ),
    ]
    for bad in bad_rows:
        sqlite_session.add(bad)
        with pytest.raises(IntegrityError):
            await sqlite_session.commit()
        await sqlite_session.rollback()

    # 8. Deleting dataset cascades processing_jobs
    ds_a_db = await sqlite_session.get(Dataset, ds_a_id)
    assert ds_a_db is not None
    await sqlite_session.delete(ds_a_db)
    await sqlite_session.commit()
    remaining = (
        await sqlite_session.execute(
            select(ProcessingJob).where(ProcessingJob.dataset_id == ds_a_id)
        )
    ).scalars().all()
    assert remaining == []


# ---------------------------------------------------------------------------
# 3. Live PostgreSQL Integration Tests (Strictly datalens_test)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_live_pg_migration_0005_roundtrip_and_non_empty_legacy_fixtures():
    """Verify 0004 -> 0005 -> 0004 -> 0005 round-trip on datalens_test with non-empty legacy fixtures."""
    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health["status"] != "connected":
        pytest.skip(f"Live PostgreSQL datalens_test not reachable at {settings.safe_url}")

    engine = create_async_engine(settings.async_url, echo=False)
    seed_user_id = uuid.uuid4()
    seed_ds_id = uuid.uuid4()
    legacy_pending_id = uuid.uuid4()
    legacy_completed_id = uuid.uuid4()
    legacy_failed_id = uuid.uuid4()

    try:
        await _assert_live_datalens_test(engine)

        # Record pre-existing datasets count before migration
        async with engine.connect() as conn:
            baseline_ds_count = int(
                (await conn.execute(text("SELECT COUNT(*) FROM datasets"))).scalar_one()
            )

        # Ensure starting cleanly at 0004_ml_models
        await _alembic_async(settings.async_url, "downgrade", "0004_ml_models")

        # Seed valid non-empty legacy processing_jobs rows at 0004_ml_models
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, is_active, is_verified) "
                    "VALUES (:uid, :email, true, true)"
                ),
                {"uid": seed_user_id, "email": f"legacy_{seed_user_id.hex[:8]}@datalens.ai"},
            )
            await conn.execute(
                text(
                    "INSERT INTO datasets (id, user_id, filename, file_size_bytes, row_count, column_count) "
                    "VALUES (:did, :uid, 'legacy_roundtrip.csv', 512, 10, 3)"
                ),
                {"did": seed_ds_id, "uid": seed_user_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO processing_jobs (id, dataset_id, user_id, job_type, status) VALUES "
                    "(:j1, :did, :uid, 'ingestion', 'pending'), "
                    "(:j2, :did, :uid, 'dataset_sync', 'completed'), "
                    "(:j3, :did, :uid, 'ingestion', 'failed')"
                ),
                {
                    "j1": legacy_pending_id,
                    "j2": legacy_completed_id,
                    "j3": legacy_failed_id,
                    "did": seed_ds_id,
                    "uid": seed_user_id,
                },
            )

        # 1. Upgrade 0004 -> 0005 with non-empty legacy jobs & existing datasets
        await _alembic_async(settings.async_url, "upgrade", "0005_job_queue_schema")

        async with engine.connect() as conn:
            rev = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one()
            assert rev == "0005_job_queue_schema"

            # Verify all existing datasets + seeded dataset survived with safe D-02 defaults
            after_up_count = int(
                (await conn.execute(text("SELECT COUNT(*) FROM datasets"))).scalar_one()
            )
            assert after_up_count == baseline_ds_count + 1

            ds_row = (
                await conn.execute(
                    text(
                        "SELECT indexing_status, active_vector_version, storage_state "
                        "FROM datasets WHERE id = :did"
                    ),
                    {"did": seed_ds_id},
                )
            ).one()
            assert ds_row == ("PENDING", None, "AVAILABLE")

            # Verify legacy jobs survived with D-04 defaults
            pj_rows = {
                r[0]: r[1:]
                for r in (
                    await conn.execute(
                        text(
                            "SELECT id, status, claim_epoch, attempt_count, max_attempts, "
                            "shutdown_yield_count, locked_by, completed_at "
                            "FROM processing_jobs WHERE dataset_id = :did"
                        ),
                        {"did": seed_ds_id},
                    )
                ).fetchall()
            }
            assert pj_rows[legacy_pending_id] == ("pending", 0, 0, 4, 0, None, None)
            assert pj_rows[legacy_completed_id] == ("completed", 0, 0, 4, 0, None, None)
            assert pj_rows[legacy_failed_id] == ("failed", 0, 0, 4, 0, None, None)

        # 2. Downgrade 0005 -> 0004 and verify all 0004 schema & rows are restored cleanly
        await _alembic_async(settings.async_url, "downgrade", "0004_ml_models")

        async with engine.connect() as conn:
            rev_down = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one()
            assert rev_down == "0004_ml_models"

            # Verify 0005 columns removed from datasets and processing_jobs
            ds_cols = {
                r[0]
                for r in (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = 'public' AND table_name = 'datasets'"
                        )
                    )
                ).fetchall()
            }
            assert "indexing_status" not in ds_cols
            assert "active_vector_version" not in ds_cols
            assert "storage_state" not in ds_cols

            pj_cols = {
                r[0]
                for r in (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = 'public' AND table_name = 'processing_jobs'"
                        )
                    )
                ).fetchall()
            }
            assert "claim_epoch" not in pj_cols
            assert "lease_expires_at" not in pj_cols

            # Verify user_id nullable restored and single-column dataset FK restored
            pj_user_nullable = (
                await conn.execute(
                    text(
                        "SELECT is_nullable FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'processing_jobs' "
                        "AND column_name = 'user_id'"
                    )
                )
            ).scalar_one()
            assert pj_user_nullable == "YES"

            restored_fk = (
                await conn.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = 'processing_jobs'::regclass AND contype = 'f'"
                    )
                )
            ).scalars().all()
            assert "fk_processing_jobs_dataset_id_datasets" in restored_fk
            assert "fk_processing_jobs_user_dataset_datasets" not in restored_fk

            # Verify all pre-existing datasets + legacy jobs survived downgrade intact
            after_down_ds = int(
                (await conn.execute(text("SELECT COUNT(*) FROM datasets"))).scalar_one()
            )
            assert after_down_ds == baseline_ds_count + 1

            after_down_jobs = int(
                (
                    await conn.execute(
                        text("SELECT COUNT(*) FROM processing_jobs WHERE dataset_id = :did"),
                        {"did": seed_ds_id},
                    )
                ).scalar_one()
            )
            assert after_down_jobs == 3

        # 3. Re-upgrade 0004 -> 0005 cleanly
        await _alembic_async(settings.async_url, "upgrade", "0005_job_queue_schema")

        async with engine.connect() as conn:
            rev_reup = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one()
            assert rev_reup == "0005_job_queue_schema"
            after_reup_ds = int(
                (await conn.execute(text("SELECT COUNT(*) FROM datasets"))).scalar_one()
            )
            assert after_reup_ds == baseline_ds_count + 1
    finally:
        # Ensure DB is at head and clean up seeded fixture rows + tombstone
        await _alembic_async(settings.async_url, "upgrade", "head")
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM processing_jobs WHERE dataset_id = :did"),
                {"did": seed_ds_id},
            )
            await conn.execute(
                text("DELETE FROM datasets WHERE id = :did"),
                {"did": seed_ds_id},
            )
            await conn.execute(
                text("DELETE FROM dataset_storage_tombstones WHERE dataset_id = :did"),
                {"did": seed_ds_id},
            )
            await conn.execute(
                text("DELETE FROM users WHERE id = :uid"),
                {"uid": seed_user_id},
            )
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_pg_migration_0005_fails_closed_on_legacy_violations():
    """Verify Migration 0005 aborts fail-closed without mutating rows when D-03/D-01 violations exist."""
    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health["status"] != "connected":
        pytest.skip(f"Live PostgreSQL datalens_test not reachable at {settings.safe_url}")

    engine = create_async_engine(settings.async_url, echo=False)
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    ds_owned = uuid.uuid4()
    ds_unowned = uuid.uuid4()

    try:
        await _assert_live_datalens_test(engine)
        await _alembic_async(settings.async_url, "downgrade", "0004_ml_models")

        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, is_active, is_verified) VALUES "
                    "(:ua, :ea, true, true), (:ub, :eb, true, true)"
                ),
                {
                    "ua": user_a,
                    "ea": f"fc_a_{user_a.hex[:8]}@datalens.ai",
                    "ub": user_b,
                    "eb": f"fc_b_{user_b.hex[:8]}@datalens.ai",
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO datasets (id, user_id, filename, file_size_bytes) VALUES "
                    "(:d1, :ua, 'owned.csv', 100), (:d2, NULL, 'unowned.csv', 100)"
                ),
                {"d1": ds_owned, "d2": ds_unowned, "ua": user_a},
            )

        scenarios = [
            (
                "null_job_user_id=1",
                [(uuid.uuid4(), ds_owned, None, "ingestion", "pending")],
            ),
            (
                "unowned_parent_dataset=1",
                [(uuid.uuid4(), ds_unowned, user_a, "ingestion", "pending")],
            ),
            (
                "cross_tenant_owner_mismatch=1",
                [(uuid.uuid4(), ds_owned, user_b, "ingestion", "pending")],
            ),
            (
                "duplicate_active_vector_datasets=1",
                [
                    (uuid.uuid4(), ds_owned, user_a, "ingestion", "pending"),
                    (uuid.uuid4(), ds_owned, user_a, "vector_rebuild", "pending"),
                ],
            ),
            (
                "duplicate_active_non_vector_pairs=1",
                [
                    (uuid.uuid4(), ds_owned, user_a, "ml_training", "pending"),
                    (uuid.uuid4(), ds_owned, user_a, "ml_training", "pending"),
                ],
            ),
            (
                "invalid_status=1",
                [(uuid.uuid4(), ds_owned, user_a, "ingestion", "queued")],
            ),
            (
                "blank_job_type=1",
                [(uuid.uuid4(), ds_owned, user_a, "   ", "pending")],
            ),
            (
                "legacy_processing_without_lease_metadata=1",
                [(uuid.uuid4(), ds_owned, user_a, "ingestion", "processing")],
            ),
        ]

        for expected_token, rows in scenarios:
            async with engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM processing_jobs WHERE dataset_id IN (:d1, :d2)"),
                    {"d1": ds_owned, "d2": ds_unowned},
                )
                for jid, did, uid, jtype, status in rows:
                    await conn.execute(
                        text(
                            "INSERT INTO processing_jobs (id, dataset_id, user_id, job_type, status) "
                            "VALUES (:jid, :did, :uid, :jtype, :status)"
                        ),
                        {
                            "jid": jid,
                            "did": did,
                            "uid": uid,
                            "jtype": jtype,
                            "status": status,
                        },
                    )

            with pytest.raises(RuntimeError) as exc_info:
                await _alembic_async(settings.async_url, "upgrade", "head")

            err_msg = str(exc_info.value)
            assert expected_token in err_msg, f"Expected {expected_token!r} in {err_msg!r}"

            # Confirm Alembic stayed at 0004_ml_models and zero rows were deleted/modified
            async with engine.connect() as conn:
                rev = (
                    await conn.execute(text("SELECT version_num FROM alembic_version"))
                ).scalar_one()
                assert rev == "0004_ml_models"
                surviving = int(
                    (
                        await conn.execute(
                            text(
                                "SELECT COUNT(*) FROM processing_jobs "
                                "WHERE dataset_id IN (:d1, :d2)"
                            ),
                            {"d1": ds_owned, "d2": ds_unowned},
                        )
                    ).scalar_one()
                )
                assert surviving == len(rows)

        # Clean violating rows and verify upgrade now succeeds cleanly
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM processing_jobs WHERE dataset_id IN (:d1, :d2)"),
                {"d1": ds_owned, "d2": ds_unowned},
            )
        await _alembic_async(settings.async_url, "upgrade", "head")
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM processing_jobs WHERE dataset_id IN (:d1, :d2)"),
                {"d1": ds_owned, "d2": ds_unowned},
            )
        await _alembic_async(settings.async_url, "upgrade", "head")
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM datasets WHERE id IN (:d1, :d2)"),
                {"d1": ds_owned, "d2": ds_unowned},
            )
            await conn.execute(
                text("DELETE FROM dataset_storage_tombstones WHERE dataset_id IN (:d1, :d2)"),
                {"d1": ds_owned, "d2": ds_unowned},
            )
            await conn.execute(
                text("DELETE FROM users WHERE id IN (:ua, :ub)"),
                {"ua": user_a, "ub": user_b},
            )
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_pg_catalog_parity_constraints_partial_uniques_and_explain(
    pg_test_session: AsyncSession,
):
    """Verify live PG catalogs, runtime enforcement of FKs/CHECKs/partial uniques, and EXPLAIN plans."""
    created_users: list[uuid.UUID] = []
    created_datasets: list[uuid.UUID] = []

    try:
        # 1. Verify PG catalog parity for constraints and indexes
        ds_checks = {
            r[0]
            for r in (
                await pg_test_session.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = 'datasets'::regclass AND contype = 'c'"
                    )
                )
            ).fetchall()
        }
        assert {
            "ck_datasets_indexing_status_valid",
            "ck_datasets_storage_state_valid",
            "ck_datasets_active_vector_version_non_empty",
        }.issubset(ds_checks)

        pj_checks = {
            r[0]
            for r in (
                await pg_test_session.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = 'processing_jobs'::regclass AND contype = 'c'"
                    )
                )
            ).fetchall()
        }
        assert {
            "ck_processing_jobs_status_valid",
            "ck_processing_jobs_job_type_non_empty",
            "ck_processing_jobs_counters_valid",
            "ck_processing_jobs_lease_coherence",
            "ck_processing_jobs_pending_completed_at_null",
        }.issubset(pj_checks)

        pj_fks = {
            r[0]
            for r in (
                await pg_test_session.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = 'processing_jobs'::regclass AND contype = 'f'"
                    )
                )
            ).fetchall()
        }
        assert pj_fks == {
            "fk_processing_jobs_user_id_users",
            "fk_processing_jobs_user_dataset_datasets",
        }

        pj_indexes = {
            r[0]: r[1]
            for r in (
                await pg_test_session.execute(
                    text(
                        "SELECT indexname, indexdef FROM pg_indexes "
                        "WHERE schemaname = 'public' AND tablename = 'processing_jobs'"
                    )
                )
            ).fetchall()
        }
        assert "uq_processing_jobs_active_vector_per_dataset" in pj_indexes
        assert "UNIQUE INDEX" in pj_indexes["uq_processing_jobs_active_vector_per_dataset"]
        assert "uq_processing_jobs_active_non_vector_per_dataset_type" in pj_indexes
        assert (
            "UNIQUE INDEX"
            in pj_indexes["uq_processing_jobs_active_non_vector_per_dataset_type"]
        )
        assert "ix_processing_jobs_pending_claim" in pj_indexes
        assert "ix_processing_jobs_processing_lease" in pj_indexes
        assert "ix_processing_jobs_user_id_dataset_id" in pj_indexes

        # 2. Seed two tenants & owned/unowned datasets
        user_a = User(email=f"pg2a_a_{uuid.uuid4().hex[:8]}@datalens.ai")
        user_b = User(email=f"pg2a_b_{uuid.uuid4().hex[:8]}@datalens.ai")
        pg_test_session.add_all([user_a, user_b])
        await pg_test_session.flush()
        created_users.extend([user_a.id, user_b.id])

        ds_a = Dataset(user_id=user_a.id, filename="pg2a_a.csv", file_size_bytes=512)
        ds_legacy = Dataset(user_id=None, filename="pg2a_legacy.csv", file_size_bytes=512)
        pg_test_session.add_all([ds_a, ds_legacy])
        await pg_test_session.commit()
        created_datasets.extend([ds_a.id, ds_legacy.id])

        user_a_id, user_b_id = user_a.id, user_b.id
        ds_a_id, ds_legacy_id = ds_a.id, ds_legacy.id

        # 3. Composite FK enforcement on live PostgreSQL
        pg_test_session.add(
            ProcessingJob(user_id=user_b_id, dataset_id=ds_a_id, job_type="ingestion")
        )
        with pytest.raises(IntegrityError) as cross_exc:
            await pg_test_session.commit()
        assert "fk_processing_jobs_user_dataset_datasets" in str(cross_exc.value)
        await pg_test_session.rollback()

        pg_test_session.add(
            ProcessingJob(user_id=user_a_id, dataset_id=ds_legacy_id, job_type="ingestion")
        )
        with pytest.raises(IntegrityError) as unowned_exc:
            await pg_test_session.commit()
        assert "fk_processing_jobs_user_dataset_datasets" in str(unowned_exc.value)
        await pg_test_session.rollback()

        pg_test_session.add(
            ProcessingJob(user_id=None, dataset_id=ds_a_id, job_type="ingestion")  # type: ignore[arg-type]
        )
        with pytest.raises(IntegrityError):
            await pg_test_session.commit()
        await pg_test_session.rollback()

        # 4. Partial unique indexes enforcement (exact index names verified in PG error)
        j_ingest = ProcessingJob(
            user_id=user_a_id, dataset_id=ds_a_id, job_type="ingestion", status="pending"
        )
        pg_test_session.add(j_ingest)
        await pg_test_session.commit()
        j_ingest_id = j_ingest.id

        # Concurrent vector_rebuild blocked by vector partial unique index
        pg_test_session.add(
            ProcessingJob(
                user_id=user_a_id,
                dataset_id=ds_a_id,
                job_type="vector_rebuild",
                status="pending",
            )
        )
        with pytest.raises(IntegrityError) as vec_exc:
            await pg_test_session.commit()
        assert "uq_processing_jobs_active_vector_per_dataset" in str(vec_exc.value)
        await pg_test_session.rollback()

        # Non-vector ml_training allowed concurrently
        j_ml = ProcessingJob(
            user_id=user_a_id, dataset_id=ds_a_id, job_type="ml_training", status="pending"
        )
        pg_test_session.add(j_ml)
        await pg_test_session.commit()

        # Duplicate active ml_training blocked by non-vector partial unique index
        pg_test_session.add(
            ProcessingJob(
                user_id=user_a_id,
                dataset_id=ds_a_id,
                job_type="ml_training",
                status="pending",
            )
        )
        with pytest.raises(IntegrityError) as nonvec_exc:
            await pg_test_session.commit()
        assert "uq_processing_jobs_active_non_vector_per_dataset_type" in str(
            nonvec_exc.value
        )
        await pg_test_session.rollback()

        # Completing j_ingest unblocks vector_rebuild
        now = datetime.now(timezone.utc)
        j_ingest_db = await pg_test_session.get(ProcessingJob, j_ingest_id)
        assert j_ingest_db is not None
        j_ingest_db.status = "completed"
        j_ingest_db.completed_at = now
        await pg_test_session.commit()

        j_rebuild = ProcessingJob(
            user_id=user_a_id,
            dataset_id=ds_a_id,
            job_type="vector_rebuild",
            status="processing",
            claim_epoch=1,
            attempt_count=1,
            locked_by="worker-pg-1",
            locked_at=now,
            lease_expires_at=now + timedelta(seconds=120),
            worker_heartbeat_at=now,
        )
        pg_test_session.add(j_rebuild)
        await pg_test_session.commit()

        # 5. EXPLAIN plan verification for D-05 partial indexes (force index eligibility check)
        await pg_test_session.execute(text("SET LOCAL enable_seqscan = off"))
        claim_plan = "\n".join(
            r[0]
            for r in (
                await pg_test_session.execute(
                    text(
                        "EXPLAIN SELECT id FROM processing_jobs "
                        "WHERE status = 'pending' AND job_type = 'ml_training' "
                        "AND available_at <= statement_timestamp() "
                        "ORDER BY available_at ASC, created_at ASC, id ASC "
                        "FOR UPDATE SKIP LOCKED LIMIT 1"
                    )
                )
            ).fetchall()
        )
        assert "ix_processing_jobs_pending_claim" in claim_plan, claim_plan

        lease_plan = "\n".join(
            r[0]
            for r in (
                await pg_test_session.execute(
                    text(
                        "EXPLAIN SELECT id FROM processing_jobs "
                        "WHERE status = 'processing' AND lease_expires_at IS NOT NULL "
                        "AND lease_expires_at <= statement_timestamp() "
                        "ORDER BY lease_expires_at ASC, id ASC "
                        "FOR UPDATE SKIP LOCKED LIMIT 50"
                    )
                )
            ).fetchall()
        )
        assert "ix_processing_jobs_processing_lease" in lease_plan, lease_plan
        await pg_test_session.rollback()

        # 6. Deleting dataset cascades processing_jobs AND preserves 0004 tombstone trigger
        ds_a_db = await pg_test_session.get(Dataset, ds_a_id)
        assert ds_a_db is not None
        await pg_test_session.delete(ds_a_db)
        await pg_test_session.commit()
        pg_test_session.expire_all()

        remaining_jobs = (
            await pg_test_session.execute(
                select(ProcessingJob).where(ProcessingJob.dataset_id == ds_a_id)
            )
        ).scalars().all()
        assert remaining_jobs == []

        tomb = await pg_test_session.get(DatasetStorageTombstone, ds_a_id)
        assert tomb is not None
        assert tomb.user_id == user_a_id
    finally:
        await pg_test_session.rollback()
        if created_datasets:
            await pg_test_session.execute(
                text("DELETE FROM processing_jobs WHERE dataset_id = ANY(:dids)"),
                {"dids": created_datasets},
            )
            await pg_test_session.execute(
                text("DELETE FROM dataset_storage_tombstones WHERE dataset_id = ANY(:dids)"),
                {"dids": created_datasets},
            )
            await pg_test_session.execute(
                text("DELETE FROM datasets WHERE id = ANY(:dids)"),
                {"dids": created_datasets},
            )
            await pg_test_session.execute(
                text("DELETE FROM dataset_storage_tombstones WHERE dataset_id = ANY(:dids)"),
                {"dids": created_datasets},
            )
        if created_users:
            await pg_test_session.execute(
                text("DELETE FROM users WHERE id = ANY(:uids)"),
                {"uids": created_users},
            )
        await pg_test_session.commit()
