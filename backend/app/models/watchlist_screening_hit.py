from __future__ import annotations

import datetime
import uuid

from sqlalchemy import DateTime, ForeignKey, JSON, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ..db.database import Base


class WatchlistScreeningHit(Base):
    __tablename__ = "watchlist_screening_hits"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("entities.id"), nullable=True, index=True)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("transactions.id"), nullable=True, index=True
    )
    watchlist_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("watchlists.id"), nullable=False, index=True)

    source_name: Mapped[str] = mapped_column(String(500), nullable=False)
    matched_name: Mapped[str] = mapped_column(String(500), nullable=False)
    match_score: Mapped[float] = mapped_column(Numeric(6, 5), nullable=False)
    threshold_used: Mapped[float] = mapped_column(Numeric(6, 5), nullable=False)
    confidence_score: Mapped[float] = mapped_column(Numeric(6, 5), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=datetime.datetime.utcnow)

