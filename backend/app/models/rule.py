from __future__ import annotations

import datetime
import enum
import uuid

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, Uuid, JSON, Numeric
from sqlalchemy.orm import Mapped, mapped_column

from ..db.database import Base


class RuleCategory(str, enum.Enum):
    velocity = "velocity"
    amount = "amount"
    geography = "geography"
    pattern = "pattern"
    device = "device"
    custom = "custom"


class RuleSeverity(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    category: Mapped[RuleCategory] = mapped_column(
        Enum(RuleCategory, name="rule_category_enum"), nullable=False
    )
    conditions: Mapped[dict] = mapped_column(JSON, nullable=False)
    actions: Mapped[dict] = mapped_column(JSON, nullable=False)

    severity: Mapped[RuleSeverity] = mapped_column(Enum(RuleSeverity, name="rule_severity_enum"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)

    hit_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    false_positive_rate: Mapped[float | None] = mapped_column(Numeric(5, 4), nullable=True)

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("public.users.id"), nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=datetime.datetime.utcnow)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow
    )

