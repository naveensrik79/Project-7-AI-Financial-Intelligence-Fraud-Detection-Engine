"""Add missing performance indexes for transactions and audit_logs tables.

Revision ID: 0020
Revises: 0019
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def _index_exists(index_name: str) -> bool:
    conn = op.get_bind()
    result = conn.execute(
        sa.text(
            "SELECT 1 FROM pg_indexes WHERE indexname = :name"
        ),
        {"name": index_name},
    )
    return result.fetchone() is not None


def upgrade() -> None:
    # Transactions: missing performance indexes per CLAUDE.md spec
    if not _index_exists("idx_transactions_source_entity"):
        op.create_index(
            "idx_transactions_source_entity",
            "transactions",
            ["source_entity_id"],
        )

    if not _index_exists("idx_transactions_processed_at"):
        op.create_index(
            "idx_transactions_processed_at",
            "transactions",
            ["processed_at"],
        )

    if not _index_exists("idx_transactions_fraud_score"):
        op.create_index(
            "idx_transactions_fraud_score",
            "transactions",
            ["fraud_score"],
        )

    if not _index_exists("idx_transactions_status"):
        op.create_index(
            "idx_transactions_status",
            "transactions",
            ["status"],
        )

    if not _index_exists("idx_transactions_risk_level"):
        op.create_index(
            "idx_transactions_risk_level",
            "transactions",
            ["risk_level"],
        )

    if not _index_exists("idx_transactions_country_code"):
        op.create_index(
            "idx_transactions_country_code",
            "transactions",
            ["country_code"],
        )

    # Composite index for common dashboard query: entity + time range
    if not _index_exists("idx_transactions_entity_time"):
        op.create_index(
            "idx_transactions_entity_time",
            "transactions",
            ["source_entity_id", "processed_at"],
        )

    # Fraud alerts: improve lookups by status/severity
    if not _index_exists("idx_fraud_alerts_status"):
        op.create_index(
            "idx_fraud_alerts_status",
            "fraud_alerts",
            ["status"],
        )

    if not _index_exists("idx_fraud_alerts_severity"):
        op.create_index(
            "idx_fraud_alerts_severity",
            "fraud_alerts",
            ["severity"],
        )

    if not _index_exists("idx_fraud_alerts_entity_id"):
        op.create_index(
            "idx_fraud_alerts_entity_id",
            "fraud_alerts",
            ["entity_id"],
        )

    if not _index_exists("idx_fraud_alerts_created_at"):
        op.create_index(
            "idx_fraud_alerts_created_at",
            "fraud_alerts",
            ["created_at"],
        )

    # Audit logs: filter by user_id, action, created_at
    if not _index_exists("idx_audit_logs_action"):
        op.create_index(
            "idx_audit_logs_action",
            "audit_logs",
            ["action"],
        )

    if not _index_exists("idx_audit_logs_created_at"):
        op.create_index(
            "idx_audit_logs_created_at",
            "audit_logs",
            ["created_at"],
        )

    # Risk scores: lookup by entity
    if not _index_exists("idx_risk_scores_entity_created"):
        op.create_index(
            "idx_risk_scores_entity_created",
            "risk_scores",
            ["entity_id", "created_at"],
        )

    # Entities: filter by risk_level, entity_type
    if not _index_exists("idx_entities_entity_type"):
        op.create_index(
            "idx_entities_entity_type",
            "entities",
            ["entity_type"],
        )

    if not _index_exists("idx_entities_kyc_status"):
        op.create_index(
            "idx_entities_kyc_status",
            "entities",
            ["kyc_status"],
        )

    if not _index_exists("idx_entities_is_watchlisted"):
        op.create_index(
            "idx_entities_is_watchlisted",
            "entities",
            ["is_watchlisted"],
        )


def downgrade() -> None:
    for idx in [
        "idx_transactions_source_entity",
        "idx_transactions_processed_at",
        "idx_transactions_fraud_score",
        "idx_transactions_status",
        "idx_transactions_risk_level",
        "idx_transactions_country_code",
        "idx_transactions_entity_time",
        "idx_fraud_alerts_status",
        "idx_fraud_alerts_severity",
        "idx_fraud_alerts_entity_id",
        "idx_fraud_alerts_created_at",
        "idx_audit_logs_action",
        "idx_audit_logs_created_at",
        "idx_risk_scores_entity_created",
        "idx_entities_entity_type",
        "idx_entities_kyc_status",
        "idx_entities_is_watchlisted",
    ]:
        try:
            op.drop_index(idx)
        except Exception:
            pass
