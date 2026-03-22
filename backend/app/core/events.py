"""Application startup and shutdown event handlers."""
from __future__ import annotations
import asyncio
from fastapi import FastAPI


def register_startup_events(app: FastAPI) -> None:
    @app.on_event("startup")
    async def on_startup() -> None:
        from app.services.analytics_service import AnalyticsService
        AnalyticsService.init_scheduler()
        asyncio.create_task(AnalyticsService.load_and_schedule_existing_reports())
        try:
            from app.services.data_retention_service import DataRetentionService
            DataRetentionService.init_scheduler()
        except Exception:
            pass
        try:
            from app.streaming.kafka_transactions_consumer import start_kafka_transaction_consumer
            asyncio.create_task(start_kafka_transaction_consumer())
        except Exception:
            pass

    @app.on_event("shutdown")
    async def on_shutdown() -> None:
        try:
            from app.services.analytics_service import AnalyticsService
            AnalyticsService.shutdown_scheduler()
        except Exception:
            pass
