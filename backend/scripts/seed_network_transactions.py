import asyncio
import datetime
import random
import uuid

from sqlalchemy import select

from app.db.database import AsyncSessionLocal
from app.models.entity import Entity
from app.models.transaction import (
    Channel,
    Transaction,
    TransactionStatus,
    TransactionType,
    RiskLevel as TxRiskLevel,
)


async def seed_connections_transactions(count: int = 800) -> None:
    async with AsyncSessionLocal() as session:
        entities = (await session.execute(select(Entity).limit(3000))).scalars().all()
        if len(entities) < 2:
            print("[seed_network_transactions] Not enough entities to seed connections.")
            return

        now = datetime.datetime.now(datetime.timezone.utc)

        created = 0
        txns: list[Transaction] = []
        for i in range(count):
            source = random.choice(entities)
            destination = random.choice(entities)
            if destination.id == source.id:
                continue

            days_ago = random.randint(0, 30)
            hours_ago = random.randint(0, 23)
            processed_time = now - datetime.timedelta(days=days_ago, hours=hours_ago)

            is_fraud = random.random() > 0.94  # small fraud presence
            fraud_score = round(random.uniform(0.7, 0.99) if is_fraud else random.uniform(0.01, 0.35), 4)
            tx_risk_level = TxRiskLevel.critical if is_fraud else TxRiskLevel.low
            status = TransactionStatus.flagged if is_fraud else TransactionStatus.completed
            amount = round(random.uniform(20.0, 8000.0) if not is_fraud else random.uniform(500.0, 25000.0), 2)

            tx = Transaction(
                id=uuid.uuid4(),
                external_id=f"seed_conn_tx_{i}_{uuid.uuid4().hex[:10]}",
                source_entity_id=source.id,
                destination_entity_id=destination.id,
                amount=amount,
                currency="USD",
                transaction_type=random.choice(list(TransactionType)),
                channel=random.choice(list(Channel)),
                status=status,
                fraud_score=fraud_score,
                risk_level=tx_risk_level,
                processed_at=processed_time,
                created_at=processed_time,
                ip_address=None,
                device_fingerprint=None,
                geolocation_lat=None,
                geolocation_lng=None,
                country_code=None,
                card_present=None,
                merchant_category_code=None,
                description=None,
            )
            txns.append(tx)
            created += 1

        if not txns:
            return

        print(f"[seed_network_transactions] inserting {len(txns)} transactions with destination_entity_id set…")
        session.add_all(txns)
        await session.commit()
        print("[seed_network_transactions] done.")


if __name__ == "__main__":
    asyncio.run(seed_connections_transactions())

