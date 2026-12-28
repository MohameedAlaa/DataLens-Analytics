"""PostgreSQL-backed JobQueueService for DataLens Analytics (Phase 08, Mission 03, Step 2B).

Implements the stakeholder-approved 9-operation transaction ownership matrix
(Decisions D-01 through D-08):

Queue-Owned Short-Transaction Operations (5 — open dedicated READ COMMITTED sessions
via `session_factory`, set bounded `SET LOCAL lock_timeout` / `statement_timeout`,
commit/rollback internally, and perform ZERO external I/O):
    1. `claim_next_job` (2-statement SKIP LOCKED + post-lock MATERIALIZED clock_timestamp)
    2. `heartbeat_job` (Phase 1 FOR UPDATE + Phase 2 MATERIALIZED clock_timestamp)
    3. `fail_or_retry_job` (TX1 pure queue + separated TX2 Dataset failure sync under Lock 2001)
    4. `yield_job_for_shutdown` (TX1 cooperative yield w/ attempt refund + optional TX2 sync)
    5. `sweep_expired_leases` (TX1 SKIP LOCKED batch + separated TX2 Dataset failure sync)

Caller-Owned Transaction Operations (4 — accept caller's `db: AsyncSession`, assert
`READ COMMITTED` fail-closed without mutating caller isolation, NEVER call `commit()`,
`rollback()`, or `close()` on the caller's session):
    6. `enqueue_job` (Lock 2001 Shared + Dataset ownership check + SAVEPOINT dedup)
    7. `complete_job` (Phase 1 FOR UPDATE + Phase 2 MATERIALIZED clock_timestamp)
    8. `complete_and_activate_job` (Lock 2001 Exclusive -> Dataset FOR UPDATE -> complete_job -> activate)
    9. `complete_ml_training_job` (ModelRegistry.register_model(model=None) [1001->2001(S)->3001->3002]
       -> complete_job inside SAVEPOINT so stale lease rolls back flushed MLModel cleanly)

Important Architectural Boundary:
    PostgreSQL `claim_epoch` and post-lock `clock_timestamp()` strictly fence database
    mutations and publication visibility. They do NOT cancel already-dispatched external
    Gemini HTTP requests, ChromaDB SDK calls, or filesystem writes (Step 3 owns
    version-salted staging and orphan recovery).
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import hmac
import json
import logging
import re
import time
from typing import Any, AsyncIterator, Dict, FrozenSet, List, Optional, Sequence, Tuple, Union
import uuid

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

try:
    from sqlalchemy.exc import EmulatedDBAPIException as _TrustedDBAPIWrapperError
except ImportError:  # pragma: no cover - SQLAlchemy <2.1 compatibility fallback
    try:
        from sqlalchemy.connectors.asyncio import (  # type: ignore[assignment]
            AsyncAdapt_Error as _TrustedDBAPIWrapperError,
        )
    except ImportError:
        _TrustedDBAPIWrapperError = ()  # type: ignore[assignment]

try:
    from db.locks import LockHelper, LockMode
    from db.models.core import Dataset, ProcessingJob
    from db.models.ml_model import MLModel
    from services.ml.model_storage import (
        ArtifactIntegrityError,
        ArtifactNotFoundError,
        InvalidArtifactIdentifierError,
        ModelStorageEngine,
        StorageSecurityError,
    )
    from services.ml.registry import (
        DatasetAccessDeniedError,
        DatasetNotFoundError,
        IdempotencyConflictError,
        ModelAlreadyExistsError,
        ModelArtifactMismatchError,
        ModelRegistry,
        ModelSlotConflictError,
    )
    from services.ml.schemas import ModelArtifactMetadata
except ImportError:
    from backend.db.locks import LockHelper, LockMode
    from backend.db.models.core import Dataset, ProcessingJob
    from backend.db.models.ml_model import MLModel
    from backend.services.ml.model_storage import (
        ArtifactIntegrityError,
        ArtifactNotFoundError,
        InvalidArtifactIdentifierError,
        ModelStorageEngine,
        StorageSecurityError,
    )
    from backend.services.ml.registry import (
        DatasetAccessDeniedError,
        DatasetNotFoundError,
        IdempotencyConflictError,
        ModelAlreadyExistsError,
        ModelArtifactMismatchError,
        ModelRegistry,
        ModelSlotConflictError,
    )
    from backend.services.ml.schemas import ModelArtifactMetadata

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Canonical Enumerations & Constants (D-01, D-04)
# ---------------------------------------------------------------------------


class JobStatus(str, Enum):
    """Canonical 4-state job lifecycle vocabulary (D-01)."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class JobType(str, Enum):
    """Approved service-layer job-type allowlist (D-01)."""

    INGESTION = "ingestion"
    VECTOR_REBUILD = "vector_rebuild"
    ML_TRAINING = "ml_training"


VECTOR_JOB_TYPES: FrozenSet[str] = frozenset(
    {JobType.INGESTION.value, JobType.VECTOR_REBUILD.value}
)
ALLOWED_JOB_TYPES: FrozenSet[str] = frozenset(m.value for m in JobType)

_MAX_ERROR_MESSAGE_LENGTH = 2000
_SECRET_URL_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:/\s]+:)([^@/\s]+)(@)")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class JobQueueError(Exception):
    """Base exception for all JobQueueService errors."""


class InvalidJobRequestError(JobQueueError, ValueError):
    """Raised when caller arguments violate queue contract invariants."""


class UnsupportedJobTypeError(InvalidJobRequestError):
    """Raised when a job_type is outside the approved service allowlist (D-01)."""


class IsolationLevelError(JobQueueError):
    """Raised when a caller-owned PostgreSQL transaction is not READ COMMITTED (D-08)."""


class DuplicateActiveJobError(JobQueueError):
    """Raised when enqueue_job violates a D-01 active partial unique index and allow_existing=False."""


class DatasetOwnershipError(JobQueueError):
    """Raised when the target dataset does not exist or is not owned by the specified user."""


class JobNotFoundError(JobQueueError, KeyError):
    """Raised when a referenced job cannot be located."""


# ---------------------------------------------------------------------------
# Configurable Operational Policy (D-04 Initial Hypotheses)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class JobQueueConfig:
    """Configurable operational policy hypotheses for JobQueueService (D-04).

    All timing and retry thresholds are explicitly configurable rather than
    hardcoded throughout the codebase.
    """

    lease_duration_seconds: float = 120.0
    heartbeat_interval_seconds: float = 20.0
    self_fence_margin_seconds: float = 30.0
    lock_timeout_ms: int = 5000
    statement_timeout_ms: int = 5000
    shutdown_yield_timeout_ms: int = 2000
    default_max_attempts: int = 4
    retry_backoff_seconds: Tuple[float, ...] = (30.0, 60.0, 120.0)
    max_shutdown_yields: int = 5
    retention_grace_seconds: float = 300.0
    allowed_job_types: FrozenSet[str] = field(default_factory=lambda: ALLOWED_JOB_TYPES)
    vector_job_types: FrozenSet[str] = field(default_factory=lambda: VECTOR_JOB_TYPES)

    def __post_init__(self) -> None:
        if self.lease_duration_seconds <= 0:
            raise InvalidJobRequestError("lease_duration_seconds must be > 0.")
        if self.heartbeat_interval_seconds <= 0:
            raise InvalidJobRequestError("heartbeat_interval_seconds must be > 0.")
        if self.self_fence_margin_seconds < 0:
            raise InvalidJobRequestError("self_fence_margin_seconds must be >= 0.")
        if self.self_fence_margin_seconds >= self.lease_duration_seconds:
            raise InvalidJobRequestError(
                "self_fence_margin_seconds must be strictly less than lease_duration_seconds."
            )
        if self.lock_timeout_ms <= 0:
            raise InvalidJobRequestError("lock_timeout_ms must be > 0.")
        if self.statement_timeout_ms <= 0:
            raise InvalidJobRequestError("statement_timeout_ms must be > 0.")
        if self.shutdown_yield_timeout_ms <= 0:
            raise InvalidJobRequestError("shutdown_yield_timeout_ms must be > 0.")
        if self.default_max_attempts < 1:
            raise InvalidJobRequestError("default_max_attempts must be >= 1.")
        if not self.retry_backoff_seconds or any(b < 0 for b in self.retry_backoff_seconds):
            raise InvalidJobRequestError(
                "retry_backoff_seconds must be a non-empty tuple of non-negative values."
            )
        validated_max_yields = _validate_max_yields(
            self.max_shutdown_yields, field_name="max_shutdown_yields"
        )
        object.__setattr__(self, "max_shutdown_yields", validated_max_yields)
        if self.retention_grace_seconds < 0:
            raise InvalidJobRequestError("retention_grace_seconds must be >= 0.")

        if isinstance(self.allowed_job_types, (str, bytes)):
            raise InvalidJobRequestError("allowed_job_types must be a collection of job type strings.")
        try:
            normalized_allowed = frozenset(self.allowed_job_types)
        except TypeError as exc:
            raise InvalidJobRequestError("allowed_job_types must be iterable.") from exc
        if not normalized_allowed or any(
            not isinstance(jt, str) or not jt.strip() or jt != jt.strip() or "\x00" in jt
            for jt in normalized_allowed
        ):
            raise InvalidJobRequestError(
                "allowed_job_types must contain non-empty trimmed job type strings without NUL bytes."
            )
        object.__setattr__(self, "allowed_job_types", normalized_allowed)

        if isinstance(self.vector_job_types, (str, bytes)):
            raise InvalidJobRequestError(
                "vector_job_types is fixed to ('ingestion', 'vector_rebuild') to match Migration 0005."
            )
        try:
            normalized_vector = frozenset(self.vector_job_types)
        except TypeError as exc:
            raise InvalidJobRequestError("vector_job_types must be iterable.") from exc
        if normalized_vector != VECTOR_JOB_TYPES:
            raise InvalidJobRequestError(
                "vector_job_types cannot be overridden; Migration 0005 partial unique indexes "
                "require the canonical set ('ingestion', 'vector_rebuild')."
            )
        object.__setattr__(self, "vector_job_types", VECTOR_JOB_TYPES)


# ---------------------------------------------------------------------------
# Error Classification, Sanitization & Backoff Helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ErrorClassification:
    """Result of classifying a worker exception as permanent vs. retryable."""

    permanent: bool
    category: str
    sanitized_message: str


_PERMANENT_EXCEPTION_TYPES = (
    ValueError,
    TypeError,
    KeyError,
    PermissionError,
    InvalidJobRequestError,
    DatasetOwnershipError,
    DatasetNotFoundError,
    DatasetAccessDeniedError,
    IdempotencyConflictError,
    ModelAlreadyExistsError,
    ModelSlotConflictError,
    ArtifactNotFoundError,
    ArtifactIntegrityError,
    InvalidArtifactIdentifierError,
    StorageSecurityError,
)

_RETRYABLE_EXCEPTION_TYPES = (
    TimeoutError,
    asyncio.TimeoutError,
    ConnectionError,
    OSError,
)


def sanitize_error_message(
    raw_message: Optional[str],
    *,
    max_length: int = _MAX_ERROR_MESSAGE_LENGTH,
) -> Optional[str]:
    """Redact credentials/tokens and bound error message length before DB persistence."""
    if raw_message is None:
        return None
    cleaned = str(raw_message).replace("\x00", "").strip()
    if not cleaned:
        return None
    cleaned = _SECRET_URL_RE.sub(r"\1***\3", cleaned)
    cleaned = _BEARER_RE.sub(r"\1***", cleaned)
    if len(cleaned) > max_length:
        return cleaned[: max_length - 3] + "..."
    return cleaned


def classify_job_error(
    error: Optional[BaseException] = None,
    *,
    error_message: Optional[str] = None,
    permanent: Optional[bool] = None,
) -> ErrorClassification:
    """Classify a job failure into permanent vs. retryable based on verified domain errors.

    If `permanent` is explicitly supplied by the caller, it takes precedence.
    Otherwise:
    - Domain validation, ownership, security, integrity, and schema errors -> permanent.
    - Timeouts, network/connection, and transient OS errors -> retryable.
    - Unknown RuntimeError / generic exceptions default conservatively to retryable
      (bounded by `max_attempts`) unless marked permanent.
    """
    raw_msg = error_message
    if not raw_msg and error is not None:
        raw_msg = f"{type(error).__name__}: {error}"
    sanitized = sanitize_error_message(raw_msg) or "Job failed with unspecified error."

    if permanent is not None:
        return ErrorClassification(
            permanent=bool(permanent),
            category="explicit_permanent" if permanent else "explicit_retryable",
            sanitized_message=sanitized,
        )

    if error is None:
        return ErrorClassification(
            permanent=False,
            category="unspecified_retryable",
            sanitized_message=sanitized,
        )

    # Check permanent exception classes BEFORE _RETRYABLE_EXCEPTION_TYPES because
    # PermissionError is a subclass of OSError in Python's exception hierarchy.
    if isinstance(error, _PERMANENT_EXCEPTION_TYPES):
        return ErrorClassification(
            permanent=True,
            category=f"permanent_{type(error).__name__}",
            sanitized_message=sanitized,
        )

    if isinstance(error, _RETRYABLE_EXCEPTION_TYPES):
        return ErrorClassification(
            permanent=False,
            category=f"transient_{type(error).__name__}",
            sanitized_message=sanitized,
        )

    return ErrorClassification(
        permanent=False,
        category=f"default_retryable_{type(error).__name__}",
        sanitized_message=sanitized,
    )


def compute_retry_backoff_seconds(
    attempt_count: int,
    schedule: Sequence[float] = (30.0, 60.0, 120.0),
) -> float:
    """Return bounded retry backoff in seconds for the given 1-based attempt_count."""
    if not schedule:
        raise InvalidJobRequestError("Retry backoff schedule must not be empty.")
    if attempt_count < 1:
        return float(schedule[0])
    idx = min(attempt_count - 1, len(schedule) - 1)
    return float(schedule[idx])


# ---------------------------------------------------------------------------
# Result Dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ClaimedJob:
    """Immutable snapshot of a claimed processing job with fencing metadata."""

    id: uuid.UUID
    dataset_id: uuid.UUID
    user_id: uuid.UUID
    job_type: str
    status: str
    claim_epoch: int
    attempt_count: int
    max_attempts: int
    shutdown_yield_count: int
    available_at: datetime
    locked_by: str
    locked_at: datetime
    lease_expires_at: datetime
    worker_heartbeat_at: Optional[datetime]
    metadata_payload: Optional[Dict[str, Any]]
    created_at: datetime
    updated_at: datetime
    server_now: datetime
    claimed_at_monotonic: float
    lease_duration_seconds: float
    self_fence_margin_seconds: float

    @property
    def staged_vector_version(self) -> str:
        """Canonical full-UUID attempt version identifier (D-02 / C-03, max 55 chars)."""
        return f"v_{self.id.hex}_e{self.claim_epoch}"

    def remaining_local_lease_seconds(self, now_monotonic: Optional[float] = None) -> float:
        """Conservative local remaining lease estimate (independent of wall-clock skew)."""
        now_m = time.monotonic() if now_monotonic is None else now_monotonic
        elapsed = max(0.0, now_m - self.claimed_at_monotonic)
        return self.lease_duration_seconds - elapsed

    def should_self_fence(self, now_monotonic: Optional[float] = None) -> bool:
        """True when local remaining lease drops to or below self_fence_margin_seconds."""
        return self.remaining_local_lease_seconds(now_monotonic) <= self.self_fence_margin_seconds


@dataclass(frozen=True)
class HeartbeatResult:
    """Result of a fenced worker lease renewal."""

    renewed: bool
    rowcount: int
    job_id: uuid.UUID
    claim_epoch: int
    lease_expires_at: Optional[datetime] = None
    worker_heartbeat_at: Optional[datetime] = None
    server_now: Optional[datetime] = None
    renewed_at_monotonic: Optional[float] = None


@dataclass(frozen=True)
class CompletionResult:
    """Result of a fenced caller-owned job completion."""

    completed: bool
    rowcount: int
    job_id: uuid.UUID
    claim_epoch: int
    dataset_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    job_type: Optional[str] = None
    completed_at: Optional[datetime] = None
    server_now: Optional[datetime] = None
    reason: Optional[str] = None


@dataclass(frozen=True)
class ActivationResult:
    """Result of caller-owned atomic job completion + Dataset activation."""

    activated: bool
    completed: bool
    rowcount: int
    job_id: uuid.UUID
    dataset_id: uuid.UUID
    claim_epoch: int
    active_vector_version: Optional[str] = None
    previous_active_vector_version: Optional[str] = None
    completed_at: Optional[datetime] = None
    server_now: Optional[datetime] = None
    reason: Optional[str] = None


@dataclass(frozen=True)
class FailureResult:
    """Result of a fenced fail_or_retry_job execution (TX1 + optional separated TX2)."""

    applied: bool
    rowcount: int
    job_id: uuid.UUID
    new_status: Optional[str] = None
    new_claim_epoch: Optional[int] = None
    attempt_count: Optional[int] = None
    terminal: bool = False
    available_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    dataset_synced: bool = False
    error_category: Optional[str] = None
    dataset_sync_error: Optional[str] = None


@dataclass(frozen=True)
class YieldResult:
    """Result of cooperative shutdown yielding (with attempt refund up to max_yields)."""

    applied: bool
    rowcount: int
    job_id: uuid.UUID
    new_status: Optional[str] = None
    new_claim_epoch: Optional[int] = None
    attempt_count: Optional[int] = None
    shutdown_yield_count: Optional[int] = None
    exhausted: bool = False
    dataset_synced: bool = False
    dataset_sync_error: Optional[str] = None


@dataclass(frozen=True)
class SweptJobRecord:
    """Metadata for an individual job reclaimed by sweep_expired_leases."""

    id: uuid.UUID
    dataset_id: uuid.UUID
    user_id: uuid.UUID
    job_type: str
    new_status: str
    new_claim_epoch: int
    attempt_count: int


@dataclass(frozen=True)
class VectorReconciliationResult:
    """Structured outcome of reconcile_failed_vector_datasets_with_errors."""

    reconciled_dataset_ids: Tuple[uuid.UUID, ...]
    failed_sync_dataset_ids: Tuple[uuid.UUID, ...] = ()
    failed_sync_errors: Tuple[Tuple[uuid.UUID, str], ...] = ()


@dataclass(frozen=True)
class SweepResult:
    """Batch outcome of sweep_expired_leases (TX1 + separated TX2 failure syncs)."""

    scanned_count: int
    requeued_ids: Tuple[uuid.UUID, ...]
    failed_ids: Tuple[uuid.UUID, ...]
    records: Tuple[SweptJobRecord, ...]
    synced_dataset_ids: Tuple[uuid.UUID, ...]
    reconciled_dataset_ids: Tuple[uuid.UUID, ...] = ()
    failed_sync_dataset_ids: Tuple[uuid.UUID, ...] = ()
    failed_sync_errors: Tuple[Tuple[uuid.UUID, str], ...] = ()


@dataclass(frozen=True)
class MLTrainingCompletionResult:
    """Result of caller-owned ML training registration + fenced job completion."""

    completed: bool
    rowcount: int
    job_id: uuid.UUID
    claim_epoch: int
    ml_model: Optional[MLModel] = None
    completed_at: Optional[datetime] = None
    server_now: Optional[datetime] = None
    reason: Optional[str] = None


# ---------------------------------------------------------------------------
# Internal Validation & Dialect Helpers
# ---------------------------------------------------------------------------


def _coerce_uuid(value: Union[str, uuid.UUID], field_name: str) -> uuid.UUID:
    if value is None or isinstance(value, bool):
        raise InvalidJobRequestError(f"{field_name} must be a valid UUID.")
    if isinstance(value, uuid.UUID):
        return value
    if not isinstance(value, str):
        raise InvalidJobRequestError(
            f"{field_name} must be a UUID or UUID string, got {type(value).__name__}."
        )
    cleaned = value.strip()
    if not cleaned:
        raise InvalidJobRequestError(f"{field_name} must not be empty.")
    try:
        return uuid.UUID(cleaned)
    except ValueError as exc:
        raise InvalidJobRequestError(f"Invalid {field_name}: '{value}' is not a valid UUID.") from exc


def _validate_worker_id(worker_id: str) -> str:
    if not isinstance(worker_id, str):
        raise InvalidJobRequestError("worker_id must be a non-empty string.")
    cleaned = worker_id.strip()
    if not cleaned or len(cleaned) > 128 or "\x00" in cleaned:
        raise InvalidJobRequestError(
            "worker_id must be a non-empty string of at most 128 characters without null bytes."
        )
    return cleaned


_MAX_CLAIM_EPOCH = 9_223_372_036_854_775_807  # PostgreSQL signed BIGINT max (2^63 - 1)


def _validate_claim_epoch(claim_epoch: int) -> int:
    if isinstance(claim_epoch, bool) or not isinstance(claim_epoch, int):
        raise InvalidJobRequestError(
            f"claim_epoch must be an integer between 1 and {_MAX_CLAIM_EPOCH}."
        )
    normalized = int.__int__(claim_epoch)
    if normalized < 1 or normalized > _MAX_CLAIM_EPOCH:
        raise InvalidJobRequestError(
            f"claim_epoch must be an integer between 1 and {_MAX_CLAIM_EPOCH}."
        )
    return normalized


_MAX_SHUTDOWN_YIELDS = 2_147_483_647  # PostgreSQL signed INTEGER max (2^31 - 1)


def _validate_max_yields(value: Any, *, field_name: str = "max_yields") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidJobRequestError(
            f"{field_name} must be an integer between 0 and {_MAX_SHUTDOWN_YIELDS}."
        )
    normalized = int.__int__(value)
    if normalized < 0 or normalized > _MAX_SHUTDOWN_YIELDS:
        raise InvalidJobRequestError(
            f"{field_name} must be an integer between 0 and {_MAX_SHUTDOWN_YIELDS}."
        )
    return normalized


def _validate_staged_vector_version(
    staged_vector_version: str,
    *,
    job_id: uuid.UUID,
    claim_epoch: int,
) -> str:
    """Enforce exact D-02 canonical vector version format bound to `(job_id, claim_epoch)`.

    Canonical format: `v_{job_id.hex}_e{claim_epoch}` (32 lowercase hex digits, no hyphens,
    no leading/trailing whitespace, no NUL bytes, max 64 characters). Fails closed with
    `InvalidJobRequestError` without silent normalization.
    """
    validated_epoch = _validate_claim_epoch(claim_epoch)
    if not isinstance(staged_vector_version, str):
        raise InvalidJobRequestError(
            "staged_vector_version must match canonical format v_{job_id.hex}_e{claim_epoch}."
        )
    if "\x00" in staged_vector_version:
        raise InvalidJobRequestError("staged_vector_version must not contain NUL bytes.")
    if staged_vector_version != staged_vector_version.strip():
        raise InvalidJobRequestError(
            "staged_vector_version must not contain leading or trailing whitespace."
        )
    if not staged_vector_version or len(staged_vector_version) > 64:
        raise InvalidJobRequestError(
            "staged_vector_version must be a non-empty canonical string <= 64 characters."
        )
    expected = f"v_{job_id.hex}_e{validated_epoch}"
    if len(expected) > 64 or staged_vector_version != expected:
        raise InvalidJobRequestError(
            "staged_vector_version must match exact canonical format v_{job_id.hex}_e{claim_epoch} "
            "for the target job_id and claim_epoch."
        )
    return staged_vector_version


def _is_postgresql_session(db: Any) -> bool:
    bind = getattr(db, "bind", None)
    sync_sess = getattr(db, "sync_session", None)
    if bind is None and sync_sess is not None:
        bind = getattr(sync_sess, "bind", None)
    if bind is None:
        try:
            if sync_sess is not None and hasattr(sync_sess, "get_bind"):
                bind = sync_sess.get_bind()
            elif hasattr(db, "get_bind"):
                bind = db.get_bind()
        except Exception:
            return False
    dialect = getattr(bind, "dialect", None)
    return getattr(dialect, "name", None) == "postgresql"


_UQ_ACTIVE_VECTOR_INDEX = "uq_processing_jobs_active_vector_per_dataset"
_UQ_ACTIVE_NON_VECTOR_INDEX = "uq_processing_jobs_active_non_vector_per_dataset_type"
_PG_UNIQUE_VIOLATION_SQLSTATE = "23505"


def _read_single_exception_pg_metadata(err: Any) -> Tuple[Optional[str], Optional[str]]:
    """Read (sqlstate, constraint_name) from ONE exception object without cross-object mixing."""
    sqlstate: Optional[str] = None
    constraint_name: Optional[str] = None

    raw_code = getattr(err, "sqlstate", None) or getattr(err, "pgcode", None)
    if isinstance(raw_code, str) and raw_code.strip():
        sqlstate = raw_code.strip()

    raw_cname = getattr(err, "constraint_name", None)
    if not raw_cname:
        diag = getattr(err, "diag", None)
        raw_cname = getattr(diag, "constraint_name", None) if diag is not None else None
    if isinstance(raw_cname, str) and raw_cname.strip():
        constraint_name = raw_cname.strip()

    return sqlstate, constraint_name


def _extract_pg_integrity_metadata(exc: IntegrityError) -> Tuple[Optional[str], Optional[str]]:
    """Extract `(sqlstate, constraint_name)` from the SAME underlying database exception.

    Fail-closed contract (CR-03):
    - Inspects `exc.orig` directly first; returns immediately if both fields exist on `exc.orig`.
    - Never traverses generic Python `__cause__` or `__context__`.
    - Never performs arbitrary graph/BFS traversal across exception chains.
    - Unwraps at most ONE direct driver exception ONLY when `exc.orig` is a verified
      SQLAlchemy DBAPI adapter wrapper (`EmulatedDBAPIException` / `AsyncAdapt_Error`).
    - Enforces SQLSTATE consistency between wrapper and driver exception whenever both are present.
    - Fails closed whenever metadata is incomplete or contradictory.
    """
    orig = getattr(exc, "orig", None)
    if orig is None:
        return None, None

    orig_sqlstate, orig_constraint = _read_single_exception_pg_metadata(orig)
    if orig_sqlstate is not None and orig_constraint is not None:
        return orig_sqlstate, orig_constraint

    if not (_TrustedDBAPIWrapperError and isinstance(orig, _TrustedDBAPIWrapperError)):
        return orig_sqlstate, orig_constraint

    drv: Any = None
    try:
        drv = orig.driver_exception
    except Exception:
        # EmulatedDBAPIException.driver_exception raises ValueError if orig is None
        drv = getattr(orig, "orig", None)

    if not isinstance(drv, BaseException) or drv is orig:
        return orig_sqlstate, orig_constraint

    drv_sqlstate, drv_constraint = _read_single_exception_pg_metadata(drv)
    if drv_sqlstate is None or drv_constraint is None:
        return orig_sqlstate, orig_constraint

    if orig_sqlstate is not None and drv_sqlstate != orig_sqlstate:
        return orig_sqlstate, None

    return drv_sqlstate, drv_constraint


def _is_active_job_duplicate_integrity_error(
    exc: IntegrityError,
    *,
    is_pg: bool,
    is_vector: bool,
) -> bool:
    """Return True iff `exc` is strictly the expected D-01 active-job partial unique violation."""
    if is_pg:
        sqlstate, constraint_name = _extract_pg_integrity_metadata(exc)
        expected_constraint = (
            _UQ_ACTIVE_VECTOR_INDEX if is_vector else _UQ_ACTIVE_NON_VECTOR_INDEX
        )
        return (
            sqlstate == _PG_UNIQUE_VIOLATION_SQLSTATE
            and constraint_name == expected_constraint
        )

    # SQLite fallback: match ONLY the exact columns of the intended active-job partial unique index
    # (never pk_processing_jobs / processing_jobs.id, FOREIGN KEY, CHECK, or NOT NULL errors).
    orig = getattr(exc, "orig", None)
    raw_msg = str(orig if orig is not None else exc).strip().lower()
    expected_sqlite_suffix = (
        "unique constraint failed: processing_jobs.dataset_id"
        if is_vector
        else "unique constraint failed: processing_jobs.dataset_id, processing_jobs.job_type"
    )
    return any(line.strip().endswith(expected_sqlite_suffix) for line in raw_msg.splitlines())


def _is_postgresql_factory(factory: async_sessionmaker[AsyncSession]) -> bool:
    kw = getattr(factory, "kw", {}) or {}
    bind = kw.get("bind")
    dialect = getattr(bind, "dialect", None)
    return getattr(dialect, "name", None) == "postgresql"


# ---------------------------------------------------------------------------
# JobQueueService
# ---------------------------------------------------------------------------


class JobQueueService:
    """PostgreSQL-backed asynchronous job queue coordinator (Step 2B).

    Strictly separates:
    - 5 queue-owned short-transaction operations using `session_factory`
      (`claim_next_job`, `heartbeat_job`, `fail_or_retry_job`,
      `yield_job_for_shutdown`, `sweep_expired_leases`).
    - 4 caller-owned operations accepting `db: AsyncSession`
      (`enqueue_job`, `complete_job`, `complete_and_activate_job`,
      `complete_ml_training_job`), which NEVER call `db.commit()`,
      `db.rollback()`, or `db.close()`.
    """

    def __init__(
        self,
        session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        config: Optional[JobQueueConfig] = None,
    ) -> None:
        self._session_factory = session_factory
        self._config = config or JobQueueConfig()

    @property
    def config(self) -> JobQueueConfig:
        return self._config

    def _require_session_factory(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            raise InvalidJobRequestError(
                "Queue-owned operation requires JobQueueService(session_factory=...) to be configured."
            )
        return self._session_factory

    def _validate_job_type(self, job_type: str) -> str:
        if isinstance(job_type, JobType):
            cleaned = job_type.value
        elif isinstance(job_type, str):
            cleaned = job_type.strip()
        else:
            raise UnsupportedJobTypeError(
                f"job_type must be a string or JobType, got {type(job_type).__name__}."
            )
        if not cleaned or cleaned not in self._config.allowed_job_types:
            raise UnsupportedJobTypeError(
                f"Unsupported job_type '{cleaned}'. Allowed job types: "
                f"{sorted(self._config.allowed_job_types)}."
            )
        return cleaned

    def _validate_job_types(self, job_types: Optional[Sequence[Union[str, JobType]]]) -> List[str]:
        if job_types is None:
            return sorted(self._config.allowed_job_types)
        if isinstance(job_types, (str, bytes)):
            raise InvalidJobRequestError(
                "job_types must be a sequence of job type names, not a bare string."
            )
        validated: List[str] = []
        for jt in job_types:
            norm = self._validate_job_type(jt)
            if norm not in validated:
                validated.append(norm)
        if not validated:
            raise InvalidJobRequestError("job_types must contain at least one allowed job type.")
        return validated

    @asynccontextmanager
    async def _open_queue_session(
        self,
        *,
        lock_timeout_ms: Optional[int] = None,
        statement_timeout_ms: Optional[int] = None,
    ) -> AsyncIterator[AsyncSession]:
        """Open a dedicated queue-owned short READ COMMITTED transaction (D-08 Option B+C).

        Sets connection execution_options(isolation_level='READ COMMITTED') BEFORE any
        query triggers SQLAlchemy autobegin, and applies bounded SET LOCAL lock_timeout
        and statement_timeout (never setting idle_in_transaction_session_timeout).
        """
        factory = self._require_session_factory()
        eff_lock_ms = int(self._config.lock_timeout_ms if lock_timeout_ms is None else lock_timeout_ms)
        eff_stmt_ms = int(
            self._config.statement_timeout_ms if statement_timeout_ms is None else statement_timeout_ms
        )
        if eff_lock_ms <= 0 or eff_stmt_ms <= 0:
            raise InvalidJobRequestError("Timeout values must be > 0 milliseconds.")

        async with factory() as session:
            try:
                is_pg = _is_postgresql_factory(factory) or _is_postgresql_session(session)
                if is_pg:
                    # Must execute BEFORE first SQL query so SQLAlchemy sets isolation cleanly
                    await session.connection(execution_options={"isolation_level": "READ COMMITTED"})
                    await session.execute(text(f"SET LOCAL lock_timeout = '{eff_lock_ms}ms'"))
                    await session.execute(text(f"SET LOCAL statement_timeout = '{eff_stmt_ms}ms'"))
                yield session
            except BaseException:
                if session.in_transaction():
                    await session.rollback()
                raise

    async def _assert_caller_read_committed(
        self,
        db: AsyncSession,
        *,
        apply_default_timeouts_if_unset: bool = True,
    ) -> None:
        """Fail closed if caller's PostgreSQL transaction is not READ COMMITTED (D-08 Option B+C).

        Never attempts to mutate isolation mid-transaction (which violates PostgreSQL
        SET TRANSACTION rules after the first query). Applies bounded SET LOCAL timeouts
        only when currently unset ('0') so stricter caller timeouts are preserved.
        """
        if db is None:
            raise InvalidJobRequestError("Caller-owned queue operation requires a valid AsyncSession.")
        if not _is_postgresql_session(db):
            return

        row = (
            await db.execute(
                text(
                    "SELECT current_setting('transaction_isolation'), "
                    "current_setting('lock_timeout'), "
                    "current_setting('statement_timeout')"
                )
            )
        ).one()
        isolation = str(row[0]).strip().lower()
        if isolation != "read committed":
            raise IsolationLevelError(
                f"Caller-owned JobQueueService operations require PostgreSQL "
                f"'read committed' transaction isolation, got '{isolation}' (D-08 Option B+C)."
            )

        if apply_default_timeouts_if_unset:
            cur_lock_timeout = str(row[1]).strip()
            cur_stmt_timeout = str(row[2]).strip()
            if cur_lock_timeout == "0":
                await db.execute(
                    text(f"SET LOCAL lock_timeout = '{int(self._config.lock_timeout_ms)}ms'")
                )
            if cur_stmt_timeout == "0":
                await db.execute(
                    text(
                        f"SET LOCAL statement_timeout = '{int(self._config.statement_timeout_ms)}ms'"
                    )
                )

    def _vector_type_in_params(self) -> Tuple[str, Dict[str, Any]]:
        sorted_types = tuple(sorted(self._config.vector_job_types))
        placeholders = ", ".join(f":vt_{i}" for i in range(len(sorted_types)))
        params = {f"vt_{i}": val for i, val in enumerate(sorted_types)}
        return placeholders, params

    async def _sync_dataset_terminal_failure(
        self,
        *,
        dataset_id: uuid.UUID,
        user_id: uuid.UUID,
        blocking_lock: bool = True,
        lock_timeout_ms: Optional[int] = None,
        statement_timeout_ms: Optional[int] = None,
    ) -> bool:
        """Separated TX2: mark Dataset FAILED iff eligible and no newer active/completed vector job exists.

        Acquires Level 2 Exclusive LockNamespace.DATASET (2001) BEFORE locking the
        datasets row, strictly preserving the global lock hierarchy without ever
        holding a processing_jobs row lock concurrently (zero AB-BA deadlock).
        """
        vec_placeholders, vec_params = self._vector_type_in_params()

        async with self._open_queue_session(
            lock_timeout_ms=lock_timeout_ms,
            statement_timeout_ms=statement_timeout_ms,
        ) as db:
            is_pg = _is_postgresql_session(db)
            if is_pg:
                ds_ident = LockHelper.make_dataset_identity(dataset_id)
                if blocking_lock:
                    await LockHelper.acquire_exclusive_xact_lock(db, ds_ident)
                else:
                    lock_res = await LockHelper.try_acquire_xact_lock(
                        db, ds_ident, mode=LockMode.EXCLUSIVE
                    )
                    if not lock_res.acquired:
                        await db.rollback()
                        return False
                row_lock_clause = "FOR UPDATE" if blocking_lock else "FOR UPDATE SKIP LOCKED"
                ds_row = (
                    await db.execute(
                        text(
                            "SELECT id, active_vector_version, indexing_status "
                            "FROM datasets "
                            "WHERE id = :dataset_id AND user_id = :user_id "
                            f"{row_lock_clause}"
                        ),
                        {"dataset_id": dataset_id, "user_id": user_id},
                    )
                ).one_or_none()
            else:
                ds_row = (
                    await db.execute(
                        text(
                            "SELECT id, active_vector_version, indexing_status "
                            "FROM datasets "
                            "WHERE id = :dataset_id AND user_id = :user_id"
                        ),
                        {"dataset_id": dataset_id, "user_id": user_id},
                    )
                ).one_or_none()

            if ds_row is None:
                await db.rollback()
                return False

            if ds_row[1] is not None or str(ds_row[2]).upper() not in ("PENDING", "PROCESSING"):
                # Preserve READY / already-FAILED datasets or datasets with active vectors.
                await db.commit()
                return False

            # Guard against stale-TX2 clobbering a newly enqueued/active vector job.
            active_vec = (
                await db.execute(
                    text(
                        "SELECT 1 "
                        "FROM processing_jobs "
                        "WHERE dataset_id = :dataset_id "
                        "  AND user_id = :user_id "
                        "  AND status IN ('pending', 'processing') "
                        f"  AND job_type IN ({vec_placeholders}) "
                        "LIMIT 1"
                    ),
                    {"dataset_id": dataset_id, "user_id": user_id, **vec_params},
                )
            ).one_or_none()
            if active_vec is not None:
                await db.commit()
                return False

            # Verify the latest vector job for this dataset is terminally failed.
            latest_vec = (
                await db.execute(
                    text(
                        "SELECT status "
                        "FROM processing_jobs "
                        "WHERE dataset_id = :dataset_id "
                        "  AND user_id = :user_id "
                        f"  AND job_type IN ({vec_placeholders}) "
                        "ORDER BY COALESCE(completed_at, updated_at, created_at) DESC, id DESC "
                        "LIMIT 1"
                    ),
                    {"dataset_id": dataset_id, "user_id": user_id, **vec_params},
                )
            ).one_or_none()
            if latest_vec is None or str(latest_vec[0]) != JobStatus.FAILED.value:
                await db.commit()
                return False

            now_expr = "clock_timestamp()" if is_pg else "CURRENT_TIMESTAMP"
            upd = await db.execute(
                text(
                    "UPDATE datasets "
                    f"SET indexing_status = 'FAILED', updated_at = {now_expr} "
                    "WHERE id = :dataset_id "
                    "  AND user_id = :user_id "
                    "  AND active_vector_version IS NULL "
                    "  AND indexing_status IN ('PENDING', 'PROCESSING')"
                ),
                {"dataset_id": dataset_id, "user_id": user_id},
            )
            await db.commit()
            return bool((upd.rowcount or 0) == 1)

    async def _safe_sync_dataset_terminal_failure(
        self,
        *,
        dataset_id: uuid.UUID,
        user_id: uuid.UUID,
        blocking_lock: bool = True,
        lock_timeout_ms: Optional[int] = None,
        statement_timeout_ms: Optional[int] = None,
        context: str = "tx2_sync",
    ) -> Tuple[bool, Optional[str]]:
        """Isolate TX2 exceptions after TX1 commit so committed job state is never masked.

        Explicitly catches `Exception` only — `asyncio.CancelledError` (`BaseException`) propagates cleanly.
        """
        try:
            synced = await self._sync_dataset_terminal_failure(
                dataset_id=dataset_id,
                user_id=user_id,
                blocking_lock=blocking_lock,
                lock_timeout_ms=lock_timeout_ms,
                statement_timeout_ms=statement_timeout_ms,
            )
            return synced, None
        except Exception as exc:
            err_msg = sanitize_error_message(exc)
            try:
                logger.warning(
                    "TX2 dataset terminal failure sync failed after TX1 commit (%s) for dataset=%s user=%s: [%s] %s",
                    context,
                    dataset_id,
                    user_id,
                    type(exc).__name__,
                    err_msg,
                )
            except Exception:
                pass
            return False, err_msg

    # =======================================================================
    # Queue-Owned Short-Transaction Operations (5)
    # =======================================================================

    async def claim_next_job(
        self,
        *,
        worker_id: str,
        job_types: Optional[Sequence[Union[str, JobType]]] = None,
        lease_duration_seconds: Optional[float] = None,
    ) -> Optional[ClaimedJob]:
        """Operation 1 (Queue-Owned): Atomically claim the next eligible pending job.

        Uses the approved 2-statement short READ COMMITTED transaction:
        - Stmt 1: `SELECT id ... WHERE status='pending' AND job_type = ANY(:job_types)
          AND available_at <= statement_timestamp() ORDER BY available_at ASC,
          created_at ASC, id ASC FOR UPDATE SKIP LOCKED LIMIT 1`.
          Rolls back immediately on 0 rows (0 attempts burned).
        - Stmt 2: Post-lock `WITH grant_clock AS MATERIALIZED (SELECT clock_timestamp()
          AS db_now) UPDATE processing_jobs ...` granting the lease from post-lock
          database wall-clock time while incrementing `attempt_count` and `claim_epoch`.
        """
        clean_worker = _validate_worker_id(worker_id)
        allowed_list = self._validate_job_types(job_types)
        lease_secs = float(
            self._config.lease_duration_seconds
            if lease_duration_seconds is None
            else lease_duration_seconds
        )
        if lease_secs <= 0:
            raise InvalidJobRequestError("lease_duration_seconds must be > 0.")

        async with self._open_queue_session() as db:
            # Statement 1: Candidate discovery & row lock (STABLE statement_timestamp()
            # supports B-tree index scan; SKIP LOCKED avoids contention across workers).
            candidate_row = (
                await db.execute(
                    text(
                        "SELECT id "
                        "FROM processing_jobs "
                        "WHERE status = 'pending' "
                        "  AND job_type = ANY(:job_types) "
                        "  AND available_at <= statement_timestamp() "
                        "ORDER BY available_at ASC, created_at ASC, id ASC "
                        "FOR UPDATE SKIP LOCKED "
                        "LIMIT 1"
                    ),
                    {"job_types": allowed_list},
                )
            ).one_or_none()

            if candidate_row is None:
                await db.rollback()
                return None

            candidate_id: uuid.UUID = candidate_row[0]

            # Record monotonic timestamp immediately BEFORE Statement 2 (conservative anchor)
            claimed_monotonic = time.monotonic()

            # Statement 2: Post-lock lease grant using MATERIALIZED clock_timestamp()
            updated_row = (
                await db.execute(
                    text(
                        "WITH grant_clock AS MATERIALIZED ("
                        "    SELECT clock_timestamp() AS db_now"
                        ") "
                        "UPDATE processing_jobs AS p "
                        "SET status = 'processing', "
                        "    locked_by = :worker_id, "
                        "    locked_at = c.db_now, "
                        "    lease_expires_at = c.db_now + make_interval(secs => :lease_secs), "
                        "    worker_heartbeat_at = c.db_now, "
                        "    attempt_count = p.attempt_count + 1, "
                        "    claim_epoch = p.claim_epoch + 1, "
                        "    updated_at = c.db_now "
                        "FROM grant_clock c "
                        "WHERE p.id = :job_id "
                        "  AND p.status = 'pending' "
                        "RETURNING "
                        "    p.id, p.dataset_id, p.user_id, p.job_type, p.status, "
                        "    p.claim_epoch, p.attempt_count, p.max_attempts, "
                        "    p.shutdown_yield_count, p.available_at, p.locked_by, "
                        "    p.locked_at, p.lease_expires_at, p.worker_heartbeat_at, "
                        "    p.metadata_payload, p.created_at, p.updated_at, "
                        "    c.db_now AS server_now"
                    ),
                    {
                        "job_id": candidate_id,
                        "worker_id": clean_worker,
                        "lease_secs": lease_secs,
                    },
                )
            ).one_or_none()

            if updated_row is None:
                await db.rollback()
                return None

            await db.commit()

            return ClaimedJob(
                id=updated_row[0],
                dataset_id=updated_row[1],
                user_id=updated_row[2],
                job_type=updated_row[3],
                status=updated_row[4],
                claim_epoch=int(updated_row[5]),
                attempt_count=int(updated_row[6]),
                max_attempts=int(updated_row[7]),
                shutdown_yield_count=int(updated_row[8]),
                available_at=updated_row[9],
                locked_by=updated_row[10],
                locked_at=updated_row[11],
                lease_expires_at=updated_row[12],
                worker_heartbeat_at=updated_row[13],
                metadata_payload=updated_row[14],
                created_at=updated_row[15],
                updated_at=updated_row[16],
                server_now=updated_row[17],
                claimed_at_monotonic=claimed_monotonic,
                lease_duration_seconds=lease_secs,
                self_fence_margin_seconds=min(
                    self._config.self_fence_margin_seconds, lease_secs * 0.5
                )
                if lease_secs <= self._config.self_fence_margin_seconds
                else self._config.self_fence_margin_seconds,
            )

    async def heartbeat_job(
        self,
        *,
        job_id: Union[str, uuid.UUID],
        worker_id: str,
        claim_epoch: int,
        lease_duration_seconds: Optional[float] = None,
    ) -> HeartbeatResult:
        """Operation 2 (Queue-Owned): Renew lease using Lock-First + Post-Lock clock_timestamp().

        Phase 1 acquires `FOR UPDATE` with NO time predicate (absorbing any lock wait
        and defeating READ COMMITTED non-modifying rollback EPQ bypass).
        Phase 2 validates `lease_expires_at > clock_timestamp()` after lock acquisition.
        """
        jid = _coerce_uuid(job_id, "job_id")
        clean_worker = _validate_worker_id(worker_id)
        epoch = _validate_claim_epoch(claim_epoch)
        lease_secs = float(
            self._config.lease_duration_seconds
            if lease_duration_seconds is None
            else lease_duration_seconds
        )
        if lease_secs <= 0:
            raise InvalidJobRequestError("lease_duration_seconds must be > 0.")

        async with self._open_queue_session() as db:
            # Phase 1: Lock-First (no time predicate)
            locked = (
                await db.execute(
                    text("SELECT id FROM processing_jobs WHERE id = :job_id FOR UPDATE"),
                    {"job_id": jid},
                )
            ).one_or_none()
            if locked is None:
                await db.rollback()
                return HeartbeatResult(renewed=False, rowcount=0, job_id=jid, claim_epoch=epoch)

            renewed_monotonic = time.monotonic()

            # Phase 2: Post-Lock MATERIALIZED clock_timestamp() fenced UPDATE
            row = (
                await db.execute(
                    text(
                        "WITH current_clock AS MATERIALIZED ("
                        "    SELECT clock_timestamp() AS db_now"
                        ") "
                        "UPDATE processing_jobs AS p "
                        "SET lease_expires_at = c.db_now + make_interval(secs => :lease_secs), "
                        "    worker_heartbeat_at = c.db_now, "
                        "    updated_at = c.db_now "
                        "FROM current_clock c "
                        "WHERE p.id = :job_id "
                        "  AND p.status = 'processing' "
                        "  AND p.locked_by = :worker_id "
                        "  AND p.claim_epoch = :claim_epoch "
                        "  AND p.lease_expires_at IS NOT NULL "
                        "  AND p.lease_expires_at > c.db_now "
                        "RETURNING p.lease_expires_at, p.worker_heartbeat_at, c.db_now AS server_now"
                    ),
                    {
                        "job_id": jid,
                        "worker_id": clean_worker,
                        "claim_epoch": epoch,
                        "lease_secs": lease_secs,
                    },
                )
            ).one_or_none()

            if row is None:
                await db.rollback()
                return HeartbeatResult(renewed=False, rowcount=0, job_id=jid, claim_epoch=epoch)

            await db.commit()
            return HeartbeatResult(
                renewed=True,
                rowcount=1,
                job_id=jid,
                claim_epoch=epoch,
                lease_expires_at=row[0],
                worker_heartbeat_at=row[1],
                server_now=row[2],
                renewed_at_monotonic=renewed_monotonic,
            )

    async def fail_or_retry_job(
        self,
        *,
        job_id: Union[str, uuid.UUID],
        worker_id: str,
        claim_epoch: int,
        error: Optional[BaseException] = None,
        error_message: Optional[str] = None,
        permanent: Optional[bool] = None,
    ) -> FailureResult:
        """Operation 3 (Queue-Owned): Record failure, schedule bounded retry or terminal failure.

        Strictly splits work into two independent short transactions:
        - TX1 (Pure Queue): Lock-First + Post-Lock `clock_timestamp()` fenced UPDATE on
          `processing_jobs` ONLY (increments `claim_epoch`, transitions to `pending` with
          backoff or `failed`). Never acquires Dataset locks while holding job row locks!
        - TX2 (Separated Dataset Sync): Runs ONLY if TX1 committed a terminal failure for a
          vector job (`ingestion` / `vector_rebuild`); acquires Lock `2001 (E)` first and
          sets `datasets.indexing_status = 'FAILED'` iff `active_vector_version IS NULL`.
        """
        jid = _coerce_uuid(job_id, "job_id")
        clean_worker = _validate_worker_id(worker_id)
        epoch = _validate_claim_epoch(claim_epoch)
        classification = classify_job_error(
            error, error_message=error_message, permanent=permanent
        )

        # TX1: Pure queue mutation (no Dataset advisory or row locks)
        sync_target: Optional[Tuple[uuid.UUID, uuid.UUID]] = None
        async with self._open_queue_session() as db:
            # Phase 1: Lock-First (no time predicate)
            job_row = (
                await db.execute(
                    text(
                        "SELECT id, dataset_id, user_id, job_type, attempt_count, max_attempts "
                        "FROM processing_jobs "
                        "WHERE id = :job_id "
                        "FOR UPDATE"
                    ),
                    {"job_id": jid},
                )
            ).one_or_none()
            if job_row is None:
                await db.rollback()
                return FailureResult(
                    applied=False,
                    rowcount=0,
                    job_id=jid,
                    error_category=classification.category,
                )

            ds_id: uuid.UUID = job_row[1]
            uid: uuid.UUID = job_row[2]
            jtype: str = job_row[3]
            attempt_count = int(job_row[4])
            max_attempts = int(job_row[5])

            is_terminal = classification.permanent or (attempt_count >= max_attempts)
            backoff_secs = (
                0.0
                if is_terminal
                else compute_retry_backoff_seconds(
                    attempt_count, self._config.retry_backoff_seconds
                )
            )

            # Phase 2: Post-Lock MATERIALIZED clock_timestamp() fenced UPDATE
            if is_terminal:
                upd_row = (
                    await db.execute(
                        text(
                            "WITH current_clock AS MATERIALIZED ("
                            "    SELECT clock_timestamp() AS db_now"
                            ") "
                            "UPDATE processing_jobs AS p "
                            "SET status = 'failed', "
                            "    claim_epoch = p.claim_epoch + 1, "
                            "    locked_by = NULL, "
                            "    locked_at = NULL, "
                            "    lease_expires_at = NULL, "
                            "    completed_at = c.db_now, "
                            "    error_message = :err_msg, "
                            "    updated_at = c.db_now "
                            "FROM current_clock c "
                            "WHERE p.id = :job_id "
                            "  AND p.status = 'processing' "
                            "  AND p.locked_by = :worker_id "
                            "  AND p.claim_epoch = :claim_epoch "
                            "  AND p.lease_expires_at IS NOT NULL "
                            "  AND p.lease_expires_at > c.db_now "
                            "RETURNING p.status, p.claim_epoch, p.attempt_count, p.available_at, p.completed_at"
                        ),
                        {
                            "job_id": jid,
                            "worker_id": clean_worker,
                            "claim_epoch": epoch,
                            "err_msg": classification.sanitized_message,
                        },
                    )
                ).one_or_none()
            else:
                upd_row = (
                    await db.execute(
                        text(
                            "WITH current_clock AS MATERIALIZED ("
                            "    SELECT clock_timestamp() AS db_now"
                            ") "
                            "UPDATE processing_jobs AS p "
                            "SET status = 'pending', "
                            "    claim_epoch = p.claim_epoch + 1, "
                            "    locked_by = NULL, "
                            "    locked_at = NULL, "
                            "    lease_expires_at = NULL, "
                            "    completed_at = NULL, "
                            "    available_at = c.db_now + make_interval(secs => :backoff_secs), "
                            "    error_message = :err_msg, "
                            "    updated_at = c.db_now "
                            "FROM current_clock c "
                            "WHERE p.id = :job_id "
                            "  AND p.status = 'processing' "
                            "  AND p.locked_by = :worker_id "
                            "  AND p.claim_epoch = :claim_epoch "
                            "  AND p.lease_expires_at IS NOT NULL "
                            "  AND p.lease_expires_at > c.db_now "
                            "RETURNING p.status, p.claim_epoch, p.attempt_count, p.available_at, p.completed_at"
                        ),
                        {
                            "job_id": jid,
                            "worker_id": clean_worker,
                            "claim_epoch": epoch,
                            "backoff_secs": backoff_secs,
                            "err_msg": classification.sanitized_message,
                        },
                    )
                ).one_or_none()

            if upd_row is None:
                await db.rollback()
                return FailureResult(
                    applied=False,
                    rowcount=0,
                    job_id=jid,
                    error_category=classification.category,
                )

            await db.commit()

            new_status = str(upd_row[0])
            new_epoch = int(upd_row[1])
            new_attempts = int(upd_row[2])
            new_avail = upd_row[3]
            new_completed = upd_row[4]

            if is_terminal and jtype in self._config.vector_job_types:
                sync_target = (ds_id, uid)

        # TX2: Explicitly separated Dataset terminal failure sync (Lock 2001 first)
        dataset_synced = False
        dataset_sync_error: Optional[str] = None
        if sync_target is not None:
            dataset_synced, dataset_sync_error = await self._safe_sync_dataset_terminal_failure(
                dataset_id=sync_target[0],
                user_id=sync_target[1],
                context="fail_or_retry_job",
            )

        return FailureResult(
            applied=True,
            rowcount=1,
            job_id=jid,
            new_status=new_status,
            new_claim_epoch=new_epoch,
            attempt_count=new_attempts,
            terminal=is_terminal,
            available_at=new_avail,
            completed_at=new_completed,
            dataset_synced=dataset_synced,
            error_category=classification.category,
            dataset_sync_error=dataset_sync_error,
        )

    async def yield_job_for_shutdown(
        self,
        *,
        job_id: Union[str, uuid.UUID],
        worker_id: str,
        claim_epoch: int,
        max_yields: Optional[int] = None,
    ) -> YieldResult:
        """Operation 4 (Queue-Owned): Cooperatively release job on graceful shutdown.

        Refunds `attempt_count` (`GREATEST(attempt_count - 1, 0)`) and increments
        `shutdown_yield_count` + `claim_epoch` when `shutdown_yield_count < max_yields`;
        otherwise marks the job terminally `'failed'` (with separated TX2 Dataset sync
        if it is a vector job). Never refunds an attempt on an expired/fenced lease.
        """
        jid = _coerce_uuid(job_id, "job_id")
        clean_worker = _validate_worker_id(worker_id)
        epoch = _validate_claim_epoch(claim_epoch)
        eff_max_yields = (
            self._config.max_shutdown_yields
            if max_yields is None
            else _validate_max_yields(max_yields, field_name="max_yields")
        )

        sync_target: Optional[Tuple[uuid.UUID, uuid.UUID]] = None

        async with self._open_queue_session(
            lock_timeout_ms=self._config.shutdown_yield_timeout_ms,
            statement_timeout_ms=self._config.shutdown_yield_timeout_ms,
        ) as db:
            # Phase 1: Lock-First (no time predicate)
            job_row = (
                await db.execute(
                    text(
                        "SELECT id, dataset_id, user_id, job_type "
                        "FROM processing_jobs "
                        "WHERE id = :job_id "
                        "FOR UPDATE"
                    ),
                    {"job_id": jid},
                )
            ).one_or_none()
            if job_row is None:
                await db.rollback()
                return YieldResult(applied=False, rowcount=0, job_id=jid)

            ds_id: uuid.UUID = job_row[1]
            uid: uuid.UUID = job_row[2]
            jtype: str = job_row[3]

            # Phase 2: Post-Lock MATERIALIZED clock_timestamp() atomic conditional yield
            upd_row = (
                await db.execute(
                    text(
                        "WITH current_clock AS MATERIALIZED ("
                        "    SELECT clock_timestamp() AS db_now"
                        ") "
                        "UPDATE processing_jobs AS p "
                        "SET status = CASE "
                        "        WHEN p.shutdown_yield_count < :max_yields THEN 'pending' "
                        "        ELSE 'failed' "
                        "    END, "
                        "    claim_epoch = p.claim_epoch + 1, "
                        "    attempt_count = CASE "
                        "        WHEN p.shutdown_yield_count < :max_yields "
                        "            THEN GREATEST(p.attempt_count - 1, 0) "
                        "        ELSE p.attempt_count "
                        "    END, "
                        "    shutdown_yield_count = CASE "
                        "        WHEN p.shutdown_yield_count < :max_yields "
                        "            THEN p.shutdown_yield_count + 1 "
                        "        ELSE p.shutdown_yield_count "
                        "    END, "
                        "    available_at = CASE "
                        "        WHEN p.shutdown_yield_count < :max_yields THEN c.db_now "
                        "        ELSE p.available_at "
                        "    END, "
                        "    completed_at = CASE "
                        "        WHEN p.shutdown_yield_count < :max_yields THEN NULL "
                        "        ELSE c.db_now "
                        "    END, "
                        "    error_message = CASE "
                        "        WHEN p.shutdown_yield_count < :max_yields THEN p.error_message "
                        "        ELSE 'Exceeded maximum shutdown yield limit.' "
                        "    END, "
                        "    locked_by = NULL, "
                        "    locked_at = NULL, "
                        "    lease_expires_at = NULL, "
                        "    updated_at = c.db_now "
                        "FROM current_clock c "
                        "WHERE p.id = :job_id "
                        "  AND p.status = 'processing' "
                        "  AND p.locked_by = :worker_id "
                        "  AND p.claim_epoch = :claim_epoch "
                        "  AND p.lease_expires_at IS NOT NULL "
                        "  AND p.lease_expires_at > c.db_now "
                        "RETURNING p.status, p.claim_epoch, p.attempt_count, p.shutdown_yield_count"
                    ),
                    {
                        "job_id": jid,
                        "worker_id": clean_worker,
                        "claim_epoch": epoch,
                        "max_yields": eff_max_yields,
                    },
                )
            ).one_or_none()

            if upd_row is None:
                await db.rollback()
                return YieldResult(applied=False, rowcount=0, job_id=jid)

            await db.commit()

            new_status = str(upd_row[0])
            new_epoch = int(upd_row[1])
            new_attempts = int(upd_row[2])
            new_yields = int(upd_row[3])
            exhausted = new_status == JobStatus.FAILED.value

            if exhausted and jtype in self._config.vector_job_types:
                sync_target = (ds_id, uid)

        # Optional separated TX2 if yield cap exhausted on a vector job
        dataset_synced = False
        dataset_sync_error: Optional[str] = None
        if sync_target is not None:
            dataset_synced, dataset_sync_error = await self._safe_sync_dataset_terminal_failure(
                dataset_id=sync_target[0],
                user_id=sync_target[1],
                lock_timeout_ms=self._config.shutdown_yield_timeout_ms,
                statement_timeout_ms=self._config.shutdown_yield_timeout_ms,
                context="yield_job_for_shutdown",
            )

        return YieldResult(
            applied=True,
            rowcount=1,
            job_id=jid,
            new_status=new_status,
            new_claim_epoch=new_epoch,
            attempt_count=new_attempts,
            shutdown_yield_count=new_yields,
            exhausted=exhausted,
            dataset_synced=dataset_synced,
            dataset_sync_error=dataset_sync_error,
        )

    async def sweep_expired_leases(
        self,
        *,
        batch_size: int = 50,
        job_types: Optional[Sequence[Union[str, JobType]]] = None,
        reconcile_failed_datasets: bool = True,
    ) -> SweepResult:
        """Operation 5 (Queue-Owned): Reclaim expired processing leases in a disjoint batch.

        - TX1 (Pure Queue Batch): Selects expired processing rows using STABLE
          `statement_timestamp()` + `ORDER BY lease_expires_at ASC, id ASC FOR UPDATE
          SKIP LOCKED LIMIT :batch_size` (enabling `ix_processing_jobs_processing_lease`),
          increments `claim_epoch` on every reclaimed row (fencing vanished workers
          immediately), and requeues with bounded backoff or marks terminally `'failed'`.
        - TX2 (Separated Per-Dataset Sync): For each terminally failed vector job,
          updates `datasets.indexing_status = 'FAILED'` iff `active_vector_version IS NULL`
          under Level 2 Exclusive Lock `2001` in its own short TX.
        - Vector Dataset Reconciliation: Automatic `reconcile_failed_vector_datasets` runs
          only when `reconcile_failed_datasets=True` AND (`job_types is None` or at least
          one requested job type belongs to `vector_job_types`), keeping `ml_training`-only
          sweeps strictly isolated from vector dataset state.
        """
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise InvalidJobRequestError("batch_size must be an integer >= 1.")

        filter_types = self._validate_job_types(job_types) if job_types is not None else None
        backoff_list = [float(b) for b in self._config.retry_backoff_seconds]

        type_clause = "AND job_type = ANY(:job_types) " if filter_types is not None else ""
        params: Dict[str, Any] = {
            "batch_size": batch_size,
            "backoff_schedule": backoff_list,
        }
        if filter_types is not None:
            params["job_types"] = filter_types

        records: List[SweptJobRecord] = []
        requeued_ids: List[uuid.UUID] = []
        failed_ids: List[uuid.UUID] = []
        terminal_vector_targets: List[Tuple[uuid.UUID, uuid.UUID]] = []

        # TX1: Pure queue batch reclaim
        async with self._open_queue_session() as db:
            rows = (
                await db.execute(
                    text(
                        "WITH sweep_clock AS MATERIALIZED ("
                        "    SELECT clock_timestamp() AS db_now"
                        "), "
                        "stale AS ("
                        "    SELECT id "
                        "    FROM processing_jobs "
                        "    WHERE status = 'processing' "
                        "      AND lease_expires_at IS NOT NULL "
                        "      AND lease_expires_at <= statement_timestamp() "
                        f"     {type_clause}"
                        "    ORDER BY lease_expires_at ASC, id ASC "
                        "    FOR UPDATE SKIP LOCKED "
                        "    LIMIT :batch_size"
                        ") "
                        "UPDATE processing_jobs AS p "
                        "SET status = CASE "
                        "        WHEN p.attempt_count >= p.max_attempts THEN 'failed' "
                        "        ELSE 'pending' "
                        "    END, "
                        "    claim_epoch = p.claim_epoch + 1, "
                        "    locked_by = NULL, "
                        "    locked_at = NULL, "
                        "    lease_expires_at = NULL, "
                        "    completed_at = CASE "
                        "        WHEN p.attempt_count >= p.max_attempts THEN c.db_now "
                        "        ELSE NULL "
                        "    END, "
                        "    available_at = CASE "
                        "        WHEN p.attempt_count >= p.max_attempts THEN p.available_at "
                        "        ELSE c.db_now + make_interval("
                        "            secs => (CAST(:backoff_schedule AS double precision[]))["
                        "                LEAST(GREATEST(p.attempt_count, 1), "
                        "                      array_length(CAST(:backoff_schedule AS double precision[]), 1))"
                        "            ]"
                        "        ) "
                        "    END, "
                        "    error_message = CASE "
                        "        WHEN p.attempt_count >= p.max_attempts "
                        "            THEN 'Job lease expired after reaching maximum attempts.' "
                        "        ELSE 'Job lease expired; requeued for retry.' "
                        "    END, "
                        "    updated_at = c.db_now "
                        "FROM stale s, sweep_clock c "
                        "WHERE p.id = s.id "
                        "RETURNING p.id, p.dataset_id, p.user_id, p.job_type, "
                        "          p.status, p.claim_epoch, p.attempt_count"
                    ),
                    params,
                )
            ).fetchall()

            await db.commit()

            for r in rows:
                rec = SweptJobRecord(
                    id=r[0],
                    dataset_id=r[1],
                    user_id=r[2],
                    job_type=r[3],
                    new_status=r[4],
                    new_claim_epoch=int(r[5]),
                    attempt_count=int(r[6]),
                )
                records.append(rec)
                if rec.new_status == JobStatus.FAILED.value:
                    failed_ids.append(rec.id)
                    if rec.job_type in self._config.vector_job_types:
                        terminal_vector_targets.append((rec.dataset_id, rec.user_id))
                else:
                    requeued_ids.append(rec.id)

        # TX2: Separated Dataset terminal failure syncs (Lock 2001 first)
        synced_datasets: List[uuid.UUID] = []
        failed_sync_datasets: List[uuid.UUID] = []
        failed_sync_errors: Dict[uuid.UUID, str] = {}
        seen_ds: set[uuid.UUID] = set()
        for ds_id, uid in terminal_vector_targets:
            if ds_id in seen_ds:
                continue
            seen_ds.add(ds_id)
            synced, sync_err = await self._safe_sync_dataset_terminal_failure(
                dataset_id=ds_id,
                user_id=uid,
                context="sweep_expired_leases",
            )
            if synced:
                synced_datasets.append(ds_id)
            elif sync_err is not None:
                if ds_id not in failed_sync_datasets:
                    failed_sync_datasets.append(ds_id)
                failed_sync_errors[ds_id] = sync_err

        should_reconcile_vector = reconcile_failed_datasets and (
            filter_types is None
            or any(jt in self._config.vector_job_types for jt in filter_types)
        )
        reconciled_ids: Tuple[uuid.UUID, ...] = ()
        if should_reconcile_vector:
            rec_res = await self.reconcile_failed_vector_datasets_with_errors(
                batch_size=batch_size
            )
            reconciled_ids = rec_res.reconciled_dataset_ids
            for ds_id in reconciled_ids:
                if ds_id not in synced_datasets:
                    synced_datasets.append(ds_id)
            for ds_id, err_msg in rec_res.failed_sync_errors:
                if ds_id not in failed_sync_datasets:
                    failed_sync_datasets.append(ds_id)
                failed_sync_errors.setdefault(ds_id, err_msg)

        return SweepResult(
            scanned_count=len(records),
            requeued_ids=tuple(requeued_ids),
            failed_ids=tuple(failed_ids),
            records=tuple(records),
            synced_dataset_ids=tuple(synced_datasets),
            reconciled_dataset_ids=reconciled_ids,
            failed_sync_dataset_ids=tuple(failed_sync_datasets),
            failed_sync_errors=tuple(failed_sync_errors.items()),
        )

    async def reconcile_failed_vector_datasets_with_errors(
        self,
        *,
        batch_size: int = 50,
    ) -> VectorReconciliationResult:
        """Bounded eventual-consistency repair for stranded vector datasets with TX2 error tracking.

        Discovery matches `_sync_dataset_terminal_failure`'s exact latest-vector-job invariant
        so historical failed jobs followed by newer completed/cancelled jobs never cause
        `LIMIT :batch_size` starvation.
        """
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise InvalidJobRequestError("batch_size must be an integer >= 1.")

        vec_placeholders, vec_params = self._vector_type_in_params()

        async with self._open_queue_session() as db:
            candidates = (
                await db.execute(
                    text(
                        "SELECT d.id, d.user_id "
                        "FROM datasets AS d "
                        "WHERE d.indexing_status IN ('PENDING', 'PROCESSING') "
                        "  AND d.active_vector_version IS NULL "
                        "  AND d.user_id IS NOT NULL "
                        "  AND NOT EXISTS ("
                        "      SELECT 1 FROM processing_jobs AS p_act "
                        "      WHERE p_act.dataset_id = d.id "
                        "        AND p_act.user_id = d.user_id "
                        "        AND p_act.status IN ('pending', 'processing') "
                        f"        AND p_act.job_type IN ({vec_placeholders})"
                        "  ) "
                        "  AND ("
                        "      SELECT p_latest.status "
                        "      FROM processing_jobs AS p_latest "
                        "      WHERE p_latest.dataset_id = d.id "
                        "        AND p_latest.user_id = d.user_id "
                        f"        AND p_latest.job_type IN ({vec_placeholders}) "
                        "      ORDER BY COALESCE(p_latest.completed_at, p_latest.updated_at, p_latest.created_at) DESC, "
                        "               p_latest.id DESC "
                        "      LIMIT 1"
                        "  ) = 'failed' "
                        "ORDER BY d.updated_at ASC, d.id ASC "
                        "LIMIT :batch_size"
                    ),
                    {"batch_size": batch_size, **vec_params},
                )
            ).fetchall()
            await db.commit()

        reconciled: List[uuid.UUID] = []
        failed_ids: List[uuid.UUID] = []
        failed_errors: List[Tuple[uuid.UUID, str]] = []
        for ds_id, uid in candidates:
            synced, sync_err = await self._safe_sync_dataset_terminal_failure(
                dataset_id=ds_id,
                user_id=uid,
                blocking_lock=False,
                context="reconcile_failed_vector_datasets",
            )
            if synced:
                reconciled.append(ds_id)
            elif sync_err is not None:
                failed_ids.append(ds_id)
                failed_errors.append((ds_id, sync_err))

        return VectorReconciliationResult(
            reconciled_dataset_ids=tuple(reconciled),
            failed_sync_dataset_ids=tuple(failed_ids),
            failed_sync_errors=tuple(failed_errors),
        )

    async def reconcile_failed_vector_datasets(
        self,
        *,
        batch_size: int = 50,
    ) -> Tuple[uuid.UUID, ...]:
        """Bounded eventual-consistency repair for datasets stranded between TX1 commit and TX2."""
        res = await self.reconcile_failed_vector_datasets_with_errors(batch_size=batch_size)
        return res.reconciled_dataset_ids

    # =======================================================================
    # Caller-Owned Transaction Operations (4 — NEVER commit/rollback/close db)
    # =======================================================================

    async def enqueue_job(
        self,
        db: AsyncSession,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        job_type: Union[str, JobType],
        metadata_payload: Optional[Dict[str, Any]] = None,
        max_attempts: Optional[int] = None,
        allow_existing: bool = False,
    ) -> ProcessingJob:
        """Operation 6 (Caller-Owned): Enqueue a job inside the caller's transaction.

        - Asserts caller TX is `READ COMMITTED` (fail closed, D-08 Option B+C).
        - Acquires Level 2 Shared `LockNamespace.DATASET (2001)` first.
        - Verifies owned `Dataset(id, user_id)` exists (`FOR KEY SHARE`).
        - Uses `async with db.begin_nested():` (SAVEPOINT) around insert so a D-01
          partial unique index collision never aborts the caller's outer transaction.
        - NEVER calls `db.commit()`, `db.rollback()`, or `db.close()`.
        """
        uid = _coerce_uuid(user_id, "user_id")
        ds_uuid = _coerce_uuid(dataset_id, "dataset_id")
        clean_type = self._validate_job_type(job_type)
        eff_max_attempts = (
            self._config.default_max_attempts if max_attempts is None else int(max_attempts)
        )
        if eff_max_attempts < 1:
            raise InvalidJobRequestError("max_attempts must be >= 1.")

        await self._assert_caller_read_committed(db)

        is_pg = _is_postgresql_session(db)
        if is_pg:
            # Level 2 Shared Dataset Lock (2001): blocks concurrent DELETE (Exclusive)
            # while allowing concurrent Shared enqueue / ML registrations.
            await LockHelper.acquire_shared_xact_lock(
                db, LockHelper.make_dataset_identity(ds_uuid)
            )
            ds_check = (
                await db.execute(
                    text(
                        "SELECT id FROM datasets "
                        "WHERE id = :dataset_id AND user_id = :user_id "
                        "FOR KEY SHARE"
                    ),
                    {"dataset_id": ds_uuid, "user_id": uid},
                )
            ).one_or_none()
        else:
            ds_check = (
                await db.execute(
                    select(Dataset.id).where(Dataset.id == ds_uuid, Dataset.user_id == uid)
                )
            ).one_or_none()

        if ds_check is None:
            raise DatasetOwnershipError(
                f"Dataset '{ds_uuid}' does not exist or is not owned by user '{uid}'."
            )

        job = ProcessingJob(
            user_id=uid,
            dataset_id=ds_uuid,
            job_type=clean_type,
            status=JobStatus.PENDING.value,
            max_attempts=eff_max_attempts,
            metadata_payload=metadata_payload,
        )

        is_vector = clean_type in self._config.vector_job_types
        try:
            async with db.begin_nested():
                db.add(job)
                await db.flush()
            return job
        except IntegrityError as exc:
            # P1-01: Classify ONLY the exact intended D-01 active-job partial unique index
            # violation as a duplicate active job; propagate all unrelated integrity errors
            # (PK, FK, CHECK, NOT NULL, unknown unique constraints) untouched.
            if not _is_active_job_duplicate_integrity_error(
                exc, is_pg=is_pg, is_vector=is_vector
            ):
                raise

            if not allow_existing:
                raise DuplicateActiveJobError(
                    f"An active '{clean_type}' (or conflicting vector) job already exists "
                    f"for dataset '{ds_uuid}'."
                ) from exc

            # SAVEPOINT rolled back cleanly; caller outer TX remains healthy.
            if is_vector:
                stmt = (
                    select(ProcessingJob)
                    .where(
                        ProcessingJob.dataset_id == ds_uuid,
                        ProcessingJob.user_id == uid,
                        ProcessingJob.status.in_(
                            (JobStatus.PENDING.value, JobStatus.PROCESSING.value)
                        ),
                        ProcessingJob.job_type.in_(tuple(self._config.vector_job_types)),
                    )
                    .order_by(ProcessingJob.created_at.asc(), ProcessingJob.id.asc())
                    .limit(1)
                )
            else:
                stmt = (
                    select(ProcessingJob)
                    .where(
                        ProcessingJob.dataset_id == ds_uuid,
                        ProcessingJob.user_id == uid,
                        ProcessingJob.job_type == clean_type,
                        ProcessingJob.status.in_(
                            (JobStatus.PENDING.value, JobStatus.PROCESSING.value)
                        ),
                    )
                    .order_by(ProcessingJob.created_at.asc(), ProcessingJob.id.asc())
                    .limit(1)
                )

            existing = (await db.execute(stmt)).scalar_one_or_none()
            if existing is None:
                # Do not hide the original failure if no matching tenant-owned active job exists.
                raise
            return existing

    async def complete_job(
        self,
        db: AsyncSession,
        *,
        job_id: Union[str, uuid.UUID],
        worker_id: str,
        claim_epoch: int,
        dataset_id: Optional[Union[str, uuid.UUID]] = None,
        user_id: Optional[Union[str, uuid.UUID]] = None,
        allowed_job_types: Optional[Sequence[Union[str, JobType]]] = None,
        metadata_patch: Optional[Dict[str, Any]] = None,
    ) -> CompletionResult:
        """Operation 7 (Caller-Owned): Fenced job completion inside caller's transaction.

        Executes the approved Two-Phase Lock-First + Post-Lock `MATERIALIZED
        clock_timestamp()` conditional UPDATE. NEVER calls `db.commit()`,
        `db.rollback()`, or `db.close()`.
        """
        jid = _coerce_uuid(job_id, "job_id")
        clean_worker = _validate_worker_id(worker_id)
        epoch = _validate_claim_epoch(claim_epoch)
        ds_uuid = _coerce_uuid(dataset_id, "dataset_id") if dataset_id is not None else None
        uid = _coerce_uuid(user_id, "user_id") if user_id is not None else None
        allowed_types_list = (
            self._validate_job_types(allowed_job_types)
            if allowed_job_types is not None
            else None
        )

        await self._assert_caller_read_committed(db)

        # Phase 1: Lock-First (no time predicate); inspect locked job_type under row lock
        locked = (
            await db.execute(
                text("SELECT id, job_type FROM processing_jobs WHERE id = :job_id FOR UPDATE"),
                {"job_id": jid},
            )
        ).one_or_none()
        if locked is None:
            return CompletionResult(
                completed=False,
                rowcount=0,
                job_id=jid,
                claim_epoch=epoch,
                reason="job_not_found",
            )

        locked_job_type = str(locked[1]) if len(locked) > 1 and locked[1] is not None else None
        if allowed_types_list is not None and locked_job_type not in allowed_types_list:
            return CompletionResult(
                completed=False,
                rowcount=0,
                job_id=jid,
                claim_epoch=epoch,
                job_type=locked_job_type,
                reason="invalid_job_type",
            )

        extra_where = ""
        params: Dict[str, Any] = {
            "job_id": jid,
            "worker_id": clean_worker,
            "claim_epoch": epoch,
        }
        if ds_uuid is not None:
            extra_where += " AND p.dataset_id = :dataset_id"
            params["dataset_id"] = ds_uuid
        if uid is not None:
            extra_where += " AND p.user_id = :user_id"
            params["user_id"] = uid
        if allowed_types_list is not None:
            extra_where += " AND p.job_type = ANY(:allowed_job_types)"
            params["allowed_job_types"] = allowed_types_list

        meta_set = ""
        if metadata_patch is not None:
            if not isinstance(metadata_patch, dict):
                raise InvalidJobRequestError("metadata_patch must be a dictionary when provided.")
            meta_set = (
                ", metadata_payload = CASE "
                "WHEN p.metadata_payload IS NULL OR jsonb_typeof(p.metadata_payload) <> 'object' "
                "THEN CAST(:metadata_patch AS jsonb) "
                "ELSE p.metadata_payload || CAST(:metadata_patch AS jsonb) END"
            )
            params["metadata_patch"] = json.dumps(metadata_patch)

        # Phase 2: Separate Post-Lock MATERIALIZED clock_timestamp() fenced UPDATE
        row = (
            await db.execute(
                text(
                    "WITH current_clock AS MATERIALIZED ("
                    "    SELECT clock_timestamp() AS db_now"
                    ") "
                    "UPDATE processing_jobs AS p "
                    "SET status = 'completed', "
                    "    locked_by = NULL, "
                    "    locked_at = NULL, "
                    "    lease_expires_at = NULL, "
                    "    completed_at = c.db_now, "
                    f"    updated_at = c.db_now{meta_set} "
                    "FROM current_clock c "
                    "WHERE p.id = :job_id "
                    "  AND p.status = 'processing' "
                    "  AND p.locked_by = :worker_id "
                    "  AND p.claim_epoch = :claim_epoch "
                    "  AND p.lease_expires_at IS NOT NULL "
                    "  AND p.lease_expires_at > c.db_now"
                    f"{extra_where} "
                    "RETURNING p.id, p.dataset_id, p.user_id, p.job_type, "
                    "          p.claim_epoch, p.completed_at, c.db_now AS server_now"
                ),
                params,
            )
        ).one_or_none()

        if row is None:
            return CompletionResult(
                completed=False,
                rowcount=0,
                job_id=jid,
                claim_epoch=epoch,
                job_type=locked_job_type,
                reason="stale_or_expired_lease",
            )

        return CompletionResult(
            completed=True,
            rowcount=1,
            job_id=row[0],
            dataset_id=row[1],
            user_id=row[2],
            job_type=row[3],
            claim_epoch=int(row[4]),
            completed_at=row[5],
            server_now=row[6],
        )

    async def complete_and_activate_job(
        self,
        db: AsyncSession,
        *,
        job_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        user_id: Union[str, uuid.UUID],
        worker_id: str,
        claim_epoch: int,
        staged_vector_version: str,
        metadata_patch: Optional[Dict[str, Any]] = None,
    ) -> ActivationResult:
        """Operation 8 (Caller-Owned): Atomic fenced job completion + Dataset activation.

        Follows the exact approved lock hierarchy:
            1. Validate exact canonical `staged_vector_version` (`v_{job_id.hex}_e{claim_epoch}`,
               no leading/trailing whitespace, no NUL bytes, <= 64 chars) BEFORE DB access.
            2. Level 2 Exclusive LockNamespace.DATASET (2001)
            3. `SELECT ... FROM datasets WHERE id = :did AND user_id = :uid FOR UPDATE`
               (aborts cleanly if dataset was deleted or marked EPHEMERAL_EXPIRED)
            4. Delegates to `complete_job(db, ..., allowed_job_types=vector_job_types)`
               (Phase 1 FOR UPDATE + job_type validation + Phase 2 post-lock
               `MATERIALIZED clock_timestamp()` fenced UPDATE)
            5. ONLY if `complete_job` returned `rowcount == 1`, updates
               `datasets.active_vector_version`, `indexing_status = 'READY'`,
               `storage_state = 'AVAILABLE'`.
        NEVER calls `db.commit()`, `db.rollback()`, or `db.close()`.
        """
        jid = _coerce_uuid(job_id, "job_id")
        ds_uuid = _coerce_uuid(dataset_id, "dataset_id")
        uid = _coerce_uuid(user_id, "user_id")
        clean_worker = _validate_worker_id(worker_id)
        epoch = _validate_claim_epoch(claim_epoch)

        # CR-01: Reject missing, malformed, or wrong-job/wrong-epoch staged_vector_version
        # BEFORE any database access, without silent whitespace normalization.
        clean_version = _validate_staged_vector_version(
            staged_vector_version,
            job_id=jid,
            claim_epoch=epoch,
        )

        await self._assert_caller_read_committed(db)

        # Step 1: Level 2 Exclusive Dataset Lock (2001) — serializes against DELETE /datasets/{id}
        if _is_postgresql_session(db):
            await LockHelper.acquire_exclusive_xact_lock(
                db, LockHelper.make_dataset_identity(ds_uuid)
            )

        # Step 2: Lock live parent Dataset row
        ds_row = (
            await db.execute(
                text(
                    "SELECT id, user_id, active_vector_version, storage_state "
                    "FROM datasets "
                    "WHERE id = :dataset_id AND user_id = :user_id "
                    "FOR UPDATE"
                ),
                {"dataset_id": ds_uuid, "user_id": uid},
            )
        ).one_or_none()

        if ds_row is None:
            return ActivationResult(
                activated=False,
                completed=False,
                rowcount=0,
                job_id=jid,
                dataset_id=ds_uuid,
                claim_epoch=epoch,
                reason="dataset_not_found_or_deleted",
            )

        prev_version: Optional[str] = ds_row[2]
        storage_state: str = str(ds_row[3])
        if storage_state == "EPHEMERAL_EXPIRED":
            return ActivationResult(
                activated=False,
                completed=False,
                rowcount=0,
                job_id=jid,
                dataset_id=ds_uuid,
                claim_epoch=epoch,
                previous_active_vector_version=prev_version,
                reason="dataset_ephemeral_expired",
            )

        # Step 3: P1-02 Part B — Fenced job completion restricted strictly to vector job types
        completion = await self.complete_job(
            db,
            job_id=jid,
            worker_id=clean_worker,
            claim_epoch=epoch,
            dataset_id=ds_uuid,
            user_id=uid,
            allowed_job_types=tuple(self._config.vector_job_types),
            metadata_patch=metadata_patch,
        )
        if not completion.completed or completion.rowcount != 1:
            return ActivationResult(
                activated=False,
                completed=False,
                rowcount=0,
                job_id=jid,
                dataset_id=ds_uuid,
                claim_epoch=epoch,
                previous_active_vector_version=prev_version,
                reason=completion.reason or "stale_or_expired_lease",
            )

        # Step 4: Activate vector pointer on live Dataset row inside caller's TX
        await db.execute(
            text(
                "UPDATE datasets "
                "SET active_vector_version = :active_ver, "
                "    indexing_status = 'READY', "
                "    storage_state = 'AVAILABLE', "
                "    updated_at = :db_now "
                "WHERE id = :dataset_id AND user_id = :user_id"
            ),
            {
                "active_ver": clean_version,
                "db_now": completion.server_now,
                "dataset_id": ds_uuid,
                "user_id": uid,
            },
        )

        return ActivationResult(
            activated=True,
            completed=True,
            rowcount=1,
            job_id=jid,
            dataset_id=ds_uuid,
            claim_epoch=epoch,
            active_vector_version=clean_version,
            previous_active_vector_version=prev_version,
            completed_at=completion.completed_at,
            server_now=completion.server_now,
        )

    @staticmethod
    async def verify_ml_artifact_pre_tx(
        storage_engine: ModelStorageEngine,
        *,
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        model_id: Union[str, uuid.UUID],
        artifact_metadata: Optional[ModelArtifactMetadata] = None,
        expected_checksum: Optional[str] = None,
    ) -> ModelArtifactMetadata:
        """Verify pre-saved ML artifact on disk off the event loop before opening a PG TX."""
        uid = _coerce_uuid(user_id, "user_id")
        ds_uuid = _coerce_uuid(dataset_id, "dataset_id")
        mid = _coerce_uuid(model_id, "model_id")
        clean_uid = str(uid).lower()
        clean_did = str(ds_uuid).lower()
        clean_mid = str(mid).lower()

        clean_expected: Optional[str] = None
        if expected_checksum is not None:
            if not isinstance(expected_checksum, str):
                raise InvalidJobRequestError("expected_checksum must be a string.")
            clean_expected = expected_checksum.strip().lower()
            if len(clean_expected) != 64 or any(c not in "0123456789abcdef" for c in clean_expected):
                raise InvalidJobRequestError("expected_checksum must be a 64-character hex SHA-256 digest.")

        if artifact_metadata is not None:
            if not isinstance(artifact_metadata, ModelArtifactMetadata):
                raise InvalidJobRequestError("artifact_metadata must be a ModelArtifactMetadata instance.")
            expected_rel_path = f"{clean_uid}/{clean_did}/{clean_mid}.joblib"
            actual_rel_path = str(artifact_metadata.relative_path).replace("\\", "/")
            meta_checksum = str(artifact_metadata.sha256_checksum).strip().lower()
            if (
                str(artifact_metadata.user_id).strip().lower() != clean_uid
                or str(artifact_metadata.dataset_id).strip().lower() != clean_did
                or str(artifact_metadata.model_id).strip().lower() != clean_mid
                or actual_rel_path != expected_rel_path
            ):
                raise ModelArtifactMismatchError(
                    f"Pre-TX artifact metadata does not match model identity ({clean_uid}/{clean_did}/{clean_mid})."
                )
            if len(meta_checksum) != 64 or any(c not in "0123456789abcdef" for c in meta_checksum):
                raise ModelArtifactMismatchError("artifact_metadata sha256_checksum is invalid.")
            if artifact_metadata.size_bytes <= 0:
                raise ModelArtifactMismatchError("artifact_metadata size_bytes must be > 0.")
            if clean_expected is not None and not hmac.compare_digest(meta_checksum, clean_expected):
                raise ModelArtifactMismatchError(
                    f"artifact_metadata checksum does not match expected_checksum for model '{clean_mid}'."
                )

        exists = await asyncio.to_thread(
            storage_engine.artifact_exists,
            user_id=clean_uid,
            dataset_id=clean_did,
            model_id=clean_mid,
        )
        if not exists:
            raise ArtifactNotFoundError(
                f"Model artifact file for model '{clean_mid}' does not exist in managed storage."
            )

        if artifact_metadata is not None:
            meta_checksum = str(artifact_metadata.sha256_checksum).strip().lower()
            ok = await asyncio.to_thread(
                storage_engine.verify_checksum,
                user_id=clean_uid,
                dataset_id=clean_did,
                model_id=clean_mid,
                expected_checksum=meta_checksum,
            )
            if not ok:
                raise ArtifactIntegrityError(
                    f"Checksum verification failed for pre-TX artifact '{clean_mid}'."
                )
            return artifact_metadata

        meta = await asyncio.to_thread(
            storage_engine.get_artifact_metadata,
            user_id=clean_uid,
            dataset_id=clean_did,
            model_id=clean_mid,
        )
        if clean_expected is not None and not hmac.compare_digest(
            str(meta.sha256_checksum).strip().lower(), clean_expected
        ):
            raise ArtifactIntegrityError(
                f"Checksum verification failed for pre-TX artifact '{clean_mid}'."
            )
        return meta

    async def complete_ml_training_job(
        self,
        db: AsyncSession,
        *,
        registry: ModelRegistry,
        job_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        user_id: Union[str, uuid.UUID],
        worker_id: str,
        claim_epoch: int,
        register_model_kwargs: Dict[str, Any],
        metadata_patch: Optional[Dict[str, Any]] = None,
    ) -> MLTrainingCompletionResult:
        """Operation 9 (Caller-Owned Orchestration Pattern): Atomic ML registration + job completion.

        Strict lock order & I/O boundaries:
        - Artifact MUST be pre-saved and pre-verified off-loop (`artifact_metadata` required,
          `model=None`); performs ZERO filesystem I/O inside the PostgreSQL transaction (`P2-01`).
        - Executes `registry.register_model(db, ..., preverified_artifact=True)` (acquiring Level 1 [1001] ->
          Level 2 [2001 Shared] -> Level 3 [3001] -> Level 4 [3002], flush only)
          followed by `complete_job(db, ...)` (Job Row FOR UPDATE + post-lock
          `clock_timestamp()` fence) inside a `SAVEPOINT` (`db.begin_nested()`).
        - If `complete_job` fails fencing (`rowcount == 0`), rolls back the inner
          `SAVEPOINT` automatically so the flushed `MLModel` is erased cleanly without
          committing or closing the caller's session.
        """
        jid = _coerce_uuid(job_id, "job_id")
        ds_uuid = _coerce_uuid(dataset_id, "dataset_id")
        uid = _coerce_uuid(user_id, "user_id")
        clean_worker = _validate_worker_id(worker_id)
        epoch = _validate_claim_epoch(claim_epoch)

        if not isinstance(register_model_kwargs, dict):
            raise InvalidJobRequestError("register_model_kwargs must be a dict.")
        training_res = register_model_kwargs.get("training_result")
        if register_model_kwargs.get("model") is not None or (
            training_res is not None and getattr(training_res, "fitted_pipeline", None) is not None
        ):
            raise InvalidJobRequestError(
                "complete_ml_training_job requires artifacts to be pre-saved outside the "
                "database transaction (pass model=None and training_result without fitted_pipeline)."
            )

        await self._assert_caller_read_committed(db)

        reg_kwargs = dict(register_model_kwargs)
        reg_kwargs.pop("user_id", None)
        reg_kwargs.pop("dataset_id", None)
        reg_kwargs.pop("preverified_artifact", None)
        reg_kwargs["model"] = None

        artifact_metadata = reg_kwargs.get("artifact_metadata")
        if artifact_metadata is None or not isinstance(artifact_metadata, ModelArtifactMetadata):
            raise InvalidJobRequestError(
                "complete_ml_training_job requires pre-verified artifact_metadata "
                "(ModelArtifactMetadata) prepared outside the database transaction."
            )

        clean_uid = str(uid).lower()
        clean_did = str(ds_uuid).lower()
        supplied_mid = reg_kwargs.get("model_id")
        clean_mid = str(_coerce_uuid(supplied_mid, "model_id")).lower() if supplied_mid is not None else None
        expected_rel = f"{clean_uid}/{clean_did}/{artifact_metadata.model_id.strip().lower()}.joblib"
        if (
            str(artifact_metadata.user_id).strip().lower() != clean_uid
            or str(artifact_metadata.dataset_id).strip().lower() != clean_did
            or (clean_mid is not None and str(artifact_metadata.model_id).strip().lower() != clean_mid)
            or str(artifact_metadata.relative_path).replace("\\", "/") != expected_rel
        ):
            raise InvalidJobRequestError(
                "artifact_metadata does not match the (user_id, dataset_id, model_id) of this job."
            )

        class _CompletionRejectedRollback(Exception):
            def __init__(self, reason: str) -> None:
                self.reason = reason

        ml_model: Optional[MLModel] = None
        completion: Optional[CompletionResult] = None

        try:
            async with db.begin_nested():
                # 1. Register MLModel first: zero disk I/O inside PG TX (preverified_artifact=True)
                ml_model = await registry.register_model(
                    db,
                    user_id=uid,
                    dataset_id=ds_uuid,
                    preverified_artifact=True,
                    **reg_kwargs,
                )

                # 2. CR-02: Restrict fenced completion strictly to 'ml_training' (Phase 1 lock
                #    check + Phase 2 ANY(:allowed_job_types)) as final SQL mutation before COMMIT
                completion = await self.complete_job(
                    db,
                    job_id=jid,
                    worker_id=clean_worker,
                    claim_epoch=epoch,
                    dataset_id=ds_uuid,
                    user_id=uid,
                    allowed_job_types=(JobType.ML_TRAINING.value,),
                    metadata_patch=metadata_patch,
                )
                if not completion.completed or completion.rowcount != 1:
                    raise _CompletionRejectedRollback(
                        completion.reason or "stale_or_expired_lease"
                    )
        except _CompletionRejectedRollback as rejected:
            return MLTrainingCompletionResult(
                completed=False,
                rowcount=0,
                job_id=jid,
                claim_epoch=epoch,
                ml_model=None,
                reason=rejected.reason,
            )

        assert completion is not None
        return MLTrainingCompletionResult(
            completed=True,
            rowcount=1,
            job_id=jid,
            claim_epoch=epoch,
            ml_model=ml_model,
            completed_at=completion.completed_at,
            server_now=completion.server_now,
        )
