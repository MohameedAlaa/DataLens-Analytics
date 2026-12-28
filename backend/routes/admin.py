"""FastAPI router for administrative operations, RBAC management, metrics, and audit log inspection."""

from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models.core import AuditLog, Dataset
from db.models.user import User
from db.session import check_db_health, get_db_session
from routes.auth import UserResponse, require_admin
from services.audit import audit_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin"])


# ---------------------------------------------------------------------------
# Request & Response Schemas
# ---------------------------------------------------------------------------

class UserListResponse(BaseModel):
    """Paginated list of user accounts without sensitive authentication data."""
    total: int
    page: int
    page_size: int
    total_pages: int
    items: List[UserResponse]


class UpdateUserStatusRequest(BaseModel):
    """Request schema for activating or deactivating a user account."""
    is_active: bool


class UpdateUserRoleRequest(BaseModel):
    """Request schema for changing a user's role."""
    role: str = Field(..., description="Target role: 'user' or 'admin'")

    @field_validator("role")
    def validate_role(cls, v: str) -> str:
        clean = v.strip().lower()
        if clean not in ("user", "admin"):
            raise ValueError("Role must be 'user' or 'admin'.")
        return clean


class AdminMetricsResponse(BaseModel):
    """Platform-level aggregate metrics without revealing tenant datasets or private data."""
    total_users: int
    active_users: int
    verified_users: int
    total_datasets: int
    total_storage_bytes: int
    database_health: Dict[str, Any]


class AuditLogResponse(BaseModel):
    """Audit log entry response model."""
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    action: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    details: Optional[Dict[str, Any]] = None
    created_at: datetime

    class Config:
        from_attributes = True


class AuditLogListResponse(BaseModel):
    """Paginated audit history sorted newest first."""
    total: int
    page: int
    page_size: int
    total_pages: int
    items: List[AuditLogResponse]


# ---------------------------------------------------------------------------
# Helper: Escape SQL ILIKE Wildcards
# ---------------------------------------------------------------------------

def _escape_like(raw: str) -> str:
    """Escape % and _ and backslash for safe SQL LIKE/ILIKE substring search."""
    return (
        raw.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/users", response_model=UserListResponse)
async def list_users(
    page: int = Query(default=1, ge=1, description="Page number, 1-indexed"),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    search: Optional[str] = Query(default=None, max_length=100, description="Search email or full name"),
    role: Optional[str] = Query(default=None, description="Filter by role ('user' or 'admin')"),
    is_active: Optional[bool] = Query(default=None, description="Filter by active status"),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db_session),
) -> UserListResponse:
    """Retrieve paginated user accounts with optional search and filtering.

    Administrative credentials required. Never exposes password hashes or tokens.
    """
    conditions = []

    if role is not None:
        clean_role = role.strip().lower()
        if clean_role not in ("user", "admin"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid role filter. Allowed values: 'user', 'admin'.",
            )
        conditions.append(User.role == clean_role)

    if is_active is not None:
        conditions.append(User.is_active == is_active)

    if search is not None:
        clean_search = search.strip()
        if clean_search:
            pattern = f"%{_escape_like(clean_search)}%"
            conditions.append(
                or_(
                    User.email.ilike(pattern),
                    User.full_name.ilike(pattern),
                )
            )

    # Total matching count
    count_stmt = select(func.count(User.id))
    if conditions:
        count_stmt = count_stmt.where(and_(*conditions))
    total_res = await db.execute(count_stmt)
    total = total_res.scalar_one()

    # Paginated query
    offset = (page - 1) * page_size
    query_stmt = select(User)
    if conditions:
        query_stmt = query_stmt.where(and_(*conditions))
    query_stmt = (
        query_stmt.order_by(User.created_at.desc(), User.id.desc())
        .offset(offset)
        .limit(page_size)
    )
    res = await db.execute(query_stmt)
    users = res.scalars().all()

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return UserListResponse(
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[UserResponse.model_validate(u) for u in users],
    )


@router.patch("/users/{user_id}/status", response_model=UserResponse)
async def update_user_status(
    user_id: uuid.UUID,
    req: UpdateUserStatusRequest,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db_session),
) -> UserResponse:
    """Activate or deactivate a user account with lockout protection and atomic audit logging."""
    # 1. Self-mutation guard: Administrator cannot modify their own active status
    if user_id == current_admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot modify your own status.",
        )

    # 2. Fetch target user
    stmt = select(User).where(User.id == user_id)
    res = await db.execute(stmt)
    target_user = res.scalar_one_or_none()

    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    # 3. Last active administrator protection: Cannot deactivate the last remaining active admin
    if not req.is_active and target_user.role == "admin":
        # Acquire deterministic row lock on active admins ordered by User.id to prevent deadlocks
        # and ensure fresh post-commit visibility (`populate_existing=True`) across concurrent transactions
        lock_stmt = (
            select(User)
            .where(User.role == "admin", User.is_active == True)
            .order_by(User.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        lock_res = await db.execute(lock_stmt)
        active_admins = lock_res.scalars().all()
        if any(a.id == target_user.id for a in active_admins) and len(active_admins) <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot deactivate the last remaining active administrator.",
            )

    # 4. Apply status update and atomic audit log
    previous_status = target_user.is_active
    target_user.is_active = req.is_active

    try:
        await audit_service.log_event(
            db=db,
            action="admin.user_status_change",
            user_id=current_admin.id,
            entity_type="user",
            entity_id=str(target_user.id),
            details={
                "target_email": target_user.email,
                "previous_status": previous_status,
                "new_status": req.is_active,
            },
            request=request,
        )
        await db.commit()
        await db.refresh(target_user)
    except HTTPException:
        await db.rollback()
        raise
    except Exception as exc:
        await db.rollback()
        logger.error("Administrative status update transaction failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist administrative action.",
        ) from exc

    return UserResponse.model_validate(target_user)


@router.patch("/users/{user_id}/role", response_model=UserResponse)
async def update_user_role(
    user_id: uuid.UUID,
    req: UpdateUserRoleRequest,
    request: Request,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db_session),
) -> UserResponse:
    """Change a user's role between 'user' and 'admin' with lockout protection and atomic audit logging."""
    # 1. Self-mutation guard: Administrator cannot modify their own role
    if user_id == current_admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot modify your own role.",
        )

    # 2. Fetch target user
    stmt = select(User).where(User.id == user_id)
    res = await db.execute(stmt)
    target_user = res.scalar_one_or_none()

    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    # 3. Last active administrator protection: Cannot demote the last remaining active admin
    if req.role != "admin" and target_user.role == "admin":
        # Acquire deterministic row lock on active admins ordered by User.id to prevent deadlocks
        # and ensure fresh post-commit visibility (`populate_existing=True`) across concurrent transactions
        lock_stmt = (
            select(User)
            .where(User.role == "admin", User.is_active == True)
            .order_by(User.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        lock_res = await db.execute(lock_stmt)
        active_admins = lock_res.scalars().all()
        if any(a.id == target_user.id for a in active_admins) and len(active_admins) <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot demote the last remaining active administrator.",
            )

    # 4. Apply role update and atomic audit log
    previous_role = target_user.role
    target_user.role = req.role

    try:
        await audit_service.log_event(
            db=db,
            action="admin.user_role_change",
            user_id=current_admin.id,
            entity_type="user",
            entity_id=str(target_user.id),
            details={
                "target_email": target_user.email,
                "previous_role": previous_role,
                "new_role": req.role,
            },
            request=request,
        )
        await db.commit()
        await db.refresh(target_user)
    except HTTPException:
        await db.rollback()
        raise
    except Exception as exc:
        await db.rollback()
        logger.error("Administrative role update transaction failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist administrative action.",
        ) from exc

    return UserResponse.model_validate(target_user)


@router.get("/metrics", response_model=AdminMetricsResponse)
async def get_platform_metrics(
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db_session),
) -> AdminMetricsResponse:
    """Aggregate system and tenant statistics without exposing tenant contents or private data."""
    # Total users
    total_users_res = await db.execute(select(func.count(User.id)))
    total_users = total_users_res.scalar_one()

    # Active users
    active_users_res = await db.execute(
        select(func.count(User.id)).where(User.is_active == True)
    )
    active_users = active_users_res.scalar_one()

    # Verified users
    verified_users_res = await db.execute(
        select(func.count(User.id)).where(User.is_verified == True)
    )
    verified_users = verified_users_res.scalar_one()

    # Total datasets
    total_datasets_res = await db.execute(select(func.count(Dataset.id)))
    total_datasets = total_datasets_res.scalar_one()

    # Total storage bytes
    total_storage_res = await db.execute(
        select(func.coalesce(func.sum(Dataset.file_size_bytes), 0))
    )
    total_storage_bytes = total_storage_res.scalar_one()

    # Database health check
    db_health = await check_db_health(timeout=2.0)

    return AdminMetricsResponse(
        total_users=total_users,
        active_users=active_users,
        verified_users=verified_users,
        total_datasets=total_datasets,
        total_storage_bytes=int(total_storage_bytes),
        database_health=db_health,
    )


@router.get("/audit-logs", response_model=AuditLogListResponse)
async def list_audit_logs(
    page: int = Query(default=1, ge=1, description="Page number, 1-indexed"),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    action: Optional[str] = Query(default=None, max_length=100, description="Filter by action name"),
    entity_type: Optional[str] = Query(default=None, max_length=50, description="Filter by entity type"),
    user_id: Optional[uuid.UUID] = Query(default=None, description="Filter by actor user UUID"),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db_session),
) -> AuditLogListResponse:
    """Retrieve paginated, immutable audit trail ordered newest first. Strictly read-only."""
    conditions = []

    if action is not None:
        clean_action = action.strip().lower()
        if clean_action:
            conditions.append(AuditLog.action == clean_action)

    if entity_type is not None:
        clean_entity_type = entity_type.strip().lower()
        if clean_entity_type:
            conditions.append(AuditLog.entity_type == clean_entity_type)

    if user_id is not None:
        conditions.append(AuditLog.user_id == user_id)

    # Total matching count
    count_stmt = select(func.count(AuditLog.id))
    if conditions:
        count_stmt = count_stmt.where(and_(*conditions))
    total_res = await db.execute(count_stmt)
    total = total_res.scalar_one()

    # Paginated query sorted newest first
    offset = (page - 1) * page_size
    query_stmt = select(AuditLog)
    if conditions:
        query_stmt = query_stmt.where(and_(*conditions))
    query_stmt = (
        query_stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset(offset)
        .limit(page_size)
    )
    res = await db.execute(query_stmt)
    logs = res.scalars().all()

    total_pages = math.ceil(total / page_size) if total > 0 else 0

    return AuditLogListResponse(
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[AuditLogResponse.model_validate(log) for log in logs],
    )


__all__ = ["router", "require_admin"]
