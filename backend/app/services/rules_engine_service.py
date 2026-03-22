from __future__ import annotations

import asyncio
import datetime
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entity import Entity
from app.models.fraud_alert import AlertSeverity, AlertStatus, AlertType, FraudAlert
from app.models.rule import Rule
from app.models.rule_execution_log import RuleExecutionLog
from app.models.rule_performance_daily import RulePerformanceDaily
from app.models.transaction import RiskLevel as TxRiskLevel
from app.models.transaction import Transaction, TransactionStatus
from app.rules.evaluator import evaluate_rule_conditions
from app.services.audit_service import AuditService
from app.services.webhook_dispatch_service import WebhookDispatchService
from app.services.feature_flag_service import FeatureFlagService


@dataclass
class RulesEvaluationResult:
    rule_score: float
    matched_rule_ids: list[str]
    actions_taken: list[str]
    risk_score_adjustment: float
    created_alerts: list[FraudAlert]


class RulesEngineService:
    @staticmethod
    def build_tx_context(*, tx: Transaction, entity: Entity, features: dict[str, float] | None = None) -> dict[str, Any]:
        f = features or {}
        processed_at = tx.processed_at or datetime.datetime.now(datetime.timezone.utc)
        hour = int(processed_at.astimezone(datetime.timezone.utc).hour)
        weekday = int(processed_at.astimezone(datetime.timezone.utc).weekday())
        amount = float(tx.amount) if tx.amount is not None else 0.0
        source_country = str(entity.country_code or "").upper()
        tx_country = str(tx.country_code or "").upper()
        return {
            "amount": amount,
            "channel": getattr(tx.channel, "value", tx.channel),
            "status": getattr(tx.status, "value", tx.status),
            "country_code": tx_country,
            "transaction_type": getattr(tx.transaction_type, "value", tx.transaction_type),
            "hour_of_day": hour,
            "is_weekend": weekday >= 5,
            "is_cross_border": bool(source_country and tx_country and source_country != tx_country),
            "entity_kyc_status": getattr(entity.kyc_status, "value", entity.kyc_status),
            "entity_risk_score": float(entity.risk_score) if entity.risk_score is not None else 0.0,
            "entity_account_age_days": float((processed_at - (entity.created_at or processed_at)).days),
            "is_new_device": float(f.get("is_new_device", 0.0)) >= 1.0,
            "known_bad_ip": float(f.get("tx_ip_risk_proxy", 0.0)) > 0.85,
            "is_vpn": float(f.get("tx_ip_risk_proxy", 0.0)) > 0.75,
            "is_round_amount": abs(amount - round(amount)) < 1e-9,
            "is_structured_amount": abs(amount - round(amount / 100) * 100) < 1e-9 and amount >= 900.0,
            "rapid_succession_count_5m": float(f.get("entity_count_1h", 0.0)),
            "velocity_count_1h": float(f.get("entity_count_1h", 0.0)),
            "velocity_count_6h": float(f.get("entity_count_6h", 0.0)),
            "velocity_count_24h": float(f.get("entity_count_24h", 0.0)),
            "velocity_count_7d": float(f.get("entity_count_7d", 0.0)),
            "velocity_count_30d": float(f.get("entity_count_30d", 0.0)),
        }

    @staticmethod
    async def evaluate_active_rules(
        *,
        session: AsyncSession,
        tx: Transaction,
        entity: Entity,
        features: dict[str, float] | None = None,
        persist_metrics: bool = True,
    ) -> RulesEvaluationResult:
        # F14.7: feature gating (rules disabled => no rule evaluation / rule-driven alerts).
        try:
            flags = await FeatureFlagService.get_feature_flags(session)
            if not flags.rules_enabled:
                return RulesEvaluationResult(
                    rule_score=0.0,
                    matched_rule_ids=[],
                    actions_taken=[],
                    risk_score_adjustment=0.0,
                    created_alerts=[],
                )
        except Exception:
            # Best-effort: if flag loading fails, fall back to existing behavior.
            pass

        q = select(Rule).where(Rule.is_active.is_(True)).order_by(Rule.priority.desc(), Rule.created_at.asc())
        active_rules = (await session.execute(q)).scalars().all()
        ctx = RulesEngineService.build_tx_context(tx=tx, entity=entity, features=features)
        today = (tx.processed_at or datetime.datetime.now(datetime.timezone.utc)).date()

        matched_rule_ids: list[str] = []
        actions_taken: list[str] = []
        created_alerts: list[FraudAlert] = []
        risk_score_adjustment = 0.0
        rule_score = 0.0

        for rule in active_rules:
            matched = evaluate_rule_conditions(rule.conditions or {}, ctx)
            perf: RulePerformanceDaily | None = None
            if persist_metrics:
                perf = await session.scalar(
                    select(RulePerformanceDaily).where(
                        and_(RulePerformanceDaily.rule_id == rule.id, RulePerformanceDaily.day == today)
                    )
                )
                if perf is None:
                    perf = RulePerformanceDaily(
                        rule_id=rule.id,
                        day=today,
                        evaluations=0,
                        hits=0,
                        false_positives=0,
                        false_positive_rate=0.0,
                    )
                    session.add(perf)
                perf.evaluations = int(perf.evaluations or 0) + 1
            if persist_metrics:
                session.add(
                    RuleExecutionLog(
                        rule_id=rule.id,
                        transaction_id=tx.id,
                        matched=bool(matched),
                        action_taken=None,
                        score_delta=None,
                    )
                )
            if not matched:
                continue

            matched_rule_ids.append(str(rule.id))
            rule.hit_count = int(rule.hit_count or 0) + 1
            if perf is not None:
                perf.hits = int(perf.hits or 0) + 1
                fp = int(perf.false_positives or 0)
                perf.false_positive_rate = float(fp / perf.hits) if perf.hits else 0.0

            actions = rule.actions or {}
            if actions.get("block_transaction") is True:
                tx.status = TransactionStatus.blocked
                tx.risk_level = TxRiskLevel.critical
                actions_taken.append("block_transaction")
                rule_score = max(rule_score, 1.0)
            if actions.get("flag_for_review") is True:
                if tx.status != TransactionStatus.blocked:
                    tx.status = TransactionStatus.flagged
                actions_taken.append("flag_for_review")
                rule_score = max(rule_score, 0.7)
            if "adjust_risk_score" in actions:
                try:
                    delta = float(actions.get("adjust_risk_score") or 0.0)
                    risk_score_adjustment += delta
                    actions_taken.append("adjust_risk_score")
                    if persist_metrics:
                        session.add(
                            RuleExecutionLog(
                                rule_id=rule.id,
                                transaction_id=tx.id,
                                matched=True,
                                action_taken="adjust_risk_score",
                                score_delta=delta,
                            )
                        )
                except Exception:
                    pass
            if actions.get("create_alert") is True:
                alert = FraudAlert(
                    transaction_id=tx.id,
                    entity_id=entity.id,
                    alert_type=AlertType.rule_trigger,
                    severity=AlertSeverity(getattr(rule.severity, "value", rule.severity)),
                    status=AlertStatus.open,
                    title=f"Rule triggered: {rule.name}",
                    description=f"Rule `{rule.name}` matched transaction.",
                    confidence_score=min(1.0, max(0.0, rule_score or 0.6)),
                    rule_id=rule.id,
                    evidence={
                        "rule_id": str(rule.id),
                        "rule_name": rule.name,
                        "matched_context": ctx,
                        "actions": actions,
                    },
                    created_at=datetime.datetime.now(datetime.timezone.utc),
                )
                created_alerts.append(alert)
                actions_taken.append("create_alert")
            if actions.get("notify_team") is True:
                actions_taken.append("notify_team")
            if actions.get("trigger_webhook") is True:
                actions_taken.append("trigger_webhook")

        for alert in created_alerts:
            session.add(alert)

        # Keep rule_score within [0,1] and include risk adjustment impact.
        if risk_score_adjustment:
            rule_score = max(rule_score, min(1.0, max(0.0, risk_score_adjustment)))

        # Persist an immutable system audit entry for rule execution (F12.2).
        # This is intentionally best-effort: audit failures must never block ingest.
        try:
            await AuditService.log_system_audit(
                session,
                action="system.rule_execution",
                resource_type="transaction",
                resource_id=tx.id,
                details={
                    "matched_rule_ids": matched_rule_ids,
                    "actions_taken": actions_taken,
                    "risk_score_adjustment": risk_score_adjustment,
                },
                commit=False,
            )
        except Exception:
            pass

        # System webhook: rule execution (F13.4/F13.6/F13.7).
        # Best-effort only; never block rule evaluation.
        try:
            asyncio.create_task(
                WebhookDispatchService.dispatch(
                    event="system.rule_execution",
                    data={
                        "transaction_id": str(tx.id),
                        "matched_rule_ids": matched_rule_ids,
                        "actions_taken": actions_taken,
                        "risk_score_adjustment": risk_score_adjustment,
                    },
                )
            )
        except Exception:
            pass

        return RulesEvaluationResult(
            rule_score=max(0.0, min(1.0, rule_score)),
            matched_rule_ids=matched_rule_ids,
            actions_taken=actions_taken,
            risk_score_adjustment=risk_score_adjustment,
            created_alerts=created_alerts,
        )

