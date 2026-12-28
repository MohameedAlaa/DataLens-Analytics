"""FastAPI router for DataLens authentication, sessions, and identity management."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    HTTPException,
    Header,
    Request,
    Response,
    status,
)
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings as app_settings
from core.auth.config import auth_settings
from core.auth.security import (
    ExpiredTokenError,
    InvalidTokenError,
    compute_otp_hash,
    create_access_token,
    decode_access_token,
    generate_otp_code,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_otp_code,
    verify_password,
)
from db.models.user import Account, OTPChallenge, Session as DBSession, User
from db.session import get_db_session
from services.auth.google import GoogleAuthError, get_google_verifier
from services.email import EmailDeliveryError, get_email_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication"])

bearer_scheme = HTTPBearer(auto_error=False)


# ---------------------------------------------------------------------------
# Request & Response Schemas
# ---------------------------------------------------------------------------

class UserResponse(BaseModel):
    """User profile response model (never exposes password hashes or tokens)."""
    id: uuid.UUID
    email: str
    full_name: Optional[str] = None
    role: str = "user"
    is_active: bool = True
    is_verified: bool = False
    created_at: datetime

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    """Token response containing short-lived in-memory access token and profile."""
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


class SignUpRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("email")
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class SignInRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., max_length=128)

    @field_validator("email")
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6)

    @field_validator("email")
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("code")
    def normalize_code(cls, v: str) -> str:
        return v.strip()


class ResendVerificationRequest(BaseModel):
    email: EmailStr

    @field_validator("email")
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class ForgotPasswordRequest(BaseModel):
    email: EmailStr

    @field_validator("email")
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6)
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("email")
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("code")
    def normalize_code(cls, v: str) -> str:
        return v.strip()


class GoogleAuthRequest(BaseModel):
    id_token: str = Field(..., min_length=10)


class MessageResponse(BaseModel):
    message: str
    email: Optional[str] = None


# ---------------------------------------------------------------------------
# Helpers: Cookie & Origin Verification
# ---------------------------------------------------------------------------

def _set_refresh_cookie(response: Response, raw_token: str) -> None:
    """Set secure HttpOnly refresh token cookie on the response."""
    response.set_cookie(
        key=auth_settings.refresh_cookie_name,
        value=raw_token,
        max_age=auth_settings.refresh_token_ttl_seconds,
        expires=auth_settings.refresh_token_ttl_seconds,
        path="/",  # Accessible for auth endpoints across prefixes
        httponly=True,
        secure=auth_settings.cookie_secure,
        samesite=auth_settings.cookie_samesite,
    )


def _clear_refresh_cookie(response: Response) -> None:
    """Clear refresh token cookie."""
    response.delete_cookie(
        key=auth_settings.refresh_cookie_name,
        path="/",
        httponly=True,
        secure=auth_settings.cookie_secure,
        samesite=auth_settings.cookie_samesite,
    )


def _raise_unauthorized_clearing_refresh_cookie(
    detail: str,
    *,
    headers: Optional[Dict[str, str]] = None,
) -> None:
    """Raise HTTP 401 while ensuring Set-Cookie deletion headers reach the client.

    Because raising HTTPException bypasses the route's injected Response object,
    we generate the exact Starlette deletion headers via _clear_refresh_cookie on
    an ephemeral Response and attach them to the exception for http_exception_handler.
    """
    cookie_response = Response()
    _clear_refresh_cookie(cookie_response)
    exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers=headers,
    )
    setattr(exc, "_response_raw_headers", list(cookie_response.raw_headers))
    raise exc


def _validate_origin(request: Request) -> None:
    """Validate Origin/Referer for cookie-authenticated mutation endpoints to prevent CSRF."""
    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin:
        return  # Allow same-origin or non-browser API clients

    parsed = urlparse(origin)
    try:
        _ = parsed.port
    except ValueError:
        logger.warning("CSRF/Origin check failed: malformed netloc/port in '%s'", origin)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-origin request rejected.",
        )

    origin_base = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")

    # Check against configured CORS origins and frontend origin
    allowed = {o.rstrip("/") for o in app_settings.cors_origins if o}
    if auth_settings.frontend_origin:
        allowed.add(auth_settings.frontend_origin.rstrip("/"))

    # Check if wildcard is enabled in dev
    if "*" in allowed:
        return

    # Check exact origin match
    if origin_base in allowed:
        return

    # In local development, permit loopback origins (strict hostname check)
    hostname = (parsed.hostname or "").lower()
    if not app_settings.is_production and (hostname in {"localhost", "127.0.0.1", "::1"} or hostname.endswith(".localhost")):
        return

    logger.warning("CSRF/Origin check failed: untrusted origin '%s'", origin)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Cross-origin request rejected.",
    )


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensure datetime has UTC timezone (normalizing SQLite naive datetimes in tests)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# Dependencies: Current User
# ---------------------------------------------------------------------------

async def get_current_user(
    auth: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db_session),
) -> User:
    """FastAPI dependency extracting and validating the Bearer access token."""
    if not auth or not auth.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(auth.credentials)
    except ExpiredTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
        )

    try:
        user_uuid = uuid.UUID(user_id_str)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identifier in token.",
        )

    result = await db.execute(select(User).where(User.id == user_uuid))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User associated with this token does not exist.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated.",
        )

    return user


async def get_current_verified_user(
    user: User = Depends(get_current_user),
) -> User:
    """Ensure current user is both active and email-verified."""
    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification required.",
        )
    return user


async def require_admin(
    user: User = Depends(get_current_verified_user),
) -> User:
    """Ensure current user is active, email-verified, and has administrator privileges."""
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrative privileges required.",
        )
    return user


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/signup", response_model=MessageResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    req: SignUpRequest,
    db: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Register a new user account and dispatch email verification OTP challenge."""
    email = req.email.strip().lower()

    # Check for existing user
    stmt = select(User).where(User.email == email)
    res = await db.execute(stmt)
    existing_user = res.scalar_one_or_none()

    now = datetime.now(timezone.utc)

    if existing_user is not None:
        if existing_user.is_verified:
            # Account enumeration resistance: return generic message
            return MessageResponse(
                message="If this email is not yet registered, a verification code has been sent.",
                email=email,
            )
        else:
            # Unverified account: allow a resend challenge
            target_user = existing_user
    else:
        # Create unverified user with default role 'user'
        target_user = User(
            email=email,
            password_hash=hash_password(req.password),
            full_name=req.name.strip() if req.name else None,
            is_active=True,
            is_verified=False,
            role="user",
        )
        db.add(target_user)
        await db.flush()

    # Invalidate previous unconsumed verification challenges
    await db.execute(
        update(OTPChallenge)
        .where(
            OTPChallenge.email == email,
            OTPChallenge.purpose == "email_verification",
            OTPChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )

    # Generate OTP and store HMAC
    code = generate_otp_code()
    challenge_id = uuid.uuid4()
    otp_hash = compute_otp_hash(challenge_id, "email_verification", email, code)

    challenge = OTPChallenge(
        id=challenge_id,
        user_id=target_user.id,
        email=email,
        otp_hash=otp_hash,
        purpose="email_verification",
        expires_at=now + timedelta(seconds=auth_settings.otp_expiry_seconds),
        attempts=0,
        max_attempts=auth_settings.otp_max_attempts,
    )
    db.add(challenge)
    await db.commit()

    # Dispatch email
    email_service = get_email_service()
    try:
        await email_service.send_verification_email(
            to_email=email,
            otp=code,
            user_name=target_user.full_name,
        )
    except EmailDeliveryError as exc:
        logger.warning("Failed to deliver verification email to %s: %s", email, exc)
        # Invalidate the undelivered challenge so user is not blocked by cooldown on resend
        await db.execute(
            update(OTPChallenge)
            .where(OTPChallenge.id == challenge_id)
            .values(consumed_at=now)
        )
        await db.commit()
        return MessageResponse(
            message="Account created successfully, but the verification email could not be delivered. Please use the verification page to request a code once email service is available.",
            email=email,
        )

    return MessageResponse(
        message="Account created successfully. Please check your email for the verification code.",
        email=email,
    )


@router.post("/verify-email", response_model=TokenResponse)
async def verify_email(
    req: VerifyEmailRequest,
    response: Response,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """Verify an email address using a valid 6-digit OTP challenge and issue an initial session."""
    email = req.email.strip().lower()
    now = datetime.now(timezone.utc)

    # Find the latest challenge for this email and purpose with row lock
    stmt = (
        select(OTPChallenge)
        .where(
            OTPChallenge.email == email,
            OTPChallenge.purpose == "email_verification",
        )
        .order_by(OTPChallenge.created_at.desc())
        .with_for_update()
    )
    res = await db.execute(stmt)
    challenge = res.scalars().first()

    if not challenge or _ensure_utc(challenge.expires_at) < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code.",
        )

    if challenge.attempts >= challenge.max_attempts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has exceeded the maximum number of attempts. Please request a new code.",
        )

    if challenge.consumed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code.",
        )

    # Verify code using constant-time comparison
    is_valid = verify_otp_code(
        challenge.id,
        "email_verification",
        email,
        req.code,
        challenge.otp_hash,
    )

    if not is_valid:
        challenge.attempts += 1
        await db.commit()
        remaining = max(0, challenge.max_attempts - challenge.attempts)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid verification code. {remaining} attempt(s) remaining.",
        )

    # Atomically mark challenge as consumed (single-use defense against concurrent consumption)
    consume_stmt = (
        update(OTPChallenge)
        .where(
            OTPChallenge.id == challenge.id,
            OTPChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    consume_res = await db.execute(consume_stmt)
    if consume_res.rowcount == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code.",
        )

    # Mark user as verified
    user_stmt = select(User).where(User.email == email)
    user_res = await db.execute(user_stmt)
    user = user_res.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User account not found.")

    user.is_verified = True

    # Issue refresh session and access token
    raw_refresh = generate_refresh_token()
    session_record = DBSession(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=now + timedelta(seconds=auth_settings.refresh_token_ttl_seconds),
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    db.add(session_record)
    await db.commit()
    await db.refresh(user)

    _set_refresh_cookie(response, raw_refresh)
    access_token = create_access_token(user.id, user.email, role=user.role)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=auth_settings.access_token_ttl_seconds,
        user=UserResponse.model_validate(user),
    )


@router.post("/resend-verification", response_model=MessageResponse)
async def resend_verification(
    req: ResendVerificationRequest,
    db: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Resend email verification OTP subject to 60-second cooldown and enumeration protection."""
    email = req.email.strip().lower()
    now = datetime.now(timezone.utc)

    stmt = select(User).where(User.email == email)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()

    # Neutral response if user does not exist or is already verified
    if not user or user.is_verified:
        return MessageResponse(
            message="If your account requires verification, a new code has been sent.",
            email=email,
        )

    # Check cooldown against the latest challenge
    latest_stmt = (
        select(OTPChallenge)
        .where(OTPChallenge.email == email, OTPChallenge.purpose == "email_verification")
        .order_by(OTPChallenge.created_at.desc())
    )
    latest_res = await db.execute(latest_stmt)
    latest_challenge = latest_res.scalars().first()

    if latest_challenge:
        elapsed = (now - _ensure_utc(latest_challenge.created_at)).total_seconds()
        if elapsed < auth_settings.otp_resend_cooldown_seconds:
            wait_seconds = int(auth_settings.otp_resend_cooldown_seconds - elapsed)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Please wait {wait_seconds} seconds before requesting a new code.",
            )

    # Invalidate older unconsumed challenges
    await db.execute(
        update(OTPChallenge)
        .where(
            OTPChallenge.email == email,
            OTPChallenge.purpose == "email_verification",
            OTPChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )

    code = generate_otp_code()
    challenge_id = uuid.uuid4()
    otp_hash = compute_otp_hash(challenge_id, "email_verification", email, code)

    new_challenge = OTPChallenge(
        id=challenge_id,
        user_id=user.id,
        email=email,
        otp_hash=otp_hash,
        purpose="email_verification",
        expires_at=now + timedelta(seconds=auth_settings.otp_expiry_seconds),
        attempts=0,
        max_attempts=auth_settings.otp_max_attempts,
    )
    db.add(new_challenge)
    await db.commit()

    email_service = get_email_service()
    try:
        await email_service.send_verification_email(
            to_email=email,
            otp=code,
            user_name=user.full_name,
        )
    except EmailDeliveryError as exc:
        logger.warning("Failed to resend verification email to %s: %s", email, exc)
        await db.execute(
            update(OTPChallenge)
            .where(OTPChallenge.id == challenge_id)
            .values(consumed_at=now)
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery service is currently unavailable. Please try again shortly.",
        )

    return MessageResponse(
        message="A new verification code has been dispatched to your email.",
        email=email,
    )


@router.post("/signin", response_model=TokenResponse)
async def signin(
    req: SignInRequest,
    response: Response,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """Authenticate with email and password, issuing access token and rotating refresh cookie."""
    email = req.email.strip().lower()

    stmt = select(User).where(User.email == email)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()

    # Generic invalid credentials message to prevent account enumeration
    if not user or not user.password_hash or not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Please contact support.",
        )

    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email address is not verified. Please verify your email before signing in.",
        )

    now = datetime.now(timezone.utc)
    raw_refresh = generate_refresh_token()
    session_record = DBSession(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=now + timedelta(seconds=auth_settings.refresh_token_ttl_seconds),
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    db.add(session_record)
    await db.commit()

    _set_refresh_cookie(response, raw_refresh)
    access_token = create_access_token(user.id, user.email, role=user.role)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=auth_settings.access_token_ttl_seconds,
        user=UserResponse.model_validate(user),
    )


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(
    req: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Initiate password reset flow. Returns non-enumerating generic response."""
    email = req.email.strip().lower()
    now = datetime.now(timezone.utc)

    stmt = select(User).where(User.email == email)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()

    # Always return success message to prevent user enumeration
    if not user or not user.is_active:
        return MessageResponse(
            message="If an account with this email exists, a password reset code has been sent.",
            email=email,
        )

    # Cooldown check
    latest_stmt = (
        select(OTPChallenge)
        .where(OTPChallenge.email == email, OTPChallenge.purpose == "password_reset")
        .order_by(OTPChallenge.created_at.desc())
    )
    latest_res = await db.execute(latest_stmt)
    latest_challenge = latest_res.scalars().first()

    if latest_challenge:
        elapsed = (now - _ensure_utc(latest_challenge.created_at)).total_seconds()
        if elapsed < auth_settings.otp_resend_cooldown_seconds:
            wait_seconds = int(auth_settings.otp_resend_cooldown_seconds - elapsed)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Please wait {wait_seconds} seconds before requesting another reset code.",
            )

    # Invalidate older password_reset challenges
    await db.execute(
        update(OTPChallenge)
        .where(
            OTPChallenge.email == email,
            OTPChallenge.purpose == "password_reset",
            OTPChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )

    code = generate_otp_code()
    challenge_id = uuid.uuid4()
    otp_hash = compute_otp_hash(challenge_id, "password_reset", email, code)

    new_challenge = OTPChallenge(
        id=challenge_id,
        user_id=user.id,
        email=email,
        otp_hash=otp_hash,
        purpose="password_reset",
        expires_at=now + timedelta(seconds=auth_settings.otp_expiry_seconds),
        attempts=0,
        max_attempts=auth_settings.otp_max_attempts,
    )
    db.add(new_challenge)
    await db.commit()

    email_service = get_email_service()
    try:
        await email_service.send_password_reset_email(
            to_email=email,
            otp=code,
            user_name=user.full_name,
        )
    except EmailDeliveryError as exc:
        logger.warning("Failed to send password reset email to %s: %s", email, exc)
        await db.execute(
            update(OTPChallenge)
            .where(OTPChallenge.id == challenge_id)
            .values(consumed_at=now)
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery service is currently unavailable. Please try again shortly.",
        )

    return MessageResponse(
        message="If an account with this email exists, a password reset code has been sent.",
        email=email,
    )


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    req: ResetPasswordRequest,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Verify reset OTP challenge, update password with Argon2id, and revoke all active sessions."""
    email = req.email.strip().lower()
    now = datetime.now(timezone.utc)

    # Find the latest password_reset challenge with row lock
    stmt = (
        select(OTPChallenge)
        .where(
            OTPChallenge.email == email,
            OTPChallenge.purpose == "password_reset",
        )
        .order_by(OTPChallenge.created_at.desc())
        .with_for_update()
    )
    res = await db.execute(stmt)
    challenge = res.scalars().first()

    if not challenge or _ensure_utc(challenge.expires_at) < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset code.",
        )

    if challenge.attempts >= challenge.max_attempts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset code has exceeded maximum attempts. Please request a new code.",
        )

    if challenge.consumed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset code.",
        )

    is_valid = verify_otp_code(
        challenge.id,
        "password_reset",
        email,
        req.code,
        challenge.otp_hash,
    )

    if not is_valid:
        challenge.attempts += 1
        await db.commit()
        remaining = max(0, challenge.max_attempts - challenge.attempts)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid reset code. {remaining} attempt(s) remaining.",
        )

    # Atomically mark challenge consumed (single-use defense against concurrent consumption)
    consume_stmt = (
        update(OTPChallenge)
        .where(
            OTPChallenge.id == challenge.id,
            OTPChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    consume_res = await db.execute(consume_stmt)
    if consume_res.rowcount == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset code.",
        )

    user_stmt = select(User).where(User.email == email)
    user_res = await db.execute(user_stmt)
    user = user_res.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User account not found.")

    # Update password and revoke ALL existing refresh sessions
    user.password_hash = hash_password(req.new_password)

    await db.execute(
        update(DBSession)
        .where(DBSession.user_id == user.id, DBSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.commit()

    _clear_refresh_cookie(response)

    return MessageResponse(
        message="Password has been reset successfully. Please sign in with your new password.",
        email=email,
    )


@router.get("/me", response_model=UserResponse)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    """Return the profile of the currently authenticated user."""
    return UserResponse.model_validate(current_user)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_tokens(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """Rotate refresh token, reissue access token, and detect token reuse attacks."""
    _validate_origin(request)

    raw_refresh = request.cookies.get(auth_settings.refresh_cookie_name)
    if not raw_refresh:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token missing.",
        )

    token_hash = hash_refresh_token(raw_refresh)
    now = datetime.now(timezone.utc)

    stmt = select(DBSession).where(DBSession.token_hash == token_hash).with_for_update()
    res = await db.execute(stmt)
    session_record = res.scalar_one_or_none()

    if not session_record:
        _raise_unauthorized_clearing_refresh_cookie("Invalid refresh session.")

    # Reuse Detection: If token was already revoked, inspect rotation leeway
    if session_record.revoked_at is not None:
        elapsed = (now - _ensure_utc(session_record.revoked_at)).total_seconds()
        # Concurrency leeway window (15s): handle concurrent in-flight requests from multiple tabs gracefully
        if elapsed <= 15.0:
            logger.info(
                "Concurrent refresh request for recently rotated session (elapsed=%.2fs, user_id=%s). Rejecting single request without revoking active sessions.",
                elapsed,
                session_record.user_id,
            )
            _raise_unauthorized_clearing_refresh_cookie(
                "Session has already been rotated. Please use updated credentials."
            )

        logger.warning(
            "Refresh token reuse detected outside grace window (elapsed=%.2fs) for user_id=%s! Revoking all active sessions.",
            elapsed,
            session_record.user_id,
        )
        await db.execute(
            update(DBSession)
            .where(DBSession.user_id == session_record.user_id, DBSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await db.commit()
        _raise_unauthorized_clearing_refresh_cookie(
            "Session security compromise detected. All active sessions have been revoked."
        )

    # Expiration check
    if _ensure_utc(session_record.expires_at) < now:
        session_record.revoked_at = now
        await db.commit()
        _raise_unauthorized_clearing_refresh_cookie(
            "Refresh session has expired. Please sign in again."
        )

    # Revoke current session (Rotation)
    session_record.revoked_at = now

    # Fetch user
    user_stmt = select(User).where(User.id == session_record.user_id)
    user_res = await db.execute(user_stmt)
    user = user_res.scalar_one_or_none()

    if not user or not user.is_active:
        await db.commit()
        _raise_unauthorized_clearing_refresh_cookie(
            "User account is inactive or deleted."
        )

    # Issue new rotating refresh token
    new_raw_refresh = generate_refresh_token()
    new_session = DBSession(
        user_id=user.id,
        token_hash=hash_refresh_token(new_raw_refresh),
        expires_at=now + timedelta(seconds=auth_settings.refresh_token_ttl_seconds),
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    db.add(new_session)
    await db.commit()

    _set_refresh_cookie(response, new_raw_refresh)
    new_access_token = create_access_token(user.id, user.email, role=user.role)

    return TokenResponse(
        access_token=new_access_token,
        token_type="bearer",
        expires_in=auth_settings.access_token_ttl_seconds,
        user=UserResponse.model_validate(user),
    )


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Revoke the current session and clear the refresh cookie."""
    _validate_origin(request)

    raw_refresh = request.cookies.get(auth_settings.refresh_cookie_name)
    if raw_refresh:
        token_hash = hash_refresh_token(raw_refresh)
        now = datetime.now(timezone.utc)
        await db.execute(
            update(DBSession)
            .where(DBSession.token_hash == token_hash, DBSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await db.commit()

    _clear_refresh_cookie(response)
    return MessageResponse(message="Logged out successfully.")


@router.post("/logout-all", response_model=MessageResponse)
async def logout_all(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Revoke all active sessions for the current user and clear the refresh cookie."""
    _validate_origin(request)

    now = datetime.now(timezone.utc)
    await db.execute(
        update(DBSession)
        .where(DBSession.user_id == current_user.id, DBSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.commit()

    _clear_refresh_cookie(response)
    return MessageResponse(message="All sessions have been revoked successfully.")


@router.post("/google", response_model=TokenResponse)
async def google_sign_in(
    req: GoogleAuthRequest,
    response: Response,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """Authenticate or register via Google ID token.

    Enforces strict account linking rules:
    - Never automatically links Google identity to existing local account on email alone.
    - Resolves existing linked account via (provider='google', provider_account_id=sub).
    - If user exists locally with same email but is not linked, returns 409 Conflict.
    - If new, creates verified user with linked Account record.
    """
    _validate_origin(request)

    verifier = get_google_verifier()
    try:
        google_info = verifier.verify(req.id_token)
    except GoogleAuthError as exc:
        logger.warning("Google authentication failure: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Google authentication failed: {str(exc)}",
        )

    now = datetime.now(timezone.utc)

    # 1. Check if an Account already exists for this provider and subject
    account_stmt = select(Account).where(
        Account.provider == "google",
        Account.provider_account_id == google_info.sub,
    )
    account_res = await db.execute(account_stmt)
    account = account_res.scalar_one_or_none()

    if account is not None:
        # Existing Google-linked user
        user_stmt = select(User).where(User.id == account.user_id)
        user_res = await db.execute(user_stmt)
        user = user_res.scalar_one_or_none()

        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is deactivated.",
            )
    else:
        # 2. No linked Google account exists. Check if user with this email already exists locally.
        email = google_info.email.strip().lower()
        user_stmt = select(User).where(User.email == email)
        user_res = await db.execute(user_stmt)
        existing_user = user_res.scalar_one_or_none()

        if existing_user is not None:
            # Conflict policy: Do not automatically link!
            logger.info("Rejected automatic Google linking for existing email %s", email)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "An account with this email address already exists. "
                    "Please sign in with your email and password to link your Google account."
                ),
            )

        # 3. Completely new user: create User and Account
        user = User(
            email=email,
            full_name=google_info.name,
            is_active=True,
            is_verified=True,  # Google verified email claim is True
            role="user",
        )
        db.add(user)
        await db.flush()

        account = Account(
            user_id=user.id,
            provider="google",
            provider_account_id=google_info.sub,
        )
        db.add(account)

    # Issue refresh session and access token
    raw_refresh = generate_refresh_token()
    session_record = DBSession(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=now + timedelta(seconds=auth_settings.refresh_token_ttl_seconds),
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    db.add(session_record)
    await db.commit()
    await db.refresh(user)

    _set_refresh_cookie(response, raw_refresh)
    access_token = create_access_token(user.id, user.email, role=user.role)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=auth_settings.access_token_ttl_seconds,
        user=UserResponse.model_validate(user),
    )
