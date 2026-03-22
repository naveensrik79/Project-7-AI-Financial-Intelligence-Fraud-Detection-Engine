"""Align ml_models.model_type with ORM + Alembic 0004 (mlmodeltype).

Some environments have the column bound to ml_model_type_enum from older metadata;
inserts then fail with DatatypeMismatchError and ML Registry stays empty.
"""

from __future__ import annotations

from alembic import op

revision = "0019"
down_revision = "0018"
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
    _create_enum_if_missing(
        "mlmodeltype",
        ["fraud_classifier", "anomaly_detector", "risk_scorer", "behavioral_profiler"],
    )
    _alter_enum_column_if_needed("ml_models", "model_type", "mlmodeltype")


def downgrade() -> None:
    return None
