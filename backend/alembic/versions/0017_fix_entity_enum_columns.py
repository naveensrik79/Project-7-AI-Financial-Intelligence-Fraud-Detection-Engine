"""F17: Fix enum column types for entities.

FraudDetectionService updates `entities.risk_level` during ingest decisioning.
If the DB column enum type name doesn't match the SQLAlchemy model's Enum(name=...),
SQLAlchemy UPDATE statements fail with DatatypeMismatchError.
"""

from __future__ import annotations

from alembic import op

revision = "0017"
down_revision = "0016"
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
    # entities.entity_type
    _create_enum_if_missing("entity_type_enum", ["individual", "business", "merchant"])
    _alter_enum_column_if_needed("entities", "entity_type", "entity_type_enum")

    # entities.risk_level
    _create_enum_if_missing("risk_level_enum_ent", ["low", "medium", "high", "critical"])
    _alter_enum_column_if_needed("entities", "risk_level", "risk_level_enum_ent")

    # entities.kyc_status
    _create_enum_if_missing("kyc_status_enum", ["pending", "verified", "rejected", "expired"])
    _alter_enum_column_if_needed("entities", "kyc_status", "kyc_status_enum")


def downgrade() -> None:
    return None

