"""CLI First-Admin Bootstrapper for DataLens Analytics.

Usage (from backend/ directory):
    python -m cli.create_admin --email admin@example.com
    python -m cli.create_admin --email admin@example.com --password "StrongPassword123!" --full-name "Platform Admin"
    python -m cli.create_admin --email admin@example.com --dry-run

Safety Guarantees:
- Validates email syntax (RFC-style normalized lowercase) and password bounds (8-128 chars when creating).
- Hashes new passwords using the existing Argon2id parameters (`core.auth.security.hash_password`).
- Promotes existing users without overwriting their existing password hash unless `--password` is explicitly provided.
- Ensures promoted/created administrator is active (`is_active=True`) and verified (`is_verified=True`).
- Writes an immutable `admin.cli_bootstrap` audit event via `audit_service.log_event` in the same database transaction.
- Atomically rolls back the transaction if audit persistence or commit fails.
- Supports `--dry-run` to preview the exact bootstrap operation without committing changes.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import re
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from core.auth.security import hash_password
from db.config import db_settings
from db.models.user import User
from services.audit.audit_service import audit_service

logger = logging.getLogger(__name__)

_EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class BootstrapResult:
    """Structured outcome returned by `bootstrap_admin_user`."""

    user_id: uuid.UUID
    email: str
    full_name: Optional[str]
    mode: str  # "promoted" | "created" | "already_admin"
    previous_role: Optional[str]
    new_role: str
    is_active: bool
    is_verified: bool
    dry_run: bool = False


def validate_email_address(raw_email: str) -> str:
    """Normalize and validate an email address."""
    if not raw_email or not isinstance(raw_email, str):
        raise ValueError("Email address is required.")
    normalized = raw_email.strip().lower()
    if len(normalized) > 255 or not _EMAIL_REGEX.match(normalized):
        raise ValueError(f"Invalid email address format: {raw_email!r}")
    return normalized


def validate_bootstrap_password(password: Optional[str], *, required: bool = False) -> Optional[str]:
    """Validate password length constraints (8-128 characters) when supplied or required."""
    if password is None:
        if required:
            raise ValueError(
                "Password is required when creating a new administrator account (--password)."
            )
        return None
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if len(password) > 128:
        raise ValueError("Password must not exceed 128 characters.")
    return password


async def bootstrap_admin_user(
    session: AsyncSession,
    *,
    email: str,
    password: Optional[str] = None,
    full_name: Optional[str] = None,
    dry_run: bool = False,
) -> BootstrapResult:
    """Create or promote a user to Administrator within the provided database session.

    Executes user mutation and `admin.cli_bootstrap` audit logging in a single transaction.
    If `dry_run=True`, rolls back the transaction before returning.
    """
    normalized_email = validate_email_address(email)
    clean_full_name: Optional[str] = None
    if full_name is not None:
        stripped_name = full_name.strip()
        if not stripped_name:
            raise ValueError("Full name cannot be blank or whitespace-only.")
        if len(stripped_name) > 100:
            raise ValueError("Full name must not exceed 100 characters.")
        clean_full_name = stripped_name

    try:
        stmt = select(User).where(User.email == normalized_email).with_for_update()
        existing_user = (await session.execute(stmt)).scalar_one_or_none()

        now = datetime.now(timezone.utc)

        if existing_user is not None:
            # Validate optional password override if provided
            validated_pw = validate_bootstrap_password(password, required=False)

            previous_role = existing_user.role
            previous_active = existing_user.is_active
            previous_verified = existing_user.is_verified

            was_already_admin = (
                existing_user.role == "admin"
                and existing_user.is_active
                and existing_user.is_verified
                and validated_pw is None
                and (clean_full_name is None or clean_full_name == existing_user.full_name)
            )

            existing_user.role = "admin"
            existing_user.is_active = True
            existing_user.is_verified = True
            existing_user.updated_at = now

            if clean_full_name is not None:
                existing_user.full_name = clean_full_name

            if validated_pw is not None:
                existing_user.password_hash = hash_password(validated_pw)

            mode = "already_admin" if was_already_admin else "promoted"

            await session.flush()

            await audit_service.log_event(
                db=session,
                action="admin.cli_bootstrap",
                user_id=existing_user.id,
                entity_type="user",
                entity_id=str(existing_user.id),
                details={
                    "target_email": existing_user.email,
                    "mode": mode,
                    "previous_role": previous_role,
                    "new_role": "admin",
                    "previous_active": previous_active,
                    "previous_verified": previous_verified,
                    "auth_rotated": validated_pw is not None,
                    "dry_run": dry_run,
                },
                ip_address="127.0.0.1",
            )

            result = BootstrapResult(
                user_id=existing_user.id,
                email=existing_user.email,
                full_name=existing_user.full_name,
                mode=mode,
                previous_role=previous_role,
                new_role=existing_user.role,
                is_active=existing_user.is_active,
                is_verified=existing_user.is_verified,
                dry_run=dry_run,
            )
        else:
            validated_pw = validate_bootstrap_password(password, required=True)
            assert validated_pw is not None

            new_user = User(
                id=uuid.uuid4(),
                email=normalized_email,
                password_hash=hash_password(validated_pw),
                full_name=clean_full_name or "System Administrator",
                role="admin",
                is_active=True,
                is_verified=True,
                created_at=now,
                updated_at=now,
            )
            session.add(new_user)
            await session.flush()

            await audit_service.log_event(
                db=session,
                action="admin.cli_bootstrap",
                user_id=new_user.id,
                entity_type="user",
                entity_id=str(new_user.id),
                details={
                    "target_email": new_user.email,
                    "mode": "created",
                    "previous_role": None,
                    "new_role": "admin",
                    "auth_rotated": True,
                    "dry_run": dry_run,
                },
                ip_address="127.0.0.1",
            )

            result = BootstrapResult(
                user_id=new_user.id,
                email=new_user.email,
                full_name=new_user.full_name,
                mode="created",
                previous_role=None,
                new_role="admin",
                is_active=True,
                is_verified=True,
                dry_run=dry_run,
            )

        if dry_run:
            await session.rollback()
        else:
            await session.commit()

        return result
    except Exception:
        await session.rollback()
        raise


async def run_cli_bootstrap(
    *,
    email: str,
    password: Optional[str] = None,
    full_name: Optional[str] = None,
    dry_run: bool = False,
    database_url: Optional[str] = None,
) -> BootstrapResult:
    """Connect to the configured database and execute the admin bootstrapper."""
    from db.config import DatabaseSettings

    cfg = DatabaseSettings(database_url=database_url) if database_url else db_settings
    target_url = cfg.engine_url or cfg.async_url
    if not target_url:
        raise RuntimeError(
            "DATABASE_URL is not configured. Set DATABASE_URL in backend/.env or pass --database-url."
        )

    is_sqlite = target_url.startswith("sqlite")
    engine_kwargs = {"echo": False, "future": True}
    if not is_sqlite:
        engine_kwargs["poolclass"] = NullPool
    if cfg.connect_args:
        engine_kwargs["connect_args"] = dict(cfg.connect_args)
    engine = create_async_engine(
        target_url,
        **engine_kwargs,
    )
    factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    try:
        async with factory() as session:
            return await bootstrap_admin_user(
                session,
                email=email,
                password=password,
                full_name=full_name,
                dry_run=dry_run,
            )
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="python -m cli.create_admin",
        description="DataLens Analytics — First-Admin CLI Bootstrapper (WP 4.4)",
    )
    parser.add_argument(
        "--email",
        required=True,
        help="Target user email address to promote or create as Administrator.",
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Password (8-128 chars). Required if creating a new user; optional if promoting an existing user.",
    )
    parser.add_argument(
        "--full-name",
        default=None,
        help="Optional full name (1-100 chars) for the administrator account.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and simulate the bootstrap operation, then roll back without persisting changes.",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """Entry point for CLI execution."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        result = asyncio.run(
            run_cli_bootstrap(
                email=args.email,
                password=args.password,
                full_name=args.full_name,
                dry_run=args.dry_run,
            )
        )
    except Exception as exc:
        print(f"[ERROR] Admin bootstrap failed: {exc}", file=sys.stderr)
        return 1

    prefix = "[DRY-RUN] " if result.dry_run else "[SUCCESS] "
    print(
        f"{prefix}Admin bootstrap completed: email={result.email} "
        f"user_id={result.user_id} mode={result.mode} "
        f"previous_role={result.previous_role} new_role={result.new_role} "
        f"active={result.is_active} verified={result.is_verified}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

