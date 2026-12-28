"""Add reports and report_items tables for Analytical Artifact Pinning (WP 5.2 / DL-GAP-04)

Revision ID: 0003_reports_and_items
Revises: 0002_user_isolation
Create Date: 2026-10-31

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003_reports_and_items"
down_revision: Union[str, None] = "0002_user_isolation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# JSON column with PostgreSQL JSONB variant
json_col_type = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    # 1. Create reports table
    op.create_table(
        "reports",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("dataset_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("dataset_name", sa.String(length=255), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_reports_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["datasets.id"],
            name="fk_reports_dataset_id_datasets",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_reports_user_id", "reports", ["user_id"], unique=False)
    op.create_index("ix_reports_user_id_id", "reports", ["user_id", "id"], unique=False)
    op.create_index("ix_reports_dataset_id", "reports", ["dataset_id"], unique=False)
    op.create_index("ix_reports_created_at", "reports", ["created_at"], unique=False)

    # 2. Create report_items table
    op.create_table(
        "report_items",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("report_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("item_type", sa.String(length=50), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("artifact_payload", json_col_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["reports.id"],
            name="fk_report_items_report_id_reports",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_report_items_report_id", "report_items", ["report_id"], unique=False)
    op.create_index(
        "ix_report_items_report_id_position",
        "report_items",
        ["report_id", "position"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_report_items_report_id_position", table_name="report_items")
    op.drop_index("ix_report_items_report_id", table_name="report_items")
    op.drop_table("report_items")

    op.drop_index("ix_reports_created_at", table_name="reports")
    op.drop_index("ix_reports_dataset_id", table_name="reports")
    op.drop_index("ix_reports_user_id_id", table_name="reports")
    op.drop_index("ix_reports_user_id", table_name="reports")
    op.drop_table("reports")

