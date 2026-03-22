"""F11: user lockout, azure_oid, password_history, api_keys"""

from __future__ import annotations

from alembic import op


revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # asyncpg doesn't allow multiple SQL commands in a single prepared statement.
    op.execute("ALTER TABLE public.users ADD COLUMN IF NOT EXISTS failed_login_count INTEGER NOT NULL DEFAULT 0;")
    op.execute("ALTER TABLE public.users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ;")
    op.execute("ALTER TABLE public.users ADD COLUMN IF NOT EXISTS azure_oid VARCHAR(255);")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_azure_oid_unique ON public.users (azure_oid) WHERE azure_oid IS NOT NULL;"
    )
    bind = op.get_bind()
    from app.models.password_history import PasswordHistory
    from app.models.api_key import ApiKey

    PasswordHistory.__table__.create(bind=bind, checkfirst=True)
    ApiKey.__table__.create(bind=bind, checkfirst=True)
    op.execute("CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON public.api_keys (user_id);")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_api_keys_user_id;")
    bind = op.get_bind()
    from app.models.api_key import ApiKey
    from app.models.password_history import PasswordHistory

    ApiKey.__table__.drop(bind=bind, checkfirst=True)
    PasswordHistory.__table__.drop(bind=bind, checkfirst=True)
    op.execute("DROP INDEX IF EXISTS idx_users_azure_oid_unique;")
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS azure_oid;")
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS locked_until;")
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS failed_login_count;")
