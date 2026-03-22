"""F12: audit_logs append-only enforcement via Postgres triggers."""

from __future__ import annotations

from alembic import op


revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Append-only: block UPDATE/DELETE for compliance tamper-proofing.
    # INSERT is still allowed.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.audit_logs_no_update_delete()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'audit_logs is append-only (UPDATE forbidden)';
            ELSIF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'audit_logs is append-only (DELETE forbidden)';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    # asyncpg doesn't allow multiple top-level commands in a single prepared statement.
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_update_delete ON public.audit_logs;")
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_no_update_delete
        BEFORE UPDATE OR DELETE ON public.audit_logs
        FOR EACH ROW
        EXECUTE FUNCTION public.audit_logs_no_update_delete();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_update_delete ON public.audit_logs;")
    op.execute("DROP FUNCTION IF EXISTS public.audit_logs_no_update_delete();")

