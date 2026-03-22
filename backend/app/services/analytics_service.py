from typing import List, Dict, Any, Tuple, Iterable
import base64
import random
from datetime import datetime, timedelta, timezone
import asyncio
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, case, desc, and_, or_

from app.schemas.analytics import (
    DashboardOverview,
    FraudTrendDataPoint,
    TransactionVolumeData,
    GeographicHeatmapPoint,
    ModelPerformanceMetric,
    ModelPerformanceTrendPoint,
    RuleEffectiveness,
    FraudPatternAnalysis,
    ReportRequest,
    EmailReportRequest,
    ScheduledReportTask as ScheduledReportTaskSchema
)
from app.models.transaction import Transaction, TransactionStatus, Channel
from app.models.fraud_alert import FraudAlert
from app.models.entity import Entity
from app.models.ml_model import MLModel
from app.models.rule_performance_daily import RulePerformanceDaily
from app.models.model_training_run import ModelTrainingRun
from app.models.scheduled_report import (
    ScheduledReportTask,
    ScheduledReportExecution,
    ReportType,
    ReportFormat,
    ReportFrequency,
    ExecutionStatus,
)
from app.db.database import AsyncSessionLocal

# Human-readable titles for PDF/CSV section headings (combined reports).
_REPORT_SECTION_TITLES: dict[str, str] = {
    "dashboard_summary": "Dashboard Summary",
    "fraud_trends": "Fraud Trends",
    "transaction_volume": "Transaction Volume",
    "geography": "Geographic Heatmap",
    "rule_effectiveness": "Rule Effectiveness",
    "model_performance": "Model Performance",
    "pattern_analysis": "Top Fraud Patterns",
    "top_fraud_patterns": "Top Fraud Patterns",
}


def _report_section_display_name(section_key: str) -> str:
    return _REPORT_SECTION_TITLES.get(
        section_key, section_key.replace("_", " ").title()
    )


def _build_multipage_pdf(report_lines: list[str], *, lines_per_page: int = 45, text_lead: int = 11, font_size: int = 9) -> bytes:
    """Build a minimal multi-page PDF so combined reports are not truncated."""

    def _pdf_escape(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    chunks: list[list[str]] = []
    if not report_lines:
        chunks = [[""]]
    else:
        for i in range(0, len(report_lines), lines_per_page):
            chunks.append(report_lines[i : i + lines_per_page])

    stream_bodies: list[bytes] = []
    for chunk in chunks:
        content_cmds: list[str] = ["BT", f"/F1 {font_size} Tf", "72 720 Td"]
        for line in chunk:
            content_cmds.append(f"({_pdf_escape(line)}) Tj")
            content_cmds.append(f"0 -{text_lead} Td")
        content_cmds.append("ET")
        stream_text = "\n".join(content_cmds) + "\n"
        stream_bodies.append(stream_text.encode("latin1", errors="ignore"))

    objects: list[bytes] = []
    # 1: Catalog
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    # 2: Pages (Kids filled after we know page object ids)
    page_object_ids = [4 + i * 2 for i in range(len(chunks))]
    kids_refs = b" ".join([f"{pid} 0 R".encode("ascii") for pid in page_object_ids])
    objects.append(
        b"<< /Type /Pages /Kids [ "
        + kids_refs
        + b" ] /Count "
        + str(len(chunks)).encode("ascii")
        + b" >>"
    )
    # 3: Font
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for idx, stream_bytes in enumerate(stream_bodies):
        page_id = page_object_ids[idx]
        content_id = page_id + 1
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents "
            + str(content_id).encode("ascii")
            + b" 0 R >>"
        )
        objects.append(
            b"<< /Length "
            + str(len(stream_bytes)).encode("ascii")
            + b" >>\nstream\n"
            + stream_bytes
            + b"\nendstream"
        )

    pdf = bytearray()
    pdf.extend(b"%PDF-1.4\n")
    offsets: list[int] = []
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{idx} 0 obj\n".encode("latin1"))
        pdf.extend(body)
        pdf.extend(b"\nendobj\n")

    xref_pos = len(pdf)
    obj_count = len(objects)
    pdf.extend(f"xref\n0 {obj_count + 1}\n".encode("latin1"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin1"))
    pdf.extend(
        f"trailer\n<< /Size {obj_count + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode("latin1")
    )
    return bytes(pdf)


class AnalyticsService:
    @staticmethod
    def _parse_date_or_default(value: str | None, *, is_end: bool = False) -> datetime:
        """
        Parse YYYY-MM-DD into timezone-aware datetimes. If value is missing/'auto',
        fall back to a sensible default range.
        """
        now = datetime.now(timezone.utc)
        if not value or str(value).strip().lower() in {"auto", "none"}:
            return now if is_end else (now - timedelta(days=30))

        v = str(value).strip()
        try:
            # Expected format: YYYY-MM-DD
            d = datetime.fromisoformat(v).date()
        except ValueError:
            # If the caller already passed an ISO datetime string, attempt direct parse.
            dt = datetime.fromisoformat(v)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt

        if is_end:
            return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)
        return datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=timezone.utc)

    @staticmethod
    async def get_dashboard_overview(session: AsyncSession) -> DashboardOverview:
        now = datetime.now(timezone.utc)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = today_start - timedelta(days=today_start.weekday())
        month_start = today_start.replace(day=1)

        tx_today = await session.scalar(select(func.count(Transaction.id)).where(Transaction.created_at >= today_start))
        tx_week = await session.scalar(select(func.count(Transaction.id)).where(Transaction.created_at >= week_start))
        tx_month = await session.scalar(select(func.count(Transaction.id)).where(Transaction.created_at >= month_start))

        total_tx_month = tx_month or 1
        fraud_tx_month = await session.scalar(
            select(func.count(Transaction.id))
            .where(
                and_(
                    Transaction.created_at >= month_start,
                    Transaction.status == TransactionStatus.flagged
                )
            )
        )
        fraud_rate = fraud_tx_month / total_tx_month

        # Alerts within current month (for stable dashboard counts).
        alert_rows = await session.execute(
            select(FraudAlert.status, func.count(FraudAlert.id))
            .where(FraudAlert.created_at >= month_start)
            .group_by(FraudAlert.status)
        )
        alert_count_by_status: dict[str, int] = {}
        total_alerts = 0
        for s, cnt in alert_rows:
            key = getattr(s, "value", s)
            v = int(cnt or 0)
            alert_count_by_status[str(key)] = v
            total_alerts += v

        avg_score = await session.scalar(select(func.avg(Transaction.fraud_score)))
        
        top_entities = await session.execute(
            select(Entity.external_id, Entity.name, Entity.risk_score)
            .order_by(desc(Entity.risk_score))
            .limit(3)
        )
        
        top_risk_entities = [
            {"id": e.external_id, "name": e.name, "risk_score": float(e.risk_score)}
            for e in top_entities
        ]

        return DashboardOverview(
            transactions_today=tx_today or 0,
            transactions_week=tx_week or 0,
            transactions_month=tx_month or 0,
            fraud_rate=float(fraud_rate) if fraud_rate else 0.0,
            alert_count=total_alerts or 0,
            alert_count_by_status=alert_count_by_status,
            avg_fraud_score=float(avg_score) if avg_score else 0.0,
            top_risk_entities=top_risk_entities
        )

    @staticmethod
    async def get_fraud_trends(session: AsyncSession, period: str) -> List[FraudTrendDataPoint]:
        points = []
        now = datetime.now(timezone.utc)
        
        if period == "hourly":
            start_time = now - timedelta(hours=24)
            query = select(
                func.date_trunc("hour", Transaction.created_at).label("bucket"),
                func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label("fraud"),
                func.sum(case((Transaction.status != TransactionStatus.flagged, 1), else_=0)).label("legit"),
            ).where(Transaction.created_at >= start_time).group_by("bucket").order_by("bucket")
            
            result = await session.execute(query)
            for row in result:
                if row.bucket:
                    fraud_count = int(row.fraud or 0)
                    legit_count = int(row.legit or 0)
                    denom = fraud_count + legit_count
                    fraud_rate = (fraud_count / denom) if denom else 0.0
                    points.append(
                        FraudTrendDataPoint(
                            timestamp=row.bucket.strftime("%m-%d %H:%M"),
                            fraud_count=fraud_count,
                            legitimate_count=legit_count,
                            fraud_rate=float(fraud_rate),
                        )
                    )
        elif period == "weekly":
            start_time = now - timedelta(days=7)
            query = select(
                func.date_trunc("day", Transaction.created_at).label("bucket"),
                func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label("fraud"),
                func.sum(case((Transaction.status != TransactionStatus.flagged, 1), else_=0)).label("legit"),
            ).where(Transaction.created_at >= start_time).group_by("bucket").order_by("bucket")
            
            result = await session.execute(query)
            for row in result:
                if row.bucket:
                    fraud_count = int(row.fraud or 0)
                    legit_count = int(row.legit or 0)
                    denom = fraud_count + legit_count
                    fraud_rate = (fraud_count / denom) if denom else 0.0
                    points.append(
                        FraudTrendDataPoint(
                            timestamp=row.bucket.strftime("%A"),
                            fraud_count=fraud_count,
                            legitimate_count=legit_count,
                            fraud_rate=float(fraud_rate),
                        )
                    )
        elif period == "monthly":
            start_time = now - timedelta(days=180)
            query = select(
                func.date_trunc("month", Transaction.created_at).label("bucket"),
                func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label("fraud"),
                func.sum(case((Transaction.status != TransactionStatus.flagged, 1), else_=0)).label("legit"),
            ).where(Transaction.created_at >= start_time).group_by("bucket").order_by("bucket")
            
            result = await session.execute(query)
            for row in result:
                if row.bucket:
                    fraud_count = int(row.fraud or 0)
                    legit_count = int(row.legit or 0)
                    denom = fraud_count + legit_count
                    fraud_rate = (fraud_count / denom) if denom else 0.0
                    points.append(
                        FraudTrendDataPoint(
                            timestamp=row.bucket.strftime("%Y-%m"),
                            fraud_count=fraud_count,
                            legitimate_count=legit_count,
                            fraud_rate=float(fraud_rate),
                        )
                    )
        else:
            # Daily (default).
            start_time = now - timedelta(days=30)
            query = select(
                func.date_trunc("day", Transaction.created_at).label("bucket"),
                func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label("fraud"),
                func.sum(case((Transaction.status != TransactionStatus.flagged, 1), else_=0)).label("legit"),
            ).where(Transaction.created_at >= start_time).group_by("bucket").order_by("bucket")
            
            result = await session.execute(query)
            for row in result:
                if row.bucket:
                    fraud_count = int(row.fraud or 0)
                    legit_count = int(row.legit or 0)
                    denom = fraud_count + legit_count
                    fraud_rate = (fraud_count / denom) if denom else 0.0
                    points.append(
                        FraudTrendDataPoint(
                            timestamp=row.bucket.strftime("%Y-%m-%d"),
                            fraud_count=fraud_count,
                            legitimate_count=legit_count,
                            fraud_rate=float(fraud_rate),
                        )
                    )
                
        if not points:
            # Fallback if no records found or parsing error
            points.append(FraudTrendDataPoint(timestamp="No Data", fraud_count=0, legitimate_count=0, fraud_rate=0.0))
            
        return points

    @staticmethod
    async def get_transaction_volume(session: AsyncSession) -> TransactionVolumeData:
        channels = await session.execute(
            select(Transaction.channel, func.count(Transaction.id))
            .group_by(Transaction.channel)
        )
        by_channel = {getattr(c, "value", c): int(count or 0) for c, count in channels}
        
        statuses = await session.execute(
            select(Transaction.status, func.count(Transaction.id))
            .group_by(Transaction.status)
        )
        by_status = {getattr(s, "value", s): int(count or 0) for s, count in statuses}
        
        # Ensure all statuses exist for UI checks
        for ch in ["online", "pos", "mobile", "atm"]:
            if ch not in by_channel:
                by_channel[ch] = 0
                
        for st in ["completed", "pending", "failed", "blocked"]:
            if st not in by_status:
                by_status[st] = 0
                
        return TransactionVolumeData(
            by_channel=by_channel,
            by_status=by_status
        )

    @staticmethod
    async def get_transaction_volume_trend(
        session: AsyncSession,
        period: str = "daily",
    ) -> List["TransactionVolumeTrendPoint"]:
        from app.schemas.analytics import TransactionVolumeTrendPoint

        now = datetime.now(timezone.utc)
        if period == "hourly":
            start_dt = now - timedelta(hours=24)
            bucket_expr = func.date_trunc("hour", Transaction.created_at)
            label_fmt = "%m-%d %H:%M"
        elif period == "weekly":
            start_dt = now - timedelta(days=56)
            bucket_expr = func.date_trunc("week", Transaction.created_at)
            label_fmt = "%Y-%m-%d"
        elif period == "monthly":
            start_dt = now - timedelta(days=365)
            bucket_expr = func.date_trunc("month", Transaction.created_at)
            label_fmt = "%Y-%m"
        else:
            # daily default
            start_dt = now - timedelta(days=30)
            bucket_expr = func.date_trunc("day", Transaction.created_at)
            label_fmt = "%Y-%m-%d"

        channel_rows = await session.execute(
            select(
                bucket_expr.label("bucket"),
                Transaction.channel,
                func.count(Transaction.id).label("cnt"),
            )
            .where(Transaction.created_at >= start_dt)
            .group_by(bucket_expr, Transaction.channel)
            .order_by(bucket_expr)
        )

        status_rows = await session.execute(
            select(
                bucket_expr.label("bucket"),
                Transaction.status,
                func.count(Transaction.id).label("cnt"),
            )
            .where(Transaction.created_at >= start_dt)
            .group_by(bucket_expr, Transaction.status)
            .order_by(bucket_expr)
        )

        points_by_bucket: dict[datetime, TransactionVolumeTrendPoint] = {}

        def _ensure_point(b: datetime) -> TransactionVolumeTrendPoint:
            if b not in points_by_bucket:
                points_by_bucket[b] = TransactionVolumeTrendPoint(timestamp=b.strftime(label_fmt))
            return points_by_bucket[b]

        for row in channel_rows:
            b = row.bucket
            if not b:
                continue
            p = _ensure_point(b)
            ch = getattr(row.channel, "value", row.channel)
            p.by_channel[str(ch)] = int(row.cnt or 0)

        for row in status_rows:
            b = row.bucket
            if not b:
                continue
            p = _ensure_point(b)
            st = getattr(row.status, "value", row.status)
            p.by_status[str(st)] = int(row.cnt or 0)

        ordered = sorted(points_by_bucket.keys())
        return [points_by_bucket[b] for b in ordered]

    @staticmethod
    async def get_geographic_heatmap(session: AsyncSession) -> List[GeographicHeatmapPoint]:
        query = select(
            Entity.country_code,
            func.count(Transaction.id).label("total"),
            func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label('fraud')
        ).join(Transaction, Transaction.source_entity_id == Entity.id).where(Entity.country_code.isnot(None)).group_by(Entity.country_code)
        
        result = await session.execute(query)
        points = []
        for row in result:
            points.append(GeographicHeatmapPoint(
                country_code=row.country_code or "US", 
                transaction_count=row.total or 0, 
                fraud_count=row.fraud or 0
            ))
        
        if not points:
             return [
                GeographicHeatmapPoint(country_code="US", transaction_count=5000, fraud_count=50),
             ]
             
        return points

    @staticmethod
    async def get_model_performance(session: AsyncSession) -> List[ModelPerformanceMetric]:
        from app.models.ml_model import MLModelStatus

        rows = (await session.execute(
            select(MLModel).where(MLModel.status == MLModelStatus.active)
        )).scalars().all()

        # If nothing is promoted active yet, still surface latest models so dashboards/charts populate.
        if not rows:
            rows = (
                await session.execute(select(MLModel).order_by(MLModel.created_at.desc()).limit(12))
            ).scalars().all()

        models: list[ModelPerformanceMetric] = []
        for m in rows:
            metrics = m.metrics or {}
            models.append(
                ModelPerformanceMetric(
                    model_name=f"{m.name} {m.version}",
                    accuracy=float(metrics.get("accuracy") or 0.0),
                    precision=float(metrics.get("precision") or 0.0),
                    recall=float(metrics.get("recall") or 0.0),
                    f1_score=float(metrics.get("f1") or metrics.get("f1_score") or 0.0),
                    auc_roc=float(metrics.get("auc_roc") or metrics.get("auc-roc") or metrics.get("aucroc") or 0.0)
                    if metrics.get("auc_roc") is not None or metrics.get("auc-roc") is not None or metrics.get("aucroc") is not None
                    else None,
                    auc_pr=float(metrics.get("auc_pr") or metrics.get("auc-pr") or metrics.get("aucpr") or 0.0)
                    if metrics.get("auc_pr") is not None or metrics.get("auc-pr") is not None or metrics.get("aucpr") is not None
                    else None,
                )
            )

        if not models:
            return []

        return models

    @staticmethod
    async def get_rule_effectiveness(session: AsyncSession) -> List[RuleEffectiveness]:
        from app.models.rule import Rule

        # Default to last 30 days so the UI doesn't look stale.
        now = datetime.now(timezone.utc)
        start_dt = now - timedelta(days=30)

        rows = await session.execute(
            select(
                Rule.id.label("rule_id"),
                Rule.name.label("rule_name"),
                func.sum(RulePerformanceDaily.evaluations).label("evaluations"),
                func.sum(RulePerformanceDaily.hits).label("hits"),
                func.sum(RulePerformanceDaily.false_positives).label("false_positives"),
            )
            .join(Rule, Rule.id == RulePerformanceDaily.rule_id)
            .where(RulePerformanceDaily.day >= start_dt.date())
            .group_by(Rule.id, Rule.name)
            .order_by(desc(func.sum(RulePerformanceDaily.hits)))
            .limit(20)
        )

        rules: list[RuleEffectiveness] = []
        for row in rows:
            evaluations = int(row.evaluations or 0)
            hits = int(row.hits or 0)
            false_positives = int(row.false_positives or 0)

            denom = evaluations if evaluations > 0 else 0
            hit_rate = (hits / denom) if denom else None
            catch_rate = (hits / denom) if denom else None
            fpr = (false_positives / denom) if denom else 0.0

            rules.append(
                RuleEffectiveness(
                    rule_name=str(row.rule_name),
                    hit_count=hits,
                    false_positive_rate=float(fpr),
                    hit_rate=hit_rate,
                    catch_rate=catch_rate,
                )
            )

        # If rule-performance table is empty (e.g., early dev datasets),
        # fall back to the rule-level counters.
        if rules:
            return rules

        fallback_rows = (await session.execute(select(Rule).order_by(Rule.hit_count.desc()).limit(20))).scalars().all()
        fallback: list[RuleEffectiveness] = []
        for r in fallback_rows:
            fallback.append(
                RuleEffectiveness(
                    rule_name=r.name,
                    hit_count=int(r.hit_count or 0),
                    false_positive_rate=float(r.false_positive_rate or 0.0),
                    hit_rate=None,
                    catch_rate=None,
                )
            )
        return fallback

    @staticmethod
    async def get_top_fraud_patterns(
        session: AsyncSession, start_dt: datetime, end_dt: datetime, top_n: int = 10
    ) -> List[FraudPatternAnalysis]:
        # Patterns = most common fraud alert types.
        last_window_start = end_dt - timedelta(days=7)
        prev_window_start = end_dt - timedelta(days=14)

        full_counts = await session.execute(
            select(FraudAlert.alert_type, func.count(FraudAlert.id))
            .where(FraudAlert.created_at >= start_dt, FraudAlert.created_at <= end_dt)
            .group_by(FraudAlert.alert_type)
            .order_by(desc(func.count(FraudAlert.id)))
            .limit(top_n * 2)
        )

        last_counts = await session.execute(
            select(FraudAlert.alert_type, func.count(FraudAlert.id))
            .where(FraudAlert.created_at >= last_window_start, FraudAlert.created_at <= end_dt)
            .group_by(FraudAlert.alert_type)
        )

        prev_counts = await session.execute(
            select(FraudAlert.alert_type, func.count(FraudAlert.id))
            .where(FraudAlert.created_at >= prev_window_start, FraudAlert.created_at < last_window_start)
            .group_by(FraudAlert.alert_type)
        )

        def _map(rows_iter: Iterable[Tuple[Any, Any]]) -> dict[str, int]:
            out: dict[str, int] = {}
            for at, cnt in rows_iter:
                key = getattr(at, "value", at)
                out[str(key)] = int(cnt or 0)
            return out

        full_map = _map(full_counts)
        last_map = _map(last_counts)
        prev_map = _map(prev_counts)

        patterns: list[FraudPatternAnalysis] = []
        for pattern_type, count in sorted(full_map.items(), key=lambda kv: kv[1], reverse=True)[:top_n]:
            prev = prev_map.get(pattern_type, 0)
            last = last_map.get(pattern_type, 0)
            growth_ratio: float | None = None
            if prev == 0:
                growth_ratio = None if last == 0 else 1.0
            else:
                growth_ratio = (last - prev) / prev

            patterns.append(
                FraudPatternAnalysis(
                    pattern_type=pattern_type,
                    count=count,
                    growth_ratio=growth_ratio,
                    period_label=f"{start_dt.date().isoformat()}..{end_dt.date().isoformat()}",
                )
            )

        return patterns

    @staticmethod
    async def get_model_performance_trend(
        session: AsyncSession, days: int = 30, max_points: int = 200
    ) -> List[ModelPerformanceTrendPoint]:
        now = datetime.now(timezone.utc)
        start_dt = now - timedelta(days=days)

        rows = await session.execute(
            select(ModelTrainingRun.model_id, MLModel.name, ModelTrainingRun.created_at, ModelTrainingRun.metrics_after)
            .join(MLModel, MLModel.id == ModelTrainingRun.model_id)
            .where(ModelTrainingRun.created_at >= start_dt)
            .order_by(ModelTrainingRun.created_at.asc())
            .limit(max_points)
        )

        points: list[ModelPerformanceTrendPoint] = []
        for model_id, model_name, created_at, metrics_after in rows:
            metrics = metrics_after or {}
            points.append(
                ModelPerformanceTrendPoint(
                    model_name=f"{model_name}",
                    timestamp=created_at.isoformat() if created_at else now.isoformat(),
                    accuracy=float(metrics.get("accuracy") or 0.0) if metrics.get("accuracy") is not None else None,
                    precision=float(metrics.get("precision") or 0.0) if metrics.get("precision") is not None else None,
                    recall=float(metrics.get("recall") or 0.0) if metrics.get("recall") is not None else None,
                    f1_score=float(metrics.get("f1") or metrics.get("f1_score") or 0.0)
                    if metrics.get("f1") is not None or metrics.get("f1_score") is not None
                    else None,
                    auc_roc=float(metrics.get("auc_roc") or 0.0) if metrics.get("auc_roc") is not None else None,
                    auc_pr=float(metrics.get("auc_pr") or 0.0) if metrics.get("auc_pr") is not None else None,
                )
            )

        if points:
            return points

        # Fallback: one point per active model so UI charts don't break.
        current = await AnalyticsService.get_model_performance(session)
        if not current:
            return []

        timestamp = now.isoformat()
        return [
            ModelPerformanceTrendPoint(
                model_name=m.model_name,
                timestamp=timestamp,
                accuracy=m.accuracy,
                precision=m.precision,
                recall=m.recall,
                f1_score=m.f1_score,
                auc_roc=m.auc_roc,
                auc_pr=m.auc_pr,
            )
            for m in current
        ]

    @staticmethod
    async def generate_report(session: AsyncSession, request: ReportRequest) -> dict:
        # Contract: frontend expects `base64_content` + `filename` for CSV and PDF.
        report_ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        fmt = (request.format or "csv").lower()
        filename = f"FinShield_Report_{report_ts}.{fmt}"
        content_type = "application/pdf" if fmt == "pdf" else "text/csv"
        download_url = f"https://mock-storage.azure.com/reports/{filename}"

        report_types = request.report_types or ["dashboard_summary"]
        metrics = request.metrics or []
        filters = request.filters or {}

        start_dt = AnalyticsService._parse_date_or_default(request.start_date)
        end_dt = AnalyticsService._parse_date_or_default(request.end_date, is_end=True)

        # Optional filters (lightweight; enough for UI builder).
        channel_filter = filters.get("channel")
        status_filter = filters.get("status")
        country_code_filter = filters.get("country_code")

        tx_filters = [Transaction.created_at >= start_dt, Transaction.created_at <= end_dt]
        if channel_filter:
            tx_filters.append(Transaction.channel == channel_filter)
        if status_filter:
            tx_filters.append(Transaction.status == status_filter)
        tx_where = and_(*tx_filters)

        # Common scalars for dashboard summary.
        total_tx = await session.scalar(select(func.count(Transaction.id)).where(tx_where))
        fraud_tx = await session.scalar(
            select(func.count(Transaction.id)).where(tx_where, Transaction.status == TransactionStatus.flagged)
        )
        alerts_count = await session.scalar(
            select(func.count(FraudAlert.id)).where(
                FraudAlert.created_at >= start_dt, FraudAlert.created_at <= end_dt
            )
        )
        avg_fraud_score = await session.scalar(select(func.avg(Transaction.fraud_score)).where(tx_where))
        fraud_rate_range = (float(fraud_tx or 0) / float(total_tx or 1)) if (total_tx or 0) > 0 else 0.0

        top_risk_entities = await session.execute(
            select(Entity.external_id, Entity.name, Entity.risk_score)
            .order_by(desc(Entity.risk_score))
            .limit(5)
        )
        top_risk_entities_list = [
            {"id": e.external_id, "name": e.name, "risk_score": float(e.risk_score)}
            for e in top_risk_entities
        ]

        csv_rows: list[str] = []
        _seen_sections: set[str] = set()
        _ordered_types: list[str] = []
        for t in report_types:
            if t not in _seen_sections:
                _seen_sections.add(t)
                _ordered_types.append(t)
        section_labels = ", ".join(
            _report_section_display_name(t) for t in _ordered_types
        )
        generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        pdf_lines: list[str] = [
            "=" * 72,
            "  FINSHIELD AI — ANALYTICS REPORT",
            "=" * 72,
            f"Generated: {generated_at}",
            f"Reporting period: {request.start_date} to {request.end_date}",
            f"Sections included: {section_labels}",
            "",
        ]

        if fmt == "csv":
            csv_rows.append("section,timestamp,metric,value")
            csv_rows.append(
                f"document_meta,,generated_at,{generated_at}"
            )
            csv_rows.append(
                f"document_meta,,reporting_period,{request.start_date}_to_{request.end_date}"
            )
            csv_rows.append(f"document_meta,,sections_included,{section_labels}")

        def _emit_section_heading(section_key: str) -> None:
            """Clear heading for each report block (PDF + CSV combined exports)."""
            title = _report_section_display_name(section_key)
            pdf_lines.append("")
            pdf_lines.append("=" * 72)
            pdf_lines.append(f"  {title.upper()}")
            pdf_lines.append("=" * 72)
            pdf_lines.append("")
            if fmt == "csv":
                csv_rows.append(f"section_heading,{section_key},title,{title}")

        async def _maybe_add_dashboard():
            nonlocal pdf_lines, csv_rows
            if "dashboard_summary" not in report_types:
                return
            _emit_section_heading("dashboard_summary")
            dashboard_metrics = set(metrics or [])
            if not dashboard_metrics:
                dashboard_metrics = {"transactions", "fraud_rate", "alerts", "avg_fraud_score"}

            if "transactions" in dashboard_metrics:
                pdf_lines.append(f"Transactions: {int(total_tx or 0)}")
            if "fraud_rate" in dashboard_metrics:
                pdf_lines.append(f"Fraud Rate: {fraud_rate_range:.4f}")
            if "alerts" in dashboard_metrics:
                pdf_lines.append(f"Alerts: {int(alerts_count or 0)}")
            if "avg_fraud_score" in dashboard_metrics:
                pdf_lines.append(f"Avg Fraud Score: {float(avg_fraud_score or 0.0):.4f}")
            pdf_lines.append("Top Risk Entities (by current risk_score):")
            for e in top_risk_entities_list[:3]:
                pdf_lines.append(f"- {e['name']} ({e['id']}): {e['risk_score']:.4f}")

            if fmt == "csv":
                ts = request.end_date
                def _add(metric: str, value: Any) -> None:
                    csv_rows.append(f"dashboard_summary,{ts},{metric},{value}")
                if "transactions" in dashboard_metrics:
                    _add("transactions", int(total_tx or 0))
                if "fraud_rate" in dashboard_metrics:
                    _add("fraud_rate", fraud_rate_range)
                if "alerts" in dashboard_metrics:
                    _add("alerts", int(alerts_count or 0))
                if "avg_fraud_score" in dashboard_metrics:
                    _add("avg_fraud_score", float(avg_fraud_score or 0.0))

        async def _maybe_add_fraud_trends():
            nonlocal pdf_lines, csv_rows
            if "fraud_trends" not in report_types:
                return
            _emit_section_heading("fraud_trends")

            # Bucket by day within the requested range.
            query = (
                select(
                    func.date_trunc("day", Transaction.created_at).label("bucket"),
                    func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label("fraud"),
                    func.sum(case((Transaction.status != TransactionStatus.flagged, 1), else_=0)).label("legit"),
                )
                .where(tx_where)
                .group_by("bucket")
                .order_by("bucket")
            )
            rows = await session.execute(query)
            points: list[FraudTrendDataPoint] = []
            for r in rows:
                if not r.bucket:
                    continue
                fraud_count = int(r.fraud or 0)
                legit_count = int(r.legit or 0)
                denom = fraud_count + legit_count
                fraud_rate = (fraud_count / denom) if denom else 0.0
                points.append(
                    FraudTrendDataPoint(
                        timestamp=r.bucket.strftime("%Y-%m-%d"),
                        fraud_count=fraud_count,
                        legitimate_count=legit_count,
                        fraud_rate=float(fraud_rate),
                    )
                )

            if not points:
                points = [FraudTrendDataPoint(timestamp="No Data", fraud_count=0, legitimate_count=0, fraud_rate=0.0)]

            for p in points[:15]:
                pdf_lines.append(f"- {p.timestamp}: fraud_count={p.fraud_count}, fraud_rate={p.fraud_rate:.4f}")

            if fmt == "csv":
                for p in points:
                    csv_rows.append(f"fraud_trends,{p.timestamp},fraud_count,{p.fraud_count}")
                    csv_rows.append(f"fraud_trends,{p.timestamp},fraud_rate,{p.fraud_rate or 0.0}")

        async def _maybe_add_transaction_volume():
            nonlocal pdf_lines, csv_rows
            if "transaction_volume" not in report_types:
                return
            _emit_section_heading("transaction_volume")

            by_channels = await session.execute(
                select(Transaction.channel, func.count(Transaction.id))
                .where(tx_where)
                .group_by(Transaction.channel)
            )
            by_statuses = await session.execute(
                select(Transaction.status, func.count(Transaction.id))
                .where(tx_where)
                .group_by(Transaction.status)
            )
            by_channel = {getattr(ch, "value", ch): int(cnt or 0) for ch, cnt in by_channels}
            by_status = {getattr(st, "value", st): int(cnt or 0) for st, cnt in by_statuses}

            pdf_lines.append("By channel (top):")
            for k, v in sorted(by_channel.items(), key=lambda kv: kv[1], reverse=True)[:6]:
                pdf_lines.append(f"- {k}: {v}")
            pdf_lines.append("By status:")
            for k, v in sorted(by_status.items(), key=lambda kv: kv[1], reverse=True):
                pdf_lines.append(f"- {k}: {v}")

            if fmt == "csv":
                for k, v in by_channel.items():
                    csv_rows.append(f"transaction_volume,,channel.{k},{v}")
                for k, v in by_status.items():
                    csv_rows.append(f"transaction_volume,,status.{k},{v}")

        async def _maybe_add_geography():
            nonlocal pdf_lines, csv_rows
            if "geography" not in report_types:
                return
            _emit_section_heading("geography")

            geography_where = [Entity.country_code.isnot(None), Entity.country_code != ""]
            if country_code_filter:
                geography_where.append(Entity.country_code == country_code_filter)

            query = (
                select(
                    Entity.country_code,
                    func.count(Transaction.id).label("total"),
                    func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label("fraud"),
                )
                .join(Transaction, Transaction.source_entity_id == Entity.id)
                .where(and_(*geography_where), tx_where)
                .group_by(Entity.country_code)
                .order_by(desc(func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0))))
            )
            rows = await session.execute(query)
            points: list[GeographicHeatmapPoint] = []
            for r in rows:
                points.append(
                    GeographicHeatmapPoint(
                        country_code=str(r.country_code or "US"),
                        transaction_count=int(r.total or 0),
                        fraud_count=int(r.fraud or 0),
                    )
                )

            if not points:
                points = [GeographicHeatmapPoint(country_code="US", transaction_count=0, fraud_count=0)]

            for p in points[:10]:
                pdf_lines.append(f"- {p.country_code}: tx={p.transaction_count}, fraud={p.fraud_count}")

            if fmt == "csv":
                for p in points:
                    csv_rows.append(f"geography,{p.country_code},transaction_count,{p.transaction_count}")
                    csv_rows.append(f"geography,{p.country_code},fraud_count,{p.fraud_count}")

        async def _maybe_add_rule_effectiveness():
            nonlocal pdf_lines, csv_rows
            if "rule_effectiveness" not in report_types:
                return
            _emit_section_heading("rule_effectiveness")

            from app.models.rule import Rule

            start_date = start_dt.date()
            end_date = end_dt.date()

            rows = await session.execute(
                select(
                    Rule.id.label("rule_id"),
                    Rule.name.label("rule_name"),
                    func.sum(RulePerformanceDaily.evaluations).label("evaluations"),
                    func.sum(RulePerformanceDaily.hits).label("hits"),
                    func.sum(RulePerformanceDaily.false_positives).label("false_positives"),
                )
                .join(Rule, Rule.id == RulePerformanceDaily.rule_id)
                .where(RulePerformanceDaily.day >= start_date, RulePerformanceDaily.day <= end_date)
                .group_by(Rule.id, Rule.name)
                .order_by(desc(func.sum(RulePerformanceDaily.hits)))
                .limit(20)
            )

            if fmt == "csv":
                for r in rows:
                    evals = int(r.evaluations or 0)
                    hits = int(r.hits or 0)
                    fpos = int(r.false_positives or 0)
                    denom = evals if evals > 0 else 0
                    hit_rate = (hits / denom) if denom else None
                    catch_rate = (hits / denom) if denom else None
                    fpr = (fpos / denom) if denom else 0.0
                    csv_rows.append(f"rule_effectiveness,,{r.rule_name}.hit_count,{hits}")
                    csv_rows.append(f"rule_effectiveness,,{r.rule_name}.hit_rate,{hit_rate or 0.0}")
                    csv_rows.append(f"rule_effectiveness,,{r.rule_name}.catch_rate,{catch_rate or 0.0}")
                    csv_rows.append(f"rule_effectiveness,,{r.rule_name}.false_positive_rate,{fpr}")
            else:
                for r in rows:
                    evals = int(r.evaluations or 0)
                    hits = int(r.hits or 0)
                    fpos = int(r.false_positives or 0)
                    denom = evals if evals > 0 else 0
                    hit_rate = (hits / denom) if denom else 0.0
                    catch_rate = hit_rate
                    fpr = (fpos / denom) if denom else 0.0
                    pdf_lines.append(f"- {r.rule_name}: hits={hits}, hit_rate={hit_rate:.4f}, catch_rate={catch_rate:.4f}, FPR={fpr:.4f}")

        async def _maybe_add_model_performance():
            nonlocal pdf_lines, csv_rows
            if "model_performance" not in report_types:
                return
            _emit_section_heading("model_performance")

            models = await AnalyticsService.get_model_performance(session)
            for m in models[:10]:
                pdf_lines.append(
                    f"- {m.model_name}: acc={m.accuracy:.3f}, prec={m.precision:.3f}, rec={m.recall:.3f}, f1={m.f1_score:.3f}, "
                    f"auc_roc={m.auc_roc if m.auc_roc is not None else 'n/a'}, auc_pr={m.auc_pr if m.auc_pr is not None else 'n/a'}"
                )
            if fmt == "csv":
                for m in models:
                    csv_rows.append(f"model_performance,,{m.model_name}.accuracy,{m.accuracy}")
                    csv_rows.append(f"model_performance,,{m.model_name}.precision,{m.precision}")
                    csv_rows.append(f"model_performance,,{m.model_name}.recall,{m.recall}")
                    csv_rows.append(f"model_performance,,{m.model_name}.f1,{m.f1_score}")
                    csv_rows.append(f"model_performance,,{m.model_name}.auc_roc,{m.auc_roc or 0.0}")
                    csv_rows.append(f"model_performance,,{m.model_name}.auc_pr,{m.auc_pr or 0.0}")

        async def _maybe_add_pattern_analysis():
            nonlocal pdf_lines, csv_rows
            if "pattern_analysis" not in report_types and "top_fraud_patterns" not in report_types:
                return
            _emit_section_heading("pattern_analysis")

            patterns = await AnalyticsService.get_top_fraud_patterns(session, start_dt=start_dt, end_dt=end_dt, top_n=10)
            for p in patterns[:10]:
                pdf_lines.append(f"- {p.pattern_type}: count={p.count}, growth_ratio={p.growth_ratio if p.growth_ratio is not None else 'n/a'}")
            if fmt == "csv":
                for p in patterns:
                    csv_rows.append(f"pattern_analysis,,{p.pattern_type}.count,{p.count}")
                    csv_rows.append(f"pattern_analysis,,{p.pattern_type}.growth_ratio,{p.growth_ratio or 0.0}")

        # Build sections in a deterministic order so combined reports are stable.
        for t in [
            "dashboard_summary",
            "fraud_trends",
            "transaction_volume",
            "geography",
            "rule_effectiveness",
            "model_performance",
        ]:
            if t == "dashboard_summary":
                await _maybe_add_dashboard()
            elif t == "fraud_trends":
                await _maybe_add_fraud_trends()
            elif t == "transaction_volume":
                await _maybe_add_transaction_volume()
            elif t == "geography":
                await _maybe_add_geography()
            elif t == "rule_effectiveness":
                await _maybe_add_rule_effectiveness()
            elif t == "model_performance":
                await _maybe_add_model_performance()

        if "pattern_analysis" in report_types or "top_fraud_patterns" in report_types:
            await _maybe_add_pattern_analysis()

        if fmt == "csv":
            csv_text = "\n".join(csv_rows) + "\n"
            base64_content = base64.b64encode(csv_text.encode("utf-8")).decode("utf-8")
        else:
            pdf_bytes = _build_multipage_pdf(pdf_lines)
            base64_content = base64.b64encode(pdf_bytes).decode("utf-8")

        return {
            "status": "success",
            "message": f"Report generated in {fmt} format.",
            "download_url": download_url,
            "filename": filename,
            "content_type": content_type,
            "base64_content": base64_content,
        }

    _scheduler = BackgroundScheduler()

    @staticmethod
    def init_scheduler():
        if not AnalyticsService._scheduler.running:
            AnalyticsService._scheduler.start()
            print("Background report scheduler started.")

    @staticmethod
    async def load_and_schedule_existing_reports() -> None:
        # On API restarts, re-register persisted scheduled jobs in the in-memory scheduler.
        if not AnalyticsService._scheduler.running:
            AnalyticsService.init_scheduler()

        async with AsyncSessionLocal() as session:
            result = await session.execute(select(ScheduledReportTask).where(ScheduledReportTask.is_active == True))  # noqa: E712
            tasks = result.scalars().all()

        for t in tasks:
            job_id = str(t.id)
            if AnalyticsService._scheduler.get_job(job_id) is not None:
                continue

            freq = t.frequency.value if hasattr(t.frequency, "value") else str(t.frequency)
            cron_args: dict[str, Any] = {}
            if freq == "daily":
                cron_args = {"hour": 8, "minute": 0}
            elif freq == "weekly":
                cron_args = {"day_of_week": "mon", "hour": 8, "minute": 0}
            else:
                cron_args = {"day": 1, "hour": 8, "minute": 0}

            AnalyticsService._scheduler.add_job(
                AnalyticsService._execute_scheduled_report,
                "cron",
                args=[job_id, freq, t.recipients or []],
                id=job_id,
                **cron_args,
            )

    @staticmethod
    def _execute_scheduled_report(task_id: str, frequency: str, email_recipients: List[str]):
        async def _run() -> None:
            from app.services.email_service import EmailService
            import uuid
            import time

            start_time = time.time()
            now = datetime.now(timezone.utc)

            async with AsyncSessionLocal() as session:
                task_uuid = uuid.UUID(task_id)
                t = await session.scalar(select(ScheduledReportTask).where(ScheduledReportTask.id == task_uuid))
                if not t:
                    print(f"Scheduled report task not found: {task_id}")
                    return

                recipients = t.recipients or email_recipients
                cfg = t.configuration or {}
                metrics = cfg.get("metrics") or []
                filters = cfg.get("filters")
                report_types = cfg.get("report_types")

                # Scheduled reports may store start/end as "auto".
                cfg_start = cfg.get("start_date")
                cfg_end = cfg.get("end_date")
                if str(cfg_start).strip().lower() == "auto" or not cfg_start:
                    if t.frequency.value == "daily":
                        cfg_start = (now - timedelta(days=1)).date().isoformat()
                    elif t.frequency.value == "weekly":
                        cfg_start = (now - timedelta(days=7)).date().isoformat()
                    else:
                        cfg_start = (now - timedelta(days=30)).date().isoformat()
                if str(cfg_end).strip().lower() == "auto" or not cfg_end:
                    cfg_end = now.date().isoformat()

                req_format = t.format.value if hasattr(t.format, "value") else str(t.format)
                req = ReportRequest(
                    metrics=metrics,
                    start_date=str(cfg_start),
                    end_date=str(cfg_end),
                    filters=filters,
                    report_types=report_types,
                    format=req_format,
                )

                status = ExecutionStatus.completed
                error_message: str | None = None
                report_payload: dict[str, Any] | None = None
                try:
                    report_payload = await AnalyticsService.generate_report(session, req)
                    b64_content = report_payload.get("base64_content") or ""
                    filename = report_payload.get("filename") or f"FinShield_Report_{now.strftime('%Y%m%d')}.{req_format}"
                    content_type = report_payload.get("content_type") or ("application/pdf" if req_format == "pdf" else "text/csv")
                    for email in recipients:
                        EmailService.send_report(email, filename, content_type, b64_content)
                except Exception as e:
                    status = ExecutionStatus.failed
                    error_message = str(e)

                elapsed_ms = int((time.time() - start_time) * 1000)

                # Update scheduler state in DB.
                t.last_run_at = now

                next_run = now.replace(hour=8, minute=0, second=0, microsecond=0)
                if t.frequency.value == "daily":
                    if next_run <= now:
                        next_run = next_run + timedelta(days=1)
                elif t.frequency.value == "weekly":
                    # Next Monday 08:00.
                    days_ahead = (0 - next_run.weekday()) % 7  # Monday=0
                    next_run = next_run + timedelta(days=days_ahead)
                    if next_run <= now:
                        next_run = next_run + timedelta(days=7)
                else:
                    # Monthly: 1st day of next month 08:00.
                    first_of_month = now.replace(day=1, hour=8, minute=0, second=0, microsecond=0)
                    if now <= first_of_month:
                        # Still same month; move to next month.
                        pass
                    # Jump to next month.
                    next_month = (now.replace(day=1) + timedelta(days=32)).replace(day=1)
                    next_run = next_month.replace(hour=8, minute=0, second=0, microsecond=0)

                t.next_run_at = next_run

                exec_row = ScheduledReportExecution(
                    scheduled_report_id=t.id,
                    executed_by=None,
                    format=t.format,
                    status=status,
                    file_url=(report_payload or {}).get("download_url"),
                    execution_time_ms=elapsed_ms,
                    error_message=error_message,
                )
                session.add(exec_row)
                await session.commit()

        # Run async task within the APScheduler worker thread.
        try:
            asyncio.run(_run())
        except RuntimeError:
            # If event loop exists, fall back to a new loop.
            loop = asyncio.new_event_loop()
            loop.run_until_complete(_run())
            loop.close()
            
    @staticmethod
    async def schedule_report(
        session: AsyncSession, task: ScheduledReportTaskSchema, created_by: str | None = None
    ) -> dict:
        import uuid
        report_id = str(uuid.uuid4())

        cron_args: dict[str, Any] = {}
        now = datetime.now(timezone.utc)
        next_run = now.replace(hour=8, minute=0, second=0, microsecond=0)

        if task.frequency == "daily":
            cron_args = {"hour": 8, "minute": 0}
            if next_run <= now:
                next_run = next_run + timedelta(days=1)
            report_type = ReportType.dashboard_summary
        elif task.frequency == "weekly":
            cron_args = {"day_of_week": "mon", "hour": 8, "minute": 0}
            days_ahead = (0 - next_run.weekday()) % 7  # Monday=0
            next_run = next_run + timedelta(days=days_ahead)
            if next_run <= now:
                next_run = next_run + timedelta(days=7)
            report_type = ReportType.dashboard_summary
        elif task.frequency == "monthly":
            cron_args = {"day": 1, "hour": 8, "minute": 0}
            first_of_month = now.replace(day=1, hour=8, minute=0, second=0, microsecond=0)
            if now <= first_of_month:
                next_run = first_of_month
            else:
                next_month = (now.replace(day=1) + timedelta(days=32)).replace(day=1)
                next_run = next_month.replace(hour=8, minute=0, second=0, microsecond=0)
            report_type = ReportType.dashboard_summary
        else:
            cron_args = {"hour": 8, "minute": 0}
            if next_run <= now:
                next_run = next_run + timedelta(days=1)
            report_type = ReportType.dashboard_summary

        cfg = task.report_config.model_dump() if hasattr(task.report_config, "model_dump") else {}
        report_types = cfg.get("report_types") or []
        if len(report_types) == 1 and report_types[0] == "dashboard_summary":
            report_type = ReportType.dashboard_summary
        elif report_types:
            report_type = ReportType.custom

        AnalyticsService._scheduler.add_job(
            AnalyticsService._execute_scheduled_report,
            "cron",
            args=[report_id, task.frequency, task.email_recipients],
            id=report_id,
            **cron_args,
        )

        fmt_raw = task.report_config.format
        fmt_enum = ReportFormat(str(fmt_raw)) if not isinstance(fmt_raw, ReportFormat) else fmt_raw
        freq_raw = task.frequency
        freq_enum = ReportFrequency(str(freq_raw)) if not isinstance(freq_raw, ReportFrequency) else freq_raw

        import uuid

        created_by_uuid = None
        if created_by:
            try:
                created_by_uuid = uuid.UUID(str(created_by))
            except ValueError:
                created_by_uuid = None

        db_task = ScheduledReportTask(
            id=uuid.UUID(report_id),
            name=f"Scheduled {task.frequency} Report",
            created_by=created_by_uuid,
            report_type=report_type,
            configuration=cfg,
            format=fmt_enum,
            frequency=freq_enum,
            recipients=task.email_recipients,
            next_run_at=next_run,
        )
        session.add(db_task)
        await session.commit()

        return {
            "status": "scheduled",
            "message": f"Report scheduled for {task.frequency} delivery to {len(task.email_recipients)} recipients.",
            "task_id": report_id,
        }

    @staticmethod
    async def get_scheduled_reports(session: AsyncSession) -> List[dict]:
        result = await session.execute(select(ScheduledReportTask))
        tasks = result.scalars().all()
        
        return [
            {
                "id": str(t.id),
                "frequency": t.frequency.value,
                "email_recipients": t.recipients,
                "status": "active" if t.is_active else "inactive",
                "created_at": t.created_at.isoformat() if t.created_at else ""
            }
            for t in tasks
        ]

    @staticmethod
    def email_report(request: EmailReportRequest) -> dict:
        from app.services.email_service import EmailService
        return EmailService.send_report(
            recipient_email=request.recipient_email,
            filename=request.filename,
            content_type=request.content_type,
            base64_content=request.base64_content
        )
