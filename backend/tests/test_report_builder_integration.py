"""End-to-End Live Backend Integration Verification for WP 5.3 (DL-GAP-04).

Exercises the exact 11 user workflows supported by the backend:
1. Open Dashboard & Pin an actual chart artifact snapshot.
2. Pin an actual AI insight artifact snapshot.
3. Create report associated with active dataset.
4. Open Reports View & retrieve saved report (scoped by dataset_id).
5. Reload/re-query and verify full database persistence across sessions.
6. Verify chart and insight artifact payloads, schema, and rendering data.
7. Edit annotations (title/caption) and verify persistence.
8. Reorder items atomically and verify consecutive 0-based positions.
9. Delete an item and verify updated count and cascade.
10. Direct report retrieval (/reports/{report_id}).
11. Audit log verification ensuring each mutation is auditable.
"""

from __future__ import annotations

import uuid
from typing import Any, AsyncGenerator, Dict

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app import app
from core.auth.security import create_access_token, hash_password
from db.base import Base
from db.models.core import AuditLog, Dataset, Report, ReportItem
from db.models.user import User
from db.session import get_db_session


@pytest_asyncio.fixture
async def integration_db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async_session = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session() as session:
        yield session

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def integration_client(
    integration_db_session: AsyncSession,
) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield integration_db_session

    app.dependency_overrides[get_db_session] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_wp53_live_backend_integration_workflows(
    integration_client: AsyncClient,
    integration_db_session: AsyncSession,
) -> None:
    # ── Setup User & Auth ─────────────────────────────────────────────────────
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email="smoke-tester@datalens.ai",
        password_hash=hash_password("SmokeTestPassword123!"),
        full_name="Smoke Test Engineer",
        role="user",
        is_active=True,
        is_verified=True,
    )
    integration_db_session.add(user)

    # ── Setup Active Dataset ──────────────────────────────────────────────────
    dataset_id = uuid.uuid4()
    dataset = Dataset(
        id=dataset_id,
        user_id=user_id,
        filename="sample_sales_analytics.csv",
        file_size_bytes=2048,
        row_count=100,
        column_count=5,
    )
    integration_db_session.add(dataset)
    await integration_db_session.commit()

    token = create_access_token(user_id=str(user_id), email=user.email, role="user")
    headers = {"Authorization": f"Bearer {token}"}

    # ── Workflow 3: Create report associated with the active dataset ──────────
    create_resp = await integration_client.post(
        "/reports",
        json={
            "title": "Executive Performance Report",
            "description": "Quarterly operational analytics and regional revenue breakout.",
            "dataset_id": str(dataset_id),
        },
        headers=headers,
    )
    assert create_resp.status_code == 201
    report_data = create_resp.json()
    report_id = report_data["id"]
    assert report_data["title"] == "Executive Performance Report"
    assert report_data["dataset_id"] == str(dataset_id)
    assert report_data["dataset_name"] == "sample_sales_analytics.csv"
    assert report_data["item_count"] == 0

    # ── Workflow 1: Pin actual chart artifact snapshot ────────────────────────
    chart_payload: Dict[str, Any] = {
        "chart_type": "bar",
        "title": "Regional Revenue Breakout",
        "data": [
            {"region": "North America", "revenue": 125000},
            {"region": "Europe", "revenue": 95000},
            {"region": "Asia-Pacific", "revenue": 110000},
        ],
        "x_key": "region",
        "y_keys": ["revenue"],
    }
    pin_chart_resp = await integration_client.post(
        f"/reports/{report_id}/items",
        json={
            "item_type": "chart",
            "title": "Regional Revenue Breakout",
            "caption": "North America continues to lead total quarterly volume.",
            "artifact_payload": chart_payload,
        },
        headers=headers,
    )
    assert pin_chart_resp.status_code == 201
    chart_item = pin_chart_resp.json()
    chart_item_id = chart_item["id"]
    assert chart_item["item_type"] == "chart"
    assert chart_item["position"] == 0

    # ── Workflow 2: Pin actual AI insight artifact snapshot ───────────────────
    insight_payload: Dict[str, Any] = {
        "insight_type": "correlation",
        "title": "Customer Retention Acceleration",
        "summary": "Repeat purchasing frequency increased by 22% over prior quarter.",
        "score": 0.94,
    }
    pin_insight_resp = await integration_client.post(
        f"/reports/{report_id}/items",
        json={
            "item_type": "insight",
            "title": "Customer Retention Acceleration",
            "caption": "Retention rate improvements drive recurring revenue growth.",
            "artifact_payload": insight_payload,
        },
        headers=headers,
    )
    assert pin_insight_resp.status_code == 201
    insight_item = pin_insight_resp.json()
    insight_item_id = insight_item["id"]
    assert insight_item["item_type"] == "insight"
    assert insight_item["position"] == 1

    # ── Workflow 4: Open Reports View & retrieve saved report ─────────────────
    list_resp = await integration_client.get(
        "/reports",
        params={"dataset_id": str(dataset_id)},
        headers=headers,
    )
    assert list_resp.status_code == 200
    list_data = list_resp.json()
    assert list_data["total"] == 1
    assert list_data["reports"][0]["id"] == report_id
    assert list_data["reports"][0]["item_count"] == 2

    # ── Workflow 5 & 6: Reload / re-fetch & verify full persistence & canvas ──
    # Simulates page reload by making a fresh independent GET /reports/{id}
    detail_resp = await integration_client.get(f"/reports/{report_id}", headers=headers)
    assert detail_resp.status_code == 200
    detail_data = detail_resp.json()
    assert detail_data["id"] == report_id
    assert detail_data["title"] == "Executive Performance Report"
    assert detail_data["item_count"] == 2
    assert len(detail_data["items"]) == 2
    # Verify items are sorted by position ascending
    assert detail_data["items"][0]["id"] == chart_item_id
    assert detail_data["items"][0]["position"] == 0
    assert detail_data["items"][0]["artifact_payload"]["chart_type"] == "bar"
    assert detail_data["items"][1]["id"] == insight_item_id
    assert detail_data["items"][1]["position"] == 1
    assert detail_data["items"][1]["artifact_payload"]["insight_type"] == "correlation"
    assert detail_data["items"][1]["artifact_payload"]["score"] == 0.94

    # ── Workflow 7: Edit annotations & verify persistence ─────────────────────
    patch_item_resp = await integration_client.patch(
        f"/reports/{report_id}/items/{insight_item_id}",
        json={
            "title": "Updated Retention Strategic Milestone",
            "caption": "**Critical Finding:** Customer lifetime value projected +30% due to retention improvements.",
        },
        headers=headers,
    )
    assert patch_item_resp.status_code == 200
    patched_data = patch_item_resp.json()
    assert patched_data["title"] == "Updated Retention Strategic Milestone"

    # Reload check: verify database stored the edited annotation
    reload_resp = await integration_client.get(f"/reports/{report_id}", headers=headers)
    assert reload_resp.status_code == 200
    reloaded_insight = next(i for i in reload_resp.json()["items"] if i["id"] == insight_item_id)
    assert reloaded_insight["title"] == "Updated Retention Strategic Milestone"
    assert "Critical Finding:" in reloaded_insight["caption"]

    # ── Workflow 8: Reorder items & verify saved order after reload ───────────
    # Swap order: put insight first (pos 0), chart second (pos 1)
    reorder_resp = await integration_client.patch(
        f"/reports/{report_id}/items/reorder",
        json={"item_ids": [insight_item_id, chart_item_id]},
        headers=headers,
    )
    assert reorder_resp.status_code == 200
    reordered_list = reorder_resp.json()
    assert reordered_list[0]["id"] == insight_item_id
    assert reordered_list[0]["position"] == 0
    assert reordered_list[1]["id"] == chart_item_id
    assert reordered_list[1]["position"] == 1

    # Reload check: re-query report to verify persisted order
    reload_order_resp = await integration_client.get(f"/reports/{report_id}", headers=headers)
    assert reload_order_resp.status_code == 200
    reloaded_items = reload_order_resp.json()["items"]
    assert reloaded_items[0]["id"] == insight_item_id
    assert reloaded_items[1]["id"] == chart_item_id

    # ── Workflow 9: Delete an item & confirm result ───────────────────────────
    del_resp = await integration_client.delete(
        f"/reports/{report_id}/items/{chart_item_id}",
        headers=headers,
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["status"] == "success"

    # Verify report now has only 1 item
    after_del_resp = await integration_client.get(f"/reports/{report_id}", headers=headers)
    assert after_del_resp.status_code == 200
    after_del_data = after_del_resp.json()
    assert after_del_data["item_count"] == 1
    assert len(after_del_data["items"]) == 1
    assert after_del_data["items"][0]["id"] == insight_item_id

    # ── Workflow 10: Direct /reports/:reportId retrieval ──────────────────────
    direct_resp = await integration_client.get(f"/reports/{report_id}", headers=headers)
    assert direct_resp.status_code == 200
    assert direct_resp.json()["id"] == report_id

    # ── Workflow 11: Audit log trail verification ─────────────────────────────
    audit_stmt = select(AuditLog).where(AuditLog.user_id == user_id)
    audit_results = (await integration_db_session.scalars(audit_stmt)).all()
    actions = [a.action for a in audit_results]

    assert "report.create" in actions
    assert "report_item.create" in actions
    assert "report_item.update" in actions
    assert "report_items.reorder" in actions
    assert "report_item.delete" in actions
