from sqlalchemy import Column, String, Enum, DateTime, Boolean, JSON, ForeignKey, Integer, Text, Uuid
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import relationship
import uuid
import datetime
import enum
from ..db.database import Base

class ReportType(str, enum.Enum):
    dashboard_summary = "dashboard_summary"
    fraud_trends = "fraud_trends"
    rule_effectiveness = "rule_effectiveness"
    transaction_volume = "transaction_volume"
    geography = "geography"
    custom = "custom"

class ReportFormat(str, enum.Enum):
    csv = "csv"
    pdf = "pdf"

class ReportFrequency(str, enum.Enum):
    daily = "daily"
    weekly = "weekly"
    monthly = "monthly"

class ExecutionStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    completed = "completed"
    failed = "failed"

class ScheduledReportTask(Base):
    __tablename__ = "scheduled_reports"
    
    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    created_by = Column(Uuid(as_uuid=True), nullable=True) # Optional for now
    
    report_type = Column(Enum(ReportType, name="reporttype"), nullable=False)
    configuration = Column(JSON, nullable=False)
    format = Column(Enum(ReportFormat, name="reportformat"), nullable=False)
    frequency = Column(Enum(ReportFrequency, name="reportfrequency"), nullable=False)
    recipients = Column(ARRAY(String))
    
    is_active = Column(Boolean, default=True)
    last_run_at = Column(DateTime(timezone=True))
    next_run_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), default=datetime.datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

class ScheduledReportExecution(Base):
    __tablename__ = "report_executions"
    
    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scheduled_report_id = Column(Uuid(as_uuid=True), ForeignKey("scheduled_reports.id"))
    executed_by = Column(Uuid(as_uuid=True), nullable=True)
    
    format = Column(Enum(ReportFormat, name="reportformat"), nullable=False)
    status = Column(Enum(ExecutionStatus, name="executionstatus"), nullable=False)
    
    file_url = Column(String(1024))
    execution_time_ms = Column(Integer)
    error_message = Column(Text)
    created_at = Column(DateTime(timezone=True), default=datetime.datetime.utcnow)
    
    scheduled_report = relationship("ScheduledReportTask")
