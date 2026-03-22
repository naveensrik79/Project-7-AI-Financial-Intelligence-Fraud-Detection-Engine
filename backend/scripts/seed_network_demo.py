from __future__ import annotations

import asyncio
import datetime as dt
import time

import httpx
from sqlalchemy import select

from app.db.database import AsyncSessionLocal
from app.models.transaction import RiskLevel, Transaction


def main() -> None:
    base = "http://127.0.0.1:8000/api/v1"
    with httpx.Client(timeout=30.0) as client:
        login = client.post(
            f"{base}/auth/login",
            json={"email": "admin@finshield.local", "password": "Admin123!@#"},
        )
        login.raise_for_status()
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        entities = client.get(f"{base}/entities?page=1&page_size=40", headers=headers)
        entities.raise_for_status()
        ids = [row["id"] for row in entities.json().get("items", []) if row.get("id")]
        if len(ids) < 2:
            print("Not enough entities found.")
            return

        created = 0
        now = dt.datetime.utcnow().replace(microsecond=0).isoformat()
        channel_mix = ["wire", "ach", "online", "mobile", "pos", "atm"]
        risk_mix = ["medium", "high", "critical"]
        for i in range(min(120, len(ids) - 1)):
            channel = channel_mix[i % len(channel_mix)]
            risk_level = risk_mix[i % len(risk_mix)]
            payload = {
                "external_id": f"demo-net-{int(time.time())}-{i}",
                "source_entity_id": ids[i],
                "destination_entity_id": ids[i + 1],
                "amount": float(500 + (i % 50) * 75),
                "currency": "USD",
                "transaction_type": "transfer",
                "channel": channel,
                "status": "completed",
                "processed_at": now,
                "fraud_score": 0.65 if risk_level == "medium" else 0.91 if risk_level == "high" else 0.97,
                "risk_level": risk_level,
            }
            r = client.post(f"{base}/transactions", headers=headers, json=payload)
            if r.status_code == 200:
                created += 1

        # Keep risk labels deterministic for demo-net rows.
        async def normalize_demo_risk() -> int:
            async with AsyncSessionLocal() as session:
                rows = (
                    await session.execute(
                        select(Transaction).where(Transaction.external_id.ilike("demo-net-%"))
                    )
                ).scalars().all()
                for idx, tx in enumerate(rows):
                    r = idx % 3
                    if r == 0:
                        tx.risk_level = RiskLevel.medium
                        tx.fraud_score = 0.65
                    elif r == 1:
                        tx.risk_level = RiskLevel.high
                        tx.fraud_score = 0.91
                    else:
                        tx.risk_level = RiskLevel.critical
                        tx.fraud_score = 0.97
                await session.commit()
                return len(rows)

        updated = asyncio.run(normalize_demo_risk())
        print(f"Created {created} demo network transactions. Normalized {updated} demo rows with medium/high/critical risk mix.")


if __name__ == "__main__":
    main()
