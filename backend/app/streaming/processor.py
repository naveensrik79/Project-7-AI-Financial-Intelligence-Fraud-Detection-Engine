"""Stream processing pipeline — enriches and routes incoming transaction events."""
from __future__ import annotations
import asyncio
from typing import Any
import structlog

logger = structlog.get_logger(__name__)


async def process_transaction_event(event: dict[str, Any], session: Any) -> dict[str, Any]:
    """Enrich a raw transaction event: validate, normalise, score, emit."""
    required = {"external_id", "amount", "currency", "transaction_type", "channel"}
    missing = required - set(event.keys())
    if missing:
        raise ValueError(f"Missing required fields: {missing}")

    from app.services.fraud_detection_service import FraudDetectionService
    result = await FraudDetectionService.ingest_transaction(session=session, payload=event)
    logger.info("stream_event_processed", external_id=event.get("external_id"), fraud_score=result.get("fraud_score"))
    return result


async def run_processor_loop(session_factory: Any, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Process a batch of transaction events."""
    results = []
    async with session_factory() as session:
        for event in events:
            try:
                r = await process_transaction_event(event, session)
                results.append({"status": "ok", "result": r})
            except Exception as exc:
                logger.warning("processor_event_failed", error=str(exc))
                results.append({"status": "error", "error": str(exc)})
    return results
