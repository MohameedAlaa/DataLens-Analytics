"""DataLens Machine Learning & Predictive Modeling Service Package (Phase 08 / DL-GAP-07).

Uses PEP 562 lazy attribute loading so importing lightweight submodules (such as
`services.ml.model_storage` or `services.ml.reconciler` during FastAPI startup) does
not eagerly import `scikit-learn` / `scipy` (~63 MB RSS saved on Render Free 512 MB).
"""

from __future__ import annotations

import importlib
from typing import Any, Dict, Tuple

_LAZY_EXPORTS: Dict[str, Tuple[str, str]] = {
    # Locks
    "LOCK_NS_DATASET": ("db.locks", "LOCK_NS_DATASET"),
    "LOCK_NS_IDEMPOTENCY": ("db.locks", "LOCK_NS_IDEMPOTENCY"),
    "LOCK_NS_MODEL_ID": ("db.locks", "LOCK_NS_MODEL_ID"),
    "LOCK_NS_MODEL_SLOT": ("db.locks", "LOCK_NS_MODEL_SLOT"),
    "LOCK_NS_RECONCILER": ("db.locks", "LOCK_NS_RECONCILER"),
    "InvalidLockIdentityError": ("db.locks", "InvalidLockIdentityError"),
    "LockAcquisitionError": ("db.locks", "LockAcquisitionError"),
    "LockAcquisitionResult": ("db.locks", "LockAcquisitionResult"),
    "LockConfigurationError": ("db.locks", "LockConfigurationError"),
    "LockError": ("db.locks", "LockError"),
    "LockHelper": ("db.locks", "LockHelper"),
    "LockIdentity": ("db.locks", "LockIdentity"),
    "LockMode": ("db.locks", "LockMode"),
    "LockNamespace": ("db.locks", "LockNamespace"),
    "LockOrderViolationError": ("db.locks", "LockOrderViolationError"),
    "LockScope": ("db.locks", "LockScope"),
    "SessionLockHandle": ("db.locks", "SessionLockHandle"),
    # Schemas
    "FeatureDriver": ("services.ml.schemas", "FeatureDriver"),
    "FeatureScreeningItem": ("services.ml.schemas", "FeatureScreeningItem"),
    "ModelArtifactMetadata": ("services.ml.schemas", "ModelArtifactMetadata"),
    "ModelCandidateMetrics": ("services.ml.schemas", "ModelCandidateMetrics"),
    "ProblemType": ("services.ml.schemas", "ProblemType"),
    "SinglePredictionResult": ("services.ml.schemas", "SinglePredictionResult"),
    "TargetValidationResult": ("services.ml.schemas", "TargetValidationResult"),
    "TrainingEngineResult": ("services.ml.schemas", "TrainingEngineResult"),
    # Predictive Engine (heavy sklearn/scipy — loaded lazily on demand)
    "PredictiveEngine": ("services.ml.predictive_engine", "PredictiveEngine"),
    # Model Storage
    "ALLOWED_DATALENS_ESTIMATORS": ("services.ml.model_storage", "ALLOWED_DATALENS_ESTIMATORS"),
    "ArtifactAlreadyExistsError": ("services.ml.model_storage", "ArtifactAlreadyExistsError"),
    "ArtifactIntegrityError": ("services.ml.model_storage", "ArtifactIntegrityError"),
    "ArtifactNotFoundError": ("services.ml.model_storage", "ArtifactNotFoundError"),
    "IncompatibleArtifactError": ("services.ml.model_storage", "IncompatibleArtifactError"),
    "InvalidArtifactIdentifierError": ("services.ml.model_storage", "InvalidArtifactIdentifierError"),
    "ModelStorageEngine": ("services.ml.model_storage", "ModelStorageEngine"),
    "ModelStorageError": ("services.ml.model_storage", "ModelStorageError"),
    "StorageSecurityError": ("services.ml.model_storage", "StorageSecurityError"),
    # Registry
    "DatasetAccessDeniedError": ("services.ml.registry", "DatasetAccessDeniedError"),
    "DatasetNotFoundError": ("services.ml.registry", "DatasetNotFoundError"),
    "IdempotencyConflictError": ("services.ml.registry", "IdempotencyConflictError"),
    "ModelAlreadyExistsError": ("services.ml.registry", "ModelAlreadyExistsError"),
    "ModelArtifactMismatchError": ("services.ml.registry", "ModelArtifactMismatchError"),
    "ModelDeletionReceipt": ("services.ml.registry", "ModelDeletionReceipt"),
    "ModelNotFoundError": ("services.ml.registry", "ModelNotFoundError"),
    "ModelRegistry": ("services.ml.registry", "ModelRegistry"),
    "ModelRegistryError": ("services.ml.registry", "ModelRegistryError"),
    "ModelSlotConflictError": ("services.ml.registry", "ModelSlotConflictError"),
    "ModelStatusError": ("services.ml.registry", "ModelStatusError"),
    # Reconciler
    "DatasetReconciliationSummary": ("services.ml.reconciler", "DatasetReconciliationSummary"),
    "ModelReconcilerWorker": ("services.ml.reconciler", "ModelReconcilerWorker"),
    "ReconcilerConfig": ("services.ml.reconciler", "ReconcilerConfig"),
    "ReconcilerCycleMetrics": ("services.ml.reconciler", "ReconcilerCycleMetrics"),
    "ReconcilerStatus": ("services.ml.reconciler", "ReconcilerStatus"),
    "TombstoneCleanupResult": ("services.ml.reconciler", "TombstoneCleanupResult"),
    "model_reconciler_worker": ("services.ml.reconciler", "model_reconciler_worker"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    try:
        mod = importlib.import_module(mod_name)
    except ImportError:
        mod = importlib.import_module(f"backend.{mod_name}")
    value = getattr(mod, attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(list(globals().keys()) + list(_LAZY_EXPORTS.keys())))


__all__ = list(_LAZY_EXPORTS.keys())
