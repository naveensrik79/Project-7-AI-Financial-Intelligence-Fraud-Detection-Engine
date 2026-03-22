from datetime import date
from typing import List, Optional
from pydantic import BaseModel, Field

class DashboardOverview(BaseModel):
    transactions_today: int
    transactions_week: int
    transactions_month: int
    fraud_rate: float
    alert_count: int
    alert_count_by_status: dict[str, int] = {}
    avg_fraud_score: float
    top_risk_entities: List[dict]

class FraudTrendDataPoint(BaseModel):
    timestamp: str
    fraud_count: int
    legitimate_count: int
    fraud_rate: float | None = None

class TransactionVolumeData(BaseModel):
    by_channel: dict
    by_status: dict


class TransactionVolumeTrendPoint(BaseModel):
    timestamp: str
    by_channel: dict[str, int] = {}
    by_status: dict[str, int] = {}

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
    auc_roc: float | None = None
    auc_pr: float | None = None


class ModelPerformanceTrendPoint(BaseModel):
    model_name: str
    timestamp: str
    accuracy: float | None = None
    precision: float | None = None
    recall: float | None = None
    f1_score: float | None = None
    auc_roc: float | None = None
    auc_pr: float | None = None

class RuleEffectiveness(BaseModel):
    rule_name: str
    hit_count: int
    false_positive_rate: float
    hit_rate: float | None = None
    catch_rate: float | None = None


class FraudPatternAnalysis(BaseModel):
    pattern_type: str
    count: int
    growth_ratio: float | None = None
    period_label: str | None = None

class ReportRequest(BaseModel):
    metrics: List[str]
    start_date: str
    end_date: str
    filters: Optional[dict] = None
    # Which analytics sections to include in the generated report.
    # Frontend may pass multiple sections to produce a combined report.
    report_types: Optional[List[str]] = None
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
