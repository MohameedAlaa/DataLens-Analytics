"""Add persistent pgvector RAG chunks table for zero-cost Supabase persistence.

Revision ID: 0006_pgvector_rag_chunks
Revises: 0005_job_queue_schema
Create Date: 2026-12-29
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_pgvector_rag_chunks"
down_revision: Union[str, None] = "0005_job_queue_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

VECTOR_DIMENSION = 768


def _pgvector_available(bind) -> bool:
    if bind is None or bind.dialect.name != "postgresql" or op.get_context().as_sql:
        return False
    res = bind.execute(
        sa.text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
    )
    return res is not None and res.first() is not None


def upgrade() -> None:
    bind = op.get_bind()
    is_offline = bool(op.get_context().as_sql)
    dialect_name = bind.dialect.name if bind is not None else "postgresql"

    if dialect_name == "postgresql" and _pgvector_available(bind):
        # Supabase Dashboard installs pgvector into the `extensions` schema; ensure it is on search_path.
        ext_res = bind.execute(
            sa.text(
                "SELECT 1 FROM information_schema.schemata WHERE schema_name = 'extensions'"
            )
        )
        has_extensions_schema = ext_res is not None and ext_res.first() is not None
        if has_extensions_schema:
            op.execute(sa.text("SET LOCAL search_path TO public, extensions"))
        # Supabase Free & pgvector-enabled PostgreSQL: native vector(768) column
        op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
        op.execute(
            sa.text(
                f"""
                CREATE TABLE IF NOT EXISTS rag_chunks (
                    chunk_id VARCHAR(255) PRIMARY KEY,
                    dataset_id VARCHAR(128) NOT NULL,
                    user_id VARCHAR(128),
                    document_text TEXT NOT NULL,
                    chunk_metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                    embedding vector({VECTOR_DIMENSION}) NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
    else:
        # Portable fallback for plain PostgreSQL without pgvector (e.g. CI postgres:16-alpine), offline SQL, & SQLite
        table_exists = False if is_offline else sa.inspect(bind).has_table("rag_chunks")
        if not table_exists:
            json_col = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")
            op.create_table(
                "rag_chunks",
                sa.Column("chunk_id", sa.String(length=255), primary_key=True),
                sa.Column("dataset_id", sa.String(length=128), nullable=False),
                sa.Column("user_id", sa.String(length=128), nullable=True),
                sa.Column("document_text", sa.Text(), nullable=False),
                sa.Column("chunk_metadata", json_col, nullable=False),
                sa.Column("embedding", sa.Text(), nullable=False),
                sa.Column(
                    "created_at",
                    sa.DateTime(timezone=True),
                    nullable=False,
                    server_default=sa.func.now(),
                ),
            )

    op.create_index(
        "ix_rag_chunks_user_dataset",
        "rag_chunks",
        ["user_id", "dataset_id"],
        unique=False,
        if_not_exists=True,
    )
    op.create_index(
        "ix_rag_chunks_dataset_id",
        "rag_chunks",
        ["dataset_id"],
        unique=False,
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_rag_chunks_dataset_id", table_name="rag_chunks", if_exists=True)
    op.drop_index("ix_rag_chunks_user_dataset", table_name="rag_chunks", if_exists=True)
    op.drop_table("rag_chunks", if_exists=True)
