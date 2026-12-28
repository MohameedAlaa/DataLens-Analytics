"""Deterministic cross-process concurrency and filesystem safety tests for ModelStorageEngine and ModelRegistry.

Phase 08 / Mission 02 Step 3.2 Final Reliability Verification.

Validates the mandatory invariant:
    A cleanup operation authorized for artifact generation G1 must NEVER delete
    generation G2, even if G2 is published at the same filesystem path after G1 was inspected.

Testing Methodology:
- Uses real, separate operating system processes via Python's `multiprocessing` library.
- Uses explicit inter-process synchronization barriers (`multiprocessing.Event`, `multiprocessing.Barrier`).
- Avoids sleep-based synchronization as the primary correctness mechanism.
"""

from __future__ import annotations

from collections import Counter
import multiprocessing as mp
import os
from pathlib import Path
import queue
import stat
import time
from typing import Any, List, Optional, Tuple
import uuid

import numpy as np
import pytest
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

try:
    from services.ml.model_storage import (
        ArtifactAlreadyExistsError,
        ArtifactIntegrityError,
        ArtifactNotFoundError,
        ModelStorageEngine,
        StorageSecurityError,
    )
except ImportError:
    from backend.services.ml.model_storage import (
        ArtifactAlreadyExistsError,
        ArtifactIntegrityError,
        ArtifactNotFoundError,
        ModelStorageEngine,
        StorageSecurityError,
    )


# ---------------------------------------------------------------------------
# Synchronization Constants & Top-Level Helpers (Picklable across OS processes)
# ---------------------------------------------------------------------------

# Workers wait at most _WORKER_SYNC_TIMEOUT for barriers/events.
# Parent join timeout exceeds worker sync timeout plus Windows spawn startup margin
# so timed-out workers fail with explicit internal errors rather than opaque join hangs.
_WORKER_SYNC_TIMEOUT: float = 15.0
_SPAWN_BOOT_MARGIN: float = 20.0
_PARENT_JOIN_TIMEOUT: float = _WORKER_SYNC_TIMEOUT + _SPAWN_BOOT_MARGIN


def _drain_queue_nonblocking(q: Any) -> List[Any]:
    """Drain any queued items without blocking for diagnostic reporting."""
    items: List[Any] = []
    while True:
        try:
            items.append(q.get_nowait())
        except queue.Empty:
            break
        except Exception as exc:
            items.append(f"<queue-drain-error: {exc!r}>")
            break
    return items


def _join_processes_with_diagnostics(
    proc_entries: List[Tuple[str, Any, Optional[Any]]],
    timeout: float = _PARENT_JOIN_TIMEOUT,
) -> None:
    """Join worker processes under a shared deadline and fail with diagnostics if hung or errored."""
    deadline = time.monotonic() + timeout
    failures: List[str] = []

    for name, proc, result_q in proc_entries:
        remaining = max(0.0, deadline - time.monotonic())
        proc.join(timeout=remaining)
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=2.0)
            if proc.is_alive():
                proc.kill()
                proc.join(timeout=2.0)
            drained = _drain_queue_nonblocking(result_q) if result_q is not None else []
            failures.append(
                f"{name}(pid={proc.pid}, alive=True after {timeout:.1f}s, "
                f"exitcode={proc.exitcode}, queued={drained!r})"
            )
        elif proc.exitcode != 0:
            drained = _drain_queue_nonblocking(result_q) if result_q is not None else []
            failures.append(
                f"{name}(pid={proc.pid}, exitcode={proc.exitcode}, queued={drained!r})"
            )

    if failures:
        raise AssertionError("Multiprocess worker failure: " + "; ".join(failures))


def make_picklable_test_pipeline(alpha: float = 1.0) -> Pipeline:
    """Create a minimal fitted DataLens-compliant Pipeline."""
    pipeline = Pipeline(
        [
            (
                "preprocessor",
                ColumnTransformer(
                    [("num", StandardScaler(), ["feature_1", "feature_2"])]
                ),
            ),
            ("estimator", Ridge(alpha=alpha, random_state=42)),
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


def _worker_stale_deletion_with_pause(
    storage_root: str,
    user_id: str,
    dataset_id: str,
    model_id: str,
    expected_checksum: str,
    event_verified: Any,
    event_can_resume: Any,
    result_q: Any,
) -> None:
    """Process A: inspects G1, pauses right after verification, then attempts deletion."""
    try:
        engine = ModelStorageEngine(Path(storage_root))

        def _pause_hook() -> None:
            # Signal to Process B that G1 checksum was verified and Process A is paused
            event_verified.set()
            # Wait for Process B to replace G1 with G2
            resumed = event_can_resume.wait(timeout=_WORKER_SYNC_TIMEOUT)
            if not resumed:
                raise TimeoutError("Process A timed out waiting for event_can_resume.")

        deleted = engine.delete_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=expected_checksum,
            _test_pause_after_verify=_pause_hook,
        )
        result_q.put(("success", deleted, os.getpid()))
    except Exception as exc:
        result_q.put(("error", str(exc), os.getpid()))


def _worker_stale_deletion_pause_before_unlink(
    storage_root: str,
    user_id: str,
    dataset_id: str,
    model_id: str,
    expected_checksum: str,
    event_verified_final_stat: Any,
    event_can_resume_unlink: Any,
    result_q: Any,
) -> None:
    """Process A (Critical Scenario):
    1. Verifies G1's inode, device, size, checksum, and final lstat/stat identity check.
    2. Pauses immediately AFTER the final lstat/stat identity verification and immediately BEFORE deletion syscall.
    3. Resumes and executes deletion after Process B has replaced G1 with G2 at the same path.
    """
    try:
        engine = ModelStorageEngine(Path(storage_root))

        def _pause_immediately_before_unlink() -> None:
            # Signal to Process B that Process A has passed the final lstat/stat check
            # and is poised immediately before the kernel deletion call.
            event_verified_final_stat.set()
            resumed = event_can_resume_unlink.wait(timeout=_WORKER_SYNC_TIMEOUT)
            if not resumed:
                raise TimeoutError("Process A timed out waiting for event_can_resume_unlink.")

        deleted = engine.delete_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=expected_checksum,
            _test_pause_before_unlink=_pause_immediately_before_unlink,
        )
        result_q.put(("success", deleted, os.getpid()))
    except Exception as exc:
        result_q.put(("error", str(exc), os.getpid()))


def _worker_replace_generation(
    storage_root: str,
    user_id: str,
    dataset_id: str,
    model_id: str,
    result_q: Any,
) -> None:
    """Process B: removes old artifact and publishes Generation 2 at the same model_id."""
    try:
        engine = ModelStorageEngine(Path(storage_root))
        pipeline_g2 = make_picklable_test_pipeline()

        # Supported lifecycle: delete existing slot and save new generation
        engine.delete_model(user_id=user_id, dataset_id=dataset_id, model_id=model_id)
        saved_meta = engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline_g2,
        )
        result_q.put(("success", saved_meta.sha256_checksum, os.getpid()))
    except Exception as exc:
        result_q.put(("error", str(exc), os.getpid()))


def _worker_concurrent_delete(
    storage_root: str,
    user_id: str,
    dataset_id: str,
    model_id: str,
    expected_checksum: str,
    barrier: Any,
    result_q: Any,
) -> None:
    """Worker racing to delete a model artifact at an inter-process barrier."""
    try:
        engine = ModelStorageEngine(Path(storage_root))
        barrier.wait(timeout=_WORKER_SYNC_TIMEOUT)
        deleted = engine.delete_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=expected_checksum,
        )
        result_q.put(("success", deleted, os.getpid()))
    except Exception as exc:
        result_q.put(("error", str(exc), os.getpid()))


def _worker_concurrent_publish(
    storage_root: str,
    user_id: str,
    dataset_id: str,
    model_id: str,
    barrier: Any,
    result_q: Any,
) -> None:
    """Worker racing to publish a model artifact at an inter-process barrier."""
    try:
        engine = ModelStorageEngine(Path(storage_root))
        pipeline = make_picklable_test_pipeline()
        barrier.wait(timeout=_WORKER_SYNC_TIMEOUT)
        meta = engine.save_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            model_object=pipeline,
        )
        result_q.put(("success", meta.sha256_checksum, os.getpid()))
    except ArtifactAlreadyExistsError as exc:
        result_q.put(("already_exists", str(exc), os.getpid()))
    except Exception as exc:
        result_q.put(("error", str(exc), os.getpid()))


def _worker_replace_same_size_generation(
    storage_root: str,
    user_id: str,
    dataset_id: str,
    model_id: str,
    g1_checksum: str,
    g1_size_bytes: int,
    result_q: Any,
) -> None:
    """Process B: removes G1 and publishes a genuine distinct G2 matching g1_size_bytes."""
    try:
        engine = ModelStorageEngine(Path(storage_root))
        engine.delete_model(user_id=user_id, dataset_id=dataset_id, model_id=model_id)

        # Same model as G1: only the random generation stamp differs, so sizes stay close to G1's.
        candidate_pipeline = make_picklable_test_pipeline(alpha=1.281)
        last_meta = None
        for _ in range(64):
            saved_meta = engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                model_object=candidate_pipeline,
            )
            last_meta = saved_meta
            if (
                saved_meta.size_bytes == g1_size_bytes
                and saved_meta.sha256_checksum != g1_checksum
            ):
                result_q.put(
                    (
                        "success",
                        saved_meta.sha256_checksum,
                        saved_meta.size_bytes,
                        os.getpid(),
                    )
                )
                return
            engine.delete_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=saved_meta.sha256_checksum,
            )

        raise RuntimeError(
            f"Unable to produce distinct G2 with exact size {g1_size_bytes} bytes "
            f"(last size={getattr(last_meta, 'size_bytes', None)})"
        )
    except Exception as exc:
        result_q.put(("error", str(exc), None, os.getpid()))


def _worker_delete_missing(
    storage_root: str,
    user_id: str,
    dataset_id: str,
    model_id: str,
    result_q: Any,
) -> None:
    """Worker deleting a missing model artifact."""
    try:
        engine = ModelStorageEngine(Path(storage_root))
        deleted = engine.delete_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=None,
        )
        result_q.put(("success", deleted, os.getpid()))
    except Exception as exc:
        result_q.put(("error", str(exc), os.getpid()))


def _worker_hang_during_delete(
    storage_root: str,
    user_id: str,
    dataset_id: str,
    model_id: str,
    expected_checksum: str,
    event_started: Any,
) -> None:
    """Worker simulating an abrupt process crash/kill midway through deletion."""
    engine = ModelStorageEngine(Path(storage_root))

    def _hang() -> None:
        event_started.set()
        time.sleep(30.0)

    engine.delete_model(
        user_id=user_id,
        dataset_id=dataset_id,
        model_id=model_id,
        expected_checksum=expected_checksum,
        _test_pause_after_verify=_hang,
    )


def _worker_pause_mid_preflock_read(
    storage_root: str,
    user_id: str,
    dataset_id: str,
    model_id: str,
    expected_checksum: str,
    event_mid_read: Any,
    event_resume_read: Any,
    result_q: Any,
) -> None:
    """Pause deterministically inside pre-flock _read_fd_sha256_posix after initial fstat."""
    orig_read = os.read
    pause_state = {"armed": False, "triggered": False}

    def _pausing_os_read(fd: int, n: int) -> bytes:
        if pause_state["armed"] and not pause_state["triggered"]:
            pause_state["triggered"] = True
            event_mid_read.set()
            resumed = event_resume_read.wait(timeout=_WORKER_SYNC_TIMEOUT)
            if not resumed:
                raise TimeoutError("Timed out waiting for event_resume_read.")
        return orig_read(fd, n)

    try:
        engine = ModelStorageEngine(Path(storage_root))
        orig_read_sha = engine._read_fd_sha256_posix

        def _wrapped_read_sha(fd: int, final_filename: str) -> Tuple[str, Any]:
            pause_state["armed"] = True
            try:
                return orig_read_sha(fd, final_filename)
            finally:
                pause_state["armed"] = False

        os.read = _pausing_os_read  # type: ignore[assignment]
        engine._read_fd_sha256_posix = _wrapped_read_sha  # type: ignore[method-assign]
        try:
            deleted = engine.delete_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=expected_checksum,
                _test_pause_before_unlink=lambda: None,
            )
            result_q.put(("success", deleted, os.getpid()))
        finally:
            os.read = orig_read  # type: ignore[assignment]
    except Exception as exc:
        result_q.put(("error", type(exc).__name__, str(exc), os.getpid()))


# ---------------------------------------------------------------------------
# Multiprocess Test Suite
# ---------------------------------------------------------------------------


class TestModelStorageCrossProcessReliability:
    """Tests executing real multi-process concurrency scenarios using separate OS processes."""

    @pytest.fixture
    def test_env(self, tmp_path: Path) -> Tuple[ModelStorageEngine, str, str, str]:
        engine = ModelStorageEngine(tmp_path / "models_storage")
        user_id = str(uuid.uuid4())
        dataset_id = str(uuid.uuid4())
        model_id = str(uuid.uuid4())
        return engine, user_id, dataset_id, model_id

    def test_01_cross_process_stale_deletion_prevented_when_generation_replaced(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Scenario 1 (Mandatory Invariant):
        1. Process A verifies G1 and pauses before deletion.
        2. Process B replaces G1 with G2 using the supported publication lifecycle.
        3. Process A resumes.
        4. Verify G2 remains intact and loadable.
        """
        engine, user_id, dataset_id, model_id = test_env
        storage_root_str = str(engine.storage_root)

        # 1. Publish Generation 1
        pipe1 = make_picklable_test_pipeline()
        m1 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipe1
        )
        g1_checksum = m1.sha256_checksum

        # Synchronization primitives
        ctx = mp.get_context("spawn")
        event_verified = ctx.Event()
        event_can_resume = ctx.Event()
        result_q_a = ctx.Queue()
        result_q_b = ctx.Queue()

        # 2. Start Process A (will verify G1 and pause at hook)
        proc_a = ctx.Process(
            target=_worker_stale_deletion_with_pause,
            args=(
                storage_root_str,
                user_id,
                dataset_id,
                model_id,
                g1_checksum,
                event_verified,
                event_can_resume,
                result_q_a,
            ),
        )
        proc_a.start()

        # 3. Wait until Process A confirms it has verified G1 and paused before deletion
        verified = event_verified.wait(timeout=_PARENT_JOIN_TIMEOUT)
        assert verified is True, "Process A failed to reach verification pause point."
        assert proc_a.pid != os.getpid(), "Process A must run in a separate OS process."

        # 4. Process B replaces G1 with G2 in a separate process
        proc_b = ctx.Process(
            target=_worker_replace_generation,
            args=(storage_root_str, user_id, dataset_id, model_id, result_q_b),
        )
        proc_b.start()
        _join_processes_with_diagnostics([("process_b", proc_b, result_q_b)])

        b_status, g2_checksum, proc_b_pid = result_q_b.get(timeout=2.0)
        assert b_status == "success"
        assert proc_b_pid != os.getpid() and proc_b_pid != proc_a.pid
        assert g2_checksum != g1_checksum, "Generation 2 must have distinct checksum."

        # Verify G2 is now on disk
        meta_on_disk = engine.get_artifact_metadata(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id
        )
        assert meta_on_disk.sha256_checksum == g2_checksum

        # 5. Signal Process A to resume and attempt its deletion
        event_can_resume.set()
        _join_processes_with_diagnostics([("process_a", proc_a, result_q_a)])

        a_status, a_deleted, proc_a_pid = result_q_a.get(timeout=2.0)
        assert a_status == "success"
        assert a_deleted is False, "Process A must skip deletion when newer generation occupies slot."

        # 6. INVARIANT CHECK: Generation 2 MUST remain completely intact on disk
        assert engine.artifact_exists(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id
        ) is True
        assert engine.verify_checksum(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=g2_checksum,
        ) is True

        loaded_g2 = engine.load_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=g2_checksum,
        )
        assert isinstance(loaded_g2, Pipeline)

    def test_02_cross_process_concurrent_deletion_and_registration(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Concurrent post-commit deletion (Process A) and new publication (Process B).

        Guarantees that regardless of arrival order, Generation 2 is never silently deleted.
        """
        engine, user_id, dataset_id, model_id = test_env
        storage_root_str = str(engine.storage_root)

        # Pre-seed Generation 1
        pipe = make_picklable_test_pipeline()
        m1 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipe
        )
        g1_checksum = m1.sha256_checksum

        ctx = mp.get_context("spawn")
        barrier = ctx.Barrier(2)
        q_a = ctx.Queue()
        q_b = ctx.Queue()

        # Process A: deletes G1
        proc_a = ctx.Process(
            target=_worker_concurrent_delete,
            args=(storage_root_str, user_id, dataset_id, model_id, g1_checksum, barrier, q_a),
        )
        # Process B: publishes new model (will either race after delete or see file exists)
        proc_b = ctx.Process(
            target=_worker_concurrent_publish,
            args=(storage_root_str, user_id, dataset_id, model_id, barrier, q_b),
        )

        proc_a.start()
        proc_b.start()
        _join_processes_with_diagnostics(
            [("process_a", proc_a, q_a), ("process_b", proc_b, q_b)]
        )

        res_a = q_a.get(timeout=2.0)
        res_b = q_b.get(timeout=2.0)

        assert res_a[0] == "success"
        # B either succeeded in publishing after A deleted G1, or was rejected because G1 still existed
        assert res_b[0] in ("success", "already_exists")

        # If B succeeded, B's artifact must be intact on disk
        if res_b[0] == "success":
            g2_checksum = res_b[1]
            assert engine.verify_checksum(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=model_id,
                expected_checksum=g2_checksum,
            ) is True

    def test_03_cross_process_reconciler_cleanup_racing_with_publication(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Reconciler cleanup from independent process racing with publication."""
        engine, user_id, dataset_id, model_id = test_env
        storage_root_str = str(engine.storage_root)

        pipe = make_picklable_test_pipeline()
        m1 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipe
        )
        g1_checksum = m1.sha256_checksum

        ctx = mp.get_context("spawn")
        barrier = ctx.Barrier(2)
        q_rec = ctx.Queue()
        q_pub = ctx.Queue()

        # Process A: Reconciler cleanup with expected_checksum=g1_checksum
        proc_rec = ctx.Process(
            target=_worker_concurrent_delete,
            args=(storage_root_str, user_id, dataset_id, model_id, g1_checksum, barrier, q_rec),
        )
        # Process B: Worker publication
        proc_pub = ctx.Process(
            target=_worker_concurrent_publish,
            args=(storage_root_str, user_id, dataset_id, model_id, barrier, q_pub),
        )

        proc_rec.start()
        proc_pub.start()
        _join_processes_with_diagnostics(
            [("reconciler", proc_rec, q_rec), ("publisher", proc_pub, q_pub)]
        )

    def test_04_cross_process_concurrent_deletion_attempts(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Four independent processes racing to delete the same model artifact generation."""
        engine, user_id, dataset_id, model_id = test_env
        storage_root_str = str(engine.storage_root)

        pipe = make_picklable_test_pipeline()
        m1 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipe
        )
        g1_checksum = m1.sha256_checksum

        num_procs = 4
        ctx = mp.get_context("spawn")
        barrier = ctx.Barrier(num_procs)
        result_q = ctx.Queue()

        procs = [
            ctx.Process(
                target=_worker_concurrent_delete,
                args=(storage_root_str, user_id, dataset_id, model_id, g1_checksum, barrier, result_q),
            )
            for _ in range(num_procs)
        ]
        for p in procs:
            p.start()
        _join_processes_with_diagnostics(
            [(f"concurrent_delete_{idx}", p, result_q) for idx, p in enumerate(procs)]
        )
        assert barrier.parties == num_procs

        results = []
        while not result_q.empty():
            results.append(result_q.get())

        errors = [res for res in results if res[0] == "error"]
        if errors:
            pytest.fail(f"Worker errors in test_04: {errors}")

        assert len(results) == num_procs
        success_deletions = [res for res in results if res[0] == "success" and res[1] is True]
        skipped_deletions = [res for res in results if res[0] == "success" and res[1] is False]

        # On POSIX, directory flock serializes deleters so strictly one wins; on Windows NTFS
        # handle-bound deletion shares the FCB cleanly across concurrent deleters of the same generation.
        if os.name == "posix":
            assert len(success_deletions) == 1
        else:
            assert len(success_deletions) >= 1
        assert len(success_deletions) + len(skipped_deletions) == num_procs
        assert engine.artifact_exists(user_id=user_id, dataset_id=dataset_id, model_id=model_id) is False

    def test_05_cross_process_missing_artifact_and_retry(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Multiple independent processes attempting to delete absent artifact return False safely."""
        engine, user_id, dataset_id, model_id = test_env
        storage_root_str = str(engine.storage_root)

        ctx = mp.get_context("spawn")
        q = ctx.Queue()

        p1 = ctx.Process(
            target=_worker_delete_missing,
            args=(storage_root_str, user_id, dataset_id, model_id, q),
        )
        p1.start()
        _join_processes_with_diagnostics([("p1_delete_missing", p1, q)])
        status, deleted, pid = q.get(timeout=2.0)
        assert status == "success"
        assert deleted is False

        # Retry in another process
        p2 = ctx.Process(
            target=_worker_delete_missing,
            args=(storage_root_str, user_id, dataset_id, model_id, q),
        )
        p2.start()
        _join_processes_with_diagnostics([("p2_delete_mismatch", p2, q)])
        status, deleted, pid = q.get(timeout=2.0)
        assert status == "success"
        assert deleted is False

    def test_06_process_termination_during_cleanup(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Process termination (SIGTERM / terminate) during cleanup leaves storage uncorrupted."""
        engine, user_id, dataset_id, model_id = test_env
        storage_root_str = str(engine.storage_root)

        pipe = make_picklable_test_pipeline()
        m1 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipe
        )
        g1_checksum = m1.sha256_checksum

        ctx = mp.get_context("spawn")
        event_started = ctx.Event()

        # Start Process A that will hang midway through deletion
        p_hang = ctx.Process(
            target=_worker_hang_during_delete,
            args=(storage_root_str, user_id, dataset_id, model_id, g1_checksum, event_started),
        )
        p_hang.start()

        started = event_started.wait(timeout=_PARENT_JOIN_TIMEOUT)
        assert started is True

        # Forcibly terminate Process A while in the middle of deletion hook
        p_hang.terminate()
        p_hang.join(timeout=5.0)

        # Process B starts after Process A's termination: can safely inspect and clean up storage
        # Retain explicit reference to clean_barrier across child execution (SemLock lifetime on Python 3.13)
        clean_barrier = ctx.Barrier(1)
        q_b = ctx.Queue()
        p_clean = ctx.Process(
            target=_worker_concurrent_delete,
            args=(storage_root_str, user_id, dataset_id, model_id, g1_checksum, clean_barrier, q_b),
        )
        p_clean.start()
        _join_processes_with_diagnostics([("p_clean", p_clean, q_b)])
        assert clean_barrier.parties == 1

        status, deleted, pid = q_b.get(timeout=2.0)
        assert status == "success"
        assert deleted is True
        assert engine.artifact_exists(user_id=user_id, dataset_id=dataset_id, model_id=model_id) is False

    def test_07_pause_after_final_lstat_immediately_before_unlink_preserves_g2(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Critical TOCTOU Closure Scenario:
        1. Process A verifies G1's inode, device, size, checksum, and final lstat/stat identity check.
        2. Process A pauses immediately AFTER the final lstat/stat identity verification
           and immediately BEFORE the deletion execution syscall.
        3. Process B replaces G1 with G2 at the exact same filesystem path (<model_id>.joblib).
        4. Process A resumes and executes the deletion.
        5. Verify that G2 survives intact, passes SHA-256 verification, and loads cleanly.
        """
        engine, user_id, dataset_id, model_id = test_env
        storage_root_str = str(engine.storage_root)

        # Step 0: Publish Generation 1 (G1)
        pipe_g1 = make_picklable_test_pipeline()
        meta_g1 = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipe_g1
        )
        g1_checksum = meta_g1.sha256_checksum
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"
        st_g1 = os.lstat(artifact_path)

        ctx = mp.get_context("spawn")
        event_verified_final_stat = ctx.Event()
        event_can_resume_unlink = ctx.Event()
        result_q_a = ctx.Queue()
        result_q_b = ctx.Queue()

        # Step 1 & 2: Process A verifies G1 (inode, dev, size, checksum, final lstat) and pauses right before deletion
        proc_a = ctx.Process(
            target=_worker_stale_deletion_pause_before_unlink,
            args=(
                storage_root_str,
                user_id,
                dataset_id,
                model_id,
                g1_checksum,
                event_verified_final_stat,
                event_can_resume_unlink,
                result_q_a,
            ),
        )
        proc_a.start()

        reached_pause = event_verified_final_stat.wait(timeout=_PARENT_JOIN_TIMEOUT)
        assert reached_pause is True, "Process A did not reach the pre-unlink pause boundary."
        assert proc_a.pid != os.getpid()

        # Step 3: Process B replaces G1 with G2 at the exact same path while Process A is paused after final lstat
        proc_b = ctx.Process(
            target=_worker_replace_generation,
            args=(storage_root_str, user_id, dataset_id, model_id, result_q_b),
        )
        proc_b.start()
        _join_processes_with_diagnostics([("process_b", proc_b, result_q_b)])

        b_status, g2_checksum, proc_b_pid = result_q_b.get(timeout=2.0)
        assert b_status == "success"
        assert g2_checksum != g1_checksum
        assert proc_b_pid != proc_a.pid

        # Note: on Linux overlayfs/ext4/tmpfs, deleting G1 and immediately saving G2 can
        # legitimately reuse G1's freed inode (st_ino == st_g1.st_ino). Assert real regular-file
        # occupancy and distinct SHA-256 checksum rather than assuming st_ino != st_g1.st_ino.
        st_g2_before_resume = os.lstat(artifact_path)
        assert stat.S_ISREG(st_g2_before_resume.st_mode)
        meta_before_resume = engine.get_artifact_metadata(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id
        )
        assert meta_before_resume.sha256_checksum == g2_checksum

        # Step 4: Resume Process A so it executes the deletion syscall
        event_can_resume_unlink.set()
        _join_processes_with_diagnostics([("process_a", proc_a, result_q_a)])

        a_status, a_deleted, proc_a_pid = result_q_a.get(timeout=2.0)
        assert proc_a_pid != os.getpid()
        assert a_status == "success", f"Process A returned error: {a_deleted}"
        assert a_deleted is False, (
            "Process A must report False when G1 was already unlinked/replaced by Process B."
        )

        # Step 5: Verify G2 survives intact with identical stat identity and verified SHA-256 digest
        assert engine.artifact_exists(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id
        ) is True, "CRITICAL TOCTOU FAILURE: Process A deleted Generation 2!"

        st_g2_after_resume = os.lstat(artifact_path)
        assert (
            st_g2_after_resume.st_dev,
            st_g2_after_resume.st_ino,
            st_g2_after_resume.st_size,
            st_g2_after_resume.st_mtime_ns,
        ) == (
            st_g2_before_resume.st_dev,
            st_g2_before_resume.st_ino,
            st_g2_before_resume.st_size,
            st_g2_before_resume.st_mtime_ns,
        )
        assert engine.verify_checksum(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=g2_checksum,
        ) is True

        loaded_g2 = engine.load_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=g2_checksum,
        )
        assert isinstance(loaded_g2, Pipeline)

    def test_08_cross_process_same_size_replacement_preserves_g2(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Cross-process ABA collision scenario:
        Process A inspects G1 and pauses right before acquiring deletion lock / unlinking.
        Process B deletes G1 and saves a genuine distinct G2 with the EXACT SAME byte size
        (often reusing the freed POSIX inode as well).
        Process A resumes and must refuse deletion and preserve G2 intact.
        """
        engine, user_id, dataset_id, _ = test_env
        storage_root_str = str(engine.storage_root)

        # save_model stamps a random UUID, so the compressed size varies by a few bytes per save.
        # Use a save with the most common size as G1, so Process B can reliably match it.
        pipe_g1 = make_picklable_test_pipeline(alpha=1.281)
        saves = [
            engine.save_model(
                user_id=user_id,
                dataset_id=dataset_id,
                model_id=str(uuid.uuid4()),
                model_object=pipe_g1,
            )
            for _ in range(32)
        ]
        common_size = Counter(m.size_bytes for m in saves).most_common(1)[0][0]
        meta_g1 = next(m for m in saves if m.size_bytes == common_size)
        model_id = meta_g1.model_id
        g1_checksum = meta_g1.sha256_checksum
        g1_size = meta_g1.size_bytes
        artifact_path = engine.storage_root / user_id / dataset_id / f"{model_id}.joblib"

        ctx = mp.get_context("spawn")
        event_verified_final_stat = ctx.Event()
        event_can_resume_unlink = ctx.Event()
        result_q_a = ctx.Queue()
        result_q_b = ctx.Queue()

        proc_a = ctx.Process(
            target=_worker_stale_deletion_pause_before_unlink,
            args=(
                storage_root_str,
                user_id,
                dataset_id,
                model_id,
                g1_checksum,
                event_verified_final_stat,
                event_can_resume_unlink,
                result_q_a,
            ),
        )
        proc_a.start()

        reached_pause = event_verified_final_stat.wait(timeout=_PARENT_JOIN_TIMEOUT)
        assert reached_pause is True, "Process A did not reach pre-unlink pause boundary."

        proc_b = ctx.Process(
            target=_worker_replace_same_size_generation,
            args=(
                storage_root_str,
                user_id,
                dataset_id,
                model_id,
                g1_checksum,
                g1_size,
                result_q_b,
            ),
        )
        proc_b.start()
        _join_processes_with_diagnostics([("process_b_same_size", proc_b, result_q_b)])

        b_status, g2_checksum, g2_size, proc_b_pid = result_q_b.get(timeout=2.0)
        assert b_status == "success", f"Process B failed: {g2_checksum}"
        assert g2_checksum != g1_checksum
        assert g2_size == g1_size
        assert proc_b_pid != proc_a.pid

        st_g2_before_resume = os.lstat(artifact_path)
        assert stat.S_ISREG(st_g2_before_resume.st_mode)
        assert st_g2_before_resume.st_size == g1_size

        event_can_resume_unlink.set()
        _join_processes_with_diagnostics([("process_a", proc_a, result_q_a)])

        a_status, a_deleted, _ = result_q_a.get(timeout=2.0)
        assert a_status == "success", f"Process A returned error: {a_deleted}"
        assert a_deleted is False

        assert engine.artifact_exists(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id
        ) is True
        assert engine.verify_checksum(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=g2_checksum,
        ) is True
        loaded_g2 = engine.load_model(
            user_id=user_id,
            dataset_id=dataset_id,
            model_id=model_id,
            expected_checksum=g2_checksum,
        )
        assert isinstance(loaded_g2, Pipeline)

    @pytest.mark.skipif(
        os.name != "posix",
        reason="Tests POSIX _delete_posix_dir_fd pre-flock checksum verification window.",
    )
    def test_09_deterministic_posix_preflock_concurrent_delete_and_tamper(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Deterministically distinguish concurrent unlink vs genuine content modification mid-read."""
        engine, user_id, dataset_id, model_id = test_env
        storage_root_str = str(engine.storage_root)
        ctx = mp.get_context("spawn")

        # Part A: Concurrent deletion executes quarantine rename + unlink while Process A
        # is parked mid-way through pre-flock _read_fd_sha256_posix -> must return False cleanly.
        pipe_a = make_picklable_test_pipeline(alpha=1.5)
        meta_a = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipe_a
        )
        event_mid_read_a = ctx.Event()
        event_resume_a = ctx.Event()
        q_a = ctx.Queue()

        proc_a = ctx.Process(
            target=_worker_pause_mid_preflock_read,
            args=(
                storage_root_str,
                user_id,
                dataset_id,
                model_id,
                meta_a.sha256_checksum,
                event_mid_read_a,
                event_resume_a,
                q_a,
            ),
        )
        proc_a.start()
        assert event_mid_read_a.wait(timeout=_PARENT_JOIN_TIMEOUT) is True

        # Process B deletes G1 via flock quarantine rename + unlink while Process A holds pre_fd open
        # Retain explicit reference to barrier_b across child execution (SemLock lifetime on Python 3.13)
        barrier_b = ctx.Barrier(1)
        q_b = ctx.Queue()
        proc_b = ctx.Process(
            target=_worker_concurrent_delete,
            args=(
                storage_root_str,
                user_id,
                dataset_id,
                model_id,
                meta_a.sha256_checksum,
                barrier_b,
                q_b,
            ),
        )
        proc_b.start()
        _join_processes_with_diagnostics([("concurrent_deleter_b", proc_b, q_b)])
        assert barrier_b.parties == 1
        b_res = q_b.get(timeout=2.0)
        assert b_res[0] == "success" and b_res[1] is True

        event_resume_a.set()
        _join_processes_with_diagnostics([("loser_a", proc_a, q_a)])
        a_res = q_a.get(timeout=2.0)
        assert a_res[0] == "success", f"Expected clean False, got: {a_res!r}"
        assert a_res[1] is False

        # Part B: Genuine content mutation while live inode stays at final_filename
        # MUST still raise ArtifactIntegrityError rather than returning False.
        model_id_b = str(uuid.uuid4())
        pipe_b = make_picklable_test_pipeline(alpha=2.5)
        meta_b = engine.save_model(
            user_id=user_id, dataset_id=dataset_id, model_id=model_id_b, model_object=pipe_b
        )
        artifact_path_b = engine.storage_root / user_id / dataset_id / f"{model_id_b}.joblib"
        event_mid_read_b = ctx.Event()
        event_resume_b = ctx.Event()
        q_tamper = ctx.Queue()

        proc_tamper = ctx.Process(
            target=_worker_pause_mid_preflock_read,
            args=(
                storage_root_str,
                user_id,
                dataset_id,
                model_id_b,
                meta_b.sha256_checksum,
                event_mid_read_b,
                event_resume_b,
                q_tamper,
            ),
        )
        proc_tamper.start()
        assert event_mid_read_b.wait(timeout=_PARENT_JOIN_TIMEOUT) is True

        # Mutate live file bytes in-place without unlinking
        with open(artifact_path_b, "r+b") as fh:
            fh.seek(0, os.SEEK_END)
            fh.write(b"TAMPERED_BYTES")
            fh.flush()

        event_resume_b.set()
        _join_processes_with_diagnostics([("tampered_reader", proc_tamper, q_tamper)])
        tamper_res = q_tamper.get(timeout=2.0)
        assert tamper_res[0] == "error"
        assert tamper_res[1] == ArtifactIntegrityError.__name__
        assert "concurrently modified during checksum verification" in tamper_res[2]

    def test_10_repeated_four_process_concurrent_deletion_rounds(
        self, test_env: Tuple[ModelStorageEngine, str, str, str]
    ) -> None:
        """Repeatedly barrier-synchronize 4 concurrent OS deleters across 5 rounds."""
        engine, user_id, dataset_id, _ = test_env
        storage_root_str = str(engine.storage_root)
        ctx = mp.get_context("spawn")
        num_procs = 4

        for round_idx in range(5):
            model_id = str(uuid.uuid4())
            pipe = make_picklable_test_pipeline(alpha=1.0 + round_idx * 0.25)
            meta = engine.save_model(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id, model_object=pipe
            )
            barrier = ctx.Barrier(num_procs)
            result_q = ctx.Queue()
            procs = [
                ctx.Process(
                    target=_worker_concurrent_delete,
                    args=(
                        storage_root_str,
                        user_id,
                        dataset_id,
                        model_id,
                        meta.sha256_checksum,
                        barrier,
                        result_q,
                    ),
                )
                for _ in range(num_procs)
            ]
            for p in procs:
                p.start()
            _join_processes_with_diagnostics(
                [(f"r{round_idx}_del_{idx}", p, result_q) for idx, p in enumerate(procs)]
            )

            results = [result_q.get(timeout=2.0) for _ in range(num_procs)]
            errors = [res for res in results if res[0] == "error"]
            assert not errors, f"Unexpected worker errors in round {round_idx}: {errors!r}"

            winners = [res for res in results if res[0] == "success" and res[1] is True]
            losers = [res for res in results if res[0] == "success" and res[1] is False]
            if os.name == "posix":
                assert len(winners) == 1
            else:
                assert len(winners) >= 1
            assert len(winners) + len(losers) == num_procs
            assert engine.artifact_exists(
                user_id=user_id, dataset_id=dataset_id, model_id=model_id
            ) is False



