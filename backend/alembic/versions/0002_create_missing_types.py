"""Create missing enum types/tables.

This is a safety migration to ensure SQLAlchemy Enum types exist in the
database even if the initial Alembic env didn't register all ORM models.
"""

from __future__ import annotations

from alembic import op


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    from app.db.database import Base

    # Register ORM models (including Enum types) with Base.metadata.
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    # Intentionally no-op: removing types/tables can be destructive.
    return None

