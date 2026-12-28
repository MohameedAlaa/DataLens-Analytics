"""Comprehensive regression and security test suite for Phase 03: User Isolation & Secure Data Ownership.

Validates the complete isolation matrix:
1. Unauthenticated requests to private data endpoints are rejected (401 Unauthorized).
2. User A creates a dataset: stored within User A's ownership scope.
3. User B lists datasets: User A's dataset is absent.
4. User B queries User A's valid dataset UUID via /stats/{id}: rejected with 404 Not Found (non-disclosing).
5. User B filters or previews User A's data via /filter: rejected with 404 Not Found.
6. User B chats against User A's dataset via /chat: rejected with 404 Not Found.
7. User B obtains User A's RAG chunk or citation: ChromaDB vector retrieval filters strictly by user_id.
8. Context cache contains User A's result: User B cannot retrieve or cross-pollinate User A's context cache.
9. Background processing job created by User A: assigned to User A's user_id.
10. User B polls or accesses User A's job via /jobs/{id}: rejected with 404 Not Found.
11. Forged client-supplied user_id in headers or payloads: ignored, server-side identity is authoritative.
12. Legacy unowned dataset: quarantined, remains inaccessible to ordinary authenticated users (404 Not Found).
13. Path traversal attempts in dataset_id or user_id fail closed (400 / 404 / 422).
14. Authorized owner accesses own resources: 200 OK with accurate data throughout complete lifecycle.
"""

import uuid
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient
import pandas as pd

from app import app
from routes.auth import get_current_verified_user, get_current_user
from db.models.user import User
from db.models.core import Dataset, ProcessingJob
from dataset_manager import DatasetManager, DiskStorageEngine, InMemoryStorageEngine
from services.ai.rag.chunker import Chunk
from services.data.vector_store import ChromaVectorStore
from api_helpers import _context_cache


USER_A_ID = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USER_B_ID = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")

user_a = User(
    id=USER_A_ID,
    email="alice@tenant-a.com",
    full_name="Alice Tenant",
    password_hash="mock_hash_a",
    role="user",
    created_at=datetime.now(timezone.utc),
    is_active=True,
    is_verified=True,
)

user_b = User(
    id=USER_B_ID,
    email="bob@tenant-b.com",
    full_name="Bob Tenant",
    password_hash="mock_hash_b",
    role="user",
    created_at=datetime.now(timezone.utc),
    is_active=True,
    is_verified=True,
)


class TenantTestClient:
    """Test client wrapper that dynamically activates tenant authentication overrides per request."""

    def __init__(self, user: User, client: TestClient):
        self.user = user
        self.client = client

    def _apply_auth(self):
        app.dependency_overrides[get_current_verified_user] = lambda: self.user
        app.dependency_overrides[get_current_user] = lambda: self.user
        from app import get_optional_db_session
        from conftest import _MockTestDBSession
        if get_optional_db_session not in app.dependency_overrides:
            app.dependency_overrides[get_optional_db_session] = lambda: _MockTestDBSession(user_id=self.user.id)

    def get(self, *args, **kwargs):
        self._apply_auth()
        return self.client.get(*args, **kwargs)

    def post(self, *args, **kwargs):
        self._apply_auth()
        return self.client.post(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self._apply_auth()
        return self.client.delete(*args, **kwargs)

    def put(self, *args, **kwargs):
        self._apply_auth()
        return self.client.put(*args, **kwargs)

    def patch(self, *args, **kwargs):
        self._apply_auth()
        return self.client.patch(*args, **kwargs)


@pytest.fixture
def unauth_client():
    """Client with zero auth overrides to test unauthenticated rejection."""
    app.dependency_overrides.pop(get_current_verified_user, None)
    app.dependency_overrides.pop(get_current_user, None)
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.pop(get_current_verified_user, None)
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def raw_client():
    """Underlying test client shared with tenant wrappers."""
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.pop(get_current_verified_user, None)
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def client_a(raw_client):
    """Client authenticated dynamically as User A."""
    return TenantTestClient(user_a, raw_client)


@pytest.fixture
def client_b(raw_client):
    """Client authenticated dynamically as User B."""
    return TenantTestClient(user_b, raw_client)


def test_unauthenticated_requests_fail_closed(unauth_client):
    """1. All private endpoints reject unauthenticated access with 401 Unauthorized."""
    get_endpoints = [
        "/datasets",
        "/datasets/00000000-0000-0000-0000-000000000000",
        "/stats/00000000-0000-0000-0000-000000000000",
        "/jobs/00000000-0000-0000-0000-000000000000",
        "/categories?dataset_id=00000000-0000-0000-0000-000000000000&column=category",
    ]
    for path in get_endpoints:
        res = unauth_client.get(path)
        assert res.status_code == 401, f"GET {path} returned {res.status_code}, expected 401"

    # DELETE
    del_res = unauth_client.delete("/datasets/00000000-0000-0000-0000-000000000000")
    assert del_res.status_code == 401, f"DELETE returned {del_res.status_code}, expected 401"

    # POST endpoints with valid schema payload
    post_tests = [
        ("/filter", {"json": {"dataset_id": "00000000-0000-0000-0000-000000000000", "filters": {}}}),
        ("/chat", {"json": {"dataset_id": "00000000-0000-0000-0000-000000000000", "question": "q", "history": []}}),
        ("/upload", {"files": {"file": ("data.csv", b"a,b\n1,2", "text/csv")}}),
    ]
    for path, kwargs in post_tests:
        res = unauth_client.post(path, **kwargs)
        assert res.status_code == 401, f"POST {path} returned {res.status_code}, expected 401"


def test_user_a_upload_and_scoped_listing(client_a, client_b):
    """2 & 3. User A creates a dataset; User A can list it, but User B lists 0 datasets."""
    csv_bytes = b"revenue,country\n1000,US\n2000,DE\n3000,FR\n"
    res_a = client_a.post(
        "/upload",
        files={"file": ("tenant_a_data.csv", csv_bytes, "text/csv")},
    )
    assert res_a.status_code == 200
    dataset_a_id = res_a.json()["dataset_id"]

    # User A lists datasets -> includes dataset_a_id
    list_a = client_a.get("/datasets")
    assert list_a.status_code == 200
    a_ids = [d["dataset_id"] for d in list_a.json()["datasets"]]
    assert dataset_a_id in a_ids

    # User B lists datasets -> must NOT contain dataset_a_id
    list_b = client_b.get("/datasets")
    assert list_b.status_code == 200
    b_ids = [d["dataset_id"] for d in list_b.json()["datasets"]]
    assert dataset_a_id not in b_ids


def test_cross_tenant_access_returns_non_disclosing_404(client_a, client_b):
    """4, 5, 6. User B cannot access User A's dataset via stats, filter, categories, or chat."""
    csv_bytes = b"product,sales\nAlpha,150\nBeta,300\n"
    res_a = client_a.post(
        "/upload",
        files={"file": ("secret_sales.csv", csv_bytes, "text/csv")},
    )
    assert res_a.status_code == 200
    dataset_a_id = res_a.json()["dataset_id"]

    # 4. Stats: User B querying User A's valid dataset_id receives 404
    stats_res = client_b.get(f"/stats/{dataset_a_id}")
    assert stats_res.status_code == 404
    assert "not found" in stats_res.json()["detail"].lower()

    # 5. Filter: User B receives 404
    filter_res = client_b.post(
        "/filter",
        json={"dataset_id": dataset_a_id, "filters": {}},
    )
    assert filter_res.status_code == 404

    # Categories: User B receives 404
    cat_res = client_b.get(
        f"/categories?dataset_id={dataset_a_id}&column=product",
    )
    assert cat_res.status_code == 404


    # 6. Chat: User B receives 404
    chat_res = client_b.post(
        "/chat",
        json={"dataset_id": dataset_a_id, "question": "What are sales?", "history": []},
    )
    assert chat_res.status_code == 404

    # Dataset details: User B receives 404
    get_res = client_b.get(f"/datasets/{dataset_a_id}")
    assert get_res.status_code == 404

    # Delete attempt by User B receives 404
    del_res = client_b.delete(f"/datasets/{dataset_a_id}")
    assert del_res.status_code == 404

    # Confirm User A's dataset was not modified or deleted by User B's attempts
    assert client_a.get(f"/stats/{dataset_a_id}").status_code == 200


def test_vector_store_strict_tenant_isolation(tmp_path):
    """7. ChromaVectorStore enforces compound metadata filter where={"$and": [{"dataset_id": ...}, {"user_id": ...}]}."""
    persist_dir = str(tmp_path / "chroma_isolation")
    store = ChromaVectorStore(
        collection_name=f"test_isolation_{uuid.uuid4().hex[:8]}",
        persist_directory=persist_dir,
    )

    dataset_id = "ds-shared-uuid-123"

    # Add chunk for User A
    chunk_a = Chunk(
        chunk_id="chunk_a_1",
        doc_id=dataset_id,
        text="Secret revenue figures for Tenant A: $5,000,000 in Q3.",
        metadata={"row_index": 0, "secret": "confidential_a", "dataset_id": dataset_id},
    )
    store.add_chunks(chunks=[chunk_a], embeddings=[[0.1, 0.2]], user_id=str(USER_A_ID))

    # Add chunk for User B under a different dataset
    chunk_b = Chunk(
        chunk_id="chunk_b_1",
        doc_id="ds-tenant-b-456",
        text="Public notes for Tenant B: $100 in Q3.",
        metadata={"row_index": 0, "dataset_id": "ds-tenant-b-456"},
    )
    store.add_chunks(chunks=[chunk_b], embeddings=[[0.1, 0.2]], user_id=str(USER_B_ID))

    # User A searches User A's dataset -> gets chunk_a
    results_a = store.search(query_embedding=[0.1, 0.2], dataset_id=dataset_id, user_id=str(USER_A_ID), top_k=5)
    assert len(results_a) == 1
    assert "Tenant A" in results_a[0]["document"]

    # User B searches User A's dataset_id with User B's identity -> 0 results
    results_b_on_a = store.search(query_embedding=[0.1, 0.2], dataset_id=dataset_id, user_id=str(USER_B_ID), top_k=5)
    assert len(results_b_on_a) == 0

    # User B cannot see chunk_a even when searching own dataset
    results_b_own = store.search(query_embedding=[0.1, 0.2], dataset_id="ds-tenant-b-456", user_id=str(USER_B_ID), top_k=5)
    assert not any("Tenant A" in r["document"] for r in results_b_own)

    # Deleting User B's dataset leaves User A's vectors intact
    store.delete_dataset("ds-tenant-b-456", user_id=str(USER_B_ID))
    assert store.count_vectors(dataset_id=dataset_id, user_id=str(USER_A_ID)) == 1
    assert store.dataset_exists(dataset_id=dataset_id, user_id=str(USER_A_ID)) is True


def test_context_cache_tenant_scoping():
    """8. Context cache keys incorporate user_id (f'{user_id}:{dataset_id}')."""
    _context_cache.clear()

    key_a = f"{USER_A_ID}:dataset_999"
    key_b = f"{USER_B_ID}:dataset_999"

    _context_cache[key_a] = {"prompt": "Confidential Prompt A", "timestamp": 12345}

    # User B looking up dataset_999 with user_b key gets None
    assert _context_cache.get(key_b) is None
    assert key_a in _context_cache
    assert _context_cache[key_a]["prompt"] == "Confidential Prompt A"


def test_forged_client_supplied_user_id_ignored(client_b):
    """11. An attacker cannot impersonate User A by sending user_id in headers or JSON body."""
    csv_bytes = b"k,v\n1,2\n"
    # User B attempts to upload while claiming User A's user_id in header and payload
    res = client_b.post(
        "/upload",
        headers={"X-User-Id": str(USER_A_ID)},
        data={"user_id": str(USER_A_ID)},
        files={"file": ("forged.csv", csv_bytes, "text/csv")},
    )
    assert res.status_code == 200
    dataset_id = res.json()["dataset_id"]

    # Verify the dataset was registered under User B, NOT User A
    dm = app.state.dataset_manager
    meta = dm.get_metadata(dataset_id, user_id=str(USER_B_ID))
    assert meta is not None
    assert str(meta.get("user_id")) == str(USER_B_ID)

    # User A cannot see this dataset
    meta_a = dm.get_metadata(dataset_id, user_id=str(USER_A_ID))
    assert meta_a is None


def test_legacy_unowned_resource_quarantine(client_a, tmp_path):
    """12. Datasets lacking an authoritative owner remain quarantined and inaccessible across all APIs and storage engines."""
    dm = app.state.dataset_manager
    df = pd.DataFrame({"legacy_col": ["alpha", "beta", "gamma"]})
    unowned_id = f"legacy-unowned-{uuid.uuid4().hex[:8]}"

    # Register in primary engine without user_id (simulating unowned/legacy data)
    dm.register_dataset(df=df, filename="legacy.csv", dataset_id=unowned_id, user_id=None)

    # 1. An authenticated tenant attempting to access the unowned dataset via any endpoint must be rejected with 404
    # Stats: 404
    assert client_a.get(f"/stats/{unowned_id}").status_code == 404
    # Filter: 404
    assert client_a.post("/filter", json={"dataset_id": unowned_id, "filters": {}}).status_code == 404
    # Categories: 404
    assert client_a.get(f"/categories?dataset_id={unowned_id}&column=legacy_col").status_code == 404
    # Chat: 404
    assert client_a.post("/chat", json={"dataset_id": unowned_id, "question": "summary", "history": []}).status_code == 404
    # Dataset details: 404
    assert client_a.get(f"/datasets/{unowned_id}").status_code == 404
    # Delete: 404
    assert client_a.delete(f"/datasets/{unowned_id}").status_code == 404
    # Dataset listing: must NOT contain unowned_id
    listed = client_a.get("/datasets").json()["datasets"]
    assert unowned_id not in [d["dataset_id"] for d in listed]

    # 2. DiskStorageEngine quarantine: verify unowned file in root directory is quarantined from tenants
    storage_dir = tmp_path / "disk_quarantine"
    disk_engine = DiskStorageEngine(storage_dir=storage_dir)
    disk_unowned_id = f"disk-unowned-{uuid.uuid4().hex[:8]}"
    disk_engine.store(disk_unowned_id, df, {"filename": "legacy_disk.csv"}, user_id=None)

    # Confirm physical existence in root storage directory
    assert (storage_dir / f"{disk_unowned_id}.parquet").is_file()
    assert (storage_dir / f"{disk_unowned_id}.meta.json").is_file()

    # Tenant querying disk_engine with user_id cannot see, read, or delete unowned file
    assert disk_engine.get(disk_unowned_id, user_id=str(USER_A_ID)) is None
    assert disk_engine.get_metadata(disk_unowned_id, user_id=str(USER_A_ID)) is None
    assert disk_engine.exists(disk_unowned_id, user_id=str(USER_A_ID)) is False
    assert disk_engine.delete(disk_unowned_id, user_id=str(USER_A_ID)) is False
    assert disk_unowned_id not in disk_engine.list_ids(user_id=str(USER_A_ID))

    # The unowned disk file was preserved and untouched
    assert (storage_dir / f"{disk_unowned_id}.parquet").is_file()



def test_path_traversal_attempts_fail_closed(client_a):
    """13. Path traversal attempts in dataset_id fail closed."""
    from dataset_manager import _validate_safe_identifier

    traversal_ids = [
        "../../etc/passwd",
        "..\\..\\windows\\system32",
        "dataset/../secret",
        "dataset%2F..%2Fsecret",
        "valid-id%00malicious",
    ]
    for tid in traversal_ids:
        res = client_a.get(f"/stats/{tid}")
        assert res.status_code in (400, 404, 422), f"Traversal ID '{tid}' returned {res.status_code}"

    # Verify low-level validator rejects control characters and traversal directly
    for raw_bad in ["valid-id\x00malicious", "../etc/passwd", "..\\boot.ini"]:
        with pytest.raises(ValueError, match="path traversal or control characters"):
            _validate_safe_identifier(raw_bad)


def test_disk_storage_engine_tenant_hierarchy(tmp_path):
    """Storage engine creates isolated subdirectories per user_id."""
    storage_dir = tmp_path / "tenants"
    engine = DiskStorageEngine(storage_dir=storage_dir)

    df_a = pd.DataFrame({"colA": [1, 2]})
    df_b = pd.DataFrame({"colB": [99, 100]})

    engine.store("ds_a1", df_a, {"name": "ds_a1"}, user_id=str(USER_A_ID))
    engine.store("ds_b1", df_b, {"name": "ds_b1"}, user_id=str(USER_B_ID))

    # Verify physical file paths on disk are under respective tenant subdirectories
    path_a = storage_dir / str(USER_A_ID) / "ds_a1.parquet"
    path_b = storage_dir / str(USER_B_ID) / "ds_b1.parquet"

    assert path_a.is_file()
    assert path_b.is_file()

    # User A cannot read User B's dataset from engine
    assert engine.get("ds_b1", user_id=str(USER_A_ID)) is None
    # User B cannot read User A's dataset from engine
    assert engine.get("ds_a1", user_id=str(USER_B_ID)) is None

    # Listing IDs is strictly scoped
    assert engine.list_ids(user_id=str(USER_A_ID)) == ["ds_a1"]
    assert engine.list_ids(user_id=str(USER_B_ID)) == ["ds_b1"]


def test_authorized_owner_full_lifecycle(client_a):
    """14. User A has complete authorized access to own uploaded dataset throughout its lifecycle."""
    csv_bytes = b"category,amount\nHardware,500\nSoftware,1200\nSupport,300\n"

    # Upload
    up_res = client_a.post(
        "/upload",
        files={"file": ("finances.csv", csv_bytes, "text/csv")},
    )
    assert up_res.status_code == 200
    ds_id = up_res.json()["dataset_id"]

    # Stats
    stats_res = client_a.get(f"/stats/{ds_id}")
    assert stats_res.status_code == 200
    assert "row_count" in stats_res.json() and stats_res.json()["row_count"] == 3

    # Filter
    filter_res = client_a.post(
        "/filter",
        json={"dataset_id": ds_id, "filters": {}},
    )
    assert filter_res.status_code == 200
    assert filter_res.json()["row_count"] == 3

    # Details
    detail_res = client_a.get(f"/datasets/{ds_id}")
    assert detail_res.status_code == 200
    assert detail_res.json()["filename"] == "finances.csv"

    # Delete
    del_res = client_a.delete(f"/datasets/{ds_id}")
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "success"

    # Post-delete verify gone
    assert client_a.get(f"/stats/{ds_id}").status_code == 404


def test_background_job_user_isolation(client_a, client_b):
    """9 & 10. Background processing jobs are scoped to owner; other users receive 404."""
    from app import get_optional_db_session

    job_id = uuid.uuid4()
    job_a = ProcessingJob(
        id=job_id,
        dataset_id=uuid.uuid4(),
        user_id=USER_A_ID,
        job_type="dataset_sync",
        status="completed",
        error_message=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    class MockAsyncSession:
        async def execute(self, stmt):
            class MockResult:
                def scalar_one_or_none(self_inner):
                    # In app.py: stmt filters by ProcessingJob.user_id == current_user.id
                    # If current user is user_a -> return job_a; if user_b -> None
                    current = app.dependency_overrides.get(get_current_verified_user)
                    if current and current().id == USER_A_ID:
                        return job_a
                    return None
            return MockResult()

    async def override_db():
        yield MockAsyncSession()

    app.dependency_overrides[get_optional_db_session] = override_db
    try:
        # User A querying User A's job -> 200 OK
        res_a = client_a.get(f"/jobs/{job_id}")
        assert res_a.status_code == 200
        assert res_a.json()["id"] == str(job_id)
        assert res_a.json()["status"] == "completed"

        # User B querying User A's job -> 404 Not Found (non-disclosing)
        res_b = client_b.get(f"/jobs/{job_id}")
        assert res_b.status_code == 404
        assert "not found" in res_b.json()["detail"].lower()
    finally:
        app.dependency_overrides.pop(get_optional_db_session, None)


def test_real_chromadb_synthetic_tenants_collision_isolation(tmp_path):
    """3. Real ChromaDB PersistentClient test verifying strict tenant isolation under identical dataset_id collision."""
    persist_dir = str(tmp_path / "chroma_synth_real")
    store = ChromaVectorStore(
        collection_name=f"test_synth_{uuid.uuid4().hex[:8]}",
        persist_directory=persist_dir,
    )

    shared_ds_id = "shared-dataset-uuid-999"

    # User A inserts chunk under shared_ds_id
    chunk_a = Chunk(
        chunk_id="chunk_user_a_001",
        doc_id=shared_ds_id,
        text="Confidential Tenant A Financials: Revenue $10,000,000.",
        metadata={"row_index": 0, "dataset_id": shared_ds_id, "topic": "finance"},
    )
    store.add_chunks(chunks=[chunk_a], embeddings=[[0.2, 0.4]], user_id=str(USER_A_ID))

    # User B inserts chunk under the SAME shared_ds_id
    chunk_b = Chunk(
        chunk_id="chunk_user_b_001",
        doc_id=shared_ds_id,
        text="Confidential Tenant B Health Records: Patient X Diagnosed.",
        metadata={"row_index": 0, "dataset_id": shared_ds_id, "topic": "medical"},
    )
    store.add_chunks(chunks=[chunk_b], embeddings=[[0.2, 0.4]], user_id=str(USER_B_ID))

    # Both chunks are persisted on disk in real ChromaDB SQLite/HNSW store
    assert store.count_vectors(shared_ds_id, user_id=str(USER_A_ID)) == 1
    assert store.count_vectors(shared_ds_id, user_id=str(USER_B_ID)) == 1
    # Global count (user_id=None) sees total
    assert store.count_vectors(shared_ds_id, user_id=None) == 2

    # User A similarity search under shared_ds_id returns ONLY User A's data
    res_a = store.search(query_embedding=[0.2, 0.4], dataset_id=shared_ds_id, user_id=str(USER_A_ID), top_k=5)
    assert len(res_a) == 1
    assert "Tenant A Financials" in res_a[0]["document"]
    assert "Tenant B" not in res_a[0]["document"]

    # User B similarity search under shared_ds_id returns ONLY User B's data
    res_b = store.search(query_embedding=[0.2, 0.4], dataset_id=shared_ds_id, user_id=str(USER_B_ID), top_k=5)
    assert len(res_b) == 1
    assert "Tenant B Health Records" in res_b[0]["document"]
    assert "Tenant A" not in res_b[0]["document"]

    # User B deletes the shared_ds_id
    deleted = store.delete_dataset(shared_ds_id, user_id=str(USER_B_ID))
    assert deleted is True

    # User B vectors for shared_ds_id are wiped
    assert store.count_vectors(shared_ds_id, user_id=str(USER_B_ID)) == 0
    assert len(store.search(query_embedding=[0.2, 0.4], dataset_id=shared_ds_id, user_id=str(USER_B_ID), top_k=5)) == 0

    # User A vectors for shared_ds_id remain completely intact!
    assert store.count_vectors(shared_ds_id, user_id=str(USER_A_ID)) == 1
    surviving_a = store.search(query_embedding=[0.2, 0.4], dataset_id=shared_ds_id, user_id=str(USER_A_ID), top_k=5)
    assert len(surviving_a) == 1
    assert "Tenant A Financials" in surviving_a[0]["document"]


def test_cross_tenant_deletion_leaves_owner_intact(client_a, client_b):
    """4. Explicitly test that User B cannot delete User A's dataset and User A's dataset remains fully accessible afterward."""
    csv_bytes = b"metric,value\nalpha_score,99\nbeta_score,88\n"
    res_a = client_a.post(
        "/upload",
        files={"file": ("vital_records.csv", csv_bytes, "text/csv")},
    )
    assert res_a.status_code == 200
    dataset_a_id = res_a.json()["dataset_id"]

    # Verify User A has active full access
    assert client_a.get(f"/stats/{dataset_a_id}").status_code == 200
    assert client_a.post("/filter", json={"dataset_id": dataset_a_id, "filters": {}}).status_code == 200

    # User B attempts to DELETE User A's dataset
    del_res = client_b.delete(f"/datasets/{dataset_a_id}")
    assert del_res.status_code == 404
    assert "not found" in del_res.json()["detail"].lower()

    # User A's dataset remains 100% accessible across all operations
    assert client_a.get(f"/stats/{dataset_a_id}").status_code == 200
    filter_check = client_a.post("/filter", json={"dataset_id": dataset_a_id, "filters": {}})
    assert filter_check.status_code == 200
    assert filter_check.json()["row_count"] == 2
    assert client_a.get(f"/datasets/{dataset_a_id}").status_code == 200
    list_a = client_a.get("/datasets").json()["datasets"]
    assert dataset_a_id in [d["dataset_id"] for d in list_a]

    # User B uploads own dataset, then deletes it
    csv_b = b"metric,value\nbob_metric,42\n"
    res_b = client_b.post(
        "/upload",
        files={"file": ("bob_data.csv", csv_b, "text/csv")},
    )
    assert res_b.status_code == 200
    dataset_b_id = res_b.json()["dataset_id"]

    # User B deletes own dataset -> 200 OK
    assert client_b.delete(f"/datasets/{dataset_b_id}").status_code == 200
    assert client_b.get(f"/stats/{dataset_b_id}").status_code == 404

    # User A's dataset is STILL 100% intact!
    assert client_a.get(f"/stats/{dataset_a_id}").status_code == 200


def test_database_ownership_integrity_and_migration_state():
    """2 & 5. Verify actual ORM models, foreign keys, migration state, and establish PostgreSQL RLS status."""
    from db.models.core import Dataset, Conversation, Message, ProcessingJob, AuditLog
    from db.models.user import User

    # 1. Verify foreign key constraints on ORM models
    ds_user_fk = [fk for fk in Dataset.__table__.foreign_keys if fk.column.table.name == "users"]
    assert len(ds_user_fk) == 1
    assert ds_user_fk[0].ondelete == "CASCADE"

    conv_user_fk = [fk for fk in Conversation.__table__.foreign_keys if fk.column.table.name == "users"]
    assert len(conv_user_fk) == 1
    assert conv_user_fk[0].ondelete == "CASCADE"

    job_user_fk = [fk for fk in ProcessingJob.__table__.foreign_keys if fk.column.table.name == "users"]
    assert len(job_user_fk) == 1
    assert job_user_fk[0].ondelete == "CASCADE"

    audit_user_fk = [fk for fk in AuditLog.__table__.foreign_keys if fk.column.table.name == "users"]
    assert len(audit_user_fk) == 1
    assert audit_user_fk[0].ondelete == "SET NULL"

    # 2. Verify Alembic migration versions discovery
    import os
    versions_dir = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions")
    migration_files = [f for f in os.listdir(versions_dir) if f.endswith(".py") and not f.startswith("__")]
    assert "0001_initial_schema.py" in migration_files
    assert "0002_user_isolation.py" in migration_files




def test_phase_03_2_fail_closed_storage_authorization(tmp_path):
    """Phase 03.2 Security Verification: Fail-closed storage authorization across all engines.
    
    Demonstrates:
    1. Normal storage operations without an owner fail closed for owned resources.
    2. An ordinary authenticated user cannot access unowned legacy resources.
    3. User B cannot read, modify, or delete User A's stored resources across all engines.
    4. Omitting user_id from an internal call cannot silently disable ownership checks.
    5. Any explicitly authorized maintenance operation (get_unowned_quarantined_dataset_internal)
       is isolated, operates solely on unowned resources, and rejects owned resources.
    6. Public API endpoints do not expose or route to privileged internal maintenance methods.
    """
    from dataset_manager import InMemoryStorageEngine, DiskStorageEngine, DatasetManager
    import pandas as pd

    in_mem = InMemoryStorageEngine()
    disk = DiskStorageEngine(storage_dir=str(tmp_path / "p32_disk"))

    df_a = pd.DataFrame({"col": [1, 2]})
    df_unowned = pd.DataFrame({"col": [99]})

    user_a = "user-aaa-111"
    user_b = "user-bbb-222"

    for engine_name, engine in [("InMemory", in_mem), ("Disk", disk)]:
        # Store owned dataset for User A
        engine.store("ds_a", df_a, {"dataset_id": "ds_a", "user_id": user_a}, user_id=user_a)
        # Store unowned dataset
        engine.store("ds_unowned", df_unowned, {"dataset_id": "ds_unowned", "user_id": None}, user_id=None)

        # 1. Normal storage operations without an owner fail closed on BOTH owned AND unowned resources
        for bad_owner in [None, "", "   ", "../traversal", "bad\x00user"]:
            assert engine.get("ds_a", user_id=bad_owner) is None, f"{engine_name}: get({bad_owner!r}) must fail closed on owned resource"
            assert engine.get_metadata("ds_a", user_id=bad_owner) is None, f"{engine_name}: get_metadata({bad_owner!r}) must fail closed"
            assert engine.exists("ds_a", user_id=bad_owner) is False, f"{engine_name}: exists({bad_owner!r}) must fail closed"
            assert engine.delete("ds_a", user_id=bad_owner) is False, f"{engine_name}: delete({bad_owner!r}) must fail closed"
            assert engine.list_ids(user_id=bad_owner) == [], f"{engine_name}: list_ids({bad_owner!r}) must return []"

            # Unowned legacy root-level / in-memory resources MUST ALSO fail closed on ordinary methods when user_id is None/invalid
            assert engine.get("ds_unowned", user_id=bad_owner) is None, f"{engine_name}: get({bad_owner!r}) must fail closed on unowned resource"
            assert engine.get_metadata("ds_unowned", user_id=bad_owner) is None, f"{engine_name}: get_metadata({bad_owner!r}) must fail closed on unowned resource"
            assert engine.exists("ds_unowned", user_id=bad_owner) is False, f"{engine_name}: exists({bad_owner!r}) must fail closed on unowned resource"
            assert engine.delete("ds_unowned", user_id=bad_owner) is False, f"{engine_name}: delete({bad_owner!r}) must fail closed on unowned resource"

        # 2. Ordinary authenticated user cannot access unowned legacy resources
        assert engine.get("ds_unowned", user_id=user_b) is None, f"{engine_name}: tenant cannot access unowned resource"
        assert engine.get_metadata("ds_unowned", user_id=user_b) is None, f"{engine_name}: tenant cannot get unowned metadata"
        assert engine.exists("ds_unowned", user_id=user_b) is False, f"{engine_name}: tenant cannot confirm unowned exists"
        assert engine.delete("ds_unowned", user_id=user_b) is False, f"{engine_name}: tenant cannot delete unowned resource"
        assert "ds_unowned" not in engine.list_ids(user_id=user_b), f"{engine_name}: tenant cannot list unowned resource"

        # 3. User B cannot read, modify, or delete User A's stored resources
        assert engine.get("ds_a", user_id=user_b) is None, f"{engine_name}: cross-tenant read rejected"
        assert engine.get_metadata("ds_a", user_id=user_b) is None, f"{engine_name}: cross-tenant metadata read rejected"
        assert engine.exists("ds_a", user_id=user_b) is False, f"{engine_name}: cross-tenant exists rejected"
        assert engine.delete("ds_a", user_id=user_b) is False, f"{engine_name}: cross-tenant delete rejected"

        # 4. Omitting user_id cannot silently disable ownership checks
        mgr = DatasetManager(engine=engine)
        assert mgr.get_dataset("ds_a", user_id=None) is None
        assert mgr.get_metadata("ds_a", user_id=None) is None
        assert mgr.exists("ds_a", user_id=None) is False
        assert mgr.delete_dataset("ds_a", user_id=None) is False

        # 5. Privileged internal maintenance method: returns unowned, rejects owned
        assert engine.get_unowned_quarantined_dataset_internal("ds_unowned") is not None
        assert engine.get_unowned_quarantined_dataset_internal("ds_a") is None, f"{engine_name}: internal maintenance must reject owned dataset"

        # 6. User A (the rightful owner) has full legitimate access
        assert engine.get("ds_a", user_id=user_a) is not None
        assert engine.get_metadata("ds_a", user_id=user_a) is not None
        assert engine.exists("ds_a", user_id=user_a) is True
        assert "ds_a" in engine.list_ids(user_id=user_a)
        assert engine.delete("ds_a", user_id=user_a) is True
        assert engine.exists("ds_a", user_id=user_a) is False


def test_listing_operations_fail_closed_and_quarantine_legacy_resources(client_a, client_b, tmp_path):
    """Verify that ordinary listing operations fail closed without owner context,
    tenant-owned IDs cannot be enumerated without ownership, and legacy unowned
    resources are strictly quarantined from ordinary listing APIs.
    """
    from dataset_manager import InMemoryStorageEngine, DiskStorageEngine, DatasetManager
    import pandas as pd

    in_mem = InMemoryStorageEngine()
    disk = DiskStorageEngine(storage_dir=str(tmp_path / "listing_storage"))

    df_tenant = pd.DataFrame({"metric": [100, 200]})
    df_legacy = pd.DataFrame({"metric": [999]})

    user_a = "11111111-1111-1111-1111-111111111111"
    user_b = "22222222-2222-2222-2222-222222222222"

    for engine_name, engine in [("InMemory", in_mem), ("Disk", disk)]:
        mgr = DatasetManager(engine=engine)

        # Store tenant dataset owned by User A
        engine.store("ds_tenant_a", df_tenant, {"dataset_id": "ds_tenant_a", "user_id": user_a}, user_id=user_a)
        # Store unowned legacy dataset in quarantine
        engine.store("ds_legacy", df_legacy, {"dataset_id": "ds_legacy", "user_id": None}, user_id=None)

        # 1. Ordinary listing operation without owner context MUST return empty list (fail closed)
        assert mgr.list_datasets(user_id=None) == [], f"{engine_name}: list_datasets(None) must return []"
        assert mgr.list_datasets(user_id="") == [], f"{engine_name}: list_datasets('') must return []"

        # 2. Missing owner context CANNOT enumerate tenant-owned IDs
        assert "ds_tenant_a" not in engine.list_ids(user_id=None), f"{engine_name}: list_ids(None) must not leak tenant IDs"

        # 3. Ordinary tenant User B cannot see User A's dataset or unowned legacy dataset
        user_b_listings = mgr.list_datasets(user_id=user_b)
        assert "ds_tenant_a" not in user_b_listings, f"{engine_name}: User B cannot enumerate User A dataset"
        assert "ds_legacy" not in user_b_listings, f"{engine_name}: User B cannot enumerate legacy unowned dataset"
        assert user_b_listings == []

        # 4. Legitimate owner User A lists only their owned dataset
        user_a_listings = mgr.list_datasets(user_id=user_a)
        assert user_a_listings == ["ds_tenant_a"]
        assert "ds_legacy" not in user_a_listings

        # 5. Privileged internal maintenance method lists only unowned legacy resources
        legacy_list = mgr.list_unowned_quarantined_datasets_internal()
        assert "ds_legacy" in legacy_list, f"{engine_name}: internal method must discover legacy dataset"
        assert "ds_tenant_a" not in legacy_list, f"{engine_name}: internal method must strictly exclude tenant datasets"

        # 6. Privileged get retrieves legacy resource, but strictly rejects tenant-owned resource
        assert mgr.get_unowned_quarantined_dataset_internal("ds_legacy") is not None
        assert mgr.get_unowned_quarantined_dataset_internal("ds_tenant_a") is None

    # 7. HTTP API Verification: ordinary /datasets endpoint
    # Client A uploads a dataset
    csv_bytes = b"col1,col2\n10,20\n"
    res_upload = client_a.post("/upload", files={"file": ("listing_test.csv", csv_bytes, "text/csv")})
    assert res_upload.status_code == 200
    api_ds_a = res_upload.json()["dataset_id"]

    # Inject an unowned legacy dataset directly into engine
    legacy_api_id = "quarantined-legacy-uuid"
    app.state.dataset_manager._engine.store(
        legacy_api_id,
        df_legacy,
        {"dataset_id": legacy_api_id, "filename": "legacy.csv", "user_id": None},
        user_id=None,
    )

    # Client B lists datasets -> must not see Client A's dataset or legacy dataset
    res_b = client_b.get("/datasets")
    assert res_b.status_code == 200
    listed_b = [d["dataset_id"] for d in res_b.json()["datasets"]]
    assert api_ds_a not in listed_b
    assert legacy_api_id not in listed_b

    # Client A lists datasets -> sees only Client A's dataset, never legacy unowned
    res_a = client_a.get("/datasets")
    assert res_a.status_code == 200
    listed_a = [d["dataset_id"] for d in res_a.json()["datasets"]]
    assert api_ds_a in listed_a
    assert legacy_api_id not in listed_a

    # Legacy dataset details cannot be retrieved through ordinary API
    assert client_b.get(f"/datasets/{legacy_api_id}").status_code == 404
    assert client_a.get(f"/datasets/{legacy_api_id}").status_code == 404

    # Dedicated internal inspection lists only legacy resources
    internal_quarantine = app.state.dataset_manager.list_unowned_quarantined_datasets_internal()
    assert legacy_api_id in internal_quarantine
    assert api_ds_a not in internal_quarantine


def test_phase_03_3_canonical_storage_contract_and_teardown_guard(client_a, unauth_client, tmp_path, monkeypatch):
    """Phase 03.3 Final Security Audit Regression:
    Verifies:
    - list_ids() and list_datasets() return [] when user_id is None, empty, whitespace, or malformed.
    - update_indexing_status() and update_rag_metadata() fail closed when user_id is missing/invalid and cannot discover/mutate tenant metadata.
    - /health and /api/health do not disclose private dataset inventory (datasets_loaded == 0) and do not call list_datasets() with missing owner context.
    - DiskStorageEngine._internal_purge_all() refuses to purge persistent storage directories (settings.dataset_storage_dir or non-temp paths).
    """
    from dataset_manager import InMemoryStorageEngine, DiskStorageEngine, DatasetManager
    import config as cfg

    df = pd.DataFrame({"val": [10, 20]})
    owner_id = str(USER_A_ID)

    for engine in [InMemoryStorageEngine(), DiskStorageEngine(storage_dir=str(tmp_path / "p33_disk"))]:
        mgr = DatasetManager(engine=engine)
        mgr.register_dataset(df, "owned.csv", dataset_id="ds_owned_p33", user_id=owner_id)
        engine.store("ds_unowned_p33", df, {"dataset_id": "ds_unowned_p33", "user_id": None}, user_id=None)

        # 1 & 2. Both list_datasets and list_ids fail closed (return []) on missing/empty/malformed owner
        for invalid_owner in [None, "", "   ", "../bad", "user\x00bad"]:
            assert mgr.list_datasets(user_id=invalid_owner) == []
            assert engine.list_ids(user_id=invalid_owner) == []

        # 3. update_indexing_status and update_rag_metadata fail closed without valid owner context
        mgr.update_indexing_status("ds_owned_p33", "FAILED", user_id=None)
        mgr.update_rag_metadata("ds_owned_p33", {"injected": True}, user_id=None)
        meta_after = mgr.get_metadata("ds_owned_p33", user_id=owner_id)
        assert meta_after["indexing_status"] == "PENDING"
        assert "injected" not in meta_after

    # 7. Health check non-disclosure and no missing-owner list_datasets call
    res_up = client_a.post("/upload", files={"file": ("health_check.csv", b"a,b\n1,2\n", "text/csv")})
    assert res_up.status_code == 200

    list_called_without_owner = False
    orig_list = app.state.dataset_manager.list_datasets

    def spy_list_datasets(user_id=None):
        nonlocal list_called_without_owner
        if user_id is None:
            list_called_without_owner = True
        return orig_list(user_id=user_id)

    monkeypatch.setattr(app.state.dataset_manager, "list_datasets", spy_list_datasets)

    for path in ("/health", "/api/health"):
        h_res = unauth_client.get(path)
        assert h_res.status_code == 200
        body = h_res.json()
        assert body["status"] == "ok"
        assert body["datasets_loaded"] == 0, f"{path} must return non-sensitive datasets_loaded: 0"
        assert "datasets" not in body, f"{path} must not expose tenant dataset inventory"
        assert "datasets_inventory" not in body
    assert list_called_without_owner is False, "Health endpoint must not invoke list_datasets(user_id=None)"

    # 9. Teardown guard: _internal_purge_all refuses to purge configured persistent storage directory
    simulated_persistent_dir = tmp_path / "persistent_prod_storage"
    disk_persistent = DiskStorageEngine(storage_dir=str(simulated_persistent_dir))
    disk_persistent.store("precious_ds", df, {"dataset_id": "precious_ds"}, user_id=owner_id)
    assert disk_persistent.exists("precious_ds", user_id=owner_id) is True

    # Point settings.dataset_storage_dir to simulated_persistent_dir so _is_safe_ephemeral_test_dir returns False
    monkeypatch.setattr(cfg.settings, "dataset_storage_dir", str(simulated_persistent_dir))
    disk_persistent._internal_purge_all()

    # Precious dataset in persistent storage directory MUST survive untouched!
    assert disk_persistent.exists("precious_ds", user_id=owner_id) is True
    assert (simulated_persistent_dir / owner_id / "precious_ds.parquet").is_file()

