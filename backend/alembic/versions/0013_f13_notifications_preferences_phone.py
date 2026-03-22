"""F13: user notification preferences + users.phone"""

from __future__ import annotations

from alembic import op


revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE public.users
        ADD COLUMN IF NOT EXISTS phone VARCHAR(50);
        """
    )

    bind = op.get_bind()
    from app.models.user_notification_preferences import UserNotificationPreferences

    UserNotificationPreferences.__table__.create(bind=bind, checkfirst=True)

    # Helpful index for lookup by user.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_user_notification_preferences_user_id
        ON public.user_notification_preferences (user_id);
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_user_notification_preferences_user_id;")
    bind = op.get_bind()
    from app.models.user_notification_preferences import UserNotificationPreferences

    UserNotificationPreferences.__table__.drop(bind=bind, checkfirst=True)
    op.execute("ALTER TABLE public.users DROP COLUMN IF EXISTS phone;")

