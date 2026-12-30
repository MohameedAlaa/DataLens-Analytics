"""Close the Supabase Data API to DataLens tables.

Supabase grants the public API roles (`anon`, `authenticated`) full access to new tables in
`public`, which would expose users, sessions and OTP rows to anyone holding the anon key.
The backend connects as the table owner and never uses those roles. No-op without them.

Revision ID: 0007_supabase_data_api_lockdown
Revises: 0006_pgvector_rag_chunks
Create Date: 2026-12-29
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0007_supabase_data_api_lockdown"
down_revision: Union[str, None] = "0006_pgvector_rag_chunks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LOCKDOWN_SQL = """
DO $$
DECLARE
    api_role text;
    tbl text;
BEGIN
    FOR api_role IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated') LOOP
        FOREACH tbl IN ARRAY ARRAY[
            'alembic_version', 'users', 'accounts', 'sessions', 'otp_challenges', 'audit_logs',
            'conversations', 'messages', 'datasets', 'dataset_storage_tombstones', 'ml_models',
            'processing_jobs', 'rag_chunks', 'reports', 'report_items'
        ] LOOP
            IF to_regclass('public.' || tbl) IS NOT NULL THEN
                EXECUTE format('REVOKE ALL ON TABLE public.%I FROM %I', tbl, api_role);
            END IF;
        END LOOP;
        EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM %I', api_role);
    END LOOP;
END
$$
"""


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(LOCKDOWN_SQL)


def downgrade() -> None:
    """Keep the tables closed: a downgrade must never re-expose user data."""
