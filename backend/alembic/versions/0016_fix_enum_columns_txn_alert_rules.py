"""F16: Fix enum columns used by transaction ingest + alert/rules evaluation.

This migration realigns enum-typed columns to the enum names expected by
the SQLAlchemy ORM models. Without this, inserts/queries fail at runtime
with errors like:
  operator does not exist: transactionstatus = txn_status_enum
  DatatypeMismatchError: column "risk_level" is of type risklevel but expression is of type risk_level_enum
"""

from __future__ import annotations

from alembic import op

revision = "0016"
down_revision = "0015"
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
    # transactions.*
    _create_enum_if_missing("txn_type_enum", ["payment", "transfer", "withdrawal", "deposit", "refund"])
    _create_enum_if_missing("channel_enum", ["online", "pos", "atm", "mobile", "wire", "ach"])
    _create_enum_if_missing("risk_level_enum", ["low", "medium", "high", "critical"])

    _alter_enum_column_if_needed("transactions", "transaction_type", "txn_type_enum")
    _alter_enum_column_if_needed("transactions", "channel", "channel_enum")
    _alter_enum_column_if_needed("transactions", "risk_level", "risk_level_enum")

    # fraud_alerts.*
    _create_enum_if_missing(
        "alert_type_enum",
        ["ml_detection", "rule_trigger", "manual", "watchlist_match", "anomaly", "velocity"],
    )
    _create_enum_if_missing("alert_severity_enum", ["low", "medium", "high", "critical"])
    _create_enum_if_missing(
        "alert_status_enum",
        ["open", "investigating", "escalated", "resolved_fraud", "resolved_false_positive", "dismissed"],
    )

    _alter_enum_column_if_needed("fraud_alerts", "alert_type", "alert_type_enum")
    _alter_enum_column_if_needed("fraud_alerts", "severity", "alert_severity_enum")
    _alter_enum_column_if_needed("fraud_alerts", "status", "alert_status_enum")

    # rules.*
    _create_enum_if_missing(
        "rule_category_enum",
        ["velocity", "amount", "geography", "pattern", "device", "custom"],
    )
    _create_enum_if_missing("rule_severity_enum", ["low", "medium", "high", "critical"])

    _alter_enum_column_if_needed("rules", "category", "rule_category_enum")
    _alter_enum_column_if_needed("rules", "severity", "rule_severity_enum")


def downgrade() -> None:
    return None

