"""Comprehensive unit & security test suite for DataLens ModelStorageEngine (Phase 08 / Mission 02 Step 1).

Covers all 28+ required test scenarios across four test groups:
1. Serialization & Loading (PredictiveEngine round-trip, predict_single equivalence, SHA-256 verification,
   missing/invalid checksum rejection BEFORE joblib.load(), corruption, missing artifacts, pipeline validation).
2. Storage Isolation (UUID validation, path traversal rejection, per-user/per-dataset isolation,
   non-canonical UUID rejection, root containment).
3. Atomicity & Concurrency (temporary file lifecycle, serialization failure cleanup, link failure cleanup,
   overwrite prevention, multi-threaded concurrent publication via threading.Barrier).
4. Filesystem Security & Deletion (broken symlinks via lstat, live symlinks, external symlinks,
   Windows NTFS junctions via mklink /J, TOCTOU file replacement, POSIX dir_fd descriptor-relative
   execution path, verified deletion, idempotency, unlink failure handling).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import ctypes
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import threading
from typing import Any, Tuple
from unittest.mock import patch
import uuid

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVR

try:
    from services.ml.model_storage import (
        ArtifactAlreadyExistsError,
        ArtifactIntegrityError,
        ArtifactNotFoundError,
        IncompatibleArtifactError,
        InvalidArtifactIdentifierError,
        ModelStorageEngine,
        ModelStorageError,
        StorageSecurityError,
        _is_symlink_or_reparse_point,
    )
    from services.ml.predictive_engine import PredictiveEngine
    from services.ml.schemas import ModelArtifactMetadata
except ImportError:
    from backend.services.ml.model_storage import (
        ArtifactAlreadyExistsError,
        ArtifactIntegrityError,
        ArtifactNotFoundError,
        IncompatibleArtifactError,
        InvalidArtifactIdentifierError,
        ModelStorageEngine,
        ModelStorageError,
        StorageSecurityError,
        _is_symlink_or_reparse_point,
    )
    from backend.services.ml.predictive_engine import PredictiveEngine
    from backend.services.ml.schemas import ModelArtifactMetadata


# ---------------------------------------------------------------------------
# Shared Fixtures & Helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_ids() -> Tuple[str, str, str]:
    """Return canonical lowercase UUIDs for (user_id, dataset_id, model_id)."""
    return (
        "11111111-1111-4111-8111-111111111111",
        "22222222-2222-4222-8222-222222222222",
        "33333333-3333-4333-8333-333333333333",
    )


@pytest.fixture
def storage_engine(tmp_path: Path) -> ModelStorageEngine:
    """Create a fresh ModelStorageEngine rooted in a temporary directory."""
    root = tmp_path / "model_storage"
    return ModelStorageEngine(storage_root=root)


@pytest.fixture(scope="module")
def trained_regression_bundle() -> Tuple[pd.DataFrame, Any, Pipeline]:
    """Train a real DataLens regression model via PredictiveEngine.train_and_evaluate."""
    np.random.seed(42)
    n = 90
    ad_spend = np.random.uniform(50.0, 500.0, size=n)
    discount = np.random.uniform(0.0, 0.25, size=n)
    region = np.random.choice(["North", "South", "East"], size=n)
    sales = 120.0 + 1.8 * ad_spend - 90.0 * discount + np.random.normal(0.0, 20.0, size=n)

    df = pd.DataFrame(
        {
            "ad_spend": ad_spend,
            "discount": discount,
            "region": region,
            "sales": sales,
        }
    )
    result = PredictiveEngine.train_and_evaluate(
        df=df,
        target_column="sales",
        problem_type="regression",
        random_state=42,
    )
    return df, result, result.fitted_pipeline


@pytest.fixture(scope="module")
def trained_classification_bundle() -> Tuple[pd.DataFrame, Any, Pipeline]:
    """Train a real DataLens classification model via PredictiveEngine.train_and_evaluate."""
    np.random.seed(99)
    n = 90
    income = np.random.uniform(25000.0, 110000.0, size=n)
    score = np.random.uniform(500.0, 820.0, size=n)
    plan = np.random.choice(["Basic", "Pro", "Enterprise"], size=n)
    logits = (income - 65000.0) / 20000.0 + (score - 650.0) / 80.0
    probs = 1.0 / (1.0 + np.exp(-logits))
    churn = np.where(probs > 0.5, "Yes", "No")

    df = pd.DataFrame(
        {
            "income": income,
            "score": score,
            "plan": plan,
            "churn": churn,
        }
    )
    result = PredictiveEngine.train_and_evaluate(
        df=df,
        target_column="churn",
        problem_type="classification",
        random_state=42,
    )
    return df, result, result.fitted_pipeline


# ---------------------------------------------------------------------------
# 1. Serialization & Loading Tests (Scenarios 1 - 8)
# ---------------------------------------------------------------------------


class TestModelStorageSerializationAndLoading:
    """Tests for saving, SHA-256 verification, loading, and PredictiveEngine compatibility."""

    def test_regression_pipeline_save_load_and_predict_single_equivalence(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 1a: Save and load a real PredictiveEngine regression pipeline and verify predict_single."""
        user_id, dataset_id, model_id = sample_ids
        _, train_res, original_pipeline = trained_regression_bundle

        meta = storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=original_pipeline,
        )
        assert isinstance(meta, ModelArtifactMetadata)
        assert meta.model_id == model_id
        assert meta.user_id == user_id
        assert meta.dataset_id == dataset_id
        assert meta.relative_path == f"{user_id}/{dataset_id}/{model_id}.joblib"
        assert meta.size_bytes > 0
        assert len(meta.sha256_checksum) == 64

        loaded_pipeline = storage_engine.load_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=meta.sha256_checksum,
        )

        feature_payload = {"ad_spend": 275.5, "discount": 0.10, "region": "North"}
        expected_pred = PredictiveEngine.predict_single(
            fitted_pipeline=original_pipeline,
            feature_schema=train_res.feature_schema,
            input_features=feature_payload,
            problem_type="regression",
        )
        actual_pred = PredictiveEngine.predict_single(
            fitted_pipeline=loaded_pipeline,
            feature_schema=train_res.feature_schema,
            input_features=feature_payload,
            problem_type="regression",
        )

        assert actual_pred.predicted_value == pytest.approx(expected_pred.predicted_value, rel=1e-9)

    def test_classification_pipeline_save_load_and_predict_single_equivalence(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_classification_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 1b: Save and load a real PredictiveEngine classification pipeline and verify predict_single."""
        user_id, dataset_id, model_id = sample_ids
        _, train_res, original_pipeline = trained_classification_bundle

        meta = storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=original_pipeline,
        )
        loaded_pipeline = storage_engine.load_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=meta.sha256_checksum,
        )

        feature_payload = {"income": 85000.0, "score": 740.0, "plan": "Pro"}
        expected_pred = PredictiveEngine.predict_single(
            fitted_pipeline=original_pipeline,
            feature_schema=train_res.feature_schema,
            input_features=feature_payload,
            problem_type="classification",
        )
        actual_pred = PredictiveEngine.predict_single(
            fitted_pipeline=loaded_pipeline,
            feature_schema=train_res.feature_schema,
            input_features=feature_payload,
            problem_type="classification",
        )

        assert actual_pred.predicted_class == expected_pred.predicted_class
        assert actual_pred.probabilities == pytest.approx(expected_pred.probabilities, rel=1e-9)

    def test_sha256_calculation_and_get_artifact_metadata(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 2: Verify SHA-256 calculation matches raw on-disk artifact bytes and get_artifact_metadata."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        saved_meta = storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        artifact_file = storage_engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        raw_disk_bytes = artifact_file.read_bytes()
        expected_hash = hashlib.sha256(raw_disk_bytes).hexdigest()

        assert saved_meta.sha256_checksum == expected_hash
        assert saved_meta.size_bytes == len(raw_disk_bytes)

        inspected_meta = storage_engine.get_artifact_metadata(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
        )
        assert inspected_meta.sha256_checksum == expected_hash
        assert inspected_meta.size_bytes == len(raw_disk_bytes)
        assert inspected_meta.relative_path == saved_meta.relative_path

    def test_valid_and_invalid_checksum_verification(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenarios 3 & 4: Verify valid checksum passes and tampered checksum fails before joblib.load()."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        meta = storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        assert (
            storage_engine.verify_checksum(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=meta.sha256_checksum.upper(),
            )
            is True
        )

        wrong_checksum = "a" * 64 if meta.sha256_checksum != "a" * 64 else "b" * 64
        assert (
            storage_engine.verify_checksum(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=wrong_checksum,
            )
            is False
        )

        # Ensure joblib.load is NEVER invoked when checksum mismatches
        with patch("joblib.load") as mock_joblib_load:
            with pytest.raises(ArtifactIntegrityError, match="SHA-256 checksum mismatch"):
                storage_engine.load_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=wrong_checksum,
                )
            mock_joblib_load.assert_not_called()

    @pytest.mark.parametrize(
        "bad_checksum",
        [
            None,
            "",
            "   ",
            "short_hash",
            "g" * 64,  # non-hex
            "0" * 63,  # 63 chars
            "0" * 65,  # 65 chars
        ],
    )
    def test_missing_or_malformed_expected_checksum_rejected_before_load(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
        bad_checksum: Any,
    ) -> None:
        """Scenario 5: Reject missing, None, or malformed expected_checksum before reading/deserializing."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )

        with patch("joblib.load") as mock_joblib_load:
            with pytest.raises(ArtifactIntegrityError):
                storage_engine.load_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=bad_checksum,  # type: ignore[arg-type]
                )
            mock_joblib_load.assert_not_called()

    def test_corrupted_artifact_handling(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 6: Detect on-disk byte corruption via checksum mismatch and corrupt payload error."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        meta = storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        artifact_path = storage_engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"

        # Case A: Byte corruption on disk fails SHA-256 verification before joblib.load
        artifact_path.write_bytes(b"corrupted_not_valid_joblib_payload")
        with patch("joblib.load") as mock_joblib_load:
            with pytest.raises(ArtifactIntegrityError, match="SHA-256 checksum mismatch"):
                storage_engine.load_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta.sha256_checksum,
                )
            mock_joblib_load.assert_not_called()

        # Case B: Even if checksum matches corrupted bytes, joblib deserialization raises ArtifactIntegrityError
        corrupt_hash = hashlib.sha256(b"corrupted_not_valid_joblib_payload").hexdigest()
        with pytest.raises(ArtifactIntegrityError, match="Failed to deserialize"):
            storage_engine.load_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=corrupt_hash,
            )

    def test_missing_artifact_handling(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
    ) -> None:
        """Scenario 7: Loading, verifying, or inspecting a non-existent artifact raises ArtifactNotFoundError."""
        user_id, dataset_id, model_id = sample_ids
        dummy_hash = "0" * 64

        assert (
            storage_engine.artifact_exists(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )
            is False
        )

        with pytest.raises(ArtifactNotFoundError):
            storage_engine.load_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=dummy_hash,
            )

        with pytest.raises(ArtifactNotFoundError):
            storage_engine.verify_checksum(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=dummy_hash,
            )

        with pytest.raises(ArtifactNotFoundError):
            storage_engine.get_artifact_metadata(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
            )

    def test_incompatible_artifact_rejection_on_save_and_load(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
    ) -> None:
        """Scenario 8: Reject non-DataLens objects (mere .predict(), unfitted Pipeline, wrong steps, unsupported estimator)."""
        user_id, dataset_id, model_id = sample_ids

        class FakePredictor:
            def predict(self, X: Any) -> Any:
                return X

        # 1. Arbitrary object with callable .predict() is rejected
        with pytest.raises(IncompatibleArtifactError, match="expected sklearn.pipeline.Pipeline"):
            storage_engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=FakePredictor(),
            )

        # 2. Unfitted DataLens-structured Pipeline is rejected
        unfitted_pipe = Pipeline(
            steps=[
                (
                    "preprocessor",
                    ColumnTransformer(
                        transformers=[("num", SimpleImputer(), ["x"])]
                    ),
                ),
                ("estimator", Ridge()),
            ]
        )
        with pytest.raises(IncompatibleArtifactError, match="not fitted"):
            storage_engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=unfitted_pipe,
            )

        # 3. Pipeline missing 'preprocessor' / 'estimator' steps is rejected
        wrong_steps_pipe = Pipeline(steps=[("scaler", StandardScaler()), ("reg", Ridge())])
        wrong_steps_pipe.fit([[1.0], [2.0], [3.0]], [1.0, 2.0, 3.0])
        with pytest.raises(
            IncompatibleArtifactError,
            match="must contain DataLens 'preprocessor' and 'estimator'",
        ):
            storage_engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=wrong_steps_pipe,
            )

        # 4. Fitted Pipeline with unsupported estimator (SVR) is rejected on both save and load
        df_small = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0], "y": [2.0, 4.0, 6.0, 8.0]})
        unsupported_pipe = Pipeline(
            steps=[
                (
                    "preprocessor",
                    ColumnTransformer(transformers=[("num", SimpleImputer(), ["x"])]),
                ),
                ("estimator", SVR()),
            ]
        )
        unsupported_pipe.fit(df_small[["x"]], df_small["y"])
        with pytest.raises(
            IncompatibleArtifactError,
            match="not a supported DataLens baseline estimator",
        ):
            storage_engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=unsupported_pipe,
            )

        # 5. Tampered on-disk joblib containing unsupported pipeline with matching hash is rejected on load
        dataset_dir = storage_engine.storage_root / user_id / dataset_id
        dataset_dir.mkdir(parents=True, exist_ok=True)
        tampered_file = dataset_dir / f"{model_id}.joblib"
        joblib.dump(unsupported_pipe, tampered_file)
        tampered_hash = hashlib.sha256(tampered_file.read_bytes()).hexdigest()

        with pytest.raises(
            IncompatibleArtifactError,
            match="not a supported DataLens baseline estimator",
        ):
            storage_engine.load_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=tampered_hash,
            )


# ---------------------------------------------------------------------------
# 2. Storage Isolation Tests (Scenarios 9 - 14)
# ---------------------------------------------------------------------------


class TestModelStorageIsolation:
    """Tests for identifier validation, path traversal rejection, and tenant/dataset namespace isolation."""

    @pytest.mark.parametrize(
        "invalid_id",
        [
            None,
            "",
            "   ",
            True,
            False,
            12345,
            "not-a-uuid",
            "11111111111141118111111111111111",  # 32 hex without hyphens
            "{11111111-1111-4111-8111-111111111111}",  # curly braces
            "urn:uuid:11111111-1111-4111-8111-111111111111",
        ],
    )
    def test_invalid_and_non_canonical_uuid_rejection(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        invalid_id: Any,
    ) -> None:
        """Scenarios 9 & 13: Reject invalid types and non-canonical UUID representations."""
        user_id, dataset_id, model_id = sample_ids

        with pytest.raises(InvalidArtifactIdentifierError):
            storage_engine.artifact_exists(
                user_id=invalid_id, dataset_id=dataset_id, model_id=model_id
            )
        with pytest.raises(InvalidArtifactIdentifierError):
            storage_engine.artifact_exists(
                user_id=user_id, dataset_id=invalid_id, model_id=model_id
            )
        with pytest.raises(InvalidArtifactIdentifierError):
            storage_engine.artifact_exists(
                user_id=user_id, dataset_id=dataset_id, model_id=invalid_id
            )

    @pytest.mark.parametrize(
        "traversal_payload",
        [
            "../11111111-1111-4111-8111-111111111111",
            "..\\11111111-1111-4111-8111-111111111111",
            "11111111-1111-4111-8111-111111111111/../../evil",
            "C:\\Windows\\System32",
            "/etc/passwd",
            "11111111-1111-4111-8111-111111111111\x00.joblib",
            "11111111-1111-4111-8111-111111111111\n",
        ],
    )
    def test_path_traversal_rejection(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        traversal_payload: str,
    ) -> None:
        """Scenario 10: Reject path traversal sequences, drive letters, separators, and null bytes."""
        user_id, dataset_id, model_id = sample_ids

        with pytest.raises(InvalidArtifactIdentifierError):
            storage_engine.artifact_exists(
                user_id=traversal_payload, dataset_id=dataset_id, model_id=model_id
            )
        with pytest.raises(InvalidArtifactIdentifierError):
            storage_engine.delete_model(
                user_id=user_id, dataset_id=traversal_payload, model_id=model_id
            )
        with pytest.raises(InvalidArtifactIdentifierError):
            storage_engine.load_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=traversal_payload,
                expected_checksum="0" * 64,
            )

    def test_per_user_and_per_dataset_isolated_paths(
        self,
        storage_engine: ModelStorageEngine,
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenarios 11 & 12: Verify strict per-user and per-dataset directory namespace isolation."""
        _, _, pipeline = trained_regression_bundle
        user_a = uuid.uuid4()
        user_b = uuid.uuid4()
        dataset_1 = uuid.uuid4()
        dataset_2 = uuid.uuid4()
        shared_model_id = uuid.uuid4()

        meta_a1 = storage_engine.save_model(
            user_id=user_a,
            dataset_id=dataset_1,
            model_id=shared_model_id,
            model_object=pipeline,
        )

        # Same model_id under different user or different dataset does not exist yet
        assert (
            storage_engine.artifact_exists(
                user_id=user_b, dataset_id=dataset_1, model_id=shared_model_id
            )
            is False
        )
        assert (
            storage_engine.artifact_exists(
                user_id=user_a, dataset_id=dataset_2, model_id=shared_model_id
            )
            is False
        )

        # User B cannot load or delete User A's artifact using User B's namespace
        with pytest.raises(ArtifactNotFoundError):
            storage_engine.load_model(
                user_id=user_b,
                dataset_id=dataset_1,
                model_id=shared_model_id,
                expected_checksum=meta_a1.sha256_checksum,
            )
        assert (
            storage_engine.delete_model(
                user_id=user_b, dataset_id=dataset_1, model_id=shared_model_id
            )
            is False
        )
        assert (
            storage_engine.artifact_exists(
                user_id=user_a, dataset_id=dataset_1, model_id=shared_model_id
            )
            is True
        )

    def test_filesystem_root_containment_enforcement(
        self,
        storage_engine: ModelStorageEngine,
        tmp_path: Path,
    ) -> None:
        """Scenario 14: Direct containment helper rejects paths outside storage_root."""
        outside_path = tmp_path / "outside_secret.joblib"
        outside_path.write_bytes(b"secret")

        with pytest.raises(StorageSecurityError, match="escapes managed storage root"):
            storage_engine._verify_containment(outside_path)


# ---------------------------------------------------------------------------
# 3. Atomicity & Concurrency Tests (Scenarios 15 - 20)
# ---------------------------------------------------------------------------


class TestModelStorageAtomicityAndConcurrency:
    """Tests for exclusive temporary staging, failure cleanup, no-overwrite, and thread concurrency."""

    def test_temp_file_cleaned_up_on_success_and_serialization_failure(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenarios 15, 16, 20: Temporary .tmp_ file is removed on success and on joblib.dump failure."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        # Simulated serialization error mid-write
        def _failing_dump(obj: Any, file_obj: Any, *args: Any, **kwargs: Any) -> None:
            file_obj.write(b"partial_unusable_bytes")
            file_obj.flush()
            raise RuntimeError("Simulated disk full / serialization crash")

        with patch("joblib.dump", side_effect=_failing_dump):
            with pytest.raises(ModelStorageError, match="Failed to serialize"):
                storage_engine.save_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    model_object=pipeline,
                )

        dataset_dir = storage_engine.storage_root / user_id / dataset_id
        assert dataset_dir.exists()
        assert list(dataset_dir.iterdir()) == []  # No partial .joblib and no leftover .tmp_

        # Now succeed and verify zero .tmp_ files remain
        storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        entries = [p.name for p in dataset_dir.iterdir()]
        assert entries == [f"{model_id}.joblib"]

    def test_temp_file_cleaned_up_on_hardlink_publication_failure(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 17: If os.link fails during publication, temporary file is unlinked cleanly."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        with patch("os.link", side_effect=OSError("Simulated hard-link failure")):
            with pytest.raises(ModelStorageError, match="Atomic hard-link publication failed"):
                storage_engine.save_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    model_object=pipeline,
                )

        dataset_dir = storage_engine.storage_root / user_id / dataset_id
        assert list(dataset_dir.iterdir()) == []

    def test_existing_artifact_overwrite_prevention(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
        trained_classification_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 18: Saving to an existing model_id raises ArtifactAlreadyExistsError and preserves original."""
        user_id, dataset_id, model_id = sample_ids
        _, _, reg_pipeline = trained_regression_bundle
        _, _, clf_pipeline = trained_classification_bundle

        original_meta = storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=reg_pipeline,
        )

        with pytest.raises(ArtifactAlreadyExistsError):
            storage_engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=clf_pipeline,
            )

        # Verify original regression artifact is completely untouched
        assert (
            storage_engine.verify_checksum(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=original_meta.sha256_checksum,
            )
            is True
        )
        dataset_dir = storage_engine.storage_root / user_id / dataset_id
        assert [p.name for p in dataset_dir.iterdir()] == [f"{model_id}.joblib"]

    def test_multithreaded_concurrent_publication_same_model_id(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 19: 10 threads racing to publish the same model_id: 1 succeeds, 9 raise ArtifactAlreadyExistsError."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        num_threads = 10
        barrier = threading.Barrier(num_threads)

        def _worker() -> Tuple[str, Any]:
            barrier.wait(timeout=10.0)
            try:
                meta = storage_engine.save_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    model_object=pipeline,
                )
                return ("success", meta)
            except ArtifactAlreadyExistsError as exc:
                return ("exists", exc)

        with ThreadPoolExecutor(max_workers=num_threads) as pool:
            outcomes = list(pool.map(lambda _: _worker(), range(num_threads)))

        successes = [meta for status, meta in outcomes if status == "success"]
        rejections = [exc for status, exc in outcomes if status == "exists"]

        assert len(successes) == 1
        assert len(rejections) == num_threads - 1

        winning_meta = successes[0]
        loaded = storage_engine.load_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=winning_meta.sha256_checksum,
        )
        assert isinstance(loaded, Pipeline)

        dataset_dir = storage_engine.storage_root / user_id / dataset_id
        assert [p.name for p in dataset_dir.iterdir()] == [f"{model_id}.joblib"]


# ---------------------------------------------------------------------------
# 4. Filesystem Security & Deletion Tests (Scenarios 21 - 28)
# ---------------------------------------------------------------------------


class TestModelStorageFilesystemSecurityAndDeletion:
    """Tests for symlinks, Windows junctions, TOCTOU defense, POSIX dir_fd, and verified deletion."""

    def test_broken_and_live_symlink_rejection(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        tmp_path: Path,
    ) -> None:
        """Scenarios 21, 22, 23: Detect and reject broken symlinks and external symlinks without deleting target."""
        user_id, dataset_id, model_id = sample_ids
        dataset_dir = storage_engine.storage_root / user_id / dataset_id
        dataset_dir.mkdir(parents=True, exist_ok=True)
        artifact_path = dataset_dir / f"{model_id}.joblib"

        outside_target = tmp_path / "external_precious_file.txt"
        outside_target.write_text("DO_NOT_DELETE", encoding="utf-8")

        symlink_supported = True
        try:
            os.symlink(str(outside_target), str(artifact_path))
        except (OSError, NotImplementedError):
            symlink_supported = False

        if symlink_supported:
            # Live symlink pointing outside storage root must raise StorageSecurityError
            with pytest.raises(StorageSecurityError):
                storage_engine.artifact_exists(
                    user_id=user_id, dataset_id=dataset_id, model_id=model_id
                )
            with pytest.raises(StorageSecurityError):
                storage_engine.delete_model(
                    user_id=user_id, dataset_id=dataset_id, model_id=model_id
                )
            # External target file MUST still exist intact
            assert outside_target.exists()
            assert outside_target.read_text(encoding="utf-8") == "DO_NOT_DELETE"

            # Now remove outside_target to turn artifact_path into a BROKEN symlink
            outside_target.unlink()
            assert not artifact_path.exists()  # Path.exists() is False for broken symlink
            assert storage_engine._lstat_exists(artifact_path) is True  # lstat sees it!

            with pytest.raises(StorageSecurityError):
                storage_engine.artifact_exists(
                    user_id=user_id, dataset_id=dataset_id, model_id=model_id
                )
            with pytest.raises(StorageSecurityError):
                storage_engine.delete_model(
                    user_id=user_id, dataset_id=dataset_id, model_id=model_id
                )
        else:
            # Fallback verification on Windows without SeCreateSymbolicLinkPrivilege:
            # simulate lstat returning S_IFLNK mode
            artifact_path.write_bytes(b"placeholder")
            real_lstat = os.lstat

            def _fake_symlink_lstat(p: Any) -> os.stat_result:
                st = real_lstat(p)
                if Path(p) == artifact_path:
                    vals = list(st)
                    vals[0] = (vals[0] & ~0o170000) | 0o120000  # S_IFLNK
                    return os.stat_result(vals)
                return st

            with patch("os.lstat", side_effect=_fake_symlink_lstat):
                assert _is_symlink_or_reparse_point(os.lstat(artifact_path)) is True
                with pytest.raises(StorageSecurityError):
                    storage_engine.artifact_exists(
                        user_id=user_id, dataset_id=dataset_id, model_id=model_id
                    )
                with pytest.raises(StorageSecurityError):
                    storage_engine.delete_model(
                        user_id=user_id, dataset_id=dataset_id, model_id=model_id
                    )

    @pytest.mark.skipif(os.name != "nt", reason="Windows NTFS junction test requires Windows")
    def test_windows_ntfs_directory_junction_rejected(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
        tmp_path: Path,
    ) -> None:
        """Scenario 24: Real Windows NTFS directory junction (mklink /J) is detected via FILE_ATTRIBUTE_REPARSE_POINT."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        external_dir = tmp_path / "external_target_dir"
        external_dir.mkdir(parents=True, exist_ok=True)
        external_sentinel = external_dir / f"{model_id}.joblib"
        external_sentinel.write_bytes(b"external_data")

        user_dir = storage_engine.storage_root / user_id
        user_dir.mkdir(parents=True, exist_ok=True)
        junction_dataset_dir = user_dir / dataset_id

        # Create real NTFS junction without requiring admin privileges
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction_dataset_dir), str(external_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"mklink /J failed: {proc.stderr}"

        st_junction = os.lstat(junction_dataset_dir)
        assert _is_symlink_or_reparse_point(st_junction) is True

        with pytest.raises(StorageSecurityError, match="reparse point"):
            storage_engine.artifact_exists(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )

        with pytest.raises(StorageSecurityError, match="reparse point"):
            storage_engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=pipeline,
            )

        with pytest.raises(StorageSecurityError, match="reparse point"):
            storage_engine.delete_model(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )

        # Ensure external sentinel was not deleted
        assert external_sentinel.exists()

    def test_toctou_file_replacement_detected_via_fstat(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 25: Detect TOCTOU file replacement between pre-open lstat and open descriptor fstat."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        meta = storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )

        artifact_path = (
            storage_engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        )
        artifact_st = os.lstat(artifact_path)
        real_fstat = os.fstat
        tampered_calls = 0

        def _tampered_fstat(fd: int) -> os.stat_result:
            nonlocal tampered_calls
            st = real_fstat(fd)
            # Scope tampering strictly to the opened artifact descriptor so POSIX directory
            # descriptor verification (root_fd, user_fd, dataset_fd) reaches the artifact check.
            if stat.S_ISREG(st.st_mode) and (st.st_dev, st.st_ino) == (
                artifact_st.st_dev,
                artifact_st.st_ino,
            ):
                tampered_calls += 1
                vals = list(st)
                vals[1] = st.st_ino + 999999  # Simulate different inode / FileIndex on opened fd
                return os.stat_result(vals)
            return st

        with patch("os.fstat", side_effect=_tampered_fstat):
            with pytest.raises(StorageSecurityError, match="TOCTOU file replacement"):
                storage_engine.load_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta.sha256_checksum,
                )
        assert tampered_calls >= 1

    def test_storage_root_identity_tampering_detected(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify storage root identity tampering fails closed across both Windows and POSIX."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        meta = storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )

        # 1. Cross-platform lstat root check (Windows + POSIX _verify_storage_root_identity)
        real_lstat = os.lstat
        tampered_lstat_calls = 0
        resolved_root = storage_engine.storage_root

        def _tampered_root_lstat(p: Any) -> os.stat_result:
            nonlocal tampered_lstat_calls
            st = real_lstat(p)
            if Path(p) == resolved_root:
                tampered_lstat_calls += 1
                vals = list(st)
                vals[1] = st.st_ino + 888888
                return os.stat_result(vals)
            return st

        with patch("os.lstat", side_effect=_tampered_root_lstat):
            with pytest.raises(StorageSecurityError, match="Storage root"):
                storage_engine.load_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta.sha256_checksum,
                )
        assert tampered_lstat_calls >= 1

        # 2. POSIX-specific root_fd fstat verification inside _open_posix_dataset_dir_fd
        if storage_engine._use_posix_dir_fd:
            root_st = real_lstat(resolved_root)
            real_fstat = os.fstat
            tampered_root_fstat_calls = 0

            def _tampered_root_fstat(fd: int) -> os.stat_result:
                nonlocal tampered_root_fstat_calls
                st = real_fstat(fd)
                if stat.S_ISDIR(st.st_mode) and (st.st_dev, st.st_ino) == (
                    root_st.st_dev,
                    root_st.st_ino,
                ):
                    tampered_root_fstat_calls += 1
                    vals = list(st)
                    vals[1] = st.st_ino + 777777
                    return os.stat_result(vals)
                return st

            with patch("os.fstat", side_effect=_tampered_root_fstat):
                with pytest.raises(
                    StorageSecurityError,
                    match="Storage root inode/device changed unexpectedly.",
                ):
                    storage_engine.load_model(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta.sha256_checksum,
                    )
            assert tampered_root_fstat_calls >= 1

    def test_posix_dir_fd_execution_path_verification(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 26: Verify the POSIX dir_fd descriptor-relative methods execute cleanly."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "posix_test_root")

        if os.name == "posix":
            assert engine._use_posix_dir_fd is True
            meta = engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=pipeline,
            )
            assert engine.artifact_exists(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )
            loaded = engine.load_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=meta.sha256_checksum,
            )
            assert isinstance(loaded, Pipeline)
            assert engine.delete_model(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )
        else:
            # On Windows, test the POSIX dir_fd code path using a controlled descriptor adapter
            fd_to_path: dict[int, Path] = {}
            next_fd = 5000
            real_open = os.open
            real_close = os.close
            real_fstat = os.fstat
            real_stat = os.stat
            real_mkdir = os.mkdir
            real_link = os.link
            real_unlink = os.unlink
            real_rename = os.rename

            def _sim_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: Optional[int] = None) -> int:
                nonlocal next_fd
                resolved = fd_to_path[dir_fd] / str(path) if dir_fd is not None else Path(path)
                if resolved.is_dir():
                    fd_id = next_fd
                    next_fd += 1
                    fd_to_path[fd_id] = resolved
                    return fd_id
                clean_flags = flags & ~(
                    getattr(os, "O_DIRECTORY", 0)
                    | getattr(os, "O_NOFOLLOW", 0)
                    | getattr(os, "O_CLOEXEC", 0)
                )
                return real_open(str(resolved), clean_flags | getattr(os, "O_BINARY", 0), mode)

            def _sim_close(fd: int) -> None:
                if fd in fd_to_path:
                    del fd_to_path[fd]
                else:
                    real_close(fd)

            def _sim_fstat(fd: int) -> os.stat_result:
                if fd in fd_to_path:
                    return os.lstat(fd_to_path[fd])
                return real_fstat(fd)

            def _sim_mkdir(path: Any, mode: int = 0o777, *, dir_fd: Optional[int] = None) -> None:
                target = fd_to_path[dir_fd] / str(path) if dir_fd is not None else Path(path)
                real_mkdir(target, mode)

            def _sim_stat(path: Any, *, dir_fd: Optional[int] = None, follow_symlinks: bool = True) -> os.stat_result:
                target = fd_to_path[dir_fd] / str(path) if dir_fd is not None else Path(path)
                return os.lstat(target) if not follow_symlinks else real_stat(target)

            def _sim_link(
                src: Any,
                dst: Any,
                *,
                src_dir_fd: Optional[int] = None,
                dst_dir_fd: Optional[int] = None,
                follow_symlinks: bool = True,
            ) -> None:
                s_path = fd_to_path[src_dir_fd] / str(src) if src_dir_fd is not None else Path(src)
                d_path = fd_to_path[dst_dir_fd] / str(dst) if dst_dir_fd is not None else Path(dst)
                real_link(str(s_path), str(d_path))

            def _sim_unlink(path: Any, *, dir_fd: Optional[int] = None) -> None:
                target = fd_to_path[dir_fd] / str(path) if dir_fd is not None else Path(path)
                real_unlink(str(target))

            def _sim_rename(
                src: Any,
                dst: Any,
                *,
                src_dir_fd: Optional[int] = None,
                dst_dir_fd: Optional[int] = None,
            ) -> None:
                s_path = fd_to_path[src_dir_fd] / str(src) if src_dir_fd is not None else Path(src)
                d_path = fd_to_path[dst_dir_fd] / str(dst) if dst_dir_fd is not None else Path(dst)
                real_rename(str(s_path), str(d_path))

            engine._use_posix_dir_fd = True
            with (
                patch("os.open", side_effect=_sim_open),
                patch("os.close", side_effect=_sim_close),
                patch("os.fstat", side_effect=_sim_fstat),
                patch("os.mkdir", side_effect=_sim_mkdir),
                patch("os.stat", side_effect=_sim_stat),
                patch("os.link", side_effect=_sim_link),
                patch("os.unlink", side_effect=_sim_unlink),
                patch("os.rename", side_effect=_sim_rename),
                patch("os.fsync", return_value=None),
            ):
                meta = engine.save_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    model_object=pipeline,
                )
                assert engine.artifact_exists(
                    user_id=user_id, dataset_id=dataset_id, model_id=model_id
                )
                loaded = engine.load_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta.sha256_checksum,
                )
                assert isinstance(loaded, Pipeline)
                assert (
                    engine.delete_model(
                        user_id=user_id, dataset_id=dataset_id, model_id=model_id
                    )
                    is True
                )
                assert (
                    engine.delete_model(
                        user_id=user_id, dataset_id=dataset_id, model_id=model_id
                    )
                    is False
                )

    def test_verified_deletion_and_idempotency(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenarios 26 & 27: Individual artifact deletion verified via lstat and idempotent on repeat calls."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        artifact_path = storage_engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        assert storage_engine._lstat_exists(artifact_path) is True

        assert (
            storage_engine.delete_model(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )
            is True
        )
        assert storage_engine._lstat_exists(artifact_path) is False
        assert (
            storage_engine.artifact_exists(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )
            is False
        )

        # Second delete is idempotent and returns False
        assert (
            storage_engine.delete_model(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )
            is False
        )

    def test_permission_and_post_unlink_verification_failure_on_delete(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Scenario 28: Unlink PermissionError or post-unlink persistence raises ModelStorageError."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle

        storage_engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )

        # Case A: PermissionError during os.unlink raises ModelStorageError while file remains on disk
        with patch("os.unlink", side_effect=PermissionError("File locked by another process")):
            with pytest.raises(ModelStorageError, match="Failed to"):
                storage_engine.delete_model(
                    user_id=user_id, dataset_id=dataset_id, model_id=model_id
                )

        assert (
            storage_engine.artifact_exists(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )
            is True
        )

        # Case B: Silent no-op unlink caught by post-deletion lstat verification
        with patch("os.unlink", return_value=None):
            with pytest.raises(ModelStorageError, match="Deletion verification failed"):
                storage_engine.delete_model(
                    user_id=user_id, dataset_id=dataset_id, model_id=model_id
                )

    @staticmethod
    @contextmanager
    def _posix_mode_with_optional_stat_override(engine: ModelStorageEngine):
        """Run engine on POSIX dir_fd natively on POSIX or via controlled adapter on Windows."""
        state = {"force_stat_result": None, "target_path": None}
        if os.name == "posix":
            real_stat = os.stat
            real_fstat = os.fstat
            patched_fds: set[int] = set()
            real_open = os.open
            real_close = os.close

            def _open_wrap(path: Any, flags: int, mode: int = 0o777, *, dir_fd: Optional[int] = None) -> int:
                fd = real_open(path, flags, mode, dir_fd=dir_fd) if dir_fd is not None else real_open(path, flags, mode)
                if (
                    state["force_stat_result"] is not None
                    and state["target_path"] is not None
                    and str(path) == state["target_path"].name
                    and dir_fd is not None
                ):
                    patched_fds.add(fd)
                return fd

            def _close_wrap(fd: int) -> None:
                patched_fds.discard(fd)
                real_close(fd)

            def _stat_wrap(path: Any, *, dir_fd: Optional[int] = None, follow_symlinks: bool = True) -> os.stat_result:
                res = real_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
                if (
                    state["force_stat_result"] is not None
                    and state["target_path"] is not None
                    and str(path) == state["target_path"].name
                    and dir_fd is not None
                ):
                    return state["force_stat_result"]
                return res

            def _fstat_wrap(fd: int) -> os.stat_result:
                res = real_fstat(fd)
                if state["force_stat_result"] is not None and fd in patched_fds:
                    return state["force_stat_result"]
                return res

            with (
                patch("os.open", side_effect=_open_wrap),
                patch("os.close", side_effect=_close_wrap),
                patch("os.stat", side_effect=_stat_wrap),
                patch("os.fstat", side_effect=_fstat_wrap),
            ):
                yield state
        else:
            fd_to_path: dict[int, Path] = {}
            target_fds: set[int] = set()
            next_fd = 6000
            real_open = os.open
            real_close = os.close
            real_fstat = os.fstat
            real_stat = os.stat
            real_mkdir = os.mkdir
            real_link = os.link
            real_unlink = os.unlink
            real_rename = os.rename

            def _sim_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: Optional[int] = None) -> int:
                nonlocal next_fd
                resolved = fd_to_path[dir_fd] / str(path) if dir_fd is not None else Path(path)
                if resolved.is_dir():
                    fd_id = next_fd
                    next_fd += 1
                    fd_to_path[fd_id] = resolved
                    return fd_id
                clean_flags = flags & ~(
                    getattr(os, "O_DIRECTORY", 0)
                    | getattr(os, "O_NOFOLLOW", 0)
                    | getattr(os, "O_CLOEXEC", 0)
                )
                fd = real_open(str(resolved), clean_flags | getattr(os, "O_BINARY", 0), mode)
                if (
                    state["force_stat_result"] is not None
                    and state["target_path"] is not None
                    and resolved == state["target_path"]
                ):
                    target_fds.add(fd)
                return fd

            def _sim_close(fd: int) -> None:
                target_fds.discard(fd)
                if fd in fd_to_path:
                    del fd_to_path[fd]
                else:
                    real_close(fd)

            def _sim_fstat(fd: int) -> os.stat_result:
                if fd in fd_to_path:
                    return os.lstat(fd_to_path[fd])
                if state["force_stat_result"] is not None and fd in target_fds:
                    return state["force_stat_result"]
                return real_fstat(fd)

            def _sim_mkdir(path: Any, mode: int = 0o777, *, dir_fd: Optional[int] = None) -> None:
                target = fd_to_path[dir_fd] / str(path) if dir_fd is not None else Path(path)
                real_mkdir(target, mode)

            def _sim_stat(path: Any, *, dir_fd: Optional[int] = None, follow_symlinks: bool = True) -> os.stat_result:
                target = fd_to_path[dir_fd] / str(path) if dir_fd is not None else Path(path)
                res = os.lstat(target) if not follow_symlinks else real_stat(target)
                if (
                    state["force_stat_result"] is not None
                    and state["target_path"] is not None
                    and target == state["target_path"]
                ):
                    return state["force_stat_result"]
                return res

            def _sim_link(
                src: Any,
                dst: Any,
                *,
                src_dir_fd: Optional[int] = None,
                dst_dir_fd: Optional[int] = None,
                follow_symlinks: bool = True,
            ) -> None:
                s_path = fd_to_path[src_dir_fd] / str(src) if src_dir_fd is not None else Path(src)
                d_path = fd_to_path[dst_dir_fd] / str(dst) if dst_dir_fd is not None else Path(dst)
                real_link(str(s_path), str(d_path))

            def _sim_unlink(path: Any, *, dir_fd: Optional[int] = None) -> None:
                target = fd_to_path[dir_fd] / str(path) if dir_fd is not None else Path(path)
                real_unlink(str(target))

            def _sim_rename(
                src: Any,
                dst: Any,
                *,
                src_dir_fd: Optional[int] = None,
                dst_dir_fd: Optional[int] = None,
            ) -> None:
                s_path = fd_to_path[src_dir_fd] / str(src) if src_dir_fd is not None else Path(src)
                d_path = fd_to_path[dst_dir_fd] / str(dst) if dst_dir_fd is not None else Path(dst)
                real_rename(str(s_path), str(d_path))

            prev_mode = engine._use_posix_dir_fd
            engine._use_posix_dir_fd = True
            try:
                with (
                    patch("os.open", side_effect=_sim_open),
                    patch("os.close", side_effect=_sim_close),
                    patch("os.fstat", side_effect=_sim_fstat),
                    patch("os.mkdir", side_effect=_sim_mkdir),
                    patch("os.stat", side_effect=_sim_stat),
                    patch("os.link", side_effect=_sim_link),
                    patch("os.unlink", side_effect=_sim_unlink),
                    patch("os.rename", side_effect=_sim_rename),
                    patch("os.fsync", return_value=None),
                ):
                    yield state
            finally:
                engine._use_posix_dir_fd = prev_mode

    def test_posix_aba_same_inode_same_size_and_timestamp_collision_prevented(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify POSIX deletion refuses to unlink G2 even on simultaneous dev/ino/size/ctime/mtime collision."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "aba_root")

        meta_g1 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        st_g1 = os.lstat(artifact_path)

        def _find_same_size_generation(
            target_size: int, forbidden_checksum: str
        ) -> Tuple[Any, bytes]:
            for _ in range(100):
                scratch_id = str(uuid.uuid4())
                cand = engine.save_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=scratch_id,
                    model_object=pipeline,
                )
                scratch_path = (
                    engine.storage_root / user_id / dataset_id / f"{scratch_id}.joblib"
                )
                cand_bytes = scratch_path.read_bytes()
                scratch_path.unlink()
                if (
                    cand.size_bytes == target_size
                    and cand.sha256_checksum != forbidden_checksum
                ):
                    return cand, cand_bytes
            raise AssertionError(
                f"Failed to generate distinct artifact matching {target_size} bytes."
            )

        # Find a distinct genuine save_model generation with identical compressed byte length.
        meta_g2, g2_bytes = _find_same_size_generation(
            meta_g1.size_bytes, meta_g1.sha256_checksum
        )
        assert len(g2_bytes) == meta_g1.size_bytes

        # Case A: expected_checksum provided -> must return False and preserve G2 despite full 5-tuple stat collision.
        with self._posix_mode_with_optional_stat_override(engine) as state:
            state["target_path"] = artifact_path

            def _swap_with_full_stat_collision() -> None:
                artifact_path.unlink()
                artifact_path.write_bytes(g2_bytes)
                state["force_stat_result"] = st_g1

            deleted = engine.delete_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=meta_g1.sha256_checksum,
                _test_pause_before_unlink=_swap_with_full_stat_collision,
            )
            state["force_stat_result"] = None

        assert deleted is False
        assert engine.verify_checksum(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=meta_g2.sha256_checksum,
        ) is True
        assert isinstance(
            engine.load_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=meta_g2.sha256_checksum,
            ),
            Pipeline,
        )

        # Case B: expected_checksum=None -> must fail closed with StorageSecurityError and preserve replacement.
        g1_bytes_alt, replacement_bytes = _find_same_size_generation(
            meta_g2.size_bytes, meta_g2.sha256_checksum
        )
        st_g2 = os.lstat(artifact_path)

        with self._posix_mode_with_optional_stat_override(engine) as state:
            state["target_path"] = artifact_path

            def _swap_unverified_with_full_stat_collision() -> None:
                artifact_path.unlink()
                artifact_path.write_bytes(replacement_bytes)
                state["force_stat_result"] = st_g2

            with pytest.raises(StorageSecurityError, match="TOCTOU file replacement"):
                engine.delete_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=None,
                    _test_pause_before_unlink=_swap_unverified_with_full_stat_collision,
                )
            state["force_stat_result"] = None

        assert engine.verify_checksum(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=g1_bytes_alt.sha256_checksum,
        ) is True

    def test_posix_quarantine_detects_non_cooperative_swap_and_restores_replacement(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Simulate an uncooperative non-flock process swapping target right before quarantine rename."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "quarantine_race_root")

        meta_g1 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        dataset_dir = engine.storage_root / user_id / dataset_id
        artifact_path = dataset_dir / f"{model_id}.joblib"
        replacement_bytes = b"EXTERNAL_NON_FLOCK_REPLACEMENT_PAYLOAD"

        with self._posix_mode_with_optional_stat_override(engine):
            inner_rename = os.rename

            def _swap_right_before_rename(
                src: Any,
                dst: Any,
                *,
                src_dir_fd: Optional[int] = None,
                dst_dir_fd: Optional[int] = None,
            ) -> None:
                if "_del_" in str(dst):
                    # Simulate external non-flock process swapping artifact_path right before rename
                    artifact_path.unlink()
                    artifact_path.write_bytes(replacement_bytes)
                if src_dir_fd is not None or dst_dir_fd is not None:
                    inner_rename(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
                else:
                    inner_rename(src, dst)

            with patch("os.rename", side_effect=_swap_right_before_rename):
                with pytest.raises(
                    StorageSecurityError,
                    match="TOCTOU file replacement detected during quarantine",
                ):
                    engine.delete_model(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta_g1.sha256_checksum,
                    )

        # Swapped replacement must NOT be destroyed; Policy B leaves uncertain quarantine entry safely ignored
        assert artifact_path.exists()
        assert artifact_path.read_bytes() == replacement_bytes
        assert engine.artifact_exists(user_id=user_id, dataset_id=dataset_id, model_id=model_id) is True
        remaining_names = sorted(p.name for p in dataset_dir.iterdir())
        assert f"{model_id}.joblib" in remaining_names
        for name in remaining_names:
            if name != f"{model_id}.joblib":
                assert name.startswith(f".tmp_{model_id}_del_") and name.endswith(".tmp")

    def test_posix_f02_policy_b_recovery_paths_1222_1232_and_foreign_preservation(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify F-02 Policy B across OSError recovery (1222), post-unlink recovery (1232),
        already-existing destination non-overwrite, hard-link failure, and symlink rejection.
        """
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "f02_policy_b_root")

        # 1. OSError on unlink (1222) restores artifact and preserves any quarantine entry
        meta = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        dataset_dir = engine.storage_root / user_id / dataset_id
        artifact_path = dataset_dir / f"{model_id}.joblib"

        with self._posix_mode_with_optional_stat_override(engine):
            with patch("os.unlink", side_effect=OSError("Simulated transient EIO")):
                with pytest.raises(ModelStorageError, match="Failed to unlink artifact"):
                    engine.delete_model(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta.sha256_checksum,
                    )

        assert engine.artifact_exists(user_id=user_id, dataset_id=dataset_id, model_id=model_id) is True
        loaded = engine.load_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=meta.sha256_checksum,
        )
        assert isinstance(loaded, Pipeline)
        case1_q = [p for p in dataset_dir.iterdir() if "_del_" in p.name]
        assert len(case1_q) == 1
        case1_q[0].unlink()

        # 2. Post-unlink still-exists with st_nlink == 0 & foreign quarantine swap (1232):
        # Must NOT link foreign entry onto canonical path AND must NOT unlink foreign quarantine entry.
        planted_foreign_q: list[Path] = []
        foreign_bytes = b"FOREIGN_SUBSTITUTED_QUARANTINE_ENTRY"
        with self._posix_mode_with_optional_stat_override(engine):
            real_unlink = os.unlink

            def _unlink_and_plant_foreign(path: Any, *, dir_fd: Optional[int] = None) -> None:
                real_unlink(path, dir_fd=dir_fd)
                if "_del_" in str(path):
                    q_path = dataset_dir / str(path)
                    q_path.write_bytes(foreign_bytes)
                    planted_foreign_q.append(q_path)

            with patch("os.unlink", side_effect=_unlink_and_plant_foreign):
                with pytest.raises(ModelStorageError, match="Deletion verification failed"):
                    engine.delete_model(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta.sha256_checksum,
                    )

        assert len(planted_foreign_q) == 1
        assert planted_foreign_q[0].exists() and planted_foreign_q[0].read_bytes() == foreign_bytes
        if os.name == "posix":
            # On POSIX procfs, fd_locked has st_nlink == 0 so canonical path stays absent (never links foreign entry)
            assert not artifact_path.exists()
        # Cleanup planted test file cleanly before next subcase
        planted_foreign_q[0].unlink()
        if artifact_path.exists():
            artifact_path.unlink()

        # 3. Hard-link failure during restore fails closed without unlinking quarantine entry
        meta2 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        with self._posix_mode_with_optional_stat_override(engine):
            with patch("os.unlink", side_effect=OSError("EIO")), patch(
                "os.link", side_effect=OSError("EXDEV")
            ):
                with pytest.raises(ModelStorageError, match="Failed to unlink"):
                    engine.delete_model(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta2.sha256_checksum,
                    )
        del_entries = [p for p in dataset_dir.iterdir() if "_del_" in p.name]
        assert len(del_entries) == 1  # quarantine entry preserved, never unlinked via stale pathname
        del_entries[0].unlink()

        # 4. Destination already exists (concurrently created foreign file) -> never overwritten by restore
        meta3 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        foreign_dest_bytes = b"FOREIGN_DESTINATION_DO_NOT_OVERWRITE"
        with self._posix_mode_with_optional_stat_override(engine):
            real_unlink = os.unlink

            def _unlink_fail_after_dest_plant(path: Any, *, dir_fd: Optional[int] = None) -> None:
                if "_del_" in str(path) and not artifact_path.exists():
                    artifact_path.write_bytes(foreign_dest_bytes)
                raise OSError("Simulated unlink failure with destination already present")

            with patch("os.unlink", side_effect=_unlink_fail_after_dest_plant):
                with pytest.raises(ModelStorageError, match="Failed to unlink"):
                    engine.delete_model(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta3.sha256_checksum,
                    )
        assert artifact_path.read_bytes() == foreign_dest_bytes

    def test_f01_delete_dataset_dir_only_if_empty_preserves_staging_and_handles_missing_before_rmdir(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify F-01 only_if_empty=True preserves active .tmp staging files and vanished dir returns False."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "f01_dir_root")

        dataset_dir = engine.storage_root / user_id / dataset_id
        dataset_dir.mkdir(parents=True, exist_ok=True)
        active_stage = dataset_dir / f".tmp_{model_id}_{'a' * 32}.tmp"
        active_stage.write_bytes(b"active staging bytes")

        # only_if_empty=True must preserve active staging entries and return False
        assert (
            engine.delete_dataset_models_directory(
                user_id=user_id, dataset_id=dataset_id, only_if_empty=True
            )
            is False
        )
        assert active_stage.exists()
        assert dataset_dir.is_dir()

        # Verify regression fix: vanished directory right before rmdir returns False (not True)
        active_stage.unlink()
        if os.name == "nt":
            real_rmdir = os.rmdir

            def _vanish_on_rmdir(p: Any) -> None:
                real_rmdir(p)
                raise FileNotFoundError("vanished concurrently")

            with patch("os.rmdir", side_effect=_vanish_on_rmdir):
                assert (
                    engine.delete_dataset_models_directory(
                        user_id=user_id, dataset_id=dataset_id, only_if_empty=True
                    )
                    is False
                )
        else:
            assert (
                engine.delete_dataset_models_directory(
                    user_id=user_id, dataset_id=dataset_id, only_if_empty=True
                )
                is True
            )

        # Full save/load still intact on Windows & POSIX
        meta = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        assert engine.delete_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=meta.sha256_checksum,
        ) is True

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Windows Win32 kernel32 handle-bound deletion only runs on Windows NTFS.",
    )
    def test_windows_win32_ctypes_race_between_lstat_and_createfilew_returns_false(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Reproduce concurrent unlink between os.lstat and real kernel32.CreateFileW without WinError 6."""
        from ctypes import wintypes

        try:
            from services.ml import model_storage as ms_mod
        except ImportError:
            from backend.services.ml import model_storage as ms_mod

        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "win32_lstat_race_root")
        meta = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"

        # Behavioral verification of pointer-width Win32 declarations
        assert ms_mod._WIN32_KERNEL32 is not None
        assert ms_mod._WIN32_KERNEL32.CreateFileW.restype is wintypes.HANDLE
        assert ms_mod._WIN32_KERNEL32.GetFileInformationByHandle.restype is wintypes.BOOL
        assert ms_mod._WIN32_KERNEL32.ReadFile.restype is wintypes.BOOL
        assert ms_mod._WIN32_KERNEL32.SetFileInformationByHandle.restype is wintypes.BOOL
        assert ms_mod._WIN32_KERNEL32.CloseHandle.restype is wintypes.BOOL

        real_lstat = os.lstat
        race_state = {"unlinked": False}
        getinfo_handles: list[int] = []
        close_handles: list[int] = []
        orig_getinfo = ms_mod._WIN32_KERNEL32.GetFileInformationByHandle
        orig_close = ms_mod._WIN32_KERNEL32.CloseHandle

        def _racy_lstat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
            res = real_lstat(path, *args, **kwargs)
            if not race_state["unlinked"] and Path(path) == artifact_path:
                race_state["unlinked"] = True
                # Concurrent deleter unlinks artifact right before CreateFileW opens it
                artifact_path.unlink()
            return res

        def _spy_getinfo(h: Any, info_ptr: Any) -> Any:
            val = getattr(h, "value", h)
            getinfo_handles.append(val)
            return orig_getinfo(h, info_ptr)

        def _spy_close(h: Any) -> Any:
            val = getattr(h, "value", h)
            close_handles.append(val)
            return orig_close(h)

        with patch("os.lstat", side_effect=_racy_lstat), patch.object(
            ms_mod._WIN32_KERNEL32, "GetFileInformationByHandle", side_effect=_spy_getinfo
        ), patch.object(
            ms_mod._WIN32_KERNEL32, "CloseHandle", side_effect=_spy_close
        ):
            deleted = engine.delete_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=meta.sha256_checksum,
            )

        assert race_state["unlinked"] is True
        assert deleted is False
        # Invalid handle MUST never be passed to GetFileInformationByHandle or CloseHandle
        assert getinfo_handles == []
        assert close_handles == []

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Windows Win32 kernel32 handle-bound deletion only runs on Windows NTFS.",
    )
    def test_windows_64bit_handle_invalid_handles_and_exact_once_cleanup(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify 64-bit >32-bit handles, INVALID_HANDLE_VALUE guards, and exact-once CloseHandle."""
        from ctypes import wintypes

        try:
            from services.ml import model_storage as ms_mod
        except ImportError:
            from backend.services.ml import model_storage as ms_mod

        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "win32_handle_lifecycle_root")
        meta = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        raw_bytes = artifact_path.read_bytes()
        st = os.lstat(artifact_path)
        fake_64bit_handle = 0x00000123_00000440  # Exceeds signed 32-bit int range

        def _populate_info(info_ptr: Any, *, size: int = len(raw_bytes)) -> int:
            info_obj = ctypes.cast(
                info_ptr, ctypes.POINTER(ms_mod._WIN32_BY_HANDLE_FILE_INFORMATION)
            ).contents
            info_obj.dwFileAttributes = 0x80  # FILE_ATTRIBUTE_NORMAL
            info_obj.dwVolumeSerialNumber = st.st_dev
            info_obj.nFileIndexHigh = (st.st_ino >> 32) & 0xFFFFFFFF
            info_obj.nFileIndexLow = st.st_ino & 0xFFFFFFFF
            info_obj.nFileSizeHigh = (size >> 32) & 0xFFFFFFFF
            info_obj.nFileSizeLow = size & 0xFFFFFFFF
            info_obj.nNumberOfLinks = 1
            return 1

        # Case 1: Valid >32-bit 64-bit handle works end-to-end and closes handle exactly once
        observed: dict[str, list[Any]] = {"getinfo": [], "read": [], "setinfo": [], "close": []}
        read_state = {"offset": 0}

        def _fake_create_valid(*args: Any) -> int:
            return fake_64bit_handle

        def _fake_getinfo_valid(h: Any, info_ptr: Any) -> int:
            observed["getinfo"].append(getattr(h, "value", h))
            return _populate_info(info_ptr)

        def _fake_read_valid(h: Any, buf: Any, to_read: int, bytes_read_ptr: Any, overlapped: Any) -> int:
            observed["read"].append(getattr(h, "value", h))
            chunk = raw_bytes[read_state["offset"] : read_state["offset"] + int(to_read)]
            read_state["offset"] += len(chunk)
            ctypes.memmove(buf, chunk, len(chunk))
            ctypes.cast(bytes_read_ptr, wintypes.LPDWORD).contents.value = len(chunk)
            return 1

        def _fake_setinfo_valid(h: Any, info_class: int, info_ptr: Any, size: int) -> int:
            observed["setinfo"].append(getattr(h, "value", h))
            if artifact_path.exists():
                artifact_path.unlink()
            return 1

        def _fake_close(h: Any) -> int:
            observed["close"].append(getattr(h, "value", h))
            return 1

        kernel32 = ms_mod._WIN32_KERNEL32
        assert kernel32 is not None
        with patch.object(kernel32, "CreateFileW", side_effect=_fake_create_valid), patch.object(
            kernel32, "GetFileInformationByHandle", side_effect=_fake_getinfo_valid
        ), patch.object(
            kernel32, "ReadFile", side_effect=_fake_read_valid
        ), patch.object(
            kernel32, "SetFileInformationByHandle", side_effect=_fake_setinfo_valid
        ), patch.object(
            kernel32, "CloseHandle", side_effect=_fake_close
        ):
            assert engine.delete_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=meta.sha256_checksum,
            ) is True

        assert observed["getinfo"] == [fake_64bit_handle]
        assert observed["read"] == [fake_64bit_handle]
        assert observed["setinfo"] == [fake_64bit_handle]
        assert observed["close"] == [fake_64bit_handle]

        # Case 2: Invalid handles (INVALID_HANDLE_VALUE / HANDLE(-1) / None) never call GetInfo or CloseHandle
        meta2 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        for bad_handle in (ms_mod._WIN32_INVALID_HANDLE_VALUE, wintypes.HANDLE(-1), None):
            bad_getinfo: list[Any] = []
            bad_close: list[Any] = []

            def _fake_create_invalid(*args: Any, _bh: Any = bad_handle) -> Any:
                ctypes.set_last_error(2)  # ERROR_FILE_NOT_FOUND
                return _bh

            with patch.object(kernel32, "CreateFileW", side_effect=_fake_create_invalid), patch.object(
                kernel32, "GetFileInformationByHandle", side_effect=lambda *a: bad_getinfo.append(a) or 0
            ), patch.object(
                kernel32, "CloseHandle", side_effect=lambda *a: bad_close.append(a) or 0
            ):
                assert engine.delete_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta2.sha256_checksum,
                ) is False
            assert bad_getinfo == []
            assert bad_close == []

        # Case 3: Handle closed exactly once on API failures (GetInfo, ReadFile, SetInfo)
        st2 = os.lstat(artifact_path)

        def _fake_info_meta2(h: Any, info_ptr: Any) -> int:
            info_obj = ctypes.cast(
                info_ptr, ctypes.POINTER(ms_mod._WIN32_BY_HANDLE_FILE_INFORMATION)
            ).contents
            info_obj.dwFileAttributes = 0x80
            info_obj.dwVolumeSerialNumber = st2.st_dev
            info_obj.nFileIndexHigh = (st2.st_ino >> 32) & 0xFFFFFFFF
            info_obj.nFileIndexLow = st2.st_ino & 0xFFFFFFFF
            info_obj.nFileSizeHigh = (meta2.size_bytes >> 32) & 0xFFFFFFFF
            info_obj.nFileSizeLow = meta2.size_bytes & 0xFFFFFFFF
            info_obj.nNumberOfLinks = 1
            return 1

        # 3a: GetFileInformationByHandle fails with WinError 5
        closed_getinfo_fail: list[int] = []
        with patch.object(kernel32, "CreateFileW", return_value=fake_64bit_handle), patch.object(
            kernel32,
            "GetFileInformationByHandle",
            side_effect=lambda *a: ctypes.set_last_error(5) or 0,
        ), patch.object(
            kernel32,
            "CloseHandle",
            side_effect=lambda h: closed_getinfo_fail.append(getattr(h, "value", h)) or 1,
        ):
            with pytest.raises(ModelStorageError, match="Failed to query file handle information"):
                engine.delete_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta2.sha256_checksum,
                )
        assert closed_getinfo_fail == [fake_64bit_handle]

        # 3b: ReadFile fails -> ArtifactIntegrityError + CloseHandle once
        closed_read_fail: list[int] = []
        with patch.object(kernel32, "CreateFileW", return_value=fake_64bit_handle), patch.object(
            kernel32, "GetFileInformationByHandle", side_effect=_fake_info_meta2
        ), patch.object(
            kernel32, "ReadFile", return_value=0
        ), patch.object(
            kernel32,
            "CloseHandle",
            side_effect=lambda h: closed_read_fail.append(getattr(h, "value", h)) or 1,
        ):
            with pytest.raises(ArtifactIntegrityError, match="Failed to read artifact"):
                engine.delete_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta2.sha256_checksum,
                )
        assert closed_read_fail == [fake_64bit_handle]

        # 3c: SetFileInformationByHandle fails -> ModelStorageError + CloseHandle once
        closed_setinfo_fail: list[int] = []
        raw_bytes_2 = artifact_path.read_bytes()
        offset2 = {"n": 0}

        def _fake_read_meta2(h: Any, buf: Any, to_read: int, bytes_read_ptr: Any, ov: Any) -> int:
            chunk = raw_bytes_2[offset2["n"] : offset2["n"] + int(to_read)]
            offset2["n"] += len(chunk)
            ctypes.memmove(buf, chunk, len(chunk))
            ctypes.cast(bytes_read_ptr, wintypes.LPDWORD).contents.value = len(chunk)
            return 1

        with patch.object(kernel32, "CreateFileW", return_value=fake_64bit_handle), patch.object(
            kernel32, "GetFileInformationByHandle", side_effect=_fake_info_meta2
        ), patch.object(
            kernel32, "ReadFile", side_effect=_fake_read_meta2
        ), patch.object(
            kernel32,
            "SetFileInformationByHandle",
            side_effect=lambda *a: ctypes.set_last_error(19) or 0,
        ), patch.object(
            kernel32,
            "CloseHandle",
            side_effect=lambda h: closed_setinfo_fail.append(getattr(h, "value", h)) or 1,
        ):
            with pytest.raises(ModelStorageError, match="via handle disposition"):
                engine.delete_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta2.sha256_checksum,
                )
        assert closed_setinfo_fail == [fake_64bit_handle]

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Windows NTFS handle-bound deletion test.",
    )
    def test_windows_real_ntfs_handle_bound_deletion_and_duplicate_delete(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify real Windows NTFS handle-bound deletion under open FILE_SHARE_ALL reader and idempotency."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "win32_real_ntfs_root")

        meta = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipeline
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"

        # Real NTFS FILE_SHARE_DELETE deletion even while another Win32 handle holds FILE_SHARE_ALL
        from ctypes import wintypes

        try:
            from services.ml import model_storage as ms_mod
        except ImportError:
            from backend.services.ml import model_storage as ms_mod

        k32 = ms_mod._WIN32_KERNEL32
        assert k32 is not None
        h_reader = k32.CreateFileW(
            str(artifact_path),
            ms_mod._WIN32_GENERIC_READ,
            ms_mod._WIN32_FILE_SHARE_ALL,
            None,
            ms_mod._WIN32_OPEN_EXISTING,
            0,
            None,
        )
        assert not ms_mod._is_invalid_win32_handle(h_reader)
        try:
            # Handle-bound POSIX-disposition deletion succeeds and unlinks directory entry
            assert (
                engine.delete_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta.sha256_checksum,
                )
                is True
            )
            assert not artifact_path.exists()
            # Duplicate deletion safely returns False
            assert (
                engine.delete_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta.sha256_checksum,
                )
                is False
            )
        finally:
            k32.CloseHandle(wintypes.HANDLE(h_reader))


# ---------------------------------------------------------------------------
# 5. Windows Handle-Based Artifact Reader & FILETIME Unit / Stage Matrix Tests
# ---------------------------------------------------------------------------


def _build_win32_file_info_populator(
    *,
    ms_mod: Any,
    st: os.stat_result,
    size: int | None = None,
    attrs: int = 0x80,
    ft_high: int = 0,
    ft_low: int = 0,
) -> Any:
    """Build a deterministic GetFileInformationByHandle side_effect for Win32 reader tests."""
    target_size = st.st_size if size is None else size

    def _populate(_h: Any, info_ptr: Any) -> int:
        info_obj = ctypes.cast(
            info_ptr, ctypes.POINTER(ms_mod._WIN32_BY_HANDLE_FILE_INFORMATION)
        ).contents
        info_obj.dwFileAttributes = attrs
        info_obj.dwVolumeSerialNumber = st.st_dev
        info_obj.nFileIndexHigh = (st.st_ino >> 32) & 0xFFFFFFFF
        info_obj.nFileIndexLow = st.st_ino & 0xFFFFFFFF
        info_obj.nFileSizeHigh = (target_size >> 32) & 0xFFFFFFFF
        info_obj.nFileSizeLow = target_size & 0xFFFFFFFF
        info_obj.nNumberOfLinks = 1
        info_obj.ftLastWriteTime.dwHighDateTime = ft_high
        info_obj.ftLastWriteTime.dwLowDateTime = ft_low
        return 1

    return _populate


class TestWindowsHandleReaderAndFiletime:
    """Deterministic unit & real NTFS tests for Stage 1-5 Win32 reading and FILETIME conversion."""

    @staticmethod
    def _import_ms_mod() -> Any:
        try:
            from services.ml import model_storage as ms_mod
        except ImportError:
            from backend.services.ml import model_storage as ms_mod
        return ms_mod

    @pytest.mark.parametrize(
        "high,low,fallback_mtime,expected_seconds,expected_iso",
        [
            (0, 0, 1700000123.5, 1700000123.5, None),
            (27111902, 3577643008, 999.0, 0.0, "1970-01-01T00:00:00+00:00"),
            (30785590, 1761935360, 999.0, 1577836800.0, "2020-01-01T00:00:00+00:00"),
            (27111902, 3587643008, 999.0, 1.0, "1970-01-01T00:00:01+00:00"),
            (27111903, 5000000, 999.0, 72.2324288, None),
        ],
    )
    def test_win32_filetime_conversion_cases(
        self,
        high: int,
        low: int,
        fallback_mtime: float,
        expected_seconds: float,
        expected_iso: str | None,
    ) -> None:
        """Verify 64-bit FILETIME assembly before subtraction, high-word borrow, and 0-sentinel."""
        from ctypes import wintypes
        from datetime import datetime, timezone

        ms_mod = self._import_ms_mod()
        ft = wintypes.FILETIME(dwLowDateTime=low, dwHighDateTime=high)
        result = ms_mod._win32_filetime_to_posix_seconds(
            ft, fallback_mtime=fallback_mtime
        )
        assert result == pytest.approx(expected_seconds, abs=1e-9)
        if expected_iso is not None:
            assert (
                datetime.fromtimestamp(result, tz=timezone.utc).isoformat()
                == expected_iso
            )

    def test_win32_filetime_pre_1970_signed_behavior(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Preserve negative POSIX timestamps for non-zero pre-1970 FILETIME without fabrication."""
        from ctypes import wintypes

        ms_mod = self._import_ms_mod()
        ft = wintypes.FILETIME(dwLowDateTime=1, dwHighDateTime=0)
        result = ms_mod._win32_filetime_to_posix_seconds(ft, fallback_mtime=12345.0)
        assert result < 0.0
        assert result == pytest.approx(-11644473599.9999999, rel=1e-12)

        if os.name == "nt":
            user_id, dataset_id, model_id = sample_ids
            _, _, pipeline = trained_regression_bundle
            engine = ModelStorageEngine(storage_root=tmp_path / "win32_pre1970_root")
            engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=pipeline,
            )
            artifact_path = (
                engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
            )
            raw_bytes = artifact_path.read_bytes()
            st = os.lstat(artifact_path)
            kernel32 = ms_mod._WIN32_KERNEL32
            assert kernel32 is not None
            fake_handle = 0x00000123_00000880
            pre1970_pop = _build_win32_file_info_populator(
                ms_mod=ms_mod, st=st, ft_high=0, ft_low=1
            )
            offset = {"n": 0}

            def _read_exact(
                h: Any, buf: Any, to_read: int, bytes_ptr: Any, ov: Any
            ) -> int:
                chunk = raw_bytes[offset["n"] : offset["n"] + int(to_read)]
                offset["n"] += len(chunk)
                if chunk:
                    ctypes.memmove(buf, chunk, len(chunk))
                ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = len(chunk)
                return 1

            with patch.object(kernel32, "CreateFileW", return_value=fake_handle), patch.object(
                kernel32, "GetFileInformationByHandle", side_effect=pre1970_pop
            ), patch.object(
                kernel32, "ReadFile", side_effect=_read_exact
            ), patch.object(kernel32, "CloseHandle", return_value=1):
                # Windows UCRT datetime.fromtimestamp rejects negative timestamps with OSError/ValueError
                with pytest.raises((OSError, ValueError)):
                    engine.get_artifact_metadata(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                    )

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Win32 kernel32 handle reader only runs on Windows NTFS.",
    )
    def test_win32_read_stage1_createfilew_error_matrix(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify CreateFileW invalid handles, 2/3/5/32/security/operational errors and retry probes."""
        from ctypes import wintypes

        ms_mod = self._import_ms_mod()
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "win32_stage1_root")
        meta = engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        kernel32 = ms_mod._WIN32_KERNEL32
        assert kernel32 is not None

        # Invalid handles across immediate error classes never call GetInfo or CloseHandle
        immediate_cases = [
            (2, ArtifactNotFoundError),
            (3, ArtifactNotFoundError),
            (267, StorageSecurityError),
            (1314, StorageSecurityError),
            (1920, StorageSecurityError),
            (1921, StorageSecurityError),
            (4392, StorageSecurityError),
            (4393, StorageSecurityError),
            (21, ModelStorageError),
            (23, ModelStorageError),
            (33, ModelStorageError),
            (9999, ModelStorageError),
        ]
        for err_code, expected_exc in immediate_cases:
            for bad_handle in (
                ms_mod._WIN32_INVALID_HANDLE_VALUE,
                wintypes.HANDLE(-1),
                None,
            ):
                getinfo_calls: list[Any] = []
                close_calls: list[Any] = []

                def _fail_create(
                    *args: Any, _code: int = err_code, _bh: Any = bad_handle
                ) -> Any:
                    ctypes.set_last_error(_code)
                    return _bh

                with patch.object(
                    kernel32, "CreateFileW", side_effect=_fail_create
                ), patch.object(
                    kernel32,
                    "GetFileInformationByHandle",
                    side_effect=lambda *a: getinfo_calls.append(a) or 0,
                ), patch.object(
                    kernel32,
                    "CloseHandle",
                    side_effect=lambda *a: close_calls.append(a) or 0,
                ):
                    with pytest.raises(expected_exc) as exc_info:
                        engine.get_artifact_metadata(
                            user_id=user_id,
                            dataset_id=dataset_id,
                            model_id=model_id,
                        )
                    assert type(exc_info.value) is expected_exc
                    assert "CreateFileW" in str(exc_info.value)
                    assert f"WinError {err_code}" in str(exc_info.value)
                assert getinfo_calls == []
                assert close_calls == []

        # Exhausted retry on SAME_REGULAR_FILE: WinError 5 -> StorageSecurityError, WinError 32 -> ModelStorageError
        for retry_err, expected_exc in (
            (5, StorageSecurityError),
            (32, ModelStorageError),
        ):
            attempts = {"n": 0}
            close_calls: list[Any] = []

            def _retry_fail(*args: Any, _code: int = retry_err) -> Any:
                attempts["n"] += 1
                ctypes.set_last_error(_code)
                return ms_mod._WIN32_INVALID_HANDLE_VALUE

            with patch.object(
                kernel32, "CreateFileW", side_effect=_retry_fail
            ), patch.object(
                kernel32,
                "CloseHandle",
                side_effect=lambda *a: close_calls.append(a) or 0,
            ), patch.object(ms_mod.time, "sleep") as sleep_mock:
                with pytest.raises(expected_exc) as exc_info:
                    engine.verify_checksum(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta.sha256_checksum,
                    )
                assert type(exc_info.value) is expected_exc
                assert f"WinError {retry_err}" in str(exc_info.value)
                assert attempts["n"] == ms_mod._WIN32_READ_RETRY_ATTEMPTS
                assert sleep_mock.call_count == ms_mod._WIN32_READ_RETRY_ATTEMPTS - 1
            assert close_calls == []

        # Retry stops immediately when _inspect_windows_retry_target observes MISSING, REPLACED, or SECURITY_VIOLATION
        for probe_outcome, expected_exc in (
            ("MISSING", ArtifactNotFoundError),
            ("REPLACED", ArtifactNotFoundError),
            ("SECURITY_VIOLATION", StorageSecurityError),
            ("UNVERIFIABLE_IO_ERROR", ModelStorageError),
        ):
            attempts = {"n": 0}
            with patch.object(
                kernel32,
                "CreateFileW",
                side_effect=lambda *a: attempts.__setitem__("n", attempts["n"] + 1)
                or ctypes.set_last_error(5)
                or ms_mod._WIN32_INVALID_HANDLE_VALUE,
            ), patch.object(
                engine, "_inspect_windows_retry_target", return_value=probe_outcome
            ), patch.object(ms_mod.time, "sleep") as sleep_mock:
                with pytest.raises(expected_exc):
                    engine.load_model(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta.sha256_checksum,
                    )
                assert attempts["n"] == 1
                sleep_mock.assert_not_called()
        assert artifact_path.exists()

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Win32 kernel32 handle reader only runs on Windows NTFS.",
    )
    def test_win32_read_stage2_and_stage4_getinfo_error_matrix(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify Stage 2 & Stage 4 GetFileInformationByHandle errors, TOCTOU, drift, and single CloseHandle."""
        from ctypes import wintypes

        ms_mod = self._import_ms_mod()
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "win32_stage2_4_root")
        meta = engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        raw_bytes = artifact_path.read_bytes()
        st = os.lstat(artifact_path)
        kernel32 = ms_mod._WIN32_KERNEL32
        assert kernel32 is not None
        fake_handle = 0x00000123_00000550

        # Pre-read GetFileInformationByHandle failures never fall back to lstat metadata
        for err_code, expected_exc in (
            (5, StorageSecurityError),
            (6, ModelStorageError),
            (21, ModelStorageError),
            (50, ModelStorageError),
            (1117, ModelStorageError),
            (9999, ModelStorageError),
        ):
            closed: list[Any] = []
            with patch.object(kernel32, "CreateFileW", return_value=fake_handle), patch.object(
                kernel32,
                "GetFileInformationByHandle",
                side_effect=lambda *a, _c=err_code: ctypes.set_last_error(_c) or 0,
            ), patch.object(
                kernel32,
                "CloseHandle",
                side_effect=lambda h: closed.append(getattr(h, "value", h)) or 1,
            ):
                with pytest.raises(expected_exc) as exc_info:
                    engine.get_artifact_metadata(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                    )
                assert type(exc_info.value) is expected_exc
                assert "GetFileInformationByHandle (pre-read)" in str(exc_info.value)
                assert f"WinError {err_code}" in str(exc_info.value)
            assert closed == [fake_handle]

        # Pre-read reparse-point attribute rejected with StorageSecurityError
        closed_reparse: list[Any] = []
        with patch.object(kernel32, "CreateFileW", return_value=fake_handle), patch.object(
            kernel32,
            "GetFileInformationByHandle",
            side_effect=_build_win32_file_info_populator(
                ms_mod=ms_mod,
                st=st,
                attrs=0x400,  # FILE_ATTRIBUTE_REPARSE_POINT
            ),
        ), patch.object(
            kernel32,
            "CloseHandle",
            side_effect=lambda h: closed_reparse.append(getattr(h, "value", h)) or 1,
        ):
            with pytest.raises(StorageSecurityError):
                engine.get_artifact_metadata(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                )
        assert closed_reparse == [fake_handle]

        # Post-read GetFileInformationByHandle failure and post-probe size/FILETIME drift
        valid_pop = _build_win32_file_info_populator(
            ms_mod=ms_mod, st=st, ft_high=30785590, ft_low=1761935360
        )

        def _make_exact_reader() -> Any:
            state = {"offset": 0}

            def _read(h: Any, buf: Any, to_read: int, bytes_ptr: Any, ov: Any) -> int:
                assert ov is None
                chunk = raw_bytes[state["offset"] : state["offset"] + int(to_read)]
                state["offset"] += len(chunk)
                if chunk:
                    ctypes.memmove(buf, chunk, len(chunk))
                ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = len(chunk)
                return 1

            return _read

        # 4a: Stage 4 API error
        for err_code, expected_exc in ((5, StorageSecurityError), (6, ModelStorageError)):
            calls = {"n": 0}
            closed_post: list[Any] = []

            def _getinfo_post_fail(
                h: Any, ptr: Any, _c: int = err_code, _calls: dict[str, int] = calls
            ) -> int:
                _calls["n"] += 1
                if _calls["n"] == 1:
                    return valid_pop(h, ptr)
                ctypes.set_last_error(_c)
                return 0

            with patch.object(kernel32, "CreateFileW", return_value=fake_handle), patch.object(
                kernel32, "GetFileInformationByHandle", side_effect=_getinfo_post_fail
            ), patch.object(
                kernel32, "ReadFile", side_effect=_make_exact_reader()
            ), patch.object(
                kernel32,
                "CloseHandle",
                side_effect=lambda h: closed_post.append(getattr(h, "value", h)) or 1,
            ), patch.object(ms_mod.hashlib, "sha256") as sha_spy:
                with pytest.raises(expected_exc) as exc_info:
                    engine.verify_checksum(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta.sha256_checksum,
                    )
                assert "GetFileInformationByHandle (post-read)" in str(exc_info.value)
                assert f"WinError {err_code}" in str(exc_info.value)
                sha_spy.assert_not_called()
            assert closed_post == [fake_handle]

        # 4b: Stage 4 detects size drift or ftLastWriteTime drift after clean (TRUE, 0) EOF probe
        for post_pop in (
            _build_win32_file_info_populator(
                ms_mod=ms_mod,
                st=st,
                size=st.st_size + 1,
                ft_high=30785590,
                ft_low=1761935360,
            ),
            _build_win32_file_info_populator(
                ms_mod=ms_mod, st=st, ft_high=30785590, ft_low=1761935361
            ),
        ):
            calls = {"n": 0}
            closed_drift: list[Any] = []

            def _getinfo_drift(
                h: Any, ptr: Any, _pp: Any = post_pop, _calls: dict[str, int] = calls
            ) -> int:
                _calls["n"] += 1
                return valid_pop(h, ptr) if _calls["n"] == 1 else _pp(h, ptr)

            with patch.object(kernel32, "CreateFileW", return_value=fake_handle), patch.object(
                kernel32, "GetFileInformationByHandle", side_effect=_getinfo_drift
            ), patch.object(
                kernel32, "ReadFile", side_effect=_make_exact_reader()
            ), patch.object(
                kernel32,
                "CloseHandle",
                side_effect=lambda h: closed_drift.append(getattr(h, "value", h)) or 1,
            ), patch.object(ms_mod.hashlib, "sha256") as sha_spy:
                with pytest.raises(ArtifactIntegrityError):
                    engine.verify_checksum(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta.sha256_checksum,
                    )
                sha_spy.assert_not_called()
            assert closed_drift == [fake_handle]

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Win32 kernel32 handle reader only runs on Windows NTFS.",
    )
    def test_win32_read_stage3_synchronous_readfile_and_error_matrix(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify Stage 3 synchronous EOF probe, 38/109/33/5/23 classification, no partial checksums, and single CloseHandle."""
        from ctypes import wintypes

        ms_mod = self._import_ms_mod()
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "win32_stage3_root")
        meta = engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        raw_bytes = artifact_path.read_bytes()
        assert len(raw_bytes) > 64
        st = os.lstat(artifact_path)
        kernel32 = ms_mod._WIN32_KERNEL32
        assert kernel32 is not None
        fake_handle = 0x00000123_00000660
        valid_pop = _build_win32_file_info_populator(
            ms_mod=ms_mod,
            st=st,
            ft_high=30785590,
            ft_low=1761935360,
        )

        # Case 1: Synchronous multi-chunk read + 1-byte EOF probe (TRUE, 0) succeeds and verifies flags
        create_flags: list[tuple[int, int]] = []
        read_invocations: list[tuple[int, Any]] = []
        closed_ok: list[Any] = []
        chunk_state = {"offset": 0}

        def _capture_create(
            path: Any,
            access: int,
            share: int,
            sec: Any,
            disp: int,
            flags: int,
            tmpl: Any,
        ) -> int:
            create_flags.append((int(share), int(flags)))
            return fake_handle

        def _chunked_sync_reader(
            h: Any, buf: Any, to_read: int, bytes_ptr: Any, ov: Any
        ) -> int:
            read_invocations.append((int(to_read), ov))
            if chunk_state["offset"] < len(raw_bytes):
                step = min(32, int(to_read), len(raw_bytes) - chunk_state["offset"])
                chunk = raw_bytes[chunk_state["offset"] : chunk_state["offset"] + step]
                chunk_state["offset"] += len(chunk)
                ctypes.memmove(buf, chunk, len(chunk))
                ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = len(chunk)
                return 1
            ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = 0
            return 1

        with patch.object(kernel32, "CreateFileW", side_effect=_capture_create), patch.object(
            kernel32, "GetFileInformationByHandle", side_effect=valid_pop
        ), patch.object(
            kernel32, "ReadFile", side_effect=_chunked_sync_reader
        ), patch.object(
            kernel32,
            "CloseHandle",
            side_effect=lambda h: closed_ok.append(getattr(h, "value", h)) or 1,
        ):
            loaded_meta = engine.get_artifact_metadata(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
            )

        assert loaded_meta.sha256_checksum == meta.sha256_checksum
        assert loaded_meta.created_at == "2020-01-01T00:00:00+00:00"
        assert create_flags == [
            (
                ms_mod._WIN32_FILE_SHARE_READ_DELETE,
                ms_mod._WIN32_FILE_FLAG_BACKUP_SEMANTICS
                | ms_mod._WIN32_FILE_FLAG_OPEN_REPARSE_POINT,
            )
        ]
        # Verify FILE_FLAG_OVERLAPPED (0x40000000) absent & lpOverlapped is None on every call including 1-byte probe
        assert not (create_flags[0][1] & 0x40000000)
        assert all(ov is None for _, ov in read_invocations)
        assert read_invocations[-1][0] == 1
        assert closed_ok == [fake_handle]

        # Cases 2-7: Failure modes after partial read (chunk) or full read (EOF probe)
        failure_specs = [
            # (fail_after_full_chunks, ok_ret, bytes_out, err_code, expected_exc, expected_stage, expected_err_substr)
            (False, 1, 0, 0, ArtifactIntegrityError, "ReadFile", "premature synchronous EOF"),
            (False, 0, 0, 38, ModelStorageError, "ReadFile", "WinError 38"),
            (False, 0, 0, 109, ModelStorageError, "ReadFile", "WinError 109"),
            (False, 0, 0, 33, ModelStorageError, "ReadFile", "WinError 33"),
            (False, 0, 0, 5, StorageSecurityError, "ReadFile", "WinError 5"),
            (False, 0, 0, 23, ModelStorageError, "ReadFile", "WinError 23"),
            (False, 0, 0, 9999, ModelStorageError, "ReadFile", "WinError 9999"),
            (True, 0, 0, 38, ModelStorageError, "ReadFile (EOF probe)", "WinError 38"),
            (True, 1, 1, 0, ArtifactIntegrityError, "ReadFile (EOF probe)", "concurrently appended"),
        ]

        for (
            fail_on_probe,
            ok_ret,
            bytes_out,
            err_code,
            expected_exc,
            expected_stage,
            expected_substr,
        ) in failure_specs:
            closed_fail: list[Any] = []
            state = {"offset": 0}

            def _failing_read(
                h: Any,
                buf: Any,
                to_read: int,
                bytes_ptr: Any,
                ov: Any,
                _probe: bool = fail_on_probe,
                _ok: int = ok_ret,
                _bout: int = bytes_out,
                _err: int = err_code,
                _state: dict[str, int] = state,
            ) -> int:
                if _probe:
                    if _state["offset"] < len(raw_bytes):
                        chunk = raw_bytes[_state["offset"] : _state["offset"] + int(to_read)]
                        _state["offset"] += len(chunk)
                        ctypes.memmove(buf, chunk, len(chunk))
                        ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = len(chunk)
                        return 1
                    if _bout > 0:
                        ctypes.memmove(buf, b"X", 1)
                    ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = _bout
                    if not _ok:
                        ctypes.set_last_error(_err)
                    return _ok

                if _state["offset"] == 0:
                    partial = raw_bytes[:16]
                    _state["offset"] += len(partial)
                    ctypes.memmove(buf, partial, len(partial))
                    ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = len(partial)
                    return 1
                ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = _bout
                if not _ok:
                    ctypes.set_last_error(_err)
                return _ok

            with patch.object(kernel32, "CreateFileW", return_value=fake_handle), patch.object(
                kernel32, "GetFileInformationByHandle", side_effect=valid_pop
            ), patch.object(
                kernel32, "ReadFile", side_effect=_failing_read
            ), patch.object(
                kernel32,
                "CloseHandle",
                side_effect=lambda h: closed_fail.append(getattr(h, "value", h)) or 1,
            ), patch.object(ms_mod.hashlib, "sha256") as sha_spy:
                with pytest.raises(expected_exc) as exc_info:
                    engine.verify_checksum(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                        expected_checksum=meta.sha256_checksum,
                    )
                assert type(exc_info.value) is expected_exc
                assert f"Stage={expected_stage}" in str(exc_info.value)
                assert expected_substr in str(exc_info.value)
                # Partial buffers must be discarded and NEVER passed to SHA-256 verification
                sha_spy.assert_not_called()
            assert closed_fail == [fake_handle]

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Win32 kernel32 handle reader only runs on Windows NTFS.",
    )
    def test_win32_read_stage5_closehandle_failure_non_masking(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Verify CloseHandle failures log warnings, never retry, and never mask primary exceptions."""
        from ctypes import wintypes

        ms_mod = self._import_ms_mod()
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "win32_stage5_root")
        meta = engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        raw_bytes = artifact_path.read_bytes()
        st = os.lstat(artifact_path)
        kernel32 = ms_mod._WIN32_KERNEL32
        assert kernel32 is not None
        fake_handle = 0x00000123_00000770
        valid_pop = _build_win32_file_info_populator(
            ms_mod=ms_mod, st=st, ft_high=30785590, ft_low=1761935360
        )

        # (a) Normal read succeeds even when CloseHandle returns 0 (WinError 6), with warning logged
        closed_ok: list[Any] = []
        state = {"offset": 0}

        def _exact_read(h: Any, buf: Any, to_read: int, bytes_ptr: Any, ov: Any) -> int:
            chunk = raw_bytes[state["offset"] : state["offset"] + int(to_read)]
            state["offset"] += len(chunk)
            if chunk:
                ctypes.memmove(buf, chunk, len(chunk))
            ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = len(chunk)
            return 1

        with caplog.at_level("WARNING"), patch.object(
            kernel32, "CreateFileW", return_value=fake_handle
        ), patch.object(
            kernel32, "GetFileInformationByHandle", side_effect=valid_pop
        ), patch.object(
            kernel32, "ReadFile", side_effect=_exact_read
        ), patch.object(
            kernel32,
            "CloseHandle",
            side_effect=lambda h: closed_ok.append(getattr(h, "value", h))
            or ctypes.set_last_error(6)
            or 0,
        ):
            assert (
                engine.verify_checksum(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta.sha256_checksum,
                )
                is True
            )
        assert closed_ok == [fake_handle]
        assert any("CloseHandle failed" in rec.message and "WinError 6" in rec.message for rec in caplog.records)

        # (b) Primary ArtifactIntegrityError propagates completely unmasked if CloseHandle also fails
        closed_masked: list[Any] = []

        def _zero_bytes_eof(
            h: Any, buf: Any, to_read: int, bytes_ptr: Any, ov: Any
        ) -> int:
            ctypes.cast(bytes_ptr, wintypes.LPDWORD).contents.value = 0
            return 1

        with patch.object(kernel32, "CreateFileW", return_value=fake_handle), patch.object(
            kernel32, "GetFileInformationByHandle", side_effect=valid_pop
        ), patch.object(
            kernel32, "ReadFile", side_effect=_zero_bytes_eof
        ), patch.object(
            kernel32,
            "CloseHandle",
            side_effect=lambda h: closed_masked.append(getattr(h, "value", h))
            or ctypes.set_last_error(6)
            or 0,
        ):
            with pytest.raises(ArtifactIntegrityError, match="premature synchronous EOF"):
                engine.verify_checksum(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta.sha256_checksum,
                )
        assert closed_masked == [fake_handle]

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Real Windows NTFS sharing and deletion coexistence test.",
    )
    def test_win32_real_ntfs_reader_shares_delete_and_blocks_generic_write(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Verify live NTFS handle-bound reader share modes, writer exclusion, and metadata read."""
        from ctypes import wintypes

        ms_mod = self._import_ms_mod()
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "win32_real_ntfs_reader")
        meta = engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        k32 = ms_mod._WIN32_KERNEL32
        assert k32 is not None

        # 1. Real NTFS end-to-end Win32 read via get_artifact_metadata and load_model
        disk_meta = engine.get_artifact_metadata(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id
        )
        assert disk_meta.sha256_checksum == meta.sha256_checksum
        loaded = engine.load_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=meta.sha256_checksum,
        )
        assert loaded is not None

        # 2. Open handle with exact reader flags: GENERIC_READ + FILE_SHARE_READ | FILE_SHARE_DELETE
        h_reader = k32.CreateFileW(
            str(artifact_path),
            ms_mod._WIN32_GENERIC_READ,
            ms_mod._WIN32_FILE_SHARE_READ_DELETE,
            None,
            ms_mod._WIN32_OPEN_EXISTING,
            ms_mod._WIN32_FILE_FLAG_BACKUP_SEMANTICS
            | ms_mod._WIN32_FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        assert not ms_mod._is_invalid_win32_handle(h_reader)
        try:
            # Concurrent GENERIC_WRITE must be blocked by FILE_SHARE_READ | FILE_SHARE_DELETE (WinError 32)
            ctypes.set_last_error(0)
            h_writer = k32.CreateFileW(
                str(artifact_path),
                0x40000000,  # GENERIC_WRITE
                ms_mod._WIN32_FILE_SHARE_ALL,
                None,
                ms_mod._WIN32_OPEN_EXISTING,
                ms_mod._WIN32_FILE_FLAG_BACKUP_SEMANTICS
                | ms_mod._WIN32_FILE_FLAG_OPEN_REPARSE_POINT,
                None,
            )
            write_err = ctypes.get_last_error()
            assert ms_mod._is_invalid_win32_handle(h_writer)
            assert write_err == 32  # ERROR_SHARING_VIOLATION

            # Concurrent handle-bound reader and _delete_windows_handle_bound both succeed cleanly
            coexist_meta = engine.get_artifact_metadata(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            )
            assert coexist_meta.sha256_checksum == meta.sha256_checksum
            assert (
                engine.delete_model(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                    expected_checksum=meta.sha256_checksum,
                )
                is True
            )
        finally:
            k32.CloseHandle(wintypes.HANDLE(h_reader))


# ---------------------------------------------------------------------------
# 6. Windows Extended-Length Prefix Normalization & Containment Security Tests
# ---------------------------------------------------------------------------


class TestWindowsExtendedPrefixContainment:
    """Deterministic tests for _strip_win32_dos_extended_prefix and _verify_containment."""

    @staticmethod
    def _import_ms_mod() -> Any:
        try:
            from services.ml import model_storage as ms_mod
        except ImportError:
            from backend.services.ml import model_storage as ms_mod
        return ms_mod

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Windows DOS extended-length prefix stripping applies only when os.name == 'nt'.",
    )
    @pytest.mark.parametrize(
        "raw_input,expected_output",
        [
            (r"C:\folder\file.joblib", r"C:\folder\file.joblib"),
            (r"\\?\C:\folder\file.joblib", r"C:\folder\file.joblib"),
            (r"\\?\D:\folder\file.joblib", r"D:\folder\file.joblib"),
            (r"\\?\c:\folder\file.joblib", r"c:\folder\file.joblib"),
            (r"\\?\C:", r"C:"),
            (r"\\?\UNC\server\share\file.joblib", r"\\?\UNC\server\share\file.joblib"),
            (
                r"\\?\Volume{12345678-1234-1234-1234-1234567890ab}\file.joblib",
                r"\\?\Volume{12345678-1234-1234-1234-1234567890ab}\file.joblib",
            ),
            (r"\\.\C:\folder\file.joblib", r"\\.\C:\folder\file.joblib"),
            (r"\\?\1:\folder\file.joblib", r"\\?\1:\folder\file.joblib"),
            (r"\\?\CC:\folder\file.joblib", r"\\?\CC:\folder\file.joblib"),
            (r"\\?\C:relative\file.joblib", r"\\?\C:relative\file.joblib"),
            (r"\\?\\C:\folder\file.joblib", r"\\?\\C:\folder\file.joblib"),
            (r"\\?\É:\folder\file.joblib", r"\\?\É:\folder\file.joblib"),
            (r"\\?\\", r"\\?\\"),
        ],
    )
    def test_strip_win32_dos_extended_prefix_cases_and_idempotence(
        self, raw_input: str, expected_output: str
    ) -> None:
        """Verify strict DOS drive normalization, unchanged special/malformed prefixes, and idempotence."""
        ms_mod = self._import_ms_mod()
        once = ms_mod._strip_win32_dos_extended_prefix(raw_input)
        assert once == expected_output
        assert ms_mod._strip_win32_dos_extended_prefix(once) == expected_output

    def test_strip_win32_dos_extended_prefix_noop_on_posix(self) -> None:
        """Verify helper is a strict no-op when os.name != 'nt'."""
        ms_mod = self._import_ms_mod()
        sample = r"\\?\C:\folder\file.joblib"
        with patch.object(ms_mod.os, "name", "posix"):
            assert ms_mod._strip_win32_dos_extended_prefix(sample) == sample

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Windows drive/UNC/Volume containment tests require Windows ntpath semantics.",
    )
    def test_verify_containment_accepts_same_drive_extended_and_rejects_escapes(
        self,
        storage_engine: ModelStorageEngine,
        sample_ids: Tuple[str, str, str],
    ) -> None:
        """Accept in-root \\\\?\\<same-drive>:\\ paths while failing closed on cross-drive, UNC, Volume, and traversal."""
        user_id, dataset_id, model_id = sample_ids
        in_root_path = (
            storage_engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        )
        root_drive = storage_engine.storage_root.drive
        other_drive = "D:" if root_drive.upper() != "D:" else "E:"

        # 1. Same-drive extended-length path inside storage_root is accepted
        extended_in_root = Path(f"\\\\?\\{in_root_path}")
        with patch.object(Path, "resolve", return_value=extended_in_root):
            resolved = storage_engine._verify_containment(in_root_path)
        assert resolved == extended_in_root

        # 2-6. Genuine cross-drive, extended cross-drive, extended UNC, Volume GUID, and same-drive traversal are rejected
        rejected_targets = [
            Path(f"{other_drive}\\outside\\secret.joblib"),
            Path(f"\\\\?\\{other_drive}\\outside\\secret.joblib"),
            Path(r"\\?\UNC\server\share\secret.joblib"),
            Path(r"\\?\Volume{00000000-0000-0000-0000-000000000000}\secret.joblib"),
            Path(f"\\\\?\\{root_drive}\\outside_traversal_target.joblib"),
        ]
        for escaped in rejected_targets:
            with patch.object(Path, "resolve", return_value=escaped):
                with pytest.raises(StorageSecurityError):
                    storage_engine._verify_containment(in_root_path)

        # Genuine relative traversal path outside storage_root without mocks
        traversal_path = storage_engine.storage_root / ".." / "outside_traversal.joblib"
        with pytest.raises(StorageSecurityError, match="escapes managed storage root"):
            storage_engine._verify_containment(traversal_path)

    @pytest.mark.skipif(
        os.name != "nt",
        reason="Deterministic simulation of CPython Windows Path.resolve() \\\\?\\C:\\ deletion race.",
    )
    def test_win32_concurrent_deletion_extended_prefix_retention_classifies_not_found(
        self,
        tmp_path: Path,
        sample_ids: Tuple[str, str, str],
        trained_regression_bundle: Tuple[pd.DataFrame, Any, Pipeline],
    ) -> None:
        """Simulate Path.resolve() returning \\\\?\\C:\\... during concurrent unlink without false StorageSecurityError."""
        user_id, dataset_id, model_id = sample_ids
        _, _, pipeline = trained_regression_bundle
        engine = ModelStorageEngine(storage_root=tmp_path / "win32_containment_race")
        engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        orig_resolve = Path.resolve

        # Case 1: In-root file unlinked right inside Path.resolve(), which returns \\?\C:\... -> ArtifactNotFoundError
        race_fired = {"count": 0}

        def _racy_resolve_in_root(self_path: Path, *args: Any, **kwargs: Any) -> Path:
            if self_path == artifact_path and race_fired["count"] == 0:
                race_fired["count"] += 1
                if artifact_path.exists():
                    artifact_path.unlink()
                return Path(f"\\\\?\\{artifact_path}")
            return orig_resolve(self_path, *args, **kwargs)

        with patch.object(Path, "resolve", autospec=True, side_effect=_racy_resolve_in_root):
            with pytest.raises(ArtifactNotFoundError):
                engine.get_artifact_metadata(
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=model_id,
                )
        assert race_fired["count"] == 1

        # Case 2: list_dataset_artifacts skips the vanishing artifact cleanly with zero StorageSecurityError
        engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        race_fired_list = {"count": 0}

        def _racy_resolve_list(self_path: Path, *args: Any, **kwargs: Any) -> Path:
            if self_path == artifact_path and race_fired_list["count"] == 0:
                race_fired_list["count"] += 1
                if artifact_path.exists():
                    artifact_path.unlink()
                return Path(f"\\\\?\\{artifact_path}")
            return orig_resolve(self_path, *args, **kwargs)

        with patch.object(Path, "resolve", autospec=True, side_effect=_racy_resolve_list):
            listed = engine.list_dataset_artifacts(
                user_id=user_id,
                dataset_id=dataset_id,
            )
        assert race_fired_list["count"] == 1
        assert listed == []

        # Case 3: Genuine cross-drive / UNC escapes during deletion STILL raise StorageSecurityError
        other_drive = "D:" if engine.storage_root.drive.upper() != "D:" else "E:"
        for evil_resolved in (
            Path(f"\\\\?\\{other_drive}\\evil\\{model_id}.joblib"),
            Path(f"\\\\?\\UNC\\evil-host\\share\\{model_id}.joblib"),
        ):
            engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=pipeline,
            )

            def _racy_resolve_escape(
                self_path: Path,
                *args: Any,
                _target: Path = evil_resolved,
                **kwargs: Any,
            ) -> Path:
                if self_path == artifact_path:
                    if artifact_path.exists():
                        artifact_path.unlink()
                    return _target
                return orig_resolve(self_path, *args, **kwargs)

            with patch.object(
                Path, "resolve", autospec=True, side_effect=_racy_resolve_escape
            ):
                with pytest.raises(StorageSecurityError):
                    engine.get_artifact_metadata(
                        user_id=user_id,
                        dataset_id=dataset_id,
                        model_id=model_id,
                    )
