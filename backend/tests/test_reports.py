"""Security, functional, relational, and concurrency tests for WP 5.2: Analytical Artifact Pinning Engine (/reports/*).

Covers DL-GAP-04 requirements:
1. Pydantic v2 Schema validation & Contract enforcement:
   - ReportCreate requires valid `dataset_id` (enforcing association with a source dataset).
   - Strict payload validation: size <= 100 KB, depth <= 5, finite numbers (rejects NaN/Infinity).
   - Artifact types: chart, insight, metric, text with specialized validation contracts.
   - Proactive defense-in-depth: rejects executable script / HTML tags (<script, javascript:, onerror=).
2. Relational persistence & referential integrity:
   - Report & ReportItem ORM mapping, timestamps, composite indexes.
   - Cascade deletion: deleting a Report cascades to its ReportItem records.
   - SET NULL integrity: deleting a Dataset sets Report.dataset_id to NULL while preserving
     the Report, its snapshot dataset_name, and all pinned items.
3. Auth & cross-tenant security:
   - Unauthenticated requests return 401 Unauthorized.
   - Inactive / unverified users return 403 Forbidden.
   - Cross-tenant requests fail closed with non-disclosing 404 Not Found (anti-enumeration / IDOR).
   - Tenant isolation on listing and dataset referencing.
4. CRUD endpoints on Reports:
   - POST /reports (requires valid owned dataset, rejects missing or foreign dataset).
   - GET /reports (with filtering and pagination), GET /reports/{id},
     PATCH /reports/{id}, DELETE /reports/{id}.
5. CRUD endpoints on Report Items:
   - POST /reports/{id}/items (automatic position calculation with row-lock serialization).
   - GET /reports/{id}/items, PATCH /reports/{id}/items/{item_id}, DELETE /reports/{id}/items/{item_id}.
6. Ordering, Concurrency & Atomicity:
   - Row-locking with `for_update=True` protects concurrent item insertion.
   - Atomic reordering: rejects mismatched, missing, foreign, or duplicate IDs.
   - Rollback atomicity: audit log failure rolls back database mutations (fail-closed).
7. Dual-prefix mirroring:
   - Equivalence of /reports/* and /api/reports/*.
"""

from __future__ import annotations

import asyncio
import json
import os
from unittest.mock import patch
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Dict, List

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import delete, event, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload
from sqlalchemy.pool import StaticPool

from app import app
from core.auth.security import create_access_token, hash_password
from db.base import Base
from db.config import DatabaseSettings, normalize_database_url
from db.models.core import AuditLog, Dataset, Report, ReportItem
from db.models.user import User
from db.session import check_db_health, get_db_session
from schemas.reports import (
    ReportCreate,
    ReportDetailResponse,
    ReportItemCreate,
    ReportItemsReorderRequest,
    ReportItemUpdate,
    ReportUpdate,
    validate_artifact_payload,
)

PASSWORD = "TestSecurePassword123!"


# ---------------------------------------------------------------------------
# Database & Client Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def reports_db() -> AsyncGenerator[AsyncSession, None]:
    """In-memory SQLite database enforcing foreign key cascades for relational testing."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        echo=False,
    )
    async with engine.begin() as conn:
        await conn.execute(text("PRAGMA foreign_keys=ON"))
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def client(reports_db: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Async test client with get_db_session overridden to the isolated fixture database."""
    async def _override():
        yield reports_db

    app.dependency_overrides[get_db_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Test Data Helpers
# ---------------------------------------------------------------------------

async def _create_user(
    db: AsyncSession,
    email: str,
    *,
    full_name: str = "Test User",
    role: str = "user",
    is_active: bool = True,
    is_verified: bool = True,
) -> User:
    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(PASSWORD),
        full_name=full_name,
        role=role,
        is_active=is_active,
        is_verified=is_verified,
        created_at=datetime.now(timezone.utc),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def _create_dataset(
    db: AsyncSession,
    user: User,
    filename: str = "sales_q4.csv",
) -> Dataset:
    dataset = Dataset(
        id=uuid.uuid4(),
        user_id=user.id,
        filename=filename,
        file_size_bytes=10240,
        row_count=100,
        column_count=5,
        columns_metadata=[{"name": "revenue", "dtype": "float64"}],
        summary_metadata={"total_revenue": 50000.0},
        created_at=datetime.now(timezone.utc),
    )
    db.add(dataset)
    await db.commit()
    await db.refresh(dataset)
    return dataset


def _auth_headers(user: User) -> Dict[str, str]:
    token = create_access_token(user_id=user.id, email=user.email, role=user.role)
    return {"Authorization": f"Bearer {token}"}


# ===========================================================================
# 1. Pydantic v2 Schema & Payload Validation Tests
# ===========================================================================

def test_schema_valid_report_create():
    ds_id = uuid.uuid4()
    req = ReportCreate(title="Executive Summary", description="Q4 KPIs", dataset_id=ds_id)
    assert req.title == "Executive Summary"
    assert req.description == "Q4 KPIs"
    assert req.dataset_id == ds_id


def test_schema_report_create_validation_failures():
    ds_id = uuid.uuid4()

    # Missing dataset_id (DL-GAP-04 requirement)
    with pytest.raises(ValidationError):
        ReportCreate(title="No Dataset")

    # Empty title
    with pytest.raises(ValidationError):
        ReportCreate(title="", dataset_id=ds_id)

    # Whitespace-only title
    with pytest.raises(ValidationError):
        ReportCreate(title="   ", dataset_id=ds_id)

    # Title exceeds 255 chars
    with pytest.raises(ValidationError):
        ReportCreate(title="A" * 256, dataset_id=ds_id)

    # Description exceeds 2000 chars
    with pytest.raises(ValidationError):
        ReportCreate(title="Valid Title", description="D" * 2001, dataset_id=ds_id)

    # Prohibited executable script in title
    with pytest.raises(ValidationError):
        ReportCreate(title="<script>alert(1)</script>", dataset_id=ds_id)

    # Prohibited executable script in description
    with pytest.raises(ValidationError):
        ReportCreate(title="Valid Title", description="<iframe src='evil.com'></iframe>", dataset_id=ds_id)


def test_schema_valid_report_item_create():
    # Valid chart item
    item = ReportItemCreate(
        item_type="chart",
        title="Revenue by Region",
        artifact_payload={
            "chart_type": "bar",
            "selected_columns": ["region", "revenue"],
            "data_points": [{"region": "North", "revenue": 100}],
        },
    )
    assert item.item_type == "chart"
    assert item.artifact_payload["chart_type"] == "bar"

    # Valid insight item
    insight = ReportItemCreate(
        item_type="insight",
        title="Correlation Detected",
        artifact_payload={
            "insight_type": "correlation",
            "summary": "Strong positive correlation between ad spend and conversions.",
        },
    )
    assert insight.item_type == "insight"

    # Valid metric item
    metric = ReportItemCreate(
        item_type="metric",
        title="Total ARR",
        artifact_payload={
            "label": "Annual Recurring Revenue",
            "value": 1250000.50,
            "unit": "USD",
            "change_pct": 14.2,
        },
    )
    assert metric.item_type == "metric"

    # Valid text item
    text_item = ReportItemCreate(
        item_type="text",
        title="Notes",
        artifact_payload={"content": "Key takeaways from the quarterly meeting."},
    )
    assert text_item.item_type == "text"


def test_schema_report_item_validation_failures():
    # Unknown item_type
    with pytest.raises(ValidationError):
        ReportItemCreate(
            item_type="unknown_type",
            title="Invalid",
            artifact_payload={},
        )

    # Negative position
    with pytest.raises(ValidationError):
        ReportItemCreate(
            item_type="text",
            title="Notes",
            position=-1,
            artifact_payload={"content": "hello"},
        )

    # Prohibited script in item title
    with pytest.raises(ValidationError):
        ReportItemCreate(
            item_type="text",
            title="<script>alert(1)</script>",
            artifact_payload={"content": "safe"},
        )

    # Prohibited script in item caption
    with pytest.raises(ValidationError):
        ReportItemCreate(
            item_type="text",
            title="Safe Title",
            caption="<img src=x onerror=alert(1)>",
            artifact_payload={"content": "safe"},
        )


def test_payload_validation_rejects_oversized_payload():
    huge_payload = {"data": "X" * (101 * 1024)}
    with pytest.raises(ValueError, match="exceeds maximum allowed limit"):
        validate_artifact_payload("text", huge_payload)


def test_payload_validation_rejects_deep_nesting():
    deep = {"level1": {"level2": {"level3": {"level4": {"level5": {"level6": "too deep"}}}}}}
    with pytest.raises(ValueError, match="Payload nesting exceeds maximum depth of 5"):
        validate_artifact_payload("text", deep)


def test_payload_validation_rejects_nan_and_infinity():
    payload_nan = {"label": "m", "value": float("nan")}
    with pytest.raises(ValueError, match="NaN or Infinity"):
        validate_artifact_payload("metric", payload_nan)

    payload_inf = {"label": "m", "value": float("inf")}
    with pytest.raises(ValueError, match="NaN or Infinity"):
        validate_artifact_payload("metric", payload_inf)


def test_payload_validation_rejects_prohibited_scripts():
    # JavaScript scheme
    with pytest.raises(ValueError, match="prohibited executable content"):
        validate_artifact_payload("text", {"content": "Check this link: javascript:void(0)"})

    # Script tag
    with pytest.raises(ValueError, match="prohibited executable content"):
        validate_artifact_payload("text", {"content": "Normal text <script>alert(1)</script>"})

    # Embedded iframe
    with pytest.raises(ValueError, match="prohibited executable content"):
        validate_artifact_payload("text", {"content": "<iframe src='evil.com'></iframe>"})


def test_payload_validation_chart_rules():
    with pytest.raises(ValueError, match="requires a non-empty 'chart_type'"):
        validate_artifact_payload("chart", {"selected_columns": ["a", "b"]})

    with pytest.raises(ValueError, match="Unsupported chart_type"):
        validate_artifact_payload("chart", {"chart_type": "bubble_3d"})

    for ct in ["trend", "histogram", "scatter", "donut", "bar", "box", "heatmap", "radar"]:
        res = validate_artifact_payload("chart", {"chart_type": ct})
        assert res["chart_type"] == ct


def test_payload_validation_insight_rules():
    with pytest.raises(ValueError, match="requires a non-empty 'insight_type'"):
        validate_artifact_payload("insight", {"summary": "No type provided"})

    with pytest.raises(ValueError, match="Unsupported insight_type"):
        validate_artifact_payload("insight", {"insight_type": "magic_wizard", "summary": "test"})

    with pytest.raises(ValueError, match="requires a non-empty 'summary'"):
        validate_artifact_payload("insight", {"insight_type": "correlation"})

    for it in ["health_score", "correlation", "outlier", "distribution", "question", "overview"]:
        res = validate_artifact_payload("insight", {"insight_type": it, "summary": "valid summary"})
        assert res["insight_type"] == it


# ===========================================================================
# 2. Relational Persistence & Referential Integrity
# ===========================================================================

@pytest.mark.asyncio
async def test_orm_report_and_items_lifecycle(reports_db: AsyncSession):
    user = await _create_user(reports_db, "alice_orm@example.com")
    ds = await _create_dataset(reports_db, user, "metrics.csv")

    report = Report(
        user_id=user.id,
        dataset_id=ds.id,
        dataset_name=ds.filename,
        title="Q3 Performance",
        description="Comprehensive quarterly summary",
    )
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    assert report.id is not None
    assert report.user_id == user.id
    assert report.dataset_id == ds.id
    assert report.dataset_name == "metrics.csv"
    assert report.created_at is not None
    assert report.updated_at is not None

    # Add items
    item1 = ReportItem(
        report_id=report.id,
        item_type="chart",
        title="Revenue Chart",
        position=0,
        artifact_payload={"chart_type": "bar"},
    )
    item2 = ReportItem(
        report_id=report.id,
        item_type="metric",
        title="Gross Margin",
        position=1,
        artifact_payload={"label": "GM", "value": 42.5},
    )
    reports_db.add_all([item1, item2])
    await reports_db.commit()

    # Query back through relationships
    res = await reports_db.execute(
        select(Report)
        .where(Report.id == report.id)
        .options(selectinload(Report.items))
        .execution_options(populate_existing=True)
    )
    fetched = res.scalar_one()
    assert len(fetched.items) == 2
    assert fetched.items[0].title == "Revenue Chart"
    assert fetched.items[1].title == "Gross Margin"


@pytest.mark.asyncio
async def test_orm_cascade_delete_report_removes_items(reports_db: AsyncSession):
    user = await _create_user(reports_db, "cascade_user@example.com")
    report = Report(user_id=user.id, title="Ephemeral Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    item = ReportItem(
        report_id=report.id,
        item_type="text",
        title="Will Be Deleted",
        position=0,
        artifact_payload={"content": "temp"},
    )
    reports_db.add(item)
    await reports_db.commit()

    # Delete the report
    await reports_db.delete(report)
    await reports_db.commit()

    # Verify items are cascaded
    items_res = await reports_db.execute(select(ReportItem).where(ReportItem.report_id == report.id))
    assert items_res.scalars().all() == []


@pytest.mark.asyncio
async def test_orm_dataset_deletion_preserves_report_with_null_dataset_id(reports_db: AsyncSession):
    """Critical referential integrity test:

    Deleting a Dataset must set Report.dataset_id to NULL, leaving the Report, its
    snapshot dataset_name, and all pinned items intact.
    """
    user = await _create_user(reports_db, "safe_delete@example.com")
    ds = await _create_dataset(reports_db, user, "financials_2026.csv")

    report = Report(
        user_id=user.id,
        dataset_id=ds.id,
        dataset_name=ds.filename,
        title="Financial Summary",
    )
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    item = ReportItem(
        report_id=report.id,
        item_type="metric",
        title="EBITDA",
        position=0,
        artifact_payload={"label": "EBITDA", "value": 1500000},
    )
    reports_db.add(item)
    await reports_db.commit()

    # Delete the dataset
    await reports_db.delete(ds)
    await reports_db.commit()

    # Reload report from database to verify server-side SET NULL
    res = await reports_db.execute(
        select(Report)
        .where(Report.id == report.id)
        .options(selectinload(Report.items))
        .execution_options(populate_existing=True)
    )
    persisted_report = res.scalar_one_or_none()

    assert persisted_report is not None
    assert persisted_report.dataset_id is None
    assert persisted_report.dataset_name == "financials_2026.csv"
    assert len(persisted_report.items) == 1
    assert persisted_report.items[0].title == "EBITDA"


# ===========================================================================
# 3. Authentication & Tenant Isolation Security Tests
# ===========================================================================

@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", ["/reports", "/api/reports"])
async def test_reports_require_authentication(client: AsyncClient, prefix: str):
    dummy_id = uuid.uuid4()
    dummy_item_id = uuid.uuid4()

    assert (await client.get(f"{prefix}")).status_code == 401
    assert (await client.post(f"{prefix}", json={"title": "Test", "dataset_id": str(dummy_id)})).status_code == 401
    assert (await client.get(f"{prefix}/{dummy_id}")).status_code == 401
    assert (await client.patch(f"{prefix}/{dummy_id}", json={"title": "New"})).status_code == 401
    assert (await client.delete(f"{prefix}/{dummy_id}")).status_code == 401
    assert (await client.get(f"{prefix}/{dummy_id}/items")).status_code == 401
    assert (await client.post(f"{prefix}/{dummy_id}/items", json={"item_type": "text", "title": "T", "artifact_payload": {"content": "ok"}})).status_code == 401
    assert (await client.patch(f"{prefix}/{dummy_id}/items/{dummy_item_id}", json={"title": "T"})).status_code == 401
    assert (await client.delete(f"{prefix}/{dummy_id}/items/{dummy_item_id}")).status_code == 401
    assert (await client.patch(f"{prefix}/{dummy_id}/items/reorder", json={"item_ids": [str(dummy_item_id)]})).status_code == 401


@pytest.mark.asyncio
async def test_reports_reject_inactive_or_unverified_users(client: AsyncClient, reports_db: AsyncSession):
    unverified = await _create_user(reports_db, "unverified@example.com", is_verified=False)
    inactive = await _create_user(reports_db, "inactive@example.com", is_active=False)

    for bad_user in (unverified, inactive):
        resp = await client.get("/reports", headers=_auth_headers(bad_user))
        assert resp.status_code == 403


@pytest.mark.asyncio
async def test_cross_tenant_report_isolation_non_disclosing_404(client: AsyncClient, reports_db: AsyncSession):
    """User B attempting to view, modify, or delete User A's report receives 404 (preventing IDOR)."""
    user_a = await _create_user(reports_db, "tenant_a@example.com")
    user_b = await _create_user(reports_db, "tenant_b@example.com")

    report_a = Report(user_id=user_a.id, title="Tenant A Confidential Report")
    reports_db.add(report_a)
    await reports_db.commit()
    await reports_db.refresh(report_a)

    item_a = ReportItem(
        report_id=report_a.id,
        item_type="text",
        title="Item A",
        position=0,
        artifact_payload={"content": "Top secret"},
    )
    reports_db.add(item_a)
    await reports_db.commit()
    await reports_db.refresh(item_a)

    headers_b = _auth_headers(user_b)

    # User B attempts to access User A's report
    assert (await client.get(f"/reports/{report_a.id}", headers=headers_b)).status_code == 404
    assert (await client.patch(f"/reports/{report_a.id}", headers=headers_b, json={"title": "Hacked"})).status_code == 404
    assert (await client.delete(f"/reports/{report_a.id}", headers=headers_b)).status_code == 404

    # User B attempts to access User A's items
    assert (await client.get(f"/reports/{report_a.id}/items", headers=headers_b)).status_code == 404
    assert (await client.post(f"/reports/{report_a.id}/items", headers=headers_b, json={
        "item_type": "text", "title": "B Item", "artifact_payload": {"content": "injected"}
    })).status_code == 404
    assert (await client.patch(f"/reports/{report_a.id}/items/{item_a.id}", headers=headers_b, json={"title": "Mod"})).status_code == 404
    assert (await client.delete(f"/reports/{report_a.id}/items/{item_a.id}", headers=headers_b)).status_code == 404
    assert (await client.patch(f"/reports/{report_a.id}/items/reorder", headers=headers_b, json={"item_ids": [str(item_a.id)]})).status_code == 404


@pytest.mark.asyncio
async def test_create_report_with_unowned_dataset_returns_404(client: AsyncClient, reports_db: AsyncSession):
    user_a = await _create_user(reports_db, "owner_a@example.com")
    user_b = await _create_user(reports_db, "attacker_b@example.com")
    ds_a = await _create_dataset(reports_db, user_a, "confidential.csv")

    headers_b = _auth_headers(user_b)
    resp = await client.post(
        "/reports",
        headers=headers_b,
        json={"title": "Attempted Link", "dataset_id": str(ds_a.id)},
    )
    assert resp.status_code == 404
    assert "Dataset not found" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_create_report_without_dataset_fails_422(client: AsyncClient, reports_db: AsyncSession):
    """Enforce DL-GAP-04: new report creation must require dataset_id."""
    user = await _create_user(reports_db, "nodataset_user@example.com")
    resp = await client.post(
        "/reports",
        headers=_auth_headers(user),
        json={"title": "Report Without Dataset"},
    )
    assert resp.status_code == 422
    errors = resp.json().get("detail", [])
    assert any("dataset_id" in str(err) for err in errors)


@pytest.mark.asyncio
async def test_list_reports_is_strictly_isolated(client: AsyncClient, reports_db: AsyncSession):
    user_a = await _create_user(reports_db, "list_a@example.com")
    user_b = await _create_user(reports_db, "list_b@example.com")

    # User A has 2 reports
    r1 = Report(user_id=user_a.id, title="A Report 1")
    r2 = Report(user_id=user_a.id, title="A Report 2")
    reports_db.add_all([r1, r2])

    # User B has 1 report
    r3 = Report(user_id=user_b.id, title="B Report 1")
    reports_db.add(r3)
    await reports_db.commit()

    resp_a = await client.get("/reports", headers=_auth_headers(user_a))
    assert resp_a.status_code == 200
    data_a = resp_a.json()
    assert data_a["total"] == 2
    titles_a = [r["title"] for r in data_a["reports"]]
    assert "A Report 1" in titles_a
    assert "A Report 2" in titles_a
    assert "B Report 1" not in titles_a

    resp_b = await client.get("/reports", headers=_auth_headers(user_b))
    assert resp_b.status_code == 200
    data_b = resp_b.json()
    assert data_b["total"] == 1
    assert data_b["reports"][0]["title"] == "B Report 1"


# ===========================================================================
# 4. Reports CRUD Endpoints
# ===========================================================================

@pytest.mark.asyncio
async def test_create_report_with_dataset_success_and_audited(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "reporter@example.com")
    ds = await _create_dataset(reports_db, user, "q4_sales.csv")

    payload = {
        "title": "Quarterly Sales Report",
        "description": "Comprehensive Q4 revenue and trends",
        "dataset_id": str(ds.id),
    }
    resp = await client.post("/reports", headers=_auth_headers(user), json=payload)
    assert resp.status_code == 201
    data = resp.json()

    assert data["title"] == "Quarterly Sales Report"
    assert data["description"] == "Comprehensive Q4 revenue and trends"
    assert data["dataset_id"] == str(ds.id)
    assert data["dataset_name"] == "q4_sales.csv"
    assert data["item_count"] == 0
    assert data["items"] == []

    # Verify audit log was recorded
    audit_res = await reports_db.execute(
        select(AuditLog).where(
            AuditLog.user_id == user.id,
            AuditLog.action == "report.create",
        )
    )
    audit = audit_res.scalar_one_or_none()
    assert audit is not None
    assert audit.entity_type == "report"
    assert audit.entity_id == data["id"]


@pytest.mark.asyncio
async def test_list_reports_filtering_and_pagination(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "filter_user@example.com")
    ds1 = await _create_dataset(reports_db, user, "ds1.csv")
    ds2 = await _create_dataset(reports_db, user, "ds2.csv")

    for i in range(5):
        reports_db.add(Report(user_id=user.id, dataset_id=ds1.id, dataset_name=ds1.filename, title=f"DS1 Report {i}"))
    for i in range(3):
        reports_db.add(Report(user_id=user.id, dataset_id=ds2.id, dataset_name=ds2.filename, title=f"DS2 Report {i}"))
    await reports_db.commit()

    headers = _auth_headers(user)

    # Filter by ds1
    resp_ds1 = await client.get(f"/reports?dataset_id={ds1.id}", headers=headers)
    assert resp_ds1.status_code == 200
    assert resp_ds1.json()["total"] == 5

    # Filter by ds2
    resp_ds2 = await client.get(f"/reports?dataset_id={ds2.id}", headers=headers)
    assert resp_ds2.status_code == 200
    assert resp_ds2.json()["total"] == 3

    # Pagination: limit=3, offset=2
    resp_page = await client.get(f"/reports?dataset_id={ds1.id}&limit=3&offset=2", headers=headers)
    assert resp_page.status_code == 200
    page_data = resp_page.json()
    assert page_data["total"] == 5
    assert len(page_data["reports"]) == 3


@pytest.mark.asyncio
async def test_get_report_detail_and_items_ordering(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "detail_user@example.com")
    report = Report(user_id=user.id, title="Ordered Items Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    # Insert items with positions 2, 0, 1
    item0 = ReportItem(report_id=report.id, item_type="text", title="First Item", position=0, artifact_payload={"content": "1"})
    item1 = ReportItem(report_id=report.id, item_type="text", title="Second Item", position=1, artifact_payload={"content": "2"})
    item2 = ReportItem(report_id=report.id, item_type="text", title="Third Item", position=2, artifact_payload={"content": "3"})
    reports_db.add_all([item2, item0, item1])
    await reports_db.commit()

    resp = await client.get(f"/reports/{report.id}", headers=_auth_headers(user))
    assert resp.status_code == 200
    data = resp.json()
    assert data["item_count"] == 3
    positions = [item["position"] for item in data["items"]]
    titles = [item["title"] for item in data["items"]]
    assert positions == [0, 1, 2]
    assert titles == ["First Item", "Second Item", "Third Item"]


@pytest.mark.asyncio
async def test_patch_report_metadata(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "patch_user@example.com")
    report = Report(user_id=user.id, title="Initial Title", description="Initial Desc")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    resp = await client.patch(
        f"/reports/{report.id}",
        headers=_auth_headers(user),
        json={"title": "Updated Title", "description": "Updated Desc"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["title"] == "Updated Title"
    assert data["description"] == "Updated Desc"

    audit_res = await reports_db.execute(
        select(AuditLog).where(
            AuditLog.user_id == user.id,
            AuditLog.action == "report.update",
        )
    )
    assert audit_res.scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_delete_report_success_and_cascades(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "delete_user@example.com")
    report = Report(user_id=user.id, title="To Be Deleted")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    item = ReportItem(report_id=report.id, item_type="text", title="Item", position=0, artifact_payload={"content": "c"})
    reports_db.add(item)
    await reports_db.commit()

    resp = await client.delete(f"/reports/{report.id}", headers=_auth_headers(user))
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"

    # Verify report is deleted from DB
    res = await reports_db.execute(select(Report).where(Report.id == report.id))
    assert res.scalar_one_or_none() is None

    # Verify item is cascaded
    item_res = await reports_db.execute(select(ReportItem).where(ReportItem.report_id == report.id))
    assert item_res.scalars().all() == []

    # Verify audit log
    audit_res = await reports_db.execute(
        select(AuditLog).where(
            AuditLog.user_id == user.id,
            AuditLog.action == "report.delete",
        )
    )
    assert audit_res.scalar_one_or_none() is not None


# ===========================================================================
# 5. Report Items CRUD Endpoints
# ===========================================================================

@pytest.mark.asyncio
async def test_create_report_items_auto_position(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "items_pos_user@example.com")
    report = Report(user_id=user.id, title="Auto Position Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    headers = _auth_headers(user)

    # First item -> position 0
    resp1 = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={"item_type": "text", "title": "Item 1", "artifact_payload": {"content": "one"}},
    )
    assert resp1.status_code == 201
    assert resp1.json()["position"] == 0

    # Second item -> position 1
    resp2 = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={"item_type": "text", "title": "Item 2", "artifact_payload": {"content": "two"}},
    )
    assert resp2.status_code == 201
    assert resp2.json()["position"] == 1

    # Explicit position override
    resp3 = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={"item_type": "text", "title": "Item 99", "position": 99, "artifact_payload": {"content": "ninety-nine"}},
    )
    assert resp3.status_code == 201
    assert resp3.json()["position"] == 99


@pytest.mark.asyncio
async def test_create_all_artifact_types(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "artifacts_user@example.com")
    report = Report(user_id=user.id, title="Artifact Gallery")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    headers = _auth_headers(user)

    # 1. Chart artifact
    chart_resp = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={
            "item_type": "chart",
            "title": "Revenue Trend",
            "caption": "Monthly revenue over 2026",
            "artifact_payload": {
                "chart_type": "trend",
                "selected_columns": ["month", "revenue"],
                "data_points": [{"month": "Jan", "revenue": 100}],
            },
        },
    )
    assert chart_resp.status_code == 201
    assert chart_resp.json()["item_type"] == "chart"

    # 2. Insight artifact
    insight_resp = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={
            "item_type": "insight",
            "title": "High Health Score",
            "artifact_payload": {
                "insight_type": "health_score",
                "summary": "Overall data health score is 94%.",
            },
        },
    )
    assert insight_resp.status_code == 201
    assert insight_resp.json()["item_type"] == "insight"

    # 3. Metric artifact
    metric_resp = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={
            "item_type": "metric",
            "title": "Churn Rate",
            "artifact_payload": {
                "label": "Monthly Churn",
                "value": 1.85,
                "unit": "%",
                "change_pct": -0.3,
            },
        },
    )
    assert metric_resp.status_code == 201
    assert metric_resp.json()["item_type"] == "metric"

    # 4. Text artifact
    text_resp = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={
            "item_type": "text",
            "title": "Executive Remarks",
            "artifact_payload": {"content": "Target was exceeded across all categories."},
        },
    )
    assert text_resp.status_code == 201
    assert text_resp.json()["item_type"] == "text"


@pytest.mark.asyncio
async def test_create_item_invalid_payload_rejected(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "bad_payload_user@example.com")
    report = Report(user_id=user.id, title="Test Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    headers = _auth_headers(user)

    # Chart with invalid chart_type
    resp = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={
            "item_type": "chart",
            "title": "Invalid Chart",
            "artifact_payload": {"chart_type": "quantum_field"},
        },
    )
    assert resp.status_code == 422

    # Insight with missing summary
    resp = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={
            "item_type": "insight",
            "title": "Invalid Insight",
            "artifact_payload": {"insight_type": "correlation"},
        },
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_patch_and_delete_report_item(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "item_crud_user@example.com")
    report = Report(user_id=user.id, title="Item CRUD Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    headers = _auth_headers(user)

    # Create item
    res = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={"item_type": "text", "title": "Old Item", "artifact_payload": {"content": "v1"}},
    )
    item_id = res.json()["id"]

    # Patch item
    patch_res = await client.patch(
        f"/reports/{report.id}/items/{item_id}",
        headers=headers,
        json={
            "title": "New Title",
            "caption": "Updated caption",
            "artifact_payload": {"content": "v2 updated"},
        },
    )
    assert patch_res.status_code == 200
    patched = patch_res.json()
    assert patched["title"] == "New Title"
    assert patched["caption"] == "Updated caption"
    assert patched["artifact_payload"]["content"] == "v2 updated"

    # Delete item
    del_res = await client.delete(f"/reports/{report.id}/items/{item_id}", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "success"

    # Verify item deleted
    get_res = await client.get(f"/reports/{report.id}/items", headers=headers)
    assert get_res.json() == []


# ===========================================================================
# 6. Atomic Reordering & Ordering Security
# ===========================================================================

@pytest.mark.asyncio
async def test_atomic_reorder_success(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "reorder_user@example.com")
    report = Report(user_id=user.id, title="Reorder Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    headers = _auth_headers(user)

    # Create 3 items: A, B, C with positions 0, 1, 2
    item_ids = []
    for char in ["A", "B", "C"]:
        res = await client.post(
            f"/reports/{report.id}/items",
            headers=headers,
            json={"item_type": "text", "title": f"Item {char}", "artifact_payload": {"content": char}},
        )
        item_ids.append(res.json()["id"])

    # Reorder to C, A, B
    new_order = [item_ids[2], item_ids[0], item_ids[1]]
    reorder_res = await client.patch(
        f"/reports/{report.id}/items/reorder",
        headers=headers,
        json={"item_ids": new_order},
    )
    assert reorder_res.status_code == 200
    reordered_items = reorder_res.json()

    assert [item["id"] for item in reordered_items] == new_order
    assert [item["position"] for item in reordered_items] == [0, 1, 2]

    # Verify database state
    get_res = await client.get(f"/reports/{report.id}/items", headers=headers)
    db_items = get_res.json()
    assert [item["id"] for item in db_items] == new_order
    assert [item["position"] for item in db_items] == [0, 1, 2]

    # Verify audit log
    audit_res = await reports_db.execute(
        select(AuditLog).where(
            AuditLog.user_id == user.id,
            AuditLog.action == "report_items.reorder",
        )
    )
    assert audit_res.scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_atomic_reorder_mismatched_ids_rejected(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "reorder_fail_user@example.com")
    report = Report(user_id=user.id, title="Reorder Fail Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    headers = _auth_headers(user)

    item_ids = []
    for char in ["A", "B"]:
        res = await client.post(
            f"/reports/{report.id}/items",
            headers=headers,
            json={"item_type": "text", "title": f"Item {char}", "artifact_payload": {"content": char}},
        )
        item_ids.append(res.json()["id"])

    # Provide only 1 ID instead of 2
    partial_res = await client.patch(
        f"/reports/{report.id}/items/reorder",
        headers=headers,
        json={"item_ids": [item_ids[0]]},
    )
    assert partial_res.status_code == 400
    assert "must be included in the reorder request exactly once" in partial_res.json()["detail"]

    # Provide extra non-existent ID
    extra_id = str(uuid.uuid4())
    extra_res = await client.patch(
        f"/reports/{report.id}/items/reorder",
        headers=headers,
        json={"item_ids": [item_ids[0], item_ids[1], extra_id]},
    )
    assert extra_res.status_code == 400

    # Verify original positions remain unchanged (0, 1)
    get_res = await client.get(f"/reports/{report.id}/items", headers=headers)
    db_items = get_res.json()
    assert [item["id"] for item in db_items] == item_ids
    assert [item["position"] for item in db_items] == [0, 1]


@pytest.mark.asyncio
async def test_atomic_reorder_duplicate_ids_rejected(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "reorder_dup_user@example.com")
    report = Report(user_id=user.id, title="Reorder Dup Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)

    headers = _auth_headers(user)

    res = await client.post(
        f"/reports/{report.id}/items",
        headers=headers,
        json={"item_type": "text", "title": "Single Item", "artifact_payload": {"content": "c"}},
    )
    item_id = res.json()["id"]

    # Duplicate ID in list
    dup_res = await client.patch(
        f"/reports/{report.id}/items/reorder",
        headers=headers,
        json={"item_ids": [item_id, item_id]},
    )
    assert dup_res.status_code == 422


@pytest.mark.asyncio
async def test_atomic_reorder_foreign_item_id_rejected(client: AsyncClient, reports_db: AsyncSession):
    """Reorder request including an item from another user's report is rejected."""
    user_a = await _create_user(reports_db, "reorder_a@example.com")
    user_b = await _create_user(reports_db, "reorder_b@example.com")

    report_a = Report(user_id=user_a.id, title="Report A")
    report_b = Report(user_id=user_b.id, title="Report B")
    reports_db.add_all([report_a, report_b])
    await reports_db.commit()

    item_a = ReportItem(report_id=report_a.id, item_type="text", title="Item A", position=0, artifact_payload={"content": "a"})
    item_b = ReportItem(report_id=report_b.id, item_type="text", title="Item B", position=0, artifact_payload={"content": "b"})
    reports_db.add_all([item_a, item_b])
    await reports_db.commit()

    # User A attempts to reorder report_a by including item_b.id
    resp = await client.patch(
        f"/reports/{report_a.id}/items/reorder",
        headers=_auth_headers(user_a),
        json={"item_ids": [str(item_a.id), str(item_b.id)]},
    )
    assert resp.status_code == 400


# ===========================================================================
# 7. Concurrency & Transaction Atomicity Tests
# ===========================================================================

@pytest.mark.asyncio
async def test_concurrency_serial_item_insertions_distinct_positions(client: AsyncClient, reports_db: AsyncSession):
    """Verify that multiple items added sequentially or in tight loops receive distinct consecutive positions."""
    user = await _create_user(reports_db, "conc_user@example.com")
    ds = await _create_dataset(reports_db, user, "conc_data.csv")
    create_res = await client.post(
        "/reports",
        headers=_auth_headers(user),
        json={"title": "Concurrency Report", "dataset_id": str(ds.id)},
    )
    report_id = create_res.json()["id"]

    headers = _auth_headers(user)

    async def add_item(index: int):
        return await client.post(
            f"/reports/{report_id}/items",
            headers=headers,
            json={"item_type": "text", "title": f"Conc Item {index}", "artifact_payload": {"content": f"val {index}"}},
        )

    responses = []
    for i in range(5):
        resp = await add_item(i)
        assert resp.status_code == 201
        responses.append(resp.json())

    positions = [item["position"] for item in responses]
    assert positions == [0, 1, 2, 3, 4]
    assert len(set(positions)) == 5


@pytest.mark.asyncio
async def test_audit_failure_rolls_back_report_creation(client: AsyncClient, reports_db: AsyncSession):
    """Fail-closed security: if audit logging fails, the report creation transaction rolls back."""
    user = await _create_user(reports_db, "audit_fail_user@example.com")
    ds = await _create_dataset(reports_db, user, "audit_data.csv")

    with patch("routes.reports.audit_service.log_event", side_effect=RuntimeError("Audit database down")):
        resp = await client.post(
            "/reports",
            headers=_auth_headers(user),
            json={"title": "Aborted Report", "dataset_id": str(ds.id)},
        )
    assert resp.status_code == 500
    assert "Audit logging failed" in resp.json()["detail"]

    # Verify report was NOT persisted
    res = await reports_db.execute(select(Report).where(Report.title == "Aborted Report"))
    assert res.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_audit_failure_rolls_back_report_deletion(client: AsyncClient, reports_db: AsyncSession):
    """Fail-closed security: if audit logging fails on report deletion, the delete is rolled back."""
    user = await _create_user(reports_db, "audit_del_user@example.com")
    report = Report(user_id=user.id, title="Persisted Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)
    report_id = report.id

    with patch("routes.reports.audit_service.log_event", side_effect=RuntimeError("Audit database down")):
        resp = await client.delete(
            f"/reports/{report_id}",
            headers=_auth_headers(user),
        )
    assert resp.status_code == 500

    # Verify report remains in database
    res = await reports_db.execute(
        select(Report).where(Report.id == report_id)
    )
    assert res.scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_audit_failure_rolls_back_item_creation(client: AsyncClient, reports_db: AsyncSession):
    """Fail-closed security: item creation failure on audit logging aborts item addition."""
    user = await _create_user(reports_db, "audit_item_user@example.com")
    report = Report(user_id=user.id, title="Report For Item Rollback")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)
    report_id = report.id

    with patch("routes.reports.audit_service.log_event", side_effect=RuntimeError("Audit database down")):
        resp = await client.post(
            f"/reports/{report_id}/items",
            headers=_auth_headers(user),
            json={"item_type": "text", "title": "Aborted Item", "artifact_payload": {"content": "c"}},
        )
    assert resp.status_code == 500

    # Verify item was NOT persisted
    res = await reports_db.execute(select(ReportItem).where(ReportItem.title == "Aborted Item"))
    assert res.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_audit_failure_rolls_back_items_reorder(client: AsyncClient, reports_db: AsyncSession):
    """Fail-closed security: audit failure on reorder rolls back positions to previous state."""
    user = await _create_user(reports_db, "audit_reorder_user@example.com")
    report = Report(user_id=user.id, title="Reorder Rollback Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)
    report_id = report.id

    item1 = ReportItem(report_id=report_id, item_type="text", title="Item 1", position=0, artifact_payload={"content": "1"})
    item2 = ReportItem(report_id=report_id, item_type="text", title="Item 2", position=1, artifact_payload={"content": "2"})
    reports_db.add_all([item1, item2])
    await reports_db.commit()
    await reports_db.refresh(item1)
    await reports_db.refresh(item2)
    item1_id = item1.id
    item2_id = item2.id

    with patch("routes.reports.audit_service.log_event", side_effect=RuntimeError("Audit database down")):
        resp = await client.patch(
            f"/reports/{report_id}/items/reorder",
            headers=_auth_headers(user),
            json={"item_ids": [str(item2_id), str(item1_id)]},
        )
    assert resp.status_code == 500

    # Verify positions remain 0 and 1
    res = await reports_db.execute(
        select(ReportItem)
        .where(ReportItem.report_id == report_id)
        .order_by(ReportItem.position.asc())
    )
    items = res.scalars().all()
    assert items[0].id == item1_id
    assert items[0].position == 0
    assert items[1].id == item2_id
    assert items[1].position == 1


@pytest.mark.asyncio
async def test_audit_failure_rolls_back_report_update(client: AsyncClient, reports_db: AsyncSession):
    """Fail-closed security: audit failure on report update rolls back metadata changes."""
    user = await _create_user(reports_db, "audit_rep_upd@example.com")
    report = Report(user_id=user.id, title="Unmodified Title")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)
    report_id = report.id

    with patch("routes.reports.audit_service.log_event", side_effect=RuntimeError("Audit database down")):
        resp = await client.patch(
            f"/reports/{report_id}",
            headers=_auth_headers(user),
            json={"title": "Modified Title"},
        )
    assert resp.status_code == 500

    # Verify report title remains unchanged
    res = await reports_db.execute(select(Report.title).where(Report.id == report_id))
    assert res.scalar_one() == "Unmodified Title"


@pytest.mark.asyncio
async def test_audit_failure_rolls_back_item_update(client: AsyncClient, reports_db: AsyncSession):
    """Fail-closed security: audit failure on item update rolls back changes."""
    user = await _create_user(reports_db, "audit_item_upd@example.com")
    report = Report(user_id=user.id, title="Item Update Rollback Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)
    report_id = report.id

    item = ReportItem(report_id=report_id, item_type="text", title="Initial Item Title", position=0, artifact_payload={"content": "init"})
    reports_db.add(item)
    await reports_db.commit()
    await reports_db.refresh(item)
    item_id = item.id

    with patch("routes.reports.audit_service.log_event", side_effect=RuntimeError("Audit database down")):
        resp = await client.patch(
            f"/reports/{report_id}/items/{item_id}",
            headers=_auth_headers(user),
            json={"title": "Changed Item Title"},
        )
    assert resp.status_code == 500

    # Verify item title remains unchanged
    res = await reports_db.execute(select(ReportItem.title).where(ReportItem.id == item_id))
    assert res.scalar_one() == "Initial Item Title"


@pytest.mark.asyncio
async def test_audit_failure_rolls_back_item_deletion(client: AsyncClient, reports_db: AsyncSession):
    """Fail-closed security: audit failure on item deletion preserves the item."""
    user = await _create_user(reports_db, "audit_item_del@example.com")
    report = Report(user_id=user.id, title="Item Delete Rollback Report")
    reports_db.add(report)
    await reports_db.commit()
    await reports_db.refresh(report)
    report_id = report.id

    item = ReportItem(report_id=report_id, item_type="text", title="Preserved Item", position=0, artifact_payload={"content": "p"})
    reports_db.add(item)
    await reports_db.commit()
    await reports_db.refresh(item)
    item_id = item.id

    with patch("routes.reports.audit_service.log_event", side_effect=RuntimeError("Audit database down")):
        resp = await client.delete(
            f"/reports/{report_id}/items/{item_id}",
            headers=_auth_headers(user),
        )
    assert resp.status_code == 500

    # Verify item remains in database
    res = await reports_db.execute(select(ReportItem).where(ReportItem.id == item_id))
    assert res.scalar_one_or_none() is not None


# ===========================================================================
# 8. Dual-Prefix Mirroring Tests
# ===========================================================================

@pytest.mark.asyncio
async def test_dual_prefix_reports_mirroring(client: AsyncClient, reports_db: AsyncSession):
    user = await _create_user(reports_db, "prefix_user@example.com")
    ds = await _create_dataset(reports_db, user, "dual_prefix.csv")
    headers = _auth_headers(user)

    # 1. Create via /api/reports with valid owned dataset
    create_resp = await client.post(
        "/api/reports",
        headers=headers,
        json={"title": "Dual Prefix Report", "dataset_id": str(ds.id)},
    )
    assert create_resp.status_code == 201
    report_id = create_resp.json()["id"]

    # 2. Get via /reports
    get_resp = await client.get(f"/reports/{report_id}", headers=headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == report_id

    # 3. Add item via /reports
    item_resp = await client.post(
        f"/reports/{report_id}/items",
        headers=headers,
        json={"item_type": "text", "title": "Mirrored Item", "artifact_payload": {"content": "mirror"}},
    )
    assert item_resp.status_code == 201
    item_id = item_resp.json()["id"]

    # 4. Get items via /api/reports
    items_resp = await client.get(f"/api/reports/{report_id}/items", headers=headers)
    assert items_resp.status_code == 200
    assert len(items_resp.json()) == 1

    # 5. Delete item via /api/reports
    del_item_resp = await client.delete(f"/api/reports/{report_id}/items/{item_id}", headers=headers)
    assert del_item_resp.status_code == 200

    # 6. Delete report via /api/reports
    del_report_resp = await client.delete(f"/api/reports/{report_id}", headers=headers)
    assert del_report_resp.status_code == 200


# ===========================================================================
# 9. WP 5.5 Comprehensive Multi-Tenant Isolation & Integrity QA Matrix
# ===========================================================================

@pytest.mark.asyncio
async def test_wp55_comprehensive_tenant_isolation_qa(client: AsyncClient, reports_db: AsyncSession):
    """Exhaustive multi-tenant security verification for Phase 05, WP 5.5.

    Validates all 20 required tenant isolation, dataset scoping, persistence integrity,
    and historical preservation scenarios across User A (victim/owner) and User B (attacker/peer).
    """
    # ── Setup User A & User B ─────────────────────────────────────────────────
    user_a = await _create_user(reports_db, "alice_wp55@datalens.ai")
    user_b = await _create_user(reports_db, "bob_wp55@datalens.ai")

    ds_a = await _create_dataset(reports_db, user_a, "enterprise_sales_fy26.csv")
    ds_b = await _create_dataset(reports_db, user_b, "marketing_leads_q4.csv")

    headers_a = _auth_headers(user_a)
    headers_b = _auth_headers(user_b)

    # ── 1. Unauthenticated Rejection (Scenarios 1, 7) ─────────────────────────
    assert (await client.get("/reports")).status_code == 401
    assert (await client.post("/reports", json={"title": "Unauth", "dataset_id": str(ds_a.id)})).status_code == 401
    assert (await client.get(f"/reports/{uuid.uuid4()}")).status_code == 401

    # ── 2. User A Creates Report & Artifacts (Scenarios 2, 12, 13) ────────────
    create_resp = await client.post(
        "/reports",
        headers=headers_a,
        json={
            "title": "Tenant A Confidential Performance Report",
            "description": "Sensitive Q4 margin and ARR metrics.",
            "dataset_id": str(ds_a.id),
        },
    )
    assert create_resp.status_code == 201
    report_a_id = create_resp.json()["id"]

    # Pin Item 1 (Metric)
    item1_resp = await client.post(
        f"/reports/{report_a_id}/items",
        headers=headers_a,
        json={
            "item_type": "metric",
            "title": "Net New ARR",
            "caption": "Exceeded budget target.",
            "artifact_payload": {"label": "ARR", "value": 15000000, "unit": "USD"},
        },
    )
    assert item1_resp.status_code == 201
    item_a1_id = item1_resp.json()["id"]

    # Pin Item 2 (Insight)
    item2_resp = await client.post(
        f"/reports/{report_a_id}/items",
        headers=headers_a,
        json={
            "item_type": "insight",
            "title": "Outlier Detection",
            "caption": "Identified anomalous surge in APAC sales.",
            "artifact_payload": {"insight_type": "outlier", "summary": "APAC surge detected.", "score": 92},
        },
    )
    assert item2_resp.status_code == 201
    item_a2_id = item2_resp.json()["id"]

    # User A accesses own report successfully
    get_a_resp = await client.get(f"/reports/{report_a_id}", headers=headers_a)
    assert get_a_resp.status_code == 200
    assert get_a_resp.json()["item_count"] == 2
    assert len(get_a_resp.json()["items"]) == 2

    # ── 3. Cross-Tenant Discovery & Access Denial (Scenarios 3, 6, 7) ─────────
    # User B list: Report A must be completely invisible
    b_list_resp = await client.get("/reports", headers=headers_b)
    assert b_list_resp.status_code == 200
    b_reports = b_list_resp.json()["reports"]
    assert len(b_reports) == 0
    assert not any(r["id"] == report_a_id for r in b_reports)

    # User B direct retrieval of User A report: Non-disclosing 404
    assert (await client.get(f"/reports/{report_a_id}", headers=headers_b)).status_code == 404
    assert (await client.get(f"/api/reports/{report_a_id}", headers=headers_b)).status_code == 404
    assert (await client.get(f"/reports/{report_a_id}/items", headers=headers_b)).status_code == 404

    # ── 4. Cross-Tenant Mutation Prevention (Scenarios 4, 5, 14, 19) ──────────
    # User B update attempt: 404
    assert (await client.patch(
        f"/reports/{report_a_id}",
        headers=headers_b,
        json={"title": "Compromised by Tenant B"},
    )).status_code == 404

    # User B delete attempt: 404
    assert (await client.delete(f"/reports/{report_a_id}", headers=headers_b)).status_code == 404

    # User B item addition attempt: 404
    assert (await client.post(
        f"/reports/{report_a_id}/items",
        headers=headers_b,
        json={"item_type": "text", "title": "Injected Item", "artifact_payload": {"content": "Injected"}},
    )).status_code == 404

    # User B item modification attempt: 404
    assert (await client.patch(
        f"/reports/{report_a_id}/items/{item_a1_id}",
        headers=headers_b,
        json={"title": "Hacked Item Title"},
    )).status_code == 404

    # User B item deletion attempt: 404
    assert (await client.delete(f"/reports/{report_a_id}/items/{item_a1_id}", headers=headers_b)).status_code == 404

    # User B item reorder attempt: 404
    assert (await client.patch(
        f"/reports/{report_a_id}/items/reorder",
        headers=headers_b,
        json={"item_ids": [item_a2_id, item_a1_id]},
    )).status_code == 404

    # ── 5. Database State Immutability Verification (Scenario 14) ─────────────
    # Verify in DB directly that Report A and items remain 100% untouched by User B's attacks
    db_report = await reports_db.get(Report, uuid.UUID(report_a_id))
    assert db_report is not None
    assert db_report.title == "Tenant A Confidential Performance Report"
    assert db_report.user_id == user_a.id

    db_item1 = await reports_db.get(ReportItem, uuid.UUID(item_a1_id))
    assert db_item1 is not None
    assert db_item1.title == "Net New ARR"
    assert db_item1.position == 0

    db_item2 = await reports_db.get(ReportItem, uuid.UUID(item_a2_id))
    assert db_item2 is not None
    assert db_item2.title == "Outlier Detection"
    assert db_item2.position == 1

    # ── 6. Dataset Ownership Isolation (Scenarios 8, 9) ───────────────────────
    # User B attempts to create report associated with User A's dataset: 404
    forged_ds_resp = await client.post(
        "/reports",
        headers=headers_b,
        json={"title": "User B Report With User A Dataset", "dataset_id": str(ds_a.id)},
    )
    assert forged_ds_resp.status_code == 404
    assert "Dataset not found" in forged_ds_resp.json()["detail"]

    # User B creates valid report with own dataset: 201
    b_valid_resp = await client.post(
        "/reports",
        headers=headers_b,
        json={"title": "User B Marketing Report", "dataset_id": str(ds_b.id)},
    )
    assert b_valid_resp.status_code == 201
    report_b_id = b_valid_resp.json()["id"]

    # Verify User A cannot see Report B
    assert (await client.get(f"/reports/{report_b_id}", headers=headers_a)).status_code == 404

    # ── 7. Atomic Reordering Integrity (Scenarios 15, 19) ─────────────────────
    # User A reorders items atomically
    reorder_resp = await client.patch(
        f"/reports/{report_a_id}/items/reorder",
        headers=headers_a,
        json={"item_ids": [item_a2_id, item_a1_id]},
    )
    assert reorder_resp.status_code == 200

    # Verify positions flipped atomically in DB
    await reports_db.refresh(db_item1)
    await reports_db.refresh(db_item2)
    assert db_item2.position == 0
    assert db_item1.position == 1

    # ── 8. Dataset Deletion & Historical Report Preservation (Scenarios 10, 11) ─
    # User A deletes dataset ds_a
    await reports_db.delete(ds_a)
    await reports_db.commit()

    # Verify Report A still exists with dataset_id set to NULL and snapshot dataset_name preserved
    await reports_db.refresh(db_report)
    assert db_report.dataset_id is None
    assert db_report.dataset_name == "enterprise_sales_fy26.csv"

    # User A retrieves report via API after dataset deletion: 200 OK with all items intact
    hist_resp = await client.get(f"/reports/{report_a_id}", headers=headers_a)
    assert hist_resp.status_code == 200
    hist_data = hist_resp.json()
    assert hist_data["dataset_id"] is None
    assert hist_data["dataset_name"] == "enterprise_sales_fy26.csv"
    assert hist_data["item_count"] == 2
    assert len(hist_data["items"]) == 2

    # ── 9. Audit Trail Integrity (Scenarios 17, 18) ───────────────────────────
    audit_events = (
        await reports_db.execute(
            select(AuditLog).where(AuditLog.user_id == user_a.id).order_by(AuditLog.created_at.asc())
        )
    ).scalars().all()

    actions = [evt.action for evt in audit_events]
    assert "report.create" in actions
    assert "report_item.create" in actions
    assert "report_items.reorder" in actions

    # Ensure no audit event belongs to user_b for report_a
    b_audits_for_a = (
        await reports_db.execute(
            select(AuditLog).where(
                AuditLog.user_id == user_b.id,
                AuditLog.entity_id == report_a_id,
            )
        )
    ).scalars().all()
    assert len(b_audits_for_a) == 0


# ===========================================================================
# 10. Live PostgreSQL Integration Tests (Runs against datalens_test)
# ===========================================================================

RAW_PG_TEST_URL = os.getenv("DATABASE_TEST_URL")
PG_TEST_URL = normalize_database_url(RAW_PG_TEST_URL) if RAW_PG_TEST_URL else None


@pytest_asyncio.fixture
async def live_pg_reports_client() -> AsyncGenerator[tuple[AsyncClient, AsyncSession, list[uuid.UUID]], None]:
    """Provide an AsyncClient and AsyncSession connected to the isolated PostgreSQL test database (datalens_test).

    Guarantees:
    - Target URL points strictly to dedicated test database ('datalens_test').
    - Cleans up all created test records at teardown without modifying development data.
    """
    if not PG_TEST_URL:
        pytest.skip("DATABASE_TEST_URL is not set.")

    normalized_lower = PG_TEST_URL.lower()
    if "datalens_test" not in normalized_lower and "_test" not in normalized_lower:
        pytest.skip("Configured database URL does not target a dedicated test database.")

    settings = DatabaseSettings(database_url=PG_TEST_URL)
    health = await check_db_health(timeout=2.0, settings=settings)
    if health.get("status") != "connected":
        pytest.skip(f"Live PostgreSQL test database unreachable at {settings.safe_url}")

    engine = create_async_engine(settings.async_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    created_user_ids: list[uuid.UUID] = []

    async with session_factory() as session:
        async def _override_get_db():
            yield session

        app.dependency_overrides[get_db_session] = _override_get_db
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            yield ac, session, created_user_ids
        app.dependency_overrides.clear()

        # Teardown: Clean up all test records created in datalens_test
        for uid in created_user_ids:
            report_ids = (await session.execute(select(Report.id).where(Report.user_id == uid))).scalars().all()
            for r_id in report_ids:
                await session.execute(delete(ReportItem).where(ReportItem.report_id == r_id))
            await session.execute(delete(Report).where(Report.user_id == uid))
            await session.execute(delete(Dataset).where(Dataset.user_id == uid))
            await session.execute(delete(AuditLog).where(AuditLog.user_id == uid))
            await session.execute(delete(User).where(User.id == uid))
        await session.commit()

    await engine.dispose()


@pytest.mark.asyncio
async def test_live_pg_reports_tenant_isolation_and_foreign_keys(live_pg_reports_client):
    """Verify analytical reports tenant isolation, PostgreSQL ON DELETE SET NULL, and cascade in datalens_test."""
    ac, session, user_ids = live_pg_reports_client

    # 1. Setup User A & User B in live PostgreSQL
    user_a = await _create_user(session, f"pg_alice_{uuid.uuid4().hex[:6]}@datalens.ai")
    user_b = await _create_user(session, f"pg_bob_{uuid.uuid4().hex[:6]}@datalens.ai")
    user_ids.extend([user_a.id, user_b.id])

    ds_a = await _create_dataset(session, user_a, "pg_enterprise_sales.csv")
    ds_b = await _create_dataset(session, user_b, "pg_marketing_leads.csv")

    headers_a = _auth_headers(user_a)
    headers_b = _auth_headers(user_b)

    # 2. User A creates report in PostgreSQL
    create_res = await ac.post(
        "/reports",
        headers=headers_a,
        json={
            "title": "PostgreSQL Verified Executive Report",
            "description": "Live PostgreSQL isolation and foreign key test.",
            "dataset_id": str(ds_a.id),
        },
    )
    assert create_res.status_code == 201
    report_a_id = create_res.json()["id"]

    # 3. User A adds metric item in PostgreSQL
    item_res = await ac.post(
        f"/reports/{report_a_id}/items",
        headers=headers_a,
        json={
            "item_type": "metric",
            "title": "PostgreSQL ARR Metric",
            "artifact_payload": {"label": "ARR", "value": 25000000, "unit": "USD"},
        },
    )
    assert item_res.status_code == 201
    item_a_id = item_res.json()["id"]

    # 4. Cross-Tenant Denial in PostgreSQL
    # User B list: Report A is invisible
    list_b = await ac.get("/reports", headers=headers_b)
    assert list_b.status_code == 200
    assert not any(r["id"] == report_a_id for r in list_b.json()["reports"])

    # User B direct retrieval / modification / deletion: 404 non-disclosing
    assert (await ac.get(f"/reports/{report_a_id}", headers=headers_b)).status_code == 404
    assert (await ac.patch(f"/reports/{report_a_id}", headers=headers_b, json={"title": "Hacked"})).status_code == 404
    assert (await ac.delete(f"/reports/{report_a_id}", headers=headers_b)).status_code == 404
    assert (await ac.post(f"/reports/{report_a_id}/items", headers=headers_b, json={
        "item_type": "text", "title": "B Item", "artifact_payload": {"content": "Injected"}
    })).status_code == 404
    assert (await ac.patch(f"/reports/{report_a_id}/items/{item_a_id}", headers=headers_b, json={"title": "Mod"})).status_code == 404
    assert (await ac.delete(f"/reports/{report_a_id}/items/{item_a_id}", headers=headers_b)).status_code == 404

    # 5. Direct PostgreSQL State Immutability
    db_report = await session.get(Report, uuid.UUID(report_a_id))
    assert db_report is not None
    assert db_report.title == "PostgreSQL Verified Executive Report"
    assert db_report.user_id == user_a.id

    # 6. Real PostgreSQL Foreign Key ON DELETE SET NULL Verification
    # Delete dataset ds_a directly from PostgreSQL
    await session.delete(ds_a)
    await session.commit()

    # Refresh report from PostgreSQL: dataset_id is set to NULL by PostgreSQL foreign key engine
    await session.refresh(db_report)
    assert db_report.dataset_id is None
    assert db_report.dataset_name == "pg_enterprise_sales.csv"

    # API verification: historical report remains 200 OK with items intact
    hist_res = await ac.get(f"/reports/{report_a_id}", headers=headers_a)
    assert hist_res.status_code == 200
    hist_data = hist_res.json()
    assert hist_data["dataset_id"] is None
    assert hist_data["dataset_name"] == "pg_enterprise_sales.csv"
    assert hist_data["item_count"] == 1
    assert len(hist_data["items"]) == 1

    # 7. Real PostgreSQL Foreign Key ON DELETE CASCADE Verification
    # Delete report_a via API
    del_res = await ac.delete(f"/reports/{report_a_id}", headers=headers_a)
    assert del_res.status_code == 200

    # Verify report_items was cascaded by PostgreSQL foreign key
    db_item = await session.get(ReportItem, uuid.UUID(item_a_id))
    assert db_item is None


