"""Top-up seed script: adds missing data to sparse tables in PostgreSQL."""
import asyncio
import random
import uuid
import datetime
from sqlalchemy import select, func
from app.db.database import AsyncSessionLocal
from app.models.rule import Rule, RuleCategory, RuleSeverity
from app.models.case import Case, CaseStatus, CasePriority
from app.models.risk_score import RiskScore
from app.models.entity import Entity
from app.models.transaction import Transaction
from app.models.webhook import Webhook
from app.models.watchlist import Watchlist, WatchlistType
from app.models.user import User

EXTRA_RULES = [
    ("Cross-Border Large Transfer", "Flag high-value international transfers.", RuleCategory.geography,
     {"type": "geo", "blocked_countries": ["NG", "RU", "CN"], "min_amount": 10000}, RuleSeverity.high, 80, 220, 0.08),
    ("Round Amount Pattern", "Detect structuring via round amounts.", RuleCategory.amount,
     {"type": "amount", "round_multiple": 1000}, RuleSeverity.medium, 70, 140, 0.12),
    ("Unusual Hours Transfer", "Transactions between 2am-5am.", RuleCategory.pattern,
     {"type": "time", "hour_start": 2, "hour_end": 5}, RuleSeverity.medium, 60, 85, 0.15),
    ("Card Testing Pattern", "Multiple small transactions in 5 minutes.", RuleCategory.velocity,
     {"type": "velocity", "window_minutes": 5, "min_count": 5, "max_amount": 20}, RuleSeverity.critical, 100, 310, 0.03),
    ("New Account Large Transfer", "Large transfer from accounts <30 days old.", RuleCategory.pattern,
     {"type": "account_age", "max_age_days": 30, "min_amount": 3000}, RuleSeverity.high, 85, 195, 0.07),
    ("ATM Rapid Withdrawals", "Multiple ATM withdrawals within 1 hour.", RuleCategory.velocity,
     {"type": "velocity", "channel": "atm", "window_hours": 1, "min_count": 3}, RuleSeverity.high, 75, 160, 0.06),
    ("VPN/Proxy Detected", "Transaction from known VPN/proxy IP.", RuleCategory.device,
     {"type": "ip_risk", "vpn_detected": True}, RuleSeverity.medium, 55, 90, 0.20),
    ("Dormant Account Activity", "Activity after 90+ days of inactivity.", RuleCategory.pattern,
     {"type": "dormant", "inactive_days": 90}, RuleSeverity.medium, 50, 75, 0.18),
    ("High-Risk Merchant Category", "Transaction to high-risk MCC codes.", RuleCategory.pattern,
     {"type": "mcc", "high_risk_mcc": ["7995", "6012", "6211"]}, RuleSeverity.high, 78, 130, 0.09),
    ("Chargeback Risk Pattern", "Entity with 2+ chargebacks in 30 days.", RuleCategory.velocity,
     {"type": "chargeback", "window_days": 30, "min_count": 2}, RuleSeverity.critical, 95, 45, 0.04),
]

EXTRA_WATCHLISTS = [
    ("UN Sanctions", WatchlistType.sanctions, "Zhang Wei", {"name": "Zhang Wei", "aliases": ["Z. Wei"]}, "UN Security Council"),
    ("PEP List", WatchlistType.pep, "Carlos Mendez", {"name": "Carlos Mendez", "country": "MX"}, "PEP Database"),
    ("Adverse Media", WatchlistType.adverse_media, "Global Trade LLC", {"name": "Global Trade LLC"}, "Reuters Screening"),
    ("Internal Greylist", WatchlistType.custom, "Tech Imports Co", {"name": "Tech Imports Co"}, "internal"),
    ("EU Sanctions", WatchlistType.sanctions, "Viktor Petrov", {"name": "Viktor Petrov", "nationality": "RU"}, "EU Official Journal"),
]

CASE_TITLES = [
    "Suspected Account Takeover - Multiple Login Failures",
    "Money Mule Network - Cross-Border Transfers",
    "Card Testing Ring - 47 Small Transactions",
    "First-Party Fraud - Chargeback Pattern",
    "Business Email Compromise - Wire Transfer",
    "Identity Theft - New Account Fraud",
    "Structuring - Multiple Cash Deposits",
    "Synthetic Identity Fraud - Credit Application",
    "Refund Fraud - Merchandise Not Returned",
    "Romance Scam - Gift Card Transfers",
    "Investment Fraud - Pig Butchering Scheme",
    "Phishing Attack - Credential Compromise",
    "Insider Threat - Employee Data Access",
    "Payment Diversion - Vendor Impersonation",
    "Cryptocurrency Laundering - Rapid Exchange",
    "Organized Retail Crime - Gift Card Draining",
    "Account Farming - Bot Registration",
    "Triangulation Fraud - Marketplace Scam",
    "Chargeback Fraud - CNP Transactions",
    "Friendly Fraud - Dispute Abuse",
]


async def topup():
    async with AsyncSessionLocal() as session:
        admin = await session.scalar(select(User).limit(1))
        admin_id = admin.id if admin else None

        # Add extra rules
        existing_rules = await session.scalar(select(func.count()).select_from(Rule))
        if existing_rules < 8:
            for name, desc, cat, cond, sev, pri, hits, fpr in EXTRA_RULES:
                session.add(Rule(
                    name=name, description=desc, category=cat,
                    conditions=cond, actions={"action": "flag", "notify": True},
                    severity=sev, is_active=True, priority=pri,
                    hit_count=hits, false_positive_rate=fpr,
                    created_by=admin_id,
                ))
            await session.commit()
            print(f"Added {len(EXTRA_RULES)} rules")

        # Add more watchlists
        existing_wl = await session.scalar(select(func.count()).select_from(Watchlist))
        if existing_wl < 10:
            for lname, ltype, ename, eids, src in EXTRA_WATCHLISTS:
                session.add(Watchlist(
                    list_name=lname, list_type=ltype, entity_name=ename,
                    entity_identifiers=eids, source=src, is_active=True
                ))
            await session.commit()
            print(f"Added {len(EXTRA_WATCHLISTS)} watchlists")

        # Add risk scores
        existing_rs = await session.scalar(select(func.count()).select_from(RiskScore))
        if existing_rs < 100:
            entities = (await session.execute(select(Entity).limit(100))).scalars().all()
            txs = (await session.execute(select(Transaction).limit(100))).scalars().all()
            for i, ent in enumerate(entities[:50]):
                tx = txs[i] if i < len(txs) else None
                score = round(random.uniform(0.1, 0.95), 4)
                factors = ["high_amount", "new_device"] if score > 0.7 else ["velocity"]
                session.add(RiskScore(
                    entity_id=ent.id,
                    transaction_id=tx.id if tx else None,
                    overall_score=score,
                    component_scores={
                        "ml_score": round(score * 0.8, 4),
                        "rule_score": round(score * 0.7, 4),
                        "velocity_score": round(random.uniform(0.0, 0.5), 4),
                    },
                    risk_factors=factors,
                    model_version="2.0.0",
                    explanation="Composite risk from ML and rule signals",
                ))
            await session.commit()
            print("Added 50 risk scores")

        # Add cases
        existing_cases = await session.scalar(select(func.count()).select_from(Case))
        if existing_cases < 20:
            now = datetime.datetime.now(datetime.UTC)
            statuses = list(CaseStatus)
            priorities = list(CasePriority)
            for i, title in enumerate(CASE_TITLES):
                status = statuses[i % len(statuses)]
                priority = priorities[i % len(priorities)]
                day_str = datetime.date.today().strftime("%Y%m%d")
                session.add(Case(
                    case_number=f"CASE-{day_str}-{2000 + i}",
                    title=title,
                    description=f"Investigation case for detected suspicious activity pattern #{i+1}.",
                    status=status,
                    priority=priority,
                    assigned_to=admin_id,
                    total_amount_at_risk=round(random.uniform(1000, 100000), 2),
                    alert_ids=[],
                    timeline=[{"event": "opened", "at": now.isoformat(), "by": "system"}],
                    findings="Under investigation." if status not in (CaseStatus.closed_confirmed_fraud, CaseStatus.closed_false_positive) else "Investigation complete.",
                    created_by=admin_id,
                ))
            await session.commit()
            print(f"Added {len(CASE_TITLES)} cases")

        # Add webhooks
        existing_wh = await session.scalar(select(func.count()).select_from(Webhook))
        if existing_wh < 3:
            for wname, wurl, wevents in [
                ("Slack Alerts", "https://hooks.slack.com/services/demo/webhook", ["fraud_alert", "case_update"]),
                ("PagerDuty", "https://events.pagerduty.com/v2/enqueue", ["fraud_alert"]),
                ("SIEM Integration", "https://siem.internal/api/events", ["fraud_alert", "case_update", "system"]),
            ]:
                session.add(Webhook(
                    name=wname, url=wurl, events=wevents,
                    secret=uuid.uuid4().hex,
                    is_active=True, failure_count=0,
                    created_by=admin_id,
                ))
            await session.commit()
            print("Added 3 webhooks")

        # Final counts
        for tname, cls in [
            ("rules", Rule), ("watchlists", Watchlist), ("risk_scores", RiskScore),
            ("cases", Case), ("webhooks", Webhook),
        ]:
            cnt = await session.scalar(select(func.count()).select_from(cls))
            print(f"{tname}: {cnt} rows")


asyncio.run(topup())
