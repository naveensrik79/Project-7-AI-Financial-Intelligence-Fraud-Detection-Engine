"""add entity 360 indexes"""

from __future__ import annotations

from alembic import op


revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Entity list/search filters
    op.execute("CREATE INDEX IF NOT EXISTS idx_entities_name_lower ON entities (lower(name));")
    op.execute("CREATE INDEX IF NOT EXISTS idx_entities_external_id_lower ON entities (lower(external_id));")
    op.execute("CREATE INDEX IF NOT EXISTS idx_entities_email_lower ON entities (lower(email));")
    op.execute("CREATE INDEX IF NOT EXISTS idx_entities_entity_type ON entities (entity_type);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_entities_kyc_status ON entities (kyc_status);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_entities_watchlisted ON entities (is_watchlisted);")

    # Entity 360 joins / trends
    op.execute("CREATE INDEX IF NOT EXISTS idx_risk_scores_entity_created_at ON risk_scores (entity_id, created_at DESC);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_fraud_alerts_entity_created_at ON fraud_alerts (entity_id, created_at DESC);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_transactions_src_processed_at ON transactions (source_entity_id, processed_at DESC);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_transactions_dst_processed_at ON transactions (destination_entity_id, processed_at DESC);")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_transactions_dst_processed_at;")
    op.execute("DROP INDEX IF EXISTS idx_transactions_src_processed_at;")
    op.execute("DROP INDEX IF EXISTS idx_fraud_alerts_entity_created_at;")
    op.execute("DROP INDEX IF EXISTS idx_risk_scores_entity_created_at;")
    op.execute("DROP INDEX IF EXISTS idx_entities_watchlisted;")
    op.execute("DROP INDEX IF EXISTS idx_entities_kyc_status;")
    op.execute("DROP INDEX IF EXISTS idx_entities_entity_type;")
    op.execute("DROP INDEX IF EXISTS idx_entities_email_lower;")
    op.execute("DROP INDEX IF EXISTS idx_entities_external_id_lower;")
    op.execute("DROP INDEX IF EXISTS idx_entities_name_lower;")

