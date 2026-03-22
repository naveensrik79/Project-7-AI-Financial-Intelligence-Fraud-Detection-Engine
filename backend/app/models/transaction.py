from sqlalchemy import Column, String, Numeric, Enum, DateTime, ForeignKey, Boolean, Uuid, Text
from sqlalchemy.orm import relationship
import uuid
import datetime
import enum
from ..db.database import Base
from sqlalchemy.dialects.postgresql import INET

class TransactionType(str, enum.Enum):
    payment = "payment"
    transfer = "transfer"
    withdrawal = "withdrawal"
    deposit = "deposit"
    refund = "refund"

class Channel(str, enum.Enum):
    online = "online"
    pos = "pos"
    atm = "atm"
    mobile = "mobile"
    wire = "wire"
    ach = "ach"

class TransactionStatus(str, enum.Enum):
    pending = "pending"
    completed = "completed"
    failed = "failed"
    reversed = "reversed"
    flagged = "flagged"
    blocked = "blocked"

class RiskLevel(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"

class Transaction(Base):
    __tablename__ = "transactions"
    
    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_id = Column(String(255), unique=True, nullable=False)
    source_entity_id = Column(Uuid(as_uuid=True), ForeignKey("entities.id"), nullable=False)
    destination_entity_id = Column(Uuid(as_uuid=True), ForeignKey("entities.id"), nullable=True)
    
    amount = Column(Numeric(18, 4), nullable=False)
    currency = Column(String(3), nullable=False)
    # Match existing Supabase enum type names to avoid enum cast failures.
    transaction_type = Column(Enum(TransactionType, name="txn_type_enum"), nullable=False, index=True)
    channel = Column(Enum(Channel, name="channel_enum"), nullable=False, index=True)
    status = Column(Enum(TransactionStatus, name="txn_status_enum"), nullable=False, index=True)
    
    merchant_category_code = Column(String(4))
    description = Column(Text)
    # Supabase schema uses INET for ip_address (matches Postgres inet type).
    ip_address = Column(INET, nullable=True)
    device_fingerprint = Column(String(255))
    
    geolocation_lat = Column(Numeric(10, 7))
    geolocation_lng = Column(Numeric(10, 7))
    country_code = Column(String(2))
    card_present = Column(Boolean)
    
    fraud_score = Column(Numeric(5, 4))
    risk_level = Column(Enum(RiskLevel, name="risk_level_enum"))
    
    processed_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.datetime.utcnow, index=True)

    # Relationships
    source_entity = relationship("Entity", foreign_keys=[source_entity_id])
    destination_entity = relationship("Entity", foreign_keys=[destination_entity_id])
