"""Phase 08 Mission 03 Step 2A: Job Queue Schema & Dataset Activation Columns.

Implements stakeholder-approved Decisions D-01 through D-05 (and schema
prerequisites for D-08) on ``datasets`` and ``processing_jobs``:

- D-01: Canonical 4-state job status CHECK (pending, processing, completed,
  failed), non-empty ``job_type`` CHECK, and two split partial unique indexes
  for active jobs (mutually exclusive vector jobs ``ingestion`` /
  ``vector_rebuild`` per dataset; per-(dataset_id, job_type) uniqueness for
  non-vector job types).
- D-02: Safe schema evolution on ``datasets`` adding ``indexing_status``,
  nullable ``active_vector_version VARCHAR(64)`` (for full-UUID format
  ``v_{job_id.hex}_e{claim_epoch}``), and ``storage_state`` with non-volatile
  server defaults and CHECK constraints.
- D-03: Preserve nullable ``datasets.user_id``; run fail-closed pre-flight
  validation on existing ``processing_jobs`` rows before tightening
  ``processing_jobs.user_id`` to NOT NULL and replacing the single-column
  dataset FK with composite tenant-matched FK
  ``(user_id, dataset_id) REFERENCES datasets(user_id, id) ON DELETE CASCADE``
  (keeping ``fk_processing_jobs_user_id_users``).
- D-04: Add durable queue/lease/fencing/retry/yield columns and coherence
  CHECK constraints (retaining ``shutdown_yield_count``; omitting any
  ``idle_in_transaction_session_timeout``).
- D-05: Add targeted partial indexes supporting ``available_at ASC,
  created_at ASC, id ASC`` claim ordering, expired lease sweeping, and
  composite FK lookups without redundant indexes.

Revision ID: 0005_job_queue_schema
Revises: 0004_ml_models
Create Date: 2026-11-21
"""

from typing import Dict, Sequence, Union

from alembic import context, op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0005_job_queue_schema"
down_revision: Union[str, None] = "0004_ml_models"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Canonical CHECK constraint expressions (PostgreSQL 16/18 + SQLite compatible)
CK_DATASETS_INDEXING_STATUS_EXPR = (
    "indexing_status IN ('PENDING', 'PROCESSING', 'READY', 'FAILED')"
)
CK_DATASETS_STORAGE_STATE_EXPR = (
    "storage_state IN ('AVAILABLE', 'EPHEMERAL_EXPIRED')"
)
CK_DATASETS_ACTIVE_VECTOR_VERSION_EXPR = (
    "active_vector_version IS NULL OR length(trim(active_vector_version)) > 0"
)

CK_PROCESSING_JOBS_STATUS_EXPR = (
    "status IN ('pending', 'processing', 'completed', 'failed')"
)
CK_PROCESSING_JOBS_JOB_TYPE_EXPR = "length(trim(job_type)) > 0"
CK_PROCESSING_JOBS_COUNTERS_EXPR = (
    "claim_epoch >= 0 AND attempt_count >= 0 "
    "AND max_attempts >= 1 AND shutdown_yield_count >= 0"
)
CK_PROCESSING_JOBS_LEASE_COHERENCE_EXPR = (
    "(status = 'processing' "
    "AND locked_by IS NOT NULL "
    "AND length(trim(locked_by)) > 0 "
    "AND locked_at IS NOT NULL "
    "AND lease_expires_at IS NOT NULL "
    "AND lease_expires_at >= locked_at "
    "AND claim_epoch >= 1 "
    "AND completed_at IS NULL) "
    "OR "
    "(status <> 'processing' "
    "AND locked_by IS NULL "
    "AND locked_at IS NULL "
    "AND lease_expires_at IS NULL)"
)
CK_PROCESSING_JOBS_PENDING_COMPLETED_AT_EXPR = (
    "status <> 'pending' OR completed_at IS NULL"
)

# Canonical partial index predicates (D-01 & D-05)
ACTIVE_VECTOR_WHERE = (
    "status IN ('pending', 'processing') "
    "AND job_type IN ('ingestion', 'vector_rebuild')"
)
ACTIVE_NON_VECTOR_WHERE = (
    "status IN ('pending', 'processing') "
    "AND job_type NOT IN ('ingestion', 'vector_rebuild')"
)
PENDING_CLAIM_WHERE = "status = 'pending'"
PROCESSING_LEASE_WHERE = "status = 'processing' AND lease_expires_at IS NOT NULL"


def _run_fail_closed_preflight_validation() -> None:
    """Validate existing processing_jobs rows before tightening D-03/D-01 constraints.

    Fail closed on ANY violation with aggregate counts only (zero row data/PII,
    zero automatic backfill, deletion, or ownership reassignment).
    """
    if context.is_offline_mode():
        return

    bind = op.get_bind()
    checks: Dict[str, str] = {
        "null_job_user_id": (
            "SELECT COUNT(*) FROM processing_jobs WHERE user_id IS NULL"
        ),
        "orphaned_dataset_ref": (
            "SELECT COUNT(*) FROM processing_jobs pj "
            "LEFT JOIN datasets d ON d.id = pj.dataset_id "
            "WHERE d.id IS NULL"
        ),
        "unowned_parent_dataset": (
            "SELECT COUNT(*) FROM processing_jobs pj "
            "JOIN datasets d ON d.id = pj.dataset_id "
            "WHERE d.user_id IS NULL"
        ),
        "cross_tenant_owner_mismatch": (
            "SELECT COUNT(*) FROM processing_jobs pj "
            "JOIN datasets d ON d.id = pj.dataset_id "
            "WHERE pj.user_id IS NOT NULL "
            "AND d.user_id IS NOT NULL "
            "AND pj.user_id <> d.user_id"
        ),
        "invalid_status": (
            "SELECT COUNT(*) FROM processing_jobs "
            "WHERE status IS NULL "
            "OR status NOT IN ('pending', 'processing', 'completed', 'failed')"
        ),
        "blank_job_type": (
            "SELECT COUNT(*) FROM processing_jobs "
            "WHERE job_type IS NULL OR length(trim(job_type)) = 0"
        ),
        "legacy_processing_without_lease_metadata": (
            "SELECT COUNT(*) FROM processing_jobs WHERE status = 'processing'"
        ),
        "duplicate_active_vector_datasets": (
            "SELECT COUNT(*) FROM ("
            "  SELECT dataset_id FROM processing_jobs "
            "  WHERE status IN ('pending', 'processing') "
            "    AND job_type IN ('ingestion', 'vector_rebuild') "
            "  GROUP BY dataset_id "
            "  HAVING COUNT(*) > 1"
            ") AS dup_vec"
        ),
        "duplicate_active_non_vector_pairs": (
            "SELECT COUNT(*) FROM ("
            "  SELECT dataset_id, job_type FROM processing_jobs "
            "  WHERE status IN ('pending', 'processing') "
            "    AND job_type NOT IN ('ingestion', 'vector_rebuild') "
            "  GROUP BY dataset_id, job_type "
            "  HAVING COUNT(*) > 1"
            ") AS dup_non_vec"
        ),
    }

    violations: Dict[str, int] = {}
    for name, sql in checks.items():
        count = int(bind.execute(sa.text(sql)).scalar_one())
        if count > 0:
            violations[name] = count

    if violations:
        summary = ", ".join(f"{k}={v}" for k, v in sorted(violations.items()))
        raise RuntimeError(
            "Migration 0005_job_queue_schema aborted (fail-closed D-03/D-01 "
            f"pre-flight validation detected existing data violations): {summary}. "
            "No rows were modified, backfilled, or deleted. Remediate the reported "
            "records explicitly before re-running this migration."
        )


def upgrade() -> None:
    bind = op.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "postgresql"

    # 1. Fail-closed D-03 / D-01 pre-flight validation (live connections)
    _run_fail_closed_preflight_validation()

    # 2. D-02: Safe additive evolution on datasets (non-volatile server defaults)
    if dialect_name == "sqlite":
        with op.batch_alter_table("datasets") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "indexing_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default="PENDING",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "active_vector_version",
                    sa.String(length=64),
                    nullable=True,
                )
            )
            batch_op.add_column(
                sa.Column(
                    "storage_state",
                    sa.String(length=32),
                    nullable=False,
                    server_default="AVAILABLE",
                )
            )
            batch_op.create_check_constraint(
                op.f("ck_datasets_indexing_status_valid"),
                CK_DATASETS_INDEXING_STATUS_EXPR,
            )
            batch_op.create_check_constraint(
                op.f("ck_datasets_storage_state_valid"),
                CK_DATASETS_STORAGE_STATE_EXPR,
            )
            batch_op.create_check_constraint(
                op.f("ck_datasets_active_vector_version_non_empty"),
                CK_DATASETS_ACTIVE_VECTOR_VERSION_EXPR,
            )
    else:
        op.add_column(
            "datasets",
            sa.Column(
                "indexing_status",
                sa.String(length=32),
                nullable=False,
                server_default="PENDING",
            ),
        )
        op.add_column(
            "datasets",
            sa.Column(
                "active_vector_version",
                sa.String(length=64),
                nullable=True,
            ),
        )
        op.add_column(
            "datasets",
            sa.Column(
                "storage_state",
                sa.String(length=32),
                nullable=False,
                server_default="AVAILABLE",
            ),
        )
        op.create_check_constraint(
            op.f("ck_datasets_indexing_status_valid"),
            "datasets",
            CK_DATASETS_INDEXING_STATUS_EXPR,
        )
        op.create_check_constraint(
            op.f("ck_datasets_storage_state_valid"),
            "datasets",
            CK_DATASETS_STORAGE_STATE_EXPR,
        )
        op.create_check_constraint(
            op.f("ck_datasets_active_vector_version_non_empty"),
            "datasets",
            CK_DATASETS_ACTIVE_VECTOR_VERSION_EXPR,
        )

    # 3. D-01, D-03, D-04: Extend processing_jobs columns, ownership FK, and CHECKs
    if dialect_name == "sqlite":
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "claim_epoch",
                    sa.BigInteger(),
                    nullable=False,
                    server_default="0",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "attempt_count",
                    sa.Integer(),
                    nullable=False,
                    server_default="0",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "max_attempts",
                    sa.Integer(),
                    nullable=False,
                    server_default="4",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "shutdown_yield_count",
                    sa.Integer(),
                    nullable=False,
                    server_default="0",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "available_at",
                    sa.DateTime(timezone=True),
                    nullable=False,
                    server_default=sa.func.now(),
                )
            )
            batch_op.add_column(
                sa.Column("locked_by", sa.String(length=128), nullable=True)
            )
            batch_op.add_column(
                sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True)
            )
            batch_op.add_column(
                sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
            )
            batch_op.add_column(
                sa.Column(
                    "worker_heartbeat_at", sa.DateTime(timezone=True), nullable=True
                )
            )
            batch_op.add_column(
                sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True)
            )
            batch_op.alter_column(
                "user_id",
                existing_type=sa.Uuid(as_uuid=True),
                nullable=False,
            )
            batch_op.drop_constraint(
                "fk_processing_jobs_dataset_id_datasets", type_="foreignkey"
            )
            batch_op.create_foreign_key(
                "fk_processing_jobs_user_dataset_datasets",
                "datasets",
                ["user_id", "dataset_id"],
                ["user_id", "id"],
                ondelete="CASCADE",
            )
            batch_op.create_check_constraint(
                op.f("ck_processing_jobs_status_valid"),
                CK_PROCESSING_JOBS_STATUS_EXPR,
            )
            batch_op.create_check_constraint(
                op.f("ck_processing_jobs_job_type_non_empty"),
                CK_PROCESSING_JOBS_JOB_TYPE_EXPR,
            )
            batch_op.create_check_constraint(
                op.f("ck_processing_jobs_counters_valid"),
                CK_PROCESSING_JOBS_COUNTERS_EXPR,
            )
            batch_op.create_check_constraint(
                op.f("ck_processing_jobs_lease_coherence"),
                CK_PROCESSING_JOBS_LEASE_COHERENCE_EXPR,
            )
            batch_op.create_check_constraint(
                op.f("ck_processing_jobs_pending_completed_at_null"),
                CK_PROCESSING_JOBS_PENDING_COMPLETED_AT_EXPR,
            )
    else:
        op.add_column(
            "processing_jobs",
            sa.Column(
                "claim_epoch",
                sa.BigInteger(),
                nullable=False,
                server_default="0",
            ),
        )
        op.add_column(
            "processing_jobs",
            sa.Column(
                "attempt_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
        )
        op.add_column(
            "processing_jobs",
            sa.Column(
                "max_attempts",
                sa.Integer(),
                nullable=False,
                server_default="4",
            ),
        )
        op.add_column(
            "processing_jobs",
            sa.Column(
                "shutdown_yield_count",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
        )
        op.add_column(
            "processing_jobs",
            sa.Column(
                "available_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.add_column(
            "processing_jobs",
            sa.Column("locked_by", sa.String(length=128), nullable=True),
        )
        op.add_column(
            "processing_jobs",
            sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.add_column(
            "processing_jobs",
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.add_column(
            "processing_jobs",
            sa.Column(
                "worker_heartbeat_at", sa.DateTime(timezone=True), nullable=True
            ),
        )
        op.add_column(
            "processing_jobs",
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        )

        # Tighten user_id to NOT NULL and replace redundant dataset_id FK with
        # composite tenant-matched FK (preserving fk_processing_jobs_user_id_users).
        op.alter_column(
            "processing_jobs",
            "user_id",
            existing_type=sa.Uuid(as_uuid=True),
            nullable=False,
        )
        op.drop_constraint(
            "fk_processing_jobs_dataset_id_datasets",
            "processing_jobs",
            type_="foreignkey",
        )
        op.create_foreign_key(
            "fk_processing_jobs_user_dataset_datasets",
            "processing_jobs",
            "datasets",
            ["user_id", "dataset_id"],
            ["user_id", "id"],
            ondelete="CASCADE",
        )

        op.create_check_constraint(
            op.f("ck_processing_jobs_status_valid"),
            "processing_jobs",
            CK_PROCESSING_JOBS_STATUS_EXPR,
        )
        op.create_check_constraint(
            op.f("ck_processing_jobs_job_type_non_empty"),
            "processing_jobs",
            CK_PROCESSING_JOBS_JOB_TYPE_EXPR,
        )
        op.create_check_constraint(
            op.f("ck_processing_jobs_counters_valid"),
            "processing_jobs",
            CK_PROCESSING_JOBS_COUNTERS_EXPR,
        )
        op.create_check_constraint(
            op.f("ck_processing_jobs_lease_coherence"),
            "processing_jobs",
            CK_PROCESSING_JOBS_LEASE_COHERENCE_EXPR,
        )
        op.create_check_constraint(
            op.f("ck_processing_jobs_pending_completed_at_null"),
            "processing_jobs",
            CK_PROCESSING_JOBS_PENDING_COMPLETED_AT_EXPR,
        )

    # 4. D-01, D-03, D-05: Partial unique indexes, hot queue indexes, and composite FK index
    op.create_index(
        "uq_processing_jobs_active_vector_per_dataset",
        "processing_jobs",
        ["dataset_id"],
        unique=True,
        postgresql_where=sa.text(ACTIVE_VECTOR_WHERE),
        sqlite_where=sa.text(ACTIVE_VECTOR_WHERE),
    )
    op.create_index(
        "uq_processing_jobs_active_non_vector_per_dataset_type",
        "processing_jobs",
        ["dataset_id", "job_type"],
        unique=True,
        postgresql_where=sa.text(ACTIVE_NON_VECTOR_WHERE),
        sqlite_where=sa.text(ACTIVE_NON_VECTOR_WHERE),
    )
    op.create_index(
        "ix_processing_jobs_pending_claim",
        "processing_jobs",
        ["job_type", "available_at", "created_at", "id"],
        unique=False,
        postgresql_where=sa.text(PENDING_CLAIM_WHERE),
        sqlite_where=sa.text(PENDING_CLAIM_WHERE),
    )
    op.create_index(
        "ix_processing_jobs_processing_lease",
        "processing_jobs",
        ["lease_expires_at", "id"],
        unique=False,
        postgresql_where=sa.text(PROCESSING_LEASE_WHERE),
        sqlite_where=sa.text(PROCESSING_LEASE_WHERE),
    )
    op.create_index(
        "ix_processing_jobs_user_id_dataset_id",
        "processing_jobs",
        ["user_id", "dataset_id"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "postgresql"

    # 1. Drop 0005 indexes on processing_jobs
    op.drop_index("ix_processing_jobs_user_id_dataset_id", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_processing_lease", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_pending_claim", table_name="processing_jobs")
    op.drop_index(
        "uq_processing_jobs_active_non_vector_per_dataset_type",
        table_name="processing_jobs",
    )
    op.drop_index(
        "uq_processing_jobs_active_vector_per_dataset",
        table_name="processing_jobs",
    )

    # 2. Revert processing_jobs CHECKs, composite FK -> dataset_id FK, nullable user_id, and 10 columns
    if dialect_name == "sqlite":
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.drop_constraint(
                op.f("ck_processing_jobs_pending_completed_at_null"), type_="check"
            )
            batch_op.drop_constraint(
                op.f("ck_processing_jobs_lease_coherence"), type_="check"
            )
            batch_op.drop_constraint(
                op.f("ck_processing_jobs_counters_valid"), type_="check"
            )
            batch_op.drop_constraint(
                op.f("ck_processing_jobs_job_type_non_empty"), type_="check"
            )
            batch_op.drop_constraint(
                op.f("ck_processing_jobs_status_valid"), type_="check"
            )
            batch_op.drop_constraint(
                "fk_processing_jobs_user_dataset_datasets", type_="foreignkey"
            )
            batch_op.create_foreign_key(
                "fk_processing_jobs_dataset_id_datasets",
                "datasets",
                ["dataset_id"],
                ["id"],
                ondelete="CASCADE",
            )
            batch_op.alter_column(
                "user_id",
                existing_type=sa.Uuid(as_uuid=True),
                nullable=True,
            )
            batch_op.drop_column("completed_at")
            batch_op.drop_column("worker_heartbeat_at")
            batch_op.drop_column("lease_expires_at")
            batch_op.drop_column("locked_at")
            batch_op.drop_column("locked_by")
            batch_op.drop_column("available_at")
            batch_op.drop_column("shutdown_yield_count")
            batch_op.drop_column("max_attempts")
            batch_op.drop_column("attempt_count")
            batch_op.drop_column("claim_epoch")
    else:
        op.drop_constraint(
            op.f("ck_processing_jobs_pending_completed_at_null"),
            "processing_jobs",
            type_="check",
        )
        op.drop_constraint(
            op.f("ck_processing_jobs_lease_coherence"),
            "processing_jobs",
            type_="check",
        )
        op.drop_constraint(
            op.f("ck_processing_jobs_counters_valid"),
            "processing_jobs",
            type_="check",
        )
        op.drop_constraint(
            op.f("ck_processing_jobs_job_type_non_empty"),
            "processing_jobs",
            type_="check",
        )
        op.drop_constraint(
            op.f("ck_processing_jobs_status_valid"),
            "processing_jobs",
            type_="check",
        )
        op.drop_constraint(
            "fk_processing_jobs_user_dataset_datasets",
            "processing_jobs",
            type_="foreignkey",
        )
        op.create_foreign_key(
            "fk_processing_jobs_dataset_id_datasets",
            "processing_jobs",
            "datasets",
            ["dataset_id"],
            ["id"],
            ondelete="CASCADE",
        )
        op.alter_column(
            "processing_jobs",
            "user_id",
            existing_type=sa.Uuid(as_uuid=True),
            nullable=True,
        )
        op.drop_column("processing_jobs", "completed_at")
        op.drop_column("processing_jobs", "worker_heartbeat_at")
        op.drop_column("processing_jobs", "lease_expires_at")
        op.drop_column("processing_jobs", "locked_at")
        op.drop_column("processing_jobs", "locked_by")
        op.drop_column("processing_jobs", "available_at")
        op.drop_column("processing_jobs", "shutdown_yield_count")
        op.drop_column("processing_jobs", "max_attempts")
        op.drop_column("processing_jobs", "attempt_count")
        op.drop_column("processing_jobs", "claim_epoch")

    # 3. Revert datasets CHECK constraints and activation columns (preserving all existing rows)
    if dialect_name == "sqlite":
        with op.batch_alter_table("datasets") as batch_op:
            batch_op.drop_constraint(
                op.f("ck_datasets_active_vector_version_non_empty"), type_="check"
            )
            batch_op.drop_constraint(
                op.f("ck_datasets_storage_state_valid"), type_="check"
            )
            batch_op.drop_constraint(
                op.f("ck_datasets_indexing_status_valid"), type_="check"
            )
            batch_op.drop_column("storage_state")
            batch_op.drop_column("active_vector_version")
            batch_op.drop_column("indexing_status")
    else:
        op.drop_constraint(
            op.f("ck_datasets_active_vector_version_non_empty"),
            "datasets",
            type_="check",
        )
        op.drop_constraint(
            op.f("ck_datasets_storage_state_valid"),
            "datasets",
            type_="check",
        )
        op.drop_constraint(
            op.f("ck_datasets_indexing_status_valid"),
            "datasets",
            type_="check",
        )
        op.drop_column("datasets", "storage_state")
        op.drop_column("datasets", "active_vector_version")
        op.drop_column("datasets", "indexing_status")
