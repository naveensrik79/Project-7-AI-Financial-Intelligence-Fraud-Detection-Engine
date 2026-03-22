"""
FinShield AI — Supabase Bulk Data Injection
============================================
Injects 50 000 transactions, 2 000 entities, 3 000+ alerts, 500 cases,
risk-score breakdowns, 90-day rule performance history, API keys, webhooks,
and comprehensive notifications so every dashboard chart has rich data.

Usage:
    cd backend
    python scripts/seed_supabase_bulk.py

The script is idempotent: it checks counts before inserting.
"""

import asyncio
import datetime
import random
import uuid
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# ── Make sure the backend package is importable ────────────────────────────────
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bcrypt as _bcrypt

def hash_password(password: str) -> str:
    return _bcrypt.hashpw(password.encode(), _bcrypt.gensalt(12)).decode()

from app.db.database import DATABASE_URL
from app.models.api_key import ApiKey as APIKey
from app.models.audit_log import AuditLog
from app.models.case import Case, CasePriority, CaseStatus
from app.models.entity import Entity, EntityType, KYCStatus
from app.models.entity import RiskLevel as EntityRiskLevel
from app.models.fraud_alert import AlertSeverity, AlertStatus, AlertType, FraudAlert
from app.models.ml_model import MLModel, MLModelStatus, MLModelType
from app.models.notification import Notification, NotificationType
from app.models.risk_score import RiskScore
from app.models.rule import Rule, RuleCategory, RuleSeverity
from app.models.rule_performance_daily import RulePerformanceDaily
from app.models.transaction import Channel, Transaction, TransactionStatus, TransactionType
from app.models.transaction import RiskLevel as TxRiskLevel
from app.models.user import User, UserRole
from app.models.watchlist import Watchlist, WatchlistType
from app.models.webhook import Webhook

# ── Config ─────────────────────────────────────────────────────────────────────
TARGET_ENTITIES    = 2_000
TARGET_TRANSACTIONS = 50_000
BATCH_SIZE         = 2_000
FRAUD_RATE         = 0.043      # 4.3 %
HISTORY_DAYS       = 90

COUNTRIES = [
    ("US", 0.28), ("GB", 0.10), ("CA", 0.08), ("AU", 0.07), ("IN", 0.07),
    ("NG", 0.06), ("RU", 0.05), ("CN", 0.05), ("BR", 0.05), ("DE", 0.04),
    ("FR", 0.03), ("MX", 0.03), ("ZA", 0.02), ("RO", 0.02), ("UA", 0.02),
    ("JP", 0.02), ("KR", 0.01),
]

ENTITY_NAMES = [
    "Apex Financial", "Blue Wave Capital", "ClearPath Bank", "Delta Commerce",
    "EdgeNet Payments", "FasTrack Solutions", "Global Bridge LLC", "Harbor Trust",
    "Inland Credit Co", "Juniper Holdings", "Keystone Ventures", "Lumen Finance",
    "Meridian Trade", "NovaPay Corp", "Orbit Lending", "Pinnacle Transfers",
    "Quantum Wallet", "Redwood Financial", "Summit Exchange", "TrueLine Bank",
]

FRAUD_PATTERNS = [
    "velocity_burst", "card_testing", "account_takeover", "round_amount",
    "unusual_hour", "cross_border", "impossible_travel", "new_device",
    "structured_amount", "dormant_account", "chargeback_risk", "mule_network",
]

rng = random.Random(42)


def weighted_country() -> str:
    r = rng.random()
    cumul = 0.0
    for code, weight in COUNTRIES:
        cumul += weight
        if r < cumul:
            return code
    return "US"


def fraud_score(is_fraud: bool) -> float:
    if is_fraud:
        return round(rng.triangular(0.72, 1.0, 0.92), 4)
    # Bimodal low distribution
    if rng.random() < 0.85:
        return round(rng.uniform(0.01, 0.25), 4)
    return round(rng.uniform(0.25, 0.55), 4)


def processed_at_distribution(now: datetime.datetime, day_offset: int) -> datetime.datetime:
    """Realistic hour-of-day weighting — more fraud at night."""
    hour_weights = [
        1, 1, 2, 2, 1, 1, 2, 3, 5, 7, 9, 10,
        10, 9, 8, 8, 9, 10, 9, 8, 7, 5, 3, 2,
    ]
    hour = rng.choices(range(24), weights=hour_weights, k=1)[0]
    minute = rng.randint(0, 59)
    second = rng.randint(0, 59)
    base = now - datetime.timedelta(days=day_offset)
    return base.replace(hour=hour, minute=minute, second=second, microsecond=0)


# ── Engine ─────────────────────────────────────────────────────────────────────
engine = create_async_engine(DATABASE_URL, echo=False, pool_pre_ping=True)
Session = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


# ── Helpers ────────────────────────────────────────────────────────────────────
async def count(session: AsyncSession, model) -> int:
    return (await session.scalar(select(func.count()).select_from(model))) or 0


# ── Seed functions ─────────────────────────────────────────────────────────────

async def seed_extra_users(session: AsyncSession) -> list[User]:
    """Ensure 8 users covering all roles exist."""
    EXTRA_USERS = [
        ("sarah.chen@finshield.ai",    "Sarah",   "Chen",     UserRole.analyst,      True,  True),
        ("james.wright@finshield.ai",  "James",   "Wright",   UserRole.investigator, True,  False),
        ("priya.kapoor@finshield.ai",  "Priya",   "Kapoor",   UserRole.analyst,      True,  True),
        ("tom.baker@finshield.ai",     "Tom",     "Baker",    UserRole.viewer,       True,  False),
        ("linda.ross@finshield.ai",    "Linda",   "Ross",     UserRole.investigator, True,  True),
        ("dev.admin@finshield.ai",     "Dev",     "Admin",    UserRole.admin,        False, False),
        ("nina.patel@finshield.ai",    "Nina",    "Patel",    UserRole.analyst,      True,  True),
    ]
    created: list[User] = []
    for email, first, last, role, active, mfa in EXTRA_USERS:
        exists = await session.scalar(select(User).where(User.email == email))
        if not exists:
            u = User(
                email=email, password_hash=hash_password("Analyst123!@#"),
                first_name=first, last_name=last, role=role,
                is_active=active, mfa_enabled=mfa,
                last_login_at=datetime.datetime.utcnow() - datetime.timedelta(hours=rng.randint(1, 72)),
            )
            session.add(u)
            created.append(u)
    if created:
        await session.commit()
        print(f"  + {len(created)} extra users")
    users = (await session.execute(select(User))).scalars().all()
    return list(users)


async def seed_entities(session: AsyncSession) -> list[Entity]:
    existing = await count(session, Entity)
    if existing >= TARGET_ENTITIES:
        print(f"  Entities: {existing} already present — skipping.")
        return (await session.execute(select(Entity))).scalars().all()

    needed = TARGET_ENTITIES - existing
    print(f"  Inserting {needed} entities …")
    batch: list[Entity] = []
    for i in range(needed):
        risk = round(rng.uniform(0.01, 0.99), 4)
        if risk < 0.3:
            level = EntityRiskLevel.low
        elif risk < 0.6:
            level = EntityRiskLevel.medium
        elif risk < 0.8:
            level = EntityRiskLevel.high
        else:
            level = EntityRiskLevel.critical

        idx = existing + i
        name_base = rng.choice(ENTITY_NAMES)
        batch.append(Entity(
            id=uuid.uuid4(),
            external_id=f"ext_{uuid.uuid4().hex[:10]}",
            entity_type=rng.choice(list(EntityType)),
            name=f"{name_base} {idx:04d}",
            email=f"contact{idx}@entity.example.com",
            phone=f"+1-555-{rng.randint(1000,9999)}-{rng.randint(1000,9999)}",
            country_code=weighted_country(),
            risk_score=risk,
            risk_level=level,
            is_watchlisted=rng.random() > 0.93,
            kyc_status=rng.choice(list(KYCStatus)),
            metadata={"segment": rng.choice(["retail", "corporate", "SME", "HNI"]), "source": "bulk_seed"},
        ))
        if len(batch) >= BATCH_SIZE:
            session.add_all(batch)
            await session.commit()
            batch = []
    if batch:
        session.add_all(batch)
        await session.commit()
    total = await count(session, Entity)
    print(f"  Entities total: {total}")
    return (await session.execute(select(Entity))).scalars().all()


async def seed_transactions(session: AsyncSession, entities: list[Entity]) -> list[Transaction]:
    existing = await count(session, Transaction)
    if existing >= TARGET_TRANSACTIONS:
        print(f"  Transactions: {existing} already present — skipping.")
        return []

    needed = TARGET_TRANSACTIONS - existing
    print(f"  Inserting {needed} transactions …")
    now = datetime.datetime.utcnow()
    fraud_txs: list[Transaction] = []
    batch: list[Transaction] = []

    for i in range(needed):
        source = rng.choice(entities)
        dest   = rng.choice(entities)
        is_fraud = rng.random() < FRAUD_RATE
        day_offset = rng.randint(0, HISTORY_DAYS - 1)
        proc = processed_at_distribution(now, day_offset)
        fs = fraud_score(is_fraud)
        amount = round(
            rng.triangular(500, 25_000, 4_500) if is_fraud
            else rng.triangular(5, 8_000, 350),
            2
        )
        if fs < 0.3:
            rl = TxRiskLevel.low
        elif fs < 0.6:
            rl = TxRiskLevel.medium
        elif fs < 0.8:
            rl = TxRiskLevel.high
        else:
            rl = TxRiskLevel.critical

        tx = Transaction(
            id=uuid.uuid4(),
            external_id=f"tx_{existing+i}_{uuid.uuid4().hex[:6]}",
            source_entity_id=source.id,
            destination_entity_id=dest.id if rng.random() > 0.15 else None,
            amount=amount,
            currency=rng.choices(["USD", "EUR", "GBP", "CAD", "AUD", "INR"], weights=[55,15,10,8,7,5])[0],
            transaction_type=rng.choice(list(TransactionType)),
            channel=rng.choices(list(Channel), weights=[20,25,18,12,15,10])[0],
            status=TransactionStatus.flagged if is_fraud else rng.choices(
                [TransactionStatus.completed, TransactionStatus.pending, TransactionStatus.failed],
                weights=[88, 8, 4]
            )[0],
            merchant_category_code=str(rng.randint(1000, 9999)),
            ip_address=f"{rng.randint(1,254)}.{rng.randint(0,254)}.{rng.randint(0,254)}.{rng.randint(1,254)}",
            country_code=source.country_code,
            card_present=rng.random() > 0.5,
            fraud_score=fs,
            risk_level=rl,
            processed_at=proc,
            created_at=proc,
        )
        batch.append(tx)
        if is_fraud:
            fraud_txs.append(tx)

        if len(batch) >= BATCH_SIZE:
            session.add_all(batch)
            await session.commit()
            print(f"    … committed {existing + i + 1} total")
            batch = []

    if batch:
        session.add_all(batch)
        await session.commit()

    total = await count(session, Transaction)
    print(f"  Transactions total: {total} ({len(fraud_txs)} fraudulent in this batch)")
    return fraud_txs


async def seed_alerts(
    session: AsyncSession,
    fraud_txs: list[Transaction],
    entities: list[Entity],
    users: list[User],
) -> list[FraudAlert]:
    existing = await count(session, FraudAlert)
    if existing >= 2_000:
        print(f"  Alerts: {existing} already present — skipping.")
        return (await session.execute(select(FraudAlert))).scalars().all()

    analysts = [u for u in users if u.role in (UserRole.analyst, UserRole.investigator)]
    batch: list[FraudAlert] = []

    for tx in fraud_txs:
        fs = float(tx.fraud_score or 0.5)
        if fs >= 0.9:
            sev = AlertSeverity.critical
        elif fs >= 0.75:
            sev = AlertSeverity.high
        elif fs >= 0.55:
            sev = AlertSeverity.medium
        else:
            sev = AlertSeverity.low

        pattern = rng.choice(FRAUD_PATTERNS)
        status  = rng.choices(
            list(AlertStatus),
            weights=[35, 20, 10, 15, 10, 10]
        )[0]
        assigned = rng.choice(analysts) if analysts and rng.random() > 0.4 else None
        resolved_by = rng.choice(users) if status in (
            AlertStatus.resolved_fraud, AlertStatus.resolved_false_positive, AlertStatus.dismissed
        ) else None

        batch.append(FraudAlert(
            id=uuid.uuid4(),
            transaction_id=tx.id,
            entity_id=tx.source_entity_id,
            alert_type=rng.choice(list(AlertType)),
            severity=sev,
            status=status,
            title=f"{pattern.replace('_', ' ').title()} Detected — {tx.amount:.0f} {tx.currency}",
            description=(
                f"Transaction {tx.external_id} flagged: {pattern} pattern detected. "
                f"Fraud score {fs:.3f}. Amount {tx.amount:.2f} {tx.currency} "
                f"via {tx.channel.value} channel."
            ),
            confidence_score=round(fs + rng.uniform(-0.05, 0.05), 4),
            evidence={
                "pattern": pattern,
                "fraud_score": fs,
                "amount": float(tx.amount),
                "channel": tx.channel.value,
                "ip_address": tx.ip_address,
            },
            assigned_to=assigned.id if assigned else None,
            resolved_by=resolved_by.id if resolved_by else None,
            resolved_at=tx.processed_at + datetime.timedelta(hours=rng.randint(1, 72)) if resolved_by else None,
            resolution_notes="Confirmed fraudulent transaction — entity blocked." if status == AlertStatus.resolved_fraud else None,
            created_at=tx.processed_at,
            updated_at=tx.processed_at + datetime.timedelta(hours=rng.randint(0, 48)),
        ))

    if batch:
        for i in range(0, len(batch), BATCH_SIZE):
            session.add_all(batch[i:i + BATCH_SIZE])
            await session.commit()

    total = await count(session, FraudAlert)
    print(f"  Alerts total: {total}")
    return (await session.execute(select(FraudAlert))).scalars().all()


async def seed_cases(
    session: AsyncSession,
    alerts: list[FraudAlert],
    users: list[User],
) -> None:
    existing = await count(session, Case)
    if existing >= 300:
        print(f"  Cases: {existing} already present — skipping.")
        return

    needed = min(500 - existing, len(alerts) // 3)
    if needed <= 0:
        return

    analysts = [u for u in users if u.role in (UserRole.analyst, UserRole.investigator, UserRole.admin)]
    today = datetime.date.today()
    batch: list[Case] = []

    CASE_TITLES = [
        "Suspected Money Mule Ring — {count} linked accounts",
        "Card Testing Attack from {country}",
        "Account Takeover Campaign — {count} affected entities",
        "Cross-Border Structuring Pattern — {amount}k at risk",
        "POS Terminal Compromise — {count} transactions",
        "SIM Swap Fraud Cluster — {count} victims",
        "Business Email Compromise — {amount}k diverted",
        "Crypto Conversion Layering — {count} hops",
        "Chargeback Abuse Network — {count} merchants",
        "Dormant Account Exploitation — {count} accounts",
        "Synthetic Identity Ring — {count} fabricated IDs",
        "Insider Threat Investigation — {count} flagged actions",
    ]

    for i in range(needed):
        alert_group = rng.sample(alerts, min(rng.randint(2, 8), len(alerts)))
        total_amt = sum(float((getattr(a, "evidence", None) or {}).get("amount", 5000)) for a in alert_group)
        title_template = rng.choice(CASE_TITLES)
        title = title_template.format(
            count=len(alert_group),
            country=weighted_country(),
            amount=int(total_amt / 1000),
        )
        created_days_ago = rng.randint(1, HISTORY_DAYS)
        created_at = datetime.datetime.utcnow() - datetime.timedelta(days=created_days_ago)
        status = rng.choices(
            list(CaseStatus),
            weights=[20, 25, 15, 10, 20, 10]
        )[0]
        assigned = rng.choice(analysts) if analysts else None

        batch.append(Case(
            id=uuid.uuid4(),
            case_number=f"CASE-{today.strftime('%Y%m%d')}-{(existing + i + 1):04d}",
            title=title,
            description=f"Investigation opened for {len(alert_group)} related fraud alerts totalling ${total_amt:,.0f}.",
            status=status,
            priority=rng.choice(list(CasePriority)),
            assigned_to=assigned.id if assigned else None,
            total_amount_at_risk=round(total_amt, 2),
            alert_ids=[str(a.id) for a in alert_group],
            timeline=[
                {
                    "timestamp": created_at.isoformat(),
                    "event": "Case opened",
                    "user": assigned.email if assigned else "system",
                }
            ],
            findings="Ongoing investigation." if status not in (
                CaseStatus.closed_confirmed_fraud, CaseStatus.closed_false_positive
            ) else f"Investigation concluded: {status.value.replace('_', ' ')}.",
            created_by=assigned.id if assigned else users[0].id,
            closed_at=created_at + datetime.timedelta(days=rng.randint(3, 30)) if status in (
                CaseStatus.closed_confirmed_fraud, CaseStatus.closed_false_positive
            ) else None,
            created_at=created_at,
            updated_at=created_at + datetime.timedelta(hours=rng.randint(1, 72)),
        ))

    for i in range(0, len(batch), BATCH_SIZE):
        session.add_all(batch[i:i + BATCH_SIZE])
        await session.commit()
    print(f"  Cases total: {await count(session, Case)}")


async def seed_risk_scores(
    session: AsyncSession,
    entities: list[Entity],
) -> None:
    existing = await count(session, RiskScore)
    if existing >= 5_000:
        print(f"  RiskScores: {existing} already present — skipping.")
        return

    needed = min(10_000 - existing, len(entities) * 5)
    print(f"  Inserting {needed} risk scores …")
    now = datetime.datetime.utcnow()
    batch: list[RiskScore] = []

    for i in range(needed):
        entity = rng.choice(entities)
        ml_s   = round(rng.uniform(0.01, 0.99), 4)
        rule_s = round(rng.uniform(0.0, min(ml_s + 0.2, 1.0)), 4)
        vel_s  = round(rng.uniform(0.0, 0.8), 4)
        beh_s  = round(rng.uniform(0.0, 0.6), 4)
        net_s  = round(rng.uniform(0.0, 0.5), 4)
        overall = round(
            0.35 * ml_s + 0.25 * rule_s + 0.20 * vel_s + 0.12 * beh_s + 0.08 * net_s, 4
        )
        factors = []
        if ml_s > 0.7:
            factors.append({"factor": "ml_model_score", "weight": 0.35, "value": ml_s})
        if vel_s > 0.5:
            factors.append({"factor": "velocity_anomaly", "weight": 0.20, "value": vel_s})
        if net_s > 0.4:
            factors.append({"factor": "network_centrality", "weight": 0.08, "value": net_s})

        created_at = now - datetime.timedelta(days=rng.randint(0, HISTORY_DAYS))
        batch.append(RiskScore(
            id=uuid.uuid4(),
            entity_id=entity.id,
            transaction_id=None,
            overall_score=overall,
            component_scores={
                "ml_score": ml_s, "rule_score": rule_s, "velocity_score": vel_s,
                "behavioral_score": beh_s, "network_score": net_s,
            },
            risk_factors=factors,
            model_version="v2.1.0",
            explanation=(
                f"Entity risk driven primarily by ML ({ml_s:.2f}) "
                f"and velocity ({vel_s:.2f}) signals."
            ),
            created_at=created_at,
        ))
        if len(batch) >= BATCH_SIZE:
            session.add_all(batch)
            await session.commit()
            batch = []
    if batch:
        session.add_all(batch)
        await session.commit()
    print(f"  RiskScores total: {await count(session, RiskScore)}")


async def seed_rule_performance(session: AsyncSession) -> None:
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    existing = await count(session, RulePerformanceDaily)
    if existing >= 1_000:
        print(f"  RulePerformanceDaily: {existing} already present — skipping.")
        return

    rules = (await session.execute(select(Rule))).scalars().all()
    today = datetime.date.today()
    batch: list[dict] = []

    for rule in rules:
        for d in range(HISTORY_DAYS):
            day = today - datetime.timedelta(days=d)
            hits = rng.randint(30, 600)
            fpos = rng.randint(0, max(1, int(hits * float(rule.false_positive_rate or 0.1))))
            evals = hits + fpos + rng.randint(200, 2000)
            fpr = float(fpos) / float(evals) if evals else 0.0
            now_ts = datetime.datetime.utcnow()
            batch.append({
                "id": uuid.uuid4(), "rule_id": rule.id, "day": day,
                "evaluations": evals, "hits": hits, "false_positives": fpos,
                "false_positive_rate": fpr, "created_at": now_ts, "updated_at": now_ts,
            })

    for i in range(0, len(batch), BATCH_SIZE):
        chunk = batch[i:i + BATCH_SIZE]
        stmt = pg_insert(RulePerformanceDaily).values(chunk).on_conflict_do_nothing(
            index_elements=["rule_id", "day"]
        )
        await session.execute(stmt)
        await session.commit()
    print(f"  RulePerformanceDaily total: {await count(session, RulePerformanceDaily)}")


async def seed_extra_ml_models(session: AsyncSession) -> None:
    existing = await count(session, MLModel)
    if existing >= 5:
        return
    extra = [
        ("RiskScorer", MLModelType.risk_scorer, "1.4.0", 0.856, 0.891, 0.832, 0.881, "lightgbm"),
        ("BehavioralProfiler", MLModelType.behavioral_profiler, "1.0.1", 0.802, 0.843, 0.791, 0.816, "pytorch"),
        ("NetworkAnalyzer", MLModelType.fraud_classifier, "0.9.3", 0.779, 0.831, 0.762, 0.795, "sklearn"),
    ]
    for name, mtype, ver, f1, auc, prec, rec, fw in extra:
        exists = await session.scalar(select(MLModel).where(MLModel.name == name))
        if not exists:
            try:
                session.add(MLModel(
                    name=name, model_type=mtype, version=ver,
                    status=MLModelStatus.active, framework=fw,
                    metrics={"f1": f1, "auc_roc": auc, "precision": prec, "recall": rec},
                    parameters={}, artifact_path=f"ml-models/{name.lower()}-{ver}.onnx",
                    training_dataset_info={}, promoted_at=datetime.datetime.utcnow(),
                ))
                await session.commit()
            except Exception as e:
                await session.rollback()
                print(f"    ML model {name} skipped: {e}")
    print(f"  MLModels total: {await count(session, MLModel)}")


async def seed_api_keys(session: AsyncSession, users: list[User]) -> None:
    existing = await count(session, APIKey)
    if existing >= 5:
        print(f"  APIKeys: {existing} already present — skipping.")
        return
    admin = next((u for u in users if u.role == UserRole.admin and u.is_active), users[0])
    keys = [
        ("Monitoring Key",          "read:transactions,read:alerts"),
        ("Dashboard Integration",   "read:all"),
        ("Webhook Delivery",        "write:webhooks"),
        ("SIEM Export",             "read:audit"),
        ("ML Pipeline",             "read:models,write:models"),
    ]
    for name, scopes in keys:
        exists = await session.scalar(select(APIKey).where(APIKey.name == name))
        if not exists:
            raw = f"fs_{uuid.uuid4().hex}"
            session.add(APIKey(
                id=uuid.uuid4(), name=name, key_hash=hash_password(raw),
                key_prefix=raw[:12], user_id=admin.id, created_by=admin.id,
                scopes=scopes.split(","),
            ))
    await session.commit()
    print(f"  APIKeys total: {await count(session, APIKey)}")


async def seed_webhooks(session: AsyncSession, users: list[User]) -> None:
    existing = await count(session, Webhook)
    if existing >= 5:
        return
    admin = next((u for u in users if u.role == UserRole.admin and u.is_active), users[0])
    hooks = [
        ("Slack Alerts",    "https://hooks.slack.com/services/EXAMPLE/WEBHOOK/URL",
         ["fraud_alert.created", "fraud_alert.escalated"],     "active"),
        ("PagerDuty",       "https://events.pagerduty.com/v2/enqueue",
         ["fraud_alert.critical"],                              "active"),
        ("SIEM Integration","https://siem.internal.example.com/webhook",
         ["fraud_alert.*", "case.updated"],                     "active"),
        ("MS Teams",        "https://outlook.office.com/webhook/EXAMPLE",
         ["case.created", "case.escalated"],                    "active"),
        ("Audit Logger",    "https://audit.internal.example.com/ingest",
         ["user.login", "rule.updated", "model.promoted"],      "active"),
    ]
    for name, url, events, _status in hooks:
        exists = await session.scalar(select(Webhook).where(Webhook.name == name))
        if not exists:
            session.add(Webhook(
                id=uuid.uuid4(), name=name, url=url,
                events=events, secret=uuid.uuid4().hex,
                is_active=True, created_by=admin.id,
                last_triggered_at=datetime.datetime.utcnow() - datetime.timedelta(hours=rng.randint(1, 48)),
            ))
    await session.commit()
    print(f"  Webhooks total: {await count(session, Webhook)}")


async def seed_notifications(session: AsyncSession, users: list[User]) -> None:
    existing = await count(session, Notification)
    if existing >= 200:
        return
    batch: list[Notification] = []
    types_msgs = [
        (NotificationType.fraud_alert, "New critical fraud alert", "Entity {e} flagged — score {s:.2f}"),
        (NotificationType.case_update, "Case status updated", "Case CASE-{d}-{n:04d} moved to {st}"),
        (NotificationType.rule_trigger, "Rule triggered", "Rule '{r}' hit {h} times today"),
        (NotificationType.system, "System health check", "All services operating normally"),
        (NotificationType.model_update, "Model promoted", "XGBoost v{v} promoted to active"),
    ]
    rules = (await session.execute(select(Rule))).scalars().all()
    now = datetime.datetime.utcnow()
    for user in users:
        for _ in range(rng.randint(5, 20)):
            ntype, title, msg_tmpl = rng.choice(types_msgs)
            msg = msg_tmpl.format(
                e=f"Entity {rng.randint(1000,9999)}", s=rng.uniform(0.7, 0.99),
                d=now.strftime("%Y%m%d"), n=rng.randint(1, 500),
                st=rng.choice(["In Progress", "Escalated", "Resolved"]),
                r=rng.choice(rules).name if rules else "High Velocity",
                h=rng.randint(10, 200), v=f"{rng.randint(2,4)}.{rng.randint(0,5)}.0",
            )
            batch.append(Notification(
                user_id=user.id, type=ntype, title=title, message=msg,
                is_read=rng.random() > 0.4,
                created_at=now - datetime.timedelta(hours=rng.randint(1, 240)),
            ))
    session.add_all(batch)
    await session.commit()
    print(f"  Notifications total: {await count(session, Notification)}")


async def seed_audit_logs(session: AsyncSession, users: list[User]) -> None:
    existing = await count(session, AuditLog)
    if existing >= 500:
        return
    actions = [
        ("login", "user"), ("logout", "user"), ("view", "transaction"),
        ("update_status", "fraud_alert"), ("create", "rule"), ("promote", "ml_model"),
        ("assign", "case"), ("export", "report"), ("update", "settings"),
        ("create", "api_key"), ("revoke", "api_key"),
    ]
    now = datetime.datetime.utcnow()
    batch = [
        AuditLog(
            user_id=rng.choice(users).id,
            action=action,
            resource_type=rtype,
            resource_id=uuid.uuid4(),
            details={"source": "bulk_seed", "index": i},
            ip_address=f"{rng.randint(10,254)}.{rng.randint(0,254)}.{rng.randint(0,254)}.{rng.randint(1,254)}",
            user_agent="Mozilla/5.0 (FinShield Dashboard)",
            created_at=now - datetime.timedelta(hours=rng.randint(1, HISTORY_DAYS * 24)),
        )
        for i, (action, rtype) in enumerate(
            rng.choices(actions, k=min(2000 - existing, 2000))
        )
    ]
    for i in range(0, len(batch), BATCH_SIZE):
        session.add_all(batch[i:i + BATCH_SIZE])
        await session.commit()
    print(f"  AuditLogs total: {await count(session, AuditLog)}")


# ── Main ───────────────────────────────────────────────────────────────────────
async def main() -> None:
    print("=" * 60)
    print("FinShield AI — Supabase Bulk Data Injection")
    print("=" * 60)

    async with Session() as session:
        print("\n[1] Users")
        users = await seed_extra_users(session)

        print("\n[2] Entities")
        entities = await seed_entities(session)

        print("\n[3] ML Models")
        await seed_extra_ml_models(session)

        print("\n[4] Transactions")
        fraud_txs = await seed_transactions(session, entities)

        print("\n[5] Alerts")
        # If no fraud_txs returned (already seeded), fetch existing fraud txs
        if not fraud_txs:
            result = await session.execute(
                select(Transaction).where(Transaction.status == TransactionStatus.flagged).limit(5000)
            )
            fraud_txs = result.scalars().all()
        alerts = await seed_alerts(session, fraud_txs, entities, users)

        print("\n[6] Cases")
        await seed_cases(session, alerts, users)

        print("\n[7] Risk Scores")
        await seed_risk_scores(session, entities)

        print("\n[8] Rule Performance (90-day history)")
        await seed_rule_performance(session)

        print("\n[9] API Keys")
        await seed_api_keys(session, users)

        print("\n[10] Webhooks")
        await seed_webhooks(session, users)

        print("\n[11] Notifications")
        await seed_notifications(session, users)

        print("\n[12] Audit Logs")
        await seed_audit_logs(session, users)

    print("\n" + "=" * 60)
    print("Bulk seed complete.")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
