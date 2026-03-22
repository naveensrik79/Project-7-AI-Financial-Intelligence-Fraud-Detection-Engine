from __future__ import annotations

import datetime
import uuid

from sqlalchemy import DateTime, ForeignKey, JSON, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ..db.database import Base


class UserNotificationPreferences(Base):
    """
    Per-user notification preferences (F13.5).

    Schema is intentionally flexible (JSON) so we can evolve without breaking older clients.
    """

    __tablename__ = "user_notification_preferences"
    __table_args__ = {"schema": "public"}

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("public.users.id"),
        primary_key=True,
    )

    # If null/empty => inherit system defaults.
    # If set => only notify for these event names.
    enabled_events: Mapped[list[str] | None] = mapped_column(JSON, nullable=True, default=None)

    # Severity -> channel mapping, matching SystemSetting.notifications.severity_channels shape.
    # Example:
    #   { "critical": {"in_app": true, "email": true, "sms": true}, ... }
    severity_channels: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)

    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )

