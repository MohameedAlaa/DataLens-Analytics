"""Gate B.1 Comprehensive Deletion Lifecycle, Concurrency & Recovery Test Suite.

Covers all mandatory STLC Section 10.1–10.4 test scenarios using strictly isolated resources:
- Temporary DiskStorageEngine directory (tmp_path)
- Temporary ChromaVectorStore persistence directory (tmp_path)
- Temporary ModelStorageEngine root with real fitted sklearn Pipelines (tmp_path)
- Dedicated `datalens_test` PostgreSQL database (never `datalens_dev`), with
  guaranteed teardown of all created users, datasets, reports, jobs, ml_models,
  tombstones, and audit_logs rows.
- Deterministic asyncio/threading Event barriers (zero arbitrary sleeps).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List
from unittest.mock import MagicMock, patch

import httpx
import pandas as pd
import pytest
import pytest_asyncio
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import (
    _resolve_authoritative_indexing_status,
    app,
    get_dataset_manager,
    get_model_storage_engine,
    get_optional_db_session,
)
from api_helpers import _DATASET_CONTEXT_CACHE, build_dataset_context
from dataset_manager import (
    DatasetManager,
    DiskStorageEngine,
    apply_guarded_dataset_update,
)
from db.config import db_settings
from db.locks import LockHelper
from db.models.core import AuditLog, Conversation, Dataset, ProcessingJob, Report, ReportItem
from db.models.ml_model import DatasetStorageTombstone, MLModel
from db.models.user import User
from routes.auth import get_current_verified_user
from services.ai.rag.chunker import Chunk
from services.ai.rag.ingestion_pipeline import IngestionPipeline
from services.data.vector_store import ChromaVectorStore
from services.ml.model_storage import ModelStorageEngine
from services.ml.reconciler import ModelReconcilerWorker, ReconcilerConfig


def _resolve_test_db_url() -> str:
    explicit = os.getenv("DATABASE_TEST_URL")
    if explicit:
        if explicit.rstrip("/").lower().endswith("/datalens_dev"):
            raise RuntimeError("Refusing to run Gate B.1 tests against datalens_dev")
        return explicit
    if db_settings.async_url and "/" in db_settings.async_url:
        base = db_settings.async_url.rsplit("/", 1)[0]
        return f"{base}/datalens_test"
    return "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"


PG_TEST_URL = _resolve_test_db_url()


class _GateB1Tracker:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory
        self.user_ids: List[uuid.UUID] = []
        self.dataset_ids: List[uuid.UUID] = []
        self.report_ids: List[uuid.UUID] = []

    async def create_user(self, label: str = "gb1") -> User:
        uid = uuid.uuid4()
        user = User(
            id=uid,
            email=f"gateb1_{label}_{uid.hex[:10]}@test.datalens.local",
            password_hash="$2b$12$gateb1testdummyhash0000000000000000000000000000000000",
            is_verified=True,
            is_active=True,
            role="user",
        )
        async with self.factory() as db:
            db.add(user)
            await db.commit()
        self.user_ids.append(uid)
        return user

    async def create_dataset(
        self,
        user_id: uuid.UUID,
        filename: str,
        indexing_status: str = "PENDING",
    ) -> Dataset:
        did = uuid.uuid4()
        ds = Dataset(
            id=did,
            user_id=user_id,
            filename=filename,
            file_size_bytes=512,
            row_count=4,
            column_count=2,
            indexing_status=indexing_status,
        )
        async with self.factory() as db:
            db.add(ds)
            await db.commit()
        self.dataset_ids.append(did)
        return ds

    async def cleanup(self) -> None:
        async with self.factory() as db:
            if self.report_ids:
                await db.execute(delete(ReportItem).where(ReportItem.report_id.in_(self.report_ids)))
                await db.execute(delete(Report).where(Report.id.in_(self.report_ids)))
            if self.dataset_ids:
                str_ids = [str(d).lower() for d in self.dataset_ids]
                await db.execute(delete(AuditLog).where(AuditLog.entity_id.in_(str_ids)))
                await db.execute(delete(ProcessingJob).where(ProcessingJob.dataset_id.in_(self.dataset_ids)))
                await db.execute(delete(MLModel).where(MLModel.dataset_id.in_(self.dataset_ids)))
                await db.execute(delete(Dataset).where(Dataset.id.in_(self.dataset_ids)))
                await db.execute(
                    delete(DatasetStorageTombstone).where(DatasetStorageTombstone.dataset_id.in_(self.dataset_ids))
                )
            if self.user_ids:
                await db.execute(delete(AuditLog).where(AuditLog.user_id.in_(self.user_ids)))
                await db.execute(
                    delete(DatasetStorageTombstone).where(DatasetStorageTombstone.user_id.in_(self.user_ids))
                )
                await db.execute(delete(User).where(User.id.in_(self.user_ids)))
            await db.commit()


def _build_fitted_pipeline() -> Pipeline:
    df = pd.DataFrame(
        {
            "num": [1.0, 2.0, 3.0, 4.0],
            "cat": ["a", "b", "a", "b"],
        }
    )
    y = [0, 1, 0, 1]
    pre = ColumnTransformer(
        transformers=[
            ("num", StandardScaler(), ["num"]),
            ("cat", OneHotEncoder(handle_unknown="ignore"), ["cat"]),
        ]
    )
    pipe = Pipeline([("preprocessor", pre), ("estimator", LogisticRegression())])
    pipe.fit(df, y)
    return pipe


class _DeterministicEmbedder:
    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [[0.1, 0.2, 0.3] for _ in texts]


def _seed_dataset_assets(
    dm: DatasetManager,
    vs: ChromaVectorStore,
    *,
    user_id: uuid.UUID,
    dataset_id: uuid.UUID,
    filename: str = "sample.csv",
) -> pd.DataFrame:
    df = pd.DataFrame(
        {
            "category": ["North", "South", "East", "West"],
            "amount": [10.0, 20.0, 30.0, 40.0],
        }
    )
    dm.register_dataset(
        df=df,
        filename=filename,
        dataset_id=str(dataset_id),
        extra_meta={
            "columns": ["category", "amount"],
            "dtypes": {"category": "object", "amount": "float64"},
            "shape": [4, 2],
            "preview": df.to_dict(orient="records"),
            "filter_options": {"category": ["North", "South", "East", "West"]},
            "numeric_columns": ["amount"],
            "categorical_columns": ["category"],
            "date_columns": [],
        },
        user_id=str(user_id),
    )
    build_dataset_context(str(dataset_id), df, filename, user_id=str(user_id))
    vs.add_chunks(
        [
            Chunk(
                chunk_id=f"c_{dataset_id}",
                doc_id=f"d_{dataset_id}",
                text=f"Dataset {dataset_id} analytical chunk",
                metadata={
                    "dataset_id": str(dataset_id),
                    "user_id": str(user_id),
                    "row_start": 0,
                    "row_end": 4,
                },
            )
        ],
        [[0.1, 0.2, 0.3]],
        user_id=str(user_id),
    )
    return df


async def _wait_for_ungranted_advisory_lock_waiter(
    engine,
    *,
    classid: int,
    key_str: str,
    timeout: float = 4.0,
) -> int:
    """Deterministically await until a PostgreSQL backend blocks on Lock `classid`/`key_str`."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    sql = text(
        "SELECT pid FROM pg_locks "
        "WHERE locktype = 'advisory' AND granted = false AND classid = :cid "
        "  AND objid::bigint = ("
        "      CASE WHEN hashtext(:key_str) < 0 "
        "           THEN hashtext(:key_str)::bigint + 4294967296 "
        "           ELSE hashtext(:key_str)::bigint END"
        "  )"
    )
    while loop.time() < deadline:
        async with engine.connect() as conn:
            pid = (await conn.execute(sql, {"cid": classid, "key_str": key_str})).scalar_one_or_none()
            if pid is not None:
                return int(pid)
        await asyncio.sleep(0.02)
    raise TimeoutError(f"Timed out waiting for advisory lock waiter ({classid}, {key_str})")


@pytest_asyncio.fixture
async def gate_b1_env(tmp_path: Path):
    assert not PG_TEST_URL.rstrip("/").lower().endswith("/datalens_dev")
    engine = create_async_engine(PG_TEST_URL, echo=False, pool_size=6, max_overflow=4)
    async with engine.connect() as conn:
        db_name = (await conn.execute(text("SELECT current_database()"))).scalar_one()
        assert db_name == "datalens_test", f"Expected datalens_test, got {db_name}"

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tracker = _GateB1Tracker(factory)
    vs = ChromaVectorStore(
        collection_name=f"gateb1_vec_{uuid.uuid4().hex[:8]}",
        persist_directory=str(tmp_path / "chroma_db"),
    )
    disk_engine = DiskStorageEngine(storage_dir=str(tmp_path / "dataset_storage"))
    dm = DatasetManager(engine=disk_engine, vector_store=vs)
    model_storage = ModelStorageEngine(storage_root=tmp_path / "model_storage")

    try:
        yield engine, factory, tracker, dm, vs, model_storage, tmp_path
    finally:
        app.dependency_overrides.clear()
        await tracker.cleanup()
        await engine.dispose()


def _install_overrides(
    *,
    factory: async_sessionmaker[AsyncSession],
    dm: DatasetManager,
    model_storage: ModelStorageEngine,
    active_user_holder: List[User],
) -> None:
    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()

    app.dependency_overrides[get_optional_db_session] = _override_db
    app.dependency_overrides[get_dataset_manager] = lambda: dm
    app.dependency_overrides[get_model_storage_engine] = lambda: model_storage
    app.dependency_overrides[get_current_verified_user] = lambda: active_user_holder[0]


# ===========================================================================
# SECTION 10.1: DEF-OR-01 (Tombstone Authority, Ghost Prevention, Retry & Recovery)
# ===========================================================================


@pytest.mark.asyncio
async def test_def_or_01_ghost_visibility_recovery_isolation_and_exhaustion(gate_b1_env):
    """Covers all 10 Section 10.1 criteria against real endpoints, DiskStorage, Chroma, and PG."""
    _, factory, tracker, dm, vs, model_storage, tmp_path = gate_b1_env
    owner = await tracker.create_user("or01_owner")
    other = await tracker.create_user("or01_other")

    ds_normal = await tracker.create_dataset(owner.id, "sales.csv", indexing_status="READY")
    ds_fail_unlink = await tracker.create_dataset(owner.id, "sales.csv", indexing_status="READY")
    ds_sibling = await tracker.create_dataset(owner.id, "sales.csv", indexing_status="READY")
    ds_reconcile = await tracker.create_dataset(owner.id, "reconcile.csv", indexing_status="READY")
    ds_exhaust = await tracker.create_dataset(owner.id, "exhaust.csv", indexing_status="READY")

    for d in (ds_normal, ds_fail_unlink, ds_sibling, ds_reconcile, ds_exhaust):
        _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=d.id, filename=d.filename)

    active_user: List[User] = [owner]
    _install_overrides(factory=factory, dm=dm, model_storage=model_storage, active_user_holder=active_user)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Normal delete -> 200 completed, tombstone flags True, repeat -> 404
        r_ok = await client.delete(f"/datasets/{ds_normal.id}")
        assert r_ok.status_code == 200
        body_ok = r_ok.json()
        assert body_ok["cleanup_status"] == "completed"
        assert body_ok["cleanup_details"]["dataset_files_cleared"] is True
        assert body_ok["cleanup_details"]["vectors_cleared"] is True
        assert body_ok["cleanup_details"]["models_cleared"] is True
        assert body_ok["cleanup_details"]["cache_cleared"] is True
        assert (await client.delete(f"/datasets/{ds_normal.id}")).status_code == 404

        # 2. DB deletion committed, filesystem unlink fails -> 200 deferred_to_reconciler, files still on disk
        with patch.object(dm._engine, "delete", side_effect=OSError("Simulated EBUSY disk unlink failure")):
            r_deferred = await client.delete(f"/datasets/{ds_fail_unlink.id}")
        assert r_deferred.status_code == 200
        body_def = r_deferred.json()
        assert body_def["status"] == "success"
        assert body_def["cleanup_status"] == "deferred_to_reconciler"
        assert body_def["cleanup_details"]["dataset_files_cleared"] is False

        fail_dir = tmp_path / "dataset_storage" / str(owner.id)
        assert (fail_dir / f"{ds_fail_unlink.id}.parquet").is_file()
        assert (fail_dir / f"{ds_fail_unlink.id}.meta.json").is_file()

        # 3-5 & 7. Ghost visibility prevention even though physical files still sit on disk!
        r_list = await client.get("/datasets")
        assert r_list.status_code == 200
        listed_ids = {item["dataset_id"] for item in r_list.json()["datasets"]}
        assert str(ds_fail_unlink.id) not in listed_ids
        assert str(ds_normal.id) not in listed_ids
        assert str(ds_sibling.id) in listed_ids

        # Detail, profile, filter, stats, categories, chat MUST reject tombstoned zombie with 404
        assert (await client.get(f"/datasets/{ds_fail_unlink.id}")).status_code == 404
        assert (await client.get(f"/datasets/{ds_fail_unlink.id}/profile")).status_code == 404
        assert (
            await client.post("/filter", json={"dataset_id": str(ds_fail_unlink.id), "filters": {}})
        ).status_code == 404
        assert (await client.get(f"/stats/{ds_fail_unlink.id}")).status_code == 404
        assert (
            await client.get(f"/categories?dataset_id={ds_fail_unlink.id}&column=category")
        ).status_code == 404
        assert (
            await client.post(
                "/chat",
                json={"dataset_id": str(ds_fail_unlink.id), "question": "Summarize", "history": []},
            )
        ).status_code == 404

        # Sibling dataset with exact same filename 'sales.csv' stays healthy
        r_sib_det = await client.get(f"/datasets/{ds_sibling.id}")
        assert r_sib_det.status_code == 200
        assert r_sib_det.json()["filename"] == "sales.csv"
        assert (await client.get(f"/datasets/{ds_sibling.id}/profile")).status_code == 200

        # 8. Cross-tenant non-disclosure: User B gets 404 on active sibling AND tombstoned/deferred ds
        active_user[0] = other
        assert (await client.get(f"/datasets/{ds_sibling.id}")).status_code == 404
        assert (await client.delete(f"/datasets/{ds_sibling.id}")).status_code == 404
        assert (await client.get(f"/datasets/{ds_fail_unlink.id}")).status_code == 404
        assert (await client.delete(f"/datasets/{ds_fail_unlink.id}")).status_code == 404

        # 6. Owner repeated DELETE after partial failure recovers cleanup idempotently -> 200 already_deleted
        active_user[0] = owner
        r_retry = await client.delete(f"/datasets/{ds_fail_unlink.id}")
        assert r_retry.status_code == 200
        body_retry = r_retry.json()
        assert body_retry["status"] == "already_deleted"
        assert body_retry["cleanup_status"] == "completed"
        assert body_retry["cleanup_details"]["dataset_files_cleared"] is True
        assert not (fail_dir / f"{ds_fail_unlink.id}.parquet").exists()
        assert not (fail_dir / f"{ds_fail_unlink.id}.meta.json").exists()
        # Subsequent delete after recovery now returns 404 cleanly
        assert (await client.delete(f"/datasets/{ds_fail_unlink.id}")).status_code == 404

        # 9. Reconciler recovery after transient cleanup failure (unmodified protected ModelReconcilerWorker)
        with patch.object(dm._engine, "delete", side_effect=OSError("Transient unlink fault")):
            r_rec = await client.delete(f"/datasets/{ds_reconcile.id}")
        assert r_rec.status_code == 200
        assert r_rec.json()["cleanup_status"] == "deferred_to_reconciler"

        worker = ModelReconcilerWorker(
            storage_engine=model_storage,
            dataset_manager=dm,
            vector_store_getter=lambda: vs,
            session_factory=factory,
            config=ReconcilerConfig(
                enabled=True,
                max_retries=2,
                retry_base_backoff_seconds=0.0,
                retry_max_backoff_seconds=0.0,
                min_artifact_age_seconds=0.0,
            ),
        )
        # First transient failure during reconciliation preserves durable tombstone
        with patch.object(dm, "cleanup_dataset_files", side_effect=OSError("Still locked")):
            res_fail = await worker.process_tombstone(ds_reconcile.id)
        assert res_fail.retry_count == 1
        assert "Still locked" in (res_fail.last_error or "")

        # Next cycle clears remaining files and deletes tombstone cleanly
        res_ok = await worker.process_tombstone(ds_reconcile.id)
        assert res_ok.completed is True
        assert not (fail_dir / f"{ds_reconcile.id}.parquet").exists()

        # 10. Retry exhaustion: reconciler hits max_retries, sweep stops auto-retrying, repeat DELETE reports retry_exhausted=True
        with patch.object(dm._engine, "delete", side_effect=OSError("Persistent EBUSY")):
            r_exh_init = await client.delete(f"/datasets/{ds_exhaust.id}")
        assert r_exh_init.status_code == 200
        assert r_exh_init.json()["cleanup_status"] == "deferred_to_reconciler"

        # Simulate retry_count reaching max_retries (settings.reconciler_max_retries) via reconciler failures
        with patch.object(dm, "cleanup_dataset_files", side_effect=OSError("Persistent EBUSY")):
            for _ in range(worker.config.max_retries):
                await worker.process_tombstone(ds_exhaust.id)
        pending_after_exhaust = await worker._discover_pending_tombstones(factory, 50)
        assert ds_exhaust.id not in pending_after_exhaust
        # Also test API retry_exhausted flag at global settings.reconciler_max_retries threshold
        async with factory() as ex_db:
            ts_ex = (
                await ex_db.execute(
                    select(DatasetStorageTombstone).where(DatasetStorageTombstone.dataset_id == ds_exhaust.id)
                )
            ).scalar_one()
            from config import settings as app_settings
            ts_ex.retry_count = app_settings.reconciler_max_retries
            await ex_db.commit()

        # Repeated DELETE while failure persists reports retry_exhausted=True truthfully
        with patch.object(dm._engine, "delete", side_effect=OSError("Persistent EBUSY")):
            r_exh_retry = await client.delete(f"/datasets/{ds_exhaust.id}")
        assert r_exh_retry.status_code == 200
        exh_body = r_exh_retry.json()
        assert exh_body["status"] == "already_deleted"
        assert exh_body["cleanup_status"] == "deferred_to_reconciler"
        assert exh_body["cleanup_details"]["retry_exhausted"] is True

        # Once manual recovery unblocks storage, owner retry still completes cleanly
        r_exh_recover = await client.delete(f"/datasets/{ds_exhaust.id}")
        assert r_exh_recover.status_code == 200
        assert r_exh_recover.json()["cleanup_status"] == "completed"
        assert not (fail_dir / f"{ds_exhaust.id}.parquet").exists()


# ===========================================================================
# SECTION 10.2: DEF-OR-02 (Deterministic Barrier Concurrency & Zero Disk Resurrection)
# ===========================================================================


@pytest.mark.asyncio
async def test_def_or_02_all_8_concurrency_and_resurrection_barriers(gate_b1_env):
    """Covers all 8 Section 10.2 deterministic barrier cases with zero arbitrary sleeps."""
    engine, factory, tracker, dm, vs, model_storage, tmp_path = gate_b1_env
    owner = await tracker.create_user("or02_owner")

    active_user: List[User] = [owner]
    _install_overrides(factory=factory, dm=dm, model_storage=model_storage, active_user_holder=active_user)

    def _new_pipeline() -> IngestionPipeline:
        p = IngestionPipeline()
        p.embedding_service = _DeterministicEmbedder()
        p.vector_store = vs
        return p

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # ------------------------------------------------------------------
        # Case 1: Ingestion pending at barrier while DELETE commits & cleans
        # ------------------------------------------------------------------
        ds1 = await tracker.create_dataset(owner.id, "c1.csv", indexing_status="PENDING")
        df1 = _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds1.id, filename="c1.csv")
        ing_paused = asyncio.Event()
        ing_release = asyncio.Event()

        async def _case1_hook() -> None:
            ing_paused.set()
            await ing_release.wait()

        p1 = _new_pipeline()
        ing_task = asyncio.create_task(
            p1.run_ingestion_async(
                str(ds1.id), df1, "c1.csv", dm, user_id=str(owner.id),
                session_factory=factory, pre_persist_hook=_case1_hook,
            )
        )
        await asyncio.wait_for(ing_paused.wait(), timeout=5.0)
        r_del1 = await client.delete(f"/datasets/{ds1.id}")
        assert r_del1.status_code == 200
        assert r_del1.json()["cleanup_status"] == "completed"

        ing_release.set()
        ing_res1 = await asyncio.wait_for(ing_task, timeout=5.0)
        assert ing_res1["status"] == "aborted_deleted"
        u1_dir = tmp_path / "dataset_storage" / str(owner.id)
        assert not (u1_dir / f"{ds1.id}.parquet").exists()
        assert not (u1_dir / f"{ds1.id}.meta.json").exists()
        assert vs.count_vectors(str(ds1.id), user_id=str(owner.id)) == 0

        # ------------------------------------------------------------------
        # Case 2: Inverse ordering — write owns Lock 2001 SHARED first, DELETE waits
        # ------------------------------------------------------------------
        ds2 = await tracker.create_dataset(owner.id, "c2.csv", indexing_status="PENDING")
        _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds2.id, filename="c2.csv")
        write_holds_lock = asyncio.Event()
        release_write_lock = asyncio.Event()

        async def _hold_shared_hook() -> None:
            write_holds_lock.set()
            await release_write_lock.wait()

        lock_id2 = LockHelper.make_dataset_identity(ds2.id)
        writer_task = asyncio.create_task(
            apply_guarded_dataset_update(
                session_factory=factory,
                dataset_id=str(ds2.id),
                user_id=str(owner.id),
                dataset_manager=dm,
                metadata_updates={"indexing_status": "READY"},
                db_indexing_status="READY",
                pre_write_hook=_hold_shared_hook,
            )
        )
        await asyncio.wait_for(write_holds_lock.wait(), timeout=5.0)

        del_task = asyncio.create_task(client.delete(f"/datasets/{ds2.id}"))
        waiter_pid = await _wait_for_ungranted_advisory_lock_waiter(
            engine, classid=int(lock_id2.namespace), key_str=lock_id2.key_str
        )
        assert waiter_pid > 0

        release_write_lock.set()
        assert await asyncio.wait_for(writer_task, timeout=5.0) is True
        r_del2 = await asyncio.wait_for(del_task, timeout=5.0)
        assert r_del2.status_code == 200
        assert r_del2.json()["cleanup_status"] == "completed"
        assert not (u1_dir / f"{ds2.id}.parquet").exists()
        assert not (u1_dir / f"{ds2.id}.meta.json").exists()

        # ------------------------------------------------------------------
        # Case 3: Profile persistence races DELETE
        # ------------------------------------------------------------------
        ds3 = await tracker.create_dataset(owner.id, "c3.csv", indexing_status="READY")
        _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds3.id, filename="c3.csv")
        prof_entered = threading.Event()
        prof_release = threading.Event()
        from services.analytics.profiler import DataProfilerService
        orig_profile_fn = DataProfilerService.profile_dataset

        def _blocked_profile(df_arg, *, dataset_id: str, filename: str):
            res = orig_profile_fn(df_arg, dataset_id=dataset_id, filename=filename)
            prof_entered.set()
            assert prof_release.wait(timeout=5.0)
            return res

        with patch.object(DataProfilerService, "profile_dataset", side_effect=_blocked_profile):
            prof_task = asyncio.create_task(client.get(f"/datasets/{ds3.id}/profile"))
            await asyncio.to_thread(lambda: prof_entered.wait(timeout=5.0))
            r_del3 = await client.delete(f"/datasets/{ds3.id}")
            assert r_del3.status_code == 200
            prof_release.set()
            r_prof3 = await asyncio.wait_for(prof_task, timeout=5.0)

        assert r_prof3.status_code == 404
        assert not (u1_dir / f"{ds3.id}.parquet").exists()
        assert not (u1_dir / f"{ds3.id}.meta.json").exists()

        # ------------------------------------------------------------------
        # Case 4: Dataset detail enrichment persistence races DELETE
        # ------------------------------------------------------------------
        ds4 = await tracker.create_dataset(owner.id, "c4.csv", indexing_status="READY")
        df4 = pd.DataFrame({"x": [1, 2], "y": ["a", "b"]})
        # Register minimal metadata WITHOUT preview so detail endpoint triggers enrichment
        dm.register_dataset(df=df4, filename="c4.csv", dataset_id=str(ds4.id), user_id=str(owner.id))
        det_entered = asyncio.Event()
        det_release = asyncio.Event()

        import app as app_mod
        orig_guarded = app_mod.apply_guarded_dataset_update

        async def _barrier_guarded(**kwargs):
            det_entered.set()
            await det_release.wait()
            return await orig_guarded(**kwargs)

        with patch.object(app_mod, "apply_guarded_dataset_update", side_effect=_barrier_guarded):
            det_task = asyncio.create_task(client.get(f"/datasets/{ds4.id}"))
            await asyncio.wait_for(det_entered.wait(), timeout=5.0)
            r_del4 = await client.delete(f"/datasets/{ds4.id}")
            assert r_del4.status_code == 200
            det_release.set()
            r_det4 = await asyncio.wait_for(det_task, timeout=5.0)

        assert r_det4.status_code == 404
        assert not (u1_dir / f"{ds4.id}.parquet").exists()
        assert not (u1_dir / f"{ds4.id}.meta.json").exists()

        # ------------------------------------------------------------------
        # Case 5: Two concurrent writes (ingestion + profile) race DELETE simultaneously
        # ------------------------------------------------------------------
        ds5 = await tracker.create_dataset(owner.id, "c5.csv", indexing_status="PENDING")
        df5 = _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds5.id, filename="c5.csv")
        b5_ing = asyncio.Event()
        b5_prof = threading.Event()
        b5_rel_async = asyncio.Event()
        b5_rel_thread = threading.Event()

        async def _c5_ing_hook() -> None:
            b5_ing.set()
            await b5_rel_async.wait()

        def _c5_prof_fn(df_arg, *, dataset_id: str, filename: str):
            res = orig_profile_fn(df_arg, dataset_id=dataset_id, filename=filename)
            b5_prof.set()
            assert b5_rel_thread.wait(timeout=5.0)
            return res

        p5 = _new_pipeline()
        with patch.object(DataProfilerService, "profile_dataset", side_effect=_c5_prof_fn):
            t_ing5 = asyncio.create_task(
                p5.run_ingestion_async(
                    str(ds5.id), df5, "c5.csv", dm, user_id=str(owner.id),
                    session_factory=factory, pre_persist_hook=_c5_ing_hook,
                )
            )
            t_prof5 = asyncio.create_task(client.get(f"/datasets/{ds5.id}/profile"))
            await asyncio.wait_for(b5_ing.wait(), timeout=5.0)
            await asyncio.to_thread(lambda: b5_prof.wait(timeout=5.0))

            r_del5 = await client.delete(f"/datasets/{ds5.id}")
            assert r_del5.status_code == 200

            b5_rel_async.set()
            b5_rel_thread.set()
            res_ing5 = await asyncio.wait_for(t_ing5, timeout=5.0)
            res_prof5 = await asyncio.wait_for(t_prof5, timeout=5.0)

        assert res_ing5["status"] == "aborted_deleted"
        assert res_prof5.status_code == 404
        assert not (u1_dir / f"{ds5.id}.parquet").exists()
        assert not (u1_dir / f"{ds5.id}.meta.json").exists()
        assert vs.count_vectors(str(ds5.id), user_id=str(owner.id)) == 0

        # ------------------------------------------------------------------
        # Case 6: Repeated delayed writes attempt to restore tombstoned dataset
        # ------------------------------------------------------------------
        assert dm.update_indexing_status(str(ds5.id), "READY", user_id=str(owner.id)) is False
        assert dm.update_rag_metadata(str(ds5.id), {"chunk_count": 9}, user_id=str(owner.id)) is False
        assert dm.update_metadata_if_exists(str(ds5.id), {"k": "v"}, user_id=str(owner.id)) is False
        assert (
            await apply_guarded_dataset_update(
                session_factory=factory,
                dataset_id=str(ds5.id),
                user_id=str(owner.id),
                dataset_manager=dm,
                metadata_updates={"k": "v"},
                db_indexing_status="READY",
            )
        ) is False
        assert not (u1_dir / f"{ds5.id}.parquet").exists()
        assert not (u1_dir / f"{ds5.id}.meta.json").exists()

        # ------------------------------------------------------------------
        # Case 7: Unrelated Dataset B writes normally during Dataset A deletion
        # ------------------------------------------------------------------
        ds_a = await tracker.create_dataset(owner.id, "a.csv", indexing_status="READY")
        ds_b = await tracker.create_dataset(owner.id, "b.csv", indexing_status="PENDING")
        _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_a.id, filename="a.csv")
        df_b = _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_b.id, filename="b.csv")
        pb = _new_pipeline()
        del_a_task = asyncio.create_task(client.delete(f"/datasets/{ds_a.id}"))
        ing_b_task = asyncio.create_task(
            pb.run_ingestion_async(
                str(ds_b.id), df_b, "b.csv", dm, user_id=str(owner.id), session_factory=factory
            )
        )
        r_del_a, res_ing_b = await asyncio.gather(del_a_task, ing_b_task)
        assert r_del_a.status_code == 200
        assert res_ing_b["status"] == "ready"
        assert (u1_dir / f"{ds_b.id}.parquet").is_file()
        assert (u1_dir / f"{ds_b.id}.meta.json").is_file()

        # ------------------------------------------------------------------
        # Case 8: Ingestion attempts to start AFTER logical deletion (even with leftover disk files)
        # ------------------------------------------------------------------
        ds8 = await tracker.create_dataset(owner.id, "c8.csv", indexing_status="PENDING")
        df8 = _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds8.id, filename="c8.csv")
        with patch.object(dm._engine, "delete", side_effect=OSError("Leftover files on disk")):
            r_del8 = await client.delete(f"/datasets/{ds8.id}")
        assert r_del8.status_code == 200
        assert r_del8.json()["cleanup_status"] == "deferred_to_reconciler"

        p8 = _new_pipeline()
        res_ing8 = await p8.run_ingestion_async(
            str(ds8.id), df8, "c8.csv", dm, user_id=str(owner.id), session_factory=factory
        )
        assert res_ing8["status"] == "aborted_deleted"
        assert vs.count_vectors(str(ds8.id), user_id=str(owner.id)) == 0

    # Zero leaked PostgreSQL advisory locks at completion
    async with factory() as check_db:
        adv = (
            await check_db.execute(text("SELECT COUNT(*) FROM pg_locks WHERE locktype = 'advisory'"))
        ).scalar_one()
        assert int(adv) == 0


# ===========================================================================
# SECTION 10.3: DEF-OR-03 (Authoritative Indexing Status Lifecycle & Conflicts)
# ===========================================================================


@pytest.mark.asyncio
async def test_def_or_03_indexing_status_lifecycle_and_conflict_resolution(gate_b1_env):
    """Covers PENDING -> PROCESSING -> READY / FAILED, missing/corrupt metadata, legacy & conflict cases."""
    _, factory, tracker, dm, vs, model_storage, tmp_path = gate_b1_env
    owner = await tracker.create_user("or03_owner")
    active_user: List[User] = [owner]
    _install_overrides(factory=factory, dm=dm, model_storage=model_storage, active_user_holder=active_user)

    ds_life = await tracker.create_dataset(owner.id, "life.csv", indexing_status="PENDING")
    df_life = _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_life.id, filename="life.csv")

    ds_fail = await tracker.create_dataset(owner.id, "fail.csv", indexing_status="PENDING")
    df_fail = _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_fail.id, filename="fail.csv")

    ds_missing_meta = await tracker.create_dataset(owner.id, "nometa.csv", indexing_status="READY")
    ds_corrupt_meta = await tracker.create_dataset(owner.id, "corrupt.csv", indexing_status="FAILED")
    _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_corrupt_meta.id, filename="corrupt.csv")
    corrupt_meta_path = tmp_path / "dataset_storage" / str(owner.id) / f"{ds_corrupt_meta.id}.meta.json"
    corrupt_meta_path.write_text("{corrupt-json", encoding="utf-8")

    ds_conflict = await tracker.create_dataset(owner.id, "conflict.csv", indexing_status="READY")
    _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_conflict.id, filename="conflict.csv")
    assert dm.update_indexing_status(str(ds_conflict.id), "PENDING", user_id=str(owner.id)) is True

    # Helper contract tests for missing DB status (legacy NULL) and explicit conflict matrix
    assert _resolve_authoritative_indexing_status(None, {"indexing_status": "PROCESSING"}, db_authoritative=True) == "PROCESSING"
    assert _resolve_authoritative_indexing_status(None, {}, db_authoritative=True) == "READY"
    assert _resolve_authoritative_indexing_status("READY", {"indexing_status": "PENDING"}, db_authoritative=True) == "READY"
    assert _resolve_authoritative_indexing_status("FAILED", {"indexing_status": "READY"}, db_authoritative=True) == "FAILED"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Initial PENDING reflected accurately
        r0 = await client.get("/datasets")
        by_id0 = {x["dataset_id"]: x for x in r0.json()["datasets"]}
        assert by_id0[str(ds_life.id)]["indexing_status"] == "PENDING"
        assert by_id0[str(ds_missing_meta.id)]["indexing_status"] == "READY"
        assert by_id0[str(ds_corrupt_meta.id)]["indexing_status"] == "FAILED"
        assert by_id0[str(ds_conflict.id)]["indexing_status"] == "READY"

        # Capture PROCESSING mid-flight via barrier, then READY on completion
        mid_proc = asyncio.Event()
        rel_proc = asyncio.Event()

        async def _mid_hook() -> None:
            mid_proc.set()
            await rel_proc.wait()

        p_ok = IngestionPipeline()
        p_ok.embedding_service = _DeterministicEmbedder()
        p_ok.vector_store = vs
        t_life = asyncio.create_task(
            p_ok.run_ingestion_async(
                str(ds_life.id), df_life, "life.csv", dm, user_id=str(owner.id),
                session_factory=factory, pre_persist_hook=_mid_hook,
            )
        )
        await asyncio.wait_for(mid_proc.wait(), timeout=5.0)
        by_id_proc = {x["dataset_id"]: x for x in (await client.get("/datasets")).json()["datasets"]}
        assert by_id_proc[str(ds_life.id)]["indexing_status"] == "PROCESSING"
        rel_proc.set()
        res_life = await asyncio.wait_for(t_life, timeout=5.0)
        assert res_life["status"] == "ready"

        by_id_ready = {x["dataset_id"]: x for x in (await client.get("/datasets")).json()["datasets"]}
        assert by_id_ready[str(ds_life.id)]["indexing_status"] == "READY"
        assert (await client.get(f"/datasets/{ds_life.id}")).json()["indexing_status"] == "READY"

        # Ingestion failure transitions PostgreSQL & listing to FAILED
        class _BoomEmbedder:
            def embed_documents(self, texts: List[str]):
                raise RuntimeError("Simulated embedding outage")

        p_fail = IngestionPipeline()
        p_fail.embedding_service = _BoomEmbedder()
        p_fail.vector_store = vs
        res_fail = await p_fail.run_ingestion_async(
            str(ds_fail.id), df_fail, "fail.csv", dm, user_id=str(owner.id), session_factory=factory
        )
        assert res_fail["status"] == "failed"
        by_id_fail = {x["dataset_id"]: x for x in (await client.get("/datasets")).json()["datasets"]}
        assert by_id_fail[str(ds_fail.id)]["indexing_status"] == "FAILED"


# ===========================================================================
# SECTION 10.4: DEF-OR-04 (Truthful ML Artifact & Multi-Resource Cleanup Status)
# ===========================================================================


@pytest.mark.asyncio
async def test_def_or_04_truthful_ml_cleanup_status_matrix(gate_b1_env):
    """Verify cleanup_status never reports completed while any exclusive resource remains."""
    _, factory, tracker, dm, vs, model_storage, _ = gate_b1_env
    owner = await tracker.create_user("or04_owner")
    active_user: List[User] = [owner]
    _install_overrides(factory=factory, dm=dm, model_storage=model_storage, active_user_holder=active_user)

    pipe = _build_fitted_pipeline()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Case A: All 4 resources present (source + vectors + real .joblib ML artifact + cache) -> ALL cleaned -> completed
        ds_all_ok = await tracker.create_dataset(owner.id, "ml_ok.csv", indexing_status="READY")
        _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_all_ok.id, filename="ml_ok.csv")
        model_id_ok = uuid.uuid4()
        model_storage.save_model(
            user_id=owner.id,
            dataset_id=ds_all_ok.id,
            model_id=model_id_ok,
            model_object=pipe,
        )
        assert len(model_storage.list_dataset_artifacts(user_id=owner.id, dataset_id=ds_all_ok.id)) == 1

        r_all = await client.delete(f"/datasets/{ds_all_ok.id}")
        assert r_all.status_code == 200
        b_all = r_all.json()
        assert b_all["cleanup_status"] == "completed"
        assert b_all["cleanup_details"]["models_cleared"] is True
        assert model_storage.list_dataset_artifacts(user_id=owner.id, dataset_id=ds_all_ok.id) == []

        # Case B: ML artifact deletion fails while disk & vectors succeed -> MUST be deferred_to_reconciler (models_cleared=False)
        ds_ml_fail = await tracker.create_dataset(owner.id, "ml_fail.csv", indexing_status="READY")
        _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_ml_fail.id, filename="ml_fail.csv")
        model_id_fail = uuid.uuid4()
        model_storage.save_model(
            user_id=owner.id,
            dataset_id=ds_ml_fail.id,
            model_id=model_id_fail,
            model_object=pipe,
        )

        with patch.object(
            model_storage,
            "delete_dataset_models_directory",
            side_effect=RuntimeError("Simulated ML directory unlink EACCES"),
        ):
            r_ml_fail = await client.delete(f"/datasets/{ds_ml_fail.id}")
        assert r_ml_fail.status_code == 200
        b_ml = r_ml_fail.json()
        assert b_ml["cleanup_status"] == "deferred_to_reconciler"
        assert b_ml["cleanup_details"]["models_cleared"] is False
        assert b_ml["cleanup_details"]["dataset_files_cleared"] is True
        assert b_ml["cleanup_details"]["vectors_cleared"] is True
        assert len(model_storage.list_dataset_artifacts(user_id=owner.id, dataset_id=ds_ml_fail.id)) == 1

        # Verify tombstone in DB accurately records models_cleared=False, dataset_files_cleared=True
        async with factory() as check_db:
            ts = (
                await check_db.execute(
                    select(DatasetStorageTombstone).where(DatasetStorageTombstone.dataset_id == ds_ml_fail.id)
                )
            ).scalar_one()
            assert ts.models_cleared is False
            assert ts.dataset_files_cleared is True
            assert ts.vectors_cleared is True

        # Retry DELETE cleanly clears remaining .joblib artifact and promotes to completed
        r_ml_retry = await client.delete(f"/datasets/{ds_ml_fail.id}")
        assert r_ml_retry.status_code == 200
        assert r_ml_retry.json()["status"] == "already_deleted"
        assert r_ml_retry.json()["cleanup_status"] == "completed"
        assert r_ml_retry.json()["cleanup_details"]["models_cleared"] is True
        assert model_storage.list_dataset_artifacts(user_id=owner.id, dataset_id=ds_ml_fail.id) == []

        # Case C: Chroma vector deletion returns False while disk & ML succeed -> deferred_to_reconciler
        ds_vec_fail = await tracker.create_dataset(owner.id, "vec_fail.csv", indexing_status="READY")
        _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_vec_fail.id, filename="vec_fail.csv")
        model_storage.save_model(
            user_id=owner.id,
            dataset_id=ds_vec_fail.id,
            model_id=uuid.uuid4(),
            model_object=pipe,
        )
        with patch.object(vs, "delete_dataset", return_value=False):
            r_vec = await client.delete(f"/datasets/{ds_vec_fail.id}")
        assert r_vec.status_code == 200
        assert r_vec.json()["cleanup_status"] == "deferred_to_reconciler"
        assert r_vec.json()["cleanup_details"]["vectors_cleared"] is False
        assert r_vec.json()["cleanup_details"]["models_cleared"] is True
        assert r_vec.json()["cleanup_details"]["dataset_files_cleared"] is True

        # Case D: Source disk deletion fails while ML & vectors succeed -> deferred_to_reconciler
        ds_disk_fail = await tracker.create_dataset(owner.id, "disk_fail.csv", indexing_status="READY")
        _seed_dataset_assets(dm, vs, user_id=owner.id, dataset_id=ds_disk_fail.id, filename="disk_fail.csv")
        model_storage.save_model(
            user_id=owner.id,
            dataset_id=ds_disk_fail.id,
            model_id=uuid.uuid4(),
            model_object=pipe,
        )
        with patch.object(dm._engine, "delete", side_effect=OSError("Disk unlink fault")):
            r_disk = await client.delete(f"/datasets/{ds_disk_fail.id}")
        assert r_disk.status_code == 200
        assert r_disk.json()["cleanup_status"] == "deferred_to_reconciler"
        assert r_disk.json()["cleanup_details"]["dataset_files_cleared"] is False
        assert r_disk.json()["cleanup_details"]["models_cleared"] is True
        assert r_disk.json()["cleanup_details"]["vectors_cleared"] is True
