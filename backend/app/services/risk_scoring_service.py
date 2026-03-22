from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entity import Entity, RiskLevel
from app.models.fraud_alert import AlertStatus, FraudAlert
from app.models.risk_score import RiskScore
from app.models.system_setting import SystemSetting
from app.models.transaction import Transaction


@dataclass(frozen=True)
class RiskThresholds:
    low_max: float
    medium_max: float
    high_max: float


DEFAULT_THRESHOLDS = RiskThresholds(low_max=0.3, medium_max=0.6, high_max=0.8)


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


async def get_risk_thresholds(session: AsyncSession) -> RiskThresholds:
    row = await session.scalar(select(SystemSetting).where(SystemSetting.key == "risk_thresholds"))
    if not row or not isinstance(row.value, dict):
        return DEFAULT_THRESHOLDS
    try:
        low = float(row.value.get("low_max", DEFAULT_THRESHOLDS.low_max))
        medium = float(row.value.get("medium_max", DEFAULT_THRESHOLDS.medium_max))
        high = float(row.value.get("high_max", DEFAULT_THRESHOLDS.high_max))
        low = _clamp01(low)
        medium = _clamp01(medium)
        high = _clamp01(high)
        if not (0.0 < low < medium < high <= 1.0):
            return DEFAULT_THRESHOLDS
        return RiskThresholds(low_max=low, medium_max=medium, high_max=high)
    except Exception:
        return DEFAULT_THRESHOLDS


def classify_risk(score: float, thresholds: RiskThresholds) -> RiskLevel:
    s = _clamp01(score)
    if s >= thresholds.high_max:
        return RiskLevel.critical
    if s >= thresholds.medium_max:
        return RiskLevel.high
    if s >= thresholds.low_max:
        return RiskLevel.medium
    return RiskLevel.low


async def recompute_entity_risk(
    *,
    session: AsyncSession,
    entity: Entity,
    reason: str,
    transaction_id: str | None = None,
) -> RiskScore:
    thresholds = await get_risk_thresholds(session)
    latest_scores = (
        await session.execute(
            select(RiskScore).where(RiskScore.entity_id == entity.id).order_by(RiskScore.created_at.desc()).limit(20)
        )
    ).scalars().all()
    history_avg = (
        sum(float(x.overall_score) for x in latest_scores) / len(latest_scores) if latest_scores else float(entity.risk_score or 0.0)
    )
    open_alerts = await session.scalar(
        select(func.count(FraudAlert.id))
        .where(FraudAlert.entity_id == entity.id)
        .where(FraudAlert.status.in_([AlertStatus.open, AlertStatus.investigating, AlertStatus.escalated]))
    )
    open_alerts_i = int(open_alerts or 0)
    day_ago = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    tx_24h = await session.scalar(
        select(func.count(Transaction.id))
        .where(Transaction.source_entity_id == entity.id)
        .where(Transaction.created_at >= day_ago)
    )
    tx_24h_i = int(tx_24h or 0)

    ml_score = _clamp01(float(entity.risk_score or 0.0))
    rule_score = _clamp01(open_alerts_i / 5.0)
    velocity_score = _clamp01(tx_24h_i / 20.0)
    behavioral_score = _clamp01(abs(ml_score - history_avg))
    network_score = _clamp01((open_alerts_i + tx_24h_i) / 40.0)
    entity_history_score = _clamp01(history_avg)
    watchlist_score = 1.0 if bool(entity.is_watchlisted) else 0.0

    component_scores: dict[str, float] = {
        "ml_score": ml_score,
        "rule_score": rule_score,
        "velocity_score": velocity_score,
        "behavioral_score": behavioral_score,
        "network_score": network_score,
        "entity_history_score": entity_history_score,
        "watchlist_score": watchlist_score,
    }
    overall = (
        0.42 * ml_score
        + 0.22 * rule_score
        + 0.10 * velocity_score
        + 0.10 * behavioral_score
        + 0.08 * network_score
        + 0.04 * entity_history_score
        + 0.04 * watchlist_score
    )
    overall = _clamp01(overall)
    risk_level = classify_risk(overall, thresholds)

    risk_factors: list[str] = []
    if watchlist_score > 0:
        risk_factors.append("watchlist_match")
    if open_alerts_i > 0:
        risk_factors.append("open_alerts_present")
    if tx_24h_i >= 10:
        risk_factors.append("high_24h_velocity")
    if overall >= thresholds.medium_max:
        risk_factors.append("above_medium_threshold")

    risk_row = RiskScore(
        entity_id=entity.id,
        transaction_id=transaction_id,
        overall_score=overall,
        component_scores=component_scores,
        risk_factors=risk_factors,
        model_version="composite:v2",
        explanation=f"Entity risk recompute ({reason})",
        created_at=datetime.datetime.now(datetime.timezone.utc),
    )
    session.add(risk_row)
    entity.risk_score = overall
    entity.risk_level = risk_level
    session.add(entity)
    return risk_row

