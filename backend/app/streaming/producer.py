"""Event Hub / Kafka producer for outbound events."""
from __future__ import annotations
import json, os
from typing import Any
import structlog

logger = structlog.get_logger(__name__)

_producer = None


async def get_producer():
    global _producer
    if _producer is not None:
        return _producer
    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "")
    if not bootstrap:
        return None
    try:
        from aiokafka import AIOKafkaProducer
        _producer = AIOKafkaProducer(
            bootstrap_servers=bootstrap,
            value_serializer=lambda v: json.dumps(v).encode(),
            security_protocol="SASL_SSL",
            sasl_mechanism="PLAIN",
            sasl_plain_username="$ConnectionString",
            sasl_plain_password=os.getenv("KAFKA_CONNECTION_STRING", ""),
        )
        await _producer.start()
        logger.info("kafka_producer_started", servers=bootstrap)
    except Exception as exc:
        logger.warning("kafka_producer_unavailable", error=str(exc))
        _producer = None
    return _producer


async def publish_event(topic: str, event: dict[str, Any]) -> bool:
    """Publish an event to a Kafka/Event Hubs topic. Returns True on success."""
    producer = await get_producer()
    if producer is None:
        return False
    try:
        await producer.send_and_wait(topic, event)
        return True
    except Exception as exc:
        logger.warning("kafka_publish_failed", topic=topic, error=str(exc))
        return False


async def publish_fraud_alert(alert_data: dict[str, Any]) -> bool:
    return await publish_event("fraud-alerts", alert_data)


async def publish_transaction_scored(tx_data: dict[str, Any]) -> bool:
    return await publish_event("transactions-scored", tx_data)
