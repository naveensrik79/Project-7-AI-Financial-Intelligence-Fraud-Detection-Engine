from __future__ import annotations

import datetime
import enum
import uuid

from sqlalchemy import Boolean, DateTime, Enum, JSON, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ..db.database import Base


class WatchlistType(str, enum.Enum):
    sanctions = "sanctions"
    pep = "pep"
    adverse_media = "adverse_media"
    internal_blacklist = "internal_blacklist"
    custom = "custom"


class Watchlist(Base):
    __tablename__ = "watchlists"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    list_name: Mapped[str] = mapped_column(String(255), nullable=False)
    list_type: Mapped[WatchlistType] = mapped_column(
        Enum(WatchlistType, name="watchlisttype"), nullable=False
    )

    entity_name: Mapped[str] = mapped_column(String(500), nullable=False)
    entity_identifiers: Mapped[dict] = mapped_column(JSON, nullable=False)

    source: Mapped[str] = mapped_column(String(255), nullable=False)
    match_score: Mapped[float | None] = mapped_column(Numeric(5, 4), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=datetime.datetime.utcnow)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow
    )

