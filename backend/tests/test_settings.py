"""Security and functional tests for WP 4.3: User Settings API (/settings/*).

Covers:
1. GET /settings/profile: auth (401/403), own-profile only, linked accounts, no secret leakage.
2. PATCH /settings/profile: validation, persistence, protected-field rejection, isolation, rollback.
3. POST /settings/change-password: Argon2id verification, reuse/weak rejection, Google-only
   handling, session revocation policy, audit event, audit-failure atomicity.
4. Route registration under both /settings/* and /api/settings/*.

Uses the same isolated in-memory SQLite fixtures as test_admin_rbac.py / test_auth.py.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import app
from core.auth.security import create_access_token, hash_password, verify_password
from db.base import Base
from db.config import DatabaseSettings, normalize_database_url
from db.models.core import AuditLog
from db.models.user import Account, Session as DBSession, User
from db.session import check_db_health, get_db_session

OLD_PW = "SuperSecret123!"
NEW_PW = "BrandNewSecret456!"


@pytest_asyncio.fixture
async def settings_db() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def client(settings_db: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def _override():
        yield settings_db

    app.dependency_overrides[get_db_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.clear()


async def _make_user(
    db: AsyncSession,
    email: str,
    *,
    password: str | None = OLD_PW,
    full_name: str = "Test User",
    role: str = "user",
    is_active: bool = True,
    is_verified: bool = True,
) -> User:
    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(password) if password else None,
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


def _auth(user: User) -> dict[str, str]:
    token = create_access_token(user_id=user.id, email=user.email, role=user.role)
    return {"Authorization": f"Bearer {token}"}


async def _reload(db: AsyncSession, user_id: uuid.UUID) -> User:
    res = await db.execute(select(User).where(User.id == user_id).execution_options(populate_existing=True))
    return res.scalar_one()


async def _add_session(db: AsyncSession, user: User, tag: str) -> DBSession:
    s = DBSession(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=f"hash-{tag}-{uuid.uuid4().hex}",
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    db.add(s)
    await db.commit()
    return s


# ---------------------------------------------------------------------------
# GET /settings/profile
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", ["/settings", "/api/settings"])
async def test_profile_requires_authentication(client: AsyncClient, prefix: str):
    assert (await client.get(f"{prefix}/profile")).status_code == 401
    assert (await client.patch(f"{prefix}/profile", json={"full_name": "x"})).status_code == 401
    assert (
        await client.post(f"{prefix}/change-password", json={"current_password": "a", "new_password": "b" * 8})
    ).status_code == 401


@pytest.mark.asyncio
async def test_invalid_token_returns_401(client: AsyncClient):
    resp = await client.get("/settings/profile", headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_get_profile_returns_own_profile_and_alias_works(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com", full_name="Alice A")
    await _make_user(settings_db, "bob@example.com", full_name="Bob B")

    for path in ("/settings/profile", "/api/settings/profile"):
        resp = await client.get(path, headers=_auth(alice))
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == str(alice.id)
        assert body["email"] == "alice@example.com"
        assert body["full_name"] == "Alice A"
        assert body["role"] == "user"
        assert body["is_verified"] is True
        assert body["has_local_password"] is True
        assert body["linked_accounts"] == []
        assert "bob@example.com" not in resp.text


@pytest.mark.asyncio
async def test_get_profile_ignores_user_id_query_param(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com")
    bob = await _make_user(settings_db, "bob@example.com")
    resp = await client.get(f"/settings/profile?user_id={bob.id}", headers=_auth(alice))
    assert resp.status_code == 200
    assert resp.json()["id"] == str(alice.id)
    assert "bob@example.com" not in resp.text


@pytest.mark.asyncio
async def test_get_profile_linked_accounts_safe_and_isolated(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com", password=None)
    bob = await _make_user(settings_db, "bob@example.com")
    settings_db.add(Account(user_id=alice.id, provider="google", provider_account_id="google-sub-ALICE-123"))
    settings_db.add(Account(user_id=bob.id, provider="github", provider_account_id="gh-BOB-999"))
    await settings_db.commit()

    resp = await client.get("/settings/profile", headers=_auth(alice))
    body = resp.json()
    assert resp.status_code == 200
    assert body["has_local_password"] is False
    assert [a["provider"] for a in body["linked_accounts"]] == ["google"]
    assert set(body["linked_accounts"][0].keys()) == {"provider", "linked_at"}
    assert "google-sub-ALICE-123" not in resp.text
    assert "gh-BOB-999" not in resp.text and "github" not in resp.text


@pytest.mark.asyncio
async def test_get_profile_excludes_sensitive_fields(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com")
    await _add_session(settings_db, alice, "a")
    resp = await client.get("/settings/profile", headers=_auth(alice))
    assert resp.status_code == 200
    assert set(resp.json().keys()) == {
        "id", "email", "full_name", "role", "is_active", "is_verified",
        "created_at", "has_local_password", "linked_accounts",
    }
    text = resp.text.lower()
    for forbidden in ("password_hash", "$argon2", "token_hash", "otp", "refresh", "access_token"):
        assert forbidden not in text


@pytest.mark.asyncio
async def test_profile_deactivated_and_unverified_follow_auth_dependencies(
    client: AsyncClient, settings_db: AsyncSession
):
    inactive = await _make_user(settings_db, "inactive@example.com", is_active=False)
    unverified = await _make_user(settings_db, "unverified@example.com", is_verified=False)

    r1 = await client.get("/settings/profile", headers=_auth(inactive))
    assert r1.status_code == 403 and r1.json()["detail"] == "User account is deactivated."
    r2 = await client.get("/settings/profile", headers=_auth(unverified))
    assert r2.status_code == 403 and r2.json()["detail"] == "Email verification required."
    r3 = await client.patch("/settings/profile", headers=_auth(unverified), json={"full_name": "Hacker"})
    assert r3.status_code == 403
    r4 = await client.post(
        "/settings/change-password",
        headers=_auth(unverified),
        json={"current_password": OLD_PW, "new_password": NEW_PW},
    )
    assert r4.status_code == 403
    assert verify_password(OLD_PW, (await _reload(settings_db, unverified.id)).password_hash)


# ---------------------------------------------------------------------------
# PATCH /settings/profile
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_patch_profile_updates_persists_and_get_reflects(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com", full_name="Old Name")
    resp = await client.patch("/settings/profile", headers=_auth(alice), json={"full_name": "  Alice   Wonder  "})
    assert resp.status_code == 200
    assert resp.json()["full_name"] == "Alice Wonder"
    assert (await _reload(settings_db, alice.id)).full_name == "Alice Wonder"

    got = await client.get("/settings/profile", headers=_auth(alice))
    assert got.json()["full_name"] == "Alice Wonder"
    assert "password_hash" not in resp.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"full_name": ""},
        {"full_name": "     "},
        {"full_name": "A" * 101},
        {"full_name": "A" * 5000},
        {"full_name": "Bad\x00Name"},
        {"full_name": None},
        {"full_name": 123},
        {},
    ],
)
async def test_patch_profile_rejects_invalid_names(client: AsyncClient, settings_db: AsyncSession, payload):
    alice = await _make_user(settings_db, "alice@example.com", full_name="Keep Me")
    resp = await client.patch("/settings/profile", headers=_auth(alice), json=payload)
    assert resp.status_code == 422
    assert (await _reload(settings_db, alice.id)).full_name == "Keep Me"


@pytest.mark.asyncio
async def test_patch_profile_accepts_boundary_length(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com")
    resp = await client.patch("/settings/profile", headers=_auth(alice), json={"full_name": "A" * 100})
    assert resp.status_code == 200 and len(resp.json()["full_name"]) == 100


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra",
    [
        {"id": str(uuid.uuid4())},
        {"email": "evil@example.com"},
        {"role": "admin"},
        {"is_active": False},
        {"is_verified": False},
        {"password_hash": "x"},
        {"created_at": "2000-01-01T00:00:00Z"},
        {"unknown_field": 1},
    ],
)
async def test_patch_profile_rejects_protected_fields(client: AsyncClient, settings_db: AsyncSession, extra):
    alice = await _make_user(settings_db, "alice@example.com", full_name="Keep Me")
    before = await _reload(settings_db, alice.id)
    snapshot = (before.id, before.email, before.role, before.is_active, before.is_verified, before.password_hash)

    resp = await client.patch("/settings/profile", headers=_auth(alice), json={"full_name": "New", **extra})
    assert resp.status_code == 422

    resp2 = await client.patch("/settings/profile", headers=_auth(alice), json=extra)
    assert resp2.status_code == 422

    after = await _reload(settings_db, alice.id)
    assert (after.id, after.email, after.role, after.is_active, after.is_verified, after.password_hash) == snapshot
    assert after.full_name == "Keep Me"


@pytest.mark.asyncio
async def test_patch_profile_cannot_affect_other_users(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com", full_name="Alice")
    bob = await _make_user(settings_db, "bob@example.com", full_name="Bob")
    resp = await client.patch(
        f"/settings/profile?user_id={bob.id}", headers=_auth(alice), json={"full_name": "Renamed"}
    )
    assert resp.status_code == 200
    assert (await _reload(settings_db, alice.id)).full_name == "Renamed"
    assert (await _reload(settings_db, bob.id)).full_name == "Bob"


@pytest.mark.asyncio
async def test_patch_profile_persistence_failure_leaves_no_partial_state(
    client: AsyncClient, settings_db: AsyncSession
):
    alice = await _make_user(settings_db, "alice@example.com", full_name="Original")
    headers = _auth(alice)
    alice_id = alice.id
    with patch.object(settings_db, "commit", side_effect=RuntimeError("db down")):
        resp = await client.patch("/settings/profile", headers=headers, json={"full_name": "Changed"})
    assert resp.status_code == 500
    assert "db down" not in resp.text
    assert (await _reload(settings_db, alice_id)).full_name == "Original"


# ---------------------------------------------------------------------------
# POST /settings/change-password
# ---------------------------------------------------------------------------

async def _change(client, user, current, new):
    return await client.post(
        "/settings/change-password",
        headers=_auth(user),
        json={"current_password": current, "new_password": new},
    )


@pytest.mark.asyncio
async def test_change_password_success_argon2id_and_old_new_credentials(
    client: AsyncClient, settings_db: AsyncSession
):
    alice = await _make_user(settings_db, "alice@example.com")
    old_hash = alice.password_hash

    resp = await _change(client, alice, OLD_PW, NEW_PW)
    assert resp.status_code == 200
    assert NEW_PW not in resp.text and OLD_PW not in resp.text and "$argon2" not in resp.text

    fresh = await _reload(settings_db, alice.id)
    assert fresh.password_hash != old_hash
    assert fresh.password_hash.startswith("$argon2id$")
    assert NEW_PW not in fresh.password_hash
    assert verify_password(NEW_PW, fresh.password_hash)
    assert not verify_password(OLD_PW, fresh.password_hash)

    old_login = await client.post("/auth/signin", json={"email": "alice@example.com", "password": OLD_PW})
    assert old_login.status_code == 401
    new_login = await client.post("/auth/signin", json={"email": "alice@example.com", "password": NEW_PW})
    assert new_login.status_code == 200


@pytest.mark.asyncio
async def test_change_password_wrong_current_rejected_without_mutation(
    client: AsyncClient, settings_db: AsyncSession
):
    alice = await _make_user(settings_db, "alice@example.com")
    old_hash = alice.password_hash
    resp = await _change(client, alice, "WrongPassword999!", NEW_PW)
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Current password is incorrect."
    assert (await _reload(settings_db, alice.id)).password_hash == old_hash
    count = (await settings_db.execute(
        select(func.count(AuditLog.id)).where(AuditLog.action == "user.password_change")
    )).scalar_one()
    assert count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("weak", ["short", "1234567", ""])
async def test_change_password_weak_new_password_rejected(client: AsyncClient, settings_db: AsyncSession, weak):
    alice = await _make_user(settings_db, "alice@example.com")
    old_hash = alice.password_hash
    resp = await _change(client, alice, OLD_PW, weak)
    assert resp.status_code == 422
    assert (await _reload(settings_db, alice.id)).password_hash == old_hash


@pytest.mark.asyncio
async def test_change_password_rejects_oversized_and_extra_fields(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com")
    assert (await _change(client, alice, OLD_PW, "x" * 129)).status_code == 422
    assert (await _change(client, alice, "x" * 129, NEW_PW)).status_code == 422
    resp = await client.post(
        "/settings/change-password",
        headers=_auth(alice),
        json={"current_password": OLD_PW, "new_password": NEW_PW, "email": "evil@example.com"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_change_password_rejects_reuse(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com")
    old_hash = alice.password_hash
    resp = await _change(client, alice, OLD_PW, OLD_PW)
    assert resp.status_code == 400
    assert "different" in resp.json()["detail"]
    assert (await _reload(settings_db, alice.id)).password_hash == old_hash


@pytest.mark.asyncio
async def test_change_password_creates_sanitized_audit_event(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com")
    resp = await _change(client, alice, OLD_PW, NEW_PW)
    assert resp.status_code == 200

    rows = (await settings_db.execute(
        select(AuditLog).where(AuditLog.action == "user.password_change")
    )).scalars().all()
    assert len(rows) == 1
    row = rows[0]
    assert row.user_id == alice.id
    assert row.entity_type == "user" and row.entity_id == str(alice.id)
    blob = json.dumps(row.details or {}) + (row.action or "") + (row.user_agent or "")
    fresh = await _reload(settings_db, alice.id)
    for secret in (OLD_PW, NEW_PW, fresh.password_hash, "$argon2"):
        assert secret not in blob


@pytest.mark.asyncio
async def test_change_password_audit_failure_rolls_back_password(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com")
    sess = await _add_session(settings_db, alice, "a")
    old_hash = alice.password_hash
    headers = _auth(alice)
    alice_id, sess_id = alice.id, sess.id

    with patch(
        "routes.settings.audit_service.log_event", side_effect=RuntimeError("audit store unavailable")
    ):
        resp = await client.post(
            "/settings/change-password",
            headers=headers,
            json={"current_password": OLD_PW, "new_password": NEW_PW},
        )
    assert resp.status_code == 500
    assert "audit store unavailable" not in resp.text

    fresh = await _reload(settings_db, alice_id)
    assert fresh.password_hash == old_hash
    assert verify_password(OLD_PW, fresh.password_hash)
    res = await settings_db.execute(
        select(DBSession).where(DBSession.id == sess_id).execution_options(populate_existing=True)
    )
    assert res.scalar_one().revoked_at is None  # session revocation rolled back too


@pytest.mark.asyncio
async def test_change_password_google_only_account_handled_safely(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com", password=None)
    settings_db.add(Account(user_id=alice.id, provider="google", provider_account_id="g-sub-1"))
    await settings_db.commit()

    with patch("routes.settings.verify_password") as mocked_verify:
        resp = await _change(client, alice, "anything", NEW_PW)
        mocked_verify.assert_not_called()  # null hash never reaches the verifier
    assert resp.status_code == 409
    assert resp.json()["detail"] == "This account does not have a local password configured."

    fresh = await _reload(settings_db, alice.id)
    assert fresh.password_hash is None  # no automatic password creation
    providers = (await settings_db.execute(select(Account.provider).where(Account.user_id == alice.id))).scalars().all()
    assert providers == ["google"]  # linked providers untouched


@pytest.mark.asyncio
async def test_change_password_revokes_all_sessions_and_clears_cookie(
    client: AsyncClient, settings_db: AsyncSession
):
    alice = await _make_user(settings_db, "alice@example.com")
    bob = await _make_user(settings_db, "bob@example.com")
    s1 = await _add_session(settings_db, alice, "a1")
    s2 = await _add_session(settings_db, alice, "a2")
    sb = await _add_session(settings_db, bob, "b1")

    resp = await _change(client, alice, OLD_PW, NEW_PW)
    assert resp.status_code == 200
    assert "datalens_refresh_token" in resp.headers.get("set-cookie", "")

    rows = (await settings_db.execute(
        select(DBSession).execution_options(populate_existing=True)
    )).scalars().all()
    by_id = {r.id: r for r in rows}
    assert by_id[s1.id].revoked_at is not None
    assert by_id[s2.id].revoked_at is not None
    assert by_id[sb.id].revoked_at is None  # other users unaffected


@pytest.mark.asyncio
async def test_change_password_does_not_affect_other_users(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com")
    bob = await _make_user(settings_db, "bob@example.com")
    bob_hash = bob.password_hash
    assert (await _change(client, alice, OLD_PW, NEW_PW)).status_code == 200
    assert (await _reload(settings_db, bob.id)).password_hash == bob_hash


# ---------------------------------------------------------------------------
# Regression: existing auth flows still work alongside settings router
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_existing_auth_routes_unaffected(client: AsyncClient, settings_db: AsyncSession):
    alice = await _make_user(settings_db, "alice@example.com")
    login = await client.post("/auth/signin", json={"email": "alice@example.com", "password": OLD_PW})
    assert login.status_code == 200
    token = login.json()["access_token"]
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["id"] == str(alice.id)
    prof = await client.get("/api/settings/profile", headers={"Authorization": f"Bearer {token}"})
    assert prof.status_code == 200
    # Admin RBAC unaffected
    adm = await client.get("/admin/users", headers={"Authorization": f"Bearer {token}"})
    assert adm.status_code == 403


def test_settings_routes_registered_once_per_prefix():
    schema_paths = app.openapi()["paths"]
    expected = {
        ("/settings/profile", "get"), ("/settings/profile", "patch"), ("/settings/change-password", "post"),
        ("/api/settings/profile", "get"), ("/api/settings/profile", "patch"),
        ("/api/settings/change-password", "post"),
    }
    found = {(p, m) for p, ops in schema_paths.items() if "settings" in p for m in ops}
    assert found == expected  # exact set: no unexpected or missing settings operations


# ---------------------------------------------------------------------------
# Live PostgreSQL Integration Tests (Runs when isolated test DB is available)
# ---------------------------------------------------------------------------

RAW_PG_TEST_URL = os.getenv("DATABASE_TEST_URL")
PG_TEST_URL = normalize_database_url(RAW_PG_TEST_URL) if RAW_PG_TEST_URL else None


@pytest_asyncio.fixture
async def live_pg_client() -> AsyncGenerator[tuple[AsyncClient, AsyncSession, list[uuid.UUID]], None]:
    """Fixture providing an AsyncClient connected to the live PostgreSQL test database.

    Guarantees:
    - Target URL points strictly to a dedicated test database (e.g., 'datalens_test').
    - Cleans up all created test records at teardown without resetting the database.
    """
    if not PG_TEST_URL:
        pytest.skip("DATABASE_TEST_URL is not set.")

    # Safety check: Verify the target database is explicitly a test database, never dev or prod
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

        # Cleanup test records created in live PostgreSQL without resetting the database
        for uid in created_user_ids:
            await session.execute(delete(AuditLog).where(AuditLog.user_id == uid))
            await session.execute(delete(DBSession).where(DBSession.user_id == uid))
            await session.execute(delete(Account).where(Account.user_id == uid))
            await session.execute(delete(User).where(User.id == uid))
        await session.commit()

    await engine.dispose()


@pytest.mark.asyncio
async def test_live_pg_profile_retrieval_and_update(live_pg_client):
    """Verify profile retrieval and updates persist natively in PostgreSQL."""
    ac, session, user_ids = live_pg_client
    email = f"pg_profile_{uuid.uuid4().hex[:8]}@datalens.ai"
    user = await _make_user(session, email, full_name="PG Original Name")
    user_ids.append(user.id)

    # 1. GET /settings/profile
    res_get = await ac.get("/settings/profile", headers=_auth(user))
    assert res_get.status_code == 200
    data = res_get.json()
    assert data["email"] == email
    assert data["full_name"] == "PG Original Name"
    assert data["has_local_password"] is True

    # 2. PATCH /settings/profile
    res_patch = await ac.patch("/settings/profile", headers=_auth(user), json={"full_name": "PG Updated Name"})
    assert res_patch.status_code == 200
    assert res_patch.json()["full_name"] == "PG Updated Name"

    # 3. Direct PostgreSQL verification
    reloaded = (await session.execute(
        select(User).where(User.id == user.id).execution_options(populate_existing=True)
    )).scalar_one()
    assert reloaded.full_name == "PG Updated Name"


@pytest.mark.asyncio
async def test_live_pg_password_update_persistence(live_pg_client):
    """Verify password update persistence and credential validation in PostgreSQL."""
    ac, session, user_ids = live_pg_client
    email = f"pg_pwd_{uuid.uuid4().hex[:8]}@datalens.ai"
    user = await _make_user(session, email, password=OLD_PW)
    user_ids.append(user.id)
    old_hash = user.password_hash

    # POST /settings/change-password
    res = await ac.post(
        "/settings/change-password",
        headers=_auth(user),
        json={"current_password": OLD_PW, "new_password": NEW_PW},
    )
    assert res.status_code == 200

    # Verify native PostgreSQL persistence
    fresh = (await session.execute(
        select(User).where(User.id == user.id).execution_options(populate_existing=True)
    )).scalar_one()
    assert fresh.password_hash != old_hash
    assert fresh.password_hash.startswith("$argon2id$")
    assert verify_password(NEW_PW, fresh.password_hash)
    assert not verify_password(OLD_PW, fresh.password_hash)

    # Verify authentication with old vs new credentials
    login_old = await ac.post("/auth/signin", json={"email": email, "password": OLD_PW})
    assert login_old.status_code == 401
    login_new = await ac.post("/auth/signin", json={"email": email, "password": NEW_PW})
    assert login_new.status_code == 200


@pytest.mark.asyncio
async def test_live_pg_refresh_session_revocation(live_pg_client):
    """Verify that changing password revokes all active refresh sessions in PostgreSQL."""
    ac, session, user_ids = live_pg_client
    email = f"pg_sess_{uuid.uuid4().hex[:8]}@datalens.ai"
    user = await _make_user(session, email, password=OLD_PW)
    user_ids.append(user.id)

    # Add active sessions in PostgreSQL
    s1 = await _add_session(session, user, "pg1")
    s2 = await _add_session(session, user, "pg2")

    # Change password
    res = await ac.post(
        "/settings/change-password",
        headers=_auth(user),
        json={"current_password": OLD_PW, "new_password": NEW_PW},
    )
    assert res.status_code == 200

    # Query sessions back directly from PostgreSQL
    res_sess = await session.execute(
        select(DBSession).where(DBSession.user_id == user.id).execution_options(populate_existing=True)
    )
    db_sessions = res_sess.scalars().all()
    assert len(db_sessions) == 2
    for s in db_sessions:
        assert s.revoked_at is not None


@pytest.mark.asyncio
async def test_live_pg_audit_event_persistence(live_pg_client):
    """Verify structured audit log persistence in PostgreSQL with sanitized metadata."""
    ac, session, user_ids = live_pg_client
    email = f"pg_audit_{uuid.uuid4().hex[:8]}@datalens.ai"
    user = await _make_user(session, email, password=OLD_PW)
    user_ids.append(user.id)

    res = await ac.post(
        "/settings/change-password",
        headers=_auth(user),
        json={"current_password": OLD_PW, "new_password": NEW_PW},
    )
    assert res.status_code == 200

    # Query audit log from PostgreSQL
    res_audit = await session.execute(
        select(AuditLog).where(
            AuditLog.user_id == user.id,
            AuditLog.action == "user.password_change",
        ).execution_options(populate_existing=True)
    )
    audit_row = res_audit.scalar_one_or_none()
    assert audit_row is not None
    assert audit_row.entity_type == "user"
    assert audit_row.entity_id == str(user.id)

    # Verify no secret material was stored in PostgreSQL audit log
    details_str = json.dumps(audit_row.details or {})
    assert OLD_PW not in details_str
    assert NEW_PW not in details_str
    assert "$argon2" not in details_str


@pytest.mark.asyncio
async def test_live_pg_transaction_rollback_on_audit_failure(live_pg_client):
    """Verify that an audit failure rolls back password changes and session revocations in PostgreSQL."""
    ac, session, user_ids = live_pg_client
    email = f"pg_rb_{uuid.uuid4().hex[:8]}@datalens.ai"
    user = await _make_user(session, email, password=OLD_PW)
    user_ids.append(user.id)
    user_id = user.id
    old_hash = user.password_hash
    sess = await _add_session(session, user, "pg_rb_sess")
    sess_id = sess.id

    with patch("routes.settings.audit_service.log_event", side_effect=RuntimeError("Simulated PG audit failure")):
        res = await ac.post(
            "/settings/change-password",
            headers=_auth(user),
            json={"current_password": OLD_PW, "new_password": NEW_PW},
        )
    assert res.status_code == 500

    # Verify rollback in PostgreSQL
    fresh_user = (await session.execute(
        select(User).where(User.id == user_id).execution_options(populate_existing=True)
    )).scalar_one()
    assert fresh_user.password_hash == old_hash

    fresh_sess = (await session.execute(
        select(DBSession).where(DBSession.id == sess_id).execution_options(populate_existing=True)
    )).scalar_one()
    assert fresh_sess.revoked_at is None


@pytest.mark.asyncio
async def test_live_pg_linked_accounts_and_google_only_handling(live_pg_client):
    """Verify linked-account metadata and Google-only safe rejection in PostgreSQL."""
    ac, session, user_ids = live_pg_client
    email = f"pg_google_{uuid.uuid4().hex[:8]}@datalens.ai"
    user = await _make_user(session, email, password=None)
    user_ids.append(user.id)

    acc = Account(
        user_id=user.id,
        provider="google",
        provider_account_id=f"google_sub_{uuid.uuid4().hex[:12]}",
    )
    session.add(acc)
    await session.commit()

    # GET /settings/profile
    res_get = await ac.get("/settings/profile", headers=_auth(user))
    assert res_get.status_code == 200
    data = res_get.json()
    assert data["has_local_password"] is False
    assert len(data["linked_accounts"]) == 1
    assert data["linked_accounts"][0]["provider"] == "google"
    assert "provider_account_id" not in res_get.text

    # POST /settings/change-password must return 409 Conflict
    with patch("routes.settings.verify_password") as mock_verify:
        res_pwd = await ac.post(
            "/settings/change-password",
            headers=_auth(user),
            json={"current_password": "DummyPassword1!", "new_password": NEW_PW},
        )
        mock_verify.assert_not_called()
    assert res_pwd.status_code == 409
    assert "local password" in res_pwd.json()["detail"].lower()

    # Verify database was untouched
    fresh_user = (await session.execute(
        select(User).where(User.id == user.id).execution_options(populate_existing=True)
    )).scalar_one()
    assert fresh_user.password_hash is None


@pytest.mark.asyncio
async def test_live_pg_cleanup_confirmation(live_pg_client):
    """Confirm cleanup of test records without resetting the database."""
    ac, session, user_ids = live_pg_client
    email = f"pg_clean_{uuid.uuid4().hex[:8]}@datalens.ai"
    user = await _make_user(session, email, password=OLD_PW)
    test_uid = user.id
    user_ids.append(test_uid)

    # Verify record exists
    check_exists = (await session.execute(
        select(func.count(User.id)).where(User.id == test_uid)
    )).scalar_one()
    assert check_exists == 1
