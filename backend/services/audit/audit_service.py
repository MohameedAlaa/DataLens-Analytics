"""Asynchronous audit logging service for DataLens Analytics.

Transaction Contract:
---------------------
This service participates strictly in the caller's active database transaction:
1. It adds the AuditLog entity to the provided session via `db.add(...)`.
2. It immediately flushes pending changes via `await db.flush()`, ensuring database
   schema constraint validations and foreign key integrity checks are evaluated.
3. It NEVER commits the transaction (`db.commit()`).
4. The caller retains complete and authoritative ownership of transaction lifecycle
   (`commit()` and `rollback()`).
5. Database exceptions (e.g., SQLAlchemyError, DBAPIError) during flush are NOT swallowed;
   they propagate directly to the caller.
6. Future privileged mutations can write their audit log in the exact same transaction
   as the mutation; if either operation fails, both are rolled back atomically.

Security & Sanitization:
------------------------
- Recursively sanitizes structured details using case-insensitive key and pattern matching.
- Strictly redacts passwords, password hashes, OTPs, session tokens, refresh tokens,
  API keys, authorization headers, and raw dataset byte buffers.
- Defensively extracts client IP addresses using verified trusted-proxy conventions.
- Append-only orientation: provides zero audit update or deletion operations.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, FrozenSet, Optional, Set, Tuple, Union

from sqlalchemy.ext.asyncio import AsyncSession

try:
    from db.models.core import AuditLog
except ImportError:
    from backend.db.models.core import AuditLog

try:
    from security import get_client_ip
except ImportError:
    try:
        from backend.security import get_client_ip
    except ImportError:
        get_client_ip = None

logger = logging.getLogger(__name__)

# Non-sensitive keys that must NOT be redacted even if they contain words like 'token'
NON_SENSITIVE_EXACT_KEYS: FrozenSet[str] = frozenset({
    "total_tokens",
    "prompt_tokens",
    "completion_tokens",
    "token_count",
    "tokens_used",
    "dataset_id",
    "user_id",
    "session_id",
    "account_id",
    "filename",
    "row_count",
    "column_count",
})

# Exact keys to redact (case-insensitive)
SENSITIVE_EXACT_KEYS: FrozenSet[str] = frozenset({
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "jwt",
    "bearer",
    "otp",
    "code",
    "passcode",
    "hash",
    "salt",
    "cookie",
    "set-cookie",
    "authorization",
    "proxy-authorization",
    "credential",
    "credentials",
    "apikey",
    "api_key",
    "private_key",
    "secret_key",
    "client_secret",
    "access_token",
    "refresh_token",
    "auth_token",
    "id_token",
    "password_hash",
    "token_hash",
    "otp_hash",
    "raw_data",
    "file_bytes",
    "dataset_bytes",
    "dataframe",
    "df",
    "ssn",
    "credit_card",
    "card_number",
    "cvv",
    "cvc",
})

# Substrings marking a key as sensitive if found within the normalized key name
SENSITIVE_SUBSTRINGS: Tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "private_key",
    "secret_key",
    "access_token",
    "refresh_token",
    "auth_token",
    "token_hash",
    "password_hash",
    "otp_hash",
    "otp_code",
    "authorization",
    "cookie",
    "credential",
    "file_bytes",
    "dataset_bytes",
    "raw_data",
)

REDACTED_MARKER = "[REDACTED]"


def is_sensitive_key(key: str) -> bool:
    """Determine whether a dictionary key refers to sensitive data using case-insensitive matching."""
    if not isinstance(key, str):
        return False
    normalized = key.strip().lower()
    if normalized in NON_SENSITIVE_EXACT_KEYS:
        return False
    if normalized in SENSITIVE_EXACT_KEYS:
        return True
    return any(sub in normalized for sub in SENSITIVE_SUBSTRINGS)


def sanitize_details(
    val: Any,
    max_depth: int = 10,
    current_depth: int = 0,
    seen: Optional[Set[int]] = None,
) -> Any:
    """Recursively sanitize structured dictionary or list payloads.

    - Replaces sensitive keys (case-insensitive) with '[REDACTED]'.
    - Redacts raw binary byte arrays.
    - Redacts strings resembling Bearer / Basic authorization tokens.
    - Converts non-JSON types (UUID, datetime) into serializable formats.
    - Prevents infinite recursion loops and bounds traversal depth.
    - Guarantees the caller's input dictionary is never mutated.
    """
    if seen is None:
        seen = set()

    if current_depth >= max_depth:
        return "[MAX_DEPTH_EXCEEDED]"

    # Redact raw binary byte buffers
    if isinstance(val, (bytes, bytearray)):
        return f"<binary data ({len(val)} bytes) omitted>"

    # Recursively traverse dictionaries
    if isinstance(val, dict):
        obj_id = id(val)
        if obj_id in seen:
            return "[CIRCULAR_REFERENCE]"
        seen.add(obj_id)

        sanitized_dict: Dict[str, Any] = {}
        for k, v in val.items():
            str_key = str(k)
            if is_sensitive_key(str_key):
                sanitized_dict[str_key] = REDACTED_MARKER
            else:
                sanitized_dict[str_key] = sanitize_details(
                    v,
                    max_depth=max_depth,
                    current_depth=current_depth + 1,
                    seen=seen,
                )

        seen.remove(obj_id)
        return sanitized_dict

    # Recursively traverse lists, tuples, and sets
    if isinstance(val, (list, tuple, set)):
        obj_id = id(val)
        if obj_id in seen:
            return "[CIRCULAR_REFERENCE]"
        seen.add(obj_id)

        sanitized_list = [
            sanitize_details(
                item,
                max_depth=max_depth,
                current_depth=current_depth + 1,
                seen=seen,
            )
            for item in val
        ]

        seen.remove(obj_id)
        return sanitized_list

    # Redact raw Bearer / Basic tokens embedded in string values
    if isinstance(val, str):
        trimmed = val.strip()
        lower = trimmed.lower()
        if lower.startswith("bearer ") or lower.startswith("basic "):
            return "[REDACTED_TOKEN]"
        return val

    # Convert non-serializable objects to string representation
    if isinstance(val, (uuid.UUID, datetime)):
        return str(val)

    # Return primitive types as-is
    return val


def extract_request_metadata(
    request: Optional[Any],
    explicit_ip: Optional[str] = None,
    explicit_ua: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Defensively extract client IP and User-Agent from Request or explicit arguments."""
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None

    if explicit_ip and isinstance(explicit_ip, str):
        ip_address = explicit_ip.strip()
    elif request is not None:
        if get_client_ip is not None:
            try:
                ip_address = get_client_ip(request)
            except Exception as exc:
                logger.debug("Failed to extract IP via get_client_ip: %s", exc)
                ip_address = None
        if not ip_address and hasattr(request, "client") and request.client:
            ip_address = getattr(request.client, "host", None)

    if explicit_ua and isinstance(explicit_ua, str):
        user_agent = explicit_ua.strip()
    elif request is not None and hasattr(request, "headers") and request.headers:
        user_agent = request.headers.get("user-agent")

    # Safe normalization and bounds for DB columns
    if ip_address:
        ip_address = ip_address.strip()[:45]
    if user_agent:
        user_agent = user_agent.strip()[:1024]

    return ip_address or None, user_agent or None


class AuditService:
    """Centralized, asynchronous audit logging service for DataLens Analytics.

    Transaction Contract:
    ---------------------
    This service participates strictly in the caller's active database transaction:
    1. It adds the AuditLog entity to the provided session via `db.add(...)`.
    2. It flushes pending changes to the database via `await db.flush()`,
       ensuring any column constraint violations or connection faults raise immediately.
    3. It NEVER commits the transaction (`db.commit()`).
    4. The caller retains complete and authoritative ownership of transaction commit
       and rollback.
    5. If a database error or constraint violation occurs during flush, the exception
       is NOT swallowed; it propagates directly to the caller.
    6. Future privileged mutations can write their audit log in the same transaction
       as the mutation; if audit persistence fails, both the mutation and the audit
       record are rolled back atomically.

    Security & Privacy Guarantees:
    ------------------------------
    - Sanitizes structured metadata recursively and case-insensitively, redacting
      credentials, tokens, hashes, passwords, and raw data bytes.
    - Defensively extracts client IP addresses using established trusted-proxy rules.
    - Enforces append-only design: no mutation or deletion methods are provided.
    """

    async def record_event(
        self,
        db: AsyncSession,
        action: str,
        *,
        user_id: Optional[Union[uuid.UUID, str]] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        request: Optional[Any] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> AuditLog:
        """Record an immutable audit log entry in the caller's active transaction.

        Args:
            db: Active asynchronous database session.
            action: Action identifier (e.g., 'auth.login', 'dataset.upload', 'admin.user_role_change').
                    Must be non-empty and at most 100 characters.
            user_id: Optional actor UUID or UUID string. If None, indicates an anonymous/system action.
            entity_type: Optional domain entity type (e.g., 'user', 'dataset', 'session'). Max 50 chars.
            entity_id: Optional target entity identifier string. Max 100 chars.
            details: Optional structured contextual metadata. Recursively sanitized before persistence.
            request: Optional FastAPI/Starlette Request from which IP and User-Agent are extracted.
            ip_address: Optional explicit IP override. Max 45 chars.
            user_agent: Optional explicit User-Agent override. Max 1024 chars.

        Returns:
            The instantiated, flushed AuditLog ORM instance.

        Raises:
            ValueError: If action is empty/invalid, or user_id string is malformed.
            SQLAlchemyError: Propagated if `db.flush()` fails.
        """
        if not action or not isinstance(action, str) or not action.strip():
            raise ValueError("Action must be a non-empty string.")

        clean_action = action.strip().lower()
        if len(clean_action) > 100:
            raise ValueError(
                f"Action exceeds maximum allowed length of 100 characters (got {len(clean_action)})."
            )

        # Normalize actor user_id
        normalized_user_id: Optional[uuid.UUID] = None
        if user_id is not None:
            if isinstance(user_id, uuid.UUID):
                normalized_user_id = user_id
            elif isinstance(user_id, str):
                trimmed = user_id.strip()
                if trimmed:
                    try:
                        normalized_user_id = uuid.UUID(trimmed)
                    except ValueError as exc:
                        raise ValueError(f"Invalid user_id UUID string '{user_id}': {exc}") from exc
            else:
                raise ValueError(
                    f"user_id must be a UUID or valid UUID string, got {type(user_id).__name__}"
                )

        # Normalize optional entity fields
        clean_entity_type = None
        if entity_type is not None:
            if not isinstance(entity_type, str):
                raise ValueError("entity_type must be a string.")
            clean_entity_type = entity_type.strip().lower()[:50]

        clean_entity_id = None
        if entity_id is not None:
            clean_entity_id = str(entity_id).strip()[:100]

        # Extract and bound request metadata
        extracted_ip, extracted_ua = extract_request_metadata(
            request=request,
            explicit_ip=ip_address,
            explicit_ua=user_agent,
        )

        # Recursively sanitize details
        sanitized_details = sanitize_details(details) if details is not None else None

        audit_entry = AuditLog(
            id=uuid.uuid4(),
            user_id=normalized_user_id,
            action=clean_action,
            entity_type=clean_entity_type,
            entity_id=clean_entity_id,
            ip_address=extracted_ip,
            user_agent=extracted_ua,
            details=sanitized_details,
            created_at=datetime.now(timezone.utc),
        )

        db.add(audit_entry)
        await db.flush()
        return audit_entry

    # Provide alias for convenience
    log_event = record_event


# Global singleton instance
audit_service = AuditService()

