import asyncio
import random
import uuid
import datetime
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from app.db.database import Base, DATABASE_URL
from app.models.entity import Entity, EntityType, RiskLevel as EntityRiskLevel, KYCStatus
from app.models.transaction import Transaction, TransactionType, Channel, TransactionStatus, RiskLevel as TxRiskLevel
from app.models.fraud_alert import FraudAlert, AlertType, AlertSeverity, AlertStatus
from app.models.scheduled_report import ScheduledReportTask, ReportType, ReportFormat, ReportFrequency

engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

async def seed_data():
    await init_db()
    print("Database schema created.")
    
    async with AsyncSessionLocal() as session:
        # Create Entities
        print("Seeding Entities...")
        entities = []
        for i in range(500):
            entity = Entity(
                id=uuid.uuid4(),
                external_id=f"ext_{uuid.uuid4().hex[:8]}",
                entity_type=random.choice(list(EntityType)),
                name=f"Entity {i}",
                email=f"contact{i}@example.com",
                country_code=random.choice(["US", "UK", "CA", "IN", "AU"]),
                risk_score=round(random.uniform(0.01, 0.99), 4),
                risk_level=random.choice(list(EntityRiskLevel)),
                is_watchlisted=random.random() > 0.95
            )
            entities.append(entity)
        session.add_all(entities)
        await session.commit()
        
        # Create Transactions
        print("Seeding Transactions...")
        now = datetime.datetime.utcnow()
        transactions = []
        alerts_to_create = []
        
        for i in range(10050):
            source = random.choice(entities)
            
            # Generate random date within the last 30 days
            days_ago = random.randint(0, 30)
            hours_ago = random.randint(0, 23)
            processed_time = now - datetime.timedelta(days=days_ago, hours=hours_ago)
            
            # Determine fraud characteristics
            is_fraudulent = random.random() > 0.97 # 3% fraud rate
            
            fraud_score = round(random.uniform(0.8, 1.0) if is_fraudulent else random.uniform(0.01, 0.4), 4)
            tx_risk_level = TxRiskLevel.critical if is_fraudulent else TxRiskLevel.low
            status = TransactionStatus.flagged if is_fraudulent else TransactionStatus.completed
            amount = round(random.uniform(10.0, 5000.0) if not is_fraudulent else random.uniform(1000.0, 20000.0), 2)
            
            tx = Transaction(
                id=uuid.uuid4(),
                external_id=f"tx_{i}_{uuid.uuid4().hex[:8]}",
                source_entity_id=source.id,
                amount=amount,
                currency="USD",
                transaction_type=random.choice(list(TransactionType)),
                channel=random.choice(list(Channel)),
                status=status,
                fraud_score=fraud_score,
                risk_level=tx_risk_level,
                processed_at=processed_time,
                created_at=processed_time
            )
            transactions.append(tx)
            
            if is_fraudulent:
                alert = FraudAlert(
                    id=uuid.uuid4(),
                    transaction_id=tx.id,
                    entity_id=source.id,
                    alert_type=random.choice(list(AlertType)),
                    severity=AlertSeverity.critical if fraud_score > 0.95 else AlertSeverity.high,
                    status=random.choice(list(AlertStatus)),
                    title=f"High Risk {tx.transaction_type.value} Detected",
                    description=f"Transaction flagged due to anomalous velocity and amount ({amount} USD).",
                    confidence_score=fraud_score,
                    created_at=processed_time
                )
                alerts_to_create.append(alert)
        
        # Batch inserting
        for i in range(0, len(transactions), 2000):
            session.add_all(transactions[i:i+2000])
            await session.commit()
            
        session.add_all(alerts_to_create)
        await session.commit()
        
        print(f"Seeded 500 Entities, {len(transactions)} Transactions, and {len(alerts_to_create)} Fraud Alerts.")

if __name__ == "__main__":
    asyncio.run(seed_data())
