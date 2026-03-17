from fastapi import APIRouter, Depends, Query, HTTPException
import logging

logger = logging.getLogger(__name__)
from sqlalchemy.ext.asyncio import AsyncSession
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
from app.db.database import get_db

router = APIRouter()

@router.get("/overview", response_model=DashboardOverview)
async def get_dashboard_overview(session: AsyncSession = Depends(get_db)):
    try:
        return await AnalyticsService.get_dashboard_overview(session)
    except Exception as e:
        logger.error(f"Error fetching dashboard overview: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to fetch dashboard overview data.")

@router.get("/fraud-trends", response_model=List[FraudTrendDataPoint])
async def get_fraud_trends(period: str = Query("daily", description="hourly, daily, weekly, monthly"), session: AsyncSession = Depends(get_db)):
    try:
        return await AnalyticsService.get_fraud_trends(session, period)
    except Exception as e:
        logger.error(f"Error fetching fraud trends: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to fetch fraud trend data.")

@router.get("/transaction-volume", response_model=TransactionVolumeData)
async def get_transaction_volume(session: AsyncSession = Depends(get_db)):
    try:
        return await AnalyticsService.get_transaction_volume(session)
    except Exception as e:
        logger.error(f"Error fetching transaction volumes: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to fetch transaction volume data.")

@router.get("/geographic", response_model=List[GeographicHeatmapPoint])
async def get_geographic_heatmap(session: AsyncSession = Depends(get_db)):
    try:
        return await AnalyticsService.get_geographic_heatmap(session)
    except Exception as e:
        logger.error(f"Error fetching geographic heatmap: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to fetch geographic heatmap data.")

@router.get("/model-performance", response_model=List[ModelPerformanceMetric])
async def get_model_performance(session: AsyncSession = Depends(get_db)):
    try:
        return await AnalyticsService.get_model_performance(session)
    except Exception as e:
        logger.error(f"Error fetching model performance: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to fetch model performance metrics.")

@router.get("/rule-effectiveness", response_model=List[RuleEffectiveness])
async def get_rule_effectiveness(session: AsyncSession = Depends(get_db)):
    try:
        return await AnalyticsService.get_rule_effectiveness(session)
    except Exception as e:
        logger.error(f"Error fetching rule effectiveness: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to fetch rule effectiveness details.")

@router.post("/reports/generate")
async def generate_report(request: ReportRequest, session: AsyncSession = Depends(get_db)):
    try:
        return await AnalyticsService.generate_report(session, request)
    except Exception as e:
        logger.error(f"Error generating report: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to generate the requested report.")

@router.post("/reports/schedule")
async def schedule_report(task: ScheduledReportTask, session: AsyncSession = Depends(get_db)):
    try:
        return await AnalyticsService.schedule_report(session, task)
    except Exception as e:
        logger.error(f"Error scheduling report: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to schedule the specific report task.")

@router.get("/reports/schedule", response_model=List[ScheduledReportResponse])
async def get_scheduled_reports(session: AsyncSession = Depends(get_db)):
    try:
        return await AnalyticsService.get_scheduled_reports(session)
    except Exception as e:
        logger.error(f"Error fetching scheduled reports list: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to list scheduled reports.")

@router.post("/reports/email")
def email_report(request: EmailReportRequest):
    try:
        res = AnalyticsService.email_report(request)
        if not res.get("success"):
            raise HTTPException(status_code=500, detail=res.get("message", "Email dispatch failed"))
        return res
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unhandled error in email_report endpoint: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error attempting to dispatch email.")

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
