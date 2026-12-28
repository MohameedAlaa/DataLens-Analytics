"""Add ml_models and dataset_storage_tombstones for Phase 08 Mission 02 Step 2

Revision ID: 0004_ml_models
Revises: 0003_reports_and_items
Create Date: 2026-11-06

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

try:
    from db.models.ml_model import (
        SQLITE_CREATE_TOMBSTONE_TRIGGER_SQL,
        SQLITE_DROP_TOMBSTONE_TRIGGER_SQL,
    )
except ImportError:
    from backend.db.models.ml_model import (
        SQLITE_CREATE_TOMBSTONE_TRIGGER_SQL,
        SQLITE_DROP_TOMBSTONE_TRIGGER_SQL,
    )

# revision identifiers, used by Alembic.
revision: str = "0004_ml_models"
down_revision: Union[str, None] = "0003_reports_and_items"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# JSON column with PostgreSQL JSONB variant and SQLite JSON fallback
json_col_type = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")

PG_CREATE_TOMBSTONE_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION fn_record_dataset_storage_tombstone()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_expected_dataset_path   VARCHAR(1024);
    v_expected_model_path     VARCHAR(1024);
    v_initial_models_cleared  BOOLEAN;
    v_existing_user_id        UUID;
    v_existing_dataset_path   VARCHAR(1024);
    v_existing_model_path     VARCHAR(1024);
    v_existing_models_cleared BOOLEAN;
BEGIN
    IF OLD.user_id IS NOT NULL THEN
        v_expected_dataset_path  := OLD.user_id::text || '/' || OLD.id::text;
        v_expected_model_path    := OLD.user_id::text || '/' || OLD.id::text;
        v_initial_models_cleared := FALSE;
    ELSE
        -- Legacy Phase 01 unowned dataset: root-level Parquet/meta, no model storage dir
        v_expected_dataset_path  := OLD.id::text;
        v_expected_model_path    := NULL;
        v_initial_models_cleared := TRUE;
    END IF;

    SELECT user_id, dataset_storage_path, model_storage_path, models_cleared
      INTO v_existing_user_id, v_existing_dataset_path, v_existing_model_path, v_existing_models_cleared
      FROM dataset_storage_tombstones
     WHERE dataset_id = OLD.id
       FOR UPDATE;

    IF FOUND THEN
        -- Fail closed if existing tombstone conflicts with the deleted dataset's ownership or paths
        IF (v_existing_user_id IS DISTINCT FROM OLD.user_id)
           OR (v_existing_dataset_path <> v_expected_dataset_path)
           OR (v_existing_model_path IS DISTINCT FROM v_expected_model_path)
           OR (OLD.user_id IS NULL AND v_existing_models_cleared IS DISTINCT FROM TRUE)
        THEN
            RAISE EXCEPTION
                'Dataset storage tombstone conflict for dataset_id=%: existing tombstone ownership or storage namespace does not match deleted dataset.',
                OLD.id
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;

        -- Matching pre-existing tombstone: preserve completed flags, retry_count, and last_error
        UPDATE dataset_storage_tombstones
           SET models_cleared = (dataset_storage_tombstones.models_cleared OR v_initial_models_cleared),
               updated_at     = now()
         WHERE dataset_id = OLD.id;
    ELSE
        INSERT INTO dataset_storage_tombstones (
            dataset_id,
            user_id,
            dataset_storage_path,
            model_storage_path,
            models_cleared,
            dataset_files_cleared,
            vectors_cleared,
            cache_cleared,
            retry_count,
            last_error,
            created_at,
            updated_at
        )
        VALUES (
            OLD.id,
            OLD.user_id,
            v_expected_dataset_path,
            v_expected_model_path,
            v_initial_models_cleared,
            FALSE,
            FALSE,
            FALSE,
            0,
            NULL,
            now(),
            now()
        );
    END IF;

    RETURN OLD;
END;
$$;
"""

PG_CREATE_TOMBSTONE_TRIGGER_SQL = """
CREATE TRIGGER trg_datasets_record_storage_tombstone
AFTER DELETE ON datasets
FOR EACH ROW
EXECUTE FUNCTION fn_record_dataset_storage_tombstone();
"""


def upgrade() -> None:
    bind = op.get_bind()
    dialect_name = bind.dialect.name

    # 1. Create dataset_storage_tombstones table
    op.create_table(
        "dataset_storage_tombstones",
        sa.Column("dataset_id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("dataset_storage_path", sa.String(length=1024), nullable=False),
        sa.Column("model_storage_path", sa.String(length=1024), nullable=True),
        sa.Column(
            "models_cleared",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "dataset_files_cleared",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "vectors_cleared",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "cache_cleared",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "retry_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "retry_count >= 0",
            name="ck_dataset_storage_tombstones_retry_count_non_negative",
        ),
        sa.CheckConstraint(
            "length(dataset_storage_path) > 0 "
            "AND dataset_storage_path NOT LIKE '/%' "
            "AND dataset_storage_path NOT LIKE '\\%' "
            "AND dataset_storage_path NOT LIKE '%..%' "
            "AND (model_storage_path IS NULL OR ("
            "length(model_storage_path) > 0 "
            "AND model_storage_path NOT LIKE '/%' "
            "AND model_storage_path NOT LIKE '\\%' "
            "AND model_storage_path NOT LIKE '%..%'"
            "))",
            name="ck_dataset_storage_tombstones_paths_relative",
        ),
        sa.CheckConstraint(
            "(user_id IS NOT NULL AND model_storage_path IS NOT NULL) "
            "OR (user_id IS NULL AND model_storage_path IS NULL AND models_cleared = true)",
            name="ck_dataset_storage_tombstones_legacy_coherence",
        ),
    )
    op.create_index(
        "ix_dataset_storage_tombstones_user_id",
        "dataset_storage_tombstones",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_dataset_storage_tombstones_created_at",
        "dataset_storage_tombstones",
        ["created_at"],
        unique=False,
    )

    # 2. Add composite unique constraint uq_datasets_user_id_id on datasets(user_id, id)
    if dialect_name == "sqlite":
        with op.batch_alter_table("datasets") as batch_op:
            batch_op.create_unique_constraint("uq_datasets_user_id_id", ["user_id", "id"])
    else:
        op.create_unique_constraint("uq_datasets_user_id_id", "datasets", ["user_id", "id"])

    # 3. Create ml_models table
    op.create_table(
        "ml_models",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("dataset_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "name",
            sa.String(length=255),
            nullable=False,
            server_default=sa.text("'Trained Model'"),
        ),
        sa.Column("target_column", sa.String(length=255), nullable=False),
        sa.Column("problem_type", sa.String(length=50), nullable=False),
        sa.Column("algorithm_name", sa.String(length=100), nullable=False),
        sa.Column(
            "status",
            sa.String(length=50),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
        sa.Column("artifact_path", sa.String(length=1024), nullable=False),
        sa.Column(
            "artifact_size_bytes",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column("artifact_checksum", sa.String(length=64), nullable=False),
        sa.Column("metrics", json_col_type, nullable=False),
        sa.Column("feature_schema", json_col_type, nullable=False),
        sa.Column("selected_features", json_col_type, nullable=False),
        sa.Column("feature_drivers", json_col_type, nullable=True),
        sa.Column("baseline_scenario", json_col_type, nullable=True),
        sa.Column("baseline_prediction", sa.Float(), nullable=True),
        sa.Column("baseline_predicted_class", sa.String(length=255), nullable=True),
        sa.Column("baseline_probabilities", json_col_type, nullable=True),
        sa.Column("training_metadata", json_col_type, nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_ml_models_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "dataset_id"],
            ["datasets.user_id", "datasets.id"],
            name="fk_ml_models_user_dataset_datasets",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "user_id",
            "dataset_id",
            "idempotency_key",
            name="uq_ml_models_idempotency",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived', 'corrupted', 'failed')",
            name="ck_ml_models_status",
        ),
        sa.CheckConstraint(
            "problem_type IN ('regression', 'classification')",
            name="ck_ml_models_problem_type",
        ),
        sa.CheckConstraint(
            "length(artifact_checksum) = 64",
            name="ck_ml_models_artifact_checksum_length",
        ),
        sa.CheckConstraint(
            "length(artifact_path) > 0 AND artifact_path NOT LIKE '/%' AND artifact_path NOT LIKE '\\%' AND artifact_path NOT LIKE '%..%'",
            name="ck_ml_models_artifact_path_relative",
        ),
        sa.CheckConstraint(
            "artifact_size_bytes > 0",
            name="ck_ml_models_artifact_size_positive",
        ),
    )
    op.create_index("ix_ml_models_user_id", "ml_models", ["user_id"], unique=False)
    op.create_index("ix_ml_models_dataset_id", "ml_models", ["dataset_id"], unique=False)
    op.create_index(
        "ix_ml_models_user_id_dataset_id",
        "ml_models",
        ["user_id", "dataset_id"],
        unique=False,
    )
    op.create_index("ix_ml_models_status", "ml_models", ["status"], unique=False)
    op.create_index("ix_ml_models_created_at", "ml_models", ["created_at"], unique=False)

    # 4. Install AFTER DELETE dataset tombstone trigger
    if dialect_name == "postgresql":
        op.execute(PG_CREATE_TOMBSTONE_FUNCTION_SQL)
        op.execute("DROP TRIGGER IF EXISTS trg_datasets_record_storage_tombstone ON datasets")
        op.execute(PG_CREATE_TOMBSTONE_TRIGGER_SQL)
    elif dialect_name == "sqlite":
        op.execute(SQLITE_DROP_TOMBSTONE_TRIGGER_SQL)
        op.execute(SQLITE_CREATE_TOMBSTONE_TRIGGER_SQL)


def downgrade() -> None:
    bind = op.get_bind()
    dialect_name = bind.dialect.name

    # 1. Drop AFTER DELETE trigger and trigger function
    if dialect_name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_datasets_record_storage_tombstone ON datasets")
        op.execute("DROP FUNCTION IF EXISTS fn_record_dataset_storage_tombstone()")
    elif dialect_name == "sqlite":
        op.execute(SQLITE_DROP_TOMBSTONE_TRIGGER_SQL)

    # 2. Drop ml_models indexes and table
    op.drop_index("ix_ml_models_created_at", table_name="ml_models")
    op.drop_index("ix_ml_models_status", table_name="ml_models")
    op.drop_index("ix_ml_models_user_id_dataset_id", table_name="ml_models")
    op.drop_index("ix_ml_models_dataset_id", table_name="ml_models")
    op.drop_index("ix_ml_models_user_id", table_name="ml_models")
    op.drop_table("ml_models")

    # 3. Drop uq_datasets_user_id_id on datasets
    if dialect_name == "sqlite":
        with op.batch_alter_table("datasets") as batch_op:
            batch_op.drop_constraint("uq_datasets_user_id_id", type_="unique")
    else:
        op.drop_constraint("uq_datasets_user_id_id", "datasets", type_="unique")

    # 4. Drop dataset_storage_tombstones indexes and table
    op.drop_index(
        "ix_dataset_storage_tombstones_created_at",
        table_name="dataset_storage_tombstones",
    )
    op.drop_index(
        "ix_dataset_storage_tombstones_user_id",
        table_name="dataset_storage_tombstones",
    )
    op.drop_table("dataset_storage_tombstones")

