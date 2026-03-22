from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select

from app.db.database import AsyncSessionLocal
from app.models.entity import Entity
from app.models.transaction import Transaction
from app.services.fraud_detection_service import FraudDetectionService

logger = logging.getLogger(__name__)

try:
    from aiokafka import AIOKafkaConsumer  # type: ignore
except Exception:  # pragma: no cover
    AIOKafkaConsumer = None

_started = False


async def _parse_datetime(value: Any) -> datetime:
    # Accept ISO strings; fall back to "now" on malformed data.
    try:
        dt = datetime.fromisoformat(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return datetime.now(timezone.utc)


async def _ingest_payload(payload: dict[str, Any]) -> None:
    required = {"external_id", "source_entity_id", "amount", "currency", "transaction_type", "channel", "status", "processed_at"}
    if not required.issubset(payload.keys()):
        logger.warning("Skipping kafka transaction: missing required fields")
        return

    try:
        source_entity_id = uuid.UUID(str(payload["source_entity_id"]))
    except Exception:
        logger.warning("Skipping kafka transaction: invalid source_entity_id")
        return

    async with AsyncSessionLocal() as session:
        entity = await session.scalar(select(Entity).where(Entity.id == source_entity_id))
        if not entity:
            logger.warning("Skipping kafka transaction: source_entity_id not found")
            return

        processed_at = await _parse_datetime(payload["processed_at"])
        created_at = await _parse_datetime(payload.get("created_at", processed_at))

        destination_entity_id: Optional[uuid.UUID] = None
        if payload.get("destination_entity_id") is not None:
            try:
                destination_entity_id = uuid.UUID(str(payload["destination_entity_id"]))
            except Exception:
                destination_entity_id = None

        tx = Transaction(
            external_id=str(payload["external_id"]),
            source_entity_id=entity.id,
            destination_entity_id=destination_entity_id,
            amount=payload["amount"],
            currency=str(payload["currency"]),
            transaction_type=payload["transaction_type"],
            channel=payload["channel"],
            status=payload["status"],
            merchant_category_code=payload.get("merchant_category_code"),
            description=payload.get("description"),
            ip_address=payload.get("ip_address"),
            device_fingerprint=payload.get("device_fingerprint"),
            geolocation_lat=payload.get("geolocation_lat"),
            geolocation_lng=payload.get("geolocation_lng"),
            country_code=payload.get("country_code"),
            card_present=payload.get("card_present"),
            fraud_score=payload.get("fraud_score"),
            risk_level=payload.get("risk_level"),
            processed_at=processed_at,
            created_at=created_at,
        )
        session.add(tx)
        await FraudDetectionService.process_ingest(session, tx=tx, entity=entity)
        await session.commit()


async def start_kafka_transaction_consumer() -> None:
    """
    Background consumer for F1.1 (Event Hubs via Kafka protocol).

    Env:
      - KAFKA_BOOTSTRAP_SERVERS
      - KAFKA_TOPIC_TRANSACTIONS (default: transactions)
      - KAFKA_CONSUMER_GROUP (default: fraud-processor)
    """
    global _started
    if _started:
        return
    _started = True

    if AIOKafkaConsumer is None:  # pragma: no cover
        logger.info("Kafka consumer disabled: aiokafka not installed.")
        return

    bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "").strip()
    topic = os.getenv("KAFKA_TOPIC_TRANSACTIONS", "transactions").strip()
    group_id = os.getenv("KAFKA_CONSUMER_GROUP", "fraud-processor").strip()

    if not bootstrap_servers:
        logger.info("Kafka consumer disabled: KAFKA_BOOTSTRAP_SERVERS not set.")
        return

    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=bootstrap_servers,
        group_id=group_id,
        enable_auto_commit=True,
        auto_offset_reset="latest",
    )

    await consumer.start()
    logger.info("Kafka transaction consumer started (topic=%s, group=%s).", topic, group_id)
    try:
        async for message in consumer:
            try:
                raw = message.value.decode("utf-8")
                payload = json.loads(raw)
                if isinstance(payload, dict):
                    await _ingest_payload(payload)
            except Exception:
                logger.exception("Failed to process kafka message")
    finally:
        await consumer.stop()

