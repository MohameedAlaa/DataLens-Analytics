"""Comprehensive unit and live PostgreSQL integration tests for ModelRegistry (Step 3.2).

Covers:
- Section 1: Unit Tests:
  - Input and UUID validation.
  - ProblemType normalization.
  - TrainingEngineResult data contract extraction.
  - Caller-owned transaction preservation (no commit/rollback/close).
  - Post-commit artifact unlinking helper and error handling.
- Section 2: Live PostgreSQL Integration Tests on `datalens_test`:
  - Test 1: Full End-to-End Registration & Verified Pipeline Loading.
  - Test 2: Idempotent Registration Replay (Same Key & Fingerprint).
  - Test 3: Idempotency Conflict Detection (Mismatched Fingerprint).
  - Test 4: Dataset Existence & Multi-Tenant Ownership Gate.
  - Test 5: Model Slot Conflict vs. Atomic Slot Replacement.
  - Test 6: Model ID Uniqueness Gate.
  - Test 7: Artifact Integrity Verification (Pre-Deserialization SHA-256 Check).
  - Test 8: Two-Phase Deletion (In-Transaction DB Delete + Post-Commit Artifact Unlinking).
  - Test 9: Deletion Rollback Preserves Artifact and Database Record.
  - Test 10: Metadata Listing & Multi-Tenant Access Gate.
  - Test 11: Lifecycle Status Transitions (Active -> Archived / Corrupted) & Load Guard.
  - Test 12: Concurrent Slot Registration Serialization without Deadlocks.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Tuple
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import numpy as np
import pandas as pd
import pytest
import pytest_asyncio
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from db.config import DatabaseSettings, db_settings
from db.models import Dataset, MLModel, User
from db.session import check_db_health
from services.ml import (
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    DatasetAccessDeniedError,
    DatasetNotFoundError,
    FeatureDriver,
    IdempotencyConflictError,
    InvalidArtifactIdentifierError,
    ModelAlreadyExistsError,
    ModelDeletionReceipt,
    ModelNotFoundError,
    ModelRegistry,
    ModelRegistryError,
    ModelSlotConflictError,
    ModelStatusError,
    ModelStorageEngine,
    ModelStorageError,
    ProblemType,
    TrainingEngineResult,
)


# ---------------------------------------------------------------------------
# Database Isolation Gate: Strictly datalens_test, NEVER datalens_dev
# ---------------------------------------------------------------------------


def _resolve_isolated_pg_test_url() -> str:
    """Resolve isolated PostgreSQL test database URL (strictly datalens_test, never datalens_dev)."""
    explicit = os.getenv("DATABASE_TEST_URL")
    if explicit:
        if explicit.rstrip("/").endswith("/datalens_dev"):
            raise RuntimeError("CRITICAL: Refusing to run tests against datalens_dev!")
        return explicit

    if db_settings.async_url and "/" in db_settings.async_url:
        base_url = db_settings.async_url.rsplit("/", 1)[0]
        return f"{base_url}/datalens_test"
    return "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"


PG_TEST_URL = _resolve_isolated_pg_test_url()


# ---------------------------------------------------------------------------
# Shared Test Fixtures
# ---------------------------------------------------------------------------


def make_fitted_test_pipeline() -> Pipeline:
    """Create and fit a lightweight scikit-learn Pipeline conforming to DataLens constraints."""
    pipeline = Pipeline(
        [
            ("preprocessor", ColumnTransformer([("num", StandardScaler(), ["feature_1", "feature_2"])])),
            ("estimator", Ridge(alpha=1.0, random_state=42)),
        ]
    )
    df = pd.DataFrame(
        {
            "feature_1": [10.0, 20.0, 30.0, 40.0, 50.0],
            "feature_2": [100.0, 200.0, 300.0, 400.0, 500.0],
        }
    )
    y = np.array([15.0, 25.0, 35.0, 45.0, 55.0])
    pipeline.fit(df, y)
    return pipeline


@pytest.fixture
def storage_engine(tmp_path: Path) -> ModelStorageEngine:
    """Yield a ModelStorageEngine rooted in an isolated ephemeral directory."""
    return ModelStorageEngine(storage_root=tmp_path / "models")


@pytest.fixture
def registry(storage_engine: ModelStorageEngine) -> ModelRegistry:
    """Yield a ModelRegistry initialized with the isolated storage engine."""
    return ModelRegistry(storage_engine=storage_engine)


@pytest_asyncio.fixture
async def pg_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an isolated AsyncSession connected to datalens_test."""
    assert not PG_TEST_URL.rstrip("/").endswith("/datalens_dev"), (
        "CRITICAL: PG_TEST_URL must never point to datalens_dev!"
    )
    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health["status"] != "connected":
        pytest.skip(f"Live PostgreSQL test database not reachable at {settings.safe_url}")

    engine = create_async_engine(
        settings.async_url,
        pool_size=5,
        max_overflow=10,
        pool_pre_ping=True,
        echo=False,
    )
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def create_test_user_and_dataset(
    db: AsyncSession,
    *,
    user_email_prefix: str = "reg_test_user",
    filename: str = "test_data.csv",
) -> Tuple[User, Dataset]:
    """Helper to insert an authenticated User and Dataset into datalens_test."""
    unique_suffix = uuid.uuid4().hex[:8]
    user = User(
        id=uuid.uuid4(),
        email=f"{user_email_prefix}_{unique_suffix}@datalens.internal",
        full_name="Registry Test User",
        password_hash="mock_hash",
        role="user",
        is_active=True,
        is_verified=True,
    )
    db.add(user)
    await db.flush()

    dataset = Dataset(
        id=uuid.uuid4(),
        user_id=user.id,
        filename=filename,
        storage_path=f"{user.id}/{filename}",
        file_size_bytes=1024,
    )
    db.add(dataset)
    await db.flush()
    await db.commit()
    return user, dataset


# ===========================================================================
# SECTION 1: UNIT TESTS
# ===========================================================================


class TestModelRegistryUnit:
    """Unit tests for ModelRegistry input validation, schema mapping, and transaction rules."""

    @pytest.mark.asyncio
    async def test_01_validation_rejects_missing_mandatory_fields(
        self, registry: ModelRegistry
    ) -> None:
        """Verify that register_model validates presence of target_column, algorithm_name, etc."""
        mock_db = AsyncMock(spec=AsyncSession)
        uid = str(uuid.uuid4())
        did = str(uuid.uuid4())
        mid = str(uuid.uuid4())

        with pytest.raises(ValueError, match="target_column is required"):
            await registry.register_model(
                mock_db,
                user_id=uid,
                dataset_id=did,
                model_id=mid,
                target_column="",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.8},
                feature_schema={"f1": "numeric"},
            )

        with pytest.raises(ValueError, match="algorithm_name is required"):
            await registry.register_model(
                mock_db,
                user_id=uid,
                dataset_id=did,
                model_id=mid,
                target_column="target",
                algorithm_name="",
                problem_type="regression",
                metrics={"r2": 0.8},
                feature_schema={"f1": "numeric"},
            )

        with pytest.raises(ValueError, match="problem_type is required"):
            await registry.register_model(
                mock_db,
                user_id=uid,
                dataset_id=did,
                model_id=mid,
                target_column="target",
                algorithm_name="Ridge",
                problem_type=None,  # type: ignore[arg-type]
                metrics={"r2": 0.8},
                feature_schema={"f1": "numeric"},
            )

    @pytest.mark.asyncio
    async def test_02_validation_rejects_malformed_uuids(
        self, registry: ModelRegistry
    ) -> None:
        """Verify that user_id, dataset_id, and model_id require canonical UUID format."""
        mock_db = AsyncMock(spec=AsyncSession)
        valid_uuid = str(uuid.uuid4())

        with pytest.raises(InvalidArtifactIdentifierError):
            await registry.register_model(
                mock_db,
                user_id="invalid-not-uuid",
                dataset_id=valid_uuid,
                model_id=valid_uuid,
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.9},
                feature_schema={"f1": "numeric"},
            )

        with pytest.raises(InvalidArtifactIdentifierError):
            await registry.get_model(
                mock_db,
                user_id=valid_uuid,
                model_id="malformed_id",
            )

    def test_03_problem_type_normalization(self, registry: ModelRegistry) -> None:
        """Verify normalization of str and ProblemType enum into canonical lowercase string."""
        from services.ml.registry import _normalize_problem_type

        assert _normalize_problem_type("regression") == "regression"
        assert _normalize_problem_type("CLASSIFICATION") == "classification"
        assert _normalize_problem_type(ProblemType.REGRESSION) == "regression"
        assert _normalize_problem_type(ProblemType.CLASSIFICATION) == "classification"

        with pytest.raises(ValueError, match="Unsupported problem_type"):
            _normalize_problem_type("clustering")

    @pytest.mark.asyncio
    async def test_04_training_result_extraction(
        self, registry: ModelRegistry, tmp_path: Path
    ) -> None:
        """Verify that training_result properly populates all fields during registration."""
        pipeline = make_fitted_test_pipeline()
        training_result = TrainingEngineResult(
            target_column="target",
            problem_type="regression",
            selected_features=["feature_1", "feature_2"],
            best_algorithm_name="Ridge",
            fitted_pipeline=pipeline,
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            baseline_scenario={"feature_1": 30.0, "feature_2": 300.0},
            baseline_prediction=35.0,
            candidates=[],
            test_metrics={"r2": 0.95, "rmse": 1.2},
            feature_drivers=[
                FeatureDriver(feature="feature_1", importance_percentage=70.0, raw_score=0.7),
                FeatureDriver(feature="feature_2", importance_percentage=30.0, raw_score=0.3),
            ],
            total_training_rows=100,
            train_split_rows=80,
            test_split_rows=20,
            cv_folds_used=5,
            warnings=["Mild multicollinearity detected"],
        )

        mock_db = AsyncMock(spec=AsyncSession)
        uid = str(uuid.uuid4())
        did = str(uuid.uuid4())
        mid = str(uuid.uuid4())

        # Mock lock acquisitions and dataset existence checks
        mock_ds_res = MagicMock()
        mock_ds_row = Dataset(id=uuid.UUID(did), user_id=uuid.UUID(uid), filename="t.csv")
        mock_ds_res.scalar_one_or_none.return_value = mock_ds_row

        mock_slot_res = MagicMock()
        mock_slot_res.scalar_one_or_none.return_value = None

        mock_mid_res = MagicMock()
        mock_mid_res.scalar_one_or_none.return_value = None

        mock_db.execute.side_effect = [
            # 1. Dataset lock
            MagicMock(scalar=MagicMock(return_value=True)),
            # 2. Dataset query
            mock_ds_res,
            # 3. Slot lock
            MagicMock(scalar=MagicMock(return_value=True)),
            # 4. Slot query
            mock_slot_res,
            # 5. Model ID lock
            MagicMock(scalar=MagicMock(return_value=True)),
            # 6. Model ID query
            mock_mid_res,
        ]

        model = await registry.register_model(
            mock_db,
            user_id=uid,
            dataset_id=did,
            model_id=mid,
            training_result=training_result,
        )

        assert model.target_column == "target"
        assert model.algorithm_name == "Ridge"
        assert model.problem_type == "regression"
        assert model.metrics == {"r2": 0.95, "rmse": 1.2}
        assert model.baseline_prediction == 35.0
        assert model.status == "active"
        assert len(model.selected_features) == 2
        assert mock_db.flush.called
        assert not mock_db.commit.called

    @pytest.mark.asyncio
    async def test_05_caller_owned_session_never_committed_or_rolled_back(
        self, registry: ModelRegistry
    ) -> None:
        """Verify the critical architectural invariant: ModelRegistry NEVER calls commit() or rollback()."""
        mock_db = AsyncMock(spec=AsyncSession)
        uid = str(uuid.uuid4())
        did = str(uuid.uuid4())
        mid = str(uuid.uuid4())

        # Mock queries for delete_model_record
        mock_model = MLModel(
            id=uuid.UUID(mid),
            user_id=uuid.UUID(uid),
            dataset_id=uuid.UUID(did),
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            status="active",
            artifact_path=f"{uid}/{did}/{mid}.joblib",
            artifact_size_bytes=1024,
            artifact_checksum="a" * 64,
            metrics={"r2": 0.9},
            feature_schema={"f1": "numeric"},
        )
        mock_res = MagicMock()
        mock_res.scalar_one_or_none.return_value = mock_model

        mock_db.execute.side_effect = [
            # Lock Level 2
            MagicMock(scalar=MagicMock(return_value=True)),
            # Lock Level 4
            MagicMock(scalar=MagicMock(return_value=True)),
            # Select model
            mock_res,
        ]

        receipt = await registry.delete_model_record(
            mock_db,
            user_id=uid,
            model_id=mid,
            dataset_id=did,
        )

        assert receipt.model_id == mid
        assert mock_db.delete.called
        assert mock_db.flush.called
        assert not mock_db.commit.called
        assert not mock_db.rollback.called

    @pytest.mark.asyncio
    async def test_06_delete_model_artifact_post_commit_handles_missing_file(
        self, registry: ModelRegistry
    ) -> None:
        """Verify that delete_model_artifact_post_commit gracefully returns False when file is absent."""
        uid = str(uuid.uuid4())
        did = str(uuid.uuid4())
        mid = str(uuid.uuid4())

        receipt = ModelDeletionReceipt(
            user_id=uid,
            dataset_id=did,
            model_id=mid,
            artifact_path=f"{uid}/{did}/{mid}.joblib",
            artifact_checksum="a" * 64,
            deleted_at=datetime.now(timezone.utc),
        )

        mock_db = AsyncMock(spec=AsyncSession)
        no_row_res = MagicMock()
        no_row_res.scalar_one_or_none.return_value = None
        mock_db.execute.side_effect = [
            MagicMock(scalar=MagicMock(return_value=True)),
            MagicMock(scalar=MagicMock(return_value=True)),
            no_row_res,
            MagicMock(scalar=MagicMock(return_value=True)),
            MagicMock(scalar=MagicMock(return_value=True)),
            no_row_res,
        ]

        # File does not exist yet: ignore_missing=True returns False without error
        assert await registry.delete_model_artifact_post_commit(mock_db, receipt, ignore_missing=True) is False

        # With ignore_missing=False, raises ArtifactNotFoundError
        with pytest.raises(ArtifactNotFoundError):
            await registry.delete_model_artifact_post_commit(mock_db, receipt, ignore_missing=False)


# ===========================================================================
# SECTION 2: LIVE POSTGRESQL INTEGRATION TESTS (datalens_test)
# ===========================================================================


class TestModelRegistryPostgresIntegration:
    """Live PostgreSQL integration tests verifying ModelRegistry contracts on datalens_test."""

    @pytest.mark.asyncio
    async def test_01_successful_end_to_end_model_registration_and_pipeline_load(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Register a fitted model pipeline, commit, verify in DB and filesystem, and load back."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        # Register model
        ml_model = await registry.register_model(
            pg_session,
            user_id=user.id,
            dataset_id=dataset.id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.98, "rmse": 0.5},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
            baseline_scenario={"feature_1": 20.0, "feature_2": 200.0},
            baseline_prediction=25.0,
        )
        assert ml_model.status == "active"
        assert ml_model.artifact_size_bytes > 0
        assert len(ml_model.artifact_checksum) == 64

        # Caller commits the transaction
        await pg_session.commit()

        # Verify filesystem artifact exists
        assert registry.storage_engine.artifact_exists(
            user_id=str(user.id), dataset_id=str(dataset.id), model_id=mid
        ) is True

        # Load pipeline and verify inference output matches original fitted pipeline
        loaded_pipeline = await registry.load_model_pipeline(
            pg_session,
            user_id=user.id,
            model_id=mid,
            dataset_id=dataset.id,
        )
        test_df = pd.DataFrame({"feature_1": [25.0], "feature_2": [250.0]})
        orig_pred = pipeline.predict(test_df)
        loaded_pred = loaded_pipeline.predict(test_df)
        np.testing.assert_allclose(loaded_pred, orig_pred, rtol=1e-5)

    @pytest.mark.asyncio
    async def test_02_idempotent_registration_same_key_and_fingerprint(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify that idempotent re-registration returns existing model without duplicate insert."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())
        idem_key = "idemp-train-run-42"
        fingerprint = "sha256-req-fingerprint-abc"

        # First registration
        m1 = await registry.register_model(
            pg_session,
            user_id=user.id,
            dataset_id=dataset.id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.98},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
            idempotency_key=idem_key,
            request_fingerprint=fingerprint,
        )
        await pg_session.commit()

        # Second registration with new model_id but SAME idempotency_key and fingerprint
        new_mid = str(uuid.uuid4())
        m2 = await registry.register_model(
            pg_session,
            user_id=user.id,
            dataset_id=dataset.id,
            model_id=new_mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.98},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
            idempotency_key=idem_key,
            request_fingerprint=fingerprint,
        )
        await pg_session.commit()

        # Both returned records reference the original model ID
        assert str(m2.id).lower() == str(m1.id).lower()
        assert str(m2.id).lower() == mid.lower()

    @pytest.mark.asyncio
    async def test_03_idempotency_conflict_with_different_fingerprint(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify that reusing idempotency_key with mismatched request_fingerprint raises IdempotencyConflictError."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())
        idem_key = "idemp-unique-job-99"

        # First registration with fingerprint A
        await registry.register_model(
            pg_session,
            user_id=user.id,
            dataset_id=dataset.id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.98},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
            idempotency_key=idem_key,
            request_fingerprint="fingerprint_alpha",
        )
        await pg_session.commit()

        # Second attempt with same key but fingerprint B raises conflict
        with pytest.raises(IdempotencyConflictError, match="different request fingerprint"):
            await registry.register_model(
                pg_session,
                user_id=user.id,
                dataset_id=dataset.id,
                model_id=str(uuid.uuid4()),
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.98},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
                idempotency_key=idem_key,
                request_fingerprint="fingerprint_beta",
            )
        await pg_session.rollback()

    @pytest.mark.asyncio
    async def test_04_dataset_existence_and_ownership_gate(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify that register_model enforces dataset existence and cross-tenant isolation."""
        user_a, dataset_a = await create_test_user_and_dataset(pg_session, user_email_prefix="user_a")
        user_b, _ = await create_test_user_and_dataset(pg_session, user_email_prefix="user_b")
        user_a_id = user_a.id
        user_b_id = user_b.id
        dataset_a_id = dataset_a.id
        pipeline = make_fitted_test_pipeline()

        # 1. Non-existent dataset ID
        non_existent_did = str(uuid.uuid4())
        with pytest.raises(DatasetNotFoundError, match="does not exist"):
            await registry.register_model(
                pg_session,
                user_id=user_a_id,
                dataset_id=non_existent_did,
                model_id=str(uuid.uuid4()),
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.98},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
            )
        await pg_session.rollback()

        # 2. User B attempts to attach a model to User A's dataset
        with pytest.raises(DatasetAccessDeniedError, match="does not own dataset"):
            await registry.register_model(
                pg_session,
                user_id=user_b_id,
                dataset_id=dataset_a_id,
                model_id=str(uuid.uuid4()),
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.98},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
            )
        await pg_session.rollback()

    @pytest.mark.asyncio
    async def test_05_slot_conflict_and_atomic_replacement(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify that duplicate active models in same slot conflict unless replace_existing_slot=True."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        user_id = user.id
        dataset_id = dataset.id
        pipeline = make_fitted_test_pipeline()
        mid1 = str(uuid.uuid4())
        mid2 = str(uuid.uuid4())
        mid3 = str(uuid.uuid4())

        # Register model 1 in slot (sales, Ridge)
        m1 = await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid1,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.90},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        # Registering model 2 in same slot with replace_existing_slot=False raises ModelSlotConflictError
        with pytest.raises(ModelSlotConflictError, match="An active model already exists for slot"):
            await registry.register_model(
                pg_session,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=mid2,
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.92},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
                replace_existing_slot=False,
            )
        await pg_session.rollback()

        # Registering model 3 with replace_existing_slot=True archives model 1
        m3 = await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid3,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.95},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
            replace_existing_slot=True,
        )
        await pg_session.commit()

        # Verify m1 is now archived and m3 is active
        refreshed_m1 = await registry.get_model(pg_session, user_id=user_id, model_id=mid1)
        assert refreshed_m1.status == "archived"
        assert m3.status == "active"

    @pytest.mark.asyncio
    async def test_06_duplicate_model_id_rejection(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify that registering an already existing model_id raises ModelAlreadyExistsError."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        await registry.register_model(
            pg_session,
            user_id=user.id,
            dataset_id=dataset.id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.90},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        # Attempt to register with the same model_id
        with pytest.raises(ModelAlreadyExistsError, match="already exists"):
            await registry.register_model(
                pg_session,
                user_id=user.id,
                dataset_id=dataset.id,
                model_id=mid,
                target_column="different_target",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.91},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
            )
        await pg_session.rollback()

    @pytest.mark.asyncio
    async def test_07_artifact_integrity_verification_on_load(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify that tampered or corrupted filesystem artifacts fail SHA-256 pre-verification on load."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        await registry.register_model(
            pg_session,
            user_id=user.id,
            dataset_id=dataset.id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.90},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        # Tamper with the artifact bytes on disk
        artifact_file = (
            registry.storage_engine.storage_root
            / str(user.id)
            / str(dataset.id)
            / f"{mid}.joblib"
        )
        assert artifact_file.exists()
        with open(artifact_file, "r+b") as fh:
            fh.write(b"CORRUPTED_BYTES_INJECTION")

        # Loading the pipeline must raise ArtifactIntegrityError before deserialization
        with pytest.raises(ArtifactIntegrityError, match="SHA-256 checksum mismatch"):
            await registry.load_model_pipeline(
                pg_session,
                user_id=user.id,
                model_id=mid,
                dataset_id=dataset.id,
            )

    @pytest.mark.asyncio
    async def test_08_two_phase_deletion_in_transaction_delete_plus_post_commit_cleanup(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify two-phase deletion: DB record deleted in transaction, file unlinked only post-commit."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        await registry.register_model(
            pg_session,
            user_id=user.id,
            dataset_id=dataset.id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.90},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        # Artifact exists on disk
        assert registry.storage_engine.artifact_exists(
            user_id=str(user.id), dataset_id=str(dataset.id), model_id=mid
        ) is True

        # Phase 1: In-transaction deletion of the database record
        receipt = await registry.delete_model_record(
            pg_session,
            user_id=user.id,
            model_id=mid,
            dataset_id=dataset.id,
        )
        assert receipt.model_id == mid

        # Crucial Invariant: File MUST STILL exist on disk before commit
        assert registry.storage_engine.artifact_exists(
            user_id=str(user.id), dataset_id=str(dataset.id), model_id=mid
        ) is True

        # Caller commits the transaction
        await pg_session.commit()

        # Database record is gone
        with pytest.raises(ModelNotFoundError):
            await registry.get_model(pg_session, user_id=user.id, model_id=mid)

        # Phase 2: Post-commit artifact unlinking under PG advisory coordination
        deleted = await registry.delete_model_artifact_post_commit(pg_session, receipt)
        await pg_session.commit()
        assert deleted is True

        # File is now verified gone from disk
        assert registry.storage_engine.artifact_exists(
            user_id=str(user.id), dataset_id=str(dataset.id), model_id=mid
        ) is False

    @pytest.mark.asyncio
    async def test_09_deletion_rollback_preserves_artifact_and_db_record(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify that rolling back delete_model_record preserves both DB record and physical artifact."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        user_id = user.id
        dataset_id = dataset.id
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.90},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        # In-transaction delete
        await registry.delete_model_record(
            pg_session,
            user_id=user_id,
            model_id=mid,
            dataset_id=dataset_id,
        )

        # Roll back!
        await pg_session.rollback()

        # DB record still exists
        model = await registry.get_model(pg_session, user_id=user_id, model_id=mid)
        assert model is not None
        assert model.status == "active"

        # Physical artifact still exists
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid
        ) is True

    @pytest.mark.asyncio
    async def test_10_metadata_listing_and_filtering(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify list_models filtering by status, target_column, and algorithm without disk artifact loading."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        user_id = user.id
        dataset_id = dataset.id
        pipeline = make_fitted_test_pipeline()

        # Register model 1 (active, target='sales', algo='Ridge')
        await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=str(uuid.uuid4()),
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.90},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        # Register model 2 (archived, target='sales', algo='Ridge')
        m2 = await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=str(uuid.uuid4()),
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.95},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
            replace_existing_slot=True,  # archives model 1
        )
        await pg_session.commit()

        # Register model 3 (active, target='profit', algo='Ridge')
        await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=str(uuid.uuid4()),
            target_column="profit",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.88},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        # List active only
        active_models = await registry.list_models(
            pg_session, user_id=user_id, dataset_id=dataset_id, status="active"
        )
        assert len(active_models) == 2

        # List all statuses (status=None)
        all_models = await registry.list_models(
            pg_session, user_id=user_id, dataset_id=dataset_id, status=None
        )
        assert len(all_models) == 3

        # Filter by target_column
        profit_models = await registry.list_models(
            pg_session, user_id=user_id, dataset_id=dataset_id, target_column="profit"
        )
        assert len(profit_models) == 1
        assert profit_models[0].target_column == "profit"

    @pytest.mark.asyncio
    async def test_11_lifecycle_status_transitions_and_load_guard(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify archive_model, mark_model_corrupted, and load guard on inactive models."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        user_id = user.id
        dataset_id = dataset.id
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.90},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        # Archive model
        archived = await registry.archive_model(pg_session, user_id=user_id, model_id=mid)
        assert archived.status == "archived"
        await pg_session.commit()

        # Attempt to load pipeline on archived model raises ModelStatusError
        with pytest.raises(ModelStatusError, match="status is 'archived'"):
            await registry.load_model_pipeline(pg_session, user_id=user_id, model_id=mid)

        # Mark model corrupted
        corrupted = await registry.mark_model_corrupted(
            pg_session,
            user_id=user_id,
            model_id=mid,
            error_message="Manual integrity check failed",
        )
        assert corrupted.status == "corrupted"
        await pg_session.commit()

        # Attempt to load pipeline on corrupted model raises ModelStatusError
        with pytest.raises(ModelStatusError, match="status is 'corrupted'"):
            await registry.load_model_pipeline(pg_session, user_id=user_id, model_id=mid)

    @pytest.mark.asyncio
    async def test_12_concurrent_slot_registration_serialization(
        self, registry: ModelRegistry
    ) -> None:
        """Verify that two concurrent tasks registering in the same slot serialize via advisory locks."""
        settings = DatabaseSettings(database_url=PG_TEST_URL)
        engine = create_async_engine(settings.async_url, pool_size=5, max_overflow=5)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as session:
            user, dataset = await create_test_user_and_dataset(session)

        pipeline = make_fitted_test_pipeline()
        mid1 = str(uuid.uuid4())
        mid2 = str(uuid.uuid4())

        results = []

        async def worker(worker_mid: str) -> None:
            async with factory() as worker_session:
                try:
                    m = await registry.register_model(
                        worker_session,
                        user_id=user.id,
                        dataset_id=dataset.id,
                        model_id=worker_mid,
                        target_column="concurrent_target",
                        algorithm_name="Ridge",
                        problem_type="regression",
                        metrics={"r2": 0.90},
                        feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                        model=pipeline,
                        replace_existing_slot=False,
                    )
                    await worker_session.commit()
                    results.append(("success", worker_mid))
                except ModelSlotConflictError:
                    await worker_session.rollback()
                    results.append(("slot_conflict", worker_mid))

        # Run both concurrently
        await asyncio.gather(worker(mid1), worker(mid2))
        await engine.dispose()

        # Exactly one must succeed and one must get a slot conflict
        outcomes = [r[0] for r in results]
        assert "success" in outcomes
        assert "slot_conflict" in outcomes
        assert len(results) == 2

    @pytest.mark.asyncio
    async def test_13_stale_deletion_receipt_and_aba_race_prevention(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Requirement 1 & Priority 4: Prevent stale receipt ABA deletion and unverified/rolled-back receipt abuse."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        user_id = user.id
        dataset_id = dataset.id
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        # Generation 1: Register and commit
        gen1_model = await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.91},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        gen1_checksum = gen1_model.artifact_checksum
        await pg_session.commit()

        # Priority 4 check A: Manually forged receipt for an existing active artifact is rejected
        forged_receipt = ModelDeletionReceipt(
            user_id=str(user_id),
            dataset_id=str(dataset_id),
            model_id=mid,
            artifact_path=gen1_model.artifact_path,
            artifact_checksum=gen1_checksum,
            deleted_at=datetime.now(timezone.utc),
        )
        with pytest.raises(ModelRegistryError, match="unverified deletion receipt"):
            await registry.delete_model_artifact_post_commit(pg_session, forged_receipt)

        # Priority 4 check B: Uncommitted receipt is rejected before commit
        pending_receipt = await registry.delete_model_record(
            pg_session, user_id=user_id, model_id=mid, dataset_id=dataset_id
        )
        assert pending_receipt.commit_status == "pending"
        with pytest.raises(ModelRegistryError, match="not been committed"):
            await registry.delete_model_artifact_post_commit(pg_session, pending_receipt)

        # Priority 4 check C: Rolled-back receipt is rejected after rollback
        await pg_session.rollback()
        assert pending_receipt.is_rolled_back is True
        with pytest.raises(ModelRegistryError, match="was rolled back"):
            await registry.delete_model_artifact_post_commit(pg_session, pending_receipt)

        # Now legitimately delete Generation 1 and commit
        receipt_gen1 = await registry.delete_model_record(
            pg_session, user_id=user_id, model_id=mid, dataset_id=dataset_id
        )
        await pg_session.commit()
        assert receipt_gen1.is_committed is True
        assert await registry.delete_model_artifact_post_commit(pg_session, receipt_gen1) is True
        await pg_session.commit()

        # Generation 2: Re-register the SAME model_id with the EXACT SAME pipeline instance
        gen2_model = await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.93},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        gen2_checksum = gen2_model.artifact_checksum
        await pg_session.commit()

        # Even with the identical Pipeline object, generation stamping guarantees distinct digests
        assert gen2_checksum != gen1_checksum

        # Present the old receipt_gen1 after Generation 2 is active
        stale_deleted = await registry.delete_model_artifact_post_commit(
            pg_session, receipt_gen1, ignore_missing=False
        )
        await pg_session.commit()
        assert stale_deleted is False

        # Generation 2's physical artifact MUST still exist and load cleanly
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid
        ) is True
        loaded = await registry.load_model_pipeline(
            pg_session, user_id=user_id, model_id=mid, dataset_id=dataset_id
        )
        assert isinstance(loaded, Pipeline)

    @pytest.mark.asyncio
    async def test_14_reconciler_cleanup_racing_with_registration(
        self, registry: ModelRegistry
    ) -> None:
        """Requirement 2: Reconciler cleanup racing with uncommitted registration is serialized by Level 4 lock."""
        settings = DatabaseSettings(database_url=PG_TEST_URL)
        engine = create_async_engine(settings.async_url, pool_size=5, max_overflow=5)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as setup_session:
            user, dataset = await create_test_user_and_dataset(setup_session)
            user_id = user.id
            dataset_id = dataset.id

        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        artifact_published_evt = asyncio.Event()
        reconciler_started_evt = asyncio.Event()
        orig_save_model = registry.storage_engine.save_model

        def _hooked_save_model(*args: Any, **kwargs: Any) -> Any:
            meta = orig_save_model(*args, **kwargs)
            artifact_published_evt.set()
            return meta

        registry.storage_engine.save_model = _hooked_save_model  # type: ignore[method-assign]
        try:
            async def registration_task() -> MLModel:
                async with factory() as reg_session:
                    m = await registry.register_model(
                        reg_session,
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=mid,
                        target_column="sales",
                        algorithm_name="Ridge",
                        problem_type="regression",
                        metrics={"r2": 0.95},
                        feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                        model=pipeline,
                    )
                    # Wait until Reconciler has entered cleanup_orphan_artifact before committing
                    await reconciler_started_evt.wait()
                    await reg_session.commit()
                    return m

            async def reconciler_task() -> bool:
                # Wait until artifact file is on disk but registration transaction is uncommitted
                await artifact_published_evt.wait()
                async with factory() as rec_session:
                    reconciler_started_evt.set()
                    # Must block on Level 4 Exclusive Lock until registration commits, then see DB row
                    deleted = await registry.cleanup_orphan_artifact(
                        rec_session,
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=mid,
                    )
                    await rec_session.commit()
                    return deleted

            reg_model, rec_deleted = await asyncio.gather(registration_task(), reconciler_task())
        finally:
            registry.storage_engine.save_model = orig_save_model  # type: ignore[method-assign]

        assert rec_deleted is False
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid
        ) is True

        async with factory() as verify_session:
            loaded = await registry.load_model_pipeline(
                verify_session, user_id=user_id, model_id=mid, dataset_id=dataset_id
            )
            assert isinstance(loaded, Pipeline)

        await engine.dispose()

    @pytest.mark.asyncio
    async def test_15_delayed_post_commit_deletion_after_same_model_id_reregistration(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Requirement 3: Delayed post-commit deletion must not delete a newly registered generation."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        user_id = user.id
        dataset_id = dataset.id
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        # 1. Register Generation 1 and commit
        m1 = await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.90},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        gen1_checksum = m1.artifact_checksum
        await pg_session.commit()

        # 2. Delete Generation 1 in PostgreSQL and commit, but DELAY post-commit file deletion
        delayed_receipt = await registry.delete_model_record(
            pg_session, user_id=user_id, model_id=mid, dataset_id=dataset_id
        )
        await pg_session.commit()

        # Generation 1's orphan file is still on disk
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid
        ) is True

        # 3. Before delayed_receipt unlinks the file, register Generation 2 with the SAME model_id
        m2 = await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.96},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        gen2_checksum = m2.artifact_checksum
        await pg_session.commit()
        assert gen2_checksum != gen1_checksum

        # 4. Now the delayed post-commit deletion from Generation 1 finally executes
        deleted = await registry.delete_model_artifact_post_commit(pg_session, delayed_receipt)
        await pg_session.commit()
        assert deleted is False

        # Generation 2's artifact on disk is preserved and loadable
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid
        ) is True
        loaded = await registry.load_model_pipeline(
            pg_session, user_id=user_id, model_id=mid, dataset_id=dataset_id
        )
        assert isinstance(loaded, Pipeline)

    @pytest.mark.asyncio
    async def test_16_flush_failure_after_artifact_publication_compensates_cleanly(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Requirement 4: Database flush() failure after artifact publication immediately cleans up uncommitted file."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        user_id = user.id
        dataset_id = dataset.id
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        published_DURING_call = False
        orig_flush = pg_session.flush

        async def _failing_flush(*args: Any, **kwargs: Any) -> None:
            nonlocal published_DURING_call
            # Verify the artifact was published to disk right before flush() fails
            published_DURING_call = registry.storage_engine.artifact_exists(
                user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid
            )
            raise RuntimeError("Simulated PostgreSQL flush failure after artifact publication")

        with patch.object(pg_session, "flush", side_effect=_failing_flush):
            with pytest.raises(RuntimeError, match="Simulated PostgreSQL flush failure"):
                await registry.register_model(
                    pg_session,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=mid,
                    target_column="sales",
                    algorithm_name="Ridge",
                    problem_type="regression",
                    metrics={"r2": 0.90},
                    feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                    model=pipeline,
                )

        await pg_session.rollback()
        assert published_DURING_call is True
        # Compensation inside register_model must have removed the uncommitted artifact
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid
        ) is False

    @pytest.mark.asyncio
    async def test_17_caller_rollback_after_successful_flush_and_reconciler_recovery(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Requirement 5: Caller rollback after flush leaves orphan recoverable by Reconciler without unsafe blind hooks."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        user_id = user.id
        dataset_id = dataset.id
        pipeline = make_fitted_test_pipeline()
        mid_orphan = str(uuid.uuid4())
        mid_active = str(uuid.uuid4())

        # Register an active committed model in the same dataset
        await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid_active,
            target_column="profit",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.89},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        # Register a second model where flush() succeeds, then caller rolls back transaction
        await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid_orphan,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.92},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.rollback()

        # Database record for mid_orphan does not exist
        with pytest.raises(ModelNotFoundError):
            await registry.get_model(pg_session, user_id=user_id, model_id=mid_orphan)

        # Orphan file exists on disk until reconciled
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid_orphan
        ) is True

        # Reconcile dataset models: must remove ONLY mid_orphan and preserve mid_active
        cleaned = await registry.reconcile_dataset_models(
            pg_session, user_id=user_id, dataset_id=dataset_id
        )
        await pg_session.commit()

        assert cleaned == [mid_orphan]
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid_orphan
        ) is False
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid_active
        ) is True

        # Subsequent reconciliation is idempotent (returns empty list)
        cleaned_again = await registry.reconcile_dataset_models(
            pg_session, user_id=user_id, dataset_id=dataset_id
        )
        await pg_session.commit()
        assert cleaned_again == []

    @pytest.mark.asyncio
    async def test_18_uncertain_commit_and_idempotent_retry(
        self, registry: ModelRegistry
    ) -> None:
        """Requirement 6: Handle uncertain commit outcome across both server-committed and server-aborted paths."""
        settings = DatabaseSettings(database_url=PG_TEST_URL)
        engine = create_async_engine(settings.async_url, pool_size=5, max_overflow=5)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as setup_session:
            user, dataset = await create_test_user_and_dataset(setup_session)
            user_id = user.id
            dataset_id = dataset.id

        pipeline = make_fitted_test_pipeline()

        # Case A: Commit succeeded on PostgreSQL server, but client lost confirmation and retries
        mid_committed = str(uuid.uuid4())
        idem_key_a = "uncertain-commit-succeeded-key"
        fp_a = "fp-uncertain-a"

        async with factory() as session_1:
            await registry.register_model(
                session_1,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=mid_committed,
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.94},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
                idempotency_key=idem_key_a,
                request_fingerprint=fp_a,
            )
            await session_1.commit()

        # Client retries on a new session with the same idempotency_key
        async with factory() as session_2:
            replayed = await registry.register_model(
                session_2,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=str(uuid.uuid4()),
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.94},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
                idempotency_key=idem_key_a,
                request_fingerprint=fp_a,
            )
            await session_2.commit()
            assert str(replayed.id).lower() == mid_committed
            loaded = await registry.load_model_pipeline(
                session_2, user_id=user_id, model_id=mid_committed, dataset_id=dataset_id
            )
            assert isinstance(loaded, Pipeline)

        # Case B: Transaction aborted/rolled back on server after publishing file; client retries with SAME model_id
        mid_aborted = str(uuid.uuid4())
        idem_key_b = "uncertain-commit-aborted-key"
        fp_b = "fp-uncertain-b"

        async with factory() as session_3:
            m_uncommitted = await registry.register_model(
                session_3,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=mid_aborted,
                target_column="revenue_b",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.88},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
                idempotency_key=idem_key_b,
                request_fingerprint=fp_b,
            )
            aborted_checksum = m_uncommitted.artifact_checksum
            # Server aborts transaction before commit completes
            await session_3.rollback()

        # Client retries with the exact same model_id and idempotency_key
        async with factory() as session_4:
            m_retried = await registry.register_model(
                session_4,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=mid_aborted,
                target_column="revenue_b",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.88},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
                idempotency_key=idem_key_b,
                request_fingerprint=fp_b,
            )
            await session_4.commit()
            assert str(m_retried.id).lower() == mid_aborted
            assert m_retried.artifact_checksum != aborted_checksum
            loaded_b = await registry.load_model_pipeline(
                session_4, user_id=user_id, model_id=mid_aborted, dataset_id=dataset_id
            )
            assert isinstance(loaded_b, Pipeline)

        await engine.dispose()

    @pytest.mark.asyncio
    async def test_19_concurrent_identical_idempotency_keys_separate_sessions(
        self, registry: ModelRegistry
    ) -> None:
        """Requirement 7: Concurrent registrations with identical idempotency_key serialize via Level 1 lock."""
        settings = DatabaseSettings(database_url=PG_TEST_URL)
        engine = create_async_engine(settings.async_url, pool_size=5, max_overflow=5)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as setup_session:
            user, dataset = await create_test_user_and_dataset(setup_session)
            user_id = user.id
            dataset_id = dataset.id

        pipeline = make_fitted_test_pipeline()
        shared_idem_key = "concurrent-idem-key-777"
        shared_fp = "shared-fingerprint-777"
        mid_1 = str(uuid.uuid4())
        mid_2 = str(uuid.uuid4())

        worker1_in_tx = asyncio.Event()
        worker2_started = asyncio.Event()

        async def worker_1() -> MLModel:
            async with factory() as s1:
                m = await registry.register_model(
                    s1,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=mid_1,
                    target_column="sales",
                    algorithm_name="Ridge",
                    problem_type="regression",
                    metrics={"r2": 0.91},
                    feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                    model=pipeline,
                    idempotency_key=shared_idem_key,
                    request_fingerprint=shared_fp,
                )
                worker1_in_tx.set()
                await worker2_started.wait()
                await s1.commit()
                return m

        async def worker_2() -> MLModel:
            await worker1_in_tx.wait()
            async with factory() as s2:
                worker2_started.set()
                # Must block on Level 1 Idempotency Lock until s1 commits, then replay m1
                m = await registry.register_model(
                    s2,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=mid_2,
                    target_column="sales",
                    algorithm_name="Ridge",
                    problem_type="regression",
                    metrics={"r2": 0.91},
                    feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                    model=pipeline,
                    idempotency_key=shared_idem_key,
                    request_fingerprint=shared_fp,
                )
                await s2.commit()
                return m

        res_1, res_2 = await asyncio.gather(worker_1(), worker_2())
        await engine.dispose()

        assert str(res_1.id).lower() == mid_1
        assert str(res_2.id).lower() == mid_1
        # mid_2 must never have been written to disk
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid_1
        ) is True
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid_2
        ) is False

    @pytest.mark.asyncio
    async def test_20_concurrent_registration_and_deletion_same_model_id(
        self, registry: ModelRegistry
    ) -> None:
        """Requirement 8: Concurrent deletion and re-registration of the same Model ID preserves new generation."""
        settings = DatabaseSettings(database_url=PG_TEST_URL)
        engine = create_async_engine(settings.async_url, pool_size=5, max_overflow=5)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as setup_session:
            user, dataset = await create_test_user_and_dataset(setup_session)
            user_id = user.id
            dataset_id = dataset.id

        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        # Seed Generation 1
        async with factory() as seed_session:
            gen1 = await registry.register_model(
                seed_session,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=mid,
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.85},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
            )
            gen1_checksum = gen1.artifact_checksum
            await seed_session.commit()

        delete_locked_evt = asyncio.Event()
        register_waiting_evt = asyncio.Event()
        register_committed_evt = asyncio.Event()

        async def deleter_worker() -> Tuple[ModelDeletionReceipt, bool]:
            async with factory() as del_session:
                receipt = await registry.delete_model_record(
                    del_session,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=mid,
                )
                delete_locked_evt.set()
                await register_waiting_evt.wait()
                await del_session.commit()

            # Wait until concurrent registration has committed Generation 2 before post-commit unlink
            await register_committed_evt.wait()
            async with factory() as post_session:
                unlinked = await registry.delete_model_artifact_post_commit(post_session, receipt)
                await post_session.commit()
            return receipt, unlinked

        async def register_worker() -> MLModel:
            await delete_locked_evt.wait()
            async with factory() as reg_session:
                register_waiting_evt.set()
                # Blocks on Level 4 Model ID Lock until del_session commits
                gen2 = await registry.register_model(
                    reg_session,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=mid,
                    target_column="sales",
                    algorithm_name="Ridge",
                    problem_type="regression",
                    metrics={"r2": 0.97},
                    feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                    model=pipeline,
                )
                await reg_session.commit()
                register_committed_evt.set()
                return gen2

        (receipt_1, post_commit_unlinked), gen2_model = await asyncio.gather(
            deleter_worker(), register_worker()
        )

        assert receipt_1.artifact_checksum == gen1_checksum
        assert gen2_model.artifact_checksum != gen1_checksum
        # Post-commit unlink of receipt_1 detected Generation 2 on disk and skipped deletion
        assert post_commit_unlinked is False

        async with factory() as verify_session:
            loaded = await registry.load_model_pipeline(
                verify_session, user_id=user_id, model_id=mid, dataset_id=dataset_id
            )
            assert isinstance(loaded, Pipeline)

        await engine.dispose()

    @pytest.mark.asyncio
    async def test_21_cleanup_retry_after_io_failure(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Requirement 9: Failed post-commit cleanup due to transient I/O error succeeds on retry or reconciliation."""
        user, dataset = await create_test_user_and_dataset(pg_session)
        user_id = user.id
        dataset_id = dataset.id
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())

        await registry.register_model(
            pg_session,
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.91},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        receipt = await registry.delete_model_record(
            pg_session, user_id=user_id, model_id=mid, dataset_id=dataset_id
        )
        await pg_session.commit()

        # Simulate transient OS unlink failure on first post-commit cleanup attempt
        with patch("os.unlink", side_effect=OSError("Simulated transient disk I/O error")):
            with pytest.raises(ModelStorageError):
                await registry.delete_model_artifact_post_commit(pg_session, receipt)
        await pg_session.rollback()

        # Artifact is still on disk after the failed attempt
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid
        ) is True
        assert receipt.is_committed is True

        # Retry post-commit cleanup once I/O recovers
        assert await registry.delete_model_artifact_post_commit(pg_session, receipt) is True
        await pg_session.commit()
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid
        ) is False
        # Idempotent third call returns False cleanly
        assert (
            await registry.delete_model_artifact_post_commit(
                pg_session, receipt, ignore_missing=True
            )
            is False
        )
        await pg_session.commit()

    @pytest.mark.asyncio
    async def test_22_post_commit_requires_db_and_rejects_lock_acquisition_failure(
        self, pg_session: AsyncSession, registry: ModelRegistry
    ) -> None:
        """Verify None db session fails closed with LockConfigurationError and PG lock errors abort before unlink."""
        from db.locks import LockAcquisitionError, LockConfigurationError

        user, dataset = await create_test_user_and_dataset(pg_session)
        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())
        await registry.register_model(
            pg_session,
            user_id=user.id,
            dataset_id=dataset.id,
            model_id=mid,
            target_column="sales",
            algorithm_name="Ridge",
            problem_type="regression",
            metrics={"r2": 0.90},
            feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
            model=pipeline,
        )
        await pg_session.commit()

        receipt = await registry.delete_model_record(
            pg_session, user_id=user.id, model_id=mid, dataset_id=dataset.id
        )
        await pg_session.commit()

        with pytest.raises(LockConfigurationError):
            await registry.delete_model_artifact_post_commit(None, receipt)  # type: ignore[arg-type]

        failing_db = AsyncMock(spec=AsyncSession)
        failing_db.execute.side_effect = RuntimeError("PG connection lost")
        with pytest.raises(LockAcquisitionError):
            await registry.delete_model_artifact_post_commit(failing_db, receipt)

        # Artifact must remain untouched on disk after lock failure
        assert registry.storage_engine.artifact_exists(
            user_id=str(user.id), dataset_id=str(dataset.id), model_id=mid
        ) is True
        assert await registry.delete_model_artifact_post_commit(pg_session, receipt) is True
        await pg_session.commit()

    @pytest.mark.asyncio
    async def test_23_tx2_vs_register_model_none_both_lock_orders_on_datalens_test(
        self, registry: ModelRegistry
    ) -> None:
        """Verify 2001(SH) -> 3002(EX) + MLModel check closes the TX2 vs register_model(model=None) race."""
        settings = DatabaseSettings(database_url=PG_TEST_URL)
        engine = create_async_engine(settings.async_url, pool_size=5, max_overflow=5)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as setup_db:
            user, dataset = await create_test_user_and_dataset(setup_db)
            user_id, dataset_id = user.id, dataset.id

        pipeline = make_fitted_test_pipeline()

        # Order A: register_model(model=None) acquires 3002(EX) first and commits active row -> TX2 skips deletion
        mid_a = str(uuid.uuid4())
        async with factory() as db_a1:
            m_a = await registry.register_model(
                db_a1,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=mid_a,
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.91},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
            )
            h1_a = m_a.artifact_checksum
            await db_a1.commit()

        async with factory() as db_a2:
            receipt_a = await registry.delete_model_record(
                db_a2, user_id=user_id, model_id=mid_a, dataset_id=dataset_id
            )
            await db_a2.commit()

        # TX3 re-attaches existing H1 via model=None BEFORE committing while TX2 waits on 3002(EX)
        async with factory() as tx3_db:
            reg_row = await registry.register_model(
                tx3_db,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=mid_a,
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.92},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=None,
                artifact_checksum=h1_a,
            )
            assert reg_row.artifact_checksum == h1_a

            async def _run_tx2() -> bool:
                async with factory() as tx2_db:
                    res = await registry.delete_model_artifact_post_commit(tx2_db, receipt_a)
                    await tx2_db.commit()
                    return res

            concurrent_tx2 = asyncio.create_task(_run_tx2())
            await asyncio.sleep(0.15)
            assert concurrent_tx2.done() is False  # Blocked cleanly on PG 3002(EX)!
            await tx3_db.commit()
            tx2_deleted = await concurrent_tx2

        assert tx2_deleted is False
        assert registry.storage_engine.artifact_exists(
            user_id=str(user_id), dataset_id=str(dataset_id), model_id=mid_a
        ) is True
        async with factory() as check_db:
            assert isinstance(
                await registry.load_model_pipeline(
                    check_db, user_id=user_id, model_id=mid_a, dataset_id=dataset_id
                ),
                Pipeline,
            )

        # Order B: TX2 acquires 3002(EX) first (pauses before unlink) -> TX3 blocks until TX2 deletes, then fails closed
        mid_b = str(uuid.uuid4())
        async with factory() as db_b1:
            m_b = await registry.register_model(
                db_b1,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=mid_b,
                target_column="revenue",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.89},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
            )
            h1_b = m_b.artifact_checksum
            await db_b1.commit()

        async with factory() as db_b2:
            receipt_b = await registry.delete_model_record(
                db_b2, user_id=user_id, model_id=mid_b, dataset_id=dataset_id
            )
            await db_b2.commit()

        import threading

        tx2_locked_evt = threading.Event()
        release_tx2_evt = threading.Event()

        def _pause_before_unlink() -> None:
            tx2_locked_evt.set()
            assert release_tx2_evt.wait(timeout=10.0)

        async def _tx2_first() -> bool:
            async with factory() as tx2_db:
                res = await registry.delete_model_artifact_post_commit(
                    tx2_db,
                    receipt_b,
                    _test_pause_before_unlink=_pause_before_unlink,
                )
                await tx2_db.commit()
                return res

        t_tx2 = asyncio.create_task(_tx2_first())
        for _ in range(100):
            if tx2_locked_evt.is_set():
                break
            await asyncio.sleep(0.02)
        assert tx2_locked_evt.is_set()

        async def _tx3_second() -> MLModel:
            async with factory() as tx3_db:
                m = await registry.register_model(
                    tx3_db,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=mid_b,
                    target_column="revenue",
                    algorithm_name="Ridge",
                    problem_type="regression",
                    metrics={"r2": 0.90},
                    feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                    model=None,
                    artifact_checksum=h1_b,
                )
                await tx3_db.commit()
                return m

        t_tx3 = asyncio.create_task(_tx3_second())
        await asyncio.sleep(0.15)
        assert t_tx3.done() is False  # Blocked on TX2's PG 3002(EX)!
        release_tx2_evt.set()

        assert await t_tx2 is True
        with pytest.raises(ArtifactNotFoundError):
            await t_tx3

        # Confirm zero dangling active DB row for mid_b
        async with factory() as verify_b:
            row = (
                await verify_b.execute(select(MLModel.id).where(MLModel.id == uuid.UUID(mid_b)))
            ).scalar_one_or_none()
            assert row is None

        await engine.dispose()

    @pytest.mark.asyncio
    async def test_24_concurrent_tx2_vs_register_model_pipeline_and_duplicate_tx2(
        self, registry: ModelRegistry
    ) -> None:
        """Verify overlapping TX2 vs register_model(model=Pipeline) and duplicate TX2 deletions via PG locks."""
        settings = DatabaseSettings(database_url=PG_TEST_URL)
        engine = create_async_engine(settings.async_url, pool_size=6, max_overflow=6)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as setup_db:
            user, dataset = await create_test_user_and_dataset(setup_db)
            user_id, dataset_id = user.id, dataset.id

        pipeline = make_fitted_test_pipeline()
        mid = str(uuid.uuid4())
        async with factory() as db1:
            await registry.register_model(
                db1,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=mid,
                target_column="sales",
                algorithm_name="Ridge",
                problem_type="regression",
                metrics={"r2": 0.90},
                feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                model=pipeline,
            )
            await db1.commit()

        async with factory() as db2:
            receipt = await registry.delete_model_record(
                db2, user_id=user_id, model_id=mid, dataset_id=dataset_id
            )
            await db2.commit()

        async def _tx2() -> bool:
            async with factory() as d:
                res = await registry.delete_model_artifact_post_commit(d, receipt)
                await d.commit()
                return res

        async def _reg() -> MLModel:
            async with factory() as d:
                m = await registry.register_model(
                    d,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=mid,
                    target_column="sales",
                    algorithm_name="Ridge",
                    problem_type="regression",
                    metrics={"r2": 0.99},
                    feature_schema={"feature_1": "numeric", "feature_2": "numeric"},
                    model=pipeline,
                )
                await d.commit()
                return m

        r1, r2, g2_model = await asyncio.gather(_tx2(), _tx2(), _reg())
        # Exactly one or zero TX2 deleted G1 (if _reg ran first, _reg reclaimed G1 and neither TX2 deleted);
        # in ALL interleavings, G2 MUST survive intact and loadable!
        assert not (r1 and r2)
        async with factory() as check_db:
            loaded = await registry.load_model_pipeline(
                check_db, user_id=user_id, model_id=mid, dataset_id=dataset_id
            )
            assert isinstance(loaded, Pipeline)
        assert registry.storage_engine.verify_checksum(
            user_id=str(user_id),
            dataset_id=str(dataset_id),
            model_id=mid,
            expected_checksum=g2_model.artifact_checksum,
        ) is True

        await engine.dispose()

    def test_25_ast_caller_coordination_invariant(self) -> None:
        """Enforce that no non-test production module calls uncoordinated storage mutations directly
        and that every ModelRegistry storage-mutating method is an async coroutine requiring `db`.
        """
        import ast
        import inspect

        backend_root = Path(__file__).resolve().parent.parent
        allowed_storage_callers = {
            (backend_root / "services" / "ml" / "model_storage.py").resolve(),
            (backend_root / "services" / "ml" / "registry.py").resolve(),
            (backend_root / "services" / "ml" / "reconciler.py").resolve(),
        }
        forbidden_methods = {
            "save_model",
            "delete_model",
            "delete_dataset_models_directory",
            "_delete_model_artifact_post_commit_unlocked",
        }
        # Gate B.1 (DEF-OR-04): DELETE /datasets clears this directory only inside
        # app._cleanup_dataset_models_inline after committing row deletion under Lock 2001;
        # register_model rejects a deleted dataset, so no writer can race it.
        approved_calls = {
            ("app.py", "_cleanup_dataset_models_inline", "delete_dataset_models_directory")
        }

        def _scan_tree(tree: ast.AST, rel_path: str) -> Tuple[List[str], int]:
            found_violations: List[str] = []
            approved_hits = 0

            class _StorageCallVisitor(ast.NodeVisitor):
                def __init__(self) -> None:
                    self._scope_stack: List[str] = []

                def visit_ClassDef(self, node: ast.ClassDef) -> None:
                    self._scope_stack.append(node.name)
                    self.generic_visit(node)
                    self._scope_stack.pop()

                def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
                    self._scope_stack.append(node.name)
                    self.generic_visit(node)
                    self._scope_stack.pop()

                def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
                    self._scope_stack.append(node.name)
                    self.generic_visit(node)
                    self._scope_stack.pop()

                def visit_Call(self, node: ast.Call) -> None:
                    nonlocal approved_hits
                    func = node.func
                    enclosing = ".".join(self._scope_stack) if self._scope_stack else "<module>"
                    if isinstance(func, ast.Attribute) and func.attr in forbidden_methods:
                        if (rel_path, enclosing, func.attr) in approved_calls:
                            approved_hits += 1
                        else:
                            found_violations.append(
                                f"{rel_path}:{node.lineno}:{enclosing}:{func.attr}"
                            )
                    elif isinstance(func, ast.Name) and func.id in forbidden_methods:
                        found_violations.append(
                            f"{rel_path}:{node.lineno}:{enclosing}:{func.id}"
                        )
                    self.generic_visit(node)

            _StorageCallVisitor().visit(tree)
            return found_violations, approved_hits

        violations: List[str] = []
        total_approved_hits = 0
        for py_file in backend_root.rglob("*.py"):
            resolved = py_file.resolve()
            if "tests" in resolved.parts or ".venv" in resolved.parts or "__pycache__" in resolved.parts:
                continue
            if resolved in allowed_storage_callers:
                continue
            rel_posix = py_file.relative_to(backend_root).as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            file_violations, file_approved = _scan_tree(tree, rel_posix)
            violations.extend(file_violations)
            total_approved_hits += file_approved

        assert violations == [], f"Uncoordinated production storage mutations detected: {violations}"
        assert total_approved_hits == 1, (
            f"Expected exactly 1 Gate B.1 approved cleanup call in app._cleanup_dataset_models_inline, "
            f"found {total_approved_hits}"
        )

        # Self-verify that the Gate B.1 exception stays strictly scoped and blocks all other mutations
        negative_cases = [
            ("app.py", "def other_fn(ms):\n    ms.delete_dataset_models_directory()\n"),
            ("app.py", "class C:\n    def _cleanup_dataset_models_inline(self, ms):\n        ms.delete_dataset_models_directory()\n"),
            ("app.py", "def other_fn(ms):\n    def _cleanup_dataset_models_inline():\n        ms.delete_dataset_models_directory()\n"),
            ("app.py", "def _cleanup_dataset_models_inline(ms):\n    ms.delete_model()\n"),
            ("app.py", "def _cleanup_dataset_models_inline(ms):\n    ms.save_model()\n"),
            ("app.py", "def _cleanup_dataset_models_inline():\n    delete_dataset_models_directory()\n"),
            ("routes/reports.py", "def _cleanup_dataset_models_inline(ms):\n    ms.delete_dataset_models_directory()\n"),
        ]
        for synth_rel, synth_src in negative_cases:
            synth_violations, _ = _scan_tree(ast.parse(synth_src), synth_rel)
            assert len(synth_violations) == 1, (
                f"Expected AST guard to reject uncoordinated call in {synth_rel}: {synth_src!r}"
            )

        for name in (
            "register_model",
            "delete_model_record",
            "delete_model_artifact_post_commit",
            "cleanup_orphan_artifact",
            "reconcile_dataset_models",
        ):
            fn = getattr(ModelRegistry, name)
            assert inspect.iscoroutinefunction(fn), f"ModelRegistry.{name} must be async"
            assert "db" in inspect.signature(fn).parameters, f"ModelRegistry.{name} must require db"
