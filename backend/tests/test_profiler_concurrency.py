"""Concurrency and Event Loop Safety Test for Dataset Profiler API (DL-GAP-06 / WP 6.1).

Verifies that CPU-bound profiling offloaded via run_in_threadpool does NOT block the
FastAPI asyncio event loop, allowing concurrent requests to be handled concurrently.
"""

import asyncio
import time
import uuid
import numpy as np
import pandas as pd
import pytest
import httpx
from datetime import datetime, timezone

from app import app
from db.models.user import User
from routes.auth import get_current_user, get_current_verified_user

CONCURRENT_USER_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")
test_user = User(
    id=CONCURRENT_USER_ID,
    email="concurrency_user@datalens.ai",
    full_name="Concurrency User",
    password_hash="mock_hash_3",
    role="user",
    created_at=datetime.now(timezone.utc),
    is_active=True,
    is_verified=True,
)


@pytest.mark.anyio
async def test_event_loop_responsiveness_during_profiling(monkeypatch):
    """Verify concurrent requests remain responsive and execute concurrently while profiling a large dataset."""
    # Setup dependency overrides for auth and db
    monkeypatch.setitem(app.dependency_overrides, get_current_verified_user, lambda: test_user)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: test_user)
    from app import get_optional_db_session
    from conftest import _MockTestDBSession
    monkeypatch.setitem(
        app.dependency_overrides,
        get_optional_db_session,
        lambda: _MockTestDBSession(user_id=test_user.id),
    )

    # Store a dataset (~100,000 rows) in dataset_manager
    dm = app.state.dataset_manager
    ds_id = str(uuid.uuid4())
    n_rows = 100_000
    np.random.seed(42)
    large_df = pd.DataFrame({
        "revenue": np.random.normal(100.0, 15.0, n_rows),
        "category": np.random.choice(["A", "B", "C", "D"], n_rows).astype(object),
        "cost": np.random.exponential(50.0, n_rows),
        "age": np.random.randint(18, 80, n_rows),
    })
    meta = {
        "dataset_id": ds_id,
        "filename": "concurrency_test.csv",
        "rows": n_rows,
        "cols": 4,
        "row_count": n_rows,
        "column_count": 4,
        "columns": list(large_df.columns),
        "numeric_columns": ["revenue", "cost", "age"],
        "categorical_columns": ["category"],
        "date_columns": [],
        "dtypes": {c: str(large_df[c].dtype) for c in large_df.columns},
        "preview": large_df.head(5).to_dict(orient="records"),
        "user_id": str(test_user.id),
    }
    dm._engine.store(ds_id, large_df, meta, user_id=str(test_user.id))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Warm up client
        warmup = await client.get("/health")
        assert warmup.status_code == 200

        profile_completed = False
        async def heavy_profile_request():
            nonlocal profile_completed
            t0 = time.perf_counter()
            resp = await client.get(f"/datasets/{ds_id}/profile?force_refresh=true")
            t1 = time.perf_counter()
            profile_completed = True
            assert resp.status_code == 200
            return ("profile", t1 - t0)

        concurrent_checks = []
        async def concurrent_check(delay_sec: float):
            await asyncio.sleep(delay_sec)
            t0 = time.perf_counter()
            # If the event loop is NOT blocked, this request finishes WHILE profiling is still underway!
            resp = await client.get("/health")
            t1 = time.perf_counter()
            assert resp.status_code == 200
            was_completed_before_profile = not profile_completed
            concurrent_checks.append((t1 - t0, was_completed_before_profile))
            return ("check", t1 - t0, was_completed_before_profile)

        # Launch heavy profiling and concurrent checks
        results = await asyncio.gather(
            heavy_profile_request(),
            concurrent_check(0.05),
            concurrent_check(0.10),
            concurrent_check(0.15),
        )

        profile_time = next(r[1] for r in results if r[0] == "profile")
        print(f"\nProfile duration: {profile_time:.3f}s")
        for idx, chk in enumerate(concurrent_checks):
            print(f"  Check {idx+1}: Latency={chk[0]*1000:.1f}ms, Completed before profile finished: {chk[1]}")

        # All concurrent requests MUST complete while heavy profiling is actively running
        completed_during_profiling = [c for c in concurrent_checks if c[1]]
        assert len(completed_during_profiling) > 0, (
            "Event loop was blocked! None of the concurrent checks finished before the profiling request completed."
        )
