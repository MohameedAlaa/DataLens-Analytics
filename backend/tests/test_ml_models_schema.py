"""Comprehensive tests for Phase 08 Mission 02 Step 2: PostgreSQL Schema & Migration.

Covers:
- Section 16.1: SQLAlchemy Model Tests (MLModel & DatasetStorageTombstone, composite FK,
  check constraints, regression & classification baselines, ModelStorageEngine integration)
- Section 16.2: Tombstone Model & Constraint Tests
- Section 16.3: Automatic Trigger & Cascade Tests (SQLite & Live PostgreSQL on datalens_test)
- Section 16.4: Storage Cleanup Security Tests (ModelStorageEngine & DiskStorageEngine)
- Section 16.5: Alembic Migration Tests (upgrade -> downgrade -> re-upgrade on datalens_test)
"""

import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import AsyncGenerator

import numpy as np
import pandas as pd
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import event, inspect, select, text
from sqlalchemy.exc import IntegrityError, DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from dataset_manager import DatasetManager, DiskStorageEngine, InMemoryStorageEngine
from db.base import Base
from db.config import DatabaseSettings, db_settings
from db.models import (
    Dataset,
    DatasetStorageTombstone,
    MLModel,
    Report,
    User,
)
from db.session import check_db_health
from services.ml.model_storage import (
    InvalidArtifactIdentifierError,
    ModelStorageEngine,
    StorageSecurityError,
)
from services.ml.predictive_engine import PredictiveEngine


# ---------------------------------------------------------------------------
# Isolated Test Database Fixtures (SQLite & Live PostgreSQL datalens_test)
# ---------------------------------------------------------------------------


def _resolve_isolated_pg_test_url() -> str:
    """Resolve isolated PostgreSQL test database URL (strictly datalens_test, never datalens_dev)."""
    explicit = os.getenv("DATABASE_TEST_URL")
    if explicit:
        if explicit.rstrip("/").endswith("/datalens_dev"):
            raise RuntimeError("Refusing to run destructive/schema tests against datalens_dev!")
        return explicit

    if db_settings.async_url and "/" in db_settings.async_url:
        base_url = db_settings.async_url.rsplit("/", 1)[0]
        return f"{base_url}/datalens_test"
    return "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"


PG_TEST_URL = _resolve_isolated_pg_test_url()


@pytest_asyncio.fixture
async def sqlite_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an in-memory SQLite AsyncSession with foreign keys and tombstone trigger enabled."""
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


def _run_alembic_command(db_url: str, action: str, revision: str) -> None:
    """Run Alembic upgrade or downgrade programmatically against db_url."""
    backend_root = Path(__file__).resolve().parent.parent
    alembic_ini = backend_root / "alembic.ini"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    # Set sqlalchemy.url and override env var temporarily for env.py
    prev_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db_url
    try:
        cfg.set_main_option("sqlalchemy.url", db_url)
        if action == "upgrade":
            command.upgrade(cfg, revision)
        elif action == "downgrade":
            command.downgrade(cfg, revision)
        else:
            raise ValueError(f"Unsupported alembic action: {action}")
    finally:
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url


@pytest_asyncio.fixture
async def pg_test_session() -> AsyncGenerator[AsyncSession, None]:
    """Ensure datalens_test is migrated to head (0004_ml_models) and yield an isolated AsyncSession."""
    assert not PG_TEST_URL.rstrip("/").endswith("/datalens_dev"), (
        "CRITICAL: PG_TEST_URL must never point to datalens_dev!"
    )
    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health["status"] != "connected":
        pytest.skip(f"Live PostgreSQL test database not reachable at {settings.safe_url}")

    # Ensure datalens_test is at head revision 0004_ml_models
    await asyncio_to_thread_alembic(settings.async_url, "upgrade", "head")

    engine = create_async_engine(settings.async_url, echo=False)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def asyncio_to_thread_alembic(db_url: str, action: str, revision: str) -> None:
    import asyncio

    await asyncio.to_thread(_run_alembic_command, db_url, action, revision)


def _sample_ml_model_kwargs(user_id: uuid.UUID, dataset_id: uuid.UUID, **overrides):
    model_id = overrides.pop("id", uuid.uuid4())
    problem_type = overrides.pop("problem_type", "regression")
    defaults = dict(
        id=model_id,
        user_id=user_id,
        dataset_id=dataset_id,
        name="Revenue Predictor v1",
        target_column="revenue",
        problem_type=problem_type,
        algorithm_name="RandomForestRegressor" if problem_type == "regression" else "RandomForestClassifier",
        status="active",
        artifact_path=f"{user_id}/{dataset_id}/{model_id}.joblib",
        artifact_size_bytes=4096,
        artifact_checksum="a" * 64,
        metrics={"r2": 0.91, "rmse": 12.4, "mae": 8.1} if problem_type == "regression" else {"accuracy": 0.94, "f1": 0.93},
        feature_schema={
            "price": {"type": "numeric", "median": 50.0, "min": 10.0, "max": 200.0},
            "segment": {"type": "categorical", "mode": "Enterprise", "categories": ["SMB", "Enterprise"]},
        },
        selected_features=["price", "segment"],
        feature_drivers=[
            {"feature": "price", "importance": 0.72},
            {"feature": "segment", "importance": 0.28},
        ],
        baseline_scenario={"price": 50.0, "segment": "Enterprise"},
        baseline_prediction=1250.5 if problem_type == "regression" else None,
        baseline_predicted_class=None if problem_type == "regression" else "HighValue",
        baseline_probabilities=None if problem_type == "regression" else {"HighValue": 0.82, "LowValue": 0.18},
        training_metadata={"train_rows": 160, "test_rows": 40, "dropped_rows": 0},
        idempotency_key=None,
        request_fingerprint=None,
    )
    defaults.update(overrides)
    return defaults


# ---------------------------------------------------------------------------
# 16.1 SQLAlchemy Model & Ownership Constraint Tests
# ---------------------------------------------------------------------------


def test_ml_model_and_tombstone_metadata_columns():
    """Verify MLModel and DatasetStorageTombstone table schemas, UUID types, and nullability."""
    ml_table = Base.metadata.tables["ml_models"]
    tomb_table = Base.metadata.tables["dataset_storage_tombstones"]
    ds_table = Base.metadata.tables["datasets"]

    # Check uq_datasets_user_id_id on datasets
    ds_uq_names = {c.name for c in ds_table.constraints if getattr(c, "name", None)}
    assert "uq_datasets_user_id_id" in ds_uq_names

    # Check MLModel required columns & nullability
    assert ml_table.c.id.nullable is False
    assert ml_table.c.user_id.nullable is False
    assert ml_table.c.dataset_id.nullable is False
    assert ml_table.c.artifact_path.nullable is False
    assert ml_table.c.artifact_size_bytes.nullable is False
    assert ml_table.c.artifact_checksum.nullable is False
    assert ml_table.c.metrics.nullable is False
    assert ml_table.c.feature_schema.nullable is False
    assert ml_table.c.selected_features.nullable is False
    assert ml_table.c.feature_drivers.nullable is True
    assert ml_table.c.baseline_scenario.nullable is True
    assert ml_table.c.training_metadata.nullable is True
    assert ml_table.c.baseline_prediction.nullable is True
    assert ml_table.c.baseline_predicted_class.nullable is True
    assert ml_table.c.baseline_probabilities.nullable is True
    assert ml_table.c.idempotency_key.nullable is True
    assert ml_table.c.request_fingerprint.nullable is True

    # Check composite FK fk_ml_models_user_dataset_datasets
    fk_names = {fk.name for fk in ml_table.foreign_key_constraints}
    assert "fk_ml_models_user_id_users" in fk_names
    assert "fk_ml_models_user_dataset_datasets" in fk_names

    # Check DatasetStorageTombstone columns & nullability
    assert tomb_table.c.dataset_id.nullable is False
    assert tomb_table.c.user_id.nullable is True  # Nullable for legacy Phase 01 datasets
    assert tomb_table.c.dataset_storage_path.nullable is False
    assert tomb_table.c.model_storage_path.nullable is True  # NULL for legacy Phase 01 datasets
    assert tomb_table.c.dataset_files_cleared.nullable is False
    assert tomb_table.c.models_cleared.nullable is False
    assert tomb_table.c.vectors_cleared.nullable is False
    assert tomb_table.c.cache_cleared.nullable is False
    assert len(tomb_table.foreign_key_constraints) == 0  # Must NOT have FK to users or datasets


@pytest.mark.asyncio
async def test_ml_model_regression_and_classification_persistence_sqlite(sqlite_session: AsyncSession):
    """Verify MLModel persists both regression and classification baseline structures and aliases."""
    user = User(email="ml_owner@datalens.ai")
    sqlite_session.add(user)
    await sqlite_session.flush()

    ds = Dataset(user_id=user.id, filename="metrics.csv", file_size_bytes=1024)
    sqlite_session.add(ds)
    await sqlite_session.commit()

    # 1. Regression model
    reg_model = MLModel(
        **_sample_ml_model_kwargs(
            user.id,
            ds.id,
            problem_type="regression",
            idempotency_key="idem-reg-001",
            request_fingerprint="b" * 64,
        )
    )
    sqlite_session.add(reg_model)

    # 2. Classification model using property/init aliases (task_type, model_type, feature_importance, sha256_checksum)
    clf_id = uuid.uuid4()
    clf_kwargs = _sample_ml_model_kwargs(
        user.id,
        ds.id,
        id=clf_id,
        problem_type="classification",
        idempotency_key="idem-clf-001",
    )
    del clf_kwargs["problem_type"]
    del clf_kwargs["algorithm_name"]
    del clf_kwargs["feature_drivers"]
    del clf_kwargs["artifact_checksum"]
    clf_model = MLModel(
        **clf_kwargs,
        task_type="classification",
        model_type="RandomForestClassifier",
        feature_importance=[{"feature": "price", "importance": 0.65}],
        sha256_checksum="c" * 64,
    )
    sqlite_session.add(clf_model)
    await sqlite_session.commit()

    fetched_reg = await sqlite_session.get(MLModel, reg_model.id)
    assert fetched_reg is not None
    assert fetched_reg.problem_type == "regression"
    assert fetched_reg.task_type == "regression"
    assert fetched_reg.baseline_prediction == 1250.5
    assert fetched_reg.baseline_predicted_class is None
    assert fetched_reg.baseline_probabilities is None

    fetched_clf = await sqlite_session.get(MLModel, clf_model.id)
    assert fetched_clf is not None
    assert fetched_clf.problem_type == "classification"
    assert fetched_clf.model_type == "RandomForestClassifier"
    assert fetched_clf.sha256_checksum == "c" * 64
    assert fetched_clf.feature_importance == [{"feature": "price", "importance": 0.65}]
    assert fetched_clf.baseline_prediction is None
    assert fetched_clf.baseline_predicted_class == "HighValue"
    assert fetched_clf.baseline_probabilities == {"HighValue": 0.82, "LowValue": 0.18}


@pytest.mark.asyncio
async def test_ml_model_composite_fk_blocks_cross_tenant_and_unowned_datasets_sqlite(
    sqlite_session: AsyncSession,
):
    """Composite FK (user_id, dataset_id) -> datasets(user_id, id) must block cross-tenant and legacy unowned datasets."""
    user_a = User(email="user_a@datalens.ai")
    user_b = User(email="user_b@datalens.ai")
    sqlite_session.add_all([user_a, user_b])
    await sqlite_session.flush()

    ds_a = Dataset(user_id=user_a.id, filename="a.csv", file_size_bytes=512)
    ds_legacy = Dataset(user_id=None, filename="legacy.csv", file_size_bytes=512)
    sqlite_session.add_all([ds_a, ds_legacy])
    await sqlite_session.commit()

    user_a_id = user_a.id
    user_b_id = user_b.id
    ds_a_id = ds_a.id
    ds_legacy_id = ds_legacy.id

    # Attempt 1: User B tries to attach an MLModel to User A's dataset
    cross_tenant_model = MLModel(**_sample_ml_model_kwargs(user_b_id, ds_a_id))
    sqlite_session.add(cross_tenant_model)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Attempt 2: User A tries to attach an MLModel to an unowned legacy dataset (datasets.user_id IS NULL)
    unowned_ds_model = MLModel(**_sample_ml_model_kwargs(user_a_id, ds_legacy_id))
    sqlite_session.add(unowned_ds_model)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Attempt 3: NULL user_id or NULL dataset_id on MLModel is rejected by NOT NULL
    null_user_model = MLModel(**_sample_ml_model_kwargs(None, ds_a_id))  # type: ignore[arg-type]
    sqlite_session.add(null_user_model)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()


@pytest.mark.asyncio
async def test_ml_model_check_constraints_and_idempotency_sqlite(sqlite_session: AsyncSession):
    """Verify MLModel check constraints and tenant-scoped idempotency constraint."""
    user = User(email="constraints@datalens.ai")
    sqlite_session.add(user)
    await sqlite_session.flush()
    ds = Dataset(user_id=user.id, filename="c.csv", file_size_bytes=100)
    sqlite_session.add(ds)
    await sqlite_session.commit()

    user_id = user.id
    ds_id = ds.id

    # Invalid status
    m_bad_status = MLModel(**_sample_ml_model_kwargs(user_id, ds_id, status="invalid_status"))
    sqlite_session.add(m_bad_status)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Invalid problem_type
    m_bad_prob = MLModel(**_sample_ml_model_kwargs(user_id, ds_id, problem_type="clustering"))
    sqlite_session.add(m_bad_prob)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Invalid checksum length
    m_bad_hash = MLModel(**_sample_ml_model_kwargs(user_id, ds_id, artifact_checksum="short"))
    sqlite_session.add(m_bad_hash)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Invalid artifact_path (traversal / absolute)
    m_bad_path = MLModel(**_sample_ml_model_kwargs(user_id, ds_id, artifact_path="../escape.joblib"))
    sqlite_session.add(m_bad_path)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Invalid artifact_size_bytes <= 0
    m_bad_size = MLModel(**_sample_ml_model_kwargs(user_id, ds_id, artifact_size_bytes=0))
    sqlite_session.add(m_bad_size)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Duplicate (user_id, dataset_id, idempotency_key) rejected
    m1 = MLModel(**_sample_ml_model_kwargs(user_id, ds_id, idempotency_key="req-123"))
    sqlite_session.add(m1)
    await sqlite_session.commit()

    m2 = MLModel(**_sample_ml_model_kwargs(user_id, ds_id, idempotency_key="req-123"))
    sqlite_session.add(m2)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # Multiple NULL idempotency_keys for the same (user_id, dataset_id) are allowed
    m_null_1 = MLModel(**_sample_ml_model_kwargs(user_id, ds_id, idempotency_key=None))
    m_null_2 = MLModel(**_sample_ml_model_kwargs(user_id, ds_id, idempotency_key=None))
    sqlite_session.add_all([m_null_1, m_null_2])
    await sqlite_session.commit()


@pytest.mark.asyncio
async def test_dataset_storage_tombstone_check_constraints_and_legacy_lifecycle(
    sqlite_session: AsyncSession,
):
    """Verify DatasetStorageTombstone check constraints for owned vs legacy unowned datasets."""
    user = User(email="tomb_constraints@datalens.ai")
    sqlite_session.add(user)
    await sqlite_session.flush()

    user_id = user.id
    ds_owned_id = uuid.uuid4()
    ds_legacy_id = uuid.uuid4()

    # 1. Valid owned tombstone: user_id != NULL, model_storage_path != NULL, cache_cleared starts False
    t_owned = DatasetStorageTombstone(
        dataset_id=ds_owned_id,
        user_id=user_id,
        dataset_storage_path=f"{user_id}/{ds_owned_id}",
        model_storage_path=f"{user_id}/{ds_owned_id}",
        models_cleared=False,
        dataset_files_cleared=False,
        vectors_cleared=False,
        cache_cleared=False,
        retry_count=0,
    )
    sqlite_session.add(t_owned)
    await sqlite_session.commit()

    # 2. Valid legacy tombstone: user_id == NULL, model_storage_path == NULL, models_cleared == True, cache_cleared starts False
    t_legacy = DatasetStorageTombstone(
        dataset_id=ds_legacy_id,
        user_id=None,
        dataset_storage_path=f"{ds_legacy_id}",
        model_storage_path=None,
        models_cleared=True,
        dataset_files_cleared=False,
        vectors_cleared=False,
        cache_cleared=False,
        retry_count=0,
    )
    sqlite_session.add(t_legacy)
    await sqlite_session.commit()

    # 3. Simulate reconciler clearing legacy cache: cache_cleared becomes True (must remain valid!)
    t_legacy.cache_cleared = True
    await sqlite_session.commit()
    t_leg_refreshed = await sqlite_session.get(DatasetStorageTombstone, ds_legacy_id)
    assert t_leg_refreshed is not None
    assert t_leg_refreshed.cache_cleared is True
    assert t_leg_refreshed.models_cleared is True

    # 4. Invalid legacy tombstone: models_cleared == False when user_id == NULL violates ck_dataset_storage_tombstones_legacy_coherence
    t_legacy_invalid_models = DatasetStorageTombstone(
        dataset_id=uuid.uuid4(),
        user_id=None,
        dataset_storage_path="leg-bad-models",
        model_storage_path=None,
        models_cleared=False,  # Violates legacy coherence (legacy has no models to clear)
    )
    sqlite_session.add(t_legacy_invalid_models)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # 5. Invalid legacy tombstone: non-null model_storage_path when user_id == NULL
    t_legacy_invalid_path = DatasetStorageTombstone(
        dataset_id=uuid.uuid4(),
        user_id=None,
        dataset_storage_path="leg-bad-path",
        model_storage_path="some/model/path",
        models_cleared=True,
    )
    sqlite_session.add(t_legacy_invalid_path)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # 6. Invalid owned tombstone: NULL model_storage_path when user_id != NULL
    t_owned_invalid_path = DatasetStorageTombstone(
        dataset_id=uuid.uuid4(),
        user_id=user_id,
        dataset_storage_path=f"{user_id}/ds",
        model_storage_path=None,  # Violates owned coherence
        models_cleared=False,
    )
    sqlite_session.add(t_owned_invalid_path)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # 7. Invalid retry_count < 0
    t_bad_retry = DatasetStorageTombstone(
        dataset_id=uuid.uuid4(),
        user_id=user_id,
        dataset_storage_path=f"{user_id}/ds2",
        model_storage_path=f"{user_id}/ds2",
        retry_count=-1,
    )
    sqlite_session.add(t_bad_retry)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    # 8. Path traversal / absolute path rejected by ck_dataset_storage_tombstones_paths_relative
    t_traversal = DatasetStorageTombstone(
        dataset_id=uuid.uuid4(),
        user_id=user_id,
        dataset_storage_path="/etc/passwd",
        model_storage_path=f"{user_id}/ds3",
    )
    sqlite_session.add(t_traversal)
    with pytest.raises(IntegrityError):
        await sqlite_session.commit()
    await sqlite_session.rollback()


@pytest.mark.asyncio
async def test_ml_model_integration_with_predictive_engine_and_model_storage(
    sqlite_session: AsyncSession, tmp_path: Path
):
    """Train a real PredictiveEngine pipeline, persist with ModelStorageEngine, save MLModel metadata, and reload."""
    user = User(email="pipeline_e2e@datalens.ai")
    sqlite_session.add(user)
    await sqlite_session.flush()
    ds = Dataset(user_id=user.id, filename="housing.csv", file_size_bytes=4096)
    sqlite_session.add(ds)
    await sqlite_session.commit()

    rng = np.random.default_rng(42)
    df = pd.DataFrame(
        {
            "sqft": rng.uniform(800, 3500, size=60),
            "rooms": rng.integers(2, 7, size=60).astype(float),
            "neighborhood": rng.choice(["North", "South", "East"], size=60),
            "price": rng.uniform(150_000, 650_000, size=60),
        }
    )

    train_res = PredictiveEngine.train_and_evaluate(
        df=df,
        target_column="price",
        problem_type="regression",
        random_state=42,
    )
    assert train_res.fitted_pipeline is not None

    storage = ModelStorageEngine(storage_root=tmp_path / "models")
    model_uuid = uuid.uuid4()
    artifact_meta = storage.save_model(
        user_id=user.id,
        dataset_id=ds.id,
        model_id=model_uuid,
        model_object=train_res.fitted_pipeline,
    )

    ml_row = MLModel(
        id=model_uuid,
        user_id=user.id,
        dataset_id=ds.id,
        name="Housing Price Model",
        target_column=train_res.target_column,
        problem_type=train_res.problem_type,
        algorithm_name=train_res.best_algorithm_name,
        status="active",
        artifact_path=artifact_meta.relative_path,
        artifact_size_bytes=artifact_meta.size_bytes,
        artifact_checksum=artifact_meta.sha256_checksum,
        metrics=train_res.test_metrics,
        feature_schema=train_res.feature_schema,
        selected_features=train_res.selected_features,
        feature_drivers=[d.model_dump() for d in train_res.feature_drivers],
        baseline_scenario=train_res.baseline_scenario,
        baseline_prediction=train_res.baseline_prediction,
        baseline_predicted_class=train_res.baseline_predicted_class,
        baseline_probabilities=train_res.baseline_probabilities,
        training_metadata={
            "total_training_rows": train_res.total_training_rows,
            "train_split_rows": train_res.train_split_rows,
            "test_split_rows": train_res.test_split_rows,
            "cv_folds_used": train_res.cv_folds_used,
        },
        idempotency_key="train-housing-v1",
        request_fingerprint="f" * 64,
    )
    sqlite_session.add(ml_row)
    await sqlite_session.commit()

    persisted = await sqlite_session.get(MLModel, model_uuid)
    assert persisted is not None
    assert persisted.artifact_path == f"{user.id}/{ds.id}/{model_uuid}.joblib"

    loaded_pipeline = storage.load_model(
        user_id=persisted.user_id,
        dataset_id=persisted.dataset_id,
        model_id=persisted.id,
        expected_checksum=persisted.artifact_checksum,
    )
    scenario = {"sqft": 2100.0, "rooms": 4.0, "neighborhood": "North"}
    orig_pred = PredictiveEngine.predict_single(
        fitted_pipeline=train_res.fitted_pipeline,
        feature_schema=persisted.feature_schema,
        input_features=scenario,
        problem_type=persisted.problem_type,
    )
    reloaded_pred = PredictiveEngine.predict_single(
        fitted_pipeline=loaded_pipeline,
        feature_schema=persisted.feature_schema,
        input_features=scenario,
        problem_type=persisted.problem_type,
    )
    assert reloaded_pred.predicted_value == pytest.approx(orig_pred.predicted_value, rel=1e-9)


# ---------------------------------------------------------------------------
# 16.2 & 16.3 SQLite Tombstone Trigger & Cascade Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sqlite_trigger_direct_owned_and_legacy_dataset_deletion(
    sqlite_session: AsyncSession,
):
    """Verify AFTER DELETE trigger on SQLite for both owned and legacy unowned datasets."""
    user = User(email="tomb_sqlite@datalens.ai")
    sqlite_session.add(user)
    await sqlite_session.flush()

    ds_owned = Dataset(user_id=user.id, filename="owned.csv", file_size_bytes=200)
    ds_legacy = Dataset(user_id=None, filename="legacy_phase01.csv", file_size_bytes=300)
    sqlite_session.add_all([ds_owned, ds_legacy])
    await sqlite_session.flush()

    m_owned = MLModel(**_sample_ml_model_kwargs(user.id, ds_owned.id))
    sqlite_session.add(m_owned)
    await sqlite_session.commit()

    owned_id = ds_owned.id
    legacy_id = ds_legacy.id
    model_id = m_owned.id

    # Delete owned dataset and legacy dataset
    await sqlite_session.delete(ds_owned)
    await sqlite_session.delete(ds_legacy)
    await sqlite_session.commit()

    # MLModel row must be cascade-deleted
    assert await sqlite_session.get(MLModel, model_id) is None

    # Verify owned dataset tombstone
    tomb_owned = await sqlite_session.get(DatasetStorageTombstone, owned_id)
    assert tomb_owned is not None
    assert tomb_owned.user_id == user.id
    assert tomb_owned.dataset_storage_path == f"{user.id}/{owned_id}"
    assert tomb_owned.model_storage_path == f"{user.id}/{owned_id}"
    assert tomb_owned.parquet_cleared is False
    assert tomb_owned.models_cleared is False
    assert tomb_owned.vectors_cleared is False
    assert tomb_owned.cache_cleared is False
    assert tomb_owned.retry_count == 0
    assert tomb_owned.last_error is None

    # Verify legacy unowned dataset tombstone
    tomb_legacy = await sqlite_session.get(DatasetStorageTombstone, legacy_id)
    assert tomb_legacy is not None
    assert tomb_legacy.user_id is None
    assert tomb_legacy.dataset_storage_path == f"{legacy_id}"
    assert tomb_legacy.model_storage_path is None
    assert tomb_legacy.parquet_cleared is False
    assert tomb_legacy.models_cleared is True
    assert tomb_legacy.vectors_cleared is False
    assert tomb_legacy.cache_cleared is False
    assert tomb_legacy.retry_count == 0


@pytest.mark.asyncio
async def test_sqlite_trigger_user_deletion_cascade_and_rollback(
    sqlite_session: AsyncSession,
):
    """Verify user deletion cascades to multiple datasets + models and records surviving tombstones, and rollback removes tombstones."""
    user = User(email="cascade_user@datalens.ai")
    user_empty = User(email="empty_user@datalens.ai")
    sqlite_session.add_all([user, user_empty])
    await sqlite_session.flush()

    ds1 = Dataset(user_id=user.id, filename="d1.csv", file_size_bytes=100)
    ds2 = Dataset(user_id=user.id, filename="d2.csv", file_size_bytes=200)
    ds_legacy = Dataset(user_id=None, filename="unowned.csv", file_size_bytes=150)
    sqlite_session.add_all([ds1, ds2, ds_legacy])
    await sqlite_session.flush()

    m1 = MLModel(**_sample_ml_model_kwargs(user.id, ds1.id))
    sqlite_session.add(m1)
    await sqlite_session.commit()

    user_id = user.id
    ds1_id, ds2_id, legacy_id = ds1.id, ds2.id, ds_legacy.id

    # Delete user with no datasets -> succeeds cleanly
    await sqlite_session.delete(user_empty)
    await sqlite_session.commit()

    # Delete user with 2 datasets -> cascades to ds1, ds2, m1 and creates 2 tombstones
    await sqlite_session.delete(user)
    await sqlite_session.commit()

    t1 = await sqlite_session.get(DatasetStorageTombstone, ds1_id)
    t2 = await sqlite_session.get(DatasetStorageTombstone, ds2_id)
    assert t1 is not None and t1.user_id == user_id
    assert t2 is not None and t2.user_id == user_id
    # Legacy unowned dataset must remain untouched
    assert await sqlite_session.get(Dataset, legacy_id) is not None
    assert await sqlite_session.get(DatasetStorageTombstone, legacy_id) is None

    # Test transaction rollback: deleting ds_legacy then rolling back must not leave a tombstone
    await sqlite_session.delete(ds_legacy)
    await sqlite_session.flush()
    await sqlite_session.rollback()

    assert await sqlite_session.get(Dataset, legacy_id) is not None
    assert await sqlite_session.get(DatasetStorageTombstone, legacy_id) is None


@pytest.mark.asyncio
async def test_sqlite_trigger_preexisting_matching_and_conflicting_tombstones(
    sqlite_session: AsyncSession,
):
    """Verify pre-existing matching tombstone preserves progress, while conflicting tombstone fails closed and rolls back."""
    user_a = User(email="match_a@datalens.ai")
    user_b = User(email="conflict_b@datalens.ai")
    sqlite_session.add_all([user_a, user_b])
    await sqlite_session.flush()

    ds_match = Dataset(user_id=user_a.id, filename="match.csv", file_size_bytes=100)
    ds_conflict = Dataset(user_id=user_a.id, filename="conflict.csv", file_size_bytes=100)
    sqlite_session.add_all([ds_match, ds_conflict])
    await sqlite_session.commit()

    user_a_id = user_a.id
    user_b_id = user_b.id
    ds_match_id = ds_match.id
    ds_conflict_id = ds_conflict.id

    # 1. Pre-insert a matching tombstone with partial cleanup progress and retry history
    pre_matching = DatasetStorageTombstone(
        dataset_id=ds_match_id,
        user_id=user_a_id,
        dataset_storage_path=f"{user_a_id}/{ds_match_id}",
        model_storage_path=f"{user_a_id}/{ds_match_id}",
        parquet_cleared=True,
        models_cleared=True,
        vectors_cleared=False,
        cache_cleared=False,
        retry_count=4,
        last_error="ChromaDB transient timeout",
    )
    # 2. Pre-insert a conflicting tombstone (wrong user_id owner)
    pre_conflicting = DatasetStorageTombstone(
        dataset_id=ds_conflict_id,
        user_id=user_b_id,
        dataset_storage_path=f"{user_b_id}/{ds_conflict_id}",
        model_storage_path=f"{user_b_id}/{ds_conflict_id}",
        parquet_cleared=True,
        models_cleared=False,
        vectors_cleared=False,
        cache_cleared=False,
        retry_count=2,
        last_error="prior error",
    )
    sqlite_session.add_all([pre_matching, pre_conflicting])
    await sqlite_session.commit()

    # Deleting ds_match succeeds and preserves completed flags, retry_count, and last_error
    await sqlite_session.delete(ds_match)
    await sqlite_session.commit()

    sqlite_session.expire_all()
    t_match = await sqlite_session.get(DatasetStorageTombstone, ds_match_id)
    assert t_match is not None
    assert t_match.parquet_cleared is True
    assert t_match.models_cleared is True
    assert t_match.vectors_cleared is False
    assert t_match.retry_count == 4
    assert t_match.last_error == "ChromaDB transient timeout"

    # Deleting ds_conflict MUST fail closed (ABORT) and roll back the dataset deletion
    await sqlite_session.delete(ds_conflict)
    with pytest.raises((IntegrityError, DBAPIError)):
        await sqlite_session.commit()
    await sqlite_session.rollback()

    sqlite_session.expire_all()
    # Dataset ds_conflict must still exist in the database!
    surviving_ds = await sqlite_session.get(Dataset, ds_conflict_id)
    assert surviving_ds is not None
    # Conflicting tombstone must not have been overwritten
    surviving_tomb = await sqlite_session.get(DatasetStorageTombstone, ds_conflict_id)
    assert surviving_tomb is not None
    assert surviving_tomb.user_id == user_b_id
    assert surviving_tomb.parquet_cleared is True
    assert surviving_tomb.retry_count == 2


# ---------------------------------------------------------------------------
# 16.3 & 16.5 Live PostgreSQL Migration, Trigger, and Constraint Tests (datalens_test)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_live_pg_alembic_upgrade_downgrade_reupgrade():
    """Verify 0004_ml_models upgrade -> downgrade to 0003 -> re-upgrade to 0004 on datalens_test."""
    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health["status"] != "connected":
        pytest.skip(f"Live PostgreSQL not reachable at {settings.safe_url}")

    # Ensure clean 0004_ml_models schema by downgrading to 0003 first if already at 0004
    await asyncio_to_thread_alembic(settings.async_url, "downgrade", "0003_reports_and_items")
    # 1. Upgrade to 0004_ml_models
    await asyncio_to_thread_alembic(settings.async_url, "upgrade", "0004_ml_models")

    engine = create_async_engine(settings.async_url, echo=False)
    try:
        async with engine.connect() as conn:
            # Verify tables, trigger, and function exist
            res_tables = await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename IN ('ml_models', 'dataset_storage_tombstones')"
                )
            )
            found_tables = {r[0] for r in res_tables.fetchall()}
            assert found_tables == {"ml_models", "dataset_storage_tombstones"}

            res_trig = await conn.execute(
                text(
                    "SELECT tgname FROM pg_trigger WHERE tgname = 'trg_datasets_record_storage_tombstone'"
                )
            )
            assert res_trig.scalar_one_or_none() == "trg_datasets_record_storage_tombstone"

            res_fn = await conn.execute(
                text(
                    "SELECT proname FROM pg_proc WHERE proname = 'fn_record_dataset_storage_tombstone'"
                )
            )
            assert res_fn.scalar_one_or_none() == "fn_record_dataset_storage_tombstone"

        # Insert baseline user + dataset before downgrade to verify data preservation
        user_id = uuid.uuid4()
        ds_id = uuid.uuid4()
        async with engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO users (id, email, is_active, is_verified) VALUES (:uid, :email, true, false)"),
                {"uid": user_id, "email": f"mig_{user_id.hex[:8]}@datalens.ai"},
            )
            await conn.execute(
                text(
                    "INSERT INTO datasets (id, user_id, filename, file_size_bytes, row_count, column_count) "
                    "VALUES (:did, :uid, 'mig.csv', 128, 10, 2)"
                ),
                {"did": ds_id, "uid": user_id},
            )

        # 2. Downgrade to 0003_reports_and_items
        await asyncio_to_thread_alembic(settings.async_url, "downgrade", "0003_reports_and_items")

        async with engine.connect() as conn:
            res_tables_after = await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename IN ('ml_models', 'dataset_storage_tombstones')"
                )
            )
            assert res_tables_after.fetchall() == []

            res_trig_after = await conn.execute(
                text(
                    "SELECT tgname FROM pg_trigger WHERE tgname = 'trg_datasets_record_storage_tombstone'"
                )
            )
            assert res_trig_after.scalar_one_or_none() is None

            res_fn_after = await conn.execute(
                text(
                    "SELECT proname FROM pg_proc WHERE proname = 'fn_record_dataset_storage_tombstone'"
                )
            )
            assert res_fn_after.scalar_one_or_none() is None

            # Verify pre-existing dataset row survived downgrade
            res_ds = await conn.execute(
                text("SELECT id FROM datasets WHERE id = :did"), {"did": ds_id}
            )
            assert res_ds.scalar_one_or_none() == ds_id

        # 3. Re-upgrade to head (0004_ml_models)
        await asyncio_to_thread_alembic(settings.async_url, "upgrade", "head")

        async with engine.begin() as conn:
            # Clean up test user & tombstone
            await conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})
            await conn.execute(
                text("DELETE FROM dataset_storage_tombstones WHERE dataset_id = :did"),
                {"did": ds_id},
            )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_pg_triggers_cascades_and_conflicts(pg_test_session: AsyncSession):
    """Verify PostgreSQL AFTER DELETE trigger, user cascade, legacy datasets, conflict rollback, and composite FK on datalens_test."""
    created_user_ids = []
    created_dataset_ids = []

    try:
        user_a = User(email=f"pg_a_{uuid.uuid4().hex[:8]}@datalens.ai")
        user_b = User(email=f"pg_b_{uuid.uuid4().hex[:8]}@datalens.ai")
        pg_test_session.add_all([user_a, user_b])
        await pg_test_session.flush()
        created_user_ids.extend([user_a.id, user_b.id])

        ds_a1 = Dataset(user_id=user_a.id, filename="pg_a1.csv", file_size_bytes=512)
        ds_a2 = Dataset(user_id=user_a.id, filename="pg_a2.csv", file_size_bytes=1024)
        ds_legacy = Dataset(user_id=None, filename="pg_legacy.csv", file_size_bytes=256)
        ds_conflict = Dataset(user_id=user_b.id, filename="pg_conflict.csv", file_size_bytes=256)
        pg_test_session.add_all([ds_a1, ds_a2, ds_legacy, ds_conflict])
        await pg_test_session.flush()
        created_dataset_ids.extend([ds_a1.id, ds_a2.id, ds_legacy.id, ds_conflict.id])

        # Verify composite FK rejects cross-tenant MLModel on PostgreSQL
        bad_cross_model = MLModel(**_sample_ml_model_kwargs(user_b.id, ds_a1.id))
        pg_test_session.add(bad_cross_model)
        with pytest.raises(IntegrityError):
            await pg_test_session.commit()
        await pg_test_session.rollback()

        # Re-add entities after rollback
        user_a = User(email=f"pg_a_{uuid.uuid4().hex[:8]}@datalens.ai")
        user_b = User(email=f"pg_b_{uuid.uuid4().hex[:8]}@datalens.ai")
        pg_test_session.add_all([user_a, user_b])
        await pg_test_session.flush()
        created_user_ids.extend([user_a.id, user_b.id])

        ds_a1 = Dataset(user_id=user_a.id, filename="pg_a1.csv", file_size_bytes=512)
        ds_a2 = Dataset(user_id=user_a.id, filename="pg_a2.csv", file_size_bytes=1024)
        ds_legacy = Dataset(user_id=None, filename="pg_legacy.csv", file_size_bytes=256)
        ds_conflict = Dataset(user_id=user_b.id, filename="pg_conflict.csv", file_size_bytes=256)
        pg_test_session.add_all([ds_a1, ds_a2, ds_legacy, ds_conflict])
        await pg_test_session.flush()
        created_dataset_ids.extend([ds_a1.id, ds_a2.id, ds_legacy.id, ds_conflict.id])

        model_a1 = MLModel(
            **_sample_ml_model_kwargs(user_a.id, ds_a1.id, idempotency_key="pg-idem-1")
        )
        pg_test_session.add(model_a1)
        await pg_test_session.commit()

        # Pre-seed matching tombstone for ds_a2 with partial progress
        tomb_a2_pre = DatasetStorageTombstone(
            dataset_id=ds_a2.id,
            user_id=user_a.id,
            dataset_storage_path=f"{user_a.id}/{ds_a2.id}",
            model_storage_path=f"{user_a.id}/{ds_a2.id}",
            parquet_cleared=True,
            models_cleared=False,
            vectors_cleared=True,
            cache_cleared=False,
            retry_count=5,
            last_error="worker restart",
        )
        # Pre-seed conflicting tombstone for ds_conflict (wrong user_id)
        tomb_conflict_pre = DatasetStorageTombstone(
            dataset_id=ds_conflict.id,
            user_id=user_a.id,  # Conflicts with ds_conflict.user_id == user_b.id
            dataset_storage_path=f"{user_a.id}/{ds_conflict.id}",
            model_storage_path=f"{user_a.id}/{ds_conflict.id}",
            parquet_cleared=True,
            models_cleared=True,
            vectors_cleared=False,
            cache_cleared=False,
            retry_count=1,
            last_error="conflict test",
        )
        pg_test_session.add_all([tomb_a2_pre, tomb_conflict_pre])
        await pg_test_session.commit()

        user_a_id = user_a.id
        ds_a1_id, ds_a2_id, ds_legacy_id, ds_conflict_id = (
            ds_a1.id,
            ds_a2.id,
            ds_legacy.id,
            ds_conflict.id,
        )
        model_a1_id = model_a1.id

        # 1. Delete user_a -> cascades to ds_a1, ds_a2, and model_a1
        await pg_test_session.delete(user_a)
        await pg_test_session.commit()
        pg_test_session.expire_all()

        assert await pg_test_session.get(MLModel, model_a1_id) is None

        t_a1 = await pg_test_session.get(DatasetStorageTombstone, ds_a1_id)
        assert t_a1 is not None
        assert t_a1.user_id == user_a_id
        assert t_a1.dataset_storage_path == f"{user_a_id}/{ds_a1_id}"
        assert t_a1.model_storage_path == f"{user_a_id}/{ds_a1_id}"
        assert t_a1.models_cleared is False

        t_a2 = await pg_test_session.get(DatasetStorageTombstone, ds_a2_id)
        assert t_a2 is not None
        assert t_a2.parquet_cleared is True
        assert t_a2.vectors_cleared is True
        assert t_a2.models_cleared is False
        assert t_a2.retry_count == 5
        assert t_a2.last_error == "worker restart"

        # 2. Delete legacy unowned dataset -> creates root tombstone with models_cleared = True
        await pg_test_session.delete(ds_legacy)
        await pg_test_session.commit()
        pg_test_session.expire_all()

        t_leg = await pg_test_session.get(DatasetStorageTombstone, ds_legacy_id)
        assert t_leg is not None
        assert t_leg.user_id is None
        assert t_leg.dataset_storage_path == f"{ds_legacy_id}"
        assert t_leg.model_storage_path is None
        assert t_leg.models_cleared is True
        assert t_leg.parquet_cleared is False
        assert t_leg.vectors_cleared is False
        assert t_leg.cache_cleared is False
        assert t_leg.retry_count == 0

        # 3. Attempt to delete ds_conflict with conflicting pre-existing tombstone -> MUST RAISE & ROLLBACK
        await pg_test_session.delete(ds_conflict)
        with pytest.raises((IntegrityError, DBAPIError)):
            await pg_test_session.commit()
        await pg_test_session.rollback()
        pg_test_session.expire_all()

        # Verify ds_conflict was NOT deleted and conflicting tombstone was NOT overwritten
        assert await pg_test_session.get(Dataset, ds_conflict_id) is not None
        t_conf_after = await pg_test_session.get(DatasetStorageTombstone, ds_conflict_id)
        assert t_conf_after is not None
        assert t_conf_after.user_id == user_a_id
        assert t_conf_after.parquet_cleared is True

    finally:
        await pg_test_session.rollback()
        if created_dataset_ids:
            await pg_test_session.execute(
                text("DELETE FROM dataset_storage_tombstones WHERE dataset_id = ANY(:dids)"),
                {"dids": created_dataset_ids},
            )
            await pg_test_session.execute(
                text("DELETE FROM datasets WHERE id = ANY(:dids)"),
                {"dids": created_dataset_ids},
            )
            await pg_test_session.execute(
                text("DELETE FROM dataset_storage_tombstones WHERE dataset_id = ANY(:dids)"),
                {"dids": created_dataset_ids},
            )
        if created_user_ids:
            await pg_test_session.execute(
                text("DELETE FROM users WHERE id = ANY(:uids)"),
                {"uids": created_user_ids},
            )
        await pg_test_session.commit()


# ---------------------------------------------------------------------------
# 16.4 Storage Cleanup Security Tests (ModelStorageEngine & DiskStorageEngine)
# ---------------------------------------------------------------------------


def _try_create_symlink_or_junction(target: Path, link_path: Path, is_dir: bool = True) -> bool:
    """Create a symlink or Windows junction (mklink /J) for testing symlink/reparse defenses."""
    try:
        os.symlink(str(target), str(link_path), target_is_directory=is_dir)
        return True
    except OSError:
        if os.name == "nt" and is_dir and target.is_dir():
            res = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_path), str(target)],
                capture_output=True,
                text=True,
                check=False,
            )
            return res.returncode == 0
        return False


def test_model_storage_delete_dataset_models_directory_lifecycle_and_security(tmp_path: Path):
    """Verify ModelStorageEngine.delete_dataset_models_directory handles cleanup, idempotency, path mismatch, and symlinks/junctions."""
    storage_root = tmp_path / "models"
    storage = ModelStorageEngine(storage_root=storage_root)

    user_id = uuid.uuid4()
    dataset_id = uuid.uuid4()
    m1_id = uuid.uuid4()
    m2_id = uuid.uuid4()

    rng = np.random.default_rng(7)
    df = pd.DataFrame({"x": rng.normal(size=60), "y": rng.normal(size=60)})
    train_res = PredictiveEngine.train_and_evaluate(
        df=df,
        target_column="y",
        problem_type="regression",
        random_state=42,
    )
    pipeline = train_res.fitted_pipeline

    storage.save_model(user_id=user_id, dataset_id=dataset_id, model_id=m1_id, model_object=pipeline)
    storage.save_model(user_id=user_id, dataset_id=dataset_id, model_id=m2_id, model_object=pipeline)

    dataset_dir = storage_root / str(user_id) / str(dataset_id)
    assert dataset_dir.is_dir()

    # 1. Mismatched expected_relative_path must raise StorageSecurityError without deleting files
    with pytest.raises(StorageSecurityError):
        storage.delete_dataset_models_directory(
            user_id=user_id,
            dataset_id=dataset_id,
            expected_relative_path=f"{user_id}/{uuid.uuid4()}",
        )
    assert storage.artifact_exists(user_id=user_id, dataset_id=dataset_id, model_id=m1_id)

    # 2. Unexpected subdirectory inside dataset_dir must raise StorageSecurityError and preserve directory
    rogue_subdir = dataset_dir / "unexpected_dir"
    rogue_subdir.mkdir()
    with pytest.raises(StorageSecurityError):
        storage.delete_dataset_models_directory(user_id=user_id, dataset_id=dataset_id)
    assert dataset_dir.is_dir()
    assert storage.artifact_exists(user_id=user_id, dataset_id=dataset_id, model_id=m1_id)
    rogue_subdir.rmdir()

    # 3. Valid cleanup removes all model artifacts and the dataset directory
    deleted = storage.delete_dataset_models_directory(
        user_id=user_id,
        dataset_id=dataset_id,
        expected_relative_path=f"{user_id}/{dataset_id}",
    )
    assert deleted is True
    assert not dataset_dir.exists()

    # 4. Repeated cleanup is idempotent and returns False
    assert (
        storage.delete_dataset_models_directory(
            user_id=user_id,
            dataset_id=dataset_id,
            expected_relative_path=f"{user_id}/{dataset_id}",
        )
        is False
    )

    # 5. Symlink or Windows junction at dataset_dir must raise StorageSecurityError and NOT delete target
    external_victim = tmp_path / "external_victim"
    external_victim.mkdir()
    victim_file = external_victim / f"{uuid.uuid4()}.joblib"
    victim_file.write_bytes(b"precious external data")

    linked_ds_id = uuid.uuid4()
    link_path = storage_root / str(user_id) / str(linked_ds_id)
    if _try_create_symlink_or_junction(external_victim, link_path, is_dir=True):
        with pytest.raises(StorageSecurityError):
            storage.delete_dataset_models_directory(
                user_id=user_id,
                dataset_id=linked_ds_id,
            )
        assert victim_file.is_file()


def test_disk_storage_engine_cleanup_owned_legacy_and_security(tmp_path: Path):
    """Verify DiskStorageEngine and DatasetManager cleanup_dataset_files for owned, legacy unowned, and symlink/junction attacks."""
    ds_root = tmp_path / "datasets"
    disk = DiskStorageEngine(storage_dir=ds_root)
    mgr = DatasetManager(engine=disk)

    user_id = str(uuid.uuid4())
    owned_ds_id = str(uuid.uuid4())
    legacy_ds_id = str(uuid.uuid4())

    df = pd.DataFrame({"col_a": [1, 2, 3], "col_b": ["x", "y", "z"]})

    # 1. Register owned dataset and verify normal operations remain intact
    mgr.register_dataset(df, "owned.csv", dataset_id=owned_ds_id, user_id=user_id)
    assert mgr.exists(owned_ds_id, user_id=user_id)
    assert mgr.get_dataset(owned_ds_id, user_id=user_id) is not None
    assert mgr.get_metadata(owned_ds_id, user_id=user_id)["filename"] == "owned.csv"

    # 2. Store legacy unowned dataset (user_id=None) in root
    disk.store(legacy_ds_id, df, {"dataset_id": legacy_ds_id, "filename": "legacy.csv"}, user_id=None)
    assert (ds_root / f"{legacy_ds_id}.parquet").is_file()
    assert (ds_root / f"{legacy_ds_id}.meta.json").is_file()
    assert legacy_ds_id in mgr.list_unowned_quarantined_datasets_internal()

    # 3. Mismatched expected_relative_path must raise StorageSecurityError
    with pytest.raises(StorageSecurityError):
        mgr.cleanup_dataset_files(
            dataset_id=owned_ds_id,
            user_id=user_id,
            expected_relative_path=f"{user_id}/wrong_id",
        )
    assert mgr.exists(owned_ds_id, user_id=user_id)

    # 4. Unowned legacy cleanup (user_id=None) on an owned root file must raise StorageSecurityError
    root_owned_id = str(uuid.uuid4())
    (ds_root / f"{root_owned_id}.parquet").write_bytes(b"PAR1")
    (ds_root / f"{root_owned_id}.meta.json").write_text(
        f'{{"dataset_id": "{root_owned_id}", "user_id": "{user_id}"}}',
        encoding="utf-8",
    )
    with pytest.raises(StorageSecurityError):
        mgr.cleanup_dataset_files(
            dataset_id=root_owned_id,
            user_id=None,
            expected_relative_path=root_owned_id,
        )
    assert (ds_root / f"{root_owned_id}.parquet").is_file()

    # 5. Clean up owned dataset files (including any .tmp_* / .bak_* siblings)
    user_dir = ds_root / user_id
    (user_dir / f"{owned_ds_id}.parquet.tmp_abc").write_bytes(b"staging")
    assert (
        mgr.cleanup_dataset_files(
            dataset_id=owned_ds_id,
            user_id=user_id,
            expected_relative_path=f"{user_id}/{owned_ds_id}",
        )
        is True
    )
    assert not (user_dir / f"{owned_ds_id}.parquet").exists()
    assert not (user_dir / f"{owned_ds_id}.meta.json").exists()
    assert not (user_dir / f"{owned_ds_id}.parquet.tmp_abc").exists()

    # Repeated cleanup is idempotent and returns True when verified absent
    assert (
        mgr.cleanup_dataset_files(
            dataset_id=owned_ds_id,
            user_id=user_id,
            expected_relative_path=f"{user_id}/{owned_ds_id}",
        )
        is True
    )

    # 6. Clean up legacy unowned dataset (user_id=None)
    assert (
        mgr.cleanup_dataset_files(
            dataset_id=legacy_ds_id,
            user_id=None,
            expected_relative_path=legacy_ds_id,
        )
        is True
    )
    assert not (ds_root / f"{legacy_ds_id}.parquet").exists()
    assert not (ds_root / f"{legacy_ds_id}.meta.json").exists()

    # 7. Symlink / junction defense on user_dir in DiskStorageEngine
    external_dir = tmp_path / "external_datasets"
    external_dir.mkdir()
    victim_parquet = external_dir / f"{owned_ds_id}.parquet"
    victim_parquet.write_bytes(b"do not delete")

    symlink_user_id = str(uuid.uuid4())
    symlink_user_dir = ds_root / symlink_user_id
    if _try_create_symlink_or_junction(external_dir, symlink_user_dir, is_dir=True):
        with pytest.raises(StorageSecurityError):
            mgr.cleanup_dataset_files(
                dataset_id=owned_ds_id,
                user_id=symlink_user_id,
                expected_relative_path=f"{symlink_user_id}/{owned_ds_id}",
            )
        assert victim_parquet.is_file()

