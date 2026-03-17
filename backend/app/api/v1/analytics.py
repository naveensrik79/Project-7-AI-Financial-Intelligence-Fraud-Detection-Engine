from fastapi import APIRouter, Depends, Query
from typing import List
from app.schemas.analytics import (
    DashboardOverview,
    FraudTrendDataPoint,
    TransactionVolumeData,
    GeographicHeatmapPoint,
    ModelPerformanceMetric,
    RuleEffectiveness,
    ReportRequest,
    EmailReportRequest,
    ScheduledReportTask,
    ScheduledReportResponse,
    LocalOpenRequest
)
from app.services.analytics_service import AnalyticsService

router = APIRouter()

@router.get("/overview", response_model=DashboardOverview)
def get_dashboard_overview():
    return AnalyticsService.get_dashboard_overview()

@router.get("/fraud-trends", response_model=List[FraudTrendDataPoint])
def get_fraud_trends(period: str = Query("daily", description="hourly, daily, weekly, monthly")):
    return AnalyticsService.get_fraud_trends(period)

@router.get("/transaction-volume", response_model=TransactionVolumeData)
def get_transaction_volume():
    return AnalyticsService.get_transaction_volume()

@router.get("/geographic", response_model=List[GeographicHeatmapPoint])
def get_geographic_heatmap():
    return AnalyticsService.get_geographic_heatmap()

@router.get("/model-performance", response_model=List[ModelPerformanceMetric])
def get_model_performance():
    return AnalyticsService.get_model_performance()

@router.get("/rule-effectiveness", response_model=List[RuleEffectiveness])
def get_rule_effectiveness():
    return AnalyticsService.get_rule_effectiveness()

@router.post("/reports/generate")
def generate_report(request: ReportRequest):
    return AnalyticsService.generate_report(request)

@router.post("/reports/schedule")
def schedule_report(task: ScheduledReportTask):
    return AnalyticsService.schedule_report(task)

@router.get("/reports/schedule", response_model=List[ScheduledReportResponse])
def get_scheduled_reports():
    return AnalyticsService.get_scheduled_reports()

@router.post("/reports/email")
def email_report(request: EmailReportRequest):
    return AnalyticsService.email_report(request)

@router.post("/reports/local_open")
def local_open_file(request: LocalOpenRequest):
    import base64
    import os
    try:
        downloads_dir = os.path.join(os.path.expanduser('~'), 'Downloads', 'FinShieldReports')
        os.makedirs(downloads_dir, exist_ok=True)
        file_path = os.path.join(downloads_dir, request.filename)
        
        with open(file_path, "wb") as f:
            f.write(base64.b64decode(request.base64_content))
            
        import platform
        import subprocess
        # Natively pop open the file on the user's OS
        if platform.system() == 'Darwin':
            subprocess.call(('open', file_path))
        elif platform.system() == 'Windows':
            os.startfile(file_path)
        else:
            subprocess.call(('xdg-open', file_path))
        return {"success": True, "message": f"Successfully saved to Downloads and opened."}
    except Exception as e:
        return {"success": False, "message": str(e)}
