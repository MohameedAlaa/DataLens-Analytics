"""PostgreSQL Advisory Lock Helper for DataLens Analytics (Phase 08, Mission 02, Step 3.1).

Provides deterministic lock identity generation, unified per-connection global lock-ordering
enforcement across transaction-level and session-level scopes, caller-owned transaction-level
advisory locking (with SAVEPOINT and direct AsyncConnection lifecycle safety), and isolated
NullPool session-level advisory locking (supporting connection borrowing and re-entrant
acquisition tracking) with guaranteed cleanup under exceptions, cancellation, and disconnects.

Approved Global Lock Hierarchy:
    Level 1: Idempotency (1001)   -> hashtext(uid:did:key)
    Level 2: Dataset (2001)       -> hashtext(dataset_id)
    Level 3: Model Slot (3001)    -> hashtext(uid:did:tgt:algo)
    Level 4: Model ID (3002)      -> hashtext(model_id)
    Orthogonal: Reconciler (5001) -> hashtext('reconcile:' || dataset_id) [Session-level only]

Hash Collision Semantics:
    PostgreSQL's two-integer advisory lock functions accept `(classid int4, objid int4)`.
    `classid` is the explicit namespace integer (1001, 2001, 3001, 3002, 5001), which
    eliminates cross-domain collisions. Within a namespace, `hashtext(text)` maps the
    canonical key string into a 32-bit signed integer (`2^32 = 4,294,967,296` buckets).
    Under the Birthday Paradox, collision probability across `N` active keys in the same
    namespace is approximately `1 - exp(-N(N - 1) / (2 * 2^32))`. Because advisory locks
    control execution serialization rather than data addressing, a hash collision only
    causes conservative false-positive serialization between two operations in the same
    namespace and never compromises data integrity, ownership, or SQL query correctness.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import Enum, IntEnum
import logging
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple, Union
import uuid

from sqlalchemy import event, pool, text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    create_async_engine,
)

from db.config import DatabaseSettings, db_settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Approved Lock Namespaces & Constants
# ---------------------------------------------------------------------------


class LockNamespace(IntEnum):
    """Approved PostgreSQL advisory lock namespaces (`classid` int4)."""

    IDEMPOTENCY = 1001
    DATASET = 2001
    MODEL_SLOT = 3001
    MODEL_ID = 3002
    RECONCILER_CLAIM = 5001


LOCK_NS_IDEMPOTENCY: int = int(LockNamespace.IDEMPOTENCY)
LOCK_NS_DATASET: int = int(LockNamespace.DATASET)
LOCK_NS_MODEL_SLOT: int = int(LockNamespace.MODEL_SLOT)
LOCK_NS_MODEL_ID: int = int(LockNamespace.MODEL_ID)
LOCK_NS_RECONCILER: int = int(LockNamespace.RECONCILER_CLAIM)

_NAMESPACE_LEVELS = {
    LockNamespace.IDEMPOTENCY: 1,
    LockNamespace.DATASET: 2,
    LockNamespace.MODEL_SLOT: 3,
    LockNamespace.MODEL_ID: 4,
    LockNamespace.RECONCILER_CLAIM: None,  # Orthogonal session-only domain
}


class LockMode(str, Enum):
    """Advisory lock concurrency mode."""

    SHARED = "shared"
    EXCLUSIVE = "exclusive"


class LockScope(str, Enum):
    """Advisory lock lifetime scope."""

    TRANSACTION = "transaction"
    SESSION = "session"


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class LockError(Exception):
    """Base exception for all LockHelper errors."""


class InvalidLockIdentityError(LockError, ValueError):
    """Raised when a lock namespace, identifier, or key string is invalid."""


class LockOrderViolationError(LockError):
    """Raised when an operation attempts to acquire a lower-level lock while holding a higher-level lock."""


class LockConfigurationError(LockError):
    """Raised when database session, connection, or lock scope configuration is invalid."""


class LockAcquisitionError(LockError):
    """Raised when an advisory lock query fails due to database connectivity or execution error."""


# ---------------------------------------------------------------------------
# Validation Helpers
# ---------------------------------------------------------------------------


def _validate_canonical_uuid(value: Union[str, uuid.UUID], field_name: str) -> str:
    """Validate and normalize a UUID identifier to a canonical lowercase 36-char string."""
    if value is None or isinstance(value, bool):
        raise InvalidLockIdentityError(f"Invalid {field_name}: must be a UUID string or UUID object.")

    if isinstance(value, uuid.UUID):
        return str(value).lower()

    if not isinstance(value, str):
        raise InvalidLockIdentityError(
            f"Invalid {field_name}: expected str or UUID, got {type(value).__name__}."
        )

    cleaned = value.strip()
    if (
        not cleaned
        or "\x00" in cleaned
        or any(ord(ch) < 32 or ch.isspace() for ch in cleaned)
    ):
        raise InvalidLockIdentityError(f"Invalid {field_name}: contains forbidden characters.")

    try:
        parsed = uuid.UUID(cleaned)
    except ValueError as exc:
        raise InvalidLockIdentityError(f"Invalid {field_name}: '{value}' is not a valid UUID.") from exc

    canonical = str(parsed).lower()
    if cleaned.lower() != canonical:
        raise InvalidLockIdentityError(
            f"Invalid {field_name}: must be in canonical 36-character UUID format."
        )
    return canonical


def _validate_non_empty_token(value: str, field_name: str) -> str:
    """Validate a non-empty string token (e.g. target_column, algorithm_name, idempotency_key)."""
    if value is None or not isinstance(value, str) or isinstance(value, bool):
        raise InvalidLockIdentityError(f"Invalid {field_name}: must be a non-empty string.")
    cleaned = value.strip()
    if not cleaned:
        raise InvalidLockIdentityError(f"Invalid {field_name}: must not be empty or whitespace.")
    if "\x00" in cleaned or any(ord(ch) < 32 for ch in cleaned):
        raise InvalidLockIdentityError(
            f"Invalid {field_name}: control characters and null bytes are forbidden."
        )
    return cleaned


def _validate_namespace(namespace: Union[int, LockNamespace]) -> LockNamespace:
    """Validate that the namespace is an approved LockNamespace member."""
    if isinstance(namespace, bool) or not isinstance(namespace, int):
        raise InvalidLockIdentityError(f"Invalid lock namespace: {namespace!r}.")
    try:
        return LockNamespace(int(namespace))
    except ValueError as exc:
        raise InvalidLockIdentityError(
            f"Unsupported lock namespace {namespace}. Must be one of {[int(m) for m in LockNamespace]}."
        ) from exc


def _validate_mode(mode: Union[str, LockMode]) -> LockMode:
    """Validate that the lock mode is SHARED or EXCLUSIVE."""
    if isinstance(mode, LockMode):
        return mode
    if isinstance(mode, str):
        try:
            return LockMode(mode.lower().strip())
        except ValueError as exc:
            raise InvalidLockIdentityError(f"Unsupported lock mode: {mode!r}.") from exc
    raise InvalidLockIdentityError(f"Unsupported lock mode: {mode!r}.")


def _validate_key_for_namespace(ns: LockNamespace, key_str: str) -> str:
    """Validate that key_str matches the structural format required by its namespace."""
    cleaned = _validate_non_empty_token(key_str, "key_str")

    if ns == LockNamespace.DATASET:
        return _validate_canonical_uuid(cleaned, "dataset_id")

    if ns == LockNamespace.MODEL_ID:
        return _validate_canonical_uuid(cleaned, "model_id")

    if ns == LockNamespace.RECONCILER_CLAIM:
        if not cleaned.startswith("reconcile:"):
            raise InvalidLockIdentityError(
                "Reconciler claim lock key must have prefix 'reconcile:<dataset_id>'."
            )
        ds_part = cleaned[len("reconcile:"):]
        clean_ds = _validate_canonical_uuid(ds_part, "dataset_id")
        return f"reconcile:{clean_ds}"

    if ns == LockNamespace.IDEMPOTENCY:
        parts = cleaned.split(":", 2)
        if len(parts) != 3:
            raise InvalidLockIdentityError(
                "Idempotency lock key must match '<user_id>:<dataset_id>:<idempotency_key>'."
            )
        u_part = _validate_canonical_uuid(parts[0], "user_id")
        d_part = _validate_canonical_uuid(parts[1], "dataset_id")
        k_part = _validate_non_empty_token(parts[2], "idempotency_key")
        return f"{u_part}:{d_part}:{k_part}"

    if ns == LockNamespace.MODEL_SLOT:
        parts = cleaned.split(":", 3)
        if len(parts) != 4:
            raise InvalidLockIdentityError(
                "Model slot lock key must match '<user_id>:<dataset_id>:<target_column>:<algorithm_name>'."
            )
        u_part = _validate_canonical_uuid(parts[0], "user_id")
        d_part = _validate_canonical_uuid(parts[1], "dataset_id")
        t_part = _validate_non_empty_token(parts[2], "target_column")
        a_part = _validate_non_empty_token(parts[3], "algorithm_name")
        return f"{u_part}:{d_part}:{t_part}:{a_part}"

    raise InvalidLockIdentityError(f"Unhandled namespace: {ns!r}")


# ---------------------------------------------------------------------------
# Lock Identity & Result Data Structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LockIdentity:
    """Immutable, validated PostgreSQL two-integer advisory lock identity.

    Attributes:
        namespace: Approved LockNamespace (`classid` int4 in PostgreSQL).
        key_str: Canonical string hashed by PostgreSQL `hashtext(key_str)` into `objid` int4.
        level: Global hierarchy level (1..4) for ordered locks, or None for orthogonal session locks.
    """

    namespace: LockNamespace
    key_str: str
    level: Optional[int]

    def __post_init__(self) -> None:
        valid_ns = _validate_namespace(self.namespace)
        valid_key = _validate_key_for_namespace(valid_ns, self.key_str)
        expected_level = _NAMESPACE_LEVELS[valid_ns]
        object.__setattr__(self, "namespace", valid_ns)
        object.__setattr__(self, "key_str", valid_key)
        object.__setattr__(self, "level", expected_level)

    @property
    def namespace_id(self) -> int:
        """Return integer `classid` for PostgreSQL advisory lock calls."""
        return int(self.namespace)


@dataclass(frozen=True)
class LockAcquisitionResult:
    """Explicit ownership and status record for a transaction-level lock acquisition.

    Evaluates to `True` in boolean contexts when `acquired` is True, and `False` otherwise.
    """

    identity: LockIdentity
    mode: LockMode
    scope: LockScope
    acquired: bool
    blocking: bool
    session_owner: str = "caller"
    release_policy: str = "automatic_on_transaction_end"

    def __bool__(self) -> bool:
        return self.acquired


@dataclass(frozen=True)
class HeldLockEntry:
    """Immutable record of a single active advisory lock acquisition on a physical connection."""

    entry_id: str
    scope: LockScope
    namespace: LockNamespace
    level: Optional[int]
    key_str: str
    mode: LockMode


# ---------------------------------------------------------------------------
# Unified Per-Connection Hierarchy Tracker
# ---------------------------------------------------------------------------

_LOCK_TRACKER_INFO_KEY = "_datalens_lock_tracker"
_HELD_XACT_LOCKS_INFO_KEY = "_datalens_held_xact_locks"
_SESSION_LISTENER_ATTACHED_INFO_KEY = "_datalens_session_tx_listener_attached"
_CONN_LISTENER_ATTACHED_INFO_KEY = "_datalens_conn_tx_listener_attached"


@dataclass
class _ConnectionLockTracker:
    """Connection-scoped tracker for both Transaction-level and Session-level advisory locks.

    Maintains individual acquisition entries (`HeldLockEntry`) and synchronizes access across
    coroutines sharing the same physical connection. Never shared across independent connections.
    """

    entries: List[HeldLockEntry] = field(default_factory=list)
    mutex: asyncio.Lock = field(default_factory=asyncio.Lock)
    legacy_xact_mirror: Optional[ set[Tuple[int, str]] ] = None

    def _sync_legacy_mirror(self) -> None:
        if self.legacy_xact_mirror is not None:
            self.legacy_xact_mirror.clear()
            for item in self.entries:
                if item.scope == LockScope.TRANSACTION and item.level is not None:
                    self.legacy_xact_mirror.add((item.level, item.key_str))

    def validate_hierarchy(self, identity: LockIdentity, scope: LockScope) -> None:
        """Validate `identity` against all locks currently held on this physical connection."""
        if scope == LockScope.TRANSACTION and (
            identity.namespace == LockNamespace.RECONCILER_CLAIM or identity.level is None
        ):
            raise LockConfigurationError(
                "Reconciler Claim lock (namespace 5001) is a session-only lock domain and "
                "must not be acquired as a transaction-level lock."
            )

        # Orthogonal session-level locks (5001) do not participate in Level 1..4 ordering
        if identity.level is None:
            return

        held_ordered = [e for e in self.entries if e.level is not None]
        if not held_ordered:
            return

        # Re-entrant acquisition of an already-held (level, key_str) on the same connection is allowed
        if any(e.level == identity.level and e.key_str == identity.key_str for e in held_ordered):
            return

        max_held_level = max(e.level for e in held_ordered if e.level is not None)
        if identity.level < max_held_level:
            raise LockOrderViolationError(
                f"Lock order inversion detected: cannot acquire {scope.value} lock at "
                f"Level {identity.level} ({identity.namespace.name}) while already holding "
                f"Level {max_held_level} on the same connection. "
                f"Required order: Level 1 -> Level 2 -> Level 3 -> Level 4."
            )

    def record_acquired(
        self,
        *,
        entry_id: str,
        scope: LockScope,
        identity: LockIdentity,
        mode: LockMode,
    ) -> HeldLockEntry:
        entry = HeldLockEntry(
            entry_id=entry_id,
            scope=scope,
            namespace=identity.namespace,
            level=identity.level,
            key_str=identity.key_str,
            mode=mode,
        )
        self.entries.append(entry)
        self._sync_legacy_mirror()
        return entry

    def remove_entry(self, entry_id: str) -> bool:
        """Remove a single acquisition entry by its unique `entry_id`."""
        for idx, item in enumerate(self.entries):
            if item.entry_id == entry_id:
                del self.entries[idx]
                self._sync_legacy_mirror()
                return True
        return False

    def clear_transaction_locks(self) -> None:
        """Remove all Transaction-level lock entries while preserving Session-level entries."""
        self.entries = [e for e in self.entries if e.scope != LockScope.TRANSACTION]
        self._sync_legacy_mirror()

    def clear_all(self) -> None:
        """Remove all tracked lock entries (e.g. on physical connection close or invalidation)."""
        self.entries.clear()
        self._sync_legacy_mirror()


# ---------------------------------------------------------------------------
# Session-Level Lock Handle
# ---------------------------------------------------------------------------


class SessionLockHandle:
    """Explicit handle representing a session-level PostgreSQL advisory lock acquisition.

    Tracks explicit connection ownership (`owns_connection=True` when created by `LockHelper`,
    `owns_connection=False` when borrowing an existing connection or parent handle).
    Never returns a connection with a held session lock to any shared pool.
    """

    def __init__(
        self,
        *,
        identity: LockIdentity,
        mode: LockMode,
        blocking: bool,
        connection: Optional[AsyncConnection],
        owns_connection: bool = True,
        owns_engine: bool = False,
        engine: Optional[AsyncEngine] = None,
        tracker: Optional[_ConnectionLockTracker] = None,
        handle_id: Optional[str] = None,
    ) -> None:
        self._handle_id: str = handle_id or str(uuid.uuid4())
        self._identity = identity
        self._mode = mode
        self._blocking = blocking
        self._connection: Optional[AsyncConnection] = connection
        self._owns_connection: bool = bool(owns_connection)
        self._owns_engine: bool = bool(owns_engine)
        self._engine = engine
        self._tracker: Optional[_ConnectionLockTracker] = tracker
        self._acquired: bool = False
        self._is_held: bool = False
        self._closed: bool = False

    @property
    def handle_id(self) -> str:
        """Unique identifier for this specific session lock acquisition."""
        return self._handle_id

    @property
    def identity(self) -> LockIdentity:
        return self._identity

    @property
    def mode(self) -> LockMode:
        return self._mode

    @property
    def scope(self) -> LockScope:
        return LockScope.SESSION

    @property
    def blocking(self) -> bool:
        return self._blocking

    @property
    def acquired(self) -> bool:
        """True if the lock was initially acquired during context entry."""
        return self._acquired

    @property
    def is_held(self) -> bool:
        """True if the session lock is currently held on the underlying physical connection."""
        return self._is_held and not self._closed and self._connection is not None

    @property
    def connection(self) -> Optional[AsyncConnection]:
        """Dedicated physical connection holding the session lock (None after handle release/close)."""
        return self._connection

    @property
    def owns_connection(self) -> bool:
        """True if LockHelper created and owns the underlying connection lifecycle."""
        return self._owns_connection

    @property
    def connection_owner(self) -> str:
        return (
            "lock_helper_dedicated_nullpool"
            if self._owns_connection
            else "caller_borrowed_nullpool"
        )

    def _mark_acquired(self) -> None:
        self._acquired = True
        self._is_held = True

    def __bool__(self) -> bool:
        return self._acquired

    async def release(self) -> bool:
        """Explicitly unlock this session advisory lock and update per-connection tracking.

        Idempotent: safe to call multiple times.
        - If `acquired=False`, does not issue an unmatched `pg_advisory_unlock` call.
        - Removes only this handle's acquisition entry from the connection's hierarchy tracker,
          preserving other active locks (including re-entrant acquisitions) on the connection.
        - If `owns_connection=True`, closes the physical connection and disposes any ephemeral engine.
        - If `owns_connection=False`, preserves the borrowed connection unless the connection is
          unusable or unlock fails, in which case the connection is invalidated so PostgreSQL
          releases all session locks upon backend disconnect.
        """
        unlocked = False
        conn = self._connection
        unusable_connection = False

        if self._is_held and conn is not None:
            unlock_fn = (
                "pg_advisory_unlock"
                if self._mode == LockMode.EXCLUSIVE
                else "pg_advisory_unlock_shared"
            )
            sql = text(
                f"SELECT {unlock_fn}(CAST(:ns AS integer), hashtext(CAST(:key AS text)))"
            )
            try:
                res = await asyncio.shield(
                    conn.execute(
                        sql,
                        {"ns": self._identity.namespace_id, "key": self._identity.key_str},
                    )
                )
                val = res.scalar()
                unlocked = bool(val)
                if not unlocked:
                    unusable_connection = True
                    logger.warning(
                        "PostgreSQL %s returned False for namespace=%d; invalidating connection.",
                        unlock_fn,
                        self._identity.namespace_id,
                    )
                    try:
                        await asyncio.shield(conn.invalidate())
                    except BaseException:
                        pass
            except BaseException as exc:
                unusable_connection = True
                logger.warning(
                    "Session lock unlock failed due to connection error (%s); "
                    "invalidating connection so PostgreSQL backend releases lock on disconnect.",
                    type(exc).__name__,
                )
                try:
                    await asyncio.shield(conn.invalidate())
                except BaseException:
                    pass
            finally:
                self._is_held = False
                if self._tracker is not None:
                    if unusable_connection:
                        self._tracker.clear_all()
                    else:
                        self._tracker.remove_entry(self._handle_id)

        await self._close_resources(force_close_borrowed=unusable_connection)
        return unlocked

    async def _close_resources(self, *, force_close_borrowed: bool = False) -> None:
        """Detach handle connection reference and close owned resources (preserving borrowed ones)."""
        if self._closed:
            return
        self._closed = True
        self._is_held = False

        conn = self._connection
        self._connection = None

        if conn is not None and (self._owns_connection or force_close_borrowed):
            if self._tracker is not None:
                self._tracker.clear_all()
            try:
                await asyncio.shield(conn.close())
            except BaseException:
                pass

        eng = self._engine
        self._engine = None
        if self._owns_engine and eng is not None:
            try:
                await asyncio.shield(eng.dispose())
            except BaseException:
                pass


# ---------------------------------------------------------------------------
# SQL Statement Templates
# ---------------------------------------------------------------------------

_XACT_SQL_MAP = {
    (LockMode.EXCLUSIVE, True): text(
        "SELECT pg_advisory_xact_lock(CAST(:ns AS integer), hashtext(CAST(:key AS text)))"
    ),
    (LockMode.SHARED, True): text(
        "SELECT pg_advisory_xact_lock_shared(CAST(:ns AS integer), hashtext(CAST(:key AS text)))"
    ),
    (LockMode.EXCLUSIVE, False): text(
        "SELECT pg_try_advisory_xact_lock(CAST(:ns AS integer), hashtext(CAST(:key AS text)))"
    ),
    (LockMode.SHARED, False): text(
        "SELECT pg_try_advisory_xact_lock_shared(CAST(:ns AS integer), hashtext(CAST(:key AS text)))"
    ),
}

_SESSION_SQL_MAP = {
    (LockMode.EXCLUSIVE, True): text(
        "SELECT pg_advisory_lock(CAST(:ns AS integer), hashtext(CAST(:key AS text)))"
    ),
    (LockMode.SHARED, True): text(
        "SELECT pg_advisory_lock_shared(CAST(:ns AS integer), hashtext(CAST(:key AS text)))"
    ),
    (LockMode.EXCLUSIVE, False): text(
        "SELECT pg_try_advisory_lock(CAST(:ns AS integer), hashtext(CAST(:key AS text)))"
    ),
    (LockMode.SHARED, False): text(
        "SELECT pg_try_advisory_lock_shared(CAST(:ns AS integer), hashtext(CAST(:key AS text)))"
    ),
}


# ---------------------------------------------------------------------------
# LockHelper Implementation
# ---------------------------------------------------------------------------


class LockHelper:
    """Centralized PostgreSQL Advisory Lock manager for DataLens Analytics.

    Transaction-Level Locks (`acquire_xact_lock`, `try_acquire_xact_lock`):
        - Bound strictly to the caller's active `AsyncSession` or `AsyncConnection`.
        - Never commits, rolls back, or closes the caller's session or connection.
        - Enforces monotonic global lock acquisition order (Level 1 -> 2 -> 3 -> 4)
          across all locks held on the same physical connection.
        - Preserves outer transaction tracking across nested `SAVEPOINT` (`begin_nested()`)
          completions and rollbacks, clearing only when the root transaction ends.
        - Automatically released by PostgreSQL when the caller's root transaction ends.

    Session-Level Locks (`session_lock`, `try_session_lock`):
        - Bound to a dedicated physical connection via `NullPool` (or reuses an active
          `SessionLockHandle` / dedicated `NullPool` `AsyncConnection`).
        - Participates in the same unified per-connection hierarchy enforcement
          (Level 1 -> 2 -> 3 -> 4) as transaction-level locks.
        - Explicitly unlocked in a `finally` block, updating per-connection tracking and
          preserving borrowed connections while closing owned connections.
    """

    # -----------------------------------------------------------------------
    # 1. Deterministic Lock Identity Builders
    # -----------------------------------------------------------------------

    @staticmethod
    def build_identity(
        namespace: Union[int, LockNamespace],
        key_str: str,
    ) -> LockIdentity:
        """Validate and construct a LockIdentity from an approved namespace and key string."""
        valid_ns = _validate_namespace(namespace)
        return LockIdentity(
            namespace=valid_ns,
            key_str=key_str,
            level=_NAMESPACE_LEVELS[valid_ns],
        )

    @staticmethod
    def make_idempotency_identity(
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        idempotency_key: str,
    ) -> LockIdentity:
        """Build Level 1 Idempotency Lock identity (`1001`, `uid:did:key`)."""
        clean_uid = _validate_canonical_uuid(user_id, "user_id")
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_key = _validate_non_empty_token(idempotency_key, "idempotency_key")
        return LockIdentity(
            namespace=LockNamespace.IDEMPOTENCY,
            key_str=f"{clean_uid}:{clean_did}:{clean_key}",
            level=1,
        )

    @staticmethod
    def make_dataset_identity(
        dataset_id: Union[str, uuid.UUID],
    ) -> LockIdentity:
        """Build Level 2 Dataset Lock identity (`2001`, `dataset_id`)."""
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id")
        return LockIdentity(
            namespace=LockNamespace.DATASET,
            key_str=clean_did,
            level=2,
        )

    @staticmethod
    def make_model_slot_identity(
        user_id: Union[str, uuid.UUID],
        dataset_id: Union[str, uuid.UUID],
        target_column: str,
        algorithm_name: str,
    ) -> LockIdentity:
        """Build Level 3 Model Slot Lock identity (`3001`, `uid:did:tgt:algo`)."""
        clean_uid = _validate_canonical_uuid(user_id, "user_id")
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id")
        clean_tgt = _validate_non_empty_token(target_column, "target_column")
        clean_algo = _validate_non_empty_token(algorithm_name, "algorithm_name")
        return LockIdentity(
            namespace=LockNamespace.MODEL_SLOT,
            key_str=f"{clean_uid}:{clean_did}:{clean_tgt}:{clean_algo}",
            level=3,
        )

    @staticmethod
    def make_model_id_identity(
        model_id: Union[str, uuid.UUID],
    ) -> LockIdentity:
        """Build Level 4 Model ID Lock identity (`3002`, `model_id`)."""
        clean_mid = _validate_canonical_uuid(model_id, "model_id")
        return LockIdentity(
            namespace=LockNamespace.MODEL_ID,
            key_str=clean_mid,
            level=4,
        )

    @staticmethod
    def make_reconciler_claim_identity(
        dataset_id: Union[str, uuid.UUID],
    ) -> LockIdentity:
        """Build orthogonal Reconciler Claim Lock identity (`5001`, `reconcile:<dataset_id>`)."""
        clean_did = _validate_canonical_uuid(dataset_id, "dataset_id")
        return LockIdentity(
            namespace=LockNamespace.RECONCILER_CLAIM,
            key_str=f"reconcile:{clean_did}",
            level=None,
        )

    # -----------------------------------------------------------------------
    # 2. Unified Per-Connection Hierarchy Tracking & Lifecycle Listeners
    # -----------------------------------------------------------------------

    @staticmethod
    def _resolve_info_dict(target: Any) -> Dict[str, Any]:
        """Return or initialize a mutable `.info` dictionary on a session, connection, or mock."""
        if isinstance(target, SessionLockHandle):
            if target.connection is None:
                raise LockConfigurationError(
                    "Cannot access lock tracking on a closed SessionLockHandle."
                )
            target = target.connection

        if getattr(target, "closed", False) is True or getattr(target, "invalidated", False) is True:
            return {}

        try:
            info = getattr(target, "info", None)
            if isinstance(info, dict):
                return info
        except Exception:
            return {}

        sync_conn = getattr(target, "sync_connection", None)
        if sync_conn is not None:
            if (
                getattr(sync_conn, "closed", False) is True
                or getattr(sync_conn, "invalidated", False) is True
            ):
                return {}
            try:
                s_info = getattr(sync_conn, "info", None)
                if isinstance(s_info, dict):
                    return s_info
            except Exception:
                return {}

        sync_sess = getattr(target, "sync_session", None)
        if sync_sess is not None:
            try:
                s_info = getattr(sync_sess, "info", None)
                if isinstance(s_info, dict):
                    return s_info
            except Exception:
                return {}

        # Fallback for lightweight mock objects in unit tests without an initialized .info dict
        fallback_info: Dict[str, Any] = {}
        try:
            setattr(target, "info", fallback_info)
        except Exception:
            pass
        return fallback_info

    @classmethod
    def _get_or_create_tracker(cls, target: Any) -> _ConnectionLockTracker:
        """Retrieve or create the unified `_ConnectionLockTracker` for `target`.

        If `target` is an `AsyncSession` bound to a specific `AsyncConnection` / `Connection`,
        shares the same `_ConnectionLockTracker` instance between the session and its bound
        connection so mixed-scope locks on the same physical connection observe unified state.
        """
        if isinstance(target, SessionLockHandle):
            if target.connection is None:
                raise LockConfigurationError(
                    "Cannot access lock tracker on a closed SessionLockHandle."
                )
            target = target.connection

        info = cls._resolve_info_dict(target)

        # Check if target is a Session bound to a specific Connection (e.g. AsyncSession(bind=conn))
        bound_conn_info: Optional[Dict[str, Any]] = None
        bind = getattr(target, "bind", None) or getattr(
            getattr(target, "sync_session", None), "bind", None
        )
        if bind is not None and not isinstance(bind, AsyncEngine) and not hasattr(bind, "pool"):
            b_info = getattr(bind, "info", None)
            if isinstance(b_info, dict):
                bound_conn_info = b_info

        tracker: Optional[_ConnectionLockTracker] = info.get(_LOCK_TRACKER_INFO_KEY)
        if tracker is None and bound_conn_info is not None:
            tracker = bound_conn_info.get(_LOCK_TRACKER_INFO_KEY)

        if tracker is None:
            tracker = _ConnectionLockTracker()

        info[_LOCK_TRACKER_INFO_KEY] = tracker
        if bound_conn_info is not None:
            bound_conn_info[_LOCK_TRACKER_INFO_KEY] = tracker

        # Maintain backwards-compatible set mirror at `info[_HELD_XACT_LOCKS_INFO_KEY]`
        legacy_set = info.get(_HELD_XACT_LOCKS_INFO_KEY)
        if not isinstance(legacy_set, set):
            legacy_set = set()
            info[_HELD_XACT_LOCKS_INFO_KEY] = legacy_set
        tracker.legacy_xact_mirror = legacy_set
        tracker._sync_legacy_mirror()

        cls._attach_lifecycle_listeners(target, info, tracker)
        return tracker

    @classmethod
    def _link_active_session_connection_tracker(
        cls,
        session: Any,
        tracker: _ConnectionLockTracker,
    ) -> None:
        """Link an `AsyncSession`'s checked-out connection `.info` to the session's `tracker`."""
        sync_sess = getattr(session, "sync_session", None)
        if sync_sess is None:
            return
        tx = getattr(sync_sess, "_transaction", None) or getattr(sync_sess, "transaction", None)
        conns = getattr(tx, "_connections", None)
        if isinstance(conns, dict):
            for conn_rec in conns.values():
                conn_obj = conn_rec[0] if isinstance(conn_rec, tuple) and conn_rec else conn_rec
                c_info = getattr(conn_obj, "info", None)
                if isinstance(c_info, dict):
                    c_info[_LOCK_TRACKER_INFO_KEY] = tracker
                    cls._attach_connection_listeners(conn_obj, c_info)

    @classmethod
    def _attach_lifecycle_listeners(
        cls,
        target: Any,
        info: Dict[str, Any],
        tracker: _ConnectionLockTracker,
    ) -> None:
        """Attach root-transaction and connection lifecycle cleanup listeners idempotently."""
        # 1. AsyncSession / Session lifecycle (`after_transaction_end`)
        sync_sess = getattr(target, "sync_session", None)
        if sync_sess is not None and not info.get(_SESSION_LISTENER_ATTACHED_INFO_KEY):
            try:
                def _on_session_tx_end(_sync_session: Any, _transaction: Any) -> None:
                    # CRITICAL (Correction C): Only clear when the ROOT transaction ends
                    # (`_transaction.parent is None`), NEVER when a nested SAVEPOINT ends!
                    if getattr(_transaction, "parent", None) is None:
                        s_info = getattr(_sync_session, "info", None)
                        if isinstance(s_info, dict):
                            trk: Optional[_ConnectionLockTracker] = s_info.get(_LOCK_TRACKER_INFO_KEY)
                            if trk is not None:
                                trk.clear_transaction_locks()

                event.listen(sync_sess, "after_transaction_end", _on_session_tx_end)
                info[_SESSION_LISTENER_ATTACHED_INFO_KEY] = True
            except Exception:
                # Mock sessions in unit tests may not support SQLAlchemy event registration
                pass

        # 2. Direct AsyncConnection / Connection lifecycle (`commit`, `rollback`, `close`)
        sync_conn = getattr(target, "sync_connection", None)
        if sync_conn is None and hasattr(target, "in_transaction") and hasattr(target, "engine"):
            sync_conn = target
        if sync_conn is not None:
            cls._attach_connection_listeners(sync_conn, info)

    @staticmethod
    def _attach_connection_listeners(
        sync_conn: Any,
        info: Dict[str, Any],
    ) -> None:
        """Attach `commit`, `rollback`, and pool checkin/close listeners to a `Connection`."""
        if info.get(_CONN_LISTENER_ATTACHED_INFO_KEY):
            return
        try:
            def _on_conn_tx_end(conn: Any) -> None:
                try:
                    c_info = getattr(conn, "info", None)
                except Exception:
                    c_info = None
                if isinstance(c_info, dict):
                    trk: Optional[_ConnectionLockTracker] = c_info.get(_LOCK_TRACKER_INFO_KEY)
                    if trk is not None:
                        trk.clear_transaction_locks()

            event.listen(sync_conn, "commit", _on_conn_tx_end)
            event.listen(sync_conn, "rollback", _on_conn_tx_end)
            info[_CONN_LISTENER_ATTACHED_INFO_KEY] = True

            eng = getattr(sync_conn, "engine", None)
            pool_obj = getattr(eng, "pool", None)
            if pool_obj is not None and not getattr(
                pool_obj, "_datalens_pool_listener_attached", False
            ):
                def _on_pool_checkin(_dbapi_conn: Any, conn_rec: Any) -> None:
                    r_info = getattr(conn_rec, "info", None)
                    if isinstance(r_info, dict):
                        trk: Optional[_ConnectionLockTracker] = r_info.get(_LOCK_TRACKER_INFO_KEY)
                        if trk is not None:
                            trk.clear_all()
                        r_info.pop(_LOCK_TRACKER_INFO_KEY, None)

                event.listen(pool_obj, "checkin", _on_pool_checkin)
                setattr(pool_obj, "_datalens_pool_listener_attached", True)
        except Exception:
            # Mock connections in unit tests may not support SQLAlchemy event registration
            pass

    @classmethod
    def get_tracked_locks(
        cls,
        target: Union[AsyncSession, AsyncConnection, SessionLockHandle],
    ) -> Tuple[HeldLockEntry, ...]:
        """Return an immutable snapshot of all locks currently tracked on `target`."""
        if isinstance(target, SessionLockHandle) and target.connection is None:
            return ()
        info = cls._resolve_info_dict(target)
        tracker: Optional[_ConnectionLockTracker] = info.get(_LOCK_TRACKER_INFO_KEY)
        if tracker is None:
            return ()
        return tuple(tracker.entries)

    @classmethod
    def clear_tracked_xact_locks(
        cls,
        session: Union[AsyncSession, AsyncConnection],
    ) -> None:
        """Explicitly clear tracked transaction-level locks on `session` (preserving session locks)."""
        tracker = cls._get_or_create_tracker(session)
        tracker.clear_transaction_locks()

    # -----------------------------------------------------------------------
    # 3. Transaction-Level Advisory Locks (Caller-Owned Session / Connection)
    # -----------------------------------------------------------------------

    @classmethod
    async def acquire_xact_lock(
        cls,
        session: Union[AsyncSession, AsyncConnection],
        identity: LockIdentity,
        *,
        mode: Union[str, LockMode] = LockMode.EXCLUSIVE,
        blocking: bool = True,
    ) -> LockAcquisitionResult:
        """Acquire a transaction-level PostgreSQL advisory lock on the caller's session/connection.

        Ownership Contract:
            - Bound to the caller's active transaction on `session`.
            - Validates hierarchy order (Level 1 -> 2 -> 3 -> 4) against all transaction-level
              and session-level locks currently held on the same physical connection.
            - Does NOT call `session.commit()`, `session.rollback()`, or `session.close()`.
            - Automatically released by PostgreSQL when the caller's root transaction ends.
        """
        if session is None:
            raise LockConfigurationError("Cannot acquire transaction lock: session is None.")
        if not isinstance(identity, LockIdentity):
            raise InvalidLockIdentityError(
                f"Expected LockIdentity instance, got {type(identity).__name__}."
            )

        valid_mode = _validate_mode(mode)
        tracker = cls._get_or_create_tracker(session)

        async with tracker.mutex:
            tracker.validate_hierarchy(identity, LockScope.TRANSACTION)

            stmt = _XACT_SQL_MAP[(valid_mode, bool(blocking))]
            params = {"ns": identity.namespace_id, "key": identity.key_str}

            try:
                res = await session.execute(stmt, params)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                raise LockAcquisitionError(
                    f"Failed to execute transaction advisory lock for namespace={identity.namespace_id}: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc

            if blocking:
                acquired = True
            else:
                scalar_val = res.scalar()
                acquired = bool(scalar_val)

            if acquired:
                tracker.record_acquired(
                    entry_id=str(uuid.uuid4()),
                    scope=LockScope.TRANSACTION,
                    identity=identity,
                    mode=valid_mode,
                )
                cls._link_active_session_connection_tracker(session, tracker)

        return LockAcquisitionResult(
            identity=identity,
            mode=valid_mode,
            scope=LockScope.TRANSACTION,
            acquired=acquired,
            blocking=bool(blocking),
            session_owner="caller",
            release_policy="automatic_on_transaction_end",
        )

    @classmethod
    async def acquire_exclusive_xact_lock(
        cls,
        session: Union[AsyncSession, AsyncConnection],
        identity: LockIdentity,
    ) -> LockAcquisitionResult:
        """Acquire a blocking Exclusive transaction-level advisory lock."""
        return await cls.acquire_xact_lock(
            session, identity, mode=LockMode.EXCLUSIVE, blocking=True
        )

    @classmethod
    async def acquire_shared_xact_lock(
        cls,
        session: Union[AsyncSession, AsyncConnection],
        identity: LockIdentity,
    ) -> LockAcquisitionResult:
        """Acquire a blocking Shared transaction-level advisory lock."""
        return await cls.acquire_xact_lock(
            session, identity, mode=LockMode.SHARED, blocking=True
        )

    @classmethod
    async def try_acquire_xact_lock(
        cls,
        session: Union[AsyncSession, AsyncConnection],
        identity: LockIdentity,
        *,
        mode: Union[str, LockMode] = LockMode.EXCLUSIVE,
    ) -> LockAcquisitionResult:
        """Attempt non-blocking acquisition of a transaction-level advisory lock."""
        return await cls.acquire_xact_lock(
            session, identity, mode=mode, blocking=False
        )

    # -----------------------------------------------------------------------
    # 4. Session-Level Advisory Locks (Dedicated NullPool Physical Connection)
    # -----------------------------------------------------------------------

    @staticmethod
    def create_dedicated_nullpool_engine(
        settings: Optional[DatabaseSettings] = None,
        database_url: Optional[str] = None,
    ) -> AsyncEngine:
        """Create an isolated SQLAlchemy AsyncEngine using NullPool for session-level locks.

        Ensures that every checkout opens a fresh physical PostgreSQL connection and
        every close terminates or discards it without ever returning a locked connection
        to the application's shared QueuePool.
        """
        if database_url:
            cfg = DatabaseSettings(database_url=database_url)
        else:
            cfg = settings or db_settings

        if not cfg.is_configured or not cfg.async_url:
            raise LockConfigurationError(
                "Cannot create session lock engine: DATABASE_URL is not configured."
            )

        if cfg.async_url.startswith("sqlite"):
            raise LockConfigurationError(
                "PostgreSQL session-level advisory locks are not supported on SQLite."
            )

        engine_kwargs: Dict[str, Any] = {
            "poolclass": pool.NullPool,
            "echo": False,
            "future": True,
        }
        if cfg.connect_args:
            engine_kwargs["connect_args"] = dict(cfg.connect_args)
        return create_async_engine(
            cfg.engine_url or cfg.async_url,
            **engine_kwargs,
        )

    @staticmethod
    def _validate_and_unwrap_borrowed_connection(
        connection: Union[AsyncConnection, SessionLockHandle],
    ) -> AsyncConnection:
        """Validate a caller-supplied connection or parent SessionLockHandle for session locking."""
        if isinstance(connection, SessionLockHandle):
            if connection._closed or connection.connection is None:
                raise LockConfigurationError(
                    "Cannot borrow connection from a closed or released SessionLockHandle."
                )
            conn = connection.connection
        else:
            conn = connection

        if conn is None or not hasattr(conn, "execute"):
            raise LockConfigurationError(
                f"Invalid borrowed connection for session lock: {connection!r}."
            )

        if getattr(conn, "closed", False) is True or getattr(conn, "invalidated", False) is True:
            raise LockConfigurationError(
                "Cannot acquire session lock on a closed or invalidated connection."
            )

        conn_engine = getattr(conn, "engine", None)
        if conn_engine is not None:
            pool_obj = getattr(conn_engine, "pool", None)
            if pool_obj is not None:
                pool_cls = type(pool_obj)
                if issubclass(pool_cls, pool.Pool) and not issubclass(pool_cls, pool.NullPool):
                    raise LockConfigurationError(
                        f"Session-level locks require a NullPool connection to prevent pool "
                        f"contamination, got connection from {pool_cls.__name__}."
                    )

        return conn

    @classmethod
    @asynccontextmanager
    async def session_lock(
        cls,
        identity: LockIdentity,
        *,
        mode: Union[str, LockMode] = LockMode.EXCLUSIVE,
        blocking: bool = False,
        connection: Optional[Union[AsyncConnection, SessionLockHandle]] = None,
        engine: Optional[AsyncEngine] = None,
        settings: Optional[DatabaseSettings] = None,
        database_url: Optional[str] = None,
    ) -> AsyncIterator[SessionLockHandle]:
        """Async context manager acquiring a session-level advisory lock on a dedicated connection.

        Connection & Hierarchy Guarantees:
            1. When `connection is None` (`owns_connection=True`), creates a dedicated `NullPool`
               connection in `AUTOCOMMIT` mode and closes it when exiting the context.
            2. When `connection` is a `SessionLockHandle` or dedicated `NullPool` `AsyncConnection`
               (`owns_connection=False`), reuses that physical connection without closing it on exit.
            3. Rejects pooled (`QueuePool`) engines and connections to prevent pool contamination.
            4. Enforces the global lock hierarchy (`Level 1 -> 2 -> 3 -> 4`) against all
               transaction-level and session-level locks currently held on that physical connection.
            5. In `finally`, always releases only the lock represented by this handle, removes its
               tracking entry, and closes the connection only if `owns_connection=True`.
        """
        if not isinstance(identity, LockIdentity):
            raise InvalidLockIdentityError(
                f"Expected LockIdentity instance, got {type(identity).__name__}."
            )
        valid_mode = _validate_mode(mode)

        owns_connection = connection is None
        owns_engine = False
        target_engine: Optional[AsyncEngine] = engine
        conn: Optional[AsyncConnection] = None

        if not owns_connection:
            assert connection is not None
            conn = cls._validate_and_unwrap_borrowed_connection(connection)
        else:
            if target_engine is None:
                target_engine = cls.create_dedicated_nullpool_engine(
                    settings=settings, database_url=database_url
                )
                owns_engine = True
            else:
                pool_cls = type(getattr(target_engine, "pool", None))
                if not issubclass(pool_cls, pool.NullPool):
                    raise LockConfigurationError(
                        f"Session-level locks require a NullPool engine to prevent pool contamination, "
                        f"got {pool_cls.__name__}."
                    )

        handle: Optional[SessionLockHandle] = None
        try:
            if owns_connection:
                assert target_engine is not None
                raw_conn = await target_engine.connect()
                conn = await raw_conn.execution_options(isolation_level="AUTOCOMMIT")

            assert conn is not None
            tracker = cls._get_or_create_tracker(conn)
            handle = SessionLockHandle(
                identity=identity,
                mode=valid_mode,
                blocking=bool(blocking),
                connection=conn,
                owns_connection=owns_connection,
                owns_engine=owns_engine,
                engine=target_engine,
                tracker=tracker,
            )

            async with tracker.mutex:
                # Validate hierarchy BEFORE executing SQL so invalid requests never disturb held locks
                tracker.validate_hierarchy(identity, LockScope.SESSION)

                stmt = _SESSION_SQL_MAP[(valid_mode, bool(blocking))]
                params = {"ns": identity.namespace_id, "key": identity.key_str}

                try:
                    res = await conn.execute(stmt, params)
                    if blocking:
                        acquired = True
                    else:
                        acquired = bool(res.scalar())
                except asyncio.CancelledError:
                    tracker.clear_all()
                    try:
                        await asyncio.shield(conn.invalidate())
                    except BaseException:
                        pass
                    raise
                except Exception as exc:
                    tracker.clear_all()
                    try:
                        await asyncio.shield(conn.invalidate())
                    except BaseException:
                        pass
                    raise LockAcquisitionError(
                        f"Failed to execute session advisory lock for namespace={identity.namespace_id}: "
                        f"{type(exc).__name__}: {exc}"
                    ) from exc

                if acquired:
                    handle._mark_acquired()
                    tracker.record_acquired(
                        entry_id=handle.handle_id,
                        scope=LockScope.SESSION,
                        identity=identity,
                        mode=valid_mode,
                    )

            yield handle

        finally:
            if handle is not None:
                await handle.release()
            else:
                if owns_connection and conn is not None:
                    try:
                        await asyncio.shield(conn.close())
                    except BaseException:
                        pass
                if owns_engine and target_engine is not None:
                    try:
                        await asyncio.shield(target_engine.dispose())
                    except BaseException:
                        pass

    @classmethod
    @asynccontextmanager
    async def try_session_lock(
        cls,
        identity: LockIdentity,
        *,
        mode: Union[str, LockMode] = LockMode.EXCLUSIVE,
        connection: Optional[Union[AsyncConnection, SessionLockHandle]] = None,
        engine: Optional[AsyncEngine] = None,
        settings: Optional[DatabaseSettings] = None,
        database_url: Optional[str] = None,
    ) -> AsyncIterator[SessionLockHandle]:
        """Convenience context manager for non-blocking session-level advisory lock acquisition."""
        async with cls.session_lock(
            identity,
            mode=mode,
            blocking=False,
            connection=connection,
            engine=engine,
            settings=settings,
            database_url=database_url,
        ) as handle:
            yield handle
