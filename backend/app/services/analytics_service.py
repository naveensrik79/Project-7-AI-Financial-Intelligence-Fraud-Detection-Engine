from typing import List
import random
from datetime import datetime, timedelta

from app.schemas.analytics import (
    DashboardOverview,
    FraudTrendDataPoint,
    TransactionVolumeData,
    GeographicHeatmapPoint,
    ModelPerformanceMetric,
    RuleEffectiveness,
    ReportRequest,
    EmailReportRequest,
    ScheduledReportTask
)

class AnalyticsService:
    @staticmethod
    def get_dashboard_overview() -> DashboardOverview:
        return DashboardOverview(
            transactions_today=15420,
            transactions_week=102450,
            transactions_month=450320,
            fraud_rate=0.012,
            alert_count=342,
            avg_fraud_score=0.15,
            top_risk_entities=[
                {"id": "ent-1", "name": "Global Traders LLC", "risk_score": 0.92},
                {"id": "ent-2", "name": "John Doe", "risk_score": 0.88},
                {"id": "ent-3", "name": "Tech Corp Payments", "risk_score": 0.85},
            ]
        )

    @staticmethod
    def get_fraud_trends(period: str) -> List[FraudTrendDataPoint]:
        # Mocking data based on period
        points = []
        now = datetime.now()
        
        if period == "hourly":
            for i in range(24):
                time = (now - timedelta(hours=23-i)).strftime("%H:00")
                points.append(FraudTrendDataPoint(
                    timestamp=time,
                    fraud_count=random.randint(5, 50),
                    legitimate_count=random.randint(500, 2000)
                ))
        elif period == "weekly":
            for i in range(7):
                time = (now - timedelta(days=6-i)).strftime("%A")
                points.append(FraudTrendDataPoint(
                    timestamp=time,
                    fraud_count=random.randint(100, 300),
                    legitimate_count=random.randint(10000, 15000)
                ))
        else: # daily/monthly etc default
            for i in range(30):
                time = (now - timedelta(days=29-i)).strftime("%Y-%m-%d")
                points.append(FraudTrendDataPoint(
                    timestamp=time,
                    fraud_count=random.randint(50, 200),
                    legitimate_count=random.randint(5000, 10000)
                ))
        return points

    @staticmethod
    def get_transaction_volume() -> TransactionVolumeData:
        return TransactionVolumeData(
            by_channel={
                "online": 45000,
                "pos": 30000,
                "mobile": 25000,
                "atm": 5000
            },
            by_status={
                "completed": 100000,
                "pending": 2500,
                "failed": 1500,
                "blocked": 1000
            }
        )

    @staticmethod
    def get_geographic_heatmap() -> List[GeographicHeatmapPoint]:
        return [
            GeographicHeatmapPoint(country_code="US", transaction_count=50000, fraud_count=500),
            GeographicHeatmapPoint(country_code="GB", transaction_count=20000, fraud_count=300),
            GeographicHeatmapPoint(country_code="DE", transaction_count=15000, fraud_count=100),
            GeographicHeatmapPoint(country_code="SG", transaction_count=10000, fraud_count=250),
            GeographicHeatmapPoint(country_code="BR", transaction_count=5000, fraud_count=400),
        ]

    @staticmethod
    def get_model_performance() -> List[ModelPerformanceMetric]:
        return [
            ModelPerformanceMetric(model_name="XGBoost Classifier v2", accuracy=0.98, precision=0.85, recall=0.89, f1_score=0.87),
            ModelPerformanceMetric(model_name="Isolation Forest Anomaly", accuracy=0.95, precision=0.75, recall=0.80, f1_score=0.77),
            ModelPerformanceMetric(model_name="Neural Net Tx Scorer", accuracy=0.97, precision=0.82, recall=0.85, f1_score=0.83),
        ]

    @staticmethod
    def get_rule_effectiveness() -> List[RuleEffectiveness]:
        return [
            RuleEffectiveness(rule_name="High Velocity Transfer", hit_count=1200, false_positive_rate=0.05),
            RuleEffectiveness(rule_name="New Device High Amount", hit_count=850, false_positive_rate=0.12),
            RuleEffectiveness(rule_name="Known Bad IP", hit_count=3400, false_positive_rate=0.01),
            RuleEffectiveness(rule_name="Multiple Accounts Same IP", hit_count=450, false_positive_rate=0.25),
        ]

    @staticmethod
    def generate_report(request: ReportRequest) -> dict:
        # returns a mock url or base64
        return {
            "status": "success",
            "message": f"Report generated in {request.format} format.",
            "download_url": f"https://mock-storage.azure.com/reports/report_{datetime.now().timestamp()}.{request.format}"
        }

    _scheduled_reports = []

    @staticmethod
    def schedule_report(task: ScheduledReportTask) -> dict:
        report_id = f"task-{random.randint(1000, 9999)}"
        record = {
            "id": report_id,
            "frequency": task.frequency,
            "email_recipients": task.email_recipients,
            "status": "active",
            "created_at": datetime.now().isoformat()
        }
        AnalyticsService._scheduled_reports.append(record)
        return {
            "status": "scheduled",
            "message": f"Report scheduled for {task.frequency} delivery to {len(task.email_recipients)} recipients.",
            "task_id": report_id
        }

    @staticmethod
    def get_scheduled_reports() -> List[dict]:
        return AnalyticsService._scheduled_reports

    @staticmethod
    def email_report(request: EmailReportRequest) -> dict:
        from app.services.email_service import EmailService
        return EmailService.send_report(
            recipient_email=request.recipient_email,
            filename=request.filename,
            content_type=request.content_type,
            base64_content=request.base64_content
        )
