from sqlalchemy import Column, String, Numeric, Enum, DateTime, ForeignKey, Text, JSON, Uuid
from sqlalchemy.orm import relationship
import uuid
import datetime
import enum
from ..db.database import Base

class AlertType(str, enum.Enum):
    ml_detection = "ml_detection"
    rule_trigger = "rule_trigger"
    manual = "manual"
    watchlist_match = "watchlist_match"
    anomaly = "anomaly"
    velocity = "velocity"

class AlertSeverity(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"

class AlertStatus(str, enum.Enum):
    open = "open"
    investigating = "investigating"
    escalated = "escalated"
    resolved_fraud = "resolved_fraud"
    resolved_false_positive = "resolved_false_positive"
    dismissed = "dismissed"

class FraudAlert(Base):
    __tablename__ = "fraud_alerts"
    
    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    transaction_id = Column(Uuid(as_uuid=True), ForeignKey("transactions.id"), nullable=False)
    entity_id = Column(Uuid(as_uuid=True), ForeignKey("entities.id"), nullable=True)
    
    alert_type = Column(Enum(AlertType, name="alert_type_enum"), nullable=False, index=True)
    severity = Column(Enum(AlertSeverity, name="alert_severity_enum"), nullable=False)
    status = Column(Enum(AlertStatus, name="alert_status_enum"), nullable=False, default=AlertStatus.open, index=True)
    
    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=False)
    confidence_score = Column(Numeric(5, 4))
    
    rule_id = Column(Uuid(as_uuid=True), nullable=True)
    model_id = Column(Uuid(as_uuid=True), nullable=True)
    evidence = Column(JSON)
    assigned_to = Column(Uuid(as_uuid=True), nullable=True)
    resolved_by = Column(Uuid(as_uuid=True), nullable=True)
    
    resolved_at = Column(DateTime(timezone=True))
    resolution_notes = Column(Text)
    created_at = Column(DateTime(timezone=True), default=datetime.datetime.utcnow, index=True)
    updated_at = Column(DateTime(timezone=True), default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    # Relationships
    transaction = relationship("Transaction")
    entity = relationship("Entity")
