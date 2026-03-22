"""add watchlist screening hits"""

from __future__ import annotations

from alembic import op


revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    from app.models.watchlist_screening_hit import WatchlistScreeningHit

    WatchlistScreeningHit.__table__.create(bind=bind, checkfirst=True)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_watchlist_hits_entity_created_at ON watchlist_screening_hits (entity_id, created_at DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_watchlist_hits_watchlist_created_at ON watchlist_screening_hits (watchlist_id, created_at DESC);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_watchlist_hits_transaction_created_at ON watchlist_screening_hits (transaction_id, created_at DESC);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_watchlist_hits_transaction_created_at;")
    op.execute("DROP INDEX IF EXISTS idx_watchlist_hits_watchlist_created_at;")
    op.execute("DROP INDEX IF EXISTS idx_watchlist_hits_entity_created_at;")
    bind = op.get_bind()
    from app.models.watchlist_screening_hit import WatchlistScreeningHit

    WatchlistScreeningHit.__table__.drop(bind=bind, checkfirst=True)

