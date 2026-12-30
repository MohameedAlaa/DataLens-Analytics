"""Background Reconciler Worker for ML Model Artifacts & Dataset Tombstones (Phase 08, Step 3.3).

Periodically discovers and reconciles:
1. Orphaned or stale ML model artifacts on disk (`<user_id>/<dataset_id>/<model_id>.joblib`)
   whose PostgreSQL `ml_models` records rolled back, failed post-commit deletion, or were
   interrupted by a process crash.
2. Incomplete `DatasetStorageTombstone` records whose post-commit cleanup of model artifacts,
   dataset Parquet directories, ChromaDB vectors, or context caches partially failed or was
   interrupted before completion.

Safety Invariants Enforced:
- Never deletes a valid artifact belonging to an active, archived, corrupted, or failed
  PostgreSQL `MLModel` record unless the parent dataset itself has been deleted and recorded
  in `dataset_storage_tombstones`.
- Never deletes an artifact belonging to an in-flight `ModelRegistry.register_model`
  transaction: revalidates candidate artifacts under PostgreSQL hierarchical advisory locks
  (`Level 2 Shared Dataset Lock 2001` -> `Level 4 Exclusive Model ID Lock 3002`).
- Never deletes a newer artifact generation (`G2`) at the same canonical path when cleaning up
  an older generation (`G1`): always passes `expected_checksum` into cross-process-safe
  `ModelRegistry.cleanup_orphan_artifact` / `ModelStorageEngine.delete_model`.
- Multi-process safe: coordinates across worker instances using PostgreSQL session-level
  advisory locks in `LockNamespace.RECONCILER_CLAIM` (`5001`, `reconcile:<dataset_id>`) on
  a dedicated `NullPool` connection.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import time
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Set, Tuple
import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

try:
    from config import settings
    from db.config import db_settings
    from db.locks import (
        LockConfigurationError,
        LockError,
        LockHelper,
        LockMode,
    )
    from db.models import Dataset, DatasetStorageTombstone, MLModel
    from db.session import get_session_factory
    from services.ml.model_storage import (
        ModelStorageEngine,
        ModelStorageError,
        StorageSecurityError,
        _is_symlink_or_reparse_point,
    )
    from services.ml.registry import (
        ModelRegistry,
        ModelRegistryError,
    )
    from services.ml.schemas import ModelArtifactMetadata
except ImportError:
    from backend.config import settings
    from backend.db.config import db_settings
    from backend.db.locks import (
        LockConfigurationError,
        LockError,
        LockHelper,
        LockMode,
    )
    from backend.db.models import Dataset, DatasetStorageTombstone, MLModel
    from backend.db.session import get_session_factory
    from backend.services.ml.model_storage import (
        ModelStorageEngine,
        ModelStorageError,
        StorageSecurityError,
        _is_symlink_or_reparse_point,
    )
    from backend.services.ml.registry import (
        ModelRegistry,
        ModelRegistryError,
    )
    from backend.services.ml.schemas import ModelArtifactMetadata


def _get_default_dataset_manager() -> Any:
    try:
        from dataset_manager import dataset_manager
        return dataset_manager
    except ImportError:
        from backend.dataset_manager import dataset_manager
        return dataset_manager


def _get_default_vector_store() -> Any:
    try:
        from services.data.vector_store import get_vector_store
        return get_vector_store()
    except ImportError:
        from backend.services.data.vector_store import get_vector_store
        return get_vector_store()


def _default_invalidate_dataset_context(*, dataset_id: str, user_id: Optional[str] = None) -> None:
    try:
        from api_helpers import invalidate_dataset_context
        invalidate_dataset_context(dataset_id=dataset_id, user_id=user_id)
    except ImportError:
        from backend.api_helpers import invalidate_dataset_context
        invalidate_dataset_context(dataset_id=dataset_id, user_id=user_id)


def _is_postgresql_session(db: Any) -> bool:
    """Detect whether an AsyncSession or bound connection targets a PostgreSQL dialect."""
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

logger = logging.getLogger(__name__)


# ============================================================================
# Configuration & Observability Dataclasses
# ============================================================================


@dataclass(frozen=True)
class ReconcilerConfig:
    """Configuration for the background ModelReconcilerWorker."""

    enabled: bool = field(default_factory=lambda: bool(getattr(settings, "reconciler_enabled", True)))
    interval_seconds: float = field(
        default_factory=lambda: float(getattr(settings, "reconciler_interval_seconds", 60.0))
    )
    max_datasets_per_cycle: int = field(
        default_factory=lambda: int(getattr(settings, "reconciler_max_datasets_per_cycle", 50))
    )
    max_artifacts_per_cycle: int = field(
        default_factory=lambda: int(getattr(settings, "reconciler_max_artifacts_per_cycle", 200))
    )
    max_retries: int = field(
        default_factory=lambda: int(getattr(settings, "reconciler_max_retries", 5))
    )
    retry_base_backoff_seconds: float = field(
        default_factory=lambda: float(getattr(settings, "reconciler_retry_base_backoff_seconds", 1.0))
    )
    retry_max_backoff_seconds: float = field(
        default_factory=lambda: float(getattr(settings, "reconciler_retry_max_backoff_seconds", 60.0))
    )
    min_artifact_age_seconds: float = field(
        default_factory=lambda: float(getattr(settings, "reconciler_min_artifact_age_seconds", 0.0))
    )
    shutdown_timeout_seconds: float = field(
        default_factory=lambda: float(getattr(settings, "reconciler_shutdown_timeout_seconds", 10.0))
    )

    def __post_init__(self) -> None:
        if self.interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive.")
        if self.max_datasets_per_cycle < 1:
            raise ValueError("max_datasets_per_cycle must be >= 1.")
        if self.max_artifacts_per_cycle < 1:
            raise ValueError("max_artifacts_per_cycle must be >= 1.")
        if self.max_retries < 1:
            raise ValueError("max_retries must be >= 1.")
        if self.retry_base_backoff_seconds < 0:
            raise ValueError("retry_base_backoff_seconds must be >= 0.")
        if self.retry_max_backoff_seconds < 0:
            raise ValueError("retry_max_backoff_seconds must be >= 0.")
        if self.min_artifact_age_seconds < 0:
            raise ValueError("min_artifact_age_seconds must be >= 0.")
        if self.shutdown_timeout_seconds <= 0:
            raise ValueError("shutdown_timeout_seconds must be positive.")

    def compute_backoff_seconds(self, retry_attempt: int) -> float:
        """Compute bounded exponential backoff in seconds for a 1-indexed retry attempt."""
        if retry_attempt <= 0 or self.retry_base_backoff_seconds <= 0:
            return 0.0
        delay = self.retry_base_backoff_seconds * (2 ** (retry_attempt - 1))
        return float(min(delay, self.retry_max_backoff_seconds))


@dataclass
class DatasetReconciliationSummary:
    """Result of reconciling a single dataset's on-disk model artifacts."""

    user_id: uuid.UUID
    dataset_id: uuid.UUID
    claimed: bool = True
    artifacts_inspected: int = 0
    orphans_discovered: int = 0
    artifacts_deleted: int = 0
    valid_artifacts_preserved: int = 0
    in_flight_artifacts_skipped: int = 0
    missing_artifacts: int = 0
    failed_operations: int = 0
    retry_attempts: int = 0
    errors: List[str] = field(default_factory=list)


@dataclass
class TombstoneCleanupResult:
    """Result of processing a single DatasetStorageTombstone record."""

    dataset_id: uuid.UUID
    user_id: Optional[uuid.UUID]
    claimed: bool = True
    completed: bool = False
    models_cleared: bool = False
    dataset_files_cleared: bool = False
    vectors_cleared: bool = False
    cache_cleared: bool = False
    artifacts_deleted: int = 0
    retry_count: int = 0
    last_error: Optional[str] = None


@dataclass
class ReconcilerCycleMetrics:
    """Structured metrics emitted for a single reconciliation cycle."""

    cycle_id: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_seconds: float = 0.0
    datasets_inspected: int = 0
    tombstones_inspected: int = 0
    tombstones_completed: int = 0
    datasets_skipped_claimed: int = 0
    artifacts_inspected: int = 0
    orphans_discovered: int = 0
    artifacts_deleted: int = 0
    valid_artifacts_preserved: int = 0
    in_flight_artifacts_skipped: int = 0
    missing_artifacts: int = 0
    failed_operations: int = 0
    retry_attempts: int = 0
    errors: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class ReconcilerStatus:
    """Observable status snapshot of the ModelReconcilerWorker."""

    enabled: bool
    running: bool
    total_cycles_run: int
    total_datasets_inspected: int
    total_tombstones_inspected: int
    total_tombstones_completed: int
    total_artifacts_deleted: int
    total_valid_artifacts_preserved: int
    total_failed_operations: int
    last_cycle_metrics: Optional[ReconcilerCycleMetrics]
    last_error: Optional[str]


# ============================================================================
# ModelReconcilerWorker Implementation
# ============================================================================


class ModelReconcilerWorker:
    """Background worker that reconciles orphaned ML artifacts and dataset tombstones."""

    def __init__(
        self,
        *,
        session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
        storage_engine: Optional[ModelStorageEngine] = None,
        registry: Optional[ModelRegistry] = None,
        dataset_manager: Optional[Any] = None,
        vector_store_getter: Optional[Callable[[], Any]] = None,
        context_cache_invalidator: Optional[Callable[..., Any]] = None,
        lock_engine: Optional[AsyncEngine] = None,
        config: Optional[ReconcilerConfig] = None,
    ) -> None:
        self._session_factory = session_factory
        self._storage_engine = storage_engine or ModelStorageEngine()
        self._registry = registry or ModelRegistry(storage_engine=self._storage_engine)
        self._dataset_manager = dataset_manager
        self._vector_store_getter = vector_store_getter or _get_default_vector_store
        self._context_cache_invalidator = context_cache_invalidator or _default_invalidate_dataset_context
        self._lock_engine = lock_engine
        self._owns_lock_engine = False
        self._config = config or ReconcilerConfig()

        # Worker lifecycle synchronization
        self._lifecycle_lock = asyncio.Lock()
        self._stop_event: Optional[asyncio.Event] = None
        self._task: Optional[asyncio.Task[None]] = None
        self._cycle_execution_lock = asyncio.Lock()

        # In-process fallback claim set (supplements PG session advisory lock 5001)
        self._in_process_claims_lock = asyncio.Lock()
        self._in_process_claims: Set[uuid.UUID] = set()

        # Cumulative observability counters
        self._total_cycles_run: int = 0
        self._total_datasets_inspected: int = 0
        self._total_tombstones_inspected: int = 0
        self._total_tombstones_completed: int = 0
        self._total_artifacts_deleted: int = 0
        self._total_valid_artifacts_preserved: int = 0
        self._total_failed_operations: int = 0
        self._last_cycle_metrics: Optional[ReconcilerCycleMetrics] = None
        self._last_error: Optional[str] = None

    @property
    def config(self) -> ReconcilerConfig:
        return self._config

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def get_status(self) -> ReconcilerStatus:
        """Return an immutable snapshot of the worker's operational status."""
        return ReconcilerStatus(
            enabled=self._config.enabled,
            running=self.is_running,
            total_cycles_run=self._total_cycles_run,
            total_datasets_inspected=self._total_datasets_inspected,
            total_tombstones_inspected=self._total_tombstones_inspected,
            total_tombstones_completed=self._total_tombstones_completed,
            total_artifacts_deleted=self._total_artifacts_deleted,
            total_valid_artifacts_preserved=self._total_valid_artifacts_preserved,
            total_failed_operations=self._total_failed_operations,
            last_cycle_metrics=self._last_cycle_metrics,
            last_error=self._last_error,
        )

    def _resolve_session_factory(self) -> Optional[async_sessionmaker[AsyncSession]]:
        if self._session_factory is not None:
            return self._session_factory
        return get_session_factory()

    def _get_or_create_lock_engine(
        self,
        factory: Optional[async_sessionmaker[AsyncSession]] = None,
    ) -> Optional[AsyncEngine]:
        """Resolve or lazily create a dedicated NullPool AsyncEngine for session claim locks."""
        if self._lock_engine is not None:
            return self._lock_engine

        try:
            from db.config import extract_asyncpg_connect_args
        except ImportError:
            from backend.db.config import extract_asyncpg_connect_args

        active_factory = factory or self._resolve_session_factory()
        if active_factory is not None:
            bind = active_factory.kw.get("bind")
            if isinstance(bind, AsyncEngine):
                if bind.dialect.name != "postgresql":
                    return None
                # Create a dedicated NullPool engine targeting the exact same URL with asyncpg SSL preserved
                raw_bind_url = (
                    bind.url.render_as_string(hide_password=False)
                    if hasattr(bind.url, "render_as_string")
                    else str(bind.url)
                )
                engine_url, connect_args = extract_asyncpg_connect_args(raw_bind_url)
                if (
                    not connect_args
                    and db_settings.engine_url
                    and db_settings.engine_url == engine_url
                    and db_settings.connect_args
                ):
                    connect_args = dict(db_settings.connect_args)
                engine_kwargs: Dict[str, Any] = {"poolclass": NullPool, "echo": False}
                if connect_args:
                    engine_kwargs["connect_args"] = connect_args
                self._lock_engine = create_async_engine(
                    engine_url or raw_bind_url,
                    **engine_kwargs,
                )
                self._owns_lock_engine = True
                return self._lock_engine

        if db_settings.async_url and "postgresql" in db_settings.async_url.lower():
            engine_url, connect_args = extract_asyncpg_connect_args(db_settings.async_url)
            engine_kwargs = {"poolclass": NullPool, "echo": False}
            if connect_args:
                engine_kwargs["connect_args"] = connect_args
            self._lock_engine = create_async_engine(
                engine_url or db_settings.async_url,
                **engine_kwargs,
            )
            self._owns_lock_engine = True
            return self._lock_engine

        return None

    async def _dispose_owned_lock_engine(self) -> None:
        if self._owns_lock_engine and self._lock_engine is not None:
            try:
                await self._lock_engine.dispose()
            except Exception as exc:
                logger.warning(
                    "Error disposing reconciler NullPool lock engine",
                    extra={"error": str(exc)},
                )
            finally:
                self._lock_engine = None
                self._owns_lock_engine = False

    # ------------------------------------------------------------------------
    # Lifecycle Management (Startup & Shutdown)
    # ------------------------------------------------------------------------

    async def start(self) -> Optional[asyncio.Task[None]]:
        """Start the periodic background reconciliation loop.

        Idempotent: calling `start()` when already running returns the existing
        task without spawning duplicates. If `config.enabled` is False, logs and
        returns `None` without starting a background task.
        """
        async with self._lifecycle_lock:
            if not self._config.enabled:
                logger.info("ModelReconcilerWorker is disabled via configuration; skipping startup.")
                return None

            if self._task is not None and not self._task.done():
                logger.debug("ModelReconcilerWorker is already running; skipping duplicate start.")
                return self._task

            self._stop_event = asyncio.Event()
            self._task = asyncio.create_task(
                self._run_loop(),
                name="datalens-model-reconciler-worker",
            )
            logger.info(
                "ModelReconcilerWorker started",
                extra={
                    "interval_seconds": self._config.interval_seconds,
                    "max_datasets_per_cycle": self._config.max_datasets_per_cycle,
                    "max_artifacts_per_cycle": self._config.max_artifacts_per_cycle,
                    "max_retries": self._config.max_retries,
                },
            )
            return self._task

    async def stop(self) -> None:
        """Signal the background worker to stop and wait cleanly for termination.

        Idempotent: safe to call multiple times or when the worker was never started.
        """
        async with self._lifecycle_lock:
            task = self._task
            stop_event = self._stop_event
            if stop_event is not None:
                stop_event.set()

            if task is not None:
                if not task.done():
                    try:
                        await asyncio.wait_for(
                            asyncio.shield(task),
                            timeout=self._config.shutdown_timeout_seconds,
                        )
                    except asyncio.TimeoutError:
                        logger.warning(
                            "ModelReconcilerWorker did not finish cycle within shutdown timeout; cancelling task.",
                            extra={"shutdown_timeout_seconds": self._config.shutdown_timeout_seconds},
                        )
                        task.cancel()
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass
                        except Exception as exc:
                            logger.warning(
                                "ModelReconcilerWorker raised error during cancellation",
                                extra={"error": str(exc)},
                            )
                    except asyncio.CancelledError:
                        pass
                    except Exception as exc:
                        logger.warning(
                            "ModelReconcilerWorker exited with error during stop",
                            extra={"error": str(exc)},
                        )
                self._task = None
                self._stop_event = None

            await self._dispose_owned_lock_engine()
            logger.info("ModelReconcilerWorker stopped cleanly.")

    async def _run_loop(self) -> None:
        """Internal periodic loop executing reconciliation cycles until stopped."""
        stop_event = self._stop_event
        if stop_event is None:
            return

        try:
            while not stop_event.is_set():
                # Wait for the configured interval or until stop_event is signaled
                try:
                    await asyncio.wait_for(
                        stop_event.wait(),
                        timeout=self._config.interval_seconds,
                    )
                    # stop_event was set
                    break
                except asyncio.TimeoutError:
                    pass

                if stop_event.is_set():
                    break

                try:
                    await self.run_cycle()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._last_error = f"{type(exc).__name__}: {exc}"
                    logger.error(
                        "Unexpected error in ModelReconcilerWorker cycle",
                        extra={"error": self._last_error},
                        exc_info=True,
                    )
        except asyncio.CancelledError:
            logger.debug("ModelReconcilerWorker loop cancelled.")
            raise

    # ------------------------------------------------------------------------
    # Multi-Process Dataset Claim Coordination (Namespace 5001)
    # ------------------------------------------------------------------------

    @asynccontextmanager
    async def _claim_dataset(
        self,
        dataset_id: uuid.UUID,
        *,
        factory: Optional[async_sessionmaker[AsyncSession]] = None,
    ) -> AsyncIterator[bool]:
        """Attempt a non-blocking claim on `dataset_id` across coroutines and OS processes.

        Uses:
        1. In-process claim tracking (`_in_process_claims`) for same-worker coroutine safety.
        2. PostgreSQL session-level advisory lock in `LockNamespace.RECONCILER_CLAIM` (`5001`,
           `reconcile:<dataset_id>`) on a dedicated `NullPool` connection so multiple worker
           instances or separate OS processes never reconcile the same dataset concurrently.
        """
        async with self._in_process_claims_lock:
            if dataset_id in self._in_process_claims:
                yield False
                return
            self._in_process_claims.add(dataset_id)

        try:
            lock_engine = self._get_or_create_lock_engine(factory)
            if lock_engine is None or lock_engine.dialect.name != "postgresql":
                # Non-PostgreSQL test bind (e.g., SQLite unit test): in-process claim is sufficient
                yield True
                return

            claim_ident = LockHelper.make_reconciler_claim_identity(dataset_id)
            try:
                async with LockHelper.try_session_lock(claim_ident, engine=lock_engine) as handle:
                    yield bool(handle.acquired)
            except LockConfigurationError:
                yield True
        finally:
            async with self._in_process_claims_lock:
                self._in_process_claims.discard(dataset_id)

    # ------------------------------------------------------------------------
    # Candidate Discovery (Bounded, Metadata-Only, No Pipeline Deserialization)
    # ------------------------------------------------------------------------

    def _scan_on_disk_dataset_dirs(self, max_dirs: int) -> List[Tuple[uuid.UUID, uuid.UUID]]:
        """Discover canonical `<user_uuid>/<dataset_uuid>` directories on disk without loading models.

        Strictly validates directory names as UUIDs and rejects symlinks/reparse points via `lstat`.
        """
        root = self._storage_engine.storage_root
        if not root.exists():
            return []

        discovered: List[Tuple[uuid.UUID, uuid.UUID]] = []
        try:
            root_st = os.lstat(root)
            if _is_symlink_or_reparse_point(root_st):
                logger.error(
                    "Storage root is a symlink or reparse point; aborting directory scan.",
                    extra={"storage_root": str(root)},
                )
                return []

            with os.scandir(root) as user_entries:
                user_names = sorted(e.name for e in user_entries)
        except OSError as exc:
            logger.warning(
                "Failed scanning model storage root for dataset directories",
                extra={"storage_root": str(root), "error": str(exc)},
            )
            return []

        for user_name in user_names:
            if len(discovered) >= max_dirs:
                break
            try:
                user_uuid = uuid.UUID(user_name)
            except (ValueError, TypeError):
                continue

            user_dir = root / str(user_uuid)
            try:
                user_st = os.lstat(user_dir)
                if _is_symlink_or_reparse_point(user_st):
                    continue
                if not user_dir.is_dir():
                    continue
                with os.scandir(user_dir) as ds_entries:
                    ds_names = sorted(e.name for e in ds_entries)
            except OSError:
                continue

            for ds_name in ds_names:
                if len(discovered) >= max_dirs:
                    break
                try:
                    ds_uuid = uuid.UUID(ds_name)
                except (ValueError, TypeError):
                    continue

                ds_dir = user_dir / str(ds_uuid)
                try:
                    ds_st = os.lstat(ds_dir)
                    if _is_symlink_or_reparse_point(ds_st):
                        continue
                    if not ds_dir.is_dir():
                        continue
                except OSError:
                    continue

                discovered.append((user_uuid, ds_uuid))

        return discovered

    async def _discover_active_datasets(
        self,
        factory: async_sessionmaker[AsyncSession],
        limit: int,
    ) -> List[Tuple[uuid.UUID, uuid.UUID]]:
        """Discover up to `limit` `(user_id, dataset_id)` pairs for active artifact reconciliation.

        Combines:
        1. On-disk `<user_uuid>/<dataset_uuid>` directories (so orphaned artifacts for rolled-back
           or deleted datasets without tombstones are always found).
        2. Active `Dataset` rows in PostgreSQL ordered by `updated_at ASC, id ASC`.
        Excludes any `dataset_id` that has a `DatasetStorageTombstone` row (handled by tombstone flow).
        """
        candidates: List[Tuple[uuid.UUID, uuid.UUID]] = []
        seen_datasets: Set[uuid.UUID] = set()

        # 1. Scan on-disk directories first (bounded to 2 * limit before tombstone filtering)
        disk_pairs = await asyncio.to_thread(self._scan_on_disk_dataset_dirs, max(limit * 2, 10))

        async with factory() as db:
            # Find any tombstones so we don't run active reconciliation on deleted datasets
            tombstone_stmt = select(DatasetStorageTombstone.dataset_id)
            tombstone_res = await db.execute(tombstone_stmt)
            tombstone_ids: Set[uuid.UUID] = {row[0] for row in tombstone_res.all() if row[0] is not None}

            for user_uuid, ds_uuid in disk_pairs:
                if ds_uuid in tombstone_ids or ds_uuid in seen_datasets:
                    continue
                seen_datasets.add(ds_uuid)
                candidates.append((user_uuid, ds_uuid))
                if len(candidates) >= limit:
                    return candidates

            # 2. Query active Dataset rows from PostgreSQL that have an on-disk model directory
            remaining = limit - len(candidates)
            if remaining > 0:
                storage_root = self._storage_engine.storage_root
                ds_stmt = (
                    select(Dataset.user_id, Dataset.id)
                    .where(Dataset.user_id.is_not(None))
                    .order_by(Dataset.updated_at.asc(), Dataset.id.asc())
                    .limit(limit * 2)
                )
                ds_res = await db.execute(ds_stmt)
                for row_uid, row_did in ds_res.all():
                    if row_uid is None or row_did is None:
                        continue
                    if row_did in tombstone_ids or row_did in seen_datasets:
                        continue
                    if not (storage_root / str(row_uid) / str(row_did)).exists():
                        continue
                    seen_datasets.add(row_did)
                    candidates.append((row_uid, row_did))
                    if len(candidates) >= limit:
                        break

        return candidates

    async def _discover_pending_tombstones(
        self,
        factory: async_sessionmaker[AsyncSession],
        limit: int,
        *,
        ignore_backoff: bool = False,
    ) -> List[uuid.UUID]:
        """Discover up to `limit` tombstone `dataset_id`s requiring cleanup."""
        now = datetime.now(timezone.utc)
        eligible_ids: List[uuid.UUID] = []

        async with factory() as db:
            stmt = (
                select(DatasetStorageTombstone)
                .where(
                    or_(
                        DatasetStorageTombstone.models_cleared.is_(False),
                        DatasetStorageTombstone.dataset_files_cleared.is_(False),
                        DatasetStorageTombstone.vectors_cleared.is_(False),
                        DatasetStorageTombstone.cache_cleared.is_(False),
                    ),
                    DatasetStorageTombstone.retry_count < self._config.max_retries,
                )
                .order_by(
                    DatasetStorageTombstone.retry_count.asc(),
                    DatasetStorageTombstone.updated_at.asc(),
                    DatasetStorageTombstone.dataset_id.asc(),
                )
                .limit(limit * 2)
            )
            res = await db.execute(stmt)
            rows = list(res.scalars().all())

            for ts in rows:
                if not ignore_backoff and ts.retry_count and ts.retry_count > 0 and ts.updated_at is not None:
                    updated_utc = (
                        ts.updated_at
                        if ts.updated_at.tzinfo is not None
                        else ts.updated_at.replace(tzinfo=timezone.utc)
                    )
                    elapsed = max(0.0, (now - updated_utc).total_seconds())
                    required_backoff = self._config.compute_backoff_seconds(int(ts.retry_count))
                    if elapsed < required_backoff:
                        continue

                eligible_ids.append(ts.dataset_id)
                if len(eligible_ids) >= limit:
                    break

        return eligible_ids

    # ------------------------------------------------------------------------
    # Active Dataset Artifact Reconciliation
    # ------------------------------------------------------------------------

    async def reconcile_dataset(
        self,
        *,
        user_id: uuid.UUID,
        dataset_id: uuid.UUID,
        max_artifacts: Optional[int] = None,
    ) -> DatasetReconciliationSummary:
        """Reconcile on-disk model artifacts for a single `(user_id, dataset_id)` pair.

        Acquires the multi-process Reconciler Claim Lock (`5001`) first. If another worker
        already holds the claim, returns immediately with `claimed=False`.
        """
        summary = DatasetReconciliationSummary(user_id=user_id, dataset_id=dataset_id)
        factory = self._resolve_session_factory()
        if factory is None:
            summary.claimed = False
            summary.errors.append("Database session factory is not configured.")
            return summary

        async with self._claim_dataset(dataset_id, factory=factory) as claimed:
            if not claimed:
                summary.claimed = False
                return summary

            # Verify no tombstone exists for this dataset before running active reconciliation
            async with factory() as db:
                ts_stmt = select(DatasetStorageTombstone.dataset_id).where(
                    DatasetStorageTombstone.dataset_id == dataset_id
                )
                if (await db.execute(ts_stmt)).scalar_one_or_none() is not None:
                    return summary

            # Enumerate on-disk artifacts without loading joblib pipelines
            try:
                artifacts = await asyncio.to_thread(
                    self._storage_engine.list_dataset_artifacts,
                    user_id=user_id,
                    dataset_id=dataset_id,
                )
            except StorageSecurityError as exc:
                err_msg = f"Security violation listing artifacts for dataset {dataset_id}: {exc}"
                summary.failed_operations += 1
                summary.errors.append(err_msg)
                logger.error(err_msg, extra={"user_id": str(user_id), "dataset_id": str(dataset_id)})
                return summary
            except Exception as exc:
                err_msg = f"Error listing artifacts for dataset {dataset_id}: {exc}"
                summary.failed_operations += 1
                summary.errors.append(err_msg)
                logger.warning(err_msg, extra={"user_id": str(user_id), "dataset_id": str(dataset_id)})
                return summary

            artifact_budget = (
                max_artifacts if max_artifacts is not None else self._config.max_artifacts_per_cycle
            )
            now_utc = datetime.now(timezone.utc)

            for meta in artifacts[:artifact_budget]:
                if self._stop_event is not None and self._stop_event.is_set():
                    break

                summary.artifacts_inspected += 1

                # Optional grace-period pre-filter (supplemental only; never replaces locks)
                if self._config.min_artifact_age_seconds > 0 and meta.created_at:
                    try:
                        created_dt = datetime.fromisoformat(meta.created_at)
                        if created_dt.tzinfo is None:
                            created_dt = created_dt.replace(tzinfo=timezone.utc)
                        artifact_age = max(0.0, (now_utc - created_dt).total_seconds())
                        if artifact_age < self._config.min_artifact_age_seconds:
                            summary.in_flight_artifacts_skipped += 1
                            summary.valid_artifacts_preserved += 1
                            continue
                    except ValueError:
                        pass

                await self._reconcile_single_artifact_with_retry(
                    factory=factory,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    meta=meta,
                    summary=summary,
                )

            # If all artifacts were cleaned and the Dataset record itself does not exist in DB,
            # remove the empty `<user_id>/<dataset_id>` directory safely.
            await self._cleanup_empty_untracked_dataset_dir(
                factory=factory,
                user_id=user_id,
                dataset_id=dataset_id,
            )

            return summary

    async def _reconcile_single_artifact_with_retry(
        self,
        *,
        factory: async_sessionmaker[AsyncSession],
        user_id: uuid.UUID,
        dataset_id: uuid.UUID,
        meta: ModelArtifactMetadata,
        summary: DatasetReconciliationSummary,
    ) -> None:
        """Reconcile a single candidate artifact with bounded retries on transient failures."""
        max_attempts = self._config.max_retries
        for attempt in range(1, max_attempts + 1):
            try:
                await self._reconcile_single_artifact_once(
                    factory=factory,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    meta=meta,
                    summary=summary,
                )
                return
            except StorageSecurityError as exc:
                # Security errors (symlink/reparse/traversal) must fail closed immediately without retry
                err_msg = (
                    f"StorageSecurityError reconciling artifact {meta.model_id} "
                    f"(dataset {dataset_id}): {exc}"
                )
                summary.failed_operations += 1
                summary.errors.append(err_msg)
                logger.error(
                    err_msg,
                    extra={
                        "user_id": str(user_id),
                        "dataset_id": str(dataset_id),
                        "model_id": str(meta.model_id),
                    },
                )
                return
            except Exception as exc:
                if attempt < max_attempts:
                    summary.retry_attempts += 1
                    backoff = self._config.compute_backoff_seconds(attempt)
                    logger.warning(
                        "Transient failure reconciling artifact; scheduling bounded retry",
                        extra={
                            "user_id": str(user_id),
                            "dataset_id": str(dataset_id),
                            "model_id": str(meta.model_id),
                            "attempt": attempt,
                            "max_attempts": max_attempts,
                            "backoff_seconds": backoff,
                            "error": str(exc),
                        },
                    )
                    if backoff > 0:
                        await asyncio.sleep(min(backoff, 2.0))
                else:
                    err_msg = (
                        f"Exhausted {max_attempts} attempts reconciling artifact {meta.model_id} "
                        f"(dataset {dataset_id}): {type(exc).__name__}: {exc}"
                    )
                    summary.failed_operations += 1
                    summary.errors.append(err_msg)
                    logger.error(
                        err_msg,
                        extra={
                            "user_id": str(user_id),
                            "dataset_id": str(dataset_id),
                            "model_id": str(meta.model_id),
                        },
                    )

    async def _reconcile_single_artifact_once(
        self,
        *,
        factory: async_sessionmaker[AsyncSession],
        user_id: uuid.UUID,
        dataset_id: uuid.UUID,
        meta: ModelArtifactMetadata,
        summary: DatasetReconciliationSummary,
    ) -> None:
        """Execute one locked revalidation and conditional cleanup pass for `meta`."""
        meta_model_uuid = uuid.UUID(str(meta.model_id))
        ds_ident = LockHelper.make_dataset_identity(dataset_id)
        mid_ident = LockHelper.make_model_id_identity(meta_model_uuid)

        async with factory() as db:
            is_pg = _is_postgresql_session(db)
            if is_pg:
                # 1. Acquire Level 2 Shared Dataset Lock (non-blocking)
                ds_lock = await LockHelper.try_acquire_xact_lock(
                    db, ds_ident, mode=LockMode.SHARED
                )
                if not ds_lock.acquired:
                    # Dataset is currently locked exclusively (e.g. concurrent dataset deletion)
                    summary.in_flight_artifacts_skipped += 1
                    summary.valid_artifacts_preserved += 1
                    await db.rollback()
                    return

                # 2. Acquire Level 4 Exclusive Model ID Lock (non-blocking)
                mid_lock = await LockHelper.try_acquire_xact_lock(
                    db, mid_ident, mode=LockMode.EXCLUSIVE
                )
                if not mid_lock.acquired:
                    # Model ID is locked by an in-flight registration or deletion!
                    summary.in_flight_artifacts_skipped += 1
                    summary.valid_artifacts_preserved += 1
                    await db.rollback()
                    return

            # 3. Revalidate PostgreSQL MLModel record under the held Level 2 + Level 4 locks
            stmt = select(MLModel).where(MLModel.id == meta_model_uuid)
            res = await db.execute(stmt)
            existing_model = res.scalar_one_or_none()

            if existing_model is not None:
                # Valid registered model record exists in PostgreSQL — preserve artifact!
                summary.valid_artifacts_preserved += 1
                await db.commit()
                return

            # 4. Genuine orphan candidate discovered!
            summary.orphans_discovered += 1
            deleted = await self._registry.cleanup_orphan_artifact(
                db,
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=meta_model_uuid,
                expected_checksum=meta.sha256_checksum,
            )
            await db.commit()

            if deleted:
                summary.artifacts_deleted += 1
            else:
                # Distinguish between already-missing artifact vs replaced generation (G2)
                still_exists = await asyncio.to_thread(
                    self._storage_engine.artifact_exists,
                    user_id=user_id,
                    dataset_id=dataset_id,
                    model_id=meta_model_uuid,
                )
                if still_exists:
                    # Replaced by a newer generation whose checksum differed -> preserved!
                    summary.valid_artifacts_preserved += 1
                else:
                    summary.missing_artifacts += 1

    async def _cleanup_empty_untracked_dataset_dir(
        self,
        *,
        factory: async_sessionmaker[AsyncSession],
        user_id: uuid.UUID,
        dataset_id: uuid.UUID,
    ) -> None:
        """Remove an empty `<user_id>/<dataset_id>` directory under 2001(EX, try) if untracked."""
        ds_ident = LockHelper.make_dataset_identity(dataset_id)
        try:
            async with factory() as db:
                is_pg = _is_postgresql_session(db)
                if is_pg:
                    ds_lock = await LockHelper.try_acquire_xact_lock(
                        db, ds_ident, mode=LockMode.EXCLUSIVE
                    )
                    if not ds_lock.acquired:
                        await db.rollback()
                        return

                ds_stmt = select(Dataset.id).where(Dataset.id == dataset_id)
                if (await db.execute(ds_stmt)).scalar_one_or_none() is not None:
                    await db.rollback()
                    return
                ml_stmt = select(MLModel.id).where(MLModel.dataset_id == dataset_id).limit(1)
                if (await db.execute(ml_stmt)).scalar_one_or_none() is not None:
                    await db.rollback()
                    return
                ts_stmt = select(DatasetStorageTombstone.dataset_id).where(
                    DatasetStorageTombstone.dataset_id == dataset_id
                )
                if (await db.execute(ts_stmt)).scalar_one_or_none() is not None:
                    await db.rollback()
                    return

                remaining = await asyncio.to_thread(
                    self._storage_engine.list_dataset_artifacts,
                    user_id=user_id,
                    dataset_id=dataset_id,
                )
                if not remaining:
                    await asyncio.to_thread(
                        self._storage_engine.delete_dataset_models_directory,
                        user_id=user_id,
                        dataset_id=dataset_id,
                        only_if_empty=True,
                    )
                await db.commit()
        except Exception:
            # Best-effort directory tidy only
            pass

    # ------------------------------------------------------------------------
    # Dataset Storage Tombstone Reconciliation
    # ------------------------------------------------------------------------

    async def process_tombstone(
        self,
        dataset_id: uuid.UUID,
        *,
        ignore_backoff: bool = False,
    ) -> TombstoneCleanupResult:
        """Process a single `DatasetStorageTombstone` under multi-process and dataset locks.

        Updates each boolean completion flag (`models_cleared`, `dataset_files_cleared`,
        `vectors_cleared`, `cache_cleared`) ONLY after the corresponding cleanup operation
        genuinely succeeds. If any step fails, preserves completed flags, increments
        `retry_count`, records `last_error`, and updates `updated_at`.
        """
        result = TombstoneCleanupResult(dataset_id=dataset_id, user_id=None)
        factory = self._resolve_session_factory()
        if factory is None:
            result.claimed = False
            result.last_error = "Database session factory is not configured."
            return result

        async with self._claim_dataset(dataset_id, factory=factory) as claimed:
            if not claimed:
                result.claimed = False
                return result

            ds_ident = LockHelper.make_dataset_identity(dataset_id)

            async with factory() as db:
                is_pg = _is_postgresql_session(db)
                if is_pg:
                    ds_lock = await LockHelper.try_acquire_xact_lock(
                        db, ds_ident, mode=LockMode.EXCLUSIVE
                    )
                    if not ds_lock.acquired:
                        result.claimed = False
                        await db.rollback()
                        return result

                stmt = select(DatasetStorageTombstone).where(
                    DatasetStorageTombstone.dataset_id == dataset_id
                )
                if is_pg:
                    stmt = stmt.with_for_update(skip_locked=True)

                res = await db.execute(stmt)
                tombstone = res.scalar_one_or_none()
                if tombstone is None:
                    result.completed = True
                    await db.commit()
                    return result

                result.user_id = tombstone.user_id
                result.models_cleared = bool(tombstone.models_cleared)
                result.dataset_files_cleared = bool(tombstone.dataset_files_cleared)
                result.vectors_cleared = bool(tombstone.vectors_cleared)
                result.cache_cleared = bool(tombstone.cache_cleared)
                result.retry_count = int(tombstone.retry_count or 0)
                result.last_error = tombstone.last_error

                # Check if already completely cleared
                if (
                    tombstone.models_cleared
                    and tombstone.dataset_files_cleared
                    and tombstone.vectors_cleared
                    and tombstone.cache_cleared
                ):
                    result.completed = True
                    await db.commit()
                    return result

                # Check retry cap unless explicitly bypassed
                if not ignore_backoff and int(tombstone.retry_count or 0) >= self._config.max_retries:
                    result.claimed = False
                    await db.commit()
                    return result

                # Safety revalidation: ensure the parent Dataset row is genuinely deleted
                live_ds_stmt = select(Dataset.id).where(Dataset.id == dataset_id)
                live_ds = (await db.execute(live_ds_stmt)).scalar_one_or_none()
                if live_ds is not None:
                    err_msg = f"Refusing tombstone cleanup: Dataset {dataset_id} still exists in PostgreSQL."
                    tombstone.retry_count = int(tombstone.retry_count or 0) + 1
                    tombstone.last_error = err_msg
                    tombstone.updated_at = datetime.now(timezone.utc)
                    await db.commit()
                    result.retry_count = tombstone.retry_count
                    result.last_error = err_msg
                    return result

                step_errors: List[str] = []

                # Step 1: Clear ML model artifacts directory (<user_id>/<dataset_id>)
                if not tombstone.models_cleared:
                    if tombstone.user_id is None:
                        tombstone.models_cleared = True
                    else:
                        try:
                            existing_artifacts = await asyncio.to_thread(
                                self._storage_engine.list_dataset_artifacts,
                                user_id=tombstone.user_id,
                                dataset_id=tombstone.dataset_id,
                            )
                            artifact_count = len(existing_artifacts)
                            await asyncio.to_thread(
                                self._storage_engine.delete_dataset_models_directory,
                                user_id=tombstone.user_id,
                                dataset_id=tombstone.dataset_id,
                                expected_relative_path=tombstone.model_storage_path,
                            )
                            tombstone.models_cleared = True
                            result.artifacts_deleted += artifact_count
                        except Exception as exc:
                            step_errors.append(f"models_cleanup_error ({type(exc).__name__}): {exc}")
                            logger.warning(
                                "Tombstone model artifact directory cleanup failed",
                                extra={
                                    "dataset_id": str(dataset_id),
                                    "user_id": str(tombstone.user_id),
                                    "error": str(exc),
                                },
                            )

                # Step 2: Clear dataset Parquet files directory
                if not tombstone.dataset_files_cleared:
                    try:
                        dm_instance = self._dataset_manager or _get_default_dataset_manager()
                        files_ok = await asyncio.to_thread(
                            dm_instance.cleanup_dataset_files,
                            dataset_id=tombstone.dataset_id,
                            user_id=tombstone.user_id,
                            expected_relative_path=tombstone.dataset_storage_path,
                        )
                        if files_ok:
                            tombstone.dataset_files_cleared = True
                        else:
                            step_errors.append(
                                "dataset_files_cleanup_error: cleanup_dataset_files returned False"
                            )
                    except Exception as exc:
                        step_errors.append(f"dataset_files_cleanup_error ({type(exc).__name__}): {exc}")
                        logger.warning(
                            "Tombstone dataset files cleanup failed",
                            extra={
                                "dataset_id": str(dataset_id),
                                "user_id": str(tombstone.user_id),
                                "error": str(exc),
                            },
                        )

                # Step 3: Clear ChromaDB vectors for dataset
                if not tombstone.vectors_cleared:
                    try:
                        vector_store = self._vector_store_getter()
                        vec_ok = await asyncio.to_thread(
                            vector_store.delete_dataset,
                            str(tombstone.dataset_id),
                            user_id=str(tombstone.user_id) if tombstone.user_id is not None else None,
                        )
                        if vec_ok:
                            tombstone.vectors_cleared = True
                        else:
                            step_errors.append("vectors_cleanup_error: delete_dataset returned False")
                    except Exception as exc:
                        step_errors.append(f"vectors_cleanup_error ({type(exc).__name__}): {exc}")
                        logger.warning(
                            "Tombstone vector store cleanup failed",
                            extra={
                                "dataset_id": str(dataset_id),
                                "user_id": str(tombstone.user_id),
                                "error": str(exc),
                            },
                        )

                # Step 4: Invalidate dataset context cache
                if not tombstone.cache_cleared:
                    try:
                        self._context_cache_invalidator(
                            dataset_id=str(tombstone.dataset_id),
                            user_id=str(tombstone.user_id) if tombstone.user_id is not None else None,
                        )
                        tombstone.cache_cleared = True
                    except Exception as exc:
                        step_errors.append(f"cache_cleanup_error ({type(exc).__name__}): {exc}")
                        logger.warning(
                            "Tombstone context cache invalidation failed",
                            extra={
                                "dataset_id": str(dataset_id),
                                "user_id": str(tombstone.user_id),
                                "error": str(exc),
                            },
                        )

                # Persist final or partial tombstone progress
                tombstone.updated_at = datetime.now(timezone.utc)
                all_cleared = bool(
                    tombstone.models_cleared
                    and tombstone.dataset_files_cleared
                    and tombstone.vectors_cleared
                    and tombstone.cache_cleared
                )
                if all_cleared and not step_errors:
                    tombstone.last_error = None
                    result.completed = True
                else:
                    tombstone.retry_count = int(tombstone.retry_count or 0) + 1
                    tombstone.last_error = "; ".join(step_errors)[:2000] if step_errors else tombstone.last_error
                    result.completed = False

                result.models_cleared = bool(tombstone.models_cleared)
                result.dataset_files_cleared = bool(tombstone.dataset_files_cleared)
                result.vectors_cleared = bool(tombstone.vectors_cleared)
                result.cache_cleared = bool(tombstone.cache_cleared)
                result.retry_count = int(tombstone.retry_count or 0)
                result.last_error = tombstone.last_error

                await db.commit()
                return result

    # ------------------------------------------------------------------------
    # Full Cycle Execution
    # ------------------------------------------------------------------------

    async def run_cycle(
        self,
        *,
        ignore_backoff: bool = False,
    ) -> ReconcilerCycleMetrics:
        """Execute one bounded reconciliation cycle across tombstones and active datasets."""
        started_at = datetime.now(timezone.utc)
        start_perf = time.perf_counter()
        metrics = ReconcilerCycleMetrics(
            cycle_id=str(uuid.uuid4()),
            started_at=started_at,
        )

        factory = self._resolve_session_factory()
        if factory is None:
            metrics.completed_at = datetime.now(timezone.utc)
            metrics.duration_seconds = round(time.perf_counter() - start_perf, 6)
            return metrics

        async with self._cycle_execution_lock:
            try:
                # Phase 1: Discover and process pending dataset deletion tombstones
                tombstone_ids = await self._discover_pending_tombstones(
                    factory,
                    self._config.max_datasets_per_cycle,
                    ignore_backoff=ignore_backoff,
                )
                for ts_dataset_id in tombstone_ids:
                    if self._stop_event is not None and self._stop_event.is_set():
                        break

                    ts_res = await self.process_tombstone(
                        ts_dataset_id,
                        ignore_backoff=ignore_backoff,
                    )
                    if not ts_res.claimed:
                        metrics.datasets_skipped_claimed += 1
                        continue

                    metrics.tombstones_inspected += 1
                    metrics.artifacts_deleted += ts_res.artifacts_deleted
                    if ts_res.completed:
                        metrics.tombstones_completed += 1
                    else:
                        metrics.failed_operations += 1
                        if ts_res.last_error:
                            metrics.errors.append(
                                f"Tombstone {ts_dataset_id}: {ts_res.last_error}"
                            )

                # Phase 2: Discover and reconcile active datasets & on-disk directories
                remaining_datasets = max(
                    0, self._config.max_datasets_per_cycle - metrics.tombstones_inspected
                )
                remaining_artifacts = self._config.max_artifacts_per_cycle

                if remaining_datasets > 0 and remaining_artifacts > 0:
                    active_pairs = await self._discover_active_datasets(
                        factory,
                        remaining_datasets,
                    )
                    for user_id, dataset_id in active_pairs:
                        if self._stop_event is not None and self._stop_event.is_set():
                            break
                        if remaining_artifacts <= 0:
                            break

                        ds_summary = await self.reconcile_dataset(
                            user_id=user_id,
                            dataset_id=dataset_id,
                            max_artifacts=remaining_artifacts,
                        )
                        if not ds_summary.claimed:
                            metrics.datasets_skipped_claimed += 1
                            continue

                        metrics.datasets_inspected += 1
                        metrics.artifacts_inspected += ds_summary.artifacts_inspected
                        metrics.orphans_discovered += ds_summary.orphans_discovered
                        metrics.artifacts_deleted += ds_summary.artifacts_deleted
                        metrics.valid_artifacts_preserved += ds_summary.valid_artifacts_preserved
                        metrics.in_flight_artifacts_skipped += ds_summary.in_flight_artifacts_skipped
                        metrics.missing_artifacts += ds_summary.missing_artifacts
                        metrics.failed_operations += ds_summary.failed_operations
                        metrics.retry_attempts += ds_summary.retry_attempts
                        metrics.errors.extend(ds_summary.errors)

                        remaining_artifacts = max(
                            0, remaining_artifacts - ds_summary.artifacts_inspected
                        )

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                metrics.failed_operations += 1
                metrics.errors.append(err_msg)
                self._last_error = err_msg
                logger.error(
                    "Error during ModelReconcilerWorker.run_cycle",
                    extra={"cycle_id": metrics.cycle_id, "error": err_msg},
                    exc_info=True,
                )

            metrics.completed_at = datetime.now(timezone.utc)
            metrics.duration_seconds = round(time.perf_counter() - start_perf, 6)

            # Update cumulative worker metrics
            self._total_cycles_run += 1
            self._total_datasets_inspected += metrics.datasets_inspected
            self._total_tombstones_inspected += metrics.tombstones_inspected
            self._total_tombstones_completed += metrics.tombstones_completed
            self._total_artifacts_deleted += metrics.artifacts_deleted
            self._total_valid_artifacts_preserved += metrics.valid_artifacts_preserved
            self._total_failed_operations += metrics.failed_operations
            self._last_cycle_metrics = metrics
            if metrics.errors:
                self._last_error = metrics.errors[-1]

            logger.info(
                "ModelReconcilerWorker cycle completed",
                extra={
                    "cycle_id": metrics.cycle_id,
                    "duration_seconds": metrics.duration_seconds,
                    "datasets_inspected": metrics.datasets_inspected,
                    "tombstones_inspected": metrics.tombstones_inspected,
                    "tombstones_completed": metrics.tombstones_completed,
                    "datasets_skipped_claimed": metrics.datasets_skipped_claimed,
                    "artifacts_inspected": metrics.artifacts_inspected,
                    "orphans_discovered": metrics.orphans_discovered,
                    "artifacts_deleted": metrics.artifacts_deleted,
                    "valid_artifacts_preserved": metrics.valid_artifacts_preserved,
                    "in_flight_artifacts_skipped": metrics.in_flight_artifacts_skipped,
                    "missing_artifacts": metrics.missing_artifacts,
                    "failed_operations": metrics.failed_operations,
                    "retry_attempts": metrics.retry_attempts,
                },
            )
            return metrics


# Module-level singleton instance
model_reconciler_worker = ModelReconcilerWorker()

