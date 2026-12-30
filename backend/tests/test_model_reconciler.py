"""Comprehensive STLC Test Suite for ModelReconcilerWorker (Phase 08, Step 3.3).

Covers all 16 mandatory verification scenarios plus targeted defect-verification tests across:
1. Unit & Dialect Detection Level:
   - Configuration validation and exponential backoff calculation
   - PostgreSQL vs SQLite session dialect detection (`_is_postgresql_session`)
   - Disabled worker configuration (`enabled=False`)
2. Isolated Functional Level (SQLite with explicit non-concurrency SQL shims):
   - Valid active/archived/corrupted/failed model artifacts preserved
   - Genuine orphan artifacts removed with accurate metrics
   - Missing artifacts handled idempotently
   - Stale generation (`G1`) cleanup cannot delete newer generation (`G2`) at same path
   - Tenant and dataset isolation during reconciliation
   - Symlink / junction / reparse-point protection fails closed
   - Dataset deletion tombstones processed end-to-end (owned + legacy `user_id=None`)
   - Partial tombstone failure updates only succeeded flags and increments `retry_count`
   - Transient artifact cleanup failure retries with bounded backoff
3. System & Lifecycle Level:
   - Worker `start()` / `stop()` idempotency, periodic loop execution, and shutdown timeout
   - FastAPI `lifespan(app)` startup/shutdown integration (enabled and disabled)
   - Process interruption / worker restart recovery from persisted database state
4. Live PostgreSQL Integration, Concurrency & Multi-Process Level (`datalens_test` + OS Processes):
   - End-to-end PostgreSQL active/orphan/tombstone reconciliation
   - In-flight registration holding PostgreSQL advisory locks is skipped and preserved
   - Failed-assertion cleanup during in-flight registration releases locks and rolls back without deadlock
   - Concurrent registration and reconciliation preserve the new artifact
   - Concurrent model deletion and reconciliation complete safely without errors
   - Multiple worker instances (async and separate OS processes) coordinate via Namespace 5001
     Reconciler Claim Lock without duplicate execution
   - Multiprocessing barrier timeout terminates child processes cleanly when parent fails
"""

from __future__ import annotations

import asyncio
import hashlib
import multiprocessing as mp
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Dict, List, Optional
import uuid

import numpy as np
import pandas as pd
import pytest
import pytest_asyncio
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from api_helpers import _DATASET_CONTEXT_CACHE, invalidate_dataset_context
from config import settings
from dataset_manager import DatasetManager, DiskStorageEngine
from db.base import Base
from db.locks import LockHelper, LockMode
from db.models.core import Dataset
from db.models.ml_model import DatasetStorageTombstone, MLModel
from db.models.user import User
from services.ml.model_storage import ModelStorageEngine
from services.ml.reconciler import (
    ModelReconcilerWorker,
    ReconcilerConfig,
    _is_postgresql_session,
)
from services.ml.registry import ModelRegistry
from services.ml.schemas import (
    FeatureDriver,
    ModelCandidateMetrics,
    ProblemType,
    TrainingEngineResult,
)

PG_TEST_URL = (
    os.getenv("TEST_DATABASE_URL")
    or os.getenv("DATABASE_TEST_URL")
    or "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"
)


# ============================================================================
# Helpers & Fixtures
# ============================================================================


def _build_fitted_pipeline(problem_type: ProblemType = ProblemType.REGRESSION) -> Pipeline:
    """Build a small deterministic fitted scikit-learn Pipeline using allowed estimators."""
    df = pd.DataFrame(
        {
            "num_feat": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
            "cat_feat": ["a", "b", "a", "b", "a", "b"],
        }
    )
    preprocessor = ColumnTransformer(
        transformers=[
            (
                "num",
                Pipeline([("imputer", SimpleImputer()), ("scaler", StandardScaler())]),
                ["num_feat"],
            ),
            (
                "cat",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="most_frequent")),
                        ("ohe", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                    ]
                ),
                ["cat_feat"],
            ),
        ]
    )
    if problem_type == ProblemType.REGRESSION:
        y = np.array([10.5, 20.1, 30.2, 40.8, 50.0, 60.3])
        estimator = Ridge(alpha=1.0, random_state=42)
    else:
        y = np.array([0, 1, 0, 1, 0, 1])
        estimator = LogisticRegression(random_state=42)

    pipe = Pipeline([("preprocessor", preprocessor), ("estimator", estimator)])
    pipe.fit(df, y)
    return pipe


def _build_training_result(
    problem_type: ProblemType = ProblemType.REGRESSION,
    target_column: str = "target_val",
) -> TrainingEngineResult:
    """Create a synthetic TrainingEngineResult for registry registration tests."""
    pipe = _build_fitted_pipeline(problem_type)
    is_reg = problem_type == ProblemType.REGRESSION
    winning = ModelCandidateMetrics(
        algorithm_name="Ridge" if is_reg else "LogisticRegression",
        primary_metric_name="r2" if is_reg else "f1",
        cv_primary_metric_mean=0.93,
        cv_primary_metric_std=0.02,
        cv_scores=[0.91, 0.93, 0.95],
        all_cv_metrics={"r2": 0.93, "rmse": 1.35} if is_reg else {"f1": 0.92, "accuracy": 0.92},
        test_metrics={"r2": 0.93, "rmse": 1.35} if is_reg else {"f1": 0.92, "accuracy": 0.92},
    )
    return TrainingEngineResult(
        target_column=target_column,
        problem_type=problem_type.value,
        selected_features=["num_feat", "cat_feat"],
        best_algorithm_name="Ridge" if is_reg else "LogisticRegression",
        fitted_pipeline=pipe,
        feature_schema={"num_feat": "numeric", "cat_feat": "categorical"},
        baseline_scenario={"num_feat": 3.5, "cat_feat": "a"},
        baseline_prediction=35.0 if is_reg else None,
        baseline_predicted_class=None if is_reg else 1,
        candidates=[winning],
        test_metrics={"r2": 0.93, "rmse": 1.35} if is_reg else {"f1": 0.92, "accuracy": 0.92},
        feature_drivers=[
            FeatureDriver(feature="num_feat", importance_percentage=80.0, raw_score=0.8),
            FeatureDriver(feature="cat_feat", importance_percentage=20.0, raw_score=0.2),
        ],
        total_training_rows=100,
        train_split_rows=80,
        test_split_rows=20,
        cv_folds_used=3,
        warnings=[],
    )


def _create_dir_link_or_junction(link_path: Path, target_dir: Path) -> None:
    """Create a directory symlink or Windows NTFS junction for security tests."""
    try:
        os.symlink(str(target_dir), str(link_path), target_is_directory=True)
        return
    except OSError:
        if os.name == "nt":
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
                check=True,
                capture_output=True,
                text=True,
            )
            return
        pytest.skip("Platform does not permit creating symlinks or junctions in test environment.")


class _FakeVectorStore:
    """Controllable test double for VectorStore in tombstone cleanup tests."""

    def __init__(self, should_fail: bool = False, return_false: bool = False) -> None:
        self.should_fail = should_fail
        self.return_false = return_false
        self.deleted_calls: List[Dict[str, Optional[str]]] = []

    def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
        self.deleted_calls.append({"dataset_id": dataset_id, "user_id": user_id})
        if self.should_fail:
            raise RuntimeError("Simulated ChromaDB vector store failure")
        if self.return_false:
            return False
        return True


def _build_disk_dataset_manager(dataset_dir: Path, vector_store: Optional[Any] = None) -> DatasetManager:
    """Create a DatasetManager backed by DiskStorageEngine for a temporary directory."""
    engine = DiskStorageEngine(storage_dir=str(dataset_dir))
    return DatasetManager(engine=engine, vector_store=vector_store or _FakeVectorStore())


@pytest_asyncio.fixture
async def sqlite_session_factory(tmp_path: Path):
    """Isolated file-backed SQLite async_sessionmaker for single-session functional tests.

    NOTE ON SQLITE SHIMS:
    `ModelRegistry.register_model` and `ModelRegistry.cleanup_orphan_artifact` execute
    PostgreSQL advisory lock SQL (`hashtext`, `pg_advisory_xact_lock`, etc.).
    To allow single-session functional tests to exercise `ModelRegistry` against an
    isolated SQLite database without claiming concurrency semantics, this fixture
    registers explicit no-op SQLite scalar shims.
    All concurrency, advisory-lock, in-flight registration, and multi-process tests
    MUST use `pg_session_factory` against live PostgreSQL (`datalens_test`).
    """
    db_file = tmp_path / "reconciler_test.sqlite"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", future=True)

    @event.listens_for(engine.sync_engine, "connect")
    def _register_sqlite_pg_noop_shims(dbapi_connection, _connection_record) -> None:
        dbapi_connection.create_function(
            "hashtext",
            1,
            lambda s: int(hashlib.sha256(str(s or "").encode("utf-8")).hexdigest()[:7], 16),
        )
        dbapi_connection.create_function("pg_advisory_xact_lock", 2, lambda _ns, _k: 1)
        dbapi_connection.create_function("pg_advisory_xact_lock_shared", 2, lambda _ns, _k: 1)
        dbapi_connection.create_function("pg_try_advisory_xact_lock", 2, lambda _ns, _k: 1)
        dbapi_connection.create_function("pg_try_advisory_xact_lock_shared", 2, lambda _ns, _k: 1)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def pg_engine() -> AsyncEngine:
    """Live PostgreSQL engine connected to isolated `datalens_test`."""
    assert "datalens_dev" not in PG_TEST_URL.lower(), "Refusing to run against datalens_dev!"
    engine = create_async_engine(PG_TEST_URL, poolclass=NullPool, echo=False)
    try:
        async with engine.connect() as conn:
            val = await conn.scalar(text("SELECT 1"))
            assert val == 1
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL datalens_test unavailable: {exc}")

    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def pg_session_factory(pg_engine: AsyncEngine):
    """Session factory bound to `datalens_test`."""
    return async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)


async def _seed_user_and_dataset(
    session: AsyncSession,
    *,
    user_id: Optional[uuid.UUID] = None,
    dataset_id: Optional[uuid.UUID] = None,
    dataset_storage_path: Optional[str] = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    """Create a User and Dataset row in the database."""
    uid = user_id or uuid.uuid4()
    did = dataset_id or uuid.uuid4()
    existing_user = (await session.execute(select(User).where(User.id == uid))).scalar_one_or_none()
    if existing_user is None:
        user = User(
            id=uid,
            email=f"reconciler-{uid.hex[:10]}@example.com",
            password_hash="hashed-secret",
            is_verified=True,
            is_active=True,
        )
        session.add(user)
        await session.flush()

    dataset = Dataset(
        id=did,
        user_id=uid,
        filename=f"dataset-{did.hex[:8]}.csv",
        storage_path=dataset_storage_path or f"{uid}/{did}",
        file_size_bytes=1024,
        row_count=100,
        column_count=3,
    )
    session.add(dataset)
    await session.flush()
    return uid, did


async def _cleanup_pg_test_entities(
    factory: async_sessionmaker[AsyncSession],
    *,
    user_ids: List[uuid.UUID],
    dataset_ids: List[uuid.UUID],
) -> None:
    """Clean up test-created rows in `datalens_test` after a PostgreSQL test."""
    async with factory() as session:
        for did in dataset_ids:
            await session.execute(
                text("DELETE FROM ml_models WHERE dataset_id = :did"),
                {"did": did},
            )
            await session.execute(
                text("DELETE FROM datasets WHERE id = :did"),
                {"did": did},
            )
        for uid in user_ids:
            await session.execute(
                text("DELETE FROM users WHERE id = :uid"),
                {"uid": uid},
            )
        # Delete tombstones AFTER deleting datasets/users because AFTER DELETE ON datasets
        # fires trg_datasets_record_storage_tombstone and inserts a tombstone row.
        for did in dataset_ids:
            await session.execute(
                text("DELETE FROM dataset_storage_tombstones WHERE dataset_id = :did"),
                {"did": did},
            )
        await session.commit()


async def _terminate_in_flight_reg_task(
    reg_task: Optional[asyncio.Task[Any]],
    allow_commit_event: asyncio.Event,
    *,
    timeout: float = 5.0,
) -> None:
    """Safely unblock, cancel if pending, and await an in-flight registration task.

    Guarantees that the task's `AsyncSession` context manager exits and releases
    all PostgreSQL row and advisory locks before entity cleanup runs.
    """
    allow_commit_event.set()
    if reg_task is None:
        return
    if not reg_task.done():
        reg_task.cancel()
    try:
        await asyncio.wait_for(reg_task, timeout=timeout)
    except (asyncio.CancelledError, Exception):
        pass


# ============================================================================
# Multi-Process Worker Subprocess Entrypoints (Scenario 8)
# ============================================================================


def _boot_then_run(booted_event: Any, entry: Any, *args: Any) -> None:
    """Child target: reaching this line means the interpreter and every import are loaded."""
    booted_event.set()
    entry(*args)


def _await_boot(proc: Any, booted_event: Any) -> None:
    """Wait out interpreter start and imports, so later deadlines time only the worker itself."""
    deadline = time.monotonic() + 120.0
    while not booted_event.wait(timeout=0.2):
        assert proc.is_alive(), f"Child process died while starting (exitcode={proc.exitcode})"
        assert time.monotonic() < deadline, "Child process never finished starting"


def _multiprocess_worker_claim_entry(
    db_url: str,
    model_dir: str,
    dataset_dir: str,
    user_id_str: str,
    dataset_id_str: str,
    hold_seconds: float,
    entered_event: Any,
    release_event: Any,
    result_queue: Any,
) -> None:
    """Subprocess worker that claims a dataset via LockNamespace.RECONCILER_CLAIM (5001)."""
    async def _run() -> None:
        engine = create_async_engine(db_url, poolclass=NullPool, echo=False)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        storage = ModelStorageEngine(storage_root=Path(model_dir))
        registry = ModelRegistry(storage_engine=storage)
        dm = _build_disk_dataset_manager(Path(dataset_dir))
        worker = ModelReconcilerWorker(
            session_factory=factory,
            storage_engine=storage,
            registry=registry,
            dataset_manager=dm,
            lock_engine=engine,
        )
        did = uuid.UUID(dataset_id_str)
        try:
            async with worker._claim_dataset(did, factory=factory) as claimed:
                entered_event.set()
                if claimed:
                    loop = asyncio.get_running_loop()
                    deadline = loop.time() + hold_seconds
                    while not release_event.is_set() and loop.time() < deadline:
                        await asyncio.sleep(0.02)
                result_queue.put({"pid": os.getpid(), "claimed": claimed})
        finally:
            await worker.stop()
            await engine.dispose()

    asyncio.run(_run())


def _multiprocess_concurrent_cycle_entry(
    db_url: str,
    model_dir: str,
    dataset_dir: str,
    start_barrier_event: Any,
    result_queue: Any,
    barrier_timeout_seconds: float = 10.0,
    ready_event: Optional[Any] = None,
) -> None:
    """Subprocess running `worker.run_cycle()` concurrently with another OS process.

    Enforces a strict `barrier_timeout_seconds` deadline when waiting for
    `start_barrier_event` so child processes never remain alive indefinitely if
    the parent fails.
    """
    async def _run() -> None:
        engine = create_async_engine(db_url, poolclass=NullPool, echo=False)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        storage = ModelStorageEngine(storage_root=Path(model_dir))
        registry = ModelRegistry(storage_engine=storage)
        dm = _build_disk_dataset_manager(Path(dataset_dir))
        worker = ModelReconcilerWorker(
            session_factory=factory,
            storage_engine=storage,
            registry=registry,
            dataset_manager=dm,
            lock_engine=engine,
        )
        try:
            if ready_event is not None:
                ready_event.set()
            loop = asyncio.get_running_loop()
            deadline = loop.time() + barrier_timeout_seconds
            while not start_barrier_event.is_set():
                if loop.time() >= deadline:
                    result_queue.put(
                        {
                            "pid": os.getpid(),
                            "timed_out_waiting_for_barrier": True,
                        }
                    )
                    raise TimeoutError(
                        f"Child process {os.getpid()} timed out after {barrier_timeout_seconds}s "
                        "waiting for start_barrier_event."
                    )
                await asyncio.sleep(0.01)

            metrics = await worker.run_cycle(ignore_backoff=True)
            result_queue.put(
                {
                    "pid": os.getpid(),
                    "timed_out_waiting_for_barrier": False,
                    "datasets_inspected": metrics.datasets_inspected,
                    "datasets_skipped_claimed": metrics.datasets_skipped_claimed,
                    "artifacts_deleted": metrics.artifacts_deleted,
                    "valid_artifacts_preserved": metrics.valid_artifacts_preserved,
                    "failed_operations": metrics.failed_operations,
                }
            )
        finally:
            await worker.stop()
            await engine.dispose()

    asyncio.run(_run())


# ============================================================================
# 1. Unit & Dialect Detection Tests (Fix 1 & Scenario 16)
# ============================================================================


def test_reconciler_config_validation_and_backoff():
    """Verify ReconcilerConfig bounds validation and bounded exponential backoff."""
    cfg = ReconcilerConfig(
        enabled=True,
        interval_seconds=15.0,
        max_datasets_per_cycle=25,
        max_artifacts_per_cycle=100,
        max_retries=4,
        retry_base_backoff_seconds=2.0,
        retry_max_backoff_seconds=10.0,
        min_artifact_age_seconds=5.0,
        shutdown_timeout_seconds=5.0,
    )
    assert cfg.compute_backoff_seconds(0) == 0.0
    assert cfg.compute_backoff_seconds(1) == 2.0
    assert cfg.compute_backoff_seconds(2) == 4.0
    assert cfg.compute_backoff_seconds(3) == 8.0
    assert cfg.compute_backoff_seconds(4) == 10.0  # capped at retry_max_backoff_seconds

    with pytest.raises(ValueError, match="interval_seconds"):
        ReconcilerConfig(interval_seconds=0)
    with pytest.raises(ValueError, match="max_datasets_per_cycle"):
        ReconcilerConfig(max_datasets_per_cycle=0)
    with pytest.raises(ValueError, match="max_artifacts_per_cycle"):
        ReconcilerConfig(max_artifacts_per_cycle=0)
    with pytest.raises(ValueError, match="max_retries"):
        ReconcilerConfig(max_retries=0)


@pytest.mark.asyncio
async def test_postgresql_and_sqlite_dialect_detection(
    sqlite_session_factory: async_sessionmaker[AsyncSession],
    pg_engine: AsyncEngine,
    pg_session_factory: async_sessionmaker[AsyncSession],
):
    """Fix 1 Verification: `_is_postgresql_session` accurately distinguishes SQLite vs
    PostgreSQL sessions (both engine-bound and connection-bound).
    """
    async with sqlite_session_factory() as sqlite_db:
        assert _is_postgresql_session(sqlite_db) is False

    async with pg_session_factory() as pg_db:
        assert _is_postgresql_session(pg_db) is True

    async with pg_engine.connect() as pg_conn:
        bound_session = AsyncSession(bind=pg_conn, expire_on_commit=False)
        try:
            assert _is_postgresql_session(bound_session) is True
        finally:
            await bound_session.close()


@pytest.mark.asyncio
async def test_scenario_16_disabled_worker_prevents_background_execution(
    sqlite_session_factory,
    tmp_path: Path,
):
    """Scenario 16: Disabled worker configuration prevents background task creation."""
    storage = ModelStorageEngine(storage_root=tmp_path / "models")
    registry = ModelRegistry(storage_engine=storage)
    worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
        config=ReconcilerConfig(enabled=False, interval_seconds=0.05),
    )

    task = await worker.start()
    assert task is None
    assert not worker.is_running
    status = worker.get_status()
    assert status.enabled is False
    assert status.running is False
    assert status.total_cycles_run == 0
    await worker.stop()


# ============================================================================
# 2. Core Artifact Reconciliation Scenarios (Scenarios 1, 2, 3, 7, 13, 14)
# ============================================================================


@pytest.mark.asyncio
async def test_scenarios_1_2_3_preserve_valid_remove_orphans_and_handle_missing(
    sqlite_session_factory,
    tmp_path: Path,
):
    """Scenarios 1, 2, 3:
    - Scenario 1: Valid active, archived, corrupted, and failed model artifacts are preserved.
    - Scenario 2: Genuine orphan artifacts are removed and metrics are accurate.
    - Scenario 3: Missing artifacts are handled idempotently without failing the cycle.
    """
    storage = ModelStorageEngine(storage_root=tmp_path / "models")
    registry = ModelRegistry(storage_engine=storage)

    async with sqlite_session_factory() as db:
        uid, did = await _seed_user_and_dataset(db)

        # Register Model 1 (becomes archived when Model 2 registers for same target)
        res1 = _build_training_result(ProblemType.REGRESSION, target_column="revenue")
        m1 = await registry.register_model(
            db,
            user_id=uid,
            dataset_id=did,
            model_id=uuid.uuid4(),
            training_result=res1,
        )
        await db.commit()
        # Register Model 2 (active, replacing Model 1 in the same slot)
        res2 = _build_training_result(ProblemType.REGRESSION, target_column="revenue")
        m2 = await registry.register_model(
            db,
            user_id=uid,
            dataset_id=did,
            model_id=uuid.uuid4(),
            training_result=res2,
            replace_existing_slot=True,
        )
        await db.commit()
        # Register Model 3 on another target and mark it corrupted in DB (artifact still preserved)
        res3 = _build_training_result(ProblemType.CLASSIFICATION, target_column="churn")
        m3 = await registry.register_model(
            db,
            user_id=uid,
            dataset_id=did,
            model_id=uuid.uuid4(),
            training_result=res3,
        )
        m3.status = "corrupted"
        await db.commit()
        m1_id, m2_id, m3_id = m1.id, m2.id, m3.id

    # Create two genuine orphan artifacts on disk (not in DB)
    orphan_id_1 = uuid.uuid4()
    orphan_id_2 = uuid.uuid4()
    pipe = _build_fitted_pipeline()
    storage.save_model(user_id=uid, dataset_id=did, model_id=orphan_id_1, model_object=pipe)
    storage.save_model(user_id=uid, dataset_id=did, model_id=orphan_id_2, model_object=pipe)

    assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=orphan_id_1)
    assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=orphan_id_2)

    worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
    )

    metrics = await asyncio.wait_for(worker.run_cycle(), timeout=15.0)
    assert metrics.datasets_inspected == 1
    assert metrics.artifacts_inspected == 5
    assert metrics.orphans_discovered == 2
    assert metrics.artifacts_deleted == 2
    assert metrics.valid_artifacts_preserved == 3
    assert metrics.failed_operations == 0

    # Valid models (active, archived, corrupted) are untouched on disk
    assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=m1_id)
    assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=m2_id)
    assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=m3_id)

    # Orphan artifacts were deleted
    assert not storage.artifact_exists(user_id=uid, dataset_id=did, model_id=orphan_id_1)
    assert not storage.artifact_exists(user_id=uid, dataset_id=did, model_id=orphan_id_2)

    # Scenario 3: Orphan disappears between listing and delete -> handled idempotently
    orphan_id_3 = uuid.uuid4()
    storage.save_model(user_id=uid, dataset_id=did, model_id=orphan_id_3, model_object=pipe)

    orig_cleanup = registry.cleanup_orphan_artifact

    async def _vanishing_cleanup(db_sess, *, user_id, dataset_id, model_id, expected_checksum=None):
        # Simulate another deleter removing the file right before cleanup_orphan_artifact runs
        storage.delete_model(user_id=user_id, dataset_id=dataset_id, model_id=model_id)
        return await orig_cleanup(
            db_sess,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=expected_checksum,
        )

    registry.cleanup_orphan_artifact = _vanishing_cleanup  # type: ignore[method-assign]
    metrics_2 = await asyncio.wait_for(worker.run_cycle(), timeout=15.0)
    assert metrics_2.orphans_discovered == 1
    assert metrics_2.missing_artifacts == 1
    assert metrics_2.artifacts_deleted == 0
    assert metrics_2.failed_operations == 0


@pytest.mark.asyncio
async def test_scenario_7_stale_generation_cleanup_preserves_newer_generation(
    sqlite_session_factory,
    tmp_path: Path,
):
    """Scenario 7: Inspecting orphan generation G1 cannot delete newer generation G2 at the same path."""
    storage = ModelStorageEngine(storage_root=tmp_path / "models")
    registry = ModelRegistry(storage_engine=storage)

    async with sqlite_session_factory() as db:
        uid, did = await _seed_user_and_dataset(db)
        await db.commit()

    shared_model_id = uuid.uuid4()
    pipe_g1 = _build_fitted_pipeline(ProblemType.REGRESSION)
    pipe_g2 = _build_fitted_pipeline(ProblemType.CLASSIFICATION)

    meta_g1 = storage.save_model(
        user_id=uid, dataset_id=did, model_id=shared_model_id, model_object=pipe_g1
    )

    orig_cleanup = registry.cleanup_orphan_artifact

    async def _interleaved_g2_replacement(
        db_sess, *, user_id, dataset_id, model_id, expected_checksum=None
    ):
        # Right after the Reconciler inspected G1 and decided to clean it up,
        # replace the file on disk with Generation 2 (G2) before cleanup executes!
        storage.delete_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=expected_checksum,
        )
        meta_g2_local = storage.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipe_g2,
        )
        assert meta_g2_local.sha256_checksum != expected_checksum
        return await orig_cleanup(
            db_sess,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=expected_checksum,
        )

    registry.cleanup_orphan_artifact = _interleaved_g2_replacement  # type: ignore[method-assign]

    worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
    )

    summary = await asyncio.wait_for(
        worker.reconcile_dataset(user_id=uid, dataset_id=did),
        timeout=15.0,
    )
    assert summary.artifacts_inspected == 1
    assert summary.orphans_discovered == 1
    assert summary.artifacts_deleted == 0
    assert summary.valid_artifacts_preserved == 1
    assert summary.failed_operations == 0

    # Verify G2 survived intact on disk!
    assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=shared_model_id)
    surviving_meta = storage.get_artifact_metadata(
        user_id=uid, dataset_id=did, model_id=shared_model_id
    )
    assert surviving_meta.sha256_checksum != meta_g1.sha256_checksum


@pytest.mark.asyncio
async def test_scenario_13_tenant_and_dataset_isolation(
    sqlite_session_factory,
    tmp_path: Path,
):
    """Scenario 13: Reconciling Dataset A for User A never affects Dataset B or User B."""
    storage = ModelStorageEngine(storage_root=tmp_path / "models")
    registry = ModelRegistry(storage_engine=storage)

    async with sqlite_session_factory() as db:
        user_a, ds_a1 = await _seed_user_and_dataset(db)
        _, ds_a2 = await _seed_user_and_dataset(db, user_id=user_a)
        user_b, ds_b1 = await _seed_user_and_dataset(db)

        m_a1 = await registry.register_model(
            db,
            user_id=user_a,
            dataset_id=ds_a1,
            model_id=uuid.uuid4(),
            training_result=_build_training_result(),
        )
        await db.commit()
        m_b1 = await registry.register_model(
            db,
            user_id=user_b,
            dataset_id=ds_b1,
            model_id=uuid.uuid4(),
            training_result=_build_training_result(),
        )
        await db.commit()
        m_a1_id, m_b1_id = m_a1.id, m_b1.id

    pipe = _build_fitted_pipeline()
    orphan_a1 = uuid.uuid4()
    orphan_a2 = uuid.uuid4()
    orphan_b1 = uuid.uuid4()
    storage.save_model(user_id=user_a, dataset_id=ds_a1, model_id=orphan_a1, model_object=pipe)
    storage.save_model(user_id=user_a, dataset_id=ds_a2, model_id=orphan_a2, model_object=pipe)
    storage.save_model(user_id=user_b, dataset_id=ds_b1, model_id=orphan_b1, model_object=pipe)

    worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
    )

    # Reconcile ONLY (user_a, ds_a1)
    summary_a1 = await asyncio.wait_for(
        worker.reconcile_dataset(user_id=user_a, dataset_id=ds_a1),
        timeout=15.0,
    )
    assert summary_a1.artifacts_deleted == 1
    assert summary_a1.valid_artifacts_preserved == 1
    assert summary_a1.failed_operations == 0

    # Orphan in (user_a, ds_a1) is gone, registered model in (user_a, ds_a1) is preserved
    assert not storage.artifact_exists(user_id=user_a, dataset_id=ds_a1, model_id=orphan_a1)
    assert storage.artifact_exists(user_id=user_a, dataset_id=ds_a1, model_id=m_a1_id)

    # User A's second dataset (ds_a2) and User B's dataset (ds_b1) are completely untouched
    assert storage.artifact_exists(user_id=user_a, dataset_id=ds_a2, model_id=orphan_a2)
    assert storage.artifact_exists(user_id=user_b, dataset_id=ds_b1, model_id=orphan_b1)
    assert storage.artifact_exists(user_id=user_b, dataset_id=ds_b1, model_id=m_b1_id)


@pytest.mark.asyncio
async def test_scenario_14_symlink_and_reparse_point_protections(
    sqlite_session_factory,
    tmp_path: Path,
):
    """Scenario 14: Symlink and junction protections remain effective and fail closed."""
    storage_root = tmp_path / "models"
    external_dir = tmp_path / "external_secret"
    external_dir.mkdir(parents=True, exist_ok=True)
    secret_file = external_dir / f"{uuid.uuid4()}.joblib"
    secret_file.write_bytes(b"protected-external-content")

    storage = ModelStorageEngine(storage_root=storage_root)
    registry = ModelRegistry(storage_engine=storage)

    async with sqlite_session_factory() as db:
        uid, did = await _seed_user_and_dataset(db)
        await db.commit()

    user_dir = storage_root / str(uid)
    user_dir.mkdir(parents=True, exist_ok=True)
    link_dataset_dir = user_dir / str(did)
    _create_dir_link_or_junction(link_dataset_dir, external_dir)

    worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
    )

    summary = await asyncio.wait_for(
        worker.reconcile_dataset(user_id=uid, dataset_id=did),
        timeout=15.0,
    )
    assert summary.failed_operations == 1
    assert any("Security violation" in err for err in summary.errors)
    # External file was never deleted!
    assert secret_file.exists()
    assert secret_file.read_bytes() == b"protected-external-content"


# ============================================================================
# 3. Tombstone Cleanup, Partial Progress, Retries, and Restart Recovery
#    (Scenarios 9, 10, 11, 12)
# ============================================================================


@pytest.mark.asyncio
async def test_scenario_11_tombstone_end_to_end_owned_and_legacy_unowned(
    sqlite_session_factory,
    tmp_path: Path,
):
    """Scenario 11: Dataset deletion tombstones are processed end-to-end across models,
    dataset Parquet files, ChromaDB vectors, and context cache (both owned and legacy `user_id=None`).
    """
    model_dir = tmp_path / "models"
    dataset_dir = tmp_path / "datasets"
    fake_vs = _FakeVectorStore()
    storage = ModelStorageEngine(storage_root=model_dir)
    registry = ModelRegistry(storage_engine=storage)
    dm = _build_disk_dataset_manager(dataset_dir, vector_store=fake_vs)

    uid = uuid.uuid4()
    did_owned = uuid.uuid4()
    did_legacy = uuid.uuid4()

    # Create on-disk model artifact and Parquet files for owned dataset
    pipe = _build_fitted_pipeline()
    orphan_mid = uuid.uuid4()
    storage.save_model(user_id=uid, dataset_id=did_owned, model_id=orphan_mid, model_object=pipe)
    df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
    dm.register_dataset(
        df=df,
        filename="owned.csv",
        dataset_id=str(did_owned),
        user_id=str(uid),
    )
    # Create on-disk Parquet files for legacy unowned dataset (user_id=None)
    dm.register_dataset(
        df=df,
        filename="legacy.csv",
        dataset_id=str(did_legacy),
        user_id=None,
    )
    # Reset setup-time vector cleanup calls from `dm.register_dataset`
    fake_vs.deleted_calls.clear()

    # Populate dataset context cache for both
    _DATASET_CONTEXT_CACHE[f"{uid}:{did_owned}"] = {"summary": "owned-context"}
    _DATASET_CONTEXT_CACHE[f"{did_legacy}"] = {"summary": "legacy-context"}

    async with sqlite_session_factory() as db:
        ts_owned = DatasetStorageTombstone(
            dataset_id=did_owned,
            user_id=uid,
            dataset_storage_path=f"{uid}/{did_owned}",
            model_storage_path=f"{uid}/{did_owned}",
            models_cleared=False,
            dataset_files_cleared=False,
            vectors_cleared=False,
            cache_cleared=False,
            retry_count=0,
        )
        ts_legacy = DatasetStorageTombstone(
            dataset_id=did_legacy,
            user_id=None,
            dataset_storage_path=f"{did_legacy}",
            model_storage_path=None,
            models_cleared=True,
            dataset_files_cleared=False,
            vectors_cleared=False,
            cache_cleared=False,
            retry_count=0,
        )
        db.add_all([ts_owned, ts_legacy])
        await db.commit()

    worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
        dataset_manager=dm,
        vector_store_getter=lambda: fake_vs,
        context_cache_invalidator=invalidate_dataset_context,
    )

    metrics = await asyncio.wait_for(worker.run_cycle(), timeout=15.0)
    assert metrics.tombstones_inspected == 2
    assert metrics.tombstones_completed == 2
    assert metrics.artifacts_deleted == 1
    assert metrics.failed_operations == 0

    # Verify physical directories, dataset files, vector store, and cache are cleared
    assert not (model_dir / str(uid) / str(did_owned)).exists()
    assert dm.exists(str(did_owned), user_id=str(uid)) is False
    assert dm.exists(str(did_legacy), user_id=None) is False
    assert f"{uid}:{did_owned}" not in _DATASET_CONTEXT_CACHE
    assert f"{did_legacy}" not in _DATASET_CONTEXT_CACHE
    assert len(fake_vs.deleted_calls) == 2

    # Verify DB tombstone flags are all True with retry_count=0 and last_error=None
    async with sqlite_session_factory() as db:
        for target_did in (did_owned, did_legacy):
            row = (
                await db.execute(
                    select(DatasetStorageTombstone).where(
                        DatasetStorageTombstone.dataset_id == target_did
                    )
                )
            ).scalar_one()
            assert row.models_cleared is True
            assert row.dataset_files_cleared is True
            assert row.vectors_cleared is True
            assert row.cache_cleared is True
            assert row.retry_count == 0
            assert row.last_error is None


@pytest.mark.asyncio
async def test_scenarios_9_10_12_partial_tombstone_failure_retry_and_worker_restart(
    sqlite_session_factory,
    tmp_path: Path,
):
    """Scenarios 9, 10, 12:
    - Scenario 12: Tombstone flags are updated ONLY after each corresponding cleanup step succeeds.
    - Scenario 9: A failed cleanup increments `retry_count`, records `last_error`, respects backoff,
      and succeeds on a subsequent retry.
    - Scenario 10: A new worker instance started after a simulated process restart resumes from
      persisted state without repeating already-cleared steps.
    """
    model_dir = tmp_path / "models"
    dataset_dir = tmp_path / "datasets"
    storage = ModelStorageEngine(storage_root=model_dir)
    registry = ModelRegistry(storage_engine=storage)
    dm = _build_disk_dataset_manager(dataset_dir)

    uid = uuid.uuid4()
    did = uuid.uuid4()

    pipe = _build_fitted_pipeline()
    storage.save_model(user_id=uid, dataset_id=did, model_id=uuid.uuid4(), model_object=pipe)
    df = pd.DataFrame({"x": [10, 20]})
    dm.register_dataset(
        df=df,
        filename="partial.csv",
        dataset_id=str(did),
        user_id=str(uid),
    )

    async with sqlite_session_factory() as db:
        ts = DatasetStorageTombstone(
            dataset_id=did,
            user_id=uid,
            dataset_storage_path=f"{uid}/{did}",
            model_storage_path=f"{uid}/{did}",
            models_cleared=False,
            dataset_files_cleared=False,
            vectors_cleared=False,
            cache_cleared=False,
            retry_count=0,
        )
        db.add(ts)
        await db.commit()

    # Worker 1 runs when VectorStore fails
    failing_vs = _FakeVectorStore(should_fail=True)
    worker_1 = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
        dataset_manager=dm,
        vector_store_getter=lambda: failing_vs,
        config=ReconcilerConfig(
            retry_base_backoff_seconds=60.0,
            retry_max_backoff_seconds=120.0,
            max_retries=5,
        ),
    )

    metrics_1 = await asyncio.wait_for(worker_1.run_cycle(), timeout=15.0)
    assert metrics_1.tombstones_inspected == 1
    assert metrics_1.tombstones_completed == 0
    assert metrics_1.failed_operations == 1
    assert metrics_1.artifacts_deleted == 1

    # Verify partial progress in DB: models_cleared, dataset_files_cleared, cache_cleared are True,
    # while vectors_cleared is False, retry_count == 1, and last_error describes the vector failure!
    async with sqlite_session_factory() as db:
        row = (
            await db.execute(
                select(DatasetStorageTombstone).where(DatasetStorageTombstone.dataset_id == did)
            )
        ).scalar_one()
        assert row.models_cleared is True
        assert row.dataset_files_cleared is True
        assert row.vectors_cleared is False
        assert row.cache_cleared is True
        assert row.retry_count == 1
        assert row.last_error is not None
        assert "Simulated ChromaDB vector store failure" in row.last_error

    # Because retry_base_backoff_seconds=60.0, an immediate cycle without ignore_backoff skips it
    metrics_backoff = await asyncio.wait_for(worker_1.run_cycle(ignore_backoff=False), timeout=15.0)
    assert metrics_backoff.tombstones_inspected == 0

    await worker_1.stop()

    # Scenario 10: Simulate worker restart by instantiating a brand-new Worker 2 with healthy VectorStore
    healthy_vs = _FakeVectorStore(should_fail=False)
    worker_2 = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
        dataset_manager=dm,
        vector_store_getter=lambda: healthy_vs,
        config=ReconcilerConfig(
            retry_base_backoff_seconds=0.0,
            max_retries=5,
        ),
    )

    metrics_2 = await asyncio.wait_for(worker_2.run_cycle(), timeout=15.0)
    assert metrics_2.tombstones_inspected == 1
    assert metrics_2.tombstones_completed == 1
    assert metrics_2.failed_operations == 0

    async with sqlite_session_factory() as db:
        row_after = (
            await db.execute(
                select(DatasetStorageTombstone).where(DatasetStorageTombstone.dataset_id == did)
            )
        ).scalar_one()
        assert row_after.models_cleared is True
        assert row_after.dataset_files_cleared is True
        assert row_after.vectors_cleared is True
        assert row_after.cache_cleared is True
        assert row_after.retry_count == 1
        assert row_after.last_error is None


@pytest.mark.asyncio
async def test_scenario_9_transient_artifact_cleanup_retry_succeeds(
    sqlite_session_factory,
    tmp_path: Path,
):
    """Scenario 9: Transient failure during single-artifact cleanup retries with backoff and succeeds."""
    storage = ModelStorageEngine(storage_root=tmp_path / "models")
    registry = ModelRegistry(storage_engine=storage)

    async with sqlite_session_factory() as db:
        uid, did = await _seed_user_and_dataset(db)
        await db.commit()

    orphan_id = uuid.uuid4()
    storage.save_model(
        user_id=uid, dataset_id=did, model_id=orphan_id, model_object=_build_fitted_pipeline()
    )

    orig_cleanup = registry.cleanup_orphan_artifact
    call_count = 0

    async def _flaky_cleanup(db_sess, *, user_id, dataset_id, model_id, expected_checksum=None):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise OSError("Simulated transient filesystem busy error")
        return await orig_cleanup(
            db_sess,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=expected_checksum,
        )

    registry.cleanup_orphan_artifact = _flaky_cleanup  # type: ignore[method-assign]

    worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
        config=ReconcilerConfig(
            max_retries=3,
            retry_base_backoff_seconds=0.01,
            retry_max_backoff_seconds=0.05,
        ),
    )

    metrics = await asyncio.wait_for(worker.run_cycle(), timeout=15.0)
    assert call_count == 2
    assert metrics.retry_attempts == 1
    assert metrics.artifacts_deleted == 1
    assert metrics.failed_operations == 0
    assert not storage.artifact_exists(user_id=uid, dataset_id=did, model_id=orphan_id)


# ============================================================================
# 4. Live PostgreSQL Integration, Concurrency & Multi-Process Safety
#    (Fix 2, Fix 3, Fix 4, Scenarios 1, 2, 4, 5, 6, 8, 11)
# ============================================================================


@pytest.mark.asyncio
async def test_pg_integration_end_to_end_active_orphan_and_tombstone_reconciliation(
    pg_engine: AsyncEngine,
    pg_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
):
    """Fix 3 Verification (Live PostgreSQL `datalens_test`):
    Verifies active artifact preservation, orphan removal, and tombstone cleanup directly
    against PostgreSQL with real advisory locks.
    """
    model_dir = tmp_path / "pg_e2e_models"
    dataset_dir = tmp_path / "pg_e2e_datasets"
    fake_vs = _FakeVectorStore()
    storage = ModelStorageEngine(storage_root=model_dir)
    registry = ModelRegistry(storage_engine=storage)
    dm = _build_disk_dataset_manager(dataset_dir, vector_store=fake_vs)

    uid = uuid.uuid4()
    did_active = uuid.uuid4()
    did_deleted = uuid.uuid4()
    active_mid = uuid.uuid4()
    orphan_mid = uuid.uuid4()
    tombstone_mid = uuid.uuid4()

    worker: Optional[ModelReconcilerWorker] = None
    try:
        async with pg_session_factory() as db:
            await _seed_user_and_dataset(db, user_id=uid, dataset_id=did_active)
            await registry.register_model(
                db,
                user_id=uid,
                dataset_id=did_active,
                model_id=active_mid,
                training_result=_build_training_result(ProblemType.REGRESSION, "pg_sales"),
            )
            ts = DatasetStorageTombstone(
                dataset_id=did_deleted,
                user_id=uid,
                dataset_storage_path=f"{uid}/{did_deleted}",
                model_storage_path=f"{uid}/{did_deleted}",
                models_cleared=False,
                dataset_files_cleared=False,
                vectors_cleared=False,
                cache_cleared=False,
                retry_count=0,
            )
            db.add(ts)
            await db.commit()

        pipe = _build_fitted_pipeline()
        storage.save_model(user_id=uid, dataset_id=did_active, model_id=orphan_mid, model_object=pipe)
        storage.save_model(
            user_id=uid, dataset_id=did_deleted, model_id=tombstone_mid, model_object=pipe
        )
        dm.register_dataset(
            df=pd.DataFrame({"v": [1, 2]}),
            filename="del.csv",
            dataset_id=str(did_deleted),
            user_id=str(uid),
        )

        worker = ModelReconcilerWorker(
            session_factory=pg_session_factory,
            storage_engine=storage,
            registry=registry,
            dataset_manager=dm,
            vector_store_getter=lambda: fake_vs,
            lock_engine=pg_engine,
        )

        ds_summary = await asyncio.wait_for(
            worker.reconcile_dataset(user_id=uid, dataset_id=did_active),
            timeout=15.0,
        )
        assert ds_summary.claimed is True
        assert ds_summary.valid_artifacts_preserved == 1
        assert ds_summary.orphans_discovered == 1
        assert ds_summary.artifacts_deleted == 1
        assert ds_summary.failed_operations == 0

        ts_res = await asyncio.wait_for(
            worker.process_tombstone(did_deleted),
            timeout=15.0,
        )
        assert ts_res.claimed is True
        assert ts_res.completed is True
        assert ts_res.models_cleared is True
        assert ts_res.dataset_files_cleared is True
        assert ts_res.vectors_cleared is True
        assert ts_res.cache_cleared is True

        assert storage.artifact_exists(user_id=uid, dataset_id=did_active, model_id=active_mid)
        assert not storage.artifact_exists(user_id=uid, dataset_id=did_active, model_id=orphan_mid)
        assert not storage.artifact_exists(user_id=uid, dataset_id=did_deleted, model_id=tombstone_mid)
    finally:
        if worker is not None:
            await worker.stop()
        await asyncio.wait_for(
            _cleanup_pg_test_entities(
                pg_session_factory,
                user_ids=[uid],
                dataset_ids=[did_active, did_deleted],
            ),
            timeout=10.0,
        )


@pytest.mark.asyncio
async def test_scenarios_4_and_5_in_flight_and_concurrent_registration_preserved(
    pg_engine: AsyncEngine,
    pg_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
):
    """Scenarios 4 & 5 (Live PostgreSQL `datalens_test`):
    - Scenario 4: An in-flight registration that has ALREADY written its `.joblib` file to disk
      but has NOT yet committed its PostgreSQL transaction holds `Level 2 Shared (2001)`,
      `Level 3 Exclusive (3001)`, and `Level 4 Exclusive (3002)` locks. When the Reconciler
      runs concurrently on another session, it detects the held `Level 4` lock, skips the
      in_flight artifact (`in_flight_artifacts_skipped == 1`), and NEVER deletes it.
    - Scenario 5: Once the registration commits, a subsequent reconciliation cycle sees the
      committed `MLModel` record and preserves the artifact (`valid_artifacts_preserved == 1`).
    """
    storage = ModelStorageEngine(storage_root=tmp_path / "pg_models")
    registry = ModelRegistry(storage_engine=storage)

    uid = uuid.uuid4()
    did = uuid.uuid4()
    in_flight_model_id = uuid.uuid4()
    orphan_model_id = uuid.uuid4()

    artifact_written_event = asyncio.Event()
    allow_commit_event = asyncio.Event()
    reg_task: Optional[asyncio.Task[MLModel]] = None
    worker: Optional[ModelReconcilerWorker] = None

    try:
        async with pg_session_factory() as setup_db:
            await _seed_user_and_dataset(setup_db, user_id=uid, dataset_id=did)
            await setup_db.commit()

        # Also place a genuine orphan on disk in the same dataset directory
        storage.save_model(
            user_id=uid,
            dataset_id=did,
            model_id=orphan_model_id,
            model_object=_build_fitted_pipeline(),
        )

        orig_save_model = storage.save_model

        def _hooked_save_model(*args, **kwargs):
            meta = orig_save_model(*args, **kwargs)
            if str(kwargs.get("model_id")) == str(in_flight_model_id):
                artifact_written_event.set()
            return meta

        storage.save_model = _hooked_save_model  # type: ignore[method-assign]

        async def _in_flight_registration_task() -> MLModel:
            async with pg_session_factory() as reg_db:
                model_row = await registry.register_model(
                    reg_db,
                    user_id=uid,
                    dataset_id=did,
                    training_result=_build_training_result(
                        ProblemType.REGRESSION, target_column="in_flight_target"
                    ),
                    model_id=in_flight_model_id,
                )
                # Wait until the Reconciler finishes its cycle while our transaction is uncommitted!
                await allow_commit_event.wait()
                await reg_db.commit()
                return model_row

        reg_task = asyncio.create_task(_in_flight_registration_task())

        # Wait until the in-flight registration has acquired PG locks and written the .joblib file
        await asyncio.wait_for(artifact_written_event.wait(), timeout=10.0)
        # Allow register_model to reach `await allow_commit_event.wait()`
        await asyncio.sleep(0.05)

        # Verify both files exist on disk right now, while MLModel is NOT committed yet
        assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=in_flight_model_id)
        assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=orphan_model_id)

        worker = ModelReconcilerWorker(
            session_factory=pg_session_factory,
            storage_engine=storage,
            registry=registry,
            lock_engine=pg_engine,
        )

        # Run Reconciler while registration is in-flight!
        summary_during = await asyncio.wait_for(
            worker.reconcile_dataset(user_id=uid, dataset_id=did),
            timeout=15.0,
        )
        assert summary_during.claimed is True
        assert summary_during.artifacts_inspected == 2
        assert summary_during.in_flight_artifacts_skipped == 1
        assert summary_during.valid_artifacts_preserved == 1
        assert summary_during.orphans_discovered == 1
        assert summary_during.artifacts_deleted == 1

        # In-flight artifact survived; genuine orphan was deleted!
        assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=in_flight_model_id)
        assert not storage.artifact_exists(user_id=uid, dataset_id=did, model_id=orphan_model_id)

        # Now let the registration transaction commit (Scenario 5)
        allow_commit_event.set()
        committed_model = await asyncio.wait_for(reg_task, timeout=10.0)
        assert committed_model.id == in_flight_model_id

        # Re-run Reconciler after commit: model is now preserved via its committed DB record
        summary_after = await asyncio.wait_for(
            worker.reconcile_dataset(user_id=uid, dataset_id=did),
            timeout=15.0,
        )
        assert summary_after.artifacts_inspected == 1
        assert summary_after.in_flight_artifacts_skipped == 0
        assert summary_after.valid_artifacts_preserved == 1
        assert summary_after.artifacts_deleted == 0
        assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=in_flight_model_id)
    finally:
        await _terminate_in_flight_reg_task(reg_task, allow_commit_event, timeout=5.0)
        if worker is not None:
            await worker.stop()
        await asyncio.wait_for(
            _cleanup_pg_test_entities(
                pg_session_factory, user_ids=[uid], dataset_ids=[did]
            ),
            timeout=10.0,
        )


@pytest.mark.asyncio
async def test_in_flight_registration_cleanup_on_assertion_failure(
    pg_engine: AsyncEngine,
    pg_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
):
    """Fix 2 Verification: If an assertion fails while `reg_task` holds an uncommitted
    PostgreSQL registration transaction and advisory locks, the cleanup protocol cancels
    `reg_task`, rolls back its transaction, releases all locks, and deletes test entities
    without deadlocking.
    """
    storage = ModelStorageEngine(storage_root=tmp_path / "pg_abort_models")
    registry = ModelRegistry(storage_engine=storage)

    uid = uuid.uuid4()
    did = uuid.uuid4()
    in_flight_model_id = uuid.uuid4()

    artifact_written_event = asyncio.Event()
    allow_commit_event = asyncio.Event()
    reg_task: Optional[asyncio.Task[MLModel]] = None

    orig_save_model = storage.save_model

    def _hooked_save_model(*args, **kwargs):
        meta = orig_save_model(*args, **kwargs)
        if str(kwargs.get("model_id")) == str(in_flight_model_id):
            artifact_written_event.set()
        return meta

    storage.save_model = _hooked_save_model  # type: ignore[method-assign]

    async def _in_flight_registration_task() -> MLModel:
        async with pg_session_factory() as reg_db:
            model_row = await registry.register_model(
                reg_db,
                user_id=uid,
                dataset_id=did,
                training_result=_build_training_result(
                    ProblemType.REGRESSION, target_column="aborted_target"
                ),
                model_id=in_flight_model_id,
            )
            await allow_commit_event.wait()
            await reg_db.commit()
            return model_row

    try:
        async with pg_session_factory() as setup_db:
            await _seed_user_and_dataset(setup_db, user_id=uid, dataset_id=did)
            await setup_db.commit()

        # Simulate a test body that fails an assertion while reg_task is blocked on allow_commit_event
        with pytest.raises(AssertionError, match="Simulated mid-test assertion failure"):
            try:
                reg_task = asyncio.create_task(_in_flight_registration_task())
                await asyncio.wait_for(artifact_written_event.wait(), timeout=10.0)
                await asyncio.sleep(0.05)
                assert False, "Simulated mid-test assertion failure"
            finally:
                # Cancel before setting allow_commit_event so uncommitted transaction rolls back
                if reg_task is not None and not reg_task.done():
                    reg_task.cancel()
                await _terminate_in_flight_reg_task(reg_task, allow_commit_event, timeout=5.0)

        # Verify reg_task is done and its PostgreSQL Level 4 lock was released immediately
        assert reg_task is not None and reg_task.done()
        async with pg_session_factory() as check_db:
            mid_ident = LockHelper.make_model_id_identity(in_flight_model_id)
            lock_res = await LockHelper.try_acquire_xact_lock(
                check_db, mid_ident, mode=LockMode.EXCLUSIVE
            )
            assert lock_res.acquired is True
            persisted = (
                await check_db.execute(
                    select(MLModel).where(MLModel.id == in_flight_model_id)
                )
            ).scalar_one_or_none()
            assert persisted is None
            await check_db.rollback()
    finally:
        await asyncio.wait_for(
            _cleanup_pg_test_entities(
                pg_session_factory, user_ids=[uid], dataset_ids=[did]
            ),
            timeout=10.0,
        )


@pytest.mark.asyncio
async def test_scenario_6_concurrent_deletion_and_reconciliation_safe(
    pg_engine: AsyncEngine,
    pg_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
):
    """Scenario 6: Concurrent model deletion (`delete_model_record` + `delete_model_artifact_post_commit`)
    and reconciliation execute safely without unhandled exceptions or corrupting sibling models.
    """
    storage = ModelStorageEngine(storage_root=tmp_path / "pg_del_models")
    registry = ModelRegistry(storage_engine=storage)

    uid = uuid.uuid4()
    did = uuid.uuid4()
    worker: Optional[ModelReconcilerWorker] = None

    try:
        async with pg_session_factory() as db:
            await _seed_user_and_dataset(db, user_id=uid, dataset_id=did)
            m_delete = await registry.register_model(
                db,
                user_id=uid,
                dataset_id=did,
                model_id=uuid.uuid4(),
                training_result=_build_training_result(ProblemType.REGRESSION, "target_del"),
            )
            await db.commit()
            m_keep = await registry.register_model(
                db,
                user_id=uid,
                dataset_id=did,
                model_id=uuid.uuid4(),
                training_result=_build_training_result(ProblemType.CLASSIFICATION, "target_keep"),
            )
            await db.commit()
            del_id, keep_id = m_delete.id, m_keep.id

        worker = ModelReconcilerWorker(
            session_factory=pg_session_factory,
            storage_engine=storage,
            registry=registry,
            lock_engine=pg_engine,
        )

        async def _delete_flow() -> bool:
            async with pg_session_factory() as del_db:
                receipt = await registry.delete_model_record(
                    del_db, model_id=del_id, user_id=uid
                )
                await del_db.commit()
            async with pg_session_factory() as post_db:
                deleted = await registry.delete_model_artifact_post_commit(post_db, receipt)
                await post_db.commit()
                return deleted

        del_res, reconcile_summary = await asyncio.wait_for(
            asyncio.gather(
                _delete_flow(),
                worker.reconcile_dataset(user_id=uid, dataset_id=did),
            ),
            timeout=15.0,
        )

        assert reconcile_summary.failed_operations == 0
        # The deleted model's artifact must be gone (cleaned by either post-commit delete or reconciler)
        if storage.artifact_exists(user_id=uid, dataset_id=did, model_id=del_id):
            await asyncio.wait_for(
                worker.reconcile_dataset(user_id=uid, dataset_id=did),
                timeout=15.0,
            )
        assert not storage.artifact_exists(user_id=uid, dataset_id=did, model_id=del_id)

        # Sibling active model is 100% intact
        assert storage.artifact_exists(user_id=uid, dataset_id=did, model_id=keep_id)
    finally:
        if worker is not None:
            await worker.stop()
        await asyncio.wait_for(
            _cleanup_pg_test_entities(
                pg_session_factory, user_ids=[uid], dataset_ids=[did]
            ),
            timeout=10.0,
        )


@pytest.mark.asyncio
async def test_scenario_8_multi_worker_and_multiprocess_claim_coordination(
    pg_engine: AsyncEngine,
    pg_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
):
    """Scenario 8: Multiple worker instances (both async workers and separate OS processes)
    coordinate via `LockNamespace.RECONCILER_CLAIM` (5001) so duplicate cleanup never occurs.
    """
    model_dir = tmp_path / "mp_models"
    dataset_dir = tmp_path / "mp_datasets"
    storage = ModelStorageEngine(storage_root=model_dir)
    registry = ModelRegistry(storage_engine=storage)
    dm = _build_disk_dataset_manager(dataset_dir)

    uid = uuid.uuid4()
    did = uuid.uuid4()
    orphan_id = uuid.uuid4()
    parent_worker: Optional[ModelReconcilerWorker] = None

    try:
        async with pg_session_factory() as db:
            await _seed_user_and_dataset(db, user_id=uid, dataset_id=did)
            await db.commit()

        storage.save_model(
            user_id=uid,
            dataset_id=did,
            model_id=orphan_id,
            model_object=_build_fitted_pipeline(),
        )

        # Part A: Separate OS process holds the 5001 Reconciler Claim Lock while parent worker tries to reconcile
        ctx = mp.get_context("spawn")
        booted_event = ctx.Event()
        entered_event = ctx.Event()
        release_event = ctx.Event()
        result_queue = ctx.Queue()

        proc = ctx.Process(
            target=_boot_then_run,
            args=(
                booted_event,
                _multiprocess_worker_claim_entry,
                PG_TEST_URL,
                str(model_dir),
                str(dataset_dir),
                str(uid),
                str(did),
                10.0,
                entered_event,
                release_event,
                result_queue,
            ),
        )
        proc.start()
        parent_worker = ModelReconcilerWorker(
            session_factory=pg_session_factory,
            storage_engine=storage,
            registry=registry,
            dataset_manager=dm,
            lock_engine=pg_engine,
        )
        try:
            _await_boot(proc, booted_event)
            assert entered_event.wait(timeout=15.0), "Child process did not enter claim lock in time"

            # While child OS process holds namespace 5001 lock for `did`, parent worker skips `did`!
            parent_summary = await asyncio.wait_for(
                parent_worker.reconcile_dataset(user_id=uid, dataset_id=did),
                timeout=15.0,
            )
            assert parent_summary.claimed is False
            assert parent_summary.artifacts_inspected == 0

            release_event.set()
            proc.join(timeout=15.0)
            assert proc.exitcode == 0
            child_res = result_queue.get(timeout=5.0)
            assert child_res["claimed"] is True
        finally:
            release_event.set()
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=5.0)

        # Part B: Two separate OS processes run `worker.run_cycle()` simultaneously against `datalens_test`
        orphan_id_2 = uuid.uuid4()
        storage.save_model(
            user_id=uid,
            dataset_id=did,
            model_id=orphan_id_2,
            model_object=_build_fitted_pipeline(),
        )

        barrier_event = ctx.Event()
        booted_1 = ctx.Event()
        booted_2 = ctx.Event()
        ready_1 = ctx.Event()
        ready_2 = ctx.Event()
        cycle_queue = ctx.Queue()
        p1 = ctx.Process(
            target=_boot_then_run,
            args=(booted_1, _multiprocess_concurrent_cycle_entry, PG_TEST_URL, str(model_dir), str(dataset_dir), barrier_event, cycle_queue, 30.0, ready_1),
        )
        p2 = ctx.Process(
            target=_boot_then_run,
            args=(booted_2, _multiprocess_concurrent_cycle_entry, PG_TEST_URL, str(model_dir), str(dataset_dir), barrier_event, cycle_queue, 30.0, ready_2),
        )
        # Boot both together so p1's 30 s barrier limit does not also have to cover p2's start-up;
        # both enter worker.run_cycle() simultaneously when barrier_event is released.
        try:
            p1.start()
            p2.start()
            _await_boot(p1, booted_1)
            _await_boot(p2, booted_2)
            assert ready_1.wait(timeout=20.0), (
                f"Child process p1 did not reach barrier in time (exitcode={p1.exitcode})"
            )
            assert ready_2.wait(timeout=20.0), (
                f"Child process p2 did not reach barrier in time (exitcode={p2.exitcode})"
            )
            barrier_event.set()
            p1.join(timeout=20.0)
            p2.join(timeout=20.0)
            assert p1.exitcode == 0
            assert p2.exitcode == 0

            r1 = cycle_queue.get(timeout=5.0)
            r2 = cycle_queue.get(timeout=5.0)
            assert r1["failed_operations"] == 0
            assert r2["failed_operations"] == 0
            # Orphan was deleted without errors across both OS processes
            assert not storage.artifact_exists(user_id=uid, dataset_id=did, model_id=orphan_id_2)
        finally:
            barrier_event.set()
            for p in (p1, p2):
                if p.pid is not None and p.is_alive():
                    p.terminate()
                    p.join(timeout=5.0)
    finally:
        if parent_worker is not None:
            await parent_worker.stop()
        await asyncio.wait_for(
            _cleanup_pg_test_entities(
                pg_session_factory, user_ids=[uid], dataset_ids=[did]
            ),
            timeout=10.0,
        )


def test_multiprocess_barrier_timeout_terminates_cleanly(
    pg_engine: AsyncEngine,
    tmp_path: Path,
):
    """Fix 4 Verification: If the parent fails before setting `start_barrier_event`,
    the child process enforces `barrier_timeout_seconds` and exits cleanly without
    hanging or leaving an orphaned worker process.
    """
    model_dir = tmp_path / "mp_timeout_models"
    dataset_dir = tmp_path / "mp_timeout_datasets"
    model_dir.mkdir(parents=True, exist_ok=True)
    dataset_dir.mkdir(parents=True, exist_ok=True)

    ctx = mp.get_context("spawn")
    barrier_event = ctx.Event()  # Intentionally NEVER set
    booted_event = ctx.Event()
    ready_event = ctx.Event()
    cycle_queue = ctx.Queue()

    proc = ctx.Process(
        target=_boot_then_run,
        args=(
            booted_event,
            _multiprocess_concurrent_cycle_entry,
            PG_TEST_URL,
            str(model_dir),
            str(dataset_dir),
            barrier_event,
            cycle_queue,
            0.3,  # 300ms bounded barrier timeout after child reaches barrier
            ready_event,
        ),
    )
    proc.start()
    try:
        _await_boot(proc, booted_event)
        assert ready_event.wait(timeout=20.0), "Child process did not reach barrier in time"
        proc.join(timeout=5.0)
        assert not proc.is_alive(), "Child process hung past barrier timeout!"
        assert proc.exitcode != 0
        msg = cycle_queue.get(timeout=3.0)
        assert msg["timed_out_waiting_for_barrier"] is True
    finally:
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=5.0)


# ============================================================================
# 5. Lifecycle, Startup/Shutdown, and FastAPI Lifespan Integration (Scenario 15)
# ============================================================================


@pytest.mark.asyncio
async def test_scenario_15_worker_start_stop_idempotency_and_periodic_execution(
    sqlite_session_factory,
    tmp_path: Path,
):
    """Scenario 15: Worker starts cleanly, runs periodic cycles, prevents duplicate tasks,
    and stops cleanly on shutdown.
    """
    storage = ModelStorageEngine(storage_root=tmp_path / "models")
    registry = ModelRegistry(storage_engine=storage)

    async with sqlite_session_factory() as db:
        uid, did = await _seed_user_and_dataset(db)
        await db.commit()

    orphan_id = uuid.uuid4()
    storage.save_model(
        user_id=uid, dataset_id=did, model_id=orphan_id, model_object=_build_fitted_pipeline()
    )

    worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
        config=ReconcilerConfig(
            enabled=True,
            interval_seconds=0.05,
            shutdown_timeout_seconds=2.0,
        ),
    )

    try:
        task_1 = await worker.start()
        task_2 = await worker.start()  # Idempotent duplicate call
        assert task_1 is not None
        assert task_1 is task_2
        assert worker.is_running is True

        # Wait briefly for at least one periodic background cycle to execute
        for _ in range(40):
            if worker.get_status().total_cycles_run >= 1:
                break
            await asyncio.sleep(0.05)

        status = worker.get_status()
        assert status.total_cycles_run >= 1
        assert status.total_artifacts_deleted == 1
        assert not storage.artifact_exists(user_id=uid, dataset_id=did, model_id=orphan_id)
    finally:
        await worker.stop()
        await worker.stop()  # Idempotent second stop
        assert worker.is_running is False


@pytest.mark.asyncio
async def test_scenario_15_fastapi_lifespan_integration(
    sqlite_session_factory,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """Scenario 15 & 16: FastAPI `lifespan(app)` starts and stops the reconciler worker cleanly,
    and respects `settings.reconciler_enabled = False`.
    """
    from app import app, lifespan

    storage = ModelStorageEngine(storage_root=tmp_path / "lifespan_models")
    registry = ModelRegistry(storage_engine=storage)
    custom_worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
        config=ReconcilerConfig(enabled=True, interval_seconds=10.0),
    )

    orig_worker = getattr(app.state, "reconciler_worker", None)
    try:
        app.state.reconciler_worker = custom_worker
        async with lifespan(app):
            assert app.state.reconciler_worker is custom_worker
            assert custom_worker.is_running is True

        # After exiting lifespan context, worker is stopped cleanly
        assert custom_worker.is_running is False

        # Now test lifespan with settings.reconciler_enabled = False
        monkeypatch.setattr(settings, "reconciler_enabled", False)
        app.state.reconciler_worker = None
        async with lifespan(app):
            assert app.state.reconciler_worker is not None
            assert app.state.reconciler_worker.config.enabled is False
            assert app.state.reconciler_worker.is_running is False
    finally:
        app.state.reconciler_worker = orig_worker


@pytest.mark.asyncio
async def test_f01_cleanup_empty_untracked_dir_pg_lock_and_tombstone_guards(
    pg_engine: AsyncEngine,
    pg_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
):
    """Verify _cleanup_empty_untracked_dataset_dir holds PG 2001(EX, try), backs off when TX2
    holds 2001(SH), skips when tombstone or active staging exists, and deletes truly empty dirs.
    """
    storage = ModelStorageEngine(storage_root=tmp_path / "untracked_cleanup_models")
    registry = ModelRegistry(storage_engine=storage)
    worker = ModelReconcilerWorker(
        session_factory=pg_session_factory,
        storage_engine=storage,
        registry=registry,
        lock_engine=pg_engine,
    )

    uid = uuid.uuid4()
    did = uuid.uuid4()
    ds_dir = storage.storage_root / str(uid) / str(did)
    ds_dir.mkdir(parents=True, exist_ok=True)

    try:
        # 1. When another TX (e.g. TX2) holds 2001(SH), cleanup backs off cleanly
        async with pg_session_factory() as holder_db:
            await LockHelper.acquire_shared_xact_lock(
                holder_db, LockHelper.make_dataset_identity(did)
            )
            await worker._cleanup_empty_untracked_dataset_dir(
                factory=pg_session_factory, user_id=uid, dataset_id=did
            )
            assert ds_dir.is_dir()
            await holder_db.rollback()

        # 2. When a DatasetStorageTombstone exists, empty untracked cleanup skips it
        async with pg_session_factory() as ts_db:
            ts_db.add(
                DatasetStorageTombstone(
                    dataset_id=did,
                    user_id=uid,
                    dataset_storage_path=f"{uid}/{did}",
                    model_storage_path=f"{uid}/{did}",
                    models_cleared=False,
                    dataset_files_cleared=False,
                    vectors_cleared=False,
                    cache_cleared=False,
                    retry_count=0,
                )
            )
            await ts_db.commit()
        await worker._cleanup_empty_untracked_dataset_dir(
            factory=pg_session_factory, user_id=uid, dataset_id=did
        )
        assert ds_dir.is_dir()

        async with pg_session_factory() as del_ts_db:
            await del_ts_db.execute(
                text("DELETE FROM dataset_storage_tombstones WHERE dataset_id = :did"),
                {"did": did},
            )
            await del_ts_db.commit()

        # 3. When an active .tmp_*.tmp file exists, cleanup preserves directory (only_if_empty=True)
        stage_file = ds_dir / f".tmp_{uuid.uuid4()}_{'b' * 32}.tmp"
        stage_file.write_bytes(b"staging")
        await worker._cleanup_empty_untracked_dataset_dir(
            factory=pg_session_factory, user_id=uid, dataset_id=did
        )
        assert stage_file.exists() and ds_dir.is_dir()
        stage_file.unlink()

        # 4. Truly empty untracked directory is cleanly removed under 2001(EX, try)
        await worker._cleanup_empty_untracked_dataset_dir(
            factory=pg_session_factory, user_id=uid, dataset_id=did
        )
        assert not ds_dir.exists()
    finally:
        await worker.stop()
        await _cleanup_pg_test_entities(pg_session_factory, user_ids=[uid], dataset_ids=[did])


# ============================================================================
# 6. Stage 4 Verification Tests (F-02 Recovery/Safety & F-12 Lock Engine Fallback)
# ============================================================================


@pytest.mark.asyncio
async def test_f02_empty_workload_run_cycle_and_idempotency_pg(
    pg_engine: AsyncEngine,
    pg_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
):
    """F-02 Verification (Live PostgreSQL `datalens_test`):
    Empty-workload `run_cycle()` inspects `dataset_storage_tombstones` without schema errors,
    returns zero failures/tombstones/retries across repeated cycles, and leaves no advisory locks.
    """
    storage = ModelStorageEngine(storage_root=tmp_path / "empty_pg_models")
    registry = ModelRegistry(storage_engine=storage)
    dm = _build_disk_dataset_manager(tmp_path / "empty_pg_datasets")

    # Confirm datalens_test currently has no leftover incomplete tombstones from prior runs
    async with pg_session_factory() as check_db:
        pending_count = (
            await check_db.execute(
                text(
                    "SELECT COUNT(*) FROM dataset_storage_tombstones "
                    "WHERE NOT (models_cleared AND dataset_files_cleared AND vectors_cleared AND cache_cleared)"
                )
            )
        ).scalar_one()
        if pending_count != 0:
            pytest.skip(f"datalens_test contains {pending_count} pre-existing pending tombstones")

    worker = ModelReconcilerWorker(
        session_factory=pg_session_factory,
        storage_engine=storage,
        registry=registry,
        dataset_manager=dm,
        lock_engine=pg_engine,
    )

    try:
        m1 = await asyncio.wait_for(worker.run_cycle(), timeout=15.0)
        m2 = await asyncio.wait_for(worker.run_cycle(), timeout=15.0)

        for metrics in (m1, m2):
            assert metrics.completed_at is not None
            assert metrics.duration_seconds >= 0.0
            assert metrics.tombstones_inspected == 0
            assert metrics.tombstones_completed == 0
            assert metrics.datasets_inspected == 0
            assert metrics.failed_operations == 0
            assert metrics.retry_attempts == 0
            assert metrics.errors == []

        assert worker.get_status().total_cycles_run == 2
        assert worker.get_status().total_failed_operations == 0
        assert len(worker._in_process_claims) == 0

        # Verify zero advisory locks remain held in PostgreSQL
        async with pg_engine.connect() as conn:
            adv_count = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM pg_locks WHERE locktype = 'advisory'")
                )
            ).scalar_one()
            assert adv_count == 0
    finally:
        await worker.stop()


@pytest.mark.asyncio
async def test_f02_tombstone_completed_idempotency_and_invalid_path_rejection(
    sqlite_session_factory,
    tmp_path: Path,
):
    """F-02 Verification:
    1. Already-completed tombstones are NOT re-executed on subsequent cycles or direct calls.
    2. Tombstones with mismatched/cross-tenant or escaping paths fail closed without deleting
       unrelated files and without marking cleared flags True.
    """
    model_dir = tmp_path / "models_sec"
    dataset_dir = tmp_path / "datasets_sec"
    fake_vs = _FakeVectorStore()
    storage = ModelStorageEngine(storage_root=model_dir)
    registry = ModelRegistry(storage_engine=storage)
    dm = _build_disk_dataset_manager(dataset_dir, vector_store=fake_vs)

    # Part A: Already-completed tombstone must not re-run cleanup dependencies
    uid_done = uuid.uuid4()
    did_done = uuid.uuid4()
    cache_calls: List[Dict[str, Optional[str]]] = []

    def _track_cache(*, dataset_id: str, user_id: Optional[str] = None) -> None:
        cache_calls.append({"dataset_id": dataset_id, "user_id": user_id})

    async with sqlite_session_factory() as db:
        db.add(
            DatasetStorageTombstone(
                dataset_id=did_done,
                user_id=uid_done,
                dataset_storage_path=f"{uid_done}/{did_done}",
                model_storage_path=f"{uid_done}/{did_done}",
                models_cleared=True,
                dataset_files_cleared=True,
                vectors_cleared=True,
                cache_cleared=True,
                retry_count=0,
            )
        )
        await db.commit()

    worker = ModelReconcilerWorker(
        session_factory=sqlite_session_factory,
        storage_engine=storage,
        registry=registry,
        dataset_manager=dm,
        vector_store_getter=lambda: fake_vs,
        context_cache_invalidator=_track_cache,
    )

    m_done = await asyncio.wait_for(worker.run_cycle(), timeout=15.0)
    assert m_done.tombstones_inspected == 0
    assert m_done.failed_operations == 0
    assert len(fake_vs.deleted_calls) == 0
    assert len(cache_calls) == 0

    direct_res = await asyncio.wait_for(worker.process_tombstone(did_done), timeout=15.0)
    assert direct_res.completed is True
    assert len(fake_vs.deleted_calls) == 0
    assert len(cache_calls) == 0

    # Part B: Cross-tenant / mismatched storage paths in tombstone must fail closed
    uid_owner = uuid.uuid4()
    uid_victim = uuid.uuid4()
    did_bad = uuid.uuid4()
    victim_model_id = uuid.uuid4()

    # Create protected victim files under uid_victim/did_bad that must NOT be deleted
    storage.save_model(
        user_id=uid_victim,
        dataset_id=did_bad,
        model_id=victim_model_id,
        model_object=_build_fitted_pipeline(),
    )
    dm.register_dataset(
        df=pd.DataFrame({"k": [1, 2]}),
        filename="victim.csv",
        dataset_id=str(did_bad),
        user_id=str(uid_victim),
    )
    fake_vs.deleted_calls.clear()

    async with sqlite_session_factory() as db:
        db.add(
            DatasetStorageTombstone(
                dataset_id=did_bad,
                user_id=uid_owner,
                # Mismatched cross-tenant paths pointing at uid_victim instead of uid_owner
                dataset_storage_path=f"{uid_victim}/{did_bad}",
                model_storage_path=f"{uid_victim}/{did_bad}",
                models_cleared=False,
                dataset_files_cleared=False,
                vectors_cleared=True,
                cache_cleared=True,
                retry_count=0,
            )
        )
        await db.commit()

    m_bad = await asyncio.wait_for(worker.run_cycle(), timeout=15.0)
    assert m_bad.tombstones_inspected == 1
    assert m_bad.tombstones_completed == 0
    assert m_bad.failed_operations == 1

    # Victim's model artifact and dataset files must remain completely intact!
    assert storage.artifact_exists(
        user_id=uid_victim, dataset_id=did_bad, model_id=victim_model_id
    )
    assert dm.exists(str(did_bad), user_id=str(uid_victim)) is True

    # Tombstone flags for rejected steps must remain False and retry metadata recorded
    async with sqlite_session_factory() as db:
        row = (
            await db.execute(
                select(DatasetStorageTombstone).where(
                    DatasetStorageTombstone.dataset_id == did_bad
                )
            )
        ).scalar_one()
        assert row.models_cleared is False
        assert row.dataset_files_cleared is False
        assert row.retry_count == 1
        assert row.last_error is not None
        assert "StorageSecurityError" in row.last_error


@pytest.mark.asyncio
async def test_f02_cancellation_and_db_failure_do_not_mark_complete_or_leak_locks(
    pg_engine: AsyncEngine,
    pg_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
):
    """F-02 Verification (Live PostgreSQL `datalens_test`):
    1. Cancelling `process_tombstone` mid-cleanup does NOT commit partial completion and
       releases both Namespace 5001 session advisory locks and Level 2 dataset xact locks.
    2. A DB exception inside `run_cycle()` records the failure, leaks no claims/locks, and
       allows subsequent cycles to succeed.
    """
    storage = ModelStorageEngine(storage_root=tmp_path / "cancel_models")
    registry = ModelRegistry(storage_engine=storage)
    dm = _build_disk_dataset_manager(tmp_path / "cancel_datasets")

    uid = uuid.uuid4()
    did = uuid.uuid4()

    class _CancellingVectorStore:
        def delete_dataset(self, dataset_id: str, user_id: Optional[str] = None) -> bool:
            raise asyncio.CancelledError("Simulated task cancellation during cleanup")

    worker = ModelReconcilerWorker(
        session_factory=pg_session_factory,
        storage_engine=storage,
        registry=registry,
        dataset_manager=dm,
        vector_store_getter=lambda: _CancellingVectorStore(),
        lock_engine=pg_engine,
    )

    try:
        async with pg_session_factory() as db:
            db.add(
                DatasetStorageTombstone(
                    dataset_id=did,
                    user_id=uid,
                    dataset_storage_path=f"{uid}/{did}",
                    model_storage_path=f"{uid}/{did}",
                    models_cleared=False,
                    dataset_files_cleared=False,
                    vectors_cleared=False,
                    cache_cleared=False,
                    retry_count=0,
                )
            )
            await db.commit()

        with pytest.raises(asyncio.CancelledError):
            await worker.process_tombstone(did)

        # In-process claims must be empty
        assert did not in worker._in_process_claims

        # Persisted tombstone must NOT be marked cleared because the transaction rolled back
        async with pg_session_factory() as db:
            row = (
                await db.execute(
                    select(DatasetStorageTombstone).where(
                        DatasetStorageTombstone.dataset_id == did
                    )
                )
            ).scalar_one()
            assert row.models_cleared is False
            assert row.dataset_files_cleared is False
            assert row.vectors_cleared is False
            assert row.cache_cleared is False

            # Level 2 Dataset Lock (2001) must be immediately acquirable
            ds_lock = await LockHelper.try_acquire_xact_lock(
                db, LockHelper.make_dataset_identity(did), mode=LockMode.EXCLUSIVE
            )
            assert ds_lock.acquired is True
            await db.rollback()

        # Namespace 5001 Reconciler Claim Lock must be immediately acquirable on a fresh connection
        async with LockHelper.try_session_lock(
            LockHelper.make_reconciler_claim_identity(did), engine=pg_engine
        ) as handle:
            assert handle.acquired is True

        # Part B: Simulate DB discovery error inside run_cycle() and confirm recovery
        orig_discover = worker._discover_pending_tombstones

        async def _boom_discover(*args, **kwargs):
            raise RuntimeError("Simulated transient DB failure")

        worker._discover_pending_tombstones = _boom_discover  # type: ignore[method-assign]
        m_err = await asyncio.wait_for(worker.run_cycle(), timeout=15.0)
        assert m_err.failed_operations == 1
        assert any("Simulated transient DB failure" in e for e in m_err.errors)
        assert len(worker._in_process_claims) == 0

        # Restore discovery and verify clean follow-up with healthy vector store
        worker._discover_pending_tombstones = orig_discover  # type: ignore[method-assign]
        healthy_vs = _FakeVectorStore()
        worker._vector_store_getter = lambda: healthy_vs
        m_ok = await asyncio.wait_for(worker.run_cycle(ignore_backoff=True), timeout=15.0)
        assert m_ok.failed_operations == 0
        assert m_ok.tombstones_completed >= 1

        async with pg_session_factory() as verify_db:
            completed_row = (
                await verify_db.execute(
                    select(DatasetStorageTombstone).where(
                        DatasetStorageTombstone.dataset_id == did
                    )
                )
            ).scalar_one()
            assert completed_row.models_cleared is True
            assert completed_row.dataset_files_cleared is True
            assert completed_row.vectors_cleared is True
            assert completed_row.cache_cleared is True
            assert completed_row.last_error is None
    finally:
        await worker.stop()
        await _cleanup_pg_test_entities(pg_session_factory, user_ids=[uid], dataset_ids=[did])


@pytest.mark.asyncio
async def test_f12_lock_engine_bound_factory_and_fallback_async_url_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """F-12 Verification:
    1. Bound PostgreSQL session factory path creates a NullPool lock engine from `bind.url`,
       caches it lazily (created once), and disposes it on `worker.stop()`.
    2. `factory=None` fallback resolves `db_settings.async_url` (no AttributeError), creates a
       NullPool lock engine lazily once, sets `_owns_lock_engine=True`, and disposes it on `stop()`.
    3. Non-PostgreSQL or unset `db_settings.async_url` returns `None` without creating an engine.
    4. Externally supplied `lock_engine` is preserved (`_owns_lock_engine=False`) and not disposed.
    """
    from unittest.mock import AsyncMock, MagicMock
    import services.ml.reconciler as reconciler_mod

    storage = ModelStorageEngine(storage_root=tmp_path / "f12_models")
    registry = ModelRegistry(storage_engine=storage)

    created_calls: List[Dict[str, Any]] = []

    def _fake_create_async_engine(url: Any, **kwargs: Any) -> Any:
        mock_eng = MagicMock(spec=AsyncEngine)
        mock_eng.url = url
        mock_eng.dialect = MagicMock()
        mock_eng.dialect.name = "postgresql"
        mock_eng.dispose = AsyncMock()
        created_calls.append({"url": url, "kwargs": kwargs, "engine": mock_eng})
        return mock_eng

    monkeypatch.setattr(reconciler_mod, "create_async_engine", _fake_create_async_engine)

    # 1. Bound PostgreSQL session factory path unchanged
    fake_bound_engine = MagicMock(spec=AsyncEngine)
    fake_bound_engine.dialect = MagicMock()
    fake_bound_engine.dialect.name = "postgresql"
    fake_bound_engine.url = "postgresql+asyncpg://bound_user:***@localhost:5432/datalens_test"
    fake_factory = MagicMock()
    fake_factory.kw = {"bind": fake_bound_engine}

    worker_bound = ModelReconcilerWorker(
        session_factory=fake_factory,
        storage_engine=storage,
        registry=registry,
    )
    eng_1 = worker_bound._get_or_create_lock_engine(fake_factory)
    eng_2 = worker_bound._get_or_create_lock_engine(fake_factory)  # Cached; no second creation
    assert eng_1 is eng_2
    assert len(created_calls) == 1
    assert created_calls[0]["url"] == fake_bound_engine.url
    assert created_calls[0]["kwargs"].get("poolclass") is NullPool
    assert worker_bound._owns_lock_engine is True

    await worker_bound.stop()
    eng_1.dispose.assert_awaited_once()
    assert worker_bound._lock_engine is None
    assert worker_bound._owns_lock_engine is False

    # 2. factory=None fallback resolves db_settings.async_url without AttributeError
    created_calls.clear()
    fake_settings = MagicMock()
    del fake_settings.database_url  # Explicitly ensure no database_url attribute exists
    fake_settings.async_url = "postgresql+asyncpg://fallback_user:***@localhost:5432/datalens_test"
    monkeypatch.setattr(reconciler_mod, "db_settings", fake_settings)
    monkeypatch.setattr(reconciler_mod, "get_session_factory", lambda: None)

    worker_fallback = ModelReconcilerWorker(
        session_factory=None,
        storage_engine=storage,
        registry=registry,
    )
    fb_eng_1 = worker_fallback._get_or_create_lock_engine(factory=None)
    fb_eng_2 = worker_fallback._get_or_create_lock_engine(factory=None)
    assert fb_eng_1 is not None
    assert fb_eng_1 is fb_eng_2
    assert len(created_calls) == 1
    assert created_calls[0]["url"] == fake_settings.async_url
    assert created_calls[0]["kwargs"].get("poolclass") is NullPool
    assert worker_fallback._owns_lock_engine is True

    await worker_fallback.stop()
    fb_eng_1.dispose.assert_awaited_once()
    assert worker_fallback._lock_engine is None
    assert worker_fallback._owns_lock_engine is False

    # 3. Non-PostgreSQL or None db_settings.async_url returns None without engine creation
    created_calls.clear()
    for non_pg_url in (None, "sqlite+aiosqlite:///tmp/test.db"):
        fake_settings.async_url = non_pg_url
        w_none = ModelReconcilerWorker(
            session_factory=None,
            storage_engine=storage,
            registry=registry,
        )
        assert w_none._get_or_create_lock_engine(factory=None) is None
        assert w_none._owns_lock_engine is False
        assert len(created_calls) == 0

    # 4. Externally injected lock_engine is NOT disposed by stop()
    ext_engine = MagicMock(spec=AsyncEngine)
    ext_engine.dispose = AsyncMock()
    worker_ext = ModelReconcilerWorker(
        session_factory=None,
        storage_engine=storage,
        registry=registry,
        lock_engine=ext_engine,
    )
    assert worker_ext._get_or_create_lock_engine(factory=None) is ext_engine
    assert worker_ext._owns_lock_engine is False
    await worker_ext.stop()
    ext_engine.dispose.assert_not_awaited()

