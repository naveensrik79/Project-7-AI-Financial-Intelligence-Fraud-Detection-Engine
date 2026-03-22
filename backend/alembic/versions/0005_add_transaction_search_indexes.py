"""Add indexes to support fast transaction search/export.

PRD F1 requires performant filtering by processed_at, status/risk_level,
entity relationships, and geography (country_code).
"""

from __future__ import annotations

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Use IF NOT EXISTS so this migration is safe across environments.
    op.execute("CREATE INDEX IF NOT EXISTS idx_transactions_processed_at ON public.transactions (processed_at);")
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_transactions_source_entity_id ON public.transactions (source_entity_id);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_transactions_destination_entity_id ON public.transactions (destination_entity_id);"
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_transactions_fraud_score ON public.transactions (fraud_score);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_transactions_risk_level ON public.transactions (risk_level);")
    op.execute("CREATE INDEX IF NOT EXISTS idx_transactions_country_code ON public.transactions (country_code);")


def downgrade() -> None:
    # Best-effort downgrade; indexes are performance-only.
    for idx in [
        "idx_transactions_processed_at",
        "idx_transactions_source_entity_id",
        "idx_transactions_destination_entity_id",
        "idx_transactions_fraud_score",
        "idx_transactions_risk_level",
        "idx_transactions_country_code",
    ]:
        op.execute(f"DROP INDEX IF EXISTS public.{idx};")

