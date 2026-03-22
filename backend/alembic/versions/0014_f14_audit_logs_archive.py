"""F14.5: archive audit_logs into audit_logs_archive"""

from __future__ import annotations

from alembic import op


revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # asyncpg doesn't allow multiple top-level commands in a single prepared statement.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS public.audit_logs_archive (
            id UUID PRIMARY KEY,
            user_id UUID NULL,
            action VARCHAR(100) NOT NULL,
            resource_type VARCHAR(100) NOT NULL,
            resource_id UUID NULL,
            details JSONB NULL,
            ip_address INET NULL,
            user_agent TEXT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_audit_logs_archive_user_id ON public.audit_logs_archive (user_id);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_audit_logs_archive_created_at ON public.audit_logs_archive (created_at);"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.audit_logs_archive;")

