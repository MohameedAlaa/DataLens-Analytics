"""FastAPI router for authenticated user settings: profile and password management.

Security notes:
- Every endpoint resolves the target account exclusively from the authenticated
  principal (``get_current_verified_user``); no user-id parameter is accepted.
- Response models are explicit allowlists; ORM objects are never serialized directly.
- Password hashing/verification reuse ``core.auth.security`` (Argon2id).
- Password change and its audit record share ONE transaction owned by this route:
  if audit persistence fails, the password mutation is rolled back.
- Following the documented ``/auth/reset-password`` policy, a successful password
  change revokes ALL active refresh sessions for the user.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth.security import hash_password, verify_password
from db.models.user import Account, Session as DBSession, User
from db.session import get_db_session
from routes.auth import MessageResponse, _clear_refresh_cookie, get_current_verified_user
from services.audit import audit_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["Settings"])

FULL_NAME_MAX_LENGTH = 100  # Matches SignUpRequest.name
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class LinkedAccountResponse(BaseModel):
    """Safe metadata for a linked external identity (no provider IDs or tokens)."""
    provider: str
    linked_at: datetime


class ProfileResponse(BaseModel):
    """Allowlisted profile fields for the authenticated user."""
    id: uuid.UUID
    email: str
    full_name: Optional[str] = None
    role: str
    is_active: bool
    is_verified: bool
    created_at: datetime
    has_local_password: bool
    linked_accounts: List[LinkedAccountResponse] = Field(default_factory=list)


class UpdateProfileRequest(BaseModel):
    """Only ``full_name`` is mutable. Any other field is rejected (422)."""
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., max_length=FULL_NAME_MAX_LENGTH * 4)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str) -> str:
        cleaned = " ".join(v.split())  # trim + collapse internal whitespace
        if not cleaned:
            raise ValueError("Full name must not be empty.")
        if len(cleaned) > FULL_NAME_MAX_LENGTH:
            raise ValueError(f"Full name must be at most {FULL_NAME_MAX_LENGTH} characters.")
        if _CONTROL_CHARS.search(cleaned):
            raise ValueError("Full name contains invalid characters.")
        return cleaned


class ChangePasswordRequest(BaseModel):
    """Password change payload. Same length policy as signup/reset (8-128)."""
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _build_profile(db: AsyncSession, user: User) -> ProfileResponse:
    """Build the allowlisted profile response, querying accounts explicitly."""
    res = await db.execute(
        select(Account).where(Account.user_id == user.id).order_by(Account.created_at, Account.provider)
    )
    accounts = res.scalars().all()
    return ProfileResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        is_verified=user.is_verified,
        created_at=user.created_at,
        has_local_password=bool(user.password_hash),
        linked_accounts=[
            LinkedAccountResponse(provider=a.provider, linked_at=a.created_at) for a in accounts
        ],
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/profile", response_model=ProfileResponse)
async def get_profile(
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> ProfileResponse:
    """Return the authenticated user's profile and safe linked-account metadata."""
    return await _build_profile(db, current_user)


@router.patch("/profile", response_model=ProfileResponse)
async def update_profile(
    req: UpdateProfileRequest,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> ProfileResponse:
    """Update the authenticated user's display name (``full_name`` only)."""
    try:
        current_user.full_name = req.full_name
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.error("Profile update transaction failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update profile.",
        ) from exc
    return await _build_profile(db, current_user)


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    req: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Change the authenticated user's local password.

    Verifies the current password (Argon2id), rejects reuse, stores a new Argon2id
    hash, revokes all refresh sessions, and records an audit event atomically.
    """
    stored_hash = current_user.password_hash
    if not stored_hash:
        # Google-only account: never pass a null hash to the verifier, never auto-create a password.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This account does not have a local password configured.",
        )

    if not verify_password(req.current_password, stored_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    if verify_password(req.new_password, stored_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from the current password.",
        )

    now = datetime.now(timezone.utc)
    try:
        current_user.password_hash = hash_password(req.new_password)
        revoke_res = await db.execute(
            update(DBSession)
            .where(DBSession.user_id == current_user.id, DBSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await audit_service.log_event(
            db=db,
            action="user.password_change",
            user_id=current_user.id,
            entity_type="user",
            entity_id=str(current_user.id),
            details={
                "method": "authenticated_change",
                "sessions_revoked": int(revoke_res.rowcount or 0),
            },
            request=request,
        )
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.error("Password change transaction failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to change password.",
        ) from exc

    _clear_refresh_cookie(response)
    return MessageResponse(
        message="Password changed successfully. Please sign in again on your devices."
    )
