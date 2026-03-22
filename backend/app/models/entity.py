from sqlalchemy import Column, String, Boolean, Numeric, Enum, DateTime, JSON
from sqlalchemy.types import Uuid
import uuid
import datetime
import enum
from ..db.database import Base

class EntityType(str, enum.Enum):
    individual = "individual"
    business = "business"
    merchant = "merchant"

class RiskLevel(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"

class KYCStatus(str, enum.Enum):
    pending = "pending"
    verified = "verified"
    rejected = "rejected"
    expired = "expired"

class Entity(Base):
    __tablename__ = "entities"
    
    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_id = Column(String(255), unique=True)
    entity_type = Column(Enum(EntityType, name="entity_type_enum"), nullable=False)
    name = Column(String(255), nullable=False)
    email = Column(String(255))
    phone = Column(String(50))
    country_code = Column(String(2), index=True)
    risk_score = Column(Numeric(5, 4), default=0.0, index=True)
    risk_level = Column(Enum(RiskLevel, name="risk_level_enum_ent"), default=RiskLevel.low)
    is_watchlisted = Column(Boolean, default=False)
    kyc_status = Column(Enum(KYCStatus, name="kyc_status_enum"), default=KYCStatus.pending)
    # SQLAlchemy reserves the attribute name `metadata`, so we keep the DB column name `metadata`
    # while exposing it as `metadata_json` in Python.
    metadata_json = Column("metadata", JSON)
    created_at = Column(DateTime(timezone=True), default=datetime.datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
