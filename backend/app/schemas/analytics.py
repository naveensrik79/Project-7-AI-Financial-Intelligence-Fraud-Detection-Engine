from datetime import date
from typing import List, Optional
from pydantic import BaseModel, Field

class DashboardOverview(BaseModel):
    transactions_today: int
    transactions_week: int
    transactions_month: int
    fraud_rate: float
    alert_count: int
    avg_fraud_score: float
    top_risk_entities: List[dict]

class FraudTrendDataPoint(BaseModel):
    timestamp: str
    fraud_count: int
    legitimate_count: int

class TransactionVolumeData(BaseModel):
    by_channel: dict
    by_status: dict

class GeographicHeatmapPoint(BaseModel):
    country_code: str
    transaction_count: int
    fraud_count: int

class ModelPerformanceMetric(BaseModel):
    model_name: str
    accuracy: float
    precision: float
    recall: float
    f1_score: float

class RuleEffectiveness(BaseModel):
    rule_name: str
    hit_count: int
    false_positive_rate: float

class ReportRequest(BaseModel):
    metrics: List[str]
    start_date: str
    end_date: str
    filters: Optional[dict] = None
    format: str = Field(default="csv") # csv or pdf

class EmailReportRequest(BaseModel):
    recipient_email: str
    filename: str
    content_type: str
    base64_content: str

class ScheduledReportTask(BaseModel):
    frequency: str # daily, weekly, monthly
    email_recipients: List[str]
    report_config: ReportRequest

class ScheduledReportResponse(BaseModel):
    id: str
    frequency: str
    email_recipients: List[str]
    status: str
    created_at: str

class LocalOpenRequest(BaseModel):
    filename: str
    base64_content: str
    content_type: str
