"""F15: Fix enum type names alignment for analytics

Some Supabase/Postgres environments end up with enum type names that don't match
the SQLAlchemy model Enum(name=...) definitions. When that happens, SQLAlchemy
queries can fail with errors like:
  operator does not exist: transactionstatus = txn_status_enum

This migration realigns only the enum-typed columns required for F13/F14
end-to-end demo + analytics/report generation.
"""

from __future__ import annotations

from alembic import op


revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def _create_enum_if_missing(pg_type_name: str, labels: list[str]) -> None:
    labels_sql = ", ".join([f"'{v}'" for v in labels])
    ddl = f"""
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1
            FROM pg_type t
            JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE t.typname = '{pg_type_name}' AND n.nspname = 'public'
        ) THEN
            CREATE TYPE public.{pg_type_name} AS ENUM ({labels_sql});
        END IF;
    END$$;
    """
    op.execute(ddl)


def _alter_enum_column_if_needed(table_name: str, column_name: str, expected_type: str) -> None:
    ddl = f"""
    DO $$
    BEGIN
        IF EXISTS (
            SELECT 1
            FROM information_schema.columns c
            WHERE c.table_schema = 'public'
              AND c.table_name = '{table_name}'
              AND c.column_name = '{column_name}'
              AND c.udt_name <> '{expected_type}'
        ) THEN
            ALTER TABLE public.{table_name}
              ALTER COLUMN {column_name}
              TYPE public.{expected_type}
              USING {column_name}::text::public.{expected_type};
        END IF;
    END$$;
    """
    op.execute(ddl)


def upgrade() -> None:
    # Transaction status enum used by SQLAlchemy queries.
    _create_enum_if_missing(
        "txn_status_enum",
        ["pending", "completed", "failed", "reversed", "flagged", "blocked"],
    )
    _alter_enum_column_if_needed("transactions", "status", "txn_status_enum")

    # ML model status enum used by SQLAlchemy queries.
    _create_enum_if_missing(
        "ml_model_status_enum",
        ["training", "validating", "active", "retired", "failed"],
    )
    _alter_enum_column_if_needed("ml_models", "status", "ml_model_status_enum")


def downgrade() -> None:
    # Destructive reversal not attempted.
    return None

