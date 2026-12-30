"""Production-grade ModelRegistry service coordinating ML model artifacts and PostgreSQL metadata.

Phase 08 / Mission 02 Step 3.2.

Coordinates:
- `ModelStorageEngine` for secure, symlink-safe filesystem artifact persistence.
- PostgreSQL `MLModel` table with composite foreign keys and constraints.
- `Dataset` ownership and tenant isolation.
- `LockHelper` for hierarchical PostgreSQL advisory locking (Levels 1 -> 2 -> 3 -> 4).
- Idempotent registration with request fingerprint verification.
- Model retrieval, filtering, and SHA-256 verified artifact loading.
- Durable two-phase deletion (in-transaction database delete + post-commit artifact unlinking).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Union
import uuid

from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session as SyncSession

if TYPE_CHECKING:
    from sklearn.pipeline import Pipeline

try:
    from db.locks import (
        LOCK_NS_DATASET,
        LOCK_NS_IDEMPOTENCY,
        LOCK_NS_MODEL_ID,
        LOCK_NS_MODEL_SLOT,
        LockConfigurationError,
        LockHelper,
        LockIdentity,
        LockMode,
    )
    from db.models import Dataset, MLModel
    from services.ml.model_storage import (
        ArtifactAlreadyExistsError,
        ArtifactIntegrityError,
        ArtifactNotFoundError,
        InvalidArtifactIdentifierError,
        ModelStorageEngine,
        ModelStorageError,
        StorageSecurityError,
    )
    from services.ml.schemas import (
        FeatureDriver,
        ModelArtifactMetadata,
        ProblemType,
        TrainingEngineResult,
    )
except ImportError:
    from backend.db.locks import (
        LOCK_NS_DATASET,
        LOCK_NS_IDEMPOTENCY,
        LOCK_NS_MODEL_ID,
        LOCK_NS_MODEL_SLOT,
        LockConfigurationError,
        LockHelper,
        LockIdentity,
        LockMode,
    )
    from backend.db.models import Dataset, MLModel
    from backend.services.ml.model_storage import (
        ArtifactAlreadyExistsError,
        ArtifactIntegrityError,
        ArtifactNotFoundError,
        InvalidArtifactIdentifierError,
        ModelStorageEngine,
        ModelStorageError,
        StorageSecurityError,
    )
    from backend.services.ml.schemas import (
        FeatureDriver,
        ModelArtifactMetadata,
        ProblemType,
        TrainingEngineResult,
    )

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ModelRegistryError(Exception):
    """Base exception for all ModelRegistry operations."""


class ModelNotFoundError(ModelRegistryError, KeyError):
    """Raised when a requested model record does not exist or user lacks access."""


class ModelAlreadyExistsError(ModelRegistryError, ValueError):
    """Raised when registering a model with an ID that already exists in PostgreSQL."""


class ModelSlotConflictError(ModelRegistryError):
    """Raised when an active model already occupies the (user, dataset, target, algorithm) slot."""


class IdempotencyConflictError(ModelRegistryError):
    """Raised when an idempotency key is reused with mismatched parameters or fingerprint."""


class DatasetNotFoundError(ModelRegistryError, KeyError):
    """Raised when the target dataset does not exist in PostgreSQL."""


class DatasetAccessDeniedError(ModelRegistryError, PermissionError):
    """Raised when a user attempts to register or access models for an unowned dataset."""


class ModelStatusError(ModelRegistryError):
    """Raised when attempting to load or perform actions on an inactive or corrupted model."""


class ModelArtifactMismatchError(ModelRegistryError):
    """Raised when database artifact metadata contradicts filesystem state."""


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelDeletionReceipt:
    """Proof of PostgreSQL database record deletion, enabling safe post-commit artifact unlinking.

    Trust Boundary & ABA Race Protection:
        - Carries `artifact_checksum` and `artifact_generation` (the unique SHA-256 digest
          of the generation-stamped artifact bytes). Post-commit unlinking only deletes
          the physical file if its on-disk digest matches `artifact_checksum`, preventing
          stale receipts from deleting newly registered artifact generations for the same
          `model_id`.
        - Tracks caller transaction lifecycle (`pending` -> `committed` / `rolled_back`)
          via SQLAlchemy session events when issued by `delete_model_record`, preventing
          deletion of an artifact whose database deletion transaction has not committed
          or was rolled back.

    Attributes:
        user_id: Canonical 36-char lowercase UUID string of the owning user.
        dataset_id: Canonical 36-char lowercase UUID string of the dataset.
        model_id: Canonical 36-char lowercase UUID string of the deleted model.
        artifact_path: Relative storage path of the model artifact file.
        artifact_checksum: 64-character hex SHA-256 digest of the artifact generation.
        deleted_at: UTC timestamp when the database deletion was staged.
        artifact_generation: Unique artifact generation identity (defaults to artifact_checksum).
    """

    user_id: str
    dataset_id: str
    model_id: str
    artifact_path: str
    artifact_checksum: str
    deleted_at: datetime
    artifact_generation: str = ""
    _tx_state: Dict[str, Any] = field(
        default_factory=lambda: {"status": "untracked", "issued_by_registry": False},
        repr=False,
        compare=False,
        hash=False,
    )

    def __post_init__(self) -> None:
        if not self.artifact_generation and self.artifact_checksum:
            object.__setattr__(self, "artifact_generation", self.artifact_checksum.strip().lower())

    @property
    def is_committed(self) -> bool:
        """Return True if the database deletion transaction was confirmed committed."""
        return self._tx_state.get("status") == "committed"

    @property
    def is_rolled_back(self) -> bool:
        """Return True if the database deletion transaction was rolled back."""
        return self._tx_state.get("status") == "rolled_back"

    @property
    def commit_status(self) -> str:
        """Return transaction lifecycle status ('pending', 'committed', 'rolled_back', 'untracked')."""
        return str(self._tx_state.get("status", "untracked"))


# ---------------------------------------------------------------------------
# Internal Helper Functions
# ---------------------------------------------------------------------------


def _validate_canonical_uuid(value: Union[str, uuid.UUID], field_name: str) -> str:
    """Validate and normalize an identifier into a strict 36-char lowercase UUID string."""
    if value is None or isinstance(value, bool):
        raise InvalidArtifactIdentifierError(f"Invalid {field_name}: must be a UUID string or UUID object.")
    if isinstance(value, uuid.UUID):
        return str(value).lower()
    if not isinstance(value, str):
        raise InvalidArtifactIdentifierError(
            f"Invalid {field_name}: expected str or UUID, got {type(value).__name__}."
        )
    cleaned = value.strip()
    if not cleaned or "\x00" in cleaned or any(ord(c) < 32 or c.isspace() for c in cleaned):
        raise InvalidArtifactIdentifierError(f"Invalid {field_name}: contains forbidden characters.")
    try:
        parsed = uuid.UUID(cleaned)
    except ValueError as exc:
        raise InvalidArtifactIdentifierError(f"Invalid {field_name}: '{value}' is not a valid UUID.") from exc
    canonical = str(parsed).lower()
    if cleaned.lower() != canonical:
        raise InvalidArtifactIdentifierError(f"Invalid {field_name}: must be in canonical 36-character format.")
    return canonical


def _validate_non_empty_token(value: str, field_name: str) -> str:
    """Validate a non-empty string token without control characters."""
    if value is None or not isinstance(value, str) or isinstance(value, bool):
        raise ValueError(f"Invalid {field_name}: must be a non-empty string.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"Invalid {field_name}: must not be empty or whitespace.")
    if "\x00" in cleaned or any(ord(c) < 32 for c in cleaned):
        raise ValueError(f"Invalid {field_name}: control characters are forbidden.")
    return cleaned


def _normalize_problem_type(problem_type: Union[str, ProblemType]) -> str:
    """Normalize and validate problem_type into 'regression' or 'classification'."""
    if isinstance(problem_type, ProblemType):
        raw = problem_type.value
    elif isinstance(problem_type, str):
        raw = problem_type.strip().lower()
    else:
        raise ValueError(f"Invalid problem_type: expected str or ProblemType, got {type(problem_type).__name__}.")

    if raw not in ("regression", "classification"):
        raise ValueError(f"Unsupported problem_type '{raw}'. Must be 'regression' or 'classification'.")
    return raw


# ---------------------------------------------------------------------------
# ModelRegistry Service
# ---------------------------------------------------------------------------


class ModelRegistry:
    """Production-grade service coordinating ML model artifact lifecycle and PostgreSQL metadata.

    Transaction Ownership Contract:
        All asynchronous database methods accept a caller-owned `db: AsyncSession`.
        This service performs mutations (`db.add`, `await db.flush()`, `await db.delete`),
        but NEVER calls `commit()`, `rollback()`, or `close()`. The caller retains full
        control over the transaction lifecycle.
    """

    def __init__(self, storage_engine: Optional[ModelStorageEngine] = None) -> None:
        self.storage_engine = storage_engine or ModelStorageEngine()

    # -----------------------------------------------------------------------
    # 1. Registration
    # -----------------------------------------------------------------------

    async def register_model(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        target_column: Optional[str] = None,
        algorithm_name: Optional[str] = None,
        problem_type: Optional[Union[str, ProblemType]] = None,
        metrics: Optional[Dict[str, Any]] = None,
        feature_schema: Optional[Dict[str, str]] = None,
        model: Optional[Any] = None,
        training_result: Optional[TrainingEngineResult] = None,
        artifact_metadata: Optional[ModelArtifactMetadata] = None,
        artifact_path: Optional[str] = None,
        artifact_checksum: Optional[str] = None,
        artifact_size_bytes: Optional[int] = None,
        name: Optional[str] = None,
        selected_features: Optional[List[str]] = None,
        feature_drivers: Optional[List[Union[Dict[str, Any], FeatureDriver]]] = None,
        baseline_scenario: Optional[Dict[str, Any]] = None,
        baseline_prediction: Optional[float] = None,
        baseline_predicted_class: Optional[Any] = None,
        baseline_probabilities: Optional[Dict[str, float]] = None,
        training_metadata: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
        request_fingerprint: Optional[str] = None,
        replace_existing_slot: bool = False,
        preverified_artifact: bool = False,
    ) -> MLModel:
        """Register a trained machine learning model, enforcing global lock ordering and data integrity.

        Global Lock Acquisition Sequence:
            1. Level 1: Idempotency Lock (1001) - if `idempotency_key` is provided.
            2. Level 2: Shared Dataset Lock (2001) - protects against concurrent dataset deletion.
            3. Level 3: Exclusive Model Slot Lock (3001) - protects (user, dataset, target, algo) uniqueness.
            4. Level 4: Exclusive Model ID Lock (3002) - ensures atomic model record creation.

        Caller Ownership:
            `db` session is mutated and flushed, but NOT committed.
        """
        clean_uid = _validate_canonical_uuid(user_id, "user_id")
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_mid = _validate_canonical_uuid(model_id, "model_id")

        # Extract values from training_result if supplied
        if training_result is not None:
            target_column = target_column or training_result.target_column
            algorithm_name = algorithm_name or training_result.best_algorithm_name
            problem_type = problem_type or training_result.problem_type
            if metrics is None:
                metrics = dict(training_result.test_metrics)
            feature_schema = feature_schema or dict(training_result.feature_schema)
            selected_features = selected_features or list(training_result.selected_features)
            if feature_drivers is None and training_result.feature_drivers:
                feature_drivers = [
                    d.model_dump() if hasattr(d, "model_dump") else dict(d)
                    for d in training_result.feature_drivers
                ]
            baseline_scenario = baseline_scenario or dict(training_result.baseline_scenario)
            if baseline_prediction is None:
                baseline_prediction = training_result.baseline_prediction
            if baseline_predicted_class is None:
                baseline_predicted_class = training_result.baseline_predicted_class
            if baseline_probabilities is None and training_result.baseline_probabilities:
                baseline_probabilities = dict(training_result.baseline_probabilities)
            if training_metadata is None:
                training_metadata = {
                    "total_training_rows": training_result.total_training_rows,
                    "train_split_rows": training_result.train_split_rows,
                    "test_split_rows": training_result.test_split_rows,
                    "cv_folds_used": training_result.cv_folds_used,
                    "warnings": list(training_result.warnings),
                }
            if model is None and hasattr(training_result, "fitted_pipeline"):
                model = getattr(training_result, "fitted_pipeline", None)

        # Validate mandatory core fields
        if not target_column:
            raise ValueError("target_column is required to register a model.")
        if not algorithm_name:
            raise ValueError("algorithm_name is required to register a model.")
        if not problem_type:
            raise ValueError("problem_type is required to register a model.")
        if metrics is None:
            raise ValueError("metrics dict is required to register a model.")
        if not feature_schema:
            raise ValueError("feature_schema dict is required to register a model.")

        clean_target = _validate_non_empty_token(target_column, "target_column")
        clean_algo = _validate_non_empty_token(algorithm_name, "algorithm_name")
        clean_problem_type = _normalize_problem_type(problem_type)

        if preverified_artifact:
            if model is not None:
                raise ValueError(
                    "preverified_artifact=True cannot be combined with an in-memory model object."
                )
            if artifact_metadata is None or not isinstance(artifact_metadata, ModelArtifactMetadata):
                raise ValueError(
                    "preverified_artifact=True requires a ModelArtifactMetadata instance."
                )
            meta_uid = str(artifact_metadata.user_id).strip().lower()
            meta_did = str(artifact_metadata.dataset_id).strip().lower()
            meta_mid = str(artifact_metadata.model_id).strip().lower()
            expected_rel_path = f"{clean_uid}/{clean_did}/{clean_mid}.joblib"
            actual_rel_path = str(artifact_metadata.relative_path).replace("\\", "/")
            meta_checksum = str(artifact_metadata.sha256_checksum).strip().lower()
            if (
                meta_uid != clean_uid
                or meta_did != clean_did
                or meta_mid != clean_mid
                or actual_rel_path != expected_rel_path
            ):
                raise ModelArtifactMismatchError(
                    f"Preverified artifact metadata does not match model identity "
                    f"({clean_uid}/{clean_did}/{clean_mid})."
                )
            if len(meta_checksum) != 64 or any(c not in "0123456789abcdef" for c in meta_checksum):
                raise ModelArtifactMismatchError(
                    f"Preverified artifact checksum for model '{clean_mid}' is invalid."
                )
            if artifact_metadata.size_bytes <= 0:
                raise ModelArtifactMismatchError(
                    f"Preverified artifact size_bytes for model '{clean_mid}' must be > 0."
                )
            if artifact_checksum is not None and artifact_checksum.strip().lower() != meta_checksum:
                raise ModelArtifactMismatchError(
                    f"Preverified artifact checksum does not match supplied artifact_checksum for '{clean_mid}'."
                )

        # Step 1: Level 1 Idempotency Lock (1001)
        clean_idem_key: Optional[str] = None
        if idempotency_key is not None:
            clean_idem_key = _validate_non_empty_token(idempotency_key, "idempotency_key")
            idem_ident = LockHelper.make_idempotency_identity(clean_uid, clean_did, clean_idem_key)
            await LockHelper.acquire_exclusive_xact_lock(db, idem_ident)

            # Query existing model by (user_id, dataset_id, idempotency_key)
            stmt = select(MLModel).where(
                MLModel.user_id == uuid.UUID(clean_uid),
                MLModel.dataset_id == uuid.UUID(clean_did),
                MLModel.idempotency_key == clean_idem_key,
            )
            res = await db.execute(stmt)
            existing_idem_model = res.scalar_one_or_none()
            if existing_idem_model is not None:
                # Verify request_fingerprint and core parameters match
                if request_fingerprint and existing_idem_model.request_fingerprint:
                    if existing_idem_model.request_fingerprint != request_fingerprint:
                        raise IdempotencyConflictError(
                            f"Idempotency key '{clean_idem_key}' was previously registered with "
                            f"a different request fingerprint."
                        )
                if (
                    existing_idem_model.target_column != clean_target
                    or existing_idem_model.algorithm_name != clean_algo
                    or existing_idem_model.problem_type != clean_problem_type
                ):
                    raise IdempotencyConflictError(
                        f"Idempotency key '{clean_idem_key}' was previously registered with "
                        f"different model parameters."
                    )
                logger.info(
                    "Idempotent model registration replay: returning existing model %s for key %s",
                    existing_idem_model.id,
                    clean_idem_key,
                )
                return existing_idem_model

        # Step 2: Level 2 Shared Dataset Lock (2001)
        ds_ident = LockHelper.make_dataset_identity(clean_did)
        await LockHelper.acquire_shared_xact_lock(db, ds_ident)

        # Verify dataset existence and tenant ownership in PostgreSQL
        ds_stmt = select(Dataset).where(Dataset.id == uuid.UUID(clean_did))
        ds_res = await db.execute(ds_stmt)
        dataset_row = ds_res.scalar_one_or_none()
        if dataset_row is None:
            raise DatasetNotFoundError(f"Dataset '{clean_did}' does not exist.")
        if dataset_row.user_id is None or str(dataset_row.user_id).lower() != clean_uid:
            raise DatasetAccessDeniedError(f"User '{clean_uid}' does not own dataset '{clean_did}'.")

        # Step 3: Level 3 Exclusive Model Slot Lock (3001)
        slot_ident = LockHelper.make_model_slot_identity(clean_uid, clean_did, clean_target, clean_algo)
        await LockHelper.acquire_exclusive_xact_lock(db, slot_ident)

        # Check existing active models in this slot
        slot_stmt = select(MLModel).where(
            MLModel.user_id == uuid.UUID(clean_uid),
            MLModel.dataset_id == uuid.UUID(clean_did),
            MLModel.target_column == clean_target,
            MLModel.algorithm_name == clean_algo,
            MLModel.status == "active",
        )
        slot_res = await db.execute(slot_stmt)
        active_in_slot = slot_res.scalar_one_or_none()
        if active_in_slot is not None:
            if replace_existing_slot:
                logger.info(
                    "Archiving existing active model %s in slot (%s, %s) to register new model %s",
                    active_in_slot.id,
                    clean_target,
                    clean_algo,
                    clean_mid,
                )
                active_in_slot.status = "archived"
            else:
                raise ModelSlotConflictError(
                    f"An active model already exists for slot (target='{clean_target}', algorithm='{clean_algo}'). "
                    f"Existing model ID: {active_in_slot.id}."
                )

        # Step 4: Level 4 Exclusive Model ID Lock (3002)
        mid_ident = LockHelper.make_model_id_identity(clean_mid)
        await LockHelper.acquire_exclusive_xact_lock(db, mid_ident)

        # Check model ID uniqueness
        mid_stmt = select(MLModel).where(MLModel.id == uuid.UUID(clean_mid))
        mid_res = await db.execute(mid_stmt)
        if mid_res.scalar_one_or_none() is not None:
            raise ModelAlreadyExistsError(f"Model ID '{clean_mid}' already exists in database.")

        # Step 5: Artifact Persistence & Checksum Verification
        final_rel_path: str
        final_checksum: str
        final_size_bytes: int
        published_by_registry: bool = False

        if model is not None:
            # Because we hold the Level 4 Exclusive Model ID Lock (3002, clean_mid) and
            # just verified in PostgreSQL (Step 4) that NO MLModel row exists for clean_mid,
            # any existing artifact file on disk for clean_mid is provably an unreferenced
            # orphan from a prior rolled-back registration or delayed post-commit deletion.
            if self.storage_engine.artifact_exists(
                user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
            ):
                logger.warning(
                    "Reclaiming unreferenced orphan artifact for model_id %s under Level 4 lock before publishing new generation.",
                    clean_mid,
                )
                self.storage_engine.delete_model(
                    user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
                )

            # Save pipeline through ModelStorageEngine (stamps unique generation UUID)
            saved_meta = self.storage_engine.save_model(
                user_id=clean_uid,
                dataset_id=clean_did,
                model_id=clean_mid,
                model_object=model,
            )
            published_by_registry = True
            final_rel_path = saved_meta.relative_path
            final_checksum = saved_meta.sha256_checksum
            final_size_bytes = saved_meta.size_bytes
        else:
            if preverified_artifact:
                assert artifact_metadata is not None
                final_rel_path = str(artifact_metadata.relative_path).replace("\\", "/")
                final_checksum = str(artifact_metadata.sha256_checksum).strip().lower()
                final_size_bytes = int(artifact_metadata.size_bytes)
            else:
                # Artifact already saved: verify existence and integrity
                if not self.storage_engine.artifact_exists(
                    user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
                ):
                    raise ArtifactNotFoundError(
                        f"Model artifact file for model '{clean_mid}' does not exist in managed storage."
                    )

                if artifact_metadata is not None:
                    final_rel_path = artifact_metadata.relative_path
                    final_checksum = artifact_metadata.sha256_checksum
                    final_size_bytes = artifact_metadata.size_bytes
                    if not self.storage_engine.verify_checksum(
                        user_id=clean_uid,
                        dataset_id=clean_did,
                        model_id=clean_mid,
                        expected_checksum=final_checksum,
                    ):
                        raise ArtifactIntegrityError(
                            f"Checksum verification failed for existing artifact '{clean_mid}'."
                        )
                elif artifact_checksum is not None:
                    if not self.storage_engine.verify_checksum(
                        user_id=clean_uid,
                        dataset_id=clean_did,
                        model_id=clean_mid,
                        expected_checksum=artifact_checksum,
                    ):
                        raise ArtifactIntegrityError(
                            f"Checksum verification failed for existing artifact '{clean_mid}'."
                        )
                    meta = self.storage_engine.get_artifact_metadata(
                        user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
                    )
                    final_rel_path = artifact_path or meta.relative_path
                    final_checksum = artifact_checksum
                    final_size_bytes = artifact_size_bytes or meta.size_bytes
                else:
                    meta = self.storage_engine.get_artifact_metadata(
                        user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
                    )
                    final_rel_path = meta.relative_path
                    final_checksum = meta.sha256_checksum
                    final_size_bytes = meta.size_bytes

        # Format feature drivers
        formatted_drivers: Optional[List[Dict[str, Any]]] = None
        if feature_drivers:
            formatted_drivers = [
                d.model_dump() if hasattr(d, "model_dump") else dict(d)
                for d in feature_drivers
            ]

        # Step 6: Persist MLModel entity in caller's transaction
        ml_model = MLModel(
            id=uuid.UUID(clean_mid),
            user_id=uuid.UUID(clean_uid),
            dataset_id=uuid.UUID(clean_did),
            name=name or f"{clean_algo}:{clean_target}",
            target_column=clean_target,
            problem_type=clean_problem_type,
            algorithm_name=clean_algo,
            status="active",
            artifact_path=final_rel_path,
            artifact_size_bytes=final_size_bytes,
            artifact_checksum=final_checksum,
            metrics=metrics,
            feature_schema=feature_schema,
            selected_features=selected_features or list(feature_schema.keys()),
            feature_drivers=formatted_drivers,
            baseline_scenario=baseline_scenario,
            baseline_prediction=baseline_prediction,
            baseline_predicted_class=str(baseline_predicted_class) if baseline_predicted_class is not None else None,
            baseline_probabilities=baseline_probabilities,
            training_metadata=training_metadata,
            idempotency_key=clean_idem_key,
            request_fingerprint=request_fingerprint,
        )

        try:
            db.add(ml_model)
            await db.flush()
        except Exception:
            if published_by_registry:
                # Safe pre-commit compensation: COMMIT was never attempted and this
                # transaction holds the Level 4 Exclusive Lock on clean_mid.
                try:
                    self.storage_engine.delete_model(
                        user_id=clean_uid,
                        dataset_id=clean_did,
                        model_id=clean_mid,
                        expected_checksum=final_checksum,
                    )
                    logger.info(
                        "Compensated failed database flush by unlinking uncommitted artifact %s (generation %s)",
                        clean_mid,
                        final_checksum[:12],
                    )
                except Exception as cleanup_exc:
                    logger.warning(
                        "Best-effort artifact cleanup failed after flush error for model %s: %s",
                        clean_mid,
                        cleanup_exc,
                    )
            raise

        logger.info(
            "Registered MLModel %s for user %s and dataset %s (status=active)",
            clean_mid,
            clean_uid,
            clean_did,
        )
        return ml_model

    # -----------------------------------------------------------------------
    # 2. Retrieval & Listing
    # -----------------------------------------------------------------------

    async def get_model(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        dataset_id: Optional[Union[str, uuid.UUID]] = None,
        acquire_locks: bool = False,
    ) -> MLModel:
        """Retrieve a persistent MLModel record by ID with strict tenant isolation.

        Raises:
            ModelNotFoundError: If the model does not exist or user is not the owner.
        """
        clean_uid = _validate_canonical_uuid(user_id, "user_id")
        clean_mid = _validate_canonical_uuid(model_id, "model_id")
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id") if dataset_id else None

        if acquire_locks and clean_did is not None:
            # Monotonic order: Level 2 Dataset -> Level 4 Model ID
            await LockHelper.acquire_shared_xact_lock(
                db, LockHelper.make_dataset_identity(clean_did)
            )
            await LockHelper.acquire_shared_xact_lock(
                db, LockHelper.make_model_id_identity(clean_mid)
            )

        stmt = select(MLModel).where(
            MLModel.id == uuid.UUID(clean_mid),
            MLModel.user_id == uuid.UUID(clean_uid),
        )
        if clean_did is not None:
            stmt = stmt.where(MLModel.dataset_id == uuid.UUID(clean_did))

        res = await db.execute(stmt)
        model = res.scalar_one_or_none()
        if model is None:
            raise ModelNotFoundError(
                f"Model '{clean_mid}' not found for user '{clean_uid}'"
                + (f" and dataset '{clean_did}'." if clean_did else ".")
            )
        return model

    async def load_model_pipeline(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        dataset_id: Optional[Union[str, uuid.UUID]] = None,
    ) -> Pipeline:
        """Verify model status and load the fitted scikit-learn Pipeline with SHA-256 integrity verification.

        Raises:
            ModelNotFoundError: If the model record does not exist or user lacks access.
            ModelStatusError: If the model status is not 'active'.
            ArtifactIntegrityError: If the filesystem artifact checksum does not match PostgreSQL metadata.
        """
        clean_uid = _validate_canonical_uuid(user_id, "user_id")
        clean_mid = _validate_canonical_uuid(model_id, "model_id")
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id") if dataset_id else None

        model = await self.get_model(
            db,
            user_id=clean_uid,
            model_id=clean_mid,
            dataset_id=clean_did,
            acquire_locks=False,
        )

        if model.status != "active":
            raise ModelStatusError(
                f"Cannot load pipeline for model '{clean_mid}': model status is '{model.status}' (expected 'active')."
            )

        return self.storage_engine.load_model(
            user_id=clean_uid,
            dataset_id=str(model.dataset_id),
            model_id=clean_mid,
            expected_checksum=model.artifact_checksum,
        )

    async def list_models(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        status: Optional[str] = "active",
        target_column: Optional[str] = None,
        algorithm_name: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[MLModel]:
        """List ML model records for a dataset, acquiring Level 2 Shared Dataset lock.

        Validates dataset existence and ownership before returning lightweight metadata records.
        Does not load or read artifacts from disk.
        """
        clean_uid = _validate_canonical_uuid(user_id, "user_id")
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id")

        # Level 2 Shared Dataset Lock (2001)
        ds_ident = LockHelper.make_dataset_identity(clean_did)
        await LockHelper.acquire_shared_xact_lock(db, ds_ident)

        # Verify dataset existence and tenant ownership
        ds_stmt = select(Dataset).where(Dataset.id == uuid.UUID(clean_did))
        ds_res = await db.execute(ds_stmt)
        dataset_row = ds_res.scalar_one_or_none()
        if dataset_row is None:
            raise DatasetNotFoundError(f"Dataset '{clean_did}' does not exist.")
        if dataset_row.user_id is None or str(dataset_row.user_id).lower() != clean_uid:
            raise DatasetAccessDeniedError(f"User '{clean_uid}' does not own dataset '{clean_did}'.")

        stmt = (
            select(MLModel)
            .where(
                MLModel.user_id == uuid.UUID(clean_uid),
                MLModel.dataset_id == uuid.UUID(clean_did),
            )
        )
        if status is not None:
            stmt = stmt.where(MLModel.status == status)
        if target_column is not None:
            stmt = stmt.where(MLModel.target_column == target_column)
        if algorithm_name is not None:
            stmt = stmt.where(MLModel.algorithm_name == algorithm_name)

        stmt = stmt.order_by(MLModel.created_at.desc()).limit(limit).offset(offset)
        res = await db.execute(stmt)
        return list(res.scalars().all())

    # -----------------------------------------------------------------------
    # 3. Model Deletion & Lifecycle Management
    # -----------------------------------------------------------------------

    async def delete_model_record(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        dataset_id: Optional[Union[str, uuid.UUID]] = None,
    ) -> ModelDeletionReceipt:
        """Delete an MLModel database record inside the caller's transaction and return a deletion receipt.

        Execution Protocol:
            1. Resolve dataset_id if not supplied (without locking).
            2. Level 2: Shared Dataset Lock (2001).
            3. Level 4: Exclusive Model ID Lock (3002).
            4. Delete MLModel row from database and flush.
            5. Return ModelDeletionReceipt.
            6. Physical artifact file is NOT deleted here. Caller must invoke
               `await delete_model_artifact_post_commit(post_db, receipt)` in a committed/new
               PostgreSQL transaction after `db.commit()` succeeds.
        """
        clean_uid = _validate_canonical_uuid(user_id, "user_id")
        clean_mid = _validate_canonical_uuid(model_id, "model_id")
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id") if dataset_id else None

        if clean_did is None:
            # Query dataset_id from DB before locking
            pre_stmt = select(MLModel.dataset_id).where(
                MLModel.id == uuid.UUID(clean_mid),
                MLModel.user_id == uuid.UUID(clean_uid),
            )
            pre_res = await db.execute(pre_stmt)
            found_did = pre_res.scalar_one_or_none()
            if found_did is None:
                raise ModelNotFoundError(f"Model '{clean_mid}' not found for user '{clean_uid}'.")
            clean_did = str(found_did).lower()

        # Monotonic lock order: Level 2 Dataset -> Level 4 Model ID
        ds_ident = LockHelper.make_dataset_identity(clean_did)
        await LockHelper.acquire_shared_xact_lock(db, ds_ident)

        mid_ident = LockHelper.make_model_id_identity(clean_mid)
        await LockHelper.acquire_exclusive_xact_lock(db, mid_ident)

        # Select model record to delete
        stmt = (
            select(MLModel)
            .where(
                MLModel.id == uuid.UUID(clean_mid),
                MLModel.user_id == uuid.UUID(clean_uid),
                MLModel.dataset_id == uuid.UUID(clean_did),
            )
            .with_for_update()
        )
        res = await db.execute(stmt)
        model = res.scalar_one_or_none()
        if model is None:
            raise ModelNotFoundError(f"Model '{clean_mid}' not found for user '{clean_uid}'.")

        sync_sess = getattr(db, "sync_session", None)
        if isinstance(sync_sess, SyncSession):
            tx_state: Dict[str, Any] = {"status": "pending", "issued_by_registry": True}

            def _on_after_commit(_session: Any) -> None:
                if tx_state["status"] == "pending":
                    tx_state["status"] = "committed"

            def _on_after_rollback(_session: Any) -> None:
                if tx_state["status"] == "pending":
                    tx_state["status"] = "rolled_back"

            def _on_after_soft_rollback(_session: Any, _previous_transaction: Any) -> None:
                if tx_state["status"] == "pending":
                    tx_state["status"] = "rolled_back"

            event.listen(sync_sess, "after_commit", _on_after_commit)
            event.listen(sync_sess, "after_rollback", _on_after_rollback)
            event.listen(sync_sess, "after_soft_rollback", _on_after_soft_rollback)
        else:
            tx_state = {"status": "committed", "issued_by_registry": True}

        receipt = ModelDeletionReceipt(
            user_id=clean_uid,
            dataset_id=clean_did,
            model_id=clean_mid,
            artifact_path=model.artifact_path,
            artifact_checksum=model.artifact_checksum,
            deleted_at=datetime.now(timezone.utc),
            artifact_generation=model.artifact_checksum,
            _tx_state=tx_state,
        )

        await db.delete(model)
        await db.flush()
        logger.info(
            "Deleted MLModel database record %s for user %s (caller must commit transaction)",
            clean_mid,
            clean_uid,
        )
        return receipt

    def _delete_model_artifact_post_commit_unlocked(
        self,
        receipt: ModelDeletionReceipt,
        *,
        clean_uid: str,
        clean_did: str,
        clean_mid: str,
        ignore_missing: bool = True,
        _test_pause_after_verify: Optional[Callable[[], None]] = None,
        _test_pause_before_unlink: Optional[Callable[[], None]] = None,
    ) -> bool:
        """Internal synchronous post-commit storage unlink helper.

        Callers MUST hold PostgreSQL Level 2 Shared Dataset Lock (2001) and Level 4
        Exclusive Model ID Lock (3002) via `delete_model_artifact_post_commit(db, receipt)`
        and must have verified that no active `MLModel` row exists for `clean_mid`.
        """
        if not receipt._tx_state.get("issued_by_registry", False):
            if self.storage_engine.artifact_exists(
                user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
            ):
                raise ModelRegistryError(
                    f"Cannot delete existing artifact for model '{clean_mid}' using an "
                    f"unverified deletion receipt not issued by ModelRegistry.delete_model_record."
                )

        deleted = self.storage_engine.delete_model(
            user_id=clean_uid,
            dataset_id=clean_did,
            model_id=clean_mid,
            expected_checksum=receipt.artifact_checksum,
            _test_pause_after_verify=_test_pause_after_verify,
            _test_pause_before_unlink=_test_pause_before_unlink,
        )
        if not deleted and not ignore_missing:
            # Only raise ArtifactNotFoundError if the file is truly absent on disk
            # (not when a newer generation exists and was protected from stale deletion).
            if not self.storage_engine.artifact_exists(
                user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
            ):
                raise ArtifactNotFoundError(
                    f"Artifact file for model '{clean_mid}' does not exist in managed storage."
                )
        logger.info("Post-commit artifact deletion for model %s: %s", clean_mid, deleted)
        return deleted

    async def delete_model_artifact_post_commit(
        self,
        db: AsyncSession,
        receipt: ModelDeletionReceipt,
        *,
        ignore_missing: bool = True,
        _test_pause_after_verify: Optional[Callable[[], None]] = None,
        _test_pause_before_unlink: Optional[Callable[[], None]] = None,
    ) -> bool:
        """Safely delete the physical model artifact file under PostgreSQL coordination after TX1 commit.

        Coordination & Race Protection Contract:
            1. Requires an active caller-owned `db: AsyncSession` (never runs uncoordinated).
            2. Validates `receipt` lifecycle state ('committed', issued by `delete_model_record`).
            3. Acquires Level 2 Shared Dataset Lock (`2001`, dataset_id) and Level 4 Exclusive
               Model ID Lock (`3002`, model_id) in monotonic order, serializing against concurrent
               `register_model()`, `cleanup_orphan_artifact()`, `process_tombstone()`, and
               `_cleanup_empty_untracked_dataset_dir()`.
            4. Verifies no `MLModel` row currently exists for `receipt.model_id` (protecting
               any newly registered generation including `model=None` pre-saved re-attachments).
            5. Executes descriptor/handle-bound deletion with `expected_checksum=receipt.artifact_checksum`
               via `asyncio.to_thread` while holding both transaction-scoped advisory locks.

        Returns:
            True if the exact authorized artifact generation was deleted.
            False if the artifact was already absent (when ignore_missing=True) or if an
            active database record / newer artifact generation now owns `model_id`.

        Raises:
            LockConfigurationError: If `db` is None.
            ModelRegistryError: If the receipt transaction is uncommitted, rolled back, or unverified.
            ArtifactNotFoundError: If ignore_missing=False and no active record or file exists.
        """
        if db is None:
            raise LockConfigurationError(
                "A valid database AsyncSession is required for post-commit artifact deletion."
            )
        if not isinstance(receipt, ModelDeletionReceipt):
            raise ModelRegistryError("A valid ModelDeletionReceipt is required for post-commit deletion.")

        if receipt.commit_status == "pending":
            raise ModelRegistryError(
                f"Cannot delete artifact for model '{receipt.model_id}': "
                f"database deletion transaction has not been committed."
            )
        if receipt.commit_status == "rolled_back":
            raise ModelRegistryError(
                f"Cannot delete artifact for model '{receipt.model_id}': "
                f"database deletion transaction was rolled back."
            )

        clean_uid = _validate_canonical_uuid(receipt.user_id, "user_id")
        clean_did = _validate_canonical_uuid(receipt.dataset_id, "dataset_id")
        clean_mid = _validate_canonical_uuid(receipt.model_id, "model_id")

        if not receipt._tx_state.get("issued_by_registry", False):
            if self.storage_engine.artifact_exists(
                user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
            ):
                raise ModelRegistryError(
                    f"Cannot delete existing artifact for model '{clean_mid}' using an "
                    f"unverified deletion receipt not issued by ModelRegistry.delete_model_record."
                )

        # Monotonic lock order: Level 2 Shared Dataset (2001) -> Level 4 Exclusive Model ID (3002)
        ds_ident = LockHelper.make_dataset_identity(clean_did)
        await LockHelper.acquire_shared_xact_lock(db, ds_ident)

        mid_ident = LockHelper.make_model_id_identity(clean_mid)
        await LockHelper.acquire_exclusive_xact_lock(db, mid_ident)

        # Authoritative check in PostgreSQL under Level 4 Exclusive Model ID Lock
        stmt = select(MLModel.id).where(MLModel.id == uuid.UUID(clean_mid))
        res = await db.execute(stmt)
        if res.scalar_one_or_none() is not None:
            logger.info(
                "Skipping stale post-commit deletion for model %s: active or newly registered database record exists.",
                clean_mid,
            )
            return False

        return await asyncio.to_thread(
            self._delete_model_artifact_post_commit_unlocked,
            receipt,
            clean_uid=clean_uid,
            clean_did=clean_did,
            clean_mid=clean_mid,
            ignore_missing=ignore_missing,
            _test_pause_after_verify=_test_pause_after_verify,
            _test_pause_before_unlink=_test_pause_before_unlink,
        )

    # -----------------------------------------------------------------------
    # 4. Reconciler Compatibility & Orphan Recovery Contract
    # -----------------------------------------------------------------------

    async def cleanup_orphan_artifact(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        expected_checksum: Optional[str] = None,
        _test_pause_after_verify: Optional[Callable[[], None]] = None,
        _test_pause_before_unlink: Optional[Callable[[], None]] = None,
    ) -> bool:
        """Verify under Level 2 -> Level 4 advisory locks that a model artifact is orphaned and delete it.

        Reconciler Concurrency Contract:
            1. Acquires Level 2 Shared Dataset Lock (2001) and Level 4 Exclusive Model ID Lock (3002).
               Because `register_model` also holds Level 4 Exclusive Lock (3002) from before
               `save_model` until transaction commit/rollback, this lock strictly serializes
               orphan cleanup against in-flight registrations.
            2. Queries PostgreSQL `ml_models` for `(model_id, user_id, dataset_id)`.
            3. If a database record exists in `ml_models`, NEVER deletes the artifact (returns False).
            4. If no database record exists, verifies the on-disk artifact exists and matches
               `expected_checksum` (if provided), then unlinks that exact generation.
            5. Idempotent: returns False if the artifact is already missing or belongs to a
               different generation.
        """
        clean_uid = _validate_canonical_uuid(user_id, "user_id")
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_mid = _validate_canonical_uuid(model_id, "model_id")

        # Monotonic lock order: Level 2 Shared Dataset -> Level 4 Exclusive Model ID
        ds_ident = LockHelper.make_dataset_identity(clean_did)
        await LockHelper.acquire_shared_xact_lock(db, ds_ident)

        mid_ident = LockHelper.make_model_id_identity(clean_mid)
        await LockHelper.acquire_exclusive_xact_lock(db, mid_ident)

        # Authoritative check in PostgreSQL under Level 4 Exclusive Lock
        stmt = select(MLModel).where(
            MLModel.id == uuid.UUID(clean_mid),
            MLModel.user_id == uuid.UUID(clean_uid),
            MLModel.dataset_id == uuid.UUID(clean_did),
        )
        res = await db.execute(stmt)
        existing_model = res.scalar_one_or_none()
        if existing_model is not None:
            logger.info(
                "Skipping orphan cleanup for model %s: active/persisted database record exists.",
                clean_mid,
            )
            return False

        if not self.storage_engine.artifact_exists(
            user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
        ):
            return False

        try:
            disk_meta = self.storage_engine.get_artifact_metadata(
                user_id=clean_uid, dataset_id=clean_did, model_id=clean_mid
            )
        except ArtifactNotFoundError:
            return False

        target_checksum = expected_checksum.strip().lower() if expected_checksum else disk_meta.sha256_checksum
        if disk_meta.sha256_checksum.lower() != target_checksum:
            logger.info(
                "Skipping stale orphan cleanup for model %s: expected generation %s, found %s.",
                clean_mid,
                target_checksum[:12],
                disk_meta.sha256_checksum[:12],
            )
            return False

        deleted = self.storage_engine.delete_model(
            user_id=clean_uid,
            dataset_id=clean_did,
            model_id=clean_mid,
            expected_checksum=target_checksum,
            _test_pause_after_verify=_test_pause_after_verify,
            _test_pause_before_unlink=_test_pause_before_unlink,
        )
        logger.info("Reconciler orphan artifact cleanup for model %s: %s", clean_mid, deleted)
        return deleted

    async def reconcile_dataset_models(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
    ) -> List[str]:
        """Sweep `<user_id>/<dataset_id>/` and safely remove unreferenced orphan model artifacts.

        Acquires Level 2 Shared Dataset Lock (2001) followed by Level 4 Exclusive Model ID
        Locks (3002) in deterministic sorted order for each discovered on-disk artifact.

        Returns:
            List of canonical `model_id` strings whose orphaned artifacts were removed.
        """
        clean_uid = _validate_canonical_uuid(user_id, "user_id")
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id")

        ds_ident = LockHelper.make_dataset_identity(clean_did)
        await LockHelper.acquire_shared_xact_lock(db, ds_ident)

        disk_artifacts = self.storage_engine.list_dataset_artifacts(
            user_id=clean_uid,
            dataset_id=clean_did,
        )
        cleaned_model_ids: List[str] = []
        for meta in sorted(disk_artifacts, key=lambda m: m.model_id):
            removed = await self.cleanup_orphan_artifact(
                db,
                user_id=clean_uid,
                dataset_id=clean_did,
                model_id=meta.model_id,
                expected_checksum=meta.sha256_checksum,
            )
            if removed:
                cleaned_model_ids.append(meta.model_id)
        return cleaned_model_ids

    async def archive_model(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        dataset_id: Optional[Union[str, uuid.UUID]] = None,
    ) -> MLModel:
        """Transition an active model to 'archived' status within the caller's transaction."""
        model = await self.get_model(
            db, user_id=user_id, model_id=model_id, dataset_id=dataset_id, acquire_locks=True
        )
        model.status = "archived"
        await db.flush()
        return model

    async def mark_model_corrupted(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        dataset_id: Optional[Union[str, uuid.UUID]] = None,
        error_message: Optional[str] = None,
    ) -> MLModel:
        """Transition a model to 'corrupted' status upon checksum failure or deserialization error."""
        model = await self.get_model(
            db, user_id=user_id, model_id=model_id, dataset_id=dataset_id, acquire_locks=True
        )
        model.status = "corrupted"
        if error_message and model.training_metadata is not None:
            updated_meta = dict(model.training_metadata)
            updated_meta["corruption_error"] = error_message
            model.training_metadata = updated_meta
        await db.flush()
        return model
