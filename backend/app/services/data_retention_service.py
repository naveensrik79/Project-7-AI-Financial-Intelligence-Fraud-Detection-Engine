from __future__ import annotations

import asyncio
import datetime
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import AsyncSessionLocal
from app.models.case import Case
from app.models.fraud_alert import FraudAlert
from app.models.notification import Notification
from app.models.risk_score import RiskScore
from app.models.rule_execution_log import RuleExecutionLog
from app.models.transaction import Transaction
from app.models.system_setting import SystemSetting


class DataRetentionService:
    """
    F14.5: scheduled data retention / cleanup.

    - Deletes older rows from bounded mutable tables.
    - Archives `audit_logs` by copying into `audit_logs_archive` (no DELETE; audit_logs is append-only).
    """

    _scheduler: BackgroundScheduler | None = None
    _job_id = "data_retention_cleanup"

    @staticmethod
    async def run_cleanup(session: AsyncSession, *, now: datetime.datetime | None = None) -> None:
        """
        Run one retention cycle.

        `now` is injectable for deterministic unit tests.
        """
        retention = await DataRetentionService._get_retention_config(session)
        if retention is None:
            return

        now = now or datetime.datetime.now(datetime.timezone.utc)

        def cutoff(days: int) -> datetime.datetime:
            return now - datetime.timedelta(days=int(days))

        tx_cutoff = cutoff(retention["transactions_days"])
        alerts_cutoff = cutoff(retention["fraud_alerts_days"])
        risk_cutoff = cutoff(retention["risk_scores_days"])
        rule_logs_cutoff = cutoff(retention["rule_execution_logs_days"])
        audit_cutoff = cutoff(retention["audit_logs_days"])
        notif_cutoff = cutoff(retention["notifications_days"])
        cases_cutoff = cutoff(retention["cases_days"])

        # 1) Archive append-only audit logs (copy-only).
        archive_sql = text(
            """
            INSERT INTO public.audit_logs_archive
              (id, user_id, action, resource_type, resource_id, details, ip_address, user_agent, created_at)
            SELECT
              id, user_id, action, resource_type, resource_id, details, ip_address, user_agent, created_at
            FROM public.audit_logs
            WHERE created_at < :cutoff
            ON CONFLICT (id) DO NOTHING;
            """
        )
        await session.execute(archive_sql, {"cutoff": audit_cutoff})

        # 2) Delete from mutable tables (best-effort; keep retention robust).
        # Order matters due to FK constraints.
        await session.execute(delete(FraudAlert).where(FraudAlert.created_at < alerts_cutoff))
        await session.execute(delete(RiskScore).where(RiskScore.created_at < risk_cutoff))
        await session.execute(delete(RuleExecutionLog).where(RuleExecutionLog.created_at < rule_logs_cutoff))
        await session.execute(delete(Notification).where(Notification.created_at < notif_cutoff))
        await session.execute(delete(Case).where(Case.created_at < cases_cutoff))
        await session.execute(delete(Transaction).where(Transaction.processed_at < tx_cutoff))

        await session.commit()

    @staticmethod
    async def _get_retention_config(session: AsyncSession) -> dict[str, int] | None:
        # Default values match `DataRetentionUpdate` in /api/v1/settings.py.
        defaults: dict[str, int] = {
            "transactions_days": 90,
            "fraud_alerts_days": 90,
            "risk_scores_days": 180,
            "rule_execution_logs_days": 180,
            "audit_logs_days": 365,
            "notifications_days": 180,
            # `cases_days` isn't currently part of SettingsUpdatePayload; default conservatively.
            "cases_days": 180,
        }
        row = await session.scalar(select(SystemSetting).where(SystemSetting.key == "data_retention"))
        raw = getattr(row, "value", None) if row is not None else None
        if not isinstance(raw, dict):
            return defaults

        def _get_int(k: str, d: int) -> int:
            v = raw.get(k, d)
            try:
                if v is None:
                    return d
                return max(0, int(v))
            except Exception:
                return d

        return {
            "transactions_days": _get_int("transactions_days", defaults["transactions_days"]),
            "fraud_alerts_days": _get_int("fraud_alerts_days", defaults["fraud_alerts_days"]),
            "risk_scores_days": _get_int("risk_scores_days", defaults["risk_scores_days"]),
            "rule_execution_logs_days": _get_int(
                "rule_execution_logs_days", defaults["rule_execution_logs_days"]
            ),
            "audit_logs_days": _get_int("audit_logs_days", defaults["audit_logs_days"]),
            "notifications_days": _get_int("notifications_days", defaults["notifications_days"]),
            "cases_days": _get_int("cases_days", defaults["cases_days"]),
        }

    @staticmethod
    def init_scheduler() -> None:
        """
        Initialize APScheduler job on app startup.
        """
        if DataRetentionService._scheduler is not None:
            return

        scheduler = BackgroundScheduler()
        scheduler.start()
        DataRetentionService._scheduler = scheduler

        # Daily at 03:00 UTC.
        scheduler.add_job(
            DataRetentionService._scheduled_cleanup_job,
            trigger="cron",
            hour=3,
            minute=0,
            id=DataRetentionService._job_id,
            replace_existing=True,
        )

    @staticmethod
    def _scheduled_cleanup_job() -> None:
        # APScheduler executes in a worker thread (sync context). Use asyncio.run.
        async def _run() -> None:
            async with AsyncSessionLocal() as session:
                await DataRetentionService.run_cleanup(session)

        asyncio.run(_run())

