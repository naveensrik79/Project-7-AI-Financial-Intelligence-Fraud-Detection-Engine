import asyncio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.streaming.websocket_manager import sio
from app.core.rate_limit_middleware import RateLimitMiddleware

try:
    import socketio as socketio_lib  # type: ignore
except Exception:  # pragma: no cover
    socketio_lib = None

app = FastAPI(
    title="FinShield AI - Analytics module",
    description="F7 Analytics & Reporting mock endpoints",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# F14.6 rate limiting enforcement (configurable via `system_settings.rate_limiting`).
app.add_middleware(RateLimitMiddleware)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.on_event("startup")
def startup_event():
    from app.services.analytics_service import AnalyticsService
    AnalyticsService.init_scheduler()
    asyncio.create_task(AnalyticsService.load_and_schedule_existing_reports())

    # F14.5 data retention cleanup scheduler.
    try:
        from app.services.data_retention_service import DataRetentionService

        DataRetentionService.init_scheduler()
    except Exception:
        # Keep API server healthy even if scheduler init fails.
        pass

    # Background ingestion from Kafka/Event Hubs (F1.1).
    try:
        from app.streaming.kafka_transactions_consumer import start_kafka_transaction_consumer

        asyncio.create_task(start_kafka_transaction_consumer())
    except Exception:
        # Keep API server healthy even if streaming dependencies/env aren't set.
        pass


# Mount Socket.IO server (event delivery to frontend dashboards).
#
# Important: mount is added after all non-socketio routes so it doesn't
# intercept requests like `GET /health` due to matching `"/"`.
if socketio_lib is not None:  # pragma: no cover
    app.mount("/", socketio_lib.ASGIApp(sio, socketio_path="socket.io"))

