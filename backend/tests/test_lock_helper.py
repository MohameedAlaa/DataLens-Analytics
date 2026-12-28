"""Comprehensive unit and live PostgreSQL integration tests for LockHelper (Step 3.1).

Covers:
- Section 6.1: Unit Tests (namespace/identity mapping, input validation, Shared vs Exclusive
  selection, Transaction vs Session function selection, successful acquisition, failed non-blocking
  acquisition, unlock behavior & idempotency, exception cleanup, cancellation cleanup, caller-owned
  session preservation & lock hierarchy ordering, no accidental commit/rollback/close, and
  session-level hierarchy & borrowed connection unit semantics).
- Section 6.2 & Step 3.1 Targeted Verification: Live PostgreSQL Integration Tests on `datalens_test`:
  - Original 12 scenarios (shared coexistence, exclusive waits for shared, shared waits for exclusive,
    non-blocking try_lock, auto-release on commit, auto-release on rollback, session lock persistence,
    explicit unlock, connection termination release, cross-API lock identity equivalence, cancellation
    safety, and zero pool contamination).
  - Category A: Session-level hierarchy, connection reuse, re-entrant unlock, and borrowed connection safety.
  - Category B: Transaction-level hierarchy live PostgreSQL verification.
  - Category C: SAVEPOINT (`begin_nested`) commit and rollback preservation of outer transaction locks.
  - Category D: Direct `AsyncConnection` transaction lifecycle (`commit`, `rollback`, `close`).
  - Category E: Mixed-scope (Session + Transaction) hierarchy enforcement and transaction-end isolation.
  - Category F: Independent physical connection ownership isolation and PID separation.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from db.config import DatabaseSettings, db_settings
from db.locks import (
    LOCK_NS_DATASET,
    LOCK_NS_IDEMPOTENCY,
    LOCK_NS_MODEL_ID,
    LOCK_NS_MODEL_SLOT,
    LOCK_NS_RECONCILER,
    HeldLockEntry,
    InvalidLockIdentityError,
    LockAcquisitionError,
    LockAcquisitionResult,
    LockConfigurationError,
    LockHelper,
    LockIdentity,
    LockMode,
    LockNamespace,
    LockOrderViolationError,
    LockScope,
    SessionLockHandle,
)
import services.ml as ml_pkg


# ---------------------------------------------------------------------------
# Isolated Test Database Resolution (Strictly datalens_test, NEVER datalens_dev)
# ---------------------------------------------------------------------------


def _resolve_isolated_pg_test_url() -> str:
    """Resolve isolated PostgreSQL test database URL (strictly datalens_test, never datalens_dev)."""
    explicit = os.getenv("DATABASE_TEST_URL")
    if explicit:
        if explicit.rstrip("/").endswith("/datalens_dev"):
            raise RuntimeError("Refusing to run tests against datalens_dev!")
        return explicit

    if db_settings.async_url and "/" in db_settings.async_url:
        base_url = db_settings.async_url.rsplit("/", 1)[0]
        return f"{base_url}/datalens_test"
    return "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"


PG_TEST_URL = _resolve_isolated_pg_test_url()


@pytest_asyncio.fixture
async def pg_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Yield a QueuePool AsyncEngine connected strictly to datalens_test."""
    assert not PG_TEST_URL.rstrip("/").endswith("/datalens_dev"), (
        "CRITICAL: PG_TEST_URL must never point to datalens_dev!"
    )
    engine = create_async_engine(
        PG_TEST_URL,
        pool_size=5,
        max_overflow=10,
        pool_pre_ping=True,
        echo=False,
    )
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def pg_nullpool_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Yield a NullPool AsyncEngine connected strictly to datalens_test."""
    assert not PG_TEST_URL.rstrip("/").endswith("/datalens_dev"), (
        "CRITICAL: PG_TEST_URL must never point to datalens_dev!"
    )
    engine = LockHelper.create_dedicated_nullpool_engine(database_url=PG_TEST_URL)
    try:
        yield engine
    finally:
        await engine.dispose()


# ===========================================================================
# SECTION 6.1: UNIT TESTS
# ===========================================================================


class TestLockHelperUnit:
    """Unit tests verifying LockHelper contracts without requiring a live database."""

    def test_01_namespace_and_lock_identity_mapping(self) -> None:
        """Verify approved namespaces (1001, 2001, 3001, 3002, 5001) and canonical key formats."""
        assert LOCK_NS_IDEMPOTENCY == 1001
        assert LOCK_NS_DATASET == 2001
        assert LOCK_NS_MODEL_SLOT == 3001
        assert LOCK_NS_MODEL_ID == 3002
        assert LOCK_NS_RECONCILER == 5001

        # Verify re-exports in services.ml
        assert ml_pkg.LockHelper is LockHelper
        assert ml_pkg.LOCK_NS_DATASET == 2001

        uid = uuid.UUID("11111111-2222-3333-4444-555555555555")
        did = uuid.UUID("AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE")
        mid = uuid.UUID("99999999-8888-7777-6666-555555555555")

        # Level 1: Idempotency (1001)
        idemp = LockHelper.make_idempotency_identity(uid, str(did).upper(), "req-key-001")
        assert idemp.namespace == LockNamespace.IDEMPOTENCY
        assert idemp.namespace_id == 1001
        assert idemp.level == 1
        assert idemp.key_str == (
            "11111111-2222-3333-4444-555555555555:"
            "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee:"
            "req-key-001"
        )

        # Level 2: Dataset (2001)
        ds_id = LockHelper.make_dataset_identity(str(did).upper())
        assert ds_id.namespace == LockNamespace.DATASET
        assert ds_id.namespace_id == 2001
        assert ds_id.level == 2
        assert ds_id.key_str == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

        # Level 3: Model Slot (3001)
        slot_id = LockHelper.make_model_slot_identity(
            uid, did, "churn_flag", "random_forest"
        )
        assert slot_id.namespace == LockNamespace.MODEL_SLOT
        assert slot_id.namespace_id == 3001
        assert slot_id.level == 3
        assert slot_id.key_str == (
            "11111111-2222-3333-4444-555555555555:"
            "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee:"
            "churn_flag:random_forest"
        )

        # Level 4: Model ID (3002)
        mod_id = LockHelper.make_model_id_identity(mid)
        assert mod_id.namespace == LockNamespace.MODEL_ID
        assert mod_id.namespace_id == 3002
        assert mod_id.level == 4
        assert mod_id.key_str == "99999999-8888-7777-6666-555555555555"

        # Orthogonal: Reconciler Claim (5001)
        rec_id = LockHelper.make_reconciler_claim_identity(did)
        assert rec_id.namespace == LockNamespace.RECONCILER_CLAIM
        assert rec_id.namespace_id == 5001
        assert rec_id.level is None
        assert rec_id.key_str == "reconcile:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

        # Generic builder produces identical LockIdentity
        built_ds = LockHelper.build_identity(2001, str(did))
        assert built_ds == ds_id

    def test_02_input_validation_rejects_malformed_inputs(self) -> None:
        """Verify strict rejection of unapproved namespaces, non-UUIDs, empty strings, and control chars."""
        valid_uuid = str(uuid.uuid4())

        # Unapproved namespaces
        for bad_ns in (0, 999, 4001, 9999, True, False, "2001", None):
            with pytest.raises(InvalidLockIdentityError):
                LockHelper.build_identity(bad_ns, valid_uuid)  # type: ignore[arg-type]

        # Invalid UUIDs for dataset/model/reconciler
        for bad_uuid in ("", "   ", "not-a-uuid", "12345", f"{valid_uuid}\x00", None, 123, True):
            with pytest.raises(InvalidLockIdentityError):
                LockHelper.make_dataset_identity(bad_uuid)  # type: ignore[arg-type]
            with pytest.raises(InvalidLockIdentityError):
                LockHelper.make_model_id_identity(bad_uuid)  # type: ignore[arg-type]
            with pytest.raises(InvalidLockIdentityError):
                LockHelper.make_reconciler_claim_identity(bad_uuid)  # type: ignore[arg-type]

        # Reconciler key without 'reconcile:' prefix
        with pytest.raises(InvalidLockIdentityError):
            LockHelper.build_identity(LockNamespace.RECONCILER_CLAIM, valid_uuid)

        # Idempotency with empty or control-char key
        for bad_token in ("", "   ", "key\x00bad", "key\nbad", "key\rbad"):
            with pytest.raises(InvalidLockIdentityError):
                LockHelper.make_idempotency_identity(valid_uuid, valid_uuid, bad_token)

        # Model slot with empty target_column or algorithm_name
        with pytest.raises(InvalidLockIdentityError):
            LockHelper.make_model_slot_identity(valid_uuid, valid_uuid, "", "xgboost")
        with pytest.raises(InvalidLockIdentityError):
            LockHelper.make_model_slot_identity(valid_uuid, valid_uuid, "price", "   ")

        # Malformed composite strings via build_identity
        with pytest.raises(InvalidLockIdentityError):
            LockHelper.build_identity(LockNamespace.IDEMPOTENCY, "only_two:parts")
        with pytest.raises(InvalidLockIdentityError):
            LockHelper.build_identity(LockNamespace.MODEL_SLOT, f"{valid_uuid}:{valid_uuid}:only_three")

    @pytest.mark.asyncio
    async def test_03_shared_vs_exclusive_mode_selection(self) -> None:
        """Verify exact PostgreSQL function selection for Shared vs Exclusive modes."""
        did = uuid.uuid4()
        ds_identity = LockHelper.make_dataset_identity(did)

        mock_session = MagicMock()
        mock_session.info = {}
        mock_res = MagicMock()
        mock_res.scalar.return_value = True
        mock_session.execute = AsyncMock(return_value=mock_res)

        # Exclusive blocking xact
        await LockHelper.acquire_exclusive_xact_lock(mock_session, ds_identity)
        sql_text = str(mock_session.execute.call_args[0][0])
        assert "pg_advisory_xact_lock(" in sql_text
        assert "shared" not in sql_text

        # Shared blocking xact
        await LockHelper.acquire_shared_xact_lock(mock_session, ds_identity)
        sql_text = str(mock_session.execute.call_args[0][0])
        assert "pg_advisory_xact_lock_shared(" in sql_text

        # Exclusive non-blocking xact
        await LockHelper.try_acquire_xact_lock(mock_session, ds_identity, mode=LockMode.EXCLUSIVE)
        sql_text = str(mock_session.execute.call_args[0][0])
        assert "pg_try_advisory_xact_lock(" in sql_text
        assert "shared" not in sql_text

        # Shared non-blocking xact
        await LockHelper.try_acquire_xact_lock(mock_session, ds_identity, mode=LockMode.SHARED)
        sql_text = str(mock_session.execute.call_args[0][0])
        assert "pg_try_advisory_xact_lock_shared(" in sql_text

    @pytest.mark.asyncio
    async def test_04_transaction_vs_session_function_selection_and_scope_guard(self) -> None:
        """Verify transaction vs session SQL functions and rejection of Reconciler (5001) in xact mode."""
        did = uuid.uuid4()
        rec_identity = LockHelper.make_reconciler_claim_identity(did)

        mock_session = MagicMock()
        mock_session.info = {}
        mock_session.execute = AsyncMock()

        # Reconciler Claim (5001) is strictly forbidden as a transaction-level lock
        with pytest.raises(LockConfigurationError, match="session-only lock domain"):
            await LockHelper.acquire_xact_lock(mock_session, rec_identity)

        # Session-level lock uses pg_try_advisory_lock / pg_advisory_lock and pg_advisory_unlock
        mock_conn = MagicMock()
        mock_conn.info = {}
        mock_res = MagicMock()
        mock_res.scalar.return_value = True
        mock_conn.execute = AsyncMock(return_value=mock_res)
        mock_conn.close = AsyncMock()
        mock_conn.invalidate = AsyncMock()
        mock_conn.execution_options = AsyncMock(return_value=mock_conn)

        mock_engine = MagicMock()
        mock_engine.pool = pool.NullPool(lambda: None)
        mock_engine.connect = AsyncMock(return_value=mock_conn)

        async with LockHelper.try_session_lock(rec_identity, engine=mock_engine) as handle:
            assert handle.acquired is True
            assert handle.scope == LockScope.SESSION
            acquire_sql = str(mock_conn.execute.call_args_list[0][0][0])
            assert "pg_try_advisory_lock(" in acquire_sql
            assert "xact" not in acquire_sql

        unlock_sql = str(mock_conn.execute.call_args_list[1][0][0])
        assert "pg_advisory_unlock(" in unlock_sql

    @pytest.mark.asyncio
    async def test_05_successful_acquisition_result_semantics(self) -> None:
        """Verify LockAcquisitionResult and SessionLockHandle boolean and attribute semantics."""
        did = uuid.uuid4()
        identity = LockHelper.make_dataset_identity(did)

        mock_session = MagicMock()
        mock_session.info = {}
        mock_res = MagicMock()
        mock_res.scalar.return_value = True
        mock_session.execute = AsyncMock(return_value=mock_res)

        res = await LockHelper.acquire_shared_xact_lock(mock_session, identity)
        assert isinstance(res, LockAcquisitionResult)
        assert bool(res) is True
        assert res.acquired is True
        assert res.mode == LockMode.SHARED
        assert res.scope == LockScope.TRANSACTION
        assert res.session_owner == "caller"
        assert res.release_policy == "automatic_on_transaction_end"

    @pytest.mark.asyncio
    async def test_06_failed_non_blocking_acquisition_does_not_unlock(self) -> None:
        """Verify failed non-blocking acquisition sets acquired=False and never calls pg_advisory_unlock."""
        did = uuid.uuid4()
        rec_identity = LockHelper.make_reconciler_claim_identity(did)

        # 1. Non-blocking transaction lock returning False
        mock_session = MagicMock()
        mock_session.info = {}
        mock_res_false = MagicMock()
        mock_res_false.scalar.return_value = False
        mock_session.execute = AsyncMock(return_value=mock_res_false)

        ds_identity = LockHelper.make_dataset_identity(did)
        xact_res = await LockHelper.try_acquire_xact_lock(mock_session, ds_identity)
        assert bool(xact_res) is False
        assert xact_res.acquired is False
        # Failed lock must NOT be recorded as held in session.info
        assert not mock_session.info.get("_datalens_held_xact_locks")
        assert len(LockHelper.get_tracked_locks(mock_session)) == 0

        # 2. Non-blocking session lock returning False
        mock_conn = MagicMock()
        mock_conn.info = {}
        mock_conn.execute = AsyncMock(return_value=mock_res_false)
        mock_conn.close = AsyncMock()
        mock_conn.invalidate = AsyncMock()
        mock_conn.execution_options = AsyncMock(return_value=mock_conn)

        mock_engine = MagicMock()
        mock_engine.pool = pool.NullPool(lambda: None)
        mock_engine.connect = AsyncMock(return_value=mock_conn)

        async with LockHelper.try_session_lock(rec_identity, engine=mock_engine) as handle:
            assert bool(handle) is False
            assert handle.acquired is False
            assert handle.is_held is False
            assert len(LockHelper.get_tracked_locks(handle)) == 0

        # Only 1 execute call (pg_try_advisory_lock); NO pg_advisory_unlock call
        assert mock_conn.execute.call_count == 1
        mock_conn.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_07_unlock_behavior_and_idempotent_release(self) -> None:
        """Verify Shared vs Exclusive unlock SQL, idempotent release(), and invalidation on False unlock."""
        did = uuid.uuid4()
        ds_identity = LockHelper.make_dataset_identity(did)

        mock_conn = MagicMock()
        mock_conn.info = {}
        mock_res_true = MagicMock()
        mock_res_true.scalar.return_value = True
        mock_conn.execute = AsyncMock(return_value=mock_res_true)
        mock_conn.close = AsyncMock()
        mock_conn.invalidate = AsyncMock()
        mock_conn.execution_options = AsyncMock(return_value=mock_conn)

        mock_engine = MagicMock()
        mock_engine.pool = pool.NullPool(lambda: None)
        mock_engine.connect = AsyncMock(return_value=mock_conn)

        async with LockHelper.session_lock(
            ds_identity, mode=LockMode.SHARED, blocking=True, engine=mock_engine
        ) as handle:
            assert handle.acquired is True
            assert handle.is_held is True
            assert len(LockHelper.get_tracked_locks(handle)) == 1
            # Explicit release inside context
            unlocked_first = await handle.release()
            assert unlocked_first is True
            assert handle.is_held is False
            assert len(LockHelper.get_tracked_locks(mock_conn)) == 0
            # Second release is a no-op
            unlocked_second = await handle.release()
            assert unlocked_second is False

        # Only 2 SQL executions total: 1 acquire_shared + 1 unlock_shared
        assert mock_conn.execute.call_count == 2
        unlock_sql = str(mock_conn.execute.call_args_list[1][0][0])
        assert "pg_advisory_unlock_shared(" in unlock_sql
        assert mock_conn.close.await_count == 1

    @pytest.mark.asyncio
    async def test_08_exception_cleanup_releases_lock_and_closes_connection(self) -> None:
        """Verify exceptions inside session_lock context still unlock and close the dedicated connection."""
        did = uuid.uuid4()
        rec_identity = LockHelper.make_reconciler_claim_identity(did)

        mock_conn = MagicMock()
        mock_conn.info = {}
        mock_res_true = MagicMock()
        mock_res_true.scalar.return_value = True
        mock_conn.execute = AsyncMock(return_value=mock_res_true)
        mock_conn.close = AsyncMock()
        mock_conn.invalidate = AsyncMock()
        mock_conn.execution_options = AsyncMock(return_value=mock_conn)

        mock_engine = MagicMock()
        mock_engine.pool = pool.NullPool(lambda: None)
        mock_engine.connect = AsyncMock(return_value=mock_conn)

        captured_handle = None
        with pytest.raises(RuntimeError, match="simulated worker crash"):
            async with LockHelper.try_session_lock(rec_identity, engine=mock_engine) as handle:
                captured_handle = handle
                assert handle.is_held is True
                raise RuntimeError("simulated worker crash")

        assert captured_handle is not None
        assert captured_handle.is_held is False
        assert captured_handle.connection is None
        assert len(LockHelper.get_tracked_locks(mock_conn)) == 0
        assert mock_conn.execute.call_count == 2  # acquire + unlock
        mock_conn.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_09_cancellation_cleanup_shields_unlock_and_closes_connection(self) -> None:
        """Verify asyncio.CancelledError inside session_lock shields unlock and closes connection."""
        did = uuid.uuid4()
        rec_identity = LockHelper.make_reconciler_claim_identity(did)

        mock_conn = MagicMock()
        mock_conn.info = {}
        mock_res_true = MagicMock()
        mock_res_true.scalar.return_value = True
        mock_conn.execute = AsyncMock(return_value=mock_res_true)
        mock_conn.close = AsyncMock()
        mock_conn.invalidate = AsyncMock()
        mock_conn.execution_options = AsyncMock(return_value=mock_conn)

        mock_engine = MagicMock()
        mock_engine.pool = pool.NullPool(lambda: None)
        mock_engine.connect = AsyncMock(return_value=mock_conn)

        with pytest.raises(asyncio.CancelledError):
            async with LockHelper.try_session_lock(rec_identity, engine=mock_engine) as handle:
                assert handle.is_held is True
                raise asyncio.CancelledError()

        assert len(LockHelper.get_tracked_locks(mock_conn)) == 0
        assert mock_conn.execute.call_count == 2  # acquire + shielded unlock
        mock_conn.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_10_monotonic_lock_hierarchy_enforcement(self) -> None:
        """Verify Level 1 -> 2 -> 3 -> 4 order is enforced and inversions raise LockOrderViolationError."""
        uid = uuid.uuid4()
        did = uuid.uuid4()
        mid = uuid.uuid4()

        l1 = LockHelper.make_idempotency_identity(uid, did, "k1")
        l2 = LockHelper.make_dataset_identity(did)
        l3 = LockHelper.make_model_slot_identity(uid, did, "target", "rf")
        l4 = LockHelper.make_model_id_identity(mid)

        mock_session = MagicMock()
        mock_session.info = {}
        mock_res = MagicMock()
        mock_res.scalar.return_value = True
        mock_session.execute = AsyncMock(return_value=mock_res)

        # Valid ascending sequence: Level 1 -> Level 2 -> Level 3 -> Level 4
        await LockHelper.acquire_exclusive_xact_lock(mock_session, l1)
        await LockHelper.acquire_shared_xact_lock(mock_session, l2)
        await LockHelper.acquire_exclusive_xact_lock(mock_session, l3)
        await LockHelper.acquire_exclusive_xact_lock(mock_session, l4)

        # Re-acquiring already held lock is allowed
        await LockHelper.acquire_shared_xact_lock(mock_session, l2)

        # Attempting to acquire a new Level 2 or Level 3 lock while holding Level 4 raises LockOrderViolationError
        other_did = uuid.uuid4()
        l2_other = LockHelper.make_dataset_identity(other_did)
        with pytest.raises(LockOrderViolationError, match="Lock order inversion detected"):
            await LockHelper.acquire_shared_xact_lock(mock_session, l2_other)

        # Clearing tracked locks after transaction end resets hierarchy tracking
        LockHelper.clear_tracked_xact_locks(mock_session)
        await LockHelper.acquire_shared_xact_lock(mock_session, l2_other)

    @pytest.mark.asyncio
    async def test_11_caller_owned_session_never_commits_rolls_back_or_closes(self) -> None:
        """Verify LockHelper never calls commit(), rollback(), or close() on the caller's session."""
        did = uuid.uuid4()
        identity = LockHelper.make_dataset_identity(did)

        mock_session = MagicMock()
        mock_session.info = {}
        mock_res = MagicMock()
        mock_res.scalar.return_value = True
        mock_session.execute = AsyncMock(return_value=mock_res)
        mock_session.commit = AsyncMock()
        mock_session.rollback = AsyncMock()
        mock_session.close = AsyncMock()

        await LockHelper.acquire_exclusive_xact_lock(mock_session, identity)
        await LockHelper.acquire_shared_xact_lock(mock_session, identity)
        await LockHelper.try_acquire_xact_lock(mock_session, identity)

        mock_session.commit.assert_not_awaited()
        mock_session.rollback.assert_not_awaited()
        mock_session.close.assert_not_awaited()

        # Also verify when execute raises an error, LockHelper still does not rollback or close caller session
        mock_session.execute = AsyncMock(side_effect=RuntimeError("db timeout"))
        with pytest.raises(LockAcquisitionError):
            await LockHelper.acquire_exclusive_xact_lock(mock_session, identity)

        mock_session.commit.assert_not_awaited()
        mock_session.rollback.assert_not_awaited()
        mock_session.close.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_12_session_level_hierarchy_and_borrowed_connection_unit(self) -> None:
        """Verify session-level hierarchy enforcement, borrowed connection preservation, and reentrant tracking."""
        uid = uuid.uuid4()
        did = uuid.uuid4()
        mid = uuid.uuid4()

        l2 = LockHelper.make_dataset_identity(did)
        l3 = LockHelper.make_model_slot_identity(uid, did, "churn", "xgb")
        l4 = LockHelper.make_model_id_identity(mid)

        mock_conn = MagicMock()
        mock_conn.info = {}
        mock_conn.closed = False
        mock_conn.invalidated = False
        mock_conn.engine = MagicMock()
        mock_conn.engine.pool = pool.NullPool(lambda: None)
        mock_res_true = MagicMock()
        mock_res_true.scalar.return_value = True
        mock_conn.execute = AsyncMock(return_value=mock_res_true)
        mock_conn.close = AsyncMock()
        mock_conn.invalidate = AsyncMock()
        mock_conn.execution_options = AsyncMock(return_value=mock_conn)

        mock_engine = MagicMock()
        mock_engine.pool = pool.NullPool(lambda: None)
        mock_engine.connect = AsyncMock(return_value=mock_conn)

        # 1. Session Level 4 followed by Level 2 on the same connection is rejected
        async with LockHelper.try_session_lock(l4, engine=mock_engine) as h4:
            assert h4.owns_connection is True
            assert len(LockHelper.get_tracked_locks(h4)) == 1

            with pytest.raises(LockOrderViolationError, match="Lock order inversion detected"):
                async with LockHelper.try_session_lock(l2, connection=h4):
                    pass

            # Level 4 remains held and parent connection was NOT closed
            assert h4.is_held is True
            assert len(LockHelper.get_tracked_locks(h4)) == 1
            mock_conn.close.assert_not_awaited()

        # Exiting h4 unlocked Level 4 and closed the owned connection
        assert len(LockHelper.get_tracked_locks(mock_conn)) == 0
        assert mock_conn.close.await_count == 1

        # 2. Session Level 2 followed by Level 3 and re-entrant Level 2 on borrowed connection
        mock_conn.close.reset_mock()
        async with LockHelper.try_session_lock(l2, engine=mock_engine) as h2:
            async with LockHelper.try_session_lock(l3, connection=h2) as h3:
                assert h3.owns_connection is False
                assert len(LockHelper.get_tracked_locks(h2)) == 2

                # Re-entrant acquisition of already-held l2 is allowed even while holding l3
                async with LockHelper.try_session_lock(l2, connection=h2) as h2_dup:
                    assert h2_dup.acquired is True
                    assert len(LockHelper.get_tracked_locks(h2)) == 3

                # Exiting h2_dup removed only h2_dup's entry; original h2 and h3 remain tracked
                tracked_after_dup = LockHelper.get_tracked_locks(h2)
                assert len(tracked_after_dup) == 2
                assert {e.entry_id for e in tracked_after_dup} == {h2.handle_id, h3.handle_id}
                mock_conn.close.assert_not_awaited()

            # Exiting h3 left only h2 tracked and did NOT close borrowed connection
            tracked_after_h3 = LockHelper.get_tracked_locks(h2)
            assert len(tracked_after_h3) == 1
            assert tracked_after_h3[0].entry_id == h2.handle_id
            mock_conn.close.assert_not_awaited()

        assert len(LockHelper.get_tracked_locks(mock_conn)) == 0
        assert mock_conn.close.await_count == 1


# ===========================================================================
# SECTION 6.2: LIVE POSTGRESQL INTEGRATION TESTS (`datalens_test`)
# ===========================================================================


class TestLockHelperPostgresIntegration:
    """Live PostgreSQL concurrency and lifecycle tests executed against `datalens_test`."""

    @pytest.mark.asyncio
    async def test_01_two_shared_locks_coexist_simultaneously(
        self, pg_engine: AsyncEngine
    ) -> None:
        """Verify two separate PostgreSQL transactions hold Shared Dataset locks simultaneously."""
        identity = LockHelper.make_dataset_identity(uuid.uuid4())
        factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as session_a, factory() as session_b:
            res_a = await LockHelper.acquire_shared_xact_lock(session_a, identity)
            res_b = await LockHelper.try_acquire_xact_lock(
                session_b, identity, mode=LockMode.SHARED
            )
            assert res_a.acquired is True
            assert res_b.acquired is True

            # Verify pg_locks shows 2 granted ShareLock entries for namespace 2001
            cnt_res = await session_a.execute(
                text(
                    "SELECT count(*) FROM pg_locks "
                    "WHERE locktype = 'advisory' AND classid = :ns "
                    "AND objid = hashtext(:key) AND granted = true"
                ),
                {"ns": identity.namespace_id, "key": identity.key_str},
            )
            assert cnt_res.scalar() == 2

            await session_a.rollback()
            await session_b.rollback()

    @pytest.mark.asyncio
    async def test_02_exclusive_lock_waits_for_existing_shared_locks_to_release(
        self, pg_engine: AsyncEngine
    ) -> None:
        """Verify an Exclusive lock blocks while a Shared lock is held and acquires once released."""
        identity = LockHelper.make_dataset_identity(uuid.uuid4())
        factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)
        events: list[str] = []

        async with factory() as session_shared, factory() as session_excl:
            await LockHelper.acquire_shared_xact_lock(session_shared, identity)
            events.append("shared_acquired")

            async def _acquire_exclusive() -> None:
                events.append("exclusive_waiting")
                await LockHelper.acquire_exclusive_xact_lock(session_excl, identity)
                events.append("exclusive_acquired")

            excl_task = asyncio.create_task(_acquire_exclusive())
            await asyncio.sleep(0.08)
            assert not excl_task.done()
            assert events == ["shared_acquired", "exclusive_waiting"]

            events.append("shared_releasing")
            await session_shared.commit()

            await asyncio.wait_for(excl_task, timeout=3.0)
            assert events == [
                "shared_acquired",
                "exclusive_waiting",
                "shared_releasing",
                "exclusive_acquired",
            ]
            await session_excl.rollback()

    @pytest.mark.asyncio
    async def test_03_shared_lock_waits_for_existing_exclusive_lock_to_release(
        self, pg_engine: AsyncEngine
    ) -> None:
        """Verify a Shared lock blocks while an Exclusive lock is held and acquires once released."""
        identity = LockHelper.make_dataset_identity(uuid.uuid4())
        factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)
        events: list[str] = []

        async with factory() as session_excl, factory() as session_shared:
            await LockHelper.acquire_exclusive_xact_lock(session_excl, identity)
            events.append("exclusive_acquired")

            async def _acquire_shared() -> None:
                events.append("shared_waiting")
                await LockHelper.acquire_shared_xact_lock(session_shared, identity)
                events.append("shared_acquired")

            shared_task = asyncio.create_task(_acquire_shared())
            await asyncio.sleep(0.08)
            assert not shared_task.done()
            assert events == ["exclusive_acquired", "shared_waiting"]

            events.append("exclusive_releasing")
            await session_excl.commit()

            await asyncio.wait_for(shared_task, timeout=3.0)
            assert events == [
                "exclusive_acquired",
                "shared_waiting",
                "exclusive_releasing",
                "shared_acquired",
            ]
            await session_shared.rollback()

    @pytest.mark.asyncio
    async def test_04_non_blocking_acquisition_returns_true_when_free_and_false_when_held(
        self, pg_engine: AsyncEngine
    ) -> None:
        """Verify non-blocking try_acquire_xact_lock returns True when free and False when held."""
        identity = LockHelper.make_model_id_identity(uuid.uuid4())
        factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as session_a, factory() as session_b:
            first = await LockHelper.try_acquire_xact_lock(session_a, identity)
            assert first.acquired is True

            second = await LockHelper.try_acquire_xact_lock(session_b, identity)
            assert second.acquired is False

            await session_a.rollback()

            third = await LockHelper.try_acquire_xact_lock(session_b, identity)
            assert third.acquired is True
            await session_b.rollback()

    @pytest.mark.asyncio
    async def test_05_transaction_locks_release_automatically_after_commit(
        self, pg_engine: AsyncEngine
    ) -> None:
        """Verify transaction-level locks release automatically upon session.commit()."""
        uid = uuid.uuid4()
        did = uuid.uuid4()
        identity = LockHelper.make_model_slot_identity(uid, did, "revenue", "lightgbm")
        factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as session_a, factory() as session_b:
            await LockHelper.acquire_exclusive_xact_lock(session_a, identity)
            assert (await LockHelper.try_acquire_xact_lock(session_b, identity)).acquired is False

            await session_a.commit()

            reacquired = await LockHelper.try_acquire_xact_lock(session_b, identity)
            assert reacquired.acquired is True
            await session_b.rollback()

    @pytest.mark.asyncio
    async def test_06_transaction_locks_release_automatically_after_rollback(
        self, pg_engine: AsyncEngine
    ) -> None:
        """Verify transaction-level locks release automatically upon session.rollback()."""
        uid = uuid.uuid4()
        did = uuid.uuid4()
        identity = LockHelper.make_idempotency_identity(uid, did, "idem-rollback-test")
        factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as session_a, factory() as session_b:
            await LockHelper.acquire_exclusive_xact_lock(session_a, identity)
            assert (await LockHelper.try_acquire_xact_lock(session_b, identity)).acquired is False

            await session_a.rollback()

            reacquired = await LockHelper.try_acquire_xact_lock(session_b, identity)
            assert reacquired.acquired is True
            await session_b.rollback()

    @pytest.mark.asyncio
    async def test_07_session_locks_remain_held_across_queries_without_open_transaction(
        self, pg_nullpool_engine: AsyncEngine, pg_engine: AsyncEngine
    ) -> None:
        """Verify session locks remain held across queries while backend state is 'idle' (AUTOCOMMIT)."""
        did = uuid.uuid4()
        rec_identity = LockHelper.make_reconciler_claim_identity(did)

        async with LockHelper.try_session_lock(
            rec_identity, engine=pg_nullpool_engine
        ) as handle:
            assert handle.acquired is True
            assert handle.is_held is True
            assert handle.connection is not None

            pid_res = await handle.connection.execute(text("SELECT pg_backend_pid()"))
            holder_pid = pid_res.scalar()

            for i in range(3):
                val = (await handle.connection.execute(text(f"SELECT {i}::int"))).scalar()
                assert val == i

            async with pg_engine.connect() as observer:
                state_res = await observer.execute(
                    text("SELECT state FROM pg_stat_activity WHERE pid = :pid"),
                    {"pid": holder_pid},
                )
                backend_state = state_res.scalar()
                assert backend_state == "idle"

                lock_res = await observer.execute(
                    text(
                        "SELECT count(*) FROM pg_locks "
                        "WHERE pid = :pid AND locktype = 'advisory' "
                        "AND classid = :ns AND objid = hashtext(:key) AND granted = true"
                    ),
                    {
                        "pid": holder_pid,
                        "ns": rec_identity.namespace_id,
                        "key": rec_identity.key_str,
                    },
                )
                assert lock_res.scalar() == 1

            async with LockHelper.try_session_lock(
                rec_identity, engine=pg_nullpool_engine
            ) as competing_handle:
                assert competing_handle.acquired is False

    @pytest.mark.asyncio
    async def test_08_explicit_unlock_releases_session_lock_immediately(
        self, pg_nullpool_engine: AsyncEngine
    ) -> None:
        """Verify explicit handle.release() or context exit releases the session lock immediately."""
        did = uuid.uuid4()
        rec_identity = LockHelper.make_reconciler_claim_identity(did)

        async with LockHelper.try_session_lock(
            rec_identity, engine=pg_nullpool_engine
        ) as handle_a:
            assert handle_a.acquired is True
            unlocked = await handle_a.release()
            assert unlocked is True
            assert handle_a.is_held is False

            async with LockHelper.try_session_lock(
                rec_identity, engine=pg_nullpool_engine
            ) as handle_b:
                assert handle_b.acquired is True

    @pytest.mark.asyncio
    async def test_09_session_connection_termination_releases_held_session_locks(
        self, pg_nullpool_engine: AsyncEngine, pg_engine: AsyncEngine
    ) -> None:
        """Verify PostgreSQL automatically releases session locks if the holding backend is terminated."""
        did = uuid.uuid4()
        rec_identity = LockHelper.make_reconciler_claim_identity(did)

        async with LockHelper.try_session_lock(
            rec_identity, engine=pg_nullpool_engine
        ) as handle_a:
            assert handle_a.acquired is True
            assert handle_a.connection is not None
            holder_pid = (
                await handle_a.connection.execute(text("SELECT pg_backend_pid()"))
            ).scalar()

            async with pg_engine.connect() as admin_conn:
                await admin_conn.execute(
                    text("SELECT pg_terminate_backend(:pid)"), {"pid": holder_pid}
                )

            await asyncio.sleep(0.05)

            async with LockHelper.try_session_lock(
                rec_identity, engine=pg_nullpool_engine
            ) as handle_b:
                assert handle_b.acquired is True

    @pytest.mark.asyncio
    async def test_10_separate_connections_observe_same_lock_identity_across_xact_and_session_apis(
        self, pg_engine: AsyncEngine, pg_nullpool_engine: AsyncEngine
    ) -> None:
        """Verify transaction-level and session-level locks map to the exact same PostgreSQL lock identity."""
        mid = uuid.uuid4()
        identity = LockHelper.make_model_id_identity(mid)
        factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as xact_session:
            await LockHelper.acquire_exclusive_xact_lock(xact_session, identity)

            async with LockHelper.try_session_lock(
                identity, engine=pg_nullpool_engine
            ) as session_probe:
                assert session_probe.acquired is False

            await xact_session.rollback()

        async with LockHelper.try_session_lock(
            identity, engine=pg_nullpool_engine
        ) as session_probe_after:
            assert session_probe_after.acquired is True

            async with factory() as xact_session_2:
                xact_probe = await LockHelper.try_acquire_xact_lock(xact_session_2, identity)
                assert xact_probe.acquired is False
                await xact_session_2.rollback()

    @pytest.mark.asyncio
    async def test_11_lock_acquisition_and_release_under_task_cancellation(
        self, pg_nullpool_engine: AsyncEngine
    ) -> None:
        """Verify cancelling a task holding or waiting on a session lock leaves zero leaked locks."""
        did = uuid.uuid4()
        rec_identity = LockHelper.make_reconciler_claim_identity(did)
        entered_event = asyncio.Event()

        async def _worker_holding_lock() -> None:
            async with LockHelper.try_session_lock(
                rec_identity, engine=pg_nullpool_engine
            ) as handle:
                assert handle.acquired is True
                entered_event.set()
                await asyncio.sleep(10.0)

        task = asyncio.create_task(_worker_holding_lock())
        await asyncio.wait_for(entered_event.wait(), timeout=3.0)

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        async with LockHelper.try_session_lock(
            rec_identity, engine=pg_nullpool_engine
        ) as next_handle:
            assert next_handle.acquired is True

    @pytest.mark.asyncio
    async def test_12_no_connection_with_active_session_lock_returns_to_general_pool(
        self, pg_engine: AsyncEngine, pg_nullpool_engine: AsyncEngine
    ) -> None:
        """Verify QueuePool engines are rejected for session locks and NullPool closes physical connections."""
        did = uuid.uuid4()
        rec_identity = LockHelper.make_reconciler_claim_identity(did)

        with pytest.raises(LockConfigurationError, match="NullPool"):
            async with LockHelper.try_session_lock(rec_identity, engine=pg_engine):
                pass

        # Also verify passing a connection checked out from a QueuePool engine is rejected
        async with pg_engine.connect() as pooled_conn:
            with pytest.raises(LockConfigurationError, match="NullPool"):
                async with LockHelper.try_session_lock(rec_identity, connection=pooled_conn):
                    pass

        async with LockHelper.try_session_lock(
            rec_identity, engine=pg_nullpool_engine
        ) as handle:
            assert handle.acquired is True
            assert handle.connection is not None
            pid = (await handle.connection.execute(text("SELECT pg_backend_pid()"))).scalar()

        async with pg_engine.connect() as observer:
            cnt = (
                await observer.execute(
                    text(
                        "SELECT count(*) FROM pg_locks "
                        "WHERE locktype = 'advisory' AND classid = :ns AND objid = hashtext(:key)"
                    ),
                    {"ns": rec_identity.namespace_id, "key": rec_identity.key_str},
                )
            ).scalar()
            assert cnt == 0
            assert pid is not None

    # -----------------------------------------------------------------------
    # Category A: Session-Level Hierarchy & Borrowed Connection Tests
    # -----------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_13_session_level_hierarchy_l4_then_l2_rejected_and_release_updates_tracking(
        self, pg_nullpool_engine: AsyncEngine, pg_engine: AsyncEngine
    ) -> None:
        """Verify Session L4 -> L2 on same connection is rejected, L4 stays held, and releasing L4 allows L2."""
        did = uuid.uuid4()
        mid = uuid.uuid4()
        l2 = LockHelper.make_dataset_identity(did)
        l4 = LockHelper.make_model_id_identity(mid)

        raw_conn = await pg_nullpool_engine.connect()
        conn = await raw_conn.execution_options(isolation_level="AUTOCOMMIT")
        try:
            pid = (await conn.execute(text("SELECT pg_backend_pid()"))).scalar()

            async with LockHelper.session_lock(
                l4, mode=LockMode.EXCLUSIVE, blocking=True, connection=conn
            ) as handle_l4:
                assert handle_l4.acquired is True
                assert handle_l4.owns_connection is False

                # Attempting Session Level 2 while holding Session Level 4 on `conn` must fail
                with pytest.raises(LockOrderViolationError, match="Lock order inversion detected"):
                    async with LockHelper.session_lock(
                        l2, mode=LockMode.SHARED, blocking=True, connection=handle_l4
                    ):
                        pass

                # Verify Level 4 remains held in pg_locks and Level 2 was never acquired
                async with pg_engine.connect() as observer:
                    l4_cnt = (
                        await observer.execute(
                            text(
                                "SELECT count(*) FROM pg_locks "
                                "WHERE pid = :pid AND locktype = 'advisory' "
                                "AND classid = :ns AND objid = hashtext(:key) AND granted = true"
                            ),
                            {"pid": pid, "ns": l4.namespace_id, "key": l4.key_str},
                        )
                    ).scalar()
                    l2_cnt = (
                        await observer.execute(
                            text(
                                "SELECT count(*) FROM pg_locks "
                                "WHERE pid = :pid AND locktype = 'advisory' "
                                "AND classid = :ns AND objid = hashtext(:key)"
                            ),
                            {"pid": pid, "ns": l2.namespace_id, "key": l2.key_str},
                        )
                    ).scalar()
                    assert l4_cnt == 1
                    assert l2_cnt == 0

                # Explicitly release Level 4 and verify tracking updates so Level 2 can now be acquired
                released = await handle_l4.release()
                assert released is True
                assert len(LockHelper.get_tracked_locks(conn)) == 0
                assert not conn.closed

                async with LockHelper.session_lock(
                    l2, mode=LockMode.EXCLUSIVE, blocking=True, connection=conn
                ) as handle_l2:
                    assert handle_l2.acquired is True
                    assert len(LockHelper.get_tracked_locks(conn)) == 1
                    assert LockHelper.get_tracked_locks(conn)[0].level == 2

            assert len(LockHelper.get_tracked_locks(conn)) == 0
        finally:
            await conn.close()

    @pytest.mark.asyncio
    async def test_14_session_level_l2_then_l3_same_pid_failed_try_exception_and_reentrant_unlock(
        self, pg_nullpool_engine: AsyncEngine, pg_engine: AsyncEngine
    ) -> None:
        """Verify Session L2 -> L3 on same PID, failed non-blocking, exception cleanup, and re-entrant unlock."""
        uid = uuid.uuid4()
        did = uuid.uuid4()
        mid = uuid.uuid4()
        l2 = LockHelper.make_dataset_identity(did)
        l3 = LockHelper.make_model_slot_identity(uid, did, "sales", "rf")
        l4 = LockHelper.make_model_id_identity(mid)

        # Hold Level 4 on an independent competitor connection to force non-blocking l4 failure
        async with LockHelper.session_lock(
            l4, mode=LockMode.EXCLUSIVE, blocking=True, engine=pg_nullpool_engine
        ) as competitor_l4:
            assert competitor_l4.acquired is True

            async with LockHelper.session_lock(
                l2, mode=LockMode.SHARED, blocking=True, engine=pg_nullpool_engine
            ) as handle_l2:
                assert handle_l2.acquired is True
                assert handle_l2.connection is not None
                holder_pid = (
                    await handle_l2.connection.execute(text("SELECT pg_backend_pid()"))
                ).scalar()

                # 1. Failed non-blocking acquisition of Level 4 must NOT register Level 4 as held
                async with LockHelper.try_session_lock(
                    l4, mode=LockMode.EXCLUSIVE, connection=handle_l2
                ) as failed_l4:
                    assert failed_l4.acquired is False
                    assert len(LockHelper.get_tracked_locks(handle_l2)) == 1

                # 2. Because failed Level 4 was not registered, acquiring Level 3 on handle_l2 succeeds!
                async with LockHelper.session_lock(
                    l3, mode=LockMode.EXCLUSIVE, blocking=True, connection=handle_l2
                ) as handle_l3:
                    assert handle_l3.acquired is True
                    assert handle_l3.owns_connection is False
                    assert len(LockHelper.get_tracked_locks(handle_l2)) == 2

                    # Both Level 2 and Level 3 are granted under the exact same PostgreSQL backend PID
                    async with pg_engine.connect() as observer:
                        both_cnt = (
                            await observer.execute(
                                text(
                                    "SELECT count(*) FROM pg_locks "
                                    "WHERE pid = :pid AND locktype = 'advisory' AND granted = true "
                                    "AND ((classid = :ns2 AND objid = hashtext(:k2)) "
                                    "  OR (classid = :ns3 AND objid = hashtext(:k3)))"
                                ),
                                {
                                    "pid": holder_pid,
                                    "ns2": l2.namespace_id,
                                    "k2": l2.key_str,
                                    "ns3": l3.namespace_id,
                                    "k3": l3.key_str,
                                },
                            )
                        ).scalar()
                        assert both_cnt == 2

                    # 3. Re-entrant acquisition of Level 3 on the same connection
                    async with LockHelper.session_lock(
                        l3, mode=LockMode.EXCLUSIVE, blocking=True, connection=handle_l2
                    ) as handle_l3_dup:
                        assert handle_l3_dup.acquired is True
                        assert len(LockHelper.get_tracked_locks(handle_l2)) == 3

                    # After handle_l3_dup exits, first handle_l3 is still tracked AND still held in pg_locks!
                    assert len(LockHelper.get_tracked_locks(handle_l2)) == 2
                    async with pg_engine.connect() as observer:
                        l3_still_held = (
                            await observer.execute(
                                text(
                                    "SELECT count(*) FROM pg_locks "
                                    "WHERE pid = :pid AND locktype = 'advisory' "
                                    "AND classid = :ns3 AND objid = hashtext(:k3) AND granted = true"
                                ),
                                {"pid": holder_pid, "ns3": l3.namespace_id, "k3": l3.key_str},
                            )
                        ).scalar()
                        assert l3_still_held == 1

                # 4. Exception inside child session_lock cleans up child lock while keeping handle_l2 open
                with pytest.raises(ValueError, match="child failure"):
                    async with LockHelper.session_lock(
                        l3, mode=LockMode.EXCLUSIVE, blocking=True, connection=handle_l2
                    ) as child_err_handle:
                        assert child_err_handle.is_held is True
                        assert len(LockHelper.get_tracked_locks(handle_l2)) == 2
                        raise ValueError("child failure")

                assert len(LockHelper.get_tracked_locks(handle_l2)) == 1
                assert handle_l2.is_held is True
                assert not handle_l2.connection.closed

    # -----------------------------------------------------------------------
    # Category B: Transaction-Level Hierarchy Live PostgreSQL Tests
    # -----------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_15_transaction_level_hierarchy_live_postgres(
        self, pg_engine: AsyncEngine
    ) -> None:
        """Verify Transaction L4 -> L2 rejection, L2 -> L3 success, failed try_lock, and commit/rollback reset."""
        uid = uuid.uuid4()
        did = uuid.uuid4()
        mid = uuid.uuid4()
        l2 = LockHelper.make_dataset_identity(did)
        l3 = LockHelper.make_model_slot_identity(uid, did, "margin", "xgb")
        l4 = LockHelper.make_model_id_identity(mid)

        factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as session_a, factory() as session_b:
            # Hold L4 in session_b so non-blocking L4 in session_a fails
            await LockHelper.acquire_exclusive_xact_lock(session_b, l4)

            # 1. Failed non-blocking L4 on session_a does not register L4
            failed_res = await LockHelper.try_acquire_xact_lock(session_a, l4)
            assert failed_res.acquired is False
            assert len(LockHelper.get_tracked_locks(session_a)) == 0

            # 2. Ascending L2 -> L3 on session_a succeeds
            await LockHelper.acquire_shared_xact_lock(session_a, l2)
            await LockHelper.acquire_exclusive_xact_lock(session_a, l3)
            assert len(LockHelper.get_tracked_locks(session_a)) == 2

            # 3. Release session_b's L4, acquire L4 on session_a, then verify L2_other is rejected
            await session_b.rollback()
            await LockHelper.acquire_exclusive_xact_lock(session_a, l4)
            assert len(LockHelper.get_tracked_locks(session_a)) == 3

            l2_other = LockHelper.make_dataset_identity(uuid.uuid4())
            with pytest.raises(LockOrderViolationError):
                await LockHelper.acquire_shared_xact_lock(session_a, l2_other)

            # 4. Commit clears tracking so a new transaction on session_a can acquire L2_other
            await session_a.commit()
            assert len(LockHelper.get_tracked_locks(session_a)) == 0

            await LockHelper.acquire_exclusive_xact_lock(session_a, l4)
            assert len(LockHelper.get_tracked_locks(session_a)) == 1

            # 5. Rollback also clears tracking
            await session_a.rollback()
            assert len(LockHelper.get_tracked_locks(session_a)) == 0

            res_l2_after = await LockHelper.acquire_shared_xact_lock(session_a, l2_other)
            assert res_l2_after.acquired is True
            await session_a.rollback()

    # -----------------------------------------------------------------------
    # Category C: SAVEPOINT (`begin_nested`) Lifecycle Tests
    # -----------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_16_savepoint_commit_and_rollback_preserve_outer_transaction_tracking(
        self, pg_engine: AsyncEngine
    ) -> None:
        """Verify nested SAVEPOINT completion and rollback do NOT clear outer transaction lock tracking."""
        uid = uuid.uuid4()
        did = uuid.uuid4()
        l1 = LockHelper.make_idempotency_identity(uid, did, "sp-idem-key")
        l2 = LockHelper.make_dataset_identity(did)
        l3 = LockHelper.make_model_slot_identity(uid, did, "target_col", "rf")

        factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)

        async with factory() as session:
            # 1. Acquire Level 2 in outer transaction
            await LockHelper.acquire_shared_xact_lock(session, l2)
            assert [e.level for e in LockHelper.get_tracked_locks(session)] == [2]

            # 2. Enter nested SAVEPOINT and complete it successfully
            async with session.begin_nested():
                await session.execute(text("SELECT 1"))

            # Outer Level 2 MUST still be tracked, and Level 1 MUST be rejected
            assert [e.level for e in LockHelper.get_tracked_locks(session)] == [2]
            with pytest.raises(LockOrderViolationError, match="Lock order inversion detected"):
                await LockHelper.acquire_exclusive_xact_lock(session, l1)

            # 3. Enter a second nested SAVEPOINT and roll it back explicitly
            async with session.begin_nested() as sp2:
                await session.execute(text("SELECT 2"))
                await sp2.rollback()

            # Outer Level 2 MUST still be tracked, and Level 1 MUST still be rejected
            assert [e.level for e in LockHelper.get_tracked_locks(session)] == [2]
            with pytest.raises(LockOrderViolationError, match="Lock order inversion detected"):
                await LockHelper.acquire_exclusive_xact_lock(session, l1)

            # Ascending Level 3 acquisition in outer transaction is allowed
            await LockHelper.acquire_exclusive_xact_lock(session, l3)
            assert [e.level for e in LockHelper.get_tracked_locks(session)] == [2, 3]

            # 4. Ending outer transaction clears tracking
            await session.rollback()
            assert len(LockHelper.get_tracked_locks(session)) == 0

            # Level 1 is now allowed in the next transaction
            res_l1 = await LockHelper.acquire_exclusive_xact_lock(session, l1)
            assert res_l1.acquired is True
            await session.rollback()

    # -----------------------------------------------------------------------
    # Category D: Direct `AsyncConnection` Lifecycle Tests
    # -----------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_17_direct_async_connection_transaction_lifecycle(
        self, pg_engine: AsyncEngine
    ) -> None:
        """Verify direct AsyncConnection transaction lock tracking clears on commit, rollback, and close."""
        uid = uuid.uuid4()
        did = uuid.uuid4()
        mid = uuid.uuid4()
        l1 = LockHelper.make_idempotency_identity(uid, did, "conn-direct-key")
        l2 = LockHelper.make_dataset_identity(did)
        l3 = LockHelper.make_model_slot_identity(uid, did, "churn", "catboost")
        l4 = LockHelper.make_model_id_identity(mid)

        conn = await pg_engine.connect()
        try:
            # 1. Direct acquisition on AsyncConnection records tracking and enforces hierarchy
            await LockHelper.acquire_exclusive_xact_lock(conn, l3)
            assert [e.level for e in LockHelper.get_tracked_locks(conn)] == [3]

            with pytest.raises(LockOrderViolationError):
                await LockHelper.acquire_shared_xact_lock(conn, l2)

            # 2. Commit on AsyncConnection clears transaction tracking
            await conn.commit()
            assert len(LockHelper.get_tracked_locks(conn)) == 0

            # New transaction on the same connection starts clean and can acquire Level 1 then Level 4
            await LockHelper.acquire_exclusive_xact_lock(conn, l1)
            await LockHelper.acquire_exclusive_xact_lock(conn, l4)
            assert [e.level for e in LockHelper.get_tracked_locks(conn)] == [1, 4]

            # 3. Rollback on AsyncConnection clears transaction tracking
            await conn.rollback()
            assert len(LockHelper.get_tracked_locks(conn)) == 0

            # Acquire Level 2 in a new transaction, then close the connection
            await LockHelper.acquire_shared_xact_lock(conn, l2)
            assert len(LockHelper.get_tracked_locks(conn)) == 1
        finally:
            # 4. Close clears tracking
            await conn.close()
            assert len(LockHelper.get_tracked_locks(conn)) == 0

    # -----------------------------------------------------------------------
    # Category E: Mixed-Scope (Session + Transaction) Hierarchy Tests
    # -----------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_18_mixed_scope_hierarchy_and_transaction_end_preservation(
        self, pg_nullpool_engine: AsyncEngine, pg_engine: AsyncEngine
    ) -> None:
        """Verify mixed-scope (Session + Transaction) hierarchy enforcement and transaction-end isolation."""
        uid = uuid.uuid4()
        did = uuid.uuid4()
        mid = uuid.uuid4()
        l1 = LockHelper.make_idempotency_identity(uid, did, "mixed-scope-key")
        l2 = LockHelper.make_dataset_identity(did)
        l3 = LockHelper.make_model_slot_identity(uid, did, "price", "lgbm")
        l4 = LockHelper.make_model_id_identity(mid)

        # 1. Session-level Level 4 followed by Transaction-level Level 2 on the same connection is rejected
        async with LockHelper.session_lock(
            l4, mode=LockMode.EXCLUSIVE, blocking=True, engine=pg_nullpool_engine
        ) as handle_s4:
            assert handle_s4.connection is not None
            with pytest.raises(LockOrderViolationError, match="Lock order inversion detected"):
                await LockHelper.acquire_shared_xact_lock(handle_s4.connection, l2)

        # 2. Transaction-level Level 4 followed by Session-level Level 2 on the same connection is rejected
        async with pg_nullpool_engine.connect() as conn:
            await LockHelper.acquire_exclusive_xact_lock(conn, l4)
            with pytest.raises(LockOrderViolationError, match="Lock order inversion detected"):
                async with LockHelper.session_lock(
                    l2, mode=LockMode.SHARED, blocking=True, connection=conn
                ):
                    pass
            await conn.rollback()

        # 3 & 4. Ascending Mixed-Scope (Session L2 -> Transaction L3) succeeds, and ending the
        # transaction clears Transaction L3 while preserving Session L2 in tracker and pg_locks!
        async with pg_nullpool_engine.connect() as conn:
            pid = (await conn.execute(text("SELECT pg_backend_pid()"))).scalar()
            await conn.commit()

            async with LockHelper.session_lock(
                l2, mode=LockMode.SHARED, blocking=True, connection=conn
            ) as handle_s2:
                assert handle_s2.acquired is True
                await LockHelper.acquire_exclusive_xact_lock(conn, l3)

                tracked = LockHelper.get_tracked_locks(conn)
                assert len(tracked) == 2
                assert [(e.scope, e.level) for e in tracked] == [
                    (LockScope.SESSION, 2),
                    (LockScope.TRANSACTION, 3),
                ]

                # End the transaction via rollback: Transaction L3 is cleared, Session L2 remains!
                await conn.rollback()

                tracked_after_tx = LockHelper.get_tracked_locks(conn)
                assert len(tracked_after_tx) == 1
                assert tracked_after_tx[0].scope == LockScope.SESSION
                assert tracked_after_tx[0].level == 2

                # Because Session L2 is still held on `conn`, attempting Transaction L1 is still rejected!
                with pytest.raises(LockOrderViolationError, match="Lock order inversion detected"):
                    await LockHelper.acquire_exclusive_xact_lock(conn, l1)

                # And PostgreSQL pg_locks confirms Session L2 is still granted on `pid`
                async with pg_engine.connect() as observer:
                    s2_cnt = (
                        await observer.execute(
                            text(
                                "SELECT count(*) FROM pg_locks "
                                "WHERE pid = :pid AND locktype = 'advisory' "
                                "AND classid = :ns2 AND objid = hashtext(:k2) AND granted = true"
                            ),
                            {"pid": pid, "ns2": l2.namespace_id, "k2": l2.key_str},
                        )
                    ).scalar()
                    assert s2_cnt == 1

            # After exiting handle_s2, Session L2 is released and tracker is empty
            await conn.commit()
            assert len(LockHelper.get_tracked_locks(conn)) == 0

    # -----------------------------------------------------------------------
    # Category F: Independent Physical Connection Isolation Tests
    # -----------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_19_independent_physical_connections_maintain_isolated_tracking(
        self, pg_nullpool_engine: AsyncEngine, pg_engine: AsyncEngine
    ) -> None:
        """Verify Connection A holding Level 4 never blocks Connection B from acquiring Level 2."""
        did = uuid.uuid4()
        mid = uuid.uuid4()
        l2 = LockHelper.make_dataset_identity(did)
        l4 = LockHelper.make_model_id_identity(mid)

        # 1. Session-level independent connections in the same coroutine/task
        async with LockHelper.session_lock(
            l4, mode=LockMode.EXCLUSIVE, blocking=True, engine=pg_nullpool_engine
        ) as handle_a:
            assert handle_a.acquired is True
            assert handle_a.connection is not None
            pid_a = (await handle_a.connection.execute(text("SELECT pg_backend_pid()"))).scalar()

            async with LockHelper.session_lock(
                l2, mode=LockMode.EXCLUSIVE, blocking=True, engine=pg_nullpool_engine
            ) as handle_b:
                assert handle_b.acquired is True
                assert handle_b.connection is not None
                pid_b = (
                    await handle_b.connection.execute(text("SELECT pg_backend_pid()"))
                ).scalar()

                # Verify distinct physical backend PIDs
                assert pid_a != pid_b
                assert [e.level for e in LockHelper.get_tracked_locks(handle_a)] == [4]
                assert [e.level for e in LockHelper.get_tracked_locks(handle_b)] == [2]

                # Releasing Connection A does not modify Connection B's tracking or lock
                await handle_a.release()
                assert len(LockHelper.get_tracked_locks(handle_a)) == 0
                assert [e.level for e in LockHelper.get_tracked_locks(handle_b)] == [2]

        # 2. Verify zero test-owned advisory locks remain in pg_locks after context exit
        async with pg_engine.connect() as observer:
            remaining = (
                await observer.execute(
                    text(
                        "SELECT count(*) FROM pg_locks "
                        "WHERE locktype = 'advisory' "
                        "AND ((classid = :ns2 AND objid = hashtext(:k2)) "
                        "  OR (classid = :ns4 AND objid = hashtext(:k4)))"
                    ),
                    {
                        "ns2": l2.namespace_id,
                        "k2": l2.key_str,
                        "ns4": l4.namespace_id,
                        "k4": l4.key_str,
                    },
                )
            ).scalar()
            assert remaining == 0
