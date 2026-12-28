"""Focused unit and integration tests for AuditService (Phase 04 WP 4.1).

Covers all 8 required test assertions:
1. Valid event persists with correct fields.
2. Request IP and User-Agent are handled correctly.
3. Absent actor is supported (nullable user_id).
4. Sensitive fields are redacted recursively and case-insensitively.
5. Caller can roll back the transaction and remove the uncommitted audit entry.
6. Flush/persistence failures propagate to the caller without being swallowed.
7. Missing optional request metadata is handled safely.
8. No secrets or raw dataset payloads are included in audit details.
Additional coverage:
9. Action validation and maximum length bounds.
10. user_id parsing and invalid UUID string rejection.
11. Non-sensitive metrics (total_tokens, prompt_tokens) are preserved.
12. Append-only service contract verification (no update/delete methods).
13. Input details dictionary immutability.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from db.base import Base
from db.models.core import AuditLog
from db.models.user import User
from services.audit.audit_service import (
    AuditService,
    audit_service,
    is_sensitive_key,
    sanitize_details,
)


class MockClient:
    """Mock HTTP client connection info for Request testing."""

    def __init__(self, host: str):
        self.host = host


class MockRequest:
    """Mock Starlette/FastAPI request for testing metadata extraction."""

    def __init__(self, host: str = "192.0.2.1", user_agent: str = "Mozilla/5.0 TestBrowser", headers: dict = None):
        self.client = MockClient(host)
        self.headers = headers if headers is not None else {"user-agent": user_agent}


@pytest_asyncio.fixture
async def async_test_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated in-memory async SQLite database session for hermetic testing."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with session_factory() as session:
        yield session

    await engine.dispose()


# ---------------------------------------------------------------------------
# 1. Valid Event Persistence with Correct Fields
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_valid_event_persists_with_correct_fields(async_test_session: AsyncSession):
    """Assertion 1: A valid event persists with all expected fields matching input."""
    user = User(
        email="auditor@datalens.ai",
        full_name="Auditor One",
        role="admin",
        is_verified=True,
    )
    async_test_session.add(user)
    await async_test_session.commit()
    await async_test_session.refresh(user)

    target_id = str(uuid.uuid4())
    audit_entry = await audit_service.record_event(
        async_test_session,
        action="dataset.upload",
        user_id=user.id,
        entity_type="dataset",
        entity_id=target_id,
        details={"filename": "q3_revenue.csv", "row_count": 1420},
        ip_address="198.51.100.5",
        user_agent="DataLens-TestClient/1.0",
    )
    await async_test_session.commit()

    # Query back directly from database
    result = await async_test_session.execute(select(AuditLog).where(AuditLog.id == audit_entry.id))
    fetched = result.scalar_one()

    assert fetched.id == audit_entry.id
    assert fetched.user_id == user.id
    assert fetched.action == "dataset.upload"
    assert fetched.entity_type == "dataset"
    assert fetched.entity_id == target_id
    assert fetched.ip_address == "198.51.100.5"
    assert fetched.user_agent == "DataLens-TestClient/1.0"
    assert fetched.details == {"filename": "q3_revenue.csv", "row_count": 1420}
    assert isinstance(fetched.created_at, datetime)


# ---------------------------------------------------------------------------
# 2. Request IP and User-Agent Extraction
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_request_ip_and_user_agent_handled_correctly(async_test_session: AsyncSession):
    """Assertion 2: Request IP and User-Agent are correctly extracted from Request object."""
    mock_req = MockRequest(
        host="203.0.113.88",
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) DataLens/2.0",
    )

    entry = await audit_service.record_event(
        async_test_session,
        action="auth.signin",
        request=mock_req,
        details={"method": "password"},
    )
    await async_test_session.commit()

    result = await async_test_session.execute(select(AuditLog).where(AuditLog.id == entry.id))
    fetched = result.scalar_one()

    assert fetched.ip_address == "203.0.113.88"
    assert fetched.user_agent == "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DataLens/2.0"


# ---------------------------------------------------------------------------
# 3. Absent Actor Support (Nullable user_id)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_absent_actor_supported(async_test_session: AsyncSession):
    """Assertion 3: An absent actor (user_id=None) persists cleanly without foreign key failure."""
    entry = await audit_service.record_event(
        async_test_session,
        action="auth.failed_attempt",
        user_id=None,
        entity_type="account",
        details={"attempted_email": "unregistered@example.com"},
    )
    await async_test_session.commit()

    result = await async_test_session.execute(select(AuditLog).where(AuditLog.id == entry.id))
    fetched = result.scalar_one()

    assert fetched.user_id is None
    assert fetched.action == "auth.failed_attempt"
    assert fetched.details == {"attempted_email": "unregistered@example.com"}


# ---------------------------------------------------------------------------
# 4. Recursive, Case-Insensitive Sanitization of Sensitive Fields
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_sensitive_fields_redacted_recursively_and_case_insensitively(
    async_test_session: AsyncSession,
):
    """Assertion 4: Sensitive keys across deep structures and varying casing are redacted."""
    raw_details = {
        "PASSWORD": "plain_text_password_123",
        "current_password": "old_password_secret",
        "nested_user": {
            "name": "Alice Analyst",
            "password_hash": "$argon2id$v=19$m=65536,t=2,p=1$xyz...",
            "apiKey": "sk-live-99999-secret",
            "access_token": "eyJhbGciOiJIUzI1Ni...",
            "security_info": {
                "SECRET_KEY": "super_secret_hmac",
                "otp_code": "482019",
            },
            "credentials": "sensitive_credential_blob",
        },
        "tokens_array": [
            {"REFRESH_TOKEN": "opaque_refresh_256bit"},
            {"safe_id": 101, "total_tokens": 450},
        ],
        "headers": {
            "Authorization": "Bearer eyJhbGciOi...",
            "Cookie": "datalens_refresh_token=secret_cookie",
        },
        "safe_summary": {
            "status": "success",
            "dataset_id": "3f25b1ba-5033-4e14-8e1d-5ddf093818b7",
        },
    }

    entry = await audit_service.record_event(
        async_test_session,
        action="admin.user_role_change",
        details=raw_details,
    )
    await async_test_session.commit()

    result = await async_test_session.execute(select(AuditLog).where(AuditLog.id == entry.id))
    fetched = result.scalar_one()
    sanitized = fetched.details

    # Exact and substring casing checks
    assert sanitized["PASSWORD"] == "[REDACTED]"
    assert sanitized["current_password"] == "[REDACTED]"
    assert sanitized["nested_user"]["password_hash"] == "[REDACTED]"
    assert sanitized["nested_user"]["apiKey"] == "[REDACTED]"
    assert sanitized["nested_user"]["access_token"] == "[REDACTED]"
    assert sanitized["nested_user"]["credentials"] == "[REDACTED]"
    assert sanitized["nested_user"]["security_info"]["SECRET_KEY"] == "[REDACTED]"
    assert sanitized["nested_user"]["security_info"]["otp_code"] == "[REDACTED]"
    assert sanitized["tokens_array"][0]["REFRESH_TOKEN"] == "[REDACTED]"
    assert sanitized["headers"]["Authorization"] == "[REDACTED]"
    assert sanitized["headers"]["Cookie"] == "[REDACTED]"

    # Non-sensitive keys must NOT be redacted
    assert sanitized["nested_user"]["name"] == "Alice Analyst"
    assert sanitized["tokens_array"][1]["safe_id"] == 101
    assert sanitized["tokens_array"][1]["total_tokens"] == 450
    assert sanitized["safe_summary"]["status"] == "success"
    assert sanitized["safe_summary"]["dataset_id"] == "3f25b1ba-5033-4e14-8e1d-5ddf093818b7"


# ---------------------------------------------------------------------------
# 5. Mandatory Transaction Contract: Caller Owns Commit and Rollback
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_caller_rollback_removes_uncommitted_audit_entry(async_test_session: AsyncSession):
    """Assertion 5: Rolling back the session purges flushed audit entries (no auto-commit)."""
    entry = await audit_service.record_event(
        async_test_session,
        action="mutation.that_fails",
        details={"status": "tentative"},
    )
    audit_id = entry.id

    # AuditLog has been added and flushed to the session
    assert audit_id is not None

    # Caller aborts/rolls back the transaction
    await async_test_session.rollback()

    # Query back: Record must NOT exist in the database
    result = await async_test_session.execute(select(AuditLog).where(AuditLog.id == audit_id))
    assert result.scalar_one_or_none() is None, "AuditLog was committed independently!"


# ---------------------------------------------------------------------------
# 6. Flush / Persistence Failures Propagate to Caller
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_flush_persistence_failure_propagates_to_caller(
    async_test_session: AsyncSession,
    monkeypatch,
):
    """Assertion 6: Flush exceptions are not swallowed; caller receives the failure."""
    async def _failing_flush():
        raise RuntimeError("Simulated database constraint or connection fault during flush.")

    monkeypatch.setattr(async_test_session, "flush", _failing_flush)

    with pytest.raises(RuntimeError, match="Simulated database constraint"):
        await audit_service.record_event(
            async_test_session,
            action="admin.action_with_fault",
        )


# ---------------------------------------------------------------------------
# 7. Missing Optional Request Metadata Handled Safely
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_missing_optional_request_metadata_handled_safely(async_test_session: AsyncSession):
    """Assertion 7: Calling record_event with minimal arguments succeeds cleanly."""
    entry = await audit_service.record_event(
        async_test_session,
        action="system.heartbeat",
    )
    await async_test_session.commit()

    result = await async_test_session.execute(select(AuditLog).where(AuditLog.id == entry.id))
    fetched = result.scalar_one()

    assert fetched.action == "system.heartbeat"
    assert fetched.user_id is None
    assert fetched.entity_type is None
    assert fetched.entity_id is None
    assert fetched.ip_address is None
    assert fetched.user_agent is None
    assert fetched.details is None


# ---------------------------------------------------------------------------
# 8. No Secrets or Raw Dataset Payloads in Audit Details
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_no_secrets_or_raw_dataset_payloads_in_audit_details(async_test_session: AsyncSession):
    """Assertion 8: Raw binary buffers and dataset content keys are strictly redacted."""
    raw_details = {
        "filename": "confidential_salaries.csv",
        "file_bytes": b"col1,col2\nsecret_data_1,secret_data_2",
        "raw_data": "raw text dump of customer PII",
        "dataframe": {"head": "row1, row2"},
        "dataset_bytes": b"\x89PNG\r\n\x1a\n...",
        "auth_token": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
    }

    entry = await audit_service.record_event(
        async_test_session,
        action="dataset.upload",
        details=raw_details,
    )
    await async_test_session.commit()

    result = await async_test_session.execute(select(AuditLog).where(AuditLog.id == entry.id))
    fetched = result.scalar_one()

    assert fetched.details["filename"] == "confidential_salaries.csv"
    assert fetched.details["file_bytes"] == "[REDACTED]"
    assert fetched.details["raw_data"] == "[REDACTED]"
    assert fetched.details["dataframe"] == "[REDACTED]"
    assert fetched.details["dataset_bytes"] == "[REDACTED]"
    assert fetched.details["auth_token"] == "[REDACTED]"


# ---------------------------------------------------------------------------
# 9. Action Validation and Bounds
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_action_validation_and_bounds(async_test_session: AsyncSession):
    """Assertion 9: Empty actions or actions exceeding 100 characters raise ValueError."""
    with pytest.raises(ValueError, match="non-empty string"):
        await audit_service.record_event(async_test_session, action="")

    with pytest.raises(ValueError, match="non-empty string"):
        await audit_service.record_event(async_test_session, action="   ")

    with pytest.raises(ValueError, match="exceeds maximum allowed length"):
        await audit_service.record_event(async_test_session, action="x" * 101)

    # Valid action is lowercased and stripped
    entry = await audit_service.record_event(async_test_session, action="  ADMIN.USER_UPDATE  ")
    assert entry.action == "admin.user_update"


# ---------------------------------------------------------------------------
# 10. User ID Parsing and Validation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_user_id_parsing_and_validation(async_test_session: AsyncSession):
    """Assertion 10: Accepts UUID or valid UUID string; rejects malformed string."""
    valid_uuid = uuid.uuid4()
    entry1 = await audit_service.record_event(
        async_test_session,
        action="test.uuid_obj",
        user_id=valid_uuid,
    )
    assert entry1.user_id == valid_uuid

    entry2 = await audit_service.record_event(
        async_test_session,
        action="test.uuid_str",
        user_id=str(valid_uuid),
    )
    assert entry2.user_id == valid_uuid

    with pytest.raises(ValueError, match="Invalid user_id UUID string"):
        await audit_service.record_event(
            async_test_session,
            action="test.invalid_uuid",
            user_id="not-a-valid-uuid",
        )


# ---------------------------------------------------------------------------
# 11. LLM Token Metrics Not Over-Redacted
# ---------------------------------------------------------------------------

def test_non_sensitive_llm_tokens_not_redacted():
    """Assertion 11: LLM token metrics (total_tokens, prompt_tokens) are explicitly preserved."""
    details = {
        "model": "gemini-2.5-flash",
        "total_tokens": 1024,
        "prompt_tokens": 256,
        "completion_tokens": 768,
        "token_count": 1024,
        "tokens_used": 1024,
    }
    sanitized = sanitize_details(details)
    assert sanitized["total_tokens"] == 1024
    assert sanitized["prompt_tokens"] == 256
    assert sanitized["completion_tokens"] == 768
    assert sanitized["token_count"] == 1024
    assert sanitized["tokens_used"] == 1024


# ---------------------------------------------------------------------------
# 12. Append-Only Design Verification
# ---------------------------------------------------------------------------

def test_service_has_no_update_or_delete_methods():
    """Assertion 12: AuditService provides zero mutation, update, or deletion methods."""
    prohibited_names = [
        "update",
        "update_event",
        "delete",
        "delete_event",
        "modify",
        "purge",
        "clear",
        "truncate",
    ]
    for name in prohibited_names:
        assert not hasattr(audit_service, name), f"AuditService unexpectedly exposes '{name}' method!"


# ---------------------------------------------------------------------------
# 13. Input Details Immutability
# ---------------------------------------------------------------------------

def test_sanitize_details_does_not_mutate_input():
    """Assertion 13: sanitize_details returns a new structure and never mutates caller's dict."""
    original = {
        "password": "secret_password_value",
        "nested": {"token": "my_token"},
    }
    import copy
    snapshot = copy.deepcopy(original)

    sanitized = sanitize_details(original)

    assert sanitized["password"] == "[REDACTED]"
    assert sanitized["nested"]["token"] == "[REDACTED]"
    assert original == snapshot, "sanitize_details mutated the caller's input dictionary!"


# ---------------------------------------------------------------------------
# 14. Circular Reference Handling in Sanitization
# ---------------------------------------------------------------------------

def test_circular_reference_handled_gracefully():
    """Assertion 14: Circular dictionary references are intercepted without recursion errors."""
    cyclic_dict: dict = {"key": "safe_value"}
    cyclic_dict["self"] = cyclic_dict

    sanitized = sanitize_details(cyclic_dict)
    assert sanitized["key"] == "safe_value"
    assert sanitized["self"] == "[CIRCULAR_REFERENCE]"

    # Cyclic list test
    cyclic_list: list = [1, 2]
    cyclic_list.append(cyclic_list)

    sanitized_list = sanitize_details(cyclic_list)
    assert sanitized_list[0] == 1
    assert sanitized_list[1] == 2
    assert sanitized_list[2] == "[CIRCULAR_REFERENCE]"


# ---------------------------------------------------------------------------
# 15. Embedded Bearer / Basic Token Redaction in Non-Sensitive Keys
# ---------------------------------------------------------------------------

def test_embedded_tokens_redacted_in_non_sensitive_keys():
    """Assertion 15: String values formatted as Bearer or Basic tokens are redacted even with innocuous keys."""
    details = {
        "custom_header": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e30.xyz",
        "legacy_token": "Basic dXNlcjpwYXNzd29yZDEyMw==",
        "normal_text": "This is a normal description.",
        "case_variant": "bearer some_raw_token_value",
    }
    sanitized = sanitize_details(details)
    assert sanitized["custom_header"] == "[REDACTED_TOKEN]"
    assert sanitized["legacy_token"] == "[REDACTED_TOKEN]"
    assert sanitized["case_variant"] == "[REDACTED_TOKEN]"
    assert sanitized["normal_text"] == "This is a normal description."


# ---------------------------------------------------------------------------
# 16. Trusted Proxy IP Extraction and Spoofed Header Rejection
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_untrusted_client_spoofed_forwarded_headers_rejected(
    async_test_session: AsyncSession,
):
    """Assertion 16: Direct untrusted client cannot spoof IP via X-Forwarded-For or X-Real-IP."""
    spoofed_req = MockRequest(
        host="198.51.100.5",
        headers={
            "X-Forwarded-For": "10.0.0.1, 1.1.1.1",
            "X-Real-IP": "172.16.0.1",
            "user-agent": "DataLens Security Test",
        },
    )

    entry = await audit_service.record_event(
        async_test_session,
        action="auth.spoofed_ip_test",
        request=spoofed_req,
    )
    await async_test_session.commit()

    # Must record the direct peer IP, strictly rejecting the spoofed headers
    assert entry.ip_address == "198.51.100.5"


# ---------------------------------------------------------------------------
# 17. Database Schema Column Length Compatibility (PostgreSQL Safe)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_field_length_compatibility_with_database_schema(
    async_test_session: AsyncSession,
):
    """Assertion 17: Fields exceeding column lengths are defensively truncated to schema limits."""
    # Column constraints from models/core.py:
    # entity_type: String(50), entity_id: String(100), ip_address: String(45), user_agent: Text (1024 bound)
    entry = await audit_service.record_event(
        async_test_session,
        action="admin.schema_bound_test",
        entity_type="long_entity_type_" + ("x" * 60),
        entity_id="entity_id_" + ("y" * 120),
        ip_address="2001:0db8:85a3:0000:0000:8a2e:0370:7334:extra_excess_chars",
        user_agent="Browser/" + ("z" * 1500),
    )
    await async_test_session.commit()

    assert len(entry.entity_type) == 50
    assert len(entry.entity_id) == 100
    assert len(entry.ip_address) == 45
    assert len(entry.user_agent) == 1024

