"""Phase B Backend Dataset Permanent Deletion & Lifecycle Integrity Suite.

Covers all 14 Section 24.2 backend scenarios using strictly isolated resources:
- Temporary disk storage root (tmp_path)
- Temporary ChromaVectorStore persistence directory (tmp_path)
- Dedicated `datalens_test` PostgreSQL database (never `datalens_dev`), with
  guaranteed teardown of all created users, datasets, reports, tombstones,
  and audit_logs rows.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List
from unittest.mock import MagicMock, patch

import httpx
import pandas as pd
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import app, get_dataset_manager, get_optional_db_session
from api_helpers import _DATASET_CONTEXT_CACHE, build_dataset_context
from dataset_manager import DatasetManager, DiskStorageEngine, StorageSecurityError
from db.config import db_settings
from db.models.core import AuditLog, Conversation, Dataset, Message, ProcessingJob, Report, ReportItem
from db.models.ml_model import DatasetStorageTombstone, MLModel
from db.models.user import User
from routes.auth import get_current_verified_user
from services.ai.rag.chunker import Chunk
from services.ai.rag.ingestion_pipeline import IngestionPipeline
from services.data.vector_store import ChromaVectorStore


def _resolve_test_db_url() -> str:
    explicit = os.getenv("DATABASE_TEST_URL")
    if explicit:
        if explicit.rstrip("/").lower().endswith("/datalens_dev"):
            raise RuntimeError("Refusing to run Phase B deletion tests against datalens_dev")
        return explicit
    if db_settings.async_url and "/" in db_settings.async_url:
        base = db_settings.async_url.rsplit("/", 1)[0]
        return f"{base}/datalens_test"
    return "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test"


PG_TEST_URL = _resolve_test_db_url()


class _PhaseBTracker:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory
        self.user_ids: List[uuid.UUID] = []
        self.dataset_ids: List[uuid.UUID] = []
        self.report_ids: List[uuid.UUID] = []

    async def create_user(self, label: str = "pb") -> User:
        uid = uuid.uuid4()
        user = User(
            id=uid,
            email=f"phaseb_{label}_{uid.hex[:10]}@test.datalens.local",
            password_hash="$2b$12$phasebtestdummyhash0000000000000000000000000000000000",
            is_verified=True,
            is_active=True,
            role="user",
        )
        async with self.factory() as db:
            db.add(user)
            await db.commit()
        self.user_ids.append(uid)
        return user

    async def create_dataset(self, user_id: uuid.UUID, filename: str, indexing_status: str = "READY") -> Dataset:
        did = uuid.uuid4()
        ds = Dataset(
            id=did,
            user_id=user_id,
            filename=filename,
            file_size_bytes=512,
            row_count=20,
            column_count=3,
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
                await db.execute(delete(DatasetStorageTombstone).where(DatasetStorageTombstone.user_id.in_(self.user_ids)))
                await db.execute(delete(User).where(User.id.in_(self.user_ids)))
            await db.commit()


@pytest_asyncio.fixture
async def isolated_pg_env(tmp_path: Path):
    assert not PG_TEST_URL.rstrip("/").lower().endswith("/datalens_dev")
    engine = create_async_engine(PG_TEST_URL, echo=False, pool_size=4, max_overflow=2)
    async with engine.connect() as conn:
        db_name = (await conn.execute(text("SELECT current_database()"))).scalar_one()
        assert db_name == "datalens_test", f"Expected datalens_test, got {db_name}"

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tracker = _PhaseBTracker(factory)
    vector_store = ChromaVectorStore(
        collection_name=f"phaseb_vec_{uuid.uuid4().hex[:8]}",
        persist_directory=str(tmp_path / "chroma_db"),
    )
    disk_engine = DiskStorageEngine(storage_dir=str(tmp_path / "dataset_storage"))
    dm = DatasetManager(engine=disk_engine, vector_store=vector_store)

    try:
        yield engine, factory, tracker, dm, vector_store, tmp_path
    finally:
        await tracker.cleanup()
        await engine.dispose()


@pytest.mark.asyncio
async def test_phase_b_full_http_deletion_cascades_preserves_reports_and_disambiguates_duplicates(isolated_pg_env):
    """Verify own delete, /api/datasets alias, cross-user 404, unknown/invalid UUID 404,
    duplicate filename exact-ID deletion, DB cascades, Reports SET NULL preservation,
    AuditLog creation, disk purge, ChromaDB isolation, and repeated delete 404.
    """
    _, factory, tracker, dm, vs, tmp_path = isolated_pg_env
    owner = await tracker.create_user("owner")
    other = await tracker.create_user("other")

    ds_dup_1 = await tracker.create_dataset(owner.id, "sales_report.csv", indexing_status="READY")
    ds_dup_2 = await tracker.create_dataset(owner.id, "sales_report.csv", indexing_status="PROCESSING")
    ds_other = await tracker.create_dataset(other.id, "sales_report.csv", indexing_status="READY")

    # Populate related DB rows for ds_dup_1
    report_id = uuid.uuid4()
    tracker.report_ids.append(report_id)
    async with factory() as db:
        conv = Conversation(dataset_id=ds_dup_1.id, user_id=owner.id, title="Explore sales")
        db.add(conv)
        await db.flush()
        db.add(Message(conversation_id=conv.id, role="user", content="Total revenue?"))
        db.add(ProcessingJob(user_id=owner.id, dataset_id=ds_dup_1.id, job_type="ingestion", status="completed"))
        rep = Report(id=report_id, user_id=owner.id, dataset_id=ds_dup_1.id, dataset_name="sales_report.csv", title="Q4 Board")
        db.add(rep)
        await db.flush()
        db.add(ReportItem(report_id=rep.id, item_type="metric", position=0, title="Total", artifact_payload={"value": 42}))
        await db.commit()

    # Register physical files + context cache + Chroma vectors for all 3 datasets
    df = pd.DataFrame({"region": ["US", "EU"], "revenue": [100, 200]})
    for u, d in ((owner, ds_dup_1), (owner, ds_dup_2), (other, ds_other)):
        dm.register_dataset(df=df, filename="sales_report.csv", dataset_id=str(d.id), user_id=str(u.id))
        build_dataset_context(str(d.id), df, "sales_report.csv", user_id=str(u.id))
        chunk = Chunk(
            chunk_id=f"c_{d.id}",
            doc_id=f"d_{d.id}",
            text=f"Revenue summary for {d.id}",
            metadata={"dataset_id": str(d.id), "user_id": str(u.id), "row_start": 0, "row_end": 2},
        )
        vs.add_chunks([chunk], [[0.1, 0.2, 0.3]], user_id=str(u.id))

    active_user: List[User] = [owner]

    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            try:
                yield session
            finally:
                await session.close()

    app.dependency_overrides[get_optional_db_session] = _override_db
    app.dependency_overrides[get_dataset_manager] = lambda: dm
    app.dependency_overrides[get_current_verified_user] = lambda: active_user[0]

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. GET /datasets returns DB indexing_status accurately when metadata lacks override
            r_list = await client.get("/datasets")
            assert r_list.status_code == 200
            listed = {item["dataset_id"]: item for item in r_list.json()["datasets"]}
            assert listed[str(ds_dup_2.id)]["indexing_status"] == "PROCESSING"

            # 2. Cross-user DELETE returns 404 and leaves owner datasets untouched
            active_user[0] = other
            r_xtenant = await client.delete(f"/datasets/{ds_dup_1.id}")
            assert r_xtenant.status_code == 404
            assert dm.exists(str(ds_dup_1.id), user_id=str(owner.id)) is True
            assert vs.count_vectors(str(ds_dup_1.id), user_id=str(owner.id)) == 1

            # 3. Unknown valid UUID & invalid traversal ID return 404
            active_user[0] = owner
            assert (await client.delete(f"/datasets/{uuid.uuid4()}")).status_code == 404
            assert (await client.delete("/datasets/not-a-uuid")).status_code == 404
            assert (await client.delete("/api/datasets/..%2Fetc%2Fpasswd")).status_code == 404

            # 4. Delete ONLY ds_dup_1 (same filename as ds_dup_2 and ds_other)
            r_del_1 = await client.delete(f"/api/datasets/{ds_dup_1.id}")
            assert r_del_1.status_code == 200
            body_1 = r_del_1.json()
            assert body_1["status"] == "success"
            assert body_1["dataset_id"] == str(ds_dup_1.id)
            assert body_1["cleanup_status"] == "completed"

            # 5. Repeated delete returns 404
            r_repeat = await client.delete(f"/datasets/{ds_dup_1.id}")
            assert r_repeat.status_code == 404

        # Verify disk + cache + vectors for ds_dup_1 vs ds_dup_2 vs ds_other
        owner_dir = tmp_path / "dataset_storage" / str(owner.id)
        assert not (owner_dir / f"{ds_dup_1.id}.parquet").exists()
        assert not (owner_dir / f"{ds_dup_1.id}.meta.json").exists()
        assert f"{owner.id}:{ds_dup_1.id}" not in _DATASET_CONTEXT_CACHE
        assert vs.count_vectors(str(ds_dup_1.id), user_id=str(owner.id)) == 0

        # Sibling duplicate-filename ds_dup_2 & other user's ds_other must be 100% intact
        assert (owner_dir / f"{ds_dup_2.id}.parquet").is_file()
        assert (owner_dir / f"{ds_dup_2.id}.meta.json").is_file()
        assert vs.count_vectors(str(ds_dup_2.id), user_id=str(owner.id)) == 1
        assert dm.exists(str(ds_other.id), user_id=str(other.id)) is True
        assert vs.count_vectors(str(ds_other.id), user_id=str(other.id)) == 1

        # Verify DB cascades, Reports SET NULL, Tombstone, AuditLog
        async with factory() as check_db:
            assert (await check_db.execute(select(Dataset).where(Dataset.id == ds_dup_1.id))).scalar_one_or_none() is None
            assert (await check_db.execute(select(Dataset).where(Dataset.id == ds_dup_2.id))).scalar_one_or_none() is not None
            assert (
                await check_db.execute(select(Conversation).where(Conversation.dataset_id == ds_dup_1.id))
            ).scalar_one_or_none() is None
            assert (
                await check_db.execute(select(ProcessingJob).where(ProcessingJob.dataset_id == ds_dup_1.id))
            ).scalar_one_or_none() is None
            preserved_report = (
                await check_db.execute(select(Report).where(Report.id == report_id))
            ).scalar_one_or_none()
            assert preserved_report is not None
            assert preserved_report.dataset_id is None
            assert preserved_report.dataset_name == "sales_report.csv"
            assert len(preserved_report.items) == 1

            tombstone = (
                await check_db.execute(
                    select(DatasetStorageTombstone).where(DatasetStorageTombstone.dataset_id == ds_dup_1.id)
                )
            ).scalar_one_or_none()
            assert tombstone is not None and tombstone.user_id == owner.id

            audit = (
                await check_db.execute(
                    select(AuditLog).where(
                        AuditLog.entity_id == str(ds_dup_1.id).lower(),
                        AuditLog.action == "dataset.delete",
                    )
                )
            ).scalar_one_or_none()
            assert audit is not None and audit.user_id == owner.id
            assert audit.details == {"filename": "sales_report.csv"}
    finally:
        app.dependency_overrides.clear()


def test_disk_storage_engine_rejects_traversal_and_symlinks(tmp_path: Path):
    """Verify DiskStorageEngine refuses path traversal and symlink escapes."""
    storage_root = tmp_path / "storage"
    engine = DiskStorageEngine(storage_dir=str(storage_root))
    with pytest.raises(ValueError, match="path traversal"):
        engine.delete("../outside", user_id="11111111-1111-1111-1111-111111111111")

    # Outside file must remain untouched
    victim = tmp_path / "victim.parquet"
    victim.write_bytes(b"protected")
    user_dir = storage_root / "11111111-1111-1111-1111-111111111111"
    user_dir.mkdir(parents=True, exist_ok=True)
    link_path = user_dir / "symlinked.parquet"
    try:
        link_path.symlink_to(victim)
    except (OSError, NotImplementedError):
        # Unprivileged Windows symlink creation may require Developer Mode; verify _verify_no_symlink_or_reparse directly
        with patch("dataset_manager._is_symlink_or_reparse_point", return_value=True):
            with pytest.raises(StorageSecurityError):
                engine._verify_no_symlink_or_reparse(victim)
    else:
        with pytest.raises(StorageSecurityError):
            engine.delete("symlinked", user_id="11111111-1111-1111-1111-111111111111")
    assert victim.read_bytes() == b"protected"


def test_unauthenticated_delete_endpoints_rejected():
    """Verify both /datasets/{id} and /api/datasets/{id} reject unauthenticated DELETE requests."""
    client = TestClient(app)
    ds_id = str(uuid.uuid4())
    assert client.delete(f"/datasets/{ds_id}").status_code in (401, 403)
    assert client.delete(f"/api/datasets/{ds_id}").status_code in (401, 403)
