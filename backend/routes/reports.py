"""FastAPI router for analytical reports and pinned artifacts (WP 5.2 / DL-GAP-04).

Architecture & Security:
- Every endpoint resolves ownership strictly via ``current_user: User = Depends(get_current_verified_user)``.
- Client-supplied ``user_id`` is strictly prohibited; all queries filter by ``user_id == current_user.id``.
- Cross-tenant access attempts fail closed with non-disclosing 404 Not Found.
- Report items enforce strictly validated artifact snapshots (100 KB max, finite numbers, depth <= 5).
- Reorder operations execute atomically with complete set verification.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from db.models.core import Dataset, Report, ReportItem
from db.models.user import User
from db.session import get_db_session
from routes.auth import get_current_verified_user
from schemas.reports import (
    ReportCreate,
    ReportDetailResponse,
    ReportItemCreate,
    ReportItemResponse,
    ReportItemsReorderRequest,
    ReportItemUpdate,
    ReportListResponse,
    ReportSummaryResponse,
    ReportUpdate,
    validate_artifact_payload,
)
from services.audit import audit_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reports", tags=["Reports"])


# ---------------------------------------------------------------------------
# Helper: Verify Report Ownership
# ---------------------------------------------------------------------------

async def _get_user_report_or_404(
    report_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    include_items: bool = True,
    for_update: bool = False,
) -> Report:
    """Retrieve report scoped to authenticated user, failing closed with non-disclosing 404."""
    stmt = (
        select(Report)
        .where(
            Report.id == report_id,
            Report.user_id == user_id,
        )
        .execution_options(populate_existing=True)
    )
    if for_update:
        stmt = stmt.with_for_update()
    if include_items:
        stmt = stmt.options(selectinload(Report.items))

    result = await db.execute(stmt)
    report = result.scalar_one_or_none()
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found.",
        )
    return report


# ---------------------------------------------------------------------------
# Report CRUD Endpoints
# ---------------------------------------------------------------------------

@router.post("", response_model=ReportDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_report(
    req: ReportCreate,
    request: Request,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> ReportDetailResponse:
    """Create a new analytical report associated with an authenticated user and valid owned dataset."""
    # 1. Verify dataset ownership (mandatory in DL-GAP-04 specification)
    dataset_stmt = select(Dataset).where(
        Dataset.id == req.dataset_id,
        Dataset.user_id == current_user.id,
    )
    dataset_res = await db.execute(dataset_stmt)
    dataset = dataset_res.scalar_one_or_none()

    if not dataset:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dataset not found or does not belong to the authenticated user.",
        )

    dataset_name = dataset.filename

    # 2. Create report record
    new_report = Report(
        id=uuid.uuid4(),
        user_id=current_user.id,
        dataset_id=req.dataset_id,
        dataset_name=dataset_name,
        title=req.title,
        description=req.description,
    )
    db.add(new_report)
    await db.flush()

    # 3. Audit trail (atomic fail-closed transaction)
    try:
        await audit_service.log_event(
            action="report.create",
            user_id=current_user.id,
            entity_type="report",
            entity_id=str(new_report.id),
            details={
                "title": new_report.title,
                "dataset_id": str(new_report.dataset_id),
                "dataset_name": dataset_name,
            },
            request=request,
            db=db,
        )
    except Exception as exc:
        await db.rollback()
        logger.error("Audit log failure during report creation: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Audit logging failed: report creation rolled back.",
        ) from exc

    return ReportDetailResponse(
        id=new_report.id,
        user_id=new_report.user_id,
        dataset_id=new_report.dataset_id,
        dataset_name=new_report.dataset_name,
        title=new_report.title,
        description=new_report.description,
        item_count=0,
        created_at=new_report.created_at,
        updated_at=new_report.updated_at,
        items=[],
    )


@router.get("", response_model=ReportListResponse)
async def list_reports(
    dataset_id: Optional[uuid.UUID] = Query(None, description="Filter by associated dataset ID"),
    limit: int = Query(50, ge=1, le=100, description="Page limit"),
    offset: int = Query(0, ge=0, description="Page offset"),
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> ReportListResponse:
    """List analytical reports owned by the authenticated user with optional dataset filtering."""
    # Base query
    base_conditions = [Report.user_id == current_user.id]
    if dataset_id is not None:
        base_conditions.append(Report.dataset_id == dataset_id)

    # Total count
    count_stmt = select(func.count(Report.id)).where(*base_conditions)
    total = (await db.execute(count_stmt)).scalar() or 0

    # Paginated query with item counts
    item_count_subq = (
        select(
            ReportItem.report_id,
            func.count(ReportItem.id).label("item_count"),
        )
        .group_by(ReportItem.report_id)
        .subquery()
    )

    stmt = (
        select(
            Report,
            func.coalesce(item_count_subq.c.item_count, 0).label("item_count"),
        )
        .outerjoin(item_count_subq, Report.id == item_count_subq.c.report_id)
        .where(*base_conditions)
        .order_by(Report.created_at.desc())
        .limit(limit)
        .offset(offset)
    )

    rows = (await db.execute(stmt)).all()

    report_summaries = []
    for report, it_count in rows:
        report_summaries.append(
            ReportSummaryResponse(
                id=report.id,
                user_id=report.user_id,
                dataset_id=report.dataset_id,
                dataset_name=report.dataset_name,
                title=report.title,
                description=report.description,
                item_count=it_count,
                created_at=report.created_at,
                updated_at=report.updated_at,
            )
        )

    return ReportListResponse(
        reports=report_summaries,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{report_id}", response_model=ReportDetailResponse)
async def get_report(
    report_id: uuid.UUID,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> ReportDetailResponse:
    """Retrieve full analytical report with all pinned items in display order."""
    report = await _get_user_report_or_404(report_id, current_user.id, db, include_items=True)
    items = sorted(report.items, key=lambda x: x.position)

    return ReportDetailResponse(
        id=report.id,
        user_id=report.user_id,
        dataset_id=report.dataset_id,
        dataset_name=report.dataset_name,
        title=report.title,
        description=report.description,
        item_count=len(items),
        created_at=report.created_at,
        updated_at=report.updated_at,
        items=[ReportItemResponse.model_validate(it) for it in items],
    )


@router.patch("/{report_id}", response_model=ReportDetailResponse)
async def update_report(
    report_id: uuid.UUID,
    req: ReportUpdate,
    request: Request,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> ReportDetailResponse:
    """Update report title or description with concurrency row lock."""
    report = await _get_user_report_or_404(report_id, current_user.id, db, include_items=True, for_update=True)

    changed = False
    if req.title is not None and req.title != report.title:
        report.title = req.title
        changed = True
    if req.description is not None and req.description != report.description:
        report.description = req.description
        changed = True

    if changed:
        report.updated_at = datetime.now(timezone.utc)
        await db.flush()

        try:
            await audit_service.log_event(
                action="report.update",
                user_id=current_user.id,
                entity_type="report",
                entity_id=str(report.id),
                details={"title": report.title},
                request=request,
                db=db,
            )
        except Exception as exc:
            await db.rollback()
            logger.error("Audit logging failed for report update: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Audit logging failed: report update rolled back.",
            ) from exc

    items = sorted(report.items, key=lambda x: x.position)
    return ReportDetailResponse(
        id=report.id,
        user_id=report.user_id,
        dataset_id=report.dataset_id,
        dataset_name=report.dataset_name,
        title=report.title,
        description=report.description,
        item_count=len(items),
        created_at=report.created_at,
        updated_at=report.updated_at,
        items=[ReportItemResponse.model_validate(it) for it in items],
    )


@router.delete("/{report_id}")
async def delete_report(
    report_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """Delete an analytical report and cascade delete all child report items with concurrency row lock."""
    report = await _get_user_report_or_404(report_id, current_user.id, db, include_items=False, for_update=True)
    report_title = report.title

    await db.delete(report)
    await db.flush()

    try:
        await audit_service.log_event(
            action="report.delete",
            user_id=current_user.id,
            entity_type="report",
            entity_id=str(report_id),
            details={"title": report_title},
            request=request,
            db=db,
        )
    except Exception as exc:
        await db.rollback()
        logger.error("Audit logging failed for report deletion: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Audit logging failed: report deletion rolled back.",
        ) from exc

    return {
        "status": "success",
        "message": "Report deleted successfully.",
        "report_id": str(report_id),
    }


# ---------------------------------------------------------------------------
# Report Items Endpoints
# ---------------------------------------------------------------------------

@router.post("/{report_id}/items", response_model=ReportItemResponse, status_code=status.HTTP_201_CREATED)
async def add_report_item(
    report_id: uuid.UUID,
    req: ReportItemCreate,
    request: Request,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> ReportItemResponse:
    """Pin an analytical artifact (chart, AI insight, metric, or note) into a report with concurrency row lock."""
    report = await _get_user_report_or_404(report_id, current_user.id, db, include_items=False, for_update=True)

    # Determine position under row lock
    if req.position is not None:
        target_position = req.position
    else:
        max_pos_stmt = select(func.coalesce(func.max(ReportItem.position) + 1, 0)).where(
            ReportItem.report_id == report_id
        )
        target_position = (await db.execute(max_pos_stmt)).scalar() or 0

    new_item = ReportItem(
        id=uuid.uuid4(),
        report_id=report.id,
        item_type=req.item_type,
        position=target_position,
        title=req.title,
        caption=req.caption,
        artifact_payload=req.artifact_payload,
    )
    db.add(new_item)

    # Bump report updated_at
    report.updated_at = datetime.now(timezone.utc)
    await db.flush()

    try:
        await audit_service.log_event(
            action="report_item.create",
            user_id=current_user.id,
            entity_type="report_item",
            entity_id=str(new_item.id),
            details={
                "report_id": str(report.id),
                "item_type": new_item.item_type,
                "position": new_item.position,
            },
            request=request,
            db=db,
        )
    except Exception as exc:
        await db.rollback()
        logger.error("Audit logging failed for report item creation: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Audit logging failed: report item creation rolled back.",
        ) from exc

    return ReportItemResponse.model_validate(new_item)


@router.get("/{report_id}/items", response_model=List[ReportItemResponse])
async def list_report_items(
    report_id: uuid.UUID,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> List[ReportItemResponse]:
    """List all artifacts in a report ordered by display position."""
    await _get_user_report_or_404(report_id, current_user.id, db, include_items=False)

    stmt = (
        select(ReportItem)
        .where(ReportItem.report_id == report_id)
        .order_by(ReportItem.position.asc(), ReportItem.created_at.asc())
    )
    items = (await db.execute(stmt)).scalars().all()
    return [ReportItemResponse.model_validate(it) for it in items]


@router.patch("/{report_id}/items/reorder", response_model=List[ReportItemResponse])
async def reorder_report_items(
    report_id: uuid.UUID,
    req: ReportItemsReorderRequest,
    request: Request,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> List[ReportItemResponse]:
    """Atomically reorder all items within a report based on a submitted sequence of item IDs with row lock."""
    report = await _get_user_report_or_404(report_id, current_user.id, db, include_items=False, for_update=True)

    # Fetch all items belonging to this report under row lock
    stmt = select(ReportItem).where(ReportItem.report_id == report_id).with_for_update()
    items = (await db.execute(stmt)).scalars().all()
    item_map = {it.id: it for it in items}

    # Verify that submitted IDs exactly match existing items
    if set(req.item_ids) != set(item_map.keys()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="All items belonging to this report must be included in the reorder request exactly once.",
        )

    # Apply reordering
    now_utc = datetime.now(timezone.utc)
    for pos, item_id in enumerate(req.item_ids):
        item = item_map[item_id]
        item.position = pos
        item.updated_at = now_utc

    report.updated_at = now_utc
    await db.flush()

    try:
        await audit_service.log_event(
            action="report_items.reorder",
            user_id=current_user.id,
            entity_type="report",
            entity_id=str(report.id),
            details={"item_count": len(req.item_ids)},
            request=request,
            db=db,
        )
    except Exception as exc:
        await db.rollback()
        logger.error("Audit logging failed for item reorder: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Audit logging failed: report item reordering rolled back.",
        ) from exc

    sorted_items = [item_map[i_id] for i_id in req.item_ids]
    return [ReportItemResponse.model_validate(it) for it in sorted_items]


@router.patch("/{report_id}/items/{item_id}", response_model=ReportItemResponse)
async def update_report_item(
    report_id: uuid.UUID,
    item_id: uuid.UUID,
    req: ReportItemUpdate,
    request: Request,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> ReportItemResponse:
    """Update an artifact's title, caption, position, or snapshot payload with row lock."""
    report = await _get_user_report_or_404(report_id, current_user.id, db, include_items=False, for_update=True)

    stmt = select(ReportItem).where(
        ReportItem.id == item_id,
        ReportItem.report_id == report_id,
    ).with_for_update()
    item = (await db.execute(stmt)).scalar_one_or_none()
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report item not found.",
        )

    changed = False
    if req.title is not None and req.title != item.title:
        item.title = req.title
        changed = True
    if req.caption is not None and req.caption != item.caption:
        item.caption = req.caption
        changed = True
    if req.position is not None and req.position != item.position:
        item.position = req.position
        changed = True
    if req.artifact_payload is not None:
        validated_payload = validate_artifact_payload(item.item_type, req.artifact_payload)
        item.artifact_payload = validated_payload
        changed = True

    if changed:
        item.updated_at = datetime.now(timezone.utc)
        report.updated_at = datetime.now(timezone.utc)
        await db.flush()

        try:
            await audit_service.log_event(
                action="report_item.update",
                user_id=current_user.id,
                entity_type="report_item",
                entity_id=str(item.id),
                details={"report_id": str(report.id)},
                request=request,
                db=db,
            )
        except Exception as exc:
            await db.rollback()
            logger.error("Audit logging failed for report item update: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Audit logging failed: report item update rolled back.",
            ) from exc

    return ReportItemResponse.model_validate(item)


@router.delete("/{report_id}/items/{item_id}")
async def delete_report_item(
    report_id: uuid.UUID,
    item_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """Delete a pinned artifact from a report with row lock."""
    report = await _get_user_report_or_404(report_id, current_user.id, db, include_items=False, for_update=True)

    stmt = select(ReportItem).where(
        ReportItem.id == item_id,
        ReportItem.report_id == report_id,
    ).with_for_update()
    item = (await db.execute(stmt)).scalar_one_or_none()
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report item not found.",
        )

    await db.delete(item)
    report.updated_at = datetime.now(timezone.utc)
    await db.flush()

    try:
        await audit_service.log_event(
            action="report_item.delete",
            user_id=current_user.id,
            entity_type="report_item",
            entity_id=str(item_id),
            details={"report_id": str(report.id)},
            request=request,
            db=db,
        )
    except Exception as exc:
        await db.rollback()
        logger.error("Audit logging failed for report item deletion: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Audit logging failed: report item deletion rolled back.",
        ) from exc

    return {
        "status": "success",
        "message": "Report item deleted successfully.",
        "item_id": str(item_id),
    }

