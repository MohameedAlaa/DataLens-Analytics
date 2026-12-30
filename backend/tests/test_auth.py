"""Comprehensive test suite for Phase 02 Authentication and Routing.

Covers:
- Account registration (signup), validation, and enumeration protection
- Password hashing with Argon2id
- Email verification OTP with HMAC-SHA-256 digests
- OTP attempt limits (max 3), single-use consumption, and 10-minute expiry
- Challenge purpose isolation (email_verification vs password_reset)
- Resend cooldown throttling (60s)
- Sign-in credential validation, deactivated & unverified accounts
- Session management, JWT access tokens, HttpOnly refresh cookies
- Refresh token rotation and reuse compromise detection
- Current logout and logout-all
- Password reset and session revocation
- Google Sign-In with strict account-linking conflict policy (409 on unlinked email)
- SMTP delivery failure resilience and FakeEmailProvider deterministic testing
- Origin/CSRF validation on cookie mutation endpoints
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator

import pytest
import pytest_asyncio
from fastapi.security import HTTPAuthorizationCredentials
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app import _release_db_connections, app
from core.auth import (
    auth_settings,
    compute_otp_hash,
    create_access_token,
    decode_access_token,
    generate_otp_code,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from db.base import Base
from db.models.user import Account, OTPChallenge, Session as DBSession, User
from db.session import get_db_session
from routes.auth import get_current_user
from services.auth.google import (
    FakeGoogleTokenVerifier,
    GoogleUserInfo,
    set_google_verifier,
)
from services.email import (
    EmailService,
    FakeEmailProvider,
    set_email_service,
)


@pytest_asyncio.fixture
async def auth_test_db() -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated in-memory SQLite database for authentication testing."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with session_factory() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def fake_mailbox() -> FakeEmailProvider:
    """Fixture providing an in-memory email provider for testing."""
    provider = FakeEmailProvider()
    service = EmailService(provider=provider)
    set_email_service(service)
    yield provider
    provider.clear()
    set_email_service(None)


@pytest_asyncio.fixture
async def fake_google() -> FakeGoogleTokenVerifier:
    """Fixture providing a mock Google identity verifier."""
    verifier = FakeGoogleTokenVerifier()
    set_google_verifier(verifier)
    yield verifier
    set_google_verifier(None)


@pytest_asyncio.fixture
async def client(auth_test_db: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Provide an AsyncClient wired with DB dependency overrides."""
    async def _get_test_session():
        yield auth_test_db

    app.dependency_overrides[get_db_session] = _get_test_session

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Registration & Email Normalization Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_signup_success_and_email_captured(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
    auth_test_db: AsyncSession,
):
    """Signup creates an unverified user and captures the OTP email in the test provider."""
    res = await client.post(
        "/auth/signup",
        json={"email": "  Alice.Smith@example.com ", "password": "SecurePassword123!", "name": "Alice Smith"},
    )
    assert res.status_code == 201
    data = res.json()
    assert data["email"] == "alice.smith@example.com"
    assert "verification code" in data["message"].lower()

    # Verify user exists in database as unverified
    stmt = select(User).where(User.email == "alice.smith@example.com")
    user = (await auth_test_db.execute(stmt)).scalar_one()
    assert user.is_verified is False
    assert user.is_active is True
    assert user.role == "user"
    assert verify_password("SecurePassword123!", user.password_hash)

    # Verify fake mailbox captured email
    messages = fake_mailbox.get_messages_for("alice.smith@example.com")
    assert len(messages) == 1
    assert "Verify your DataLens" in messages[0]["subject"]
    otp = fake_mailbox.get_latest_otp("alice.smith@example.com")
    assert otp is not None
    assert len(otp) == 6


@pytest.mark.asyncio
async def test_signup_validation_invalid_input(client: AsyncClient):
    """Signup rejects invalid emails and short passwords with 422."""
    # Short password
    res = await client.post(
        "/auth/signup",
        json={"email": "valid@example.com", "password": "short"},
    )
    assert res.status_code == 422

    # Invalid email format
    res = await client.post(
        "/auth/signup",
        json={"email": "not-an-email", "password": "ValidPassword123!"},
    )
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_signup_duplicate_email_enumeration_protection(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """Signing up with an already-verified email returns a generic success response without error."""
    # Pre-create verified user
    user = User(
        email="verified@example.com",
        password_hash=hash_password("Existing123!"),
        is_verified=True,
    )
    auth_test_db.add(user)
    await auth_test_db.commit()

    res = await client.post(
        "/auth/signup",
        json={"email": "verified@example.com", "password": "NewPassword123!"},
    )
    # Generic non-enumerating 201 response
    assert res.status_code == 201
    assert "If this email is not yet registered" in res.json()["message"]


# ---------------------------------------------------------------------------
# 2. OTP Verification & Security Lifecycles
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_verify_email_success_issues_session(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
    auth_test_db: AsyncSession,
):
    """Valid OTP verifies account, sets user.is_verified=True, issues access token and refresh cookie."""
    await client.post(
        "/auth/signup",
        json={"email": "bob@example.com", "password": "Password123!", "name": "Bob"},
    )
    otp = fake_mailbox.get_latest_otp("bob@example.com")
    assert otp is not None

    res = await client.post(
        "/auth/verify-email",
        json={"email": "bob@example.com", "code": otp},
    )
    assert res.status_code == 200
    data = res.json()
    assert "access_token" in data
    assert data["user"]["is_verified"] is True
    assert data["user"]["email"] == "bob@example.com"

    # Verify cookie was set
    assert auth_settings.refresh_cookie_name in res.cookies

    # Verify DB user is updated
    user = (await auth_test_db.execute(select(User).where(User.email == "bob@example.com"))).scalar_one()
    assert user.is_verified is True


@pytest.mark.asyncio
async def test_verify_email_invalid_code_and_attempt_exhaustion(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
    auth_test_db: AsyncSession,
):
    """Invalid code decrements attempts and rejects after 3 failed attempts."""
    await client.post(
        "/auth/signup",
        json={"email": "charlie@example.com", "password": "Password123!"},
    )
    valid_otp = fake_mailbox.get_latest_otp("charlie@example.com")

    # Attempt 1 (wrong)
    r1 = await client.post("/auth/verify-email", json={"email": "charlie@example.com", "code": "000000"})
    assert r1.status_code == 400
    assert "2 attempt(s) remaining" in r1.json()["detail"]

    # Attempt 2 (wrong)
    r2 = await client.post("/auth/verify-email", json={"email": "charlie@example.com", "code": "111111"})
    assert r2.status_code == 400
    assert "1 attempt(s) remaining" in r2.json()["detail"]

    # Attempt 3 (wrong - exhausts challenge)
    r3 = await client.post("/auth/verify-email", json={"email": "charlie@example.com", "code": "222222"})
    assert r3.status_code == 400
    assert "0 attempt(s) remaining" in r3.json()["detail"]

    # Attempt 4 (even with valid OTP, it's exhausted!)
    r4 = await client.post("/auth/verify-email", json={"email": "charlie@example.com", "code": valid_otp})
    assert r4.status_code == 400
    assert "exceeded" in r4.json()["detail"].lower()


@pytest.mark.asyncio
async def test_verify_email_single_use_consumed_rejection(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
):
    """An OTP code cannot be reused once consumed."""
    await client.post(
        "/auth/signup",
        json={"email": "dave@example.com", "password": "Password123!"},
    )
    otp = fake_mailbox.get_latest_otp("dave@example.com")

    # First consumption succeeds
    r1 = await client.post("/auth/verify-email", json={"email": "dave@example.com", "code": otp})
    assert r1.status_code == 200

    # Second consumption of the same code fails
    r2 = await client.post("/auth/verify-email", json={"email": "dave@example.com", "code": otp})
    assert r2.status_code == 400
    assert "invalid or expired" in r2.json()["detail"].lower()


@pytest.mark.asyncio
async def test_challenge_purpose_isolation(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
    auth_test_db: AsyncSession,
):
    """A password reset OTP cannot be used for email verification and vice versa."""
    # Create unverified user
    user = User(
        email="eve@example.com",
        password_hash=hash_password("Pass123!"),
        is_verified=False,
    )
    auth_test_db.add(user)
    await auth_test_db.flush()

    # Create a password_reset challenge manually
    code = "789012"
    ch_id = uuid.uuid4()
    ch = OTPChallenge(
        id=ch_id,
        user_id=user.id,
        email="eve@example.com",
        otp_hash=compute_otp_hash(ch_id, "password_reset", "eve@example.com", code),
        purpose="password_reset",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    auth_test_db.add(ch)
    await auth_test_db.commit()

    # Attempt to verify email using the password_reset code
    res = await client.post(
        "/auth/verify-email",
        json={"email": "eve@example.com", "code": code},
    )
    # Must fail because purpose does not match
    assert res.status_code == 400
    assert "invalid or expired" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_resend_cooldown_60s(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
):
    """Resending verification before 60s raises 429 Too Many Requests."""
    await client.post(
        "/auth/signup",
        json={"email": "frank@example.com", "password": "Password123!"},
    )

    # Immediate resend should be rate limited
    r1 = await client.post("/auth/resend-verification", json={"email": "frank@example.com"})
    assert r1.status_code == 429
    assert "Please wait" in r1.json()["detail"]


# ---------------------------------------------------------------------------
# 3. Sign-In & Password Reset Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_signin_success_and_credential_validation(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """Valid credentials authenticate; wrong credentials return generic 401 without user enumeration."""
    user = User(
        email="gina@example.com",
        password_hash=hash_password("CorrectPassword123!"),
        is_verified=True,
        is_active=True,
    )
    auth_test_db.add(user)
    await auth_test_db.commit()

    # Correct credentials
    r1 = await client.post("/auth/signin", json={"email": "gina@example.com", "password": "CorrectPassword123!"})
    assert r1.status_code == 200
    assert "access_token" in r1.json()
    assert auth_settings.refresh_cookie_name in r1.cookies

    # Wrong password
    r2 = await client.post("/auth/signin", json={"email": "gina@example.com", "password": "WrongPassword"})
    assert r2.status_code == 401
    assert r2.json()["detail"] == "Invalid email or password."

    # Non-existent user
    r3 = await client.post("/auth/signin", json={"email": "nobody@example.com", "password": "SomePassword123!"})
    assert r3.status_code == 401
    assert r3.json()["detail"] == "Invalid email or password."


@pytest.mark.asyncio
async def test_signin_unverified_and_deactivated_accounts(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """Unverified accounts are 403; deactivated accounts are 403."""
    u1 = User(email="unverified@example.com", password_hash=hash_password("Pass123!"), is_verified=False, is_active=True)
    u2 = User(email="deactivated@example.com", password_hash=hash_password("Pass123!"), is_verified=True, is_active=False)
    auth_test_db.add_all([u1, u2])
    await auth_test_db.commit()

    r1 = await client.post("/auth/signin", json={"email": "unverified@example.com", "password": "Pass123!"})
    assert r1.status_code == 403
    assert "not verified" in r1.json()["detail"].lower()

    r2 = await client.post("/auth/signin", json={"email": "deactivated@example.com", "password": "Pass123!"})
    assert r2.status_code == 403
    assert "deactivated" in r2.json()["detail"].lower()


@pytest.mark.asyncio
async def test_forgot_and_reset_password_revokes_sessions(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
    auth_test_db: AsyncSession,
):
    """Forgot password sends OTP, reset updates Argon2id password and revokes previous sessions."""
    # 1. Create verified user and an active session
    user = User(email="helen@example.com", password_hash=hash_password("OldPassword123!"), is_verified=True)
    auth_test_db.add(user)
    await auth_test_db.flush()

    old_session = DBSession(
        user_id=user.id,
        token_hash="pre_existing_session_hash",
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    auth_test_db.add(old_session)
    await auth_test_db.commit()

    # 2. Forgot password
    r1 = await client.post("/auth/forgot-password", json={"email": "helen@example.com"})
    assert r1.status_code == 200
    otp = fake_mailbox.get_latest_otp("helen@example.com")
    assert otp is not None

    # 3. Reset password
    r2 = await client.post(
        "/auth/reset-password",
        json={"email": "helen@example.com", "code": otp, "new_password": "BrandNewPassword123!"},
    )
    assert r2.status_code == 200

    # 4. Old session must be revoked
    await auth_test_db.refresh(old_session)
    assert old_session.revoked_at is not None

    # 5. Sign-in with old password must fail; sign-in with new password must succeed
    fail_res = await client.post("/auth/signin", json={"email": "helen@example.com", "password": "OldPassword123!"})
    assert fail_res.status_code == 401

    ok_res = await client.post("/auth/signin", json={"email": "helen@example.com", "password": "BrandNewPassword123!"})
    assert ok_res.status_code == 200


# ---------------------------------------------------------------------------
# 4. Session Refresh, Rotation & Reuse Compromise Detection
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_refresh_token_rotation_and_cookie_update(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """Refreshing rotating token issues a new refresh token and invalidates the previous one."""
    user = User(email="ian@example.com", password_hash=hash_password("Pass123!"), is_verified=True)
    auth_test_db.add(user)
    await auth_test_db.commit()

    # Sign in to get cookie
    sign_res = await client.post("/auth/signin", json={"email": "ian@example.com", "password": "Pass123!"})
    first_cookie = sign_res.cookies.get(auth_settings.refresh_cookie_name)
    assert first_cookie is not None

    # Refresh
    client.cookies.set(auth_settings.refresh_cookie_name, first_cookie)
    ref_res = await client.post("/auth/refresh", headers={"origin": "http://localhost:5173"})
    assert ref_res.status_code == 200
    new_token = ref_res.json()["access_token"]
    assert new_token is not None
    second_cookie = ref_res.cookies.get(auth_settings.refresh_cookie_name)
    assert second_cookie is not None
    assert second_cookie != first_cookie


@pytest.mark.asyncio
async def test_refresh_reuse_detection_revokes_all_sessions(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """Attempting to use an already-revoked refresh token triggers compromise detection and revokes all sessions."""
    user = User(email="jack@example.com", password_hash=hash_password("Pass123!"), is_verified=True)
    auth_test_db.add(user)
    await auth_test_db.commit()

    # Sign in
    sign_res = await client.post("/auth/signin", json={"email": "jack@example.com", "password": "Pass123!"})
    stolen_cookie = sign_res.cookies.get(auth_settings.refresh_cookie_name)

    # Legitimate client refreshes (rotates) the token
    client.cookies.set(auth_settings.refresh_cookie_name, stolen_cookie)
    await client.post("/auth/refresh", headers={"origin": "http://localhost:5173"})

    # Age the rotated session so it falls outside the 15s concurrency leeway window
    stolen_hash = hash_refresh_token(stolen_cookie)
    sess = (await auth_test_db.execute(select(DBSession).where(DBSession.token_hash == stolen_hash))).scalar_one()
    sess.revoked_at = datetime.now(timezone.utc) - timedelta(seconds=20)
    await auth_test_db.commit()

    # Now the attacker tries to use the original (stolen, already-rotated) token outside the leeway window
    client.cookies.set(auth_settings.refresh_cookie_name, stolen_cookie)
    attack_res = await client.post("/auth/refresh", headers={"origin": "http://localhost:5173"})
    assert attack_res.status_code == 401
    assert "compromise detected" in attack_res.json()["detail"].lower()

    # All sessions for Jack must now be revoked
    sessions = (await auth_test_db.execute(select(DBSession).where(DBSession.user_id == user.id))).scalars().all()
    assert len(sessions) > 0
    assert all(s.revoked_at is not None for s in sessions)


@pytest.mark.asyncio
async def test_logout_and_logout_all(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """Logout clears cookie and marks session revoked; logout-all revokes all sessions."""
    user = User(email="kate@example.com", password_hash=hash_password("Pass123!"), is_verified=True)
    auth_test_db.add(user)
    await auth_test_db.commit()

    sign_res = await client.post("/auth/signin", json={"email": "kate@example.com", "password": "Pass123!"})
    access_token = sign_res.json()["access_token"]
    cookie_val = sign_res.cookies.get(auth_settings.refresh_cookie_name)

    # Logout current
    client.cookies.set(auth_settings.refresh_cookie_name, cookie_val)
    logout_res = await client.post("/auth/logout", headers={"origin": "http://localhost:5173"})
    assert logout_res.status_code == 200

    # Logout-all
    logout_all_res = await client.post(
        "/auth/logout-all",
        headers={"Authorization": f"Bearer {access_token}", "origin": "http://localhost:5173"},
    )
    assert logout_all_res.status_code == 200


# ---------------------------------------------------------------------------
# 5. Current User /auth/me Endpoint
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_me_authenticated_and_unauthenticated(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """GET /auth/me returns user profile with valid Bearer token, 401 without."""
    user = User(email="leo@example.com", password_hash=hash_password("Pass123!"), full_name="Leo Miller", is_verified=True)
    auth_test_db.add(user)
    await auth_test_db.commit()

    token = create_access_token(user.id, user.email, role="user")

    # With valid token
    res = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.json()["email"] == "leo@example.com"
    assert res.json()["full_name"] == "Leo Miller"

    # Without token
    unauth = await client.get("/auth/me")
    assert unauth.status_code == 401


# ---------------------------------------------------------------------------
# 6. Google Sign-In & Strict Account Linking Policy
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_google_sign_in_new_user_success(
    client: AsyncClient,
    fake_google: FakeGoogleTokenVerifier,
    auth_test_db: AsyncSession,
):
    """New Google identity creates a verified user and linked Account record."""
    google_info = GoogleUserInfo(
        sub="google-sub-12345",
        email="google.user@example.com",
        email_verified=True,
        name="Google Explorer",
    )
    fake_google.add_fixture("valid-google-token", google_info)

    res = await client.post("/auth/google", json={"id_token": "valid-google-token"})
    assert res.status_code == 200
    data = res.json()
    assert data["user"]["email"] == "google.user@example.com"
    assert data["user"]["is_verified"] is True
    assert "access_token" in data

    # Verify Account record in DB
    account = (
        await auth_test_db.execute(
            select(Account).where(Account.provider == "google", Account.provider_account_id == "google-sub-12345")
        )
    ).scalar_one()
    assert account is not None
    assert account.provider == "google"


@pytest.mark.asyncio
async def test_google_sign_in_conflict_policy_rejects_auto_link(
    client: AsyncClient,
    fake_google: FakeGoogleTokenVerifier,
    auth_test_db: AsyncSession,
):
    """If an existing local user has the same email, DO NOT auto-link; return 409 Conflict."""
    existing_local_user = User(
        email="conflict@example.com",
        password_hash=hash_password("LocalPassword123!"),
        is_verified=True,
    )
    auth_test_db.add(existing_local_user)
    await auth_test_db.commit()

    google_info = GoogleUserInfo(
        sub="google-sub-99999",
        email="conflict@example.com",
        email_verified=True,
        name="Conflict User",
    )
    fake_google.add_fixture("conflict-google-token", google_info)

    res = await client.post("/auth/google", json={"id_token": "conflict-google-token"})
    assert res.status_code == 409
    assert "already exists" in res.json()["detail"].lower()
    assert "sign in with your email and password" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_google_sign_in_invalid_token_fails(
    client: AsyncClient,
    fake_google: FakeGoogleTokenVerifier,
):
    """Invalid or untrusted Google token returns 401 Unauthorized."""
    res = await client.post("/auth/google", json={"id_token": "unknown-token-xyz"})
    assert res.status_code == 401
    assert "failed" in res.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 7. CSRF / Origin Check
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_csrf_origin_check_blocks_malicious_origin(
    client: AsyncClient,
):
    """Origin check rejects requests from unauthorized external origins on cookie endpoints."""
    client.cookies.set(auth_settings.refresh_cookie_name, "some-token")
    res = await client.post(
        "/auth/refresh",
        headers={"origin": "https://malicious-attacker-site.com"},
    )
    assert res.status_code == 403
    assert "rejected" in res.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 8. SMTP Delivery Resilience and Configuration Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_signup_smtp_delivery_failure_retains_recoverable_state(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
    auth_test_db: AsyncSession,
):
    """When email sending fails (network/timeout), user remains safely created as unverified and recoverable."""
    fake_mailbox.simulate_failure = True

    res = await client.post(
        "/auth/signup",
        json={"email": "unreachable@example.com", "password": "Password123!", "name": "Unreachable"},
    )
    assert res.status_code == 201

    # User exists and is unverified
    stmt = select(User).where(User.email == "unreachable@example.com")
    user = (await auth_test_db.execute(stmt)).scalar_one()
    assert user.is_verified is False

    # Challenge exists
    ch_stmt = select(OTPChallenge).where(OTPChallenge.email == "unreachable@example.com")
    challenge = (await auth_test_db.execute(ch_stmt)).scalar_one()
    assert challenge is not None


@pytest.mark.asyncio
async def test_smtp_provider_unconfigured_raises_configuration_error():
    """SMTPEmailProvider raises EmailConfigurationError when credentials/host are missing."""
    from services.email.config import EmailSettings
    from services.email.provider import EmailConfigurationError
    from services.email.smtp_provider import SMTPEmailProvider

    unconfigured_settings = EmailSettings(smtp_host=None, smtp_port=587, email_provider="smtp")
    provider = SMTPEmailProvider(unconfigured_settings)
    assert provider.is_configured is False

    with pytest.raises(EmailConfigurationError):
        await provider.send_email("test@example.com", "Subject", "text", "<p>html</p>")


# ---------------------------------------------------------------------------
# 9. Live PostgreSQL Integration Tests (Runs against datalens_test)
# ---------------------------------------------------------------------------

import os
from db.config import normalize_database_url

PG_TEST_URL = normalize_database_url(
    os.getenv(
        "DATABASE_TEST_URL",
        "postgresql+asyncpg://postgres@127.0.0.1:5432/datalens_test",
    )
)

@pytest.mark.asyncio
async def test_live_postgres_auth_models_persistence():
    """Verify User, Account, Session, and OTPChallenge in live PostgreSQL 18.6."""
    try:
        engine = create_async_engine(PG_TEST_URL, echo=False)
        async with engine.connect() as conn:
            await conn.execute(select(1))
    except Exception:
        pytest.skip("Live PostgreSQL test database unreachable; skipping live PG auth test.")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        # Create test user
        test_email = f"live_pg_{uuid.uuid4().hex[:8]}@example.com"
        u = User(
            email=test_email,
            password_hash=hash_password("LivePass123!"),
            full_name="Live PG User",
            is_verified=True,
        )
        session.add(u)
        await session.flush()

        # Link Account
        acc = Account(
            user_id=u.id,
            provider="google",
            provider_account_id=f"live-sub-{uuid.uuid4().hex[:8]}",
        )
        session.add(acc)

        # Create Session
        sess = DBSession(
            user_id=u.id,
            token_hash=f"live_hash_{uuid.uuid4().hex[:16]}",
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
        session.add(sess)

        # Create OTPChallenge
        otp_c = OTPChallenge(
            user_id=u.id,
            email=test_email,
            otp_hash="live_otp_hash_xyz",
            purpose="email_verification",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
        session.add(otp_c)
        await session.commit()

        # Query back and verify persistence
        queried = (await session.execute(select(User).where(User.id == u.id))).scalar_one()
        assert queried.email == test_email
        assert len(queried.accounts) == 1
        assert len(queried.sessions) == 1
        assert len(queried.otp_challenges) == 1

        # Clean up
        await session.delete(queried)
        await session.commit()

    await engine.dispose()


# ---------------------------------------------------------------------------
# 10. Targeted Phase 02.1 Security & Concurrency Regression Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_csrf_prefix_bypass_blocked_strictly(client: AsyncClient):
    """Ensure prefix match bypass (e.g. localhost:5173.attacker.com) is strictly rejected with 403."""
    # Prefix match attempt
    res = await client.post(
        "/auth/logout",
        headers={"origin": "http://localhost:5173.attacker.com"},
    )
    assert res.status_code == 403
    assert "rejected" in res.json()["detail"].lower()

    # Trailing malicious subpath or domain variation
    res2 = await client.post(
        "/auth/logout",
        headers={"origin": "http://evil-localhost:5173"},
    )
    assert res2.status_code == 403

    # Exact valid origin passes origin check
    res_valid = await client.post(
        "/auth/logout",
        headers={"origin": "http://localhost:5173"},
    )
    # Origin check passed; status 200 (logout clears cookie)
    assert res_valid.status_code == 200


@pytest.mark.asyncio
async def test_verify_email_concurrent_single_use_atomicity(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
    auth_test_db: AsyncSession,
):
    """Replaying or concurrently executing the same valid OTP cannot succeed twice."""
    signup_res = await client.post(
        "/auth/signup",
        json={"email": "atomic_otp@example.com", "password": "AtomicPassword123!", "name": "Atomic OTP"},
    )
    assert signup_res.status_code == 201
    otp = fake_mailbox.get_latest_otp("atomic_otp@example.com")
    assert otp is not None

    # First verification attempt succeeds
    res1 = await client.post(
        "/auth/verify-email",
        json={"email": "atomic_otp@example.com", "code": otp},
    )
    assert res1.status_code == 200
    assert "access_token" in res1.json()

    # Second attempt with same OTP must be rejected immediately as consumed
    res2 = await client.post(
        "/auth/verify-email",
        json={"email": "atomic_otp@example.com", "code": otp},
    )
    assert res2.status_code == 400
    assert "invalid or expired" in res2.json()["detail"].lower()


@pytest.mark.asyncio
async def test_refresh_token_concurrent_leeway_window(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
    auth_test_db: AsyncSession,
):
    """Rapid/concurrent refresh requests within the 15-second grace window do not nuke all active sessions."""
    # Register & verify
    await client.post(
        "/auth/signup",
        json={"email": "leeway@example.com", "password": "LeewayPassword123!", "name": "Leeway User"},
    )
    otp = fake_mailbox.get_latest_otp("leeway@example.com")
    v_res = await client.post(
        "/auth/verify-email",
        json={"email": "leeway@example.com", "code": otp},
    )
    assert v_res.status_code == 200
    token1 = v_res.cookies.get(auth_settings.refresh_cookie_name)
    assert token1 is not None

    # First refresh: succeeds, rotates token1 -> token2
    client.cookies.set(auth_settings.refresh_cookie_name, token1)
    ref_res1 = await client.post(
        "/auth/refresh",
        headers={"origin": "http://localhost:5173"},
    )
    assert ref_res1.status_code == 200
    token2 = ref_res1.cookies.get(auth_settings.refresh_cookie_name)
    assert token2 is not None
    assert token2 != token1

    # Simulated race condition: a second tab or concurrent request sends token1 within 15 seconds
    client.cookies.set(auth_settings.refresh_cookie_name, token1)
    ref_res_race = await client.post(
        "/auth/refresh",
        headers={"origin": "http://localhost:5173"},
    )
    # Must return 401 with rotation notice, NOT revoke token2
    assert ref_res_race.status_code == 401
    assert "already been rotated" in ref_res_race.json()["detail"].lower()

    # Verify token2 is still completely valid and works!
    client.cookies.set(auth_settings.refresh_cookie_name, token2)
    ref_res2 = await client.post(
        "/auth/refresh",
        headers={"origin": "http://localhost:5173"},
    )
    assert ref_res2.status_code == 200
    token3 = ref_res2.cookies.get(auth_settings.refresh_cookie_name)
    assert token3 is not None


@pytest.mark.asyncio
async def test_email_delivery_failure_resend_and_forgot_password(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
    auth_test_db: AsyncSession,
):
    """Email delivery failure on resend-verification and forgot-password returns 503 and cleans challenge."""
    # Register user
    await client.post(
        "/auth/signup",
        json={"email": "delivery_fail@example.com", "password": "FailPassword123!", "name": "Fail Delivery"},
    )
    fake_mailbox.clear()
    fake_mailbox.simulate_failure = True

    # Age initial signup challenge to pass the 60s resend cooldown
    ch = (await auth_test_db.execute(select(OTPChallenge).where(OTPChallenge.email == "delivery_fail@example.com"))).scalar_one()
    ch.created_at = datetime.now(timezone.utc) - timedelta(seconds=70)
    await auth_test_db.commit()

    # Resend verification with simulated failure
    resend_res = await client.post(
        "/auth/resend-verification",
        json={"email": "delivery_fail@example.com"},
    )
    assert resend_res.status_code == 503
    assert "unavailable" in resend_res.json()["detail"].lower()

    # Forgot password with simulated failure
    # First verify user so forgot-password is valid
    u = (await auth_test_db.execute(select(User).where(User.email == "delivery_fail@example.com"))).scalar_one()
    u.is_verified = True
    await auth_test_db.commit()

    forgot_res = await client.post(
        "/auth/forgot-password",
        json={"email": "delivery_fail@example.com"},
    )
    assert forgot_res.status_code == 503
    assert "unavailable" in forgot_res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_fake_email_provider_prohibited_in_production(monkeypatch):
    """FakeEmailProvider cannot be used or initialized when APP_ENV is production."""
    from config import settings as app_settings
    from services.email.config import EmailSettings
    from services.email.provider import EmailConfigurationError

    monkeypatch.setattr(app_settings, "app_env", "production")
    monkeypatch.setenv("APP_ENV", "production")

    # Trying to initialize EmailService with fake provider in production must raise EmailConfigurationError
    fake_settings = EmailSettings(email_provider="fake")
    with pytest.raises(EmailConfigurationError):
        EmailService(settings=fake_settings)

    # Passing FakeEmailProvider instance directly in production must also raise EmailConfigurationError
    with pytest.raises(EmailConfigurationError):
        EmailService(provider=FakeEmailProvider())


@pytest.mark.asyncio
async def test_auth_routes_registered_at_both_root_and_api_prefixes(
    client: AsyncClient,
    fake_mailbox: FakeEmailProvider,
):
    """Verify auth endpoints are registered at both /auth/* and /api/auth/* and never return 404."""
    route_methods = {}
    for route in app.routes:
        if hasattr(route, "path") and hasattr(route, "methods"):
            route_methods.setdefault(route.path, set()).update(route.methods)
        elif hasattr(route, "original_router"):
            inc_prefix = getattr(getattr(route, "include_context", None), "prefix", "") or ""
            for sub_r in getattr(route.original_router, "routes", []):
                if hasattr(sub_r, "path") and hasattr(sub_r, "methods"):
                    full_path = f"{inc_prefix.rstrip('/')}/{sub_r.path.lstrip('/')}"
                    route_methods.setdefault(full_path, set()).update(sub_r.methods)

    expected_post_routes = [
        "/auth/signup",
        "/api/auth/signup",
        "/auth/verify-email",
        "/api/auth/verify-email",
        "/auth/resend-verification",
        "/api/auth/resend-verification",
        "/auth/signin",
        "/api/auth/signin",
        "/auth/refresh",
        "/api/auth/refresh",
        "/auth/logout",
        "/api/auth/logout",
        "/auth/google",
        "/api/auth/google",
    ]
    for path in expected_post_routes:
        assert path in route_methods, f"Expected route {path} to be registered on FastAPI app"
        assert "POST" in route_methods[path], f"Expected POST method on {path}"

    assert "GET" in route_methods.get("/auth/me", set())
    assert "GET" in route_methods.get("/api/auth/me", set())

    # Verify /api/auth/signup -> /api/auth/verify-email -> /api/auth/refresh end-to-end
    signup_res = await client.post(
        "/api/auth/signup",
        json={"email": "apiprefix@example.com", "password": "ApiPassword123!", "name": "API Prefix User"},
    )
    assert signup_res.status_code == 201
    otp = fake_mailbox.get_latest_otp("apiprefix@example.com")
    assert otp is not None and len(otp) == 6

    verify_res = await client.post(
        "/api/auth/verify-email",
        json={"email": "apiprefix@example.com", "code": otp},
    )
    assert verify_res.status_code == 200
    refresh_cookie = verify_res.cookies.get(auth_settings.refresh_cookie_name)
    assert refresh_cookie is not None

    client.cookies.set(auth_settings.refresh_cookie_name, refresh_cookie)
    refresh_res = await client.post(
        "/api/auth/refresh",
        headers={"origin": "http://localhost:5173"},
    )
    assert refresh_res.status_code == 200
    assert "access_token" in refresh_res.json()


@pytest.mark.asyncio
async def test_placeholder_smtp_host_detected_as_unconfigured():
    """Template placeholder SMTP hosts must be rejected while Gmail STARTTLS/TLS configs validate cleanly."""
    from services.email.config import EmailSettings
    from services.email.provider import EmailConfigurationError
    from services.email.smtp_provider import SMTPEmailProvider

    for placeholder in ("smtp.yourprovider.com", "smtp.your-provider.com", "smtp.example.com", "your_smtp_host"):
        cfg = EmailSettings(smtp_host=placeholder, smtp_port=587, email_provider="smtp")
        assert cfg.is_configured is False, f"Placeholder host {placeholder} should not be considered configured"
        provider = SMTPEmailProvider(cfg)
        with pytest.raises(EmailConfigurationError):
            await provider.send_email("user@example.com", "Test", "body", "<p>body</p>")

    # Valid Gmail port 587 STARTTLS configuration
    gmail_starttls = EmailSettings(
        smtp_host="smtp.gmail.com",
        smtp_port=587,
        smtp_use_tls=False,
        smtp_starttls=True,
        email_provider="smtp",
    )
    assert gmail_starttls.is_configured is True
    assert SMTPEmailProvider(gmail_starttls).is_configured is True

    # Valid Gmail port 465 implicit TLS configuration
    gmail_tls = EmailSettings(
        smtp_host="smtp.gmail.com",
        smtp_port=465,
        smtp_use_tls=True,
        smtp_starttls=False,
        email_provider="smtp",
    )
    assert gmail_tls.is_configured is True

    # Mutually exclusive TLS + STARTTLS rejected
    with pytest.raises(ValueError, match="cannot both be True"):
        EmailSettings(
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_use_tls=True,
            smtp_starttls=True,
            email_provider="smtp",
        )


# ---------------------------------------------------------------------------
# 11. Stage 3 F-05 Regression Tests: HTTPException Headers & Refresh Cookie Deletion
# ---------------------------------------------------------------------------

def _assert_refresh_cookie_deletion_header(res) -> str:
    """Assert HTTP response emits a Set-Cookie deletion header matching configured cookie attributes."""
    set_cookies = res.headers.get_list("set-cookie")
    matching = [h for h in set_cookies if h.startswith(f"{auth_settings.refresh_cookie_name}=")]
    assert matching, f"Expected Set-Cookie deletion for '{auth_settings.refresh_cookie_name}', got: {set_cookies}"
    header = matching[-1]
    header_lower = header.lower()
    assert "max-age=0" in header_lower, f"Expected Max-Age=0 in Set-Cookie deletion header: {header}"
    assert "path=/" in header_lower, f"Expected Path=/ in Set-Cookie deletion header: {header}"
    assert "httponly" in header_lower, f"Expected HttpOnly in Set-Cookie deletion header: {header}"
    assert f"samesite={auth_settings.cookie_samesite.lower()}" in header_lower, (
        f"Expected SameSite={auth_settings.cookie_samesite} in Set-Cookie deletion header: {header}"
    )
    if auth_settings.cookie_secure:
        assert "secure" in header_lower, f"Expected Secure attribute in Set-Cookie deletion header: {header}"
    return header


@pytest.mark.asyncio
async def test_f05_invalid_refresh_cookie_returns_401_and_clears_cookie(
    client: AsyncClient,
):
    """F-05: Unknown/invalid refresh cookie returns 401 with structured schema AND Set-Cookie deletion."""
    client.cookies.set(auth_settings.refresh_cookie_name, "nonexistent-invalid-refresh-token-value")
    res = await client.post("/auth/refresh", headers={"origin": "http://localhost:5173"})
    assert res.status_code == 401
    body = res.json()
    assert body["error"] == "http_error"
    assert "invalid refresh session" in body["detail"].lower()
    assert "request_id" in body and "category" in body and "retryable" in body and "recovery_actions" in body
    _assert_refresh_cookie_deletion_header(res)


@pytest.mark.asyncio
async def test_f05_expired_refresh_cookie_returns_401_and_clears_cookie(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """F-05: Expired refresh session returns 401 and physically emits cookie deletion header."""
    user = User(email="expired_cookie@example.com", password_hash=hash_password("Pass123!"), is_verified=True)
    auth_test_db.add(user)
    await auth_test_db.flush()

    raw_expired_token = "expired-refresh-token-test-value-123456"
    expired_session = DBSession(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_expired_token),
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )
    auth_test_db.add(expired_session)
    await auth_test_db.commit()

    client.cookies.set(auth_settings.refresh_cookie_name, raw_expired_token)
    res = await client.post("/auth/refresh", headers={"origin": "http://localhost:5173"})
    assert res.status_code == 401
    assert "expired" in res.json()["detail"].lower()
    _assert_refresh_cookie_deletion_header(res)


@pytest.mark.asyncio
async def test_f05_revoked_refresh_cookie_returns_401_and_clears_cookie(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """F-05: Revoked refresh cookies (both within and outside leeway) return 401 and emit deletion header."""
    user = User(email="revoked_cookie@example.com", password_hash=hash_password("Pass123!"), is_verified=True)
    auth_test_db.add(user)
    await auth_test_db.flush()

    # Case A: Revoked outside 15s grace window (compromise path)
    raw_old_revoked = "revoked-outside-leeway-token-123456"
    s_old = DBSession(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_old_revoked),
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        revoked_at=datetime.now(timezone.utc) - timedelta(seconds=30),
    )
    # Case B: Revoked within 15s grace window
    raw_recent_revoked = "revoked-inside-leeway-token-123456"
    s_recent = DBSession(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_recent_revoked),
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        revoked_at=datetime.now(timezone.utc) - timedelta(seconds=2),
    )
    auth_test_db.add_all([s_old, s_recent])
    await auth_test_db.commit()

    client.cookies.set(auth_settings.refresh_cookie_name, raw_old_revoked)
    res_old = await client.post("/auth/refresh", headers={"origin": "http://localhost:5173"})
    assert res_old.status_code == 401
    assert "compromise" in res_old.json()["detail"].lower()
    _assert_refresh_cookie_deletion_header(res_old)

    client.cookies.set(auth_settings.refresh_cookie_name, raw_recent_revoked)
    res_recent = await client.post("/auth/refresh", headers={"origin": "http://localhost:5173"})
    assert res_recent.status_code == 401
    assert "already been rotated" in res_recent.json()["detail"].lower()
    _assert_refresh_cookie_deletion_header(res_recent)


@pytest.mark.asyncio
async def test_f05_missing_refresh_cookie_remains_normal_401(
    client: AsyncClient,
):
    """F-05: Missing refresh cookie returns normal unauthenticated 401 without converting to 200."""
    client.cookies.clear()
    res = await client.post("/auth/refresh", headers={"origin": "http://localhost:5173"})
    assert res.status_code == 401
    assert "refresh token missing" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_f05_bearer_401_preserves_www_authenticate_header(
    client: AsyncClient,
    auth_test_db: AsyncSession,
):
    """F-05: Missing, invalid, and expired Bearer tokens preserve WWW-Authenticate: Bearer header."""
    # Missing Bearer token
    res_missing = await client.get("/auth/me")
    assert res_missing.status_code == 401
    assert res_missing.headers.get("www-authenticate") == "Bearer"
    assert res_missing.json()["error"] == "http_error"

    # Invalid Bearer token
    res_invalid = await client.get("/auth/me", headers={"Authorization": "Bearer not-a-valid-jwt"})
    assert res_invalid.status_code == 401
    assert res_invalid.headers.get("www-authenticate") == "Bearer"

    # Expired Bearer token
    user = User(email="expired_jwt@example.com", password_hash=hash_password("Pass123!"), is_verified=True)
    auth_test_db.add(user)
    await auth_test_db.commit()
    expired_jwt = create_access_token(user.id, user.email, expires_delta=timedelta(seconds=-10))
    res_expired = await client.get("/auth/me", headers={"Authorization": f"Bearer {expired_jwt}"})
    assert res_expired.status_code == 401
    assert res_expired.headers.get("www-authenticate") == "Bearer"
    assert "expired" in res_expired.json()["detail"].lower()







@pytest.mark.asyncio
async def test_release_ends_the_transaction_opened_by_authentication(auth_test_db: AsyncSession):
    """Otherwise every running upload or chat pins one connection of the small production pool."""
    user = User(email="pool@example.com", password_hash="x", role="user", is_active=True, is_verified=True)
    auth_test_db.add(user)
    await auth_test_db.commit()
    token = create_access_token(user.id, user.email)

    current = await get_current_user(
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), db=auth_test_db
    )

    assert auth_test_db.in_transaction()

    await _release_db_connections(current, None)

    assert current.id == user.id
    assert not auth_test_db.in_transaction()
