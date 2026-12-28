"""Comprehensive Deterministic STLC Test Suite for Step 2B:
JobQueueService + DELETE /datasets/{id} Lock 2001 Alignment.

Covers Phase 08, Mission 03, Step 2B (Decisions D-01 through D-08):
1. Unit Tests:
   - Job type allowlist enforcement (D-01).
   - Input & JobQueueConfig validation.
   - Retryable vs. permanent error classification & credential redaction.
   - Configurable retry backoff computation.
   - ClaimedJob version format (v_{hex}_e{epoch} <= 64 chars) & monotonic self-fence.
   - Strict separation between queue-owned (session_factory) and caller-owned (db) ops.
2. Live PostgreSQL Integration Tests (STRICTLY `datalens_test` ONLY):
   - Concurrent `claim_next_job` with `FOR UPDATE SKIP LOCKED` (disjoint claims).
   - Strict FIFO ordering by `(available_at ASC, created_at ASC, id ASC)`.
   - Atomic `claim_epoch` + `attempt_count` + lease field updates.
   - Heartbeat renewal & stale/wrong-owner/expired rejection.
   - Lease expiry after a row-lock wait (Non-Modifying Rollback EPQ Defense!).
   - `fail_or_retry_job`: retry backoff, permanent failure, attempt exhaustion,
     separated TX2 `datasets.indexing_status = 'FAILED'` only when `active_vector_version IS NULL`.
   - `yield_job_for_shutdown`: attempt refund up to `max_yields`, terminal failure at cap,
     fail-closed on expired lease (zero refund).
   - `sweep_expired_leases`: concurrent `SKIP LOCKED` sweepers, disjoint reclaim,
     `claim_epoch` advancement, separated TX2 sync, idempotent repeat sweep.
   - D-01 partial unique index enforcement & SAVEPOINT recovery in `enqueue_job`
     across `ingestion`, `vector_rebuild`, and `ml_training`.
   - D-08 Option B+C: `READ COMMITTED` enforcement (caller fails closed on `REPEATABLE READ`
     & `SERIALIZABLE`; queue-owned ops enforce `READ COMMITTED` even on non-RC engine).
   - Caller-owned operations NEVER commit, rollback, or close the caller's session.
   - `complete_ml_training_job` with real `ModelRegistry` + pre-saved artifact:
     valid lease commits both atomically; stale lease rolls back inner SAVEPOINT (0 MLModels).
3. V-03 Mandatory Dual-Connection Concurrency Barrier Tests (zero `time.sleep()` sync):
   - V-03 Test 1: Stale worker completion blocked after lease expiry & sweep.
   - V-03 Test 2A: DELETE holds Lock 2001 first -> Publisher contends (`pg_locks` verified) ->
     DELETE commits -> Publisher wakes up and returns `rowcount == 0` without resurrection.
   - V-03 Test 2B: Publisher holds Lock 2001 first -> Live `DELETE /datasets/{id}` HTTP endpoint
     contends (`pg_locks` verified) -> Publisher commits -> DELETE completes cleanly (`200 OK`).
4. Live API Integration Tests (`DELETE /datasets/{id}` on `datalens_test`):
   - Valid delete (`200 OK`), cascading `processing_jobs`, `DatasetStorageTombstone` persisted,
     consolidated single vector deletion (zero duplicate calls).
   - Invalid UUID (`404`), missing UUID (`404`), cross-tenant delete (`404`, non-disclosure).
   - PostgreSQL commit and Lock 2001 release strictly precede physical cleanup.
   - Post-commit physical cleanup failure still returns `200 OK` with committed logical delete
     and persisted tombstone.
5. Natural PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` query verification (no `enable_seqscan = off`).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Optional, Set, Tuple
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import httpx
import numpy as np
import pandas as pd
import pytest
import pytest_asyncio
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import delete, event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app import app, get_dataset_manager, get_optional_db_session
from routes.auth import get_current_verified_user
from dataset_manager import DatasetManager, InMemoryStorageEngine
from db.base import Base
from db.config import DatabaseSettings, db_settings
from db.locks import LockHelper, LockMode
from db.models import Dataset, DatasetStorageTombstone, MLModel, ProcessingJob, User
from db.session import check_db_health
from services.ml import (
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ModelArtifactMetadata,
    ModelArtifactMismatchError,
    ModelRegistry,
    ModelSlotConflictError,
    ModelStorageEngine,
    ProblemType,
    StorageSecurityError,
)
from services.queue.job_queue import (
    _MAX_CLAIM_EPOCH,
    _MAX_SHUTDOWN_YIELDS,
    VECTOR_JOB_TYPES,
    VectorReconciliationResult,
    _extract_pg_integrity_metadata,
    _is_active_job_duplicate_integrity_error,
    _validate_claim_epoch,
    _validate_max_yields,
    _validate_staged_vector_version,
)
from services.queue import (
    ActivationResult,
    ClaimedJob,
    CompletionResult,
    DatasetOwnershipError,
    DuplicateActiveJobError,
    FailureResult,
    HeartbeatResult,
    InvalidJobRequestError,
    IsolationLevelError,
    JobQueueConfig,
    JobQueueService,
    JobStatus,
    JobType,
    MLTrainingCompletionResult,
    SweepResult,
    UnsupportedJobTypeError,
    YieldResult,
    classify_job_error,
    compute_retry_backoff_seconds,
    sanitize_error_message,
)


# ---------------------------------------------------------------------------
# Strict Isolated Database Gate: datalens_test ONLY (NEVER datalens_dev)
# ---------------------------------------------------------------------------


def _resolve_isolated_pg_test_url() -> str:
    """Resolve isolated PostgreSQL test database URL (strictly datalens_test)."""
    explicit = os.getenv("DATABASE_TEST_URL")
    if explicit:
        if explicit.rstrip("/").lower().endswith("/datalens_dev"):
            raise RuntimeError("CRITICAL: Refusing to run Step 2B tests against datalens_dev!")
        return explicit

    if db_settings.async_url and "/" in db_settings.async_url:
        base_url = db_settings.async_url.rsplit("/", 1)[0]
        return f"{base_url}/datalens_test"
    return "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"


PG_TEST_URL = _resolve_isolated_pg_test_url()


async def _assert_live_datalens_test(engine: AsyncEngine) -> None:
    """Independently verify live database identity is strictly datalens_test."""
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT current_database(), "
                    "current_setting('transaction_read_only'), "
                    "current_setting('default_transaction_isolation')"
                )
            )
        ).one()
    assert row[0] == "datalens_test", f"Refusing test against unexpected DB: {row[0]}"
    assert row[1] == "off", f"Expected writable session on datalens_test, got {row[1]}"
    assert row[2].lower() == "read committed", (
        f"Expected READ COMMITTED default isolation on datalens_test, got {row[2]}"
    )


async def _wait_for_pg_condition(
    engine: AsyncEngine,
    sql: str,
    params: Dict[str, Any],
    *,
    timeout: float = 5.0,
) -> Any:
    """Deterministically poll a PostgreSQL catalog/clock predicate until truthy (no blind sleep)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        async with engine.connect() as conn:
            val = (await conn.execute(text(sql), params)).scalar_one_or_none()
        if val:
            return val
        if loop.time() >= deadline:
            raise TimeoutError(f"PostgreSQL condition did not become true within {timeout}s: {sql}")
        await asyncio.sleep(0.01)


async def _wait_for_advisory_lock_waiter(
    engine: AsyncEngine,
    *,
    classid: int,
    key_str: str,
    timeout: float = 5.0,
) -> int:
    """Deterministically confirm a backend PID is blocked waiting on LockHelper advisory lock."""
    return int(
        await _wait_for_pg_condition(
            engine,
            "SELECT pid FROM pg_locks "
            "WHERE locktype = 'advisory' "
            "  AND classid = :classid "
            "  AND objid::bigint = ("
            "      CASE WHEN hashtext(:key_str) < 0 "
            "           THEN hashtext(:key_str)::bigint + 4294967296 "
            "           ELSE hashtext(:key_str)::bigint END"
            "  ) "
            "  AND granted = false "
            "LIMIT 1",
            {"classid": int(classid), "key_str": key_str},
            timeout=timeout,
        )
    )


async def _wait_for_row_lock_waiter(
    engine: AsyncEngine,
    *,
    blocker_pid: int,
    timeout: float = 5.0,
) -> int:
    """Deterministically confirm a backend PID is blocked waiting on blocker_pid's row lock."""
    return int(
        await _wait_for_pg_condition(
            engine,
            "SELECT pid FROM pg_stat_activity "
            "WHERE pid <> :blocker_pid "
            "  AND datname = current_database() "
            "  AND :blocker_pid = ANY(pg_blocking_pids(pid)) "
            "LIMIT 1",
            {"blocker_pid": blocker_pid},
            timeout=timeout,
        )
    )


async def _wait_until_pg_clock_past(
    engine: AsyncEngine,
    target_ts: datetime,
    *,
    timeout: float = 5.0,
) -> None:
    """Wait deterministically until PostgreSQL's own `clock_timestamp()` strictly exceeds `target_ts`."""
    await _wait_for_pg_condition(
        engine,
        "SELECT clock_timestamp() > :target_ts",
        {"target_ts": target_ts},
        timeout=timeout,
    )


class _TestFixtureTracker:
    """Tracks every test-created User, Dataset, ProcessingJob, MLModel, and Tombstone for strict cleanup."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory
        self.user_ids: List[uuid.UUID] = []
        self.dataset_ids: List[uuid.UUID] = []
        self.job_ids: List[uuid.UUID] = []
        self.model_ids: List[uuid.UUID] = []

    async def create_user(self, *, label: str = "u") -> User:
        uid = uuid.uuid4()
        email = f"step2b_{label}_{uid.hex[:12]}@test.datalens.local"
        user = User(
            id=uid,
            email=email,
            password_hash="$2b$12$step2btestdummyhash0000000000000000000000000000000000",
            is_verified=True,
            is_active=True,
            role="user",
        )
        async with self.factory() as db:
            db.add(user)
            await db.commit()
        self.user_ids.append(uid)
        return user

    async def create_dataset(
        self,
        user_id: uuid.UUID,
        *,
        name: str = "step2b_dataset.csv",
        indexing_status: str = "PENDING",
        active_vector_version: Optional[str] = None,
        storage_state: str = "AVAILABLE",
    ) -> Dataset:
        did = uuid.uuid4()
        ds = Dataset(
            id=did,
            user_id=user_id,
            filename=name,
            file_size_bytes=256,
            row_count=10,
            column_count=2,
            indexing_status=indexing_status,
            active_vector_version=active_vector_version,
            storage_state=storage_state,
        )
        async with self.factory() as db:
            db.add(ds)
            await db.commit()
        self.dataset_ids.append(did)
        return ds

    async def cleanup(self) -> None:
        async with self.factory() as db:
            await db.execute(text("SET LOCAL lock_timeout = '5000ms'"))
            await db.execute(text("SET LOCAL statement_timeout = '5000ms'"))
            if self.model_ids:
                await db.execute(delete(MLModel).where(MLModel.id.in_(self.model_ids)))
            if self.job_ids:
                await db.execute(delete(ProcessingJob).where(ProcessingJob.id.in_(self.job_ids)))
            if self.dataset_ids:
                await db.execute(
                    delete(ProcessingJob).where(ProcessingJob.dataset_id.in_(self.dataset_ids))
                )
                await db.execute(delete(MLModel).where(MLModel.dataset_id.in_(self.dataset_ids)))
                await db.execute(delete(Dataset).where(Dataset.id.in_(self.dataset_ids)))
                # Clean tombstones generated by Migration 0004 AFTER DELETE trigger
                await db.execute(
                    delete(DatasetStorageTombstone).where(
                        DatasetStorageTombstone.dataset_id.in_(self.dataset_ids)
                    )
                )
            if self.user_ids:
                await db.execute(
                    delete(DatasetStorageTombstone).where(
                        DatasetStorageTombstone.user_id.in_(self.user_ids)
                    )
                )
                await db.execute(delete(User).where(User.id.in_(self.user_ids)))
            await db.commit()


@pytest_asyncio.fixture
async def pg_env() -> AsyncGenerator[Tuple[AsyncEngine, async_sessionmaker[AsyncSession], _TestFixtureTracker], None]:
    """Provide an isolated PostgreSQL pool, session_factory, and strict cleanup tracker on datalens_test."""
    assert not PG_TEST_URL.rstrip("/").lower().endswith("/datalens_dev")
    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health["status"] != "connected":
        pytest.skip(f"Live PostgreSQL datalens_test not reachable at {settings.safe_url}")

    engine = create_async_engine(
        settings.async_url,
        pool_size=8,
        max_overflow=8,
        pool_pre_ping=True,
        echo=False,
    )
    tracker: Optional[_TestFixtureTracker] = None
    try:
        await _assert_live_datalens_test(engine)
        factory = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        tracker = _TestFixtureTracker(factory)
        yield engine, factory, tracker
    finally:
        if tracker is not None:
            await tracker.cleanup()
        await engine.dispose()


def _make_fitted_pipeline() -> Pipeline:
    pipeline = Pipeline(
        [
            ("preprocessor", ColumnTransformer([("num", StandardScaler(), ["x1", "x2"])])),
            ("estimator", Ridge(alpha=1.0, random_state=42)),
        ]
    )
    df = pd.DataFrame({"x1": [1.0, 2.0, 3.0, 4.0], "x2": [10.0, 20.0, 30.0, 40.0]})
    y = np.array([2.0, 4.0, 6.0, 8.0])
    pipeline.fit(df, y)
    return pipeline


# ===========================================================================
# SECTION 1: UNIT TESTS
# ===========================================================================


class TestJobQueueUnitContracts:
    """Unit tests covering D-01/D-04/D-08 contracts without requiring DB connections."""

    def test_job_type_allowlist_enforcement(self):
        svc = JobQueueService()
        assert svc._validate_job_type("ingestion") == "ingestion"
        assert svc._validate_job_type("vector_rebuild") == "vector_rebuild"
        assert svc._validate_job_type("ml_training") == "ml_training"
        assert svc._validate_job_type(JobType.INGESTION) == "ingestion"
        assert svc._validate_job_type("  ml_training  ") == "ml_training"

        for bad in ("", "   ", "unknown_job", "drop_table", "EMBEDDING", 123, None):
            with pytest.raises(UnsupportedJobTypeError):
                svc._validate_job_type(bad)  # type: ignore[arg-type]

        # Sequence validation rejects bare strings and empty lists
        assert set(svc._validate_job_types(None)) == {"ingestion", "vector_rebuild", "ml_training"}
        assert svc._validate_job_types(["ingestion", JobType.INGESTION]) == ["ingestion"]
        with pytest.raises(InvalidJobRequestError):
            svc._validate_job_types("ingestion")  # type: ignore[arg-type]
        with pytest.raises(InvalidJobRequestError):
            svc._validate_job_types([])
        with pytest.raises(UnsupportedJobTypeError):
            svc._validate_job_types(["ingestion", "invalid_type"])

    def test_config_validation_and_configurable_defaults(self):
        cfg = JobQueueConfig()
        assert cfg.lease_duration_seconds == 120.0
        assert cfg.heartbeat_interval_seconds == 20.0
        assert cfg.self_fence_margin_seconds == 30.0
        assert cfg.lock_timeout_ms == 5000
        assert cfg.statement_timeout_ms == 5000
        assert cfg.default_max_attempts == 4
        assert cfg.retry_backoff_seconds == (30.0, 60.0, 120.0)
        assert cfg.max_shutdown_yields == 5

        # Custom configurable policy
        custom = JobQueueConfig(
            lease_duration_seconds=60.0,
            heartbeat_interval_seconds=10.0,
            self_fence_margin_seconds=15.0,
            default_max_attempts=3,
            retry_backoff_seconds=(5.0, 15.0),
            max_shutdown_yields=2,
        )
        assert custom.retry_backoff_seconds == (5.0, 15.0)

        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(lease_duration_seconds=0)
        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(lease_duration_seconds=30.0, self_fence_margin_seconds=30.0)
        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(default_max_attempts=0)
        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(retry_backoff_seconds=())
        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(retry_backoff_seconds=(-1.0,))
        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(max_shutdown_yields=-1)
        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(
                allowed_job_types=frozenset({"ml_training"}),
                vector_job_types=frozenset({"ingestion"}),
            )

    def test_error_classification_and_secret_redaction(self):
        # Explicit override takes precedence
        c_explicit = classify_job_error(TimeoutError("net"), permanent=True)
        assert c_explicit.permanent is True
        assert c_explicit.category == "explicit_permanent"

        c_explicit_retry = classify_job_error(ValueError("bad"), permanent=False)
        assert c_explicit_retry.permanent is False
        assert c_explicit_retry.category == "explicit_retryable"

        # Retryable exceptions
        for err in (TimeoutError("t"), asyncio.TimeoutError(), ConnectionError("reset"), OSError("io")):
            c = classify_job_error(err)
            assert c.permanent is False, f"{type(err).__name__} should be retryable"

        # Permanent domain/validation exceptions
        for err in (
            ValueError("schema"),
            PermissionError("denied"),
            DatasetOwnershipError("missing"),
            ArtifactIntegrityError("corrupt"),
            StorageSecurityError("traversal"),
            ModelSlotConflictError("conflict"),
        ):
            c = classify_job_error(err)
            assert c.permanent is True, f"{type(err).__name__} should be permanent"

        # Generic unknown exception defaults conservatively to retryable (bounded by max_attempts)
        c_rt = classify_job_error(RuntimeError("transient blip"))
        assert c_rt.permanent is False

        # Secret redaction & length bounding
        raw = "Failed connecting to postgresql+asyncpg://app:SuperSecret99@localhost:5432/db Bearer eyJhbGci.token.sig\x00"
        sanitized = sanitize_error_message(raw)
        assert sanitized is not None
        assert "SuperSecret99" not in sanitized
        assert "eyJhbGci.token.sig" not in sanitized
        assert "\x00" not in sanitized
        assert "postgresql+asyncpg://app:***@localhost:5432/db" in sanitized
        assert "Bearer ***" in sanitized

        long_msg = "x" * 2500
        bounded = sanitize_error_message(long_msg)
        assert bounded is not None and len(bounded) == 2000 and bounded.endswith("...")

    def test_backoff_calculation(self):
        assert compute_retry_backoff_seconds(1) == 30.0
        assert compute_retry_backoff_seconds(2) == 60.0
        assert compute_retry_backoff_seconds(3) == 120.0
        assert compute_retry_backoff_seconds(4) == 120.0  # clamped
        assert compute_retry_backoff_seconds(99) == 120.0
        assert compute_retry_backoff_seconds(0) == 30.0
        assert compute_retry_backoff_seconds(2, (5.0, 12.5, 40.0)) == 12.5
        with pytest.raises(InvalidJobRequestError):
            compute_retry_backoff_seconds(1, ())

    def test_claimed_job_version_format_and_self_fence(self):
        now = datetime.now(timezone.utc)
        jid = uuid.uuid4()
        claimed = ClaimedJob(
            id=jid,
            dataset_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            job_type="ingestion",
            status="processing",
            claim_epoch=7,
            attempt_count=1,
            max_attempts=4,
            shutdown_yield_count=0,
            available_at=now,
            locked_by="worker-1",
            locked_at=now,
            lease_expires_at=now + timedelta(seconds=120),
            worker_heartbeat_at=now,
            metadata_payload=None,
            created_at=now,
            updated_at=now,
            server_now=now,
            claimed_at_monotonic=1000.0,
            lease_duration_seconds=120.0,
            self_fence_margin_seconds=30.0,
        )
        assert claimed.staged_vector_version == f"v_{jid.hex}_e7"
        assert len(claimed.staged_vector_version) <= 64
        assert claimed.remaining_local_lease_seconds(1050.0) == pytest.approx(70.0)
        assert claimed.should_self_fence(1089.9) is False
        assert claimed.should_self_fence(1090.0) is True
        assert claimed.should_self_fence(1125.0) is True

    @pytest.mark.asyncio
    async def test_session_ownership_and_input_validation_guards(self):
        # Queue-owned ops reject missing session_factory
        svc_no_factory = JobQueueService(session_factory=None)
        with pytest.raises(InvalidJobRequestError, match="session_factory"):
            await svc_no_factory.claim_next_job(worker_id="w-1")
        with pytest.raises(InvalidJobRequestError, match="session_factory"):
            await svc_no_factory.heartbeat_job(job_id=uuid.uuid4(), worker_id="w-1", claim_epoch=1)
        with pytest.raises(InvalidJobRequestError, match="session_factory"):
            await svc_no_factory.fail_or_retry_job(job_id=uuid.uuid4(), worker_id="w-1", claim_epoch=1)
        with pytest.raises(InvalidJobRequestError, match="session_factory"):
            await svc_no_factory.yield_job_for_shutdown(
                job_id=uuid.uuid4(), worker_id="w-1", claim_epoch=1
            )
        with pytest.raises(InvalidJobRequestError, match="session_factory"):
            await svc_no_factory.sweep_expired_leases()

        # Input validations fail fast before opening DB
        with pytest.raises(InvalidJobRequestError):
            await svc_no_factory.claim_next_job(worker_id="   ")
        with pytest.raises(InvalidJobRequestError):
            await svc_no_factory.claim_next_job(worker_id="w" * 129)
        with pytest.raises(InvalidJobRequestError):
            await svc_no_factory.heartbeat_job(job_id="not-a-uuid", worker_id="w-1", claim_epoch=1)
        with pytest.raises(InvalidJobRequestError):
            await svc_no_factory.heartbeat_job(job_id=uuid.uuid4(), worker_id="w-1", claim_epoch=0)
        with pytest.raises(InvalidJobRequestError):
            await svc_no_factory.heartbeat_job(job_id=uuid.uuid4(), worker_id="w-1", claim_epoch=True)  # type: ignore[arg-type]
        with pytest.raises(InvalidJobRequestError):
            await svc_no_factory.sweep_expired_leases(batch_size=0)
        with pytest.raises(InvalidJobRequestError):
            await svc_no_factory.yield_job_for_shutdown(
                job_id=uuid.uuid4(), worker_id="w-1", claim_epoch=1, max_yields=-1
            )

        # Caller-owned ops reject db=None and live model object
        with pytest.raises(InvalidJobRequestError):
            await svc_no_factory.enqueue_job(
                None,  # type: ignore[arg-type]
                user_id=uuid.uuid4(),
                dataset_id=uuid.uuid4(),
                job_type="ingestion",
            )
        with pytest.raises(InvalidJobRequestError):
            await svc_no_factory.complete_job(
                None,  # type: ignore[arg-type]
                job_id=uuid.uuid4(),
                worker_id="w-1",
                claim_epoch=1,
            )
        with pytest.raises(InvalidJobRequestError, match="pre-saved"):
            await svc_no_factory.complete_ml_training_job(
                MagicMock(),
                registry=MagicMock(),
                job_id=uuid.uuid4(),
                dataset_id=uuid.uuid4(),
                user_id=uuid.uuid4(),
                worker_id="w-1",
                claim_epoch=1,
                register_model_kwargs={"model": object()},
            )
        fake_tr = MagicMock()
        fake_tr.fitted_pipeline = object()
        with pytest.raises(InvalidJobRequestError, match="pre-saved"):
            await svc_no_factory.complete_ml_training_job(
                MagicMock(),
                registry=MagicMock(),
                job_id=uuid.uuid4(),
                dataset_id=uuid.uuid4(),
                user_id=uuid.uuid4(),
                worker_id="w-1",
                claim_epoch=1,
                register_model_kwargs={"model": None, "training_result": fake_tr},
            )

    @pytest.mark.asyncio
    async def test_caller_owned_ops_never_call_commit_rollback_or_close(self):
        """Unit spy verifying caller-owned complete_job never calls commit/rollback/close."""
        mock_db = MagicMock()
        mock_db.bind = None
        mock_db.sync_session = None
        mock_result = MagicMock()
        mock_result.one_or_none.return_value = None
        mock_db.execute = AsyncMock(return_value=mock_result)
        mock_db.commit = AsyncMock()
        mock_db.rollback = AsyncMock()
        mock_db.close = AsyncMock()

        svc = JobQueueService()
        res = await svc.complete_job(
            mock_db,
            job_id=uuid.uuid4(),
            worker_id="w-1",
            claim_epoch=1,
        )
        assert res.completed is False and res.rowcount == 0
        mock_db.commit.assert_not_awaited()
        mock_db.rollback.assert_not_awaited()
        mock_db.close.assert_not_awaited()


# ===========================================================================
# SECTION 2: LIVE POSTGRESQL INTEGRATION TESTS (STRICTLY datalens_test)
# ===========================================================================


@pytest.mark.asyncio
async def test_pg_concurrent_claims_skip_locked_and_atomic_counters(pg_env):
    """Concurrent workers claim disjoint jobs with SKIP LOCKED; attempt_count & claim_epoch increment atomically."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="conc_claim")

    created_ids: Set[uuid.UUID] = set()
    async with factory() as db:
        for i in range(4):
            ds = await tracker.create_dataset(user.id, name=f"ds_{i}.csv")
            job = await svc.enqueue_job(
                db, user_id=user.id, dataset_id=ds.id, job_type="ingestion"
            )
            created_ids.add(job.id)
            tracker.job_ids.append(job.id)
        await db.commit()

    claimed_results = await asyncio.gather(
        *[
            svc.claim_next_job(worker_id=f"worker-{i}", job_types=["ingestion"])
            for i in range(4)
        ]
    )
    assert all(c is not None for c in claimed_results)
    claimed_ids = {c.id for c in claimed_results if c is not None}
    assert claimed_ids == created_ids  # 4 disjoint claims, 0 duplicates

    for c in claimed_results:
        assert c is not None
        assert c.status == JobStatus.PROCESSING.value
        assert c.claim_epoch == 1
        assert c.attempt_count == 1
        assert c.locked_by.startswith("worker-")
        assert c.locked_at is not None
        assert c.lease_expires_at > c.locked_at
        assert c.worker_heartbeat_at == c.locked_at
        assert c.staged_vector_version == f"v_{c.id.hex}_e1"

    # Queue is now empty for ingestion
    assert await svc.claim_next_job(worker_id="worker-extra", job_types=["ingestion"]) is None


@pytest.mark.asyncio
async def test_pg_claim_fifo_ordering_available_created_id(pg_env):
    """Verify claim ordering strictly follows (available_at ASC, created_at ASC, id ASC) and skips future available_at."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="fifo")
    datasets = [await tracker.create_dataset(user.id, name=f"fifo_{i}.csv") for i in range(5)]

    base_ts = datetime.now(timezone.utc) - timedelta(minutes=10)
    id_low = uuid.UUID("00000000-0000-4000-8000-000000000001")
    id_high = uuid.UUID("00000000-0000-4000-8000-000000000002")
    # Ensure unique UUIDs even if prior run left anything (use random prefix + deterministic tail)
    prefix = uuid.uuid4().hex[:24]
    id_low = uuid.UUID(f"{prefix}00000001")
    id_high = uuid.UUID(f"{prefix}00000002")

    j_earliest_avail = uuid.uuid4()
    j_same_avail_older = uuid.uuid4()
    j_future = uuid.uuid4()

    rows = [
        # 1st expected: earliest available_at even though created_at is newer
        (j_earliest_avail, datasets[0].id, base_ts, base_ts + timedelta(seconds=50)),
        # 2nd expected: later available_at, older created_at
        (j_same_avail_older, datasets[1].id, base_ts + timedelta(seconds=10), base_ts + timedelta(seconds=1)),
        # 3rd & 4th expected: identical available_at & created_at -> tie-broken by id ASC
        (id_high, datasets[2].id, base_ts + timedelta(seconds=10), base_ts + timedelta(seconds=20)),
        (id_low, datasets[3].id, base_ts + timedelta(seconds=10), base_ts + timedelta(seconds=20)),
        # Never claimed: future available_at
        (j_future, datasets[4].id, datetime.now(timezone.utc) + timedelta(hours=1), base_ts),
    ]
    tracker.job_ids.extend([r[0] for r in rows])

    async with factory() as db:
        for jid, did, avail_at, created_at in rows:
            await db.execute(
                text(
                    "INSERT INTO processing_jobs "
                    "(id, user_id, dataset_id, job_type, status, available_at, created_at, updated_at) "
                    "VALUES (:id, :uid, :did, 'ml_training', 'pending', :avail, :created, :created)"
                ),
                {"id": jid, "uid": user.id, "did": did, "avail": avail_at, "created": created_at},
            )
        await db.commit()

    claimed_order: List[uuid.UUID] = []
    for i in range(4):
        c = await svc.claim_next_job(worker_id=f"fifo-w-{i}", job_types=["ml_training"])
        assert c is not None
        claimed_order.append(c.id)

    assert claimed_order == [j_earliest_avail, j_same_avail_older, id_low, id_high]
    assert await svc.claim_next_job(worker_id="fifo-w-none", job_types=["ml_training"]) is None


@pytest.mark.asyncio
async def test_pg_heartbeat_success_and_stale_rejection(pg_env):
    """Heartbeat advances lease for active owner/epoch and fails closed for wrong owner/epoch/expired lease."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="hb")
    ds = await tracker.create_dataset(user.id)

    async with factory() as db:
        job = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.append(job.id)
        await db.commit()

    claimed = await svc.claim_next_job(worker_id="worker-hb", lease_duration_seconds=30.0)
    assert claimed is not None

    # Wrong worker_id -> rejected
    bad_worker = await svc.heartbeat_job(
        job_id=claimed.id, worker_id="worker-other", claim_epoch=claimed.claim_epoch
    )
    assert bad_worker.renewed is False and bad_worker.rowcount == 0

    # Wrong claim_epoch -> rejected
    bad_epoch = await svc.heartbeat_job(
        job_id=claimed.id, worker_id="worker-hb", claim_epoch=claimed.claim_epoch + 1
    )
    assert bad_epoch.renewed is False and bad_epoch.rowcount == 0

    # Valid renewal -> succeeds and extends lease
    ok = await svc.heartbeat_job(
        job_id=claimed.id,
        worker_id="worker-hb",
        claim_epoch=claimed.claim_epoch,
        lease_duration_seconds=120.0,
    )
    assert ok.renewed is True and ok.rowcount == 1
    assert ok.lease_expires_at is not None and ok.lease_expires_at > claimed.lease_expires_at

    # Force lease into the past deterministically (preserving ck_processing_jobs_lease_coherence) -> heartbeat must fail closed
    async with factory() as db:
        await db.execute(
            text(
                "UPDATE processing_jobs "
                "SET locked_at = clock_timestamp() - interval '30 seconds', "
                "    lease_expires_at = clock_timestamp() - interval '2 seconds' "
                "WHERE id = :jid"
            ),
            {"jid": claimed.id},
        )
        await db.commit()

    expired = await svc.heartbeat_job(
        job_id=claimed.id, worker_id="worker-hb", claim_epoch=claimed.claim_epoch
    )
    assert expired.renewed is False and expired.rowcount == 0


@pytest.mark.asyncio
async def test_pg_lease_expiry_after_row_lock_wait_non_modifying_rollback(pg_env):
    """Two-Phase Lock-First / Post-Lock clock_timestamp() defense against READ COMMITTED non-modifying rollback!

    Conn 2 locks the processing_jobs row FOR UPDATE while the lease is still valid;
    Worker A enters heartbeat_job (and then complete_job) and blocks waiting for the row lock.
    We wait deterministically until PostgreSQL's clock_timestamp() passes lease_expires_at,
    then Conn 2 executes ROLLBACK without modifying the row.
    Worker A MUST fail closed (rowcount == 0) in both operations!
    """
    engine, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="epq_rb")

    for op_name in ("heartbeat", "complete"):
        ds = await tracker.create_dataset(user.id, name=f"epq_{op_name}.csv")
        async with factory() as db:
            job = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
            tracker.job_ids.append(job.id)
            await db.commit()

        # Short 0.25s lease so PostgreSQL clock deterministically crosses expiry during lock wait
        claimed = await svc.claim_next_job(
            worker_id=f"w-{op_name}",
            job_types=["ingestion"],
            lease_duration_seconds=0.25,
        )
        assert claimed is not None and claimed.id == job.id

        lock_acquired = asyncio.Event()
        release_rollback = asyncio.Event()
        blocker_pid_holder: List[int] = []

        async def _blocker_conn() -> None:
            async with factory() as blocker_db:
                pid = int((await blocker_db.execute(text("SELECT pg_backend_pid()"))).scalar_one())
                blocker_pid_holder.append(pid)
                await blocker_db.execute(
                    text("SELECT id FROM processing_jobs WHERE id = :jid FOR UPDATE"),
                    {"jid": claimed.id},
                )
                lock_acquired.set()
                await release_rollback.wait()
                # Non-modifying ROLLBACK — PostgreSQL EPQ would NOT recheck single-statement NOW()!
                await blocker_db.rollback()

        blocker_task = asyncio.create_task(_blocker_conn())
        worker_task: Optional[asyncio.Task[Any]] = None
        try:
            await asyncio.wait_for(lock_acquired.wait(), timeout=5.0)
            blocker_pid = blocker_pid_holder[0]

            async def _worker_attempt() -> Any:
                if op_name == "heartbeat":
                    return await svc.heartbeat_job(
                        job_id=claimed.id,
                        worker_id=f"w-{op_name}",
                        claim_epoch=claimed.claim_epoch,
                        lease_duration_seconds=60.0,
                    )
                async with factory() as caller_db:
                    res = await svc.complete_job(
                        caller_db,
                        job_id=claimed.id,
                        worker_id=f"w-{op_name}",
                        claim_epoch=claimed.claim_epoch,
                    )
                    await caller_db.commit()
                    return res

            worker_task = asyncio.create_task(_worker_attempt())

            # Deterministically verify Worker A is genuinely blocked on blocker_pid's row lock
            waiter_pid = await _wait_for_row_lock_waiter(engine, blocker_pid=blocker_pid)
            assert waiter_pid != blocker_pid

            # Deterministically wait until PostgreSQL's own clock_timestamp() > lease_expires_at
            await _wait_until_pg_clock_past(engine, claimed.lease_expires_at)

            # Release blocker via non-modifying ROLLBACK
            release_rollback.set()
            await asyncio.wait_for(blocker_task, timeout=5.0)
            result = await asyncio.wait_for(worker_task, timeout=5.0)
        finally:
            release_rollback.set()
            for t in (blocker_task, worker_task):
                if t is not None and not t.done():
                    t.cancel()
            await asyncio.gather(
                *[t for t in (blocker_task, worker_task) if t is not None],
                return_exceptions=True,
            )

        if op_name == "heartbeat":
            assert isinstance(result, HeartbeatResult)
            assert result.renewed is False
            assert result.rowcount == 0
        else:
            assert isinstance(result, CompletionResult)
            assert result.completed is False
            assert result.rowcount == 0

        # Cleanup row status to completed/failed? Leave as processing for tracker cleanup to remove cleanly.


@pytest.mark.asyncio
async def test_pg_fail_or_retry_job_and_tx2_dataset_sync(pg_env):
    """Verify retryable backoff, permanent failure, attempt exhaustion, and conditional TX2 Dataset sync."""
    _, factory, tracker = pg_env
    cfg = JobQueueConfig(retry_backoff_seconds=(10.0, 20.0, 40.0), default_max_attempts=2)
    svc = JobQueueService(session_factory=factory, config=cfg)
    user = await tracker.create_user(label="fail_retry")

    # Case 1: Vector job with active_vector_version IS NULL -> retry then exhaust -> Dataset FAILED
    ds1 = await tracker.create_dataset(user.id, name="ds1.csv", indexing_status="PENDING")
    async with factory() as db:
        j1 = await svc.enqueue_job(
            db, user_id=user.id, dataset_id=ds1.id, job_type="ingestion", max_attempts=2
        )
        tracker.job_ids.append(j1.id)
        await db.commit()

    c1 = await svc.claim_next_job(worker_id="w-1", job_types=["ingestion"])
    assert c1 is not None and c1.attempt_count == 1 and c1.claim_epoch == 1

    # Retryable failure (attempt 1 < 2)
    f1 = await svc.fail_or_retry_job(
        job_id=c1.id,
        worker_id="w-1",
        claim_epoch=c1.claim_epoch,
        error=ConnectionError("socket reset Bearer secret_tok_123"),
    )
    assert f1.applied is True and f1.rowcount == 1
    assert f1.terminal is False
    assert f1.new_status == JobStatus.PENDING.value
    assert f1.new_claim_epoch == 2
    assert f1.dataset_synced is False
    assert f1.available_at is not None and f1.available_at > c1.server_now

    # Dataset must remain PENDING after non-terminal retryable failure; secret redacted
    async with factory() as db:
        ds1_row = (await db.execute(select(Dataset).where(Dataset.id == ds1.id))).scalar_one()
        j1_row = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j1.id))).scalar_one()
        assert ds1_row.indexing_status == "PENDING"
        assert j1_row.error_message is not None and "secret_tok_123" not in j1_row.error_message
        # Make retry immediately claimable deterministically
        await db.execute(
            text("UPDATE processing_jobs SET available_at = clock_timestamp() - interval '1 second' WHERE id = :id"),
            {"id": j1.id},
        )
        await db.commit()

    # Stale epoch 1 fails closed
    stale_f = await svc.fail_or_retry_job(
        job_id=c1.id, worker_id="w-1", claim_epoch=1, error=ValueError("stale")
    )
    assert stale_f.applied is False and stale_f.rowcount == 0

    # Claim attempt 2 (max_attempts == 2) -> retryable error now exhausts attempts -> terminal FAILED + TX2 sync
    c2 = await svc.claim_next_job(worker_id="w-1", job_types=["ingestion"])
    assert c2 is not None and c2.attempt_count == 2 and c2.claim_epoch == 3
    f2 = await svc.fail_or_retry_job(
        job_id=c2.id,
        worker_id="w-1",
        claim_epoch=c2.claim_epoch,
        error=TimeoutError("still down"),
    )
    assert f2.applied is True and f2.terminal is True
    assert f2.new_status == JobStatus.FAILED.value
    assert f2.new_claim_epoch == 4
    assert f2.completed_at is not None
    assert f2.dataset_synced is True

    async with factory() as db:
        ds1_after = (await db.execute(select(Dataset).where(Dataset.id == ds1.id))).scalar_one()
        assert ds1_after.indexing_status == "FAILED"

    # Case 2: Permanent error on vector_rebuild when active_vector_version IS NOT NULL -> preserve READY!
    ds2 = await tracker.create_dataset(
        user.id,
        name="ds2.csv",
        indexing_status="READY",
        active_vector_version="v_existing_active_version_e1",
    )
    async with factory() as db:
        j2 = await svc.enqueue_job(
            db, user_id=user.id, dataset_id=ds2.id, job_type="vector_rebuild", max_attempts=4
        )
        tracker.job_ids.append(j2.id)
        await db.commit()

    c_rb = await svc.claim_next_job(worker_id="w-2", job_types=["vector_rebuild"])
    assert c_rb is not None
    f_perm = await svc.fail_or_retry_job(
        job_id=c_rb.id,
        worker_id="w-2",
        claim_epoch=c_rb.claim_epoch,
        error=ValueError("unrecoverable schema mismatch"),
    )
    assert f_perm.applied is True and f_perm.terminal is True
    assert f_perm.new_status == JobStatus.FAILED.value
    assert f_perm.attempt_count == 1  # terminated immediately on permanent error
    assert f_perm.dataset_synced is False  # active pointer preserved!

    async with factory() as db:
        ds2_after = (await db.execute(select(Dataset).where(Dataset.id == ds2.id))).scalar_one()
        assert ds2_after.indexing_status == "READY"
        assert ds2_after.active_vector_version == "v_existing_active_version_e1"


@pytest.mark.asyncio
async def test_pg_yield_job_for_shutdown_refund_cap_and_expiry_fence(pg_env):
    """Verify cooperative shutdown yield refunds attempt_count up to cap, fails at cap, and rejects expired leases."""
    _, factory, tracker = pg_env
    cfg = JobQueueConfig(max_shutdown_yields=2)
    svc = JobQueueService(session_factory=factory, config=cfg)
    user = await tracker.create_user(label="yield")
    ds = await tracker.create_dataset(user.id, indexing_status="PENDING")

    async with factory() as db:
        job = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.append(job.id)
        await db.commit()

    # Yield #1: attempt_count 1 -> 0, shutdown_yield_count 0 -> 1, claim_epoch 1 -> 2
    c1 = await svc.claim_next_job(worker_id="w-sh", job_types=["ingestion"])
    assert c1 is not None and c1.attempt_count == 1 and c1.claim_epoch == 1
    y1 = await svc.yield_job_for_shutdown(job_id=c1.id, worker_id="w-sh", claim_epoch=c1.claim_epoch)
    assert y1.applied is True and y1.rowcount == 1
    assert y1.new_status == JobStatus.PENDING.value
    assert y1.attempt_count == 0
    assert y1.shutdown_yield_count == 1
    assert y1.new_claim_epoch == 2
    assert y1.exhausted is False

    # Yield #2: attempt_count 1 -> 0, shutdown_yield_count 1 -> 2, claim_epoch 3 -> 4
    c2 = await svc.claim_next_job(worker_id="w-sh", job_types=["ingestion"])
    assert c2 is not None and c2.attempt_count == 1 and c2.claim_epoch == 3
    y2 = await svc.yield_job_for_shutdown(job_id=c2.id, worker_id="w-sh", claim_epoch=c2.claim_epoch)
    assert y2.applied is True and y2.new_status == JobStatus.PENDING.value
    assert y2.attempt_count == 0 and y2.shutdown_yield_count == 2 and y2.exhausted is False

    # Re-claim for Yield #3 -> first verify expired lease fails closed (zero refund!)
    c3 = await svc.claim_next_job(worker_id="w-sh", job_types=["ingestion"])
    assert c3 is not None and c3.attempt_count == 1 and c3.claim_epoch == 5
    async with factory() as db:
        await db.execute(
            text(
                "UPDATE processing_jobs "
                "SET locked_at = clock_timestamp() - interval '30 seconds', "
                "    lease_expires_at = clock_timestamp() - interval '2 seconds' "
                "WHERE id = :id"
            ),
            {"id": c3.id},
        )
        await db.commit()
    y_exp = await svc.yield_job_for_shutdown(job_id=c3.id, worker_id="w-sh", claim_epoch=c3.claim_epoch)
    assert y_exp.applied is False and y_exp.rowcount == 0

    # Restore valid lease and trigger Yield #3 -> cap reached -> FAILED + TX2 Dataset sync
    async with factory() as db:
        await db.execute(
            text(
                "UPDATE processing_jobs "
                "SET lease_expires_at = clock_timestamp() + interval '60 seconds' "
                "WHERE id = :id"
            ),
            {"id": c3.id},
        )
        await db.commit()
    y3 = await svc.yield_job_for_shutdown(job_id=c3.id, worker_id="w-sh", claim_epoch=c3.claim_epoch)
    assert y3.applied is True and y3.new_status == JobStatus.FAILED.value
    assert y3.attempt_count == 1  # NOT refunded on terminal cap failure
    assert y3.shutdown_yield_count == 2  # P2-02: refused yield MUST NOT increment past max_yields
    assert y3.new_claim_epoch == c3.claim_epoch + 1
    assert y3.exhausted is True
    assert y3.dataset_synced is True

    async with factory() as db:
        ds_after = (await db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one()
        job_after = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == job.id))).scalar_one()
        assert ds_after.indexing_status == "FAILED"
        assert job_after.status == JobStatus.FAILED.value
        assert job_after.shutdown_yield_count == 2
        assert job_after.attempt_count == 1
        assert job_after.claim_epoch == c3.claim_epoch + 1
        assert job_after.completed_at is not None
        assert job_after.error_message == "Exceeded maximum shutdown yield limit."


@pytest.mark.asyncio
async def test_pg_sweep_expired_leases_concurrency_tx2_and_idempotency(pg_env):
    """Concurrent sweepers reclaim disjoint expired leases, advance claim_epoch, sync TX2, and stay idempotent."""
    _, factory, tracker = pg_env
    cfg = JobQueueConfig(retry_backoff_seconds=(15.0, 30.0, 60.0))
    svc = JobQueueService(session_factory=factory, config=cfg)
    user = await tracker.create_user(label="sweep")

    requeue_ids: Set[uuid.UUID] = set()
    fail_null_active_ds: Optional[uuid.UUID] = None
    fail_with_active_ds: Optional[uuid.UUID] = None
    live_job_id: Optional[uuid.UUID] = None

    async with factory() as db:
        # 4 expired retryable jobs
        for i in range(4):
            ds = await tracker.create_dataset(user.id, name=f"sw_req_{i}.csv")
            jid = uuid.uuid4()
            tracker.job_ids.append(jid)
            requeue_ids.add(jid)
            await db.execute(
                text(
                    "INSERT INTO processing_jobs "
                    "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                    " locked_by, locked_at, lease_expires_at) "
                    "VALUES (:id, :uid, :did, 'ingestion', 'processing', 1, 1, 4, "
                    " 'dead-w', clock_timestamp() - interval '5 minutes', clock_timestamp() - interval '30 seconds')"
                ),
                {"id": jid, "uid": user.id, "did": ds.id},
            )

        # 1 expired exhausted vector job with active_vector_version IS NULL -> Dataset FAILED
        ds_fail_null = await tracker.create_dataset(user.id, name="sw_fail_null.csv", indexing_status="PENDING")
        fail_null_active_ds = ds_fail_null.id
        j_fail_null = uuid.uuid4()
        tracker.job_ids.append(j_fail_null)
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                " locked_by, locked_at, lease_expires_at) "
                "VALUES (:id, :uid, :did, 'ingestion', 'processing', 3, 4, 4, "
                " 'dead-w', clock_timestamp() - interval '5 minutes', clock_timestamp() - interval '20 seconds')"
            ),
            {"id": j_fail_null, "uid": user.id, "did": ds_fail_null.id},
        )

        # 1 expired exhausted vector_rebuild job with active_vector_version IS NOT NULL -> Dataset stays READY
        ds_fail_ready = await tracker.create_dataset(
            user.id, name="sw_fail_ready.csv", indexing_status="READY", active_vector_version="v_keep_me_e1"
        )
        fail_with_active_ds = ds_fail_ready.id
        j_fail_ready = uuid.uuid4()
        tracker.job_ids.append(j_fail_ready)
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                " locked_by, locked_at, lease_expires_at) "
                "VALUES (:id, :uid, :did, 'vector_rebuild', 'processing', 2, 2, 2, "
                " 'dead-w', clock_timestamp() - interval '5 minutes', clock_timestamp() - interval '10 seconds')"
            ),
            {"id": j_fail_ready, "uid": user.id, "did": ds_fail_ready.id},
        )

        # 1 unexpired active job (MUST remain untouched)
        ds_live = await tracker.create_dataset(user.id, name="sw_live.csv")
        live_job_id = uuid.uuid4()
        tracker.job_ids.append(live_job_id)
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                " locked_by, locked_at, lease_expires_at) "
                "VALUES (:id, :uid, :did, 'ingestion', 'processing', 1, 1, 4, "
                " 'alive-w', clock_timestamp(), clock_timestamp() + interval '120 seconds')"
            ),
            {"id": live_job_id, "uid": user.id, "did": ds_live.id},
        )
        await db.commit()

    # Two concurrent sweepers with batch_size=3 -> must partition the 6 expired jobs disjointly
    res_a, res_b = await asyncio.gather(
        svc.sweep_expired_leases(batch_size=3),
        svc.sweep_expired_leases(batch_size=3),
    )
    ids_a = {r.id for r in res_a.records}
    ids_b = {r.id for r in res_b.records}
    assert ids_a.isdisjoint(ids_b)

    # Sweep any remainder (if one sweeper finished before the other started)
    res_c = await svc.sweep_expired_leases(batch_size=10)
    all_requeued = set(res_a.requeued_ids) | set(res_b.requeued_ids) | set(res_c.requeued_ids)
    all_failed = set(res_a.failed_ids) | set(res_b.failed_ids) | set(res_c.failed_ids)
    all_records = list(res_a.records) + list(res_b.records) + list(res_c.records)
    all_synced = set(res_a.synced_dataset_ids) | set(res_b.synced_dataset_ids) | set(res_c.synced_dataset_ids)

    assert all_requeued == requeue_ids
    assert all_failed == {j_fail_null, j_fail_ready}
    assert live_job_id not in all_requeued and live_job_id not in all_failed
    assert all(r.new_claim_epoch >= 2 for r in all_records)
    assert fail_null_active_ds in all_synced
    assert fail_with_active_ds not in all_synced

    # Repeat sweep is strictly idempotent
    res_idem = await svc.sweep_expired_leases(batch_size=50)
    assert res_idem.scanned_count == 0

    async with factory() as db:
        ds_null_after = (await db.execute(select(Dataset).where(Dataset.id == fail_null_active_ds))).scalar_one()
        ds_ready_after = (await db.execute(select(Dataset).where(Dataset.id == fail_with_active_ds))).scalar_one()
        live_after = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == live_job_id))).scalar_one()
        assert ds_null_after.indexing_status == "FAILED"
        assert ds_ready_after.indexing_status == "READY"
        assert live_after.status == "processing" and live_after.claim_epoch == 1


@pytest.mark.asyncio
async def test_pg_enqueue_partial_unique_indexes_savepoint_and_ownership(pg_env):
    """Verify D-01 mutual exclusion (ingestion vs vector_rebuild), concurrent ml_training, SAVEPOINT health, and tenant gate."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user_a = await tracker.create_user(label="enq_a")
    user_b = await tracker.create_user(label="enq_b")
    ds_a = await tracker.create_dataset(user_a.id, name="enq_ds.csv")

    async with factory() as db:
        # Cross-tenant enqueue rejected cleanly
        with pytest.raises(DatasetOwnershipError):
            await svc.enqueue_job(db, user_id=user_b.id, dataset_id=ds_a.id, job_type="ingestion")

        # Enqueue active ingestion
        j_ing = await svc.enqueue_job(db, user_id=user_a.id, dataset_id=ds_a.id, job_type="ingestion")
        tracker.job_ids.append(j_ing.id)

        # Duplicate ingestion with allow_existing=False raises DuplicateActiveJobError WITHOUT aborting outer TX!
        with pytest.raises(DuplicateActiveJobError):
            await svc.enqueue_job(
                db, user_id=user_a.id, dataset_id=ds_a.id, job_type="ingestion", allow_existing=False
            )

        # Outer TX must STILL be alive and healthy (SAVEPOINT rolled back only the failed INSERT!)
        ping = (await db.execute(text("SELECT 1"))).scalar_one()
        assert ping == 1

        # Cross-class vector exclusion: vector_rebuild conflicts with active ingestion
        with pytest.raises(DuplicateActiveJobError):
            await svc.enqueue_job(
                db, user_id=user_a.id, dataset_id=ds_a.id, job_type="vector_rebuild", allow_existing=False
            )

        # allow_existing=True returns the active conflicting vector job cleanly via SAVEPOINT
        existing_vec = await svc.enqueue_job(
            db, user_id=user_a.id, dataset_id=ds_a.id, job_type="vector_rebuild", allow_existing=True
        )
        assert existing_vec.id == j_ing.id

        # Non-vector ml_training IS allowed concurrently with active ingestion
        j_ml = await svc.enqueue_job(db, user_id=user_a.id, dataset_id=ds_a.id, job_type="ml_training")
        tracker.job_ids.append(j_ml.id)
        assert j_ml.id != j_ing.id

        # Duplicate active ml_training blocked / deduplicated
        with pytest.raises(DuplicateActiveJobError):
            await svc.enqueue_job(
                db, user_id=user_a.id, dataset_id=ds_a.id, job_type="ml_training", allow_existing=False
            )
        existing_ml = await svc.enqueue_job(
            db, user_id=user_a.id, dataset_id=ds_a.id, job_type="ml_training", allow_existing=True
        )
        assert existing_ml.id == j_ml.id

        await db.commit()

    # Transition ingestion to terminal completed -> now vector_rebuild succeeds!
    c_ing = await svc.claim_next_job(worker_id="w-enq", job_types=["ingestion"])
    assert c_ing is not None and c_ing.id == j_ing.id
    async with factory() as db:
        comp = await svc.complete_job(
            db, job_id=c_ing.id, worker_id="w-enq", claim_epoch=c_ing.claim_epoch
        )
        assert comp.completed is True
        j_rb = await svc.enqueue_job(
            db, user_id=user_a.id, dataset_id=ds_a.id, job_type="vector_rebuild"
        )
        tracker.job_ids.append(j_rb.id)
        await db.commit()
    assert j_rb.id != j_ing.id


@pytest.mark.asyncio
async def test_pg_d08_read_committed_enforcement_and_caller_tx_uncommitted(pg_env):
    """Verify D-08 Option B+C fail-closed isolation checks and non-committing caller-owned transactions."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="d08_iso")
    ds = await tracker.create_dataset(user.id, name="iso.csv")

    # 1. Caller-owned ops MUST fail closed on REPEATABLE READ and SERIALIZABLE
    for iso_level in ("REPEATABLE READ", "SERIALIZABLE"):
        async with factory() as bad_db:
            await bad_db.connection(execution_options={"isolation_level": iso_level})
            with pytest.raises(IsolationLevelError):
                await svc.enqueue_job(bad_db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
            with pytest.raises(IsolationLevelError):
                await svc.complete_job(bad_db, job_id=uuid.uuid4(), worker_id="w", claim_epoch=1)
            bad_iso_jid = uuid.uuid4()
            with pytest.raises(IsolationLevelError):
                await svc.complete_and_activate_job(
                    bad_db,
                    job_id=bad_iso_jid,
                    dataset_id=ds.id,
                    user_id=user.id,
                    worker_id="w",
                    claim_epoch=1,
                    staged_vector_version=f"v_{bad_iso_jid.hex}_e1",
                )
            with pytest.raises(IsolationLevelError):
                await svc.complete_ml_training_job(
                    bad_db,
                    registry=MagicMock(),
                    job_id=uuid.uuid4(),
                    dataset_id=ds.id,
                    user_id=user.id,
                    worker_id="w",
                    claim_epoch=1,
                    register_model_kwargs={"model": None},
                )
            await bad_db.rollback()

    # 2. Queue-owned _open_queue_session explicitly enforces READ COMMITTED even when engine defaults to REPEATABLE READ
    rr_engine = create_async_engine(
        PG_TEST_URL,
        isolation_level="REPEATABLE READ",
        echo=False,
    )
    try:
        rr_factory = async_sessionmaker(bind=rr_engine, class_=AsyncSession, expire_on_commit=False)
        rr_svc = JobQueueService(session_factory=rr_factory)
        async with rr_svc._open_queue_session() as q_db:
            iso = (await q_db.execute(text("SELECT current_setting('transaction_isolation')"))).scalar_one()
            lt = (await q_db.execute(text("SELECT current_setting('lock_timeout')"))).scalar_one()
            st = (await q_db.execute(text("SELECT current_setting('statement_timeout')"))).scalar_one()
            assert iso.lower() == "read committed"
            assert lt == "5s"
            assert st == "5s"
            await q_db.rollback()
    finally:
        await rr_engine.dispose()

    # 3. Caller-owned ops MUST NOT commit caller TX: verify rollback leaves DB completely untouched
    async with factory() as caller_db:
        uncommitted_job = await svc.enqueue_job(
            caller_db, user_id=user.id, dataset_id=ds.id, job_type="ingestion"
        )
        # Independent connection must NOT see uncommitted job
        async with factory() as observer_db:
            seen = (
                await observer_db.execute(
                    select(ProcessingJob).where(ProcessingJob.id == uncommitted_job.id)
                )
            ).scalar_one_or_none()
            assert seen is None
        await caller_db.rollback()

    async with factory() as observer_db:
        assert (
            await observer_db.execute(
                select(ProcessingJob).where(ProcessingJob.id == uncommitted_job.id)
            )
        ).scalar_one_or_none() is None

    # Repeat non-commit verification for complete_and_activate_job
    async with factory() as db:
        j_live = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.append(j_live.id)
        await db.commit()

    claimed = await svc.claim_next_job(worker_id="w-nocmt", job_types=["ingestion"])
    assert claimed is not None

    async with factory() as caller_db:
        act = await svc.complete_and_activate_job(
            caller_db,
            job_id=claimed.id,
            dataset_id=ds.id,
            user_id=user.id,
            worker_id="w-nocmt",
            claim_epoch=claimed.claim_epoch,
            staged_vector_version=claimed.staged_vector_version,
        )
        assert act.activated is True and act.rowcount == 1
        # Independent observer MUST still see processing + PENDING prior to caller commit
        async with factory() as obs_db:
            obs_job = (await obs_db.execute(select(ProcessingJob).where(ProcessingJob.id == claimed.id))).scalar_one()
            obs_ds = (await obs_db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one()
            assert obs_job.status == "processing"
            assert obs_ds.indexing_status == "PENDING"
            assert obs_ds.active_vector_version is None
        # Roll back caller TX -> neither job completion nor Dataset activation persists!
        await caller_db.rollback()

    async with factory() as obs_db:
        obs_job = (await obs_db.execute(select(ProcessingJob).where(ProcessingJob.id == claimed.id))).scalar_one()
        obs_ds = (await obs_db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one()
        assert obs_job.status == "processing"
        assert obs_ds.indexing_status == "PENDING"
        assert obs_ds.active_vector_version is None


@pytest.mark.asyncio
async def test_pg_complete_ml_training_job_valid_and_stale_savepoint_rollback(pg_env, tmp_path):
    """Operation 9: valid lease registers MLModel + completes job atomically; stale lease rolls back MLModel via SAVEPOINT."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    storage = ModelStorageEngine(storage_root=tmp_path / "ml_artifacts")
    registry = ModelRegistry(storage_engine=storage)

    user = await tracker.create_user(label="ml_op9")
    ds = await tracker.create_dataset(user.id, name="ml_data.csv")
    pipeline = _make_fitted_pipeline()

    # Part A: Stale lease -> inner SAVEPOINT rolls back flushed MLModel cleanly!
    async with factory() as db:
        j_stale = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ml_training")
        tracker.job_ids.append(j_stale.id)
        await db.commit()

    claimed_stale = await svc.claim_next_job(worker_id="w-ml-stale", job_types=["ml_training"])
    assert claimed_stale is not None

    stale_model_id = uuid.uuid4()
    tracker.model_ids.append(stale_model_id)
    stale_artifact = storage.save_model(
        model_object=pipeline,
        user_id=user.id,
        dataset_id=ds.id,
        model_id=stale_model_id,
    )

    # Bump claim_epoch externally to simulate lease loss before registration
    async with factory() as db:
        await db.execute(
            text("UPDATE processing_jobs SET claim_epoch = claim_epoch + 1 WHERE id = :id"),
            {"id": claimed_stale.id},
        )
        await db.commit()

    async with factory() as caller_db:
        stale_res = await svc.complete_ml_training_job(
            caller_db,
            registry=registry,
            job_id=claimed_stale.id,
            dataset_id=ds.id,
            user_id=user.id,
            worker_id="w-ml-stale",
            claim_epoch=claimed_stale.claim_epoch,  # stale epoch 1 vs DB epoch 2
            register_model_kwargs={
                "model": None,
                "artifact_metadata": stale_artifact,
                "model_id": stale_model_id,
                "target_column": "y",
                "problem_type": ProblemType.REGRESSION,
                "algorithm_name": "ridge",
                "metrics": {"r2": 0.99},
                "feature_schema": {"x1": "numeric", "x2": "numeric"},
                "idempotency_key": f"idem-stale-{stale_model_id.hex}",
            },
        )
        assert stale_res.completed is False
        assert stale_res.rowcount == 0
        assert stale_res.ml_model is None
        assert stale_res.reason == "stale_or_expired_lease"
        # Commit caller TX -> MUST persist ZERO MLModel rows because SAVEPOINT rolled back!
        await caller_db.commit()

    async with factory() as check_db:
        found = (await check_db.execute(select(MLModel).where(MLModel.id == stale_model_id))).scalar_one_or_none()
        assert found is None

    # Part B: Valid lease -> registers MLModel and completes job atomically
    valid_model_id = uuid.uuid4()
    tracker.model_ids.append(valid_model_id)
    valid_artifact = storage.save_model(
        model_object=pipeline,
        user_id=user.id,
        dataset_id=ds.id,
        model_id=valid_model_id,
    )

    async with factory() as caller_db:
        ok_res = await svc.complete_ml_training_job(
            caller_db,
            registry=registry,
            job_id=claimed_stale.id,
            dataset_id=ds.id,
            user_id=user.id,
            worker_id="w-ml-stale",
            claim_epoch=claimed_stale.claim_epoch + 1,  # current DB epoch 2
            register_model_kwargs={
                "model": None,
                "artifact_metadata": valid_artifact,
                "model_id": valid_model_id,
                "target_column": "y",
                "problem_type": ProblemType.REGRESSION,
                "algorithm_name": "ridge",
                "metrics": {"r2": 0.99},
                "feature_schema": {"x1": "numeric", "x2": "numeric"},
                "idempotency_key": f"idem-ok-{valid_model_id.hex}",
            },
            metadata_patch={"registered_model_id": str(valid_model_id)},
        )
        assert ok_res.completed is True and ok_res.rowcount == 1
        assert ok_res.ml_model is not None and ok_res.ml_model.id == valid_model_id
        await caller_db.commit()

    async with factory() as check_db:
        saved_model = (await check_db.execute(select(MLModel).where(MLModel.id == valid_model_id))).scalar_one_or_none()
        saved_job = (await check_db.execute(select(ProcessingJob).where(ProcessingJob.id == claimed_stale.id))).scalar_one()
        assert saved_model is not None and saved_model.status == "active"
        assert saved_job.status == "completed"
        assert saved_job.metadata_payload == {"registered_model_id": str(valid_model_id)}


# ===========================================================================
# SECTION 3: V-03 MANDATORY DUAL-CONNECTION CONCURRENCY BARRIER TESTS
# ===========================================================================


@pytest.mark.asyncio
async def test_v03_test1_stale_worker_completion_barrier(pg_env):
    """V-03 Test 1: Worker A claims job, pauses at deterministic barrier, lease expires & is swept,
    Worker A resumes complete_and_activate_job -> rowcount == 0 and Dataset activation untouched.
    """
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="v03_t1")
    ds = await tracker.create_dataset(user.id, name="v03_stale.csv", indexing_status="PENDING")

    async with factory() as db:
        job = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.append(job.id)
        await db.commit()

    worker_a_paused = asyncio.Event()
    resume_worker_a = asyncio.Event()
    claimed_holder: List[ClaimedJob] = []

    async def _worker_a() -> ActivationResult:
        claimed = await svc.claim_next_job(worker_id="worker-A", job_types=["ingestion"])
        assert claimed is not None and claimed.id == job.id
        claimed_holder.append(claimed)
        worker_a_paused.set()
        await resume_worker_a.wait()
        async with factory() as conn_a:
            res = await svc.complete_and_activate_job(
                conn_a,
                job_id=claimed.id,
                dataset_id=ds.id,
                user_id=user.id,
                worker_id="worker-A",
                claim_epoch=claimed.claim_epoch,
                staged_vector_version=claimed.staged_vector_version,
            )
            await conn_a.commit()
            return res

    task_a = asyncio.create_task(_worker_a())
    try:
        await asyncio.wait_for(worker_a_paused.wait(), timeout=5.0)

        # Connection 2 expires Worker A's lease deterministically and runs sweeper (bumping claim_epoch 1 -> 2)
        async with factory() as conn_b:
            await conn_b.execute(
                text(
                    "UPDATE processing_jobs "
                    "SET locked_at = clock_timestamp() - interval '30 seconds', "
                    "    lease_expires_at = clock_timestamp() - interval '5 seconds' "
                    "WHERE id = :jid"
                ),
                {"jid": job.id},
            )
            await conn_b.commit()

        sweep = await svc.sweep_expired_leases(batch_size=10)
        assert job.id in sweep.requeued_ids

        # Resume Worker A and assert stale mutation fails closed with rowcount == 0
        resume_worker_a.set()
        act_result = await asyncio.wait_for(task_a, timeout=5.0)
    finally:
        resume_worker_a.set()
        if not task_a.done():
            task_a.cancel()
        await asyncio.gather(task_a, return_exceptions=True)
    assert act_result.activated is False
    assert act_result.completed is False
    assert act_result.rowcount == 0
    assert act_result.reason == "stale_or_expired_lease"

    # Dataset activation state MUST remain completely untouched
    async with factory() as verify_db:
        ds_after = (await verify_db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one()
        job_after = (await verify_db.execute(select(ProcessingJob).where(ProcessingJob.id == job.id))).scalar_one()
        assert ds_after.indexing_status == "PENDING"
        assert ds_after.active_vector_version is None
        assert job_after.status == "pending"
        assert job_after.claim_epoch == 2


@pytest.mark.asyncio
async def test_v03_test2a_delete_holds_lock2001_first_publisher_contends(pg_env):
    """V-03 Test 2 (Ordering A): DELETE holds Lock 2001 first -> Publisher blocks on Lock 2001 (verified in pg_locks) ->
    DELETE commits (cascading job + firing tombstone trigger) -> Publisher unblocks and returns rowcount == 0.
    """
    engine, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="v03_t2a")
    ds = await tracker.create_dataset(user.id, name="v03_del_first.csv", indexing_status="PENDING")

    async with factory() as db:
        job = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.append(job.id)
        await db.commit()

    claimed = await svc.claim_next_job(worker_id="pub-2a", job_types=["ingestion"])
    assert claimed is not None

    lock_identity = LockHelper.make_dataset_identity(ds.id)
    delete_holding_lock = asyncio.Event()
    release_delete = asyncio.Event()

    async def _delete_tx() -> None:
        async with factory() as del_db:
            await LockHelper.acquire_exclusive_xact_lock(del_db, lock_identity)
            delete_holding_lock.set()
            await release_delete.wait()
            await del_db.execute(
                delete(Dataset).where(Dataset.id == ds.id, Dataset.user_id == user.id)
            )
            await del_db.commit()

    async def _publisher_tx() -> ActivationResult:
        await delete_holding_lock.wait()
        async with factory() as pub_db:
            res = await svc.complete_and_activate_job(
                pub_db,
                job_id=claimed.id,
                dataset_id=ds.id,
                user_id=user.id,
                worker_id="pub-2a",
                claim_epoch=claimed.claim_epoch,
                staged_vector_version=claimed.staged_vector_version,
            )
            await pub_db.commit()
            return res

    del_task = asyncio.create_task(_delete_tx())
    pub_task = asyncio.create_task(_publisher_tx())
    try:
        # Deterministically prove Publisher is blocked in PostgreSQL on LockNamespace.DATASET (2001)
        waiter_pid = await _wait_for_advisory_lock_waiter(
            engine, classid=int(lock_identity.namespace), key_str=lock_identity.key_str
        )
        assert waiter_pid > 0

        # Release DELETE commit
        release_delete.set()
        await asyncio.wait_for(del_task, timeout=5.0)
        pub_res = await asyncio.wait_for(pub_task, timeout=5.0)
    finally:
        delete_holding_lock.set()
        release_delete.set()
        for t in (del_task, pub_task):
            if not t.done():
                t.cancel()
        await asyncio.gather(del_task, pub_task, return_exceptions=True)

    assert pub_res.activated is False
    assert pub_res.completed is False
    assert pub_res.rowcount == 0
    assert pub_res.reason == "dataset_not_found_or_deleted"

    # Dataset must NOT be resurrected; job cascaded; Migration 0004 tombstone persisted
    async with factory() as check_db:
        assert (await check_db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one_or_none() is None
        assert (
            await check_db.execute(select(ProcessingJob).where(ProcessingJob.id == claimed.id))
        ).scalar_one_or_none() is None
        tombstone = (
            await check_db.execute(
                select(DatasetStorageTombstone).where(DatasetStorageTombstone.dataset_id == ds.id)
            )
        ).scalar_one_or_none()
        assert tombstone is not None
        assert tombstone.user_id == user.id


@pytest.mark.asyncio
async def test_v03_test2b_publisher_holds_lock2001_first_api_delete_contends(pg_env):
    """V-03 Test 2 (Ordering B): Publisher holds Lock 2001 first -> Live DELETE /datasets/{id} API endpoint blocks
    on Lock 2001 (verified in pg_locks) -> Publisher commits activation -> DELETE unblocks, deletes Dataset (200 OK),
    cascades job, and creates tombstone; repeat/cross-tenant DELETE returns 404.
    """
    engine, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user_owner = await tracker.create_user(label="v03_t2b_owner")
    user_other = await tracker.create_user(label="v03_t2b_other")
    ds = await tracker.create_dataset(user_owner.id, name="v03_pub_first.csv", indexing_status="PENDING")

    async with factory() as db:
        job = await svc.enqueue_job(db, user_id=user_owner.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.append(job.id)
        await db.commit()

    claimed = await svc.claim_next_job(worker_id="pub-2b", job_types=["ingestion"])
    assert claimed is not None

    lock_identity = LockHelper.make_dataset_identity(ds.id)
    pub_holding_lock = asyncio.Event()
    release_pub = asyncio.Event()

    # Prepare isolated DatasetManager + spy vector store for HTTP DELETE endpoint
    mock_vs = MagicMock()
    dm = DatasetManager(engine=InMemoryStorageEngine(), vector_store=mock_vs)
    dm.register_dataset(
        df=pd.DataFrame({"a": [1, 2]}),
        filename="v03_pub_first.csv",
        dataset_id=str(ds.id),
        user_id=str(user_owner.id),
    )
    mock_vs.reset_mock()  # Exclude register_dataset's initial stale-vector cleanup call

    active_user_holder: List[User] = [user_owner]

    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            try:
                yield session
            finally:
                await session.close()

    app.dependency_overrides[get_optional_db_session] = _override_db
    app.dependency_overrides[get_dataset_manager] = lambda: dm
    app.dependency_overrides[get_current_verified_user] = lambda: active_user_holder[0]

    try:
        async def _publisher_tx() -> ActivationResult:
            async with factory() as pub_db:
                res = await svc.complete_and_activate_job(
                    pub_db,
                    job_id=claimed.id,
                    dataset_id=ds.id,
                    user_id=user_owner.id,
                    worker_id="pub-2b",
                    claim_epoch=claimed.claim_epoch,
                    staged_vector_version=claimed.staged_vector_version,
                )
                assert res.activated is True
                pub_holding_lock.set()
                await release_pub.wait()
                await pub_db.commit()
                return res

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            pub_task = asyncio.create_task(_publisher_tx())
            del_task: Optional[asyncio.Task[Any]] = None
            try:
                await asyncio.wait_for(pub_holding_lock.wait(), timeout=5.0)

                # Launch live HTTP DELETE while Publisher holds Lock 2001
                del_task = asyncio.create_task(client.delete(f"/datasets/{ds.id}"))

                # Deterministically verify HTTP DELETE's PostgreSQL backend is blocked on Lock 2001
                waiter_pid = await _wait_for_advisory_lock_waiter(
                    engine, classid=int(lock_identity.namespace), key_str=lock_identity.key_str
                )
                assert waiter_pid > 0

                # Release Publisher commit -> DELETE unblocks and succeeds
                release_pub.set()
                pub_res = await asyncio.wait_for(pub_task, timeout=5.0)
                del_resp = await asyncio.wait_for(del_task, timeout=5.0)
            finally:
                release_pub.set()
                for t in (pub_task, del_task):
                    if t is not None and not t.done():
                        t.cancel()
                await asyncio.gather(
                    *[t for t in (pub_task, del_task) if t is not None],
                    return_exceptions=True,
                )

            assert pub_res.activated is True
            assert del_resp.status_code == 200
            assert del_resp.json()["dataset_id"] == str(ds.id)
            assert mock_vs.delete_dataset.call_count == 1  # single consolidated vector delete

            # Repeat DELETE by owner -> 404
            repeat_resp = await client.delete(f"/datasets/{ds.id}")
            assert repeat_resp.status_code == 404

            # Cross-tenant non-disclosure: User B deleting a live dataset owned by User A -> 404
            ds_other_check = await tracker.create_dataset(user_owner.id, name="tenant_check.csv")
            active_user_holder[0] = user_other
            xtenant_resp = await client.delete(f"/datasets/{ds_other_check.id}")
            assert xtenant_resp.status_code == 404

        async with factory() as check_db:
            assert (await check_db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one_or_none() is None
            tombstone = (
                await check_db.execute(
                    select(DatasetStorageTombstone).where(DatasetStorageTombstone.dataset_id == ds.id)
                )
            ).scalar_one_or_none()
            assert tombstone is not None
            # Owner's second dataset untouched by cross-tenant 404
            assert (
                await check_db.execute(select(Dataset).where(Dataset.id == ds_other_check.id))
            ).scalar_one_or_none() is not None
    finally:
        app.dependency_overrides.clear()


# ===========================================================================
# SECTION 4: LIVE API INTEGRATION TESTS FOR DELETE /datasets/{id}
# ===========================================================================


@pytest.mark.asyncio
async def test_api_delete_dataset_full_contract_and_post_commit_cleanup_order(pg_env):
    """Verify valid delete, invalid/missing/cross-tenant 404, PG commit & Lock 2001 release BEFORE
    physical cleanup, single vector cleanup call, tombstone persistence, and cleanup-failure resilience.
    """
    engine, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user_a = await tracker.create_user(label="api_a")
    user_b = await tracker.create_user(label="api_b")

    ds_valid = await tracker.create_dataset(user_a.id, name="api_valid.csv")
    ds_fail_cleanup = await tracker.create_dataset(user_a.id, name="api_fail_cleanup.csv")
    ds_protected = await tracker.create_dataset(user_a.id, name="api_protected.csv")

    async with factory() as db:
        j_valid = await svc.enqueue_job(db, user_id=user_a.id, dataset_id=ds_valid.id, job_type="ingestion")
        tracker.job_ids.append(j_valid.id)
        await db.commit()

    lock_id_valid = LockHelper.make_dataset_identity(ds_valid.id)
    cleanup_observations: Dict[str, Any] = {}

    mock_vs = MagicMock()
    base_dm = DatasetManager(engine=InMemoryStorageEngine(), vector_store=mock_vs)
    base_dm.register_dataset(
        df=pd.DataFrame({"k": [1, 2]}),
        filename="api_valid.csv",
        dataset_id=str(ds_valid.id),
        user_id=str(user_a.id),
    )
    mock_vs.reset_mock()  # Exclude register_dataset's initial stale-vector cleanup call

    class _OrderSpyDatasetManager:
        """Verifies PG commit + Lock 2001 release occurred BEFORE physical cleanup runs."""

        def __init__(self, inner: DatasetManager, fail_on_id: str) -> None:
            self._inner = inner
            self._fail_on_id = fail_on_id

        def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
            if dataset_id == self._fail_on_id:
                raise RuntimeError("Simulated disk failure after PG commit")
            # Run synchronous check via dedicated thread-safe loop? We are inside async FastAPI endpoint;
            # schedule probe snapshot using SQLAlchemy sync check or flag for immediate verification.
            cleanup_observations["called_for"] = dataset_id
            return self._inner.delete_dataset(dataset_id, user_id=user_id)

    spy_dm = _OrderSpyDatasetManager(base_dm, fail_on_id=str(ds_fail_cleanup.id))
    active_user: List[User] = [user_a]

    # Wrap get_optional_db_session to record exact commit timestamp vs physical cleanup call order
    timeline: List[str] = []

    class _TimelineSessionProxy:
        pass

    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            orig_commit = session.commit

            async def _tracked_commit() -> None:
                await orig_commit()
                timeline.append("pg_commit_done")
                # Immediately verify Lock 2001 is no longer held by this backend after commit!
                held = (
                    await session.execute(
                        text(
                            "SELECT COUNT(*) FROM pg_locks "
                            "WHERE locktype = 'advisory' AND classid = :cid "
                            "  AND objid::bigint = ("
                            "      CASE WHEN hashtext(:key_str) < 0 "
                            "           THEN hashtext(:key_str)::bigint + 4294967296 "
                            "           ELSE hashtext(:key_str)::bigint END"
                            "  )"
                        ),
                        {"cid": int(lock_id_valid.namespace), "key_str": lock_id_valid.key_str},
                    )
                ).scalar_one()
                cleanup_observations["locks_held_after_commit"] = int(held)

            session.commit = _tracked_commit  # type: ignore[method-assign]
            try:
                yield session
            finally:
                await session.close()

    orig_spy_delete = spy_dm.delete_dataset

    def _tracked_physical_delete(dataset_id: str, user_id: Optional[str] = None) -> bool:
        timeline.append(f"physical_cleanup:{dataset_id}")
        return orig_spy_delete(dataset_id, user_id=user_id)

    spy_dm.delete_dataset = _tracked_physical_delete  # type: ignore[method-assign]

    app.dependency_overrides[get_optional_db_session] = _override_db
    app.dependency_overrides[get_dataset_manager] = lambda: spy_dm
    app.dependency_overrides[get_current_verified_user] = lambda: active_user[0]

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Invalid UUID -> 404
            r_bad_uuid = await client.delete("/datasets/not-a-valid-uuid")
            assert r_bad_uuid.status_code == 404

            # 2. Missing valid UUID -> 404
            r_missing = await client.delete(f"/datasets/{uuid.uuid4()}")
            assert r_missing.status_code == 404

            # 3. Cross-tenant delete -> 404, owner's dataset preserved
            active_user[0] = user_b
            r_xtenant = await client.delete(f"/datasets/{ds_protected.id}")
            assert r_xtenant.status_code == 404

            # 4. Valid delete -> 200 OK; PG commit strictly precedes physical cleanup; 1 vector call
            active_user[0] = user_a
            timeline.clear()
            r_ok = await client.delete(f"/datasets/{ds_valid.id}")
            assert r_ok.status_code == 200
            assert r_ok.json()["status"] == "success"
            assert timeline == ["pg_commit_done", f"physical_cleanup:{ds_valid.id}"]
            assert cleanup_observations["locks_held_after_commit"] == 0
            assert mock_vs.delete_dataset.call_count == 1  # NO duplicate vector deletion!

            # 5. Physical cleanup failure AFTER PG commit (both disk & fallback vector store raise!) -> STILL 200 OK!
            failing_vs = MagicMock()
            failing_vs.delete_dataset.side_effect = RuntimeError("Simulated Chroma outage")
            timeline.clear()
            with patch("services.data.vector_store.get_vector_store", return_value=failing_vs):
                r_cleanup_err = await client.delete(f"/datasets/{ds_fail_cleanup.id}")
            assert r_cleanup_err.status_code == 200
            assert timeline == ["pg_commit_done", f"physical_cleanup:{ds_fail_cleanup.id}"]
            assert failing_vs.delete_dataset.call_count == 1

        # Verify DB state: deleted datasets gone, job cascaded, tombstones persisted, protected dataset intact
        async with factory() as check_db:
            assert (await check_db.execute(select(Dataset).where(Dataset.id == ds_valid.id))).scalar_one_or_none() is None
            assert (
                await check_db.execute(select(Dataset).where(Dataset.id == ds_fail_cleanup.id))
            ).scalar_one_or_none() is None
            assert (
                await check_db.execute(select(ProcessingJob).where(ProcessingJob.id == j_valid.id))
            ).scalar_one_or_none() is None
            assert (
                await check_db.execute(select(Dataset).where(Dataset.id == ds_protected.id))
            ).scalar_one_or_none() is not None

            for deleted_id in (ds_valid.id, ds_fail_cleanup.id):
                ts = (
                    await check_db.execute(
                        select(DatasetStorageTombstone).where(
                            DatasetStorageTombstone.dataset_id == deleted_id
                        )
                    )
                ).scalar_one_or_none()
                assert ts is not None and ts.user_id == user_a.id
    finally:
        app.dependency_overrides.clear()


# ===========================================================================
# SECTION 5: NATURAL EXPLAIN (ANALYZE, BUFFERS) QUERY PLAN EVIDENCE
# ===========================================================================


@pytest.mark.asyncio
async def test_pg_natural_explain_analyze_claim_and_sweep_queries(pg_env):
    """Execute natural EXPLAIN (ANALYZE, BUFFERS) (with default enable_seqscan = on) on claim & sweep SQL."""
    _, factory, tracker = pg_env
    user = await tracker.create_user(label="explain")
    datasets = [await tracker.create_dataset(user.id, name=f"exp_{i}.csv") for i in range(4)]

    async with factory() as db:
        for i, ds in enumerate(datasets):
            jid = uuid.uuid4()
            tracker.job_ids.append(jid)
            if i < 2:
                await db.execute(
                    text(
                        "INSERT INTO processing_jobs (id, user_id, dataset_id, job_type, status) "
                        "VALUES (:id, :uid, :did, 'ingestion', 'pending')"
                    ),
                    {"id": jid, "uid": user.id, "did": ds.id},
                )
            else:
                await db.execute(
                    text(
                        "INSERT INTO processing_jobs "
                        "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, "
                        " locked_by, locked_at, lease_expires_at) "
                        "VALUES (:id, :uid, :did, 'ingestion', 'processing', 1, 1, 'w-exp', "
                        " clock_timestamp() - interval '2 minutes', clock_timestamp() - interval '10 seconds')"
                    ),
                    {"id": jid, "uid": user.id, "did": ds.id},
                )
        await db.commit()

    async with factory() as db:
        # Verify enable_seqscan is naturally ON
        seqscan_setting = (await db.execute(text("SHOW enable_seqscan"))).scalar_one()
        assert seqscan_setting == "on"

        claim_plan_rows = (
            await db.execute(
                text(
                    "EXPLAIN (ANALYZE, BUFFERS) "
                    "SELECT id FROM processing_jobs "
                    "WHERE status = 'pending' "
                    "  AND job_type = ANY(:job_types) "
                    "  AND available_at <= statement_timestamp() "
                    "ORDER BY available_at ASC, created_at ASC, id ASC "
                    "FOR UPDATE SKIP LOCKED "
                    "LIMIT 1"
                ),
                {"job_types": ["ingestion", "vector_rebuild", "ml_training"]},
            )
        ).scalars().all()

        sweep_plan_rows = (
            await db.execute(
                text(
                    "EXPLAIN (ANALYZE, BUFFERS) "
                    "SELECT id FROM processing_jobs "
                    "WHERE status = 'processing' "
                    "  AND lease_expires_at IS NOT NULL "
                    "  AND lease_expires_at <= statement_timestamp() "
                    "ORDER BY lease_expires_at ASC, id ASC "
                    "FOR UPDATE SKIP LOCKED "
                    "LIMIT 50"
                )
            )
        ).scalars().all()
        await db.rollback()

    claim_plan = "\n".join(claim_plan_rows)
    sweep_plan = "\n".join(sweep_plan_rows)
    assert "Execution Time:" in claim_plan
    assert "Execution Time:" in sweep_plan
    assert "LockRows" in claim_plan
    assert "LockRows" in sweep_plan


# ===========================================================================
# SECTION 6: P1-01 & P1-02 REMEDIATION TESTS (STAGE 1)
# ===========================================================================


from sqlalchemy.dialects.postgresql.asyncpg import AsyncAdapt_asyncpg_dbapi


class _FakeDriverError(Exception):
    """Test helper simulating raw driver exceptions or untrusted non-wrapper exceptions."""

    def __init__(
        self,
        message: str,
        *,
        sqlstate: Optional[str] = None,
        constraint_name: Optional[str] = None,
        driver_exception: Optional[BaseException] = None,
    ) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate
        self.constraint_name = constraint_name
        if driver_exception is not None:
            self.driver_exception = driver_exception
            self.__cause__ = driver_exception


def _wrap_asyncpg_dbapi_error(
    inner: Optional[Exception], *, message: str = "wrapped"
) -> AsyncAdapt_asyncpg_dbapi.Error:
    """Wrap a driver exception using the actual SQLAlchemy asyncpg DBAPI adapter class."""
    wrapped = AsyncAdapt_asyncpg_dbapi.UniqueViolationError(message, inner)
    if inner is not None:
        wrapped.__cause__ = inner
    return wrapped


def test_p1_01_unit_pg_and_sqlite_integrity_error_classifier():
    """P1-01 Unit: Only exact SQLSTATE 23505 + expected D-01 index name classifies as duplicate active job."""
    # Actual SQLAlchemy AsyncAdapt_asyncpg_dbapi wrapping an asyncpg-like error:
    # outer wrapper copies sqlstate only; inner orig/driver_exception has sqlstate + constraint_name.
    inner_vec = _FakeDriverError(
        "duplicate key",
        sqlstate="23505",
        constraint_name="uq_processing_jobs_active_vector_per_dataset",
    )
    outer_vec = _wrap_asyncpg_dbapi_error(inner_vec)
    exc_vec = IntegrityError("INSERT", {}, outer_vec)

    assert _extract_pg_integrity_metadata(exc_vec) == (
        "23505",
        "uq_processing_jobs_active_vector_per_dataset",
    )
    assert _is_active_job_duplicate_integrity_error(exc_vec, is_pg=True, is_vector=True) is True
    # Cross-class mismatch must NOT classify as duplicate
    assert _is_active_job_duplicate_integrity_error(exc_vec, is_pg=True, is_vector=False) is False

    inner_non_vec = _FakeDriverError(
        "duplicate key",
        sqlstate="23505",
        constraint_name="uq_processing_jobs_active_non_vector_per_dataset_type",
    )
    outer_non_vec = _wrap_asyncpg_dbapi_error(inner_non_vec)
    exc_non_vec = IntegrityError("INSERT", {}, outer_non_vec)
    assert _is_active_job_duplicate_integrity_error(exc_non_vec, is_pg=True, is_vector=False) is True
    assert _is_active_job_duplicate_integrity_error(exc_non_vec, is_pg=True, is_vector=True) is False

    # Unrelated 23505 constraints (PK collision, unknown unique constraint, missing constraint_name) -> False
    for bad_cname in ("pk_processing_jobs", "uq_some_unknown_constraint", None, ""):
        inner_bad = _FakeDriverError("dup", sqlstate="23505", constraint_name=bad_cname)
        outer_bad = _wrap_asyncpg_dbapi_error(inner_bad)
        exc_bad = IntegrityError("INSERT", {}, outer_bad)
        assert _is_active_job_duplicate_integrity_error(exc_bad, is_pg=True, is_vector=True) is False
        assert _is_active_job_duplicate_integrity_error(exc_bad, is_pg=True, is_vector=False) is False

    # Non-23505 SQLSTATEs (FK 23503, CHECK 23514, NOT NULL 23502) -> False
    for code, cname in (
        ("23503", "fk_processing_jobs_user_dataset_datasets"),
        ("23514", "ck_processing_jobs_status_valid"),
        ("23502", None),
    ):
        inner_other = _FakeDriverError("err", sqlstate=code, constraint_name=cname)
        outer_other = _wrap_asyncpg_dbapi_error(inner_other)
        exc_other = IntegrityError("INSERT", {}, outer_other)
        assert _is_active_job_duplicate_integrity_error(exc_other, is_pg=True, is_vector=True) is False
        assert _is_active_job_duplicate_integrity_error(exc_other, is_pg=True, is_vector=False) is False

    # SQLite message classification: exact columns only
    sq_vec = IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed: processing_jobs.dataset_id"))
    sq_non_vec = IntegrityError(
        "INSERT", {}, Exception("UNIQUE constraint failed: processing_jobs.dataset_id, processing_jobs.job_type")
    )
    sq_pk = IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed: processing_jobs.id"))
    sq_fk = IntegrityError("INSERT", {}, Exception("FOREIGN KEY constraint failed"))
    sq_ck = IntegrityError("INSERT", {}, Exception("CHECK constraint failed: ck_processing_jobs_status_valid"))
    sq_nn = IntegrityError("INSERT", {}, Exception("NOT NULL constraint failed: processing_jobs.job_type"))

    assert _is_active_job_duplicate_integrity_error(sq_vec, is_pg=False, is_vector=True) is True
    assert _is_active_job_duplicate_integrity_error(sq_vec, is_pg=False, is_vector=False) is False
    assert _is_active_job_duplicate_integrity_error(sq_non_vec, is_pg=False, is_vector=False) is True
    assert _is_active_job_duplicate_integrity_error(sq_non_vec, is_pg=False, is_vector=True) is False
    for non_dup in (sq_pk, sq_fk, sq_ck, sq_nn):
        assert _is_active_job_duplicate_integrity_error(non_dup, is_pg=False, is_vector=True) is False
        assert _is_active_job_duplicate_integrity_error(non_dup, is_pg=False, is_vector=False) is False


@pytest.mark.asyncio
async def test_p1_01_pg_unrelated_integrity_errors_propagate_and_preserve_savepoint(pg_env):
    """P1-01 Live PostgreSQL: PK (23505), CHECK (23514), FK (23503), NOT NULL (23502), and unknown
    23505 constraints MUST propagate as raw IntegrityError for both allow_existing=False and True,
    while preserving the caller's outer transaction via SAVEPOINT.
    """
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="p101_pg")
    ds = await tracker.create_dataset(user.id, name="p101_pg.csv")

    # Seed one completed job so we can force a REAL PostgreSQL pk_processing_jobs (23505) collision
    existing_pk = uuid.uuid4()
    tracker.job_ids.append(existing_pk)
    async with factory() as db:
        await db.execute(
            text(
                "INSERT INTO processing_jobs (id, user_id, dataset_id, job_type, status, completed_at) "
                "VALUES (:id, :uid, :did, 'ingestion', 'completed', clock_timestamp())"
            ),
            {"id": existing_pk, "uid": user.id, "did": ds.id},
        )
        await db.commit()

    def _run_with_before_insert_mutator(mutator):
        class _Ctx:
            def __enter__(self):
                event.listen(ProcessingJob, "before_insert", mutator)
                return self

            def __exit__(self, exc_type, exc, tb):
                event.remove(ProcessingJob, "before_insert", mutator)
                return False

        return _Ctx()

    scenarios = [
        (
            "pk_collision_23505",
            lambda m, c, target: setattr(target, "id", existing_pk),
            "23505",
            "pk_processing_jobs",
        ),
        (
            "check_violation_23514",
            lambda m, c, target: setattr(target, "status", "bogus_status"),
            "23514",
            "ck_processing_jobs_status_valid",
        ),
        (
            "fk_violation_23503",
            lambda m, c, target: setattr(target, "dataset_id", uuid.uuid4()),
            "23503",
            "fk_processing_jobs_user_dataset_datasets",
        ),
        (
            "not_null_violation_23502",
            lambda m, c, target: setattr(target, "job_type", None),
            "23502",
            None,
        ),
    ]

    for allow_existing in (False, True):
        async with factory() as caller_db:
            for label, mutator, expected_sqlstate, expected_constraint in scenarios:
                with _run_with_before_insert_mutator(mutator):
                    with pytest.raises(IntegrityError) as exc_info:
                        await svc.enqueue_job(
                            caller_db,
                            user_id=user.id,
                            dataset_id=ds.id,
                            job_type="ingestion",
                            allow_existing=allow_existing,
                        )
                assert not isinstance(exc_info.value, DuplicateActiveJobError), label
                sqlstate, cname = _extract_pg_integrity_metadata(exc_info.value)
                assert sqlstate == expected_sqlstate, f"{label}: got {sqlstate}"
                if expected_constraint is not None:
                    assert cname == expected_constraint, f"{label}: got {cname}"

                # Caller's outer transaction MUST remain alive & healthy after SAVEPOINT rollback
                assert (await caller_db.execute(text("SELECT 1"))).scalar_one() == 1

            # Unknown unique constraint (23505) must also propagate raw IntegrityError
            inner_unk = _FakeDriverError(
                "duplicate key value violates unique constraint",
                sqlstate="23505",
                constraint_name="uq_unknown_custom_constraint",
            )
            outer_unk = _wrap_asyncpg_dbapi_error(inner_unk)
            with patch.object(
                caller_db, "flush", side_effect=IntegrityError("INSERT", {}, outer_unk)
            ):
                with pytest.raises(IntegrityError) as unk_exc:
                    await svc.enqueue_job(
                        caller_db,
                        user_id=user.id,
                        dataset_id=ds.id,
                        job_type="ingestion",
                        allow_existing=allow_existing,
                    )
            assert _extract_pg_integrity_metadata(unk_exc.value) == (
                "23505",
                "uq_unknown_custom_constraint",
            )
            assert (await caller_db.execute(text("SELECT 1"))).scalar_one() == 1
            await caller_db.rollback()


@pytest.mark.asyncio
async def test_p1_01_pg_allow_existing_no_cross_tenant_or_unrelated_type_leak(pg_env):
    """P1-01 Live PostgreSQL: allow_existing=True never returns another tenant's job or unrelated job type,
    and propagates raw IntegrityError if a verified 23505 conflict cannot resolve a matching active row.
    """
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user_a = await tracker.create_user(label="p101_a")
    user_b = await tracker.create_user(label="p101_b")
    ds_a = await tracker.create_dataset(user_a.id, name="p101_a.csv")

    async with factory() as db:
        # Active ml_training job exists on ds_a
        j_ml = await svc.enqueue_job(db, user_id=user_a.id, dataset_id=ds_a.id, job_type="ml_training")
        tracker.job_ids.append(j_ml.id)

        # Enqueueing ingestion with allow_existing=True creates a new ingestion job (does NOT return j_ml!)
        j_ing = await svc.enqueue_job(
            db, user_id=user_a.id, dataset_id=ds_a.id, job_type="ingestion", allow_existing=True
        )
        tracker.job_ids.append(j_ing.id)
        assert j_ing.id != j_ml.id
        assert j_ing.job_type == "ingestion"

        # Enqueueing vector_rebuild with allow_existing=True returns j_ing (same vector class), NOT j_ml
        j_vec_dup = await svc.enqueue_job(
            db, user_id=user_a.id, dataset_id=ds_a.id, job_type="vector_rebuild", allow_existing=True
        )
        assert j_vec_dup.id == j_ing.id

        # User B attempting allow_existing=True on User A's dataset fails closed with DatasetOwnershipError
        with pytest.raises(DatasetOwnershipError):
            await svc.enqueue_job(
                db, user_id=user_b.id, dataset_id=ds_a.id, job_type="ingestion", allow_existing=True
            )
        await db.commit()

    # If a 23505 on uq_processing_jobs_active_vector_per_dataset occurs but no matching active job exists
    # (e.g., concurrent TX completed immediately before lookup), allow_existing=True must NOT hide original IntegrityError
    ds_empty = await tracker.create_dataset(user_a.id, name="p101_race.csv")
    async with factory() as db:
        inner_vec = _FakeDriverError(
            "dup", sqlstate="23505", constraint_name="uq_processing_jobs_active_vector_per_dataset"
        )
        outer_vec = _wrap_asyncpg_dbapi_error(inner_vec)
        with patch.object(db, "flush", side_effect=IntegrityError("INSERT", {}, outer_vec)):
            with pytest.raises(IntegrityError) as race_exc:
                await svc.enqueue_job(
                    db, user_id=user_a.id, dataset_id=ds_empty.id, job_type="ingestion", allow_existing=True
                )
        assert not isinstance(race_exc.value, DuplicateActiveJobError)
        await db.rollback()


@pytest.mark.asyncio
async def test_p1_01_sqlite_fallback_duplicate_vs_unrelated_integrity_errors():
    """P1-01 SQLite: Verify SQLite fallback classifies only active-job partial unique collisions
    and propagates PK, FK, CHECK, and NOT NULL errors as raw IntegrityError.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        svc = JobQueueService(session_factory=factory)

        uid = uuid.uuid4()
        did = uuid.uuid4()
        completed_pk = uuid.uuid4()
        async with factory() as db:
            db.add(
                User(
                    id=uid,
                    email="p101_sqlite@test.datalens.local",
                    password_hash="hash",
                    is_verified=True,
                    is_active=True,
                )
            )
            db.add(Dataset(id=did, user_id=uid, filename="sq.csv", file_size_bytes=64))
            await db.flush()
            db.add(
                ProcessingJob(
                    id=completed_pk,
                    user_id=uid,
                    dataset_id=did,
                    job_type="ingestion",
                    status="completed",
                )
            )
            await db.commit()

        async with factory() as db:
            # 1. Intended active vector & non-vector duplicates -> DuplicateActiveJobError / dedup
            j_ing = await svc.enqueue_job(db, user_id=uid, dataset_id=did, job_type="ingestion")
            with pytest.raises(DuplicateActiveJobError):
                await svc.enqueue_job(
                    db, user_id=uid, dataset_id=did, job_type="vector_rebuild", allow_existing=False
                )
            existing_vec = await svc.enqueue_job(
                db, user_id=uid, dataset_id=did, job_type="vector_rebuild", allow_existing=True
            )
            assert existing_vec.id == j_ing.id

            j_ml = await svc.enqueue_job(db, user_id=uid, dataset_id=did, job_type="ml_training")
            with pytest.raises(DuplicateActiveJobError):
                await svc.enqueue_job(
                    db, user_id=uid, dataset_id=did, job_type="ml_training", allow_existing=False
                )
            existing_ml = await svc.enqueue_job(
                db, user_id=uid, dataset_id=did, job_type="ml_training", allow_existing=True
            )
            assert existing_ml.id == j_ml.id
            await db.commit()

        # 2. Unrelated SQLite IntegrityErrors (PK, CHECK, FK, NOT NULL) -> raw IntegrityError!
        did2 = uuid.uuid4()
        async with factory() as db:
            db.add(Dataset(id=did2, user_id=uid, filename="sq2.csv", file_size_bytes=64))
            await db.commit()

        sqlite_mutators = [
            lambda m, c, t: setattr(t, "id", completed_pk),
            lambda m, c, t: setattr(t, "status", "invalid_status"),
            lambda m, c, t: setattr(t, "dataset_id", uuid.uuid4()),
            lambda m, c, t: setattr(t, "job_type", None),
        ]
        async with factory() as db:
            for mut in sqlite_mutators:
                event.listen(ProcessingJob, "before_insert", mut)
                try:
                    for allow_existing in (False, True):
                        with pytest.raises(IntegrityError) as exc_info:
                            await svc.enqueue_job(
                                db,
                                user_id=uid,
                                dataset_id=did2,
                                job_type="ingestion",
                                allow_existing=allow_existing,
                            )
                        assert not isinstance(exc_info.value, DuplicateActiveJobError)
                        assert (await db.execute(text("SELECT 1"))).scalar_one() == 1
                finally:
                    event.remove(ProcessingJob, "before_insert", mut)
            await db.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_p1_02_unit_rejects_missing_and_invalid_staged_vector_version_before_db_access():
    """P1-02 Part A: None, empty, whitespace, >64 chars, non-string, and NUL versions fail closed BEFORE DB access."""
    svc = JobQueueService()
    mock_db = MagicMock()
    mock_db.execute = AsyncMock()
    mock_db.commit = AsyncMock()
    mock_db.rollback = AsyncMock()

    invalid_versions: List[Any] = [
        None,
        "",
        "   ",
        "\t\n  ",
        "v" * 65,
        12345,
        True,
        ["v_1"],
        "v_abc\x00_e1",
        "\x00v_abc_e1",
    ]

    for bad_ver in invalid_versions:
        mock_db.execute.reset_mock()
        with pytest.raises(InvalidJobRequestError):
            await svc.complete_and_activate_job(
                mock_db,
                job_id=uuid.uuid4(),
                dataset_id=uuid.uuid4(),
                user_id=uuid.uuid4(),
                worker_id="w-p102",
                claim_epoch=1,
                staged_vector_version=bad_ver,
            )
        mock_db.execute.assert_not_awaited()
        mock_db.commit.assert_not_awaited()
        mock_db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_p1_02_pg_vector_activation_contract_job_types_and_fencing(pg_env):
    """P1-02 Live PostgreSQL:
    - Valid ingestion & vector_rebuild activate atomically (with canonical v_{hex}_e{epoch}).
    - ml_training and unsupported DB job_types are rejected with zero job or Dataset mutation.
    - Stale worker, expired lease, wrong worker, and wrong claim_epoch all fail closed and
      preserve any previously active_vector_version untouched.
    """
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="p102_pg")

    # 1. Valid ingestion activates PENDING -> READY atomically
    ds_ing = await tracker.create_dataset(user.id, name="p102_ing.csv", indexing_status="PENDING")
    async with factory() as db:
        j_ing = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_ing.id, job_type="ingestion")
        tracker.job_ids.append(j_ing.id)
        await db.commit()

    c_ing = await svc.claim_next_job(worker_id="w-ing", job_types=["ingestion"])
    assert c_ing is not None
    expected_ing_ver = c_ing.staged_vector_version
    assert expected_ing_ver == f"v_{c_ing.id.hex}_e{c_ing.claim_epoch}"

    async with factory() as db:
        act_ing = await svc.complete_and_activate_job(
            db,
            job_id=c_ing.id,
            dataset_id=ds_ing.id,
            user_id=user.id,
            worker_id="w-ing",
            claim_epoch=c_ing.claim_epoch,
            staged_vector_version=expected_ing_ver,
        )
        await db.commit()
    assert act_ing.activated is True and act_ing.completed is True and act_ing.rowcount == 1
    assert act_ing.active_vector_version == expected_ing_ver
    assert act_ing.previous_active_vector_version is None

    async with factory() as db:
        ds_row = (await db.execute(select(Dataset).where(Dataset.id == ds_ing.id))).scalar_one()
        j_row = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == c_ing.id))).scalar_one()
        assert ds_row.indexing_status == "READY"
        assert ds_row.active_vector_version == expected_ing_ver
        assert j_row.status == "completed"

    # 2. Valid vector_rebuild advances active_vector_version atomically
    async with factory() as db:
        j_rb = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_ing.id, job_type="vector_rebuild")
        tracker.job_ids.append(j_rb.id)
        await db.commit()

    c_rb = await svc.claim_next_job(worker_id="w-rb", job_types=["vector_rebuild"])
    assert c_rb is not None
    expected_rb_ver = c_rb.staged_vector_version

    async with factory() as db:
        act_rb = await svc.complete_and_activate_job(
            db,
            job_id=c_rb.id,
            dataset_id=ds_ing.id,
            user_id=user.id,
            worker_id="w-rb",
            claim_epoch=c_rb.claim_epoch,
            staged_vector_version=expected_rb_ver,
        )
        await db.commit()
    assert act_rb.activated is True and act_rb.completed is True and act_rb.rowcount == 1
    assert act_rb.previous_active_vector_version == expected_ing_ver
    assert act_rb.active_vector_version == expected_rb_ver

    # 3. ml_training job MUST NOT activate or complete via complete_and_activate_job (preserves READY + pointer!)
    async with factory() as db:
        j_ml = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_ing.id, job_type="ml_training")
        tracker.job_ids.append(j_ml.id)
        await db.commit()

    c_ml = await svc.claim_next_job(worker_id="w-ml", job_types=["ml_training"])
    assert c_ml is not None

    async with factory() as db:
        act_ml = await svc.complete_and_activate_job(
            db,
            job_id=c_ml.id,
            dataset_id=ds_ing.id,
            user_id=user.id,
            worker_id="w-ml",
            claim_epoch=c_ml.claim_epoch,
            staged_vector_version=c_ml.staged_vector_version,
        )
        await db.commit()
    assert act_ml.activated is False and act_ml.completed is False and act_ml.rowcount == 0
    assert act_ml.reason == "invalid_job_type"
    assert act_ml.previous_active_vector_version == expected_rb_ver

    async with factory() as db:
        ds_after_ml = (await db.execute(select(Dataset).where(Dataset.id == ds_ing.id))).scalar_one()
        j_ml_after = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == c_ml.id))).scalar_one()
        assert ds_after_ml.indexing_status == "READY"
        assert ds_after_ml.active_vector_version == expected_rb_ver
        assert j_ml_after.status == "processing"  # NOT completed!
        assert j_ml_after.locked_by == "w-ml"

    # 4. Unsupported job_type row directly in DB MUST NOT activate or complete
    ds_unsup = await tracker.create_dataset(user.id, name="p102_unsup.csv", indexing_status="PENDING")
    unsup_jid = uuid.uuid4()
    tracker.job_ids.append(unsup_jid)
    async with factory() as db:
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, "
                " locked_by, locked_at, lease_expires_at) "
                "VALUES (:id, :uid, :did, 'custom_non_vector', 'processing', 1, 1, 'w-unsup', "
                " clock_timestamp(), clock_timestamp() + interval '60 seconds')"
            ),
            {"id": unsup_jid, "uid": user.id, "did": ds_unsup.id},
        )
        await db.commit()

    async with factory() as db:
        act_unsup = await svc.complete_and_activate_job(
            db,
            job_id=unsup_jid,
            dataset_id=ds_unsup.id,
            user_id=user.id,
            worker_id="w-unsup",
            claim_epoch=1,
            staged_vector_version=f"v_{unsup_jid.hex}_e1",
        )
        await db.commit()
    assert act_unsup.activated is False and act_unsup.completed is False and act_unsup.rowcount == 0
    assert act_unsup.reason == "invalid_job_type"

    async with factory() as db:
        ds_u_after = (await db.execute(select(Dataset).where(Dataset.id == ds_unsup.id))).scalar_one()
        j_u_after = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == unsup_jid))).scalar_one()
        assert ds_u_after.indexing_status == "PENDING"
        assert ds_u_after.active_vector_version is None
        assert j_u_after.status == "processing"

    # 5. Wrong worker, wrong epoch, expired lease, and stale swept worker all fail closed
    #    and preserve existing active_vector_version untouched!
    ds_fence = await tracker.create_dataset(
        user.id,
        name="p102_fence.csv",
        indexing_status="READY",
        active_vector_version="v_existing_stable_e1",
    )
    async with factory() as db:
        j_f = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_fence.id, job_type="vector_rebuild")
        tracker.job_ids.append(j_f.id)
        await db.commit()

    c_f = await svc.claim_next_job(worker_id="w-owner", job_types=["vector_rebuild"])
    assert c_f is not None

    # 5a. Wrong worker_id
    async with factory() as db:
        res_wrong_w = await svc.complete_and_activate_job(
            db,
            job_id=c_f.id,
            dataset_id=ds_fence.id,
            user_id=user.id,
            worker_id="w-impostor",
            claim_epoch=c_f.claim_epoch,
            staged_vector_version=c_f.staged_vector_version,
        )
        await db.commit()
    assert res_wrong_w.activated is False and res_wrong_w.rowcount == 0
    assert res_wrong_w.reason == "stale_or_expired_lease"

    # 5b. Wrong claim_epoch:
    # - Mismatched staged_vector_version fails CR-01 pre-DB check with InvalidJobRequestError
    # - Epoch-consistent future version fails DB claim_epoch fence with stale_or_expired_lease
    async with factory() as db:
        with pytest.raises(InvalidJobRequestError):
            await svc.complete_and_activate_job(
                db,
                job_id=c_f.id,
                dataset_id=ds_fence.id,
                user_id=user.id,
                worker_id="w-owner",
                claim_epoch=c_f.claim_epoch + 1,
                staged_vector_version=c_f.staged_vector_version,
            )
        res_wrong_e = await svc.complete_and_activate_job(
            db,
            job_id=c_f.id,
            dataset_id=ds_fence.id,
            user_id=user.id,
            worker_id="w-owner",
            claim_epoch=c_f.claim_epoch + 1,
            staged_vector_version=f"v_{c_f.id.hex}_e{c_f.claim_epoch + 1}",
        )
        await db.commit()
    assert res_wrong_e.activated is False and res_wrong_e.rowcount == 0
    assert res_wrong_e.reason == "stale_or_expired_lease"

    # 5c. Expired lease (valid locked_at <= lease_expires_at in the past)
    async with factory() as db:
        await db.execute(
            text(
                "UPDATE processing_jobs "
                "SET locked_at = clock_timestamp() - interval '30 seconds', "
                "    lease_expires_at = clock_timestamp() - interval '5 seconds' "
                "WHERE id = :jid"
            ),
            {"jid": c_f.id},
        )
        await db.commit()

    async with factory() as db:
        res_exp = await svc.complete_and_activate_job(
            db,
            job_id=c_f.id,
            dataset_id=ds_fence.id,
            user_id=user.id,
            worker_id="w-owner",
            claim_epoch=c_f.claim_epoch,
            staged_vector_version=c_f.staged_vector_version,
        )
        await db.commit()
    assert res_exp.activated is False and res_exp.rowcount == 0
    assert res_exp.reason == "stale_or_expired_lease"

    # 5d. Stale worker after sweep bumps epoch
    sweep = await svc.sweep_expired_leases(batch_size=10)
    assert c_f.id in sweep.requeued_ids

    async with factory() as db:
        res_stale = await svc.complete_and_activate_job(
            db,
            job_id=c_f.id,
            dataset_id=ds_fence.id,
            user_id=user.id,
            worker_id="w-owner",
            claim_epoch=c_f.claim_epoch,
            staged_vector_version=c_f.staged_vector_version,
        )
        await db.commit()
    assert res_stale.activated is False and res_stale.rowcount == 0
    assert res_stale.reason == "stale_or_expired_lease"

    # Existing active_vector_version MUST remain completely unchanged after all 4 failed attempts
    async with factory() as db:
        ds_f_after = (await db.execute(select(Dataset).where(Dataset.id == ds_fence.id))).scalar_one()
        assert ds_f_after.indexing_status == "READY"
        assert ds_f_after.active_vector_version == "v_existing_stable_e1"


# ===========================================================================
# SECTION 7: INDEPENDENT REVIEW REMEDIATION TESTS (CR-01 THROUGH CR-04)
# ===========================================================================


@pytest.mark.asyncio
async def test_cr01_unit_canonical_staged_vector_version_strict_binding_before_db():
    """CR-01 Unit: Enforce exact canonical D-02 format `v_{job_id.hex}_e{claim_epoch}`
    strictly bound to `(job_id, claim_epoch)`, rejecting leading/trailing whitespace,
    wrong UUID/epoch, uppercase/dashed UUIDs, malformed prefixes/epochs, overlength, NUL,
    and non-strings BEFORE any DB interaction.
    """
    svc = JobQueueService()
    mock_db = MagicMock()
    mock_db.execute = AsyncMock()
    mock_db.commit = AsyncMock()
    mock_db.rollback = AsyncMock()

    jid = uuid.uuid4()
    other_jid = uuid.uuid4()
    epoch = 3
    canonical = f"v_{jid.hex}_e{epoch}"

    # Positive check on helper directly
    assert _validate_staged_vector_version(canonical, job_id=jid, claim_epoch=epoch) == canonical

    # Also verify claim_epoch=0 and negative claim_epoch fail closed before DB
    for bad_epoch in (0, -1, True):
        mock_db.execute.reset_mock()
        with pytest.raises(InvalidJobRequestError):
            await svc.complete_and_activate_job(
                mock_db,
                job_id=jid,
                dataset_id=uuid.uuid4(),
                user_id=uuid.uuid4(),
                worker_id="w-cr01",
                claim_epoch=bad_epoch,  # type: ignore[arg-type]
                staged_vector_version=f"v_{jid.hex}_e{bad_epoch}",
            )
        mock_db.execute.assert_not_awaited()
        mock_db.commit.assert_not_awaited()
        mock_db.rollback.assert_not_awaited()

    invalid_versions: List[Any] = [
        None,
        "",
        "   ",
        "\t\n  ",
        f" {canonical}",          # leading whitespace (NO silent normalization!)
        f"{canonical} ",          # trailing whitespace
        f"  {canonical}  ",       # outer whitespace
        f"v_{other_jid.hex}_e{epoch}",  # wrong job UUID
        f"v_{jid.hex}_e{epoch + 1}",    # wrong claim epoch
        f"v_{jid.hex}_e1",              # stale claim epoch
        f"v_{jid.hex.upper()}_e{epoch}",  # uppercase hex
        f"v_{str(jid)}_e{epoch}",       # hyphenated UUID instead of .hex
        f"x_{jid.hex}_e{epoch}",        # malformed prefix
        f"V_{jid.hex}_e{epoch}",        # uppercase prefix
        f"{jid.hex}_e{epoch}",          # missing prefix
        f"v_{jid.hex}_e0{epoch}",       # leading-zero malformed epoch
        f"v_{jid.hex}_e+{epoch}",       # plus-sign epoch
        f"v_{jid.hex}_eabc",            # non-numeric epoch
        f"v_{jid.hex}_{epoch}",         # missing 'e' separator
        f"v_{jid.hex}",                 # missing epoch suffix
        f"{canonical}\x00",             # trailing NUL byte
        f"\x00{canonical}",             # leading NUL byte
        "v" * 65,                       # arbitrary overlength
        12345,                          # int
        True,                           # bool
        ["v_1"],                        # list
        b"v_1",                         # bytes
        "v_arbitrary_valid_looking_e3", # non-canonical plausible string
    ]

    for bad_ver in invalid_versions:
        mock_db.execute.reset_mock()
        with pytest.raises(InvalidJobRequestError):
            await svc.complete_and_activate_job(
                mock_db,
                job_id=jid,
                dataset_id=uuid.uuid4(),
                user_id=uuid.uuid4(),
                worker_id="w-cr01",
                claim_epoch=epoch,
                staged_vector_version=bad_ver,
            )
        mock_db.execute.assert_not_awaited()
        mock_db.commit.assert_not_awaited()
        mock_db.rollback.assert_not_awaited()

    # Extreme claim_epoch whose canonical representation exceeds 64 chars fails before DB
    huge_epoch = 10**35
    huge_ver = f"v_{jid.hex}_e{huge_epoch}"
    assert len(huge_ver) > 64
    mock_db.execute.reset_mock()
    with pytest.raises(InvalidJobRequestError):
        await svc.complete_and_activate_job(
            mock_db,
            job_id=jid,
            dataset_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            worker_id="w-cr01",
            claim_epoch=huge_epoch,
            staged_vector_version=huge_ver,
        )
    mock_db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_cr01_bigint_claim_epoch_boundary_and_all_six_callers_pre_db():
    """CR-01 BIGINT Remediation: Enforce 1 <= claim_epoch <= 9_223_372_036_854_775_807
    BEFORE any database interaction across _validate_claim_epoch, _validate_staged_vector_version,
    and all six JobQueueService callers, without relying on staged-version length limits.
    """
    from enum import IntEnum

    assert _MAX_CLAIM_EPOCH == 9_223_372_036_854_775_807
    assert _MAX_CLAIM_EPOCH == (2**63) - 1

    jid = uuid.uuid4()
    did = uuid.uuid4()
    uid = uuid.uuid4()

    # 1. Valid positive BIGINT boundaries accepted and normalized to builtin int
    class _EpochEnum(IntEnum):
        FIRST = 1

    for valid_epoch in (1, 2, _MAX_CLAIM_EPOCH - 1, _MAX_CLAIM_EPOCH, _EpochEnum.FIRST):
        validated = _validate_claim_epoch(valid_epoch)
        assert validated == int(valid_epoch)
        assert type(validated) is int

    # Canonical staged version at exact BIGINT MAX (55 chars <= 64) is accepted;
    # BIGINT MAX + 1 (also 55 chars <= 64!) MUST fail via BIGINT bound, NOT length cap;
    # trailing characters after epoch MUST fail.
    max_ver = f"v_{jid.hex}_e{_MAX_CLAIM_EPOCH}"
    assert len(max_ver) == 55
    assert _validate_staged_vector_version(max_ver, job_id=jid, claim_epoch=_MAX_CLAIM_EPOCH) == max_ver

    overflow_ver = f"v_{jid.hex}_e{_MAX_CLAIM_EPOCH + 1}"
    assert len(overflow_ver) == 55  # Strictly <= 64: proves BIGINT validator rejects it!
    with pytest.raises(InvalidJobRequestError, match=str(_MAX_CLAIM_EPOCH)):
        _validate_staged_vector_version(overflow_ver, job_id=jid, claim_epoch=_MAX_CLAIM_EPOCH + 1)

    with pytest.raises(InvalidJobRequestError):
        _validate_staged_vector_version(f"v_{jid.hex}_e1x", job_id=jid, claim_epoch=1)

    # Adversarial int subclass overriding __gt__ and __int__ cannot bypass BIGINT upper bound
    class _AdversarialEpoch(int):
        def __gt__(self, other: object) -> bool:
            return False

        def __int__(self) -> int:
            return 1

    with pytest.raises(InvalidJobRequestError, match=str(_MAX_CLAIM_EPOCH)):
        _validate_claim_epoch(_AdversarialEpoch(_MAX_CLAIM_EPOCH + 1))

    # 2. All invalid inputs MUST be rejected BEFORE any session creation or DB execution
    invalid_epochs: List[Any] = [
        _MAX_CLAIM_EPOCH + 1,
        2**63,
        10**35,
        0,
        -1,
        True,
        False,
        1.0,
        "1",
        None,
    ]

    for bad_epoch in invalid_epochs:
        with pytest.raises(InvalidJobRequestError):
            _validate_claim_epoch(bad_epoch)

    spy_factory = MagicMock(side_effect=AssertionError("session_factory must not be called"))
    svc = JobQueueService(session_factory=spy_factory)
    mock_db = MagicMock()
    mock_db.execute = AsyncMock()
    mock_db.begin_nested = MagicMock(side_effect=AssertionError("begin_nested must not be called"))
    mock_db.commit = AsyncMock()
    mock_db.rollback = AsyncMock()
    mock_registry = MagicMock()
    mock_registry.register_model = AsyncMock()

    for bad_epoch in invalid_epochs:
        spy_factory.reset_mock()
        mock_db.execute.reset_mock()
        mock_db.commit.reset_mock()
        mock_db.rollback.reset_mock()
        mock_registry.register_model.reset_mock()

        # Caller 1: complete_and_activate_job (even when version string matches <= 64 chars)
        with pytest.raises(InvalidJobRequestError):
            await svc.complete_and_activate_job(
                mock_db,
                job_id=jid,
                dataset_id=did,
                user_id=uid,
                worker_id="w-cr01",
                claim_epoch=bad_epoch,
                staged_vector_version=f"v_{jid.hex}_e{bad_epoch}",
            )

        # Caller 2: heartbeat_job (queue-owned)
        with pytest.raises(InvalidJobRequestError):
            await svc.heartbeat_job(job_id=jid, worker_id="w-cr01", claim_epoch=bad_epoch)

        # Caller 3: fail_or_retry_job (queue-owned)
        with pytest.raises(InvalidJobRequestError):
            await svc.fail_or_retry_job(job_id=jid, worker_id="w-cr01", claim_epoch=bad_epoch)

        # Caller 4: yield_job_for_shutdown (queue-owned)
        with pytest.raises(InvalidJobRequestError):
            await svc.yield_job_for_shutdown(job_id=jid, worker_id="w-cr01", claim_epoch=bad_epoch)

        # Caller 5: complete_job (caller-owned)
        with pytest.raises(InvalidJobRequestError):
            await svc.complete_job(mock_db, job_id=jid, worker_id="w-cr01", claim_epoch=bad_epoch)

        # Caller 6: complete_ml_training_job (caller-owned)
        with pytest.raises(InvalidJobRequestError):
            await svc.complete_ml_training_job(
                mock_db,
                registry=mock_registry,
                job_id=jid,
                dataset_id=did,
                user_id=uid,
                worker_id="w-cr01",
                claim_epoch=bad_epoch,
                register_model_kwargs={"model": None},
            )

        spy_factory.assert_not_called()
        mock_db.execute.assert_not_awaited()
        mock_db.commit.assert_not_awaited()
        mock_db.rollback.assert_not_awaited()
        mock_registry.register_model.assert_not_awaited()

    # 3. Positive pre-DB pass check at exact BIGINT MAX on complete_and_activate_job
    ok_db = MagicMock()
    ok_db.bind = None
    ok_db.sync_session = None
    no_ds_res = MagicMock()
    no_ds_res.one_or_none.return_value = None
    ok_db.execute = AsyncMock(return_value=no_ds_res)
    act_max = await svc.complete_and_activate_job(
        ok_db,
        job_id=jid,
        dataset_id=did,
        user_id=uid,
        worker_id="w-cr01",
        claim_epoch=_MAX_CLAIM_EPOCH,
        staged_vector_version=max_ver,
    )
    assert act_max.activated is False and act_max.reason == "dataset_not_found_or_deleted"
    assert act_max.claim_epoch == _MAX_CLAIM_EPOCH
    ok_db.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_cr01_pg_rejects_wrong_job_or_epoch_version_preserving_dataset(pg_env):
    """CR-01 Live PostgreSQL: Even with a valid leased vector job, passing another job's or
    epoch's canonical version is rejected BEFORE DB access, leaving job & Dataset untouched.
    """
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="cr01_pg")
    ds = await tracker.create_dataset(
        user.id,
        name="cr01.csv",
        indexing_status="PENDING",
    )

    async with factory() as db:
        j1 = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.append(j1.id)
        await db.commit()

    claimed = await svc.claim_next_job(worker_id="w-cr01", job_types=["ingestion"])
    assert claimed is not None

    # Wrong job UUID & wrong claim epoch & padded canonical fail closed
    for bad_ver in (
        f"v_{uuid.uuid4().hex}_e{claimed.claim_epoch}",
        f"v_{claimed.id.hex}_e{claimed.claim_epoch + 1}",
        f" {claimed.staged_vector_version}",
    ):
        async with factory() as db:
            with pytest.raises(InvalidJobRequestError):
                await svc.complete_and_activate_job(
                    db,
                    job_id=claimed.id,
                    dataset_id=ds.id,
                    user_id=user.id,
                    worker_id="w-cr01",
                    claim_epoch=claimed.claim_epoch,
                    staged_vector_version=bad_ver,
                )
            await db.rollback()

    # Exact canonical version succeeds
    async with factory() as db:
        ok = await svc.complete_and_activate_job(
            db,
            job_id=claimed.id,
            dataset_id=ds.id,
            user_id=user.id,
            worker_id="w-cr01",
            claim_epoch=claimed.claim_epoch,
            staged_vector_version=claimed.staged_vector_version,
        )
        await db.commit()
    assert ok.activated is True and ok.active_vector_version == f"v_{claimed.id.hex}_e{claimed.claim_epoch}"


@pytest.mark.asyncio
async def test_cr02_pg_complete_ml_training_job_restricts_type_and_propagates_reasons(
    pg_env, tmp_path
):
    """CR-02 Live PostgreSQL: `complete_ml_training_job` must:
    - Accept valid `ml_training` job and register 1 MLModel atomically under caller TX control.
    - Reject `ingestion`, `vector_rebuild`, and unsupported DB job types with `reason='invalid_job_type'`,
      rolling back SAVEPOINT (0 MLModels persisted) and leaving job/Dataset untouched.
    - Reject missing job with `reason='job_not_found'` (NOT `'stale_or_expired_lease'`) and 0 MLModels.
    - Reject wrong worker, wrong epoch, and expired lease with `reason='stale_or_expired_lease'` and 0 MLModels.
    - Never commit, rollback, or close caller's session.
    """
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    storage = ModelStorageEngine(storage_root=tmp_path / "cr02_ml")
    registry = ModelRegistry(storage_engine=storage)
    pipeline = _make_fitted_pipeline()

    user = await tracker.create_user(label="cr02_pg")
    ds_ing = await tracker.create_dataset(user.id, name="cr02_ing.csv")
    ds_rb = await tracker.create_dataset(
        user.id, name="cr02_rb.csv", indexing_status="READY", active_vector_version="v_prev_e1"
    )
    ds_unsup = await tracker.create_dataset(user.id, name="cr02_unsup.csv")
    ds_ml = await tracker.create_dataset(user.id, name="cr02_ml.csv")

    def _reg_kwargs(did: uuid.UUID, mid: uuid.UUID) -> Dict[str, Any]:
        tracker.model_ids.append(mid)
        art = storage.save_model(model_object=pipeline, user_id=user.id, dataset_id=did, model_id=mid)
        return {
            "model": None,
            "artifact_metadata": art,
            "model_id": mid,
            "target_column": "y",
            "problem_type": ProblemType.REGRESSION,
            "algorithm_name": "ridge",
            "metrics": {"r2": 0.98},
            "feature_schema": {"x1": "numeric", "x2": "numeric"},
            "idempotency_key": f"cr02-{mid.hex}",
        }

    # 1. Enqueue and claim ingestion, vector_rebuild, and raw unsupported job
    async with factory() as db:
        j_ing = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_ing.id, job_type="ingestion")
        j_rb = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_rb.id, job_type="vector_rebuild")
        unsup_jid = uuid.uuid4()
        tracker.job_ids.extend([j_ing.id, j_rb.id, unsup_jid])
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, "
                " locked_by, locked_at, lease_expires_at) "
                "VALUES (:id, :uid, :did, 'custom_non_vector', 'processing', 1, 1, 'w-unsup', "
                " clock_timestamp(), clock_timestamp() + interval '60 seconds')"
            ),
            {"id": unsup_jid, "uid": user.id, "did": ds_unsup.id},
        )
        await db.commit()

    c_ing = await svc.claim_next_job(worker_id="w-cr02-ing", job_types=["ingestion"])
    c_rb = await svc.claim_next_job(worker_id="w-cr02-rb", job_types=["vector_rebuild"])
    assert c_ing is not None and c_rb is not None

    rejected_cases = [
        ("ingestion", c_ing.id, ds_ing.id, "w-cr02-ing", c_ing.claim_epoch, "invalid_job_type"),
        ("vector_rebuild", c_rb.id, ds_rb.id, "w-cr02-rb", c_rb.claim_epoch, "invalid_job_type"),
        ("unsupported", unsup_jid, ds_unsup.id, "w-unsup", 1, "invalid_job_type"),
        ("missing_job", uuid.uuid4(), ds_ml.id, "w-cr02-ml", 1, "job_not_found"),
    ]

    for label, jid, did, wid, ep, expected_reason in rejected_cases:
        mid = uuid.uuid4()
        kwargs = _reg_kwargs(did, mid)
        async with factory() as caller_db:
            res = await svc.complete_ml_training_job(
                caller_db,
                registry=registry,
                job_id=jid,
                dataset_id=did,
                user_id=user.id,
                worker_id=wid,
                claim_epoch=ep,
                register_model_kwargs=kwargs,
            )
            assert res.completed is False, label
            assert res.rowcount == 0, label
            assert res.ml_model is None, label
            assert res.reason == expected_reason, f"{label}: got {res.reason}"
            # Caller session MUST remain open, alive, and under caller control
            assert caller_db.in_transaction()
            await caller_db.commit()

        async with factory() as check_db:
            assert (await check_db.execute(select(MLModel).where(MLModel.id == mid))).scalar_one_or_none() is None
            if label != "missing_job":
                j_after = (await check_db.execute(select(ProcessingJob).where(ProcessingJob.id == jid))).scalar_one()
                assert j_after.status == "processing"

    # 2. Valid ml_training job: wrong worker, wrong epoch, expired lease -> stale_or_expired_lease + 0 models
    async with factory() as db:
        j_ml = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_ml.id, job_type="ml_training")
        tracker.job_ids.append(j_ml.id)
        await db.commit()

    c_ml = await svc.claim_next_job(worker_id="w-cr02-ml", job_types=["ml_training"])
    assert c_ml is not None

    for label, wid, ep in (
        ("wrong_worker", "w-impostor", c_ml.claim_epoch),
        ("wrong_epoch", "w-cr02-ml", c_ml.claim_epoch + 1),
    ):
        mid = uuid.uuid4()
        async with factory() as caller_db:
            res = await svc.complete_ml_training_job(
                caller_db,
                registry=registry,
                job_id=c_ml.id,
                dataset_id=ds_ml.id,
                user_id=user.id,
                worker_id=wid,
                claim_epoch=ep,
                register_model_kwargs=_reg_kwargs(ds_ml.id, mid),
            )
            assert res.completed is False and res.reason == "stale_or_expired_lease", label
            await caller_db.commit()
        async with factory() as check_db:
            assert (await check_db.execute(select(MLModel).where(MLModel.id == mid))).scalar_one_or_none() is None

    # Expired lease check
    async with factory() as db:
        await db.execute(
            text(
                "UPDATE processing_jobs "
                "SET locked_at = clock_timestamp() - interval '30 seconds', "
                "    lease_expires_at = clock_timestamp() - interval '5 seconds' "
                "WHERE id = :jid"
            ),
            {"jid": c_ml.id},
        )
        await db.commit()

    exp_mid = uuid.uuid4()
    async with factory() as caller_db:
        res_exp = await svc.complete_ml_training_job(
            caller_db,
            registry=registry,
            job_id=c_ml.id,
            dataset_id=ds_ml.id,
            user_id=user.id,
            worker_id="w-cr02-ml",
            claim_epoch=c_ml.claim_epoch,
            register_model_kwargs=_reg_kwargs(ds_ml.id, exp_mid),
        )
        assert res_exp.completed is False and res_exp.reason == "stale_or_expired_lease"
        await caller_db.commit()
    async with factory() as check_db:
        assert (await check_db.execute(select(MLModel).where(MLModel.id == exp_mid))).scalar_one_or_none() is None

    # Re-extend lease -> valid completion under caller TX control (not visible until commit)
    async with factory() as db:
        await db.execute(
            text(
                "UPDATE processing_jobs "
                "SET locked_at = clock_timestamp(), "
                "    lease_expires_at = clock_timestamp() + interval '60 seconds' "
                "WHERE id = :jid"
            ),
            {"jid": c_ml.id},
        )
        await db.commit()

    ok_mid = uuid.uuid4()
    ok_kwargs = _reg_kwargs(ds_ml.id, ok_mid)
    async with factory() as caller_db:
        res_ok = await svc.complete_ml_training_job(
            caller_db,
            registry=registry,
            job_id=c_ml.id,
            dataset_id=ds_ml.id,
            user_id=user.id,
            worker_id="w-cr02-ml",
            claim_epoch=c_ml.claim_epoch,
            register_model_kwargs=ok_kwargs,
            metadata_patch={"model_id": str(ok_mid)},
        )
        assert res_ok.completed is True and res_ok.rowcount == 1 and res_ok.ml_model is not None
        assert res_ok.reason is None
        # Must remain uncommitted before caller_db.commit()
        async with factory() as obs_db:
            assert (await obs_db.execute(select(MLModel).where(MLModel.id == ok_mid))).scalar_one_or_none() is None
            j_mid = (await obs_db.execute(select(ProcessingJob).where(ProcessingJob.id == c_ml.id))).scalar_one()
            assert j_mid.status == "processing"
        await caller_db.commit()

    async with factory() as check_db:
        saved_m = (await check_db.execute(select(MLModel).where(MLModel.id == ok_mid))).scalar_one_or_none()
        saved_j = (await check_db.execute(select(ProcessingJob).where(ProcessingJob.id == c_ml.id))).scalar_one()
        assert saved_m is not None and saved_m.status == "active"
        assert saved_j.status == "completed"


def test_cr03_unit_hardened_pg_metadata_extraction_and_adversarial_chains():
    """CR-03 Unit: Metadata extraction requires BOTH sqlstate and constraint_name on the SAME
    exception object, ignores `__context__`, blocks split-object `__cause__`, handles cycles,
    and supports psycopg `.diag.constraint_name`.
    """

    class _Diag:
        def __init__(self, constraint_name: Optional[str]) -> None:
            self.constraint_name = constraint_name

    class _PsycopgError(Exception):
        def __init__(self, msg: str, *, pgcode: Optional[str], cname: Optional[str]) -> None:
            super().__init__(msg)
            self.pgcode = pgcode
            self.diag = _Diag(cname)

    # 1. Normal asyncpg SQLAlchemy wrapper (actual AsyncAdapt_asyncpg_dbapi.Error)
    inner_same = _FakeDriverError(
        "dup",
        sqlstate="23505",
        constraint_name="uq_processing_jobs_active_vector_per_dataset",
    )
    outer_wrap = _wrap_asyncpg_dbapi_error(inner_same)
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, outer_wrap), is_pg=True, is_vector=True
    ) is True

    # 2. Same underlying exception directly on exc.orig
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, inner_same), is_pg=True, is_vector=True
    ) is True

    # 3. Adversarial Case 3: sqlstate on outer, matching constraint_name (even full dup) on __context__ -> MUST be False!
    ctx_dup = _FakeDriverError(
        "prior dup",
        sqlstate="23505",
        constraint_name="uq_processing_jobs_active_vector_per_dataset",
    )
    unrelated_with_context = _FakeDriverError("other", sqlstate="23505", constraint_name=None)
    unrelated_with_context.__context__ = ctx_dup
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, unrelated_with_context), is_pg=True, is_vector=True
    ) is False

    # 4. Adversarial Case 4: sqlstate on outer, constraint_name ONLY (sqlstate=None) on __cause__ -> MUST be False!
    split_cause = _FakeDriverError(
        "split cause",
        sqlstate=None,
        constraint_name="uq_processing_jobs_active_vector_per_dataset",
    )
    outer_split = _FakeDriverError("outer", sqlstate="23505", constraint_name=None)
    outer_split.__cause__ = split_cause
    exc_split = IntegrityError("INSERT", {}, outer_split)
    assert _is_active_job_duplicate_integrity_error(exc_split, is_pg=True, is_vector=True) is False
    assert _extract_pg_integrity_metadata(exc_split) == ("23505", None)

    # Also reverse split: constraint_name on outer, sqlstate ONLY on __cause__ -> MUST be False!
    rev_cause = _FakeDriverError("rev cause", sqlstate="23505", constraint_name=None)
    rev_outer = _FakeDriverError(
        "rev outer",
        sqlstate=None,
        constraint_name="uq_processing_jobs_active_vector_per_dataset",
    )
    rev_outer.__cause__ = rev_cause
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, rev_outer), is_pg=True, is_vector=True
    ) is False

    # Also outer has pk_processing_jobs while __cause__ has matching constraint only -> False!
    pk_outer = _FakeDriverError("pk", sqlstate="23505", constraint_name="pk_processing_jobs")
    pk_outer.__cause__ = split_cause
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, pk_outer), is_pg=True, is_vector=True
    ) is False

    # 5. Cyclic exception references -> terminates safely without infinite recursion
    cyc_a = _FakeDriverError("cyc_a", sqlstate="23505", constraint_name=None)
    cyc_b = _FakeDriverError("cyc_b", sqlstate=None, constraint_name=None)
    cyc_a.__cause__ = cyc_b
    cyc_b.__cause__ = cyc_a
    cyc_b.driver_exception = cyc_b
    exc_cyc = IntegrityError("INSERT", {}, cyc_a)
    assert _extract_pg_integrity_metadata(exc_cyc) == ("23505", None)
    assert _is_active_job_duplicate_integrity_error(exc_cyc, is_pg=True, is_vector=True) is False

    # 6. psycopg .diag.constraint_name support (same object vs split object)
    psy_vec = _PsycopgError(
        "dup", pgcode="23505", cname="uq_processing_jobs_active_vector_per_dataset"
    )
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, psy_vec), is_pg=True, is_vector=True
    ) is True
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, psy_vec), is_pg=True, is_vector=False
    ) is False

    psy_missing_code = _PsycopgError(
        "dup", pgcode=None, cname="uq_processing_jobs_active_vector_per_dataset"
    )
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, psy_missing_code), is_pg=True, is_vector=True
    ) is False

    psy_split_outer = _PsycopgError("outer", pgcode="23505", cname=None)
    psy_split_outer.__cause__ = psy_missing_code
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, psy_split_outer), is_pg=True, is_vector=True
    ) is False


def test_cr03_fail_closed_cause_isolation_and_cross_sqlstate_guard():
    """CR-03 Remediation Unit:
    - Scenario D: Unrelated `__cause__` carrying a complete (23505, active-job index) signature
      MUST NOT classify an incomplete outer IntegrityError as an active-job duplicate.
    - Scenario E: Cross-SQLSTATE override (`23502` NOT NULL outer + `23505` active-job cause,
      OR mismatched SQLSTATE between trusted wrapper and driver) MUST fail closed.
    - Untrusted non-SQLAlchemy exception exposing `.driver_exception` MUST NOT be unwrapped.
    - Trusted `AsyncAdapt_asyncpg_dbapi.Error` with `orig=None` and unrelated `__cause__` MUST fail closed.
    """
    full_vec_dup = _FakeDriverError(
        "prior vector dup",
        sqlstate="23505",
        constraint_name="uq_processing_jobs_active_vector_per_dataset",
    )
    full_non_vec_dup = _FakeDriverError(
        "prior non-vector dup",
        sqlstate="23505",
        constraint_name="uq_processing_jobs_active_non_vector_per_dataset_type",
    )

    # Scenario D (plain outer 23505/None + unrelated full duplicate __cause__) -> False!
    outer_anon_23505 = _FakeDriverError("anon unique", sqlstate="23505", constraint_name=None)
    outer_anon_23505.__cause__ = full_vec_dup
    exc_d = IntegrityError("INSERT", {}, outer_anon_23505)
    assert _extract_pg_integrity_metadata(exc_d) == ("23505", None)
    assert _is_active_job_duplicate_integrity_error(exc_d, is_pg=True, is_vector=True) is False
    assert _is_active_job_duplicate_integrity_error(exc_d, is_pg=True, is_vector=False) is False

    # Scenario D on trusted wrapper constructed with orig=None + unrelated __cause__ -> False!
    empty_wrapper = _wrap_asyncpg_dbapi_error(None, message="no orig")
    empty_wrapper.sqlstate = "23505"
    empty_wrapper.__cause__ = full_vec_dup
    exc_d_wrap = IntegrityError("INSERT", {}, empty_wrapper)
    assert _extract_pg_integrity_metadata(exc_d_wrap) == ("23505", None)
    assert _is_active_job_duplicate_integrity_error(exc_d_wrap, is_pg=True, is_vector=True) is False

    # Scenario E (mandatory regression): NOT NULL 23502/None + unrelated 23505 full duplicate __cause__ -> False!
    outer_not_null = _FakeDriverError("not null", sqlstate="23502", constraint_name=None)
    outer_not_null.__cause__ = full_vec_dup
    exc_e = IntegrityError("INSERT", {}, outer_not_null)
    assert _extract_pg_integrity_metadata(exc_e) == ("23502", None)
    assert _is_active_job_duplicate_integrity_error(exc_e, is_pg=True, is_vector=True) is False
    assert _is_active_job_duplicate_integrity_error(exc_e, is_pg=True, is_vector=False) is False

    # Scenario E on trusted wrapper with contradictory SQLSTATE (wrapper=23502, driver=23505) -> False!
    mismatch_wrapper = _wrap_asyncpg_dbapi_error(full_vec_dup, message="mismatched wrapper")
    mismatch_wrapper.sqlstate = "23502"
    mismatch_wrapper.pgcode = "23502"
    exc_e_wrap = IntegrityError("INSERT", {}, mismatch_wrapper)
    assert _extract_pg_integrity_metadata(exc_e_wrap) == ("23502", None)
    assert _is_active_job_duplicate_integrity_error(exc_e_wrap, is_pg=True, is_vector=True) is False

    # Scenario B/C even on trusted wrapper (incomplete driver metadata) -> False!
    split_drv = _FakeDriverError(
        "no code", sqlstate=None, constraint_name="uq_processing_jobs_active_vector_per_dataset"
    )
    split_wrap = _wrap_asyncpg_dbapi_error(split_drv)
    split_wrap.sqlstate = "23505"
    assert _is_active_job_duplicate_integrity_error(
        IntegrityError("INSERT", {}, split_wrap), is_pg=True, is_vector=True
    ) is False

    # Untrusted non-SQLAlchemy exception with forged .driver_exception attribute -> False!
    forged_untrusted = _FakeDriverError(
        "forged", sqlstate="23505", constraint_name=None, driver_exception=full_vec_dup
    )
    exc_forged = IntegrityError("INSERT", {}, forged_untrusted)
    assert _extract_pg_integrity_metadata(exc_forged) == ("23505", None)
    assert _is_active_job_duplicate_integrity_error(exc_forged, is_pg=True, is_vector=True) is False

    # Scenario G (positive): genuine SQLAlchemy AsyncAdapt_asyncpg_dbapi wrapper detects both indexes
    ok_vec_exc = IntegrityError("INSERT", {}, _wrap_asyncpg_dbapi_error(full_vec_dup))
    assert _extract_pg_integrity_metadata(ok_vec_exc) == (
        "23505",
        "uq_processing_jobs_active_vector_per_dataset",
    )
    assert _is_active_job_duplicate_integrity_error(ok_vec_exc, is_pg=True, is_vector=True) is True
    assert _is_active_job_duplicate_integrity_error(ok_vec_exc, is_pg=True, is_vector=False) is False

    ok_non_vec_exc = IntegrityError("INSERT", {}, _wrap_asyncpg_dbapi_error(full_non_vec_dup))
    assert _extract_pg_integrity_metadata(ok_non_vec_exc) == (
        "23505",
        "uq_processing_jobs_active_non_vector_per_dataset_type",
    )
    assert _is_active_job_duplicate_integrity_error(ok_non_vec_exc, is_pg=True, is_vector=False) is True
    assert _is_active_job_duplicate_integrity_error(ok_non_vec_exc, is_pg=True, is_vector=True) is False


@pytest.mark.asyncio
async def test_cr03_pg_enqueue_savepoint_rejects_unrelated_cause_and_23502_override(pg_env):
    """CR-03 Live PostgreSQL + SAVEPOINT:
    Even when a matching active vector job already exists on the dataset, `enqueue_job` with
    both `allow_existing=False` and `allow_existing=True` MUST propagate raw `IntegrityError`
    (and preserve caller's outer TX via SAVEPOINT) for:
      - Scenario D: outer 23505/None with unrelated full duplicate `__cause__`
      - Scenario E: outer 23502 NOT NULL/None with unrelated full 23505 duplicate `__cause__`
    while continuing to detect genuine live PostgreSQL active-job duplicates properly.
    """
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="cr03_pg")
    ds = await tracker.create_dataset(user.id, name="cr03_pg.csv")

    # Seed a genuine active ingestion job so allow_existing=True WOULD return it if misclassified
    async with factory() as db:
        active_job = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.append(active_job.id)
        await db.commit()

    full_vec_dup = _FakeDriverError(
        "prior dup",
        sqlstate="23505",
        constraint_name="uq_processing_jobs_active_vector_per_dataset",
    )

    outer_d = _FakeDriverError("anon unique", sqlstate="23505", constraint_name=None)
    outer_d.__cause__ = full_vec_dup

    outer_e = _FakeDriverError("not null", sqlstate="23502", constraint_name=None)
    outer_e.__cause__ = full_vec_dup

    for allow_existing in (False, True):
        async with factory() as caller_db:
            for label, fake_orig in (("scenario_d_anon_23505", outer_d), ("scenario_e_not_null_23502", outer_e)):
                with patch.object(
                    caller_db, "flush", side_effect=IntegrityError("INSERT", {}, fake_orig)
                ):
                    with pytest.raises(IntegrityError) as exc_info:
                        await svc.enqueue_job(
                            caller_db,
                            user_id=user.id,
                            dataset_id=ds.id,
                            job_type="vector_rebuild",
                            allow_existing=allow_existing,
                        )
                assert not isinstance(exc_info.value, DuplicateActiveJobError), label
                # Caller's outer TX survives via SAVEPOINT rollback
                assert (await caller_db.execute(text("SELECT 1"))).scalar_one() == 1
            await caller_db.rollback()

    # Genuine live PostgreSQL duplicate via real asyncpg wrapper STILL classifies accurately
    async with factory() as caller_db:
        with pytest.raises(DuplicateActiveJobError):
            await svc.enqueue_job(
                caller_db,
                user_id=user.id,
                dataset_id=ds.id,
                job_type="vector_rebuild",
                allow_existing=False,
            )
        deduped = await svc.enqueue_job(
            caller_db,
            user_id=user.id,
            dataset_id=ds.id,
            job_type="vector_rebuild",
            allow_existing=True,
        )
        assert deduped.id == active_job.id
        await caller_db.rollback()


@pytest.mark.asyncio
async def test_cr04_vector_job_types_immutable_and_migration_0005_consistent(pg_env):
    """CR-04 Unit + Live PG: Verify `vector_job_types` is fixed to canonical Migration 0005
    `('ingestion', 'vector_rebuild')`, rejects custom overrides, supports custom non-vector
    job types cleanly in enqueue/dedup/sync, and matches Migration 0005 & ORM predicates.
    """
    import importlib
    from dataclasses import FrozenInstanceError

    # 1. Default canonical vector types and runtime immutability
    assert VECTOR_JOB_TYPES == frozenset({"ingestion", "vector_rebuild"})
    cfg = JobQueueConfig()
    assert cfg.vector_job_types == VECTOR_JOB_TYPES
    with pytest.raises(FrozenInstanceError):
        cfg.vector_job_types = frozenset({"custom_vec"})  # type: ignore[misc]

    # 2. Attempted custom vector_job_types overrides fail closed
    for bad_vec_cfg in (
        frozenset({"ingestion"}),
        frozenset({"ingestion", "vector_rebuild", "custom_vec"}),
        frozenset({"ml_training"}),
        "ingestion",
        123,
    ):
        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(vector_job_types=bad_vec_cfg)  # type: ignore[arg-type]

    # 3. Non-vector job configuration is allowed without altering canonical vector_job_types
    ml_only_cfg = JobQueueConfig(allowed_job_types=frozenset({"ml_training"}))
    assert ml_only_cfg.vector_job_types == VECTOR_JOB_TYPES

    ext_non_vec_cfg = JobQueueConfig(
        allowed_job_types=frozenset({"ingestion", "vector_rebuild", "ml_training", "custom_report"})
    )
    assert ext_non_vec_cfg.vector_job_types == VECTOR_JOB_TYPES

    # Blank / untrimmed / NUL entries in allowed_job_types fail closed
    for bad_allowed in (frozenset(), frozenset({""}), frozenset({"  ml_training"}), frozenset({"a\x00b"}), "ml_training"):
        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(allowed_job_types=bad_allowed)  # type: ignore[arg-type]

    # 4. Programmatic consistency with Migration 0005 & ProcessingJob ORM partial unique predicates
    import importlib.util

    mig_path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0005_job_queue_schema.py"
    spec = importlib.util.spec_from_file_location("mig_0005_cr04_check", mig_path)
    assert spec is not None and spec.loader is not None
    mig_0005 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig_0005)
    for expected_v in VECTOR_JOB_TYPES:
        assert f"'{expected_v}'" in mig_0005.ACTIVE_VECTOR_WHERE
        assert f"'{expected_v}'" in mig_0005.ACTIVE_NON_VECTOR_WHERE
    pj_indexes = {idx.name: idx for idx in ProcessingJob.__table__.indexes}
    assert "uq_processing_jobs_active_vector_per_dataset" in pj_indexes
    assert "uq_processing_jobs_active_non_vector_per_dataset_type" in pj_indexes

    # 5. Live PG: custom_report uses non-vector index (`uq_processing_jobs_active_non_vector_per_dataset_type`)
    #    and terminal failure of custom_report does NOT mark Dataset FAILED, while ingestion DOES.
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory, config=ext_non_vec_cfg)
    user = await tracker.create_user(label="cr04_pg")
    ds = await tracker.create_dataset(user.id, name="cr04.csv", indexing_status="PENDING")

    async with factory() as db:
        j_rep = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="custom_report")
        j_ing = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.extend([j_rep.id, j_ing.id])
        # Duplicate custom_report triggers DuplicateActiveJobError (non-vector partial index)
        with pytest.raises(DuplicateActiveJobError):
            await svc.enqueue_job(
                db, user_id=user.id, dataset_id=ds.id, job_type="custom_report", allow_existing=False
            )
        dedup_rep = await svc.enqueue_job(
            db, user_id=user.id, dataset_id=ds.id, job_type="custom_report", allow_existing=True
        )
        assert dedup_rep.id == j_rep.id
        await db.commit()

    # Terminal failure of custom_report does NOT sync Dataset FAILED
    c_rep = await svc.claim_next_job(worker_id="w-cr04-rep", job_types=["custom_report"])
    assert c_rep is not None
    fail_rep = await svc.fail_or_retry_job(
        job_id=c_rep.id, worker_id="w-cr04-rep", claim_epoch=c_rep.claim_epoch, permanent=True, error_message="rep err"
    )
    assert fail_rep.terminal is True and fail_rep.dataset_synced is False
    async with factory() as db:
        ds_mid = (await db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one()
        assert ds_mid.indexing_status == "PENDING"

    # Terminal failure of canonical ingestion DOES sync Dataset FAILED
    c_ing = await svc.claim_next_job(worker_id="w-cr04-ing", job_types=["ingestion"])
    assert c_ing is not None
    fail_ing = await svc.fail_or_retry_job(
        job_id=c_ing.id, worker_id="w-cr04-ing", claim_epoch=c_ing.claim_epoch, permanent=True, error_message="ing err"
    )
    assert fail_ing.terminal is True and fail_ing.dataset_synced is True
    async with factory() as db:
        ds_after = (await db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one()
        assert ds_after.indexing_status == "FAILED"


# ===========================================================================
# SECTION 8: STAGE 2 P2-02 REMEDIATION TESTS (SHUTDOWN YIELD COUNTER CAP)
# ===========================================================================


@pytest.mark.asyncio
async def test_p2_02_unit_strict_max_yields_input_validation_config_and_runtime():
    """P2-02 Scenario D: Strict non-negative integer validation for both
    `JobQueueConfig.max_shutdown_yields` and `yield_job_for_shutdown(max_yields=...)`.
    Explicitly rejects bool, float (including 2.0/0.0), strings, Decimal/Fraction/complex,
    negative integers, PostgreSQL int32 overflow, and adversarial int subclasses BEFORE any DB call.
    """
    from decimal import Decimal
    from enum import IntEnum
    from fractions import Fraction

    assert _MAX_SHUTDOWN_YIELDS == 2_147_483_647
    assert _MAX_SHUTDOWN_YIELDS == (2**31) - 1

    class _YieldEnum(IntEnum):
        ZERO = 0
        TWO = 2

    class _AdversarialNegInt(int):
        def __lt__(self, other: object) -> bool:
            return False

        def __int__(self) -> int:
            return 0

    class _AdversarialHugeInt(int):
        def __gt__(self, other: object) -> bool:
            return False

        def __int__(self) -> int:
            return 1

    # 1. Valid non-negative integers (including 0, max int32, and IntEnum) accepted & normalized to int
    for valid_val in (0, 1, 2, 5, _MAX_SHUTDOWN_YIELDS, _YieldEnum.ZERO, _YieldEnum.TWO):
        norm = _validate_max_yields(valid_val)
        assert norm == int(valid_val)
        assert type(norm) is int

        cfg = JobQueueConfig(max_shutdown_yields=valid_val)
        assert cfg.max_shutdown_yields == int(valid_val)
        assert type(cfg.max_shutdown_yields) is int

    # 2. Invalid values rejected consistently in validator, JobQueueConfig, and yield_job_for_shutdown
    invalid_values: List[Any] = [
        True,
        False,
        0.0,
        2.0,
        2.5,
        float("inf"),
        float("nan"),
        -1,
        -100,
        "0",
        "2",
        "invalid",
        "",
        Decimal("2"),
        Fraction(2, 1),
        complex(2, 0),
        [2],
        _MAX_SHUTDOWN_YIELDS + 1,
        2**31,
        _AdversarialNegInt(-1),
        _AdversarialHugeInt(_MAX_SHUTDOWN_YIELDS + 1),
    ]

    spy_factory = MagicMock(side_effect=AssertionError("session_factory must not be called"))
    svc = JobQueueService(session_factory=spy_factory)
    jid = uuid.uuid4()

    for bad_val in invalid_values:
        with pytest.raises(InvalidJobRequestError):
            _validate_max_yields(bad_val)

        with pytest.raises(InvalidJobRequestError):
            JobQueueConfig(max_shutdown_yields=bad_val)  # type: ignore[arg-type]

        spy_factory.reset_mock()
        with pytest.raises(InvalidJobRequestError):
            await svc.yield_job_for_shutdown(
                job_id=jid,
                worker_id="w-p202",
                claim_epoch=1,
                max_yields=bad_val,  # type: ignore[arg-type]
            )
        spy_factory.assert_not_called()


@pytest.mark.asyncio
async def test_p2_02_pg_shutdown_yield_boundaries_zero_cap_and_historical_over_limit(pg_env):
    """P2-02 Scenarios A, B, C, F, G (Live PostgreSQL):
    - Scenario A: max_yields=0 refuses first yield, fails job, keeps counter at 0, no attempt refund, syncs TX2.
    - Scenario B/C: max-1 accepted (increments to max & refunds), max refused (stays max & fails),
      historical max+1 refused without incrementing past historical value (stays max+1).
    - Scenario F: Stale claim_epoch and expired lease do not mutate counter or status.
    - Scenario G: Preserves TX2 vector-only & READY-dataset protection semantics unchanged.
    """
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory, config=JobQueueConfig(max_shutdown_yields=5))
    user = await tracker.create_user(label="p202_bounds")

    # --- Scenario A: max_yields = 0 (first yield refused immediately; counter remains 0) ---
    ds_zero = await tracker.create_dataset(user.id, name="p202_zero.csv", indexing_status="PENDING")
    async with factory() as db:
        j_zero = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_zero.id, job_type="ingestion")
        tracker.job_ids.append(j_zero.id)
        await db.commit()

    c_zero = await svc.claim_next_job(worker_id="w-zero", job_types=["ingestion"])
    assert c_zero is not None and c_zero.id == j_zero.id
    assert c_zero.attempt_count == 1 and c_zero.shutdown_yield_count == 0

    y_zero = await svc.yield_job_for_shutdown(
        job_id=c_zero.id, worker_id="w-zero", claim_epoch=c_zero.claim_epoch, max_yields=0
    )
    assert y_zero.applied is True and y_zero.rowcount == 1
    assert y_zero.new_status == JobStatus.FAILED.value
    assert y_zero.exhausted is True
    assert y_zero.shutdown_yield_count == 0
    assert y_zero.attempt_count == 1  # NOT refunded
    assert y_zero.new_claim_epoch == c_zero.claim_epoch + 1
    assert y_zero.dataset_synced is True

    async with factory() as db:
        row_zero = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j_zero.id))).scalar_one()
        ds_zero_after = (await db.execute(select(Dataset).where(Dataset.id == ds_zero.id))).scalar_one()
        assert row_zero.status == JobStatus.FAILED.value
        assert row_zero.shutdown_yield_count == 0
        assert row_zero.attempt_count == 1
        assert row_zero.claim_epoch == c_zero.claim_epoch + 1
        assert row_zero.completed_at is not None
        assert row_zero.error_message == "Exceeded maximum shutdown yield limit."
        assert ds_zero_after.indexing_status == "FAILED"

    # --- Scenario C (max - 1 -> max -> refused at max) + Scenario F (stale/expired) ---
    ds_b = await tracker.create_dataset(
        user.id,
        name="p202_boundary.csv",
        indexing_status="READY",
        active_vector_version="v_keep_ready_e1",
    )
    async with factory() as db:
        j_b = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_b.id, job_type="vector_rebuild")
        tracker.job_ids.append(j_b.id)
        await db.commit()

    c_b1 = await svc.claim_next_job(worker_id="w-bnd", job_types=["vector_rebuild"])
    assert c_b1 is not None and c_b1.id == j_b.id

    # Seed counter to max_yields - 1 (4 for max_yields=5)
    async with factory() as db:
        await db.execute(
            text("UPDATE processing_jobs SET shutdown_yield_count = 4 WHERE id = :id"),
            {"id": j_b.id},
        )
        await db.commit()

    # Scenario F1: Stale claim_epoch at max-1 MUST NOT mutate counter
    y_stale = await svc.yield_job_for_shutdown(
        job_id=j_b.id, worker_id="w-bnd", claim_epoch=c_b1.claim_epoch + 99, max_yields=5
    )
    assert y_stale.applied is False and y_stale.rowcount == 0
    async with factory() as db:
        row_mid = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j_b.id))).scalar_one()
        assert row_mid.shutdown_yield_count == 4 and row_mid.status == JobStatus.PROCESSING.value

    # Yield at max - 1 (4 < 5): accepted -> counter becomes 5, status pending, attempt refunded
    y_b_accept = await svc.yield_job_for_shutdown(
        job_id=j_b.id, worker_id="w-bnd", claim_epoch=c_b1.claim_epoch, max_yields=5
    )
    assert y_b_accept.applied is True and y_b_accept.new_status == JobStatus.PENDING.value
    assert y_b_accept.exhausted is False
    assert y_b_accept.shutdown_yield_count == 5
    assert y_b_accept.attempt_count == 0

    # Re-claim at count == max (5 == 5)
    c_b2 = await svc.claim_next_job(worker_id="w-bnd", job_types=["vector_rebuild"])
    assert c_b2 is not None and c_b2.id == j_b.id and c_b2.shutdown_yield_count == 5

    # Scenario F2: Expired lease at count == max MUST NOT mutate counter or fail job
    async with factory() as db:
        await db.execute(
            text(
                "UPDATE processing_jobs "
                "SET locked_at = clock_timestamp() - interval '30 seconds', "
                "    lease_expires_at = clock_timestamp() - interval '5 seconds' "
                "WHERE id = :id"
            ),
            {"id": j_b.id},
        )
        await db.commit()
    y_b_exp = await svc.yield_job_for_shutdown(
        job_id=j_b.id, worker_id="w-bnd", claim_epoch=c_b2.claim_epoch, max_yields=5
    )
    assert y_b_exp.applied is False and y_b_exp.rowcount == 0
    async with factory() as db:
        row_exp = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j_b.id))).scalar_one()
        assert row_exp.shutdown_yield_count == 5 and row_exp.status == JobStatus.PROCESSING.value

    # Restore valid lease and yield at count == max (5 == 5) -> refused, stays 5, failed, READY preserved (Scenario G)
    async with factory() as db:
        await db.execute(
            text("UPDATE processing_jobs SET lease_expires_at = clock_timestamp() + interval '60 seconds' WHERE id = :id"),
            {"id": j_b.id},
        )
        await db.commit()
    y_b_refuse = await svc.yield_job_for_shutdown(
        job_id=j_b.id, worker_id="w-bnd", claim_epoch=c_b2.claim_epoch, max_yields=5
    )
    assert y_b_refuse.applied is True and y_b_refuse.new_status == JobStatus.FAILED.value
    assert y_b_refuse.exhausted is True
    assert y_b_refuse.shutdown_yield_count == 5  # MUST remain 5 (not 6!)
    assert y_b_refuse.attempt_count == 1
    assert y_b_refuse.dataset_synced is False  # READY dataset with active pointer preserved

    async with factory() as db:
        row_b_final = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j_b.id))).scalar_one()
        ds_b_final = (await db.execute(select(Dataset).where(Dataset.id == ds_b.id))).scalar_one()
        assert row_b_final.shutdown_yield_count == 5 and row_b_final.status == JobStatus.FAILED.value
        assert ds_b_final.indexing_status == "READY" and ds_b_final.active_vector_version == "v_keep_ready_e1"

    # --- Scenario C (Historical max_yields + 1): count=6 with lowered max_yields=5 -> stays 6, NOT 7! ---
    ds_hist = await tracker.create_dataset(user.id, name="p202_hist.csv", indexing_status="PENDING")
    async with factory() as db:
        j_hist = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_hist.id, job_type="ml_training")
        tracker.job_ids.append(j_hist.id)
        await db.commit()

    c_hist = await svc.claim_next_job(worker_id="w-hist", job_types=["ml_training"])
    assert c_hist is not None and c_hist.id == j_hist.id
    async with factory() as db:
        await db.execute(
            text("UPDATE processing_jobs SET shutdown_yield_count = 6 WHERE id = :id"),
            {"id": j_hist.id},
        )
        await db.commit()

    y_hist = await svc.yield_job_for_shutdown(
        job_id=j_hist.id, worker_id="w-hist", claim_epoch=c_hist.claim_epoch, max_yields=5
    )
    assert y_hist.applied is True and y_hist.new_status == JobStatus.FAILED.value
    assert y_hist.exhausted is True
    assert y_hist.shutdown_yield_count == 6  # Historical over-limit count MUST NOT increment to 7
    assert y_hist.attempt_count == 1
    assert y_hist.new_claim_epoch == c_hist.claim_epoch + 1
    assert y_hist.dataset_synced is False  # Non-vector ml_training does NOT sync Dataset

    async with factory() as db:
        row_hist = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j_hist.id))).scalar_one()
        ds_hist_after = (await db.execute(select(Dataset).where(Dataset.id == ds_hist.id))).scalar_one()
        assert row_hist.status == JobStatus.FAILED.value
        assert row_hist.shutdown_yield_count == 6
        assert row_hist.attempt_count == 1
        assert row_hist.completed_at is not None
        assert ds_hist_after.indexing_status == "PENDING"


@pytest.mark.asyncio
async def test_p2_02_pg_concurrent_shutdown_yields_fenced_and_bounded(pg_env):
    """P2-02 Scenario E (Deterministic PostgreSQL Row-Lock Barrier):
    Two concurrent `yield_job_for_shutdown` requests for the exact same `(job_id, worker_id, claim_epoch)`
    are deterministically synchronized behind a PostgreSQL `FOR UPDATE` row lock (verified via
    `pg_stat_activity` wait inspection, zero arbitrary sleeps).
    - Subtest E1 (at max_yields - 1): exactly 1 accepted (`pending`, count 1 -> 2), 1 fenced (`rowcount=0`).
    - Subtest E2 (at max_yields): exactly 1 refused (`failed`, count stays 2), 1 fenced (`rowcount=0`).
    """
    engine, factory, tracker = pg_env
    svc = JobQueueService(
        session_factory=factory,
        config=JobQueueConfig(max_shutdown_yields=2, shutdown_yield_timeout_ms=5000),
    )
    user = await tracker.create_user(label="p202_conc")
    ds = await tracker.create_dataset(user.id, name="p202_conc.csv", indexing_status="PENDING")

    async with factory() as db:
        job = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ingestion")
        tracker.job_ids.append(job.id)
        await db.commit()

    async def _wait_for_two_row_lock_waiters(barrier_pid: int, timeout: float = 5.0) -> None:
        # PostgreSQL serializes concurrent FOR UPDATE waiters on the same row via a
        # tuple-lock chain (barrier_pid -> waiter_1 -> waiter_2), so pg_blocking_pids()
        # reports direct blockers only; traverse transitively from barrier_pid.
        await _wait_for_pg_condition(
            engine,
            "WITH RECURSIVE blocked(pid) AS ("
            "    SELECT a.pid FROM pg_stat_activity a "
            "    WHERE a.datname = current_database() "
            "      AND :barrier_pid = ANY(pg_blocking_pids(a.pid)) "
            "    UNION "
            "    SELECT a.pid FROM pg_stat_activity a "
            "    JOIN blocked b ON b.pid = ANY(pg_blocking_pids(a.pid)) "
            "    WHERE a.datname = current_database()"
            ") "
            "SELECT COUNT(*) >= 2 FROM blocked",
            {"barrier_pid": barrier_pid},
            timeout=timeout,
        )

    # --- Subtest E1: Concurrent yields at max_yields - 1 (seed count=1, max_yields=2) ---
    c1 = await svc.claim_next_job(worker_id="w-conc", job_types=["ingestion"])
    assert c1 is not None and c1.id == job.id
    async with factory() as db:
        await db.execute(
            text("UPDATE processing_jobs SET shutdown_yield_count = 1 WHERE id = :id"),
            {"id": job.id},
        )
        await db.commit()

    async with factory() as barrier_db:
        barrier_pid = int((await barrier_db.execute(text("SELECT pg_backend_pid()"))).scalar_one())
        await barrier_db.execute(
            text("SELECT id FROM processing_jobs WHERE id = :id FOR UPDATE"),
            {"id": job.id},
        )
        t1 = asyncio.create_task(
            svc.yield_job_for_shutdown(
                job_id=job.id, worker_id="w-conc", claim_epoch=c1.claim_epoch, max_yields=2
            )
        )
        t2 = asyncio.create_task(
            svc.yield_job_for_shutdown(
                job_id=job.id, worker_id="w-conc", claim_epoch=c1.claim_epoch, max_yields=2
            )
        )
        try:
            await _wait_for_two_row_lock_waiters(barrier_pid)
            await barrier_db.rollback()
            res_e1 = await asyncio.wait_for(asyncio.gather(t1, t2), timeout=5.0)
        finally:
            if barrier_db.in_transaction():
                await barrier_db.rollback()
            for t in (t1, t2):
                if not t.done():
                    t.cancel()
            await asyncio.gather(t1, t2, return_exceptions=True)

    winners_e1 = [r for r in res_e1 if r.applied]
    losers_e1 = [r for r in res_e1 if not r.applied]
    assert len(winners_e1) == 1 and len(losers_e1) == 1
    assert losers_e1[0].rowcount == 0
    assert winners_e1[0].new_status == JobStatus.PENDING.value
    assert winners_e1[0].shutdown_yield_count == 2
    assert winners_e1[0].attempt_count == 0
    assert winners_e1[0].exhausted is False

    async with factory() as db:
        row_e1 = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == job.id))).scalar_one()
        assert row_e1.status == JobStatus.PENDING.value
        assert row_e1.shutdown_yield_count == 2
        assert row_e1.claim_epoch == c1.claim_epoch + 1

    # --- Subtest E2: Concurrent yields at cap (count=2, max_yields=2) -> stays 2, never 3 ---
    c2 = await svc.claim_next_job(worker_id="w-conc", job_types=["ingestion"])
    assert c2 is not None and c2.id == job.id and c2.shutdown_yield_count == 2

    async with factory() as barrier_db:
        barrier_pid = int((await barrier_db.execute(text("SELECT pg_backend_pid()"))).scalar_one())
        await barrier_db.execute(
            text("SELECT id FROM processing_jobs WHERE id = :id FOR UPDATE"),
            {"id": job.id},
        )
        t3 = asyncio.create_task(
            svc.yield_job_for_shutdown(
                job_id=job.id, worker_id="w-conc", claim_epoch=c2.claim_epoch, max_yields=2
            )
        )
        t4 = asyncio.create_task(
            svc.yield_job_for_shutdown(
                job_id=job.id, worker_id="w-conc", claim_epoch=c2.claim_epoch, max_yields=2
            )
        )
        try:
            await _wait_for_two_row_lock_waiters(barrier_pid)
            await barrier_db.rollback()
            res_e2 = await asyncio.wait_for(asyncio.gather(t3, t4), timeout=5.0)
        finally:
            if barrier_db.in_transaction():
                await barrier_db.rollback()
            for t in (t3, t4):
                if not t.done():
                    t.cancel()
            await asyncio.gather(t3, t4, return_exceptions=True)

    winners_e2 = [r for r in res_e2 if r.applied]
    losers_e2 = [r for r in res_e2 if not r.applied]
    assert len(winners_e2) == 1 and len(losers_e2) == 1
    assert losers_e2[0].rowcount == 0
    assert winners_e2[0].new_status == JobStatus.FAILED.value
    assert winners_e2[0].shutdown_yield_count == 2  # MUST NOT exceed max_yields (2)!
    assert winners_e2[0].attempt_count == 1
    assert winners_e2[0].exhausted is True
    assert winners_e2[0].dataset_synced is True

    async with factory() as db:
        row_e2 = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == job.id))).scalar_one()
        ds_e2 = (await db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one()
        assert row_e2.status == JobStatus.FAILED.value
        assert row_e2.shutdown_yield_count == 2
        assert row_e2.attempt_count == 1
        assert row_e2.claim_epoch == c2.claim_epoch + 1
        assert ds_e2.indexing_status == "FAILED"


# ===========================================================================
# 9. P2-01 & P2-03 Stage 2 Remediation Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_p2_01_unit_verify_pre_tx_and_preverified_registry_guards(tmp_path):
    """P2-01 Unit: Off-loop pre-TX verification catches missing/tampered/mismatched artifacts;
    ModelRegistry(preverified_artifact=True) enforces strict in-memory guards with zero disk I/O."""
    storage = ModelStorageEngine(storage_root=tmp_path / "p201_unit")
    registry = ModelRegistry(storage_engine=storage)
    pipeline = _make_fitted_pipeline()

    uid = uuid.uuid4()
    did = uuid.uuid4()
    mid = uuid.uuid4()
    meta = storage.save_model(model_object=pipeline, user_id=uid, dataset_id=did, model_id=mid)

    # 1. Valid off-loop pre-TX verify via asyncio.to_thread
    verified = await JobQueueService.verify_ml_artifact_pre_tx(
        storage, user_id=uid, dataset_id=did, model_id=mid, artifact_metadata=meta
    )
    assert verified.sha256_checksum == meta.sha256_checksum

    # 2. Metadata binding mismatch rejected without disk I/O
    with pytest.raises(ModelArtifactMismatchError):
        await JobQueueService.verify_ml_artifact_pre_tx(
            storage, user_id=uuid.uuid4(), dataset_id=did, model_id=mid, artifact_metadata=meta
        )

    # 3. Tampered artifact detected off-loop
    artifact_file = storage.storage_root / str(uid) / str(did) / f"{mid}.joblib"
    artifact_file.write_bytes(b"corrupted-payload")
    with pytest.raises(ArtifactIntegrityError):
        await JobQueueService.verify_ml_artifact_pre_tx(
            storage, user_id=uid, dataset_id=did, model_id=mid, artifact_metadata=meta
        )

    # 4. Missing artifact rejected off-loop
    artifact_file.unlink()
    with pytest.raises(ArtifactNotFoundError):
        await JobQueueService.verify_ml_artifact_pre_tx(
            storage, user_id=uid, dataset_id=did, model_id=mid, artifact_metadata=meta
        )

    # 5. ModelRegistry.register_model(preverified_artifact=True) negative guards
    mock_db = MagicMock(spec=AsyncSession)
    with pytest.raises(ValueError, match="in-memory model"):
        await registry.register_model(
            mock_db,
            user_id=uid,
            dataset_id=did,
            model_id=mid,
            target_column="y",
            algorithm_name="ridge",
            problem_type=ProblemType.REGRESSION,
            metrics={"r2": 0.9},
            feature_schema={"x1": "numeric"},
            model=pipeline,
            artifact_metadata=meta,
            preverified_artifact=True,
        )
    with pytest.raises(ValueError, match="requires a ModelArtifactMetadata"):
        await registry.register_model(
            mock_db,
            user_id=uid,
            dataset_id=did,
            model_id=mid,
            target_column="y",
            algorithm_name="ridge",
            problem_type=ProblemType.REGRESSION,
            metrics={"r2": 0.9},
            feature_schema={"x1": "numeric"},
            artifact_metadata=None,
            preverified_artifact=True,
        )
    with pytest.raises(ModelArtifactMismatchError):
        await registry.register_model(
            mock_db,
            user_id=uid,
            dataset_id=did,
            model_id=uuid.uuid4(),
            target_column="y",
            algorithm_name="ridge",
            problem_type=ProblemType.REGRESSION,
            metrics={"r2": 0.9},
            feature_schema={"x1": "numeric"},
            artifact_metadata=meta,
            preverified_artifact=True,
        )


@pytest.mark.asyncio
async def test_p2_01_pg_complete_ml_training_zero_disk_io_inside_tx(pg_env, tmp_path):
    """P2-01 Live PG: complete_ml_training_job performs ZERO filesystem I/O inside PostgreSQL TX,
    while standalone register_model(..., preverified_artifact=False) still verifies on disk."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    storage = ModelStorageEngine(storage_root=tmp_path / "p201_pg")
    registry = ModelRegistry(storage_engine=storage)
    pipeline = _make_fitted_pipeline()

    user = await tracker.create_user(label="p201_pg")
    ds = await tracker.create_dataset(user.id, name="p201.csv")

    async with factory() as db:
        job = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds.id, job_type="ml_training")
        tracker.job_ids.append(job.id)
        await db.commit()

    claimed = await svc.claim_next_job(worker_id="w-p201", job_types=["ml_training"])
    assert claimed is not None

    mid = uuid.uuid4()
    tracker.model_ids.append(mid)
    saved_meta = storage.save_model(model_object=pipeline, user_id=user.id, dataset_id=ds.id, model_id=mid)
    verified_meta = await JobQueueService.verify_ml_artifact_pre_tx(
        storage, user_id=user.id, dataset_id=ds.id, model_id=mid, artifact_metadata=saved_meta
    )

    # Spy on ALL storage_engine I/O methods inside the PostgreSQL TX -> MUST be 0 calls!
    with patch.object(storage, "artifact_exists", side_effect=AssertionError("disk I/O inside TX")) as spy_ex, \
         patch.object(storage, "verify_checksum", side_effect=AssertionError("disk I/O inside TX")) as spy_vc, \
         patch.object(storage, "get_artifact_metadata", side_effect=AssertionError("disk I/O inside TX")) as spy_gm, \
         patch.object(storage, "save_model", side_effect=AssertionError("disk I/O inside TX")) as spy_sm:
        async with factory() as caller_db:
            res = await svc.complete_ml_training_job(
                caller_db,
                registry=registry,
                job_id=claimed.id,
                dataset_id=ds.id,
                user_id=user.id,
                worker_id="w-p201",
                claim_epoch=claimed.claim_epoch,
                register_model_kwargs={
                    "model": None,
                    "artifact_metadata": verified_meta,
                    "model_id": mid,
                    "target_column": "y",
                    "problem_type": ProblemType.REGRESSION,
                    "algorithm_name": "ridge",
                    "metrics": {"r2": 0.99},
                    "feature_schema": {"x1": "numeric", "x2": "numeric"},
                    "idempotency_key": f"p201-{mid.hex}",
                },
                metadata_patch={"registered_model_id": str(mid)},
            )
            assert res.completed is True and res.rowcount == 1
            assert res.ml_model is not None and res.ml_model.id == mid
            await caller_db.commit()

        spy_ex.assert_not_called()
        spy_vc.assert_not_called()
        spy_gm.assert_not_called()
        spy_sm.assert_not_called()

    # Verify default preverified_artifact=False still performs on-disk verification
    mid_standalone = uuid.uuid4()
    tracker.model_ids.append(mid_standalone)
    meta_sa = storage.save_model(model_object=pipeline, user_id=user.id, dataset_id=ds.id, model_id=mid_standalone)
    with patch.object(storage, "verify_checksum", wraps=storage.verify_checksum) as spy_sa:
        async with factory() as caller_db:
            sa_model = await registry.register_model(
                caller_db,
                user_id=user.id,
                dataset_id=ds.id,
                model_id=mid_standalone,
                target_column="y2",
                algorithm_name="ridge",
                problem_type=ProblemType.REGRESSION,
                metrics={"r2": 0.95},
                feature_schema={"x1": "numeric"},
                artifact_metadata=meta_sa,
            )
            assert sa_model.id == mid_standalone
            await caller_db.commit()
        spy_sa.assert_called_once()


@pytest.mark.asyncio
async def test_p2_03_pg_tx2_crash_recovery_isolation_and_stale_sync_barrier(pg_env):
    """P2-03 Live PG: Covers TX1->TX2 crash recovery, TX2 exception isolation (preserving CancelledError),
    stale-TX2 clobber barrier against active retry/completed jobs, non-blocking SKIP LOCKED under Lock 2001,
    and sweep batch continuation."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="p203_pg")

    # 1. TX2 exception isolation in fail_or_retry_job + repair via reconcile_failed_vector_datasets
    ds_crash = await tracker.create_dataset(user.id, name="p203_crash.csv", indexing_status="PENDING")
    async with factory() as db:
        j_crash = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_crash.id, job_type="ingestion", max_attempts=1)
        tracker.job_ids.append(j_crash.id)
        await db.commit()

    claimed_crash = await svc.claim_next_job(worker_id="w-p203-1", job_types=["ingestion"])
    assert claimed_crash is not None

    with patch.object(svc, "_sync_dataset_terminal_failure", side_effect=RuntimeError("TX2 lock_timeout")) as _:
        fail_res = await svc.fail_or_retry_job(
            job_id=claimed_crash.id,
            worker_id="w-p203-1",
            claim_epoch=claimed_crash.claim_epoch,
            error_message="boom",
            permanent=True,
        )
        assert fail_res.applied is True and fail_res.rowcount == 1
        assert fail_res.new_status == JobStatus.FAILED.value
        assert fail_res.dataset_synced is False
        assert fail_res.dataset_sync_error is not None

    # CancelledError MUST still propagate (never swallowed)
    with patch.object(svc, "_sync_dataset_terminal_failure", side_effect=asyncio.CancelledError()):
        with pytest.raises(asyncio.CancelledError):
            await svc._safe_sync_dataset_terminal_failure(dataset_id=ds_crash.id, user_id=user.id)

    # While Lock 2001(E) is held on ds_crash, non-blocking reconcile skips without stalling
    async with factory() as holder_db:
        await LockHelper.acquire_exclusive_xact_lock(holder_db, LockHelper.make_dataset_identity(ds_crash.id))
        skipped = await svc.reconcile_failed_vector_datasets(batch_size=50)
        assert ds_crash.id not in skipped
        await holder_db.rollback()

    # Once unlocked, reconcile_failed_vector_datasets repairs stranded dataset and stays idempotent
    repaired = await svc.reconcile_failed_vector_datasets(batch_size=50)
    assert ds_crash.id in repaired
    repaired_again = await svc.reconcile_failed_vector_datasets(batch_size=50)
    assert ds_crash.id not in repaired_again
    async with factory() as db:
        ds_after = (await db.execute(select(Dataset).where(Dataset.id == ds_crash.id))).scalar_one()
        assert ds_after.indexing_status == "FAILED"

    # 2. Stale-TX2 clobber barrier: J1 fails -> J2 enqueued active -> delayed TX2 MUST be a no-op
    ds_race = await tracker.create_dataset(user.id, name="p203_race.csv", indexing_status="PROCESSING")
    async with factory() as db:
        j1 = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_race.id, job_type="ingestion", max_attempts=1)
        tracker.job_ids.append(j1.id)
        await db.commit()
    c1 = await svc.claim_next_job(worker_id="w-p203-r1", job_types=["ingestion"])
    assert c1 is not None

    with patch.object(svc, "_sync_dataset_terminal_failure", side_effect=RuntimeError("simulated crash")):
        r1 = await svc.fail_or_retry_job(
            job_id=c1.id, worker_id="w-p203-r1", claim_epoch=c1.claim_epoch, error_message="j1 fail", permanent=True
        )
        assert r1.applied is True and r1.dataset_synced is False

    # New retry vector job J2 is enqueued
    async with factory() as db:
        j2 = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_race.id, job_type="ingestion", max_attempts=2)
        tracker.job_ids.append(j2.id)
        await db.commit()

    # Delayed TX2 or reconciler MUST NOT overwrite PROCESSING/PENDING to FAILED while J2 is active
    delayed_ok = await svc._sync_dataset_terminal_failure(dataset_id=ds_race.id, user_id=user.id)
    assert delayed_ok is False
    assert ds_race.id not in await svc.reconcile_failed_vector_datasets(batch_size=50)
    async with factory() as db:
        ds_race_row = (await db.execute(select(Dataset).where(Dataset.id == ds_race.id))).scalar_one()
        assert ds_race_row.indexing_status == "PROCESSING"

    # If J2 later completes (`completed` status), historical failed J1 MUST STILL not overwrite it
    c2 = await svc.claim_next_job(worker_id="w-p203-r2", job_types=["ingestion"])
    assert c2 is not None and c2.id == j2.id
    async with factory() as db:
        comp2 = await svc.complete_job(
            db, job_id=c2.id, worker_id="w-p203-r2", claim_epoch=c2.claim_epoch, dataset_id=ds_race.id, user_id=user.id
        )
        assert comp2.completed is True
        await db.commit()
    assert await svc._sync_dataset_terminal_failure(dataset_id=ds_race.id, user_id=user.id) is False

    # 3. sweep_expired_leases TX2 failure on Dataset 1 of 2 continues to Dataset 2 & repairs Dataset 1 on next sweep
    ds_s1 = await tracker.create_dataset(user.id, name="p203_s1.csv", indexing_status="PENDING")
    ds_s2 = await tracker.create_dataset(user.id, name="p203_s2.csv", indexing_status="PENDING")
    async with factory() as db:
        for idx, dsid in enumerate((ds_s1.id, ds_s2.id), start=1):
            sj = uuid.uuid4()
            tracker.job_ids.append(sj)
            await db.execute(
                text(
                    "INSERT INTO processing_jobs "
                    "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                    " locked_by, locked_at, lease_expires_at, created_at) "
                    "VALUES (:id, :uid, :did, 'ingestion', 'processing', 1, 1, 1, "
                    " 'dead-p203', clock_timestamp() - interval '5 minutes', "
                    " clock_timestamp() - make_interval(secs => :ago), clock_timestamp() - interval '10 minutes')"
                ),
                {"id": sj, "uid": user.id, "did": dsid, "ago": 30 - idx},
            )
        await db.commit()

    orig_sync = svc._sync_dataset_terminal_failure
    first_failed = False

    async def flaky_sync(*, dataset_id: uuid.UUID, user_id: uuid.UUID, **kwargs) -> bool:
        nonlocal first_failed
        if dataset_id == ds_s1.id and not first_failed:
            first_failed = True
            raise RuntimeError("transient TX2 failure on ds_s1")
        return await orig_sync(dataset_id=dataset_id, user_id=user_id, **kwargs)

    with patch.object(svc, "_sync_dataset_terminal_failure", side_effect=flaky_sync):
        sw_res = await svc.sweep_expired_leases(batch_size=10, reconcile_failed_datasets=False)
        assert ds_s1.id in sw_res.failed_sync_dataset_ids
        assert ds_s2.id in sw_res.synced_dataset_ids

    # Next default sweep automatically reconciles ds_s1!
    sw_repair = await svc.sweep_expired_leases(batch_size=10)
    assert ds_s1.id in sw_repair.reconciled_dataset_ids
    assert ds_s1.id in sw_repair.synced_dataset_ids
    async with factory() as db:
        s1_after = (await db.execute(select(Dataset).where(Dataset.id == ds_s1.id))).scalar_one()
        assert s1_after.indexing_status == "FAILED"


# ===========================================================================
# 10. Wave 1.1 Phase 1 (P2-03) Remediation Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_p2_03_f1_pg_ml_only_sweep_isolates_vector_datasets(pg_env):
    """P2-03-F1 Live PG: sweep_expired_leases(job_types=('ml_training',)) MUST NOT invoke
    vector dataset reconciliation or mutate vector jobs/datasets."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="p203f1")

    ds_stranded = await tracker.create_dataset(user.id, name="f1_stranded.csv", indexing_status="PROCESSING")
    ds_exp_vec = await tracker.create_dataset(user.id, name="f1_exp_vec.csv", indexing_status="PROCESSING")
    ds_pending_rb = await tracker.create_dataset(user.id, name="f1_pend_rb.csv", indexing_status="PENDING")
    ds_exp_ml = await tracker.create_dataset(user.id, name="f1_exp_ml.csv", indexing_status="READY", active_vector_version="v_ready")

    j_stranded_fail = uuid.uuid4()
    j_exp_vec = uuid.uuid4()
    j_exp_ml = uuid.uuid4()
    async with factory() as db:
        j_pend_rb = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_pending_rb.id, job_type="vector_rebuild")
        tracker.job_ids.extend([j_stranded_fail, j_exp_vec, j_exp_ml, j_pend_rb.id])
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                " completed_at, created_at) "
                "VALUES (:id, :uid, :did, 'ingestion', 'failed', 1, 1, 1, "
                " clock_timestamp() - interval '2 minutes', clock_timestamp() - interval '5 minutes')"
            ),
            {"id": j_stranded_fail, "uid": user.id, "did": ds_stranded.id},
        )
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                " locked_by, locked_at, lease_expires_at, created_at) "
                "VALUES (:id, :uid, :did, 'ingestion', 'processing', 1, 1, 1, "
                " 'dead-vec', clock_timestamp() - interval '5 minutes', "
                " clock_timestamp() - interval '20 seconds', clock_timestamp() - interval '10 minutes')"
            ),
            {"id": j_exp_vec, "uid": user.id, "did": ds_exp_vec.id},
        )
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                " locked_by, locked_at, lease_expires_at, created_at) "
                "VALUES (:id, :uid, :did, 'ml_training', 'processing', 1, 1, 1, "
                " 'dead-ml', clock_timestamp() - interval '5 minutes', "
                " clock_timestamp() - interval '20 seconds', clock_timestamp() - interval '10 minutes')"
            ),
            {"id": j_exp_ml, "uid": user.id, "did": ds_exp_ml.id},
        )
        await db.commit()

    # 1. ML-only sweep must sweep ONLY ml_training and NEVER reconcile vector datasets
    with patch.object(
        svc,
        "reconcile_failed_vector_datasets_with_errors",
        wraps=svc.reconcile_failed_vector_datasets_with_errors,
    ) as spy_reconcile:
        sw_ml = await svc.sweep_expired_leases(batch_size=10, job_types=("ml_training",))
        spy_reconcile.assert_not_called()

    assert sw_ml.failed_ids == (j_exp_ml,)
    assert sw_ml.reconciled_dataset_ids == ()
    assert sw_ml.synced_dataset_ids == ()

    async with factory() as db:
        ds_str_row = (await db.execute(select(Dataset).where(Dataset.id == ds_stranded.id))).scalar_one()
        ds_vec_row = (await db.execute(select(Dataset).where(Dataset.id == ds_exp_vec.id))).scalar_one()
        j_vec_row = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j_exp_vec))).scalar_one()
        j_rb_row = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j_pend_rb.id))).scalar_one()
        assert ds_str_row.indexing_status == "PROCESSING"
        assert ds_vec_row.indexing_status == "PROCESSING"
        assert j_vec_row.status == JobStatus.PROCESSING.value
        assert j_rb_row.status == JobStatus.PENDING.value

    # 2. Vector-scoped sweep (ingestion) preserves reconciliation behavior
    with patch.object(
        svc,
        "reconcile_failed_vector_datasets_with_errors",
        wraps=svc.reconcile_failed_vector_datasets_with_errors,
    ) as spy_reconcile_vec:
        sw_vec = await svc.sweep_expired_leases(batch_size=10, job_types=("ingestion",))
        spy_reconcile_vec.assert_called_once()

    assert j_exp_vec in sw_vec.failed_ids
    assert ds_stranded.id in sw_vec.reconciled_dataset_ids
    assert ds_exp_vec.id in sw_vec.synced_dataset_ids
    async with factory() as db:
        ds_str_after = (await db.execute(select(Dataset).where(Dataset.id == ds_stranded.id))).scalar_one()
        ds_vec_after = (await db.execute(select(Dataset).where(Dataset.id == ds_exp_vec.id))).scalar_one()
        j_rb_after = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j_pend_rb.id))).scalar_one()
        assert ds_str_after.indexing_status == "FAILED"
        assert ds_vec_after.indexing_status == "FAILED"
        assert j_rb_after.status == JobStatus.PENDING.value


@pytest.mark.asyncio
async def test_p2_03_f2_pg_reconcile_prevents_batch_starvation_and_surfaces_errors(pg_env):
    """P2-03-F2 & ADD-03 Live PG: Discovery SQL matches latest-vector-job='failed' guard
    so older [failed J1, completed J2] datasets cannot starve newer stranded datasets,
    and TX2 failures are surfaced in VectorReconciliationResult and SweepResult."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="p203f2")

    starved_holders: List[Dataset] = []
    for idx in range(3):
        starved_holders.append(
            await tracker.create_dataset(user.id, name=f"f2_starve_{idx}.csv", indexing_status="PROCESSING")
        )
    ds_stranded = await tracker.create_dataset(user.id, name="f2_real_stranded.csv", indexing_status="PROCESSING")

    async with factory() as db:
        for idx, ds_h in enumerate(starved_holders):
            j1_fail = uuid.uuid4()
            j2_comp = uuid.uuid4()
            tracker.job_ids.extend([j1_fail, j2_comp])
            await db.execute(
                text(
                    "UPDATE datasets SET updated_at = clock_timestamp() - make_interval(mins => :mins) "
                    "WHERE id = :did"
                ),
                {"mins": 60 - idx, "did": ds_h.id},
            )
            await db.execute(
                text(
                    "INSERT INTO processing_jobs "
                    "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                    " completed_at, created_at) "
                    "VALUES "
                    "(:j1, :uid, :did, 'ingestion', 'failed', 1, 1, 1, "
                    " clock_timestamp() - interval '40 minutes', clock_timestamp() - interval '45 minutes'), "
                    "(:j2, :uid, :did, 'ingestion', 'completed', 1, 1, 1, "
                    " clock_timestamp() - interval '30 minutes', clock_timestamp() - interval '35 minutes')"
                ),
                {"j1": j1_fail, "j2": j2_comp, "uid": user.id, "did": ds_h.id},
            )

        j_real = uuid.uuid4()
        tracker.job_ids.append(j_real)
        await db.execute(
            text("UPDATE datasets SET updated_at = clock_timestamp() - interval '5 minutes' WHERE id = :did"),
            {"did": ds_stranded.id},
        )
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                " completed_at, created_at) "
                "VALUES (:jr, :uid, :did, 'ingestion', 'failed', 1, 1, 1, "
                " clock_timestamp() - interval '2 minutes', clock_timestamp() - interval '4 minutes')"
            ),
            {"jr": j_real, "uid": user.id, "did": ds_stranded.id},
        )
        await db.commit()

    # batch_size=2 would be completely starved by starved_holders if SQL didn't filter by latest='failed'
    repaired = await svc.reconcile_failed_vector_datasets(batch_size=2)
    assert ds_stranded.id in repaired
    for ds_h in starved_holders:
        assert ds_h.id not in repaired

    async with factory() as db:
        str_after = (await db.execute(select(Dataset).where(Dataset.id == ds_stranded.id))).scalar_one()
        assert str_after.indexing_status == "FAILED"
        for ds_h in starved_holders:
            h_after = (await db.execute(select(Dataset).where(Dataset.id == ds_h.id))).scalar_one()
            assert h_after.indexing_status == "PROCESSING"

    # ADD-03: Surfacing TX2 reconciliation errors in both VectorReconciliationResult & SweepResult
    ds_err = await tracker.create_dataset(user.id, name="f2_tx2_err.csv", indexing_status="PROCESSING")
    async with factory() as db:
        j_err = uuid.uuid4()
        tracker.job_ids.append(j_err)
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                " completed_at, created_at) "
                "VALUES (:je, :uid, :did, 'ingestion', 'failed', 1, 1, 1, "
                " clock_timestamp() - interval '1 minute', clock_timestamp() - interval '3 minutes')"
            ),
            {"je": j_err, "uid": user.id, "did": ds_err.id},
        )
        await db.commit()

    orig_sync = svc._sync_dataset_terminal_failure

    async def fail_on_err_ds(*, dataset_id: uuid.UUID, user_id: uuid.UUID, **kwargs) -> bool:
        if dataset_id == ds_err.id:
            raise RuntimeError("TX2 simulated connection reset")
        return await orig_sync(dataset_id=dataset_id, user_id=user_id, **kwargs)

    with patch.object(svc, "_sync_dataset_terminal_failure", side_effect=fail_on_err_ds):
        rec_res = await svc.reconcile_failed_vector_datasets_with_errors(batch_size=20)
        assert isinstance(rec_res, VectorReconciliationResult)
        assert ds_err.id in rec_res.failed_sync_dataset_ids
        err_map = dict(rec_res.failed_sync_errors)
        assert "TX2 simulated connection reset" in err_map[ds_err.id]

        sw_err = await svc.sweep_expired_leases(batch_size=20, job_types=("ingestion",))
        assert ds_err.id in sw_err.failed_sync_dataset_ids
        sw_err_map = dict(sw_err.failed_sync_errors)
        assert "TX2 simulated connection reset" in sw_err_map[ds_err.id]

    repaired_after = await svc.reconcile_failed_vector_datasets(batch_size=20)
    assert ds_err.id in repaired_after
    async with factory() as db:
        err_row = (await db.execute(select(Dataset).where(Dataset.id == ds_err.id))).scalar_one()
        assert err_row.indexing_status == "FAILED"


@pytest.mark.asyncio
async def test_p2_03_f3_pg_concurrent_reconcilers_and_stale_state_safety(pg_env):
    """P2-03-F3 Live PG: Concurrent reconcilers racing on stranded datasets serialize safely
    under non-blocking Lock 2001(E) + FOR UPDATE SKIP LOCKED and never clobber active retries."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="p203f3_conc")

    stranded_ds = [
        await tracker.create_dataset(user.id, name=f"conc_str_{idx}.csv", indexing_status="PROCESSING")
        for idx in range(4)
    ]
    ds_active = await tracker.create_dataset(user.id, name="conc_active.csv", indexing_status="PROCESSING")

    async with factory() as db:
        for ds in stranded_ds:
            jid = uuid.uuid4()
            tracker.job_ids.append(jid)
            await db.execute(
                text(
                    "INSERT INTO processing_jobs "
                    "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                    " completed_at, created_at) "
                    "VALUES (:jid, :uid, :did, 'ingestion', 'failed', 1, 1, 1, "
                    " clock_timestamp() - interval '2 minutes', clock_timestamp() - interval '4 minutes')"
                ),
                {"jid": jid, "uid": user.id, "did": ds.id},
            )
        j_old_fail = uuid.uuid4()
        tracker.job_ids.append(j_old_fail)
        await db.execute(
            text(
                "INSERT INTO processing_jobs "
                "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                " completed_at, created_at) "
                "VALUES (:jf, :uid, :did, 'ingestion', 'failed', 1, 1, 1, "
                " clock_timestamp() - interval '10 minutes', clock_timestamp() - interval '12 minutes')"
            ),
            {"jf": j_old_fail, "uid": user.id, "did": ds_active.id},
        )
        j_new_act = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_active.id, job_type="ingestion")
        tracker.job_ids.append(j_new_act.id)
        await db.commit()

    concurrent_results = await asyncio.gather(
        *(svc.reconcile_failed_vector_datasets(batch_size=20) for _ in range(5))
    )
    all_repaired: List[uuid.UUID] = [ds_id for batch in concurrent_results for ds_id in batch]
    for ds in stranded_ds:
        assert all_repaired.count(ds.id) == 1
    assert ds_active.id not in all_repaired

    async with factory() as db:
        for ds in stranded_ds:
            row = (await db.execute(select(Dataset).where(Dataset.id == ds.id))).scalar_one()
            assert row.indexing_status == "FAILED"
        act_row = (await db.execute(select(Dataset).where(Dataset.id == ds_active.id))).scalar_one()
        assert act_row.indexing_status == "PROCESSING"


@pytest.mark.asyncio
async def test_p2_03_f3_pg_shutdown_yield_tx2_isolation_timeout_and_recovery(pg_env):
    """P2-03-F3 Live PG: yield_job_for_shutdown exhaustion propagates shutdown_yield_timeout_ms
    to TX2, isolates TX2 timeouts/errors after TX1 commits, and recovers via reconcile."""
    import time

    _, factory, tracker = pg_env
    svc = JobQueueService(
        session_factory=factory,
        config=JobQueueConfig(max_shutdown_yields=1, shutdown_yield_timeout_ms=250),
    )
    user = await tracker.create_user(label="p203f3_yield")
    ds1 = await tracker.create_dataset(user.id, name="yield_tx2_timeout.csv", indexing_status="PENDING")
    ds2 = await tracker.create_dataset(user.id, name="yield_tx2_spy.csv", indexing_status="PENDING")

    async with factory() as db:
        j1 = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds1.id, job_type="ingestion", max_attempts=3)
        tracker.job_ids.append(j1.id)
        await db.commit()

    # Exhaust j1's first yield cleanly
    c1 = await svc.claim_next_job(worker_id="w-yt-1", job_types=["ingestion"])
    assert c1 is not None and c1.id == j1.id
    y_first = await svc.yield_job_for_shutdown(job_id=c1.id, worker_id="w-yt-1", claim_epoch=c1.claim_epoch)
    assert y_first.applied is True and y_first.exhausted is False

    # Re-claim j1 at max_shutdown_yields=1
    c1_exhaust = await svc.claim_next_job(worker_id="w-yt-2", job_types=["ingestion"])
    assert c1_exhaust is not None and c1_exhaust.id == j1.id

    # Hold exclusive Lock 2001(E) on ds1 so TX2 hits the 250ms shutdown_yield_timeout_ms!
    async with factory() as holder_db:
        await LockHelper.acquire_exclusive_xact_lock(holder_db, LockHelper.make_dataset_identity(ds1.id))
        t0 = time.perf_counter()
        y_res = await svc.yield_job_for_shutdown(
            job_id=c1_exhaust.id,
            worker_id="w-yt-2",
            claim_epoch=c1_exhaust.claim_epoch,
        )
        elapsed = time.perf_counter() - t0
        await holder_db.rollback()

    assert elapsed < 2.5
    assert y_res.applied is True
    assert y_res.rowcount == 1
    assert y_res.exhausted is True
    assert y_res.new_status == JobStatus.FAILED.value
    assert y_res.dataset_synced is False
    assert y_res.dataset_sync_error is not None

    async with factory() as db:
        j1_row = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == j1.id))).scalar_one()
        ds1_row = (await db.execute(select(Dataset).where(Dataset.id == ds1.id))).scalar_one()
        assert j1_row.status == JobStatus.FAILED.value
        assert ds1_row.indexing_status == "PENDING"

    repaired = await svc.reconcile_failed_vector_datasets(batch_size=20)
    assert ds1.id in repaired
    async with factory() as db:
        ds1_after = (await db.execute(select(Dataset).where(Dataset.id == ds1.id))).scalar_one()
        assert ds1_after.indexing_status == "FAILED"

    # Enqueue and claim j2 now to verify shutdown_yield_timeout_ms=250 propagation on exhausted TX2
    async with factory() as db:
        j2 = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds2.id, job_type="ingestion", max_attempts=3)
        tracker.job_ids.append(j2.id)
        await db.commit()
    c2_exhaust = await svc.claim_next_job(worker_id="w-yt-2", job_types=["ingestion"])
    assert c2_exhaust is not None and c2_exhaust.id == j2.id

    # Verify shutdown_yield_timeout_ms=250 is explicitly propagated to _safe_sync_dataset_terminal_failure
    with patch.object(
        svc,
        "_safe_sync_dataset_terminal_failure",
        wraps=svc._safe_sync_dataset_terminal_failure,
    ) as spy_safe_tx2:
        y2_res = await svc.yield_job_for_shutdown(
            job_id=c2_exhaust.id,
            worker_id="w-yt-2",
            claim_epoch=c2_exhaust.claim_epoch,
            max_yields=0,
        )
        assert y2_res.applied is True and y2_res.exhausted is True and y2_res.dataset_synced is True
        spy_safe_tx2.assert_called_once()
        kw = spy_safe_tx2.call_args.kwargs
        assert kw["lock_timeout_ms"] == 250
        assert kw["statement_timeout_ms"] == 250


@pytest.mark.asyncio
async def test_p2_03_f3_pg_public_entrypoint_cancellation_preserves_tx1_and_recovers(pg_env):
    """P2-03-F3 Live PG: asyncio.CancelledError during TX2 in fail_or_retry_job,
    yield_job_for_shutdown, and sweep_expired_leases MUST propagate cleanly, keep TX1
    committed in PostgreSQL, and recover via reconcile_failed_vector_datasets."""
    _, factory, tracker = pg_env
    svc = JobQueueService(session_factory=factory)
    user = await tracker.create_user(label="p203f3_cancel")

    ds_fail = await tracker.create_dataset(user.id, name="cancel_fail.csv", indexing_status="PROCESSING")
    ds_yield = await tracker.create_dataset(user.id, name="cancel_yield.csv", indexing_status="PENDING")
    ds_sweep = await tracker.create_dataset(user.id, name="cancel_sweep.csv", indexing_status="PROCESSING")

    async with factory() as db:
        j_fail = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_fail.id, job_type="ingestion", max_attempts=1)
        j_yield = await svc.enqueue_job(db, user_id=user.id, dataset_id=ds_yield.id, job_type="ingestion", max_attempts=2)
        tracker.job_ids.extend([j_fail.id, j_yield.id])
        await db.commit()

    c_fail = await svc.claim_next_job(worker_id="w-cf", job_types=["ingestion"])
    c_yield = await svc.claim_next_job(worker_id="w-cy", job_types=["ingestion"])
    assert c_fail is not None and c_yield is not None

    with patch.object(svc, "_sync_dataset_terminal_failure", side_effect=asyncio.CancelledError()):
        with pytest.raises(asyncio.CancelledError):
            await svc.fail_or_retry_job(
                job_id=c_fail.id,
                worker_id="w-cf",
                claim_epoch=c_fail.claim_epoch,
                error_message="perm",
                permanent=True,
            )
        with pytest.raises(asyncio.CancelledError):
            await svc.yield_job_for_shutdown(
                job_id=c_yield.id,
                worker_id="w-cy",
                claim_epoch=c_yield.claim_epoch,
                max_yields=0,
            )

        # Insert expired max-attempt job for sweep cancellation test
        j_sweep = uuid.uuid4()
        tracker.job_ids.append(j_sweep)
        async with factory() as db:
            await db.execute(
                text(
                    "INSERT INTO processing_jobs "
                    "(id, user_id, dataset_id, job_type, status, claim_epoch, attempt_count, max_attempts, "
                    " locked_by, locked_at, lease_expires_at, created_at) "
                    "VALUES (:id, :uid, :did, 'ingestion', 'processing', 1, 1, 1, "
                    " 'dead-cancel', clock_timestamp() - interval '5 minutes', "
                    " clock_timestamp() - interval '15 seconds', clock_timestamp() - interval '10 minutes')"
                ),
                {"id": j_sweep, "uid": user.id, "did": ds_sweep.id},
            )
            await db.commit()

        with pytest.raises(asyncio.CancelledError):
            await svc.sweep_expired_leases(batch_size=10, job_types=("ingestion",))

    # All three TX1 transitions MUST be durably committed despite TX2 CancelledError!
    async with factory() as db:
        for jid in (c_fail.id, c_yield.id, j_sweep):
            jrow = (await db.execute(select(ProcessingJob).where(ProcessingJob.id == jid))).scalar_one()
            assert jrow.status == JobStatus.FAILED.value
        for did, expected_status in (
            (ds_fail.id, "PROCESSING"),
            (ds_yield.id, "PENDING"),
            (ds_sweep.id, "PROCESSING"),
        ):
            drow = (await db.execute(select(Dataset).where(Dataset.id == did))).scalar_one()
            assert drow.indexing_status == expected_status

    # Subsequent reconciliation repairs all three datasets cleanly!
    repaired = await svc.reconcile_failed_vector_datasets(batch_size=20)
    assert ds_fail.id in repaired
    assert ds_yield.id in repaired
    assert ds_sweep.id in repaired
    async with factory() as db:
        for did in (ds_fail.id, ds_yield.id, ds_sweep.id):
            drow = (await db.execute(select(Dataset).where(Dataset.id == did))).scalar_one()
            assert drow.indexing_status == "FAILED"




