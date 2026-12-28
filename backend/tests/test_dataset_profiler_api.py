"""Integration and security test suite for Dataset Hygiene Profile API (DL-GAP-06 / Phase 06 WP 6.1).

Verifies:
1. Unauthenticated requests to /datasets/{dataset_id}/profile return 401.
2. Tenant isolation: User 2 cannot access or profile User 1's dataset (returns 404).
3. Nonexistent dataset returns 404.
4. Profiling returns complete scorecard payload (quality_scores, columns, recommendations, etc.).
5. Clean dataset gets Grade A and high quality score.
6. Dirty dataset (high missingness, duplicates, constant columns, outliers) detects all anomaly types.
7. Caching mechanism: cached profile returned without recomputation; force_refresh updates cache.
8. Scoped dataset list (/datasets) reflects updated hygiene_score and hygiene_status after profiling.
"""

import io
import uuid
from datetime import datetime, timezone
import pytest
import pandas as pd
from fastapi.testclient import TestClient

from app import app
from db.models.user import User
from routes.auth import get_current_user, get_current_verified_user

TENANT_1_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
TENANT_2_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")

user_1 = User(
    id=TENANT_1_ID,
    email="profiler_user1@datalens.ai",
    full_name="Profiler User One",
    password_hash="mock_hash_1",
    role="user",
    created_at=datetime.now(timezone.utc),
    is_active=True,
    is_verified=True,
)

user_2 = User(
    id=TENANT_2_ID,
    email="profiler_user2@datalens.ai",
    full_name="Profiler User Two",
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
def raw_client():
    return TestClient(app)


@pytest.fixture
def client_1(raw_client):
    return TenantClient(user_1, raw_client)


@pytest.fixture
def client_2(raw_client):
    return TenantClient(user_2, raw_client)


class TestDatasetProfilerAPI:
    """End-to-end API test suite for GET /datasets/{dataset_id}/profile."""

    def test_unauthenticated_request_rejected(self, raw_client):
        """Unauthenticated requests must be rejected with 401."""
        app.dependency_overrides.pop(get_current_verified_user, None)
        app.dependency_overrides.pop(get_current_user, None)
        dummy_id = str(uuid.uuid4())
        res = raw_client.get(f"/datasets/{dummy_id}/profile")
        assert res.status_code == 401

    def test_nonexistent_dataset_returns_404(self, client_1):
        """Nonexistent dataset ID returns 404."""
        dummy_id = str(uuid.uuid4())
        res = client_1.get(f"/datasets/{dummy_id}/profile")
        assert res.status_code == 404
        assert "not found" in res.json()["detail"].lower()

    def test_cross_tenant_isolation(self, client_1, client_2):
        """User 2 cannot access or profile User 1's dataset."""
        csv = b"colA,colB\n10,20\n30,40\n"
        up_res = client_1.post("/upload", files={"file": ("tenant1_secret.csv", csv, "text/csv")})
        assert up_res.status_code == 200
        ds_id = up_res.json()["dataset_id"]

        # User 2 attempts to fetch profile for User 1's dataset
        u2_res = client_2.get(f"/datasets/{ds_id}/profile")
        assert u2_res.status_code == 404

    def test_clean_dataset_scorecard(self, client_1):
        """Clean dataset returns Grade A scorecard with complete distributions."""
        csv = (
            b"id,product,revenue,units\n"
            b"1,Widget A,100.0,10\n"
            b"2,Widget B,150.0,15\n"
            b"3,Widget C,200.0,20\n"
            b"4,Widget D,250.0,25\n"
            b"5,Widget E,300.0,30\n"
        )
        up_res = client_1.post("/upload", files={"file": ("clean_sales.csv", csv, "text/csv")})
        assert up_res.status_code == 200
        ds_id = up_res.json()["dataset_id"]

        prof_res = client_1.get(f"/datasets/{ds_id}/profile")
        assert prof_res.status_code == 200
        data = prof_res.json()

        assert data["dataset_id"] == ds_id
        assert data["filename"] == "clean_sales.csv"
        assert data["total_rows"] == 5
        assert data["total_columns"] == 4
        assert data["total_null_cells"] == 0
        assert data["duplicate_rows_count"] == 0

        # Quality scores
        scores = data["quality_scores"]
        assert scores["completeness"] == 100.0
        assert scores["uniqueness"] == 100.0
        assert scores["consistency"] == 100.0
        assert scores["overall"] == 100.0
        assert scores["grade"] == "A"

        # Columns
        col_names = [c["name"] for c in data["columns"]]
        assert col_names == ["id", "product", "revenue", "units"]

        # Numeric distributions
        rev_col = next(c for c in data["columns"] if c["name"] == "revenue")
        assert rev_col["inferred_type"] == "numeric"
        assert rev_col["distribution"] is not None
        assert rev_col["distribution"]["mean"] == 200.0
        assert rev_col["outliers"]["iqr"]["outlier_count"] == 0

    def test_dirty_dataset_scorecard_and_recommendations(self, client_1):
        """Dirty dataset detects missingness, constant columns, duplicates, and outliers."""
        csv = (
            b"id,missing_col,constant_col,outlier_col\n"
            b"1,10.0,FIXED,10.0\n"
            b"2,,FIXED,11.0\n"
            b"3,,FIXED,500.0\n"
            b"4,,FIXED,10.5\n"
            b"5,20.0,FIXED,11.2\n"
            b"5,20.0,FIXED,11.2\n"
        )
        up_res = client_1.post("/upload", files={"file": ("dirty_data.csv", csv, "text/csv")})
        assert up_res.status_code == 200
        ds_id = up_res.json()["dataset_id"]

        prof_res = client_1.get(f"/datasets/{ds_id}/profile")
        assert prof_res.status_code == 200
        data = prof_res.json()

        assert data["total_rows"] == 6
        assert data["total_columns"] == 4
        assert data["duplicate_rows_count"] == 1
        assert data["duplicate_rows_percentage"] > 0

        # Missingness on missing_col (3 nulls out of 6 rows = 50%)
        missing_col = next(c for c in data["columns"] if c["name"] == "missing_col")
        assert missing_col["null_count"] == 3
        assert missing_col["missing_percentage"] == 50.0

        # Constant column
        const_col = next(c for c in data["columns"] if c["name"] == "constant_col")
        assert const_col["is_constant"] is True

        # Outliers on outlier_col (500.0)
        outlier_col = next(c for c in data["columns"] if c["name"] == "outlier_col")
        assert outlier_col["outliers"]["iqr"]["outlier_count"] >= 1

        # Recommendations contain all advisory triggers
        rec_types = {r["type"] for r in data["recommendations"]}
        assert "missing_data" in rec_types
        assert "constant_column" in rec_types
        assert "outliers" in rec_types
        assert "duplicates" in rec_types

        # Scores reflect impairment
        scores = data["quality_scores"]
        assert scores["overall"] < 100.0

    def test_caching_and_force_refresh(self, client_1):
        """Profile is cached after first fetch; force_refresh re-evaluates."""
        csv = b"a,b\n1,2\n3,4\n5,6\n"
        up_res = client_1.post("/upload", files={"file": ("cache_test.csv", csv, "text/csv")})
        ds_id = up_res.json()["dataset_id"]

        # First profile call computes and caches
        res1 = client_1.get(f"/datasets/{ds_id}/profile")
        assert res1.status_code == 200
        prof1 = res1.json()

        # Second profile call returns cached version
        res2 = client_1.get(f"/datasets/{ds_id}/profile")
        assert res2.status_code == 200
        prof2 = res2.json()
        assert prof1["profiled_at"] == prof2["profiled_at"]

        # Force refresh returns profile
        res3 = client_1.get(f"/datasets/{ds_id}/profile?force_refresh=true")
        assert res3.status_code == 200

        # GET /datasets now reflects hygiene_score and hygiene_status = 'ready'
        list_res = client_1.get("/datasets")
        assert list_res.status_code == 200
        items = list_res.json()["datasets"]
        ds_item = next(d for d in items if d["dataset_id"] == ds_id)
        assert ds_item["hygiene_score"] is not None
        assert ds_item["hygiene_status"] == "ready"

    def test_empty_dataset_returns_insufficient_data(self, client_1):
        """Empty dataset (headers only, zero rows) returns status='insufficient_data' and grade='N/A'."""
        dm = app.state.dataset_manager
        ds_id = str(uuid.uuid4())
        empty_df = pd.DataFrame(columns=["colA", "colB", "colC"])
        meta = {
            "dataset_id": ds_id,
            "filename": "empty_header.csv",
            "rows": 0,
            "cols": 3,
            "row_count": 0,
            "column_count": 3,
            "columns": ["colA", "colB", "colC"],
            "numeric_columns": [],
            "categorical_columns": ["colA", "colB", "colC"],
            "date_columns": [],
            "dtypes": {"colA": "object", "colB": "object", "colC": "object"},
            "preview": [],
            "user_id": str(user_1.id),
        }
        dm._engine.store(ds_id, empty_df, meta, user_id=str(user_1.id))

        prof_res = client_1.get(f"/datasets/{ds_id}/profile")
        assert prof_res.status_code == 200
        data = prof_res.json()

        assert data["total_rows"] == 0
        assert data["total_columns"] == 3
        assert data["quality_scores"]["status"] == "insufficient_data"
        assert data["quality_scores"]["grade"] == "N/A"
        assert data["quality_scores"]["overall"] is None
        assert len(data["columns"]) == 3
        assert len(data["recommendations"]) == 1
        assert "insufficient" in data["recommendations"][0]["title"].lower()

        # GET /datasets reflects hygiene_status = 'insufficient_data'
        list_res = client_1.get("/datasets")
        assert list_res.status_code == 200
        items = list_res.json()["datasets"]
        ds_item = next(d for d in items if d["dataset_id"] == ds_id)
        assert ds_item["hygiene_status"] == "insufficient_data"
        assert ds_item["hygiene_grade"] == "N/A"
        assert ds_item["hygiene_score"] is None

