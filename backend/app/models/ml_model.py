from __future__ import annotations

import datetime
import enum
import uuid

from sqlalchemy import Boolean, DateTime, Enum, JSON, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ..db.database import Base


class MLModelType(str, enum.Enum):
    fraud_classifier = "fraud_classifier"
    anomaly_detector = "anomaly_detector"
    risk_scorer = "risk_scorer"
    behavioral_profiler = "behavioral_profiler"


class MLModelStatus(str, enum.Enum):
    training = "training"
    validating = "validating"
    active = "active"
    retired = "retired"
    failed = "failed"


class MLModel(Base):
    __tablename__ = "ml_models"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # PG enum typnames from Alembic (0004/0015): mlmodeltype, ml_model_status_enum
    model_type: Mapped[MLModelType] = mapped_column(
        Enum(MLModelType, name="mlmodeltype"), nullable=False
    )
    version: Mapped[str] = mapped_column(String(50), nullable=False)

    status: Mapped[MLModelStatus] = mapped_column(
        Enum(MLModelStatus, name="ml_model_status_enum"), nullable=False
    )
    framework: Mapped[str] = mapped_column(String(50), nullable=False)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False)

    parameters: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    artifact_path: Mapped[str] = mapped_column(String(500), nullable=False)

    training_dataset_info: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    promoted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    promoted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=datetime.datetime.utcnow)

    __table_args__ = ()

