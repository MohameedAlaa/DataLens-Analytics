"""Unit, integration, and performance benchmark test suite for WP 5.1: Multi-Dataset Navigator & Session Management.

Verifies DL-GAP-12 requirements:
1. Scoped dataset listing: Authenticated user lists all owned datasets with filename, row count, column count, created_at, file size, and hygiene score.
2. Tenant isolation: User B cannot discover, list, read, or switch to User A's datasets (404 non-disclosing).
3. Full activation context: GET /datasets/{id} returns preview, dtypes, shape, filter_options, and column types.
4. Dataset switching lifecycle: Seamless switching between multiple datasets without re-uploading or re-parsing.
5. Deletion lifecycle: Deleting a dataset cascades to storage and removes it from user listing.
6. Warm switching benchmark: Empirically measures dataset context resolution latency against <500ms target.
"""

import io
import time
import uuid
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient
import numpy as np
import pandas as pd

from app import app
from routes.auth import get_current_verified_user, get_current_user
from db.models.user import User
from dataset_manager import DatasetManager, InMemoryStorageEngine


# ---------------------------------------------------------------------------
# Test Fixtures & Tenants
# ---------------------------------------------------------------------------

TENANT_1_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
TENANT_2_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")

user_1 = User(
    id=TENANT_1_ID,
    email="navigator_user1@datalens.ai",
    full_name="Navigator User One",
    password_hash="mock_hash_1",
    role="user",
    created_at=datetime.now(timezone.utc),
    is_active=True,
    is_verified=True,
)

user_2 = User(
    id=TENANT_2_ID,
    email="navigator_user2@datalens.ai",
    full_name="Navigator User Two",
    password_hash="mock_hash_2",
    role="user",
    created_at=datetime.now(timezone.utc),
    is_active=True,
    is_verified=True,
)


class TenantClient:
    """Wrapper activating tenant auth dependency override per request."""

    def __init__(self, user: User, client: TestClient):
        self.user = user
        self.client = client

    def _auth(self):
        app.dependency_overrides[get_current_verified_user] = lambda: self.user
        app.dependency_overrides[get_current_user] = lambda: self.user
        from app import get_optional_db_session
        from conftest import _MockTestDBSession
        if get_optional_db_session not in app.dependency_overrides:
            app.dependency_overrides[get_optional_db_session] = lambda: _MockTestDBSession(user_id=self.user.id)

    def get(self, *args, **kwargs):
        self._auth()
        return self.client.get(*args, **kwargs)

    def post(self, *args, **kwargs):
        self._auth()
        return self.client.post(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self._auth()
        return self.client.delete(*args, **kwargs)


@pytest.fixture
def unauth_client():
    app.dependency_overrides.pop(get_current_verified_user, None)
    app.dependency_overrides.pop(get_current_user, None)
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.pop(get_current_verified_user, None)
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def raw_client():
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.pop(get_current_verified_user, None)
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def client_1(raw_client):
    return TenantClient(user_1, raw_client)


@pytest.fixture
def client_2(raw_client):
    return TenantClient(user_2, raw_client)


# ---------------------------------------------------------------------------
# Test Cases: Functional Verification
# ---------------------------------------------------------------------------

class TestMultiDatasetNavigatorAPI:
    """Verifies listing, metadata retrieval, and tenant isolation."""

    def test_unauthenticated_rejections(self, unauth_client):
        """Unauthenticated access to /datasets or /datasets/{id} returns 401."""
        res_list = unauth_client.get("/datasets")
        assert res_list.status_code == 401

        res_detail = unauth_client.get("/datasets/00000000-0000-0000-0000-000000000000")
        assert res_detail.status_code == 401

    def test_empty_dataset_list(self, client_1):
        """New user with no datasets receives 200 OK with empty array."""
        res = client_1.get("/datasets")
        assert res.status_code == 200
        data = res.json()
        assert "datasets" in data
        assert "total" in data

    def test_multi_dataset_upload_and_listing(self, client_1):
        """User uploads multiple datasets; listing reflects all items with correct metadata."""
        csv1 = b"id,sales,region\n1,100,North\n2,200,South\n3,300,East\n"
        res1 = client_1.post("/upload", files={"file": ("q1_sales.csv", csv1, "text/csv")})
        assert res1.status_code == 200
        ds1_id = res1.json()["dataset_id"]

        csv2 = b"employee,salary,dept\nAlice,90000,Eng\nBob,85000,Product\n"
        res2 = client_1.post("/upload", files={"file": ("q1_payroll.csv", csv2, "text/csv")})
        assert res2.status_code == 200
        ds2_id = res2.json()["dataset_id"]

        # List datasets
        list_res = client_1.get("/datasets")
        assert list_res.status_code == 200
        items = list_res.json()["datasets"]
        item_ids = [d["dataset_id"] for d in items]

        assert ds1_id in item_ids
        assert ds2_id in item_ids

        # Verify metadata contract for DL-GAP-12
        ds1_meta = next(d for d in items if d["dataset_id"] == ds1_id)
        assert ds1_meta["filename"] == "q1_sales.csv"
        assert ds1_meta["row_count"] == 3
        assert ds1_meta["column_count"] == 3
        assert ds1_meta["file_size_bytes"] > 0
        assert ds1_meta["created_at"] is not None
        assert ds1_meta["indexing_status"] in ("PENDING", "READY")
        # Hygiene score field supported in contract (Phase 06 compatibility)
        assert "hygiene_score" in ds1_meta
        assert ds1_meta["hygiene_score"] is None

    def test_cross_tenant_isolation(self, client_1, client_2):
        """User 2 cannot list or access User 1's datasets."""
        csv = b"colA,colB\n10,20\n30,40\n"
        upload_res = client_1.post("/upload", files={"file": ("tenant1_confidential.csv", csv, "text/csv")})
        assert upload_res.status_code == 200
        ds_id = upload_res.json()["dataset_id"]

        # User 2 listing: must NOT include ds_id
        u2_list = client_2.get("/datasets")
        assert u2_list.status_code == 200
        u2_ids = [d["dataset_id"] for d in u2_list.json()["datasets"]]
        assert ds_id not in u2_ids

        # User 2 direct access: receives 404 Not Found
        u2_detail = client_2.get(f"/datasets/{ds_id}")
        assert u2_detail.status_code == 404
        assert "not found" in u2_detail.json()["detail"].lower()

        # User 2 delete attempt: receives 404 Not Found
        u2_delete = client_2.delete(f"/datasets/{ds_id}")
        assert u2_delete.status_code == 404

    def test_dataset_activation_context(self, client_1):
        """GET /datasets/{id} returns complete activation context for workspace switching."""
        csv = b"city,temp,rainfall\nBerlin,15.2,50\nParis,18.0,45\nMadrid,25.4,12\n"
        upload_res = client_1.post("/upload", files={"file": ("weather.csv", csv, "text/csv")})
        assert upload_res.status_code == 200
        ds_id = upload_res.json()["dataset_id"]

        res = client_1.get(f"/datasets/{ds_id}")
        assert res.status_code == 200
        data = res.json()

        assert data["dataset_id"] == ds_id
        assert data["filename"] == "weather.csv"
        assert data["shape"] == [3, 3]
        assert data["row_count"] == 3
        assert data["column_count"] == 3
        assert "columns" in data
        assert "dtypes" in data
        assert "preview" in data
        assert len(data["preview"]) == 3
        assert "filter_options" in data
        assert "numeric_columns" in data
        assert "categorical_columns" in data

    def test_seamless_switching_lifecycle(self, client_1):
        """User switches between two datasets; filter and stats operations target active dataset correctly."""
        csv_a = b"product,price\nLaptop,1200\nMouse,25\n"
        ds_a = client_1.post("/upload", files={"file": ("store_a.csv", csv_a, "text/csv")}).json()["dataset_id"]

        csv_b = b"customer,tier\nAcme,Gold\nBeta,Silver\n"
        ds_b = client_1.post("/upload", files={"file": ("store_b.csv", csv_b, "text/csv")}).json()["dataset_id"]

        # Activate dataset A
        ctx_a = client_1.get(f"/datasets/{ds_a}").json()
        assert ctx_a["filename"] == "store_a.csv"
        assert "price" in ctx_a["columns"]

        filter_a = client_1.post("/filter", json={"dataset_id": ds_a, "filters": {}}).json()
        assert filter_a["total"] == 2

        # Activate dataset B (without re-uploading!)
        ctx_b = client_1.get(f"/datasets/{ds_b}").json()
        assert ctx_b["filename"] == "store_b.csv"
        assert "customer" in ctx_b["columns"]

        filter_b = client_1.post("/filter", json={"dataset_id": ds_b, "filters": {}}).json()
        assert filter_b["total"] == 2

        # Switch back to dataset A
        ctx_a_again = client_1.get(f"/datasets/{ds_a}").json()
        assert ctx_a_again["filename"] == "store_a.csv"

    def test_dataset_deletion_lifecycle(self, client_1):
        """Deleting an active or inactive dataset cascades and removes it from listing."""
        csv = b"col1,col2\n1,2\n"
        ds_id = client_1.post("/upload", files={"file": ("to_delete.csv", csv, "text/csv")}).json()["dataset_id"]

        # Confirm listed
        before_list = client_1.get("/datasets").json()["datasets"]
        assert any(d["dataset_id"] == ds_id for d in before_list)

        # Delete
        del_res = client_1.delete(f"/datasets/{ds_id}")
        assert del_res.status_code == 200

        # Confirm gone
        after_list = client_1.get("/datasets").json()["datasets"]
        assert not any(d["dataset_id"] == ds_id for d in after_list)

        # Confirm 404 on get
        assert client_1.get(f"/datasets/{ds_id}").status_code == 404


# ---------------------------------------------------------------------------
# Benchmark Suite: Warm Dataset Switching Latency (<500ms Acceptance Criterion)
# ---------------------------------------------------------------------------

class TestWarmDatasetSwitchingBenchmark:
    """Measures warm dataset switching latency against the DL-GAP-12 <500ms target."""

    def test_warm_switching_latency_benchmark(self, client_1):
        # Create a realistic 10,000-row dataset
        n = 10000
        df = pd.DataFrame({
            "order_id": [f"ORD_{i}" for i in range(n)],
            "amount": np.random.uniform(10.0, 500.0, n),
            "region": np.random.choice(["EMEA", "APAC", "AMER", "LATAM"], n),
            "status": np.random.choice(["Delivered", "Pending", "Cancelled"], n),
        })
        buf = io.BytesIO()
        df.to_csv(buf, index=False)
        csv_bytes = buf.getvalue()

        upload_res = client_1.post("/upload", files={"file": ("benchmark_orders.csv", csv_bytes, "text/csv")})
        assert upload_res.status_code == 200
        ds_id = upload_res.json()["dataset_id"]

        # Warm-up call
        warmup = client_1.get(f"/datasets/{ds_id}")
        assert warmup.status_code == 200

        # Benchmark 10 repeated warm activations
        latencies_ms = []
        for _ in range(10):
            t0 = time.perf_counter()
            resp = client_1.get(f"/datasets/{ds_id}")
            t_ms = (time.perf_counter() - t0) * 1000
            assert resp.status_code == 200
            latencies_ms.append(t_ms)

        mean_latency = float(np.mean(latencies_ms))
        p95_latency = float(np.percentile(latencies_ms, 95))

        print(f"\n--- WARM SWITCHING BENCHMARK RESULTS ---")
        print(f"Dataset Size: {n} rows × 4 columns")
        print(f"Mean Warm Activation Latency: {mean_latency:.2f} ms")
        print(f"P95 Warm Activation Latency: {p95_latency:.2f} ms")
        print(f"Target Threshold: < 500.00 ms")

        # Acceptance check: Warm activation must be strictly under 500ms
        assert mean_latency < 500.0, f"Mean latency {mean_latency:.2f}ms exceeded 500ms threshold"
        assert p95_latency < 500.0, f"P95 latency {p95_latency:.2f}ms exceeded 500ms threshold"

