"""init schema"""

from __future__ import annotations

from alembic import op


revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    # Create all tables/indexes/constraints from ORM metadata.
    # This initial migration treats ORM metadata as source of truth.
    from app.db.database import Base

    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    from app.db.database import Base

    Base.metadata.drop_all(bind=bind)

