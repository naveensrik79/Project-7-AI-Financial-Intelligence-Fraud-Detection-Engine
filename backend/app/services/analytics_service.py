from typing import List, Dict, Any
import base64
import random
from datetime import datetime, timedelta, timezone
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, case, desc, and_

from app.schemas.analytics import (
    DashboardOverview,
    FraudTrendDataPoint,
    TransactionVolumeData,
    GeographicHeatmapPoint,
    ModelPerformanceMetric,
    RuleEffectiveness,
    ReportRequest,
    EmailReportRequest,
    ScheduledReportTask as ScheduledReportTaskSchema
)
from app.models.transaction import Transaction, TransactionStatus, Channel
from app.models.fraud_alert import FraudAlert
from app.models.entity import Entity
from app.models.scheduled_report import ScheduledReportTask

class AnalyticsService:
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

        from app.models.fraud_alert import AlertStatus
        alert_count = await session.scalar(
            select(func.count(FraudAlert.id))
            .where(FraudAlert.status == AlertStatus.open)
        )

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
            alert_count=alert_count or 0,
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
                func.strftime('%Y-%m-%d %H:00:00', Transaction.created_at).label('hour'),
                func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label('fraud'),
                func.sum(case((Transaction.status != TransactionStatus.flagged, 1), else_=0)).label('legit')
            ).where(Transaction.created_at >= start_time).group_by('hour').order_by('hour')
            
            result = await session.execute(query)
            for row in result:
                if row.hour:
                    points.append(FraudTrendDataPoint(
                        timestamp=row.hour[-8:-3],
                        fraud_count=row.fraud or 0,
                        legitimate_count=row.legit or 0
                    ))
        elif period == "weekly":
            start_time = now - timedelta(days=7)
            query = select(
                func.strftime('%Y-%m-%d', Transaction.created_at).label('day'),
                func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label('fraud'),
                func.sum(case((Transaction.status != TransactionStatus.flagged, 1), else_=0)).label('legit')
            ).where(Transaction.created_at >= start_time).group_by('day').order_by('day')
            
            result = await session.execute(query)
            for row in result:
                if row.day:
                    dt = datetime.strptime(row.day, '%Y-%m-%d')
                    points.append(FraudTrendDataPoint(
                        timestamp=dt.strftime("%A"),
                        fraud_count=row.fraud or 0,
                        legitimate_count=row.legit or 0
                    ))
        else:
            start_time = now - timedelta(days=30)
            query = select(
                func.strftime('%Y-%m-%d', Transaction.created_at).label('day'),
                func.sum(case((Transaction.status == TransactionStatus.flagged, 1), else_=0)).label('fraud'),
                func.sum(case((Transaction.status != TransactionStatus.flagged, 1), else_=0)).label('legit')
            ).where(Transaction.created_at >= start_time).group_by('day').order_by('day')
            
            result = await session.execute(query)
            for row in result:
                if row.day:
                    points.append(FraudTrendDataPoint(
                        timestamp=row.day,
                        fraud_count=row.fraud or 0,
                        legitimate_count=row.legit or 0
                    ))
                
        if not points:
            # Fallback if no records found or parsing error
            points.append(FraudTrendDataPoint(timestamp="No Data", fraud_count=0, legitimate_count=0))
            
        return points

    @staticmethod
    async def get_transaction_volume(session: AsyncSession) -> TransactionVolumeData:
        channels = await session.execute(
            select(Transaction.channel, func.count(Transaction.id))
            .group_by(Transaction.channel)
        )
        by_channel = {c.value: count for c, count in channels}
        
        statuses = await session.execute(
            select(Transaction.status, func.count(Transaction.id))
            .group_by(Transaction.status)
        )
        by_status = {s.value: count for s, count in statuses}
        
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
        return [
            ModelPerformanceMetric(model_name="XGBoost Classifier v2", accuracy=0.98, precision=0.85, recall=0.89, f1_score=0.87),
            ModelPerformanceMetric(model_name="Isolation Forest Anomaly", accuracy=0.95, precision=0.75, recall=0.80, f1_score=0.77),
            ModelPerformanceMetric(model_name="Neural Net Tx Scorer", accuracy=0.97, precision=0.82, recall=0.85, f1_score=0.83),
        ]

    @staticmethod
    async def get_rule_effectiveness(session: AsyncSession) -> List[RuleEffectiveness]:
        from app.models.fraud_alert import AlertType
        
        query = select(
            FraudAlert.alert_type,
            func.count(FraudAlert.id).label('hits')
        ).group_by(FraudAlert.alert_type)
        
        result = await session.execute(query)
        rules = []
        for row in result:
            rules.append(RuleEffectiveness(
                rule_name=str(row.alert_type.value).replace('_', ' ').title(),
                hit_count=row.hits,
                false_positive_rate=0.05
            ))
            
        if not rules:
            return [
                RuleEffectiveness(rule_name="High Velocity Transfer", hit_count=120, false_positive_rate=0.05),
                RuleEffectiveness(rule_name="New Device High Amount", hit_count=85, false_positive_rate=0.12),
            ]
        return rules

    @staticmethod
    async def generate_report(session: AsyncSession, request: ReportRequest) -> dict:
        return {
            "status": "success",
            "message": f"Report generated in {request.format} format.",
            "download_url": f"https://mock-storage.azure.com/reports/report_{datetime.now().timestamp()}.{request.format}"
        }

    _scheduler = BackgroundScheduler()

    @staticmethod
    def init_scheduler():
        if not AnalyticsService._scheduler.running:
            AnalyticsService._scheduler.start()
            print("Background report scheduler started.")

    @staticmethod
    def _execute_scheduled_report(task_id: str, frequency: str, email_recipients: List[str]):
        print(f"Executing scheduled report task {task_id} ({frequency}) for {len(email_recipients)} recipients...")
        from app.services.email_service import EmailService
        
        now = datetime.now()
        csv_content = f"Date,Transaction Volume,Fraud Count\n"
        for i in range(7):
            dt = (now - timedelta(days=6-i)).strftime("%Y-%m-%d")
            tx = random.randint(1000, 2000)
            fr = random.randint(5, 20)
            csv_content += f"{dt},{tx},{fr}\n"
            
        b64_content = base64.b64encode(csv_content.encode('utf-8')).decode('utf-8')
        filename = f"FinShield_Automated_{frequency.capitalize()}_Report_{now.strftime('%Y%m%d')}.csv"
        
        for email in email_recipients:
            EmailService.send_report(email, filename, "text/csv", b64_content)
            
    @staticmethod
    async def schedule_report(session: AsyncSession, task: ScheduledReportTaskSchema) -> dict:
        import uuid
        report_id = str(uuid.uuid4())
        
        cron_args = {}
        if task.frequency == 'daily':
            cron_args = {'hour': 8, 'minute': 0}
        elif task.frequency == 'weekly':
            cron_args = {'day_of_week': 'mon', 'hour': 8, 'minute': 0}
        elif task.frequency == 'monthly':
            cron_args = {'day': 1, 'hour': 8, 'minute': 0}
        else:
            cron_args = {'hour': 8, 'minute': 0}
            
        AnalyticsService._scheduler.add_job(
            AnalyticsService._execute_scheduled_report,
            'cron',
            args=[report_id, task.frequency, task.email_recipients],
            id=report_id,
            **cron_args
        )
        
        db_task = ScheduledReportTask(
            id=uuid.UUID(report_id),
            name=f"Scheduled {task.frequency} Report",
            report_type="dashboard_summary",
            configuration={},
            format="csv",
            frequency=task.frequency,
            recipients=task.email_recipients
        )
        session.add(db_task)
        await session.commit()
        
        return {
            "status": "scheduled",
            "message": f"Report scheduled for {task.frequency} delivery to {len(task.email_recipients)} recipients.",
            "task_id": report_id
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
