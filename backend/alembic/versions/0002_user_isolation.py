"""User isolation and ownership schema update

Revision ID: 0002_user_isolation
Revises: 0001_initial_schema
Create Date: 2026-10-23

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0002_user_isolation"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add user_id to processing_jobs for explicit background task ownership
    op.add_column(
        "processing_jobs",
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_processing_jobs_user_id_users",
        "processing_jobs",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_processing_jobs_user_id",
        "processing_jobs",
        ["user_id"],
        unique=False,
    )

    # 2. Add composite indexes for efficient user-scoped queries and isolation
    op.create_index(
        "ix_datasets_user_id_id",
        "datasets",
        ["user_id", "id"],
        unique=False,
    )
    op.create_index(
        "ix_conversations_user_id_id",
        "conversations",
        ["user_id", "id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_conversations_user_id_id", table_name="conversations")
    op.drop_index("ix_datasets_user_id_id", table_name="datasets")
    op.drop_index("ix_processing_jobs_user_id", table_name="processing_jobs")
    op.drop_constraint("fk_processing_jobs_user_id_users", "processing_jobs", type_="foreignkey")
    op.drop_column("processing_jobs", "user_id")
