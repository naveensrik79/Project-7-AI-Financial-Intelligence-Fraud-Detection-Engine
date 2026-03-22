import base64
import io
import logging
from typing import Any, List

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.access_control import ensure_analytics_read, ensure_analytics_write
from app.db.database import get_db
from app.models.entity import Entity
from app.models.user import User, UserRole
from app.schemas.analytics import (
    DashboardOverview,
    EmailReportRequest,
    FraudPatternAnalysis,
    FraudTrendDataPoint,
    GeographicHeatmapPoint,
    LocalOpenRequest,
    ModelPerformanceMetric,
    ModelPerformanceTrendPoint,
    ReportRequest,
    RuleEffectiveness,
    ScheduledReportResponse,
    ScheduledReportTask,
    TransactionVolumeData,
    TransactionVolumeTrendPoint,
)
from app.services.analytics_service import AnalyticsService
from app.streaming.websocket_manager import sio

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/overview", response_model=DashboardOverview)
async def get_dashboard_overview(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        overview = await AnalyticsService.get_dashboard_overview(session)
        try:
            await sio.emit("metrics_update", overview.model_dump() if hasattr(overview, "model_dump") else dict(overview), namespace="/dashboard")
        except Exception:
            pass
        return overview
    except Exception as e:
        logger.error("Error fetching dashboard overview: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch dashboard overview data.")


@router.get("/fraud-trends", response_model=List[FraudTrendDataPoint])
async def get_fraud_trends(
    period: str = Query("daily", description="hourly, daily, weekly, monthly"),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        return await AnalyticsService.get_fraud_trends(session, period)
    except Exception as e:
        logger.error("Error fetching fraud trends: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch fraud trend data.")


@router.get("/transaction-volume", response_model=TransactionVolumeData)
async def get_transaction_volume(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        return await AnalyticsService.get_transaction_volume(session)
    except Exception as e:
        logger.error("Error fetching transaction volumes: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch transaction volume data.")


@router.get("/transaction-volume-trend", response_model=List[TransactionVolumeTrendPoint])
async def get_transaction_volume_trend(
    period: str = Query("daily", description="hourly, daily, weekly, monthly"),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        return await AnalyticsService.get_transaction_volume_trend(session, period=period)
    except Exception as e:
        logger.error("Error fetching transaction volume trend: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch transaction volume trend data.")


@router.get("/geographic", response_model=List[GeographicHeatmapPoint])
async def get_geographic_heatmap(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        return await AnalyticsService.get_geographic_heatmap(session)
    except Exception as e:
        logger.error("Error fetching geographic heatmap: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch geographic heatmap data.")


@router.get("/risk-distribution")
async def get_risk_distribution(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    """
    Compatibility endpoint used by some frontend dashboards.
    """
    ensure_analytics_read(principal)
    try:
        rows = await session.execute(
            select(Entity.risk_level, func.count(Entity.id)).group_by(Entity.risk_level)
        )
        out = {"low": 0, "medium": 0, "high": 0, "critical": 0}
        for lvl, cnt in rows.all():
            out[str(getattr(lvl, "value", lvl))] = int(cnt or 0)
        return out
    except Exception as e:
        logger.error("Error fetching analytics risk distribution: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch risk distribution data.")


@router.get("/model-performance", response_model=List[ModelPerformanceMetric])
async def get_model_performance(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        return await AnalyticsService.get_model_performance(session)
    except Exception as e:
        logger.error("Error fetching model performance: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch model performance metrics.")


@router.get("/rule-effectiveness", response_model=List[RuleEffectiveness])
async def get_rule_effectiveness(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        return await AnalyticsService.get_rule_effectiveness(session)
    except Exception as e:
        logger.error("Error fetching rule effectiveness: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch rule effectiveness details.")


@router.get("/top-fraud-patterns", response_model=List[FraudPatternAnalysis])
async def get_top_fraud_patterns(
    start_date: str | None = Query(None, description="ISO date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="ISO date (YYYY-MM-DD)"),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        return await AnalyticsService.get_top_fraud_patterns(
            session,
            start_dt=AnalyticsService._parse_date_or_default(start_date),
            end_dt=AnalyticsService._parse_date_or_default(end_date, is_end=True),
        )
    except Exception as e:
        logger.error("Error fetching top fraud patterns: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch top fraud patterns.")


@router.get("/model-performance-trend", response_model=List[ModelPerformanceTrendPoint])
async def get_model_performance_trend(
    days: int = Query(30, ge=1, le=365),
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        return await AnalyticsService.get_model_performance_trend(session, days=days)
    except Exception as e:
        logger.error("Error fetching model performance trend: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch model performance trend.")


@router.post("/reports/generate")
async def generate_report(
    request: ReportRequest,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_write(principal)
    try:
        return await AnalyticsService.generate_report(session, request)
    except Exception as e:
        logger.error("Error generating report: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to generate the requested report.")


@router.post("/reports/schedule")
async def schedule_report(
    task: ScheduledReportTask,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_write(principal)
    try:
        created_by = (
            principal.get("user_id")
            or principal.get("id")
            or principal.get("sub")
        )
        if not created_by:
            principal_email = principal.get("email")
            if principal_email:
                user = await session.scalar(select(User).where(User.email == str(principal_email)))
                if user:
                    created_by = str(user.id)
        if not created_by:
            admin_user = await session.scalar(select(User).where(User.role == UserRole.admin).limit(1))
            if admin_user:
                created_by = str(admin_user.id)
        return await AnalyticsService.schedule_report(session, task, created_by=str(created_by) if created_by else None)
    except Exception as e:
        logger.error("Error scheduling report: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to schedule the specific report task.")


@router.get("/reports/schedule", response_model=List[ScheduledReportResponse])
async def get_scheduled_reports(
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    try:
        return await AnalyticsService.get_scheduled_reports(session)
    except Exception as e:
        logger.error("Error fetching scheduled reports list: %s", str(e))
        raise HTTPException(status_code=500, detail="Failed to list scheduled reports.")


@router.post("/reports/email")
async def email_report(
    request: EmailReportRequest,
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_write(principal)
    try:
        res = AnalyticsService.email_report(request)
        if not res.get("success"):
            raise HTTPException(status_code=500, detail=res.get("message", "Email dispatch failed"))
        return res
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Unhandled error in email_report endpoint: %s", str(e))
        raise HTTPException(status_code=500, detail="Internal server error attempting to dispatch email.")


@router.post("/reports/local_open")
async def local_open_file(
    request: LocalOpenRequest,
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_write(principal)
    import base64
    import os
    import platform
    import subprocess

    try:
        downloads_dir = os.path.join(os.path.expanduser("~"), "Downloads", "FinShieldReports")
        os.makedirs(downloads_dir, exist_ok=True)
        file_path = os.path.join(downloads_dir, request.filename)

        with open(file_path, "wb") as f:
            f.write(base64.b64decode(request.base64_content))

        if platform.system() == "Darwin":
            subprocess.call(("open", file_path))
        elif platform.system() == "Windows":
            os.startfile(file_path)
        else:
            subprocess.call(("xdg-open", file_path))
        return {"success": True, "message": "Successfully saved to Downloads and opened."}
    except Exception as e:
        return {"success": False, "message": str(e)}


@router.get("/reports/{id}/download")
async def download_report(
    id: str,
    session: AsyncSession = Depends(get_db),
    principal: dict[str, Any] = Depends(get_current_principal),
):
    ensure_analytics_read(principal)
    from app.models.scheduled_report import ScheduledReportExecution, ScheduledReportTask, ReportFormat

    # Try to find a completed execution for the given report ID.
    # The id may refer to either a ScheduledReportExecution.id or a ScheduledReportTask.id.
    execution = await session.scalar(
        select(ScheduledReportExecution).where(ScheduledReportExecution.id == id)
    )

    if execution is None:
        # Try to find the latest completed execution for a scheduled report task.
        execution = await session.scalar(
            select(ScheduledReportExecution)
            .where(
                ScheduledReportExecution.scheduled_report_id == id,
                ScheduledReportExecution.status == "completed",
            )
            .order_by(ScheduledReportExecution.created_at.desc())
        )

    if execution is not None and execution.file_url:
        # If execution has stored base64 content in file_url field (local mode), decode and stream it.
        file_url = execution.file_url or ""
        fmt = execution.format.value if hasattr(execution.format, "value") else str(execution.format)
        content_type = "application/pdf" if fmt == "pdf" else "text/csv"
        filename = f"FinShield_Report_{str(execution.id)[:8]}.{fmt}"

        if file_url.startswith("data:"):
            # data URI: extract base64 payload
            try:
                b64_part = file_url.split(",", 1)[1]
                raw = base64.b64decode(b64_part)
            except Exception:
                raw = file_url.encode("utf-8")
        else:
            # Treat the file_url value as raw text/csv content for simple cases
            raw = file_url.encode("utf-8")

        return StreamingResponse(
            io.BytesIO(raw),
            media_type=content_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # No stored execution — re-generate on-the-fly using the scheduled report's configuration.
    task = await session.scalar(
        select(ScheduledReportTask).where(ScheduledReportTask.id == id)
    )

    if task is None:
        raise HTTPException(status_code=404, detail="Report not found")

    config = task.configuration or {}
    fmt = task.format.value if hasattr(task.format, "value") else str(task.format)
    report_type_val = task.report_type.value if hasattr(task.report_type, "value") else str(task.report_type)

    from app.schemas.analytics import ReportRequest
    req = ReportRequest(
        report_types=[report_type_val],
        format=fmt,
        start_date=config.get("start_date"),
        end_date=config.get("end_date"),
        metrics=config.get("metrics"),
        filters=config.get("filters"),
    )

    try:
        result = await AnalyticsService.generate_report(session, req)
    except Exception as exc:
        logger.error("Failed to regenerate report %s: %s", id, exc)
        raise HTTPException(status_code=500, detail="Failed to generate report data")

    b64_content = result.get("base64_content", "")
    filename = result.get("filename", f"FinShield_Report_{id[:8]}.{fmt}")
    content_type = result.get("content_type", "text/csv")

    try:
        raw = base64.b64decode(b64_content)
    except Exception:
        raw = b64_content.encode("utf-8")

    return StreamingResponse(
        io.BytesIO(raw),
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
