"""Realign enum type names for ORM compatibility.

Some Supabase/Postgres databases may have enum types created with different
names than what SQLAlchemy expects (e.g. `userrole` vs `user_role_enum`).
This migration:
1) Creates missing enum types (idempotent).
2) Alters specific enum-typed columns to use the expected type names,
   casting via ::text to preserve labels.

This is intended to be safe for existing data when label sets match.
"""

from __future__ import annotations

from alembic import op


revision = "0004"
down_revision = "0003"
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


def _alter_enum_column(table_name: str, column_name: str, expected_type: str) -> None:
    # Only alter when the column is backed by a different enum type name.
    # information_schema.columns.udt_name works for enum columns.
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
    # Create types with names expected by SQLAlchemy Enum() defaults in this repo.
    _create_enum_if_missing("userrole", ["admin", "analyst", "investigator", "viewer"])
    _create_enum_if_missing(
        "transactionstatus", ["pending", "completed", "failed", "reversed", "flagged", "blocked"]
    )
    _create_enum_if_missing("risklevel", ["low", "medium", "high", "critical"])
    _create_enum_if_missing("entitytype", ["individual", "business", "merchant"])
    _create_enum_if_missing("kycstatus", ["pending", "verified", "rejected", "expired"])

    _create_enum_if_missing("rulecategory", ["velocity", "amount", "geography", "pattern", "device", "custom"])
    _create_enum_if_missing("ruleseverity", ["low", "medium", "high", "critical"])

    _create_enum_if_missing(
        "alerttype", ["ml_detection", "rule_trigger", "manual", "watchlist_match", "anomaly", "velocity"]
    )
    _create_enum_if_missing("alertseverity", ["low", "medium", "high", "critical"])
    _create_enum_if_missing(
        "alertstatus",
        ["open", "investigating", "escalated", "resolved_fraud", "resolved_false_positive", "dismissed"],
    )

    _create_enum_if_missing(
        "casestatus",
        ["open", "in_progress", "pending_review", "escalated", "closed_confirmed_fraud", "closed_false_positive"],
    )
    _create_enum_if_missing("casepriority", ["low", "medium", "high", "critical"])

    _create_enum_if_missing("mlmodeltype", ["fraud_classifier", "anomaly_detector", "risk_scorer", "behavioral_profiler"])
    _create_enum_if_missing("mlmodelstatus", ["training", "validating", "active", "retired", "failed"])

    _create_enum_if_missing(
        "watchlisttype", ["sanctions", "pep", "adverse_media", "internal_blacklist", "custom"]
    )
    _create_enum_if_missing("notificationtype", ["fraud_alert", "case_update", "system", "rule_trigger", "model_update"])

    _create_enum_if_missing(
        "reporttype",
        ["dashboard_summary", "fraud_trends", "rule_effectiveness", "transaction_volume", "geography", "custom"],
    )
    _create_enum_if_missing("reportformat", ["csv", "pdf"])
    _create_enum_if_missing("reportfrequency", ["daily", "weekly", "monthly"])
    _create_enum_if_missing("executionstatus", ["pending", "processing", "completed", "failed"])

    # Alter table columns to expected enum type names.
    _alter_enum_column("users", "role", "userrole")

    _alter_enum_column("transactions", "status", "transactionstatus")
    _alter_enum_column("transactions", "risk_level", "risklevel")

    _alter_enum_column("entities", "entity_type", "entitytype")
    _alter_enum_column("entities", "risk_level", "risklevel")
    _alter_enum_column("entities", "kyc_status", "kycstatus")

    _alter_enum_column("fraud_alerts", "alert_type", "alerttype")
    _alter_enum_column("fraud_alerts", "severity", "alertseverity")
    _alter_enum_column("fraud_alerts", "status", "alertstatus")

    _alter_enum_column("rules", "category", "rulecategory")
    _alter_enum_column("rules", "severity", "ruleseverity")

    _alter_enum_column("cases", "status", "casestatus")
    _alter_enum_column("cases", "priority", "casepriority")

    _alter_enum_column("ml_models", "model_type", "mlmodeltype")
    _alter_enum_column("ml_models", "status", "mlmodelstatus")

    _alter_enum_column("watchlists", "list_type", "watchlisttype")

    _alter_enum_column("notifications", "type", "notificationtype")

    _alter_enum_column("scheduled_reports", "report_type", "reporttype")
    _alter_enum_column("scheduled_reports", "format", "reportformat")
    _alter_enum_column("scheduled_reports", "frequency", "reportfrequency")
    _alter_enum_column("report_executions", "status", "executionstatus")


def downgrade() -> None:
    # Destructive reversal not attempted.
    return None

