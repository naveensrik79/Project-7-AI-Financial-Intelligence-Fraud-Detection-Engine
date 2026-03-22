"""Create missing PostgreSQL ENUM types (safe/idempotent).

Some Supabase databases may be missing Enum types referenced by our ORM models.
This migration creates the required Enum types in `public` guarded by existence checks.
"""

from __future__ import annotations

from alembic import op


revision = "0003"
down_revision = "0002"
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


def upgrade() -> None:
    # Auth / RBAC
    _create_enum_if_missing("userrole", ["admin", "analyst", "investigator", "viewer"])

    # Transactions
    _create_enum_if_missing(
        "transactionstatus",
        ["pending", "completed", "failed", "reversed", "flagged", "blocked"],
    )
    _create_enum_if_missing("risklevel", ["low", "medium", "high", "critical"])

    # Entities
    _create_enum_if_missing("entitytype", ["individual", "business", "merchant"])
    _create_enum_if_missing("kycstatus", ["pending", "verified", "rejected", "expired"])

    # Rules engine
    _create_enum_if_missing("rulecategory", ["velocity", "amount", "geography", "pattern", "device", "custom"])
    _create_enum_if_missing("ruleseverity", ["low", "medium", "high", "critical"])

    # Fraud alerts
    _create_enum_if_missing(
        "alerttype",
        ["ml_detection", "rule_trigger", "manual", "watchlist_match", "anomaly", "velocity"],
    )
    _create_enum_if_missing("alertseverity", ["low", "medium", "high", "critical"])
    _create_enum_if_missing(
        "alertstatus",
        ["open", "investigating", "escalated", "resolved_fraud", "resolved_false_positive", "dismissed"],
    )

    # Cases
    _create_enum_if_missing(
        "casestatus",
        ["open", "in_progress", "pending_review", "escalated", "closed_confirmed_fraud", "closed_false_positive"],
    )
    _create_enum_if_missing("casepriority", ["low", "medium", "high", "critical"])

    # ML model registry
    _create_enum_if_missing(
        "mlmodeltype",
        ["fraud_classifier", "anomaly_detector", "risk_scorer", "behavioral_profiler"],
    )
    _create_enum_if_missing(
        "mlmodelstatus",
        ["training", "validating", "active", "retired", "failed"],
    )

    # Watchlists
    _create_enum_if_missing(
        "watchlisttype",
        ["sanctions", "pep", "adverse_media", "internal_blacklist", "custom"],
    )

    # Notifications
    _create_enum_if_missing(
        "notificationtype",
        ["fraud_alert", "case_update", "system", "rule_trigger", "model_update"],
    )

    # Scheduled reports
    _create_enum_if_missing(
        "reporttype",
        ["dashboard_summary", "fraud_trends", "rule_effectiveness", "transaction_volume", "geography", "custom"],
    )
    _create_enum_if_missing("reportformat", ["csv", "pdf"])
    _create_enum_if_missing("reportfrequency", ["daily", "weekly", "monthly"])
    _create_enum_if_missing("executionstatus", ["pending", "processing", "completed", "failed"])


def downgrade() -> None:
    # Intentionally no-op: dropping enum types can break existing data/migrations.
    return None

