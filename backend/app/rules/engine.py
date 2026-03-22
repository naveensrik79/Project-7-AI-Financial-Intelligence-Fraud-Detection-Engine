"""Rules engine orchestrator — loads active rules and runs them against transactions."""
from __future__ import annotations
from typing import Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.rule import Rule
from app.rules.evaluator import evaluate_rule_conditions


async def run_rules_engine(session: AsyncSession, tx: Any, entity: Any) -> dict[str, Any]:
    """Evaluate all active rules against a transaction. Returns matched rules and actions."""
    rules = (
        await session.execute(
            select(Rule).where(Rule.is_active == True).order_by(Rule.priority.desc())
        )
    ).scalars().all()

    matched: list[dict[str, Any]] = []
    actions: list[str] = []
    risk_adjustment = 0.0

    # Build a flat tx dict for the condition evaluator
    tx_dict: dict[str, Any] = tx if isinstance(tx, dict) else {
        c.key: getattr(tx, c.key) for c in tx.__table__.columns
    } if hasattr(tx, "__table__") else {}
    if entity and not isinstance(entity, dict):
        tx_dict.setdefault("entity_risk_score", getattr(entity, "risk_score", None))
        tx_dict.setdefault("entity_kyc_status", getattr(entity, "kyc_status", None))

    for rule in rules:
        try:
            conditions = rule.conditions if isinstance(rule.conditions, dict) else {}
            hit = evaluate_rule_conditions(conditions, tx_dict)
            if hit:
                matched.append({"rule_id": str(rule.id), "rule_name": rule.name, "severity": str(rule.severity)})
                rule_actions = rule.actions if isinstance(rule.actions, dict) else {}
                action = rule_actions.get("action", "flag")
                if action not in actions:
                    actions.append(action)
                risk_adjustment += 0.1
        except Exception:
            continue

    return {
        "matched_rules": matched,
        "actions": actions,
        "risk_adjustment": min(risk_adjustment, 0.5),
        "rule_triggered": len(matched) > 0,
    }
