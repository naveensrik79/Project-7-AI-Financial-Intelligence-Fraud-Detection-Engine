import asyncio
import random
import uuid
import datetime
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from app.db.database import Base, DATABASE_URL
from app.core.security import hash_password
from sqlalchemy import select, func
from app.models.entity import Entity, EntityType, RiskLevel as EntityRiskLevel, KYCStatus
from app.models.transaction import Transaction, TransactionType, Channel, TransactionStatus, RiskLevel as TxRiskLevel
from app.models.fraud_alert import FraudAlert, AlertType, AlertSeverity, AlertStatus
from app.models.scheduled_report import ScheduledReportTask, ReportType, ReportFormat, ReportFrequency
from app.models.case import Case, CaseStatus, CasePriority
from app.models.risk_score import RiskScore
from app.models.user import User, UserRole
from app.models.refresh_token import RefreshToken
from app.models.rule import Rule, RuleCategory, RuleSeverity
from app.models.ml_model import MLModel, MLModelType, MLModelStatus
from app.models.watchlist import Watchlist, WatchlistType
from app.models.notification import Notification, NotificationType
from app.models.webhook import Webhook
from app.models.audit_log import AuditLog
from app.models.rule_performance_daily import RulePerformanceDaily

engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

async def init_db():
    # Prefer Alembic migrations (Supabase/Postgres only).
    # The initial migration uses ORM metadata as the source of truth.
    try:
        import subprocess
        import sys

        backend_dir = Path(__file__).resolve().parent
        # Run Alembic in a separate process to avoid nested event-loop conflicts.
        subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                str(backend_dir / "alembic.ini"),
                "upgrade",
                "head",
            ],
            cwd=str(backend_dir),
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except Exception:
        # If Alembic fails, do not fall back to SQLite/local DB.
        raise

async def seed_data():
    await init_db()
    print("Database schema created.")
    
    async with AsyncSessionLocal() as session:
        # Seed users required for auth/login UI.
        print("Seeding Users...")
        admin_email = "admin@finshield.local"
        admin_password = "Admin123!@#"
        existing_admin = await session.scalar(select(User).where(User.email == admin_email))
        if not existing_admin:
            session.add(
                User(
                    email=admin_email,
                    password_hash=hash_password(admin_password),
                    first_name="Admin",
                    last_name="User",
                    role=UserRole.admin,
                    is_active=True,
                )
            )
            await session.commit()

        # Seed minimal catalog data so list pages aren't empty.
        print("Seeding Rules / Models / Watchlists / Notifications / Audit...")

        # Rules
        if await session.scalar(select(Rule).limit(1)) is None:
            session.add_all(
                [
                    Rule(
                        name="High Velocity Transfer",
                        description="Detect rapid transfers in short windows.",
                        category=RuleCategory.velocity,
                        conditions={"type": "velocity", "window_hours": 1, "min_count": 3},
                        actions={"action": "flag", "notify": True},
                        severity=RuleSeverity.high,
                        is_active=True,
                        priority=90,
                        hit_count=0,
                        false_positive_rate=0.05,
                    ),
                    Rule(
                        name="New Device High Amount",
                        description="Detect large transactions from new devices.",
                        category=RuleCategory.device,
                        conditions={"type": "device", "min_amount": 5000},
                        actions={"action": "alert", "notify": True},
                        severity=RuleSeverity.critical,
                        is_active=True,
                        priority=100,
                        hit_count=0,
                        false_positive_rate=0.1,
                    ),
                ]
            )
            await session.commit()

        # ML models (best-effort in Supabase environments with enum naming drift).
        if await session.scalar(select(MLModel).limit(1)) is None:
            try:
                session.add_all(
                    [
                        MLModel(
                            name="FraudClassifier",
                            model_type=MLModelType.fraud_classifier,
                            version="2.0.0",
                            status=MLModelStatus.active,
                            framework="xgboost",
                            metrics={"accuracy": 0.98, "precision": 0.85, "recall": 0.89, "f1": 0.87},
                            parameters={},
                            artifact_path="ml-models/fraud-classifier-2.0.0.onnx",
                            training_dataset_info={},
                            promoted_at=datetime.datetime.utcnow(),
                            promoted_by=None,
                        ),
                        MLModel(
                            name="AnomalyDetector",
                            model_type=MLModelType.anomaly_detector,
                            version="1.1.0",
                            status=MLModelStatus.active,
                            framework="isolation-forest",
                            metrics={"accuracy": 0.95, "precision": 0.75, "recall": 0.8, "f1": 0.77},
                            parameters={},
                            artifact_path="ml-models/anomaly-detector-1.1.0.onnx",
                            training_dataset_info={},
                            promoted_at=datetime.datetime.utcnow(),
                            promoted_by=None,
                        ),
                    ]
                )
                await session.commit()
            except Exception as exc:
                import traceback

                print("ML model seed skipped (fix enums / run migrations):", exc)
                traceback.print_exc()
                await session.rollback()

        # Watchlists
        if await session.scalar(select(Watchlist).limit(1)) is None:
            session.add_all(
                [
                    Watchlist(
                        list_name="OFAC Watchlist",
                        list_type=WatchlistType.sanctions,
                        entity_name="John Doe",
                        entity_identifiers={"name": "John Doe"},
                        source="manual",
                        match_score=None,
                        is_active=True,
                        expires_at=None,
                    ),
                    Watchlist(
                        list_name="Internal Blacklist",
                        list_type=WatchlistType.internal_blacklist,
                        entity_name="Acme Corp",
                        entity_identifiers={"name": "Acme Corp"},
                        source="internal",
                        match_score=None,
                        is_active=True,
                        expires_at=None,
                    ),
                ]
            )
            await session.commit()

        # Notifications + audit (tie system notification to admin when present)
        admin_user = await session.scalar(select(User).where(User.email == admin_email))
        admin_uid = admin_user.id if admin_user else None
        if await session.scalar(select(Notification).limit(1)) is None:
            session.add_all(
                [
                    Notification(
                        user_id=admin_uid,
                        type=NotificationType.system,
                        title="System ready",
                        message="FinShield AI backend has been initialized.",
                        is_read=False,
                        metadata_json={"app_env": "development"},
                    ),
                    AuditLog(
                        user_id=admin_uid,
                        action="seed_init",
                        resource_type="database",
                        resource_id=None,
                        details={"status": "ok"},
                        ip_address=None,
                        user_agent=None,
                    ),
                ]
            )
            await session.commit()

        # Rule performance daily aggregates (analytics / rule effectiveness)
        if await session.scalar(select(RulePerformanceDaily).limit(1)) is None:
            rules_for_perf = (await session.execute(select(Rule))).scalars().all()
            today = datetime.date.today()
            for rule in rules_for_perf:
                for d in range(30):
                    day = today - datetime.timedelta(days=d)
                    hits = random.randint(20, 400)
                    fpos = random.randint(0, 40)
                    evaluations = hits + fpos + random.randint(100, 800)
                    fpr = float(fpos) / float(evaluations) if evaluations else 0.0
                    session.add(
                        RulePerformanceDaily(
                            rule_id=rule.id,
                            day=day,
                            evaluations=evaluations,
                            hits=hits,
                            false_positives=fpos,
                            false_positive_rate=fpr,
                        )
                    )
            await session.commit()

        # Create Entities + Transactions (once; large dataset for dashboards / network graph)
        if await session.scalar(select(func.count()).select_from(Entity)) > 0:
            print("Entities already present; skipping bulk entity/transaction seed.")
        else:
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
                    is_watchlisted=random.random() > 0.95,
                )
                entities.append(entity)
            session.add_all(entities)
            await session.commit()

            print("Seeding Transactions...")
            now = datetime.datetime.utcnow()
            transactions = []
            alerts_to_create = []

            for i in range(10050):
                source = random.choice(entities)
                others = [e for e in entities if e.id != source.id]
                dest = random.choice(others) if others else source

                days_ago = random.randint(0, 30)
                hours_ago = random.randint(0, 23)
                processed_time = now - datetime.timedelta(days=days_ago, hours=hours_ago)

                is_fraudulent = random.random() > 0.97  # ~3% fraud rate

                fraud_score = round(random.uniform(0.8, 1.0) if is_fraudulent else random.uniform(0.01, 0.4), 4)
                tx_risk_level = TxRiskLevel.critical if is_fraudulent else TxRiskLevel.low
                status = TransactionStatus.flagged if is_fraudulent else TransactionStatus.completed
                amount = round(random.uniform(10.0, 5000.0) if not is_fraudulent else random.uniform(1000.0, 20000.0), 2)

                tx = Transaction(
                    id=uuid.uuid4(),
                    external_id=f"tx_{i}_{uuid.uuid4().hex[:8]}",
                    source_entity_id=source.id,
                    destination_entity_id=dest.id,
                    amount=amount,
                    currency="USD",
                    transaction_type=random.choice(list(TransactionType)),
                    channel=random.choice(list(Channel)),
                    status=status,
                    fraud_score=fraud_score,
                    risk_level=tx_risk_level,
                    processed_at=processed_time,
                    created_at=processed_time,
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
                        created_at=processed_time,
                    )
                    alerts_to_create.append(alert)

            for i in range(0, len(transactions), 2000):
                session.add_all(transactions[i : i + 2000])
                await session.commit()

            session.add_all(alerts_to_create)
            await session.commit()

            print(
                f"Seeded 500 Entities, {len(transactions)} Transactions, and {len(alerts_to_create)} Fraud Alerts."
            )

if __name__ == "__main__":
    asyncio.run(seed_data())
